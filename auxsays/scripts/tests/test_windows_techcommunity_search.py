#!/usr/bin/env python3
"""Windows Tech Community site search: the stage that reaches threads naming their patch only in the body.

The sitemap stage admits a Windows thread only when its URL slug carries a KB or an OS build. Measured
over a 45-day window, that was 28 of 1,109 listed discussions; a thread that says "after KB5132057
File Explorer crashes" under a title like "File Explorer crashes" was invisible. The search stage asks
the site's own search for the exact KB and OS build of each record released in the window, page 1
only, and feeds what it finds into the SAME hydration and the SAME authority.

    A  result parsing          a reply anchor is its thread; blogs and non-thread links are not
                               threads; one thread is one URL
    B  term selection          exact identities only, records inside the window only, newest first,
                               deduplicated, capped
    C  search rows             only the six Windows spaces; a thread the sitemap already listed is not
                               listed twice; a refusal stops the stage
    D  the whole pool          one search per term, one hydration per thread, a search-found thread
                               with no post date is refused, a dated one dates from its opening post
    E  method health           a refused search stage is `partial`; one isolated refusal is not
    F  registration            a sub-step of the sitemap method, in the search-scrape family

Offline and deterministic: every network entry point is replaced, and urllib's own urlopen is a
tripwire that fails the suite if anything reaches it.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_windows_techcommunity_search.py
"""
from __future__ import annotations

import sys
import tempfile
import traceback
import urllib.error
import urllib.request
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from lib import acquisition_methods as am  # noqa: E402
from patch_collectors import microsoft_windows as mw  # noqa: E402
from patch_collectors import techcommunity_source as tc  # noqa: E402
from patch_collectors.base import CollectorContext, PatchRecord  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
BASE = "https://techcommunity.microsoft.com"


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"  --  {detail}" if detail else ""))


# ---- fixtures ----------------------------------------------------------------------------------

SEARCH_PAGE = (
    '<html><body>'
    '<a href="/discussions/windows11/file-explorer-crashes-on-network-folders/4580001">x</a>'
    '<a href="/discussions/windows11/file-explorer-crashes-on-network-folders/4580001/replies/4580099">x</a>'
    '<a href="/discussions/windowsinsiderprogram/start-menu-stays-blank/4580002/">x</a>'
    '<a href="/discussions/windows10space/print-queue-stuck/4580010/replies/4580011">x</a>'
    '<a href="/blog/windows-itpro-blog/whats-new-in-the-november-update/4580003">x</a>'
    '<a href="/discussions/windows-server/print-spooler-stops/4580004">x</a>'
    '<a href="/discussions/windows11">board index</a>'
    '<a href="https://example.com/discussions/windows11/elsewhere/4580005">x</a>'
    '</body></html>'
)

# The opening-post sentences below are written for this suite; none is copied from a real thread.
DATED_THREAD = (
    '<script type="application/ld+json">{"@type":"QAPage","mainEntity":{'
    '"name":"File Explorer crashes on network folders",'
    '"text":"After installing KB5132057 on build 26300.10075, File Explorer closes every time I '
    'open a mapped network folder. It worked fine on the previous update.",'
    '"dateCreated":"2026-11-15T09:12:00Z"}}</script>'
)
UNDATED_THREAD = (
    '<script type="application/ld+json">{"@type":"QAPage","mainEntity":{'
    '"name":"Start menu stays blank",'
    '"text":"Since build 26300.10075 the Start menu opens as an empty grey panel until I sign out."'
    '}}</script>'
)
SITEMAP_THREAD = (
    '<script type="application/ld+json">{"@type":"QAPage","mainEntity":{'
    '"name":"KB5132057 taskbar icons missing",'
    '"text":"KB5132057 removed the pinned icons from my taskbar on two laptops.",'
    '"dateCreated":"2026-11-14T18:40:00Z"}}</script>'
)


def write_record(directory: Path, name: str, *, version: str, kb: str, build: str,
                 released: str) -> PatchRecord:
    path = directory / f"{released}-{name}.md"
    path.write_text(
        "---\n"
        f"target_feature_version: {version}\n"
        f"target_kb: {kb}\n"
        f"target_os_build: '{build}'\n"
        f"target_release_date: '{released}'\n"
        f"update_version: {version}\n"
        "---\nbody\n", encoding="utf-8", newline="\n")
    return PatchRecord(product_id=mw.PRODUCT_ID, update_version=version, path=path,
                       update_published_at=released, update_status="published",
                       update_product="Windows 11", target_build=build)


