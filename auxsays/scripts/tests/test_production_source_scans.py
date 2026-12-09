#!/usr/bin/env python3
"""A test that scans production source can never pass because a module is missing.

Many governed checks prove "no production module does X" by walking auxsays/scripts. A raw walk
cannot tell an absent module from one that does not do X: with a collector's file removed, the
"nothing deletes under updates/" check still passed, with the same count, so the count guard could
not see the lost coverage. Those scans now go through lib.production_sources, which refuses to run
when a module it covers is absent.

Guarantees under test:
  [H] the shared reader: it sees exactly the modules a raw walk saw; it refuses (before returning
      anything) when a tracked module its patterns cover is absent, when a module the caller names
      is not scanned, when it cannot list the tracked modules, or when it is given no anchor; an
      absent module outside its patterns does not affect it; git location variables cannot point it
      at another repository;
  [V] the migrated suites: their scans use the shared reader with named anchors; no try around a
      reader call, or around any caller of one in the same file, swallows the refusal; driven with
      one scanned module absent, a suite stops WITHOUT a Results line (it cannot pass and cannot be
      counted); the original planted-line reproduction still fails the deletion check, and the same
      suite refuses when that module is absent;
  [G] no test under auxsays/scripts/tests walks for .py files (a .py glob, directly or through a
      pattern variable; or a wildcard glob, os.walk, listdir, scandir or iterdir with a .py
      filter), a glob whose pattern cannot be resolved appears only where listed, and the tests
      that read a .py file directly (including through a loop, comprehension or parameter) are
      exactly the ones inventoried below. A new direct reader is refused here: read production
      source through lib.production_sources.source_of instead. Removing a direct read means
      shrinking the inventory in the same change.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_production_source_scans.py
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from lib import production_sources as ps  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


def section(title: str) -> None:
    print("\n" + title)


def _raises(fn, exc_type=ps.ProductionSourceError) -> bool:
    try:
        fn()
    except exc_type:
        return True
    except Exception:  # noqa: BLE001 - the wrong exception is not a refusal
        return False
    return False


class _Simulated:
    """Temporarily simulate modules as absent (None) or with other text, via the reader's seam."""

    def __init__(self, by_rel: dict) -> None:
        self.by_rel = dict(by_rel)

    def __enter__(self):
        ps._SIMULATED.update(self.by_rel)

    def __exit__(self, *exc):
        for k in self.by_rel:
            ps._SIMULATED.pop(k, None)


def _raw_walk(*patterns: str, include_tests: bool = False) -> set[str]:
    """What the scans used to do, for the population comparison (a raw walk on purpose)."""
    found = set()
    for pattern in patterns:
        for path in _SCRIPTS.glob(pattern):
            rel = path.relative_to(_SCRIPTS).as_posix()
            if path.is_file() and (include_tests or "tests" not in rel.split("/")[:-1]):
                found.add(rel)
    return found


