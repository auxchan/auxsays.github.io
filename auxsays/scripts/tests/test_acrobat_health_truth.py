#!/usr/bin/env python3
"""K4: Acrobat collection health that tells the truth.

Offline: synthetic vendor HTML shaped like the Acrobat release-notes index and a release detail page,
a stubbed transport that counts (and refuses) every request, and temporary state. Nothing is fetched.

  R  stuck rows: a primary search row `broken`/`blocked` for more than 7 days is retried by the normal
     rotation, inside the SAME per-run cap (the walk is still every record once, so Adobe Community
     requests per run and per day cannot rise), using at most half of the fill
  P  the release-notes parser: a dated placeholder build ("26.002.2xxxx Planned update, Oct 06, 2026") is
     resolved from that release's own detail page or REFUSED with a reason -- never dropped; the follow
     is off by default, bounded per run, stays inside the release-notes folder and is read once
  H  a check that did not cover its source is not healthy: a listed-but-refused release or a failed
     primary makes the source `partial` in the persisted bucket, in a dry run's health row and on the
     public snapshot
  M  (review MUST-1 + GPT 2026-12-03) only a refusal NEWER than the newest release produced changes the
     STATUS; an older one (25.001.20xx) leaves the public labels -- product, coverage, Adobe company --
     exactly as a clean check, and stays visible in the bucket note, the dry-run row, the run log and the
     snapshot's diagnostic text
  S  (review SHOULD-1..4 + NITs) a failed detail request backs off and the walk moves on; a no-build page
     is re-read after its interval; the follow refuses off-host redirects; the reviewer's surviving
     mutants X5 X9 X10 X14 X16 X19 are pinned; a sibling's build or a two-link row is refused, not skipped

Run with: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_health_truth.py
"""
from __future__ import annotations

import argparse
import copy
import random
import shutil
import sys
import tempfile
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from adapters import adobe_acrobat as aa  # noqa: E402
from lib import acrobat_rotation as rot  # noqa: E402
from lib import ingest_health as ih  # noqa: E402
from lib import state as st  # noqa: E402
from patch_collectors.base import PatchRecord  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
P = "adobe-acrobat-pro"
R = "adobe-acrobat-reader"
NOW = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
INDEX = "https://www.adobe.com/devnet-docs/acrobatetk/tools/ReleaseNotesDC/index.html"
FOLDER = INDEX.rsplit("/", 1)[0] + "/"


def check(label: str, fn) -> None:
    """`fn` is a zero-argument callable returning a bool. An exception is a FAIL, not a crash, so the
    suite reports how many guarantees the code under test does not provide (old code: exit 1)."""
    global _PASS, _FAIL
    try:
        ok, detail = bool(fn()), ""
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    if ok:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}  {detail}")


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def rec(pid: str, version: str, published: str) -> PatchRecord:
    return PatchRecord(pid, version, Path(f"{published[:10]}-{pid}-{version}.md"), published, "current", pid)


def hrow(pid: str, version: str, last_run: str, status: str = "no_results",
         method: str = rot.PRIMARY_METHOD) -> dict:
    return {"product_id": pid, "update_version": version, "target_build": "", "method_id": method,
            "status": status, "last_run": last_run}


def corpus(pid: str = P, n: int = 30) -> list[PatchRecord]:
    return [rec(pid, f"25.001.{20000 + i}", iso(datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=9 * i)))
            for i in range(n)]


