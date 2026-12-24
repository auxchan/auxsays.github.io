#!/usr/bin/env python3
"""Record Acrobat's inputs once in a collection run, replay them twice offline, byte-compare the results.

The real collection runner (run_patch_evidence_collection.main, --write) runs Acrobat Pro and Reader in
a scratch git repository: a copy of auxsays/scripts and _data with each product's newest records. The
transport is a fake beneath runtime_budget.bounded_request (as in test_acrobat_rotation_coverage) that
answers with reports naming the searched version, so the runs write evidence, tier files and records.
The network is refused at the socket in every child.

  I  inert: with the capture setting unset (or blank) the run is byte-identical (exit code, stdout,
     stderr, binary diff, untracked files) to the same run with the hooks removed from the runner, at a
     frozen clock; the transport and clocks the products see are the originals; nothing is written.
  R  a recording run changes nothing the run writes or prints; it holds responses, clock values and the
     fidelity reference and never a request header; replaying it twice in local `git clone` copies
     gives `Gate D: identical` and `Fidelity: identical`, leaves the checkout untouched and deletes
     the recording.
  N  a planted nondeterminism (one clock left unfrozen in the replay) gives `DIFFERS <path> <offset>`
     and INVALID; a random clock under the run budget changes nothing, because the recording serves it.
  M  a request the recording does not hold is a replay_miss and gives TRUNCATED.
  W  a network attempt during a replay raises (not as an OSError, so nothing can treat it as an
     ordinary failure) and gives INVALID; every connect, send and name-lookup entry point is covered.
  H  a replay child that crashes is a harness error, never a difference between A1 and A2; env-scoped
     git config never reaches the child half-filtered; a failure to locate the checkout still ends with
     the summary line and the recording deleted; the clone's git calls stay inside the time budget; both
     clones are made first, then A1 and A2 overlap against one deadline, A2's run starting well over a
     minute after A1's (N1 and R7 run with that production stagger; the other replays, whose verdicts do
     not depend on it, run without one).
  J  the step skips itself once the job has used 270 minutes, or without a job start time or a
     complete recording, and prints only the allowed lines; one summary line per run.
  Z  the Acrobat zero-request probe: the run with every `# probe-telemetry` line stripped from the collector
     sends the same requests (URL, body, order), prints the same summary and writes the same files; only
     the probed run states the probe, on both editions' coverage lines.
  L  the workflow: the collect job's cap is 314; the replay step is report-only (continue-on-error),
     capped at 35 minutes (the replay budget plus five, ending inside the job's cap even when it starts at
     the skip), skipped past 270 job minutes, routine cycles only and not on a cancelled run,
     after writeback and before the
     final gate, holds no secret; recordings stay under the runner's temp area and are never cached or
     uploaded; no scheduled workflow names the lockbox environment or a lockbox secret.

Speed (CI allows a suite 900 s). The six collection runs and the eight replays are independent of one
another, so they run side by side, at most WORKERS at a time: each collection run in its own local clone of
the scratch repository (the replays' own recording run in the repository itself), each replay in a child
process of its own (the step reads its settings from the process environment, which threads would share),
starting as soon as the recording exists. The checks then read the results in their usual order. R7-R12
read one replay, run with keep=False as on CI. The children this suite writes memoise the YAML parser
(YAML_MEMO), where the runner spends nearly all of its time.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_lockbox_capture_replay.py
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
_WORKFLOWS = _REPO / ".github" / "workflows"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import lockbox_replay as lr  # noqa: E402
from lib import lockbox_capture as lc  # noqa: E402
from lib import production_sources as ps  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []

PRO, READER = "adobe-acrobat-pro", "adobe-acrobat-reader"
KEEP_RECORDS = 12
# Heavy jobs (a collection run, or a replay of two) running at once. Capped low: each is a full runner.
WORKERS = max(1, min(3, os.cpu_count() or 1))
COLLECT_WF = "obs-evidence-collection.yml"
# A routine cycle: scheduled, or a dispatch with no inputs (missed-run recovery dispatches most cycles).
# Targeted and dry-run dispatches are not routine and never record.
ROUTINE = ("(github.event_name == 'schedule' || (github.event.inputs.product_id == '' && "
           "github.event.inputs.update_version == '' && github.event.inputs.since == '' && "
           "github.event.inputs.dry_run != 'true'))")
ALLOWED = [re.compile(p) for p in (
    r"^A[12] seconds: \d+\.\d$", r"^Gate D: (identical|DIFFERS \S+ \d+)$", r"^INVALID( [a-z ]+)?$",
    r"^TRUNCATED replay_miss$", r"^Fidelity: (identical|DIFFERS \S+ \d+|not run)$",
    r"^S5: not run \(no locked module\)$", r"^skip: [a-z0-9 ().,_]+$", r"^Replay seconds: \d+\.\d$")]
SUMMARY = re.compile(r"^lockbox_replay gate_d=(identical|invalid|truncated|skipped) fidelity=(identical|differs|not_run) "
                     r"s5=not_run duration_s=\d+\.\d level2_fresh=(\d+|na) level3_fresh=(\d+|na) "
                     r"record_cap_stop=(0|1|na) method_error=(0|1|na) reason=[a-z0-9_]+$")

# The runner parses the same YAML texts over and over (some 2,200 parses a run, nearly all of its time).
# In the children this suite writes (DRIVER, WRAPPER) the parser is memoised by the exact text: a text seen
# before gives a deep copy of its first result, so every caller still gets a fresh object of its own, equal
# to what a parse gives. A replay through the default harness (R7/R12, M1) parses as production does, and
# its Fidelity check compares it byte for byte with the recording the memoised driver made.
YAML_MEMO = r'''
import copy as _memo_copy
import yaml as _memo_yaml
_PARSED = {}
_real_safe_load = _memo_yaml.safe_load


def _memo_safe_load(stream):
    if not isinstance(stream, str):
        return _real_safe_load(stream)
    if stream not in _PARSED:
        _PARSED[stream] = _real_safe_load(stream)
    return _memo_copy.deepcopy(_PARSED[stream])


_memo_yaml.safe_load = _memo_safe_load
'''

# The child: refuse the network, put the fake transport beneath bounded_request, optionally freeze the
# clocks at the function level (as the runner-isolation suite does), and run the real main().
DRIVER = r'''
import hashlib, json, os, socket, sys, time, urllib.parse
from datetime import datetime, timezone

scripts, mode, report = sys.argv[1:4]
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
CONNECTS = []


def _refuse(*args, **kwargs):
    CONNECTS.append(1)
    raise OSError("network refused by the test")


socket.socket.connect = _refuse
socket.create_connection = _refuse
socket.getaddrinfo = _refuse
#<yaml memo>
import run_patch_evidence_collection as R
from patch_collectors import base
from patch_collectors import runtime_budget as rb
from lib import rejection_ledger

REAL = {"datetime": datetime, "time": time, "clock": time.monotonic}
SEEN = {"requests": 0, "headers": [], "originals": True, "sessions": 0, "sleeps": [], "sequence": []}
_short_sleep = time.sleep


def _sleep(seconds):  # the pauses between Acrobat records are counted here, never slept; short waits are real
    if seconds >= 30:
        SEEN["sleeps"].append(seconds)
    else:
        _short_sleep(seconds)


time.sleep = _sleep
TOPIC_OF = {}

from lib import lockbox_capture as LC
_REAL_START = LC.start


def _counting_start(env, runner):  # a session that starts and is abandoned later is still a session
    session = _REAL_START(env, runner)
    SEEN["sessions"] += session is not None
    return session


LC.start = _counting_start


class _Resp:
    def __init__(self, payload, status=200):
        self.status, self.headers = status, {"Content-Type": "application/json", "Set-Cookie": "zq-cookie-canary"}
        self.body = json.dumps(payload).encode()


def _fake_request(url, *, budget, endpoint_family="", headers=None, data=None, method=None, max_bytes=0):
    SEEN["requests"] += 1
    SEEN["sequence"].append([url, hashlib.sha256(data or b"").hexdigest()])
    SEEN["headers"].extend(str(v) for v in (headers or {}).values())
    if mode.startswith("inert"):  # the products must see the original transport and clocks
        SEEN["originals"] = SEEN["originals"] and rb.bounded_request is _fake_request \
            and R.time is REAL["time"] and base.datetime is REAL["datetime"] \
            and rb.RuntimeBudget.__init__.__kwdefaults__["clock"] is REAL["clock"]
    if "searchToken" in url:
        return _Resp({"client_id": "APP", "token": "T", "availableIndexes": ["idx"]})
    if "algolia.net" in url:
        params = json.loads(data.decode())["params"]
        hid = int(hashlib.sha256(params.encode()).hexdigest()[:6], 16) * 10
        TOPIC_OF[hid] = urllib.parse.parse_qs(params).get("query", [""])[0]
        return _Resp({"hits": [{"id": hid}]})
    if "getTopics" in url:
        ids = [int(v) for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query) if k == "topicIds[]"]
        out = []
        for i in ids:
            query = TOPIC_OF.get(i, "")
            version = query.split('"')[1] if query.count('"') >= 2 else ""
            edition = "Acrobat Pro" if "Pro" in query else "Acrobat Reader"
            if version:
                out.append({"id": i, "url": f"https://community.adobe.com/questions-9/report-{i}",
                            "title": f"{edition} crash",
                            "firstPost": {"content": f"<p>Adobe {edition} {version} crashes on launch after the update.</p>",
                                          "creationDate": "2026-11-20T00:00:00Z"}})
        return _Resp(out)
    return _Resp({}, status=404)


rb.bounded_request = _fake_request
if mode.endswith("frozen"):
    from patch_collectors import adobe_acrobat_community as ac
    stamp = "2026-12-02T06:00:00Z"
    fixed = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)

    class _Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    base.utc_now = lambda: stamp
    ac.utc_now = lambda: stamp
    ac._now = lambda: fixed
    rejection_ledger.today_utc = lambda: stamp[:10]
    rejection_ledger.datetime = _Fixed
    R.datetime = _Fixed
    import importlib
    for name in ("apply_consensus_to_records", "lib.method_routing", "lib.source_off_switch",
                 "patch_collectors.reddit_source"):  # every other module on the path that reads the wall clock
        module = importlib.import_module(name)
        if getattr(module, "datetime", None) is datetime:
            module.datetime = _Fixed
    frozen = lambda: 1000.0  # noqa: E731
    time.monotonic = frozen
    rb.RuntimeBudget.__init__.__kwdefaults__["clock"] = frozen
    REAL["clock"] = frozen
argv = ["--write", "--since", "2026-10-01", "--max-pages", "1", "--product-id", "adobe-acrobat-pro",
        "--product-id", "adobe-acrobat-reader"]
rc = 1
try:
    rc = R.main(argv)
finally:
    with open(report, "w", encoding="utf-8") as handle:
        json.dump({"requests": SEEN["requests"], "connects": len(CONNECTS), "headers": SEEN["headers"],
                   "originals": SEEN["originals"], "sessions": SEEN["sessions"], "sleeps": SEEN["sleeps"],
                   "sequence": SEEN["sequence"]}, handle)
sys.exit(rc)
'''.replace("#<yaml memo>\n", YAML_MEMO)

# A replay child with one planted fault, after the real harness arms the replay. Runs from the clone.
WRAPPER = r'''
import socket, sys
from pathlib import Path

scripts = Path.cwd() / "auxsays" / "scripts"
sys.path.insert(0, str(scripts))
#<yaml memo>
import lockbox_replay as lr
from lib import lockbox_capture as lc

fault = sys.argv[1]
real_start = lc.start
if fault == "harnesscrash":  # the harness itself fails (as a git or import failure would) before the runner
    def _broken(*args, **kwargs):
        raise RuntimeError("harness failure")
    lc.versions_of = _broken
if fault == "harnessexit":  # the harness exits before its version check, with nothing on stderr
    def _exit(*args, **kwargs):
        raise SystemExit(3)
    lc.versions_of = _exit
if fault == "runnercrash":  # the versions match, then the runner itself raises
    import types
    _runner = types.ModuleType("run_patch_evidence_collection")

    def _runner_main(argv):
        raise RuntimeError("runner failure")
    _runner.main = _runner_main
    sys.modules["run_patch_evidence_collection"] = _runner


def start(env, runner):
    if fault == "budgetclock":  # a random clock under the budget: only the recording may decide what it reads
        import random
        from patch_collectors import runtime_budget as rb
        rng, now = random.SystemRandom(), [1000.0]

        def jittery():
            now[0] += 1 + rng.random() * 50
            return now[0]
        rb.RuntimeBudget.__init__.__kwdefaults__["clock"] = jittery
    session = real_start(env, runner)
    if fault == "unfrozen":  # leave the base module's wall clock real
        import datetime as _d
        from patch_collectors import base
        base.datetime = _d.datetime
    if fault == "sleeptrap":  # a real wait of a pause's length inside the replay fails the run it is in
        import time as _t
        _short = _t.sleep

        def _trap(seconds):
            if seconds >= 30:
                raise RuntimeError("a replay waited")
            _short(seconds)
        _t.sleep = _trap
    if fault == "network":  # code that reaches for the network and swallows the failure
        try:
            socket.create_connection(("203.0.113.9", 443), timeout=1)
        except Exception:
            pass
    return session


lc.start = start
args = sys.argv[2:]
sys.exit(lr.harness(Path(args[args.index("--recording") + 1]), Path(args[args.index("--status") + 1])))
'''.replace("#<yaml memo>\n", YAML_MEMO)

# The whole replay step (lockbox_replay.replay, as do_replay calls it) in a child process of its own, so
# several can run at once. Its settings come from its environment, set by replay_child.
REPLAYER = r'''
import json, sys
from pathlib import Path

scripts, spec_path = sys.argv[1:3]
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
import lockbox_replay as lr

spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
lines = []
fields = lr.replay(Path(spec["recording"]), Path(spec["scratch"]), Path(spec["root"]), harness_cmd=spec["harness"],
                   keep=spec["keep"], out=lines.append, budget_seconds=spec["budget"],
                   stagger_seconds=spec["stagger"])
Path(spec["result"]).write_text(json.dumps({"fields": fields, "lines": lines}), encoding="utf-8")
'''


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail[:600]}]" if detail else ""))


def section(title: str) -> None:
    print("=" * 92)
    print(title)
    print("=" * 92)


# --------------------------------------------------------------------------------------------- tree
def _git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def git(root: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "-c", "user.name=test",
         "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
         "-c", f"safe.directory={root.as_posix()}", "-C", str(root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_git_env(), timeout=300)
    if out.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {out.stderr[-300:]}")
    return out.stdout


def strip_hooks(source: str) -> tuple[str, int]:
    """The runner without its capture hooks: the import, the start call and its comment, and each
    `if capture is not None:` block. Returns the text and how many pieces were removed."""
    lines, out, removed, i = source.split("\n"), [], 0, 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped == "from lib import lockbox_capture  # noqa: E402":
            removed, i = removed + 1, i + 1
            continue
        if stripped.startswith("# CAPTURE (lib/lockbox_capture.py)"):
            removed, i = removed + 1, i + 3  # two comment lines and the start call
            continue
        if stripped == "if capture is not None:":
            removed, i = removed + 1, i + 2
            continue
        out.append(line)
        i += 1
    return "\n".join(out), removed


PROBE_HOOKS = 10


def strip_probe(source: str) -> tuple[str, int]:
    """The Acrobat collector with every `# probe-telemetry` line replaced by `pass` at the same indent."""
    out, n = [], 0
    for line in source.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if body.rstrip().endswith("# probe-telemetry"):
            out.append(body[: len(body) - len(body.lstrip())] + "pass\n")
            n += 1
        else:
            out.append(line)
    return "".join(out), n


def build_tree(root: Path) -> Path:
    from patch_collectors import base  # noqa: PLC0415
    from lib import rejection_ledger  # noqa: PLC0415

    aux = root / "auxsays"
    skip = shutil.ignore_patterns("__pycache__", "tests", "node_modules")
    shutil.copytree(_SCRIPTS, aux / "scripts", ignore=skip)
    shutil.copytree(_REPO / "auxsays" / "_data", aux / "_data", ignore=skip)
    shutil.copyfile(_REPO / "auxsays" / "_config.yml", aux / "_config.yml")
    src_records = _REPO / "auxsays" / "updates" / "generated"
    dst_records = aux / "updates" / "generated"
    dst_records.mkdir(parents=True)
    kept: set[tuple[str, str]] = set()
    for pid in (PRO, READER):
        mine = sorted((n for n in os.listdir(src_records) if f"-{pid}-" in n and n.endswith(".md")), reverse=True)
        for name in mine[:KEEP_RECORDS]:
            shutil.copyfile(src_records / name, dst_records / name)
            data, _body = base.load_front_matter_and_body(dst_records / name)
            kept.add((pid, str(data.get("update_version") or "").strip()))

    def keep(row: dict) -> bool:
        return (str(row.get("product_id") or ""), str(row.get("update_version") or "").strip()) in kept

    data = aux / "_data"
    evidence = yaml.safe_load((data / "consensus_evidence.yml").read_text(encoding="utf-8"))
    base.write_evidence_file([r for r in evidence["evidence"] if isinstance(r, dict) and keep(r)],
                             data / "consensus_evidence.yml")
    health = yaml.safe_load((data / "evidence_method_health.yml").read_text(encoding="utf-8"))
    base.write_method_health_file([r for r in health["methods"] if isinstance(r, dict) and keep(r)],
                                  data / "evidence_method_health.yml")
    ledger = data / "rejection_ledger.yml"
    rows = yaml.safe_load(ledger.read_text(encoding="utf-8"))["rejections"]
    ledger.write_text(rejection_ledger.dump([r for r in rows if isinstance(r, dict) and keep(r)]), encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    # The same tree with the runner as it was before the hooks, on its own branch.
    runner = aux / "scripts" / "run_patch_evidence_collection.py"
    source = ps.source_of("run_patch_evidence_collection.py")  # the copy above is this file, byte for byte
    text, removed = strip_hooks(source)
    git(root, "checkout", "-q", "-b", "nohooks")
    runner.write_bytes(text.encode("utf-8"))
    git(root, "commit", "-qam", "no hooks")
    git(root, "checkout", "-q", "main")
    # The same tree with the Acrobat collector's zero-request probe stripped, on a branch of its own.
    collector = aux / "scripts" / "patch_collectors" / "adobe_acrobat_community.py"
    probe_free, hooks = strip_probe(ps.source_of("patch_collectors/adobe_acrobat_community.py"))
    git(root, "checkout", "-q", "-b", "noprobe")
    collector.write_bytes(probe_free.encode("utf-8"))
    git(root, "commit", "-qam", "no probe")
    git(root, "checkout", "-q", "main")
    check(f"S2 the probe-free collector differs from the collector only by its {PROBE_HOOKS} probe lines",
          hooks == PROBE_HOOKS and not any(line.rstrip().endswith("# probe-telemetry")
                                           for line in probe_free.splitlines()), str(hooks))
    check("S1 the hook-free runner differs from the runner only by its 5 hook pieces, and names no capture",
          removed == 5 and "capture" not in text and text != source, str(removed))
    return aux


def reset(root: Path, branch: str = "main") -> None:
    git(root, "checkout", "-q", "-f", branch)
    git(root, "reset", "-q", "--hard", "HEAD")
    git(root, "clean", "-qfdx")


def clone_tree(root: Path, dest: Path, branch: str) -> Path:
    """A local clone of the scratch repository with `branch` checked out: the committed tree, as `reset`
    leaves it, in a checkout of its own."""
    git(dest.parent, "clone", "-q", "-b", branch, str(root), str(dest))
    return dest


class Run:
    def __init__(self, proc: subprocess.CompletedProcess, report: dict, bundle: list) -> None:
        self.rc, self.report, self.bundle = proc.returncode, report, bundle
        self.stdout, self.stderr = proc.stdout, proc.stderr


def run(work: Path, root: Path, mode: str, capture: str | None = None) -> Run:
    work.mkdir(parents=True, exist_ok=True)  # one directory per run, so runs can go side by side
    driver = work / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    report = work / "report.json"
    report.unlink(missing_ok=True)
    env = dict(os.environ)
    for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_ENV", lc.CAPTURE_ENV):
        env.pop(name, None)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0", AUXSAYS_ENABLE_ACROBAT_CONSENSUS="true")
    if capture is not None:
        env[lc.CAPTURE_ENV] = capture
    proc = subprocess.run([sys.executable, str(driver), str(root / "auxsays" / "scripts"), mode, str(report)],
                          capture_output=True, env=env, cwd=str(root), timeout=900)
    data = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {}
    return Run(proc, data, lc.bundle_of(root, proc.returncode, proc.stdout, proc.stderr))


def do_replay(work: Path, root: Path, recording: Path, *, fault: str | None = None, keep: bool = True,
              started: str | None = "now", budget: float = lr.DEFAULT_BUDGET_SECONDS,
              stagger: float = lr.DEFAULT_STAGGER_SECONDS) -> tuple[dict, list[str], str]:
    lines: list[str] = []
    summary = work / "summary.md"
    summary.write_text("", encoding="utf-8")
    old = {k: os.environ.get(k) for k in ("GITHUB_STEP_SUMMARY", lr.JOB_STARTED_ENV)}
    os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
    if started is None:
        os.environ.pop(lr.JOB_STARTED_ENV, None)
    else:
        os.environ[lr.JOB_STARTED_ENV] = str(int(time.time())) if started == "now" else started
    harness = None
    if fault:
        wrapper = work / "wrapper.py"
        wrapper.write_text(WRAPPER, encoding="utf-8")
        harness = [sys.executable, str(wrapper), fault]
    scratch = work / "replay-scratch"
    try:
        fields = lr.replay(recording, scratch, root, harness_cmd=harness, keep=keep, out=lines.append,
                           budget_seconds=budget, stagger_seconds=stagger)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    shutil.rmtree(scratch, ignore_errors=True)
    return fields, lines, summary.read_text(encoding="utf-8")


def replay_child(work: Path, root: Path, recording: Path, *, fault: str | None = None, keep: bool = True,
                 stagger: float = lr.DEFAULT_STAGGER_SECONDS) -> tuple[dict, list[str], str]:
    """do_replay (job started now, default budget) in a child process of its own, in its own directory."""
    work.mkdir(parents=True)
    summary = work / "summary.md"
    summary.write_text("", encoding="utf-8")
    env = dict(os.environ)
    env.update(GITHUB_STEP_SUMMARY=str(summary), PYTHONDONTWRITEBYTECODE="1")
    env[lr.JOB_STARTED_ENV] = str(int(time.time()))
    if fault:
        wrapper = work / "wrapper.py"
        wrapper.write_text(WRAPPER, encoding="utf-8")
    scratch, result = work / "replay-scratch", work / "result.json"
    spec = {"recording": str(recording), "scratch": str(scratch), "root": str(root), "keep": keep,
            "harness": [sys.executable, str(work / "wrapper.py"), fault] if fault else None,
            "budget": lr.DEFAULT_BUDGET_SECONDS, "stagger": stagger, "result": str(result)}
    (work / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    (work / "replayer.py").write_text(REPLAYER, encoding="utf-8")
    proc = subprocess.run([sys.executable, str(work / "replayer.py"), str(_SCRIPTS), str(work / "spec.json")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                          cwd=str(work), timeout=900)
    shutil.rmtree(scratch, ignore_errors=True)
    if not result.is_file():  # a crash of the step itself, as an exception from do_replay would be
        raise RuntimeError(f"replay child failed: rc={proc.returncode} {proc.stderr[-600:]}")
    data = json.loads(result.read_text(encoding="utf-8"))
    return data["fields"], data["lines"], summary.read_text(encoding="utf-8")


def collection_runs(work: Path, root: Path, pool: concurrent.futures.Executor) -> tuple[dict, str]:
    """Start the six collection runs I and R compare, side by side. Each starts from the committed tree in
    a checkout of its own -- what `reset` gave each when they ran one after another -- and `rec`, whose
    recording the replays use, runs in `root` itself. Returns the futures and the HEAD the runs start at."""
    reset(root, "main")
    head = git(root, "rev-parse", "HEAD").strip()
    plan = {  # name: (branch, mode, capture setting); the longest-needed first
        "rec": ("main", "record", str(work / "capture")),
        "control": ("nohooks", "inert_frozen", None),
        "unset": ("main", "inert_frozen", None),
        "blank": ("main", "inert_frozen", ""),
        "blank3": ("main", "inert_frozen", "   "),
        "rec_frozen": ("main", "record_frozen", str(work / "capture-frozen")),
        "noprobe": ("noprobe", "inert_frozen", None),
    }
    trees = {"rec": root}
    for i, name in enumerate(n for n in plan if n != "rec"):
        trees[name] = clone_tree(root, work / f"rep{i + 1}", plan[name][0])
    return {name: pool.submit(run, work / f"run-{name}", trees[name], mode, capture)
            for name, (_branch, mode, capture) in plan.items()}, head


def start_replays(work: Path, root: Path, capture: Path, pool: concurrent.futures.Executor) -> dict:
    """Start every full replay the R, N, M, W and H1-H3 checks read, side by side. R7-R12 read one replay,
    run as the step runs on CI (keep=False) on a copy of the recording: R7-R10 check what it printed, R12
    that it deleted the copy. A replay never writes to the recording it reads, so the others share
    `capture` (keep=True); M1's copy lacks the last response."""
    copies = {}
    for name in ("capture-copy", "capture-miss"):
        copies[name] = work / name
        if capture.is_dir():  # without one, every replay says "no complete recording" and its check fails
            shutil.copytree(capture, copies[name])
        else:
            copies[name].mkdir()
    responses = copies["capture-miss"] / lc.RESPONSES
    if responses.is_file():
        entries = json.loads(responses.read_text(encoding="utf-8"))
        responses.write_text(json.dumps(entries[:-1]), encoding="utf-8")
    plan = {"R7": (copies["capture-copy"], None, False), "N1": (capture, "unfrozen", True),
            "N3": (capture, "budgetclock", True), "N4": (capture, "sleeptrap", True),
            "M1": (copies["capture-miss"], None, False),
            "W1": (capture, "network", True), "H1": (capture, "harnesscrash", True),
            "H2": (capture, "runnercrash", True), "H3": (capture, "harnessexit", True)}
    # N1 (the planted clock) and R7 (the step as CI runs it) keep the production stagger between A1 and A2;
    # the other verdicts do not depend on it, so they run without one and the suite stays short.
    return {name: pool.submit(replay_child, work / f"replay-{name}", root, recording, fault=fault, keep=keep_it,
                              stagger=lr.DEFAULT_STAGGER_SECONDS if name in ("N1", "R7") else 0.0)
            for name, (recording, fault, keep_it) in plan.items()}