# ------------------------------------------------------------------------------------------ [H]
def check_reader() -> None:
    section("[H] the shared reader sees what a raw walk saw, and refuses when it cannot")
    every = {s.script_rel for s in ps.iter_production_sources("**/*.py", expect=("patch_ingest.py",))}
    check("H1 the full production scan is exactly the raw walk, tests excluded",
          every == _raw_walk("**/*.py") and len(every) >= 100 and not any("tests/" in r for r in every),
          f"{len(every)} vs {len(_raw_walk('**/*.py'))}")
    narrow = {s.script_rel for s in ps.iter_production_sources(
        "*.py", "lib/*.py", "patch_collectors/*.py", expect=("lib/patch_decision.py",))}
    check("H2 the top-level, lib and collector scans are exactly their raw walks",
          narrow == _raw_walk("*.py", "lib/*.py", "patch_collectors/*.py"), str(len(narrow)))
    sample = ps.iter_production_sources("lib/*.py", expect=("lib/http.py",))
    text_ok = all(s.text == (_SCRIPTS / s.script_rel).read_text(encoding="utf-8") for s in sample)
    check("H3 each module's text is the file's text, rel is repo-relative, name is the file name",
          text_ok and all(s.rel == f"auxsays/scripts/{s.script_rel}" and s.name == s.script_rel.rsplit("/", 1)[-1]
                          for s in sample))
    with _Simulated({"patch_collectors/comfyui.py": None}):
        check("H4 a tracked module the patterns cover is absent -> refusal, before anything is returned",
              _raises(lambda: ps.iter_production_sources("**/*.py", expect=("patch_ingest.py",))))
        check("H5 an absent module OUTSIDE the patterns does not affect a narrower scan",
              not _raises(lambda: ps.iter_production_sources("lib/*.py", expect=("lib/http.py",))))
        check("H6 source_of an absent module -> refusal",
              _raises(lambda: ps.source_of("patch_collectors/comfyui.py")))
    check("H7 an expected module that the patterns do not cover -> refusal",
          _raises(lambda: ps.iter_production_sources("lib/*.py", expect=("patch_collectors/comfyui.py",))))
    check("H8 no anchor at all -> refusal (ValueError), so no scan can skip naming what it needs",
          _raises(lambda: ps.iter_production_sources("**/*.py", expect=()), ValueError))
    check("H9 a pattern that is not a .py pattern is refused",
          _raises(lambda: ps.iter_production_sources("**/*", expect=("lib/http.py",)), ValueError))
    planted = "PLANTED = 1\n"
    with _Simulated({"lib/http.py": planted}):
        got = {s.script_rel: s.text for s in ps.iter_production_sources("lib/*.py", expect=("lib/http.py",))}
        check("H10 the seam substitutes text (what the planted-line proof below relies on)",
              got.get("lib/http.py") == planted and ps.source_of("lib/http.py") == planted)
    real_run = ps.subprocess.run

    def _no_git(*a, **k):
        raise FileNotFoundError("git")

    def _git_fails(*a, **k):
        return subprocess.CompletedProcess(a, 128, b"", b"fatal")

    try:
        ps.subprocess.run = _no_git
        no_git = _raises(lambda: ps.iter_production_sources("lib/*.py", expect=("lib/http.py",)))
        ps.subprocess.run = _git_fails
        git_fails = _raises(lambda: ps.iter_production_sources("lib/*.py", expect=("lib/http.py",)))
    finally:
        ps.subprocess.run = real_run
    check("H11 git unavailable or failing -> refusal (a scan that cannot list the tracked modules "
          "cannot prove it saw them)", no_git and git_fails)
    saved = {k: os.environ.get(k) for k in ("GIT_DIR", "GIT_WORK_TREE")}
    try:
        os.environ["GIT_DIR"] = str(_REPO / "no-such-git-dir")
        os.environ["GIT_WORK_TREE"] = str(_REPO / "no-such-work-tree")
        redirected = {s.script_rel for s in ps.iter_production_sources("lib/*.py", expect=("lib/http.py",))}
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check("H12 git location variables set by a test cannot point the reader at another repository",
          redirected == _raw_walk("lib/*.py"))
    m = ps._matches
    check("H13 pattern semantics match a directory glob",
          m("a.py", "*.py") and not m("lib/a.py", "*.py") and m("lib/a.py", "**/*.py")
          and m("a.py", "**/*.py") and m("lib/x/a.py", "**/*.py") and not m("lib/x/a.py", "lib/*.py")
          and m("lib/a.py", "lib/*.py") and m("run.py", "run.py") and not m("lib/run.py", "run.py"))
    with_tests = {s.script_rel for s in ps.iter_production_sources(
        "tests/*.py", include_tests=True, expect=("tests/test_production_source_scans.py",))}
    default = {s.script_rel for s in ps.iter_production_sources("tests/*.py", "lib/*.py", expect=("lib/http.py",))}
    check("H14 tests are excluded by default and included only on request",
          "tests/test_production_source_scans.py" in with_tests and len(with_tests) >= 200
          and not any(r.startswith("tests/") for r in default) and "lib/http.py" in default)


# ------------------------------------------------------------------------------------------ [V]
# Every suite whose scan was migrated, with one module each scan covers (simulated absent below).
MIGRATED = {
    "test_powerpoint_multibuild_ingestion.py": "patch_collectors/comfyui.py",
    "test_evidence_loss_guard.py": "orchestrate_evidence_run.py",
    "test_patch_index_identity.py": "collect_obs_reports.py",
    "test_growth3_verdict_policy.py": "lib/verdict_reasons.py",
    "test_update_linked_tier2.py": "lib/report_counts.py",
    "test_acrobat_tiering.py": "patch_collectors/adobe_acrobat_community.py",
    "test_learn_fetch_same_origin.py": "patch_collectors/open_web_source.py",
    "test_assessment_output.py": "lib/assessment_output.py",
    "test_assessment_facts.py": "lib/assessment_facts.py",
    "test_producer_shadow.py": "lib/producer_shadow.py",
    "test_source_health_generated_snapshot.py": "source_health_snapshot.py",
    "test_reddit_access_policy.py": "patch_collectors/davinci.py",
    "test_vendor_onboarding_playbook.py": "patch_collectors/elgato_stream_deck.py",
    "test_owned_method_lifecycle.py": "patch_collectors/base.py",
    "test_powerpoint_build_roles.py": "patch_collectors/microsoft_powerpoint.py",
    "test_version_centred_excerpt.py": "patch_collectors/adobe_premiere.py",
}
# Driven end to end here (the quick ones); the rest are covered statically and by the release proof.
DRIVEN = ("test_powerpoint_multibuild_ingestion.py", "test_patch_index_identity.py", "test_producer_shadow.py",
          "test_source_health_generated_snapshot.py", "test_assessment_output.py",
          "test_learn_fetch_same_origin.py", "test_powerpoint_build_roles.py", "test_update_linked_tier2.py")
