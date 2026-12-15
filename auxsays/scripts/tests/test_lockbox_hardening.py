#!/usr/bin/env python3
"""Hardening of the lock-box CI semantics.

H1: a sidecar line counts only when its code is one the loader raises and its module is locked or
shadow; anything else is `? ?`, which never defers and echoes nothing. H2: only key_missing for a
locked module defers. H3: a suite that deletes, recreates, truncates or rewrites its sidecar without
the runner's nonce cannot erase a record (run end to end through the runner). H4: the receipt schema
moved on, and an old receipt is refused by name. H5: only the lock-box suites may touch the CI
sentinel or the sidecar, by name or by wiping the environment, and a wipe after import does not
switch recording off. H6: every process this code starts that could import an encrypted module
gets the key through child_env(), or is named here with the reason it cannot.

Offline: temporary files and child Python processes only.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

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


# --------------------------------------------------------------------------- H5: the CI switches
# `_CI_SIDECAR` is the switch the loader captured at import: setting it turns recording off.
SWITCH = re.compile(r"CI_SENTINEL|SENTINEL_ENV|LOCKBOX_SIDECAR|SIDECAR_ENV|_CI_SIDECAR")
SWITCH_OWNERS = {
    "lib/lockbox.py": "defines them",
    "ci/run_integrity_tests.py": "sets them for every suite",
    "tests/test_lockbox_loader.py": "a lock-box suite",
    "tests/test_lockbox_ci_semantics.py": "a lock-box suite",
    "tests/test_lockbox_hardening.py": "this check",
    "tests/test_lockbox_runner_isolation.py": "a lock-box suite",
    "tests/test_lockbox_disclosure_scan.py": "a lock-box suite",
}
# Files that may NAME a switch in one constant, to classify it, and nowhere else.
SWITCH_CLASSIFIERS = {"tests/test_owned_method_lifecycle.py": "LOCKBOX"}


def switch_mentions(rel: str, text: str) -> list[int]:
    """Lines of ``text`` that name a CI switch outside what ``rel`` is allowed."""
    if rel in SWITCH_OWNERS:
        return []
    allowed: set[int] = set()
    if rel in SWITCH_CLASSIFIERS:
        for node in ast.parse(text).body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and getattr(node.targets[0], "id", None) == SWITCH_CLASSIFIERS[rel]):
                allowed |= set(range(node.lineno, node.end_lineno + 1))
    return [i for i, line in enumerate(text.splitlines(), 1)
            if SWITCH.search(line) and i not in allowed and not line.lstrip().startswith("#")]


# A switch can also go without being named: the whole environment cleared, every AUXSAYS_* name
# deleted by prefix, or a child started with an environment built from nothing. The loader reads the
# switch once at import, and child_env() hands that captured switch on, so this matters for what runs
# AFTER the wipe outside those paths: a child started without child_env(), or a suite that imports
# the lock box late.
LOCKBOX_PREFIX = "AUXSAYS_LOCKBOX_"


def _is_environ(node) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (
        isinstance(node, ast.Name) and node.id == "environ")


def _environ_call(node, *names: str) -> bool:
    """``node`` is the statement or expression ``os.environ.<name>(...)``."""
    if isinstance(node, ast.Expr):
        node = node.value
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in names and _is_environ(node.func.value))


# The names a filtered child environment must keep.
SWITCH_NAMES = ("AUXSAYS_LOCKBOX_CI_SENTINEL", "AUXSAYS_LOCKBOX_SIDECAR")
_STR_METHODS = {"startswith", "endswith", "upper", "lower", "casefold", "strip"}


class _Unknown(Exception):
    pass


def _snapshot(node) -> bool:
    """``dict(os.environ)``, ``os.environ.copy()`` or ``{**os.environ}``: a copy of the whole environment."""
    if isinstance(node, ast.Call) and not node.keywords:
        if getattr(node.func, "id", None) == "dict" and len(node.args) == 1 and _is_environ(node.args[0]):
            return True
        if _environ_call(node, "copy") and not node.args:
            return True
    return (isinstance(node, ast.Dict) and len(node.keys) == 1 and node.keys[0] is None
            and _is_environ(node.values[0]))


def _over_environ(it) -> bool:
    """``it`` iterates the environment itself: ``os.environ``, its keys or items, or a list of them."""
    while (isinstance(it, ast.Call) and len(it.args) == 1 and not it.keywords
           and getattr(it.func, "id", None) in ("list", "sorted", "tuple", "set")):
        it = it.args[0]
    if (isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr in ("items", "keys")
            and not it.args):
        it = it.func.value
    return _is_environ(it)


def _switch_filter(comp, consts=None) -> list[bool | None]:
    """For each switch name, whether a one-generator comprehension's ``if`` filter lets it through:
    True or False, or None when the filter cannot be judged. The filter is evaluated on that name over
    a small, side-effect-free part of Python (constants, the key, and/or/not, in/==, any/all over a
    literal tuple, and a few str methods); anything else is None."""
    gen = comp.generators[0]
    target = gen.target.elts[0] if isinstance(gen.target, ast.Tuple) and gen.target.elts else gen.target
    if not isinstance(target, ast.Name):
        return [None] * len(SWITCH_NAMES)

    def ev(n, bound):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name) and n.id in bound:
            return bound[n.id]
        if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
            return tuple(ev(e, bound) for e in n.elts)
        if isinstance(n, ast.BoolOp):
            vals = [ev(v, bound) for v in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not ev(n.operand, bound)
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            a, b, op = ev(n.left, bound), ev(n.comparators[0], bound), type(n.ops[0])
            if op in (ast.In, ast.NotIn):
                return (a in b) == (op is ast.In)
            if op in (ast.Eq, ast.NotEq):
                return (a == b) == (op is ast.Eq)
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _STR_METHODS
                and not n.keywords):
            obj = ev(n.func.value, bound)
            if isinstance(obj, str):
                return getattr(obj, n.func.attr)(*[ev(a, bound) for a in n.args])
        if (isinstance(n, ast.Call) and getattr(n.func, "id", None) in ("any", "all") and len(n.args) == 1
                and not n.keywords and isinstance(n.args[0], ast.GeneratorExp)
                and len(n.args[0].generators) == 1 and not n.args[0].generators[0].ifs
                and isinstance(n.args[0].generators[0].target, ast.Name)):
            inner = n.args[0]
            items = ev(inner.generators[0].iter, bound)
            vals = [ev(inner.elt, {**bound, inner.generators[0].target.id: x}) for x in items]
            return any(vals) if n.func.id == "any" else all(vals)
        raise _Unknown(ast.unparse(n))

    out: list[bool | None] = []
    for name in SWITCH_NAMES:
        try:
            out.append(all(bool(ev(cond, {**(consts or {}), target.id: name})) for cond in gen.ifs))
        except (_Unknown, TypeError, ValueError):
            out.append(None)
    return out


def _filter_keeps_switches(comp, consts=None) -> bool:
    """A comprehension over the environment keeps the switches only when its filter provably lets
    every switch name through; an allow-list, or a filter that cannot be judged, drops them."""
    return (len(comp.generators) == 1 and _over_environ(comp.generators[0].iter)
            and all(r is True for r in _switch_filter(comp, consts)))


def _collects_switch(value) -> bool:
    """``value`` can hold a switch name read from the environment: a snapshot, a list of its keys, or
    a comprehension over it whose filter does not provably leave every switch name out."""
    if _snapshot(value) or _over_environ(value):
        return True
    if isinstance(value, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        if not any(_over_environ(g.iter) for g in value.generators):
            return False
        return len(value.generators) != 1 or any(r is not False for r in _switch_filter(value))
    return False


def _built_env(env) -> bool:
    """``env=`` is a mapping written out here (a literal, a comprehension, or ``dict(...)`` over one, over
    the environment, or over nothing), not a mapping that came from somewhere else."""
    if isinstance(env, (ast.Dict, ast.DictComp)):
        return True
    return (isinstance(env, ast.Call) and getattr(env.func, "id", None) == "dict"
            and (not env.args or isinstance(env.args[0], (ast.Dict, ast.DictComp)) or _is_environ(env.args[0])))


def _copies_environ(env, consts=None) -> bool:
    """A built child environment that starts from the whole current environment: ``{**os.environ, ...}``,
    ``dict(os.environ, ...)``, a snapshot, or a comprehension over it whose filter keeps the switches.
    One value read out of the environment (``{'PATH': os.environ['PATH']}``) is not a copy."""
    if _snapshot(env):
        return True
    if isinstance(env, ast.Dict):
        return any(k is None and (_is_environ(v) or _snapshot(v)) for k, v in zip(env.keys, env.values))
    if isinstance(env, ast.DictComp):
        return _filter_keeps_switches(env, consts)
    if isinstance(env, ast.Call) and getattr(env.func, "id", None) == "dict" and env.args:
        return _is_environ(env.args[0]) or _copies_environ(env.args[0], consts)
    return False


def _patch_dict_clears(node) -> bool:
    """``mock.patch.dict(os.environ, ..., clear=True)`` (or ``patch.dict('os.environ', ...)``)."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "dict"):
        return False
    owner = node.func.value
    if not ((isinstance(owner, ast.Attribute) and owner.attr == "patch")
            or (isinstance(owner, ast.Name) and owner.id == "patch")):
        return False
    first = node.args[0] if node.args else None
    if first is None or not (_is_environ(first) or (isinstance(first, ast.Constant) and first.value == "os.environ")):
        return False
    return any(k.arg == "clear" and not (isinstance(k.value, ast.Constant) and not k.value.value)
               for k in node.keywords)