def allowed(lines: list[str]) -> bool:
    return bool(lines) and all(any(p.match(line) for p in ALLOWED) for line in lines)


# --------------------------------------------------------------------------------------------- checks
def inert_checks(runs: dict) -> Run:
    section("I  with the capture setting unset, the run is the run without the hooks")
    control = runs["control"].result()  # the hook-free runner (branch nohooks)
    unset = runs["unset"].result()
    check("I1 the hook-free control collects: exit 0, Acrobat requests sent, its files changed",
          control.rc == 0 and control.report.get("requests", 0) > 0 and dict(control.bundle)["diff"] != b"",
          f"rc={control.rc} {control.report} {control.stderr[-300:]!r}")
    verdict = lc.compare_bundles(control.bundle, unset.bundle)
    check("I2 unset: exit code, stdout, stderr, binary diff and untracked files are byte-identical to the "
          "hook-free runner", verdict == "identical", verdict)
    check("I3 unset: every request went to the original transport, with the original clocks", unset.report.get(
        "originals") is True and unset.report.get("sessions") == 0
        and unset.report.get("requests") == control.report.get("requests"), str(unset.report))
    for name, value in (("blank", ""), ("blank3", "   ")):
        blank = runs[name].result()
        check(f"I4 a blank setting ({value!r}) is off too: byte-identical, originals seen, no session started",
              lc.compare_bundles(control.bundle, blank.bundle) == "identical" and blank.report.get("originals") is True
              and blank.report.get("sessions") == 0,
              f"{lc.compare_bundles(control.bundle, blank.bundle)} {blank.report}")
    check("I5 the network was never reached", control.report.get("connects") == 0 == unset.report.get("connects"))
    return control


