"""K7: what breaks, who is affected and what you can do -- the fail-closed explanation block on a patch page.

WHAT IS PINNED, and the guarantee each section protects:

  [E] the rule (lib/patch_decision.explanation): three slots in a fixed order, each holding only lines that cite a
      stored structured fact, else exactly "Not established.". The install-code line needs the SAME install error
      code in two or more of the page's counted rows, read by the install-context readers (the row names this
      update; crash/bugcheck context and another update's failure never count), after copy detection, with every
      row a separate report by its stored excerpt fact (an unreadable fact fails the group closed). Windows Release
      Health is read from the servicing line's NEWEST record only (never a frozen per-record counter or an older
      roll-up), fails closed on a tie, on an unreadable bullet and, for the originating builds, on a cut-short
      roll-up. Reviewed findings, the official withdrawal and the vendor-notes warning are pointers to what the
      verdict box prints. A "What you can do" line that points to an update (KB or build) at or after the start of
      a still-ACTIVE Release Health issue on the same servicing line names that issue's build and KB in the same
      line (a caution from structured fields only); where that cannot be decided the line is not printed.
  [C] the newer-release caution names WHICH release its known issue belongs to (K7 fix): the newer release's own
      notes, or the servicing line as a whole with the builds Microsoft says the active issues began in, each placed
      relative to the READER's build. The old wording ("affecting this version" under another build's name) is
      refused by the guard; the known-issue flag itself (G85's consumer contract) is unchanged.
  [G] the guard (patch_decision.explanation_problems, run by QA through evidence_overview.public_text_problems):
      an uncited line, a cited row the page does not count, a wrong count or total, a single-row line, a non-https
      link, a forbidden word (users, people, independently, confirmed, incidents, safe, caused ...).
  [T] the shipped include and layout, rendered with the liquid gem: the block prints the three slots with their
      links, nothing at all without a row, and sits right after the community evidence card.
  [K] this tree, one check per property (evidence growth cannot change the count). A property that needs data the
      vendor may withdraw (K5: a newer release that declares a known issue) is also checked on this tree's own records
      with that data supplied, so it never passes vacuously and never fails because the vendor resolved an issue.

Needs ruby + the liquid gem (CI has both); without them the template checks FAIL rather than skip.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_explanation_k7.py
"""
from __future__ import annotations

import copy
import re
import sys
import traceback
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
sys.path.insert(0, str(_SCRIPTS))

from lib import evidence_facts as ef  # noqa: E402
from lib import evidence_overview as eo  # noqa: E402
from lib import patch_decision as pd  # noqa: E402
from lib import verdict_projection as vp  # noqa: E402
from lib import verdict_reason_producer as producer  # noqa: E402
from lib import verdict_reasons as vr  # noqa: E402
from tests.test_evidence_overview import render_cases, visible  # noqa: E402

LAYOUT = _AUX / "_layouts" / "aux-update.html"
INCLUDE = _AUX / "_includes" / "patch-evidence-overview.html"
SOURCES = _AUX / "_data" / "patch_ingestion_sources.yml"
NE = pd.EXPLAIN_NOT_ESTABLISHED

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

WIN = pd.WINDOWS
ROLLUP = ("Microsoft Release Health status (official) for Windows 11 25H2: 2 active known issue(s), 1 resolved, "
          "0 safeguard hold(s). Source: official Microsoft Windows release-health status page. This is "
          "vendor-published operational status, not user reports.\n"
          "- Active: Devices might not start on old drivers Affected devices might restart. — status Confirmed; "
          "originating OS Build 26200.200 KB5000200; last updated 2026-12-02 19:18 PT.\n"
          "- Active: Connections might remain open Connections can accumulate — status Confirmed; originating OS "
          "Build 26200.100 KB5000100; last updated 2026-11-23 18:35 PT.\n"
          "- Resolved: Audio devices might fail to start Some devices display Code 10 — status Resolved KB5000300; "
          "originating OS Build 26200.100 KB5000100; last updated 2026-11-10 10:27 PT; resolved by KB5000300.")


def win(build, kb, date, *, version="25H2", body="", checked="", **extra):
    r = {"update_entry": True, "product_id": WIN, "update_product": "Windows 11", "update_version": version,
         "target_build": build, "target_kb": kb, "update_published_at": date, "update_status": "current",
         "permalink": f"/updates/microsoft/microsoft-windows-11/{version.lower()}/{build}/",
         "update_source_name": "Microsoft", "update_type": "2026-11 D",
         "official_patch_notes_source_url": "https://learn.microsoft.com/en-us/windows/release-health/"
                                            "windows11-release-information",
         "official_patch_notes_body": f"Windows 11 {version} cumulative update.\n\n{body}".strip()}
    if checked:
        r["official_body_last_checked"] = checked
    r.update(extra)
    return r


def line_records(**newest_extra):
    return [win("26200.100", "KB5000100", "2026-10-01T00:00:00Z", official_known_issues_present=False,
                official_active_issue_count=0),
            win("26200.200", "KB5000200", "2026-11-01T00:00:00Z"),
            # The newest record's own frozen counter (5) differs from its roll-up's header (2): only the header is read.
            win("26200.300", "KB5000300", "2026-12-01T00:00:00Z", body=ROLLUP, checked="2026-12-03T09:00:11Z",
                official_known_issues_present=True, official_active_issue_count=5, **newest_extra)]


def rollup(active, resolved=()):
    """A 25H2 roll-up in the adapter's shape: `active` [(build, kb)], `resolved` [(build, kb, resolving kb)]."""
    head = (f"Microsoft Release Health status (official) for Windows 11 25H2: {len(active)} active known issue(s), "
            f"{len(resolved)} resolved, 0 safeguard hold(s). Source: official Microsoft Windows release-health status "
            "page. This is vendor-published operational status, not user reports.")
    rows = [f"- Active: Issue {i} might happen Something happens. — status Confirmed; originating OS Build {b} {kb}; "
            "last updated 2026-12-02 19:18 PT." for i, (b, kb) in enumerate(active)]
    rows += [f"- Resolved: Old issue {i} might happen Something happened. — status Resolved {by}; originating OS Build "
             f"{b} {kb}; last updated 2026-11-10 10:27 PT; resolved by {by}." for i, (b, kb, by) in enumerate(resolved)]
    return "\n".join([head] + rows)


def remedy_page(active, resolved=(("26200.100", "KB5000100", "KB5000300"),), page="26200.100"):
    """The 'What you can do' lines of `page` on a 25H2 line whose newest record (26200.300) carries this roll-up."""
    recs = line_records()
    recs[2]["official_patch_notes_body"] = "Windows 11 25H2 cumulative update.\n\n" + rollup(active, resolved)
    expl = project_pages(recs, {})[f"microsoft-windows-11|25H2|{page}"]["explanation"]
    return expl, texts(expl, "What you can do")


