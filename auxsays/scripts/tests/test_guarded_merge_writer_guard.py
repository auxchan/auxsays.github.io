#!/usr/bin/env python3
"""The merge gate refuses a pull request that edits writer-owned files while a writer is running.

On 2026-12-16 a pull request that edited a DaVinci generated record was merged while a routine
collection run was in flight. The run's writeback saw upstream_advanced, then rebase_conflict on the
same record, pushed nothing and exited 1: that cycle's evidence was lost for every product.

W1 is where "writer" and "writer-owned" come from: the workflow files, read with the writeback's
own argument parser and path matcher. W2 is the decision on the real derived lanes: a data change
with a writer running is refused, idle or code-only is not, and every unreadable answer refuses.
W3 is renames and deletions (a rename's OLD path counts). W4 is the window between the first read
and the merge. W5 is the transport. W6 is the command line on a derivation failure.

Offline: a fake GitHub client, no network, no repo writes, no sleeping.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts" / "ci" / "guarded_merge.py"
LANES_LIB = ROOT / "scripts" / "lib" / "writer_lanes.py"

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


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = mod  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


NUMBER = 77
HEAD = "c" * 40
BASE_SHA = "d" * 40
NO_SLEEP = lambda _seconds: None
COLLECT = ".github/workflows/obs-evidence-collection.yml"
INGEST = ".github/workflows/patch-ingest.yml"
DAVINCI_RECORD = "auxsays/updates/generated/2026-04-14-davinci-resolve-21.md"
CODE_FILE = "auxsays/scripts/ci/guarded_merge.py"
EVIDENCE_STORE = "auxsays/_data/consensus_evidence.yml"


def pr(changed: int | None = 1, **over) -> dict:
    base = {"state": "open", "merged": False, "draft": False, "base": {"ref": "main", "sha": BASE_SHA},
            "head": {"sha": HEAD}, "mergeable": True, "mergeable_state": "clean"}
    if changed is not None:
        base["changed_files"] = changed
    base.update(over)
    return base


def ci(conclusion: str = "success") -> dict:
    return {"id": 1, "path": ".github/workflows/ci-integrity.yml", "event": "pull_request",
            "status": "completed", "conclusion": conclusion, "head_sha": HEAD,
            "pull_requests": [{"number": NUMBER}]}


def wrun(path: str = COLLECT, status: str = "in_progress", rid: int = 5001) -> dict:
    return {"id": rid, "path": path, "status": status, "conclusion": None,
            "html_url": f"https://github.com/example/runs/{rid}"}


def f(name: str, status: str = "modified", previous: str | None = None) -> dict:
    d = {"filename": name, "status": status}
    if previous:
        d["previous_filename"] = previous
    return d


class Client:
    """Changed files, CI runs and writer runs. writer_seq: one run list per read; an Exception in
    it is raised by that read."""

    def __init__(self, files, writer_seq=((),), pr_obj=None, ci_runs=None, files_error=None):
        self.files = list(files)
        self.files_error = files_error
        self.writer_seq = [w for w in writer_seq]
        self.pr_obj = pr_obj or pr(len(self.files))
        self.ci_runs = [ci()] if ci_runs is None else ci_runs
        self.writer_reads = 0
        self.file_reads = 0
        self.merges: list[dict] = []

    def pull_request(self, number):
        return self.pr_obj

    def workflow_runs(self, head_sha):
        return list(self.ci_runs)

    def file_at(self, path, ref):
        return None

    def dir_at(self, path, ref):
        return None

    def lockbox_runs(self, created_since):
        return []

    def pull_files(self, number):
        self.file_reads += 1
        if self.files_error:
            raise RuntimeError(self.files_error)
        return list(self.files)

    def writer_runs(self):
        self.writer_reads += 1
        got = self.writer_seq[min(self.writer_reads - 1, len(self.writer_seq) - 1)]
        if isinstance(got, Exception):
            raise got
        return list(got)

    def merge(self, number, head_sha, method):
        self.merges.append({"number": number, "sha": head_sha})
        return {"sha": "m" * 40, "merged": True}


def run_suite() -> int:
    gm = load(GATE, "auxsays_guarded_merge_writer_guard_gate")
    wl = load(LANES_LIB, "auxsays_writer_lanes_under_test")

    print("=" * 92)
    print("W1  writers and their paths are read from the workflow files")
    print("=" * 92)
    lanes = gm.load_writer_lanes()
    for wf in (COLLECT, INGEST, ".github/workflows/davinci-updates.yml",
               ".github/workflows/promote-davinci-verified-reports.yml",
               ".github/workflows/assessment-import.yml"):
        check(f"W1.1 {wf.rsplit('/', 1)[-1]} is a writer", wf in lanes.workflows, str(sorted(lanes.workflows)))
    check("W1.2 non-writers are not writers (ci-integrity, pages)",
          ".github/workflows/ci-integrity.yml" not in lanes.workflows
          and ".github/workflows/pages.yml" not in lanes.workflows, str(sorted(lanes.workflows)))
    check("W1.3 the record of the 2026-12-16 loss is owned by the collection lane",
          COLLECT in lanes.owners(DAVINCI_RECORD), str(lanes.owners(DAVINCI_RECORD)))
    check("W1.4 a tracked _data evidence store is writer-owned", bool(lanes.owners(EVIDENCE_STORE)))
    check("W1.5 the ingest lane's whole-directory --allow covers any generated record",
          INGEST in lanes.owners("auxsays/updates/generated/2026-01-01-anything.md"))
    check("W1.6 code is not writer-owned", lanes.owners(CODE_FILE) == [], str(lanes.owners(CODE_FILE)))
    check("W1.7 a hand-written page outside every --allow is not writer-owned",
          lanes.owners("auxsays/_posts/2026-01-01-note.md") == [])

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "lane.yml").write_text(
            "name: lane\non: workflow_dispatch\njobs:\n  w:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - run: |\n"
            "          # --allow commented/out.yml is prose, not an argument\n"
            "          python auxsays/scripts/lib/automation_writeback.py \\\n"
            "            --message 'x # not a comment' \\\n"
            "            --allow data/owned.yml \\\n"
            "            --allow 'records/*.md'  # --allow trailing/comment.yml\n", encoding="utf-8")
        (d / "grouped.yml").write_text(
            "name: grouped\non: workflow_dispatch\nconcurrency:\n  group: auxsays-main-writeback\n"
            "jobs:\n  g:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n", encoding="utf-8")
        (d / "other.yml").write_text(
            "name: other\non: push\njobs:\n  o:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - run: |\n"
            "          # python auxsays/scripts/lib/automation_writeback.py --message m --allow ghost/x.yml\n"
            "          echo the writeback is mentioned only in a comment\n", encoding="utf-8")
        syn = wl.writer_lanes(d)
        check("W1.8 a workflow invoking the writeback is a writer", ".github/workflows/lane.yml" in syn.workflows)
        check("W1.9 a workflow in the main-writeback group is a writer even without an invocation",
              ".github/workflows/grouped.yml" in syn.workflows)
        check("W1.10 a workflow whose only writeback invocation is commented out is not a writer",
              ".github/workflows/other.yml" not in syn.workflows, str(sorted(syn.workflows)))
        check("W1.11 --allow is read through continuations and quotes",
              syn.patterns() == ["data/owned.yml", "records/*.md"], str(syn.patterns()))
        check("W1.12 a commented --allow is not an argument", syn.owners("commented/out.yml") == [])
        check("W1.13 globs match with the writeback's own matcher", syn.owners("records/a.md") != [])
        (d / "lane.yml").unlink()
        raised = False
        try:
            wl.writer_lanes(d)
        except RuntimeError:
            raised = True
        check("W1.14 a tree with no writeback --allow raises (never 'nothing is owned')", raised)
    raised = False
    with tempfile.TemporaryDirectory() as td:
        try:
            wl.writer_lanes(Path(td))
        except RuntimeError:
            raised = True
    check("W1.15 a missing workflow directory raises", raised)

    # The PowerPoint graph commits through the writeback with an allow list held in Python.
    graph_allow = [p for sc, src, name in wl.PYTHON_WRITERS if sc == "orchestrate_evidence_run.py"
                   for p in wl.python_allow(src, name)]
    unowned = [p for p in graph_allow if COLLECT not in lanes.owners(p.replace("*", "x"))]
    check("W1.16 every path the PowerPoint graph may commit is owned by the collection lane",
          bool(graph_allow) and not unowned, f"{graph_allow} unowned={unowned}")
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "lane_allow.py").write_text(
            '"""A lane module."""\nLANE_ALLOW = [\n    "py/owned.yml",  # a comment\n    "py/*.md",\n]\n',
            encoding="utf-8")
        (d / "graph.yml").write_text(
            "name: graph\non: workflow_dispatch\njobs:\n  g:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - run: |\n          python auxsays/scripts/lane_graph.py \\\n            --write\n",
            encoding="utf-8")
        (d / "jobgroup.yml").write_text(
            "name: jobgroup\non: workflow_dispatch\njobs:\n  j:\n    runs-on: ubuntu-latest\n"
            "    concurrency:\n      group: auxsays-main-writeback\n    steps:\n      - run: echo hi\n",
            encoding="utf-8")
        (d / "yamlane.yml").write_text(
            "name: yamlane\non: workflow_dispatch\njobs:\n  y:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - run: python auxsays/scripts/lib/automation_writeback.py --message m --allow y/owned.yml\n",
            encoding="utf-8")
        syn = wl.writer_lanes(d, python_writers=(("lane_graph.py", d / "lane_allow.py", "LANE_ALLOW"),))
        check("W1.17 a workflow running a Python-held writeback lane is a writer",
              ".github/workflows/graph.yml" in syn.workflows, str(sorted(syn.workflows)))
        check("W1.18 that lane's Python allow list is owned by its workflow",
              syn.owners("py/owned.yml") == [".github/workflows/graph.yml"]
              and syn.owners("py/a.md") == [".github/workflows/graph.yml"], str(syn.allow))
        check("W1.19 a workflow whose JOB is in the main-writeback group is a writer",
              ".github/workflows/jobgroup.yml" in syn.workflows, str(sorted(syn.workflows)))
        raised = False
        try:
            wl.python_allow(d / "lane_allow.py", "NOT_THERE")
        except RuntimeError:
            raised = True
        check("W1.20 a Python allow list that cannot be found raises", raised)
        (d / "named.yml").write_text(
            "name: named\non: workflow_dispatch\njobs:\n  n:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - run: ls auxsays/scripts/lib/automation_writeback.py.bak\n", encoding="utf-8")
        raised = False
        try:
            wl.writer_lanes(d, python_writers=())
        except ValueError:
            raised = True
        check("W1.21 a writeback named in a command but not invoked raises (never read as 'no lane')", raised)
    # Every Python caller of the writeback is registered, so none holds an allow list the gate misses.
    scripts = (ROOT / "scripts").resolve()
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from lib.production_sources import iter_production_sources  # noqa: PLC0415
    registered = {Path(s).resolve().relative_to(scripts).as_posix() for _sc, s, _n in wl.PYTHON_WRITERS}
    registered.add(wl.WRITEBACK_LIB.resolve().relative_to(scripts).as_posix())
    callers = sorted(src.script_rel for src in iter_production_sources(
        "**/*.py", expect=("lib/automation_writeback.py", "orchestrate_evidence_run.py"))
        if src.script_rel not in registered and "run_writeback(" in src.text)
    check("W1.22 no unregistered module calls the writeback from Python",
          callers == [] and len(registered) == 2, f"{callers} {sorted(registered)}")

    def gate(client, merge=True):
        return gm.guarded_merge(client, NUMBER, do_merge=merge, sleep=NO_SLEEP, lanes=lanes)

    print("=" * 92)
    print("W2  data change x writer state")
    print("=" * 92)
    c = Client([f(DAVINCI_RECORD)], [[wrun()]])
    v, merged = gate(c)
    check("W2.1 data change + collection run in progress is refused",
          not v.allowed and v.code == "writer_run_in_flight", v.render())
    check("W2.2 and nothing is merged", merged is None and c.merges == [], str(c.merges))
    check("W2.3 the refusal names the blocking run and its workflow",
          "5001" in v.detail and "obs-evidence-collection.yml" in v.detail, v.detail)
    check("W2.4 the refusal names the path and says to retry after the run finishes",
          DAVINCI_RECORD in v.detail and "retry after it finishes" in v.detail, v.detail)
    for status in ("queued", "pending", "waiting", "requested"):
        v, _ = gate(Client([f(DAVINCI_RECORD)], [[wrun(status=status)]]))
        check(f"W2.5 a {status} writer run also refuses", not v.allowed and v.code == "writer_run_in_flight",
              v.render())
    v, _ = gate(Client([f(EVIDENCE_STORE)], [[wrun(INGEST)]]))
    check("W2.6 a _data store change + any writer lane running is refused",
          not v.allowed and v.code == "writer_run_in_flight", v.render())

    c = Client([f(DAVINCI_RECORD)], [[]])
    v, merged = gate(c)
    check("W2.7 data change + no writer running is allowed and merged",
          v.allowed and merged is not None and len(c.merges) == 1, v.render())
    c = Client([f(DAVINCI_RECORD)], [[wrun(status="completed")]])
    v, _ = gate(c)
    check("W2.8 a finished writer run returned by the API does not block (status re-verified)",
          v.allowed, v.render())
    v, _ = gate(Client([f(DAVINCI_RECORD)], [[wrun(".github/workflows/pages.yml"),
                                                 wrun(".github/workflows/ci-integrity.yml", rid=6)]]))
    check("W2.9 a non-writer workflow running does not block", v.allowed, v.render())

    c = Client([f(CODE_FILE), f("auxsays/scripts/tests/test_x.py", "added")], [[wrun()]])
    v, merged = gate(c)
    check("W2.10 code-only change + collection run in progress is allowed and merged",
          v.allowed and merged is not None, v.render())
    check("W2.11 a code-only change never asks for the run list", c.writer_reads == 0, str(c.writer_reads))

    c = Client([f(DAVINCI_RECORD)], [RuntimeError("HTTP 502")])
    v, merged = gate(c)
    check("W2.12 data change + unreadable run list is refused (fail-closed)",
          not v.allowed and v.code == "writer_runs_unreadable" and merged is None, v.render())
    c = Client([f(CODE_FILE)], [RuntimeError("HTTP 502")])
    v, _ = gate(c)
    check("W2.13 code-only change + unreadable run list is allowed (the list is not needed)",
          v.allowed, v.render())

    c = Client([f(CODE_FILE)], [[wrun()]], pr_obj=pr(2))
    v, _ = gate(c)
    check("W2.14 a file list shorter than changed_files + writer running is refused",
          not v.allowed and v.code == "changed_paths_unknown_writer_in_flight", v.render())
    c = Client([f(CODE_FILE)], [[]], pr_obj=pr(2))
    v, _ = gate(c)
    check("W2.15 the same incomplete list with no writer running is allowed", v.allowed, v.render())
    c = Client([f(CODE_FILE)], [[wrun()]], pr_obj=pr(None))
    v, _ = gate(c)
    check("W2.16 a missing changed_files count is an incomplete list, not a code-only one",
          not v.allowed and v.code == "changed_paths_unknown_writer_in_flight", v.render())
    c = Client([], [[wrun()]], files_error="HTTP 500")
    v, _ = gate(c)
    check("W2.17 an unreadable file list + writer running is refused", not v.allowed, v.render())
    c = Client([], [RuntimeError("HTTP 502")], files_error="HTTP 500")
    v, _ = gate(c)
    check("W2.18 an unreadable file list + unreadable run list is refused",
          not v.allowed and v.code == "writer_runs_unreadable", v.render())

    c = Client([f(DAVINCI_RECORD)], [[wrun()]], ci_runs=[ci("failure")])
    v, _ = gate(c)
    check("W2.19 a red pull request is told about the red first",
          not v.allowed and v.code == "run_not_success", v.render())

    v, _ = gate(Client([f(DAVINCI_RECORD)], [[{"id": 7, "status": "in_progress"}]]))
    check("W2.20 a running run that names no workflow counts as a writer (fail-closed)",
          not v.allowed and v.code == "writer_run_in_flight", v.render())

    # A pull request that also needs (and has) a protected lock-box validation is allowed by its own
    # branch of decide(); the writer refusal must come before it.
    validator_sha = "e" * 40
    validated = {"id": 42, "path": gm.LOCKBOX_WORKFLOW_PATH, "event": gm.LOCKBOX_EVENT,
                 "head_branch": gm.LOCKBOX_BRANCH, "display_title": gm.lockbox_title(NUMBER, HEAD),
                 "created_at": "2026-01-02T00:00:00Z", "head_sha": validator_sha,
                 "triggering_actor": {"login": gm.LOCKBOX_DISPATCHER}, "actor": {"login": gm.LOCKBOX_DISPATCHER},
                 "status": "completed", "conclusion": "success"}
    box = gm.LockboxView(required=True, why="a module is locked", runs=(validated,),
                         created_at="2026-01-01T00:00:00Z", bundle_now=("trust", "data"),
                         bundle_at={validator_sha: ("trust", "data")},
                         jobs_of={42: {gm.LOCKBOX_DISCLOSURE_JOB: "success"}})
    v = gm.decide(pr(), HEAD, [ci()], number=NUMBER, lockbox=box, writers=None)
    check("W2.21 control: that lock-box view alone allows the merge",
          v.allowed and v.code == "required_ci_and_lockbox_success_for_current_head", v.render())
    busy = gm.WriterView(data_paths=((DAVINCI_RECORD, (COLLECT,)),), runs=(wrun(),))
    v = gm.decide(pr(), HEAD, [ci()], number=NUMBER, lockbox=box, writers=busy)
    check("W2.22 a lock-box-validated data change is still refused while a writer runs",
          not v.allowed and v.code == "writer_run_in_flight", v.render())

    print("=" * 92)
    print("W3  renames and deletions (a rename's old path counts)")
    print("=" * 92)
    moved = "auxsays/notes/davinci-resolve-21.md"
    v, _ = gate(Client([f(moved, "renamed", previous=DAVINCI_RECORD)], [[wrun()]]))
    check("W3.1 renaming a writer-owned record OUT of the owned paths is refused",
          not v.allowed and v.code == "writer_run_in_flight" and DAVINCI_RECORD in v.detail, v.render())
    v, _ = gate(Client([f(DAVINCI_RECORD, "renamed", previous="auxsays/notes/draft.md")], [[wrun()]]))
    check("W3.2 renaming a file INTO an owned path is refused", not v.allowed, v.render())
    v, _ = gate(Client([f(DAVINCI_RECORD, "removed")], [[wrun()]]))
    check("W3.3 deleting a writer-owned record is refused", not v.allowed, v.render())
    v, _ = gate(Client([f("auxsays/scripts/ci/new_name.py", "renamed", previous=CODE_FILE)], [[wrun()]]))
    check("W3.4 a code-only rename stays allowed", v.allowed, v.render())
    paths = gm.changed_paths([f(moved, "renamed", previous=DAVINCI_RECORD)])
    check("W3.5 changed_paths lists both sides of a rename", paths == sorted([moved, DAVINCI_RECORD]), str(paths))

    print("=" * 92)
    print("W4  the window between reading and merging")
    print("=" * 92)
    c = Client([f(DAVINCI_RECORD)], [[], [wrun()]])
    v, merged = gate(c)
    check("W4.1 a writer that starts after the first read refuses the merge",
          not v.allowed and v.code == "writer_run_in_flight" and c.merges == [], v.render())
    check("W4.2 the writers were read twice", c.writer_reads == 2, str(c.writer_reads))
    c = Client([f(DAVINCI_RECORD)], [[]])
    v, _ = gate(c, merge=False)
    check("W4.3 a report (no --merge) reads the writers once and merges nothing",
          v.allowed and c.writer_reads == 1 and c.merges == [], str(c.writer_reads))
    check("W4.4 the changed files are read once per invocation", c.file_reads == 1, str(c.file_reads))

    print("=" * 92)
    print("W5  transport")
    print("=" * 92)

    class Api(gm.GhClient):
        def __init__(self, answers):
            super().__init__()
            self.answers = answers
            self.paths: list[str] = []

        def _api(self, path, method="GET", body=None):
            self.paths.append(path)
            for key, ans in self.answers.items():
                if key in path:
                    return ans(path) if callable(ans) else ans
            raise AssertionError(f"unexpected call {path}")

    page1 = [f(f"a/{i}.py") for i in range(100)]
    pages = {"page=1": page1, "page=2": [f("b.py")]}
    api = Api({"/files?": lambda p: pages[p.rsplit("&", 1)[-1]]})
    got = api.pull_files(NUMBER)
    check("W5.1 the file list is paginated until a short page", len(got) == 101 and len(api.paths) == 2,
          f"{len(got)} {api.paths}")
    check("W5.2 it asks for this pull request's files", all(f"pulls/{NUMBER}/files" in p for p in api.paths))

    def runs_of(path):
        status = path.split("status=")[1].split("&")[0]
        # A distinct, deterministic id per status (hash() is salted per process, and two equal ids
        # would be deduplicated into one run).
        rid = 100 + gm.WRITER_RUN_STATUSES.index(status)
        return {"total_count": 1, "workflow_runs": [wrun(status=status, rid=rid)]}
    api = Api({"actions/runs?": runs_of})
    got = api.writer_runs()
    asked = [p.split("status=")[1].split("&")[0] for p in api.paths]
    check("W5.3 every unfinished status is asked for, earliest state first",
          asked == ["requested", "pending", "queued", "waiting", "in_progress"], str(asked))
    check("W5.4 each status contributes its runs", len(got) == 5, str(len(got)))
    check("W5.5 the run query is repository-wide (not one call per workflow)",
          all(p.startswith("actions/runs?") for p in api.paths), str(api.paths))
    api = Api({"actions/runs?": {"total_count": 101, "workflow_runs": [wrun()] * 100}})
    raised = False
    try:
        api.writer_runs()
    except RuntimeError:
        raised = True
    check("W5.6 a truncated run list raises", raised)
    api = Api({"actions/runs?": {"workflow_runs": []}})
    raised = False
    try:
        api.writer_runs()
    except RuntimeError:
        raised = True
    check("W5.7 a run list with no total raises", raised)
    api = Api({"actions/runs?": {"total_count": 1, "workflow_runs": [wrun(rid=9)]}})
    check("W5.8 a run seen under two statuses is counted once", len(api.writer_runs()) == 1)
    api = Api({"actions/runs?": {"total_count": 2, "workflow_runs": [{"status": "queued"}, {"status": "queued"}]}})
    check("W5.9 runs without an id are never merged into one another", len(api.writer_runs()) == 10)

    print("=" * 92)
    print("W6  a derivation failure is never a pass")
    print("=" * 92)
    real_loader, real_client = gm.load_writer_lanes, gm.GhClient
    try:
        def broken():
            raise RuntimeError("workflow files unreadable")
        gm.load_writer_lanes = broken
        raised = False
        try:
            gm.guarded_merge(Client([f(CODE_FILE)]), NUMBER, do_merge=True, sleep=NO_SLEEP)
        except RuntimeError:
            raised = True
        check("W6.1 guarded_merge raises when the lanes cannot be derived", raised)
        gm.GhClient = lambda *a, **k: Client([f(CODE_FILE)])
        rc = gm.main([str(NUMBER), "--merge"])
        check("W6.2 the command line exits ERROR (2), not ALLOW", rc == gm.ERROR, str(rc))
    finally:
        gm.load_writer_lanes, gm.GhClient = real_loader, real_client
    return 0


def main() -> int:
    try:
        run_suite()
    except Exception:  # a crashed suite is a failure, reported
        check("suite ran to completion", False, traceback.format_exc()[-800:])
    print()
    if FAILURES:
        print("Failed: " + "; ".join(FAILURES)[:2000])
    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
