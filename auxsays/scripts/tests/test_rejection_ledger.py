#!/usr/bin/env python3
"""K1 rejection ledger: every rejected candidate leaves ONE bounded, text-free row with its gate.

THE DEFECT. Collector rejections were aggregate counters only, and OBS and Windows method-health rows
did not even carry them per gate. The 2026-12-02 production benchmark (F05) found 6 of 8 lost valid OBS
reports were silent `generic_or_no_concrete_issue` rejections with no trace beyond a run-log number.

THE CONTRACT THIS PINS:
  [1] one rejected candidate -> exactly one ledger row, exactly the allow-listed fields, no text,
      no author; the transient candidate list on a health row holds only (url key, reason).
  [2] the bound: <= PER_IDENTITY_CAP rows per (product, version, build, method), oldest evicted
      first; rows older than WINDOW_DAYS before the newest run date evicted.
  [3] a re-run that refuses the same candidate updates its row, never duplicates it.
  [4] the runner, in WRITE mode, writes the ledger from the same health rows it upserts, and each
      health row's per-gate `rejection_reasons` equals that run's ledger counts for its identity;
      the persisted health row carries no candidate list.
  [5] a DRY run writes no ledger.
  [6] wiring: OBS GitHub and forum health rows each carry their OWN rejected candidates (offline,
      stubbed transport); every Windows / DaVinci / Acrobat health row built with
      `rejected_reports=len(X)` is wrapped as `attach_rejections(<row>, X)`.

Offline and deterministic: temp files only; the repository's data files are never written.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_rejection_ledger.py
"""
from __future__ import annotations

import ast
import contextlib
import io
import os
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402

from patch_collectors import base  # noqa: E402

try:
    from lib import rejection_ledger as L  # noqa: E402
except ImportError:  # old code: the module does not exist -> every dependent check FAILS (exit 1)
    L = None

CANDIDATES_KEY = "rejected_candidates"
ROW_FIELDS = ("product_id", "update_version", "target_build", "method_id", "source_type",
              "source_url", "reason", "run_id", "first_seen", "last_seen")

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


def _health(pid="obs-studio", version="32.1.2", method="github_issues", source_type="github_issue",
            build="", rejected_reports=0):
    return base.method_health_row(
        product_id=pid, update_version=version, target_build=build, method_id=method,
        source_type=source_type, status="no_results", candidates_found=rejected_reports,
        accepted_reports=0, rejected_reports=rejected_reports, blocked_reason="",
        last_run="2026-12-03T00:00:00Z", notes="")


def _rejected_evidence_row(url: str, reason: str) -> dict:
    # The shape Windows / DaVinci / Acrobat hand over: a full evidence row, text and all.
    return {"source_url": url, "exclusion_reason": reason, "counted": False,
            "report_title": "TITLE-SHOULD-NOT-PERSIST", "report_text_excerpt": "TEXT-SHOULD-NOT-PERSIST",
            "author": "someone_handle", "matched_context": "CONTEXT-SHOULD-NOT-PERSIST"}


def _ledger_row(url: str, last_seen: str, *, version="32.1.2", method="github_issues", run="r1") -> dict:
    return {"product_id": "obs-studio", "update_version": version, "target_build": "",
            "method_id": method, "source_type": "github_issue", "source_url": url,
            "reason": "generic_or_no_concrete_issue", "run_id": run,
            "first_seen": last_seen, "last_seen": last_seen}


