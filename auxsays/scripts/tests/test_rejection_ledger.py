#!/usr/bin/env python3
"""Rejection ledger: every rejected candidate leaves ONE bounded, text-free row with its gate.

THE DEFECT. Collector rejections were aggregate counters only, and OBS and Windows method-health rows
did not even carry them per gate. A production benchmark found valid OBS reports lost as silent
`generic_or_no_concrete_issue` rejections with no trace beyond a run-log number.

THE CONTRACT THIS PINS:
  [1] one rejected candidate -> exactly one ledger row, exactly the allow-listed fields, no text,
      no author; the transient candidate list on a health row holds only (url key, reason).
  [2] the bound: <= PER_IDENTITY_CAP rows per (product, version, build, method); candidates of this
      run first, then older rows newest first (oldest evicted); rows older than WINDOW_DAYS before
      the RUN date evicted.
  [3] a re-run that refuses the same candidate never duplicates it, and a re-run with the same
      rejections leaves the file byte-identical (run_id kept, last_seen refreshed only every
      REFRESH_DAYS); a changed reason rewrites reason, run_id and last_seen.
  [4] the runner, in WRITE mode, writes the ledger from the same health rows it upserts, and each
      health row's per-gate `rejection_reasons` equals that run's ledger counts for its identity;
      the persisted health row carries no candidate list.
  [5] a DRY run writes no ledger.
  [6] wiring: OBS GitHub and forum health rows each carry their OWN rejected candidates (offline,
      stubbed transport); every Windows / DaVinci / Acrobat health row built with
      `rejected_reports=len(X)` is wrapped as `attach_rejections(<row>, X)`.
  [7] fail-soft: an unparseable ledger never fails the lane -- runner exit 0, health written,
      writeback still eligible, a warning in the run log and a note in the payload.
  [8] the clock is the run date: a future-dated stored row is clamped and cannot evict this run's rows.
  [9] count-only sources: a rejected Microsoft Learn Q&A question is counted per gate on the health
      row and leaves no ledger row and no URL (an open storage decision).
  [10] every workflow step that runs the collection runner with --write is followed, in the same
      job, by an automation_writeback.py command that allows auxsays/_data/rejection_ledger.yml
      (read from the parsed run: scalars, comments stripped quote-aware, not grepped).
  [11] the ledger is re-read and written only inside the write lock, and merged rows are ordered by
      identity then URL key.

Offline and deterministic: temp files only; the repository's data files are never written.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_rejection_ledger.py
"""
from __future__ import annotations

import ast
import contextlib
import io
import os
import re
import shlex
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


def _merge(existing, new, **kw):
    # An older merge() took no run_date (it read the clock from the file); calling it without one
    # lets that code FAIL the checks below instead of crashing the suite.
    try:
        return L.merge(existing, new, **kw)
    except TypeError:
        kw.pop("run_date", None)
        return L.merge(existing, new, **kw)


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
    merged = _merge([polluted], [], run_date="2026-12-03")
    check("[1] a polluted stored row is reduced to the allow-list on merge",
          bool(merged) and tuple(merged[0]) == ROW_FIELDS and "LEAK" not in repr(merged), repr(merged))