def env_wipes(rel: str, text: str) -> list[int]:
    """Lines of ``text`` that can remove a CI switch without naming it, outside the switch owners:
      * ``os.environ.clear()``, unless the very next statement is ``os.environ.update(<name>)`` and
        ``<name>`` was bound to a snapshot (``dict(os.environ)``, ``os.environ.copy()``,
        ``{**os.environ}``); ``os.environ.popitem()``; assigning ``os.environ`` itself;
        ``patch.dict(os.environ, ..., clear=True)``;
      * ``del os.environ[...]`` or ``os.environ.pop(...)`` inside a loop or comprehension that walks
        the environment, directly or through a name bound to its keys (collected first, deleted in a
        second loop) unless that collection's filter provably leaves the switch names out, and unless
        the loop visibly keeps the AUXSAYS_LOCKBOX_ names;
      * a subprocess, under any import alias, started with ``env=`` a mapping built here that does
        not start from the whole environment: built from nothing, from single values read out of it,
        or a comprehension whose filter drops a switch name."""
    if rel in SWITCH_OWNERS:
        return []
    tree = ast.parse(text)
    spawn_module = _spawn_resolver(tree)
    consts = _module_constants(tree)
    hits: set[int] = set()
    snapshots: set[str] = set()
    derived: set[str] = set()  # names bound to something that can hold a switch name
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if _snapshot(node.value):
                snapshots.update(names)
            if _collects_switch(node.value):
                derived.update(names)

    def restores(stmt) -> bool:
        call = stmt.value if isinstance(stmt, ast.Expr) else None
        return (_environ_call(stmt, "update") and len(call.args) == 1 and not call.keywords
                and isinstance(call.args[0], ast.Name) and call.args[0].id in snapshots)

    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(node, field, None)
            if not isinstance(stmts, list):
                continue
            for i, stmt in enumerate(stmts):
                if _environ_call(stmt, "clear") and not (i + 1 < len(stmts) and restores(stmts[i + 1])):
                    hits.add(stmt.lineno)
        if _environ_call(node, "popitem") or _patch_dict_clears(node):
            hits.add(node.lineno)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(_is_environ(t) for t in targets):
                hits.add(node.lineno)
        walks = []
        iters = []
        if isinstance(node, (ast.For, ast.AsyncFor)):
            iters = [node.iter]
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            iters = [g.iter for g in node.generators]
        for it in iters:
            if any(_is_environ(n) or (isinstance(n, ast.Name) and n.id in derived) for n in ast.walk(it)):
                walks.append(node)
        for walk in walks:
            if LOCKBOX_PREFIX in ast.unparse(walk):
                continue
            for n in ast.walk(walk):
                if (isinstance(n, ast.Delete) and any(isinstance(t, ast.Subscript) and _is_environ(t.value)
                                                      for t in n.targets)) or _environ_call(n, "pop"):
                    hits.add(n.lineno)
        if isinstance(node, ast.Call) and spawn_module(node.func) == "subprocess":
            env = next((k.value for k in node.keywords if k.arg == "env"), None)
            if isinstance(env, ast.Name):
                env = _bound_value(tree, node, env.id)  # `e = {...}; run(..., env=e)`
            if (env is not None and _built_env(env) and not _copies_environ(env, consts)
                    and "child_env(" not in ast.unparse(env)):
                hits.add(node.lineno)
    return sorted(hits)