def section_1_one_row_no_text() -> None:
    print("\n[1] one rejected candidate -> one text-free ledger row")
    if L is None:
        check("[1] lib.rejection_ledger exists", False, "module missing")
        return
    row = L.attach_rejections(_health(rejected_reports=1),
                              [_rejected_evidence_row("https://github.com/obsproject/obs-studio/issues/1/", "gate_a")])
    cands = row.get(CANDIDATES_KEY) or []
    check("[1] health row carries one candidate", len(cands) == 1, repr(cands))
    check("[1] the transient candidate holds only (source_url, reason)",
          all(set(c) == {"source_url", "reason"} for c in cands), repr(cands))
    check("[1] health row per-gate count set", row.get("rejection_reasons") == {"gate_a": 1}, repr(row.get("rejection_reasons")))
    rows = L.rows_from_health([row], run_id="run-1", run_date="2026-12-03")
    check("[1] exactly one ledger row", len(rows) == 1, repr(rows))
    check("[1] exactly the allow-listed fields", bool(rows) and tuple(rows[0]) == ROW_FIELDS, repr(rows[:1]))
    check("[1] URL stored as its canonical key (lowercase, no trailing slash)",
          bool(rows) and rows[0]["source_url"] == "https://github.com/obsproject/obs-studio/issues/1", repr(rows[:1]))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rejection_ledger.yml"
        L.record_run([row], path=path, run_id="run-1", run_date="2026-12-03")
        text = path.read_text(encoding="utf-8")
        check("[1] persisted file holds one row", len(L.load(path)) == 1, text[:300])
        check("[1] no title / text / context / author reaches the file",
              not any(s in text for s in ("SHOULD-NOT-PERSIST", "someone_handle")), text[:300])
    polluted = dict(_ledger_row("https://x/1", "2026-12-03"), report_text="LEAK", author="LEAK")
    merged = L.merge([polluted], [])
    check("[1] a polluted stored row is reduced to the allow-list on merge",
          bool(merged) and tuple(merged[0]) == ROW_FIELDS and "LEAK" not in repr(merged), repr(merged))


def section_2_bound() -> None:
    print("\n[2] the bound: per-identity cap (oldest first) and the age window")
    if L is None:
        check("[2] lib.rejection_ledger exists", False, "module missing")
        return
    cap = L.PER_IDENTITY_CAP
    # cap + 5 rows for ONE identity, one per day, all inside the window.
    rows = [_ledger_row(f"https://x/{i:03d}", (f"2026-11-{1 + i:02d}" if i < 28 else f"2026-12-{i - 27:02d}"))
            for i in range(cap + 5)]
    kept = L.merge([], rows, window_days=365)
    check(f"[2] at most {cap} rows per identity", len(kept) == cap, str(len(kept)))
    kept_urls = {r["source_url"] for r in kept}
    oldest = {f"https://x/{i:03d}" for i in range(5)}
    check("[2] the evicted rows are the 5 OLDEST", not (kept_urls & oldest) and len(kept_urls) == cap,
          repr(sorted(kept_urls & oldest)))
    other = [_ledger_row("https://y/1", "2026-12-03", method="obs_forum")]
    kept2 = L.merge([], rows + other, window_days=365)
    check("[2] the cap is per identity (another method keeps its row)",
          any(r["method_id"] == "obs_forum" for r in kept2), str(len(kept2)))
    window = L.WINDOW_DAYS
    aged = [_ledger_row("https://z/new", "2026-12-03"),
            _ledger_row("https://z/edge", "2026-11-03", version="32.1.1"),   # exactly 30 days
            _ledger_row("https://z/old", "2026-11-02", version="32.1.0")]    # 31 days
    kept3 = {r["source_url"] for r in L.merge([], aged)}
    check(f"[2] window is {window} days", window == 30, str(window))
    check("[2] a row 31 days before the newest run is evicted", "https://z/old" not in kept3, repr(kept3))
    check("[2] a row exactly 30 days old is kept", "https://z/edge" in kept3, repr(kept3))


def section_3_rerun_no_duplicate() -> None:
    print("\n[3] a re-run updates, never duplicates")
    if L is None:
        check("[3] lib.rejection_ledger exists", False, "module missing")
        return
    row = L.attach_rejections(_health(rejected_reports=2), [
        _rejected_evidence_row("https://github.com/o/r/issues/1", "gate_a"),
        _rejected_evidence_row("https://github.com/o/r/issues/2", "gate_b")])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rejection_ledger.yml"
        L.record_run([row], path=path, run_id="run-A", run_date="2026-12-01")
        first = L.load(path)
        L.record_run([row], path=path, run_id="run-B", run_date="2026-12-02")
        second = L.load(path)
        check("[3] same candidates twice -> same row count", len(first) == len(second) == 2,
              f"{len(first)} -> {len(second)}")
        by_url = {r["source_url"]: r for r in second}
        r1 = by_url.get("https://github.com/o/r/issues/1", {})
        check("[3] first_seen kept from the first run", r1.get("first_seen") == "2026-12-01", repr(r1))
        check("[3] last_seen and run_id advance to the re-run", r1.get("last_seen") == "2026-12-02"
              and r1.get("run_id") == "run-B", repr(r1))


