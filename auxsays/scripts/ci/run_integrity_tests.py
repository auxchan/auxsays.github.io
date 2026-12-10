#!/usr/bin/env python3
"""Run the AUXSAYS test suites CI blocks on, and prove they changed nothing.

AUXSAYS protects exact-patch intelligence with standalone test scripts under auxsays/scripts/tests/.
Each prints a final `Results: N/M passed, K failed` line and exits nonzero on failure. Until this
runner existed, nothing executed them automatically -- a test that is never run is documentation,
not enforcement.

Three properties this runner exists to guarantee, each of which has been violated by hand before:

  * THE MANIFEST IS CLOSED-WORLD. Every test file on disk must be classified exactly once. A new
    test that nobody classified fails the run rather than silently bypassing CI; a manifest entry
    whose file is gone fails rather than silently shrinking coverage; a suite listed twice fails
    rather than quietly running twice or being counted in two categories.
  * NOTHING IS SILENTLY SKIPPED. A suite that cannot be imported, crashes, times out, or prints no
    parsable Results line is a FAILURE, never a skip. Green means every named suite really ran.
  * NOTHING IS SILENTLY WRITTEN. Several production scripts here write generated records even with
    no flags, and tests import them. Every tracked file is hashed before and after, so CI can never
    quietly mutate a checkout.

Usage:
    python auxsays/scripts/ci/run_integrity_tests.py --suite blocking
    python auxsays/scripts/ci/run_integrity_tests.py --suite diagnostic
    python auxsays/scripts/ci/run_integrity_tests.py --check-manifest
    python auxsays/scripts/ci/run_integrity_tests.py --list blocking
    python auxsays/scripts/ci/run_integrity_tests.py --suite all --shard 2/4 --receipt /tmp/r.json

SHARDING. `--shard I/N` runs the I-th of N disjoint, exhaustive slices of the selected suites, and
`--receipt PATH` records what this process actually ran (one JSON file, written OUTSIDE the
checkout). A shard runs every protection above, unchanged, on its slice: each suite still goes
through run_one(), and the tree is still hashed before and after. The slices come from
partition_suites() over the manifest's population, weighted by suite_duration_hints.json. That
table is scheduling only: a suite it does not name still runs (at a default weight), a name it has
that the manifest lacks is ignored, and it holds no check count. aggregate_integrity_receipts.py is
what decides whether N receipts together are the whole governed population, exactly once.

ENCRYPTED MODULES. `--lockbox keyless` (the default, what pull-request CI runs) and `--lockbox
protected` (the protected validator, which holds the decryption key) decide what a lock-box error
means. Every child suite runs with AUXSAYS_LOCKBOX_CI_SENTINEL=1 and its own sidecar file named in
AUXSAYS_LOCKBOX_SIDECAR; lib/lockbox.py appends `<code> <module>` there for EVERY LockboxError it
creates, caught or not. After the suite:
  * an empty sidecar changes nothing;
  * keyless, a suite in the locked-suite set (lockbox_suites()) whose sidecar holds only
    `key_missing` for locked modules is LOCKBOX_UNAVAILABLE: deferred to protected validation, not
    a pass and not a failure, whatever its Results line says;
  * anything else with a non-empty sidecar is a failure: another code, a suite outside the set, or
    protected mode.
A record is accepted only with a code the loader can raise (lib/lockbox.py CODES) and a module
named in the trust file (or `-`); anything else is `? ?`, a failure that echoes nothing. The runner
opens each sidecar with a line holding a fresh random nonce and remembers the file's identity: a
sidecar that is deleted, recreated, truncated or loses that line reads as `sidecar_removed`.
Keyless refuses to start when a key is in the environment; protected requires one and a loader
self-check that verifies every served module. In protected mode EVERY failing suite prints only
the runner's one-line summary and its check ids (a token that is not exactly a check id prints as
`FAIL #<n>`), never failure detail or output tail. With an empty trust file the set is empty, no
sidecar record is ever written, and nothing above changes a verdict.

Exit codes: 0 green and tree unchanged; 1 a suite failed; 2 the working tree was mutated;
3 the manifest is not a valid closed-world classification (or the duration-hint table is
malformed); 4 a bad --shard or --receipt argument; 5 the receipt could not be written;
6 the --lockbox mode's precondition failed (a key present in keyless mode, absent or unusable in
protected mode).
"""
from __future__ import annotations

import argparse
import ast
import datetime
import hashlib
import json
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TESTS = REPO / "auxsays" / "scripts" / "tests"
MANIFEST = Path(__file__).resolve().parent / "integrity_suites.txt"
# Scheduling only -- see SHARDING above. Never consulted for what runs or what counts.
HINTS = Path(__file__).resolve().parent / "suite_duration_hints.json"
# /2 added `lockbox_mode`. A /1 receipt is refused by the aggregator by name, never read as /2.
RECEIPT_SCHEMA = "auxsays-integrity-shard-receipt/2"

RESULTS_RE = re.compile(r"^Results:\s*(\d+)\s*/\s*(\d+)\s+passed,\s*(\d+)\s+failed", re.M)
# A suite may SKIP individual assertions when an optional tool is missing. That is not a failure,
# but it MUST be visible: test_public_method_health_presentation silently dropped 51 of its 72
# checks on the Ubuntu runner (no Ruby `liquid` gem) while still reporting "21/21 passed", and the
# only way anyone noticed was diffing CI check totals against a local run.
SKIP_RE = re.compile(r"^\s*SKIP\s", re.M)
PER_TEST_TIMEOUT = 900

