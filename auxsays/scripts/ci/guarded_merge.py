#!/usr/bin/env python3
"""The merge authority. A pull request may not be merged while its CI is red.

AUX-013 existed because that rule was only ever written down. On 2026-10-07 it was
broken exactly as predicted: ci-integrity run 37626793286 concluded failure at
13:29:27Z for PR #163, and #163 merged nineteen seconds later at 13:29:46Z. The
status was read and the merge was issued as one uninterrupted gesture, so nothing
stood between knowing and doing.

Server-side enforcement was measured and is unavailable here; see AUX-013 in
docs/ENGINEERING_LEDGER.md for the four probes. This script is the repo-owned
substitute, and its whole design is that reading and merging are separated by a
gate the command line cannot route around:

  * the required run is resolved for the EXACT current head SHA, never for a branch
  * each matching run has its own head_sha re-verified, so a filter is not trusted
  * red and green are read asymmetrically: a FAILING run vetoes whatever event
    produced it, while the green must come from this pull request's own
    pull_request run -- otherwise cancelling the real run and dispatching the
    same workflow by hand would mint a pass
  * absence of a run is a refusal, never a pass, and a truncated page is absence
  * the head AND the CI result are both re-read immediately before merging, and the
    merge carries the SHA as a lease so the server refuses it if the head moved

The CLI takes a pull request number and --merge. It deliberately exposes no way to
name a different workflow, base or repository: an adversarial review pointed out
that --workflow turned this script into its own override flag, because every other
workflow in the repo is green on every commit by virtue of never having run.

Known residuals are named in AUX-013. The largest: a green run proves the workflow
file IN THE PULL REQUEST passed, so a pull request that edits ci-integrity.yml
supplies its own verdict. That is true of PR-triggered CI generally.

ENCRYPTED MODULES. Pull-request CI runs without the decryption key, so once anything is
locked it cannot prove the locked code works. While the trust file lists a locked or
shadow module at the live tip of main, at the pull request's base OR at its head, this
gate also requires a green run of the protected validator (lockbox-validation.yml)
dispatched by the owner from main for EXACTLY this pull request and head, whose
`disclosure` job (the scan for readable copies of locked code) succeeded, and refuses
when the trust file or the bundle on main changed after that run. A change to the
verify keys or the bundle formats needs --trust-root-change as well, even while nothing is
locked. Apart from that acknowledgment, with nothing locked anywhere the verdict is the one
this gate gave before the lock box existed.
This is a convention the automation keeps, not a server-side gate: `gh pr merge` or a
direct push still bypasses it.

WRITERS IN FLIGHT. A collection or ingest lane commits its output with automation_writeback.py,
which rebases onto main before pushing. A pull request that edits one of the files a lane commits,
merged while that lane runs, makes the lane's rebase conflict, and the lane then drops its whole
cycle. So when the pull request changes a path some writer's `--allow` covers (a rename's OLD path
counts: the list is read with no rename folding) and a run of any writer workflow has not finished,
the gate refuses and names the run; retry once it has finished. A pull request that changes no
writer-owned path never asks for the run list and is unaffected. When the run list cannot be read
for a pull request that does (or whose file list is incomplete), the gate refuses. The writer set
and the owned paths are derived from the workflow files (lib/writer_lanes.py), not copied here.
Residuals: the lanes are read from the checkout this script runs from, not from main, so run it
from an up-to-date main checkout (a stale tree, or a branch that edits a writer's `--allow`, is
judged by its own view of the lanes). The derivation needs PyYAML; without it every pull request
exits 2 (an error, never an allow).
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = "auxchan/auxsays.github.io"
GOVERNED_WORKFLOW_PATH = ".github/workflows/ci-integrity.yml"
GOVERNED_EVENT = "pull_request"
EXPECTED_BASE = "main"
MERGE_METHOD = "squash"

# Exit codes. 1 is a refusal (the normal, useful outcome); 2 is this script failing.
ALLOWED = 0
REFUSED = 1
ERROR = 2

# GitHub computes `mergeable` asynchronously and answers null until it has. Null is
# not a refusal to accept at face value, it is a question not yet answered, so the
# gate asks again a bounded number of times before giving up. Without this the first
# invocation on a fresh head usually refuses, which teaches people to use gh instead.
MERGEABILITY_ATTEMPTS = 4
MERGEABILITY_WAIT_SECONDS = 2.0

# A run in any of these states has not decided yet. Merging now would be merging
# into the unknown, so it is a refusal rather than a wait.
NON_TERMINAL = frozenset({"queued", "in_progress", "waiting", "pending", "requested"})

# Conclusions that are a positive red signal for this exact commit. A later run with
# a new id never erases one of these. (A re-run of the SAME run does replace its
# conclusion in place -- GitHub reports only the latest attempt -- so this protects
# against dispatching a second run, not against re-running the first.)
FAILING = frozenset({"failure", "timed_out", "startup_failure", "action_required"})

# Terminal but not evidence of success. Green must be asserted, not inferred from
# the absence of red: a skipped or cancelled run proves nothing was verified.
INCONCLUSIVE = frozenset({"cancelled", "skipped", "neutral", "stale"})

# The protected validator. Its runs are selected by path, event, branch, run title, creation time
# and the account that triggered them; the run's own head_sha is the main commit it validated against.
LOCKBOX_WORKFLOW_PATH = ".github/workflows/lockbox-validation.yml"
LOCKBOX_EVENT = "workflow_dispatch"
LOCKBOX_BRANCH = "main"
LOCKBOX_DISPATCHER = "auxchan"
LOCKBOX_TRUST_PATH = "auxsays/scripts/lib/lockbox_trust.json"
LOCKBOX_DATA_PATH = "auxsays/scripts/lockbox_data"
LOCKBOX_LIB = Path(__file__).resolve().parents[1] / "lib" / "lockbox.py"
LOCKBOX_RUN_PAGES = 10
# The validator job that scans the change for readable locked code; a run whose disclosure scan
# did not succeed never clears a head.
LOCKBOX_DISCLOSURE_JOB = "disclosure"

# Writers in flight. The run list is read one status at a time (the API filters on one), in the
# order a run moves through them, so a run that stays unfinished for the whole read is seen at
# least once even while it advances. None of the writer workflows uses a deployment environment,
# so a writer run never goes back to `waiting` once it is running.
WRITER_LANES_LIB = Path(__file__).resolve().parents[1] / "lib" / "writer_lanes.py"
WRITER_RUN_STATUSES = ("requested", "pending", "queued", "waiting", "in_progress")
PR_FILE_PAGES = 30  # the API lists at most 3000 files of a pull request, 100 a page


def lockbox_title(number: int, head_sha: str) -> str:
    """The run title lockbox-validation.yml gives a dispatch for this pull request and head."""
    return f"lockbox-validation pr-{number} {head_sha}"


class NotFound(RuntimeError):
    """The API answered 404: the thing asked for does not exist at that ref."""


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    code: str
    detail: str = ""
    head_sha: str | None = None
    runs: tuple = field(default=())

    def render(self) -> str:
        word = "ALLOW" if self.allowed else "REFUSE"
        head = (self.head_sha or "?")[:12]
        return f"{word}  {self.code}  head={head}  {self.detail}".rstrip()


class GhClient:
    """Thin gh-api transport. Replaced wholesale by the tests."""

    def __init__(self, repo: str = REPO) -> None:
        self.repo = repo

    def _api(self, path: str, method: str = "GET", body: dict | None = None) -> dict:
        cmd = ["gh", "api", "-X", method, f"repos/{self.repo}/{path}"]
        if body is not None:
            cmd += ["--input", "-"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace",
                              input=json.dumps(body) if body is not None else None)
        if proc.returncode != 0:
            # Only a plain "Not Found" means absent. Another 404 (an unresolvable ref says "No
            # commit found for the ref") is an error, never "nothing locked there".
            kind = NotFound if "Not Found (HTTP 404)" in (proc.stderr or "") else RuntimeError
            raise kind(f"gh api {method} {path} failed: {proc.stderr.strip()[:400]}")
        return json.loads(proc.stdout or "{}")

    def pull_request(self, number: int) -> dict:
        return self._api(f"pulls/{number}")

    def file_at(self, path: str, ref: str) -> bytes | None:
        """The file's bytes at ``ref``; None when it does not exist there. Any other answer raises."""
        try:
            doc = self._api(f"contents/{path}?ref={ref}")
        except NotFound:
            return None
        if not isinstance(doc, dict) or doc.get("type") != "file" or doc.get("encoding") != "base64":
            raise RuntimeError(f"{path} at {ref} is not a readable file")
        return base64.b64decode(doc.get("content") or "")

    def dir_at(self, path: str, ref: str) -> tuple | None:
        """(name, type, git sha) of every entry of the directory at ``ref``; None when absent."""
        try:
            doc = self._api(f"contents/{path}?ref={ref}")
        except NotFound:
            return None
        if not isinstance(doc, list):
            raise RuntimeError(f"{path} at {ref} is not a directory")
        return tuple(sorted((str(e.get("name")), str(e.get("type")), str(e.get("sha"))) for e in doc))

    def lockbox_runs(self, created_since: str) -> list[dict]:
        """Every dispatch run of the validator on main created at or after ``created_since``. A list
        shorter than the API's total raises: a missing run could be the failing one."""
        name = LOCKBOX_WORKFLOW_PATH.rsplit("/", 1)[-1]
        runs: list[dict] = []
        total = None
        for page in range(1, LOCKBOX_RUN_PAGES + 1):
            data = self._api(f"actions/workflows/{name}/runs?event={LOCKBOX_EVENT}&branch={LOCKBOX_BRANCH}"
                             f"&created=%3E%3D{created_since}&per_page=100&page={page}")
            batch = list(data.get("workflow_runs") or [])
            total = data.get("total_count")
            runs += batch
            if not isinstance(total, int) or len(runs) >= total or not batch:
                break
        if not isinstance(total, int) or total > len(runs):
            raise RuntimeError(f"validator run list truncated: {len(runs)} of {total} returned")
        return runs

    def run_jobs(self, run_id) -> list[dict]:
        """Every job of the latest attempt of one run. A list shorter than the API's total raises."""
        jobs: list[dict] = []
        total = None
        for page in range(1, LOCKBOX_RUN_PAGES + 1):
            data = self._api(f"actions/runs/{run_id}/jobs?filter=latest&per_page=100&page={page}")
            batch = list(data.get("jobs") or [])
            total = data.get("total_count")
            jobs += batch
            if not isinstance(total, int) or len(jobs) >= total or not batch:
                break
        if not isinstance(total, int) or total > len(jobs):
            raise RuntimeError(f"job list of run {run_id} truncated: {len(jobs)} of {total} returned")
        return jobs

    def workflow_runs(self, head_sha: str) -> list[dict]:
        # Query BY SHA. There is no branch in this request on purpose: a branch
        # name would happily hand back a green run for a commit nobody is merging.
        page = self._api(f"actions/runs?head_sha={head_sha}&per_page=100")
        runs = list(page.get("workflow_runs") or [])
        total = page.get("total_count")
        if isinstance(total, int) and total > len(runs):
            # The list is newest-first, so a truncated page drops the OLDEST runs --
            # exactly where an earlier red would be. A partial answer is not an answer.
            raise RuntimeError(
                f"run list truncated for {head_sha[:12]}: {len(runs)} of {total} returned")
        return runs

    def pull_files(self, number: int) -> list[dict]:
        """Every changed file of the pull request (filename, status, previous_filename for a
        rename). The gate compares the count with the pull request's changed_files."""
        files: list[dict] = []
        for page in range(1, PR_FILE_PAGES + 1):
            batch = self._api(f"pulls/{number}/files?per_page=100&page={page}")
            if not isinstance(batch, list):
                raise RuntimeError(f"file list of pull request {number} is not a list")
            files += batch
            if len(batch) < 100:
                break
        return files

    def writer_runs(self) -> list[dict]:
        """Every unfinished run in the repository, one status at a time. A page shorter than the
        API's total raises: the missing run could be the writer."""
        runs: dict = {}
        for status in WRITER_RUN_STATUSES:
            data = self._api(f"actions/runs?status={status}&per_page=100")
            batch = list(data.get("workflow_runs") or [])
            total = data.get("total_count")
            if not isinstance(total, int) or total > len(batch):
                raise RuntimeError(f"{status} run list truncated: {len(batch)} of {total} returned")
            for r in batch:
                rid = r.get("id")  # a run with no id is never merged into another one
                runs.setdefault(rid if rid is not None else ("no id", len(runs)), r)
        return list(runs.values())

    def merge(self, number: int, head_sha: str, method: str) -> dict:
        # sha is the lease. GitHub refuses with 409 if the head is no longer this.
        return self._api(f"pulls/{number}/merge", method="PUT",
                         body={"sha": head_sha, "merge_method": method})


