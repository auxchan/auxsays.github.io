#!/usr/bin/env python3
"""Acrobat build roles, multi-build attribution and the collection-gate misses.

Offline: canned candidates through the real row_from_candidate, with the tracked-build list and the
shared-build applicability pinned to synthetic records, so no stored data decides an outcome. Every
fixture in A-D is the SHAPE of a real benchmark thread (topic ids in the labels), reduced to the
sentences that carry the role.

  A  direction: a build named as working / last good never counts as failing, in ANY spelling
  B  multi-build: a report counts on each build it blames, never on a contrast build
  C  phrasings the shared cue list lacks, and the inverse phrasings each must not swallow
  D  collection gates: statement-only issue terms; hyphenated and localized board URLs
  E  isolation: the shared lib/target_outcome.py classifier is unchanged
  F  adversarial shapes: a contrast build never counts through a failure cue, an unrecognised label,
     a "latest version" that is asked about, or a stranger's report; "(e.g. X)" spelling the
     author's own build is not a reference
  G  one fixture per guard that would otherwise hold no test

Run with: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_build_roles.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from lib import target_outcome as shared  # noqa: E402
from lib.acrobat_build_roles import acrobat_target_outcome, header_role, normalize_builds  # noqa: E402
from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors.base import PatchRecord  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []

TRACKED = ["26.001.21691", "26.001.21745", "26.001.21771", "26.001.21789", "26.001.21563", "26.003.22110",
           "26.001.21431", "23.008.20470", "23.008.20458", "25.001.20813",
           "26.001.21651", "25.001.21111", "25.001.20997", "25.001.20982", "22.002.20212", "25.001.21208"]
URL = "https://community.adobe.com/questions-9/x-1234567"


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


def _records(pid, tv=None, include_archived=False):
    return [PatchRecord(pid, v, Path(f"x-{pid}-{v}.md"), "2020-01-01T00:00:00Z", "current", pid)
            for v in TRACKED if not tv or v in tv]


def verdict(text: str, target: str, pid: str = ac.PRO_ID, url: str = URL) -> tuple[bool, str]:
    rec = PatchRecord(pid, target, Path(f"x-{pid}-{target}.md"), "2020-01-01T00:00:00Z", "current", pid)
    row = ac.row_from_candidate(pid, rec, {
        "source_type": ac.ADOBE_COMMUNITY_SOURCE_TYPE, "source_name": "Adobe Community",
        "source_url": url, "parent_title": text, "report_title": text, "report_text": text,
        "source_date": "2026-08-01"}, "2026-12-03T00:00:00Z")
    return row.get("counted") is True, str(row.get("exclusion_reason"))


def role(text: str, target: str) -> str:
    return acrobat_target_outcome(text, target, TRACKED, ac.acrobat_version_aliases).outcome


def run() -> int:
    saved = (ac.generated_records, ac.record_applicability)
    ac.generated_records = _records
    ac.record_applicability = lambda record: (ac.READER_ID, ac.PRO_ID)
    try:
        _run()
    finally:
        ac.generated_records, ac.record_applicability = saved
    print()
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    return 1 if _FAIL else 0


def _run() -> None:
    print("=" * 60)
    print("Part A: direction -- the working / last-good build, in any spelling")
    print("=" * 60)
    # 1636630: the build that WORKED is written in installer form (26.1.21691), the broken one in
    # Help > About form. Main counted the report against the working build.
    regress = ("Shared review regression. The integration worked correctly with: Adobe Acrobat DC "
               "64-bit 26.1.21691 It stopped working after updating to: Adobe Acrobat 2026.001.21771")
    counted, reason = verdict(regress, "26.001.21691")
    check("A1 (1636630) the build listed under 'worked correctly with:' is not counted",
          not counted and reason == "version_named_but_working", reason)
    counted, reason = verdict(regress, "26.001.21771")
    check("A2 (1636630) the build listed under 'stopped working after updating to:' still counts",
          counted, reason)
    # 1282639: the last build that installed successfully is the last GOOD build.
    lastgood = ("Unable to install Acrobat Enterprise updates. The last updates which I am able to "
                "install successfully is 22.002.20212 Planned update, Sep 09, 2022. Later updates fail "
                "to install.")
    counted, reason = verdict(lastgood, "22.002.20212")
    check("A3 (1282639) 'the last update I am able to install successfully is X' vetoes X",
          not counted and reason == "version_named_but_rollback_target", reason)
    counted, reason = verdict("Acrobat updates fail to install. 22.002.20212 was the last version "
                              "that installed successfully, every newer patch fails", "22.002.20212")
    check("A4 the inverse phrasing 'X was the last version that installed successfully' vetoes X",
          not counted and reason == "version_named_but_rollback_target", reason)
    counted, reason = verdict("Acrobat crashes on launch. The last update I installed is 22.002.20212 "
                              "and since then Acrobat crashes on launch", "22.002.20212")
    check("A5 'the last update I installed is X and since then it crashes' still counts on X",
          counted, reason)
    counted, reason = verdict("Acrobat 22.002.20212 installed successfully but now crashes on every PDF",
                              "22.002.20212")
    check("A6 'X installed successfully but now crashes' still counts on X", counted, reason)
    counted, reason = verdict("Acrobat crashes. Rolled back to 25.1.20982.0 and it works; 25.001.21111 "
                              "crashes", "25.001.20982")
    check("A7 a rollback target written as an alias is vetoed",
          not counted and reason == "version_named_but_rollback_target", reason)
    counted, reason = verdict("After installing 2500120982 Acrobat crashes when signing", "25.001.20982")
    check("A8 a failing build written as an alias still counts", counted, reason)

    print()
    print("=" * 60)
    print("Part B: multi-build -- each blamed build counts, a contrast build does not")
    print("=" * 60)
    # 1635555: a header list blames two builds and names the third as the last working one.
    lists = ("Recent Acrobat Update Causes Print Failures. PDFs fail to print correctly. Rolling "
             "Acrobat back to a previous version immediately resolved the problem. Affected versions: "
             "26.001.21771 Planned update, Aug 01, 2026 26.001.21745 Planned update, Jul 23, 2026 "
             "Previous version working: 26.001.21691 Planned update, Jun 25, 2026")
    for build in ("26.001.21771", "26.001.21745"):
        counted, reason = verdict(lists, build)
        check(f"B1 (1635555) a build under 'Affected versions:' counts -- {build}", counted, reason)
    counted, reason = verdict(lists, "26.001.21691")
    check("B2 (1635555) the build under 'Previous version working:' does not",
          not counted and reason == "version_named_but_rollback_target", reason)
    # 1627235: an upgrade pair stated by label.
    pair = ("Acrobat fails to launch after silent Reader update. Initial version: 26.001.21563 "
            "Updated version: 26.001.21651 Issue: Acrobat fails to launch after later silent update")
    counted, reason = verdict(pair, "26.001.21651", pid=ac.READER_ID)
    check("B3 (1627235) the 'Updated version:' build counts", counted, reason)
    counted, reason = verdict(pair, "26.001.21563", pid=ac.READER_ID)
    check("B4 (1627235) the 'Initial version:' build still does not",
          not counted and reason == "multiple_builds_named_target_not_blamed", reason)
    # 1548715: "latest version (X)" + "also tried Y, it also didn't work".
    tried = ("Unable to install Acrobat Reader in Windows 11. I downloaded the install file of latest "
             "version ( 25.001.21111), I start installation. It seems completed successfully but there is "
             "no software in the pc. I also tried 2025.001.20997 it also didn’t work.")
    counted, reason = verdict(tried, "25.001.21111", pid=ac.READER_ID)
    check("B5 (1548715) 'the latest version (X)' in a failure post counts on X", counted, reason)
    counted, reason = verdict(tried, "25.001.20997", pid=ac.READER_ID)
    check("B6 (1548715) 'also tried Y, it also didn't work' counts on Y (not a working claim)",
          counted, reason)
    counted, reason = verdict("Acrobat printing fails. Affected versions: 26.001.21789. Not affected: "
                              "26.001.21745", "26.001.21745")
    check("B7 a build under a NEGATED label ('Not affected:') does not count", not counted, reason)
    counted, reason = verdict("Acrobat printing fails. Affected version: 26.001.21789. I rolled back to "
                              "26.001.21745 and printing works.", "26.001.21745")
    check("B8 a label's scope ends at the sentence: the rollback build after it does not count",
          not counted, reason)
    counted, reason = verdict("Acrobat printing fails. Previous version working: no - 26.001.21691 also "
                              "fails to print, 26.001.21771 too", "26.001.21691")
    check("B9 a label negated before the build ('Previous version working: no -') does not veto it",
          counted, reason)
    counted, reason = verdict("Acrobat printing fails. Previous version working: none of them, 26.001.21691 "
                              "also fails to print, 26.001.21771 too", "26.001.21691")
    check("B9b a label negated in prose ('Previous version working: none of them,') does not veto it",
          counted, reason)
    counted, reason = verdict("Acrobat crashes. Affected versions: 26.001.21789, 26.1.21771.",
                              "26.001.21771")
    check("B10 a sibling build written as an alias is a blamed build in the list", counted, reason)
    counted, reason = verdict("Acrobat 26.001.21789 crashes on every launch. Help > About on the "
                              "other machine shows 26.1.21771.", "26.001.21771")
    check("B11 an alias-spelled sibling now triggers the multi-build rule (was invisible)",
          not counted and reason == "multiple_builds_named_target_not_blamed", reason)
    counted, reason = verdict("Acrobat Reader crashes on launch. Current version: 26.001.21771. "
                              "Previous version: 26.001.21745.", "26.001.21745", pid=ac.READER_ID)
    check("B12 a bare 'Previous version:' label is no failing role", not counted, reason)
    counted, reason = verdict("Acrobat printing fails. Affected versions: 26.001.21789. Also installed "
                              "26.001.21745 on a test machine.", "26.001.21745")
    check("B13 a label's scope ends at the full stop: a build in the next sentence is not listed",
          not counted and reason == "multiple_builds_named_target_not_blamed", reason)

    print()
    print("=" * 60)
    print("Part C: phrasings the shared cues lack -- and the inverse of each")
    print("=" * 60)
    # 1630002: "the user I am working with is on version X" is about a person.
    collab = ("Acrobat will not launch until all running Acrobat processes are ended. The user I am "
              "working with is on version 2026.001.21691 which is the most up to date version.")
    counted, reason = verdict(collab, "26.001.21691")
    check("C1 (1630002) the collaboration idiom is not a working claim", counted, reason)
    counted, reason = verdict("Acrobat will not launch. The client I am working with has 26.001.21691 "
                              "installed.", "26.001.21691")
    check("C1b the collaboration idiom alone (no 'is on' frame) is not a working claim", counted, reason)
    counted, reason = verdict("Acrobat will not launch. The laptop I keep working with is on version "
                              "26.001.21691.", "26.001.21691")
    check("C1c a running frame ('... working with is on version X') is not a working claim",
          counted, reason)
    counted, reason = verdict("Acrobat printing: it is working with 26.001.21691, no problem there",
                              "26.001.21691")
    check("C2 a genuine 'it is working with X' claim is still vetoed",
          not counted and reason == "version_named_but_working", reason)
    contrast = "Acrobat printing was working on 26.001.21691 but broke after 26.001.21771"
    counted, reason = verdict(contrast, "26.001.21691")
    check("C3 'was working on X but broke after Y' does not count on X",
          not counted and reason == "version_named_but_working", reason)
    counted, reason = verdict(contrast, "26.001.21771")
    check("C4 ... and counts on Y", counted, reason)
    counted, reason = verdict("Acrobat printing stopped working on 26.001.21691 but only on one PC, "
                              "26.001.21771 too", "26.001.21691")
    check("C5 'stopped working on X but ...' is not read as a working claim", counted, reason)
    counted, reason = verdict("Acrobat crashes. I updated to the latest version 26.001.21745 and it "
                              "fixed the crash from 26.001.21691.", "26.001.21745")
    check("C6 'updated to the latest version X and it fixed the crash' does not count on X",
          not counted, reason)
    counted, reason = verdict("Acrobat 26.001.21691: the update has not fixed the font rendering bug, "
                              "printing still fails", "26.001.21691")
    check("C7 'X has not fixed the bug' is a persistence report, not a fix", counted, reason)
    counted, reason = verdict("Acrobat crashes on 26.001.21789. I am on the latest version "
                              "26.001.21745 now and the crash is gone.", "26.001.21745")
    check("C8 'on X now and the crash is gone' does not count on X", not counted, reason)
    counted, reason = verdict("Acrobat print bug: 26.001.21745 didn't crash, 26.001.21789 crashes on "
                              "every print.", "26.001.21745")
    check("C9 'X didn't crash' does not blame X", not counted, reason)
    counted, reason = verdict("Acrobat shared review stopped working since 26.001.21771. 26.001.21745 "
                              "was before that.", "26.001.21771")
    check("C10 'stopped working since X' blames X when another build is named", counted, reason)
    counted, reason = verdict("Acrobat Reader will not open after automatically updating to version "
                              "26.003.22110; rolling back to version 26.001.21431 lets PDFs open.",
                              "26.003.22110", pid=ac.READER_ID)
    check("C13 'will not open after updating to X' blames X when a rollback build is also named",
          counted, reason)
    counted, reason = verdict("Application crash in Version 23.8.20470.0 with AcroCEF.exe. Acrobat "
                              "crashes. It was already in build 23.8.20458.0 the same.", "23.008.20458")
    check("C14 'it was already in build X' blames X too", counted, reason)
    counted, reason = verdict("Acrobat printing fails: 26.001.21745, then 26.001.21789 did not work.",
                              "26.001.21745")
    check("C11 a failure cue never reaches across another build to blame this one",
          not counted and reason == "multiple_builds_named_target_not_blamed", reason)
    counted, reason = verdict("Acrobat crashed on 26.001.21789. I am on the latest version "
                              "26.001.21745, no more crashes since then.", "26.001.21745")
    check("C12 'the latest version X, no more crashes' does not count on X", not counted, reason)
    protected = "Acrobat Reader will not open in Protected Mode on 26.001.21771, works on 26.001.21745"
    counted, reason = verdict(protected, "26.001.21771", pid=ac.READER_ID)
    check("C15 an explicit failure statement about X beats a working cue that reaches the next clause "
          "(R3)", counted, reason)
    counted, reason = verdict(protected, "26.001.21745", pid=ac.READER_ID)
    check("C16 ... and the build named as working there still does not count", not counted, reason)
    upgrade = ("Adobe Reader 25.1.20982.0 problem. We upgraded Adobe Reader x86 from 25.1.20813.0 to "
               "25.1.20982.0. After that most clients can't open Adobe Reader.")
    counted, reason = verdict(upgrade, "25.001.20982", pid=ac.READER_ID)
    check("C17 (1623724) the build upgraded TO counts", counted, reason)
    counted, reason = verdict(upgrade, "25.001.20813", pid=ac.READER_ID)
    check("C18 (1623724) the build upgraded FROM does not (it counted before: its alias was invisible)",
          not counted and reason == "multiple_builds_named_target_not_blamed", reason)
    counted, reason = verdict("Acrobat Reader will not open after updating from 26.001.21745 to "
                              "26.001.21771", "26.001.21745", pid=ac.READER_ID)
    check("C19 'will not open after updating FROM X' does not blame X", not counted, reason)

    print()
    print("=" * 60)
    print("Part D: collection gates")
    print("=" * 60)
    counted, reason = verdict("INcredibly laggy scroling. Adobe Acrobat Reader 64 bit 26.001.21691 is "
                              "incredibly laggy when scrolling up and down the document.",
                              "26.001.21691", pid=ac.READER_ID)
    check("D1 (1633148) a performance regression is a real issue report", counted, reason)
    counted, reason = verdict("Share button dialog box is blank. The Acrobat Share window constantly "
                              "stops working. Acrobat 2026.001.21691 macOS", "26.001.21691")
    check("D2 (1631267) 'constantly stops working' is a real issue report", counted, reason)
    counted, reason = verdict("Replace text tool not showing in latest Acrobat Reader. I’ve just "
                              "updated to 26.001.21691 but this hasn’t fixed this issue.",
                              "26.001.21691", pid=ac.READER_ID)
    check("D3 (1630612) 'updated to X but this hasn't fixed this issue' is a real issue report",
          counted, reason)
    counted, reason = verdict("Acrobat Reader: Does 26.001.21691 fix the stutter? Has anyone tested it "
                              "yet?", "26.001.21691", pid=ac.READER_ID)
    check("D4 the same terms in a QUESTION are not an issue report",
          not counted and reason == "not_a_real_issue_report", reason)
    counted, reason = verdict("How do I make scrolling less laggy in Acrobat Reader 26.001.21691? Is "
                              "there a setting?", "26.001.21691", pid=ac.READER_ID)
    check("D5 a how-to question stays refused", not counted, reason)
    bug_board = ("https://community.adobe.com/bug-reports-601/acrobat-prevents-sleep-on-windows-after-"
                 "edit-using-adobe-photoshop-1633112")
    counted, reason = verdict("In version 2026.001.21691 of Acrobat, a new bug has occurred which "
                              "prevents Windows from sleeping", "26.001.21691", url=bug_board)
    check("D6 (1633112) a /bug-reports-601/ thread naming a new bug counts", counted, reason)
    for url, want, why in (
            (bug_board, True, "hyphenated bug-report board"),
            ("https://community.adobe.com/%E8%B3%AA%E5%95%8F-114/adobe-acrobat%E3%81%A7-1633208", True,
             "percent-encoded localized board"),
            ("https://community.adobe.com/questions-9/x-1234567", True, "the existing questions board"),
            ("https://community.adobe.com/members/brad-at-roaring-mouse-982908", False, "a member profile"),
            ("https://community.adobe.com/acrobat-7", False, "a category root"),
            ("https://community.adobe.com/product-announcements-12/acrobat-26-001-21691-release-1999999",
             False, "an announcements board")):
        check(f"D7 URL gate -- {why}", ac.acrobat_url_is_specific(url) is want, url)

    print()
    print("=" * 60)
    print("Part E: the shared classifier is untouched; normalization is a spelling table")
    print("=" * 60)
    check("E1 lib/target_outcome.py still reads the collaboration idiom as it always has (no OBS/"
          "Windows/DaVinci change)",
          shared.classify_target_outcome("The user I am working with is on version 26.001.21691",
                                         "26.001.21691").outcome == shared.WORKING)
    check("E2 normalization rewrites a tracked build's alias to its canonical form",
          normalize_builds("on 26.1.21691 and 2026.001.21771", TRACKED, ac.acrobat_version_aliases)
          == "on 26.001.21691 and 26.001.21771")
    check("E3 normalization never touches a longer number or an untracked build",
          normalize_builds("ticket 126.1.21691 and 26.1.21699", TRACKED, ac.acrobat_version_aliases)
          == "ticket 126.1.21691 and 26.1.21699")
    check("E4 the role reader returns the shared vocabulary",
          role(regress, "26.001.21691") == shared.WORKING
          and role(regress, "26.001.21771") == shared.AFFECTED
          and role(lastgood, "22.002.20212") == shared.ROLLBACK)

    print()
    print("=" * 60)
    print("Part F: adversarial shapes -- a contrast build never counts")
    print("=" * 60)
    p = "Adobe Acrobat Pro crashes. "

    def no(label: str, text: str, target: str, want_reason: str = "", pid: str = ac.PRO_ID) -> None:
        counted, reason = verdict(text, target, pid=pid)
        check(label, not counted and (not want_reason or reason == want_reason), reason)

    def yes(label: str, text: str, target: str, pid: str = ac.PRO_ID) -> None:
        counted, reason = verdict(text, target, pid=pid)
        check(label, counted, reason)

    no("F1 'Rolled back to X because the new update will not launch' keeps X a rollback target",
       p + "Rolled back to 26.001.21745 because the new update will not launch at all", "26.001.21745",
       "version_named_but_rollback_target")
    no("F2 'X runs fine, the new update will not launch' keeps X a working build",
       p + "26.001.21745 runs fine, the new update will not launch at all", "26.001.21745",
       "version_named_but_working")
    no("F3 'downgraded to X since the latest update cannot open' keeps X a rollback target",
       p + "I downgraded to 26.001.21745 since the latest update cannot open any PDF", "26.001.21745",
       "version_named_but_rollback_target")
    no("F4 a failure cue overrides only a WORKING cue, never a rollback statement",
       p + "I rolled back to 26.001.21745 and set the updater to refuse to install updates", "26.001.21745",
       "version_named_but_rollback_target")
    yes("F5 inverse: 'X, it will not launch' still blames X (same subject after the comma)",
        "Adobe Acrobat Pro 26.001.21789, it will not launch at all, 26.001.21745 was the build before",
        "26.001.21789")
    no("F6 'Unaffected:' ends the 'Affected versions:' list",
       p + "Affected versions: 26.001.21771, 26.001.21789 Unaffected: 26.001.21745", "26.001.21745")
    no("F7 'Last known good:' ends the 'Affected builds:' list",
       p + "Affected builds: 26.001.21789 Last known good: 26.001.21745", "26.001.21745")
    no("F8 'Fine on:' ends the 'Affected versions:' list",
       p + "Affected versions: 26.001.21789 Fine on: 26.001.21745", "26.001.21745")
    no("F9 'Updated version:' in a post that says the issue is resolved names the fix",
       "Acrobat Pro crashed on 26.001.21771. Issue resolved. Updated version: 26.001.21789", "26.001.21789")
    yes("F10 inverse: 'Updated version:' still blames when the post says it is NOT resolved",
        p + "Initial version: 26.001.21745 Updated version: 26.001.21789. Not resolved by a repair.",
        "26.001.21789")
    no("F11 'Should I install the latest version (X)?' does not blame X",
       "Acrobat Pro 26.001.21771 crashes on launch. Should I install the latest version (26.001.21789)?",
       "26.001.21789")
    no("F12 'I have not installed the latest version (X) yet' does not blame X",
       "Acrobat Pro 26.001.21771 crashes on launch. I have not installed the latest version "
       "(26.001.21789) yet", "26.001.21789")
    no("F13 'The latest version (X) is out. It fixed the crash.' does not blame X",
       "Acrobat Pro 26.001.21771 crashes on launch. The latest version (26.001.21789) is out. It fixed "
       "the crash.", "26.001.21789")
    no("F14 a stranger's build ('someone in another thread said X will not launch') gets no role",
       "Someone in another thread said 26.001.21789 will not launch. Mine is 26.001.21771 and Acrobat Pro "
       "crashes when printing", "26.001.21789")
    yes("F15 inverse: 'I reported that X will not launch' is the author's own report",
        "Adobe Acrobat Pro: I reported that 26.001.21789 will not launch, 26.001.21771 is fine",
        "26.001.21789")
    stored = ("RUM Exit Code 2 – AcrobatDC 25.0 Fails to Install via AUSST Override (Works on Some Devices) "
              "Environment Product: Adobe Acrobat DC (Continuous Track) Version attempting to install: 25.0 "
              "(e.g. 2500121208) RUM Version: 3.1.0.3 Update method: Remote Update Manager")
    yes("F16 (1550674) '25.0 (e.g. 2500121208)' spells the author's own build: not a reference",
        stored, "25.001.21208")
    yes("F17 '(e.g. X)' after an install failure statement spells the author's own build",
        "Adobe Acrobat Pro 25.0 fails to install via AUSST: RUM exit code 2 when installing the update "
        "(e.g. 2500121208)", "25.001.21208")
    no("F18 inverse: an illustrative '(e.g. X)' in advice stays a reference",
       "Acrobat Pro crashes when printing. You can set a version in the deployment tool (e.g. "
       "26.001.21745) to hold updates.", "26.001.21745", "version_named_but_reference_only")
    no("F19 inverse: '(e.g. X)' in a question after an install failure stays a reference",
       "Acrobat Pro fails to install, should I use the full installer (e.g. 26.001.21745)?",
       "26.001.21745", "version_named_but_reference_only")
    yes("F20 '(e.g. X)' after the author's own shorter version of X's line spells the author's build",
        "Acrobat Pro crashes when signing. Version: 25.0 (e.g. 2500121208)", "25.001.21208")
    no("F21 someone else's mention of 'the latest version (X)' does not make X the author's build",
       "Another user said the latest version (26.001.21789) is what support recommends. Mine is "
       "26.001.21771 and Acrobat Pro crashes when printing.", "26.001.21789")

    print()
    print("=" * 60)
    print("Part G: one fixture per guard that no other test holds")
    print("=" * 60)
    no("G1 a header governs only a list that starts right after it (first-build reach)",
       p + "Affected versions: see the long list of machines in our fleet which we manage centrally from "
       "our office, the one I tested is 26.001.21789, while 26.001.21771 is fine.", "26.001.21789")
    no("G2 'Not affected versions: X' is not a failing header",
       "Adobe Acrobat Pro crashes on some PCs. Not affected versions: 26.001.21745", "26.001.21745",
       "version_named_but_working")
    no("G3 'Not affected: X' is a working header",
       "Adobe Acrobat Pro crashes on some PCs. Not affected: 26.001.21745", "26.001.21745",
       "version_named_but_working")
    yes("G4 'X will not launch anymore' blames X when another build is named",
        "Adobe Acrobat Pro 26.001.21789 will not launch anymore, 26.001.21745 was the build before",
        "26.001.21789")
    yes("G5 'I tried X, it did not install either' blames X",
        "Adobe Acrobat Pro install fails on 25.001.21111. I tried 2025.001.20997, it did not install either",
        "25.001.20997")
    yes("G6 'X did not work for me' blames X when another build is named",
        p + "26.001.21789 did not work for me, 26.001.21771 is what I have now", "26.001.21789")
    yes("G7 a last-good cue inside a question is no veto",
        "Adobe Acrobat Pro crashes on launch. Is the last version that installed successfully 26.001.21745?",
        "26.001.21745")
    no("G8 a failure cue inside a question blames nothing",
       "Adobe Acrobat Pro 26.001.21771 crashes when printing. Will 26.001.21789 refuse to launch too?",
       "26.001.21789")
    check("G9 a build given contradictory roles by two headers has no header role",
          header_role("Acrobat Pro crashes. Working versions: 26.001.21745 Broken builds: 26.001.21789. "
                      "Affected versions: 26.001.21745", "26.001.21745")[0] == shared.NONE)
    no("G10 'X was fine, but after the next update it crashes' does not blame X",
       "Adobe Acrobat Pro: 26.001.21745 was fine, but after the next update it crashes on open",
       "26.001.21745", "version_named_but_working")


if __name__ == "__main__":
    sys.exit(run())
