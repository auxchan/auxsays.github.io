#!/usr/bin/env python3
"""Release Health rows beyond the display cap, the caution listing, and the missing-release detector.

Offline only: a canned 7-row status page (6 displayed rows plus 1 the display cap cuts) goes through the real adapter
enrichment (fetch replaced by a fake), the real record writer (a temporary directory) and the real page explanation.

What it pins:
- The display stays 6 bullets plus the "...and 1 more" marker; MAX_ROLLUP_BULLETS and MAX_SUMMARY_CHARS are unchanged.
- The cut row is stored beside the body as identifiers only (state, originating build/KB, resolving KB/build): none of
  its title or description reaches any stored field.
- The explicit completeness flag, not the display marker, decides whether the roll-up is complete: a record written
  before the identifiers were kept (marker, no flag) still reads as cut short and prints no remedy line.
- With the flag, the remedy line the cut row used to block is printed.
- Two active issues that began in one build are named once; the count still counts both.
- The detector flags a resolving KB with no record on the line's own branch, and nothing else.
"""
from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from adapters import microsoft_release_health as mrh  # noqa: E402
from lib import evidence_overview, patch_decision as pd, release_health_gaps as gaps  # noqa: E402
from lib import write_update_record as wur  # noqa: E402
from lib.production_sources import source_of  # noqa: E402
import assess_coverage  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: object = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}\n        {detail}")
        _ERRORS.append(label)


STATUS_URL_TEMPLATE = "https://learn.microsoft.com/en-us/windows/release-health/status-windows-11-{version_slug}"
URL = "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information"
# The cut row's own words: none of them may reach a stored field.
HIDDEN_TITLE = "Zebra printers might print blank labels"
HIDDEN_DESC = "This issue affects label printers that use an older spooler component."
ROWS = [
    ("Task Manager might show the wrong CPU speed Some devices report the base frequency.",
     "OS Build 26100.10248 KB5135566 2026-12-09", "Confirmed", "2026-12-11 18:10 PT"),
    ("An update might fail with error 0x800f081f This occurs only on some devices.",
     "OS Build 26100.10248 KB5135566 2026-12-09", "Investigating", "2026-12-11 17:50 PT"),
    ("Devices with an old driver might not start Affected devices might restart repeatedly.",
     "OS Build 26100.9974 KB5132061 2026-11-11", "Resolved KB5135566", "2026-12-08 14:33 PT"),
    ("SQL Server linked server connections might remain open Connections can accumulate.",
     "OS Build 26100.9711 KB5127648 2026-10-14", "Resolved KB5135566", "2026-12-08 10:16 PT"),
    ("Emoji panel GIFs might be unavailable Some users cannot insert GIFs.",
     "N/A", "Resolved KB5095093", "2026-06-30 10:55 PT"),
    ("USB audio devices might stop working This affects USB Audio Class 1.0 devices.",
     "OS Build 26100.9445 KB5124008 2026-09-09", "Resolved KB5129195", "2026-11-10 09:00 PT"),
    (f"{HIDDEN_TITLE} {HIDDEN_DESC}",
     "OS Build 26100.9457 KB5129195 2026-09-14", "Resolved KB5132061", "2026-11-12 11:00 PT"),
]


def status_html(rows) -> str:
    body = "".join(f"<tr><td>{s}</td><td>{o}</td><td>{st}</td><td>{u}</td></tr>" for s, o, st, u in rows)
    return ("<html><body><h2>Known issues</h2><table><tr><th>Summary</th><th>Originating update</th>"
            f"<th>Status</th><th>Last updated</th></tr>{body}</table></body></html>")


def source() -> dict:
    return {"company_id": "microsoft", "product_id": "microsoft-windows-11", "company": "Microsoft",
            "software": "Windows 11", "public_category": "Operating Systems",
            "ingestion": {"official_url": "https://learn.microsoft.com/en-us/windows/release-health/",
                          "secondary_official_url": URL, "parser_profile": "windows_release_health",
                          "known_issues_capture": True, "status_url_template": STATUS_URL_TEMPLATE}}


class _Result:
    def __init__(self, text: str, url: str) -> None:
        self.text, self.final_url, self.url, self.status = text, url, url, 200


def enrich(rows) -> dict:
    """One 24H2 record (26100.10251), enriched by the real adapter from a canned status page."""
    rec = mrh._record(source(), URL, "24H2", "26100.10251", "KB5140000", "2026-12-09T00:00:00Z",
                      update_type="2026-12 D")
    original = mrh.fetch_text
    mrh.fetch_text = lambda url, *a, **k: _Result(status_html(rows), url)
    try:
        mrh._enrich_records_with_status(source(), [rec], {})
    finally:
        mrh.fetch_text = original
    return rec