READER_CALLS = ("iter_production_sources", "source_of")

_BOOT = (
    "import json, runpy, sys\n"
    "scripts, suite = sys.argv[1], sys.argv[2]\n"
    "simulated = json.loads(open(sys.argv[3], encoding='utf-8').read())\n"
    "sys.path.insert(0, scripts)\n"
    "from lib import production_sources as ps\n"
    "ps._SIMULATED.update(simulated)\n"
    "sys.argv = [suite]\n"
    "runpy.run_path(suite, run_name='__main__')\n"
)


def _drive(name: str, simulated: dict) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    with tempfile.TemporaryDirectory(prefix="source-scan-") as td:
        spec = Path(td) / "simulated.json"
        spec.write_text(json.dumps(simulated), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-c", _BOOT, str(_SCRIPTS), str(_SCRIPTS / "tests" / name),
                               str(spec)], cwd=str(_REPO), env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=600)
    results = [ln for ln in proc.stdout.splitlines() if ln.startswith("Results: ")]
    return {"exit": proc.returncode, "results": results[-1] if results else None,
            "refused": "ProductionSourceError" in proc.stderr, "stdout": proc.stdout, "stderr": proc.stderr}


def _reader_calls(tree: ast.AST) -> list[ast.Call]:
    calls = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name in READER_CALLS:
                calls.append(n)
    return calls


def _anchored(call: ast.Call) -> bool:
    f = call.func
    name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
    if name == "source_of":
        return True
    kw = next((k for k in call.keywords if k.arg == "expect"), None)
    return (kw is not None and isinstance(kw.value, (ast.Tuple, ast.List)) and len(kw.value.elts) >= 1
            and all(isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.endswith(".py")
                    for e in kw.value.elts))


_CATCHES_REFUSAL = {None, "Exception", "BaseException", "RuntimeError", "ProductionSourceError"}


def _handler_types(h: ast.ExceptHandler) -> list:
    if h.type is None:
        return [None]
    elts = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
    return [e.id if isinstance(e, ast.Name) else getattr(e, "attr", "") for e in elts]


def _swallows(node: ast.Try) -> bool:
    """Would this try catch the refusal and carry on? Handlers are tried in order: the first that
    catches it (bare, Exception, BaseException, RuntimeError or the refusal itself) decides, and it
    lets the refusal end the run only by raising (so `except ProductionSourceError: raise` ahead of
    a catch-all is fine)."""
    for h in node.handlers:
        if any(t in _CATCHES_REFUSAL for t in _handler_types(h)):
            return not any(isinstance(stmt, ast.Raise) for stmt in h.body)
    return False


def _reaching_functions(tree: ast.AST) -> set[str]:
    """Functions of this file that read production source, directly or through another function of
    the file (called, or passed by name, e.g. a list of check functions). Module-level names only:
    `subprocess.run` is not this file's `run`."""
    funcs = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    reach = {f.name for f in funcs if _reader_calls(f)}
    while True:
        more = {f.name for f in funcs if f.name not in reach and any(
            isinstance(n, ast.Name) and n.id in reach for n in ast.walk(f))}
        if not more:
            return reach
        reach |= more


def swallowing_tries(text: str) -> list[int]:
    """Lines of the trys that would swallow a refusal: around a reader call, or around a call into
    (or a reference to) a function of the same file that reaches one, however many callers up."""
    tree = ast.parse(text)
    reach = _reaching_functions(tree)
    out: set[int] = set()
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        # Local names that hold such a function, e.g. `for fn in (check_a, check_b): fn()`.
        names = set(reach)
        for n in ast.walk(scope):
            if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension, ast.Assign)):
                value = n.iter if not isinstance(n, ast.Assign) else n.value
                targets = [n.target] if not isinstance(n, ast.Assign) else n.targets
                if any(isinstance(x, ast.Name) and x.id in reach for x in ast.walk(value)):
                    for t in targets:
                        names |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name)}
        for node in ast.walk(scope):
            if not isinstance(node, ast.Try) or not _swallows(node):
                continue
            body = [n for stmt in node.body for n in ast.walk(stmt)]
            if _reader_calls(ast.Module(body=node.body, type_ignores=[])) or any(
                    isinstance(n, ast.Name) and n.id in names for n in body):
                out.add(node.lineno)
    return sorted(out)