def _module_constants(tree) -> dict:
    """Module-level names bound exactly once, at the top level, to a literal tuple, list or set of strings
    (``_SKIP = ("GIT_DIR", ...)``), so a filter such as ``k not in _SKIP`` can be judged. A name bound
    anywhere else as well, or to anything else, stays unknown."""
    counts: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        counts[n.id] = counts.get(n.id, 0) + 1
    out: dict = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            v = node.value
            if (isinstance(v, (ast.Tuple, ast.List, ast.Set)) and counts.get(node.targets[0].id) == 1
                    and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in v.elts)):
                out[node.targets[0].id] = tuple(e.value for e in v.elts)
    return out


def _bound_value(tree, call, name: str):
    """The value last bound to ``name`` before ``call``, in the innermost function holding the call (or
    the module): the mapping a child gets when it is built first and passed by name. None when unknown."""
    scope = tree
    for node in ast.walk(tree):
        if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.lineno <= call.lineno <= (node.end_lineno or node.lineno)
                and (scope is tree or node.lineno > scope.lineno)):
            scope = node
    best = None
    for node in ast.walk(scope):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and node.lineno < call.lineno:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets) and (
                    best is None or node.lineno > best.lineno):
                best = node
    return best.value if best is not None else None


# ------------------------------------------------------------------------ H6: unrouted spawn sites
SPAWNS = {"subprocess": {"run", "Popen", "call", "check_call", "check_output"},
          "os": {"system", "popen", "execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp",
                 "spawnv", "spawnve", "spawnl", "posix_spawn", "posix_spawnp"}}
