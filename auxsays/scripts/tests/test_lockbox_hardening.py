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
SWITCH = re.compile(r"CI_SENTINEL|SENTINEL_ENV|LOCKBOX_SIDECAR|SIDECAR_ENV")
SWITCH_OWNERS = {
    "lib/lockbox.py": "defines them",
    "ci/run_integrity_tests.py": "sets them for every suite",
    "tests/test_lockbox_loader.py": "a lock-box suite",
    "tests/test_lockbox_ci_semantics.py": "a lock-box suite",
    "tests/test_lockbox_hardening.py": "this check",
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
# switch once at import, so this matters for what runs AFTER the wipe: a child process, or a suite
# that imports the lock box late.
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


def env_wipes(rel: str, text: str) -> list[int]:
    """Lines of ``text`` that can remove a CI switch without naming it, outside the switch owners:
      * ``os.environ.clear()``, unless the very next statement restores a snapshot with
        ``os.environ.update(...)``; ``os.environ.popitem()``; assigning ``os.environ`` itself;
      * ``del os.environ[...]`` or ``os.environ.pop(...)`` inside a loop or comprehension that walks
        the environment itself, unless that loop visibly keeps the AUXSAYS_LOCKBOX_ names;
      * a subprocess started with ``env=`` a mapping built without the current environment."""
    if rel in SWITCH_OWNERS:
        return []
    tree = ast.parse(text)
    hits: set[int] = set()
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(node, field, None)
            if not isinstance(stmts, list):
                continue
            for i, stmt in enumerate(stmts):
                if _environ_call(stmt, "clear") and not (
                        i + 1 < len(stmts) and _environ_call(stmts[i + 1], "update")):
                    hits.add(stmt.lineno)
        if _environ_call(node, "popitem"):
            hits.add(node.lineno)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(_is_environ(t) for t in targets):
                hits.add(node.lineno)
        walks = []
        if isinstance(node, (ast.For, ast.AsyncFor)) and any(_is_environ(n) for n in ast.walk(node.iter)):
            walks.append(node)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) and any(
                _is_environ(n) for g in node.generators for n in ast.walk(g.iter)):
            walks.append(node)
        for walk in walks:
            if LOCKBOX_PREFIX in ast.unparse(walk):
                continue
            for n in ast.walk(walk):
                if (isinstance(n, ast.Delete) and any(isinstance(t, ast.Subscript) and _is_environ(t.value)
                                                      for t in n.targets)) or _environ_call(n, "pop"):
                    hits.add(n.lineno)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                and node.func.attr in SPAWNS["subprocess"]):
            env = next((k.value for k in node.keywords if k.arg == "env"), None)
            # A literal, or dict() over a literal or nothing; dict(existing, X=1) copies a mapping.
            if isinstance(env, (ast.Dict, ast.DictComp)) or (
                    isinstance(env, ast.Call) and getattr(env.func, "id", None) == "dict"
                    and (not env.args or isinstance(env.args[0], (ast.Dict, ast.DictComp)))):
                src = ast.unparse(env)
                if not any(_is_environ(n) for n in ast.walk(env)) and "child_env(" not in src:
                    hits.add(node.lineno)
    return sorted(hits)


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


def spawn_sites(rel: str, text: str) -> list[tuple[str, int, bool]]:
    """(enclosing function, line, routed) for every process-starting call in ``text``. Import
    aliases are resolved: ``import subprocess as sp; sp.run(...)`` and ``from subprocess import run;
    run(...)`` are spawn sites like ``subprocess.run(...)``."""
    tree = ast.parse(text)
    out = []
    modules = {m: m for m in SPAWNS}  # local name -> spawning module
    functions: set[str] = set()       # local names bound to a spawning function
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name in SPAWNS:
                    modules[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom) and not n.level and n.module in SPAWNS:
            functions |= {a.asname or a.name for a in n.names if a.name in SPAWNS[n.module]}

    def is_spawn(func) -> bool:
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return func.attr in SPAWNS.get(modules.get(func.value.id, ""), ())
        return isinstance(func, ast.Name) and func.id in functions

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, scope + [child.name])
                continue
            if isinstance(child, ast.Call):
                if is_spawn(child.func):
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
    }
    for label, src in flagged.items():
        check(f"H5.6 caught: {label}", env_wipes("tests/test_x.py", src) != [], src)
    accepted = {
        "clear() then restoring the snapshot": "import os\nos.environ.clear()\nos.environ.update(saved)\n",
        "a loop that keeps the lock-box names":
            "import os\nfor k in list(os.environ):\n    if k.startswith('AUXSAYS_') and "
            "not k.startswith('AUXSAYS_LOCKBOX_'):\n        del os.environ[k]\n",
        "popping named keys": "import os\nfor k in ('A', 'B'):\n    os.environ.pop(k, None)\n",
        "a child on a copy of the environment":
            "import os, subprocess\nsubprocess.run(['python'], env={**os.environ, 'X': '1'})\n",
    }
    for label, src in accepted.items():
        check(f"H5.7 accepted: {label}", env_wipes("tests/test_x.py", src) == [], str(env_wipes("tests/test_x.py", src)))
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
