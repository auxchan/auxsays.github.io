"""A vendor known issue is stated for a build only when it applies to that build.

Windows Release Health is published per VERSION (25H2), so one roll-up lists issues that began before, at or after any
page's build, on its build line or another, and issues already resolved. One authority classifies each issue for a
build (lib/patch_decision.issue_applicability, known_issue_applicability); every surface that states a Release Health
issue for a page reads it: "What breaks", the Vendor Known Issues card (evidence_overview.vendor_card), the
assessment's vendor line and WAIT basis (vendor_known_issue), the newer-release note's flag, and the feed / home
badges (_includes/vendor-issue-counts.html).

WHAT IS PINNED:
  [A] the classification, on deterministic fixtures: introduced after this build, dated by the SIBLING branch's
      build (24H2 26100 / 25H2 26200, 22H2 22621 / 23H2 22631: same KB, same revision -> placed by revision, never
      dropped), on a branch that cannot be placed (undetermined, never dropped), resolved at or before this build,
      unknown introducing build, unknown resolving build, a span (historical), active.
  [E] the explanation block states only the issues that apply, never one introduced later as this build's; an
      undecidable issue is stated only as "applicability not established"; a historical one only as resolved.
  [V] the assessment's vendor line (build-scoped wording, resolved and undetermined issues stated) and the
      newer-release flag AND its caution read the authority, never a record's frozen official_known_issues_present /
      official_active_issue_count.
  [R] the shipped feed/home include, the card include and the product page's card, rendered with the liquid gem
      (in-suite template mutants); every feed, home and My Patch Stack badge statement reads the include
      (statement-level: no frozen counter is read in those templates).
  [L] this tree: every Windows page's card (active, resolved, safeguard, undetermined) equals an independent
      re-derivation from its line's roll-up, and at least one compared count is non-zero (cannot pass on an all-zero
      tree); a synthetic active issue injected at each line's newest build reaches that build and none older.

Needs ruby + the liquid gem (CI has both); without them the render checks FAIL rather than skip.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_known_issue_applicability.py
"""
from __future__ import annotations

import copy
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
sys.path.insert(0, str(_SCRIPTS))
sys.path.insert(0, str(_SCRIPTS / "tests"))

from lib import evidence_overview as eo  # noqa: E402
from lib import patch_decision as pd  # noqa: E402
from lib import verdict_projection as vp  # noqa: E402
from test_official_notes_known_issue import CARD_CALL, SITE, render_many  # noqa: E402

WIN = pd.WINDOWS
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
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"\n        {str(detail)[:700]}" if detail else ""))


def section(title: str) -> None:
    print(f"\n{title}")


# --------------------------------------------------------------------------- fixtures

def rollup(active=(), resolved=(), version="25H2"):
    """The adapter's roll-up shape: `active` [(build, kb)], `resolved` [(build, kb, resolving kb)]."""
    head = (f"Microsoft Release Health status (official) for Windows 11 {version}: {len(active)} active known "
            f"issue(s), {len(resolved)} resolved, 0 safeguard hold(s). Source: official Microsoft Windows "
            "release-health status page. This is vendor-published operational status, not user reports.")
    rows = [f"- Active: Issue {i} might happen Something happens. — status Confirmed; originating OS Build {b} {kb}; "
            "last updated 2026-12-02 19:18 PT." for i, (b, kb) in enumerate(active)]
    rows += [f"- Resolved: Old issue {i} might happen Something happened. — status Resolved {by}; originating OS "
             f"Build {b} {kb}; last updated 2026-11-10 10:27 PT; resolved by {by}." for i, (b, kb, by)
             in enumerate(resolved)]
    return "\n".join([head] + rows)


def win(build, kb, date, *, version="25H2", body="", **extra):
    r = {"update_entry": True, "product_id": WIN, "update_product": "Windows 11", "update_version": version,
         "target_build": build, "target_kb": kb, "update_published_at": date, "update_status": "current",
         "permalink": f"/updates/microsoft/microsoft-windows-11/{version.lower()}/{build}/",
         "update_source_name": "Microsoft", "update_type": "2026-11 D",
         "official_patch_notes_source_url": "https://learn.microsoft.com/en-us/windows/release-health/"
                                            "windows11-release-information",
         "official_patch_notes_body": f"Windows 11 {version} cumulative update.\n\n{body}".strip()}
    if body:
        r["official_body_last_checked"] = "2026-12-03T09:00:11Z"
    r.update(extra)
    return r


# The review-time shape: an older build (26200.100, like 26200.8117) and a newer one whose roll-up lists an active
# issue that began at 26200.300 (like 26200.9818), plus every other class.
ROLL = rollup(active=[("26200.300", "KB5000300"), ("26200.050", "KB5000050"), ("26100.300", "KB5000301")],
              resolved=[("26200.050", "KB5000051", "KB5000200"), ("26200.020", "KB5000020", "KB5000090"),
                        ("26200.060", "KB5000060", "KB5009999")])