_PROBE_CALLER_CATCH_ALL = (
    "from lib.production_sources import source_of\n"
    "def scan():\n"
    "    return source_of('lib/http.py')\n"
    "def section():\n"
    "    return scan()\n"
    "def run():\n"
    "    for fn in (section,):\n"
    "        try:\n"
    "            fn()\n"
    "        except Exception:\n"
    "            pass\n"
)


def check_migrated_suites() -> None:
    section("[V] every migrated suite reads through the shared reader and stops when a module is absent")
    for name, hidden in MIGRATED.items():
        tree = ast.parse(ps.source_of(f"tests/{name}"))
        calls = _reader_calls(tree)
        check(f"V1 {name}: its scans go through the shared reader, every reader call anchored",
              bool(calls) and all(_anchored(c) for c in calls), f"{len(calls)} reader calls")
        swallowing = swallowing_tries(ps.source_of(f"tests/{name}"))
        check(f"V2 {name}: no try around a reader call, or around any caller of one, would swallow the refusal",
              not swallowing, f"try at lines {swallowing}")
    reraised = _PROBE_CALLER_CATCH_ALL.replace(
        "        except Exception:", "        except ProductionSourceError:\n            raise\n        except Exception:")
    check("V5 the swallow check sees a catch-all two callers up, and accepts it behind a re-raise of the refusal",
          swallowing_tries(_PROBE_CALLER_CATCH_ALL) == [8] and swallowing_tries(reraised) == [],
          f"{swallowing_tries(_PROBE_CALLER_CATCH_ALL)} {swallowing_tries(reraised)}")

    jobs = [(n, {MIGRATED[n]: None}) for n in DRIVEN]
    comfy = ps.source_of("patch_collectors/comfyui.py")
    p8 = "test_powerpoint_multibuild_ingestion.py"
    jobs.append((p8, {"patch_collectors/comfyui.py": comfy + '\n_PLANTED = "os.remove(updates/x)"\n'}))
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as pool:
        runs = list(pool.map(lambda j: _drive(*j), jobs))
    for (name, simulated), res in zip(jobs[:-1], runs[:-1]):
        check(f"V3 {name} with {next(iter(simulated))} absent: refuses, exits non-zero, prints NO Results line",
              res["exit"] != 0 and res["results"] is None and res["refused"],
              f"exit={res['exit']} results={res['results']!r} stderr tail={res['stderr'][-300:]!r}")
    planted = runs[-1]
    check("V4 the planted deletion line in a collector still FAILS the 'nothing deletes under updates/' check",
          planted["exit"] == 1 and planted["results"] is not None
          and "FAIL  P8 no script deletes or moves anything under updates/" in planted["stdout"],
          f"exit={planted['exit']} results={planted['results']!r}")


# ------------------------------------------------------------------------------------------ [G]
READ_ATTRS = {"read_text", "read_bytes", "open"}
GLOB_ATTRS = {"glob", "rglob", "iglob"}
LISTING_ATTRS = {"iterdir", "listdir", "scandir"}  # and os.walk (not ast.walk)
SOURCE_FNS = {"getsource", "getsourcelines", "getsourcefile"}
MODULE_FILE_ATTRS = {"__file__", "origin"}  # a module's file, or an import spec's origin
SUFFIX_TEST_FNS = {"endswith", "fnmatch", "fnmatchcase", "match", "filter"}

# Globs whose pattern the detector cannot resolve (no literal: a function parameter), by (test file,
# enclosing function), with how many each has. The detector cannot tell what they select, so each
# one is read and listed here on purpose; the list is exact, like the direct-reader inventory below.
UNRESOLVED_GLOBS = {
    # this suite's own population comparison: a raw walk on purpose, against which the shared
    # reader is checked (H1, H2, H12)
    ("test_production_source_scans.py", "_raw_walk"): 1,
}


def _bound_names(target: ast.AST) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return _bound_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        out: set[str] = set()
        for e in target.elts:
            out |= _bound_names(e)
        return out
    return set()


def _str_constants(node: ast.AST):
    return (n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))


# Calls through which a path keeps naming the same file(s): constructors, joins and containers.
_PATH_PRESERVING = {"Path", "PurePath", "PosixPath", "WindowsPath", "str", "fspath", "join", "joinpath",
                    "resolve", "absolute", "abspath", "realpath", "normpath", "with_name", "with_suffix",
                    "relative_to", "sorted", "list", "tuple", "set", "frozenset", "enumerate", "zip",
                    "reversed", "iter", "chain", "items", "values", "keys"}


