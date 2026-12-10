"""Production Python source, as the governed source-scanning tests see it.

Many tests prove a property of "every production module": nothing deletes under updates/, nothing
re-aims the evidence-loss gate, nothing else calls a reader. They used to walk ``auxsays/scripts``
with a raw glob. A walk cannot tell an absent module from a module that does not do the thing being
checked, so a module missing from the working tree silently dropped out of the scan, and a
"nothing does X" check kept passing with the same count.

Every such scan goes through this module instead:

- ``iter_production_sources(*patterns, expect=...)`` returns each matching module's source. Before
  returning anything it RAISES ``ProductionSourceError`` when a module git tracks under
  ``auxsays/scripts`` that the patterns cover is absent, or when a module named in ``expect`` is not
  among those scanned.
- ``source_of(rel)`` returns one module's source and raises the same error when it is absent.

The error is a precondition, not a check: it adds nothing to a suite's count, and a suite that hits
it stops without a Results line, which CI reports as a failure.

Patterns and ``expect`` entries are relative to ``auxsays/scripts`` and use glob syntax: ``*.py``
(top level only), ``lib/*.py``, ``**/*.py`` (any depth), or a literal path. Modules under a
``tests`` directory are excluded unless ``include_tests=True``.

This is the one place a production-source scan reads files. A module the lock box serves (named
locked in lib/lockbox_trust.json, or shadow while AUXSAYS_LOCKBOX_SHADOW_FORCE=1) is read through
the lock box instead of the disk: it is verified and decrypted in memory, it counts as present, and a
scan whose patterns cover it sees it. A bundle that cannot be verified or decrypted raises
LockboxError rather than shrinking the scan. With the shipped empty trust file nothing is served
and every read is the plain file read it always was.
"""
from __future__ import annotations

import os
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Iterable, NamedTuple

from lib import lockbox as _lockbox

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parents[1]
SCRIPTS_REL = SCRIPTS_DIR.relative_to(REPO_ROOT).as_posix()  # "auxsays/scripts"

# Test seam, empty in production: scripts-relative path -> replacement text, or None to treat the
# module as absent from the working tree. Lets a suite be driven with a module missing or altered
# without touching the checkout.
_SIMULATED: dict[str, str | None] = {}

# Variables git honours that could point a subprocess at another repository (a test that drives a
# throwaway repo may have set them). Removed from the environment of the one git call made here.
_GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                      "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
                      "GIT_PREFIX", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM")


class ProductionSourceError(RuntimeError):
    """A source scan could not prove it saw every module it covers."""


class ProductionSource(NamedTuple):
    rel: str   # repo-relative POSIX path, e.g. "auxsays/scripts/lib/http.py"
    text: str

    @property
    def name(self) -> str:
        return self.rel.rsplit("/", 1)[-1]

    @property
    def script_rel(self) -> str:
        """Path relative to auxsays/scripts, e.g. "lib/http.py"."""
        return self.rel[len(SCRIPTS_REL) + 1:]


def _normalise(script_rel: str) -> str:
    rel = str(script_rel).replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    if rel.startswith(SCRIPTS_REL + "/"):
        rel = rel[len(SCRIPTS_REL) + 1:]
    return rel


def _matches(script_rel: str, pattern: str) -> bool:
    """Path.glob semantics for a relative path: ``**`` spans zero or more directories, every other
    segment is a case-sensitive fnmatch of exactly one path segment."""
    parts, pats = script_rel.split("/"), pattern.split("/")

    def walk(i: int, j: int) -> bool:
        if j == len(pats):
            return i == len(parts)
        if pats[j] == "**":
            return any(walk(k, j + 1) for k in range(i, len(parts) + 1))
        return i < len(parts) and fnmatchcase(parts[i], pats[j]) and walk(i + 1, j + 1)

    return walk(0, 0)


def _in_tests(script_rel: str) -> bool:
    return "tests" in script_rel.split("/")[:-1]