def _coverage_lines(stderr: bytes) -> dict[str, dict]:
    out = {}
    for line in stderr.decode("utf-8", errors="replace").splitlines():
        if '"event": "acrobat_coverage"' in line and "[auxsays:runtime] " in line:
            event = json.loads(line.split("[auxsays:runtime] ", 1)[1])
            out[event.get("product_id")] = event
    return out


def probe_checks(runs: dict) -> None:
    section("Z  the Acrobat zero-request probe adds no request")
    probed, stripped = runs["unset"].result(), runs["noprobe"].result()
    same_files = [part for part in probed.bundle if part[0] != "stderr"] == \
        [part for part in stripped.bundle if part[0] != "stderr"]
    check("Z1 without the probe lines the run sends the same requests (URL, body, order), exits the same, prints "
          "the same summary and writes the same files",
          stripped.rc == probed.rc == 0 and probed.report.get("sequence") == stripped.report.get("sequence")
          and len(probed.report.get("sequence") or []) == probed.report.get("requests", 0) > 0 and same_files,
          f"{probed.report.get('requests')} vs {stripped.report.get('requests')} files={same_files}")
    on, off = _coverage_lines(probed.stderr), _coverage_lines(stripped.stderr)
    check("Z2 the probed run states the probe on both editions' coverage lines (one per record attempted); the "
          "stripped run on neither",
          set(on) == set(off) == {PRO, READER}
          and all(e.get("probe_records") == e.get("records_attempted") > 0 for e in on.values())
          and all("probe_records" not in e for e in off.values()),
          str({p: (e.get("probe_records"), e.get("records_attempted")) for p, e in on.items()}))