# --- R. stuck rows are retried, inside the same cap ------------------------------------------------
def part_r() -> None:
    print("\n-- R. a failure older than 7 days is retried by the normal schedule --")
    recs = corpus()
    old_ok = iso(NOW - timedelta(days=60))
    stale_fail = iso(NOW - timedelta(days=35))
    fresh_fail = iso(NOW - timedelta(days=2))
    # 20 healthy records checked 60 days ago (oldest), 6 stale failures, 4 fresh failures.
    rows = [hrow(P, r.update_version, old_ok) for r in recs[:20]]
    rows += [hrow(P, r.update_version, stale_fail, "broken") for r in recs[20:24]]
    rows += [hrow(P, r.update_version, iso(NOW - timedelta(days=40)), "blocked") for r in recs[24:26]]
    rows += [hrow(P, r.update_version, fresh_fail, "broken") for r in recs[26:30]]
    stale = {r.update_version for r in recs[20:26]}

    def due():
        return {k[1] for k in rot.retry_due(P, rows, NOW)}
    check("R1 retry-due = newest primary row broken/blocked and older than 7 days (6 of 30)",
          lambda: due() == stale)
    later = rows + [hrow(P, recs[20].update_version, iso(NOW - timedelta(days=1)), "success")]
    check("R2 a later success clears it; another method's broken row never makes a record due",
          lambda: recs[20].update_version not in {k[1] for k in rot.retry_due(P, later, NOW)}
          and not rot.retry_due(P, [hrow(P, recs[0].update_version, stale_fail, "broken", "reddit_search")], NOW))
    order = lambda: rot.rotation_order(recs, rows, NOW, cap=10)  # noqa: E731
    # The recent window holds recs[26:30] (newest); recent picks take 2, then the retries, then the fill.
    check("R3 at cap 10 the 4 retry slots follow the 2 recent picks, oldest failure first (blocked 40 d, then broken 35 d)",
          lambda: {r.update_version for r in order()[2:4]} == {recs[24].update_version, recs[25].update_version}
          and {r.update_version for r in order()[4:6]} <= {r.update_version for r in recs[20:24]})
    check("R4 the fill keeps the other half of the run: positions 6-9 are the least-recently-checked healthy records",
          lambda: {r.update_version for r in order()[6:10]} <= {r.update_version for r in recs[:20]})

    def permutation_everywhere():
        rnd = random.Random(4)
        for _ in range(200):
            rs = corpus(n=rnd.randint(1, 40))
            rw = [hrow(P, r.update_version, iso(NOW - timedelta(days=rnd.randint(0, 90))),
                       rnd.choice(["broken", "blocked", "success", "no_results", "partial"]))
                  for r in rs if rnd.random() < 0.9]
            for cap in (None, 1, 2, 3, 5, 10):
                o = rot.rotation_order(rs, rw, NOW, cap=cap)
                if len(o) != len(rs) or {id(x) for x in o} != {id(x) for x in rs}:
                    return False
        return True
    check("R5 BUDGET: the order is every record exactly once for 1200 random stores x caps, so a run still stops "
          "at the unchanged cap (10/edition, 5 requests/record: <= 10 x 5 x 2 x 4 = 400 Adobe Community requests/day)",
          permutation_everywhere)
    check("R6 BUDGET: retry slots are carved out of the cap and never exceed half of what the recent picks leave",
          lambda: all(rot.retry_slots_for(c, rot.recent_slots_for(c)) <= (c - rot.recent_slots_for(c)) // 2
                      for c in range(1, 11))
          and rot.max_records_per_run({}) == 10 and rot.MAX_REQUESTS_PER_RECORD == 5)

    def no_hot_loop():
        # A production-sized corpus (200), 6 stale failures that fail AGAIN on every attempt. They are
        # retried in the first run, stamped, and come back no sooner than 7 days (14 runs at 12 h).
        big = corpus(n=200)
        failing = {r.update_version for r in big[:6]}
        rw = [hrow(P, r.update_version, iso(NOW - timedelta(days=30)),
                   "broken" if r.update_version in failing else "no_results") for r in big]
        visits = {r.update_version: [] for r in big}
        for i in range(40):  # 20 days at 12 h
            now = NOW + timedelta(hours=12 * i)
            for r in rot.rotation_order(big, rw, now, cap=10)[:10]:
                visits[r.update_version].append(i)
                status = "broken" if r.update_version in failing else "no_results"
                rw.append(hrow(P, r.update_version, iso(now - timedelta(minutes=1)), status))
        gaps = [b - a for v in failing for a, b in zip(visits[v], visits[v][1:])]
        return all(visits[v] and visits[v][0] <= 1 for v in failing) and gaps and min(gaps) >= 14
    check("R7 a retried record that fails again waits 7 days before its next retry (no hot loop against a "
          "refusing source)", no_hot_loop)

    def real_store():
        from patch_collectors import base
        stored = base.load_method_health(base.METHOD_HEALTH_PATH)
        records = base.generated_records(P)
        stuck = {k for k in rot.retry_due(P, stored, NOW)}
        if not stuck:
            return True  # the live store has healed; the synthetic checks above still pin the rule
        first = rot.rotation_order(records, stored, NOW, cap=10)[:10]
        return sum(1 for r in first if rot._key(r) in stuck) == min(4, len(stuck))
    check("R8 the REAL stored rows: the next scheduled Pro run attempts 4 of the records stuck broken since 2026-10-28",
          real_store)


# --- P. the parser: placeholder rows are resolved or refused, never dropped ---------------------------
def index_html(rows: list[str]) -> str:
    return ("<html><body><h1>Acrobat Enterprise Release Notes</h1><h2>Continuous Track</h2><ul>"
            + "".join(rows) + "</ul><h2>System requirement changes</h2><table>"
            "<tr><td><p>26.002.2xxxx</p></td><td>None</td></tr></table>"
            "<h2>Adobe Acrobat 2024 Track</h2><ul>"
            "<li><a href='classic/dc2024.html'>24.001.3036x Planned update, Apr 10, 2026</a></li></ul></body></html>")


def li(text: str, href: str) -> str:
    return f'<li><p><a class="reference internal" href="{href}#anchor"><span>{text}</span></a></p></li>'


OCT = li("26.002.2xxxx Planned update, Oct 06, 2026", "continuous/dccontinuousoct2026.html")
NORMAL = li("26.002.22031 Planned update, Oct 14, 2026", "continuous/dccontinuousoct2026qfe.html")
JAN = li("25.001.211xx Planned update, Feb 02, 2026", "continuous/dccontinuousjan2026qfe2.html")


def detail_html(win: str | list[str], mac: str) -> str:
    wins = win if isinstance(win, list) else [win, win]
    caps = "".join(f"<table><caption><span><strong>Windows installers ({b})</strong> ({v})</span></caption></table>"
                   for b, v in zip(["32-bit", "64-bit"], wins))
    caps += f"<table><caption><span><strong>Macintosh installers</strong>  ({mac})</span></caption></table>"
    caps += f"<table><caption><span><strong>Macintosh installers (Unified)</strong>  ({mac})</span></caption></table>"
    return f"<html><body><h1>26.002.2xxxx Planned update, Oct 06, 2026</h1><h2>Available installers</h2>{caps}</body></html>"