def commit_runs(runs: list[dict], head_sha: str,
                workflow_path: str = GOVERNED_WORKFLOW_PATH) -> list[dict]:
    """Every run of the governed workflow for EXACTLY this commit, whatever triggered it.

    Red is read from this wider set and green from the narrower one below. The
    asymmetry is deliberate: a failure is a fact about the commit no matter which
    event produced it, while a pass has to be the pass this pull request earned.
    """
    return [r for r in runs
            if (r.get("path") or "") == workflow_path
            and (r.get("head_sha") or "") == head_sha]


def governed_runs(runs: list[dict], head_sha: str, number: int | None = None,
                  workflow_path: str = GOVERNED_WORKFLOW_PATH) -> list[dict]:
    """The runs of the governed workflow that belong to EXACTLY this commit.

    Each run has its own head_sha compared here even though the API was asked to
    filter by it. A query parameter is a request, not a guarantee, and the one thing
    this gate must never do is accept a verdict earned by a different commit.

    The event must be pull_request. The same workflow dispatched by hand on the same
    commit is a different question being answered, and accepting it would let anyone
    manufacture a green for a head whose pull-request CI never passed.

    A run names the pull requests it belongs to. When that list is populated it must
    contain this one -- two pull requests can share a head branch with different
    bases, and only one of them was actually tested. When it is empty GitHub is not
    telling us, and an empty list is not evidence of a mismatch.
    """
    kept = []
    for r in runs:
        if (r.get("path") or "") != workflow_path:
            continue
        if (r.get("head_sha") or "") != head_sha:
            continue
        if (r.get("event") or "") != GOVERNED_EVENT:
            continue
        attached = [p.get("number") for p in (r.get("pull_requests") or [])]
        if number is not None and attached and number not in attached:
            continue
        kept.append(r)
    return kept


