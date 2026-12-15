#!/usr/bin/env python3
"""Acrobat placeholder releases resolved from the installer file names on their own detail page.

Offline: a release detail page minimised to its installer tables (fixtures/acrobat_installer_listing),
synthetic variants of it, a synthetic release-notes index, a stubbed transport that counts (and refuses)
every request, and temporary scan state. Nothing is fetched.

  F  the fixture: both editions get the Windows and the macOS build the installer files name, one
     record per build and platform, from ONE detail request shared by Reader and Pro
  N  what is never read: builds outside installer tables (navigation, other tables), the "Install over"
     column, link targets, files for another build; a 4-digit placeholder stays refused
  A  exact association or refusal: two builds on one platform, an unknown extension, an extension that
     disagrees with its table, an edition the Product column and the file name disagree on, a name that
     carries a fitting build it cannot parse; MUI and non-MUI, 32-bit and 64-bit of ONE build are one
     build; an edition's own file never backs the other
  C  caption builds behave as before
  R  the rotation advances: answers from the older reader are re-read one per run, oldest first, each
     once, then wait their full interval; request bounds unchanged

Run with: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_installer_listing.py
"""
from __future__ import annotations

import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from adapters import adobe_acrobat as aa  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
P = "adobe-acrobat-pro"
R = "adobe-acrobat-reader"
NOW = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
INDEX = "https://www.adobe.com/devnet-docs/acrobatetk/tools/ReleaseNotesDC/index.html"
FOLDER = INDEX.rsplit("/", 1)[0] + "/"
TOKEN = "25.001.205xx"
PAGE = (Path(__file__).resolve().parent / "fixtures" / "acrobat_installer_listing" / "installer_tables.html").read_text(
    encoding="utf-8")
DETAIL = FOLDER + "continuous/dccontinuousjune2025qfe.html"


def check(label: str, fn) -> None:
    """``fn`` returns a bool; an exception is a FAIL, not a crash."""
    global _PASS, _FAIL
    try:
        ok = bool(fn())
        detail = ""
    except Exception:  # noqa: BLE001
        ok, detail = False, traceback.format_exc(limit=3)
    if ok:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


def li(text: str, href: str) -> str:
    return f'<li><p><a class="reference internal" href="{href}#anchor"><span>{text}</span></a></p></li>'


def index_html(rows: list[str]) -> str:
    return ("<html><body><h1>Acrobat Enterprise Release Notes</h1><h2>Continuous Track</h2><ul>"
            + "".join(rows) + "</ul></body></html>")


ROW = li(f"{TOKEN} Planned update, Jun 10, 2025", "continuous/dccontinuousjune2025qfe.html")
NORMAL = li("26.002.22031 Planned update, Oct 14, 2026", "continuous/dccontinuousoct2026qfe.html")


def source(pid: str, limit: object = 1) -> dict:
    ing = {"official_url": INDEX, "secondary_official_url": "https://helpx.adobe.com/security/products/acrobat.html",
           "applicability": [R, P], "request": {"timeout_seconds": 1, "retries": 2}}
    if limit is not None:
        ing["placeholder_detail_fetch_limit"] = limit
    return {"product_id": pid, "company_id": "adobe", "company": "Adobe", "software": "Adobe Acrobat",
            "ingestion": ing}


class Transport:
    """A stub fetch_text: serves registered pages, counts every request, raises for anything else."""

    def __init__(self, pages: dict[str, str]):
        self.pages, self.sent = pages, []

    def __call__(self, url, **kw):
        self.sent.append(url)
        if url not in self.pages:
            raise RuntimeError(f"HTTP 403 while fetching {url}")
        return type("Result", (), {"text": self.pages[url], "final_url": url})()


def run_fetch(pages: dict[str, str], *, pids=(P, R), scan=None):
    aa.reset_process_state()
    transport = Transport(pages)
    aa.fetch_text = transport
    out = {}
    for pid in pids:
        probe: dict = {}
        state = scan.setdefault(pid, {}) if scan is not None else None
        out[pid] = (aa.fetch(source(pid), 200, scan_state=state, probe=probe), probe)
    return out, transport


def versions(records) -> list[tuple[str, str]]:
    return [(r["version"], r["target_platform"]) for r in records]


def details(transport) -> list[str]:
    return [u for u in transport.sent if u != INDEX and u.startswith(FOLDER)]


def at(moment: datetime) -> None:
    aa._now = lambda: moment