def source(pid: str = P, limit: object = 1) -> dict:
    ing = {"official_url": INDEX, "secondary_official_url": "https://helpx.adobe.com/security/products/acrobat.html",
           "applicability": [R, P], "request": {"timeout_seconds": 1, "retries": 2}}
    if limit is not None:
        ing["placeholder_detail_fetch_limit"] = limit
    return {"product_id": pid, "company_id": "adobe", "company": "Adobe", "software": "Adobe Acrobat",
            "ingestion": ing}


class Transport:
    """A stub fetch_text: serves registered pages, counts every request, raises for anything else."""

    def __init__(self, pages: dict[str, str]):
        self.pages, self.sent, self.kw = pages, [], []

    def __call__(self, url, **kw):
        self.sent.append((url, kw.get("retries")))
        self.kw.append((url, kw))
        if url not in self.pages:
            raise RuntimeError(f"HTTP 403 while fetching {url}")
        return type("Result", (), {"text": self.pages[url], "final_url": url})()


def run_fetch(pages: dict[str, str], *, pids=(P, R), limit: object = 1, scan=None):
    aa.reset_process_state()
    transport = Transport(pages)
    aa.fetch_text = transport
    out = {}
    for pid in pids:
        probe: dict = {}
        scan_state = scan.setdefault(pid, {}) if scan is not None else None
        records = aa.fetch(source(pid, limit), 200, scan_state=scan_state, probe=probe)
        out[pid] = (records, probe)
    return out, transport


def versions(records) -> list[tuple[str, str]]:
    return [(r["version"], r["target_platform"]) for r in records]


def part_p() -> None:
    print("\n-- P. a placeholder build is resolved or refused, never dropped --")
    split = detail_html("26.002.21996", "26.002.22008")
    pages = {INDEX: index_html([NORMAL, OCT]), FOLDER + "continuous/dccontinuousoct2026.html": split}

    def pure_refusal():
        refusals: list = []
        recs = aa._records_from_acrobat_release_notes(source(), INDEX, index_html([NORMAL, OCT]), 200, P,
                                                      refusals=refusals)
        return ([r["version"] for r in recs] == ["26.002.22031"] and len(refusals) == 1
                and refusals[0]["reason"] == aa.REFUSE_PLACEHOLDER_NOT_FETCHED
                and "26.002.2xxxx" in refusals[0]["record_id"])
    check("P1 the pure parser REFUSES the dated placeholder row with a reason instead of dropping it", pure_refusal)
    check("P2 undated placeholder rows (system-requirements table) and the out-of-scope 2024 track are neither "
          "records nor refusals", lambda: (lambda refs: len(refs) == 1)(
              (lambda r: (aa._records_from_acrobat_release_notes(source(), INDEX, index_html([OCT]), 200, P,
                                                                  refusals=r), r)[1])([])))

    def recovered():
        out, transport = run_fetch(pages)
        ok = True
        for pid in (P, R):
            records, probe = out[pid]
            ok &= versions(records) == [("26.002.22031", "Windows, macOS"), ("26.002.21996", "Windows"),
                                        ("26.002.22008", "macOS")]
            ok &= all(r["published_at"] == "2026-10-06T00:00:00Z" and r["target_track"] == "Continuous"
                      for r in records[1:])
            ok &= probe["listing_refusals"] == [] and probe["primary_source_error"] == ""
        return ok and len(transport.sent) == 2  # the index once + the detail page once, for BOTH editions
    check("P3 26.002.21996 (Windows) and its macOS build 26.002.22008 are recovered for Reader AND Pro from the "
          "release's installer captions, with 2 requests in total", recovered)
    check("P4 one build on every platform is one release ('Windows, macOS')",
          lambda: aa.builds_from_detail(detail_html("26.002.21996", "26.002.21996"), "26.002.2xxxx")
          == ([("26.002.21996", "Windows, macOS")], ""))
    check("P5 two different Windows builds are ambiguous and refused",
          lambda: aa.builds_from_detail(detail_html(["26.002.21996", "26.002.21997"], "26.002.22008"),
                                        "26.002.2xxxx") == ([], aa.REFUSE_PLACEHOLDER_AMBIGUOUS))
    check("P6 a caption build that does not fit the placeholder digit for digit is never used",
          lambda: aa.builds_from_detail(detail_html("26.003.21996", "26.003.22008"), "26.002.2xxxx")
          == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED))

    def off_by_default():
        out, transport = run_fetch(pages, limit=None)
        refs = out[P][1]["listing_refusals"]
        return (len(transport.sent) == 1 and versions(out[P][0]) == [("26.002.22031", "Windows, macOS")]
                and [r["reason"] for r in refs] == [aa.REFUSE_PLACEHOLDER_NOT_FETCHED])
    check("P7 BUDGET: with no opt-in the follow is OFF (index request only) and the row is refused, not dropped",
          off_by_default)

    def bounded():
        many = {INDEX: index_html([OCT, JAN, li("25.001.2084x Planned update, Nov 03, 2025",
                                                "continuous/dccontinuousnov2025.html")])}
        out, transport = run_fetch(many, limit=5)
        details = [(u, r) for u, r in transport.sent if u.startswith(FOLDER) and u != INDEX]
        return len(details) == 1 and details[0][1] == 0
    check("P8 BUDGET: at most ONE detail request per run across Reader and Pro (a configured 5 is clamped to 1), "
          "with no retries, even when that request fails", bounded)

    def outside_folder():
        bad = {INDEX: index_html([li("26.002.2xxxx Planned update, Oct 06, 2026",
                                     "https://evil.example/continuous/x.html"),
                                  li("25.001.211xx Planned update, Feb 02, 2026", "../../other/page.html")])}
        out, transport = run_fetch(bad)
        return (not [u for u, _ in transport.sent if u != INDEX and "helpx.adobe.com" not in u] and
                [r["reason"] for r in out[P][1]["listing_refusals"]] == [aa.REFUSE_PLACEHOLDER_NO_LINK] * 2)
    check("P9 the follow never leaves the release-notes folder on the same host", outside_folder)

    def memoised():
        scan: dict = {}
        jan_page = detail_html("25.001.21151", "25.001.21145").replace("26.002.2xxxx", "25.001.211xx")
        both = {INDEX: index_html([OCT, JAN]), FOLDER + "continuous/dccontinuousoct2026.html": split,
                FOLDER + "continuous/dccontinuousjan2026qfe2.html": jan_page}
        _o1, t1 = run_fetch(both, scan=scan)          # run 1: resolves Oct (the one follow)
        _o2, t2 = run_fetch(both, scan=scan)          # run 2: Oct from memo, the follow goes to Jan
        o3, t3 = run_fetch(both, scan=scan)           # run 3: both from memo, index only
        details = lambda t: [u for u, _ in t.sent if u != INDEX]  # noqa: E731
        return (details(t1) == [FOLDER + "continuous/dccontinuousoct2026.html"]
                and details(t2) == [FOLDER + "continuous/dccontinuousjan2026qfe2.html"]
                and details(t3) == [] and len(t3.sent) == 1
                and ("25.001.21151", "Windows") in versions(o3[P][0]) and o3[P][1]["listing_refusals"] == [])
    check("P10 BUDGET: every detail page is read once (memoised in the persisted scan state), each run moves on to "
          "the next placeholder, and steady state is the single index request a run made before", memoised)

    def refused_memoised():
        scan: dict = {}
        empty = {INDEX: index_html([OCT, JAN]),
                 FOLDER + "continuous/dccontinuousoct2026.html": "<html><h1>no installers</h1></html>"}
        run_fetch(empty, scan=scan)
        _o, t2 = run_fetch(empty, scan=scan)
        details = [u for u, _ in t2.sent if u.startswith(FOLDER) and u != INDEX]
        memo = scan[P][aa.PLACEHOLDER_MEMO_KEY][FOLDER + "continuous/dccontinuousoct2026.html"]
        return details == [FOLDER + "continuous/dccontinuousjan2026qfe2.html"] and memo["builds"] == [] \
            and memo["reason"] == aa.REFUSE_PLACEHOLDER_UNRESOLVED
    check("P11 a detail page naming no build is remembered with its reason, so it cannot starve the next placeholder",
          refused_memoised)

    def abbreviated_month_kept():
        recs = aa._records_from_acrobat_release_notes(
            source(), INDEX, index_html([li("26.001.21745 Planned update, Jul 23, 2026", "c/j.html")]), 200, P)
        return [r["published_at"] for r in recs] == ["2026-07-23T00:00:00Z"]
    check("P12 versioned rows are unchanged (an abbreviated month still parses)", abbreviated_month_kept)