def section_2_bound() -> None:
    print("\n[2] the bound: per-identity cap (oldest first) and the age window")
    if L is None:
        check("[2] lib.rejection_ledger exists", False, "module missing")
        return
    cap = L.PER_IDENTITY_CAP
    # cap + 5 STORED rows for ONE identity, one per day, all inside the window; nothing re-seen.
    rows = [_ledger_row(f"https://x/{i:03d}", (f"2026-11-{1 + i:02d}" if i < 28 else f"2026-12-{i - 27:02d}"))
            for i in range(cap + 5)]
    kept = _merge(rows, [], run_date="2026-12-31", window_days=365)
    check(f"[2] at most {cap} rows per identity", len(kept) == cap, str(len(kept)))
    kept_urls = {r["source_url"] for r in kept}
    oldest = {f"https://x/{i:03d}" for i in range(5)}
    check("[2] the evicted rows are the 5 OLDEST", not (kept_urls & oldest) and len(kept_urls) == cap,
          repr(sorted(kept_urls & oldest)))
    fresh = [_ledger_row(f"https://w/{i}", "2026-12-31") for i in range(3)]
    kept_f = {r["source_url"] for r in _merge(rows, fresh, run_date="2026-12-31", window_days=365)}
    check("[2] this run's candidates are kept over older stored rows",
          all(r["source_url"] in kept_f for r in fresh) and len(kept_f) == cap, str(len(kept_f)))
    other = [_ledger_row("https://y/1", "2026-12-03", method="obs_forum")]
    kept2 = _merge(rows, other, run_date="2026-12-31", window_days=365)
    check("[2] the cap is per identity (another method keeps its row)",
          any(r["method_id"] == "obs_forum" for r in kept2), str(len(kept2)))
    window = L.WINDOW_DAYS
    aged = [_ledger_row("https://z/new", "2026-12-03"),
            _ledger_row("https://z/edge", "2026-11-03", version="32.1.1"),   # exactly 30 days
            _ledger_row("https://z/old", "2026-11-02", version="32.1.0")]    # 31 days
    kept3 = {r["source_url"] for r in _merge(aged, [], run_date="2026-12-03")}
    check(f"[2] window is {window} days", window == 30, str(window))
    check("[2] a row 31 days before the run date is evicted", "https://z/old" not in kept3, repr(kept3))
    check("[2] a row exactly 30 days old is kept", "https://z/edge" in kept3, repr(kept3))
    # The window is measured from the RUN date, never from the newest date in the file: a run on
    # 2026-12-31 evicts every row last seen before 2026-12-01, even when nothing newer is stored.
    stale = [_ledger_row("https://s/1", "2026-11-02"), _ledger_row("https://s/2", "2026-11-30", version="32.1.1")]
    kept4 = _merge(stale, [], run_date="2026-12-31")
    check("[2] the window runs from the run date, not from the newest stored date", kept4 == [], repr(kept4))


def section_3_rerun_no_duplicate() -> None:
    print("\n[3] a re-run never duplicates, and the same rejections leave the file byte-identical")
    if L is None:
        check("[3] lib.rejection_ledger exists", False, "module missing")
        return
    row = L.attach_rejections(_health(rejected_reports=2), [
        _rejected_evidence_row("https://github.com/o/r/issues/1", "gate_a"),
        _rejected_evidence_row("https://github.com/o/r/issues/2", "gate_b")])
    # A second identity refusing MORE than the cap: the kept set must not depend on run history.
    over = L.attach_rejections(_health(version="33.0.3", rejected_reports=L.PER_IDENTITY_CAP + 10), [
        _rejected_evidence_row(f"https://github.com/o/r/issues/{100 + i}", "gate_c")
        for i in range(L.PER_IDENTITY_CAP + 10)])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rejection_ledger.yml"
        L.record_run([row, over], path=path, run_id="run-A", run_date="2026-12-01")
        b_first = path.read_bytes()
        first = L.load(path)
        L.record_run([row, over], path=path, run_id="run-B", run_date="2026-12-01")
        b_same_day = path.read_bytes()
        L.record_run([row, over], path=path, run_id="run-C", run_date="2026-12-07")
        b_six_days = path.read_bytes()
        second = L.load(path)
        check("[3] same candidates again -> same row count", len(first) == len(second) == 2 + L.PER_IDENTITY_CAP,
              f"{len(first)} -> {len(second)}")
        check("[3] a same-day re-run leaves the file byte-identical", b_same_day == b_first)
        check("[3] a re-run 6 days later leaves the file byte-identical", b_six_days == b_first)
        by_url = {r["source_url"]: r for r in second}
        r1 = by_url.get("https://github.com/o/r/issues/1", {})
        check("[3] run_id and dates kept from the first run", r1.get("run_id") == "run-A"
              and r1.get("first_seen") == "2026-12-01" and r1.get("last_seen") == "2026-12-01", repr(r1))
        L.record_run([row, over], path=path, run_id="run-D", run_date="2026-12-08")
        third = L.load(path)
        changed = sum(1 for a, b in zip(first, third) if a != b)
        only_seen = all({k for k in a if a[k] != b[k]} <= {"last_seen"} for a, b in zip(first, third))
        check(f"[3] {getattr(L, 'REFRESH_DAYS', 7)} days later only last_seen moves, on every row",
              len(third) == len(first) and changed == len(first) and only_seen
              and all(r["last_seen"] == "2026-12-08" and r["run_id"] == "run-A" for r in third),
              f"changed={changed} only_last_seen={only_seen}")
        moved = L.attach_rejections(_health(rejected_reports=2), [
            _rejected_evidence_row("https://github.com/o/r/issues/1", "gate_z"),
            _rejected_evidence_row("https://github.com/o/r/issues/2", "gate_b")])
        L.record_run([moved, over], path=path, run_id="run-E", run_date="2026-12-09")
        by_url = {r["source_url"]: r for r in L.load(path)}
        r1, r2 = by_url.get("https://github.com/o/r/issues/1", {}), by_url.get("https://github.com/o/r/issues/2", {})
        check("[3] a changed reason rewrites reason, run_id and last_seen (first_seen kept)",
              r1.get("reason") == "gate_z" and r1.get("run_id") == "run-E" and r1.get("last_seen") == "2026-12-09"
              and r1.get("first_seen") == "2026-12-01", repr(r1))
        check("[3] an unchanged neighbour is left as it was",
              r2.get("run_id") == "run-A" and r2.get("last_seen") == "2026-12-08", repr(r2))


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