def _py_marked(node: ast.AST, py_names: set[str]) -> bool:
    """Does this expression name a .py file (or a collection of them): a `.py` literal, a module's
    `__file__` or an import spec's `origin`, a name bound to one, or a path built from one? The
    directory of a file (`.parent`, `.parents[n]`, `dirname`) is not a .py file, and neither is the
    result of any other call: the .py-ness flows only through paths, joins and containers."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and node.value.endswith(".py")
    if isinstance(node, ast.Name):
        return node.id in py_names
    if isinstance(node, ast.Attribute):
        if node.attr in MODULE_FILE_ATTRS:
            return True
        return node.attr not in ("parent", "parents") and _py_marked(node.value, py_names)
    if isinstance(node, ast.Subscript):
        return _py_marked(node.value, py_names)
    if isinstance(node, ast.BinOp):
        return _py_marked(node.left, py_names) or _py_marked(node.right, py_names)
    if isinstance(node, ast.JoinedStr):
        return any(_py_marked(v, py_names) for v in node.values)
    if isinstance(node, ast.FormattedValue):
        return _py_marked(node.value, py_names)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(_py_marked(e, py_names) for e in node.elts)
    if isinstance(node, ast.Dict):
        return any(_py_marked(e, py_names) for e in (*node.keys, *node.values) if e is not None)
    if isinstance(node, (ast.Starred, ast.NamedExpr)):
        return _py_marked(node.value, py_names)
    if isinstance(node, ast.IfExp):
        return _py_marked(node.body, py_names) or _py_marked(node.orelse, py_names)
    if isinstance(node, ast.BoolOp):
        return any(_py_marked(v, py_names) for v in node.values)
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return _py_marked(node.elt, py_names)
    if isinstance(node, ast.Call):
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        if any(isinstance(a, ast.Attribute) and a.attr in MODULE_FILE_ATTRS for a in node.args):
            return True  # e.g. an aliased Path(module.__file__)
        if name not in _PATH_PRESERVING:
            return False
        return (any(_py_marked(a, py_names) for a in node.args)
                or (isinstance(f, ast.Attribute) and _py_marked(f.value, py_names)))
    return False


def _scope_nodes(root: ast.AST):
    """The nodes of one scope: root's subtree without the bodies of the functions defined in it."""
    stack = list(ast.iter_child_nodes(root))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.extend(ast.iter_child_nodes(n))


def _bindings(scopes: tuple[ast.AST, ...], params: frozenset = frozenset()) -> tuple[set[str], set[str], set[str]]:
    """Names bound, to a fixed point, to (a .py path, a .py glob pattern, any string literal) in the
    given scopes (the module and the functions enclosing a call). A name is bound by an assignment or
    walrus, or as the target (tuple targets included) of a for loop or a comprehension over such a
    value; ``params`` are parameters some caller in the file passes a .py path. Binding is per
    scope, so a loop variable in one function does not mark a same-named variable in another."""
    py_names: set[str] = set(params)
    pattern_names: set[str] = set()
    literal_names: set[str] = set()
    nodes = [n for scope in scopes for n in _scope_nodes(scope)]
    while True:
        before = (len(py_names), len(pattern_names), len(literal_names))
        for n in nodes:
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                names: set[str] = set()
                for t in targets:
                    names |= _bound_names(t)
                value = n.value
            elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                names, value = _bound_names(n.target), n.iter
            else:
                continue
            if _py_marked(value, py_names):
                py_names |= names
            if _py_pattern(value, pattern_names):
                pattern_names |= names
            if any(True for _ in _str_constants(value)) or any(
                    isinstance(x, ast.Name) and x.id in literal_names for x in ast.walk(value)):
                literal_names |= names
        if (len(py_names), len(pattern_names), len(literal_names)) == before:
            return py_names, pattern_names, literal_names


def _py_pattern(node: ast.AST, pattern_names: set[str]) -> bool:
    """A glob pattern that selects .py files: a literal ending in .py, or a name bound to one."""
    return any(v.endswith(".py") for v in _str_constants(node)) or any(
        isinstance(n, ast.Name) and n.id in pattern_names for n in ast.walk(node))


def _wildcard_pattern(node: ast.AST) -> bool:
    """A pattern whose last path part is only stars ("*", "**", "**/*"): it selects every file."""
    return any(v and set(v.replace("\\", "/").rsplit("/", 1)[-1]) == {"*"} for v in _str_constants(node))


def _py_suffix_test(scope: ast.AST) -> bool:
    """Does this scope pick out .py files by name: `.suffix == ".py"`, `.endswith(".py")`, fnmatch?"""
    for n in ast.walk(scope):
        if isinstance(n, ast.Compare):
            if any(v == ".py" for side in (n.left, *n.comparators) for v in _str_constants(side)):
                return True
        elif isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if name in SUFFIX_TEST_FNS and any(v.endswith(".py") for a in n.args for v in _str_constants(a)):
                return True
    return False