# --- H. a check that did not cover its source is not healthy -------------------------------------------
def part_h() -> None:
    print("\n-- H. failed or incomplete checks never read as healthy --")
    refusal = [{"record_id": "adobe:adobe-acrobat-pro:continuous:26.002.2xxxx",
                "reason": "placeholder_build_detail_not_fetched", "detail": "26.002.2xxxx Planned update, Oct 06, 2026"}]
    check("H1 classify_success: records + a listed-but-refused release is `partial`, not `healthy`; a quiet check "
          "with one is `partial`, not `no_results`",
          lambda: st.classify_success(200, 0, 0, listing_refused=True) == "partial"
          and st.classify_success(0, 0, 0, listing_refused=True) == "partial"
          and st.classify_success(200, 0, 0) == "healthy")

    def persisted():
        state: dict = {"sources": {}}
        st.update_source_success(state, P, checked_at="2026-12-02T18:00:00Z", duration_ms=1, adapter="adobe_acrobat",
                                 fetched=200, written=2, skipped=198, primary_source_error="",
                                 listing_refusals=refusal)
        b = state["sources"][P]
        first = (b["status"] == "partial" and b["listing_refused_count"] == 1
                 and "produced no record" in b["last_health_note"] and "primary" not in b["last_health_note"].lower())
        st.update_source_success(state, P, checked_at="2026-12-03T18:00:00Z", duration_ms=1, adapter="adobe_acrobat",
                                 fetched=200, written=2, skipped=198, primary_source_error="", listing_refusals=[])
        return first and b["status"] == "healthy" and "listing_refused_count" not in b
    check("H2 the persisted bucket says `partial` with the refusal listed and a note that does not blame a primary "
          "failure; a clean check clears it", persisted)

    def dry_run_row():
        result = {"product_id": P, "candidate_count": 200, "written": [], "primary_source_error": "",
                  "listing_refusals": refusal, "adapter": "adobe_acrobat"}
        rows = ih.source_rows({"sources": {P: {"last_health_note": "Fetch succeeded."}}},
                              [{"product_id": P, "enabled": True, "ingestion": {"adapter": "adobe_acrobat"}}],
                              [result], [])
        return (rows[0]["status"] == "partial" and rows[0]["listing_refused_count"] == 1
                and ih.classify_run(rows) != ih.RUN_HEALTHY)
    check("H3 a dry run grades the same check `partial` from what it observed, and the run is not `healthy`",
          dry_run_row)

    def primary_failed():
        # The index refuses; the fallback answers with a parsable page.
        fallback = "https://helpx.adobe.com/security/products/acrobat.html"
        out, _t = run_fetch({fallback: index_html([NORMAL])}, pids=(P,))
        records, probe = out[P]
        return records and probe.get("primary_source_error", "").startswith(INDEX) \
            and st.classify_success(len(records), 0, 0, primary_failed=bool(probe["primary_source_error"])) == "partial"
    check("H4 a failed release-notes index behind an answering fallback is reported (primary_source_error) and "
          "reads `partial`", primary_failed)

    def mismatch():
        page = index_html([li("26.002.22031 Planned update, Oct 14, 2026", "c/x.html")]).replace(
            "Continuous Track", "Some Track")
        out, _t = run_fetch({INDEX: page}, pids=(P,))
        records, probe = out[P]
        return records == [] and probe["upstream_candidates"] == 0 and probe["primary_source_error"] == "" and \
            run_fetch({INDEX: index_html([NORMAL])}, pids=(P,))[0][P][1]["extraction_mismatch"] is False
    check("H5 the probe distinguishes a listing it could map from one it could not (no false mismatch)", mismatch)

    def snapshot():
        import source_health_snapshot as shs
        label = shs.status_for({"enabled": True, "ingestion": {"adapter": "adobe_acrobat"}},
                               {"status": "partial", "listing_refused_count": 20, "last_records_fetched": 200,
                                "last_checked_at": "2026-12-02T18:00:00Z", "primary_source_error": ""}, "")
        return label[0] == "Partial" and "listed release" in label[1]
    check("H6 the public source-health snapshot publishes `Partial / N listed release(s) refused`, never `Active`",
          snapshot)

    def end_to_end():
        import patch_ingest
        tmp = Path(tempfile.mkdtemp(prefix="k4-ingest-"))
        try:
            aa.reset_process_state()
            aa.fetch_text = Transport({INDEX: index_html([NORMAL, OCT])})
            args = argparse.Namespace(limit=2, output=tmp / "generated", updates_dir=tmp / "updates",
                                      overwrite_existing=False)
            state: dict = {"sources": {}}
            result = patch_ingest.run_source(copy.deepcopy(source(P, None)) | {"ingestion": {
                **source(P, None)["ingestion"], "adapter": "adobe_acrobat"}}, args, state, write=False)
            return result.get("listing_refusals") and result["listing_refusals"][0]["reason"] == \
                aa.REFUSE_PLACEHOLDER_NOT_FETCHED and not (tmp / "generated").exists()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    check("H7 the real runner carries the adapter's refusals into its result (dry run, nothing written)", end_to_end)


