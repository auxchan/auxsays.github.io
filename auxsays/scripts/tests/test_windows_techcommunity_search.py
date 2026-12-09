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
    E  method health           a refused search stage is `partial`; one isolated refusal is not; a
                               search failure never sets `blocked_reason` and never makes `blocked`
    F  registration            a STAGED sub-step of the sitemap method, rights recorded unresolved
    G  search-hit role rules   a body-only identity that is the fix, not installed, paired with
                               another build or KB, or under a title about another update, is
                               refused -- for a search hit only; the same text from the sitemap counts
    H  the switch              off by default: no search, no record read, the pre-stage health note

Offline and deterministic: every network entry point is replaced, and urllib's own urlopen is a
tripwire that fails the suite if anything reaches it.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_windows_techcommunity_search.py
"""
from __future__ import annotations

import os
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


# ---- G: the search-hit role rules ------------------------------------------------------------------
#
# Each fixture is written for this suite, in the SHAPE of a measured thread or a probe; none is
# copied from a real thread. Every one is evaluated twice: as a sitemap row (no tag) it must COUNT,
# which proves the refusal comes from the search-hit rule and not from the rest of the authority, and
# as a search hit it must be refused with the named reason.
ROLE_CASES = [
    # (label, title, body, record key, expected search-hit reason or None)
    ("G1 thread 4577767 shape: a KB match beside the build the author says they run (another build, same train)",
     "Reset this PC fails with error 0x80246007",
     "Since the last update Reset this PC fails with error 0x80246007. I am on Windows 11 26H2 "
     "(Build 26300.9974 / KB5132057).",
     "new", "search_hit_states_other_identity"),
    ("G2 thread 4577767 shape, the other record: a build match paired in its clause with another KB",
     "Reset this PC fails with error 0x80246007",
     "Since the last update Reset this PC fails with error 0x80246007. I am on Windows 11 26H2 "
     "(Build 26300.9974 / KB5132057).",
     "prior", "search_hit_states_other_identity"),
    ("G3 the record's KB named as what FIXED a problem on another update",
     "Printer stopped printing",
     "My printer stopped printing after KB5132061 on Windows 11 26H2. Installing the preview "
     "KB5132057 fixed the printer problem.",
     "new", "search_hit_identity_named_as_fix"),
    ("G4 a hoped-for fix: the record's KB as the remedy the author is waiting for",
     "File Explorer crashes",
     "File Explorer crashes since KB5132061 on Windows 11 26H2. I hope KB5132057 will fix it.",
     "new", "search_hit_identity_named_as_fix"),
    ("G5 the author says the record's update is not installed",
     "Printer stopped working",
     "My printer stopped printing after the November update on Windows 11 26H2. I haven&apos;t "
     "installed KB5132057 yet.",
     "new", "search_hit_identity_not_installed"),
    ("G6 thread 4554065 shape: counted by an installed-list KB while the title blames two other KBs",
     "File History stopped logging after KB5101111 / KB5102222",
     "Since the recent updates File History does not update its last backup time. System: Windows 11 "
     "26H2 (Build 26300.10075). Recent updates installed: KB5132057, KB5101111, KB5102222.",
     "new", "search_hit_title_names_other_update"),
]
KEEP_CASES = [
    ("G7 a clean body-only report keeps counting (thread 4576079 shape)",
     "Task Manager shows the wrong CPU frequency",
     "Task Manager no longer shows the right CPU frequency. I only noticed this since the preview "
     "update KB5132057. I am running Windows 11 26H2 (26300.10075).",
     "new"),
    ("G8 an administrator's report about machines they manage keeps counting (thread 4561075 shape)",
     "Desktop settings reset on our laptops",
     "Since the update our company laptops lose their desktop background at every restart. The affected "
     "PCs have build 26300.10075 installed.",
     "new"),
    ("G9 a colleague's PC keeps counting: a machine in the author's own environment, "
     "not relayed speech",
     "Crash after the update",
     "My colleague's PC crashes after KB5132057 on 26H2 build 26300.10075, mine is fine.",
     "new"),
    ("G10 an install failure stated in the first person is not 'not installed'",
     "Update keeps failing",
     "I haven't installed KB5132057 successfully on Windows 11 26H2, it fails to install with 0x800f0922.",
     "new"),
    ("G11 the record's own build paired with its own KB is not 'another identity'",
     "Start menu blank",
     "After updating to Build 26300.10075 (KB5132057) the Start menu opens empty on Windows 11 26H2.",
     "new"),
    ("G12 remedy words about the record's own update, with no other update named, keep counting",
     "Games stutter after the update",
     "Since KB5132057 on Windows 11 26H2 my games stutter, and reinstalling KB5132057 did not fix "
     "anything.",
     "new"),
]


def _role_rules() -> None:
    print("\n[G] search-hit role rules: refused as a search hit, counted as a sitemap row")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        records = {
            "new": write_record(d, "n", version="26H2", kb="KB5132057", build="26300.10075",
                                released="2026-11-11"),
            "prior": write_record(d, "p", version="26H2", kb="KB5132061", build="26300.9974",
                                  released="2026-11-10"),
        }

        def decide(title: str, body: str, key: str, tagged: bool, n: int) -> tuple[bool, str]:
            candidate = {"source_url": f"{BASE}/discussions/windows11/case-{n}/{4590000 + n}",
                         "report_title": title, "report_text": body, "source_date": "2026-11-29",
                         "source_type": mw.TECHCOMMUNITY_SOURCE_TYPE,
                         "source_name": mw.TECHCOMMUNITY_SOURCE_NAME}
            if tagged:
                candidate["found_by"] = mw.SEARCH_FOUND
            record = records[key]
            accepted, rejected = mw.evaluate_candidates(
                record, mw.record_target(record), [candidate], "2026-12-08T00:00:00Z", {})
            row = (accepted or rejected)[0]
            return bool(row["counted"]), str(row.get("exclusion_reason") or "")

        n = 0
        for label, title, body, key, reason in ROLE_CASES:
            n += 1
            as_sitemap = decide(title, body, key, False, n)
            as_search = decide(title, body, key, True, n)
            check(label, as_sitemap == (True, "") and as_search == (False, reason),
                  f"sitemap={as_sitemap} search={as_search}")
        for label, title, body, key in KEEP_CASES:
            n += 1
            as_search = decide(title, body, key, True, n)
            check(label, as_search == (True, ""), f"search={as_search}")


# ---- H: the switch -----------------------------------------------------------------------------------

def _switch() -> None:
    print("\n[H] the stage is switched off unless the flag is exactly 'true'")
    env = mw.TECHCOMMUNITY_SEARCH_ENABLE_ENV
    check("H1 only the exact string 'true' turns it on",
          mw.techcommunity_search_enabled({env: " TRUE "})
          and not any(mw.techcommunity_search_enabled(v) for v in (
              {}, {env: ""}, {env: "1"}, {env: "yes"}, {env: "on"}, {env: "false"})))
    sitemap_url = f"{BASE}/discussions/windows11/kb5132057-taskbar-icons-missing/4579990"
    searched: list[str] = []
    record_reads: list[object] = []
    saved = (tc.enumerate_sitemaps, tc.search_threads, tc.fetch, tc._pace, mw.generated_records)
    saved_env = os.environ.pop(env, None)
    try:
        tc.enumerate_sitemaps = lambda *a, **k: [{"source_url": sitemap_url, "date": "2026-11-20"}]
        tc.search_threads = lambda term: searched.append(term) or []
        tc.fetch = lambda url: SITEMAP_THREAD
        tc._pace = lambda: None
        mw.generated_records = lambda *a, **k: record_reads.append(a) or []
        ctx = CollectorContext(write=False, since="2026-10-24", max_pages=1, target_versions={"26H2"})
        candidates, telemetry = mw.collect_techcommunity_candidates(ctx, [])
    finally:
        (tc.enumerate_sitemaps, tc.search_threads, tc.fetch, tc._pace, mw.generated_records) = saved
        if saved_env is not None:
            os.environ[env] = saved_env
    check("H2 off: no search request and no record read for terms",
          searched == [] and record_reads == [] and telemetry["search_enabled"] is False
          and telemetry["searched"] == 0, f"{searched} {record_reads} {telemetry}")
    check("H3 off: the sitemap stage still runs", [c["source_url"] for c in candidates] == [sitemap_url])
    with tempfile.TemporaryDirectory() as tmp:
        record = write_record(Path(tmp), "h", version="26H2", kb="KB5132057", build="26300.10075",
                              released="2026-11-11")
        pool = mw.TechCommunityPool(candidates=candidates, telemetry=telemetry, errors=[])
        notes = mw.techcommunity_health(record, "2026-12-08T00:00:00Z", pool, [], [])["notes"]
    pre_stage = ("The pool is enumerated once per run and offered to every record; the unchanged Windows "
                 "authority decides which patch each thread belongs to. Discovery admits only threads whose "
                 "URL slug already carries a KB or OS build, so a thread naming its patch only in the body "
                 "is out of reach of this method.")
    check("H4 off: the health note is the one the method wrote before the stage existed",
          notes.endswith(pre_stage) and "search" not in notes.lower(), notes[-200:])
    workflows = (_REPO / ".github" / "workflows")
    flagged = sorted(p.name for p in workflows.glob("*.yml") if env in p.read_text(encoding="utf-8"))
    check("H5 no workflow sets the flag: turning it on is a reviewed change", flagged == [], str(flagged))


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
    check("A7 a real empty result page reads as no threads",
          tc.search_page_threads("<div>No results found</div>") == [])
    for label, page in (("a challenge page (no links, no empty notice)", "<html>Checking your browser</html>"),
                        # Real result pages carry an empty-result template even when they have
                        # results (measured on all 12), so the stated count must decide alone.
                        ("a stated positive count with no parseable link",
                         "<h2>12 Results</h2><a href='/x'><template>No results found</template>")):
        try:
            tc.search_page_threads(page)
            raised = ""
        except tc.TechCommunityError as exc:
            raised = exc.reason
        check(f"A8 {label} is unparseable_search_page, never 'no results'",
              raised == tc.UNPARSEABLE_SEARCH_PAGE, raised)
    check("A9 a page with links is read whatever else it says",
          len(tc.search_page_threads("<h2>2 Results</h2>" + SEARCH_PAGE)) == 4)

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

            for reason in ("rate_limited", tc.UNPARSEABLE_SEARCH_PAGE):
                asked.clear()

                def stop(term, reason=reason):
                    asked.append(term)
                    raise tc.TechCommunityError(reason, status=429 if reason == "rate_limited" else None)
                tc.search_threads = stop
                errors = []
                rows, counters = mw.techcommunity_search_rows(["KB1", "KB2", "KB3"], set(), errors)
                check(f"C9 {reason} stops the stage after ONE request",
                      asked == ["KB1"] and counters["search_errors"] == 1
                      and errors == [{"source_url": f"{BASE}/search?q=KB1", "reason": reason}],
                      f"{asked} {counters} {errors}")

            class Budget:
                def __init__(self, live: int) -> None:
                    self.live = live

                def collector_finalize_expired(self) -> bool:
                    self.live -= 1
                    return self.live < 0
            asked.clear()
            tc.search_threads = lambda term: asked.append(term) or []
            real_budget = mw.rb.get_run_budget
            budget = Budget(2)
            mw.rb.get_run_budget = lambda: budget
            try:
                rows, counters = mw.techcommunity_search_rows(["KB1", "KB2", "KB3", "KB4"], set(), [])
            finally:
                mw.rb.get_run_budget = real_budget
            check("C10 a run budget that expires mid-stage stops the searches there",
                  asked == ["KB1", "KB2"] and counters["searched"] == 2, f"{asked} {counters}")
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
            os.environ[mw.TECHCOMMUNITY_SEARCH_ENABLE_ENV] = "true"
            candidates, telemetry = mw.collect_techcommunity_candidates(ctx, errors)
            first_record_calls, first_fetched = list(record_calls), list(fetched)

            # The same pool with every search refused: the failure stays out of the pool's errors.
            tc.search_threads = refuse
            fetched_before = len(fetched)
            refused_errors: list[dict] = []
            refused_candidates, refused_telemetry = mw.collect_techcommunity_candidates(ctx, refused_errors)
            fetched_refused = fetched[fetched_before:]
        finally:
            (tc.enumerate_sitemaps, tc.search_threads, tc.fetch, tc._pace, mw.generated_records) = saved
            os.environ.pop(mw.TECHCOMMUNITY_SEARCH_ENABLE_ENV, None)
        check("D1 records are read once per pool, with the run's version filter",
              first_record_calls == [{"26H2"}], str(first_record_calls))
        check("D2 one search per term of the in-window record", searched == ["KB5132057", "26300.10075"],
              str(searched))
        check("D3 every thread is hydrated once, sitemap rows first",
              first_fetched == [sitemap_url, explorer, start_url], str(first_fetched))
        by_url = {c["source_url"]: c for c in candidates}
        check("D4 a search-found thread with no post date is refused",
              start_url not in by_url and telemetry["search_undated"] == 1, f"{list(by_url)} {telemetry}")
        check("D5 a search-found thread dates from its opening post",
              by_url.get(explorer, {}).get("source_date") == "2026-11-15", str(by_url.get(explorer)))
        check("D6 a thread both stages found keeps the sitemap row and its own post date",
              by_url.get(sitemap_url, {}).get("source_date") == "2026-11-14", str(by_url.get(sitemap_url)))
        check("D7 telemetry reports the stage",
              telemetry["search_enabled"] is True and telemetry["search_terms"] == 2 and telemetry["searched"] == 2 and telemetry["search_new"] == 2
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
        check("D10 a search-found candidate says so; a sitemap one does not",
              by_url[explorer].get("found_by") == mw.SEARCH_FOUND and "found_by" not in by_url[sitemap_url])
        check("D11 the stored row carries no trace of the discovery tag",
              "found_by" not in accepted[0], str(sorted(accepted[0])))
        check("D12 a refused search stage leaves the pool's errors empty and the sitemap rows intact",
              refused_errors == [] and fetched_refused == [sitemap_url]
              and [c["source_url"] for c in refused_candidates] == [sitemap_url]
              and refused_telemetry["search_errors"] == 1
              and refused_telemetry["search_refusals"] == "http_403_error",
              f"{refused_errors} {fetched_refused} {refused_telemetry}")
        refused_pool = mw.TechCommunityPool(candidates=refused_candidates, telemetry=refused_telemetry,
                                            errors=refused_errors)
        sitemap_accepted, sitemap_rejected = mw.evaluate_candidates(
            new_26h2, mw.record_target(new_26h2), refused_candidates, "2026-12-08T00:00:00Z", {})
        health = mw.techcommunity_health(new_26h2, "2026-12-08T00:00:00Z", refused_pool,
                                         sitemap_accepted, sitemap_rejected)
        check("D13 a refused search never writes a blocked_reason on a record whose sitemap walk worked",
              health["blocked_reason"] == "" and health["status"] == "partial"
              and "Searches failed: 1 (http_403_error)" in health["notes"],
              f"{health['status']} {health['blocked_reason']!r}")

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
    every = mw.TechCommunityPool(candidates=[], telemetry={"attempted": 0, "hydration_errors": 0,
                                                           "searched": 40, "search_errors": 40}, errors=[])
    check("E5 every search refused, nothing listed: partial, never blocked",
          mw.techcommunity_method_status(every, [], []) == "partial")

    # ---------------- F: registration ----------------
    print("\n[F] registration")
    entry = am.by_id("techcommunity_windows_site_search")
    check("F1 the stage is registered as a search-result scrape for candidate discovery",
          entry is not None and entry["method_family"] == "html_search_result_scrape"
          and entry["purpose"] == ["candidate_discovery"] and entry["status"] == "staged")
    check("F1b its rights are recorded unresolved, so automation can never re-probe or reopen it",
          entry is not None and entry.get("rights_status") == "unresolved"
          and "owner" in str(entry.get("rights_note") or "")
          and am.reprobe_refusal("techcommunity_windows_site_search") == "rights_status_unresolved")
    check("F2 it reports through the sitemap method, not a row of its own",
          am.TELEMETRY_PARENTS.get("techcommunity_windows_site_search") == "techcommunity_windows_sitemap"
          and "techcommunity_windows_site_search" not in am.HEALTH_REPORTING_METHODS)
    check("F3 the admitted spaces are exactly the six the sitemap stage walks",
          mw.TECHCOMMUNITY_SEARCH_BOARDS == {
              "windows11", "windows10space", "windowsinsiderprogram", "windows-servicing",
              "windowsosplatformdiscussions", "windows-deployment"}, str(sorted(mw.TECHCOMMUNITY_SEARCH_BOARDS)))

    _role_rules()
    _switch()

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