class Refused(Exception):
    pass


def run() -> int:
    calls = {"urlopen": 0}
    real_urlopen = urllib.request.urlopen

    def tripwire(*args, **kwargs):
        calls["urlopen"] += 1
        raise AssertionError("a network request was made")

    urllib.request.urlopen = tripwire
    try:
        return _run(calls)
    finally:
        urllib.request.urlopen = real_urlopen


def _run(calls: dict[str, int]) -> int:
    # ---------------- A: result parsing ----------------
    print("\n[A] search results are reduced to discussion threads")
    urls = tc.search_result_threads(SEARCH_PAGE)
    explorer = f"{BASE}/discussions/windows11/file-explorer-crashes-on-network-folders/4580001"
    check("A1 a reply anchor is reduced to its thread, and the thread is listed once",
          urls.count(explorer) == 1 and not any("/replies/" in u for u in urls), str(urls))
    check("A1b a thread linked ONLY through a reply anchor is still found, as its thread",
          f"{BASE}/discussions/windows10space/print-queue-stuck/4580010" in urls, str(urls))
    check("A2 a trailing slash does not make a second thread",
          urls.count(f"{BASE}/discussions/windowsinsiderprogram/start-menu-stays-blank/4580002") == 1,
          str(urls))
    check("A3 blog posts, board indexes and other hosts are not threads",
          not any("/blog/" in u or u.endswith("/windows11") or "example.com" in u for u in urls), str(urls))
    check("A4 results keep page order", urls[0] == explorer, str(urls))
    check("A5 an empty or missing page yields no threads",
          tc.search_result_threads("") == [] and tc.search_result_threads(None) == [])  # type: ignore[arg-type]
    check("A6 the search URL quotes the term and asks the site's own search",
          tc.search_url(" KB5132057 ") == f"{BASE}/search?q=KB5132057"
          and tc.search_url("26300.10075 crash") == f"{BASE}/search?q=26300.10075%20crash")

    # ---------------- B: term selection ----------------
    print("\n[B] terms are exact identities of records released in the window")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        new_26h2 = write_record(d, "a", version="26H2", kb="KB5132057", build="26300.10075",
                                released="2026-11-11")
        new_25h2 = write_record(d, "b", version="25H2", kb="KB5132057", build="26200.10075",
                                released="2026-11-11")
        older = write_record(d, "c", version="25H2", kb="KB5127648", build="26200.9711",
                             released="2026-10-14")
        terms = mw.techcommunity_search_terms([older, new_25h2, new_26h2], "2026-10-24")
        check("B1 a record released before the window contributes no term",
              "KB5127648" not in terms and "26200.9711" not in terms, str(terms))
        check("B2 a KB shared by two editions is searched once",
              terms.count("KB5132057") == 1, str(terms))
        check("B3 each edition's own build is searched", {"26300.10075", "26200.10075"} <= set(terms),
              str(terms))
        check("B4 terms are KBs and builds only, never a feature train",
              all(t.upper().startswith("KB") or t[:5].isdigit() for t in terms)
              and not any(t.upper() in ("25H2", "26H2") for t in terms), str(terms))
        check("B5 a window that starts later than every release yields no terms",
              mw.techcommunity_search_terms([older, new_25h2], "2026-12-01") == [])
        many = [write_record(d, f"m{i:03d}", version="26H2", kb=f"KB51{i:05d}", build=f"26300.{20000 + i}",
                             released=f"2026-11-{1 + i % 28:02d}") for i in range(60)]
        capped = mw.techcommunity_search_terms(many, "2026-10-01")
        check("B6 the stage is capped at TECHCOMMUNITY_MAX_SEARCHES",
              len(capped) == mw.TECHCOMMUNITY_MAX_SEARCHES == 40, str(len(capped)))
        newest = max(r.update_published_at for r in many)
        newest_terms = {t for r in many if r.update_published_at == newest
                        for t in (mw.record_target(r)["target_kb"], r.target_build)}
        check("B7 the cap cuts the OLDEST records, never the newest", newest_terms <= set(capped),
              f"{sorted(newest_terms - set(capped))}")
        broken = PatchRecord(product_id=mw.PRODUCT_ID, update_version="26H2", path=d / "missing.md",
                             update_published_at="2026-11-20", update_status="published",
                             update_product="Windows 11", target_build="26300.1")
        check("B8 an unreadable record contributes nothing and stops nothing",
              mw.techcommunity_search_terms([broken, new_26h2], "2026-10-24")[:1] == ["KB5132057"])

        # ---------------- C: search rows ----------------
        print("\n[C] search rows: same spaces only, no duplicates, a refusal stops the stage")
        real_search = tc.search_threads
        asked: list[str] = []
        try:
            tc.search_threads = lambda term: asked.append(term) or tc.search_result_threads(SEARCH_PAGE)
            errors: list[dict] = []
            known = {mw.techcommunity_slug(f"{BASE}/discussions/windows10space/start-menu-stays-blank/4579999")}
            rows, counters = mw.techcommunity_search_rows(["KB5132057", "26300.10075"], known, errors)
            listed = [r["source_url"] for r in rows]
            check("C1 a hit outside the six Windows spaces is not admitted, and is counted",
                  not any("/windows-server/" in u for u in listed) and counters["search_off_board"] == 2,
                  f"{listed} {counters}")
            check("C2 a thread the sitemap already listed (same slug, other space) is not added",
                  not any("start-menu-stays-blank" in u for u in listed), str(listed))
            printq = f"{BASE}/discussions/windows10space/print-queue-stuck/4580010"
            check("C3 the same thread found by two terms is one row", listed == [explorer, printq],
                  str(listed))
            check("C4 a search row carries no date of its own and says how it was found",
                  rows and rows[0]["date"] == "" and rows[0]["found_by"] == "site_search", str(rows))
            check("C5 counters: two searches, all hits counted, two new threads",
                  counters["searched"] == 2 and counters["search_hits"] == 2 * len(urls)
                  and counters["search_new"] == 2 and counters["search_errors"] == 0, str(counters))

            asked.clear()

            def refuse(term):
                asked.append(term)
                raise tc.TechCommunityError("http_403_error", status=403)
            tc.search_threads = refuse
            errors = []
            rows, counters = mw.techcommunity_search_rows(["KB1", "KB2", "KB3"], set(), errors)
            check("C6 a 403 stops the stage after ONE request", asked == ["KB1"] and rows == [], str(asked))
            check("C7 the refusal is counted and recorded with the search URL",
                  counters["search_errors"] == 1 and counters["searched"] == 1
                  and errors == [{"source_url": f"{BASE}/search?q=KB1", "reason": "http_403_error"}],
                  f"{counters} {errors}")

            asked.clear()

            def flaky(term):
                asked.append(term)
                if term == "KB1":
                    raise urllib.error.URLError("timed out")
                return []
            tc.search_threads = flaky
            rows, counters = mw.techcommunity_search_rows(["KB1", "KB2", "KB3"], set(), [])
            check("C8 an isolated network failure does not stop the stage",
                  asked == ["KB1", "KB2", "KB3"] and counters["search_errors"] == 1, f"{asked} {counters}")
        finally:
            tc.search_threads = real_search

        # ---------------- D: the whole pool ----------------
        print("\n[D] the pool: one search per term, one hydration per thread, no undated search hit")
        sitemap_url = f"{BASE}/discussions/windows11/kb5132057-taskbar-icons-missing/4579990"
        start_url = f"{BASE}/discussions/windowsinsiderprogram/start-menu-stays-blank/4580002"
        pages = {explorer: DATED_THREAD, start_url: UNDATED_THREAD, sitemap_url: SITEMAP_THREAD}
        fetched: list[str] = []
        searched: list[str] = []
        record_calls: list[object] = []
        saved = (tc.enumerate_sitemaps, tc.search_threads, tc.fetch, tc._pace, mw.generated_records)
        try:
            tc.enumerate_sitemaps = lambda *a, **k: [{"source_url": sitemap_url, "date": "2026-11-20"}]

            def search(term):
                searched.append(term)
                return [explorer, start_url, sitemap_url] if term == "KB5132057" else [explorer]
            tc.search_threads = search
            tc.fetch = lambda url: fetched.append(url) or pages[url]
            tc._pace = lambda: None
            mw.generated_records = lambda pid, tv=None, **kw: record_calls.append(tv) or [new_26h2, older]
            ctx = CollectorContext(write=False, since="2026-10-24", max_pages=1, target_versions={"26H2"})
            errors = []
            candidates, telemetry = mw.collect_techcommunity_candidates(ctx, errors)
        finally:
            (tc.enumerate_sitemaps, tc.search_threads, tc.fetch, tc._pace, mw.generated_records) = saved
        check("D1 records are read once per pool, with the run's version filter",
              record_calls == [{"26H2"}], str(record_calls))
        check("D2 one search per term of the in-window record", searched == ["KB5132057", "26300.10075"],
              str(searched))
        check("D3 every thread is hydrated once, sitemap rows first",
              fetched == [sitemap_url, explorer, start_url], str(fetched))
        by_url = {c["source_url"]: c for c in candidates}
        check("D4 a search-found thread with no post date is refused",
              start_url not in by_url and telemetry["search_undated"] == 1, f"{list(by_url)} {telemetry}")
        check("D5 a search-found thread dates from its opening post",
              by_url.get(explorer, {}).get("source_date") == "2026-11-15", str(by_url.get(explorer)))
        check("D6 a thread both stages found keeps the sitemap row and its own post date",
              by_url.get(sitemap_url, {}).get("source_date") == "2026-11-14", str(by_url.get(sitemap_url)))
        check("D7 telemetry reports the stage",
              telemetry["search_terms"] == 2 and telemetry["searched"] == 2 and telemetry["search_new"] == 2
              and telemetry["search_hydrated"] == 1 and telemetry["hydrated"] == 2
              and telemetry["attempted"] == 3 and telemetry["listed"] == 1, str(telemetry))

        # The authority, unchanged, still decides: the dated search-found thread names the record's
        # exact KB and build, so it is accepted for that record and no other.
        claims: dict = {}
        accepted, rejected = mw.evaluate_candidates(
            new_26h2, mw.record_target(new_26h2), [by_url[explorer]], "2026-12-08T00:00:00Z", claims)
        check("D8 the unchanged authority accepts the body-only report for its exact patch",
              len(accepted) == 1 and accepted[0]["matched_os_build"] == "26300.10075",
              str([r.get("exclusion_reason") for r in rejected]))
        accepted_old, _ = mw.evaluate_candidates(
            older, mw.record_target(older), [by_url[explorer]], "2026-12-08T00:00:00Z", claims)
        check("D9 and refuses it for a patch it does not name", accepted_old == [])

    # ---------------- E: method health ----------------
    print("\n[E] method health")

    def status(**telemetry) -> str:
        pool = mw.TechCommunityPool(candidates=[{"x": 1}], telemetry=telemetry, errors=[])
        return mw.techcommunity_method_status(pool, [{"counted": True}], [])

    check("E1 a search stage refused outright is partial, never success",
          status(attempted=20, hydration_errors=0, searched=1, search_errors=1) == "partial")
    check("E2 one refused search in forty is not degradation",
          status(attempted=20, hydration_errors=0, searched=40, search_errors=1) == "success")
    check("E3 no search stage at all leaves the existing statuses alone",
          status(attempted=20, hydration_errors=0) == "success")
    pool = mw.TechCommunityPool(candidates=[], telemetry={"attempted": 3, "hydration_errors": 0,
                                                          "searched": 2, "search_errors": 2}, errors=[])
    check("E4 nothing accepted plus a refused search stage is partial, not no_results",
          mw.techcommunity_method_status(pool, [], []) == "partial")

    # ---------------- F: registration ----------------
    print("\n[F] registration")
    entry = am.by_id("techcommunity_windows_site_search")
    check("F1 the stage is registered as a search-result scrape for candidate discovery",
          entry is not None and entry["method_family"] == "html_search_result_scrape"
          and entry["purpose"] == ["candidate_discovery"] and entry["status"] == "active")
    check("F2 it reports through the sitemap method, not a row of its own",
          am.TELEMETRY_PARENTS.get("techcommunity_windows_site_search") == "techcommunity_windows_sitemap"
          and "techcommunity_windows_site_search" not in am.HEALTH_REPORTING_METHODS)
    check("F3 the admitted spaces are exactly the six the sitemap stage walks",
          mw.TECHCOMMUNITY_SEARCH_BOARDS == {
              "windows11", "windows10space", "windowsinsiderprogram", "windows-servicing",
              "windowsosplatformdiscussions", "windows-deployment"}, str(sorted(mw.TECHCOMMUNITY_SEARCH_BOARDS)))

    check("Z no request reached the network", calls["urlopen"] == 0, str(calls))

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
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
