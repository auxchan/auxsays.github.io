#!/usr/bin/env python3
"""The merge gate's lock-box view.

While anything is locked, a green pull-request run cannot prove the locked code works: the public
runner has no key. So the gate also asks for a green run of the protected validator, dispatched by
the owner on main for exactly this pull request and head, against the bundle main still has.

L1 is inertness: with nothing locked anywhere the gate answers exactly as before. L2 is where
"locked" is read from. L3 is which validator runs count. L4 is the verdict ladder. L5 is the
trust-root acknowledgment. L6 is the merge-time re-read. L7 is the transport.

Offline: no network, no repo writes, no sleeping.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts" / "ci" / "guarded_merge.py"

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


def load_gate():
    spec = importlib.util.spec_from_file_location("auxsays_guarded_merge_lb", GATE)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["auxsays_guarded_merge_lb"] = mod
    spec.loader.exec_module(mod)
    return mod


NUMBER = 400
HEAD = "a" * 40
BASE = "b" * 40
MAIN_AT_RUN = "c" * 40
CREATED = "2026-12-01T10:00:00Z"
KID = "0123456789abcdef"
NO_SLEEP = lambda _seconds: None


def trust(locked=(), shadow=(), keys=None, formats=(2,), floor=0) -> bytes:
    return json.dumps({"formats": list(formats), "locked_modules": list(locked), "release_floor": floor,
                       "shadow_modules": list(shadow),
                       "verify_keys": {KID: "k1"} if keys is None else keys}).encode()


EMPTY = trust()
LOCKED = trust(locked=["lib.secret_rules"], floor=1)
BUNDLE = (("lib.secret_rules.lbx", "file", "1" * 40), ("manifest.json", "file", "2" * 40))


def pr(**over) -> dict:
    base = {"state": "open", "merged": False, "draft": False, "created_at": CREATED,
            "base": {"ref": "main", "sha": BASE}, "head": {"sha": HEAD},
            "mergeable": True, "mergeable_state": "clean", "changed_files": 1}
    base.update(over)
    return base


def ci_run(conclusion: str = "success") -> dict:
    return {"id": 1, "path": ".github/workflows/ci-integrity.yml", "event": "pull_request",
            "status": "completed", "conclusion": conclusion, "head_sha": HEAD,
            "pull_requests": [{"number": NUMBER}]}


def lb_run(conclusion: str = "success", status: str = "completed", rid: int = 9, *,
           title: str | None = None, actor: str = "auxchan", event: str = "workflow_dispatch",
           branch: str = "main", path: str = ".github/workflows/lockbox-validation.yml",
           created: str = "2026-12-02T10:00:00Z", main_sha: str = MAIN_AT_RUN) -> dict:
    return {"id": rid, "path": path, "event": event, "head_branch": branch, "status": status,
            "conclusion": conclusion if status == "completed" else None, "head_sha": main_sha,
            "display_title": f"lockbox-validation pr-{NUMBER} {HEAD}" if title is None else title,
            "created_at": created, "triggering_actor": {"login": actor}, "actor": {"login": actor}}


class Client:
    """Trust files and bundle listings by ref; validator runs as a sequence across reads."""

    def __init__(self, files=None, dirs=None, lb_runs=(), lb_sequence=None, ci=None, prs=None, jobs=None):
        self.jobs = dict(jobs or {})  # run id -> job list; absent: every validator job succeeded
        self.files = dict(files or {})
        self.dirs = dict(dirs or {})
        self.lb_sequence = [list(s) for s in lb_sequence] if lb_sequence else [list(lb_runs)]
        self.ci = [ci_run()] if ci is None else ci
        self.prs = prs or [pr()]
        self.pr_reads = 0
        self.lb_reads = 0
        self.file_reads: list[tuple] = []
        self.merges: list[dict] = []

    def pull_request(self, number):
        self.pr_reads += 1
        return self.prs[min(self.pr_reads - 1, len(self.prs) - 1)]

    def workflow_runs(self, head_sha):
        return list(self.ci)

    def file_at(self, path, ref):
        self.file_reads.append((path, ref))
        return self.files.get(ref)

    def dir_at(self, path, ref):
        return self.dirs.get(ref)

    def lockbox_runs(self, created_since):
        self.lb_reads += 1
        return list(self.lb_sequence[min(self.lb_reads - 1, len(self.lb_sequence) - 1)])

    def run_jobs(self, run_id):
        return list(self.jobs.get(run_id, [{"name": n, "conclusion": "success"} for n in
                                           ("admit", "shard", "disclosure", "log-scan", "verdict")]))

    # A code-only change: the writer view never asks for the run list.
    def pull_files(self, number):
        return [{"filename": "auxsays/scripts/ci/guarded_merge.py", "status": "modified"}]

    def writer_runs(self):
        return []

    def merge(self, number, head_sha, method):
        self.merges.append({"number": number, "sha": head_sha})
        return {"merged": True}


def locked_everywhere(**kw) -> Client:
    """Locked at main, base and head; the validator saw the bundle main still has."""
    files = {"main": LOCKED, BASE: LOCKED, HEAD: LOCKED, MAIN_AT_RUN: LOCKED}
    dirs = {"main": BUNDLE, MAIN_AT_RUN: BUNDLE}
    files.update(kw.pop("files", {}))
    dirs.update(kw.pop("dirs", {}))
    return Client(files=files, dirs=dirs, **kw)


def gate(gm, client, ack=False):
    return gm.guarded_merge(client, NUMBER, do_merge=False, sleep=NO_SLEEP, trust_root_change=ack)[0]


def run_suite() -> int:
    gm = load_gate()

    print("=" * 92)
    print("L1  inertness: nothing locked anywhere answers exactly as before")
    print("=" * 92)
    for label, files in (("no trust file", {}), ("the shipped empty trust file",
                                                   {"main": EMPTY, BASE: EMPTY, HEAD: EMPTY})):
        c = Client(files=files, lb_runs=[lb_run(conclusion="failure")])
        v = gate(gm, c)
        bare = gm.decide(pr(), HEAD, [ci_run()], number=NUMBER)
        check(f"L1.1 {label}: allowed with the pre-lock-box code",
              v.allowed and v.code == bare.code == "required_ci_success_for_current_head", v.render())
        check(f"L1.2 {label}: the validator runs are never read", c.lb_reads == 0, str(c.lb_reads))
    v = gate(gm, Client(ci=[ci_run("failure")]))
    check("L1.3 a red CI run is still refused for the CI reason", v.code == "run_not_success", v.code)
    shipped = (ROOT / "scripts" / "lib" / "lockbox_trust.json").read_bytes()
    view = gm.lockbox_view(Client(files={"main": shipped, BASE: shipped, HEAD: shipped}), pr(), HEAD,
                           NUMBER)
    check("L1.4 the trust file in this tree locks nothing", not view.required and not view.trust_root_change,
          str(view))

    print()
    print("=" * 92)
    print("L2  locked is read at the live tip of main, the base and the head")
    print("=" * 92)
    for where, files in (("main only (a stale base)", {"main": LOCKED, BASE: EMPTY, HEAD: EMPTY}),
                         ("the base only", {"main": EMPTY, BASE: LOCKED, HEAD: EMPTY}),
                         ("the head only", {"main": EMPTY, BASE: EMPTY, HEAD: LOCKED})):
        v = gate(gm, Client(files=files))
        check(f"L2.1 locked at {where}: a green CI run is not enough",
              not v.allowed and v.code == "lockbox_validation_missing", v.render())
    c = Client(files={"main": LOCKED})
    gate(gm, c)
    check("L2.2 main is read by name, so a base older than main cannot hide a lock",
          (gm.LOCKBOX_TRUST_PATH, "main") in c.file_reads, str(c.file_reads))
    shadow_only = trust(shadow=["lib.secret_rules"])
    v = gate(gm, Client(files={"main": shadow_only, BASE: shadow_only, HEAD: shadow_only}))
    check("L2.3 a shadow module counts as locked", v.code == "lockbox_validation_missing", v.code)
    v = gate(gm, Client(files={"main": EMPTY, BASE: EMPTY, HEAD: b"{not json"}), ack=True)
    check("L2.4 a malformed trust file counts as locked", v.code == "lockbox_validation_missing", v.code)
    v = gate(gm, Client(files={"main": EMPTY, BASE: EMPTY, HEAD: b"\xff\xfe"}), ack=True)
    check("L2.5 an undecodable trust file counts as locked", v.code == "lockbox_validation_missing", v.code)
    v = gate(gm, Client(files={"main": EMPTY, BASE: EMPTY, HEAD: b"{not json"}))
    check("L2.6 and a malformed trust file needs the trust-root acknowledgment",
          v.code == "lockbox_trust_root_change_unacknowledged", v.code)

    print()
    print("=" * 92)
    print("L3  only the owner's validator run for exactly this pull request and head counts")
    print("=" * 92)
    good = gate(gm, locked_everywhere(lb_runs=[lb_run()]))
    check("L3.1 the owner's green run for this head allows the merge",
          good.allowed and good.code == "required_ci_and_lockbox_success_for_current_head", good.render())
    ignored = {
        "another actor's green": lb_run(actor="someone-else"),
        "a run for another head": lb_run(title=f"lockbox-validation pr-{NUMBER} {'d' * 40}"),
        "a run for another pull request": lb_run(title=f"lockbox-validation pr-{NUMBER + 1} {HEAD}"),
        "a run with no title binding": lb_run(title="lockbox-validation"),
        "a run created before the pull request": lb_run(created="2026-11-30T10:00:00Z"),
        "a scheduled run": lb_run(event="schedule"),
        "a run on another branch": lb_run(branch="feature"),
        "a run of another workflow": lb_run(path=".github/workflows/ci-integrity.yml"),
    }
    for label, r in ignored.items():
        v = gate(gm, locked_everywhere(lb_runs=[r]))
        check(f"L3.2 {label} does not count", v.code == "lockbox_validation_missing", v.render())
    v = gate(gm, locked_everywhere(lb_runs=[lb_run(conclusion="failure", actor="someone-else", rid=3),
                                            lb_run()]))
    check("L3.3 another actor's red cannot block the owner's green (the validator refuses them "
          "before any keyed job)", v.allowed, v.render())
    trig = lb_run()
    trig["triggering_actor"] = {"login": "someone-else"}
    v = gate(gm, locked_everywhere(lb_runs=[trig]))
    check("L3.4 the triggering actor counts: the owner's run re-run by someone else is ignored",
          v.code == "lockbox_validation_missing", v.code)
    started = lb_run()
    started["actor"] = {"login": "someone-else"}
    v = gate(gm, locked_everywhere(lb_runs=[started]))
    check("L3.5 the starting actor counts too: someone else's run re-run by the owner is ignored",
          v.code == "lockbox_validation_missing", v.code)

    print()
    print("=" * 92)
    print("L4  the verdict ladder")
    print("=" * 92)
    cases = [
        ("a failed run", [lb_run("failure")], "lockbox_validation_failed"),
        ("a failed run beside a green one", [lb_run(), lb_run("failure", rid=10)], "lockbox_validation_failed"),
        ("a timed-out run", [lb_run("timed_out")], "lockbox_validation_failed"),
        ("a run still in progress", [lb_run(status="in_progress")], "lockbox_validation_incomplete"),
        ("only cancelled runs", [lb_run("cancelled"), lb_run("cancelled", rid=11)],
         "lockbox_validation_rerun_needed"),
        ("only skipped runs", [lb_run("skipped")], "lockbox_validation_not_success"),
        ("an unknown conclusion", [lb_run("weird")], "lockbox_validation_not_success"),
    ]
    for label, runs, code in cases:
        v = gate(gm, locked_everywhere(lb_runs=runs))
        check(f"L4.1 {label}: {code}", not v.allowed and v.code == code, v.render())
    v = gate(gm, locked_everywhere(lb_runs=[lb_run("cancelled", rid=12), lb_run()]))
    check("L4.2 a cancelled run beside a green one does not block", v.allowed, v.render())
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], dirs={"main": BUNDLE + (("x.lbx", "file", "3" * 40),)}))
    check("L4.3 the bundle on main changed since the validator ran: refused",
          v.code == "lockbox_bundle_changed_since_validation", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], files={"main": trust(locked=["lib.secret_rules"],
                                                                             floor=2)}))
    check("L4.4 the trust file on main changed since the validator ran: refused",
          v.code == "lockbox_bundle_changed_since_validation", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run(main_sha="e" * 40)]))
    check("L4.5 a run whose main commit cannot be read is not fresh",
          v.code == "lockbox_bundle_changed_since_validation", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], ci=[ci_run("failure")]))
    check("L4.6 a protected green does not rescue a red CI run", v.code == "run_not_success", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], prs=[pr(created_at="")]))
    check("L4.7 no pull-request creation time: no run can be bound, so refused",
          v.code == "lockbox_validation_missing", v.code)

    print()
    print("=" * 92)
    print("L5  a trust-root change needs --trust-root-change")
    print("=" * 92)
    new_key = trust(locked=["lib.secret_rules"], floor=1, keys={KID: "k1", "fedcba9876543210": "k2"})
    files = {HEAD: new_key}
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], files=files))
    check("L5.1 a head that adds a verify key is refused without the acknowledgment",
          v.code == "lockbox_trust_root_change_unacknowledged", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], files=files), ack=True)
    check("L5.2 and allowed with it", v.allowed, v.render())
    v = gate(gm, locked_everywhere(lb_runs=[], files=files), ack=True)
    check("L5.3 the acknowledgment does not replace the validator", v.code == "lockbox_validation_missing",
          v.code)
    fmt = trust(locked=["lib.secret_rules"], floor=1, formats=(2, 3))
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], files={HEAD: fmt}))
    check("L5.4 a head that adds a bundle format is refused without the acknowledgment",
          v.code == "lockbox_trust_root_change_unacknowledged", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], files={"main": new_key, HEAD: new_key,
                                                              MAIN_AT_RUN: new_key}))
    check("L5.5 a head that only catches up with main is not a trust-root change", v.allowed, v.render())
    v = gate(gm, Client(files={"main": EMPTY, BASE: EMPTY, HEAD: trust(keys={KID: "k1", "fedcba9876543210": "k2"})}))
    check("L5.6 a key change needs the acknowledgment even with nothing locked",
          v.code == "lockbox_trust_root_change_unacknowledged", v.code)
    v = gate(gm, locked_everywhere(lb_runs=[lb_run()], files={HEAD: trust(locked=["lib.secret_rules",
                                                                                   "lib.more"], floor=1)}))
    check("L5.7 locking another module is not a trust-root change", v.code != "lockbox_trust_root_change_unacknowledged",
          v.code)

    print()
    print("=" * 92)
    print("L6  the merge-time re-read reads the lock box again")
    print("=" * 92)
    c = locked_everywhere(lb_sequence=[[lb_run()], [lb_run(), lb_run("failure", rid=13)]])
    verdict, merged = gm.guarded_merge(c, NUMBER, do_merge=True, sleep=NO_SLEEP)
    check("L6.1 a validator run that went red after the first read blocks the merge",
          not verdict.allowed and verdict.code == "lockbox_validation_failed" and merged is None
          and c.merges == [], verdict.render())
    check("L6.2 the validator runs were read twice", c.lb_reads == 2, str(c.lb_reads))
    c = locked_everywhere(lb_runs=[lb_run()])
    verdict, merged = gm.guarded_merge(c, NUMBER, do_merge=True, sleep=NO_SLEEP)
    check("L6.3 a clean protected validation merges under the lease",
          verdict.allowed and c.merges == [{"number": NUMBER, "sha": HEAD}], verdict.render())
    c = Client(files={"main": EMPTY, BASE: EMPTY, HEAD: EMPTY})
    verdict, merged = gm.guarded_merge(c, NUMBER, do_merge=True, sleep=NO_SLEEP)
    check("L6.4 a no-lockbox pull request merges exactly as before",
          verdict.code == "required_ci_success_for_current_head" and c.merges, verdict.render())

    print()
    print("=" * 92)
    print("L7  transport and command line")
    print("=" * 92)

    class Api(gm.GhClient):
        def __init__(self, answers):
            super().__init__()
            self.answers = answers
            self.paths: list[str] = []

        def _api(self, path, method="GET", body=None):
            self.paths.append(path)
            a = self.answers(path)
            if isinstance(a, Exception):
                raise a
            return a

    api = Api(lambda p: gm.NotFound("404"))
    check("L7.1 a 404 reads as an absent file", api.file_at("x", "main") is None)
    check("L7.2 a 404 reads as an absent directory", api.dir_at("x", "main") is None)
    api = Api(lambda p: RuntimeError("500"))
    try:
        api.file_at("x", "main")
        raised = False
    except RuntimeError:
        raised = True
    check("L7.3 any other API failure raises (it is not read as nothing locked)", raised)
    api = Api(lambda p: {"type": "file", "encoding": "base64", "content": base64.b64encode(LOCKED).decode()})
    check("L7.4 file contents are base64-decoded", api.file_at("x", "main") == LOCKED)
    api = Api(lambda p: {"type": "dir"})
    try:
        api.file_at("x", "main")
        raised = False
    except RuntimeError:
        raised = True
    check("L7.5 a directory where the trust file should be raises", raised)
    api = Api(lambda p: {"total_count": 150, "workflow_runs": [lb_run()] * 100 if p.endswith("&page=1") else []})
    try:
        api.lockbox_runs(CREATED)
        raised = False
    except RuntimeError:
        raised = True
    check("L7.6 a truncated validator run list raises", raised)
    api = Api(lambda p: {"total_count": 2, "workflow_runs": [lb_run(), lb_run(rid=2)]})
    runs = api.lockbox_runs(CREATED)
    check("L7.7 the run query names the workflow, dispatch event and main",
          len(runs) == 2 and "lockbox-validation.yml/runs?event=workflow_dispatch&branch=main" in api.paths[0],
          api.paths[0])
    real_run = gm.subprocess.run
    kinds = {}
    try:
        for label, err in (("absent", "gh: Not Found (HTTP 404)"),
                           ("unresolvable", "gh: No commit found for the ref x (HTTP 404)")):
            gm.subprocess.run = lambda *a, _e=err, **k: SimpleNamespace(returncode=1, stdout="", stderr=_e)
            try:
                kinds[label] = gm.GhClient().file_at("x", "q")
            except Exception as exc:  # noqa: BLE001 - the class is what is checked
                kinds[label] = type(exc).__name__
    finally:
        gm.subprocess.run = real_run
    check("L7.9 only a plain Not Found reads as absent; an unresolvable ref raises",
          kinds == {"absent": None, "unresolvable": "RuntimeError"}, str(kinds))
    check("L7.8 the title is the one the workflow writes",
          gm.lockbox_title(NUMBER, HEAD) == f"lockbox-validation pr-{NUMBER} {HEAD}")
    seen = {}

    def fake_guarded(client, number, **kw):
        seen.update(kw)
        return gm.Verdict(False, "x", head_sha=HEAD), None

    real = gm.guarded_merge
    real_client = gm.GhClient
    gm.guarded_merge = fake_guarded
    gm.GhClient = lambda *a, **k: object()
    try:
        gm.main([str(NUMBER), "--trust-root-change"])
    finally:
        gm.guarded_merge = real
        gm.GhClient = real_client
    check("L7.9 --trust-root-change reaches the gate", seen.get("trust_root_change") is True, str(seen))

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