def _calls_in_scope(tree: ast.AST) -> list[tuple[ast.Call, ast.AST, str, tuple[ast.AST, ...]]]:
    """Every call with its scope (the enclosing function, or at module level its top-level
    statement), the enclosing function's name, and the chain of scopes it sees (module first)."""
    out: list[tuple[ast.Call, ast.AST, str, tuple[ast.AST, ...]]] = []

    def visit(node: ast.AST, scope, fname: str, chain: tuple[ast.AST, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child, child.name, chain + (child,))
                continue
            here = child if scope is None else scope
            if isinstance(child, ast.Call):
                out.append((child, here, fname, chain))
            visit(child, here, fname, chain)

    visit(tree, None, "<module>", (tree,))
    return out


def raw_source_access(text: str) -> tuple[list[int], list[int], list[tuple[str, int]]]:
    """(lines of raw .py walks, lines of direct .py reads, (function, line) of globs whose pattern
    cannot be resolved) in one test file.

    A raw .py walk is a glob/rglob/iglob whose pattern is (or names) a `.py` pattern; or a wildcard
    glob, os.walk, listdir, scandir or iterdir in a scope that picks out `.py` names. A direct read
    is a read_text/read_bytes/open of a .py path (see _py_marked): a `.py` name, a module's
    `__file__`, an import spec's origin, or a name bound to one by assignment, loop, comprehension
    or a parameter some call passes one; or an inspect source call."""
    tree = ast.parse(text)
    calls = _calls_in_scope(tree)
    functions: dict[str, list] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.setdefault(fn.name, []).append(fn)
    # A parameter is a .py path when some call in the file passes one in that position (or by name).
    marked: dict[int, set[str]] = {}

    def bindings_for(chain):
        params = frozenset(p for c in chain for p in marked.get(id(c), ()))
        return _bindings(chain, params)

    for _ in range(4):
        before = sum(len(v) for v in marked.values())
        cache: dict[tuple[int, ...], tuple] = {}
        for n, _scope, _fname, chain in calls:
            if not (isinstance(n.func, ast.Name) and n.func.id in functions):
                continue
            key = tuple(id(c) for c in chain)
            if key not in cache:
                cache[key] = bindings_for(chain)
            caller_py = cache[key][0]
            for fn in functions[n.func.id]:
                params = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args)]
                for i, arg in enumerate(n.args):
                    if i < len(params) and _py_marked(arg, caller_py):
                        marked.setdefault(id(fn), set()).add(params[i])
                for kw in n.keywords:
                    if kw.arg and _py_marked(kw.value, caller_py):
                        marked.setdefault(id(fn), set()).add(kw.arg)
        if sum(len(v) for v in marked.values()) == before:
            break
    bound: dict[tuple[int, ...], tuple[set[str], set[str], set[str]]] = {}
    globs, reads, unresolved = [], [], []
    for n, scope, fname, chain in calls:
        key = tuple(id(c) for c in chain)
        if key not in bound:
            bound[key] = bindings_for(chain)
        py_names, pattern_names, literal_names = bound[key]
        f = n.func
        attr = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        if attr in GLOB_ATTRS:
            if any(_py_pattern(a, pattern_names) for a in n.args):
                globs.append(n.lineno)
            elif any(_wildcard_pattern(a) for a in n.args) and _py_suffix_test(scope):
                globs.append(n.lineno)
            elif n.args and not any(any(True for _ in _str_constants(a)) or any(
                    isinstance(x, ast.Name) and x.id in literal_names for x in ast.walk(a)) for a in n.args):
                unresolved.append((fname, n.lineno))
        elif (attr in LISTING_ATTRS or (attr == "walk" and isinstance(f, ast.Attribute)
                                        and isinstance(f.value, ast.Name) and f.value.id == "os")):
            if _py_suffix_test(scope):
                globs.append(n.lineno)
        elif attr in READ_ATTRS and isinstance(f, ast.Attribute) and _py_marked(f.value, py_names):
            reads.append(n.lineno)
        elif attr == "open" and isinstance(f, ast.Name) and n.args and _py_marked(n.args[0], py_names):
            reads.append(n.lineno)
        elif attr in SOURCE_FNS:
            reads.append(n.lineno)
    return sorted(globs), sorted(reads), sorted(unresolved)