def table(caption: str, rows: list[tuple[str, str, str]], head: tuple[str, ...] = ("Product", "Installer",
                                                                                     "Install over")) -> str:
    """A synthetic installer table: rows of (product, installer cell, install-over cell)."""
    th = "".join(f"<th><p>{h}</p></th>" for h in head)
    body = "".join(f"<tr><td><p>{p}</p></td><td><p>{i}</p></td><td><p>{o}</p></td></tr>" for p, i, o in rows)
    return f"<table><caption><span><strong>{caption}</strong></span></caption><thead><tr>{th}</tr></thead>" \
           f"<tbody>{body}</tbody></table>"


def page(*tables: str) -> str:
    return "<html><body><h1>Planned update</h1>" + "".join(tables) + "</body></html>"


WIN = ("Acrobat", "AcrobatDCUpd2500120531.msp", "DC base")
WIN_R = ("Reader", "AcroRdrDCUpd2500120531.msp", "DC base")
MAC = ("Acrobat", "AcrobatDCUpd2500120529.dmg", "DC base")
MAC_R = ("Reader", "AcroRdrDCUpd2500120529_MUI.dmg", "DC base")


def part_f() -> None:
    print("\n-- F. the fixture: one release, two exact patch identities, four records, one read --")
    expected = [("25.001.20531", "Windows"), ("25.001.20529", "macOS")]
    check("F1 the fixture names 25.001.20531 for Windows and 25.001.20529 for macOS, for either edition",
          lambda: all(aa.builds_from_detail(PAGE, TOKEN, pid) == (expected, "") for pid in (P, R, "")))
    check("F2 per edition and platform, every installer file of the fixture names the same build",
          lambda: aa.installer_file_builds(PAGE, TOKEN) == ({
              (P, "Windows"): {"25.001.20531"}, (R, "Windows"): {"25.001.20531"},
              (P, "macOS"): {"25.001.20529"}, (R, "macOS"): {"25.001.20529"}}, ""))

    def end_to_end():
        at(NOW)
        out, transport = run_fetch({INDEX: index_html([ROW]), DETAIL: PAGE})
        ok = True
        for pid in (P, R):
            records, probe = out[pid]
            ok &= versions(records) == expected
            ok &= all(r["published_at"] == "2025-06-10T00:00:00Z" and r["target_track"] == "Continuous"
                      for r in records)
            ok &= probe["listing_refusals"] == []
        return ok and details(transport) == [DETAIL] and len(transport.sent) == 2
    check("F3 the fetch returns those 2 records for Pro AND for Reader (4 records), with 1 detail request in total",
          end_to_end)

    def remembered():
        scan: dict = {}
        at(NOW)
        run_fetch({INDEX: index_html([ROW]), DETAIL: PAGE}, scan=scan)
        at(NOW + timedelta(days=40))
        out, transport = run_fetch({INDEX: index_html([ROW]), DETAIL: PAGE}, scan=scan)
        memo = scan[P][aa.PLACEHOLDER_MEMO_KEY][DETAIL]
        return (details(transport) == [] and versions(out[P][0]) == expected
                and memo["parser"] == aa.PLACEHOLDER_PARSER_VERSION and memo["builds"])
    check("F4 a resolved page is remembered with the reader's stamp and never read again", remembered)