# Every category a test file may be classified into. `blocking` and `diagnostic` are executed;
# the rest are deliberately NOT run by CI, each for a stated reason.
EXECUTED = ("blocking", "diagnostic")
NOT_EXECUTED = ("network", "mutating", "environment_specific", "stale")
CATEGORIES = EXECUTED + NOT_EXECUTED

MANIFEST_ERROR = 3
MUTATION_ERROR = 2
USAGE_ERROR = 4
RECEIPT_ERROR = 5
LOCKBOX_ERROR = 6

SCRIPTS = REPO / "auxsays" / "scripts"
LOCKBOX_MODES = ("keyless", "protected")
LOCKBOX_KEY_ENVS = ("AUXSAYS_LOCKBOX_KEY", "AUXSAYS_LOCKBOX_KEY_NEXT")
LOCKBOX_SENTINEL_ENV = "AUXSAYS_LOCKBOX_CI_SENTINEL"
LOCKBOX_SIDECAR_ENV = "AUXSAYS_LOCKBOX_SIDECAR"
LOCKBOX_UNAVAILABLE = "lockbox_unavailable"

# suite path -> governed number of checks it must report, filled in by load_manifest()
EXPECTED_CHECKS: dict[str, int] = {}


# Where test-shaped files can appear. A single non-recursive glob of one directory let a new suite
# bypass CI five different ways -- a pytest-style `*_test.py` suffix, a subdirectory, another tests
# root, the repo root, or a file dropped beside the runner. Three real .mjs suites already lived
# outside the closed world, one of them wired into package.json.
TEST_GLOBS = ("**/test_*.py", "**/*_test.py", "**/*.test.mjs", "**/test-*.mjs", "**/*_test.mjs")
DISCOVERY_EXCLUDE = ("node_modules", "_site", ".git", ".jekyll-cache", "__pycache__", "vendor")
# This repository now also hosts an unrelated project (systems-monitor) with its own test
# tree and its own tooling. Repo-wide discovery therefore reported ~40 files "classified
# nowhere" and refused to run at all -- main has been red since that project landed, for a
# reason that has nothing to do with AUXSAYS correctness. Discovery is scoped to the tree this
# manifest actually governs, which restores the closed-world property WITHIN that tree: an
# AUXSAYS test that nobody classified still fails the run.
DISCOVERY_ROOTS = ("auxsays",)


def discovered_tests() -> set[str]:
    """Every test-shaped file under the governed roots, relative to the repo root.

    Recursive within those roots on purpose: the manifest can only be closed-world if discovery
    sees everything a contributor might reasonably add to the tree it governs. `__init__.py` is
    package plumbing, not a suite.
    """
    found: set[str] = set()
    for pattern in TEST_GLOBS:
        for root in DISCOVERY_ROOTS:
          for path in (REPO / root).glob(pattern):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO).as_posix()
            if any(part in DISCOVERY_EXCLUDE for part in path.relative_to(REPO).parts):
                continue
            found.add(rel)
    return found


