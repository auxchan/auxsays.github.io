#!/usr/bin/env python3
"""The protected validator's own steps (ci/lockbox_validation.py).

V1 is admission: only the owner, dispatching from main, for a same-repository pull request the owner
opened, at exactly the requested head, whose every commit GitHub attributes to the owner's account.
Names and emails in a commit are claims; the account GitHub resolved is not. V2 is when the key is
needed at all. V3 is the disclosure scan, which must find the key in every form and never print it.
V4 is the trust rule and the verdict from main's code.

Offline: the GitHub API is a fake; files live in a temporary directory.
"""
from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import traceback
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "auxsays" / "scripts"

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


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


REPO = "owner/site"
SHA = "a" * 40
BASE = "b" * 40
KID = "0123456789abcdef"


def trust(locked=(), shadow=(), floor=0) -> bytes:
    return json.dumps({"formats": [2], "locked_modules": list(locked), "release_floor": floor,
                       "shadow_modules": list(shadow), "verify_keys": {KID: "k"}}).encode()


def pull(**over) -> dict:
    p = {"state": "open", "draft": False, "user": {"login": "auxchan"},
         "base": {"ref": "main", "sha": BASE, "repo": {"full_name": REPO}},
         "head": {"sha": SHA, "repo": {"full_name": REPO}}}
    p.update(over)
    return p


def commit(author="auxchan", committer="web-flow", sha="c" * 40) -> dict:
    return {"sha": sha, "author": {"login": author} if author else None,
            "committer": {"login": committer} if committer else None,
            "commit": {"author": {"name": "auxchan", "email": "x@example.invalid"}}}


def compare(commits=None, status="ahead", total=None) -> dict:
    commits = [commit()] if commits is None else commits
    return {"status": status, "commits": commits, "total_commits": len(commits) if total is None else total}


MAIN_ONLY = {"name": "lockbox", "deployment_branch_policy": {"protected_branches": False,
                                                              "custom_branch_policies": True}}
MAIN_POLICY = {"total_count": 1, "branch_policies": [{"name": "main", "type": "branch"}]}


class Api:
    def __init__(self, lv, pr=None, cmp=None, files=None, environment=MAIN_ONLY, policies=MAIN_POLICY,
                 protected=({"name": "main"},)):
        self.lv, self.pr, self.cmp, self.files = lv, pr or pull(), cmp or compare(), files or {}
        self.environment, self.policies, self.protected = environment, policies, list(protected)
        self.calls: list[str] = []

    def __call__(self, path, raw=False):
        self.calls.append(path)
        if path.endswith("/environments/lockbox"):
            if self.environment is None:
                raise self.lv.NotFound("404")
            return self.environment
        if "/environments/lockbox/deployment-branch-policies" in path:
            return self.policies
        if "/branches?protected=true" in path:
            return self.protected
        if "/pulls/" in path:
            return self.pr
        if "/compare/" in path:
            return self.cmp
        if "/contents/" in path:
            ref = path.rsplit("ref=", 1)[-1]
            if ref not in self.files:
                raise self.lv.NotFound("404")
            return {"encoding": "base64", "content": base64.b64encode(self.files[ref]).decode()}
        raise AssertionError(path)


def env(**over) -> dict:
    e = {"GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": REPO,
         "GITHUB_ACTOR": "auxchan", "GITHUB_TRIGGERING_ACTOR": "auxchan", "PR": "400", "SHA": SHA}
    e.update(over)
    return e