def record_checks(work: Path, root: Path, control: Run, runs: dict, head: str, status_before: str,
                  replays: dict) -> Path:
    """`status_before` is the checkout's status after the recording run and before any replay started."""
    section("R  record once, replay twice")
    frozen_dir = work / "capture-frozen"
    rec_frozen = runs["rec_frozen"].result()
    verdict = lc.compare_bundles(control.bundle, rec_frozen.bundle)
    check("R1 recording changes nothing the run writes or prints (byte-identical to the hook-free run)",
          verdict == "identical" and (frozen_dir / lc.COMPLETE_MARKER).is_file(), verdict)
    capture = work / "capture"
    rec = runs["rec"].result()  # ran in `root`, from the committed tree at `head`
    meta, entries = lc.load_recording(capture) if (capture / lc.COMPLETE_MARKER).is_file() else ({}, [])
    check("R2 a recording run exits 0 and completes its recording: responses, both products, the baseline",
          rec.rc == 0 and len(entries) == rec.report.get("requests") > 0 and meta.get("products") == [PRO, READER]
          and meta.get("head") == head and (capture / lc.BASELINE_DIFF).is_file(),
          f"rc={rec.rc} {len(entries)} {rec.report.get('requests')} {rec.stderr[-400:]!r}")
    tapes = meta.get("clocks") or {}
    sleeps = rec.report.get("sleeps") or []
    check("R13 the recorded run paused 60 s between consecutive Acrobat records (5 requests each), Reader's "
          "first included, and not after the last", sleeps == [60.0] * (rec.report.get("requests", 0) // 5 - 1)
          and len(sleeps) > 1, f"{sleeps} {rec.report.get('requests')}")
    check("R3 ...with the wall and monotonic clock values the products read, and a non-empty fidelity "
          "reference", all(tapes.get(k, {}).get("window") for k in ("wall", "mono"))
          and (capture / lc.SURFACE_DIFF).stat().st_size > 0 if meta else False, str({k: {p: len(v) for p, v in t.items()}
                                                                                       for k, t in tapes.items()}))
    blob = b"".join(p.read_bytes() for p in capture.rglob("*") if p.is_file())
    answered = {v for e in entries for v in (e.get("headers") or {}).values()}  # a response may repeat one
    secrets = sorted({h for h in rec.report.get("headers", []) if len(h) >= 8 and h not in answered})
    leaked = [h for h in secrets if h.encode() in blob]
    stored = {k for e in entries for k in (e.get("headers") or {})}
    check("R4 request headers are never stored (none of the header values sent appears in the recording)",
          bool(secrets) and not leaked, str(leaked[:3]))
    check("R5 of the response headers only Content-Type and Retry-After are kept (a cookie is not)",
          stored <= {"Content-Type", "Retry-After"} and b"zq-cookie-canary" not in blob, str(stored))
    check("R6 settings that look like credentials never travel with a recording",
          not any(p in k for k in meta.get("settings", {}) for p in ("KEY", "TOKEN", "SECRET"))
          and meta.get("settings", {}).get("AUXSAYS_ENABLE_ACROBAT_CONSENSUS") == "true", str(meta.get("settings")))
    fields, lines, summary = replays["R7"].result()
    check("R7 replaying twice: Gate D identical, fidelity identical, the locked build not run",
          "Gate D: identical" in lines and "Fidelity: identical" in lines
          and "S5: not run (no locked module)" in lines and fields["gate_d"] == "identical", str(lines))
    check("R8 every printed line is an allowed status or a timing", allowed(lines), str(lines))
    check("R9 one machine-readable summary line per run", len(summary.splitlines()) == 1
          and bool(SUMMARY.match(summary.strip())) and "gate_d=identical fidelity=identical" in summary, summary)
    check("R10 the summary carries the window facts from the replayed run (Level-2/3 rows, cap stop, errors)",
          all(fields[k].isdigit() for k in ("level2_fresh", "level3_fresh", "record_cap_stop", "method_error")),
          str(fields))
    for future in replays.values():  # every replay has run against this checkout before it is looked at
        future.result()
    check("R11 the checkout is untouched by the replay (HEAD and status)", git(root, "rev-parse", "HEAD").strip()
          == head and git(root, "status", "--porcelain", "--untracked-files=all") == status_before)
    keep = work / "capture-copy"  # the copy R7's replay ran on, as the step runs: keep=False
    check("R12 the step deletes the recording when it is done", not keep.exists())
    return capture


def fault_checks(replays: dict) -> None:
    section("N  a planted nondeterminism / M  a replay miss / W  a network attempt")
    fields, lines, _ = replays["N1"].result()  # fault "unfrozen"
    differs = [line for line in lines if line.startswith("Gate D: DIFFERS ")]
    check("N1 one clock left unfrozen: `Gate D: DIFFERS <path> <offset>` and INVALID",
          len(differs) == 1 and re.match(r"^Gate D: DIFFERS \S+ \d+$", differs[0]) is not None
          and "INVALID" in lines and fields["gate_d"] == "invalid", str(lines))
    check("N2 ...and every line printed is still an allowed one", allowed(lines), str(lines))
    fields, lines, _ = replays["N3"].result()  # fault "budgetclock"
    check("N3 the budget's own clock is served from the recording: a random clock under it changes nothing",
          "Gate D: identical" in lines and "Fidelity: identical" in lines and fields["gate_d"] == "identical",
          str(lines))
    fields, lines, _ = replays["N4"].result()  # fault "sleeptrap"
    check("N4 the pauses between Acrobat records are not waited out in a replay: with a real wait made to fail "
          "the run, Gate D and fidelity are still identical", "Gate D: identical" in lines
          and "Fidelity: identical" in lines and fields["gate_d"] == "identical", str(lines))
    fields, lines, _ = replays["M1"].result()  # the recording without its last response (start_replays)
    check("M1 a request the recording does not hold: replay_miss, TRUNCATED, no Gate D verdict",
          "TRUNCATED replay_miss" in lines and fields["gate_d"] == "truncated"
          and not any(line.startswith("Gate D:") for line in lines), str(lines))
    fields, lines, _ = replays["W1"].result()  # fault "network"
    check("W1 a network attempt in a replay, even one the code swallows: INVALID",
          "INVALID network attempt in replay" in lines and fields["gate_d"] == "invalid", str(lines))
    probe = subprocess.run([sys.executable, "-c", W2_PROBE, str(_SCRIPTS)], capture_output=True, text=True,
                           timeout=120)
    check("W2 every connect, send and name-lookup entry point raises in a replay, and never as an OSError",
          probe.stdout.strip() == ",".join(["raised"] * len(W2_CALLS)) + f" {len(W2_CALLS)}",
          probe.stdout + probe.stderr[-300:])


def harness_checks(work: Path, root: Path, capture: Path, replays: dict) -> None:
    section("H  a broken harness, the child's git config, errors around the step")
    for label, text in (  # faults harnesscrash, runnercrash, harnessexit (start_replays)
            ("H1", "a replay child that crashes before the runner"),
            ("H2", "a replay child whose runner raises"),
            ("H3", "a replay child that exits before its version check, silently")):
        fields, lines, summary = replays[label].result()
        check(f"{label} {text} is a harness error: INVALID, no Gate D verdict, never a difference or a pass",
              "INVALID harness error" in lines and fields["gate_d"] == "invalid"
              and fields["reason"] == "harness_error" and not any(line.startswith("Gate D:") for line in lines)
              and allowed(lines) and bool(SUMMARY.match(summary.strip())), str(lines))
    family = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.longpaths", "GIT_CONFIG_VALUE_0": "true"}
    old = {k: os.environ.get(k) for k in family}
    os.environ.update(family)
    try:
        env = lr.child_env({})
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    probe = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], env=env, capture_output=True, text=True,
                           timeout=60)
    check("H4 env-scoped git config never reaches the replay child half-filtered: git still works there",
          not any(k in env for k in family) and probe.returncode == 0, f"{sorted(k for k in env if k.startswith('GIT_'))} {probe.stderr[-200:]}")
    gone = work / "capture-for-error"
    shutil.copytree(capture, gone)
    summary_file = work / "summary-error.md"
    summary_file.write_text("", encoding="utf-8")
    saved_top, saved_env = lc.git_toplevel, {k: os.environ.get(k) for k in ("GITHUB_STEP_SUMMARY", lr.JOB_STARTED_ENV)}

    def _no_toplevel(path):
        raise RuntimeError("no checkout")
    lc.git_toplevel = _no_toplevel
    os.environ["GITHUB_STEP_SUMMARY"] = str(summary_file)
    os.environ[lr.JOB_STARTED_ENV] = str(int(time.time()))
    buffer = io.StringIO()
    crashed = ""
    try:
        with contextlib.redirect_stdout(buffer):
            lr.main(["--recording", str(gone), "--scratch", str(work / "replay-scratch-error")])
    except Exception as exc:  # noqa: BLE001 -- a crash here is the failure being checked
        crashed = type(exc).__name__
    finally:
        lc.git_toplevel = saved_top
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    printed = buffer.getvalue().splitlines()
    check("H5 a failure to locate the checkout still ends with one summary line and the recording deleted",
          not crashed and bool(SUMMARY.match(summary_file.read_text(encoding="utf-8").strip()))
          and "reason=error_runtimeerror" in summary_file.read_text(encoding="utf-8")
          and printed[:1] == ["skip: replay error (runtimeerror)"]
          and not gone.exists() and allowed(printed),
          f"{crashed} {printed} {summary_file.read_text(encoding='utf-8')!r} exists={gone.exists()}")
    timeouts: list = []
    saved_git = lr._git

    def _slow_git(*args, **kwargs):
        timeouts.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired("git", kwargs.get("timeout") or 0)
    lr._git = _slow_git
    try:
        fields, lines, _ = do_replay(work, root, capture, budget=30)
    finally:
        lr._git = saved_git
    check("H6 the clone's git calls are bounded by what is left of the replay budget (a hung clone is a skip)",
          bool(timeouts) and all(t is not None and 0 < t <= 30 for t in timeouts)
          and fields["reason"] == "time_budget" and allowed(lines), f"{timeouts} {lines}")
    spans: dict = {}
    clones: dict = {}
    saved_harness, saved_clone = lr.run_harness, lr.make_clone

    def _timed_clone(workspace, recording, meta, dest, timeout):
        saved_clone(workspace, recording, meta, dest, timeout)
        clones[dest.name] = time.monotonic()

    def _timed_harness(recording, meta, dest, timeout, harness_cmd=None):
        began = time.monotonic()
        time.sleep(1.5)
        spans[dest.name] = (began, time.monotonic(), timeout, dest.is_dir())
        return {"bundle": {}, "surface": {}, "status": {"missing": 1}, "seconds": 1.5, "stdout": b"", "stderr": b""}
    lr.run_harness, lr.make_clone = _timed_harness, _timed_clone
    try:
        fields, lines, _ = do_replay(work, root, capture, stagger=1.0)
    finally:
        lr.run_harness, lr.make_clone = saved_harness, saved_clone
    a1, a2 = spans.get("a1"), spans.get("a2")
    offset = (a2[0] - a1[0]) if a1 and a2 else -1.0
    check("H7 both clones are made before either run starts, then A1 and A2 overlap against one deadline, A2's "
          "run starting the stagger after A1's (well over a minute by default), and report in order",
          bool(a1 and a2) and sorted(clones) == ["a1", "a2"] and a1[3] and a2[3]
          and max(clones.values()) <= a1[0] and max(a1[0], a2[0]) < min(a1[1], a2[1]) and 1.0 <= offset < 1.4
          and abs((a1[2] - a2[2]) - offset) < 0.1 and a1[2] <= lr.DEFAULT_BUDGET_SECONDS
          and lr.DEFAULT_STAGGER_SECONDS >= 90
          and [line for line in lines if line.startswith("A")] == ["A1 seconds: 1.5", "A2 seconds: 1.5"]
          and allowed(lines), f"offset={offset} {spans} {clones} {lines}")