def _run_runner(write: bool, tmp: Path, *, ledger_text: str | None = None, output: Path | None = None,
                capture: list | None = None):
    import run_patch_evidence_collection as R
    saved = (R.build_collectors, R.CollectorTransaction, R._validate_ownership, R.upsert_method_health,
             L.LEDGER_PATH if L else None)
    emh = tmp / "evidence_method_health.yml"
    ledger = tmp / "rejection_ledger.yml"
    if ledger_text is not None:
        ledger.write_text(ledger_text, encoding="utf-8")
    R.build_collectors = lambda env=None: {"obs-studio": _runner_collector(L.attach_rejections)}
    R.CollectorTransaction = _FakeTxn
    R._validate_ownership = lambda *a, **k: None
    R.upsert_method_health = lambda rows: base.upsert_method_health(rows, emh)
    L.LEDGER_PATH = ledger
    os.environ["GITHUB_RUN_ID"] = "4242"
    os.environ["GITHUB_RUN_ATTEMPT"] = "1"
    for k in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"):
        os.environ.pop(k, None)
    if output is not None:
        os.environ["GITHUB_OUTPUT"] = str(output)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            rc = R.main(["--product-id", "obs-studio", "--write" if write else "--dry-run"])
    except Exception as exc:  # noqa: BLE001 - a raising runner is a result the checks report
        rc = f"raised {type(exc).__name__}"
    finally:
        (R.build_collectors, R.CollectorTransaction, R._validate_ownership, R.upsert_method_health,
         L.LEDGER_PATH) = saved
        for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_OUTPUT"):
            os.environ.pop(k, None)
    if capture is not None:
        capture.append(out.getvalue())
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


def section_7_fail_soft() -> None:
    print("\n[7] an unreadable ledger never fails the lane")
    if L is None:
        check("[7] lib.rejection_ledger exists", False, "module missing")
        return
    corrupt = "schema_version: 1\nrejections: [ {product_id: obs-studio\n  : : :\n"
    with tempfile.TemporaryDirectory() as tmp:
        out_file = Path(tmp) / "github_output.txt"
        logs: list[str] = []
        rc, emh, ledger = _run_runner(True, Path(tmp), ledger_text=corrupt, output=out_file, capture=logs)
        log = logs[0] if logs else ""
        check("[7] runner exit 0 with a corrupt ledger", rc == 0, str(rc))
        health = base.load_method_health(emh) if emh.exists() else []
        check("[7] method health (the run's evidence) still written", len(health) == 2, str(len(health)))
        outputs = out_file.read_text(encoding="utf-8") if out_file.exists() else ""
        check("[7] writeback still eligible", "writeback_eligible=true" in outputs, outputs)
        check("[7] a warning annotation in the run log",
              "::warning title=Rejection ledger not written" in log, log[:300])
        check("[7] the payload notes the ledger error",
              re.search(r'"rejection_ledger_error": "[A-Za-z]+Error', log) is not None, log[-400:])
        check("[7] the unreadable file is left as it was", ledger.read_text(encoding="utf-8") == corrupt)