def part_n() -> None:
    print("\n-- N. what is never read --")
    nav = ("<ul><li><a href='continuous/dccontinuousmay2025.html'>25.001.20521 Planned update, May 13, 2025</a></li>"
           "<li><a href='continuous/dccontinuousjune2025.html'>25.001.20566 Optional update</a></li></ul>")
    other = ("<table><caption>Release history</caption><thead><tr><th>Product</th><th>Installer</th></tr></thead>"
             "<tbody><tr><td>Acrobat</td><td>AcrobatDCUpd2500120566.msp</td></tr></tbody></table>")
    with_nav = PAGE.replace("<h2>Available installers</h2>", nav + other + "<h2>Available installers</h2>")
    check("N1 builds named in navigation links and in a table that is not an installer table (25.001.20521, "
          "25.001.20566) are never used",
          lambda: aa.builds_from_detail(with_nav, TOKEN, P) == ([("25.001.20531", "Windows"),
                                                                 ("25.001.20529", "macOS")], ""))
    check("N2 a 4-digit placeholder no 5-digit file can fit stays refused",
          lambda: aa.builds_from_detail(PAGE, "25.001.20xx", P) == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED))
    over = page(table("Windows installers (64-bit)", [WIN[:2] + ("AcrobatDCUpd2500120577.msp",)]),
                table("Macintosh installers", [MAC]))
    check("N3 a file name in the 'Install over' column is never read as this release's build",
          lambda: aa.builds_from_detail(over, TOKEN, P) == ([("25.001.20531", "Windows"),
                                                             ("25.001.20529", "macOS")], ""))
    linked = page(table("Windows installers", [("Acrobat", '<a href="https://x.example/AcrobatDCUpd2500120577.msp">'
                                                           'AcrobatDCUpd2500120531.msp</a>', "DC base")]))
    check("N4 a link target is never read: only the file name the cell shows counts",
          lambda: aa.builds_from_detail(linked, TOKEN, P) == ([("25.001.20531", "Windows")], ""))
    older = page(table("Windows installers", [WIN, ("Acrobat", "AcrobatDCUpd2500120421.msp", "DC base")]))
    check("N5 a file for a build that does not fit the placeholder (an older package) is ignored, not ambiguous",
          lambda: aa.builds_from_detail(older, TOKEN, P) == ([("25.001.20531", "Windows")], ""))
    prereq = page(table("Windows installers", [WIN, ("Acrobat", "vcredist2022.exe", "")]))
    check("N6 a prerequisite file with no fitting build is ignored",
          lambda: aa.builds_from_detail(prereq, TOKEN, P) == ([("25.001.20531", "Windows")], ""))
    no_col = page("<table><caption>Windows installers</caption><thead><tr><th>Product</th><th>Package</th></tr>"
                  "</thead><tbody><tr><td>Acrobat</td><td>AcrobatDCUpd2500120531.msp</td></tr></tbody></table>")
    check("N7 a table with no 'Installer' column names no build",
          lambda: aa.builds_from_detail(no_col, TOKEN, P) == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED))


def part_a() -> None:
    print("\n-- A. exact association, or refusal --")
    amb = aa.REFUSE_PLACEHOLDER_AMBIGUOUS
    two = page(table("Windows installers", [WIN, ("Acrobat", "AcrobatDCUpd2500120533.msp", "DC base")]))
    check("A1 two different builds on one platform are refused",
          lambda: aa.builds_from_detail(two, TOKEN, P) == ([], amb))
    across = page(table("Windows installers", [WIN]), table("Windows installers (64-bit)",
                                                            [("Reader", "AcroRdrDCx64Upd2500120533.msp", "DC base")]))
    check("A2 two builds on one platform across tables and editions are refused for both editions",
          lambda: aa.builds_from_detail(across, TOKEN, P) == ([], amb)
          and aa.builds_from_detail(across, TOKEN, R) == ([], amb))
    mui = page(table("Windows installers", [WIN_R, ("Reader", "AcroRdrDCUpd2500120531_MUI.msp", "DC base MUI"),
                                            ("Reader", "AcroRdrDCx64Upd2500120531_MUI.msp", "DC base MUI")]))
    check("A3 MUI and non-MUI, 32-bit and 64-bit installers of ONE build are one build",
          lambda: aa.builds_from_detail(mui, TOKEN, R) == ([("25.001.20531", "Windows")], ""))
    mixed = page(table("Windows installers", [WIN_R, ("Reader", "AcroRdrDCUpd2500120533_MUI.msp", "DC base MUI")]))
    check("A4 an MUI file naming a DIFFERENT build from its non-MUI twin is refused",
          lambda: aa.builds_from_detail(mixed, TOKEN, R) == ([], amb))
    unknown = page(table("Windows installers", [WIN, ("Acrobat", "AcrobatDCUpd2500120531.zip", "DC base")]))
    check("A5 a fitting file with an unknown extension leaves its platform unknown: refused",
          lambda: aa.builds_from_detail(unknown, TOKEN, P) == ([], amb))
    crossed = page(table("Windows installers", [("Acrobat", "AcrobatDCUpd2500120529.dmg", "DC base")]))
    check("A6 a macOS file in a Windows installer table is refused",
          lambda: aa.builds_from_detail(crossed, TOKEN, P) == ([], amb))
    conflict = page(table("Windows installers", [("Acrobat", "AcroRdrDCUpd2500120531.msp", "DC base")]))
    check("A7 a file whose name says Reader in a row whose Product says Acrobat is refused",
          lambda: aa.builds_from_detail(conflict, TOKEN, P) == ([], amb)
          and aa.builds_from_detail(conflict, TOKEN, R) == ([], amb))
    reader_mac = page(table("Windows installers", [WIN, WIN_R]), table("Macintosh installers", [MAC_R]))
    check("A8 a platform only the Reader files name backs no Acrobat Pro record",
          lambda: aa.builds_from_detail(reader_mac, TOKEN, P) == ([("25.001.20531", "Windows")], "")
          and aa.builds_from_detail(reader_mac, TOKEN, R) == ([("25.001.20531", "Windows"),
                                                               ("25.001.20529", "macOS")], ""))
    pro_only = page(table("Windows installers", [WIN]))
    check("A9 a page with only Acrobat Pro files resolves nothing for Reader",
          lambda: aa.builds_from_detail(pro_only, TOKEN, R) == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED))
    bare = page(table("Windows installers", [("", "Setup2500120531.msp", "DC base")]))
    check("A10 a file whose edition nothing states backs neither edition",
          lambda: aa.builds_from_detail(bare, TOKEN, P) == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED)
          and aa.builds_from_detail(bare, TOKEN, R) == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED))
    bare_two = page(table("Windows installers", [WIN, ("", "Setup2500120533.msp", "DC base")]))
    check("A11 ... but it still counts as a second build on its platform",
          lambda: aa.builds_from_detail(bare_two, TOKEN, P) == ([], amb))
    same = page(table("Windows installers", [("Acrobat", "AcrobatDCUpd2500120531.msp", "DC base")]),
                table("Macintosh installers", [("Acrobat", "AcrobatDCUpd2500120531.dmg", "DC base")]))
    check("A12 the same build on both platforms is one release ('Windows, macOS')",
          lambda: aa.builds_from_detail(same, TOKEN, P) == ([("25.001.20531", "Windows, macOS")], ""))
    cap_vs_file = ("<table><caption><span><strong>Windows installers (64-bit)</strong> (25.001.20531)</span>"
                   "</caption></table>" + table("Windows installers", [("Acrobat", "AcrobatDCUpd2500120533.msp", "")]))
    check("A13 a caption build and a file build that differ on one platform are refused",
          lambda: aa.builds_from_detail(page(cap_vs_file), TOKEN, P) == ([], amb))
    separated = page(table("Windows installers", [WIN, ("Acrobat", "AcrobatDC_2500120533.msp", "DC base")]))
    check("A14 a file whose fitting build sits after a separator the name shape does not parse refuses the "
          "release instead of being skipped",
          lambda: aa.builds_from_detail(separated, TOKEN, P) == ([], amb)
          and aa.installer_file_builds(separated, TOKEN) == ({}, amb))
    trailing = page(table("Macintosh installers", [MAC, ("Acrobat", "AcrobatDC2500120527x64.dmg", "DC base")]))
    check("A15 ... and so does a file whose fitting build is followed by text the name shape does not allow",
          lambda: aa.builds_from_detail(trailing, TOKEN, P) == ([], amb))


