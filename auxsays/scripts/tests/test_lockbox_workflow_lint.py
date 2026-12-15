#!/usr/bin/env python3
"""Lint for every workflow that can come near the lock-box key.

GitHub creates a missing environment, unprotected, when a workflow that references it runs, so no
workflow that names the `lockbox` environment may start on its own before the owner has created and
protected it. W1 proves that from the workflow files: only the validator and the disclosure scan name
the environment, nothing but the owner's dispatch starts either while nothing is locked (a schedule is
allowed only once something is), and every job that names it waits for `admit` and runs only when
admit found something locked, which with the trust file in this tree it does not.

W2 is where the key may be. W3 is what the keyed jobs may execute. W4 binds the validator to the
merge gate and to main's code.

Offline: reads files only.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import traceback
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
VALIDATOR = WORKFLOWS / "lockbox-validation.yml"
# The detection scan: its own rules are checked in test_lockbox_disclosure_scan.py.
SCAN = WORKFLOWS / "lockbox-disclosure-scan.yml"
SCRIPTS = ROOT / "auxsays" / "scripts"
ENV_NAME = "lockbox"
KEYED_IFS = {"needs.admit.outputs.keyed == 'true'",
             "always() && needs.admit.outputs.keyed == 'true'"}
KEY_STEPS = {("shard", "Run the governed suites with the key"),
             ("log-scan", "Scan this run's logs for the key")}
# Every validator step that may hold the key: the two above and the disclosure scan, whose own
# checks (the same rules) live in test_lockbox_disclosure_scan.py.
VALIDATOR_KEY_STEPS = KEY_STEPS | {("disclosure", "Scan the change for readable locked code")}
SECRET_RE = re.compile(r"secrets\.")
PIN_RE = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}\Z")

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def triggers(doc: dict) -> set[str]:
    on = doc.get("on", doc.get(True))  # YAML 1.1 reads a bare `on:` key as True
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    return set(on or {})


def env_of(job: dict) -> str:
    """The environment a job names, case-folded: GitHub environment names are not case-sensitive,
    so `Lockbox` and `{name: LOCKBOX}` are the lockbox environment too."""
    e = job.get("environment")
    return str(e.get("name") if isinstance(e, dict) else e or "").strip().casefold()


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def lint_reachability(doc: dict, nothing_locked: bool = True) -> list[str]:
    """Every reason a job naming the environment could run while nothing is locked. While nothing is
    locked the validator is dispatch-only: a schedule would reference the environment before the
    owner has created it."""
    errs = []
    bad = triggers(doc) - ({"workflow_dispatch"} if nothing_locked else {"workflow_dispatch", "schedule"})
    if bad:
        errs.append(f"triggers {sorted(bad)}")
    jobs = doc.get("jobs") or {}
    admit = jobs.get("admit") or {}
    if env_of(admit) or "${{ steps.admit.outputs.keyed }}" != (admit.get("outputs") or {}).get("keyed"):
        errs.append("admit must hold no environment and export its admit step's keyed output")
    if not any(s.get("id") == "admit" and "lockbox_validation.py admit" in str(s.get("run"))
               for s in admit.get("steps") or []):
        errs.append("admit's keyed output must come from lockbox_validation.py admit")
    for name, job in jobs.items():
        if env_of(job) != ENV_NAME:
            continue
        needs = job.get("needs")
        needs = [needs] if isinstance(needs, str) else list(needs or [])
        if "admit" not in needs:
            errs.append(f"{name} does not wait for admit")
        if str(job.get("if") or "").strip() not in KEYED_IFS:
            errs.append(f"{name} can run without keyed == 'true': if={job.get('if')!r}")
    return errs


def run_suite() -> int:
    docs = {p.name: load(p) for p in sorted(WORKFLOWS.glob("*.y*ml"))}
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(WORKFLOWS.glob("*.y*ml"))}
    v = docs.get(VALIDATOR.name) or {}
    jobs = v.get("jobs") or {}

    print("=" * 92)
    print("W1  no job that names the lockbox environment can run while nothing is locked")
    print("=" * 92)
    naming = sorted(f"{wf}:{j}" for wf, d in docs.items() for j, job in (d.get("jobs") or {}).items()
                    if env_of(job) == ENV_NAME)
    check("W1.1 only the validator's shard, disclosure and log-scan jobs and the disclosure scan's scan job "
          "name the environment",
          naming == [f"{SCAN.name}:scan", f"{VALIDATOR.name}:disclosure", f"{VALIDATOR.name}:log-scan",
                     f"{VALIDATOR.name}:shard"], str(naming))
    check("W1.2 no environment name is an expression, which could resolve to lockbox",
          not any("${{" in env_of(job) for d in docs.values() for job in (d.get("jobs") or {}).values()))
    lv = load_module("auxsays_lockbox_validation_lint", SCRIPTS / "ci" / "lockbox_validation.py")
    lb = lv.load_lockbox()
    # A malformed trust file counts as nothing locked here: the stricter rule.
    nothing_locked = not lb.protected_names(lb.read_trust())
    errs = [f"{wf}: {e}" for wf, d in docs.items()
            if any(env_of(job) == ENV_NAME for job in (d.get("jobs") or {}).values())
            for e in lint_reachability(d, nothing_locked)]
    check("W1.3 every workflow naming the environment starts only by dispatch (a schedule only once "
          "something is locked), and every keyed job waits for admit and runs only on keyed == 'true'",
          not errs and VALIDATOR.name in docs and SCAN.name in docs, "; ".join(errs))
    check("W1.4 no pull_request_target, workflow_run or workflow_call anywhere names the key",
          not any(triggers(d) & {"pull_request_target", "workflow_run", "workflow_call"}
                  and "AUXSAYS_LOCKBOX_KEY" in texts[wf] for wf, d in docs.items()))
    shipped = (SCRIPTS / "lib" / "lockbox_trust.json").read_bytes()
    check("W1.5 with the trust file in this tree nothing is locked, and the validator has no schedule",
          lb.protected_names(lb.read_trust()) == set() and "schedule" not in triggers(v), str(triggers(v)))
    empty = lv.trust_names(shipped, lb.parse_trust)
    check("W1.6 nothing locked at main, base or candidate is keyed=false",
          lv.keyed_decision({"main": empty, "base": empty, "candidate": (frozenset(), frozenset())})
          == (False, []))
    # The mutation this lint exists to catch: a keyed job reachable without the keyed condition.
    for label, mutate in (
            ("a push trigger", lambda d: d.setdefault("on", {}).update({"push": None})),
            ("a pull_request trigger", lambda d: d.setdefault("on", {}).update({"pull_request": None})),
            ("a schedule while nothing is locked",
             lambda d: d.setdefault("on", {}).update({"schedule": [{"cron": "41 5 * * *"}]})),
            ("a keyed job without the condition", lambda d: d["jobs"]["shard"].pop("if", None)),
            ("a keyed job with an always-true condition",
             lambda d: d["jobs"]["log-scan"].update({"if": "always()"})),
            ("a keyed job that does not wait for admit", lambda d: d["jobs"]["shard"].update({"needs": []})),
            ("an admit job inside the environment",
             lambda d: d["jobs"]["admit"].update({"environment": ENV_NAME})),
            ("an unconditional job naming `Lockbox`",
             lambda d: d["jobs"].update({"extra": {"runs-on": "ubuntu-latest", "environment": "Lockbox"}})),
            ("an unconditional job naming {name: LOCKBOX}",
             lambda d: d["jobs"].update({"extra": {"runs-on": "ubuntu-latest",
                                                   "environment": {"name": "LOCKBOX"}}}))):
        d = json.loads(json.dumps({("on" if k is True else k): val for k, val in v.items()}))
        d.pop(True, None)
        mutate(d)
        check(f"W1.7 the lint refuses {label}", bool(lint_reachability(d)))
    check("W1.8 a job in any workflow naming `Lockbox` or {name: LOCKBOX} counts as naming the environment",
          env_of({"environment": "Lockbox"}) == ENV_NAME and env_of({"environment": {"name": "LOCKBOX"}}) == ENV_NAME)
    later = json.loads(json.dumps({("on" if k is True else k): val for k, val in v.items()}))
    later.setdefault("on", {}).update({"schedule": [{"cron": "41 5 * * *"}]})
    check("W1.9 once something is locked, the same lint allows the daily schedule",
          lint_reachability(later, nothing_locked=False) == [], str(lint_reachability(later, nothing_locked=False)))

    print()
    print("=" * 92)
    print("W2  where the key may be")
    print("=" * 92)
    holders = [wf for wf, t in texts.items() if "AUXSAYS_LOCKBOX_KEY" in t]
    check("W2.1 no workflow but the validator and the disclosure scan names the key",
          holders == sorted([SCAN.name, VALIDATOR.name]), str(holders))
    check("W2.2 no workflow sets the plaintext or shadow-force switches",
          not any(n in t for t in texts.values()
                  for n in ("AUXSAYS_LOCKBOX_PLAINTEXT_DIR", "AUXSAYS_LOCKBOX_SHADOW_FORCE")))
    where = []
    for jname, job in jobs.items():
        if SECRET_RE.search(json.dumps(job.get("env") or {})) or SECRET_RE.search(json.dumps(job.get("with") or {})):
            where.append(f"{jname}:job")
        for s in job.get("steps") or []:
            if SECRET_RE.search(str(s.get("run") or "")) or SECRET_RE.search(json.dumps(s.get("with") or {})):
                where.append(f"{jname}:{s.get('name')}:run/with")
            if SECRET_RE.search(json.dumps(s.get("env") or {})) and (jname, s.get("name")) not in VALIDATOR_KEY_STEPS:
                where.append(f"{jname}:{s.get('name')}")
    if SECRET_RE.search(json.dumps(v.get("env") or {})):
        where.append("workflow env")
    check("W2.3 a secret appears only in the env of the key steps", not where, str(where))
    for jname, sname in KEY_STEPS:
        step = next((s for s in jobs.get(jname, {}).get("steps") or [] if s.get("name") == sname), {})
        check(f"W2.4 {jname}: the key step names the key secret under the loader's name",
              (step.get("env") or {}).get("AUXSAYS_LOCKBOX_KEY") == "${{ secrets.AUXSAYS_LOCKBOX_KEY }}")
    check("W2.5 top-level permissions are empty and every job states its own",
          v.get("permissions") == {} and all("permissions" in j for j in jobs.values()))
    check("W2.6 every checkout keeps no credentials",
          all((s.get("with") or {}).get("persist-credentials") is False
              for j in jobs.values() for s in j.get("steps") or []
              if str(s.get("uses", "")).startswith("actions/checkout@")))
    check("W2.7 bytecode is never written", (v.get("env") or {}).get("PYTHONDONTWRITEBYTECODE") == "1")
    runs = [str(s.get("run") or "") for j in jobs.values() for s in j.get("steps") or []]
    check("W2.8 no run block interpolates an expression (inputs reach scripts through env only)",
          not any("${{" in r for r in runs))
    check("W2.9 no tracing, no step debug, no cache",
          not any(re.search(r"set -[a-z]*x|ACTIONS_STEP_DEBUG|ACTIONS_RUNNER_DEBUG", t) for t in [texts[VALIDATOR.name]])
          and not any("cache" in json.dumps(s.get("with") or {}) or "actions/cache" in str(s.get("uses", ""))
                      for j in jobs.values() for s in j.get("steps") or []))
    check("W2.10 the shell is bash with pipefail",
          "pipefail" in str(((v.get("defaults") or {}).get("run") or {}).get("shell")))

    print()
    print("=" * 92)
    print("W3  what a keyed job may execute")
    print("=" * 92)
    uses = [str(s.get("uses")) for j in jobs.values() for s in j.get("steps") or [] if s.get("uses")]
    check("W3.1 every action is pinned by a full commit SHA", uses and all(PIN_RE.match(u) for u in uses),
          str([u for u in uses if not PIN_RE.match(u)]))
    for jname in ("shard", "log-scan"):
        steps = jobs.get(jname, {}).get("steps") or []
        key_at = next((i for i, s in enumerate(steps) if "AUXSAYS_LOCKBOX_KEY" in json.dumps(s.get("env") or {})), -1)
        after = [str(s.get("run") or "") for s in steps[key_at:]]
        check(f"W3.2 {jname}: nothing is installed in or after the key step",
              key_at >= 0 and not any(re.search(r"\b(pip|gem|npm|apt-get)\b.*\binstall\b", r) for r in after))
        before = [str(s.get("run") or "") for s in steps[:max(key_at, 0)]]
        pips = [ln for r in before for ln in r.splitlines() if re.search(r"\bpip install\b", ln)]
        check(f"W3.3 {jname}: every pip install before the key is hash-checked and wheels only",
              all("--require-hashes" in ln and "--only-binary=:all:" in ln for ln in pips), str(pips))
        gems = [ln for r in before for ln in r.splitlines() if re.search(r"\bgem install\b", ln)]
        check(f"W3.4 {jname}: a gem is installed only from a local file whose sha256 was checked",
              all("--local" in ln for ln in gems)
              and (not gems or any("sha256sum -c" in r for r in before)), str(gems))
    shard_steps = jobs.get("shard", {}).get("steps") or []
    key_step = next((s for s in shard_steps if s.get("name") == "Run the governed suites with the key"), {})
    key_run = str(key_step.get("run") or "")
    check("W3.5 the key step runs the candidate's suites in protected mode",
          "candidate/auxsays/scripts/ci/run_integrity_tests.py" in key_run and "--lockbox protected" in key_run)
    check("W3.6 the same step scans the step summary and the receipt with main's scanner",
          "main/auxsays/scripts/ci/lockbox_validation.py scan-files" in key_run
          and '--file "$GITHUB_STEP_SUMMARY"' in key_run and "receipt.json" in key_run)
    check("W3.7 and fails when either the suites or the scan failed",
          key_run.rstrip().endswith('[ "$suites" -eq 0 ] && [ "$scan" -eq 0 ]'))
    check("W3.8 the candidate checkout is proven to be the requested commit before anything runs",
          any("rev-parse HEAD" in str(s.get("run")) for s in shard_steps[:3]))
    lr = str(next((s for s in jobs.get("log-scan", {}).get("steps") or [] if s.get("name") ==
                   "Scan this run's logs for the key"), {}).get("run"))
    check("W3.9 the log scan runs main's scanner", "main/auxsays/scripts/ci/lockbox_validation.py scan-logs" in lr)
    check("W3.10 the log scan may read actions and nothing else",
          jobs.get("log-scan", {}).get("permissions") == {"actions": "read"})

    print()
    print("=" * 92)
    print("W4  the validator binds to the merge gate and to main's code")
    print("=" * 92)
    gm = load_module("auxsays_guarded_merge_lint", SCRIPTS / "ci" / "guarded_merge.py")
    rn = str(v.get("run-name") or "")
    m = re.search(r"format\('([^']*)', inputs\.pr, inputs\.sha\)", rn)
    rendered = m.group(1).replace("{0}", "400").replace("{1}", "a" * 40) if m else ""
    check("W4.1 the dispatch title is exactly the title guarded_merge looks for",
          rendered == gm.lockbox_title(400, "a" * 40), rendered)
    check("W4.2 the gate looks for this file, this event and main",
          gm.LOCKBOX_WORKFLOW_PATH == ".github/workflows/" + VALIDATOR.name
          and gm.LOCKBOX_EVENT == "workflow_dispatch" and gm.LOCKBOX_BRANCH == "main")
    check("W4.3 the gate's dispatcher is the validator's owner", gm.LOCKBOX_DISPATCHER == lv.OWNER)
    vsteps = jobs.get("verdict", {}).get("steps") or []
    agg = next((str(s.get("run")) for s in vsteps if "aggregate_integrity_receipts.py" in str(s.get("run"))), "")
    check("W4.4 the verdict is main's aggregator judging the candidate, in protected mode",
          "python main/auxsays/scripts/ci/aggregate_integrity_receipts.py" in agg
          and "--candidate-tree candidate" in agg and "--lockbox-mode protected" in agg)
    check("W4.5 the trust rule runs from main", any("main/auxsays/scripts/ci/lockbox_validation.py gate"
                                                     in str(s.get("run")) for s in vsteps))
    check("W4.6 the verdict and admit jobs hold no environment",
          not env_of(jobs.get("verdict", {})) and not env_of(jobs.get("admit", {})))
    check("W4.7 the verdict runs whatever happened before it", jobs.get("verdict", {}).get("if") == "always()")
    check("W4.8 a dispatch with nothing locked is red",
          "this run validates nothing" in str(vsteps[0].get("run") if vsteps else "")
          and "exit 1" in str(vsteps[0].get("run") if vsteps else ""))
    check("W4.9 the validator never cancels a run in progress",
          (v.get("concurrency") or {}).get("cancel-in-progress") is False)
    check("W4.10 the scanner's key names are the loader's", tuple(lv.KEY_ENVS) == tuple(lb.KEY_ENVS))
    check("W4.11 the gate reads the loader's manifest file",
          lv.MANIFEST_REL.endswith("/lockbox_data/" + lb.MANIFEST))

    print()
    print("=" * 92)
    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    if FAILURES:
        print("Failed: " + ", ".join(FAILURES))
    print("=" * 92)
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run_suite())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
