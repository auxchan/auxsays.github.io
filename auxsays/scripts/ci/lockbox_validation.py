#!/usr/bin/env python3
"""The protected validator's own steps (.github/workflows/lockbox-validation.yml).

Every step here runs from a checkout of main, never from the candidate, so a candidate cannot change
how it is admitted, which gate it meets or what counts as a disclosure.

  admit       Refuse anything but an owner-dispatched run on main for an open, non-draft pull request
              from this repository, based on main, at exactly the requested head, opened by the owner.
              The actor, the triggering actor, the head repository and the pull request's author are
              authenticated GitHub metadata. The commit check is supplemental: GitHub maps each
              commit's author and committer EMAIL to an account, so it refuses unknown and foreign
              emails, but a commit can claim the owner's email. Writes keyed=true|false: true only
              when something is locked at main, at the base or at the candidate, and then only when
              the `lockbox` environment exists and only main can deploy to it. A scheduled run
              checks main itself; the workflow has no schedule until something is locked. With
              nothing locked, no job that holds the key runs.
  gate        The merge-time trust rule (lockbox.gate_check) between main and the candidate.
  scan-files  Look for the key in files a keyed step leaves behind (the step summary, the receipt) in
              the forms a log could carry it: as is, base64, hex and Python repr. A hit empties the
              file and fails. The match itself is never printed.
  scan-logs   The same over the logs of this run's jobs, which the runner already published.
  disclosure  What the candidate adds against its merge base with main, scanned for readable copies of
              locked code (lib/lockbox_disclosure.py). Prints only where (path and commit) and the
              counts. Report-only unless main's trust file lists the module in `disclosure_blocking`;
              a changed file that cannot be read fails the step in either mode.
  admit-scan  The detection scan's admission (lockbox-disclosure-scan.yml): the owner's dispatch on
              main; keyed only when main's trust file lists something and the environment is
              main-only.
  disclosure-scan  Detection after publication: main's tree, main's commits since the lock watermark
              within the window, open pull-request heads, and recent run logs and artifacts. Any hit,
              or anything that cannot be read, fails the run; where only is printed.

Exit 0 pass, 1 refused or disclosure found, 2 the step could not reach an answer.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
OWNER = "auxchan"
# The accounts GitHub itself records on the owner's commits: the owner, and the web-flow account that
# commits a merge or an edit made in the web interface on the owner's behalf.
COMMIT_ACCOUNTS = frozenset({OWNER, "web-flow"})
MAIN_REF = "refs/heads/main"
TRUST_REL = "auxsays/scripts/lib/lockbox_trust.json"
MANIFEST_REL = "auxsays/scripts/lockbox_data/MANIFEST.json"
KEY_ENVS = ("AUXSAYS_LOCKBOX_KEY", "AUXSAYS_LOCKBOX_KEY_NEXT")
SHA = re.compile(r"[0-9a-f]{40}\Z")
MIN_NEEDLE = 16
PASS, REFUSED, ERROR = 0, 1, 2
ENVIRONMENT = "lockbox"


class NotFound(RuntimeError):
    pass


def _load(alias: str, rel: str):
    spec = importlib.util.spec_from_file_location(alias, SCRIPTS / "lib" / rel)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load lib/{rel}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_lockbox():
    return _load("auxsays_validation_lockbox", "lockbox.py")


def load_disclosure():
    return _load("auxsays_validation_disclosure", "lockbox_disclosure.py")


def gh_api(path: str, *, raw: bool = False):
    proc = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github+json", path],
                          capture_output=True, text=not raw)
    if proc.returncode != 0:
        err = proc.stderr if isinstance(proc.stderr, str) else proc.stderr.decode("utf-8", "replace")
        # Only a plain "Not Found" means absent. Any other 404 (an unresolvable ref says "No commit
        # found for the ref") is an error, never "nothing locked there".
        kind = NotFound if "Not Found (HTTP 404)" in err else RuntimeError
        raise kind(f"gh api {path.split('?')[0]} failed")
    return proc.stdout if raw else json.loads(proc.stdout or "null")


# ------------------------------------------------------------------------------------------ admit
def pull_errors(pull: dict, *, repo: str, sha: str) -> list[str]:
    errors = []
    if (pull.get("state") or "") != "open":
        errors.append("the pull request is not open")
    if pull.get("draft") is not False:
        errors.append("the pull request is a draft")
    base, head = pull.get("base") or {}, pull.get("head") or {}
    if base.get("ref") != "main" or (base.get("repo") or {}).get("full_name") != repo:
        errors.append("the pull request is not based on this repository's main")
    if (head.get("repo") or {}).get("full_name") != repo:
        errors.append("the head is not in this repository (a fork)")
    if head.get("sha") != sha:
        errors.append("the head is not the requested commit")
    if (pull.get("user") or {}).get("login") != OWNER:
        errors.append("the pull request was not opened by the owner")
    return errors


def commit_errors(compare: dict) -> list[str]:
    """Every commit between the base and the head must carry the owner's account as author and as
    committer. Accounts come from GitHub's mapping of the commit's email to a verified account email;
    a commit with an unknown email has no account, and that refuses too. This is supplemental: a
    commit can claim the owner's email, so the authenticated checks are the actors, the head
    repository and the pull request's author."""
    commits = compare.get("commits")
    total = compare.get("total_commits")
    if compare.get("status") != "ahead" or not isinstance(commits, list) or not isinstance(total, int):
        return ["the head does not simply extend the base"]
    if not commits or len(commits) != total:
        return [f"the commit list is incomplete ({len(commits)} of {total}); refusing what was not read"]
    errors = []
    for c in commits:
        who = {role: ((c.get(role) or {}).get("login") or "") for role in ("author", "committer")}
        bad = [role for role, login in who.items() if login not in COMMIT_ACCOUNTS]
        if bad:
            errors.append(f"commit {str(c.get('sha'))[:12]}: {' and '.join(bad)} is not the owner's account")
    return errors


