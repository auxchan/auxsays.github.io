#!/usr/bin/env python3
"""One collector that cannot be imported, built or given its write surface costs only its own product.

The runner already isolated a collector that RAISES while collecting. It did not isolate the steps
before that: the always-on collectors were imported at module level, a product's collector was
constructed and its write surface declared (which imported the Acrobat and NVIDIA collectors for
their file paths) outside the per-product try. Any of those failing killed the whole run before or
between products, so every other product lost its cycle and nothing was written back.

Guarantees under test:
  [A] importing the runner, building the registry with every enable flag on, and declaring every
      product's write surface import NO collector module; every registry entry still resolves to a
      real collector class, so laziness cannot hide a misspelt module;
  [B] a collector whose import fails (missing module, syntax error, any import-time exception),
      whose constructor raises, or whose write surface cannot be declared fails ONE product: the
      others before and after it complete, the run is `partial` and exits 0, the reason is
      normalised; when every product fails the run is `failed` and exits 1;
  [W] in write mode the failing product's transaction is begun BEFORE its collector is imported
      and is rolled back, never committed, and the healthy products' transactions commit;
  [D] structurally, the registry lookup call, the write-surface declaration and the transaction
      construction are statements inside the per-product try in `main`, and neither the module
      nor the registry/surface functions import a collector.

Dry-run and fake transactions only: nothing here writes the checkout or touches the network.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_collector_failure_isolation.py
"""
from __future__ import annotations

import ast
import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import traceback
import types
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import run_patch_evidence_collection as R  # noqa: E402
from lib.production_sources import source_of  # noqa: E402
from patch_collectors import base  # noqa: E402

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


EVERY_FLAG = {getattr(R, name): "true" for name in dir(R) if name.endswith("_ENABLE_ENV")}


def _collector_modules() -> set[str]:
    """Every module a registry entry names (all flags on), plus the NVIDIA forum source module whose
    state path the runner used to import for the write surface."""
    reg = R.build_collectors(EVERY_FLAG)
    mods = {f"patch_collectors.{e.module}" for e in reg.values() if isinstance(e, R.LazyCollector)}
    return mods | {"patch_collectors.nvidia_forum_source"}


def _fresh_interpreter(code: str) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(_SCRIPTS), env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    return proc.returncode, proc.stdout + proc.stderr


# --------------------------------------------------------------------------------------- fakes
def _row(pid: str) -> dict:
    return base.method_health_row(
        product_id=pid, update_version="1.0", method_id="m1", source_type="s", status="success",
        candidates_found=1, accepted_reports=1, rejected_reports=0, blocked_reason="",
        last_run="2026-12-09T00:00:00Z", notes="")


EVENTS: list[str] = []


class _OK:
    def __init__(self, pid: str) -> None:
        self.pid = pid
        EVENTS.append(f"construct:{pid}")

    def collect(self, ctx):
        return [{"product_id": self.pid, "accepted_count": 1, "rejected_count": 0,
                 "method_health": [_row(self.pid)]}]


class _BadInit:
    def __init__(self) -> None:
        raise RuntimeError("constructor failed with private detail /home/runner/x token=abc")


_FAKE_MODULES = {
    "patch_collectors._iso_ok_a": ("ok", "aaa-product"),
    "patch_collectors._iso_ok_z": ("ok", "zzz-product"),
    "patch_collectors._iso_ok_surface": ("ok", "mmm-surface"),
    "patch_collectors._iso_syntax": ("raise", SyntaxError("invalid syntax (private.py, line 3)")),
    "patch_collectors._iso_runtime": ("raise", RuntimeError("import-time failure with private detail")),
}


def _fake_import(name: str):
    EVENTS.append(f"import:{name.rsplit('.', 1)[-1]}")
    spec = _FAKE_MODULES.get(name)
    if spec is None:
        return importlib.import_module(name)  # real import: a missing module raises ModuleNotFoundError
    kind, value = spec
    if kind == "raise":
        raise value
    mod = types.ModuleType(name)
    mod.Collector = lambda pid=value: _OK(pid)
    return mod


class _FakeTxn:
    instances: list["_FakeTxn"] = []

    def __init__(self, repo_root, surface, require_git=False) -> None:
        self.surface = list(surface)
        self.state = "new"
        self.product = None
        _FakeTxn.instances.append(self)

    def begin(self) -> None:
        self.state = "begun"
        EVENTS.append("begin")

    def undeclared_mutations(self):
        return []

    def declared_mutations(self):
        return set()

    def baseline_bytes(self, path):
        return None

    def commit(self) -> None:
        self.state = "committed"

    def rollback(self) -> None:
        self.state = "rolled_back"