# --- M. only a refusal newer than the newest release changes the status; older ones stay visible ----------
_ORIGINAL_NOW = getattr(aa, "_now", None)  # absent on pre-review code: its checks FAIL, not crash
OLD = li("25.001.20xx Planned update, Sept 03, 2025", "continuous/dccontinuoussep2025sec.html")
SEP = li("25.001.20693 Planned update, Sep 09, 2025", "continuous/dccontinuoussep2025.html")


def refusal_row(date: str, newer: bool) -> dict:
    return {"record_id": f"adobe:{P}:continuous:25.001.20xx", "reason": aa.REFUSE_PLACEHOLDER_UNRESOLVED,
            "release_date": date, "newer_than_produced": newer, "detail": "25.001.20xx Planned update"}


def bucket_after(refs: list, pid: str = P) -> dict:
    state: dict = {"sources": {}}
    st.update_source_success(state, pid, checked_at="2026-12-02T18:00:00Z", duration_ms=1, adapter="adobe_acrobat",
                             fetched=3, written=0, skipped=3, primary_source_error="", listing_refusals=refs)
    return state["sources"][pid]


def projections(refs: list | None) -> tuple:
    """(product rows, company rows, coverage product rows, coverage company rows) from the REAL projection
    code over the repo's own state, with both Acrobat buckets rewritten by update_source_success."""
    import json
    import build_coverage_projection as cov
    import build_monitoring_projection as mon
    now = datetime.now(timezone.utc)
    state = json.loads(mon.STATE_PATH.read_text(encoding="utf-8"))
    for pid in (P, R):
        st.update_source_success(state, pid, checked_at=iso(now), duration_ms=1, adapter="adobe_acrobat",
                                 fetched=3, written=0, skipped=3, primary_source_error="",
                                 listing_refusals=copy.deepcopy(refs))
    tmp = Path(tempfile.mkdtemp(prefix="k4-proj-"))
    original = mon.STATE_PATH
    try:
        mon.STATE_PATH = tmp / "patch_ingest_state.json"
        mon.STATE_PATH.write_text(json.dumps(state), encoding="utf-8")
        rows = mon.build_rows(now=now)
        companies = mon.build_company_rows(rows)
        cov_rows, cov_companies = cov.build(cov.load_inputs(now=now), now=now)
        return rows, companies, cov_rows, cov_companies
    finally:
        mon.STATE_PATH = original
        shutil.rmtree(tmp, ignore_errors=True)