# ------------------------------------------------------------------------------- lock box
@dataclass(frozen=True)
class LockboxView:
    """What the gate read about the lock box for one pull request and head. Built by
    lockbox_view(); decide() turns it into refusals."""
    required: bool
    why: str = ""
    trust_root_change: bool = False
    acknowledged: bool = False
    runs: tuple = ()
    created_at: str = ""
    bundle_now: tuple | None = None
    bundle_at: dict = field(default_factory=dict)
    # run id -> {job name: conclusion} of each successful validator run for this head
    jobs_of: dict = field(default_factory=dict)


NOT_REQUIRED = LockboxView(required=False, why="nothing locked at main, base or head")


def _load_lockbox():
    spec = importlib.util.spec_from_file_location("auxsays_guarded_merge_lockbox", LOCKBOX_LIB)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {LOCKBOX_LIB}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def trust_facts(raw: bytes | None, parse) -> tuple | None:
    """(locked and shadow names, trust roots) of a trust file's bytes. An absent file is nothing
    locked with no roots; a malformed one is None, which the caller treats as locked."""
    if raw is None:
        return frozenset(), None
    try:
        t = parse(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    roots = json.dumps({"verify_keys": t["verify_keys"], "formats": sorted(t["formats"])},
                       sort_keys=True)
    return frozenset(t["locked_modules"]) | frozenset(t["shadow_modules"]), roots


def lockbox_candidates(runs, number: int | None, head_sha: str, created_at: str) -> list[dict]:
    """Validator runs that answer for EXACTLY this pull request and head: the validator's path,
    dispatched on main, under this title, created after the pull request, started AND triggered by
    the owner. Runs anyone else started or re-ran are ignored entirely: the validator refuses them before any keyed
    job, so neither their red nor their green says anything about this commit."""
    title = lockbox_title(number, head_sha) if number is not None else None
    kept = []
    for r in runs:
        if (r.get("path") or "") != LOCKBOX_WORKFLOW_PATH or (r.get("event") or "") != LOCKBOX_EVENT:
            continue
        if (r.get("head_branch") or "") != LOCKBOX_BRANCH or title is None:
            continue
        if (r.get("display_title") or "") != title:
            continue
        if not created_at or not r.get("created_at") or str(r["created_at"]) < created_at:
            continue
        if ((r.get("triggering_actor") or {}).get("login") or "") != LOCKBOX_DISPATCHER:
            continue
        if ((r.get("actor") or {}).get("login") or "") != LOCKBOX_DISPATCHER:
            continue
        kept.append(r)
    return kept


def bundle_fingerprint(client, ref: str) -> tuple:
    return (client.file_at(LOCKBOX_TRUST_PATH, ref), client.dir_at(LOCKBOX_DATA_PATH, ref))


def lockbox_view(client, pr: dict, head_sha: str, number: int, *, acknowledged: bool = False,
                 parse=None) -> LockboxView:
    """Read the trust file at the live tip of main, at the base and at the head, and, when anything
    is locked at any of them, the validator runs and the bundle they validated against."""
    parse = parse or _load_lockbox().parse_trust
    refs = {"main": EXPECTED_BASE, "base": ((pr.get("base") or {}).get("sha")) or "", "head": head_sha}
    facts = {k: (trust_facts(client.file_at(LOCKBOX_TRUST_PATH, ref), parse) if ref else None)
             for k, ref in refs.items()}
    locked_at = [k for k, f in facts.items() if f is None or f[0]]
    if any(f is None for f in facts.values()):
        roots_change = True
    else:
        roots_change = facts["base"][1] != facts["head"][1] and facts["head"][1] != facts["main"][1]
    if not locked_at:
        return LockboxView(required=False, why=NOT_REQUIRED.why, trust_root_change=roots_change,
                           acknowledged=acknowledged)
    created_at = str(pr.get("created_at") or "")
    runs = tuple(client.lockbox_runs(created_at)) if created_at else ()
    now = bundle_fingerprint(client, EXPECTED_BASE)
    at, jobs_of = {}, {}
    for r in lockbox_candidates(runs, number, head_sha, created_at):
        sha = r.get("head_sha") or ""
        if (r.get("conclusion") or "").lower() == "success":
            jobs_of[r.get("id")] = {str(j.get("name")): (j.get("conclusion") or "").lower()
                                    for j in client.run_jobs(r.get("id"))}
            if sha and sha not in at:
                at[sha] = bundle_fingerprint(client, sha)
    return LockboxView(required=True, why="locked at " + ", ".join(locked_at),
                       trust_root_change=roots_change, acknowledged=acknowledged, runs=runs,
                       created_at=created_at, bundle_now=now, bundle_at=at, jobs_of=jobs_of)


def lockbox_refusal(view: LockboxView, number: int | None, head_sha: str) -> tuple[str, str] | None:
    """(code, detail) when the lock box forbids this merge, else None. Pure."""
    if view.trust_root_change and not view.acknowledged:
        return ("lockbox_trust_root_change_unacknowledged",
                "this change alters the lock-box verify keys or bundle formats; check them, then "
                "re-run with --trust-root-change")
    if not view.required:
        return None
    mine = lockbox_candidates(view.runs, number, head_sha, view.created_at)
    conclusions = [(r.get("conclusion") or "").lower() for r in mine]
    red = sorted({c for c in conclusions if c in FAILING})
    if red:
        return ("lockbox_validation_failed", f"a validator run failed for this head: {', '.join(red)}; "
                "re-run that run once the cause is fixed (a new dispatch does not clear it)")
    if not mine:
        return ("lockbox_validation_missing",
                f"{view.why}: no owner-dispatched {LOCKBOX_WORKFLOW_PATH} run on main is titled "
                f"'{lockbox_title(number, head_sha) if number is not None else '?'}'")
    pending = [r for r in mine if (r.get("status") or "").lower() in NON_TERMINAL or not r.get("conclusion")]
    if pending:
        return ("lockbox_validation_incomplete",
                "still deciding: " + ", ".join(f"{r.get('id')}:{r.get('status')}" for r in pending[:4]))
    unknown = sorted({c for c in conclusions if c != "success" and c not in INCONCLUSIVE})
    if unknown:
        return "lockbox_validation_not_success", f"unrecognised conclusion: {', '.join(unknown)}"
    if "success" not in conclusions:
        if set(conclusions) == {"cancelled"}:
            return "lockbox_validation_rerun_needed", "every validator run was cancelled; dispatch it again"
        return ("lockbox_validation_not_success",
                f"no successful validator run; conclusions={', '.join(sorted(set(conclusions)))}")
    fresh = [r for r in mine if (r.get("conclusion") or "").lower() == "success"
             and r.get("head_sha") and r["head_sha"] in view.bundle_at
             and view.bundle_at[r["head_sha"]] == view.bundle_now]
    if not fresh:
        return ("lockbox_bundle_changed_since_validation",
                "the trust file or the bundle on main changed after the validator ran; dispatch it again")
    if not any((view.jobs_of.get(r.get("id")) or {}).get(LOCKBOX_DISCLOSURE_JOB) == "success" for r in fresh):
        return ("lockbox_disclosure_not_success",
                f"no fresh successful validator run has a successful '{LOCKBOX_DISCLOSURE_JOB}' job for this "
                "head; dispatch the validator again")
    return None


# ------------------------------------------------------------------------------- writers in flight
@dataclass(frozen=True)
class WriterView:
    """What the gate read about writers for one pull request. Built by writer_view(); decide()
    turns it into refusals.

    data_paths: (changed path, owning workflows) for each changed path a writer's --allow covers.
    paths_complete: the file list was read and its length equals the pull request's changed_files.
    runs: the unfinished runs of writer workflows (None when they were not asked for).
    runs_error: why the run list could not be read ("" when it was, or was not needed)."""
    data_paths: tuple = ()
    paths_complete: bool = True
    paths_error: str = ""
    runs: tuple | None = None
    runs_error: str = ""


def changed_paths(files: list[dict]) -> list[str]:
    """Every path the pull request touches. A rename contributes BOTH its new and its old path:
    folding a rename into its destination would hide that a writer-owned file was moved away."""
    paths = set()
    for f in files:
        for key in ("filename", "previous_filename"):
            p = f.get(key)
            if p:
                paths.add(str(p).replace("\\", "/"))
    return sorted(paths)


def load_writer_lanes():
    spec = importlib.util.spec_from_file_location("auxsays_guarded_merge_writer_lanes", WRITER_LANES_LIB)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {WRITER_LANES_LIB}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod.writer_lanes()


def read_pull_files(client, number: int) -> tuple[list[dict], str]:
    """(files, "") or ([], why). An unreadable file list is never a code-only pull request."""
    try:
        return list(client.pull_files(number)), ""
    except Exception as exc:
        return [], str(exc)[:200] or exc.__class__.__name__


def writer_view(client, pr: dict, lanes, files: list[dict], files_error: str = "") -> WriterView:
    """Given the changed files, read the unfinished writer runs, but only when the files touch a
    writer-owned path or are not known completely."""
    paths_error = files_error
    expected = pr.get("changed_files")
    complete = not paths_error and isinstance(expected, int) and len(files) == expected
    if not paths_error and not complete:
        paths_error = f"read {len(files)} changed file(s), the pull request reports {expected}"
    data = tuple((p, tuple(lanes.owners(p))) for p in changed_paths(files) if lanes.owners(p))
    if complete and not data:
        return WriterView(data_paths=(), paths_complete=True)
    try:
        listed = client.writer_runs()
    except Exception as exc:  # never "no writer is running"
        return WriterView(data_paths=data, paths_complete=complete, paths_error=paths_error,
                          runs=None, runs_error=str(exc)[:200] or exc.__class__.__name__)
    # A run that names no workflow path could be a writer: it counts as one (a change in the API's
    # shape must refuse, not wave a data change through).
    mine = tuple(r for r in listed
                 if (not r.get("path") or r.get("path") in lanes.workflows)
                 and (r.get("status") or "").lower() in NON_TERMINAL)
    return WriterView(data_paths=data, paths_complete=complete, paths_error=paths_error, runs=mine)


def _describe_run(r: dict) -> str:
    name = (r.get("path") or "?").rsplit("/", 1)[-1]
    url = r.get("html_url") or ""
    return f"run {r.get('id')} ({name}, {r.get('status')})" + (f" {url}" if url else "")


def writer_refusal(view: WriterView | None) -> tuple[str, str] | None:
    """(code, detail) when a writer in flight forbids this merge, else None. Pure."""
    if view is None or (view.paths_complete and not view.data_paths):
        return None
    if view.data_paths:
        shown = ", ".join(f"{p} ({'/'.join(w.rsplit('/', 1)[-1] for w in owners)})"
                          for p, owners in view.data_paths[:3])
        more = f" and {len(view.data_paths) - 3} more" if len(view.data_paths) > 3 else ""
        why = f"this pull request changes writer-owned path(s): {shown}{more}"
    else:
        why = f"the changed-file list is incomplete ({view.paths_error})"
    if view.runs is None:
        return ("writer_runs_unreadable",
                f"{why}, and the list of running writers could not be read ({view.runs_error}); "
                "retry when it can be read")
    if view.runs:
        runs = "; ".join(_describe_run(r) for r in view.runs[:4])
        code = "writer_run_in_flight" if view.data_paths else "changed_paths_unknown_writer_in_flight"
        return (code, f"{why}, and a writer is running: {runs}. Merging now would make its writeback "
                      "conflict and drop its cycle; retry after it finishes")
    return None


def decide(pr: dict, head_sha: str | None, runs: list[dict], *, number: int | None = None,
           base: str = EXPECTED_BASE, workflow_path: str = GOVERNED_WORKFLOW_PATH,
           lockbox: LockboxView | None = None, writers: WriterView | None = None) -> Verdict:
    """Pure. Every refusal this gate can issue is decided here and nowhere else. guarded_merge()
    always passes the lock-box view it read; None (direct callers only) means not required."""
    if not head_sha:
        return Verdict(False, "no_head_sha", "the pull request head could not be resolved")

    state = (pr.get("state") or "").lower()
    if state != "open":
        merged = " (already merged)" if pr.get("merged") else ""
        return Verdict(False, "pr_not_open", f"state={state or 'unknown'}{merged}", head_sha)

    if pr.get("draft"):
        return Verdict(False, "pr_is_draft", "a draft pull request is not a merge candidate", head_sha)

    actual_base = ((pr.get("base") or {}).get("ref")) or ""
    if actual_base != base:
        return Verdict(False, "wrong_base", f"base={actual_base or 'unknown'} expected={base}", head_sha)

    merge_state = pr.get("mergeable_state") or "unknown"
    if pr.get("mergeable") is None:
        return Verdict(False, "mergeability_unknown",
                       "GitHub has not finished computing mergeability", head_sha)
    if pr.get("mergeable") is not True:
        return Verdict(False, "pr_not_mergeable",
                       f"mergeable=false mergeable_state={merge_state}", head_sha)

    for_commit = commit_runs(runs, head_sha, workflow_path)
    # A failing run vetoes first, before the gate even asks whether the run it wants
    # exists. Reporting "no required run" for a commit that demonstrably failed would
    # describe the weaker fact.
    red = sorted({(r.get("conclusion") or "").lower() for r in for_commit
                  if (r.get("conclusion") or "").lower() in FAILING})
    if red:
        return Verdict(False, "run_not_success",
                       f"this commit has a failing run: {', '.join(red)}",
                       head_sha, tuple(for_commit))

    mine = governed_runs(runs, head_sha, number, workflow_path)
    if not mine:
        return Verdict(False, "no_required_run",
                       f"no {workflow_path} {GOVERNED_EVENT} run exists for this commit", head_sha)

    pending = [r for r in mine
               if (r.get("status") or "").lower() in NON_TERMINAL or not r.get("conclusion")]
    if pending:
        shown = ", ".join(f"{r.get('id')}:{r.get('status')}" for r in pending[:4])
        return Verdict(False, "run_incomplete", f"still deciding: {shown}", head_sha, tuple(mine))

    conclusions = [(r.get("conclusion") or "").lower() for r in mine]
    if "success" not in conclusions:
        seen = ", ".join(sorted(set(conclusions))) or "none"
        return Verdict(False, "run_not_success",
                       f"no successful run; conclusions={seen}", head_sha, tuple(mine))

    unknown = sorted({c for c in conclusions if c != "success" and c not in INCONCLUSIVE})
    if unknown:
        return Verdict(False, "run_conclusion_unrecognised",
                       f"unrecognised conclusion: {', '.join(unknown)}", head_sha, tuple(mine))

    if lockbox is not None:
        refused = lockbox_refusal(lockbox, number, head_sha)
        if refused:
            return Verdict(False, refused[0], refused[1], head_sha, tuple(mine))

    # Checked last: it is the only refusal that clears by itself, so a pull request that is also
    # red is told about the red first.
    refused = writer_refusal(writers)
    if refused:
        return Verdict(False, refused[0], refused[1], head_sha, tuple(mine))

    if lockbox is not None:
        if lockbox.required:
            return Verdict(True, "required_ci_and_lockbox_success_for_current_head",
                           f"{len(mine)} governed run(s) green for this commit and a protected "
                           f"validation of it; mergeable_state={merge_state}", head_sha, tuple(mine))

    # mergeable_state is reported, not gated. "behind" means the base moved since CI
    # ran, which in this repo is normal: four workflows push to main all day. See the
    # residual in AUX-013 -- refusing it would mean rebasing before every merge.
    return Verdict(True, "required_ci_success_for_current_head",
                   f"{len(mine)} governed run(s) green for this commit; "
                   f"mergeable_state={merge_state}", head_sha, tuple(mine))


def read_pull_request(client, number: int, *, sleep=time.sleep) -> dict:
    """Read the pull request, giving GitHub a bounded chance to compute mergeability."""
    pr = client.pull_request(number)
    for _ in range(MERGEABILITY_ATTEMPTS - 1):
        if pr.get("mergeable") is not None or (pr.get("state") or "").lower() != "open":
            return pr
        sleep(MERGEABILITY_WAIT_SECONDS)
        pr = client.pull_request(number)
    return pr


def _view(client, pr: dict, head: str | None, number: int, acknowledged: bool) -> LockboxView:
    if not head:
        return LockboxView(required=False, why=NOT_REQUIRED.why, acknowledged=acknowledged)
    return lockbox_view(client, pr, head, number, acknowledged=acknowledged)


def guarded_merge(client, number: int, *, base: str = EXPECTED_BASE,
                  workflow_path: str = GOVERNED_WORKFLOW_PATH,
                  method: str = MERGE_METHOD, do_merge: bool = False, sleep=time.sleep,
                  trust_root_change: bool = False, lanes=None):
    """Read, gate, re-read everything, then merge under a lease. ``lanes`` (tests only) replaces
    the writer lanes derived from the workflow files."""
    lanes = lanes if lanes is not None else load_writer_lanes()
    pr = read_pull_request(client, number, sleep=sleep)
    head = ((pr.get("head") or {}).get("sha")) or None
    runs = client.workflow_runs(head) if head else []
    view = _view(client, pr, head, number, trust_root_change)
    files, files_error = read_pull_files(client, number)
    writers = writer_view(client, pr, lanes, files, files_error)
    verdict = decide(pr, head, runs, number=number, base=base, workflow_path=workflow_path,
                     lockbox=view, writers=writers)

    if not verdict.allowed or not do_merge:
        return verdict, None

    # The window between deciding and merging is the one #163 fell through. BOTH
    # halves of the view are re-read: the pull request and the CI result. Re-reading
    # only the head would leave a second window of the same shape, because a run can
    # be re-run to red while its commit stands still.
    fresh = read_pull_request(client, number, sleep=sleep)
    fresh_head = ((fresh.get("head") or {}).get("sha")) or None
    if fresh_head != head:
        moved = f"head changed {str(head)[:12]} to {str(fresh_head)[:12]} after CI was read"
        return Verdict(False, "head_moved", moved, head, verdict.runs), None

    fresh_runs = client.workflow_runs(fresh_head)
    fresh_view = _view(client, fresh, fresh_head, number, trust_root_change)
    # The head did not move, so the changed files are the ones already read; the writers are read
    # again, because a lane can start between the two reads.
    fresh_writers = writer_view(client, fresh, lanes, files, files_error)
    reaffirmed = decide(fresh, fresh_head, fresh_runs, number=number, base=base,
                        workflow_path=workflow_path, lockbox=fresh_view, writers=fresh_writers)
    if not reaffirmed.allowed:
        return reaffirmed, None

    try:
        result = client.merge(number, head_sha=head, method=method)
    except RuntimeError as exc:
        # The server declined the lease, or the merge otherwise failed. That is a
        # refusal to merge, not this script malfunctioning, so it exits 1 and says why.
        return Verdict(False, "merge_declined_by_server", str(exc)[:300], head,
                       reaffirmed.runs), None
    return reaffirmed, result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Refuse to merge a pull request whose required CI is not green for its head.")
    ap.add_argument("pr", type=int, help="pull request number")
    ap.add_argument("--merge", action="store_true",
                    help="merge if and only if the gate allows it (default: report the verdict)")
    # An acknowledgment, not an override: it only satisfies the one refusal that asks for it,
    # and only after the verify keys or formats were checked by hand.
    ap.add_argument("--trust-root-change", action="store_true",
                    help="acknowledge that this pull request changes the lock-box verify keys or "
                         "bundle formats")
    # Nothing else. --workflow, --base and --repo used to live here for convenience
    # and an adversarial review showed they were an override flag: every other
    # workflow in this repo is green on every commit, having never run on it.
    args = ap.parse_args(argv)

    client = GhClient(REPO)
    try:
        verdict, merged = guarded_merge(client, args.pr, do_merge=args.merge,
                                        trust_root_change=args.trust_root_change)
    except Exception as exc:  # transport or parse failure is never a pass
        print(f"ERROR  guarded_merge could not reach a verdict: {exc}", file=sys.stderr)
        return ERROR

    print(verdict.render())
    if not verdict.allowed:
        return REFUSED
    if merged is not None:
        print(f"MERGED  {merged.get('sha', '?')}  {merged.get('message', '')}".rstrip())
        return ALLOWED
    if args.merge:
        print("ERROR  gate allowed the merge but no merge was performed", file=sys.stderr)
        return ERROR
    print(f"        NOT MERGED. This was a report. To merge, re-run with --merge.")
    print(f"        Do not chain this into another merge command: reading the status")
    print(f"        and merging as one gesture is exactly how PR #163 went in red.")
    return ALLOWED


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        raise SystemExit(ERROR)