W2_CALLS = (
    "socket.create_connection(('203.0.113.9', 443))",
    "urllib.request.urlopen('http://203.0.113.9/')",
    "socket.getaddrinfo('example.invalid', 443)",
    "socket.gethostbyname('example.invalid')",
    "socket.gethostbyname_ex('example.invalid')",
    "socket.gethostbyaddr('203.0.113.9')",
    "socket.getnameinfo(('203.0.113.9', 443), 0)",
    "socket.socket().connect(('203.0.113.9', 443))",
    "socket.socket().connect_ex(('203.0.113.9', 443))",
    "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('203.0.113.9', 53))",
    "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendmsg([b'x'], [], 0, ('203.0.113.9', 53))",
)
# Every entry point must be replaced BEFORE any is called, so a missing one is reported without ever
# reaching the network.
W2_PROBE = r"""
import socket, sys, urllib.request
sys.path.insert(0, sys.argv[1])
import lockbox_replay as lr
ENTRY = [(socket, "create_connection"), (urllib.request, "urlopen"), (socket, "getaddrinfo"),
         (socket, "gethostbyname"), (socket, "gethostbyname_ex"), (socket, "gethostbyaddr"),
         (socket, "getnameinfo"), (socket.socket, "connect"), (socket.socket, "connect_ex"),
         (socket.socket, "sendto"), (socket.socket, "sendmsg")]
before = [getattr(owner, name, None) for owner, name in ENTRY]
a = lr.install_network_block()
left = [name for (owner, name), old in zip(ENTRY, before) if getattr(owner, name, None) is old]
if left:
    print("unpatched:" + ",".join(left))
    sys.exit(0)
out = []
for call in CALLS:
    try:
        eval(call)
        out.append("open")
    except lr.ReplayNetworkBlocked as e:
        out.append("raised" if not isinstance(e, OSError) else "oserror")
print(",".join(out), len(a))
""".replace("CALLS", repr(W2_CALLS))