def part_m() -> None:
    print("\n-- M. an older refusal never flips the public labels, and is never hidden --")

    def adapter_marks():
        older, _t = run_fetch({INDEX: index_html([NORMAL, OCT])}, pids=(P,), limit=None)
        newer, _t = run_fetch({INDEX: index_html([OCT, SEP])}, pids=(P,), limit=None)
        return ([r["newer_than_produced"] for r in older[P][1]["listing_refusals"]] == [False]
                and [r["newer_than_produced"] for r in newer[P][1]["listing_refusals"]] == [True]
                and older[P][1]["listing_refusals"][0]["release_date"] == "2026-10-06")
    check("M1 the adapter marks a refusal older than the newest release produced (Oct 06 behind Oct 14) and one "
          "newer than it (Oct 06 ahead of Sep 09)", adapter_marks)

    def stored_both_halves():
        old, new = bucket_after([refusal_row("2025-09-03", False)]), bucket_after([refusal_row("2026-10-06", True)])
        return (old["status"] == "healthy" and old["listing_refused_count"] == 1
                and "older release(s)" in old["last_health_note"] and "25.001.20xx" in str(old["listing_refused"])
                and new["status"] == "partial")
    check("M2 STATUS ignores an older refusal (healthy) while the bucket keeps it listed with its note; a newer one "
          "is `partial`", stored_both_halves)

    def dry_row_both_halves():
        def row(newer):
            result = {"product_id": P, "candidate_count": 3, "written": [], "primary_source_error": "",
                      "listing_refusals": [refusal_row("2025-09-03", newer)], "adapter": "adobe_acrobat"}
            return ih.source_rows({"sources": {P: {"last_health_note": "Fetch succeeded."}}},
                                  [{"product_id": P, "enabled": True, "ingestion": {"adapter": "adobe_acrobat"}}],
                                  [result], [])
        old = row(False)
        return (old[0]["status"] == "healthy" and old[0]["listing_refused_count"] == 1
                and "older release(s)" in old[0]["health_note"] and ih.classify_run(old) == ih.RUN_HEALTHY
                and row(True)[0]["status"] == "partial")
    check("M3 a dry run's health row: an older refusal is listed in the row detail but the row and the run stay "
          "healthy; a newer one is `partial`", dry_row_both_halves)

    def snapshot_visible():
        import source_health_snapshot as shs
        label = shs.status_for({"enabled": True, "ingestion": {"adapter": "adobe_acrobat"}},
                               {"status": "healthy", "listing_refused_count": 1, "last_records_fetched": 3,
                                "last_checked_at": "2026-12-02T18:00:00Z", "last_success_at": "2026-12-02T18:00:00Z",
                                "primary_source_error": ""}, "")
        return label[0] == "Active" and "older listed release" in label[1]
    check("M4 the public snapshot keeps the status `Active` for an older refusal and still names it in its "
          "diagnostic text", snapshot_visible)

    def consumers():
        clean = projections([])
        old = projections([refusal_row("2025-09-03", False)])
        new = projections([refusal_row("2026-10-06", True)])
        label = lambda rows, pid: next(r["label"] for r in rows if r["product_id"] == pid)  # noqa: E731
        adobe = lambda rows: [r for r in rows if r["company_id"] == "adobe"]  # noqa: E731
        return (old == clean and label(old[0], P) == label(old[0], R) == "Official updates monitored"
                and adobe(old[1]) == adobe(clean[1]) and adobe(old[3]) == adobe(clean[3])
                and label(new[0], P) != "Official updates monitored")
    check("M5 CONSUMERS (derive_state, derive_coverage, company rows) over the repo's state: with only an older "
          "refusal Acrobat Pro/Reader keep 'Official updates monitored' and every row, Adobe's included, equals a "
          "clean check; a newer refusal is not 'monitored'", consumers)

    def run_log():
        import contextlib
        import io
        import patch_ingest
        tmp = Path(tempfile.mkdtemp(prefix="k4-log-"))
        err = io.StringIO()
        try:
            aa.reset_process_state()
            aa.fetch_text = Transport({INDEX: index_html([NORMAL, OCT])})
            args = argparse.Namespace(limit=5, output=tmp / "generated", updates_dir=tmp / "updates",
                                      overwrite_existing=False)
            src = copy.deepcopy(source(P, None))
            src["ingestion"]["adapter"] = "adobe_acrobat"
            with contextlib.redirect_stderr(err):
                result = patch_ingest.run_source(src, args, {"sources": {}}, write=False)
            return (result["listing_refusals"][0]["newer_than_produced"] is False
                    and "26.002.2xxxx" in err.getvalue() and "older than the newest release produced" in err.getvalue()
                    and ih.observed_status(result, None, {}) == "healthy")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    check("M6 the real runner logs an older refusal in the run log and its observed status stays healthy",
          run_log)


# --- S. the follow backs off, re-reads, stays on host; surviving mutants pinned -----------------------
def at(moment: datetime) -> None:
    aa._now = lambda: moment