def environment_errors(api, repo: str) -> list[str]:
    """The `lockbox` environment must exist and only main may deploy to it, before any job is keyed
    into it: GitHub creates a missing environment unprotected when a job names it, and an
    environment open to every branch would hand its secret to any branch's workflow."""
    try:
        doc = api(f"repos/{repo}/environments/{ENVIRONMENT}")
    except NotFound:
        return [f"the {ENVIRONMENT} environment does not exist; the owner creates it, main only, first"]
    policy = doc.get("deployment_branch_policy") if isinstance(doc, dict) else None
    if not isinstance(policy, dict):
        return [f"the {ENVIRONMENT} environment lets every branch deploy; restrict it to main"]
    if policy.get("custom_branch_policies") is True and policy.get("protected_branches") is False:
        listed = api(f"repos/{repo}/environments/{ENVIRONMENT}/deployment-branch-policies?per_page=100")
        rules = [(p.get("name"), p.get("type", "branch")) for p in (listed.get("branch_policies") or [])]
        if listed.get("total_count") == 1 and rules == [("main", "branch")]:
            return []
        return [f"the {ENVIRONMENT} environment's branch policy is not exactly main"]
    if policy.get("protected_branches") is True and policy.get("custom_branch_policies") is False:
        branches = api(f"repos/{repo}/branches?protected=true&per_page=100")
        names = sorted(str(b.get("name")) for b in branches) if isinstance(branches, list) else None
        if names == ["main"]:
            return []
        return [f"the {ENVIRONMENT} environment admits protected branches other than main"]
    return [f"the {ENVIRONMENT} environment's branch policy is unreadable"]