def section_8_future_row() -> None:
    print("\n[8] the clock is the run date: a future-dated row is clamped, never the horizon")
    if L is None:
        check("[8] lib.rejection_ledger exists", False, "module missing")
        return
    future = dict(_ledger_row("https://f/poison", "2099-01-01"), first_seen="2099-01-01")
    fresh = [_ledger_row(f"https://f/{i}", "2026-12-03", version="33.0.3") for i in range(3)]
    kept = _merge([future], fresh, run_date="2026-12-03")
    urls = {r["source_url"] for r in kept}
    check("[8] this run's rows survive a future-dated stored row",
          all(r["source_url"] in urls for r in fresh), repr(sorted(urls)))
    poisoned = [r for r in kept if r["source_url"] == "https://f/poison"]
    check("[8] the future-dated row is clamped to the run date (no date after the run is kept)",
          bool(poisoned) and poisoned[0]["last_seen"] == poisoned[0]["first_seen"] == "2026-12-03",
          repr(poisoned))
    later = _merge(kept, [], run_date="2027-02-01")
    check("[8] the clamped row ages out like any other", later == [], repr(later))


def section_9_learn_count_only() -> None:
    print("\n[9] Microsoft Learn Q&A: per-gate counts only, no URL stored")
    if L is None:
        check("[9] lib.rejection_ledger exists", False, "module missing")
        return
    learn_urls = ["https://learn.microsoft.com/en-us/answers/questions/5550001/after-update-x",
                  "https://learn.microsoft.com/en-us/answers/questions/5550002/after-update-y"]
    row = L.attach_rejections(
        _health(pid="microsoft-windows-11", version="25H2", build="26200.7462", method="learn_qna_search_rss",
                source_type="microsoft_learn_qna", rejected_reports=2),
        [_rejected_evidence_row(learn_urls[0], "no_exact_windows_identity"),
         _rejected_evidence_row(learn_urls[1], "generic_support_request")])
    check("[9] Learn rejections are counted per gate",
          row.get("rejection_reasons") == {"generic_support_request": 1, "no_exact_windows_identity": 1},
          repr(row.get("rejection_reasons")))
    check("[9] no Learn candidate on the health row (none reaches the run log)",
          row.get(CANDIDATES_KEY) == [], repr(row.get(CANDIDATES_KEY)))
    tc = L.attach_rejections(
        _health(pid="microsoft-windows-11", version="25H2", build="26200.7462", method="techcommunity_search",
                source_type="microsoft_techcommunity", rejected_reports=2),
        [_rejected_evidence_row("https://techcommunity.microsoft.com/t5/x/y/m-p/1", "gate_a"),
         _rejected_evidence_row(learn_urls[0], "gate_a")])
    check("[9] another source keeps its candidates, but a Learn URL under it is still not carried",
          [c["source_url"] for c in tc.get(CANDIDATES_KEY) or []] == ["https://techcommunity.microsoft.com/t5/x/y/m-p/1"]
          and tc.get("rejection_reasons") == {"gate_a": 2}, repr(tc.get(CANDIDATES_KEY)))
    leaked = dict(row, **{CANDIDATES_KEY: [{"source_url": "learn:5550001:question:5550001", "reason": "g"}]})
    check("[9] a Learn candidate that reaches rows_from_health is not turned into a row",
          L.rows_from_health([leaked], run_id="r", run_date="2026-12-03") == [])
    stored = dict(_ledger_row("learn:5550001:question:5550001", "2026-12-03"), source_type="microsoft_learn_qna")
    check("[9] a stored Learn row is dropped on merge", _merge([stored], [], run_date="2026-12-03") == [])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rejection_ledger.yml"
        L.record_run([row], path=path, run_id="r", run_date="2026-12-03")
        check("[9] a Learn-only run writes no ledger file", not path.exists())


def _shell_commands(script: str) -> list[list[str]]:
    """Commands of a `run:` scalar as token lists: line continuations joined, comments stripped
    QUOTE-AWARE by shlex (a `#` inside quotes is text), `;`/`&&`/`||` split."""
    joined = re.sub(r"\\\r?\n", " ", script)
    commands: list[list[str]] = []
    for line in joined.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        lexer.commenters = "#"
        try:
            tokens = list(lexer)
        except ValueError:
            tokens = [line]  # unbalanced quoting on one line: keep it whole (matches nothing below)
        current: list[str] = []
        for tok in tokens:
            if tok and set(tok) <= set(";&|"):
                if current:
                    commands.append(current)
                current = []
            else:
                current.append(tok)
        if current:
            commands.append(current)
    return commands


