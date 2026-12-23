"""Forum sources on the public site: formal citations, no author, a forum zero never clean, no forum-only upgrade.

THE POLICY (owner decisions of 2026-12-12 and 2026-12-15). Forum counts stay visible. Forum threads are cited as
APA-style references -- site, original post date or n.d., thread title, [Online forum post], link -- and never with
their author. No accepted forum reports read as insufficient data, never as a clean result. Forum reports alone
never raise a verdict or an evidence-maturity claim: that takes the site's own users, GitHub or the vendor.

WHAT IS PINNED HERE.
  [FP] lib/forum_policy: the forum set is the off switch's set; rows are classified by source type, else by link;
      the citation format, the original-date rule (a feed date is never printed) and the title clean-up.
  [VD] lib/patch_decision.decide: a reviewed entry resting on forum posts alone gives no WAIT / TEST FIRST; the same
      entry with a GitHub report or an official confirmation does; official verdicts are untouched; the volume and
      provisional rules carry a forum-only limit with its own sentence.
  [LE] lib/live_eligibility: a forum-only population is never certified live.
  [MZ] the monitoring ladder, in Python and in the shipped include: a forum zero reads INSUFFICIENT DATA, with
      "no accepted reports yet" method lines; a non-forum family keeps the checked-zero reading.
  [CT] the citation map in the evidence overview projection, and the shipped include rendered: every list on the
      patch page prints the citation, never an author.
  [NA] no author, username, profile, avatar or user id reaches a published surface: the fields the templates read
      for forum rows, and the template code itself.

Needs ruby + the liquid gem for the [CT]/[MZ] render checks (both run in CI); without them those checks FAIL.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_forum_publication_policy.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402

from lib import evidence_overview  # noqa: E402
from lib import forum_citations  # noqa: E402
from lib import forum_policy as fp  # noqa: E402
from lib import live_eligibility  # noqa: E402
from lib import monitoring_health as mh  # noqa: E402
from lib import patch_decision as pd  # noqa: E402
from lib import source_off_switch  # noqa: E402
from lib import verdict_projection  # noqa: E402
from lib import verdict_reasons  # noqa: E402
from lib.production_sources import source_of  # noqa: E402
from lib.report_counts import load_evidence_store  # noqa: E402
from patch_collectors.base import load_front_matter_and_body  # noqa: E402

LAYOUT = _AUX / "_layouts" / "aux-update.html"
CITE_INCLUDE = _AUX / "_includes" / "forum-citation.html"
MON_INCLUDE = _AUX / "_includes" / "monitoring-status.html"

_PASS = 0
_FAIL = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print("  PASS  " + label)
    else:
        _FAIL += 1
        print("  FAIL  " + label)
        if detail:
            print("        " + str(detail)[:600])


ADOBE = {"source_type": "adobe_community_bug_report", "source_url": "https://community.adobe.com/questions-9/x-1",
         "parent_title": "Install fails with Exit Code 7", "source_date": "2025-12-03"}
LEARN = {"source_type": "microsoft_learn_qna",
         "source_url": "https://learn.microsoft.com/en-us/answers/questions/1/kb-fails",
         "parent_title": "KB fails to install - Microsoft Q&A", "source_date": "2026-08-20"}
TC = {"source_type": "microsoft_tech_community", "product_id": "microsoft-teams",
      "source_url": "https://techcommunity.microsoft.com/discussions/windows11/kb-issue/1",
      "parent_title": "KB issue", "source_date": "2026-09-11"}
GITHUB = {"source_type": "github_issue", "source_url": "https://github.com/o/r/issues/1", "parent_title": "Crash"}


# --------------------------------------------------------------------------------------------------- [FP]
def section_p() -> None:
    print("\n[FP] which rows are forum rows, and how a forum thread is cited")
    check("FP1 the forum set is the per-source off switch's set plus Adobe listing cards",
          fp.FORUM_SOURCE_TYPES == set(source_off_switch.SOURCE_TYPE.values()) | {fp.ADOBE_LISTING_TYPE},
          sorted(fp.FORUM_SOURCE_TYPES))
    check("FP2 rows are forum rows by source type; a GitHub row is not",
          fp.is_forum_row(ADOBE) and fp.is_forum_row(LEARN) and fp.is_forum_row(TC) and not fp.is_forum_row(GITHUB))
    check("FP3 a row with no source type is classified by its link (Learn Q&A path only, not Learn docs)",
          fp.is_forum_row({"source_url": "https://learn.microsoft.com/en-us/answers/questions/9/x"})
          and not fp.is_forum_row({"source_url": "https://learn.microsoft.com/en-us/windows/release-health/x"}))
    check("FP4 an Adobe Community thread is cited with its original post date",
          fp.row_citation(ADOBE) == ("Adobe Community. (2025, December 3). Install fails with Exit Code 7 "
                                     "[Online forum post]. https://community.adobe.com/questions-9/x-1"),
          fp.row_citation(ADOBE))
    check("FP5 a Microsoft Q&A row stores the feed date, which a reply moves: it is cited n.d., never with that date",
          fp.row_citation(LEARN) == ("Microsoft Q&A. (n.d.). KB fails to install [Online forum post]. "
                                     "https://learn.microsoft.com/en-us/answers/questions/1/kb-fails"),
          fp.row_citation(LEARN))
    check("FP6 a Tech Community thread is cited with the page's own creation date where its lane stores that or "
          "nothing (Teams, evidence store)",
          fp.row_citation(TC).startswith("Microsoft Tech Community. (2026, September 11). KB issue [Online forum post]."))
    win_tc = {**TC, "product_id": "microsoft-windows-11"}
    check("FP6b a Tech Community date from a lane that can fall back to the last-activity date is never printed: the "
          "Windows lane, the update-linked file (the PowerPoint lane's last-activity stamp) and the recent-reports file",
          fp.original_date(win_tc) == ""
          and fp.original_date({**TC, "report_date": "2026-09-11"}, date_field="report_date",
                               lane=fp.LANE_TIER2) == ""
          and fp.original_date({**TC, "report_date": "2026-09-11"}, date_field="report_date",
                               lane=fp.LANE_LEVEL3) == ""
          and fp.original_date({**ADOBE, "report_date": "2025-12-03"}, date_field="report_date",
                               lane=fp.LANE_TIER2) == "2025-12-03",
          [fp.original_date(win_tc), fp.row_citation(win_tc)])
    check("FP7 site suffixes and entities are removed from the thread title",
          fp.clean_title("A &amp; B - Microsoft Q&amp;A") == "A & B"
          and fp.clean_title("Crash on open - Adobe Community - 1234567") == "Crash on open"
          and fp.clean_title("KB - Microsoft Community Hub") == "KB")
    check("FP8 a citation never names an author, even when a row carries one",
          "Jane" not in fp.row_citation({**ADOBE, "author": "Jane", "username": "jane99"}))
    m = fp.citation_map([LEARN, ADOBE, {**ADOBE, "source_date": "2025-12-01"}],
                        [{**LEARN, "report_title": "KB fails", "report_date": "2026-08-20"}],
                        [{**LEARN, "report_title": "KB fails", "report_date": "2025-11-21"}])
    check("FP9 a Q&A link is cited n.d. from every file: the store and update-linked dates are the feed's, and the "
          "recent-reports date falls back to it when a page serves no creation date",
          m[LEARN["source_url"]] == {"site": "Microsoft Q&A", "day": "", "date": "n.d.",
                                     "title": "KB fails to install"}, m.get(LEARN["source_url"]))
    check("FP10 two original dates for one thread: the earlier stands; GitHub links are not in the map",
          m[ADOBE["source_url"]]["day"] == "2025-12-01" and GITHUB["source_url"] not in
          fp.citation_map([GITHUB]))
    listing = {"source_type": "adobe_community_listing_card", "report_title": "Card A", "source_date": "2026-05-20",
               "source_url": "https://community.adobe.com/t5/x/bd-p/y?page=1", "parent_title": "Listing"}
    lm = fp.citation_map([listing])[listing["source_url"]]
    check("FP11 a listing page stands for several posts: a bracketed description, never one post's title, and its "
          "listing date is not printed", lm["title"] == fp.LISTING_TITLE == "[Adobe Community discussion listing]"
          and lm["date"] == "n.d.", lm)
    check("FP12 links without a source type are classified by the off switch's own source names",
          set(fp._TYPE_BY_SOURCE) == {source_off_switch.LEARN_QNA, source_off_switch.TECH_COMMUNITY,
                                      source_off_switch.ADOBE_COMMUNITY}
          and fp.forum_type({"source_url": "https://techcommunity.microsoft.com/discussions/x/y/1"})
          == "microsoft_tech_community", sorted(fp._TYPE_BY_SOURCE))
    spaced = {"source_type": "adobe community bug report", "source_url": ADOBE["source_url"],
              "source_title": "Install fails", "source_date": "2025-12-03"}
    check("FP13 a record's listed row spells its type with spaces: it is still a forum row and is cited",
          fp.forum_type(spaced) == fp.ADOBE_BUG_TYPE
          and fp.forum_type({**spaced, "source_type": "microsoft tech community"}) == fp.TECH_COMMUNITY_TYPE
          and fp.forum_type({**spaced, "source_type": "github issue"}) == ""
          and ADOBE["source_url"] in fp.citation_map([{**spaced, "parent_title": "Install fails"}]),
          fp.forum_type(spaced))
    check("FP14 a contact address a poster typed into a title is dropped, masked or not",
          fp.clean_title("merci ******@gmail.com - Microsoft Q&A") == "merci"
          and fp.clean_title("Mail from a.b@example.co.uk bounces") == "Mail from bounces",
          fp.clean_title("merci ******@gmail.com - Microsoft Q&A"))


# --------------------------------------------------------------------------------------------------- [VD]
def _entry(evidence, official=None):
    e = {"id": "p:1.0:r", "product_id": "p", "update_version": "1.0", "verdict": "TEST FIRST",
         "reason_class": "corroborated_install_problem", "scope": "when installing it", "reason": "Two reports say X.",
         "evidence": [{"id": r.get("id", ""), "source_url": r["source_url"]} for r in evidence]}
    if official:
        e["official_confirmation"] = official
    return e


def section_d() -> None:
    print("\n[VD] the verdict authority: forum reports alone never raise a verdict")
    rec = {"product_id": "adobe-acrobat-pro", "update_version": "1.0"}
    forum_rows = [ADOBE, {**ADOBE, "source_url": "https://community.adobe.com/questions-9/x-2"}]
    d = pd.decide(rec, valid_reasons=[_entry(forum_rows)], counted_rows=forum_rows)
    check("VD1 a reviewed TEST FIRST resting on two forum posts alone gives INSUFFICIENT DATA",
          d.verdict == pd.INSUFFICIENT_DATA and d.rule == "R5" and not d.reasons, d)
    mixed = [ADOBE, GITHUB]
    d = pd.decide(rec, valid_reasons=[_entry(mixed)], counted_rows=mixed)
    check("VD2 the same finding with a GitHub report among its cited reports gives TEST FIRST (R4)",
          d.verdict == pd.TEST_FIRST and d.rule == "R4", d)
    d = pd.decide(rec, valid_reasons=[_entry(forum_rows, {"product_id": "p", "update_version": "1.0",
                                                           "statement": "Vendor confirms."})], counted_rows=forum_rows)
    check("VD3 the same finding with an official confirmation gives TEST FIRST (R4)",
          d.verdict == pd.TEST_FIRST and d.rule == "R4", d)
    sec = {"product_id": "microsoft-windows-11", "update_version": "25H2", "target_build": "26200.1",
           "update_type": "2026-01 B"}
    d = pd.decide(sec, valid_reasons=[_entry([LEARN])], counted_rows=[LEARN])
    check("VD4 an official SECURITY UPDATE keeps its verdict and its reviewed entries (official facts are untouched)",
          d.verdict == pd.SECURITY_UPDATE and len(d.reasons) == 1, d)
    thirty = [{**LEARN, "source_url": f"https://learn.microsoft.com/en-us/answers/questions/{i}/x"} for i in range(30)]
    check("VD5 the volume rule names the forum-only limit for thirty forum reports",
          pd.FORUM_ONLY_LIMIT in pd.volume_problems({"product_id": "microsoft-windows-11"}, thirty))
    check("VD6 one GitHub report among them lifts that limit (not forum rows alone)",
          pd.FORUM_ONLY_LIMIT not in pd.volume_problems({"product_id": "microsoft-windows-11"}, thirty[:29] + [GITHUB]))
    check("VD7 the limit is structural, so it also keeps a provisional R3P/R4P result off the page",
          pd.FORUM_ONLY_LIMIT not in pd.SCOPE_ONLY_LIMITS)
    check("VD8 the limit has its own public sentence naming the three kinds of confirmation",
          all(w in pd.ASSESS_LIMIT.get(pd.FORUM_ONLY_LIMIT, "") for w in ("own users", "GitHub", "vendor")))
    win = {"product_id": "microsoft-windows-11", "update_version": "25H2", "target_build": "26200.1"}
    plain = pd.assess(win, (), thirty)
    vendor = pd.assess({**win, "official_notes_known_issue": "declared"}, (), thirty)
    check("VD9 a vendor-documented known issue is the vendor's confirmation: it lifts the forum-only limit, which "
          "stays where none is declared",
          pd.FORUM_ONLY_LIMIT in plain.limits and pd.FORUM_ONLY_LIMIT not in vendor.limits and vendor.vendor_known_issue,
          [plain.limits, vendor.limits])
    d = pd.decide(rec, valid_reasons=[_entry(forum_rows)], counted_rows=forum_rows)
    body = pd.public_body(d, rec, 2)
    plain_r5 = pd.decide(rec, valid_reasons=[], counted_rows=forum_rows)
    check("VD10 a page whose reviewed problem rests on forum posts alone says so in its line, not that nothing was "
          "reviewed; a page with no reviewed problem keeps its own line",
          d.withheld == pd.FORUM_ONLY_LIMIT and "A problem in them was reviewed" in body
          and "every report it rests on is a public forum post" in body
          and "no problem in them has been reviewed" not in body
          and plain_r5.withheld == "" and "no problem in them has been reviewed" in pd.public_body(plain_r5, rec, 2),
          body)
    # The projection writes that line for the gate. Support is the reason module's own question (its tests pin
    # it); here the entry is handed over as supported, to pin what project() does with the decision.
    page = {**rec, "target_build": "", "permalink": "/x/", "update_report_count": 2}
    ident = verdict_reasons.record_identity(page)
    real = verdict_projection.supported_reasons
    verdict_projection.supported_reasons = lambda records, groups, reasons: ({ident: list(reasons)}, {})
    try:
        proj, _ = verdict_projection.project([page], {ident: forum_rows}, [_entry(forum_rows)], [])
    finally:
        verdict_projection.supported_reasons = real
    key = verdict_projection.page_key(page)
    check("VD11 the verdict projection carries that line for the page under `withheld`, and no verdict row",
          proj.get(verdict_projection.WITHHELD_KEY) == {key: body} and key not in proj["pages"], proj)


# --------------------------------------------------------------------------------------------------- [LE]
def section_l() -> None:
    print("\n[LE] evidence maturity: forum reports alone are never certified live")
    rec = {"product_id": "microsoft-windows-11", "update_version": "25H2", "target_build": "26200.9"}
    key = ("microsoft-windows-11", "25H2", "26200.9")
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    th = mh.Thresholds(max_age_days=14, min_healthy_families=2)
    rows = [{**LEARN, "source_url": f"https://learn.microsoft.com/en-us/answers/questions/{i}/x"} for i in range(40)]
    got = live_eligibility.evaluate(rec, {key: rows}, emh_rows=[], now=now, thresholds=th)
    check("LE1 a forum-only population is refused with forum_only_reports", "forum_only_reports" in got.reasons,
          got.reasons)
    got = live_eligibility.evaluate(rec, {key: rows[:39] + [GITHUB]}, emh_rows=[], now=now, thresholds=th)
    check("LE2 a population with a GitHub report is not refused for that reason",
          "forum_only_reports" not in got.reasons, got.reasons)


# --------------------------------------------------------------------------------------------------- [MZ]
def _hrow(fam, method, status="no_results"):
    return {"product_id": "p", "update_version": "1.0", "method_id": method, "source_type": fam, "status": status,
            "last_run": "2026-07-10T00:00:00Z"}


def section_m(render) -> None:
    print("\n[MZ] a forum zero never reads as a clean signal")
    th = mh.Thresholds(max_age_days=14, min_healthy_families=2)
    now = datetime(2026, 7, 15, tzinfo=timezone.utc)
    forum = [_hrow("microsoft_learn_qna", "learn_qna_search_rss"), _hrow("microsoft_tech_community", "tech_community_discussions")]
    mixed = [_hrow("adobe_community_bug_report", "adobe_community_algolia_search"), _hrow("github_issue", "github_issue_search")]
    check("MZ1 Python: two healthy forum families and no accepted report read INSUFFICIENT DATA",
          mh.ladder(forum, published_at="2026-06-01T00:00:00Z", report_count=0, now=now, thresholds=th)
          == mh.INSUFFICIENT_DATA)
    check("MZ2 Python: a healthy non-forum family keeps NO ACCEPTED PATCH-SPECIFIC REPORTS",
          mh.ladder(mixed, published_at="2026-06-01T00:00:00Z", report_count=0, now=now, thresholds=th)
          == mh.NO_ACCEPTED_REPORTS)
    inc = MON_INCLUDE.read_text(encoding="utf-8")
    types = set(re.findall(r"\|([a-z_]+)\|", re.search(r"assign mon_forum_types = '([^']*)'", inc).group(1)))
    check("MZ3 the include's forum families are lib/forum_policy's", types == set(fp.FORUM_SOURCE_TYPES), types)
    template = ("{% include monitoring-status.html mode='full' product_id='p' version='1.0' "
                "published_at='2026-06-01T00:00:00Z' report_count=0 %}")
    site = {"time": "2026-07-15T00:00:00Z", "monitoring_min_healthy_methods": 2, "monitoring_max_age_days": 14,
            "data": {"evidence_method_health": {"methods": forum}}}
    site_mixed = {**site, "data": {"evidence_method_health": {"methods": mixed}}}
    out = render({"forum": {"template": template, "site": site, "page": {}},
                   "mixed": {"template": template, "site": site_mixed, "page": {}}})
    if out is None or "__error__" in out:
        check("MZ4 the shipped include renders (ruby + liquid available)", False, out)
        return
    f, m = out.get("forum", ""), out.get("mixed", "")
    check("MZ4 rendered: the forum zero reads INSUFFICIENT DATA, never the checked-zero status",
          "INSUFFICIENT DATA" in f and "NO ACCEPTED PATCH-SPECIFIC REPORTS" not in f, f[:400])
    check("MZ5 rendered: its forum method lines say no accepted reports yet, never no reports found",
          f.count("no accepted reports yet") == 2 and "no reports found" not in f, f[:800])
    check("MZ6 rendered: with a non-forum family the status and the non-forum line are unchanged",
          "NO ACCEPTED PATCH-SPECIFIC REPORTS" in m and "no reports found" in m, m[:800])
    note = ("No accepted reports yet. Only public forums were checked, and finding no matching posts there is not "
            "evidence that this update is free of problems.")
    check("MZ7 rendered: the forum zero says it is not evidence the update is free of problems; the other card does "
          "not", note in f and note not in m, f[-600:])
    check("MZ9 rendered: the card without the note keeps its closing markup unbroken (no whitespace added before the "
          "standing monitoring note)", '>\n  <p class="update-monitoring-note">' not in m
          and '<p class="update-monitoring-note">' in m, m[-400:])
    css = (_AUX / "assets" / "css" / "auxsays-custom.css").read_text(encoding="utf-8")
    neutral = re.search(r"((?:\.patch-monitoring--[a-z-]+,?\s*)+)\{ background: rgba\(126,138,152,\.16\)", css)
    check("MZ8 the INSUFFICIENT DATA badge shares the neutral grey rule, never the calm-blue checked-zero one",
          bool(neutral) and ".patch-monitoring--insufficient-data" in neutral.group(1)
          and ".patch-monitoring--insufficient-data" not in css.split(".patch-monitoring--monitoring-active,")[1].split("}")[0],
          neutral.group(1) if neutral else "")


# --------------------------------------------------------------------------------------------------- [CT]
def section_c(render) -> None:
    print("\n[CT] the citation map and the shipped citation markup")
    check("CT1 the overview projection carries the citation map under its own key, rule bumped",
          evidence_overview.FORUM_CITATIONS_KEY == "forum_citations"
          and evidence_overview.RULE_VERSION == "evidence-overview-v9")
    src = source_of("lib/evidence_overview.py")
    lib_src = source_of("lib/forum_citations.py")
    tier = forum_citations.TIER2_FILES + forum_citations.LEVEL3_FILES
    check("CT2 build() writes the map from the whole store, both update-linked files and both Level 3 files; the "
          "uncounted files are read only by lib/forum_citations.py, which never reads the counted store",
          "projection[FORUM_CITATIONS_KEY] = forum_citations(aux_root, records)" in src
          and "forum_citations_lib.build(data, store + listed)" in src
          and not any(n.rsplit(".", 1)[0] in src for n in tier)
          and "consensus_evidence" not in lib_src and len(tier) == 4)
    body = LAYOUT.read_text(encoding="utf-8")
    uses = re.findall(r"\{% include forum-citation\.html url=(\S+) %\}\s*\{% unless fc_cited %\}", body)
    check("CT3 the sources list, the update-linked list and the recent-reports list each cite through the include",
          uses == ["source_url_clean", "r.source_url", "r.source_url"], uses)
    cmap = {ADOBE["source_url"]: {"site": "Adobe Community", "day": "2025-12-03", "date": "2025, December 3",
                                  "title": "Install fails with Exit Code 7"},
            "https://community.adobe.com/t5/x/bd-p/y?page=1": {"site": "Adobe Community", "day": "", "date": "n.d.",
                                                               "title": fp.LISTING_TITLE}}
    site = {"data": {"evidence_overview_projection": {"forum_citations": cmap}}}
    tpl = ("{% include forum-citation.html url=u %}|{{ fc_cited }}")
    out = render({"thread": {"template": tpl, "site": site, "page": {}, "u": ADOBE["source_url"], "t": "x"},
                  "listing": {"template": tpl.replace("url=u", "url=v"), "site": site, "page": {}},
                  "github": {"template": tpl.replace("url=u", "url=w"), "site": site, "page": {}}},
                 extra={"thread": {"u": ADOBE["source_url"], "t": "Jane's own title"},
                        "listing": {"v": "https://community.adobe.com/t5/x/bd-p/y?page=1", "t": "Card A"},
                        "github": {"w": GITHUB["source_url"], "t": "Crash"}})
    if out is None or "__error__" in out:
        check("CT4 the shipped citation include renders (ruby + liquid available)", False, out)
        return
    text = " ".join(re.sub(r"<[^>]+>", " ", out.get("thread", "")).split())
    check("CT4 rendered: the APA reference, original date, map title, label and link, no author",
          text == ("Adobe Community. (2025, December 3). Install fails with Exit Code 7 [Online forum post]. "
                   "https://community.adobe.com/questions-9/x-1 |true"), text)
    lt = " ".join(re.sub(r"<[^>]+>", " ", out.get("listing", "")).split())
    check("CT5 rendered: a listing link reads as the bracketed listing description with n.d.",
          lt.startswith("Adobe Community. (n.d.). [Adobe Community discussion listing] [Online forum post]."), lt)
    check("CT6 rendered: a link outside the map prints nothing and leaves the caller its own line",
          out.get("github", "").strip() == "|false", out.get("github"))
    gh2 = "https://github.com/o/r/issues/2"
    expl = {"slots": [{"label": "What breaks", "lines": [
        {"text": "2 of the 3 counted reports say X.", "links": [{"url": ADOBE["source_url"], "text": "1"},
                                                                 {"url": GITHUB["source_url"], "text": "2"}]},
        {"text": "1 says Y.", "links": [{"url": GITHUB["source_url"], "text": "3"}, {"url": gh2, "text": "4"}]}]},
        {"label": "Who is affected", "lines": [{"text": "Not established."}]},
        {"label": "What you can do", "lines": [{"text": "Not established."}]}]}
    key = "p|1.0|"
    esite = {"data": {"evidence_overview_projection": {"forum_citations": cmap, "pages": {key: {"explanation": expl}}}}}
    eout = render({"explain": {"template": "{% include patch-evidence-overview.html part='explain' record=page %}",
                               "site": esite, "page": {"product_id": "p", "update_version": "1.0"}}})
    ex = " ".join(re.sub(r"<[^>]+>", " ", (eout or {}).get("explain", "")).split())
    raw = (eout or {}).get("explain", "")
    check("CT7 rendered: a What-breaks line with a forum thread lists its reports under the line, the thread in APA "
          "style and the other report by its number; a line with no forum thread keeps its numbered links inline",
          "say X. 2 counted reports Adobe Community. (2025, December 3). Install fails with Exit Code 7 [Online forum "
          "post]. https://community.adobe.com/questions-9/x-1 Counted report 2 1 says Y. (counted reports: 3 , 4 )" in ex
          and raw.count('<details class="update-explanation__cites">') == 1
          and raw.count('<ul class="update-explanation__lines">') == 1, ex)
    vsite = {"data": {"verdict_projection": {"schema_version": 1, "pages": {},
                                             "withheld": {key: "No verdict yet: FORUM LINE."}}}}
    gtpl = "{% include patch-verdict-gate.html record=page count=2 %}[{{ gate_label }}|{{ gate_body }}]"
    gout = render({"withheld": {"template": gtpl, "site": vsite, "page": {"product_id": "p", "update_version": "1.0"}},
                   "other": {"template": gtpl, "site": vsite, "page": {"product_id": "p", "update_version": "2.0"}}})
    check("CT8 rendered: the verdict gate prints the projected forum-only line for its page, INSUFFICIENT DATA, and "
          "its own line elsewhere",
          "[INSUFFICIENT DATA|No verdict yet: FORUM LINE.]" in (gout or {}).get("withheld", "")
          and "no problem in them has been reviewed" in (gout or {}).get("other", ""), gout)


# --------------------------------------------------------------------------------------------------- [NA]
AUTHOR_RE = re.compile(r"(?i)(author|user_?name|user_?id|profile|avatar|display_?name|poster|login|handle|"
                       r"\bby_user|qna_author)")


def section_a() -> None:
    print("\n[NA] no author information reaches a published surface")
    data = _AUX / "_data"
    files = {"consensus_evidence.yml": "evidence", "update_linked_evidence.yml": "reports",
             "acrobat_update_linked_evidence.yml": "reports", "recent_acrobat_reports.yml": "reports",
             "recent_powerpoint_reports.yml": "reports"}
    found: set[str] = set()
    forum_rows = 0
    for name, key in files.items():
        if name == "consensus_evidence.yml":
            stored = load_evidence_store(data / name)
        else:
            stored = (yaml.safe_load((data / name).read_text(encoding="utf-8")) or {}).get(key) or ()
        for row in stored:
            if isinstance(row, dict) and fp.is_forum_row(row):
                forum_rows += 1
                found |= {k for k in row if AUTHOR_RE.search(k)}
    check("NA1 no stored forum row in the five files the site lists threads from carries an author-like field",
          forum_rows > 0 and not found, f"{forum_rows} rows; fields {sorted(found)}")
    fm_found: set[str] = set()
    fm_rows = listed_rows = 0
    fm_urls: set[str] = set()
    fronts = []
    for path in sorted((_AUX / "updates" / "generated").glob("*.md")):
        front, _body = load_front_matter_and_body(path)
        if not isinstance(front, dict):
            continue
        fronts.append(front)
        for field in ("accepted_report_sources", "evidence_samples"):
            for row in front.get(field) or ():
                if isinstance(row, dict) and fp.is_forum_row(row):
                    fm_rows += 1
                    listed_rows += field == "accepted_report_sources"
                    fm_found |= {k for k in row if AUTHOR_RE.search(k)}
                    if str(row.get("source_url") or "").strip():
                        fm_urls.add(str(row.get("source_url")).strip())
    check("NA2 no forum source row in any patch record's published front matter carries an author-like field, "
          "the listed sources included",
          fm_rows > 0 and listed_rows > 0 and not fm_found, f"{fm_rows} rows ({listed_rows} listed); fields {sorted(fm_found)}")
    cmap = evidence_overview.forum_citations(_AUX, fronts)
    missing = sorted(u for u in fm_urls if u not in cmap)
    check("NA5 every forum link a patch record lists has its citation in the map the pages print from",
          len(fm_urls) > 0 and not missing, f"{len(fm_urls)} links; missing {missing[:5]}")
    m = fp.citation_map([{**ADOBE, "author": "Jane", "author_url": "https://x/u/jane", "avatar": "a.png"}])
    check("NA3 the citation map carries only site, day, date and title, whatever a row holds",
          all(set(v) == {"site", "day", "date", "title"} for v in m.values()), m)
    templates = [CITE_INCLUDE, LAYOUT, _AUX / "_includes" / "patch-atom-feed.html", _AUX / "updates" / "my-stack.md"]
    hits = {}
    for path in templates:
        code = re.sub(r"\{%-?\s*comment\s*-?%\}.*?\{%-?\s*endcomment\s*-?%\}", "", path.read_text(encoding="utf-8"),
                      flags=re.S)
        # What Liquid READS: every output and tag. (Literal markup such as the Atom feed's own
        # <author><name>AUXSAYS</name> is the site's byline, not a reporter's.)
        hits[path.name] = [t for t in re.findall(r"\{\{.*?\}\}|\{%.*?%\}", code, flags=re.S) if AUTHOR_RE.search(t)]
    check("NA4 the citation include, the patch layout, the Atom entries and My Patch Stack read no author field",
          not any(hits.values()), hits)


# --------------------------------------------------------------------------------------------------- driver
_DRIVER = r"""
require 'liquid'
require 'json'
module Shims
  def where(input, property, value)
    input = input.values if input.is_a?(Hash)
    return input unless input.respond_to?(:select)
    input.select { |item| item.is_a?(Hash) && item[property].to_s == value.to_s }
  end