def _run(registry: dict, argv: list[str], *, surface_fault: str | None = None):
    """Drive the real runner main() over a stubbed registry. Returns (rc, payload, stdout)."""
    saved = (R.build_collectors, R.importlib, R._extra_write_surface, R.CollectorTransaction,
             R._validate_ownership, R.upsert_method_health, R.rejection_ledger)
    real_surface = R._extra_write_surface

    def surface(pid):
        if pid == surface_fault:
            raise OSError("surface declaration failed with private detail /home/runner/x")
        return real_surface(pid)

    R.build_collectors = lambda env=None: registry
    R.importlib = types.SimpleNamespace(import_module=_fake_import)
    R._extra_write_surface = surface
    R.CollectorTransaction = _FakeTxn
    R._validate_ownership = lambda *a, **k: None
    R.upsert_method_health = lambda rows: (0, len(rows), rows)
    R.rejection_ledger = types.SimpleNamespace(record_run=lambda rows: (0, 0))
    _FakeTxn.instances = []
    EVENTS.clear()
    for k in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"):
        os.environ.pop(k, None)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = R.main(argv)
    except BaseException as exc:  # noqa: BLE001 - a runner that dies is the result under test
        rc = f"raised {type(exc).__name__}"
    finally:
        (R.build_collectors, R.importlib, R._extra_write_surface, R.CollectorTransaction,
         R._validate_ownership, R.upsert_method_health, R.rejection_ledger) = saved
    out = buf.getvalue()
    try:
        payload = json.loads(out[out.index('{\n  "generated_at"'):])
    except ValueError:
        payload = {}
    return rc, payload, out


def _by_product(payload: dict) -> dict:
    return {c["product_id"]: c for c in payload.get("collectors", [])}


LC = R.LazyCollector
HEALTHY = {"aaa-product": LC("_iso_ok_a", "Collector"), "zzz-product": LC("_iso_ok_z", "Collector")}


# --------------------------------------------------------------------------------------- [A]
def check_nothing_imported_early() -> None:
    section("[A] no collector module is imported to register, list or declare a product")
    mods = sorted(_collector_modules())
    code = (
        "import json, sys\n"
        "import run_patch_evidence_collection as R\n"
        "after_import = sorted(m for m in sys.modules if m in MODS)\n"
        "flags = {getattr(R, n): 'true' for n in dir(R) if n.endswith('_ENABLE_ENV')}\n"
        "reg = R.build_collectors(flags)\n"
        "after_registry = sorted(m for m in sys.modules if m in MODS)\n"
        "surfaces = {pid: [p.as_posix() for p in R._extra_write_surface(pid)] for pid in reg}\n"
        "after_surface = sorted(m for m in sys.modules if m in MODS)\n"
        "print(json.dumps({'import': after_import, 'registry': after_registry, 'surface': after_surface,\n"
        "                  'n': len(reg), 'surfaces': surfaces}))\n"
    ).replace("MODS", repr(set(mods)))
    rc, out = _fresh_interpreter(code)
    try:
        got = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {}
    check("A1 importing the runner imports no collector module",
          rc == 0 and got.get("import") == [], out[-400:])
    check("A2 building the registry with every enable flag on imports no collector module",
          rc == 0 and got.get("registry") == [] and got.get("n", 0) >= 10, out[-400:])
    check("A3 declaring every registered product's write surface imports no collector module",
          rc == 0 and got.get("surface") == [], out[-400:])

    reg = R.build_collectors(EVERY_FLAG)
    unresolved = {}
    for pid, entry in reg.items():
        try:
            cls = R.collector_class(entry)
            if not (isinstance(entry, R.LazyCollector) and isinstance(cls, type) and callable(getattr(cls, "collect", None))):
                unresolved[pid] = repr(entry)
        except Exception as exc:  # noqa: BLE001
            unresolved[pid] = f"{entry!r}: {type(exc).__name__}"
    check("A4 every registry entry is lazy AND resolves to a collector class with collect()",
          not unresolved and len(reg) >= 10, str(unresolved))

    from patch_collectors import adobe_acrobat_community as ac  # noqa: PLC0415
    from patch_collectors import nvidia_forum_source as nfs  # noqa: PLC0415
    acr = {p for pid in R.ACROBAT_CONSENSUS_PRODUCT_IDS for p in R._extra_write_surface(pid)}
    nv = {p for pid in R.NVIDIA_FORUM_PRODUCT_IDS for p in R._extra_write_surface(pid)}
    check("A5 the declared surfaces are exactly the files those collectors write (one definition)",
          acr == {ac.TIER2_PATH, ac.TIER3_PATH} and nv == {nfs.STATE_PATH}
          and ac.TIER2_PATH.name == "acrobat_update_linked_evidence.yml"
          and ac.TIER3_PATH.name == "recent_acrobat_reports.yml"
          and nfs.STATE_PATH.name == "nvidia_forum_state.json", f"{acr} {nv}")
    other = sorted(pid for pid in reg if pid not in R.ACROBAT_CONSENSUS_PRODUCT_IDS
                   and pid not in R.NVIDIA_FORUM_PRODUCT_IDS and R._extra_write_surface(pid))
    check("A6 and no other product declares an extra surface", not other, str(other))