def wrow(i, title, excerpt="", *, build="26200.200", url=None):
    r = {"id": f"win-{build}-{i}", "product_id": WIN, "update_version": "25H2", "target_build": build,
         "source_type": "microsoft_learn_qna", "source_url": url or f"https://reports.test/win/{build}/{i}",
         "report_title": title, "report_text_excerpt": excerpt or f"distinct context number {i} for this report",
         "counted": True, "patch_version_matched": True}
    return ef.with_facts(r)


R1 = wrow(1, "KB5000200 failed to install with error 0x800f0983",
          "Tried twice on my desktop, same result each time after the restart prompt.")
R2 = wrow(2, "Cannot install KB5000200, error 0x800f0983",
          "Laptop at the office shows it in Windows Update history as failed.")
R3_COPY = wrow(3, "Reposting my earlier question: KB5000200 failed to install with error 0x800f0983",
               "Still no answer, the same failure as before.")
R4_CRASH = wrow(4, "After KB5000200 my PC shows bugcheck 0x800f0983 at boot",
                "The machine crashes with a blue screen every morning.")
R5_OTHER = wrow(5, "KB5009999 failed to install with error 0x800f0983",
                "Only the .NET update fails, nothing else.")
R6_CRASH = wrow(6, "Since KB5000200 kernel stop code 0x800f0983 on wake",
                "Another crash report with a minidump attached.")
R7_OTHER = wrow(7, "KB5008888 failed to install with error 0x800f0983",
                "The driver update fails here, not the cumulative one.")


def acro(version, pid="adobe-acrobat-pro"):
    return {"update_entry": True, "product_id": pid, "update_product": "Adobe Acrobat Pro", "update_version": version,
            "update_published_at": "2026-10-01T00:00:00Z", "update_status": "current", "update_source_name": "Adobe",
            "permalink": f"/updates/adobe/{pid}/{version}/"}


def arow(i, title, excerpt, version="26.001.10000", pid="adobe-acrobat-pro"):
    return ef.with_facts({"id": f"{pid}-{version}-{i}", "product_id": pid, "update_version": version,
                          "source_type": "adobe_community_bug_report", "applicability": pid,
                          "source_url": f"https://reports.test/acro/{i}", "report_title": title,
                          "report_text_excerpt": excerpt, "counted": True, "patch_version_matched": True})


def explain(record, rows=(), **kw):
    return pd.explanation(record, counted_rows=list(rows), **kw)


def slot_lines(expl, label):
    return [ln for s in expl["slots"] if s["label"] == label for ln in s["lines"]]


def texts(expl, label=None):
    return [ln["text"] for s in expl["slots"] if label in (None, s["label"]) for ln in s["lines"]]


def project_pages(records, groups, verdict_rows=None, reasons=(), lifecycle=()):
    return eo.project(records, groups, verdict_rows or {}, reasons,
                      {"schema_version": 1, "label_withheld_products": [], "assessments": []}, (),
                      lifecycle=lifecycle)["pages"]


def all_lines(row):
    return [ln for s in (row.get("explanation") or {}).get("slots") or [] for ln in s["lines"]]


_HEADER_RE = re.compile(r"(Microsoft Release Health status \(official\) for Windows 11 [^:\n]+: )(\d+)( active known issue\(s\))")


def declare_release_health(records):
    """`records` with one extra ACTIVE Release Health issue on every Windows servicing line, originating at the line's
    OLDEST tracked build, written into the roll-up the line's newest record carries (a fresh roll-up where it carries
    none): every build of every line then has an active issue that applies to it."""
    out = [dict(r) for r in records]
    lines: dict = {}
    for rec in eo.product_payload([r for r in out if r.get("product_id") == WIN]):
        lines.setdefault(eo.line_key(rec), []).append(rec)
    for key, recs in lines.items():
        newest = recs[0]
        oldest = min(recs, key=lambda r: int(str(r.get("target_build") or "0.0").split(".")[-1] or 0))
        row = (f"- Active: Injected issue might happen Something happens. — status Confirmed; originating OS Build "
               f"{oldest.get('target_build')} {oldest.get('target_kb') or 'KB9999999'}; last updated 2026-12-02 19:18 PT.")
        body = str(newest.get("official_patch_notes_body") or "")
        m = _HEADER_RE.search(body)
        if m:
            body = body[:m.start(2)] + str(int(m.group(2)) + 1) + body[m.end(2):]
            at = body.find("\n- ", m.start())
            body = body[:at + 1] + row + "\n" + body[at + 1:] if at >= 0 else body + "\n" + row
        else:
            body += (f"\n\nMicrosoft Release Health status (official) for Windows 11 {newest.get('update_version')}: "
                     "1 active known issue(s), 0 resolved, 0 safeguard hold(s). Source: official Microsoft Windows "
                     "release-health status page. This is vendor-published operational status, not user reports.\n"
                     + row)
        target = next(r for r in out if r is newest or r.get("permalink") == newest.get("permalink"))
        target["official_patch_notes_body"] = body
        target.setdefault("official_body_last_checked", "2026-12-03T09:00:11Z")
    return out