class _FakeTxn:
    def __init__(self, *a, **k):
        pass

    def begin(self):
        pass

    def undeclared_mutations(self):
        return []

    def declared_mutations(self):
        return set()

    def commit(self):
        pass

    def rollback(self):
        pass


def _runner_collector(attach):
    class _Collector:
        def collect(self, ctx):
            shared = "https://github.com/obsproject/obs-studio/issues/77"
            gh = attach(_health(method="github_issues", rejected_reports=3), [
                {"source_url": shared, "reason": "generic_or_no_concrete_issue"},
                {"source_url": "https://github.com/obsproject/obs-studio/issues/78", "reason": "generic_or_no_concrete_issue"},
                {"source_url": "https://github.com/obsproject/obs-studio/issues/79", "reason": "missing_exact_version"}])
            # The SAME URL refused by a second method is a second row: identity includes the method.
            fo = attach(_health(method="obs_forum", source_type="obs_forum_thread", rejected_reports=1), [
                {"source_url": shared, "reason": "developer_or_build_only"}])
            return [{"product_id": "obs-studio", "accepted_count": 0, "rejected_count": 4,
                     "method_health": [gh, fo]}]
    return _Collector


def _run_runner(write: bool, tmp: Path):
    import run_patch_evidence_collection as R
    saved = (R.build_collectors, R.CollectorTransaction, R._validate_ownership, R.upsert_method_health,
             L.LEDGER_PATH if L else None)
    emh = tmp / "evidence_method_health.yml"
    ledger = tmp / "rejection_ledger.yml"
    R.build_collectors = lambda env=None: {"obs-studio": _runner_collector(L.attach_rejections)}
    R.CollectorTransaction = _FakeTxn
    R._validate_ownership = lambda *a, **k: None
    R.upsert_method_health = lambda rows: base.upsert_method_health(rows, emh)
    L.LEDGER_PATH = ledger
    os.environ["GITHUB_RUN_ID"] = "4242"
    os.environ["GITHUB_RUN_ATTEMPT"] = "1"
    for k in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"):
        os.environ.pop(k, None)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = R.main(["--product-id", "obs-studio", "--write" if write else "--dry-run"])
    finally:
        (R.build_collectors, R.CollectorTransaction, R._validate_ownership, R.upsert_method_health,
         L.LEDGER_PATH) = saved
        os.environ.pop("GITHUB_RUN_ID", None)
        os.environ.pop("GITHUB_RUN_ATTEMPT", None)
    return rc, emh, ledger


def section_4_5_runner() -> None:
    print("\n[4] write mode: ledger from the same health rows; per-gate counts match")
    print("[5] dry run: no ledger")
    if L is None:
        check("[4] lib.rejection_ledger exists", False, "module missing")
        check("[5] lib.rejection_ledger exists", False, "module missing")
        return
    with tempfile.TemporaryDirectory() as tmp:
        rc, emh, ledger = _run_runner(True, Path(tmp))
        check("[4] runner exit 0", rc == 0, str(rc))
        check("[4] write mode wrote the ledger", ledger.exists())
        rows = L.load(ledger) if ledger.exists() else []
        check("[4] one row per rejected candidate per method (4)", len(rows) == 4, repr(rows))
        health = [r for r in base.load_method_health(emh)] if emh.exists() else []
        counts = L.gate_counts(rows, run_id="4242-1")
        want = {L.identity(h): h.get("rejection_reasons") for h in health}
        check("[4] health rejection_reasons == ledger per-gate counts, per identity",
              bool(want) and counts == want, f"ledger={counts} health={want}")
        raw = emh.read_text(encoding="utf-8") if emh.exists() else ""
        check("[4] the health file carries no candidate list", bool(raw) and CANDIDATES_KEY not in raw, raw[:200])
    with tempfile.TemporaryDirectory() as tmp:
        rc, emh, ledger = _run_runner(False, Path(tmp))
        check("[5] dry run exit 0", rc == 0, str(rc))
        check("[5] dry run wrote no ledger", not ledger.exists())


