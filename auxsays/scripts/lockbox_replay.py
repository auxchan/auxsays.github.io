#!/usr/bin/env python3
"""Replay the recorded Acrobat Reader and Pro inputs twice, offline, and byte-compare the results.

Runs after the collect job's writeback. It reads the recording the collect step left in
$AUXSAYS_LOCKBOX_CAPTURE_DIR (lib/lockbox_capture.py), and for A1 and A2, side by side:
  * makes a local `git clone` copy of this checkout at the recorded HEAD (git shares the objects
    when it can, and copies them from a shallow checkout), with the recorded baseline (binary diff
    and untracked files) applied;
  * runs the real collection runner there for the two products, as a child process with the network
    refused, every response and clock value served from the recording, a fixed hash seed and no
    access to the job's outputs, summary or credentials;
  * collects everything the run produced: exit code, stdout, stderr, the binary diff and untracked files.

Gate D: A1 and A2 must be byte-identical, with no normalisation; otherwise the recording is INVALID.
A1 and A2 overlap, each in its own clone and its own process, against one deadline. Nothing they read or
write is shared, and every clock and response either run sees is served from the recording, so
overlapping them changes neither result; it roughly halves the step's wall time, which is what lets two
production-size replays fit inside the step. Both clones are made first, one after the other; only then
does A1's run start, and A2's run starts a fixed interval (DEFAULT_STAGGER_SECONDS, well over a minute)
after it. The interval therefore separates the two runs themselves, not the two clones (a second clone
from a warm cache is faster, which would have eaten into it), so a clock the recording does not serve
reads differently in the two runs at any granularity down to the minute, and Gate D still catches it as
a difference between A1 and A2. A coarser clock (an hour, a day) differs only when the interval crosses
one of its boundaries, as it did when the runs went one after the other, only less often.
A replay child that fails before or around the runner (an import error, a git failure) is a harness
error, reported as such and never as a difference between A1 and A2.
A request the recording does not hold is a replay_miss and the recording is TRUNCATED. Fidelity: A1's
evidence, tier and record files must equal what the collect step wrote. Nothing locked exists yet, so
the locked build is not run.

What it prints is only: identical / DIFFERS <path> <offset>, INVALID, TRUNCATED, skip reasons and
seconds. Nothing from the recording or the replayed runs is printed. One machine-readable line goes to
the job summary. The recording and the clones are deleted at the end, whatever happens.

Usage (the workflow): python auxsays/scripts/lockbox_replay.py --scratch "$RUNNER_TEMP/lockbox-replay"
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
JOB_STARTED_ENV = "REPLAY_JOB_STARTED_EPOCH"
DEFAULT_MAX_JOB_MINUTES = 270
# Measured, not guessed. One offline run of the real runner for Acrobat Pro and Reader on a production-size
# tree (every generated record, the full _data), each product reaching the rotation cap of 10 records and
# every record writing back (the worst case), took 591 s on a developer PC; CI runs about 1.8x slower,
# so one replay is about 1,065 s there. A1 and A2 overlap, so the step needs that once plus the stagger
# and the two clones, about 1,200 s; 1,800 s leaves about 1.5x headroom over that worst case. Run one after the other they
# would need about 2,130 s, which cannot fit between the 270-minute skip and the job's 314-minute cap.
# The workflow step's timeout-minutes (35) is this budget plus five minutes for the clones, the
# comparison and the clean-up, so a step that starts at the 270-minute skip ends by minute 305.
# Since the Adobe request ceiling, a run reaches about 6 records per product, not 10: the same offline
# run took 409 s (6 + 6 records), about 740 s on CI, so the step needs about 900 s and 1,800 s is about
# 2x headroom. The 60 s pauses between records cost a replay nothing: it answers them at once and
# serves the recorded clock values after them.
DEFAULT_BUDGET_SECONDS = 1800
# How long after A1's run starts A2's run starts (both clones are already made): well over a minute, so a
# clock read the recording does not serve differs between A1 and A2 at any granularity down to the minute
# (see Gate D above). The 30 s over the minute absorbs differences in how fast the two child processes
# start, so the guarantee does not rest on a few seconds.
DEFAULT_STAGGER_SECONDS = 90
RUNS = ("A1", "A2")
_DROP_ENV = {"GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STATE"}
_SECRET_PARTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "BEARER", "COOKIE")
# Env-scoped git config travels as a numbered family (COUNT, KEY_n, VALUE_n): keeping part of it makes
# every git command fail, so the replay child gets none of it, and no inherited git config at all.
_GIT_CONFIG_FAMILY = re.compile(r"^GIT_CONFIG_(COUNT|KEY_\d+|VALUE_\d+|PARAMETERS)$")
_METHOD_ERRORS = {"blocked", "broken", "rate_limited", "error"}
_REASON = re.compile(r"[^a-z0-9_]")


class ReplayNetworkBlocked(RuntimeError):
    """Raised by every network entry point during a replay. Not an OSError: nothing may swallow it as
    an ordinary network failure."""


# ------------------------------------------------------------------------------------------- harness
def install_network_block() -> list[int]:
    attempts: list[int] = []

    def _blocked(*args, **kwargs):
        attempts.append(1)
        raise ReplayNetworkBlocked("network refused during replay")

    socket.socket.connect = _blocked
    socket.socket.connect_ex = _blocked
    socket.socket.sendto = _blocked
    socket.socket.sendmsg = _blocked
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked
    socket.gethostbyname = _blocked
    socket.gethostbyname_ex = _blocked
    socket.gethostbyaddr = _blocked
    socket.getnameinfo = _blocked
    urllib.request.urlopen = _blocked
    return attempts


def replay_argv(meta: dict) -> list[str]:
    args = meta["args"]
    argv = ["--write" if args.get("write") else "--dry-run"]
    if args.get("since"):
        argv += ["--since", str(args["since"])]
    argv += ["--max-pages", str(args.get("max_pages"))]
    for version in args.get("target_versions") or []:
        argv += ["--update-version", str(version)]
    for product_id in meta["products"]:
        argv += ["--product-id", product_id]
    return argv


def harness(recording: Path, status_path: Path) -> int:
    """The child: refuse the network, arm the replay, run the real runner on the recorded products.

    Whatever happens, it writes its status. ``versions`` stays ``unknown`` until the check has run, and
    an exception raised by the harness or the runner is recorded as ``harness_error`` (its type only),
    so the driver can tell a broken harness from a difference between A1 and A2."""
    attempts = install_network_block()
    status = {"misses": 0, "unsupported": 0, "network": 0, "overrun": 0, "versions": "unknown",
              "harness_error": ""}
    session = None
    rc = 1
    try:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(SCRIPTS))
        from lib import lockbox_capture as lc  # noqa: PLC0415

        session = lc.arm_replay(recording)
        if lc.versions_of(lc.git_toplevel(SCRIPTS)) != session.meta.get("versions"):
            status["versions"] = "mismatch"
            return rc
        status["versions"] = "match"
        import run_patch_evidence_collection as runner  # noqa: PLC0415
        rc = runner.main(replay_argv(session.meta))
    except Exception as exc:  # noqa: BLE001 -- recorded by type; the driver never prints the traceback
        status["harness_error"] = _REASON.sub("", type(exc).__name__.lower())[:40] or "unknown"
        rc = 1
    finally:
        status["network"] = len(attempts)
        if session is not None:
            status.update(misses=session.misses, unsupported=session.unsupported, overrun=session.clock.overrun)
        status_path.write_text(json.dumps(status), encoding="utf-8")
    return rc


# ------------------------------------------------------------------------------------------- driver
def child_env(settings: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("AUXSAYS_") and k not in _DROP_ENV and not _GIT_CONFIG_FAMILY.match(k.upper())
           and not any(part in k.upper() for part in _SECRET_PARTS)}
    env.update(settings)
    env["PYTHONHASHSEED"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _git(*args: str, timeout: float, cwd: Path | None = None) -> None:
    subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "advice.detachedHead=false", *args],
                   cwd=cwd, check=True, capture_output=True, timeout=timeout)


def make_clone(workspace: Path, recording: Path, meta: dict, dest: Path, timeout: float) -> None:
    """A local clone at the recorded HEAD. Every git call is bounded by what is left of the budget."""
    from lib import lockbox_capture as lc  # noqa: PLC0415
    deadline = time.monotonic() + timeout

    def left() -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired("git", timeout)
        return remaining

    _git("clone", "--quiet", "--shared", "--no-checkout", str(workspace), str(dest), timeout=left())
    _git("-C", str(dest), "config", "core.autocrlf", "false", timeout=left())
    _git("-C", str(dest), "checkout", "--quiet", "--detach", meta["head"], timeout=left())
    diff = recording / lc.BASELINE_DIFF
    if diff.stat().st_size:
        _git("-C", str(dest), "apply", "--binary", "--whitespace=nowarn", str(diff), timeout=left())
    for name in meta.get("baseline_untracked") or []:
        src = recording / lc.BASELINE_UNTRACKED / name
        if src.is_file():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / name)


def run_harness(recording: Path, meta: dict, dest: Path, timeout: float,
                harness_cmd: list[str] | None = None) -> dict:
    """One replay run in a clone make_clone has already made."""
    from lib import lockbox_capture as lc  # noqa: PLC0415
    deadline = time.monotonic() + timeout
    status_path = dest.parent / f"{dest.name}.status.json"
    cmd = list(harness_cmd or [sys.executable, str(dest / "auxsays" / "scripts" / "lockbox_replay.py")])
    cmd += ["--harness", "--recording", str(recording), "--status", str(status_path)]
    started = time.monotonic()
    if deadline - started <= 0:
        raise subprocess.TimeoutExpired(cmd, timeout)
    proc = subprocess.run(cmd, cwd=dest, env=child_env(meta.get("settings") or {}), capture_output=True,
                          timeout=deadline - started)
    seconds = time.monotonic() - started
    status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else {"missing": 1}
    return {"bundle": lc.bundle_of(dest, proc.returncode, proc.stdout, proc.stderr),
            "surface": lc.surface_bundle(dest, meta["surface"]), "status": status, "seconds": seconds,
            "stdout": proc.stdout, "stderr": proc.stderr}


def run_stats(result: dict) -> dict:
    """Window facts from A1's own run log: Level-2/3 rows found, a record-cap stop, an Acrobat method error."""
    stats = {"level2_fresh": 0, "level3_fresh": 0, "record_cap_stop": 0, "method_error": 0}
    for line in result["stderr"].decode("utf-8", "replace").splitlines():
        if "[auxsays:runtime] " not in line:
            continue
        try:
            event = json.loads(line.split("[auxsays:runtime] ", 1)[1])
        except ValueError:
            continue
        if event.get("event") == "acrobat_tiers":
            stats["level2_fresh"] += int(event.get("level2_fresh") or 0)
            stats["level3_fresh"] += int(event.get("level3_fresh") or 0)
        elif event.get("event") == "acrobat_record_cap_stop":
            stats["record_cap_stop"] = 1
    text = result["stdout"].decode("utf-8", "replace")
    start = text.find("\n{")
    try:
        payload = json.loads(text[start + 1:] if start >= 0 else text)
    except ValueError:
        return stats
    for collector in payload.get("collectors") or []:
        if not collector.get("ok"):
            stats["method_error"] = 1
    for product in payload.get("products") or []:
        for item in product.get("results") or []:
            for row in item.get("method_health") or []:
                if str(row.get("status") or "") in _METHOD_ERRORS:
                    stats["method_error"] = 1
    return stats