def part_s() -> None:
    print("\n-- S. review SHOULD-1..4 and the never-silent NITs --")
    oct_url, jan_url = FOLDER + "continuous/dccontinuousoct2026.html", FOLDER + "continuous/dccontinuousjan2026qfe2.html"
    jan_page = detail_html("25.001.21151", "25.001.21145").replace("26.002.2xxxx", "25.001.211xx")
    split = detail_html("26.002.21996", "26.002.22008")
    details = lambda t: [u for u, _ in t.sent if u != INDEX]  # noqa: E731

    def backoff():
        scan: dict = {}
        pages = {INDEX: index_html([NORMAL, OCT, JAN]), jan_url: jan_page}       # the Oct detail page fails
        at(NOW)
        o1, t1 = run_fetch(pages, scan=scan)
        at(NOW + timedelta(days=1))
        _o2, t2 = run_fetch(pages, scan=scan)
        at(NOW + timedelta(days=2))
        _o3, t3 = run_fetch(pages, scan=scan)
        at(NOW + timedelta(days=aa.PLACEHOLDER_FETCH_RETRY_DAYS + 1))
        _o4, t4 = run_fetch(pages, scan=scan)
        return (details(t1) == [oct_url] and details(t2) == [jan_url] and details(t3) == [] and len(t3.sent) == 1
                and details(t4) == [oct_url] and aa.PLACEHOLDER_FETCH_RETRY_DAYS == 7
                and scan[R][aa.PLACEHOLDER_MEMO_KEY][oct_url]["reason"] == aa.REFUSE_PLACEHOLDER_FETCH_FAILED
                and o1[P][1]["listing_refusals"][0]["reason"] == aa.REFUSE_PLACEHOLDER_FETCH_FAILED)
    check("S1 SHOULD-1 three runs: a failed detail request is remembered (both editions), run 2 moves on to the next "
          "placeholder, run 3 sends only the index; the failure is retried after 7 days", backoff)

    def reread():
        no_build = "<html><h1>no installers yet</h1></html>"
        # (a) alone: not re-read before 14 days, re-read after, and the filled-in page then resolves.
        scan: dict = {}
        alone = {INDEX: index_html([NORMAL, OCT]), oct_url: no_build}
        at(NOW)
        _o1, t1 = run_fetch(alone, scan=scan)
        filled = dict(alone, **{oct_url: split})
        at(NOW + timedelta(days=aa.PLACEHOLDER_REREAD_DAYS - 1))
        _o2, t2 = run_fetch(filled, scan=scan)
        at(NOW + timedelta(days=aa.PLACEHOLDER_REREAD_DAYS + 1))
        o3, t3 = run_fetch(filled, scan=scan)
        # (b) an expired page waits while an unread placeholder is pending.
        scan2: dict = {}
        at(NOW)
        run_fetch(alone, scan=scan2)
        both = {INDEX: index_html([NORMAL, OCT, JAN]), oct_url: split, jan_url: jan_page}
        at(NOW + timedelta(days=aa.PLACEHOLDER_REREAD_DAYS + 1))
        _o4, t4 = run_fetch(both, scan=scan2)
        _o5, t5 = run_fetch(both, scan=scan2)
        return (details(t1) == [oct_url] and details(t2) == [] and details(t3) == [oct_url]
                and ("26.002.21996", "Windows") in versions(o3[P][0])
                and details(t4) == [jan_url] and details(t5) == [oct_url] and aa.PLACEHOLDER_REREAD_DAYS == 14)
    check("S2 SHOULD-2: a page remembered as naming no build is re-read after 14 days (not before), and only once "
          "no unread placeholder is waiting", reread)

    def redirect_bound():
        _o, t = run_fetch({INDEX: index_html([OCT]), oct_url: split}, pids=(P,))
        follow = [kw for u, kw in t.kw if u == oct_url]
        return len(follow) == 1 and follow[0].get("redirect_hosts") == frozenset({"www.adobe.com"})
    check("S3 SHOULD-3: the detail request may only be redirected on the index's own host", redirect_bound)

    def x5_host():
        bad = {INDEX: index_html([li("26.002.2xxxx Planned update, Oct 06, 2026",
                                     "https://evil.example/devnet-docs/acrobatetk/tools/ReleaseNotesDC/c/x.html"),
                                  li("25.001.211xx Planned update, Feb 02, 2026",
                                     "http://www.adobe.com/devnet-docs/acrobatetk/tools/ReleaseNotesDC/c/y.html")])}
        out, t = run_fetch(bad, pids=(P,))
        return not [u for u in details(t) if "helpx" not in u] and \
            [r["reason"] for r in out[P][1]["listing_refusals"]] == [aa.REFUSE_PLACEHOLDER_NO_LINK] * 2
    check("S4 X5: a link with the release-notes PATH on another host, or over http, is never followed", x5_host)

    def x9_token():
        scan = {P: {aa.PLACEHOLDER_MEMO_KEY: {oct_url: {"token": "25.001.211xx", "builds": [["25.001.21151", "Windows"]],
                                                         "read_at": iso(NOW)}}}}
        at(NOW)
        out, t = run_fetch({INDEX: index_html([OCT]), oct_url: split}, pids=(P,), scan=scan)
        return details(t) == [oct_url] and ("25.001.21151", "Windows") not in versions(out[P][0]) \
            and ("26.002.21996", "Windows") in versions(out[P][0])
    check("S5 X9: a page remembered for a DIFFERENT placeholder token is not used to answer this one", x9_token)

    def x10_error_clears():
        state: dict = {"sources": {}}
        st.update_source_success(state, P, checked_at="2026-12-02T18:00:00Z", duration_ms=1, adapter="adobe_acrobat",
                                 fetched=3, written=0, skipped=3, primary_source_error="",
                                 listing_refusals=[refusal_row("2026-10-06", True)])
        st.update_source_error(state, P, checked_at="2026-12-03T18:00:00Z", duration_ms=1, adapter="adobe_acrobat",
                               error="HTTP 503")
        return not any(k in state["sources"][P] for k in st.LISTING_REFUSAL_FIELDS)
    check("S6 X10: a failed check does not restate an earlier check's listing refusals", x10_error_clears)

    def x14_note():
        result = {"product_id": P, "candidate_count": 3, "written": [], "primary_source_error": "",
                  "listing_refusals": [refusal_row("2026-10-06", True)], "adapter": "adobe_acrobat"}
        rows = ih.source_rows({"sources": {P: {"last_health_note": "Fetch succeeded."}}},
                              [{"product_id": P, "enabled": True, "ingestion": {"adapter": "adobe_acrobat"}}],
                              [result], [])
        return "produced no record" in rows[0]["health_note"] and "primary" not in rows[0]["health_note"].lower()
    check("S7 X14: a dry run's row note for a listing refusal never blames a failed primary", x14_note)

    def x16_primary():
        import source_health_snapshot as shs
        label = shs.status_for({"enabled": True, "ingestion": {"adapter": "adobe_acrobat"}},
                               {"status": "partial", "listing_refused_count": 3, "last_records_fetched": 3,
                                "last_checked_at": "2026-12-02T18:00:00Z", "primary_source_error": "HTTP 403"}, "")
        return label == ("Partial", "Primary official source failed; fallback source only")
    check("S8 X16: when the primary really failed the snapshot says so, whatever refusals are listed", x16_primary)

    def x19_fallback_keeps():
        fallback = "https://helpx.adobe.com/security/products/acrobat.html"
        out, _t = run_fetch({INDEX: index_html([OCT]), fallback: index_html([NORMAL])}, pids=(P,), limit=None)
        records, probe = out[P]
        return versions(records) == [("26.002.22031", "Windows, macOS")] and \
            [r["record_id"] for r in probe["listing_refusals"]] == [f"adobe:{P}:continuous:26.002.2xxxx"]
    check("S9 X19: the primary index's refusals survive when a fallback candidate answers", x19_fallback_keeps)

    def sibling_refused():
        # Two placeholder rows whose pages (remembered) name the SAME build: the second row used to vanish as
        # `seen` with neither record nor refusal.
        early_url = FOLDER + "continuous/dccontinuousoct2026early.html"
        early = li("26.002.2xxxx Planned update, Oct 01, 2026", "continuous/dccontinuousoct2026early.html")
        memo = {u: {"token": "26.002.2xxxx", "builds": [["26.002.21996", "Windows, macOS"]], "read_at": iso(NOW)}
                for u in (oct_url, early_url)}
        at(NOW)
        out, t = run_fetch({INDEX: index_html([NORMAL, OCT, early])}, pids=(P,), scan={P: {aa.PLACEHOLDER_MEMO_KEY: memo}})
        records, probe = out[P]
        return (versions(records) == [("26.002.22031", "Windows, macOS"), ("26.002.21996", "Windows, macOS")]
                and details(t) == [] and [(r["reason"], r["release_date"]) for r in probe["listing_refusals"]]
                == [(aa.REFUSE_PLACEHOLDER_NAMES_LISTED, "2026-10-01")])
    check("S10 NIT (was silent): a placeholder whose build an earlier row already produced is REFUSED with a reason, "
          "not skipped as seen", sibling_refused)

    def mac_sibling_refused():
        # The placeholder row comes FIRST, so the listed 22031 is not yet `seen`: only the listed-build rule catches it.
        mixed = detail_html("26.002.21996", "26.002.22031")
        out, _t = run_fetch({INDEX: index_html([OCT, NORMAL]), oct_url: mixed}, pids=(P,))
        return ("26.002.21996", "Windows") not in versions(out[P][0]) and             [r["reason"] for r in out[P][1]["listing_refusals"]] == [aa.REFUSE_PLACEHOLDER_NAMES_LISTED]
    check("S11 NIT: a macOS table naming a build the index lists for another release refuses the row", mac_sibling_refused)

    def two_links():
        row = ('<li><p><a href="continuous/dccontinuousoct2026qfe.html">26.002.2xxxx Planned update, Oct 06, 2026</a> '
               '<a href="continuous/dccontinuousoct2026.html">notes</a></p></li>')
        out, t = run_fetch({INDEX: index_html([row]), oct_url: split}, pids=(P,))
        return not [u for u in details(t) if "helpx" not in u] and \
            [r["reason"] for r in out[P][1]["listing_refusals"]] == [aa.REFUSE_PLACEHOLDER_LINKS]
    check("S12 NIT: a row linking two different pages is refused (no first-href guess, no request)", two_links)


def run() -> int:
    original = aa.fetch_text
    try:
        part_r()
        part_p()
        part_h()
        part_m()
        part_s()
    finally:
        aa.fetch_text = original
        if _ORIGINAL_NOW is not None:
            aa._now = _ORIGINAL_NOW
        aa_reset = getattr(aa, "reset_process_state", None)
        if aa_reset:
            aa_reset()
    print()
    print("=" * 60)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for error in _ERRORS:
            print(f"  - {error}")
    print("=" * 60)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