# Tests that read a .py file directly today, and how many such reads each has. A named direct read
# fails loudly when its file is missing (it cannot pass vacuously), but it bypasses the shared reader,
# so the set may only shrink.
DIRECT_READERS = {
    "test_acrobat_edition_and_health_migration.py": 2,
    "test_acrobat_retired_method_health.py": 1,
    "test_acrobat_tiering.py": 4,
    "test_acrobat_vendor_authority.py": 2,
    "test_adobe_acrobat_community_collector.py": 1,
    "test_assessment_facts.py": 3,
    "test_assessment_output.py": 2,
    "test_automation_writeback.py": 1,
    "test_collector_ownership.py": 1,
    "test_collector_traversal_order.py": 2,
    "test_collector_txn_nested_root.py": 1,
    "test_collector_write_authority.py": 6,
    "test_community_coverage_honesty.py": 2,
    "test_consensus_live_gate.py": 2,
    "test_contextual_assessment.py": 1,
    "test_davinci_archive_policy.py": 2,
    "test_davinci_bare_version_identity.py": 1,
    "test_davinci_gpu_plugin_bucket.py": 1,
    "test_davinci_refused_methods_disabled.py": 2,
    "test_elevenforum_adapter.py": 2,
    "test_elgato_help_center_adapter.py": 1,
    "test_evidence_classification.py": 2,
    "test_evidence_overview.py": 1,
    "test_frontmatter_roundtrip.py": 4,
    "test_github_api_transport.py": 5,
    "test_growth3_verdict_policy.py": 1,
    "test_guarded_merge.py": 1,
    "test_http_challenge_detection.py": 3,
    "test_http_credential_scope.py": 4,
    "test_ingestion_run_health.py": 1,
    "test_learn_fetch_same_origin.py": 4,
    "test_method_health_append_delta.py": 3,
    "test_method_reprobe.py": 3,
    "test_monitoring_health.py": 1,
    "test_obs_source_date_producer.py": 1,
    "test_official_notes_known_issue.py": 1,
    "test_orchestration_production_adoption.py": 1,
    "test_orchestration_r1.py": 2,
    "test_patch_index_identity.py": 1,
    "test_powerpoint_budget_telemetry.py": 1,
    "test_powerpoint_build_roles.py": 1,
    "test_powerpoint_evidence_integrity.py": 4,
    "test_powerpoint_multibuild_ingestion.py": 3,
    "test_powerpoint_production_readiness.py": 1,
    "test_powerpoint_qna_tag_enumeration.py": 1,
    "test_powerpoint_write_path_safety.py": 1,
    "test_premiere_method_routing.py": 1,
    "test_producer_shadow.py": 2,
    "test_public_projection_earned_fields.py": 2,
    "test_reason_validation_contract.py": 1,
    "test_recompute_evidence_classification.py": 1,
    "test_recompute_teams_classification.py": 1,
    "test_rejection_ledger.py": 1,
    "test_report_facts_output.py": 3,
    "test_source_health_generated_snapshot.py": 1,
    "test_structured_evidence_facts.py": 3,
    "test_teams_classification.py": 3,
    "test_truthful_presentation.py": 1,
    "test_update_linked_tier2.py": 7,
    "test_vendor_onboarding_playbook.py": 1,
    "test_verdict_reason_producer.py": 2,
    "test_version_centred_excerpt.py": 1,
    "test_version_outcome_attribution.py": 3,
    "test_volume_precaution_g87.py": 2,
    "test_windows_evidence_recovery.py": 2,
    "test_windows_identity_not_the_subject.py": 1,
    "test_windows_rollover_convergence.py": 1,
    "test_withdraw_live_citation_rows.py": 1,
    "test_writer_queue_concurrency.py": 1,
}


def _marked_lines(probe: str, tag: str) -> list[int]:
    return [i for i, ln in enumerate(probe.splitlines(), 1) if ln.rstrip().endswith(f"# {tag}")]


