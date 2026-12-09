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
  [V] the migrated suites: each uses the shared reader with named anchors and no raw walk, and,
      driven with one scanned module absent, stops WITHOUT a Results line (it cannot pass and cannot
      be counted); the original planted-line reproduction still fails the deletion check, and the
      same suite refuses when that module is absent;
  [G] no test under auxsays/scripts/tests walks for *.py with a raw glob, and the tests that read a
      .py file directly are exactly the ones inventoried below. A new direct reader is refused here:
      read production source through lib.production_sources.source_of instead. Removing a direct
      read means shrinking the inventory in the same change.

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


def _swallowing_try(tree: ast.AST, call: ast.Call) -> bool:
    """True if the call sits in the body of a try (in the same function) whose handler would catch
    the refusal and carry on: bare, Exception, BaseException, RuntimeError or the refusal itself."""
    catching = {"Exception", "BaseException", "RuntimeError", "ProductionSourceError"}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Try):
                continue
            if not any(call is c for stmt in node.body for c in ast.walk(stmt)):
                continue
            for h in node.handlers:
                names = ([h.type] if not isinstance(h.type, ast.Tuple) else list(h.type.elts)) if h.type else [None]
                for t in names:
                    tname = None if t is None else (t.id if isinstance(t, ast.Name) else getattr(t, "attr", ""))
                    if tname is None or tname in catching:
                        reraises = any(isinstance(s, ast.Raise) and s.exc is None for s in h.body)
                        if not reraises:
                            return True
    return False


def check_migrated_suites() -> None:
    section("[V] every migrated suite reads through the shared reader and stops when a module is absent")
    for name, hidden in MIGRATED.items():
        tree = ast.parse(ps.source_of(f"tests/{name}"))
        calls = _reader_calls(tree)
        check(f"V1 {name}: reads production source only through the shared reader, every scan anchored",
              bool(calls) and all(_anchored(c) for c in calls), f"{len(calls)} reader calls")
        check(f"V2 {name}: no reader call sits inside a try that would swallow the refusal",
              not any(_swallowing_try(tree, c) for c in calls))

    jobs = [(n, {MIGRATED[n]: None}) for n in DRIVEN]
    comfy = ps.source_of("patch_collectors/comfyui.py")
    p8 = "test_powerpoint_multibuild_ingestion.py"
    jobs.append((p8, {"patch_collectors/comfyui.py": comfy + '\n_PLANTED = "os.remove(updates/x)"\n'}))
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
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
SOURCE_FNS = {"getsource", "getsourcelines", "getsourcefile"}


def _py_marked(node: ast.AST, py_names: set[str]) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.endswith(".py"):
            return True
        if isinstance(n, ast.Attribute) and n.attr == "__file__":
            return True
        if isinstance(n, ast.Name) and n.id in py_names:
            return True
    return False


def raw_source_access(text: str) -> tuple[list[int], list[int]]:
    """(lines of raw *.py globs, lines of direct .py reads) in one test file. A direct read is a
    read_text/read_bytes/open whose path mentions a `.py` name, a module's `__file__`, or a name
    bound to one; or an inspect source call."""
    tree = ast.parse(text)
    py_names: set[str] = set()
    for _ in range(3):
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                if _py_marked(n.value, py_names):
                    py_names |= {t.id for t in targets if isinstance(t, ast.Name)}
    globs, reads = [], []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        attr = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        if attr in GLOB_ATTRS and any(isinstance(c, ast.Constant) and isinstance(c.value, str)
                                      and c.value.endswith(".py") for a in n.args for c in ast.walk(a)):
            globs.append(n.lineno)
        elif attr in READ_ATTRS and isinstance(f, ast.Attribute) and _py_marked(f.value, py_names):
            reads.append(n.lineno)
        elif attr == "open" and isinstance(f, ast.Name) and n.args and _py_marked(n.args[0], py_names):
            reads.append(n.lineno)
        elif attr in SOURCE_FNS:
            reads.append(n.lineno)
    return globs, reads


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
    "test_collector_write_authority.py": 6,
    "test_consensus_live_gate.py": 2,
    "test_contextual_assessment.py": 1,
    "test_davinci_archive_check.py": 8,
    "test_davinci_archive_policy.py": 2,
    "test_davinci_bare_version_identity.py": 1,
    "test_davinci_gpu_plugin_bucket.py": 1,
    "test_davinci_refused_methods_disabled.py": 2,
    "test_elevenforum_adapter.py": 2,
    "test_elgato_help_center_adapter.py": 1,
    "test_evidence_classification.py": 1,
    "test_evidence_overview.py": 1,
    "test_frontmatter_roundtrip.py": 4,
    "test_github_api_transport.py": 5,
    "test_growth3_verdict_policy.py": 1,
    "test_guarded_merge.py": 1,
    "test_http_challenge_detection.py": 3,
    "test_http_credential_scope.py": 4,
    "test_ingestion_run_health.py": 1,
    "test_learn_fetch_same_origin.py": 2,
    "test_method_health_append_delta.py": 2,
    "test_method_reprobe.py": 3,
    "test_obs_source_date_producer.py": 1,
    "test_orchestration_production_adoption.py": 1,
    "test_orchestration_r1.py": 1,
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
    "test_report_facts_output.py": 3,
    "test_source_health_generated_snapshot.py": 1,
    "test_structured_evidence_facts.py": 3,
    "test_teams_classification.py": 2,
    "test_truthful_presentation.py": 1,
    "test_update_linked_tier2.py": 7,
    "test_vendor_onboarding_playbook.py": 1,
    "test_verdict_reason_producer.py": 5,
    "test_version_centred_excerpt.py": 1,
    "test_version_outcome_attribution.py": 3,
    "test_volume_precaution_g87.py": 2,
    "test_windows_evidence_recovery.py": 2,
    "test_windows_identity_not_the_subject.py": 1,
    "test_windows_rollover_convergence.py": 1,
    "test_withdraw_live_citation_rows.py": 1,
    "test_writer_queue_concurrency.py": 1,
}


def check_no_raw_access() -> None:
    section("[G] no raw *.py walk in any test; direct .py readers are exactly the inventory")
    tests = ps.iter_production_sources("tests/**/*.py", include_tests=True,
                                       expect=("tests/test_production_source_scans.py",
                                               "tests/test_powerpoint_multibuild_ingestion.py"))
    globs, reads = {}, {}
    for src in tests:
        g, r = raw_source_access(src.text)
        rel = src.script_rel[len("tests/"):]
        if g:
            globs[rel] = g
        if r:
            reads[rel] = len(r)
    check("G1 the test tree is scanned (non-vacuous)", len(tests) >= 200, str(len(tests)))
    check("G2 no test walks auxsays/scripts (or anywhere) for *.py with a raw glob", not globs, str(globs))
    new = {k: v for k, v in reads.items() if v > DIRECT_READERS.get(k, 0)}
    check("G3 no new direct .py reader: read production source through production_sources.source_of",
          not new, str(new))
    gone = {k: (DIRECT_READERS[k], reads.get(k, 0)) for k in DIRECT_READERS if reads.get(k, 0) < DIRECT_READERS[k]}
    check("G4 the inventory is exact: a removed direct read is removed from it in the same change",
          not gone, str(gone))
    probe = 'from pathlib import Path\nX = Path("a") / "m.py"\nY = X.read_text()\nfor p in Path("s").rglob("*.py"):\n    pass\n'
    g, r = raw_source_access(probe)
    check("G5 the detector itself sees a raw walk and a direct read (it is not blind)", g == [4] and r == [3],
          f"{g} {r}")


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