def part_c() -> None:
    print("\n-- C. caption builds as before --")
    caps = ("<table><caption><span><strong>Windows installers (64-bit)</strong> (26.002.21996)</span></caption></table>"
            "<table><caption><span><strong>Macintosh installers</strong> (26.002.22008)</span></caption></table>")
    check("C1 caption builds still resolve, for either edition and with no edition",
          lambda: all(aa.builds_from_detail(page(caps), "26.002.2xxxx", pid)
                      == ([("26.002.21996", "Windows"), ("26.002.22008", "macOS")], "") for pid in (P, R, "")))
    check("C2 a caption build stands for both editions even when only one edition's files are listed",
          lambda: aa.builds_from_detail(page(caps + table("Windows installers", [("Reader",
                                                                                   "AcroRdrDCUpd2600221996.msp", "")])),
                                        "26.002.2xxxx", P)
          == ([("26.002.21996", "Windows"), ("26.002.22008", "macOS")], ""))
    check("C3 a page with neither captions nor installer files names no build",
          lambda: aa.builds_from_detail("<html><h1>no installers</h1></html>", TOKEN, P)
          == ([], aa.REFUSE_PLACEHOLDER_UNRESOLVED))


def part_r() -> None:
    print("\n-- R. the rotation advances --")
    stale = NOW - timedelta(days=5)
    names = [f"continuous/dcpage{i:02d}.html" for i in range(18)]
    urls = [FOLDER + n for n in names]
    tokens = [f"24.{i:03d}.2xxxx" for i in range(18)]
    rows = [li(f"{t} Planned update, Jan {i + 1:02d}, 2025", n) for i, (t, n) in enumerate(zip(tokens, names))]
    no_build = "<html><h1>no installers yet</h1></html>"
    pages = {INDEX: index_html([NORMAL] + rows), **{u: no_build for u in urls}}

    def seeded() -> dict:
        # 18 answers left by the older reader: no stamp, read on different days (index order is not age order).
        memo = {}
        for i, (u, t) in enumerate(zip(urls, tokens)):
            age = (i * 7) % 18
            memo[u] = {"token": t, "builds": [], "reason": aa.REFUSE_PLACEHOLDER_UNRESOLVED,
                       "read_at": (stale - timedelta(hours=age)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        return {P: {aa.PLACEHOLDER_MEMO_KEY: dict(memo)}, R: {aa.PLACEHOLDER_MEMO_KEY: {k: dict(v) for k, v in memo.items()}}}

    def advance():
        scan = seeded()
        order = sorted(urls, key=lambda u: scan[P][aa.PLACEHOLDER_MEMO_KEY][u]["read_at"])
        read = []
        for run in range(20):
            at(NOW + timedelta(hours=6 * run))
            _out, transport = run_fetch(pages, scan=scan)
            read.append(details(transport))
        flat = [u for one in read for u in one]
        return (all(len(one) <= 1 for one in read) and flat == order and read[18] == [] and read[19] == []
                and all(scan[pid][aa.PLACEHOLDER_MEMO_KEY][u].get("parser") == aa.PLACEHOLDER_PARSER_VERSION
                        for pid in (P, R) for u in urls))
    check("R1 18 answers from the older reader are re-read one per run, oldest first, each exactly once, then "
          "the runs send only the index", advance)

    def waits():
        scan = seeded()
        first = min(urls, key=lambda u: scan[P][aa.PLACEHOLDER_MEMO_KEY][u]["read_at"])
        at(NOW)
        run_fetch(pages, scan=scan)
        entry = scan[P][aa.PLACEHOLDER_MEMO_KEY][first]
        return (entry["read_at"] == NOW.strftime("%Y-%m-%dT%H:%M:%SZ") and entry["parser"] == aa.PLACEHOLDER_PARSER_VERSION
                and not aa._memo_expired(entry, NOW + timedelta(days=aa.PLACEHOLDER_REREAD_DAYS - 1))
                and aa._memo_expired(entry, NOW + timedelta(days=aa.PLACEHOLDER_REREAD_DAYS + 1)))
    check("R2 a re-read answer carries the current stamp and a new read time, and waits its full 14 days", waits)

    def due_rules():
        unstamped = {"token": TOKEN, "builds": [], "reason": aa.REFUSE_PLACEHOLDER_UNRESOLVED,
                     "read_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}
        stamped = dict(unstamped, parser=aa.PLACEHOLDER_PARSER_VERSION)
        failed = {"token": TOKEN, "builds": [], "reason": aa.REFUSE_PLACEHOLDER_FETCH_FAILED,
                  "read_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}
        resolved = {"token": TOKEN, "builds": [["25.001.20531", "Windows"]], "read_at": "2020-01-01T00:00:00Z"}
        return (aa._memo_expired(unstamped, NOW) and not aa._memo_expired(stamped, NOW)
                and not aa._memo_expired(failed, NOW + timedelta(days=1))
                and aa._memo_expired(failed, NOW + timedelta(days=aa.PLACEHOLDER_FETCH_RETRY_DAYS + 1))
                and not aa._memo_expired(resolved, NOW))
    check("R3 an unstamped no-build answer is due at once; a stamped one is not; a failed request keeps its 7-day "
          "back-off; a resolved page never expires", due_rules)

    def unread_first():
        scan = seeded()
        fresh = li("26.003.2xxxx Planned update, Dec 01, 2026", "continuous/dcnew.html")
        more = dict(pages, **{INDEX: index_html([NORMAL, fresh] + rows), FOLDER + "continuous/dcnew.html": no_build})
        at(NOW)
        _out, transport = run_fetch(more, scan=scan)
        return details(transport) == [FOLDER + "continuous/dcnew.html"]
    check("R4 an unread placeholder is still read before any re-read", unread_first)

    def bounded():
        scan = seeded()
        at(NOW)
        _out, transport = run_fetch(pages, scan=scan)
        return len(details(transport)) == 1 and len(transport.sent) == 2
    check("R5 the re-reads stay inside the one detail request per run (index + 1 detail, both editions)", bounded)


def run() -> int:
    saved_fetch, saved_now = aa.fetch_text, getattr(aa, "_now", None)
    print("=" * 60)
    print("Acrobat placeholder releases from installer file names")
    print("=" * 60)
    try:
        for part in (part_f, part_n, part_a, part_c, part_r):
            part()
    finally:
        aa.fetch_text = saved_fetch
        if saved_now is not None:
            aa._now = saved_now
        aa.reset_process_state()
    print()
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed: " + "; ".join(_ERRORS))
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(run())