def line():
    return [win("26200.090", "KB5000090", "2026-09-01T00:00:00Z", official_known_issues_present=True,
                official_active_issue_count=4),
            win("26200.100", "KB5000100", "2026-10-01T00:00:00Z", official_known_issues_present=True,
                official_active_issue_count=2),
            win("26200.200", "KB5000200", "2026-11-01T00:00:00Z"),
            win("26200.300", "KB5000300", "2026-12-01T00:00:00Z", body=ROLL)]


def project(records):
    return eo.project(records, {}, {}, (), {"schema_version": 1, "label_withheld_products": [], "assessments": []},
                      (), lifecycle=())["pages"]


def texts(row, slot=None):
    return [ln["text"] for s in (row.get("explanation") or {}).get("slots") or []
            if slot is None or s["label"] == slot for ln in s["lines"]]


def status_for(records):
    return eo.line_statuses({WIN: eo.product_payload(records)})[(WIN, "25H2", "26200")]


def status_for_line(records, version, branch):
    return eo.line_statuses({WIN: eo.product_payload(records)})[(WIN, version, branch)]


def counted(n):
    """`n` counted, publishable rows as the store holds them (test_contextual_assessment's own row builder)."""
    from test_contextual_assessment import vrow  # noqa: PLC0415
    return [vrow(i, pid=WIN, version="25H2") for i in range(1, n + 1)]


