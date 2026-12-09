"""A vendor known issue is stated for a build only when it applies to that build.

Windows Release Health is published per VERSION (25H2), so one roll-up lists issues that began before, at or after any
page's build, on its build line or another, and issues already resolved. One authority classifies each issue for a
build (lib/patch_decision.issue_applicability, known_issue_applicability); every surface that states a Release Health
issue for a page reads it: "What breaks", the Vendor Known Issues card (evidence_overview.vendor_card), the
assessment's vendor line and WAIT basis (vendor_known_issue), the newer-release note's flag, and the feed / home
badges (_includes/vendor-issue-counts.html).

WHAT IS PINNED:
  [A] the classification, on deterministic fixtures: introduced after this build, on another build line, resolved at
      or before this build, unknown introducing build, unknown resolving build, a span (historical), active.
  [E] the explanation block states only the issues that apply, never one introduced later as this build's; an
      undecidable issue is stated only as "applicability not established"; a historical one only as resolved.
  [V] the assessment's vendor line and the newer-release flag read the authority, never a record's frozen
      official_known_issues_present / official_active_issue_count.
  [R] the shipped feed/home include and the card include, rendered with the liquid gem (in-suite template mutants).
  [L] this tree: every Windows page's card equals an independent re-derivation from its line's roll-up, and a
      synthetic active issue injected at each line's newest build reaches that build and none older (cannot pass
      on an empty set: it asserts how many lines and older pages it checked).

Needs ruby + the liquid gem (CI has both); without them the render checks FAIL rather than skip.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_known_issue_applicability.py
"""
from __future__ import annotations

import copy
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
    check("A2 an issue that began on ANOTHER build line (24H2 26100 in a 25H2 roll-up) never applies",
          cls("26100.300", "KB5000301", "26200.300") == pd.KI_OTHER_LINE
          and cls("26100.300", "KB5000301", "26200.100") == pd.KI_OTHER_LINE)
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
          and pd.known_issue_applicability(st, dict(page100, update_version="24H2")) is None
          and pd.known_issue_applicability(st, dict(page100, target_build="26100.100")) is None, app)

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
    check("E2 the build where it began states it as this build's",
          texts(p300, "What breaks")[0].startswith("Microsoft's release-health status for Windows 11 25H2, checked "
                                                   "Dec 3, 2026, lists 2 active known issues that began at or before "
                                                   "this build: Build 26200.300 (KB5000300, this build) and Build "
                                                   "26200.050 (KB5000050, before this build)."), texts(p300))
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
    check("V4 the newer-release note's flag reads the same authority (the newer build's applicable active issues)",
          eo.newer_row(old, line()[1], {}, 0, st)["known_issue"] is True
          and eo.newer_row(old, dict(line()[0], target_build="26200.040"), {}, 0, st)["known_issue"] is False)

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
        card_page = dict(frozen, official_known_issues_present=True, update_source_url="https://example.test/rh")
        cases = [{"template": item_tpl, "page": frozen, "site": site, "includes": inc},
                 {"template": item_tpl, "page": frozen, "site": SITE, "includes": inc},
                 {"template": item_tpl, "page": other, "site": SITE, "includes": inc},
                 {"template": item_tpl, "page": frozen, "site": site_one, "includes": inc},
                 {"template": item_tpl, "page": frozen, "site": site, "includes": str(mut)},
                 {"template": CARD_CALL, "page": card_page, "site": site, "includes": inc},
                 {"template": CARD_CALL, "page": card_page, "site": site, "includes": str(mut_card)}]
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

    def oracle(rec, status):
        """An independent re-derivation of the active issues that apply: active, same branch, began <= build."""
        mine = num(rec.get("target_build"))
        return sum(1 for i in status["issues"] if i["state"] == "active" and num(i["build"])[0] == mine[0]
                   and 0 <= num(i["build"])[1] <= mine[1])
    off = [vp.page_key(r) for r in wins
           if (proj.get(vp.page_key(r)) or {}).get("vendor_card", {}).get("active") != oracle(r, statuses[eo.line_key(r)])]
    check("L1 every Windows page on a line with a readable roll-up carries a build-scoped card equal to an "
          "independent re-derivation (non-vacuous: at least 3 lines and 50 pages)",
          len(statuses) >= 3 and len(wins) >= 50 and not off, (len(statuses), len(wins), off[:5]))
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