# --------------------------------------------------------------------------------------- [B]
def check_one_product_fails() -> None:
    section("[B] a fault before collection fails ONE product; the rest of the run completes")
    cases = {
        "missing module": LC("_iso_no_such_module_anywhere", "Collector"),
        "syntax error at import": LC("_iso_syntax", "Collector"),
        "exception at import": LC("_iso_runtime", "Collector"),
        "missing class in the module": LC("_iso_ok_a", "NoSuchCollector"),
        "constructor raises": _BadInit,
    }
    expected_reason = {
        "missing module": "collector_error:ModuleNotFoundError",
        "syntax error at import": "collector_error:SyntaxError",
        "exception at import": "collector_error:RuntimeError",
        "missing class in the module": "collector_error:AttributeError",
        "constructor raises": "collector_error:RuntimeError",
    }
    for label, broken in cases.items():
        registry = {**HEALTHY, "mmm-broken": broken}
        rc, payload, out = _run(registry, ["--dry-run"])
        by = _by_product(payload)
        check(f"B1 {label}: the run completes partial with exit 0",
              rc == 0 and payload.get("outcome") == "partial", f"rc={rc} outcome={payload.get('outcome')}")
        check(f"B2 {label}: the products before AND after it both complete",
              by.get("aaa-product", {}).get("ok") is True and by.get("zzz-product", {}).get("ok") is True
              and payload.get("failed_collectors") == ["mmm-broken"], str(payload.get("failed_collectors")))
        check(f"B3 {label}: the reason is normalised, with no raw detail",
              by.get("mmm-broken", {}).get("failure_reason") == expected_reason[label]
              and "private" not in out and "/home/runner" not in out,
              str(by.get("mmm-broken", {}).get("failure_reason")))

    rc, payload, out = _run(dict(HEALTHY, **{"mmm-surface": LC("_iso_ok_surface", "Collector")}), ["--dry-run"],
                            surface_fault="mmm-surface")
    by = _by_product(payload)
    check("B4 a write surface that cannot be declared fails only that product",
          rc == 0 and payload.get("failed_collectors") == ["mmm-surface"]
          and by.get("aaa-product", {}).get("ok") is True and by.get("zzz-product", {}).get("ok") is True
          and by.get("mmm-surface", {}).get("failure_reason") == "collector_error:OSError"
          and "private" not in out, f"rc={rc} {payload.get('failed_collectors')}")
    check("B5 and that product's collector was never imported (nor constructed)",
          "import:_iso_ok_a" in EVENTS and "import:_iso_ok_surface" not in EVENTS
          and "construct:mmm-surface" not in EVENTS, str(EVENTS))

    rc, payload, _out = _run({"a-broken": LC("_iso_syntax", "C"), "b-broken": LC("_iso_no_such_module_anywhere", "C")},
                             ["--dry-run"])
    check("B6 when every product fails to import, the run is failed, exits 1 and is not writeback-eligible",
          rc == 1 and payload.get("outcome") == "failed" and payload.get("writeback_eligible") is False,
          f"rc={rc} {payload.get('outcome')}")