def skip_checks(work: Path, root: Path, capture: Path) -> None:
    section("J  when the step skips itself")
    over = str(int(time.time()) - 270 * 60 - 5)
    fields, lines, summary = do_replay(work, root, capture, started=over)
    check("J1 past 270 job minutes: skipped before any clone, one summary line",
          lines[0] == "skip: job has used 270 minutes" and fields["reason"] == "job_minutes"
          and not (work / "replay-scratch").exists() and bool(SUMMARY.match(summary.strip())), str(lines))
    under = str(int(time.time()) - 269 * 60)
    fields, lines, _ = do_replay(work, root, work / "no-such-recording", started=under)
    check("J2 at 269 minutes it goes on (and without a complete recording says so)",
          lines[0] == "skip: no complete recording" and fields["reason"] == "no_recording", str(lines))
    fields, lines, _ = do_replay(work, root, capture, started=None)
    check("J3 without a job start time it does not run", lines[0] == "skip: job start time unknown", str(lines))
    gone = work / "capture-abandoned"
    gone.mkdir()
    (gone / "abandoned").write_text("products_not_adjacent\n", encoding="utf-8")
    fields, lines, _ = do_replay(work, root, gone, keep=False)
    check("J4 an abandoned recording is a skip that names only its reason code",
          lines[0] == "skip: recording abandoned (products_not_adjacent)" and allowed(lines), str(lines))