def run() -> int:
    section("[A] the classification")
    st = status_for(line())
    by_build = {(i["build"], i["kb"]): i for i in st["issues"]}

    def cls(build, kb, page):
        return pd.issue_applicability(by_build[(build, kb)], page)
    check("A1 an ACTIVE issue introduced AFTER the page's build never applies to it (introduced_later); at or after "
          "its build it is active",
          cls("26200.300", "KB5000300", "26200.100") == pd.KI_INTRODUCED_LATER
          and cls("26200.300", "KB5000300", "26200.300") == pd.KI_ACTIVE
          and cls("26200.050", "KB5000050", "26200.100") == pd.KI_ACTIVE)
    sib_resolved = {"state": "resolved", "build": "22621.7582", "kb": "KB5122880", "resolved_by": "KB5131087",
                    "resolved_build": "22631.7711"}
    check("A2 an issue the version's status dates by the SIBLING branch's build (24H2 26100 in a 25H2 roll-up, 22H2 "
          "22621 in a 23H2 roll-up: same KB, same revision) is placed by its revision on the page's line: active at "
          "and after it, introduced later before it, a span when resolved later -- never dropped",
          cls("26100.300", "KB5000301", "26200.300") == pd.KI_ACTIVE
          and cls("26100.300", "KB5000301", "26200.400") == pd.KI_ACTIVE
          and cls("26100.300", "KB5000301", "26200.100") == pd.KI_INTRODUCED_LATER
          and pd.issue_applicability({"state": "active", "build": "22621.300", "kb": "KB1"}, "22631.300") == pd.KI_ACTIVE
          and pd.issue_applicability(sib_resolved, "22631.7582") == pd.KI_HISTORICAL
          and pd.issue_applicability(sib_resolved, "22631.7711") == pd.KI_RESOLVED_BEFORE
          and pd.issue_applicability(dict(sib_resolved, build="22631.7582"), "22621.7652") == pd.KI_HISTORICAL)
    check("A2b an issue on a branch that is neither the page's nor its sibling's is UNDETERMINED (stated as "
          "applicability not established), never dropped and never active",
          pd.issue_applicability({"state": "active", "build": "22631.300", "kb": "KB1"}, "26200.300")
          == pd.KI_UNDETERMINED
          and pd.issue_applicability({"state": "active", "build": "26300.5", "kb": "KB1"}, "26200.300")
          == pd.KI_UNDETERMINED
          and pd.issue_applicability({"state": "resolved", "build": "26300.5", "kb": "KB1", "resolved_by": "KB2",
                                      "resolved_build": "26200.9"}, "26200.300") == pd.KI_UNDETERMINED
          and not hasattr(pd, "KI_OTHER_LINE"))
    check("A3 a resolved issue resolved AT or BEFORE the page's build never applies; one resolved by a LATER build "
          "is historical (it applied, now resolved)",
          cls("26200.050", "KB5000051", "26200.200") == pd.KI_RESOLVED_BEFORE
          and cls("26200.050", "KB5000051", "26200.300") == pd.KI_RESOLVED_BEFORE
          and cls("26200.050", "KB5000051", "26200.100") == pd.KI_HISTORICAL
          and cls("26200.020", "KB5000020", "26200.090") == pd.KI_RESOLVED_BEFORE)
    check("A4 FAIL CLOSED: an unknown introducing build, an unreadable page build or state, or an issue that began "
          "earlier whose resolving build is unknown is undetermined -- never active, never historical",
          pd.issue_applicability({"state": "active", "build": "", "kb": ""}, "26200.100") == pd.KI_UNDETERMINED
          and pd.issue_applicability({"state": "active", "build": "26200.1", "kb": "KB1"}, "") == pd.KI_UNDETERMINED
          and pd.issue_applicability({"state": "mitigated", "build": "26200.1"}, "26200.9") == pd.KI_UNDETERMINED
          and cls("26200.060", "KB5000060", "26200.100") == pd.KI_UNDETERMINED
          and pd.issue_applicability({"state": "resolved", "build": "26200.100", "kb": "KB1", "resolved_by": "KB2",
                                      "resolved_build": "26200.100"}, "26200.100") == pd.KI_UNDETERMINED)
    page100 = line()[1]
    app = pd.known_issue_applicability(st, page100)
    check("A5 known_issue_applicability splits the roll-up for one build and does not trust its caller's keying "
          "(another version's or another branch's roll-up -> None)",
          [(i["build"]) for i in app["active"]] == ["26200.050"]
          and [s["issue"]["build"] for s in app["historical"]] == ["26200.050"]
          and [i["build"] for i in app["undetermined"]] == ["26200.060"]
          and sorted(i["build"] for i in app["not_applicable"]) == ["26100.300", "26200.020", "26200.300"]
          and [i["build"] for i in pd.known_issue_applicability(st, line()[3])["active"]]
          == ["26200.300", "26200.050", "26100.300"]
          and pd.known_issue_applicability(st, dict(page100, update_version="24H2")) is None
          and pd.known_issue_applicability(st, dict(page100, target_build="26100.100")) is None, app)
    # A cut-short roll-up as the adapter writes it: the header counts every issue, the rows stop short of it.
    cut_body = rollup(active=[("26200.050", "KB5000050")]).replace("1 active known issue(s)", "3 active known issue(s)")
    cut_body += "\n- …and 2 more known issue(s) on the official status page."
    cut_rec = win("26200.100", "KB5000100", "2026-12-01T00:00:00Z", body=cut_body)
    cut_counts = pd.build_issue_counts(cut_rec)
    check("A6 a cut-short roll-up: the issues it counted but did not list are counted as applicability not "
          "established for the build (never as applying, never dropped), in the counts the card, the badges and the "
          "assessment read",
          cut_counts == {"line": "25H2", "active": 1, "historical": 0, "undetermined": 2, "safeguard": 0}
          and pd.vendor_issue_scope(cut_rec) == cut_counts, cut_counts)

    section("[E] the explanation block")
    pages = project(line())
    p100 = pages["microsoft-windows-11|25H2|26200.100"]
    p300 = pages["microsoft-windows-11|25H2|26200.300"]
    what100 = texts(p100, "What breaks")
    check("E1 the older build's 'What breaks' never states the issue that began at a later build: it lists only the "
          "active issue that began at or before it, placed by build",
          what100[0] == ("Microsoft's release-health status for Windows 11 25H2, checked Dec 3, 2026, lists 1 active "
                         "known issue that began at or before this build: Build 26200.050 (KB5000050, before this "
                         "build).")
          and not [t for t in texts(p100) if "26200.300 (KB5000300" in t or "26100.300" in t], what100)
    check("E2 the build where it began states it as this build's, the sibling-dated one included (placed by revision)",
          texts(p300, "What breaks")[0].startswith("Microsoft's release-health status for Windows 11 25H2, checked "
                                                   "Dec 3, 2026, lists 3 active known issues that began at or before "
                                                   "this build: Build 26200.300 (KB5000300, this build), Build "
                                                   "26200.050 (KB5000050, before this build) and Build 26100.300 "
                                                   "(KB5000301, this build)."), texts(p300))
    # The review reproduction: a 25H2 roll-up whose rows all name 24H2 (26100) builds; the page's own KB introduced one.
    sib = [win("26200.9445", "KB5124008", "2026-09-08T00:00:00Z"),
           win("26200.9457", "KB5124100", "2026-09-14T00:00:00Z", body=rollup(
               active=[("26100.9445", "KB5124008"), ("26100.9457", "KB5124100")],
               resolved=[("26100.9300", "KB5123000", "KB5124100")]))]
    sp = project(sib)
    s45, s57 = sp["microsoft-windows-11|25H2|26200.9445"], sp["microsoft-windows-11|25H2|26200.9457"]
    check("E6 the review case: an ACTIVE issue Microsoft dates by the 24H2 build of this page's own KB is stated on "
          "this 25H2 build (active 1, card 1) and both on the newer build; a resolved sibling-dated span is stated as "
          "resolved; nothing is called 'no active known issue'",
          texts(s45, "What breaks")[0].endswith("lists 1 active known issue that began at or before this build: Build "
                                                "26100.9445 (KB5124008, this build).")
          and s45.get("vendor_card", {}).get("active") == 1 and s45["vendor_card"].get("resolved") == 1
          and s57.get("vendor_card", {}).get("active") == 2 and s57["vendor_card"].get("resolved") == 0
          and pd.vendor_known_issue(sib[0], status_for_line(sib, "25H2", "26200")) is True
          and not [t for r in (s45, s57) for t in texts(r) if "no active known issue" in t],
          (texts(s45), s45.get("vendor_card"), s57.get("vendor_card")))
    caution = pd.remedy_caution(status_for_line(sib, "25H2", "26200"), "26200.9500", "KB5125000", "Microsoft")
    check("E7 a remedy line pointing to a later update names the sibling-dated active issues it would install into "
          "(not dropped from the caution, not refused as another line)",
          isinstance(caution, str) and "Build 26100.9445 (KB5124008)" in caution
          and "Build 26100.9457 (KB5124100)" in caution, caution)
    check("E3 a historical issue appears only labelled resolved; an undecidable one only as 'applicability not "
          "established'",
          any(t.startswith("Microsoft's release-health status also lists a resolved known issue that began in Build "
                           "26200.050") for t in what100)
          and what100[-1] == ("Microsoft also lists a known issue for Windows 11 25H2 whose applicability to this "
                              "build is not established."), what100)
    only_later = line()
    only_later[3]["official_patch_notes_body"] = "Windows 11 25H2 cumulative update.\n\n" + rollup(
        active=[("26200.300", "KB5000300")])
    p = project(only_later)["microsoft-windows-11|25H2|26200.100"]
    check("E4 the review case (the only active issue began after this build): 'no active known issue that began at "
          "or before this build', and the card counts 0 active",
          texts(p, "What breaks") == ["Microsoft's release-health status for Windows 11 25H2, checked Dec 3, 2026, "
                                      "lists no active known issue that began at or before this build."]
          and p.get("vendor_card", {}).get("active") == 0 and not pd.explanation_problems(p["explanation"], []),
          (texts(p), p.get("vendor_card")))
    check("E5 every explanation built here passes the guard QA runs",
          all(not pd.explanation_problems(r["explanation"], []) for r in pages.values() if "explanation" in r))

    section("[V] the assessment's vendor line and the newer-release flag")
    old = line()[0]
    check("V1 a superseded record's frozen official_known_issues_present: true is never read: no roll-up of its "
          "own and none handed in -> no vendor known issue",
          pd.vendor_known_issue(old) is False and pd.vendor_known_issue(dict(old, official_active_issue_count=9))
          is False)
    check("V2 with its line's roll-up, a record is flagged exactly when an ACTIVE issue applies to its build "
          "(26200.040 predates every active issue on its line; 26200.100 has one)",
          pd.vendor_known_issue(dict(old, target_build="26200.040"), st) is False
          and pd.vendor_known_issue(page100, st) is True
          and pd.vendor_known_issue(line()[3]) is True)
    check("V3 release notes that declare a known issue (non-Windows) still flag, and a non-Windows record's "
          "official_known_issues_present is still read",
          pd.vendor_known_issue({"product_id": "obs-studio", "official_notes_known_issue": "declared"})
          and pd.vendor_known_issue({"product_id": "x", "official_known_issues_present": True}))
    rows4 = [eo.newer_row(old, t, {}, 0, st) for t in (line()[1], dict(line()[0], target_build="26200.040"),
                                                          line()[2], line()[3])]
    check("V4 the newer-release note's flag AND its caution read the same authority with the same roll-up: a newer "
          "build that is not its line's newest but has an applicable active issue gets the known-issue caution, one "
          "with none gets 'newer is not necessarily safer'",
          [r["known_issue"] for r in rows4] == [True, False, True, True]
          and all((r["caution"] != eo.NEWER_NOT_SAFER and r["caution"] != "") == r["known_issue"] for r in rows4)
          and rows4[1]["caution"] == eo.NEWER_NOT_SAFER
          and pd.known_issue_caution(line()[1], "26200.090", st, "25H2") == rows4[0]["caution"],
          [(r["known_issue"], r["caution"][:60]) for r in rows4])
    a_scope = {"line": "26H2", "active": 0, "historical": 2, "undetermined": 1, "safeguard": 0}
    w26 = win("26300.9974", "KB5132061", "2026-11-11T00:00:00Z", version="26H2")

    def assessment(scope, known=False):
        return pd.Assessment(reports=41, unique_urls=41, independent=41, limits=(), result="WAIT", scope="",
                             basis=pd.BASIS_VOLUME, confirmed=0, corroborated=0, vendor_known_issue=known,
                             vendor_scope=scope)
    line5 = pd.vendor_issue_line(assessment(a_scope), w26)
    check("V5 the assessment's 'Vendor known issues' line on a Windows build states what the version's status lists "
          "for THIS build (the review case 26300.9974: none active, 2 resolved that applied, 1 not established) and "
          "never 'for this version' or 'no record of a vendor-documented known issue'",
          line5 == ("Microsoft's release-health status for Windows 11 26H2 lists no active known issue that began at "
                    "or before this build. It lists 2 known issues that applied to this build and have since been "
                    "resolved. It also lists a known issue for Windows 11 26H2 whose applicability to this build is "
                    "not established.")
          and pd.vendor_issue_line(assessment(dict(a_scope, active=1, historical=0, undetermined=0), True), w26)
          == ("Microsoft's release-health status for Windows 11 26H2 lists 1 active known issue that began at or "
              "before this build.")
          and pd.vendor_issue_line(assessment(None), w26) == pd.ASSESS_VENDOR_BUILD_UNREAD.format(vendor="Microsoft")
          and pd.vendor_issue_line(assessment(None), {"product_id": "obs-studio"}) == pd.ASSESS_VENDOR_NONE, line5)
    d100 = pd.decide(page100, counted_rows=counted(pd.ASSESSMENT_MIN_REPORTS), line_status=st).assessment
    d040 = pd.decide(dict(old, target_build="26200.040"), counted_rows=counted(pd.ASSESSMENT_MIN_REPORTS),
                     line_status=st).assessment
    vline = {ln["label"]: ln["text"] for ln in pd.assessment_lines(d100, page100)}.get("Vendor known issues", "")
    check("V6 end to end: decide() carries the build's counts from the SAME authority as its flag and the card "
          "(build_issue_counts), so the vendor line and the WAIT basis agree with 'What breaks'",
          d100.vendor_scope == pd.build_issue_counts(page100, st) and d100.vendor_known_issue is True
          and d100.basis == pd.BASIS_VENDOR_ISSUE_AND_VOLUME and vline.startswith(
              "Microsoft's release-health status for Windows 11 25H2 lists 1 active known issue that began at or "
              "before this build.") and "applicability to this build is not established" in vline
          and d040.vendor_known_issue is False and d040.basis == pd.BASIS_VOLUME
          and "for this version" not in vline, (d100.vendor_scope, d100.basis, vline))

    section("[R] the shipped includes, rendered")
    item_tpl = "{% include vendor-issue-counts.html item=page %}{{ vic_active }}|{{ vic_safeguard }}"
    key = "microsoft-windows-11|25H2|26200.100"
    frozen = {"product_id": WIN, "update_version": "25H2", "target_build": "26200.100",
              "official_active_issue_count": 2, "official_safeguard_hold_count": 1}
    other = {"product_id": "elgato-camera-hub", "official_active_issue_count": 2, "official_safeguard_hold_count": 0}
    site = copy.deepcopy(SITE)
    site["data"]["evidence_overview_projection"] = {"pages": {key: {"vendor_card": {
        "active": 0, "resolved": 0, "safeguard": 0, "undetermined": 0, "checked": "Dec 3, 2026", "scope": "build"}}}}
    site_one = copy.deepcopy(site)
    site_one["data"]["evidence_overview_projection"]["pages"][key]["vendor_card"].update(active=1, safeguard=1)
    inc = str(_AUX / "_includes")
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td)
        for f in (_AUX / "_includes").iterdir():
            if f.is_file():
                shutil.copy(f, mut / f.name)
        src = (_AUX / "_includes" / "vendor-issue-counts.html").read_text(encoding="utf-8")
        (mut / "vendor-issue-counts.html").write_text(src.replace("vic_item.product_id == 'microsoft-windows-11'",
                                                                  "false"), encoding="utf-8")
        card_inc = (_AUX / "_includes" / "aux-vendor-known-issues.html").read_text(encoding="utf-8")
        mut_card = Path(td, "card")
        mut_card.mkdir()
        for f in (_AUX / "_includes").iterdir():
            if f.is_file():
                shutil.copy(f, mut_card / f.name)
        (mut_card / "aux-vendor-known-issues.html").write_text(
            card_inc.replace("{%- if include.build_scope == true -%}{%- assign vki_build = true -%}{%- endif -%}", ""),
            encoding="utf-8")
        mut_und = Path(td, "und")
        mut_und.mkdir()
        for f in (_AUX / "_includes").iterdir():
            if f.is_file():
                shutil.copy(f, mut_und / f.name)
        (mut_und / "aux-vendor-known-issues.html").write_text(
            card_inc.replace("{% elsif vki_has_data and vki_build and vki_undetermined > 0 %}", "{% elsif false %}")
            .replace("{% if vki_undetermined > 0 %}No active vendor-known issue is established", "{% if false %}No active "
                     "vendor-known issue is established"), encoding="utf-8")
        card_page = dict(frozen, official_known_issues_present=True, update_source_url="https://example.test/rh")
        site_und = copy.deepcopy(site)
        site_und["data"]["evidence_overview_projection"]["pages"][key]["vendor_card"].update(undetermined=1)
        cases = [{"template": item_tpl, "page": frozen, "site": site, "includes": inc},
                 {"template": item_tpl, "page": frozen, "site": SITE, "includes": inc},
                 {"template": item_tpl, "page": other, "site": SITE, "includes": inc},
                 {"template": item_tpl, "page": frozen, "site": site_one, "includes": inc},
                 {"template": item_tpl, "page": frozen, "site": site, "includes": str(mut)},
                 {"template": CARD_CALL, "page": card_page, "site": site, "includes": inc},
                 {"template": CARD_CALL, "page": card_page, "site": site, "includes": str(mut_card)},
                 {"template": CARD_CALL, "page": card_page, "site": site_und, "includes": inc},
                 {"template": CARD_CALL, "page": card_page, "site": site_und, "includes": str(mut_und)},
                 {"template": CARD_CALL, "page": dict(card_page, product_id="microsoft-windows-11"), "site": SITE,
                  "includes": inc}]
        out = render_many(cases) or ["ruby not found"] * len(cases)
    out = [o.strip() for o in out]
    check("R1 a feed/home item of a Windows record states the build-scoped counts, never its frozen counters; with "
          "no projection it states none (fails closed); another product keeps its record counters",
          out[:4] == ["0|0", "0|0", "2|0", "1|1"], out[:4])
    check("R2 MUTANT (the Windows branch removed from vendor-issue-counts.html): the frozen '2 active, 1 safeguard "
          "hold' comes back", out[4] == "2|1", out[4])
    check("R3 the card on a page whose block printed its line's roll-up says no active issue applies to THIS "
          "build (not 'captured from the official source' for the version); MUTANT (build_scope ignored) loses it",
          "No active vendor-known issue applies to this build in the official source." in out[5]
          and "No active vendor-known issue applies to this build" not in out[6], (out[5][:400], out[6][:400]))
    und_summary = re.search(r"<summary>(.*?)</summary>", out[7], re.S)
    mut_summary = re.search(r"<summary>(.*?)</summary>", out[8], re.S)
    check("R4 an active issue whose applicability is undetermined never reads as 'no active issue applies': the "
          "always-visible summary and the body say none is ESTABLISHED and name the undetermined one; MUTANT (the "
          "undetermined branch removed) says 'No active vendor-known issue applies to this build' again",
          bool(und_summary) and "applies to this build" not in out[7]
          and "No active vendor-known issue is established for this build; 1 listed for this version with "
              "applicability not established." in und_summary.group(1)
          and "1 vendor-known issue listed for this version: applicability to this build not established." in out[7]
          and bool(mut_summary) and "No active vendor-known issue applies to this build" in mut_summary.group(1),
          (out[7][:600], out[8][:300]))
    check("R5 a Windows patch page with no build-scoped card states no counts from its frozen record counters "
          "(fails closed to 'no vendor-known issue data captured'), never '2 active'",
          "2 active" not in out[9] and "1 safeguard" not in out[9]
          and "No vendor-known issue data captured for this patch." in out[9], out[9][:400])

    # The product page's card (Windows): each servicing line's NEWEST tracked build's build-scoped counts.
    product_layout = (_AUX / "_layouts" / "aux-patch-product.html").read_text(encoding="utf-8")
    start = product_layout.find("  {%- comment -%} Windows 11: a record's own official_* counters")
    end = product_layout.find("\n", product_layout.find("{% include aux-vendor-known-issues.html", start)) + 1
    prod_tpl = ("{% assign product_updates = site.pages %}{% assign prod_active = 0 %}{% assign prod_resolved = 0 %}"
                "{% assign prod_safeguard = 0 %}{% assign prod_has_data = false %}" + product_layout[start:end])
    old_loop = re.sub(r"  \{%- comment -%\} Windows 11: a record's.*?\{%- endcomment -%\}\n.*?\{% for item in",
                      "  {% for item in", prod_tpl, flags=re.S)
    old_loop = re.sub(r"\{% for item in product_updates %\}.*?\{% endfor %\}", lambda _m: (
        "{% for item in product_updates %}{% assign it_active = item.official_active_issue_count | default: 0 | plus: 0 %}"
        "{% assign it_resolved = item.official_resolved_issue_count | default: 0 | plus: 0 %}{% assign it_safeguard = "
        "item.official_safeguard_hold_count | default: 0 | plus: 0 %}{% assign prod_active = prod_active | plus: "
        "it_active %}{% assign prod_resolved = prod_resolved | plus: it_resolved %}{% assign prod_safeguard = "
        "prod_safeguard | plus: it_safeguard %}{% assign prod_has_data = true %}{% endfor %}"), old_loop, flags=re.S)
    old_loop = old_loop.replace(" current_builds=prod_current undetermined=prod_undetermined", "")

    def wrec(build, version, n):
        return {"product_id": WIN, "update_version": version, "target_build": build,
                "official_known_issues_present": True, "official_active_issue_count": n,
                "official_resolved_issue_count": 1, "official_safeguard_hold_count": 0}
    prod_pages = [wrec("26200.100", "25H2", 4), wrec("26200.300", "25H2", 3), wrec("22631.700", "23H2", 2)]
    psite = copy.deepcopy(SITE)
    psite["pages"] = prod_pages
    card = {"active": 1, "resolved": 0, "safeguard": 0, "undetermined": 0, "checked": "Dec 3, 2026", "scope": "build"}
    psite["data"]["evidence_overview_projection"] = {"pages": {
        # An older build's card is never summed: its undetermined issues are the same version's (one per version).
        "microsoft-windows-11|25H2|26200.100": {"vendor_card": dict(card, undetermined=2, line_newest=False)},
        "microsoft-windows-11|25H2|26200.300": {"vendor_card": dict(card, line_newest=True)},
        "microsoft-windows-11|23H2|22631.700": {"vendor_card": dict(card, active=0, resolved=2, undetermined=1,
                                                                    line_newest=True)}}}
    pout = render_many([{"template": t, "page": {"product_id": WIN}, "site": s_, "includes": inc}
                        for t, s_ in ((prod_tpl, psite), (prod_tpl, SITE), (old_loop, psite))]) or ["ruby"] * 3
    psum = [re.sub(r"\s+", " ", (re.search(r"<summary>(.*?)</summary>", o, re.S) or re.search("(.*)", o)).group(1))
            for o in pout]
    check("R6 the Windows product page's card states each version's NEWEST tracked build's build-scoped counts (1 "
          "active: one issue is not summed once per tracked build) with the undetermined one named, and none from "
          "the frozen record counters; with no projection it states none (fails closed)",
          bool(start >= 0 and end > start) and psum[0] == ("Vendor Known Issues — 1 active vendor-known issue on the "
                                                           "newest tracked build of each version")
          and "1 other vendor-known issue listed for these versions: applicability to the newest tracked build of "
              "any version not established." in re.sub(r"\s+", " ", pout[0])
          and "active" not in psum[1].split("—")[-1], psum)
    check("R7 MUTANT (the old loop summing every record's frozen counters): '9 active vendor-known issues across "
          "tracked patches' comes back", psum[2] == "Vendor Known Issues — 9 active vendor-known issues across "
                                                   "tracked patches", psum[2])

    # Statement level (not block level): every badge statement in the feed, the home page and My Patch Stack reads
    # the include, and no frozen counter is read there at all.
    badge_files = {"_layouts/aux-updates.html": 2, "_layouts/aux-home.html": 2, "updates/my-stack.md": 2}
    stmt = re.compile(r"\{%-?\s*assign\s+(\w*official_(?:active|safeguard))\s*=\s*([^%]*?)\s*-?%\}")
    calls = re.compile(r"\{%-?\s*include\s+vendor-issue-counts\.html\s+item=(\w+)\s*-?%\}")
    report = {}
    for rel, n_calls in badge_files.items():
        text = (_AUX / rel).read_text(encoding="utf-8")
        assigns = stmt.findall(text)
        report[rel] = {
            "calls": len(calls.findall(text)),
            "frozen": len(re.findall(r"official_(?:active_issue|safeguard_hold|resolved_issue)_count", text)),
            "assigns": assigns,
            "bad": [a for a in assigns if a[1] not in ("vic_active", "vic_safeguard")
                    or (a[1] == "vic_active") != a[0].endswith("active")],
            "want": n_calls}
    oa = (_AUX / "updates/my-stack.md").read_text(encoding="utf-8")
    check("R8 statement level: the feed (2 sites), the home page (2) and My Patch Stack (1) each call "
          "vendor-issue-counts.html (My Patch Stack: its chosen record and its per-record list), every official_active / official_safeguard statement assigns vic_active / "
          "vic_safeguard, and none of these templates reads a frozen official_*_count",
          all(r["calls"] == r["want"] and r["frozen"] == 0 and not r["bad"] for r in report.values())
          and sum(len(r["assigns"]) for r in report.values()) == 8
          and '"oa": {{ vic_active | default: 0 }}' in oa and '"os": {{ vic_safeguard | default: 0 }}' in oa
          and "{{ rec_ev | jsonify }},{{ vic_active | default: 0 }}," in oa, report)

    section("[L] this tree")
    records, groups = vp.load_inputs(_AUX)
    reasons, lifecycle, _problems = vp.load_fact_files(_AUX)
    verdict, _ = vp.project(records, groups, reasons, lifecycle)
    proj = eo.project(records, groups, verdict["pages"], reasons, eo.load_reviewed(_AUX / "_data" / eo.REVIEWED_NAME),
                      eo.split_products_from(_AUX), lifecycle=lifecycle)["pages"]
    statuses = eo.line_statuses({WIN: eo.product_payload([r for r in records if r.get("product_id") == WIN])})
    wins = [r for r in records if r.get("product_id") == WIN and eo.line_key(r) in statuses]

    def num(b):
        a, _, c = str(b).partition(".")
        return (a, int(c)) if c.isdigit() else (a, -1)

    siblings = {("26100", "26200"), ("26200", "26100"), ("22621", "22631"), ("22631", "22621")}

    def oracle(rec, status):
        """An independent re-derivation of the card: per row, placed on the page's line (its branch or the sibling
        branch, by revision) or undetermined; active at/after its build; resolved rows a span when resolved by a
        later build on the line; unknown resolving build -> span only when it began at this build."""
        mine = num(rec.get("target_build"))
        out = {"active": 0, "resolved": 0, "safeguard": 0, "undetermined": 0}
        for i in status["issues"]:
            b, r = num(i["build"]), num(i.get("resolved_build"))
            if b[1] < 0 or (b[0] != mine[0] and (b[0], mine[0]) not in siblings) or i["state"] not in ("active",
                                                                                                    "resolved"):
                out["undetermined"] += 1
            elif b[1] > mine[1]:
                continue
            elif i["state"] == "active":
                out["active"] += 1
                out["safeguard"] += 1 if i.get("safeguard") else 0
            elif i.get("resolved_by") and r[1] >= 0 and (r[0] == mine[0] or (r[0], mine[0]) in siblings):
                if r[1] > mine[1]:
                    out["resolved"] += 1
                elif b[1] == mine[1]:
                    out["undetermined"] += 1
            elif b[1] == mine[1]:
                out["resolved"] += 1
            else:
                out["undetermined"] += 1
        out["undetermined"] += max(0, status["active"] + status["resolved"] - len(status["issues"]))
        return out
    fields = ("active", "resolved", "safeguard", "undetermined")
    off, nonzero = [], 0
    for r in wins:
        card = (proj.get(vp.page_key(r)) or {}).get("vendor_card", {})
        want = oracle(r, statuses[eo.line_key(r)])
        nonzero += sum(want.values())
        if {f: card.get(f) for f in fields} != want:
            off.append((vp.page_key(r), {f: card.get(f) for f in fields}, want))
    check("L1 every Windows page on a line with a readable roll-up carries a build-scoped card whose active, resolved, "
          "safeguard and undetermined counts equal an independent re-derivation (sibling branches placed by revision); "
          "non-vacuous: at least 3 lines, 50 pages, and a non-zero compared count",
          len(statuses) >= 3 and len(wins) >= 50 and nonzero > 0 and not off,
          (len(statuses), len(wins), nonzero, off[:3]))
    checked = 0
    leaks: list[str] = []
    misses: list[str] = []
    for key_, status in statuses.items():
        newest = next(r for r in wins if eo.line_key(r) == key_ and r.get("permalink") == status["record"])
        injected = copy.deepcopy(status)
        injected["issues"].append({"state": "active", "build": newest["target_build"], "kb": "KB9999999",
                                   "resolved_by": "", "resolved_build": "", "safeguard": False, "statement": "x"})
        injected["active"] += 1
        for rec in (r for r in wins if eo.line_key(r) == key_):
            ex = pd.explanation(rec, line_status=injected)
            # "What breaks" only: a "What you can do" remedy line may rightly name it as a caution about installing
            # a LATER update.
            named = any("KB9999999" in ln["text"] for s in ex["slots"] if s["label"] == "What breaks"
                        for ln in s["lines"])
            if rec is newest:
                misses += [] if named else [vp.page_key(rec)]
            elif num(rec["target_build"])[1] < num(newest["target_build"])[1]:
                checked += 1
                if named:
                    leaks.append(vp.page_key(rec))
    check("L2 an active issue injected at each line's newest build is stated under 'What breaks' on that build and on "
          "NO older build of the line (non-vacuous: at least 50 older pages checked)",
          checked >= 50 and not leaks and not misses, (checked, leaks[:5], misses[:5]))

    print()
    print("=" * 96)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed:")
        for e in _ERRORS:
            print(f"  - {e}")
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise SystemExit(2) from None