def load_manifest() -> tuple[dict[str, list[str]], list[str]]:
    """Parse the manifest. Returns (category -> [names], problems).

    An executed entry may carry an expected check count, `path = N`. That number is the governed
    size of the suite's coverage: a suite that quietly stops running assertions -- an empty fixture
    loop, an early return, an optional dependency that disables half its cases -- otherwise reports
    a perfectly self-consistent summary and passes. `test_public_method_health_presentation` did
    exactly that, dropping 72 checks to 21 with only 6 SKIP lines to show for it.
    """
    sections: dict[str, list[str]] = {c: [] for c in CATEGORIES}
    problems: list[str] = []
    seen: dict[str, str] = {}
    current: str | None = None
    for lineno, raw in enumerate(MANIFEST.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            if current not in CATEGORIES:
                problems.append(f"line {lineno}: unknown category [{current}] "
                                f"(expected one of {', '.join(CATEGORIES)})")
            continue
        if current is None:
            problems.append(f"line {lineno}: entry before any [category]: {line!r}")
            continue
        if current not in sections:
            continue  # already reported as an unknown category
        name, _, expected = line.partition("=")
        name = name.strip()
        expected = expected.strip()
        if expected:
            if not expected.isdigit():
                problems.append(f"line {lineno}: expected check count for {name} must be an "
                                f"integer, got {expected!r}")
            else:
                EXPECTED_CHECKS[name] = int(expected)
        elif current in EXECUTED:
            problems.append(f"line {lineno}: {name} is in [{current}] and must declare its expected "
                            f"check count as `{name} = N`, so silent coverage loss fails the run")
        if name in seen:
            problems.append(f"line {lineno}: {name} classified twice "
                            f"([{seen[name]}] and [{current}]) -- each suite belongs to exactly one")
            continue
        seen[name] = current
        sections[current].append(name)
    return sections, problems


def validate_manifest(sections: dict[str, list[str]], problems: list[str]) -> list[str]:
    """Closed-world check, in BOTH directions."""
    errors = list(problems)
    classified = {name for names in sections.values() for name in names}
    on_disk = discovered_tests()

    unclassified = sorted(on_disk - classified)
    if unclassified:
        errors.append(
            f"UNCLASSIFIED TEST SUITE: {len(unclassified)} test file(s) exist but are in no "
            f"category. A new test must be classified so it cannot silently bypass CI:\n"
            + "\n".join(f"    {n}" for n in unclassified))

    missing = sorted(classified - on_disk)
    if missing:
        errors.append(
            f"MANIFEST REFERENCES MISSING SUITE: {len(missing)} entr(y/ies) name a file that does "
            f"not exist. Coverage must not shrink silently:\n"
            + "\n".join(f"    {n}" for n in missing))
    return errors


# Paths that are GITIGNORED but must still never be written by CI. A guard built only on tracked
# files is blind to these: `qa_status.json` and `consensus_status.json` are produced by the very
# QA/consensus scripts the tests import, and `.gitignore` hides them, so a writer could clobber them
# with the tracked-file check still reporting "clean". Watched explicitly for that reason.
WATCHED_IGNORED = (
    "auxsays/_data/qa_status.json",
    "auxsays/_data/consensus_status.json",
    "auxsays/_data/patch_state.json",
    # Generated at deploy and git-ignored; a suite that writes them would otherwise go unseen.
    "auxsays/_data/monitoring_state.yml",
    "auxsays/_data/monitoring_company_state.yml",
    "auxsays/_data/coverage_state.yml",
    "auxsays/_data/live_eligibility.yml",
    "auxsays/_site",
)


def _hash_path(path: Path) -> str:
    try:
        if path.is_dir():
            return "<dir>"
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return "<absent>"
    except OSError:
        return "<unreadable>"


def tracked_snapshot() -> dict[str, str] | None:
    """Hash of every tracked file plus the watched ignored paths, or None when git is unavailable.

    Tracked files catch a clobbered generated record; WATCHED_IGNORED catches a status snapshot that
    `.gitignore` would otherwise hide. An ignored __pycache__ stays noise and is not watched.
    """
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True)
        # `ls-files` reads the INDEX, so a brand-new untracked file is invisible to it: a test could
        # fabricate auxsays/updates/generated/<record>.md and the guard would still say "clean".
        # Porcelain with -uall is what actually sees an addition.
        status = subprocess.run(["git", "status", "--porcelain", "-uall", "-z"],
                                cwd=REPO, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    snap: dict[str, str] = {}
    for raw in out.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", "surrogateescape")
        snap[rel] = _hash_path(REPO / rel)
    for rel in WATCHED_IGNORED:
        snap[f"[ignored] {rel}"] = _hash_path(REPO / rel)
    snap["[untracked+status]"] = hashlib.sha256(status.stdout).hexdigest()
    return snap


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = [f"{p} (modified)" for p in before if p in after and before[p] != after[p]]
    changed += [f"{p} (untracked/removed)" for p in before if p not in after]
    changed += [f"{p} (added to index)" for p in after if p not in before]
    return sorted(changed)


def _env(sidecar: str | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env[LOCKBOX_SENTINEL_ENV] = "1"
    if sidecar:
        env[LOCKBOX_SIDECAR_ENV] = sidecar
    else:
        env.pop(LOCKBOX_SIDECAR_ENV, None)
    return env


# ------------------------------------------------------------------------------------------------
# Encrypted modules. See ENCRYPTED MODULES in the module docstring.
# ------------------------------------------------------------------------------------------------
def lockbox_trust(scripts: Path | None = None) -> dict | None:
    """The trust file's module lists, or None when it is unreadable or malformed. Absent counts as
    empty: history before the lock box existed has no trust file."""
    path = Path(scripts or SCRIPTS) / "lib" / "lockbox_trust.json"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {"locked_modules": [], "shadow_modules": []}
    except OSError:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
        lists = {k: data[k] for k in ("locked_modules", "shadow_modules")}
    except (ValueError, UnicodeDecodeError, KeyError, TypeError):
        return None
    if not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in lists.values()):
        return None
    return lists


def _module_files(scripts: Path) -> dict[str, Path]:
    """Dotted module name -> file, for every production module on disk under ``scripts``."""
    files: dict[str, Path] = {}
    for path in scripts.rglob("*.py"):
        rel = path.relative_to(scripts).with_suffix("").parts
        if any(p in DISCOVERY_EXCLUDE for p in rel):
            continue
        name = ".".join(rel[:-1] if rel[-1] == "__init__" else rel)
        if name:
            files[name] = path
    return files


def _references(path: Path, own: str, files: dict[str, Path], by_base: dict[str, list[str]]) -> set[str]:
    """Every dotted name ``path`` may import (any depth, any scope) and every module whose file name
    it mentions as a string, e.g. a script it runs as a subprocess. Over-approximates on purpose."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return set(files)  # unreadable: assume it reaches everything
    package = own.rsplit(".", 1)[0] if "." in own else ""
    refs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                refs.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".") if package else []
                anchor = anchor[:len(anchor) - (node.level - 1)] if node.level > 1 else anchor
                base = ".".join([*anchor, base] if base else anchor)
            if base:
                parts = base.split(".")
                refs.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
            refs.update(f"{base}.{a.name}" if base else a.name for a in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if text.endswith(".py"):
                refs.update(by_base.get(text.replace("\\", "/").rsplit("/", 1)[-1], ()))
            elif "." in text and text in files:
                refs.add(text)  # importlib.import_module("lib.x") and the like
    return refs


# Production modules that read OTHER production modules' source (the source-scanning tests' reader).
# A suite that reaches one of these reads every locked module its scan covers, so whenever anything
# is locked it is a member, whatever its own imports say.
SOURCE_READERS = frozenset({"lib.production_sources"})


def lockbox_suites(names: list[str], targets: set[str] | frozenset[str],
                   scripts: Path | None = None) -> set[str]:
    """The suites in ``names`` whose static import closure, or whose own text, reaches a module in
    ``targets`` (dotted names) or, when ``targets`` is not empty, a source reader (SOURCE_READERS).
    Empty targets: empty set, without reading anything."""
    if not targets:
        return set()
    targets = frozenset(targets) | SOURCE_READERS
    scripts = Path(scripts or SCRIPTS)
    files = _module_files(scripts)
    by_base: dict[str, list[str]] = {}
    for mod, p in files.items():
        by_base.setdefault(p.name, []).append(mod)
    graph: dict[str, set[str]] = {}
    reaches: dict[str, bool] = {}

    def edges(mod: str) -> set[str]:
        if mod not in graph:
            graph[mod] = _references(files[mod], mod, files, by_base) if mod in files else set()
        return graph[mod]

    def reached(start: set[str]) -> bool:
        seen, stack = set(), list(start)
        while stack:
            mod = stack.pop()
            if mod in seen:
                continue
            seen.add(mod)
            if mod in targets:
                return True
            if mod in reaches:
                if reaches[mod]:
                    return True
                continue
            stack.extend(edges(mod))
        return False

    members = set()
    for name in names:
        path = REPO / name
        own = path.stem
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        mentioned = any(t in text or t.replace(".", "/") + ".py" in text for t in targets)
        if mentioned or reached(_references(path, own, files, by_base)):
            members.add(name)
    return members


SIDECAR_REMOVED = "sidecar_removed"
SIDECAR_HEADER = "#lockbox-sidecar"
# What a check id may look like in a protected-mode log: `A1`, `KL10`, `X.1`, `P47b`, `B3.12`. A
# FAIL line whose next token is anything else is printed as `FAIL #<n>`.
_CHECK_ID = re.compile(r"[A-Z]{1,3}[0-9]{0,3}(?:\.[0-9]{1,3})?[a-z]?")


def lockbox_codes(scripts: Path | None = None) -> frozenset[str]:
    """The loader's error codes, read from ``lib/lockbox.py`` without executing it. Empty when the
    file is absent or its ``CODES`` is not a literal set of strings, so every record then fails."""
    path = Path(scripts or SCRIPTS) / "lib" / "lockbox.py"
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return frozenset()
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "CODES"
                and isinstance(node.value, ast.Call) and len(node.value.args) == 1):
            try:
                codes = ast.literal_eval(node.value.args[0])
            except (ValueError, SyntaxError):
                return frozenset()
            if isinstance(codes, (set, frozenset)) and all(isinstance(c, str) for c in codes):
                return frozenset(codes)
    return frozenset()


def _file_identity(path: str) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def new_sidecar() -> tuple[str, str, tuple | None]:
    """(path, header line, file identity) of a fresh sidecar whose first line holds a random nonce."""
    fd, path = tempfile.mkstemp(prefix="auxsays-lockbox-", suffix=".sidecar")
    header = f"{SIDECAR_HEADER} {secrets.token_hex(16)}"
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(header + "\n")
    return path, header, _file_identity(path)


def read_sidecar(path: str | None, *, header: str | None = None, identity: tuple | None = None,
                 names: frozenset[str] | set[str] = frozenset(),
                 codes: frozenset[str] | None = None) -> list[str]:
    """``<code> <module>`` lines the loader recorded; [] when there are none.

    A sidecar that is gone, is no longer the file the runner created (``identity``), or no longer
    starts with the runner's nonce line (``header``) reads as one ``sidecar_removed`` record, so
    deleting, recreating or truncating it cannot erase what was written. Only code that reads the
    file and rewrites it in place, nonce first, gets past this; the lock-box meta-checks keep the
    sidecar's name out of every suite but the lock-box suites. A line is a record only when its code
    is one the loader raises (``codes``, default lockbox_codes()) and its module is ``-`` or one of
    ``names`` (the trust file's locked and shadow modules); any other line becomes ``? ?``, which
    never defers and echoes nothing a suite wrote."""
    if not path:
        return []
    removed = [f"{SIDECAR_REMOVED} -"]
    if identity is not None and _file_identity(path) != identity:
        return removed
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:  # deleted, replaced by a directory, unreadable: never "no record"
        return removed
    if header is not None:
        if not lines or lines[0] != header:
            return removed
        lines = lines[1:]
    allowed_codes = (lockbox_codes() if codes is None else frozenset(codes)) | {SIDECAR_REMOVED}
    allowed_modules = frozenset(names) | {"-"}
    records = []
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        ok = len(parts) == 2 and parts[0] in allowed_codes and parts[1] in allowed_modules
        records.append(f"{parts[0]} {parts[1]}" if ok else "? ?")
    return records


def _check_ids(stdout: str) -> list[str]:
    """For protected-mode log hygiene: one entry per FAIL line, either `FAIL <id>` when the token
    after FAIL is exactly a check id (_CHECK_ID), or `FAIL #<n>`. Nothing else of the line."""
    ids = []
    for line in stdout.splitlines():
        parts = line.strip().split()
        if not parts or not parts[0].startswith("FAIL"):
            continue
        token = parts[1] if len(parts) > 1 and parts[0] == "FAIL" else ""
        ids.append(f"FAIL {token}" if _CHECK_ID.fullmatch(token) else f"FAIL #{len(ids) + 1}")
    return ids


def _lockbox_verdict(base: tuple, records: list[str], stdout: str, *, mode: str, member: bool,
                     facts: dict, locked: frozenset[str] | set[str] = frozenset()) -> tuple:
    """Apply the lock-box rules to a suite's ordinary verdict ``base``. Only ``key_missing`` for
    modules in ``locked`` can defer; ``-`` or any other module never does."""
    ok, detail, passed, failed, skipped, elapsed = base
    if records:
        codes = sorted({r.split()[0] for r in records})
        modules = sorted({r.split()[1] for r in records})
        facts["lockbox_records"] = records
        if (mode == "keyless" and member and codes == ["key_missing"]
                and set(modules) <= set(locked)):
            facts["deferred"] = True
            return (False, f"LOCKBOX_UNAVAILABLE {' '.join(modules)} (key_missing; deferred to "
                           f"protected validation)", passed, failed, skipped, elapsed)
        why = ("protected mode defers nothing" if mode == "protected" else
               "outside the locked-suite set" if not member else
               "a code other than key_missing" if codes != ["key_missing"] else
               "a module that is not locked")
        ok, detail = False, f"LOCKBOX ERROR ({why}): {', '.join(codes)} in {', '.join(modules)}"
    if mode == "protected" and not ok:
        # EVERY suite, member or not: the locked-suite set is a static derivation, and a suite can
        # reach an encrypted module through a name it builds at run time. The first line is the
        # runner's own summary (counts, exit status, sanitised codes); everything after it -- FAIL
        # detail and the output tail -- is the suite's text and may quote decrypted code.
        head = detail.splitlines()[0] if detail else ""
        ids = _check_ids(stdout)
        detail = "\n".join([head] + ["      " + x for x in ids[:12]]
                           + ([f"      ... and {len(ids) - 12} more"] if len(ids) > 12 else []))
    return ok, detail, passed, failed, skipped, elapsed


def run_one(name: str, facts: dict | None = None, *, lockbox_mode: str = "keyless",
            lockbox_member: bool = False, lockbox_locked: frozenset[str] = frozenset(),
            lockbox_names: frozenset[str] = frozenset()) -> tuple[bool, str, int, int, int, float]:
    """Run one suite. Returns (ok, detail, checks_passed, checks_failed, checks_skipped, seconds).

    `facts`, when given, additionally receives the raw observations a shard receipt records --
    `exit_status` (None on timeout), `total` (None without a Results line) and `timed_out` -- and
    `deferred` (True only for LOCKBOX_UNAVAILABLE). It is an out-parameter so that the verdict below
    stays exactly the code CI has always run; the lock-box rules are applied after it.
    """
    facts = {} if facts is None else facts
    facts.update(exit_status=None, total=None, timed_out=False, deferred=False)
    sidecar, header, identity = new_sidecar()
    stdout = ""
    try:
        base = _run_one_plain(name, facts, sidecar)
        stdout = facts.pop("_stdout", "")
        records = read_sidecar(sidecar, header=header, identity=identity,
                               names=frozenset(lockbox_names) | frozenset(lockbox_locked))
    finally:
        try:
            os.unlink(sidecar)
        except OSError:
            pass
    return _lockbox_verdict(base, records, stdout, mode=lockbox_mode, member=lockbox_member,
                            facts=facts, locked=lockbox_locked)


def _run_one_plain(name: str, facts: dict, sidecar: str) -> tuple[bool, str, int, int, int, float]:
    path = REPO / name
    started = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, str(path)], cwd=REPO, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=PER_TEST_TIMEOUT, env=_env(sidecar))
    except subprocess.TimeoutExpired:
        facts["timed_out"] = True
        return False, f"TIMEOUT after {PER_TEST_TIMEOUT}s", 0, 0, 0, time.monotonic() - started
    elapsed = time.monotonic() - started
    facts["exit_status"] = proc.returncode
    # STDOUT ONLY decides the verdict. Because the two streams were concatenated, a `Results:` line
    # on stderr always sorted last under the "last line wins" rule -- so a suite could print its
    # real failing summary to stdout and a fabricated passing one to stderr and be recorded PASS.
    # stderr is still kept in `blob` for diagnostics; it just cannot decide the outcome.
    stdout, stderr = proc.stdout or "", proc.stderr or ""
    facts["_stdout"] = stdout
    blob = f"{stdout}\n{stderr}"

    match = None
    for match in RESULTS_RE.finditer(stdout):
        pass  # the LAST Results line on stdout is the suite's own summary
    if match is None:
        # An import error, a crash, or malformed output. Never a skip, never a pass.
        tail = "\n".join(x for x in blob.strip().splitlines()[-8:] if x.strip())
        return False, f"NO RESULTS LINE (exit {proc.returncode})\n{tail}", 0, 0, 0, elapsed

    passed, total, failed = int(match.group(1)), int(match.group(2)), int(match.group(3))
    facts["total"] = total
    skipped = len(SKIP_RE.findall(blob))
    # A suite counts its own checks, so its summary must at least be self-consistent. Two ways it
    # was not, each reproduced against a real child process:
    #   * `Results: 3/40 passed, 0 failed` -- 37 assertions vanished and the suite reported PASS,
    #     because passed was never compared to total.
    #   * FAIL lines printed above `Results: 9/9 passed, 0 failed` with exit 0 -- every suite here
    #     hand-rolls its counter, so one that stops incrementing its failure count reads as green.
    printed_fail = [x.strip() for x in stdout.splitlines() if x.strip().startswith("FAIL")]
    inconsistent = ""
    if passed + failed != total:
        inconsistent = (f"SUMMARY INCONSISTENT: {passed} passed + {failed} failed != {total} total "
                        f"-- {total - passed - failed} check(s) unaccounted for")
    elif printed_fail and not failed:
        inconsistent = (f"SUMMARY INCONSISTENT: printed {len(printed_fail)} FAIL line(s) "
                        f"but reports 0 failed")
    if inconsistent:
        detail = inconsistent
        if printed_fail:
            detail += "\n" + "\n".join("      " + x for x in printed_fail[:12])
        return False, detail, passed, max(failed, len(printed_fail)), skipped, elapsed

    # The governed coverage size. A self-consistent summary proves nothing about how much the suite
    # actually did: `0/0 passed, 0 failed` is perfectly consistent and perfectly empty. Comparing
    # against the declared number is what turns "this suite quietly stopped testing things" from an
    # invisible event into a failed build -- which is exactly how 72 checks became 21 unnoticed.
    expected = EXPECTED_CHECKS.get(name)
    if expected is not None and total != expected:
        direction = "lost" if total < expected else "gained"
        return False, (f"CHECK COUNT DRIFT: ran {total} checks, manifest declares {expected} "
                       f"({abs(total - expected)} {direction}). If this is intended, update the "
                       f"count in integrity_suites.txt in the same change."), passed, failed, skipped, elapsed

    # Both conditions matter: a suite can print 0 failed and still exit nonzero (teardown, or a
    # crash after its summary), and a suite can exit 0 while reporting failures.
    if failed or proc.returncode != 0:
        failing = printed_fail
        detail = f"{failed} failed of {total} (exit {proc.returncode})"
        if failing:
            detail += "\n" + "\n".join("      " + x for x in failing[:12])
            if len(failing) > 12:
                detail += f"\n      ... and {len(failing) - 12} more"
        return False, detail, passed, failed, skipped, elapsed
    return True, f"{passed}/{total}" + (f" ({skipped} skipped)" if skipped else ""), passed, failed, skipped, elapsed


# ------------------------------------------------------------------------------------------------
# Sharding. Everything below decides only WHERE a suite runs, never WHETHER it runs or what counts.
# ------------------------------------------------------------------------------------------------
SHARD_RE = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)")


def parse_shard(spec: str) -> tuple[int, int]:
    """`I/N` -> (I, N) with 1 <= I <= N. Anything else raises ValueError, never a guess."""
    match = SHARD_RE.fullmatch(spec or "")
    if match is None:
        raise ValueError(f"--shard must be I/N with 1 <= I <= N, got {spec!r}")
    index, total = int(match.group(1)), int(match.group(2))
    if index > total:
        raise ValueError(f"--shard {spec}: shard {index} does not exist in a set of {total}")
    return index, total


def _hint_ms(value, where: str) -> int:
    # bool is an int subclass, and NaN/inf compare false against everything; refuse all three
    # rather than let a typo silently reshape the partition.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or value < 0:
        raise ValueError(f"{where} must be a finite number of seconds >= 0, got {value!r}")
    return int(round(value * 1000))


def load_duration_hints(path: Path | None = None) -> tuple[dict[str, int], int]:
    """(suite path -> weight in ms, default weight in ms) from the committed hint table.

    Scheduling only. The weights are integers so the partition is exact arithmetic on every
    platform. A malformed table raises ValueError: it is a committed file, so a broken one is a
    bug to fix, not a reason to schedule blind.
    """
    path = Path(HINTS if path is None else path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: top level must be an object")
    default_ms = _hint_ms(data.get("default_seconds"), "default_seconds")
    if default_ms <= 0:
        raise ValueError("default_seconds must be > 0")
    seconds = data.get("seconds")
    if not isinstance(seconds, dict):
        raise ValueError(f"{path.name}: `seconds` must be an object of suite path -> seconds")
    hints = {}
    for name, value in seconds.items():
        hints[str(name)] = _hint_ms(value, f"seconds[{name!r}]")
    return hints, default_ms


def partition_suites(names: list[str], shards: int, hints: dict[str, int],
                     default_ms: int) -> list[list[str]]:
    """Split `names` into `shards` disjoint lists whose union is exactly `names`.

    Longest-processing-time first: heaviest suite first (ties by path), each onto the currently
    lightest shard (ties by lowest index). The SET each shard receives depends only on the set of
    names and the weights, never on their order; within a shard suites keep their order in
    `names` (the manifest's). A suite the table does not name weighs `default_ms`; a table entry
    for a suite not in `names` is never consulted. Deterministic, so every shard job and the
    aggregator compute the same assignment from the same commit.
    """
    if isinstance(shards, bool) or not isinstance(shards, int) or shards < 1:
        raise ValueError(f"shard count must be a positive integer, got {shards!r}")
    if len(set(names)) != len(names):
        raise ValueError("cannot partition a population that names a suite twice")

    def weight(name: str) -> int:
        return hints.get(name, default_ms)

    loads = [0] * shards
    buckets: list[list[str]] = [[] for _ in range(shards)]
    for name in sorted(names, key=lambda n: (-weight(n), n)):
        target = min(range(shards), key=lambda k: (loads[k], k))
        buckets[target].append(name)
        loads[target] += weight(name)
    position = {name: i for i, name in enumerate(names)}
    buckets = [sorted(bucket, key=position.__getitem__) for bucket in buckets]
    # The property everything downstream relies on, checked rather than assumed.
    flat = [name for bucket in buckets for name in bucket]
    if len(flat) != len(names) or set(flat) != set(names):
        raise AssertionError("partition is not a disjoint, exhaustive cover of the population")
    return buckets


def file_digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def head_commit(repo: Path | None = None) -> str | None:
    """The commit actually checked out, from git itself; None when git cannot say."""
    try:
        out = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=repo or REPO,
                             capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    sha = out.stdout.strip()
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


def _is_inside(path: Path, root: Path) -> bool:
    child = os.path.normcase(os.path.abspath(path))
    parent = os.path.normcase(os.path.abspath(root))
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def write_receipt(path: Path, receipt: dict) -> None:
    """Atomic replace, so a reader never sees half a receipt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lockbox_precondition(mode: str) -> str:
    """'' when ``mode`` may run here, otherwise why not. Keyless must hold no key; protected must hold
    one, and the loader must verify and decrypt every served module (checked in a child process,
    which prints nothing but codes, so this process's environment keeps the key for the suites)."""
    present = [k for k in LOCKBOX_KEY_ENVS if os.environ.get(k)]
    if mode == "keyless":
        return f"{', '.join(present)} is set; keyless mode runs without a key" if present else ""
    if "AUXSAYS_LOCKBOX_KEY" not in present:
        return "AUXSAYS_LOCKBOX_KEY is not set"
    # The loader is loaded by path, not through `import lib`: the package would install its own
    # finder first, and that finder takes the key out of the environment.
    probe = ("import importlib.util, sys; from pathlib import Path; scripts = Path(sys.argv[1]); "
             "spec = importlib.util.spec_from_file_location('lockbox_self_check', scripts / 'lib' / 'lockbox.py'); "
             "lb = importlib.util.module_from_spec(spec); spec.loader.exec_module(lb); "
             "codes = lb.LockboxFinder(scripts).self_check(); print(len(codes)); [print(c) for c in codes]")
    env = dict(os.environ)
    env.pop(LOCKBOX_SIDECAR_ENV, None)
    env.pop(LOCKBOX_SENTINEL_ENV, None)
    try:
        proc = subprocess.run([sys.executable, "-c", probe, str(SCRIPTS)], cwd=REPO, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=300, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"loader self-check could not run ({type(exc).__name__})"
    lines = (proc.stdout or "").split()
    if proc.returncode != 0 or not lines or lines[0] != "0":
        codes = [x for x in (proc.stdout or "").splitlines()[1:] if re.fullmatch(r"[a-z_]+ [\w.]+", x)]
        return f"loader self-check failed (exit {proc.returncode}): {', '.join(codes[:8]) or 'no code'}"
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--suite", default="blocking", choices=(*EXECUTED, "all"),
                    help="'all' runs every executed category -- what CI uses")
    ap.add_argument("--list", dest="list_suite", choices=CATEGORIES,
                    help="print the category's suites and exit")
    ap.add_argument("--check-manifest", action="store_true",
                    help="validate the closed-world classification and exit")
    ap.add_argument("--shard", metavar="I/N",
                    help="run only the I-th of N duration-balanced, disjoint slices of the suites")
    ap.add_argument("--receipt", metavar="PATH",
                    help="write a JSON receipt of exactly what ran here; must be outside the checkout")
    ap.add_argument("--lockbox", choices=LOCKBOX_MODES, default="keyless",
                    help="keyless (pull-request CI, no key) or protected (the validator, with the key)")
    args = ap.parse_args(argv)

    sections, problems = load_manifest()
    errors = validate_manifest(sections, problems)
    if errors:
        print("MANIFEST INVALID -- CI cannot run against an open-world classification.\n",
              file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return MANIFEST_ERROR

    if args.check_manifest:
        total = sum(len(v) for v in sections.values())
        print(f"manifest OK: {total} test file(s), each classified exactly once")
        for cat in CATEGORIES:
            mark = "run by CI" if cat in EXECUTED else "not executed"
            print(f"  {cat:<22} {len(sections[cat]):>3}   ({mark})")
        return 0

    if args.list_suite:
        for name in sections[args.list_suite]:
            print(name)
        return 0

    names = ([n for cat in EXECUTED for n in sections[cat]]
             if args.suite == "all" else sections[args.suite])
    if not names:
        print(f"manifest classifies no suites as '{args.suite}'", file=sys.stderr)
        return MANIFEST_ERROR

    shard_index, shard_total = 1, 1
    population = len(names)
    if args.shard is not None:
        try:
            shard_index, shard_total = parse_shard(args.shard)
        except ValueError as exc:
            print(f"USAGE: {exc}", file=sys.stderr)
            return USAGE_ERROR
        try:
            hints, default_ms = load_duration_hints()
        except (OSError, ValueError) as exc:
            print(f"DURATION HINTS INVALID ({HINTS.name}): {exc}", file=sys.stderr)
            return MANIFEST_ERROR
        assigned = partition_suites(names, shard_total, hints, default_ms)[shard_index - 1]
        if not assigned:
            # A shard that runs nothing proves nothing; more shards than suites is a misconfiguration.
            print(f"shard {shard_index}/{shard_total} was assigned no suites", file=sys.stderr)
            return MANIFEST_ERROR
        estimate = sum(hints.get(n, default_ms) for n in assigned) / 1000
        unhinted = [n for n in assigned if n not in hints]
        names = assigned

    precondition = lockbox_precondition(args.lockbox)
    if precondition:
        print(f"LOCKBOX {args.lockbox.upper()} MODE REFUSED: {precondition}", file=sys.stderr)
        return LOCKBOX_ERROR
    trust = lockbox_trust()
    if trust is None:
        # A malformed trust file cannot say which suites may defer: none may.
        print("lock-box trust file malformed: no suite may be deferred", file=sys.stderr)
        locked = names_served = frozenset()
    else:
        locked = frozenset(trust["locked_modules"])
        names_served = locked | frozenset(trust["shadow_modules"])
    defer_set = lockbox_suites(names, locked) if args.lockbox == "keyless" else set()

    receipt_path: Path | None = None
    receipt: dict = {}
    if args.receipt is not None:
        receipt_path = Path(os.path.abspath(args.receipt))
        if _is_inside(receipt_path, REPO):
            # The checkout must end exactly as it began; a receipt written into it would be the
            # first thing the write guard below catches, after every suite had already run.
            print(f"USAGE: --receipt must be outside the checkout ({REPO}), got {receipt_path}",
                  file=sys.stderr)
            return USAGE_ERROR
        receipt = {
            "schema": RECEIPT_SCHEMA,
            "shard": {"index": shard_index, "total": shard_total},
            "category": args.suite,
            "commit": head_commit(),
            "run_id": os.environ.get("GITHUB_RUN_ID") or None,
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT") or None,
            "manifest_digest": file_digest(MANIFEST),
            "hints_digest": file_digest(HINTS) if HINTS.exists() else None,
            "population": population,
            "assigned": list(names),
            "suites": [],
            "completion_state": "running",
            "mutation_check": "not_run",
            "suites_failed": None,
            "exit_code": None,
            "started_at": _utc_now(),
            "finished_at": None,
            "lockbox_mode": args.lockbox,
        }
        try:
            write_receipt(receipt_path, receipt)
        except OSError as exc:
            print(f"RECEIPT UNWRITABLE: {receipt_path}: {exc}", file=sys.stderr)
            return RECEIPT_ERROR

    before = tracked_snapshot()
    if args.shard is not None:
        print(f"AUXSAYS integrity runner -- category '{args.suite}', shard {shard_index}/{shard_total}: "
              f"{len(names)} of {population} suite(s), estimated {estimate:.0f}s"
              + (f", {len(unhinted)} without a duration hint" if unhinted else ""))
    else:
        print(f"AUXSAYS integrity runner -- category '{args.suite}': {len(names)} suite(s)")
    print(f"repo {REPO}  python {sys.version.split()[0]}  platform {sys.platform}")
    print("=" * 84)

    failures: list[tuple[str, str]] = []
    deferred: list[str] = []
    skipped_suites: list[tuple[str, int]] = []
    total_passed = total_failed = total_skipped = 0
    started = time.monotonic()
    for i, name in enumerate(names, 1):
        facts: dict = {}
        ok, detail, passed, failed, skipped, secs = run_one(
            name, facts, lockbox_mode=args.lockbox,
            lockbox_member=name in defer_set, lockbox_locked=locked, lockbox_names=names_served)
        total_passed += passed
        total_failed += failed
        total_skipped += skipped
        if skipped:
            skipped_suites.append((name, skipped))
        head, *rest = detail.splitlines() or [""]
        word = "PASS" if ok else "DEFER" if facts["deferred"] else "FAIL"
        print(f"  [{i:>2}/{len(names)}] {word}  {name:<52} {head}  ({secs:.1f}s)", flush=True)
        for line in rest:
            print(line, flush=True)
        if facts["deferred"]:
            deferred.append(name)
        elif not ok:
            failures.append((name, detail))
        if receipt_path is not None:
            receipt["suites"].append({
                "path": name,
                "expected_checks": EXPECTED_CHECKS.get(name),
                "verdict": "pass" if ok else LOCKBOX_UNAVAILABLE if facts["deferred"] else "fail",
                "passed": passed,
                "failed": failed,
                "total": facts["total"],
                "skipped": skipped,
                "exit_status": facts["exit_status"],
                "timed_out": facts["timed_out"],
                "detail": head,
                "seconds": round(secs, 1),
            })
            try:
                write_receipt(receipt_path, receipt)
            except OSError as exc:
                print(f"RECEIPT UNWRITABLE: {receipt_path}: {exc}", file=sys.stderr)
                return RECEIPT_ERROR

    elapsed = time.monotonic() - started
    print("=" * 84)
    print(f"category       : {args.suite}")
    print(f"suites run     : {len(names)}")
    print(f"suites failed  : {len(failures)}")
    if deferred:
        print(f"suites deferred: {len(deferred)} LOCKBOX_UNAVAILABLE (keyless; deferred to protected "
              f"validation)")
    print(f"checks passed  : {total_passed}")
    print(f"checks failed  : {total_failed}")
    print(f"checks skipped : {total_skipped}")
    print(f"duration       : {elapsed:.1f}s")

    if skipped_suites:
        print("\nsuites that SKIPPED assertions (optional tooling absent -- coverage is reduced):")
        for name, n in skipped_suites:
            print(f"  - {name}: {n} skipped")

    exit_code = 1 if failures else 0
    if failures:
        print("\nfailing suites:")
        for name, detail in failures:
            print(f"  - {name}: {detail.splitlines()[0]}")

    if before is None:
        # FAIL CLOSED. This runner's doctrine is that a skip is a failure, and a write guard that
        # quietly disables itself when git is unavailable was the one place still exempt from it:
        # the run reported "SKIPPED" and still exited 0 while a test clobbered a tracked file.
        print("\nworking-tree check: FAILED -- git unavailable, so writes cannot be detected")
        exit_code = max(exit_code, MUTATION_ERROR)
        mutation_check = "unavailable"
    else:
        moved = diff_snapshots(before, tracked_snapshot() or {})
        if moved:
            print(f"\nworking-tree check: FAILED -- {len(moved)} tracked file(s) changed")
            for p in moved[:25]:
                print(f"  {p}")
            if len(moved) > 25:
                print(f"  ... and {len(moved) - 25} more")
            print("A test mutated the checkout. CI must never write production files.")
            exit_code = max(exit_code, MUTATION_ERROR)
            mutation_check = "mutated"
        else:
            print("\nworking-tree check: clean (no tracked file added, modified or removed)")
            mutation_check = "clean"

    if receipt_path is not None:
        receipt.update(completion_state="complete", mutation_check=mutation_check,
                       suites_failed=len(failures), exit_code=exit_code, finished_at=_utc_now())
        try:
            write_receipt(receipt_path, receipt)
        except OSError as exc:
            print(f"RECEIPT UNWRITABLE: {receipt_path}: {exc}", file=sys.stderr)
            return max(exit_code, RECEIPT_ERROR)
        print(f"receipt        : {receipt_path}")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
