#!/usr/bin/env python3
"""Replay the recorded Acrobat Reader and Pro inputs twice, offline, and byte-compare the results.

Runs after the collect job's writeback. It reads the recording the collect step left in
$AUXSAYS_LOCKBOX_CAPTURE_DIR (lib/lockbox_capture.py), and for A1 and A2 in turn:
  * makes a `git clone --shared` copy of this checkout at the recorded HEAD, with the recorded
    baseline (binary diff and untracked files) applied;
  * runs the real collection runner there for the two products, as a child process with the network
    refused, every response and clock value served from the recording, a fixed hash seed and no
    access to the job's outputs, summary or credentials;
  * collects everything the run produced: exit code, stdout, stderr, the binary diff and untracked files.

Gate D: A1 and A2 must be byte-identical, with no normalisation; otherwise the recording is INVALID.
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
DEFAULT_BUDGET_SECONDS = 540
RUNS = ("A1", "A2")
_DROP_ENV = {"GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STATE"}
_SECRET_PARTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "BEARER", "COOKIE")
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
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked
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
    """The child: refuse the network, arm the replay, run the real runner on the recorded products."""
    attempts = install_network_block()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SCRIPTS))
    from lib import lockbox_capture as lc  # noqa: PLC0415

    session = lc.arm_replay(recording)
    status = {"misses": 0, "unsupported": 0, "network": 0, "overrun": 0, "versions": "match"}
    rc = 1
    try:
        if lc.versions_of(lc.git_toplevel(SCRIPTS)) != session.meta.get("versions"):
            status["versions"] = "mismatch"
            return rc
        import run_patch_evidence_collection as runner  # noqa: PLC0415
        rc = runner.main(replay_argv(session.meta))
    finally:
        status.update(misses=session.misses, unsupported=session.unsupported, network=len(attempts),
                      overrun=session.clock.overrun)
        status_path.write_text(json.dumps(status), encoding="utf-8")
    return rc


# ------------------------------------------------------------------------------------------- driver
def child_env(settings: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("AUXSAYS_") and k not in _DROP_ENV
           and not any(part in k.upper() for part in _SECRET_PARTS)}
    env.update(settings)
    env["PYTHONHASHSEED"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "advice.detachedHead=false", *args],
                   cwd=cwd, check=True, capture_output=True, timeout=600)


def make_clone(workspace: Path, recording: Path, meta: dict, dest: Path) -> None:
    from lib import lockbox_capture as lc  # noqa: PLC0415
    _git("clone", "--quiet", "--shared", "--no-checkout", str(workspace), str(dest))
    _git("-C", str(dest), "config", "core.autocrlf", "false")
    _git("-C", str(dest), "checkout", "--quiet", "--detach", meta["head"])
    diff = recording / lc.BASELINE_DIFF
    if diff.stat().st_size:
        _git("-C", str(dest), "apply", "--binary", "--whitespace=nowarn", str(diff))
    for name in meta.get("baseline_untracked") or []:
        src = recording / lc.BASELINE_UNTRACKED / name
        if src.is_file():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / name)


def run_one(workspace: Path, recording: Path, meta: dict, dest: Path, timeout: float,
            harness_cmd: list[str] | None = None) -> dict:
    from lib import lockbox_capture as lc  # noqa: PLC0415
    make_clone(workspace, recording, meta, dest)
    status_path = dest.parent / f"{dest.name}.status.json"
    cmd = list(harness_cmd or [sys.executable, str(dest / "auxsays" / "scripts" / "lockbox_replay.py")])
    cmd += ["--harness", "--recording", str(recording), "--status", str(status_path)]
    started = time.monotonic()
    proc = subprocess.run(cmd, cwd=dest, env=child_env(meta.get("settings") or {}), capture_output=True,
                          timeout=timeout)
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


def replay(recording: Path, scratch: Path, workspace: Path, *, max_job_minutes: float = DEFAULT_MAX_JOB_MINUTES,
           budget_seconds: float = DEFAULT_BUDGET_SECONDS, harness_cmd: list[str] | None = None,
           keep: bool = False, out=print) -> dict:
    """The whole step. Returns the summary fields; prints only the allowed lines through ``out``."""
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
        results = {}
        for label in RUNS:
            left = budget_seconds - (time.monotonic() - began)
            if left <= 5:
                return skip("time_budget", "replay time budget spent")
            try:
                results[label] = run_one(workspace, recording, meta, scratch / label.lower(), left, harness_cmd)
            except subprocess.TimeoutExpired:
                return skip("time_budget", "replay time budget spent")
            out(f"{label} seconds: {results[label]['seconds']:.1f}")
        a1, a2 = results["A1"], results["A2"]
        fields.update({k: str(v) for k, v in run_stats(a1).items()})
        statuses = (a1["status"], a2["status"])
        if any(s.get("versions") == "mismatch" or s.get("missing") for s in statuses):
            fields.update(gate_d="invalid", reason="versions")
            out("INVALID versions")
        elif any(int(s.get("network") or 0) for s in statuses):
            fields.update(gate_d="invalid", reason="network_attempt")
            out("INVALID network attempt in replay")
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
        fields["reason"] = "error_" + _REASON.sub("", type(exc).__name__.lower())[:40]
        out(f"skip: replay error ({type(exc).__name__})")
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
    from lib import lockbox_capture as lc  # noqa: PLC0415
    replay(Path(args.recording), Path(args.scratch), lc.git_toplevel(SCRIPTS),
           max_job_minutes=args.max_job_minutes, budget_seconds=args.budget_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