def _run_text(step: dict) -> str:
    """The step's shell with comments removed (quote-aware enough for these one-line commands)."""
    out = []
    for line in str(step.get("run") or "").splitlines():
        if line.lstrip().startswith("#"):
            continue
        out.append(line)
    return "\n".join(out)


def workflow_checks() -> None:
    section("L  the collect job and every scheduled workflow")
    doc = yaml.safe_load((_WORKFLOWS / COLLECT_WF).read_text(encoding="utf-8"))
    job = doc["jobs"]["collect"]
    steps = [s for s in job["steps"] if isinstance(s, dict)]
    check("L1 the collect job's cap is 314 minutes", job.get("timeout-minutes") == 314, str(job.get("timeout-minutes")))
    replays = [i for i, s in enumerate(steps) if "lockbox_replay.py" in _run_text(s)]
    check("L2 exactly one step runs the replay", len(replays) == 1, str(replays))
    if len(replays) != 1:
        return
    i = replays[0]
    step = steps[i]
    ids = [s.get("id") for s in steps]
    names = [s.get("name") for s in steps]
    check("L3 it runs after the writeback and the run summary, and before the final gate",
          ids.index("writeback") < i and names.index("Run summary (pipeline stages)") < i
          < names.index("Fail the run when a fail-soft step failed"), str(i))
    check("L4 it is report-only: continue-on-error, never failing the run", step.get("continue-on-error") is True)
    cap = step.get("timeout-minutes")
    check("L5 it is capped at 35 minutes: the replay budget plus five, and a step started at the 270-minute skip "
          "still ends at least five minutes before the job's cap",
          cap == 35 and lr.DEFAULT_BUDGET_SECONDS + 300 <= cap * 60
          and 270 + cap <= float(job.get("timeout-minutes") or 0) - 5,
          f"cap={cap} budget={lr.DEFAULT_BUDGET_SECONDS} job={job.get('timeout-minutes')}")
    run_text = _run_text(step)
    check("L6 it skips itself past 270 job minutes, timed from the job's first step",
          "--max-job-minutes 270" in run_text and steps[0].get("run", "").strip()
          == 'echo "REPLAY_JOB_STARTED_EPOCH=$(date +%s)" >> "$GITHUB_ENV"', run_text)
    cond = str(step.get("if") or "")
    check("L7 it runs only on routine cycles whose collect step succeeded, and never on a cancelled run",
          ROUTINE in cond and "steps.collect.outcome == 'success'" in cond
          and "!cancelled()" in cond and "always()" not in cond, cond)
    check("L8 its environment is the recording directory under the runner's temp area and nothing else",
          step.get("env") == {lc.CAPTURE_ENV: "${{ runner.temp }}/lockbox-capture"}
          and "secrets." not in json.dumps(step), str(step.get("env")))
    collect = next(s for s in steps if s.get("id") == "collect")
    check("L9 the collect step records only on routine cycles, under the runner's temp area",
          (collect.get("env") or {}).get(lc.CAPTURE_ENV)
          == "${{ " + ROUTINE + " && format('{0}/lockbox-capture', runner.temp) || '' }}",
          str((collect.get("env") or {}).get(lc.CAPTURE_ENV)))
    text = (_WORKFLOWS / COLLECT_WF).read_text(encoding="utf-8")
    check("L10 the recording directory is named only by those two steps",
          text.count("lockbox-capture") == 2 and "lockbox-replay" in run_text, str(text.count("lockbox-capture")))
    stores = []
    scheduled = []
    for path in sorted(_WORKFLOWS.glob("*.y*ml")):
        wf = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        on = wf.get("on", wf.get(True)) or {}
        if isinstance(on, dict) and "schedule" in on:
            scheduled.append(path)
        for jname, j in (wf.get("jobs") or {}).items():
            for s in (j or {}).get("steps") or []:
                uses = str((s or {}).get("uses") or "")
                if "upload-artifact" in uses or "actions/cache" in uses:
                    where = json.dumps((s or {}).get("with") or {})
                    if "lockbox-capture" in where or "lockbox-replay" in where or lc.CAPTURE_ENV in where \
                            or re.search(r'"\$\{\{ *runner\.temp *\}\}/?"', where):
                        stores.append(f"{path.name}:{jname}")
    check("L11 no cache or artifact step in any workflow stores a recording", not stores, str(stores))
    named = []
    for path in scheduled:
        raw = path.read_text(encoding="utf-8")
        wf = yaml.safe_load(raw) or {}
        for jname, j in (wf.get("jobs") or {}).items():
            env = (j or {}).get("environment")
            env_name = env.get("name") if isinstance(env, dict) else env
            if "lockbox" in str(env_name or "").lower():
                named.append(f"{path.name}:{jname}")
        if re.search(r"secrets\.[A-Za-z0-9_]*lockbox", raw, re.IGNORECASE):
            named.append(f"{path.name}:secret")
    check("L12 no scheduled workflow names the lockbox environment or a lockbox secret",
          bool(scheduled) and (_WORKFLOWS / COLLECT_WF) in scheduled and not named, str(named))


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="lbx_capture_"))
    try:
        workflow_checks()
        root = work / "repo"
        root.mkdir()
        section("S  setup")
        build_tree(root)
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS)
        try:
            runs, head = collection_runs(work, root, pool)
            # The replays need only the recording run: they start as soon as it is done.
            runs["rec"].result()
            status_before = git(root, "status", "--porcelain", "--untracked-files=all")
            time.sleep(1.1)  # the replays run at a later second than the recording: an unfrozen clock would show
            replays = start_replays(work, root, work / "capture", pool)
            control = inert_checks(runs)
            probe_checks(runs)
            capture = record_checks(work, root, control, runs, head, status_before, replays)
            fault_checks(replays)
            harness_checks(work, root, capture, replays)
        finally:  # nothing may still be writing under `work` when it is removed
            pool.shutdown(wait=True, cancel_futures=True)
        skip_checks(work, root, capture)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("=" * 92)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 -- a crash is a failure, never a pass
        traceback.print_exc()
        print("CRASHED: no Results line")
        sys.exit(2)