def read_front(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text[3:text.index("\n---", 3)]) or {}


def page(build: str, kb: str, date: str) -> dict:
    return {"product_id": "microsoft-windows-11", "update_source_name": "Microsoft", "update_version": "24H2",
            "target_build": build, "target_kb": kb,
            "update_published_at": f"{date}T00:00:00Z",
            "permalink": f"/updates/microsoft/microsoft-windows-11/24h2/{build}/"}


LINE = [page("26100.9445", "KB5124008", "2026-09-09"), page("26100.9457", "KB5129195", "2026-09-14"),
        page("26100.9711", "KB5127648", "2026-10-14"), page("26100.9974", "KB5132061", "2026-11-11"),
        page("26100.10248", "KB5135566", "2026-12-09")]


def do_lines(record: dict, status: dict | None) -> list[str]:
    expl = pd.explanation(dict(record), line_status=status)
    for slot in expl["slots"]:
        if slot["label"] == "What you can do":
            return [line["text"] for line in slot["lines"] if line.get("basis")]
    return []


def run() -> int:
    print("Display cap and stored identifiers")
    check("the display cap and the summary length are unchanged (6 bullets, 220 characters)",
          mrh.MAX_ROLLUP_BULLETS == 6 and mrh.MAX_SUMMARY_CHARS == 220)
    rec = enrich(ROWS)
    bullets = [l for l in rec["body"].splitlines() if l.startswith("- ")]
    check("the body still displays 6 rows plus the '...and 1 more' marker",
          len(bullets) == 7 and bullets[-1].startswith("- …and 1 more known issue"), bullets[-1:])
    check("the cut row is stored as identifiers only, with the completeness flag",
          rec.get(mrh.ROWS_BEYOND_FIELD) == [{"state": "resolved", "originating_build": "26100.9457",
                                               "originating_kb": "KB5129195", "resolving_kb": "KB5132061",
                                               "resolving_build": ""}]
          and rec.get(mrh.LIST_COMPLETE_FIELD) is True, rec.get(mrh.ROWS_BEYOND_FIELD))
    check("no word of the cut row's title or description is in the record",
          HIDDEN_TITLE not in repr(rec) and HIDDEN_DESC not in repr(rec) and "Zebra" not in repr(rec))
    six = enrich(ROWS[:6])
    check("a roll-up that fits the cap stores an empty identifier list (nothing cut)",
          six.get(mrh.ROWS_BEYOND_FIELD) == [] and six.get(mrh.LIST_COMPLETE_FIELD) is True
          and "more known issue" not in six["body"])
    held = enrich(ROWS[:6] + [(ROWS[6][0] + " Safeguard ID: 56789012", *ROWS[6][1:])])
    check("a cut row carrying a safeguard hold makes the list NOT complete (a hold is not a stored identifier)",
          held.get(mrh.LIST_COMPLETE_FIELD) is False and "56789012" not in repr(held.get(mrh.ROWS_BEYOND_FIELD)))

    print("Writer round trip")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        path, status = wur.write_record(out, dict(rec))
        front = read_front(path)
        check("create stores the identifier rows and the flag beside the unchanged body",
              status == "created" and front.get("official_issue_list_complete") is True
              and front.get("official_issue_rows_beyond_display") == rec[mrh.ROWS_BEYOND_FIELD]
              and front.get("official_patch_notes_body", "").count("- …and 1 more") == 1, (status, front.keys()))
        check("no stored field carries the cut row's words", HIDDEN_TITLE not in path.read_text(encoding="utf-8")
              and "Zebra" not in path.read_text(encoding="utf-8"))
        bare = enrich(ROWS[:6])
        wur.write_record(out, dict(bare))
        front2 = read_front(path)
        check("a refresh whose roll-up cuts nothing removes both fields",
              "official_issue_rows_beyond_display" not in front2 and "official_issue_list_complete" not in front2)
        wur.write_record(out, dict(rec))
        same_body = {k: v for k, v in rec.items() if k not in (mrh.ROWS_BEYOND_FIELD, mrh.LIST_COMPLETE_FIELD)}
        wur.write_record(out, same_body)
        front3 = read_front(path)
        check("a refresh that supplies no rows while the stored body still carries the roll-up leaves the rows "
              "untouched",
              front3.get("official_issue_rows_beyond_display") == rec[mrh.ROWS_BEYOND_FIELD]
              and front3.get("official_issue_list_complete") is True, front3.keys())
        superseded = mrh._record(source(), URL, "24H2", "26100.10251", "KB5140000", "2026-12-09T00:00:00Z",
                                 update_type="2026-12 D")
        wur.write_record(out, dict(superseded))
        front4 = read_front(path)
        check("a record refreshed without its roll-up (no longer the line's newest) drops the rows and the flag with "
              "the body that cut them",
              "more known issue" not in str(front4.get("official_patch_notes_body"))
              and "official_issue_rows_beyond_display" not in front4
              and "official_issue_list_complete" not in front4
              and front4.get("official_active_issue_count") == rec["official_active_issue_count"], front4.keys())
        check("the stored rows are kept only beside a body whose marker counts exactly those rows",
              wur._body_cuts_rows(rec["body"], rec[mrh.ROWS_BEYOND_FIELD])
              and not wur._body_cuts_rows(rec["body"], rec[mrh.ROWS_BEYOND_FIELD] * 2)
              and not wur._body_cuts_rows(rec["body"].replace("Microsoft Release Health status (official) for ",
                                                              "Status for "), rec[mrh.ROWS_BEYOND_FIELD])
              and not wur._body_cuts_rows(superseded.get("body"), rec[mrh.ROWS_BEYOND_FIELD]))
        with tempfile.TemporaryDirectory() as tmp2:
            fresh = Path(tmp2)
            p6, _ = wur.write_record(fresh, dict(six))
            check("a record whose roll-up fits the cap never gains the keys",
                  "official_issue_rows_beyond_display" not in read_front(p6)
                  and "official_issue_list_complete" not in read_front(p6))

    print("Update type stated from the source row")
    plain = mrh._records_from_release_history(source(), URL, (
        "<table><tr><th>Version</th><th>Servicing option</th><th>Latest revision date</th><th>Latest build</th></tr>"
        "<tr><td>26H2</td><td>General Availability Channel</td><td>2026-09-29</td><td>26300.9457</td></tr></table>"
        "<table><tr><th>Servicing option</th><th>Update type</th><th>Availability date</th><th>Build</th>"
        "<th>KB article</th></tr>"
        "<tr><td>General Availability Channel</td><td></td><td>2026-09-29</td><td>26300.9457</td><td></td></tr>"
        "<tr><td>General Availability Channel</td><td>2026-09 D</td><td>2026-09-29</td><td>26300.9550</td>"
        "<td>KB5124010</td></tr></table>"), "", 0)
    types = {r["target_build"]: (r["target_kb"], r["update_type"]) for r in plain}
    check("a row naming neither a KB nor a type says the source states none; a sibling row's KB is never borrowed",
          types.get("26300.9457") == ("", mrh.UPDATE_TYPE_NOT_STATED)
          and types.get("26300.9550") == ("KB5124010", "2026-09 D"), types)
    check("that value is not read as a malformed release type",
          pd.release_type_problem({"product_id": pd.WINDOWS, "update_type": mrh.UPDATE_TYPE_NOT_STATED}) == "")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        r0 = next(r for r in plain if r["target_build"] == "26300.9457")
        path, _ = wur.write_record(out, dict(r0, update_type=""))
        before = read_front(path).get("update_type")
        wur.write_record(out, dict(r0))
        after = read_front(path).get("update_type")
        wur.write_record(out, dict(r0, update_type="2026-09 B"))
        later = read_front(path).get("update_type")
        check("the writer default is replaced by the stated value once, and a stated value is never rewritten",
              (before, after, later) == ("official-source", mrh.UPDATE_TYPE_NOT_STATED, mrh.UPDATE_TYPE_NOT_STATED),
              (before, after, later))

    print("Parser: the flag, not the marker, decides completeness")
    stored = {"product_id": "microsoft-windows-11", "update_source_name": "Microsoft", "update_version": "24H2",
              "target_build": "26100.10251", "target_kb": "KB5140000", "update_published_at": "2026-12-10T00:00:00Z",
              "permalink": "/updates/microsoft/microsoft-windows-11/24h2/26100.10251/",
              "official_body_last_checked": "2026-12-12T00:00:00Z", "official_patch_notes_body": rec["body"],
              mrh.ROWS_BEYOND_FIELD: rec[mrh.ROWS_BEYOND_FIELD], mrh.LIST_COMPLETE_FIELD: True}
    old = {k: v for k, v in stored.items() if k not in (mrh.ROWS_BEYOND_FIELD, mrh.LIST_COMPLETE_FIELD)}
    kb_builds = {r["target_kb"]: {r["target_build"]} for r in LINE}
    st_new = pd.release_health_line_status(dict(stored), kb_builds)
    st_old = pd.release_health_line_status(dict(old), kb_builds)
    check("with the flag: 7 rows, complete, the cut row placed by identifiers (resolved by KB5132061 = 26100.9974)",
          st_new and len(st_new["issues"]) == 7 and st_new["rows_complete"] and st_new["origins_complete"]
          and st_new["issues"][6]["resolved_build"] == "26100.9974"
          and HIDDEN_TITLE not in st_new["issues"][6]["statement"], st_new and st_new["issues"][6])
    check("without the flag (a record written before): 6 rows, cut short, as today",
          st_old and len(st_old["issues"]) == 6 and not st_old["rows_complete"] and not st_old["origins_complete"])
    for label, bad in (("the flag is not exactly True", dict(stored, **{mrh.LIST_COMPLETE_FIELD: "true"})),
                       ("the row count disagrees with the marker",
                        dict(stored, **{mrh.ROWS_BEYOND_FIELD: rec[mrh.ROWS_BEYOND_FIELD] * 2})),
                       ("a row has a malformed build",
                        dict(stored, **{mrh.ROWS_BEYOND_FIELD: [dict(rec[mrh.ROWS_BEYOND_FIELD][0],
                                                                      originating_build="26100.x")]})),
                       ("the rows disagree with the header's resolved count",
                        dict(stored, **{mrh.ROWS_BEYOND_FIELD: [dict(rec[mrh.ROWS_BEYOND_FIELD][0], state="active",
                                                                      resolving_kb="")]}))):
        st_bad = pd.release_health_line_status(dict(bad), kb_builds)
        check(f"fails closed (cut short, 6 rows) when {label}",
              st_bad and len(st_bad["issues"]) == 6 and not st_bad["origins_complete"], st_bad and st_bad["issues"][-1:])
    good_row = rec[mrh.ROWS_BEYOND_FIELD][0]
    for label, row in (("a resolving KB is malformed", dict(good_row, resolving_kb="KB51")),
                       ("an active row names a resolving KB", dict(good_row, state="active")),
                       ("a row names a build without its KB", dict(good_row, originating_kb=""))):
        check(f"the stored rows are refused when {label}",
              pd.rows_beyond_display(dict(stored, **{mrh.ROWS_BEYOND_FIELD: [row]}), 1) is None,
              pd.rows_beyond_display(dict(stored, **{mrh.ROWS_BEYOND_FIELD: [row]}), 1))
    check("the well-formed stored row is read",
          pd.rows_beyond_display(dict(stored), 1) is not None)
    ap_new = pd.known_issue_applicability(st_new, stored)
    ap_old = pd.known_issue_applicability(st_old, old)
    check("no issue is left 'unlisted' once the cut row is stored (1 before)",
          ap_new["unlisted"] == 0 and ap_old["unlisted"] == 1, (ap_new["unlisted"], ap_old["unlisted"]))

    print("Remedy line and caution listing")
    p9974 = LINE[3]
    new_do, old_do = do_lines(p9974, st_new), do_lines(p9974, st_old)
    check("the remedy lines the cut row blocked are printed once the list is complete (0 -> 2 on 26100.9974)",
          len(old_do) == 0 and len(new_do) == 2
          and all("resolved by KB5135566 (Build 26100.10248)" in t and t.startswith("Microsoft marks") for t in new_do),
          (old_do, new_do))
    check("two active issues that began in one build: named once, still counted as 2",
          new_do and "lists 2 active known issues" in new_do[0]
          and new_do[0].count("Build 26100.10248 (KB5135566)") == 1
          and "Build 26100.10248 (KB5135566) and Build 26100.10248 (KB5135566)" not in new_do[0], new_do)
    caution = pd.remedy_caution(st_new, "26100.10248", "KB5135566", "Microsoft")
    check("the caution re-derived from the line's citations is the same sentence (guard agreement)",
          caution and caution in new_do[0], caution)
    origins = pd.line_origins(st_new, "26100.9711")
    check("the newer-release caution names the build once too",
          origins == "Build 26100.10248 (KB5135566, after this build)", origins)
    check("named_once keeps order and distinct items", pd.named_once(["A", "B", "A", "C"]) == "A, B and C"
          and pd.named_once(["A", "A"]) == "A" and pd.named_once([]) == "")
    p9457 = LINE[1]
    check("the cut row's own page (26100.9457) gains its remedy line from identifiers alone",
          any("began in Build 26100.9457 (this build) as resolved by KB5132061 (Build 26100.9974)" in t
              for t in do_lines(p9457, st_new)) and not do_lines(p9457, st_old), do_lines(p9457, st_new))

    def cited_fields(record: dict, status: dict) -> set[str]:
        expl = pd.explanation(dict(record), line_status=status)
        return {line.get("cites", {}).get("field") for slot in expl["slots"] for line in slot["lines"]
                if line.get("basis") == pd.BASIS_LINE_STATUS and "began in" in line["text"]}
    check("a line built from a cut row cites the stored identifiers, a displayed row cites the body",
          cited_fields(p9457, st_new) == {mrh.ROWS_BEYOND_FIELD}
          and cited_fields(p9974, st_new) == {"official_patch_notes_body"},
          (cited_fields(p9457, st_new), cited_fields(p9974, st_new)))

    print("Missing-release detector (telemetry only)")
    newest = dict(stored)
    records = LINE + [newest]
    check("every resolving KB has a record on the line: nothing flagged", gaps.missing_resolving_releases(records) == [])
    no_fix = [r for r in records if r["target_kb"] != "KB5132061"]
    found = gaps.missing_resolving_releases(no_fix)
    check("a resolving KB with no record on the line is flagged once, with the line and the roll-up it came from",
          [(f["update_version"], f["branch"], f["kb"]) for f in found] == [("24H2", "26100", "KB5132061")]
          and found[0]["named_by"] == newest["permalink"], found)
    sibling = dict(LINE[3], update_version="25H2", target_build="26200.9974",
                   permalink="/updates/microsoft/microsoft-windows-11/25h2/26200.9974/")
    found_sib = gaps.missing_resolving_releases(no_fix + [sibling])
    check("a sibling line's record does not answer for this line (keyed on the line's own branch)",
          [f["kb"] for f in found_sib] == ["KB5132061"], found_sib)
    # 26100.9711's row began at/after the line's oldest record (26100.9445) and its fix (KB5135566) is held, so only a
    # check of ORIGINATING KBs could flag the missing KB5127648.
    only_origin = [r for r in records if r["target_kb"] != "KB5127648"]
    check("an originating KB with no record is never flagged (only resolving KBs are checked)",
          gaps.missing_resolving_releases(only_origin) == [], gaps.missing_resolving_releases(only_origin))
    # Without 26100.9445, 26100.9457 and 26100.9974 the line's oldest record is 26100.9711: the rows that began at 9445
    # (fixed by KB5129195) and 9457 (fixed by KB5132061) predate it, and neither fix is held.
    late = [r for r in records if r["target_build"] not in ("26100.9445", "26100.9457", "26100.9974")]
    check("a fix for a row that began before the line's oldest record is an older gap: not flagged",
          gaps.missing_resolving_releases(late) == [], gaps.missing_resolving_releases(late))
    early = late + [LINE[0]]
    check("the same rows are flagged once the line's oldest record is older than where they began",
          sorted(f["kb"] for f in gaps.missing_resolving_releases(early)) == ["KB5129195", "KB5132061"],
          gaps.missing_resolving_releases(early))
    check("an older gap is not a finding: the row with no originating build (resolved by KB5095093, no record) and "
          "rows that began before the line's oldest record are never flagged",
          "KB5095093" not in repr(gaps.missing_resolving_releases(records))
          and gaps.missing_resolving_releases([r for r in records if r["target_build"] != "26100.9445"]
                                              + [dict(LINE[0], target_kb="")]) == [])
    report = assess_coverage.assess(now=assess_coverage.official.parse_instant("2026-12-15T00:00:00Z"),
                                    records={}, last_accepted={}, backfill=[], backfill_executor=True,
                                    signals={}, release_gaps=found)
    flag = [f for f in report["flags"] if f["code"] == gaps.FLAG_CODE]
    check("the coverage assessment reports it as its own flag, naming the KB",
          len(flag) == 1 and flag[0]["versions"] == ["KB5132061"]
          and report["flag_counts"].get(gaps.FLAG_CODE) == 1, flag)
    quiet = assess_coverage.assess(now=assess_coverage.official.parse_instant("2026-12-15T00:00:00Z"),
                                   records={}, last_accepted={}, backfill=[], backfill_executor=True, signals={})
    check("a caller that injects its own records gets no gaps read from disk",
          quiet["flag_counts"].get(gaps.FLAG_CODE) == 0)
    src = source_of("lib/release_health_gaps.py")
    check("the detector imports no fetch and writes nothing",
          "fetch" not in src.split('"""', 2)[2] and "write" not in src.split('"""', 2)[2].replace("written", ""))
    check("the line read is the one every page uses (evidence_overview.line_statuses)",
          "evidence_overview.line_statuses(" in src and hasattr(evidence_overview, "line_statuses"))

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