def run() -> int:
    page200 = line_records()[1]
    rows200 = [R1, R2, R3_COPY, R4_CRASH, R5_OTHER]

    section("[E] the rule: cited lines or exactly 'Not established.'")
    empty = explain(acro("26.001.10000"))
    check("E1 three slots in a fixed order; with nothing cited each holds exactly 'Not established.' with no basis "
          "and no link",
          [s["label"] for s in empty["slots"]] == ["What breaks", "Who is affected", "What you can do"]
          and all(s["lines"] == [{"text": NE}] for s in empty["slots"]) and not pd.explanation_problems(empty, []),
          empty)
    e = explain(page200, rows200)
    code_lines = [ln for ln in slot_lines(e, "What breaks") if ln.get("basis") == pd.BASIS_INSTALL_CODE]
    check("E2 Windows: two counted reports that say this update fails to install with one error code give one line, "
          "a count of counted reports out of the page's total, citing exactly those rows and their links in order",
          [ln["text"] for ln in code_lines] == [
              "2 of the 5 counted reports say installing this update fails with error 0x800f0983."]
          and code_lines[0]["cites"]["rows"] == [R1["id"], R2["id"]]
          and [lk["url"] for lk in code_lines[0]["links"]] == [R1["source_url"], R2["source_url"]]
          and not pd.explanation_problems(e, rows200), code_lines)
    copy_only = explain(page200, [R1, R3_COPY, R4_CRASH])
    check("E3 a copy is not a second report: one report and its declared re-post give no install-code line",
          not [t for t in texts(copy_only) if "0x800f0983" in t], texts(copy_only))
    single = explain(page200, [R1, R4_CRASH, R5_OTHER])
    check("E4 one report alone never makes a line, however many rows the page counts",
          not [t for t in texts(single) if "0x800f0983" in t], texts(single))
    noise = explain(page200, [R4_CRASH, R6_CRASH, R5_OTHER, R7_OTHER])
    check("E5 install context only: two crash/bugcheck rows and two rows where ANOTHER update fails to install, all "
          "carrying the code, give no line",
          not [t for t in texts(noise) if "0x800f0983" in t], texts(noise))
    unread = [dict(R1), dict(R2)]
    unread[1].pop(ef.EXCERPT_FACT, None)
    unread_e = explain(page200, unread)
    check("E6 a cited row whose stored excerpt fact is unreadable fails the whole group closed (separate reports "
          "not shown)", not [t for t in texts(unread_e) if "0x800f0983" in t], texts(unread_e))
    acro_rows = [arow(1, "Acrobat Pro 26.001.10000 install fails",
                      "Exit Code: 7 Please see specific errors below. ERROR: DW003 on my Windows desktop."),
                 arow(2, "Cannot install Acrobat Pro update 26.001.10000",
                      "The installer stopped with exit code 7 and the log names DW003 on a work laptop.")]
    ae = explain(acro("26.001.10000"), acro_rows)
    dav = {"update_entry": True, "product_id": "blackmagic-davinci", "update_version": "21.0.1",
           "update_product": "DaVinci Resolve", "update_published_at": "2026-10-01T00:00:00Z"}
    dav_rows = [ef.with_facts({"id": f"d{i}", "product_id": "blackmagic-davinci", "update_version": "21.0.1",
                               "source_type": "blackmagic_forum", "source_url": f"https://reports.test/d/{i}",
                               "report_title": "21.0.1 fails to install with error 0x800f0983",
                               "report_text_excerpt": f"installer error 0x800f0983 machine {i}"}) for i in (1, 2)]
    check("E7 Acrobat: the specific installer code in two install rows gives the version-worded line, stated under "
          "the installer's own Exit Code 7 (as the reviewed finding names it); DaVinci (no install reader) never gets one",
          texts(ae, "What breaks") == [
              "2 of the 2 counted reports say installing this version fails with installer Exit Code 7, listing "
              "specific error DW003."]
          and texts(explain(dav, dav_rows)) == [NE, NE, NE], (texts(ae), texts(explain(dav, dav_rows))))

    recs = line_records()
    pages = project_pages(recs, {vr.record_identity(recs[1]): rows200})
    p200 = pages["microsoft-windows-11|25H2|26200.200"]["explanation"]
    p100 = pages["microsoft-windows-11|25H2|26200.100"]["explanation"]
    status_line = ("Microsoft's release-health status for Windows 11 25H2, checked Dec 3, 2026, lists {n} that began "
                   "at or before this build: {builds}.")
    line200 = status_line.format(n="2 active known issues", builds="Build 26200.200 (KB5000200, this build) and Build "
                                                                   "26200.100 (KB5000100, before this build)")
    line100 = status_line.format(n="1 active known issue", builds="Build 26200.100 (KB5000100, this build)")
    check("E8 Release Health: the active issues that apply to THIS page's build (began at or before it on its build "
          "line), counted from the roll-up's rows (never the newest record's own counter), with the checked date and "
          "each issue's build placed relative to this build; an issue that began after this build is not on it; the "
          "status link",
          line200 in texts(p200, "What breaks") and line100 in texts(p100, "What breaks")
          and not [t for t in texts(p100, "What breaks") if "26200.200" in t]
          and not [t for t in texts(p200) + texts(p100) if "5 active" in t]
          and all(ln["links"][0]["url"] == "https://learn.microsoft.com/en-us/windows/release-health/"
                                           "status-windows-11-25h2"
                  for ln in slot_lines(p200, "What breaks") if ln.get("basis") == pd.BASIS_LINE_STATUS),
          (texts(p200), texts(p100)))
    span = ("Microsoft's release-health status also lists a resolved known issue that began in Build 26200.100 "
            "(KB5000100, {rel}); Microsoft marks it resolved by KB5000300{at}.")
    span_do = "Microsoft marks the known issue that began in Build 26200.100 ({rel}) as resolved by KB5000300{at}."
    # Both active issues of ROLLUP began at or before Build 26200.300, the build of the resolving KB: the remedy names them.
    both = (" Caution: Microsoft's release-health status lists 2 active known issues for this version that began at or "
            "before Build 26200.300: Build 26200.200 (KB5000200) and Build 26200.100 (KB5000100); check the official "
            "release notes before installing KB5000300.")
    p300 = pages["microsoft-windows-11|25H2|26200.300"]["explanation"]
    check("E17 a resolved issue that began IN this build is stated under 'What breaks' (began here, resolved by a KB "
          "whose build is later) and its resolving KB under 'What you can do'",
          texts(p100, "What breaks")[-1] == span.format(rel="this build", at=" (Build 26200.300, after this build)")
          and texts(p100, "What you can do") == [span_do.format(rel="this build", at=" (Build 26200.300)") + both],
          texts(p100))
    check("E18 a resolved issue that began EARLIER on this build line and is resolved by a KB whose build on this line "
          "is LATER spans this build: stated under 'What breaks' and 'What you can do'; on the build that resolves it "
          "(or a later one) it is not stated",
          texts(p200, "What breaks")[-1] == span.format(rel="before this build",
                                                        at=" (Build 26200.300, after this build)")
          and texts(p200, "What you can do") == [span_do.format(rel="before this build", at=" (Build 26200.300)")
                                                 + both]
          and not [t for t in texts(p300) if "resolved" in t] and texts(p300, "What you can do") == [NE],
          (texts(p200), texts(p300)))
    unknown = line_records()
    unknown[2]["target_kb"] = "KB5000399"
    up = project_pages(unknown, {})
    undet_one = "Microsoft also lists a known issue for Windows 11 25H2 whose applicability to this build is not established."
    later = [up["microsoft-windows-11|25H2|26200.200"]["explanation"], up["microsoft-windows-11|25H2|26200.300"]["explanation"]]
    check("E19 FAIL CLOSED: an issue that began earlier on this line, whose resolving KB has no build on this line, is "
          "never stated as applying or as resolved on the page: it is stated as applicability not established, after "
          "the active issues, and no 'What you can do' line names an update; one that began in this build still says "
          "which KB resolves it under 'What breaks', without a build, and gets no 'What you can do' line (where that "
          "KB stands against the active issues is unknown)",
          texts(later[0], "What breaks") == [line200, undet_one]
          and texts(later[1], "What breaks")[-1] == undet_one
          and not [t for e in later for t in texts(e) if "resolved" in t]
          and all(texts(e, "What you can do") == [NE] for e in later)
          and texts(up["microsoft-windows-11|25H2|26200.100"]["explanation"], "What breaks")[-1]
          == span.format(rel="this build", at="")
          and texts(up["microsoft-windows-11|25H2|26200.100"]["explanation"], "What you can do") == [NE],
          {k: eo.explanation_texts(v) for k, v in up.items()})
    foreign = line_records()
    foreign[2]["official_patch_notes_body"] = foreign[2]["official_patch_notes_body"].replace(
        "for Windows 11 25H2:", "for Windows 11 24H2:")
    fp = project_pages(foreign, {})
    check("E20 a roll-up for ANOTHER Windows version stored on the line's newest record (24H2 and 25H2 share KBs) is "
          "never cited as this version's status: no Release Health line on any page of the line",
          not [t for row in fp.values() for t in eo.explanation_texts(row) if "release-health" in t]
          and pd.release_health_line_status(foreign[2]) is None, sorted(fp))
    # Roll-ups with no resolved row, so nothing else about them fails closed: only the line keying is tested.
    active_only = ROLLUP.split("\n- Resolved:")[0]
    st24 = pd.release_health_line_status(win("26100.300", "KB5000300", "2026-12-01T00:00:00Z", version="24H2",
                                             body=active_only.replace("for Windows 11 25H2:", "for Windows 11 24H2:"),
                                             checked="2026-12-03T09:00:11Z"))
    other_branch = pd.release_health_line_status(win("26100.300", "KB5000300", "2026-12-01T00:00:00Z",
                                                     body=active_only, checked="2026-12-03T09:00:11Z"))
    st25 = eo.line_statuses({WIN: eo.product_payload(line_records())})[(WIN, "25H2", "26200")]
    newest = line_records()[2]
    caution_other_reader = pd.known_issue_caution(newest, "26100.200", st25, "24H2")
    caution_foreign_status = pd.known_issue_caution(newest, "26200.100", st24, "25H2")
    check("E21 the rule does not trust its caller's keying: another line's roll-up (another version, or the same "
          "version on another build branch) handed to a page prints no Release Health line; the caution names only "
          "the newer release for a reader on another line, and does not read a roll-up that is not the newer "
          "release's own line's",
          st24 is not None and texts(explain(page200, [], line_status=st24)) == [NE, NE, NE]
          and other_branch is not None and texts(explain(page200, [], line_status=other_branch)) == [NE, NE, NE]
          and texts(explain(page200, [], line_status=dict(other_branch, branch="26200")), "What breaks")[0]
          .startswith("Microsoft's release-health status for Windows 11 25H2, checked Dec 3, 2026, lists 2 active")
          and caution_other_reader == ("Microsoft's release-health status lists known issues for Windows 11 25H2 "
                                       "(Build 26200.300)." + pd.CAUTION_TAIL)
          and caution_foreign_status == pd.CAUTION_LINE_UNREAD.format(vendor="Microsoft", product="Windows 11",
                                                                      line="25H2") + pd.CAUTION_TAIL
          and pd.caution_shape_ok(caution_other_reader) and pd.caution_shape_ok(caution_foreign_status),
          (caution_other_reader, caution_foreign_status))
    ordered = eo.product_payload(line_records())
    unsorted = eo.line_statuses({WIN: list(reversed(ordered))})
    check("E22 the line's newest record is chosen by release time inside line_statuses, whatever order the caller "
          "passes (oldest first reads the same roll-up as newest first)",
          unsorted == eo.line_statuses({WIN: ordered}) and unsorted
          and unsorted[(WIN, "25H2", "26200")]["record"] == newest["permalink"], unsorted)
    stale = line_records()
    stale[0]["official_patch_notes_body"] += ("\n\nMicrosoft Release Health status (official) for Windows 11 25H2: "
                                              "0 active known issue(s), 0 resolved, 0 safeguard hold(s).")
    stale[0]["official_body_last_checked"] = "2026-10-02T00:00:00Z"
    sp = project_pages(stale, {})["microsoft-windows-11|25H2|26200.100"]["explanation"]
    check("E9 only the line's NEWEST record is read: an older record's own roll-up and its frozen counters "
          "(present: false, 0 active) never reach any page of the line",
          line100 in texts(sp, "What breaks")
          and not [t for t in texts(sp) if "no active known issue" in t or "Oct 2, 2026" in t], texts(sp))
    tie = line_records()
    tie.append(win("26200.301", "KB5000301", "2026-12-01T00:00:00Z"))
    tp = project_pages(tie, {})
    check("E10 a tie on the line's newest release time fails closed: no Release Health line on any page of the line",
          not [t for row in tp.values() for t in texts(row.get("explanation") or {"slots": []})
               if "release-health" in t], [texts(r["explanation"]) for r in tp.values() if "explanation" in r][:2])
    cut = line_records()
    # A cut-short roll-up as the adapter writes it: the header counts every issue, the rows stop short of it.
    cut[2]["official_patch_notes_body"] = cut[2]["official_patch_notes_body"].replace(
        "2 active known issue(s), 1 resolved", "4 active known issue(s), 1 resolved")
    cut[2]["official_patch_notes_body"] += "\n- …and 2 more known issue(s) on the official status page."
    cut_expl = project_pages(cut, {})["microsoft-windows-11|25H2|26200.200"]["explanation"]
    cut_line = texts(cut_expl, "What breaks")
    bad = line_records()
    bad[2]["official_patch_notes_body"] += "\n- Active: something the row grammar cannot read"
    bad_pages = project_pages(bad, {})
    check("E11 a cut-short roll-up states the issues it lists by build and the issues it cut as applicability not "
          "established (never dropped, never counted as applying), and no 'What you can do' line names an update; a "
          "bullet the grammar cannot read gives no Release Health line at all",
          cut_line == [line200, span.format(rel="before this build", at=" (Build 26200.300, after this build)"),
                       "Microsoft also lists 2 known issues for Windows 11 25H2 whose applicability to this build is "
                       "not established."]
          and texts(cut_expl, "What you can do") == [NE]
          and not [t for row in bad_pages.values() for t in eo.explanation_texts(row) if "release-health" in t],
          (cut_line, list(bad_pages)))
    # The 24H2 release is OLDER than the 25H2 line's newest, so a rule that merged the lines would hand it 25H2's.
    other = line_records() + [win("26100.400", "KB5000400", "2026-11-15T00:00:00Z", version="24H2")]
    tool = {"update_entry": True, "product_id": "tool", "update_product": "Tool", "update_version": "1.0",
            "update_published_at": "2026-12-01T00:00:00Z", "official_patch_notes_body": ROLLUP,
            "official_body_last_checked": "2026-12-03T00:00:00Z", "permalink": "/updates/v/tool/1.0/"}
    op = project_pages(other + [tool], {})
    check("E12 each servicing line reads its own roll-up: a 24H2 page whose line has none gets no line (never 25H2's), "
          "and a product that is not published per servicing line never gets one",
          "microsoft-windows-11|24H2|26100.400" not in op and "tool|1.0|" not in op, sorted(op))
    reason = {"id": "obs:r1", "verdict": "WAIT", "scope": "if you use macOS 27.2", "fixed_in": "33.0.0",
              "reason": "A reviewed reason."}
    obs = {"update_entry": True, "product_id": "obs-studio", "update_product": "OBS Studio", "update_version": "32.2.2",
           "update_source_name": "OBS Project"}
    printed = {"verdict": "WAIT", "scope": "if you use macOS 27.2", "reasons": ["obs:r1"], "body": "x"}
    rv = explain(obs, [], printed=printed, reasons=[reason], fixed_reason_ids=["obs:r1"])
    check("E13 a reviewed finding the verdict prints: a pointer, its reviewed scope and, where the verdict box prints "
          "it, where it was fixed; nothing without a printed verdict",
          texts(rv) == [pd.EXPLAIN_REVIEWED_WHAT,
                        "The reviewed finding stated with the verdict above applies if you use macOS 27.2.",
                        "The verdict above states that the reviewed problem was fixed in OBS Studio 33.0.0."]
          and texts(explain(obs, [], printed=None, reasons=[reason], fixed_reason_ids=["obs:r1"])) == [NE, NE, NE]
          and texts(explain(obs, [], printed=printed, reasons=[reason]))[-1] == NE, texts(rv))
    menu = {"id": "obs:r2", "verdict": "WAIT", "scope": "if you use the menu-bar icon on macOS 27",
            "reason": "Another reviewed reason."}
    two = dict(printed, reasons=["obs:r1", "obs:r2"])
    rv2 = explain(obs, [], printed=two, reasons=[reason, menu], fixed_reason_ids=["obs:r1"])
    unscoped = explain(obs, [], printed=two, reasons=[dict(reason, scope=""), menu], fixed_reason_ids=["obs:r1"])
    shared = explain(obs, [], printed=two, reasons=[reason, dict(menu, scope=reason["scope"])],
                     fixed_reason_ids=["obs:r1"])
    check("E23 several reviewed findings: the fixed-in line names WHICH finding was fixed by its scope; one with no "
          "scope, or a scope it shares with another finding, gets no fixed-in line (it would read as all of them)",
          texts(rv2, "What you can do") == ["The verdict above states that the reviewed problem that applies if you "
                                            "use macOS 27.2 was fixed in OBS Studio 33.0.0."]
          and texts(unscoped, "What you can do") == [NE] and texts(shared, "What you can do") == [NE],
          (texts(rv2), texts(unscoped), texts(shared)))
    check("E24 several reviewed findings: each scope line says how many of them it covers, never 'the reviewed "
          "finding' as if there were one",
          texts(rv2, "Who is affected") == [
              "One of the 2 reviewed findings stated with the verdict above applies if you use macOS 27.2.",
              "One of the 2 reviewed findings stated with the verdict above applies if you use the menu-bar icon on "
              "macOS 27."]
          and texts(shared, "Who is affected") == [
              "2 of the 2 reviewed findings stated with the verdict above apply if you use macOS 27.2."],
          (texts(rv2, "Who is affected"), texts(shared, "Who is affected")))
    life = {"id": "w:kb:withdrawn", "kb": "KB5000200", "relationship": "withdrawn_for_new_installs",
            "replacement_kb": "KB5000201", "replacement_builds": ["26100.201", "26200.201"],
            "official_url": "https://support.microsoft.com/example", "verified_at": "2026-11-06"}
    avoid = explain(page200, [], printed={"verdict": "AVOID", "scope": "for new installations", "reasons": []},
                    lifecycle_entry=life)
    sec = explain(page200, [], printed={"verdict": "SECURITY UPDATE", "scope": "", "reasons": []},
                  lifecycle_entry=life)
    late = line_records()
    late[2]["official_patch_notes_body"] = "Windows 11 25H2 cumulative update.\n\n" + rollup([("26200.300", "KB5000300")])
    st_late = eo.line_statuses({WIN: eo.product_payload(late)})[(WIN, "25H2", "26200")]
    avoid_st = explain(page200, [], printed={"verdict": "AVOID", "scope": "for new installations", "reasons": []},
                       lifecycle_entry=life, line_status=st_late)
    check("E14 an official withdrawal behind a printed AVOID: whom it covers and the replacement on this page's build "
          "line, with the support article; 'What breaks' stays not established (no reason is stored); no AVOID, "
          "no line",
          texts(avoid_st)[1:] == ["Microsoft's withdrawal applies to new installations of KB5000200.",
                                  "Microsoft names KB5000201 (Build 26200.201) as its replacement."]
          and texts(sec) == [NE, NE, NE] and not pd.explanation_problems(avoid_st, []), texts(avoid_st))
    remedy = span_do.format(rel="this build", at=" (Build 26200.300)")
    at_expl, at_build = remedy_page([("26200.300", "KB5000300")])
    check("E25 an active issue that began EXACTLY at the build of the remedy KB: the remedy line names it, by build and "
          "KB, in the same line (structured fields only, never Microsoft's title), and the guard passes it",
          at_build == [remedy + " Caution: Microsoft's release-health status lists an active known issue for this "
                                "version that began at or before Build 26200.300: Build 26200.300 (KB5000300); check "
                                "the official release notes before installing KB5000300."]
          and not pd.explanation_problems(at_expl, []), at_build)
    in_expl, inside = remedy_page([("26200.200", "KB5000200")])
    check("E26 an active issue that began BEFORE the remedy build (the remedy is later, inside the active issue's "
          "window): the remedy line names it in the same line",
          inside == [remedy + " Caution: Microsoft's release-health status lists an active known issue for this "
                              "version that began at or before Build 26200.300: Build 26200.200 (KB5000200); check "
                              "the official release notes before installing KB5000300."]
          and not pd.explanation_problems(in_expl, []), inside)
    _e, later = remedy_page([("26200.400", "KB5000400")])
    _e, none_active = remedy_page([])
    no_status = explain(page200, [], printed={"verdict": "AVOID", "scope": "for new installations", "reasons": []},
                        lifecycle_entry=life)
    cut_do = texts(project_pages(cut, {})["microsoft-windows-11|25H2|26200.200"]["explanation"], "What you can do")
    check("E27 no caution when every active issue began after the remedy build or none is active; FAIL CLOSED where it "
          "cannot be decided: a Windows replacement with no readable roll-up, or a cut-short roll-up, gets no 'What "
          "you can do' line that names an update",
          later == [remedy] and none_active == [remedy] and texts(no_status, "What you can do") == [NE]
          and cut_do == [NE], (later, none_active, texts(no_status), cut_do))
    declared = dict(obs, official_notes_known_issue="declared",
                    official_patch_notes_source_url="https://github.com/obsproject/obs-studio/releases/tag/32.2.2")
    check("E15 a vendor release-notes warning on THIS release: a pointer to the warning the verdict box prints, with "
          "the notes link; another value names nothing",
          texts(explain(declared), "What breaks") == [pd.EXPLAIN_NOTES_DECLARED.format(vendor="OBS Project")]
          and texts(explain(dict(obs, official_notes_known_issue="not_declared"))) == [NE, NE, NE])
    before = copy.deepcopy((page200, rows200))
    explain(page200, rows200)
    check("E16 the rule decides and changes nothing it reads: the record and its counted rows are unchanged",
          (page200, rows200) == before)

    section("[C] the newer-release caution names whose release it is")
    newer = pages["microsoft-windows-11|25H2|26200.100"]["newer"]
    check("C1 Release Health: the caution names the version as a whole (this page's build's and the newer one's) and "
          "the builds Microsoft says the active issues began in, placed relative to the READER's build",
          newer["caution"] == ("Microsoft's release-health status lists 2 active known issues for Windows 11 25H2 as a "
                               "whole, the version of this page's build and of the newer one. By Microsoft's account, "
                               "they began in Build 26200.200 (KB5000200, after this build) and Build 26200.100 "
                               "(KB5000100, this build). Review the official release notes before upgrading.")
          and newer["known_issue"] is True and not eo.caution_problems(newer), newer)
    notes_t = {"product_id": "tool", "update_product": "Tool", "update_version": "2.0",
               "official_notes_known_issue": "declared", "update_source_name": "Vendor"}
    check("C2 release notes: the caution names the newer release itself",
          pd.known_issue_caution(notes_t) == "Vendor's release notes for Tool 2.0 identify a known issue in that "
                                             "release. Review the official release notes before upgrading.")
    old = "Microsoft has documented a known issue affecting this version. Review the official release notes before " \
          "upgrading."
    check("C3 the old caution, which named no release, is refused by the guard QA runs",
          not pd.caution_shape_ok(old) and bool(eo.caution_problems(dict(newer, caution=old)))
          and bool(eo.public_text_problems({"newer": dict(newer, caution=old)}, [])))
    flags = [pd.vendor_known_issue(r) for r in ({"official_notes_known_issue": "declared"},
                                                {"official_known_issues_present": True},
                                                {"official_known_issues_present": False}, {})]
    check("C4 the known-issue FLAG is unchanged (G85's consumer contract and the assessment basis read it): declared "
          "or Release Health true, nothing else", flags == [True, True, False, False], flags)

    section("[G] the guard refuses what the rule does not write")
    good = explain(page200, rows200)

    def mutate(fn):
        x = copy.deepcopy(good)
        fn(x)
        return pd.explanation_problems(x, rows200)

    code_at = next(i for i, ln in enumerate(good["slots"][0]["lines"]) if ln.get("basis") == pd.BASIS_INSTALL_CODE)
    cases = {
        "slot order": lambda x: x["slots"].reverse(),
        "empty slot": lambda x: x["slots"][1].update(lines=[]),
        "uncited prose": lambda x: x["slots"][1].update(lines=[{"text": "Most people are fine."}]),
        "not-established beside a cited line": lambda x: x["slots"][0]["lines"].append({"text": NE}),
        "unknown basis": lambda x: x["slots"][1].update(lines=[{"text": "t", "basis": "issue_bucket", "cites": {"a": 1}}]),
        "cites nothing": lambda x: x["slots"][0]["lines"][code_at].update(cites={}),
        "row not counted": lambda x: x["slots"][0]["lines"][code_at]["cites"].update(rows=[R1["id"], "elsewhere"]),
        "one row": lambda x: x["slots"][0]["lines"][code_at]["cites"].update(rows=[R1["id"]], count=1),
        "wrong total": lambda x: x["slots"][0]["lines"][code_at].update(
            text="2 of the 9 counted reports say installing this update fails with error 0x800f0983."),
        "wrong links": lambda x: x["slots"][0]["lines"][code_at]["links"].reverse(),
        "http link": lambda x: x["slots"][0]["lines"][code_at]["links"][0].update(url="http://reports.test/1"),
    }
    missed = [k for k, fn in cases.items() if not mutate(fn)]
    check("G1 explanation_problems refuses another slot order, an empty slot, uncited prose, 'Not established.' "
          "beside a cited line, an unknown basis, a line citing nothing, a row the page does not count, a single "
          "row, a wrong total, links that are not the cited rows' and a non-https link; the rule's own output passes",
          not missed and not pd.explanation_problems(good, rows200), missed)
    words = ["users", "people", "independently", "confirmed", "incidents", "safe", "caused", "causes"]
    # On a pointer line, which no template check covers, so ONLY the word check can refuse it.
    pointer = {"text": "The reviewed finding stated with the verdict above applies when installing it.",
               "basis": pd.BASIS_REVIEWED_FINDING, "cites": {"reasons": ["r"]}}
    let_through = [w for w in words if not mutate(lambda x, w=w: x["slots"][1].update(
        lines=[dict(pointer, text=pointer["text"][:-1] + f" for {w}.")]))]
    let_through += ["(the clean pointer itself was refused)"] if mutate(
        lambda x: x["slots"][1].update(lines=[dict(pointer)])) else []
    check("G2 each forbidden word, written out here, is refused: a count of reports is not a count of people or "
          "incidents, and nothing is called safe or caused", not let_through, let_through)
    leak = {"url": "/x/", "explanation": copy.deepcopy(good)}
    leak["explanation"]["slots"][1]["lines"] = [{"text": "Reposting my earlier question KB5000200 failed to install "
                                                 "with error 0x800f0983 today.", "basis": pd.BASIS_REVIEWED_FINDING,
                                                 "cites": {"reasons": ["r"]}}]
    check("G3 QA's guard runs the explanation checks and refuses a line reproducing a stored report title",
          any(p.startswith("explanation:") for p in eo.public_text_problems(
              {"url": "/x/", "explanation": {"slots": []}}, rows200))
          and any("report_title" in p for p in eo.public_text_problems(leak, rows200)))

    def http_on(expl, basis, rows):
        x = copy.deepcopy(expl)
        hit = [ln for s in x["slots"] for ln in s["lines"] if ln.get("basis") == basis and ln.get("links")]
        for ln in hit:
            ln["links"][0]["url"] = "http://" + ln["links"][0]["url"].split("://", 1)[1]
        return bool(hit) and bool(pd.explanation_problems(x, rows))
    check("G4 a non-https link is refused on a Release Health line and on a withdrawal line too (only the link check "
          "covers those lines), and the rule's own lines pass",
          http_on(p200, pd.BASIS_LINE_STATUS, rows200) and http_on(avoid, pd.BASIS_WITHDRAWAL, [])
          and not pd.explanation_problems(p200, rows200) and not pd.explanation_problems(avoid, []))
    uncounted = copy.deepcopy(good)
    uncounted["slots"][0]["lines"][code_at]["cites"]["rows"] = [R1["id"], "elsewhere"]
    said = pd.explanation_problems(uncounted, rows200)
    check("G5 a cited row the page does not count is REPORTED by the guard as such (no exception, no other message)",
          said == ["What breaks: an install-code line cites rows this page does not count: "
                   f"{[R1['id'], 'elsewhere']}"], said)

    def remedy_mutant(expl, fn):
        x = copy.deepcopy(expl)
        fn(next(ln for ln in x["slots"][2]["lines"] if ln.get("basis")))
        return pd.explanation_problems(x, [])
    clean = remedy_page([])[0]
    g6 = {
        "caution removed": remedy_mutant(at_expl, lambda ln: ln.update(text=ln["text"].split(" Caution:")[0])),
        "caution names another build": remedy_mutant(in_expl, lambda ln: ln.update(
            text=ln["text"].replace("Build 26200.200 (KB5000200)", "Build 26200.250 (KB5000250)"))),
        "remedy check removed": remedy_mutant(at_expl, lambda ln: [ln["cites"].pop(k) for k in
                                                                    ("remedy", "active_on_line")]),
        "active issue dropped from the citation": remedy_mutant(at_expl, lambda ln: ln["cites"].update(
            active_on_line=[])),
        "caution where none applies": remedy_mutant(clean, lambda ln: ln.update(text=ln["text"] + " Caution: x")),
    }
    check("G6 the guard re-derives the remedy rule from each line's citation: it refuses a remedy line whose caution is "
          "missing or names another build, one naming an update with no active-issue check, one citing other active "
          "issues than the Release Health line, and a caution where none applies; the rule's own lines pass",
          all(g6.values()) and not pd.explanation_problems(clean, [])
          and not pd.explanation_problems(at_expl, []), {k: v[:1] for k, v in g6.items()})

    section("[T] the shipped include and layout")
    ex_row = {"url": "/x/", "explanation": p200}
    site = {"data": {"evidence_overview_projection": {"schema_version": 1, "pages": {
        "microsoft-windows-11|25H2|26200.200": ex_row}}}}
    tpl = "{% include patch-evidence-overview.html part='explain' record=page %}"
    page = {"product_id": WIN, "update_version": "25H2", "target_build": "26200.200"}
    out = render_cases({"with": {"template": tpl, "site": site, "page": page},
                        "none": {"template": tpl, "site": {"data": {}}, "page": page},
                        "norow": {"template": tpl, "site": site, "page": dict(page, target_build="26200.999")}}) or {}
    html = out.get("with", "")
    vis = re.sub(r"\(\s+", "(", re.sub(r"\s+([.,)])", r"\1", visible(html)))
    check("T1 the include prints the three labelled slots in order, each line escaped, the install-code line with "
          "its numbered report links and the status line with its link",
          vis == ("What breaks: 2 of the 5 counted reports say installing this update fails with error 0x800f0983. "
                  "(counted reports: 1, 2) Microsoft&#39;s release-health status for Windows 11 25H2, checked Dec 3, "
                  "2026, lists 2 active known issues that began at or before this build: Build 26200.200 (KB5000200, "
                  "this build) and Build 26200.100 (KB5000100, before this build). (Microsoft release-health status) Microsoft&#39;s release-health status also lists a resolved "
                  "known issue that began in Build 26200.100 (KB5000100, before this build); Microsoft marks it "
                  "resolved by KB5000300 (Build 26200.300, after this build). (Microsoft release-health status) Who is "
                  "affected: Not established. What you can do: Microsoft marks the known issue that began in Build "
                  "26200.100 (before this build) as resolved by KB5000300 (Build 26200.300). Caution: Microsoft&#39;s "
                  "release-health status lists 2 active known issues for this version that began at or before Build "
                  "26200.300: Build 26200.200 (KB5000200) and Build 26200.100 (KB5000100); check the official release "
                  "notes before installing KB5000300. (Microsoft release-health status)")
          and f'href="{R1["source_url"]}"' in html and 'aria-label="What breaks, who is affected, what you can do"'
          in html, vis if html else out)
    check("T2 FAIL CLOSED: no projection or no row for the page -> the include prints nothing at all",
          out.get("none", "x") == "" and out.get("norow", "x") == "", out)
    body = LAYOUT.read_text(encoding="utf-8")
    line = next((ln for ln in body.splitlines() if "part='explain'" in ln), "")
    check("T3 the layout prints the block once, right after the community evidence card closes and before the "
          "assessment, on the existing plain include line (so a page with no row renders byte-identical)",
          body.count("part='explain'") == 1
          and line.strip().startswith("</div>{% include patch-evidence-overview.html part='explain' record=page %}"
                                      "{% include patch-evidence-overview.html part='assessment' record=page %}"), line)
    inc_src = INCLUDE.read_text(encoding="utf-8")
    check("T4 the include writes no heading element, and its comment block holds no literal Liquid tag",
          not re.search(r"<h[1-6]\b", inc_src)
          and "{%" not in inc_src.split("{%- endcomment -%}", 1)[0].split("{%- comment -%}", 1)[1])

    section("[D] data the rule depends on")
    sources = yaml.safe_load(SOURCES.read_text(encoding="utf-8"))
    templates = {str(((s or {}).get("ingestion") or {}).get("status_url_template") or "")
                 for s in (sources if isinstance(sources, list) else (sources or {}).get("sources") or [])
                 if isinstance(s, dict)} - {""}
    check("D1 the status link template is the adapter's own status_url_template", templates == {pd.RH_STATUS_URL},
          templates)

    section("[K] this tree (one check per property)")
    records, groups = vp.load_inputs(_AUX)
    reasons, lifecycle, _problems = vp.load_fact_files(_AUX)
    verdict, _ = vp.project(records, groups, reasons, lifecycle)
    proj = eo.project(records, groups, verdict["pages"], reasons, eo.load_reviewed(_AUX / "_data" / eo.REVIEWED_NAME),
                      eo.split_products_from(_AUX), lifecycle=lifecycle)["pages"]
    by_key = {vp.page_key(r): r for r in records}
    rows_of = {k: groups.get(vr.record_identity(by_key[k]), []) for k in proj}
    bad = {k: pd.explanation_problems(row["explanation"], rows_of[k]) + eo.public_text_problems(row, rows_of[k])
           for k, row in proj.items() if "explanation" in row}
    bad = {k: v for k, v in bad.items() if v}
    check("K1 every page's explanation passes the guard QA runs", not bad, list(bad.items())[:3])
    reported = [k for k in proj if rows_of[k]]
    check("K2 every page with counted reports carries the block", all("explanation" in proj[k] for k in reported),
          [k for k in reported if "explanation" not in proj[k]][:5])
    wrong = []
    for k, row in proj.items():
        for ln in all_lines(row):
            if ln.get("basis") != pd.BASIS_INSTALL_CODE:
                continue
            rec = by_key[k]
            for rid in ln["cites"]["rows"]:
                r = next((x for x in rows_of[k] if x.get("id") == rid), None)
                info = (producer.windows_install_row(r, rec) if rec.get("product_id") == WIN
                        else producer.acrobat_install_row(r, rec["product_id"], str(rec.get("update_version"))))\
                    if r else {}
                if not info.get("ok") or ln["cites"]["code"] not in info.get("codes", []):
                    wrong.append((k, rid))
    check("K3 every install-code line cites only counted rows of its page that the install-context reader reads as "
          "this update failing to install with that very code", not wrong, wrong[:5])
    newest = {}
    for rec in eo.product_payload([r for r in records if r.get("product_id") == WIN]):
        newest.setdefault(eo.line_key(rec), rec)
    off = []
    for k, row in proj.items():
        for ln in all_lines(row):
            if ln.get("basis") == pd.BASIS_LINE_STATUS:
                top = newest.get(eo.line_key(by_key[k]))
                if top is None or ln["cites"]["record"] != str(top.get("permalink")):
                    off.append(k)
    check("K4 every Release Health line is read from the newest record of the page's own servicing line, and only "
          "Windows 11 pages carry one", not off and all(k.startswith(WIN + "|") for k, row in proj.items()
                                                        if any(ln.get("basis") == pd.BASIS_LINE_STATUS
                                                               for ln in all_lines(row))), off[:5])
    # Whether any newer release declares a known issue TODAY is vendor data (Microsoft resolving the last active issue
    # on every line leaves none), so the property is checked on three populations that never depend on it: every note
    # on this tree against its own target record; the notes that declare one today; and this tree's own records with
    # every note's target made to declare one (Release Health on Windows, release notes elsewhere), re-projected.
    def renamed(n):
        return not (pd.caution_shape_ok(n.get("caution")) and "affecting this version" not in n["caution"])

    by_link = {str(r.get("permalink")): r for r in records if r.get("permalink")}
    notes = {k: row["newer"] for k, row in proj.items() if isinstance(row.get("newer"), dict)}
    k5_status = eo.line_statuses({WIN: eo.product_payload([r for r in records if r.get("product_id") == WIN])})
    flag_off = [k for k, n in notes.items() if n.get("url") not in by_link
                or n.get("known_issue") is not eo.vendor_known_issue(
                    by_link[n["url"]], k5_status.get(eo.line_key(by_link[n["url"]])))]
    old_today = [k for k, n in notes.items() if n.get("known_issue") is True and renamed(n)]
    targets = {n.get("url") for n in notes.values()} & set(by_link)
    # Windows Release Health is read per BUILD from the line's newest roll-up (never a record's frozen flag): a
    # Windows target "declares" when its line's roll-up lists an active issue that began at or before its build.
    declaring = declare_release_health([dict(r, official_notes_known_issue="declared")
                                        if str(r.get("permalink")) in targets and r.get("product_id") != WIN else r
                                        for r in records])
    dproj = eo.project(declaring, groups, verdict["pages"], reasons,
                       eo.load_reviewed(_AUX / "_data" / eo.REVIEWED_NAME), eo.split_products_from(_AUX),
                       lifecycle=lifecycle)["pages"]
    dnotes = {k: row["newer"] for k, row in dproj.items() if isinstance(row.get("newer"), dict)}
    old_declared = [k for k, n in dnotes.items() if n.get("known_issue") is not True or renamed(n)]
    check("K5 every newer-release note whose release declares a known issue names whose release it is (no note keeps "
          "the old wording): each note's known-issue flag is its own target record's, the notes that declare one on "
          "this tree are renamed, and with every target made to declare one, every note is renamed",
          notes and dnotes.keys() == notes.keys() and not flag_off and not old_today and not old_declared,
          {"notes": len(notes), "declaring_today": sum(n.get("known_issue") is True for n in notes.values()),
           "flag_off": flag_off[:3], "old_today": old_today[:3], "old_declared": old_declared[:3]})
    labels = {k: {str(r.get(f) or "").strip().lower() for r in rows_of[k] for f in ("issue_bucket", "issue_theme",
                                                                                    "severity")} - {""}
              for k in proj}
    leaked = [k for k, row in proj.items() for t in eo.explanation_texts(row)
              if any(re.search(rf"\b{re.escape(lab)}\b", t.lower()) for lab in labels[k] if len(lab) > 3)]
    check("K6 no explanation line repeats a row's issue bucket, theme or severity label (excluded bases)",
          not leaked, leaked[:5])

    statuses = eo.line_statuses({WIN: eo.product_payload([r for r in records if r.get("product_id") == WIN])})
    unwarned, remedies = [], 0
    for k, row in proj.items():
        for ln in (row.get("explanation") or {"slots": [{}, {}, {}]})["slots"][2].get("lines") or []:
            if not pd.REMEDY_TOKEN_RE.search(ln.get("text", "")):
                continue
            remedies += 1
            st = statuses.get(eo.line_key(by_key[k]))
            build = (ln.get("cites") or {}).get("remedy", {}).get("build", "")
            if st is None:
                unwarned.append((k, "no roll-up", ln["text"][:60]))
                continue
            # A line whose roll-up lists no active issue at all has nothing to name, whatever the update's build
            # (pd.remedy_caution: "" before it reads the build); it must carry no caution. Any active issue on the
            # line and the update's build on this line must be known, or the line must not exist.
            if st["active"] == 0 and not [i for i in st["issues"] if i["state"] == "active"]:
                if "Caution:" in ln["text"]:
                    unwarned.append((k, "caution with no active issue", ln["text"][-120:]))
                continue
            if not re.fullmatch(r"\d+\.\d+", build or ""):
                unwarned.append((k, "no build", ln["text"][:60]))
                continue
            due = [i for i in st["issues"] if i["state"] == "active"
                   and i["build"].split(".")[0] == build.split(".")[0]
                   and int(i["build"].split(".")[1]) <= int(build.split(".")[1])]
            if any(f"Build {i['build']} ({i['kb']})" not in ln["text"] for i in due) or bool(due) != ("Caution:" in
                                                                                                    ln["text"]):
                unwarned.append((k, ln["text"][-120:]))
    check("K7 every 'What you can do' line on this tree that names an update names, in the same line, each active "
          "Release Health issue of its servicing line that began at or before that update's build (re-read here "
          "from the line's newest record), and no other line carries a caution", remedies and not unwarned,
          (remedies, unwarned[:3]))

    print()
    print("=" * 96)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed checks:")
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