def run_suite() -> int:
    lv = load("auxsays_lockbox_validation_t", SCRIPTS / "ci" / "lockbox_validation.py")
    lb = lv.load_lockbox()
    tmp = Path(tempfile.mkdtemp(prefix="auxsays-lbv-"))

    def tree(name: str, raw: bytes | None, manifest: dict | None = None) -> Path:
        t = tmp / name
        (t / "auxsays" / "scripts" / "lib").mkdir(parents=True, exist_ok=True)
        if raw is not None:
            (t / lv.TRUST_REL).write_bytes(raw)
        if manifest is not None:
            (t / lv.MANIFEST_REL).parent.mkdir(parents=True, exist_ok=True)
            (t / lv.MANIFEST_REL).write_text(json.dumps(manifest))
        return t

    main_empty, main_locked = tree("main-empty", trust()), tree("main-locked", trust(["lib.rules"], floor=1))

    def admit(e=None, api=None, main=main_empty):
        api = api or Api(lv, files={BASE: trust(), SHA: trust(["lib.rules"], floor=1)})
        return lv.admit(e or env(), api=api, main_tree=main, parse=lb.parse_trust), api

    print("=" * 92)
    print("V1  admission reads GitHub's metadata, never the candidate")
    print("=" * 92)
    (keyed, refusals), api = admit()
    check("V1.1 the owner's own pull request at its head, locking a module, is admitted and keyed",
          keyed is True and refusals == [], str(refusals))
    refused = {
        "a run from a branch other than main": env(GITHUB_REF="refs/heads/feature"),
        "another actor": env(GITHUB_ACTOR="someone"),
        "a re-run started by another account": env(GITHUB_TRIGGERING_ACTOR="someone"),
        "a malformed commit": env(SHA="abc"),
        "a malformed pull request number": env(PR="1;x"),
        "a push event": env(GITHUB_EVENT_NAME="push"),
        "a pull_request event": env(GITHUB_EVENT_NAME="pull_request"),
    }
    for label, e in refused.items():
        (keyed, refusals), api = admit(e)
        check(f"V1.2 refused: {label}, before any API call", keyed is False and refusals and api.calls == [],
              f"{refusals} {api.calls}")
    pulls = {
        "a fork's head": pull(head={"sha": SHA, "repo": {"full_name": "someone/site"}}),
        "a head that moved": pull(head={"sha": "d" * 40, "repo": {"full_name": REPO}}),
        "a pull request someone else opened": pull(user={"login": "someone"}),
        "a draft": pull(draft=True),
        "a closed pull request": pull(state="closed"),
        "a base other than main": pull(base={"ref": "dev", "sha": BASE, "repo": {"full_name": REPO}}),
        "a base in another repository": pull(base={"ref": "main", "sha": BASE, "repo": {"full_name": "x/y"}}),
        "an unreadable base commit": pull(base={"ref": "main", "sha": "", "repo": {"full_name": REPO}}),
    }
    for label, p in pulls.items():
        (keyed, refusals), _ = admit(api=Api(lv, pr=p, files={SHA: trust(["lib.rules"])}))
        check(f"V1.3 refused: {label}", keyed is False and refusals, str(refusals))
    commits = {
        "a commit whose author name says owner but whose account is someone else":
            compare([commit(), commit(author="someone")]),
        "a commit whose email maps to no account": compare([commit(author=None)]),
        "a commit committed by another account": compare([commit(committer="someone")]),
        "a commit list GitHub truncated": compare([commit()], total=300),
        "a head that is not a descendant of the base": compare(status="diverged"),
        "an empty comparison": compare([]),
    }
    for label, c in commits.items():
        (keyed, refusals), _ = admit(api=Api(lv, cmp=c, files={SHA: trust(["lib.rules"])}))
        check(f"V1.4 refused: {label}", keyed is False and refusals, str(refusals))
    (keyed, refusals), _ = admit(api=Api(lv, cmp=compare([commit(author="auxchan", committer="auxchan")]),
                                         files={SHA: trust(["lib.rules"])}))
    check("V1.5 the owner as both author and committer is admitted", keyed and not refusals, str(refusals))

    print()
    print("=" * 92)
    print("V2  the key is needed only when something is locked")
    print("=" * 92)
    (keyed, refusals), _ = admit(api=Api(lv, files={BASE: trust(), SHA: trust()}))
    check("V2.1 nothing locked at main, base or candidate: admitted, keyed=false", keyed is False and not refusals)
    (keyed, refusals), _ = admit(api=Api(lv, files={}))
    check("V2.2 no trust file anywhere: keyed=false", keyed is False and not refusals)
    (keyed, refusals), _ = admit(api=Api(lv, files={BASE: trust(), SHA: trust()}), main=main_locked)
    check("V2.3 locked on main only: keyed", keyed is True, str(refusals))
    (keyed, refusals), _ = admit(api=Api(lv, files={BASE: trust(["lib.rules"]), SHA: trust()}))
    check("V2.4 locked at the base only (the candidate unlocks it): keyed", keyed is True, str(refusals))
    (keyed, refusals), _ = admit(api=Api(lv, files={BASE: trust(), SHA: b"{broken"}))
    check("V2.5 a malformed candidate trust file is keyed (the loader refuses it under the key)",
          keyed is True and not refusals, str(refusals))
    (keyed, refusals), _ = admit(api=Api(lv, files={BASE: trust(), SHA: trust(shadow=["lib.rules"])}))
    check("V2.6 a shadow module is refused: this validator does not check shadow parity",
          keyed is False and any("shadow" in r for r in refusals), str(refusals))
    sched = env(GITHUB_EVENT_NAME="schedule", GITHUB_ACTOR="", GITHUB_TRIGGERING_ACTOR="", PR="", SHA="")
    (keyed, refusals), api = admit(sched)
    check("V2.7 a scheduled run (the workflow has none until something is locked) with nothing locked on main: keyed=false, no API call",
          keyed is False and not refusals and api.calls == [])
    (keyed, refusals), _ = admit(sched, main=main_locked)
    check("V2.8 a scheduled run with something locked on main: keyed", keyed is True and not refusals)
    (keyed, refusals), _ = admit(sched, main=tree("main-shadow", trust(shadow=["lib.rules"])))
    check("V2.9 a scheduled run refuses a shadow module too", keyed is False and refusals)
    (keyed, refusals), api = admit(api=Api(lv, files={BASE: trust(), SHA: trust()}))
    check("V2.10 nothing locked: the environment is not even read",
          keyed is False and not refusals and not any("environments" in c for c in api.calls), str(api.calls))
    locked_files = {BASE: trust(), SHA: trust(["lib.rules"], floor=1)}
    environments = {
        "no lockbox environment": dict(environment=None),
        "an environment every branch can deploy to": dict(environment={"name": "lockbox",
                                                                       "deployment_branch_policy": None}),
        "a branch policy listing main and another branch": dict(policies={"total_count": 2, "branch_policies": [
            {"name": "main", "type": "branch"}, {"name": "dev", "type": "branch"}]}),
        "a branch policy that is a wildcard": dict(policies={"total_count": 1, "branch_policies": [
            {"name": "*", "type": "branch"}]}),
        "a tag policy named main": dict(policies={"total_count": 1, "branch_policies": [
            {"name": "main", "type": "tag"}]}),
        "protected branches when another branch is protected": dict(
            environment={"name": "lockbox", "deployment_branch_policy": {"protected_branches": True,
                                                                         "custom_branch_policies": False}},
            protected=({"name": "main"}, {"name": "release"})),
    }
    for label, kw in environments.items():
        (keyed, refusals), _ = admit(api=Api(lv, files=locked_files, **kw))
        check(f"V2.11 keyed work is refused: {label}", keyed is False and refusals, str(refusals))
        (keyed, refusals), _ = admit(sched, api=Api(lv, **kw), main=main_locked)
        check(f"V2.12 a scheduled run is refused too: {label}", keyed is False and refusals, str(refusals))
    (keyed, refusals), _ = admit(api=Api(lv, files=locked_files, protected=({"name": "main"},), environment={
        "name": "lockbox", "deployment_branch_policy": {"protected_branches": True, "custom_branch_policies": False}}))
    check("V2.13 protected branches, when main is the only protected branch, is keyed", keyed and not refusals,
          str(refusals))

    real_run = lv.subprocess.run
    answers = {"absent": "gh: Not Found (HTTP 404)", "unresolvable": "gh: No commit found for the ref x (HTTP 404)"}
    kinds = {}
    try:
        for label, err in answers.items():
            lv.subprocess.run = lambda *a, _e=err, **k: SimpleNamespace(returncode=1, stdout="", stderr=_e)
            try:
                lv.gh_api("repos/x/y/contents/z?ref=q")
                kinds[label] = None
            except Exception as exc:  # noqa: BLE001 - the class is what is checked
                kinds[label] = type(exc).__name__
    finally:
        lv.subprocess.run = real_run
    check("V2.14 only a plain Not Found is absence; an unresolvable ref is an error, not 'nothing locked'",
          kinds == {"absent": "NotFound", "unresolvable": "RuntimeError"}, str(kinds))
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "lockbox-validation.yml").read_text(encoding="utf-8")) or {}
    on = wf.get("on", wf.get(True)) or {}  # YAML 1.1 reads a bare `on:` key as True
    on = {on} if isinstance(on, str) else set(on)
    check("V2.15 while nothing is locked in this tree the validator is dispatch-only: no scheduled run "
          "references the environment before the owner has created it",
          bool(lb.protected_names(lb.read_trust()) or on == {"workflow_dispatch"}), str(sorted(on)))

    print()
    print("=" * 92)
    print("V3  the disclosure scan finds every form and prints none")
    print("=" * 92)
    raw = bytes(range(7, 39))
    value = base64.b64encode(raw).decode()
    forms = lv.key_forms(value)
    cats = {c for c, _ in forms}
    check("V3.1 the key has raw, base64, hex and repr forms", cats == {"raw", "base64", "hex", "repr"}, str(cats))
    samples = {
        "raw": value.encode(), "base64": base64.b64encode(raw), "base64 (url-safe)": base64.urlsafe_b64encode(raw),
        "base64 of the text": base64.b64encode(value.encode()), "hex": raw.hex().encode(),
        "upper-case hex": raw.hex().upper().encode(), "repr": repr(raw).encode(),
        "hex of the text": value.encode().hex().encode(),
    }
    for label, s in samples.items():
        check(f"V3.2 found: {label}", bool(lv.disclosures(b"line one\n" + s + b"\nline two", forms)), label)
    check("V3.3 nothing is found in clean text", lv.disclosures(b"Results: 9/9 passed, 0 failed\n" * 50, forms) == [])
    summary, receipt = tmp / "summary.md", tmp / "receipt.json"
    summary.write_bytes(b"## shard\n" + b"\n".join([value.encode(), base64.b64encode(value.encode()),
                                                    raw.hex().encode(), repr(raw).encode()]) + b"\n")
    receipt.write_text('{"ok": true}')
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = lv.scan_files([summary, receipt, tmp / "absent"], {"AUXSAYS_LOCKBOX_KEY": value})
    printed = out.getvalue()
    check("V3.4 a disclosure in the step summary fails the step", rc == 1)
    check("V3.5 and empties the summary before the runner publishes it", summary.read_bytes() == b"")
    check("V3.6 a clean file is left alone", receipt.read_text() == '{"ok": true}')
    check("V3.7 the output names the file and each form (raw, base64, hex, repr), never the match",
          "summary.md" in printed and all(c in printed for c in ("raw", "base64", "hex", "repr"))
          and not any(n.decode(errors="ignore").lower() in printed.lower() for _, n in forms), printed)
    summary.write_bytes(value.encode())
    check("V3.8 the rotation key is looked for too",
          lv.scan_files([summary], {"AUXSAYS_LOCKBOX_KEY_NEXT": value}) == 1)
    with contextlib.redirect_stdout(io.StringIO()):
        check("V3.9 with no key in the step there is nothing to look for", lv.scan_files([summary], {}) == 0)

    jobs = {"jobs": [{"id": 1, "name": "admit", "status": "completed"},
                     {"id": 2, "name": "shard (1)", "status": "completed"},
                     {"id": 3, "name": "log-scan", "status": "in_progress"}], "total_count": 3}

    def log_api(logs, job_doc=jobs):
        def api(path, raw=False):
            if path.endswith("/logs"):
                jid = int(path.split("/jobs/")[1].split("/")[0])
                v = logs.get(jid)
                if isinstance(v, Exception):
                    raise v
                return v
            return job_doc
        return api

    e = {"AUXSAYS_LOCKBOX_KEY": value, "GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": "77"}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = lv.scan_logs(e, api=log_api({1: b"ok", 2: b"x " + base64.b64encode(raw) + b" y"}),
                          sleep=lambda s: None, own_job="log-scan")
    printed = out.getvalue()
    check("V3.10 a key form in a published job log fails the scan", rc == 1)
    check("V3.11 naming only the job and the form", "shard (1)" in printed and "base64" in printed
          and not any(n.decode(errors="ignore") in printed for _, n in forms), printed)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = lv.scan_logs(e, api=log_api({1: b"ok", 2: b"ok"}), sleep=lambda s: None)
    check("V3.12 clean logs pass", rc == 0)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = lv.scan_logs(e, api=log_api({1: b"ok", 2: RuntimeError("500")}), sleep=lambda s: None)
    check("V3.13 a log that cannot be read is not a pass", rc == 2)
    try:
        lv.scan_logs(e, api=log_api({}, {"jobs": [], "total_count": 4}), sleep=lambda s: None)
        raised = False
    except RuntimeError:
        raised = True
    check("V3.14 an incomplete job list raises", raised)
    with contextlib.redirect_stdout(io.StringIO()):
        check("V3.15 the log scan without a key cannot pass", lv.scan_logs({}, api=log_api({})) == 2)

    print()
    print("=" * 92)
    print("V4  the trust rule and the verdict run from main")
    print("=" * 92)
    cand = tree("cand-low", trust(["lib.rules"], floor=0), {"release": 0, "format": 2})
    check("V4.1 a candidate that lowers the release floor is refused",
          "floor_decreased" in lv.gate(main_locked, cand, lb))
    cand = tree("cand-ok", trust(["lib.rules"], floor=1), {"release": 1, "format": 2})
    check("V4.2 a candidate at its floor in a readable format passes", lv.gate(main_locked, cand, lb) == [])
    check("V4.3 a locked candidate with no bundle is refused",
          "bundle_missing" in lv.gate(main_empty, tree("cand-nobundle", trust(["lib.rules"], floor=1)), lb))
    check("V4.4 a malformed trust file is refused",
          lv.gate(main_empty, tree("cand-bad", b"{"), lb) == ["trust_malformed"])
    agg = load("auxsays_agg_t", SCRIPTS / "ci" / "aggregate_integrity_receipts.py")
    runner = agg.load_runner()
    check("V4.5 the aggregator loads the runner beside itself, not the candidate's",
          Path(runner.__file__).resolve() == (SCRIPTS / "ci" / "run_integrity_tests.py").resolve())
    real = tree("cand-manifest", trust())
    (real / "auxsays" / "scripts" / "ci").mkdir(parents=True, exist_ok=True)
    (real / "auxsays" / "scripts" / "ci" / "integrity_suites.txt").write_text("")
    agg.point_runner_at(runner, real)
    check("V4.6 --candidate-tree re-points the manifest and the tree, keeping this code",
          runner.MANIFEST == (real / "auxsays" / "scripts" / "ci" / "integrity_suites.txt").resolve()
          and runner.REPO == real.resolve()
          and Path(runner.__file__).resolve() == (SCRIPTS / "ci" / "run_integrity_tests.py").resolve())
    try:
        agg.main(["--receipts", str(tmp), "--shards", "1", "--needs-result", "success",
                  "--candidate-tree", str(tmp / "nothing")])
        raised = False
    except RuntimeError:
        raised = True
    check("V4.7 the command line applies --candidate-tree: a tree with no manifest is refused", raised)
    shutil.rmtree(tmp, ignore_errors=True)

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