def _tracked_modules() -> list[str]:
    """Scripts-relative paths of every ``.py`` file git tracks under auxsays/scripts."""
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARS}
    try:
        out = subprocess.run(
            ["git", "-c", f"safe.directory={REPO_ROOT.as_posix()}", "-C", str(REPO_ROOT),
             "ls-files", "-z", "--", SCRIPTS_REL],
            capture_output=True, env=env, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProductionSourceError(
            f"cannot list the tracked production modules ({type(exc).__name__}); a source scan that "
            f"cannot prove it saw every module refuses to run") from None
    if out.returncode != 0:
        raise ProductionSourceError(
            f"cannot list the tracked production modules (git exit {out.returncode}); a source scan "
            f"that cannot prove it saw every module refuses to run")
    names = [n for n in out.stdout.decode("utf-8").split("\0") if n.endswith(".py")]
    if not names:
        raise ProductionSourceError("git lists no tracked module under " + SCRIPTS_REL)
    return [n[len(SCRIPTS_REL) + 1:] for n in names if n.startswith(SCRIPTS_REL + "/")]


def _served() -> set[str]:
    """Scripts-relative paths the lock box serves now; empty unless something is locked or shadowed."""
    return set(_lockbox.served_paths(SCRIPTS_DIR))


def _present(script_rel: str, served: set[str]) -> bool:
    if script_rel in _SIMULATED:
        return _SIMULATED[script_rel] is not None
    return script_rel in served or (SCRIPTS_DIR / script_rel).is_file()


def _read(script_rel: str, served: set[str]) -> str:
    simulated = _SIMULATED.get(script_rel)
    if simulated is not None:
        return simulated
    if script_rel in served:
        source = _lockbox.served_source(script_rel, SCRIPTS_DIR)
        if source is not None:
            return source
    return (SCRIPTS_DIR / script_rel).read_text(encoding="utf-8")


def source_of(script_rel: str) -> str:
    """The source text of one production module, e.g. ``source_of("lib/http.py")``.

    Raises ProductionSourceError when the module is absent, so a check that reads one named module
    can never run against nothing."""
    rel = _normalise(script_rel)
    if not rel.endswith(".py"):
        raise ValueError(f"source_of takes a .py path relative to {SCRIPTS_REL}: {script_rel!r}")
    served = _served()
    if not _present(rel, served):
        raise ProductionSourceError(f"{SCRIPTS_REL}/{rel} is absent: the check that reads it cannot run")
    return _read(rel, served)


def iter_production_sources(*patterns: str, expect: Iterable[str],
                            include_tests: bool = False) -> list[ProductionSource]:
    """Every production module matching ``patterns``, sorted by path, with its source text.

    ``expect`` must name at least one module the scan is known to need; each must be among those
    scanned. Raises ProductionSourceError, before returning anything, when a tracked module the
    patterns cover is absent or an expected module was not scanned."""
    if not patterns:
        raise ValueError("iter_production_sources needs at least one pattern")
    pats = [_normalise(p) for p in patterns]
    for p in pats:
        if not p.endswith(".py"):
            raise ValueError(f"a production-source pattern must end in .py: {p!r}")
    expected = [_normalise(e) for e in expect]
    if not expected:
        raise ValueError("iter_production_sources needs a non-empty expect: name the modules this "
                         "scan is known to need, so it can prove it saw them")

    def covered(rel: str) -> bool:
        return (include_tests or not _in_tests(rel)) and any(_matches(rel, p) for p in pats)

    served = _served()  # once per scan: it reads the trust file
    found: set[str] = set()
    for pattern in pats:
        for path in SCRIPTS_DIR.glob(pattern):
            if path.is_file():
                rel = path.relative_to(SCRIPTS_DIR).as_posix()
                if covered(rel) and _present(rel, served):
                    found.add(rel)
    found.update(rel for rel in served if covered(rel) and _present(rel, served))
    missing = sorted(rel for rel in _tracked_modules() if covered(rel) and rel not in found)
    if missing:
        raise ProductionSourceError(
            f"{len(missing)} tracked module(s) this scan covers are absent from the working tree, so "
            f"its result would be vacuous for them: {', '.join(missing[:10])}")
    unseen = [e for e in expected if e not in found]
    if unseen:
        raise ProductionSourceError(
            f"module(s) this scan must see were not scanned: {', '.join(unseen)}")
    return [ProductionSource(f"{SCRIPTS_REL}/{rel}", _read(rel, served)) for rel in sorted(found)]