def trust_names(raw: bytes | None, parse) -> tuple[frozenset, frozenset] | None:
    """(locked, shadow) of a trust file's bytes; absent is nothing; malformed is None."""
    if raw is None:
        return frozenset(), frozenset()
    try:
        t = parse(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    return frozenset(t["locked_modules"]), frozenset(t["shadow_modules"])


def keyed_decision(trusts: dict) -> tuple[bool, list[str]]:
    """(keyed, refusals) from the trust facts at each ref. Malformed anywhere is keyed: the loader then
    refuses it under the key. A shadow module is refused: this validator does not run shadow parity."""
    keyed = any(f is None or f[0] or f[1] for f in trusts.values())
    refusals = [f"{where} names a shadow module; shadow parity is not validated here"
                for where, f in trusts.items() if f is not None and f[1]]
    return keyed, refusals


def admit(env: dict, *, api=gh_api, main_tree: Path, parse=None) -> tuple[bool, list[str]]:
    """(keyed, refusals). Reads only authenticated metadata; nothing the candidate wrote is executed."""
    parse = parse or load_lockbox().parse_trust
    event, repo = env.get("GITHUB_EVENT_NAME", ""), env.get("GITHUB_REPOSITORY", "")
    if env.get("GITHUB_REF") != MAIN_REF:
        return False, ["the validator runs only from main"]
    main_raw = (main_tree / TRUST_REL).read_bytes() if (main_tree / TRUST_REL).exists() else None
    trusts = {"main": trust_names(main_raw, parse)}
    if event == "schedule":
        keyed, refusals = keyed_decision(trusts)
        if keyed and not refusals:
            refusals = environment_errors(api, repo)
        return (keyed and not refusals), refusals
    if event != "workflow_dispatch":
        return False, [f"event {event or '?'} is not admitted"]
    refusals = [f"{name} is not the owner" for name in ("GITHUB_ACTOR", "GITHUB_TRIGGERING_ACTOR")
                if env.get(name) != OWNER]
    pr, sha = env.get("PR", ""), env.get("SHA", "")
    if not re.fullmatch(r"[1-9][0-9]{0,6}", pr) or not SHA.match(sha):
        return False, refusals + ["the pull request number or the commit is malformed"]
    if refusals:
        return False, refusals
    pull = api(f"repos/{repo}/pulls/{pr}")
    refusals = pull_errors(pull, repo=repo, sha=sha)
    base_sha = ((pull.get("base") or {}).get("sha")) or ""
    if not SHA.match(base_sha):
        refusals.append("the base commit is unreadable")
    if refusals:
        return False, refusals
    refusals = commit_errors(api(f"repos/{repo}/compare/{base_sha}...{sha}?per_page=100"))
    if refusals:
        return False, refusals
    for where, ref in (("base", base_sha), ("candidate", sha)):
        try:
            doc = api(f"repos/{repo}/contents/{TRUST_REL}?ref={ref}")
            raw = base64.b64decode(doc["content"]) if doc.get("encoding") == "base64" else b"{"
        except NotFound:
            raw = None
        trusts[where] = trust_names(raw, parse)
    keyed, refusals = keyed_decision(trusts)
    if keyed and not refusals:
        refusals = environment_errors(api, repo)
    return (keyed and not refusals), refusals


# ------------------------------------------------------------------------------------------- gate
def gate(main_tree: Path, candidate_tree: Path, lockbox=None) -> list[str]:
    lb = lockbox or load_lockbox()
    main_trust = lb.read_trust(main_tree / TRUST_REL)
    cand_trust = lb.read_trust(candidate_tree / TRUST_REL)
    if main_trust is None or cand_trust is None:
        return ["trust_malformed"]
    manifest_path = candidate_tree / MANIFEST_REL
    try:
        manifest = json.loads(manifest_path.read_bytes()) if manifest_path.exists() else None
    except (OSError, ValueError):
        return ["manifest_unreadable"]
    return lb.gate_check(main_trust, cand_trust, manifest)


# ------------------------------------------------------------------------------------- disclosure
def fingerprints(trees: list[Path], env: dict, *, repo: Path | None = None, rev: str = "HEAD",
                 lockbox=None, disc=None):
    """(fingerprints or None, unreadable module names) of every version of every module locked or
    shadowed in any of ``trees`` (main's, and a release's new code), decrypted with main's loader. The
    first tree is main: only its trust file decides which modules' hits block. A module's own file is
    open (not read) only while it is in shadow and locked in no tree. A finder takes the key out of the
    process environment, so it is put back from ``env`` before each one. ``repo`` (a full clone)
    supplies the public-at-lock baseline, from the watermark on ``rev``'s first-parent history."""
    lb, D = lockbox or load_lockbox(), disc or load_disclosure()
    modules: list[tuple[str, str, str]] = []
    unreadable: set[str] = set()
    blocking: frozenset = frozenset()
    locked: set[str] = set()
    shadow: set[str] = set()
    for i, tree in enumerate(trees):
        for name in KEY_ENVS:
            if env.get(name):
                os.environ[name] = env[name]
        scripts = tree / "auxsays" / "scripts"
        finder = lb.LockboxFinder(scripts, trust_file=tree / TRUST_REL)
        if i == 0:
            blocking = finder.disclosure_blocking()
        locked |= finder.locked
        shadow |= finder.shadow
        found, bad = D.finder_modules(finder, scripts)
        unreadable.update(bad)
        for m in found:
            if m not in modules:  # one entry per distinct version
                modules.append(m)
    for name in KEY_ENVS:
        os.environ.pop(name, None)
    if unreadable or not modules:
        return None, sorted(unreadable)
    paths = frozenset("auxsays/scripts/" + m[1] for m in modules)
    names = {m[0] for m in modules}
    baseline = D.baseline_texts(repo, names, lambda p: D.baseline_skip(paths, p), rev) if repo else []
    return D.Fingerprints(modules, baseline, blocking, shadow=shadow - locked), []


def report_hits(hits, label: str, disc) -> tuple[int, int]:
    """Print each hit as WHERE only (path and commit; never ids or a count of what matched);
    (hits, blocking hits)."""
    blocking = 0
    for hit in hits:
        level = "error" if hit.blocking else "warning"
        mode = "blocking" if hit.blocking else "report-only"
        print(f"::{level}::{label} ({mode}): readable locked code in {disc.report_line(hit)}")
        blocking += hit.blocking
    return len(hits), blocking


def report_unreadable(paths, commit: str, label: str, disc) -> int:
    """Print each file a scan could not read as an error naming where only; how many."""
    for path in paths:
        print(f"::error::{label}: could not be read, so it was not checked: {disc.unreadable_line(path, commit)}")
    return len(paths)


def disclosure(main_tree: Path, candidate_tree: Path, env: dict, *, base_ref: str = "origin/main",
               lockbox=None, disc=None) -> int:
    """What the candidate adds against its merge base with main, scanned for readable copies of
    locked code. Report-only unless main's trust file lists the module in `disclosure_blocking`."""
    D = disc or load_disclosure()
    # The baseline's watermark is read on main's own line (base_ref), never on the candidate's history.
    fp, unreadable = fingerprints([main_tree, candidate_tree], env, repo=candidate_tree, rev=base_ref,
                                  lockbox=lockbox, disc=D)
    if unreadable:
        print(f"::error::disclosure: {len(unreadable)} locked module(s) could not be read, so nothing was "
              f"scanned: {', '.join(unreadable)}")
        return ERROR
    if fp is None:
        print("disclosure: nothing is locked; nothing to scan")
        return PASS
    head = D._git(candidate_tree, "rev-parse", "HEAD").decode().strip()
    base = D._git(candidate_tree, "merge-base", base_ref, head).decode().strip()
    hits, read, unreadable = D.scan_range(fp, candidate_tree, base, head, module_files=True)
    found, blocking = report_hits(hits, "disclosure", D)
    unread = report_unreadable(unreadable, head, "disclosure", D)
    print(f"disclosure: {read} changed file(s) read, {found} with readable locked code, {blocking} blocking, "
          f"{unread} unreadable")
    # A file that could not be read is never a pass, in either mode: the step cannot say it is clean.
    return REFUSED if blocking else ERROR if unread else PASS


def admit_scan(env: dict, *, api=gh_api, main_tree: Path, parse=None) -> tuple[bool, list[str]]:
    """(keyed, refusals) for the detection scan: an owner's dispatch on main, keyed only when main's
    trust file lists something and the `lockbox` environment exists and only main can deploy to it."""
    parse = parse or load_lockbox().parse_trust
    if env.get("GITHUB_REF") != MAIN_REF:
        return False, ["the scan runs only from main"]
    if env.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        return False, [f"event {env.get('GITHUB_EVENT_NAME') or '?'} is not admitted"]
    refusals = [f"{name} is not the owner" for name in ("GITHUB_ACTOR", "GITHUB_TRIGGERING_ACTOR")
                if env.get(name) != OWNER]
    if refusals:
        return False, refusals
    raw = (main_tree / TRUST_REL).read_bytes() if (main_tree / TRUST_REL).exists() else None
    facts = trust_names(raw, parse)
    keyed = facts is None or bool(facts[0] or facts[1])
    refusals = environment_errors(api, env.get("GITHUB_REPOSITORY", "")) if keyed else []
    return (keyed and not refusals), refusals


def _since(hours: int, now: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((now or time.time()) - hours * 3600))


def _zip_texts(zf, disc):
    """(member name, text, or None when it cannot be read) of every file in an open artifact zip. A
    member larger than a file may be is read in overlapping parts (one entry per part), so a large
    site archive is read, never reported unreadable for its size alone."""
    for info in zf.infolist():
        if info.is_dir():
            continue
        try:
            with zf.open(info) as fh:
                for text in disc.chunk_texts(fh.read):
                    yield info.filename, text
        except Exception:  # noqa: BLE001 -- a damaged member: counted, never a pass
            yield info.filename, None


def _never_ran(job: dict) -> bool:
    """A job that was skipped or never started (no steps): GitHub keeps no log for it."""
    steps = job.get("steps")
    return (job.get("status") != "completed" or job.get("conclusion") == "skipped"
            or (isinstance(steps, list) and not steps))


def published_texts(env: dict, hours: int, *, api=gh_api, disc):
    """(where, text, or None when unreadable) of every job log and artifact file of the runs
    completed in the last ``hours``, this run excepted. A log or artifact member too large to read
    at once comes as several entries with the same where, one per overlapping part."""
    import io
    import zipfile
    repo, own = env.get("GITHUB_REPOSITORY", ""), str(env.get("GITHUB_RUN_ID") or "")
    since = _since(hours)
    page = 1
    while True:
        try:
            doc = api(f"repos/{repo}/actions/runs?status=completed&created=%3E%3D{since}&per_page=100&page={page}")
        except RuntimeError:  # the window cannot be listed: unreadable, never a pass
            yield "the list of recent runs", None
            return
        runs = list(doc.get("workflow_runs") or [])
        for run in runs:
            rid = str(run.get("id"))
            if rid == own:
                continue
            # every attempt's logs: an earlier attempt's stay public after a re-run
            for attempt in range(1, int(run.get("run_attempt") or 1) + 1):
                try:
                    jobs = run_jobs(api, repo, rid, str(attempt))
                except RuntimeError:
                    yield f"run {rid} attempt {attempt} job list", None
                    continue
                for job in jobs:
                    which = f" attempt {attempt}" if attempt > 1 else ""
                    where = f"run {rid}{which} job {job.get('name') or job.get('id')} log"
                    try:
                        data = api(f"repos/{repo}/actions/jobs/{job['id']}/logs", raw=True)
                    except NotFound:
                        if _never_ran(job):  # skipped or never started: there is no log to read
                            continue
                        yield where, None
                        continue
                    except RuntimeError:
                        yield where, None
                        continue
                    data = data if isinstance(data, bytes) else data.encode()
                    try:
                        parts = list(disc.chunk_texts(io.BytesIO(data).read))
                    except ValueError:
                        parts = [None]
                    for text in parts or [""]:
                        yield where, text
            try:
                arts = api(f"repos/{repo}/actions/runs/{rid}/artifacts?per_page=100")
            except RuntimeError:  # unreadable: counted, never a pass
                yield f"run {rid} artifact list", None
                continue
            for art in arts.get("artifacts") or []:
                if art.get("expired"):
                    continue
                where = f"run {rid} artifact {art.get('name')}"
                try:
                    data = api(f"repos/{repo}/actions/artifacts/{art['id']}/zip", raw=True)
                    zf = zipfile.ZipFile(io.BytesIO(data if isinstance(data, bytes) else data.encode()))
                except Exception:  # noqa: BLE001 -- unreadable: counted, never a pass
                    yield where, None
                    continue
                with zf:
                    for name, text in _zip_texts(zf, disc):
                        yield f"{where} file {name}", text
        if len(runs) < 100:
            return
        page += 1


def disclosure_scan(repo: Path, env: dict, hours: int, *, api=gh_api, lockbox=None, disc=None,
                    prs: list[str] = ()) -> int:
    """Detection, after publication: main's tree (the bundle excepted), each commit on main since the
    lock watermark within the last ``hours``, each open pull request's head against its merge base, and
    the logs and artifacts of the runs completed in that window. Any hit fails; it is reported as where
    only. ``repo`` is a full clone of main, with each open pull request's head fetched as
    refs/remotes/pull/<number>."""
    D = disc or load_disclosure()
    fp, unreadable = fingerprints([repo], env, repo=repo, lockbox=lockbox, disc=D)
    if unreadable:
        print(f"::error::disclosure-scan: {len(unreadable)} locked module(s) could not be read, so nothing "
              f"was scanned: {', '.join(unreadable)}")
        return ERROR
    if fp is None:
        print("disclosure-scan: nothing is locked; nothing to scan")
        return PASS
    watermark = D.lock_watermark(repo, fp.names)
    if watermark is None:
        print("::error::disclosure-scan: the lock watermark is unreadable (a shallow clone?); nothing was scanned")
        return ERROR
    head_sha = D._git(repo, "rev-parse", "HEAD").decode().strip()
    hits, read, unreadable = D.scan_tree(fp, repo, head_sha)
    unread = report_unreadable(unreadable, head_sha, "disclosure-scan", D)
    commits = D._git(repo, "rev-list", "--first-parent", f"--since={_since(hours)}", f"{watermark}..HEAD")
    for sha in commits.decode().split():
        parents = D._git(repo, "rev-list", "--parents", "-n", "1", sha).decode().split()[1:]
        if not parents:
            continue
        # A commit made while a module was in shadow (in shadow at the commit and at its parent) may
        # carry that module's own file; one that brings it back after the lock may not.
        h, n, bad = D.scan_range(fp, repo, parents[0], sha, open_paths=D.open_paths_at(fp, repo, parents[0], sha))
        hits += h
        read += n
        unread += report_unreadable(bad, sha, "disclosure-scan", D)
    for number in prs:
        head = f"refs/remotes/pull/{number}"
        try:
            base = D._git(repo, "merge-base", "HEAD", head).decode().strip()
            pr_sha = D._git(repo, "rev-parse", head).decode().strip()
        except RuntimeError:  # its head was not fetched, or shares no history with main: never a pass
            unread += report_unreadable([f"pull request {number} (its head could not be read)"], "",
                                        "disclosure-scan", D)
            continue
        h, n, bad = D.scan_range(fp, repo, base, pr_sha)
        hits += [hit._replace(path=f"pull request {number}: {hit.path}") for hit in h]
        read += n
        unread += report_unreadable([f"pull request {number}: {p}" for p in bad], pr_sha, "disclosure-scan", D)
    published: dict = {}  # where -> what its parts matched, so a log read in parts is one hit
    for where, text in published_texts(env, hours, api=api, disc=D):
        if text is None:
            unread += report_unreadable([where], "", "disclosure-scan", D)
            continue
        if where not in published:
            read += 1
            published[where] = Counter()
        published[where] += fp.scan_lines(text.splitlines())
    hits += [D.Hit(where, "", found, True) for where, found in published.items() if found]
    for hit in hits:
        print(f"::error::disclosure-scan: readable locked code in {D.report_line(hit)}")
    print(f"disclosure-scan: {read} file(s), log(s) and artifact file(s) read, {len(hits)} with readable "
          f"locked code, {unread} unreadable")
    return REFUSED if hits else ERROR if unread else PASS


# ------------------------------------------------------------------------------------------- scan
def key_forms(value: str) -> list[tuple[str, bytes]]:
    """(category, needle) for every form a key can take in text. Hex needles are lower case and are
    matched against lower-cased text."""
    value = value.strip()
    forms = [("raw", value.encode())]
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    for blob in filter(None, (raw, value.encode())):
        b64 = base64.b64encode(blob)
        forms += [("base64", b64), ("base64", b64.rstrip(b"=")),
                  ("base64", base64.urlsafe_b64encode(blob).rstrip(b"=")),
                  ("hex", blob.hex().encode()), ("repr", repr(blob).encode()),
                  ("repr", repr(blob)[2:-1].encode())]
    seen, out = set(), []
    for cat, needle in forms:
        if len(needle) >= MIN_NEEDLE and needle not in seen:
            seen.add(needle)
            out.append((cat, needle))
    return out


def env_key_forms(env: dict) -> list[tuple[str, bytes]]:
    return [f for name in KEY_ENVS if env.get(name) for f in key_forms(env[name])]


def disclosures(data: bytes, forms: list[tuple[str, bytes]]) -> list[str]:
    """Categories of the forms found in ``data``. Never the match."""
    lower = data.lower()
    return sorted({cat for cat, needle in forms if needle in (lower if cat == "hex" else data)})


def scan_files(paths: list[Path], env: dict) -> int:
    forms = env_key_forms(env)
    if not forms:
        print("scan-files: no key in this step; nothing to look for")
        return PASS
    found = False
    for path in paths:
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            continue
        hits = disclosures(data, forms)
        if hits:
            found = True
            path.write_bytes(b"")
            print(f"::error::{path.name}: the key appears in it ({', '.join(hits)}); the file was emptied")
    return REFUSED if found else PASS


def run_jobs(api, repo: str, run_id: str, attempt: str) -> list[dict]:
    jobs, page = [], 1
    while True:
        doc = api(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page={page}")
        batch = list(doc.get("jobs") or [])
        jobs += batch
        if len(jobs) >= int(doc.get("total_count") or 0) or not batch:
            break
        page += 1
    if len(jobs) < int(doc.get("total_count") or 0):
        raise RuntimeError("the job list is incomplete")
    return jobs


def scan_logs(env: dict, *, api=gh_api, sleep=time.sleep, own_job: str = "") -> int:
    forms = env_key_forms(env)
    if not forms:
        print("::error::scan-logs: no key in this step, so nothing can be looked for")
        return ERROR
    repo, run_id = env["GITHUB_REPOSITORY"], env["GITHUB_RUN_ID"]
    attempt = env.get("GITHUB_RUN_ATTEMPT") or "1"
    found = unread = 0
    for job in run_jobs(api, repo, run_id, attempt):
        name = str(job.get("name") or job.get("id"))
        if own_job and name == own_job or job.get("status") != "completed":
            continue
        text = None
        for wait in (0, 10, 30):
            sleep(wait)
            try:
                text = api(f"repos/{repo}/actions/jobs/{job['id']}/logs", raw=True)
                break
            except RuntimeError:
                continue
        if text is None:
            unread += 1
            print(f"::error::{name}: its log could not be read")
            continue
        hits = disclosures(text if isinstance(text, bytes) else text.encode(), forms)
        if hits:
            found += 1
            print(f"::error::{name}: the key appears in its log ({', '.join(hits)}). Rotate the key and "
                  f"delete this run's logs.")
        else:
            print(f"{name}: clean")
    return REFUSED if found else ERROR if unread else PASS


# -------------------------------------------------------------------------------------------- cli
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("admit")
    a.add_argument("--main-tree", type=Path, required=True)
    g = sub.add_parser("gate")
    g.add_argument("--main-tree", type=Path, required=True)
    g.add_argument("--candidate-tree", type=Path, required=True)
    s = sub.add_parser("scan-files")
    s.add_argument("--file", type=Path, action="append", default=[])
    lg = sub.add_parser("scan-logs")
    lg.add_argument("--own-job", default="")
    d = sub.add_parser("disclosure")
    d.add_argument("--main-tree", type=Path, required=True)
    d.add_argument("--candidate-tree", type=Path, required=True)
    asc = sub.add_parser("admit-scan")
    asc.add_argument("--main-tree", type=Path, required=True)
    ds = sub.add_parser("disclosure-scan")
    ds.add_argument("--repo", type=Path, required=True)
    ds.add_argument("--hours", default="26")
    ds.add_argument("--prs-file", type=Path)
    args = ap.parse_args(argv)
    env = dict(os.environ)
    if args.cmd in ("admit", "admit-scan"):
        decide = admit if args.cmd == "admit" else admit_scan
        keyed, refusals = decide(env, main_tree=args.main_tree)
        for r in refusals:
            print(f"::error::refused: {r}")
        print(f"keyed={'true' if keyed else 'false'}")
        out = env.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(f"keyed={'true' if keyed else 'false'}\n")
        return REFUSED if refusals else PASS
    if args.cmd == "gate":
        errors = gate(args.main_tree, args.candidate_tree)
        for e in errors:
            print(f"::error::gate: {e}")
        return REFUSED if errors else PASS
    if args.cmd == "scan-files":
        return scan_files(args.file, env)
    if args.cmd == "disclosure":
        return disclosure(args.main_tree, args.candidate_tree, env)
    if args.cmd == "disclosure-scan":
        if not re.fullmatch(r"[1-9][0-9]{0,3}", str(args.hours).strip()):
            print("::error::disclosure-scan: hours must be a whole number from 1 to 9999")
            return ERROR
        prs = []
        if args.prs_file and args.prs_file.exists():
            prs = [n for n in args.prs_file.read_text(encoding="utf-8").split() if re.fullmatch(r"[1-9][0-9]{0,6}", n)]
        return disclosure_scan(args.repo, env, int(args.hours), prs=prs)
    return scan_logs(env, own_job=args.own_job)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # an unreached answer is never a pass; the message carries no data
        print(f"::error::lockbox_validation could not reach an answer ({type(exc).__name__})")
        raise SystemExit(ERROR)