# (file, enclosing function): why its child cannot import an encrypted module.
SPAWN_ALLOWED = {
    ("ci/guarded_merge.py", "GhClient._api"): "runs gh",
    ("ci/lockbox_validation.py", "gh_api"): "runs gh",
    ("lib/http.py", "_curl_fetch_text"): "runs curl",
    ("writer_cycle_recovery.py", "Gh._run"): "runs gh",
    ("lib/automation_writeback.py", "_bounded"): "runs gh and git commands",
    ("lib/automation_writeback.py", "_dispatch_pages_bounded"): "runs the configured gh Pages command",
    ("ci/run_integrity_tests.py", "_run_one_plain"): "the runner never installs the loader; its "
                                                     "own environment still holds the key",
    ("ci/run_integrity_tests.py", "lockbox_precondition"): "same; and the probe loads the loader by path",
}


def _spawn_resolver(tree):
    """``func`` -> the module whose process-starting function it calls, or None. Import aliases are
    resolved: ``import subprocess as sp; sp.run(...)`` and ``from subprocess import run; run(...)``
    are spawns like ``subprocess.run(...)``."""
    modules = {m: m for m in SPAWNS}  # local name -> spawning module
    functions: dict[str, str] = {}    # local name bound to a spawning function -> its module
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name in SPAWNS:
                    modules[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom) and not n.level and n.module in SPAWNS:
            functions.update({a.asname or a.name: n.module for a in n.names if a.name in SPAWNS[n.module]})

    def spawn_module(func) -> str | None:
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            module = modules.get(func.value.id, "")
            return module if func.attr in SPAWNS.get(module, ()) else None
        return functions.get(func.id) if isinstance(func, ast.Name) else None

    return spawn_module


def spawn_sites(rel: str, text: str) -> list[tuple[str, int, bool]]:
    """(enclosing function, line, routed) for every process-starting call in ``text``, under any
    import alias (see ``_spawn_resolver``)."""
    tree = ast.parse(text)
    out = []
    spawn_module = _spawn_resolver(tree)

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, scope + [child.name])
                continue
            if isinstance(child, ast.Call):
                if spawn_module(child.func):
                    env = next((k.value for k in child.keywords if k.arg == "env"), None)
                    first = child.args[0] if child.args else None
                    routed = (env is not None and "child_env(" in ast.unparse(env)) or (
                        isinstance(first, ast.List) and first.elts
                        and isinstance(first.elts[0], ast.Constant) and first.elts[0].value == "git")
                    out.append((".".join(scope) or "<module>", child.lineno, routed))
            visit(child, scope)

    visit(tree, [])
    return out


def unrouted(files: dict[str, str]) -> list[str]:
    return [f"{rel}:{line} {fn}" for rel, text in files.items() for fn, line, routed in spawn_sites(rel, text)
            if not routed and (rel, fn) not in SPAWN_ALLOWED]