def _summary(fields: dict) -> None:
    line = "lockbox_replay " + " ".join(f"{k}={v}" for k, v in fields.items())
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def replay(recording: Path, scratch: Path, workspace: Path | None, *, max_job_minutes: float = DEFAULT_MAX_JOB_MINUTES,
           budget_seconds: float = DEFAULT_BUDGET_SECONDS, harness_cmd: list[str] | None = None,
           keep: bool = False, out=print, stagger_seconds: float = DEFAULT_STAGGER_SECONDS) -> dict:
    """The whole step. Returns the summary fields; prints only the allowed lines through ``out``.

    ``workspace`` None means this checkout, located inside the step's own error handling, so even a
    failure to find it ends with the summary line and the recording deleted."""
    from lib import lockbox_capture as lc  # noqa: PLC0415
    began = time.monotonic()
    fields = {"gate_d": "skipped", "fidelity": "not_run", "s5": "not_run", "duration_s": "0.0",
              "level2_fresh": "na", "level3_fresh": "na", "record_cap_stop": "na", "method_error": "na",
              "reason": "none"}

    def skip(reason: str, text: str) -> dict:
        out(f"skip: {text}")
        fields["reason"] = reason
        return fields

    try:
        if workspace is None:
            workspace = lc.git_toplevel(SCRIPTS)
        started = str(os.environ.get(JOB_STARTED_ENV) or "").strip()
        if not started.isdigit():
            return skip("job_start_unknown", "job start time unknown")
        if (time.time() - int(started)) / 60.0 >= max_job_minutes:
            return skip("job_minutes", f"job has used {int(max_job_minutes)} minutes")
        if not (recording / lc.COMPLETE_MARKER).is_file():
            abandoned = recording / "abandoned"
            if abandoned.is_file():
                code = _REASON.sub("", abandoned.read_text(encoding="utf-8").strip().lower())[:40] or "unknown"
                return skip("recording_abandoned", f"recording abandoned ({code})")
            return skip("no_recording", "no complete recording")
        meta, _entries = lc.load_recording(recording)
        if meta.get("format") != lc.FORMAT:
            return skip("format", "recording format not supported")
        scratch.mkdir(parents=True, exist_ok=True)
        left = budget_seconds - (time.monotonic() - began)
        if left <= 5:
            return skip("time_budget", "replay time budget spent")
        # The two runs overlap against one deadline; each is a child process in a clone of its own. Both
        # clones are made first, so the stagger separates the runs themselves: A2's run starts
        # stagger_seconds after A1's (never sooner, even when A1 has already finished), unless A1 has
        # already failed, which ends the step without a Gate D verdict either way.
        deadline = time.monotonic() + left
        try:
            for label in RUNS:
                make_clone(workspace, recording, meta, scratch / label.lower(), deadline - time.monotonic())
        except subprocess.TimeoutExpired:
            return skip("time_budget", "replay time budget spent")
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(RUNS)) as pool:
            launched = time.monotonic()
            futures = {"A1": pool.submit(run_harness, recording, meta, scratch / "a1", deadline - launched,
                                         harness_cmd)}
            concurrent.futures.wait([futures["A1"]], timeout=max(0.0, min(stagger_seconds, deadline - launched)))
            if not (futures["A1"].done() and futures["A1"].exception() is not None):
                time.sleep(max(0.0, min(launched + stagger_seconds, deadline) - time.monotonic()))
                futures["A2"] = pool.submit(run_harness, recording, meta, scratch / "a2",
                                            deadline - time.monotonic(), harness_cmd)
            try:
                results = {label: futures[label].result() for label in RUNS}
            except subprocess.TimeoutExpired:
                return skip("time_budget", "replay time budget spent")
        for label in RUNS:
            out(f"{label} seconds: {results[label]['seconds']:.1f}")
        a1, a2 = results["A1"], results["A2"]
        fields.update({k: str(v) for k, v in run_stats(a1).items()})
        statuses = (a1["status"], a2["status"])
        if any(int(s.get("network") or 0) for s in statuses):
            fields.update(gate_d="invalid", reason="network_attempt")
            out("INVALID network attempt in replay")
        elif any(s.get("missing") or s.get("harness_error") or s.get("versions") not in ("match", "mismatch")
                 for s in statuses):
            fields.update(gate_d="invalid", reason="harness_error")
            out("INVALID harness error")
        elif any(s.get("versions") == "mismatch" for s in statuses):
            fields.update(gate_d="invalid", reason="versions")
            out("INVALID versions")
        elif any(int(s.get("misses") or 0) or int(s.get("unsupported") or 0) for s in statuses):
            fields.update(gate_d="truncated", reason="replay_miss")
            out("TRUNCATED replay_miss")
        else:
            verdict = lc.compare_bundles(a1["bundle"], a2["bundle"])
            out(f"Gate D: {verdict}")
            if verdict == "identical":
                fields["gate_d"] = "identical"
            else:
                fields.update(gate_d="invalid", reason="a1_a2_differ")
                out("INVALID")
        if fields["gate_d"] == "identical":
            fidelity = lc.compare_bundles(lc.recorded_surface(recording, meta), a1["surface"])
            out(f"Fidelity: {fidelity}")
            fields["fidelity"] = "identical" if fidelity == "identical" else "differs"
        else:
            out("Fidelity: not run")
        out("S5: not run (no locked module)")
        return fields
    except Exception as exc:  # noqa: BLE001 -- the type only; this step never prints content
        code = _REASON.sub("", type(exc).__name__.lower())[:40] or "unknown"
        fields["reason"] = "error_" + code
        out(f"skip: replay error ({code})")
        return fields
    finally:
        fields["duration_s"] = f"{time.monotonic() - began:.1f}"
        out(f"Replay seconds: {fields['duration_s']}")
        _summary(fields)
        if not keep:
            shutil.rmtree(scratch, ignore_errors=True)
            shutil.rmtree(recording, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--recording", default=os.environ.get("AUXSAYS_LOCKBOX_CAPTURE_DIR") or "")
    parser.add_argument("--scratch", default="")
    parser.add_argument("--max-job-minutes", type=float, default=DEFAULT_MAX_JOB_MINUTES)
    parser.add_argument("--budget-seconds", type=float, default=DEFAULT_BUDGET_SECONDS)
    parser.add_argument("--harness", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--status", default="", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.harness:
        return harness(Path(args.recording), Path(args.status))
    sys.path.insert(0, str(SCRIPTS))
    if not args.recording or not args.scratch:
        print("skip: no recording directory")
        return 0
    replay(Path(args.recording), Path(args.scratch), None, max_job_minutes=args.max_job_minutes, budget_seconds=args.budget_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