def section_10_workflow_allow() -> None:
    print("\n[10] every --write collection step is followed by a writeback that allows the ledger")
    ledger_path = "auxsays/_data/rejection_ledger.yml"
    runner_steps: list[str] = []
    missing: list[str] = []
    for wf in sorted((_REPO / ".github" / "workflows").glob("*.yml")):
        doc = yaml.safe_load(wf.read_text(encoding="utf-8")) or {}
        for job_id, job in (doc.get("jobs") or {}).items():
            steps = (job or {}).get("steps") or []
            for i, step in enumerate(steps):
                cmds = _shell_commands(str((step or {}).get("run") or ""))
                tokens = [t for c in cmds for t in c]
                runs_runner = any(t.endswith("run_patch_evidence_collection.py") for t in tokens)
                writes = any(re.fullmatch(r"(?:args\+=\()?--write\)?", t) for t in tokens)
                if not (runs_runner and writes):
                    continue
                where = f"{wf.name}:{job_id}:{step.get('name') or i}"
                runner_steps.append(where)
                allowed = False
                for later in steps[i + 1:]:
                    for cmd in _shell_commands(str((later or {}).get("run") or "")):
                        if not any(t.endswith("automation_writeback.py") for t in cmd):
                            continue
                        pairs = list(zip(cmd, cmd[1:]))
                        if ("--allow", ledger_path) in pairs:
                            allowed = True
                if not allowed:
                    missing.append(where)
    names = {w.split(":")[0] for w in runner_steps}
    check("[10] both writing lanes found (obs-evidence-collection, davinci-updates)",
          {"obs-evidence-collection.yml", "davinci-updates.yml"} <= names, repr(runner_steps))
    check("[10] each is followed in its job by a writeback with --allow " + ledger_path,
          bool(runner_steps) and not missing, f"missing in {missing}")
    sample = "python a/automation_writeback.py \\\n  --allow 'x.yml' \\\n  # --allow y.yml\n  --allow \"z#.yml\"\n"
    cmds = _shell_commands(sample)
    check("[10] the parser strips comments quote-aware and joins continuations",
          cmds and cmds[0] == ["python", "a/automation_writeback.py", "--allow", "x.yml"] and
          ["--allow", "z#.yml"] in cmds, repr(cmds))


def section_11_lock_and_order() -> None:
    print("\n[11] read-merge-write happens inside the write lock; the file order is canonical")
    if L is None:
        check("[11] lib.rejection_ledger exists", False, "module missing")
        return
    state = {"inside": False}
    seen: list[tuple[str, bool]] = []
    real = (L.write_lock, L.load, L.atomic_replace)

    @contextlib.contextmanager
    def spy_lock(path, *a, **k):
        with real[0](path, *a, **k):
            state["inside"] = True
            try:
                yield
            finally:
                state["inside"] = False

    def spy_load(*a, **k):
        seen.append(("load", state["inside"]))
        return real[1](*a, **k)

    def spy_replace(*a, **k):
        seen.append(("write", state["inside"]))
        return real[2](*a, **k)

    row = L.attach_rejections(_health(rejected_reports=1), [_rejected_evidence_row("https://github.com/o/r/issues/5", "gate_a")])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rejection_ledger.yml"
        L.write_lock, L.load, L.atomic_replace = spy_lock, spy_load, spy_replace
        try:
            L.record_run([row], path=path, run_id="r", run_date="2026-12-03")
        finally:
            L.write_lock, L.load, L.atomic_replace = real
    check("[11] the ledger is re-read and written only while the write lock is held",
          ("load", True) in seen and ("write", True) in seen and ("write", False) not in seen
          and ("load", False) not in seen, repr(seen))
    # Stored rows (older) and this run's rows interleave by URL; the result must still be
    # ordered by identity then URL key, whatever tier a row was kept from.
    older = [_ledger_row("https://o/a", "2026-11-20"), _ledger_row("https://o/c", "2026-11-25")]
    fresh = [_ledger_row("https://o/b", "2026-12-03"), _ledger_row("https://o/d", "2026-12-03"),
             _ledger_row("https://o/e", "2026-12-03", version="32.1.1")]
    kept = _merge(older, fresh, run_date="2026-12-03")
    order = [(L.identity(r), r["source_url"]) for r in kept]
    check("[11] merged rows are ordered by identity, then URL key (deterministic file order)",
          len(kept) == 5 and order == sorted(order), repr(order))


def run() -> int:
    print("=" * 78)
    print("Rejection ledger")
    print("=" * 78)
    section_1_one_row_no_text()
    section_2_bound()
    section_3_rerun_no_duplicate()
    section_4_5_runner()
    section_6_obs_wiring()
    section_7_fail_soft()
    section_8_future_row()
    section_9_learn_count_only()
    section_10_workflow_allow()
    section_11_lock_and_order()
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