def script_sources(include_tests: bool) -> dict[str, str]:
    """Scripts-relative path -> source, through the shared reader (it serves an encrypted module's
    verified source and refuses a scan that cannot prove it saw every tracked module)."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from lib import production_sources as ps
    expect = ("orchestrate_evidence_run.py", "lib/automation_writeback.py") + (
        ("tests/test_owned_method_lifecycle.py",) if include_tests else ())
    prefix = "auxsays/scripts/"
    return {s.rel[len(prefix):]: s.text for s in ps.iter_production_sources("**/*.py", expect=expect,
                                                                             include_tests=include_tests)
            if "node_modules" not in s.rel}


def run_suite() -> int:
    runner = load("auxsays_runner_hardening", SCRIPTS / "ci" / "run_integrity_tests.py")
    agg = load("auxsays_agg_hardening", SCRIPTS / "ci" / "aggregate_integrity_receipts.py")
    lb = load("auxsays_lockbox_hardening", SCRIPTS / "lib" / "lockbox.py")
    tmp = Path(tempfile.mkdtemp(prefix="auxsays-lbh-"))
    LOCKED = frozenset({"lib.rules"})

    print("=" * 92)
    print("H1  a sidecar line counts only with a loader code and a locked or shadow module")
    print("=" * 92)
    codes = runner.lockbox_codes()
    check("H1.1 the runner reads the loader's codes without importing it", codes == lb.CODES and "key_missing" in codes)
    path, header, ident = runner.new_sidecar()

    def records(*lines):
        Path(path).write_text("\n".join([header, *lines]) + "\n", encoding="utf-8")
        return runner.read_sidecar(path, header=header, names=LOCKED)

    check("H1.2 a loader code for a locked module is a record", records("key_missing lib.rules") == ["key_missing lib.rules"])
    check("H1.3 a code the loader never raises is `? ?`", records("totally_fine lib.rules") == ["? ?"])
    check("H1.4 a module that is not locked is `? ?` (nothing a suite wrote is echoed)",
          records("key_missing lib.decrypted_identifier") == ["? ?"])
    check("H1.5 `-` stands for no module", records("bad_signature -") == ["bad_signature -"])
    check("H1.6 extra words are `? ?`", records("key_missing lib.rules extra") == ["? ?"])
    check("H1.7 with no codes readable every line is `? ?`",
          runner.read_sidecar(path, header=header, names=LOCKED, codes=frozenset()) == ["? ?"]
          and runner.lockbox_codes(tmp) == frozenset())
    os.unlink(path)

    print()
    print("=" * 92)
    print("H2  only key_missing for a locked module defers")
    print("=" * 92)
    base = (True, "PASS", 1, 0, 0, 0.1)

    def verdict(recs, locked=LOCKED, mode="keyless", member=True):
        return runner._lockbox_verdict(base, recs, "", mode=mode, member=member, facts={}, locked=locked)[1]

    check("H2.1 key_missing for a locked module defers", verdict(["key_missing lib.rules"]).startswith("LOCKBOX_UNAVAILABLE"))
    check("H2.2 key_missing with no module does not", verdict(["key_missing -"]).startswith("LOCKBOX ERROR"))
    check("H2.3 key_missing for a module that is not locked does not",
          verdict(["key_missing lib.rules"], locked=frozenset()).startswith("LOCKBOX ERROR"))
    check("H2.4 `? ?` does not", verdict(["? ?"]).startswith("LOCKBOX ERROR"))
    check("H2.5 sidecar_removed does not", verdict(["sidecar_removed -"]).startswith("LOCKBOX ERROR"))
    check("H2.6 protected mode defers nothing", verdict(["key_missing lib.rules"], mode="protected").startswith("LOCKBOX ERROR"))

    print()
    print("=" * 92)
    print("H3  a suite cannot erase its own record (end to end through the runner)")
    print("=" * 92)
    prelude = ("import os\np = os.environ['AUXSAYS_LOCKBOX_SIDECAR']\n"
               "with open(p, 'a') as fh:\n    fh.write('key_missing lib.rules\\n')\n")
    tail = "print('Results: 1/1 passed, 0 failed')\n"
    suites = {
        "honest": prelude,
        "truncates": prelude + "open(p, 'w').close()\n",
        "deletes and recreates empty": prelude + "os.remove(p)\nopen(p, 'w').close()\n",
        "deletes": prelude + "os.remove(p)\n",
        "rewrites without the nonce": prelude + "open(p, 'w').write('key_missing lib.rules\\n')\n",
        "replaces the file by rename": prelude + "q = p + '.x'\nopen(q, 'w').write(open(p).readline())\n"
                                                 "os.replace(q, p)\n",
    }
    (tmp / "suites").mkdir()
    saved = runner.REPO
    runner.REPO = tmp
    try:
        out = {}
        for label, body in suites.items():
            rel = f"suites/{label.replace(' ', '_')}.py"
            (tmp / rel).write_text(body + tail, encoding="utf-8")
            facts = {}
            res = runner.run_one(rel, facts, lockbox_mode="keyless", lockbox_member=True,
                                 lockbox_locked=LOCKED, lockbox_names=LOCKED)
            out[label] = (res, facts)
    finally:
        runner.REPO = saved
    check("H3.1 an honest record defers", out["honest"][1].get("deferred") is True, out["honest"][0][1])
    for label in list(suites)[1:]:
        res, facts = out[label]
        check(f"H3.2 a suite that {label} does not pass and does not defer",
              res[0] is False and not facts.get("deferred") and "sidecar_removed" in res[1], res[1][:160])

    print()
    print("=" * 92)
    print("H4  the receipt schema")
    print("=" * 92)
    check("H4.1 the runner writes schema /2", runner.RECEIPT_SCHEMA == "auxsays-integrity-shard-receipt/2")
    check("H4.2 the aggregator expects what the runner writes",
          getattr(agg, "SCHEMA_ID", runner.RECEIPT_SCHEMA) == runner.RECEIPT_SCHEMA)
    old = json.dumps({"schema": "auxsays-integrity-shard-receipt/1", "shard": {}, "suites": []}).encode()
    data, problems = agg.parse_receipt(old, runner.RECEIPT_SCHEMA)
    check("H4.3 a /1 receipt is refused by name, before its fields are read",
          data is None and len(problems) == 1 and "predates" in problems[0], str(problems))

    print()
    print("=" * 92)
    print("H5  only the lock-box suites touch the CI sentinel or the sidecar, by name or by a wipe")
    print("=" * 92)
    hits = {}
    for rel, text in script_sources(include_tests=True).items():
        lines = switch_mentions(rel, text)
        if lines:
            hits[rel] = lines
    for p in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        if SWITCH.search(p.read_text(encoding="utf-8")):
            hits[p.name] = ["workflow"]
    check("H5.1 no other file names a CI switch", not hits, str(hits))
    check("H5.2 a suite that pops the sentinel is caught",
          switch_mentions("tests/test_x.py", "import os\nos.environ.pop('AUXSAYS_LOCKBOX_CI_SENTINEL')\n") == [2])
    check("H5.3 reaching it through the loader's constant is caught",
          switch_mentions("tests/test_x.py", "os.environ.pop(lb.SENTINEL_ENV)\n") == [1])
    check("H5.4 a classifier may name it only inside its constant",
          switch_mentions("tests/test_owned_method_lifecycle.py",
                          "LOCKBOX = frozenset({\n 'AUXSAYS_LOCKBOX_SIDECAR',\n})\nos.environ.pop('AUXSAYS_LOCKBOX_SIDECAR')\n") == [4])
    wipes = {rel: lines for rel, text in script_sources(include_tests=True).items()
             if (lines := env_wipes(rel, text))}
    check("H5.5 no other file clears the environment, deletes AUXSAYS_* names by prefix, or starts a "
          "child with an environment built from nothing", not wipes, str(wipes))
    flagged = {
        "a bare clear()": "import os\nos.environ.clear()\n",
        "clear() not followed by a restore": "import os\nos.environ.clear()\nx = 1\nos.environ.update(s)\n",
        "a prefix-deletion loop": "import os\nfor k in list(os.environ):\n    if k.startswith('AUXSAYS_'):\n"
                                  "        del os.environ[k]\n",
        "a pop over the environment": "import os\n[os.environ.pop(k) for k in list(os.environ) if 'AUX' in k]\n",
        "popitem()": "import os\nos.environ.popitem()\n",
        "replacing the environment": "import os\nos.environ = {}\n",
        "a child with an environment built from nothing":
            "import subprocess\nsubprocess.run(['python', 'x.py'], env={'PATH': '/bin'})\n",
        "clear() then update() from a mapping that is not a snapshot":
            "import os\nos.environ.clear()\nos.environ.update({'PATH': '/bin'})\n",
        "clear() then update() from a name bound to something else":
            "import os\ns = {'PATH': '/bin'}\nos.environ.clear()\nos.environ.update(s)\n",
        "patch.dict(os.environ, clear=True)":
            "import os\nfrom unittest import mock\nwith mock.patch.dict(os.environ, {'PATH': '/bin'}, clear=True):\n"
            "    pass\n",
        "a child env built from one value of the environment":
            "import os, subprocess\nsubprocess.run(['python'], env={'PATH': os.environ['PATH']})\n",
        "prefix keys collected, then deleted in a second loop":
            "import os\nkeys = [k for k in os.environ if k.startswith('AUXSAYS_')]\nfor k in keys:\n"
            "    del os.environ[k]\n",
        "an aliased subprocess with an environment built from nothing":
            "import subprocess as sp\nsp.run(['python'], env={'PATH': '/bin'})\n",
        "a child env filtered of AUXSAYS_*, inline and bound to a name before the call": (
            "import os, subprocess\nsubprocess.run(['python'], env={k: v for k, v in os.environ.items() "
            "if not k.startswith('AUXSAYS_')})\n",
            "import os, subprocess\ndef go():\n    e = {k: v for k, v in os.environ.items() "
            "if not k.startswith('AUXSAYS_')}\n    subprocess.run(['python'], env=e)\n"),
        "a child env from an allow-list comprehension, inline and over a module-level tuple": (
            "import os, subprocess\nsubprocess.run(['python'], env={k: v for k, v in os.environ.items() "
            "if k in ('PATH', 'HOME')})\n",
            "import os, subprocess\n_KEEP = ('PATH', 'HOME')\nsubprocess.run(['python'], "
            "env={k: v for k, v in os.environ.items() if k in _KEEP})\n"),
    }
    for label, src in flagged.items():
        srcs = src if isinstance(src, tuple) else (src,)
        check(f"H5.6 caught: {label}", all(env_wipes("tests/test_x.py", s) != [] for s in srcs),
              str([env_wipes("tests/test_x.py", s) for s in srcs]))
    accepted = {
        "clear() then restoring the snapshot":
            "import os\nsaved = dict(os.environ)\nos.environ.clear()\nos.environ.update(saved)\n",
        "a loop that keeps the lock-box names":
            "import os\nfor k in list(os.environ):\n    if k.startswith('AUXSAYS_') and "
            "not k.startswith('AUXSAYS_LOCKBOX_'):\n        del os.environ[k]\n",
        "popping named keys": "import os\nfor k in ('A', 'B'):\n    os.environ.pop(k, None)\n",
        "a child on a copy of the environment":
            "import os, subprocess\nsubprocess.run(['python'], env={**os.environ, 'X': '1'})\n",
        "a child on dict(os.environ, X=1), inline and bound to a name before the call": (
            "import os, subprocess\nsubprocess.run(['python'], env=dict(os.environ, X='1'))\n",
            "import os, subprocess\ne = {'PATH': '/bin'}\ndef go():\n    e = dict(os.environ, X='1')\n"
            "    subprocess.run(['python'], env=e)\n"),
        "a child env filtered by names that are not the switches, inline and with a module-level tuple": (
            "import os, subprocess\nsubprocess.run(['python'], env={k: v for k, v in os.environ.items()\n"
            "    if 'OPENAI' not in k and not k.endswith('_API_KEY')})\n",
            "import os, subprocess\n_SKIP = ('GIT_DIR', 'GIT_WORK_TREE')\ndef go():\n"
            "    e = {k: v for k, v in os.environ.items()\n"
            "         if k not in _SKIP and 'OPENAI' not in k and not k.endswith('_API_KEY')}\n"
            "    subprocess.run(['python'], env=e)\n"),
        "patch.dict without clear": "import os\nfrom unittest import mock\nmock.patch.dict(os.environ, {'X': '1'})\n",
        "keys collected by a filter that leaves the switches out, then popped":
            "import os\nai = [k for k in os.environ if any(t in k.upper() for t in ('OPENAI', 'GEMINI'))]\n"
            "saved = {k: os.environ.pop(k) for k in ai}\n",
    }
    for label, src in accepted.items():
        srcs = src if isinstance(src, tuple) else (src,)
        check(f"H5.7 accepted: {label}", all(env_wipes("tests/test_x.py", s) == [] for s in srcs),
              str([env_wipes("tests/test_x.py", s) for s in srcs]))
    sidecar = tmp / "wipe.sidecar"
    sidecar.write_text("", encoding="utf-8")
    import subprocess as sp
    wiped = sp.run([sys.executable, "-c",
                    "import os, sys\nsys.path.insert(0, sys.argv[1])\nfrom lib import lockbox as lb\n"
                    "for k in list(os.environ):\n    if k.startswith('AUXSAYS_'):\n        del os.environ[k]\n"
                    "os.environ.clear()\n"
                    "try:\n    raise lb.LockboxError('key_missing', 'lib.rules')\nexcept lb.LockboxError:\n    pass\n",
                    str(SCRIPTS)],
                   capture_output=True, text=True,
                   env={**os.environ, "AUXSAYS_LOCKBOX_CI_SENTINEL": "1", "AUXSAYS_LOCKBOX_SIDECAR": str(sidecar)})
    check("H5.8 a suite that wipes its environment after importing the loader still records an error",
          wiped.returncode == 0 and sidecar.read_text(encoding="utf-8") == "key_missing lib.rules\n",
          f"rc={wiped.returncode} {sidecar.read_text(encoding='utf-8')!r} {wiped.stderr[-300:]}")
    check("H5.9 setting the loader's captured switch is caught",
          switch_mentions("tests/test_x.py", "from lib import lockbox as lb\nlb._CI_SIDECAR = None\n") == [2])
    sidecar.write_text("", encoding="utf-8")
    child = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom lib import lockbox as lb\n"
             "try:\n    raise lb.LockboxError('key_missing', 'lib.rules')\nexcept lb.LockboxError:\n    pass\n")
    spawned = sp.run([sys.executable, "-c",
                      "import os, subprocess, sys\nsys.path.insert(0, sys.argv[1])\nfrom lib import lockbox as lb\n"
                      "keep = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT') if k in os.environ}\n"
                      "os.environ.clear()\nos.environ.update(keep)\n"
                      "p = subprocess.run([sys.executable, '-c', sys.argv[2], sys.argv[1]], env=lb.child_env())\n"
                      "sys.exit(p.returncode)\n", str(SCRIPTS), child],
                     capture_output=True, text=True,
                     env={**os.environ, "AUXSAYS_LOCKBOX_CI_SENTINEL": "1", "AUXSAYS_LOCKBOX_SIDECAR": str(sidecar)})
    check("H5.10 a child started through child_env() after the suite wiped its environment still records",
          spawned.returncode == 0 and sidecar.read_text(encoding="utf-8") == "key_missing lib.rules\n",
          f"rc={spawned.returncode} {sidecar.read_text(encoding='utf-8')!r} {spawned.stderr[-300:]}")
    from types import SimpleNamespace
    saved_switch = lb._CI_SIDECAR
    try:
        lb._CI_SIDECAR = None
        quiet = (lb.child_env({}), lb.LockboxFinder.child_env(SimpleNamespace(_key_env={}), {}))
        lb._CI_SIDECAR = "side.txt"
        on = {lb.SENTINEL_ENV: "1", lb.SIDECAR_ENV: "side.txt"}
        handed = (lb.child_env({lb.SIDECAR_ENV: "other"}),
                  lb.LockboxFinder.child_env(SimpleNamespace(_key_env={lb.KEY_ENV: "k"}), {}))
    finally:
        lb._CI_SIDECAR = saved_switch
    check("H5.11 both child_env paths hand on the switch captured at import, and add nothing outside CI",
          quiet == ({}, {}) and handed == (on, {**on, lb.KEY_ENV: "k"}), f"{quiet} {handed}")

    print()
    print("=" * 92)
    print("H6  every child that could import an encrypted module gets the key")
    print("=" * 92)
    files = script_sources(include_tests=False)
    missing = unrouted(files)
    check("H6.1 no unrouted spawn site", not missing, "; ".join(missing))
    stale = [k for k in SPAWN_ALLOWED if not any(fn == k[1] for fn, _, _ in spawn_sites(k[0], files.get(k[0], "")))]
    check("H6.2 every allow-listed site still exists", not stale, str(stale))
    routed = {rel: [s for s in spawn_sites(rel, files[rel]) if s[2] and "child_env(" in files[rel]]
              for rel in ("orchestrate_evidence_run.py", "readmit_adjudicated_rows.py", "withdraw_live_citation_rows.py",
                          "withdraw_windows_confirmed_and_duplicate_rows.py", "lib/automation_writeback.py")}
    check("H6.3 the scripts that start Python children route them", all(routed.values()), str(routed))
    probe = "import subprocess, sys\ndef f():\n    subprocess.run([sys.executable, 'x.py'])\n"
    check("H6.4 a new unrouted Python child is caught", unrouted({"new.py": probe}) == ["new.py:3 f"])
    check("H6.5 a shell child is caught", unrouted({"new.py": "import os\nos.system('python x.py')\n"}) == ["new.py:2 <module>"])
    check("H6.6 a git child is exempt and a routed child passes",
          unrouted({"new.py": "import subprocess\nsubprocess.run(['git', 'status'])\n"
                              "subprocess.run(['python'], env=child_env())\n"}) == [])
    aliased = {
        "import subprocess as sp": "import subprocess as sp, sys\nsp.run([sys.executable, 'x.py'])\n",
        "from subprocess import run": "from subprocess import run\nrun(['python', 'x.py'])\n",
        "from subprocess import Popen as P": "from subprocess import Popen as P\nP(['python', 'x.py'])\n",
        "import os as _os": "import os as _os\n_os.system('python x.py')\n",
    }
    for label, src in aliased.items():
        check(f"H6.8 an aliased spawn is caught ({label})", unrouted({"new.py": src}) == ["new.py:2 <module>"],
              str(unrouted({"new.py": src})))
    aw = sp.run([sys.executable, "-c", "import sys, os; sys.path.insert(0, sys.argv[1]); "
                 "os.environ['AUXSAYS_LOCKBOX_KEY'] = 'k'; import automation_writeback as w; "
                 "print(w._child_env().get('AUXSAYS_LOCKBOX_KEY'))", str(SCRIPTS / "lib")],
                capture_output=True, text=True)
    check("H6.7 the writeback, run as a bare script, hands its key on", aw.stdout.strip() == "k", aw.stderr[-300:])

    print()
    print("=" * 92)
    print("H7  the record's docstring says what it does not protect")
    print("=" * 92)
    doc = lb._record.__doc__ or ""
    check("H7.1 it names the in-place rewrite it cannot detect", "not a boundary" in doc and "nonce" in doc)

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