# Detector probes: each line that must be seen ends with "# W" (a raw .py walk), "# R" (a direct .py
# read) or "# U" (a glob whose pattern cannot be resolved).
_PROBE_BOUND_READS = (
    "import importlib.util\n"
    "from pathlib import Path\n"
    "S = Path('s')\n"
    "for n in ('a.py', 'b.py'):\n"
    "    t = (S / n).read_text()  # R\n"
    "u = [p.read_text() for p in [S / 'lib' / 'd.py']]  # R\n"
    "for i, (m, f) in enumerate([('x.py', 'f')]):\n"
    "    open(S / m)  # R\n"
    "o = importlib.util.find_spec('lib.http').origin\n"
    "v = Path(o).read_text()  # R\n"
    "def body(path):\n"
    "    return path.read_text()  # R\n"
    "body(S / 'e.py')\n"
)
_PROBE_WALKS = (
    "import os\n"
    "from pathlib import Path\n"
    "PAT = '*.py'\n"
    "a = list(Path('s').rglob(PAT))  # W\n"
    "b = [p for p in Path('s').rglob('*') if p.suffix == '.py']  # W\n"
    "for r, d, fs in os.walk('s'):  # W\n"
    "    c = [f for f in fs if f.endswith('.py')]\n"
    "e = [p for p in Path('s').iterdir() if p.name.endswith('.py')]  # W\n"
    "g = [x for x in os.listdir('s') if x.endswith('.py')]  # W\n"
    "h = [x.path for x in os.scandir('s') if x.name.endswith('.py')]  # W\n"
    "def k(pattern):\n"
    "    return list(Path('s').glob(pattern))  # U\n"
)
_PROBE_CLEAN = (
    "import ast\n"
    "from pathlib import Path\n"
    "ROOT = Path(__file__).resolve().parents[2]\n"
    "a = [p for p in Path('s').rglob('*') if p.suffix == '.json']\n"
    "b = list(Path('s').glob('*.md'))\n"
    "c = list(ast.walk(ast.parse('x')))\n"
    "d = (ROOT / 'x.json').read_text()\n"
    "def f():\n"
    "    for path in ('a.py',):\n"
    "        pass\n"
    "def g(path):\n"
    "    return path.read_text()\n"
    "g(ROOT / 'y.yml')\n"
)


def check_no_raw_access() -> None:
    section("[G] no raw .py walk in any test; direct .py readers are exactly the inventory")
    tests = ps.iter_production_sources("tests/**/*.py", include_tests=True,
                                       expect=("tests/test_production_source_scans.py",
                                               "tests/test_powerpoint_multibuild_ingestion.py"))
    globs, reads, unresolved = {}, {}, {}
    for src in tests:
        g, r, u = raw_source_access(src.text)
        rel = src.script_rel[len("tests/"):]
        if g:
            globs[rel] = g
        if r:
            reads[rel] = len(r)
        for fname, _line in u:
            unresolved[(rel, fname)] = unresolved.get((rel, fname), 0) + 1
    check("G1 the test tree is scanned (non-vacuous)", len(tests) >= 200, str(len(tests)))
    check("G2 no test walks for .py files with a raw glob, os.walk, listdir, scandir or iterdir",
          not globs, str(globs))
    new = {k: v for k, v in reads.items() if v > DIRECT_READERS.get(k, 0)}
    check("G3 no new direct .py reader: read production source through production_sources.source_of",
          not new, str(new))
    gone = {k: (DIRECT_READERS[k], reads.get(k, 0)) for k in DIRECT_READERS if reads.get(k, 0) < DIRECT_READERS[k]}
    check("G4 the inventory is exact: a removed direct read is removed from it in the same change",
          not gone, str(gone))
    probe = 'from pathlib import Path\nX = Path("a") / "m.py"\nY = X.read_text()\nfor p in Path("s").rglob("*.py"):\n    pass\n'
    g, r, _u = raw_source_access(probe)
    check("G5 the detector itself sees a raw walk and a direct read (it is not blind)", g == [4] and r == [3],
          f"{g} {r}")
    check("G6 a glob whose pattern cannot be resolved appears only where listed, exactly as listed",
          unresolved == UNRESOLVED_GLOBS, str(unresolved))
    g, r, u = raw_source_access(_PROBE_BOUND_READS)
    check("G7 the detector sees reads of a path bound by a loop, a comprehension, a tuple target, an "
          "import spec's origin or a parameter a caller passes a .py path",
          r == _marked_lines(_PROBE_BOUND_READS, "R") and not g and not u, f"{g} {r} {u}")
    g, r, u = raw_source_access(_PROBE_WALKS)
    check("G8 the detector sees a .py walk through a pattern variable, a wildcard glob, os.walk, listdir, "
          "scandir or iterdir with a .py filter, and a glob with an unresolvable pattern",
          g == _marked_lines(_PROBE_WALKS, "W") and [ln for _f, ln in u] == _marked_lines(_PROBE_WALKS, "U")
          and not r, f"{g} {r} {u}")
    g, r, u = raw_source_access(_PROBE_CLEAN)
    check("G9 and it stays quiet on walks without a .py filter, non-.py globs, ast.walk, a directory taken "
          "from __file__, and a same-named variable in another function",
          (g, r, u) == ([], [], []), f"{g} {r} {u}")


def run() -> int:
    print("=" * 78)
    print("Production source scans cannot pass on a missing module")
    print("=" * 78)
    check_reader()
    check_migrated_suites()
    check_no_raw_access()
    print()
    print("=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    for e in _ERRORS:
        print(f"  - {e}")
    print("=" * 78)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
