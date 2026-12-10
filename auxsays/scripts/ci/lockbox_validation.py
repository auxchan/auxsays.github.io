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


def load_lockbox():
    spec = importlib.util.spec_from_file_location("auxsays_validation_lockbox", SCRIPTS / "lib" / "lockbox.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load lib/lockbox.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
    args = ap.parse_args(argv)
    env = dict(os.environ)
    if args.cmd == "admit":
        keyed, refusals = admit(env, main_tree=args.main_tree)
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
    return scan_logs(env, own_job=args.own_job)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # an unreached answer is never a pass; the message carries no data
        print(f"::error::lockbox_validation could not reach an answer ({type(exc).__name__})")
        raise SystemExit(ERROR)