def section_6_obs_wiring() -> None:
    print("\n[6a] OBS: each family's health row carries its OWN rejections (stubbed transport)")
    import collect_obs_reports as legacy
    from patch_collectors import obs
    from patch_collectors import obs_forum_source as forum
    gh_url = "https://github.com/obsproject/obs-studio/issues/13675"
    fo_url = "https://obsproject.com/forum/threads/example.1/"
    saved = (legacy.collect, legacy.active_obs_records, forum.get_pool, forum.reset_pool,
             obs.evaluate_forum_candidates, obs.forum_candidates)
    legacy.collect = lambda version, since, max_pages, release_date=None: (
        [], [{"source_url": gh_url, "reason": "generic_or_no_concrete_issue"}])
    legacy.active_obs_records = lambda: [("32.1.2", None)]
    forum.get_pool = lambda *a, **k: ([], {"threads_requested": 0, "threads_in_pool": 0}, None)
    forum.reset_pool = lambda: None
    obs.forum_candidates = lambda version, pool: [{"source_url": fo_url}]
    obs.evaluate_forum_candidates = lambda version, rd, cands, at: (
        [], [{"source_url": fo_url, "reason": "developer_or_build_only"}])
    try:
        ctx = base.CollectorContext(write=False, since=None, max_pages=1, target_versions={"32.1.2"})
        with contextlib.redirect_stdout(io.StringIO()):
            results = obs.ObsCollector().collect(ctx)
    finally:
        (legacy.collect, legacy.active_obs_records, forum.get_pool, forum.reset_pool,
         obs.evaluate_forum_candidates, obs.forum_candidates) = saved
    rows = {r["method_id"]: r for res in results for r in res.get("method_health") or []}
    gh, fo = rows.get("github_issues", {}), rows.get("obs_forum", {})
    check("[6a] GitHub row per-gate counts", gh.get("rejection_reasons") == {"generic_or_no_concrete_issue": 1},
          repr(gh.get("rejection_reasons")))
    check("[6a] GitHub row carries the GitHub candidate only",
          [c.get("source_url") for c in gh.get(CANDIDATES_KEY) or []] == [gh_url], repr(gh.get(CANDIDATES_KEY)))
    check("[6a] forum row per-gate counts", fo.get("rejection_reasons") == {"developer_or_build_only": 1},
          repr(fo.get("rejection_reasons")))
    check("[6a] forum row carries the forum candidate only (canonical key)",
          [c.get("source_url") for c in fo.get(CANDIDATES_KEY) or []] == [fo_url.rstrip("/").lower()],
          repr(fo.get(CANDIDATES_KEY)))

    print("\n[6b] Windows / DaVinci / Acrobat / OBS forum: every len(X) health row is attach_rejections(row, X)")
    expected = {"patch_collectors/microsoft_windows.py": 3, "patch_collectors/davinci.py": 1,
                "patch_collectors/adobe_acrobat_community.py": 1, "patch_collectors/obs.py": 1}
    for rel, want in expected.items():
        tree = ast.parse((_SCRIPTS / rel).read_text(encoding="utf-8"))
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        sites = wrapped = 0
        bad = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "method_health_row"):
                continue
            kw = {k.arg: k.value for k in node.keywords}
            rr = kw.get("rejected_reports")
            if not (isinstance(rr, ast.Call) and getattr(rr.func, "id", "") == "len" and rr.args
                    and isinstance(rr.args[0], ast.Name)):
                continue
            sites += 1
            listed = rr.args[0].id
            parent = parents.get(node)
            ok = (isinstance(parent, ast.Call) and getattr(parent.func, "id", "") == "attach_rejections"
                  and len(parent.args) == 2 and parent.args[0] is node
                  and isinstance(parent.args[1], ast.Name) and parent.args[1].id == listed)
            wrapped += ok
            if not ok:
                bad.append(node.lineno)
        check(f"[6b] {rel}: {want} counted health-row site(s), all wrapped with their own list",
              sites == want and wrapped == want, f"sites={sites} wrapped={wrapped} unwrapped lines={bad}")


def run() -> int:
    print("=" * 78)
    print("K1 rejection ledger")
    print("=" * 78)
    section_1_one_row_no_text()
    section_2_bound()
    section_3_rerun_no_duplicate()
    section_4_5_runner()
    section_6_obs_wiring()
    print()
    print("=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    for e in _ERRORS:
        print(f"  - {e}")
    print("=" * 78)
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise SystemExit(2) from None