# --------------------------------------------------------------------------------------- [W]
def check_write_mode_rollback() -> None:
    section("[W] write mode: the failing product's transaction rolls back; the healthy ones commit")
    registry = {**HEALTHY, "mmm-broken": LC("_iso_runtime", "Collector")}
    rc, payload, _out = _run(registry, ["--write"])
    states = [t.state for t in _FakeTxn.instances]
    check("W1 one transaction per product, and the run still exits 0 as partial",
          rc == 0 and payload.get("outcome") == "partial" and len(states) == 3, f"rc={rc} {states}")
    check("W2 the failing product's transaction is rolled back and the healthy ones are committed",
          states == ["committed", "rolled_back", "committed"], str(states))
    by = _by_product(payload)
    check("W3 the failing product contributes no rows and no accepted reports",
          by.get("mmm-broken", {}).get("method_health_rows") == 0
          and by.get("mmm-broken", {}).get("accepted_count") == 0
          and payload.get("method_health_rows") == 2, str(by.get("mmm-broken")))
    order = [e for e in EVENTS if e == "begin" or e.startswith("import:")]
    check("W4 each product's transaction begins BEFORE its collector module is imported",
          order == ["begin", "import:_iso_ok_a", "begin", "import:_iso_runtime", "begin", "import:_iso_ok_z"],
          str(order))
    rc, payload, _out = _run(dict(HEALTHY, **{"mmm-surface": LC("_iso_ok_surface", "Collector")}), ["--write"],
                             surface_fault="mmm-surface")
    states = [t.state for t in _FakeTxn.instances]
    check("W5 a product whose surface cannot be declared gets no transaction at all; the others commit",
          rc == 0 and states == ["committed", "committed"], f"rc={rc} {states}")


# --------------------------------------------------------------------------------------- [D]
def _calls_named(node: ast.AST, name: str) -> list[ast.Call]:
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            fname = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if fname == name:
                out.append(n)
    return out


def check_structure() -> None:
    section("[D] the statements themselves sit inside the per-product try")
    tree = ast.parse(source_of("run_patch_evidence_collection.py"))
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    main = funcs.get("main")
    loop = next((n for n in ast.walk(main) if isinstance(n, ast.For)
                 and isinstance(n.target, ast.Name) and n.target.id == "product_id"), None) if main else None
    tries = [n for n in loop.body if isinstance(n, ast.Try)
             and any(isinstance(h.type, ast.Name) and h.type.id == "Exception" for h in n.handlers)] if loop else []
    guarded = tries[0] if len(tries) == 1 else None
    in_body = ast.Module(body=list(guarded.body), type_ignores=[]) if guarded else ast.Module(body=[], type_ignores=[])
    lookups_loop = [c for c in ast.walk(loop) if isinstance(c, ast.Call) and isinstance(c.func, ast.Subscript)
                    and isinstance(c.func.value, ast.Name) and c.func.value.id == "collectors"] if loop else []
    lookups_try = [c for c in ast.walk(in_body) if isinstance(c, ast.Call) and isinstance(c.func, ast.Subscript)
                   and isinstance(c.func.value, ast.Name) and c.func.value.id == "collectors"]
    check("D1 the product loop has exactly one try with the isolating `except Exception`",
          guarded is not None, f"{len(tries)} such try blocks")
    check("D2 every `collectors[...]()` call in the loop is inside that try",
          len(lookups_loop) == 1 and lookups_try == lookups_loop, f"loop={len(lookups_loop)} try={len(lookups_try)}")
    for name in ("_extra_write_surface", "CollectorTransaction"):
        loop_calls = _calls_named(loop, name) if loop else []
        try_calls = _calls_named(in_body, name)
        check(f"D3 every `{name}(...)` call in the loop is inside that try",
              len(loop_calls) >= 1 and len(try_calls) == len(loop_calls), f"loop={len(loop_calls)} try={len(try_calls)}")

    def collector_imports(node: ast.AST) -> list[str]:
        found = []
        for n in ast.walk(node):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("patch_collectors"):
                names = [a.name for a in n.names]
                mod = n.module or ""
                if mod == "patch_collectors":
                    found += [x for x in names if x not in ("base", "runtime_budget")]
                elif mod not in ("patch_collectors.base", "patch_collectors.runtime_budget"):
                    found.append(mod)
            elif isinstance(n, ast.Import):
                found += [a.name for a in n.names if a.name.startswith("patch_collectors.")
                          and a.name not in ("patch_collectors.base", "patch_collectors.runtime_budget")]
        return found

    check("D4 the runner imports no collector module anywhere (only base and runtime_budget)",
          collector_imports(tree) == [], str(collector_imports(tree)))
    check("D5 the registry and the surface declaration build no collector themselves",
          all(f in funcs and not _calls_named(funcs[f], "import_module") and not collector_imports(funcs[f])
              for f in ("build_collectors", "_extra_write_surface")))


def run() -> int:
    print("=" * 78)
    print("Collector failure isolation: import, construction and write surface")
    print("=" * 78)
    check_nothing_imported_early()
    check_one_product_fails()
    check_write_mode_rollback()
    check_structure()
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