end
Liquid::Template.register_filter(Shims)
class JekyllInclude < Liquid::Tag
  SYNTAX = /([\w.\/-]+)((\s+\w+\s*=\s*(?:"[^"]*"|'[^']*'|[\w.\[\]\/-]+))*)/
  def initialize(name, markup, tokens)
    super
    m = markup.strip.match(SYNTAX) or raise Liquid::SyntaxError, "bad include: #{markup}"
    @file = m[1]
    @params = {}
    (m[2] || "").scan(/(\w+)\s*=\s*("[^"]*"|'[^']*'|[\w.\[\]\/-]+)/) { |k, v| @params[k] = v }
  end
  def render(context)
    path = File.join(context.registers[:include_root], @file)
    return "" unless File.exist?(path)
    vals = {}
    @params.each { |k, v| vals[k] = (v =~ /\A"(.*)"\z/m || v =~ /\A'(.*)'\z/m) ? $1 : context[v] }
    partial = Liquid::Template.parse(File.read(path, encoding: "utf-8"))
    context.stack { context["include"] = vals; partial.render!(context) }
  end
end
Liquid::Template.register_tag("include", JekyllInclude)
payload = JSON.parse(File.read(ARGV[0], encoding: "utf-8"))
out = {}
payload["cases"].each do |name, c|
  begin
    tpl = Liquid::Template.parse(c["template"])
    vars = { "site" => c["site"], "page" => c["page"] }.merge(c["vars"] || {})
    out[name] = tpl.render!(vars, registers: { include_root: payload["includes"] })
  rescue => e
    out[name] = "<<ERR #{e.class}: #{e.message}>>"
  end
end
File.write(ARGV[1], JSON.generate(out), encoding: "utf-8")
"""


def render(cases: dict, extra: dict | None = None) -> dict | None:
    ruby = shutil.which("ruby")
    if not ruby:
        return None
    for name, more in (extra or {}).items():
        cases[name]["vars"] = more
    with tempfile.TemporaryDirectory() as td:
        script, payload, out = Path(td) / "d.rb", Path(td) / "p.json", Path(td) / "o.json"
        script.write_text(_DRIVER, encoding="utf-8")
        payload.write_text(json.dumps({"cases": cases, "includes": str(_AUX / "_includes")}), encoding="utf-8")
        proc = subprocess.run([ruby, str(script), str(payload), str(out)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        if proc.returncode != 0 or not out.exists():
            return {"__error__": (proc.stderr or "")[-400:]}
        return json.loads(out.read_text(encoding="utf-8"))


def main() -> int:
    for name, fn in (("FP", section_p), ("VD", section_d), ("LE", section_l), ("MZ", lambda: section_m(render)),
                     ("CT", lambda: section_c(render)), ("NA", section_a)):
        try:
            fn()
        except Exception:  # noqa: BLE001 - a crashed section is a failure, never a skip
            check(f"section {name} ran to completion", False, traceback.format_exc())
    print("\n" + "=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    print("=" * 78)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
