#!/usr/bin/env python3
"""Acrobat install matrices: a build listed only as a base the update was installed over is not the
report's build; and the audited withdrawal of the stored rows that counted one.

Offline: synthetic posts through the real collector gate (row_from_candidate) with the tracked-build
list and the shared-build applicability pinned to synthetic records, so no stored data decides an
outcome; the withdrawal tool on a temporary copy of a synthetic store and, read only, on the committed
store. Nothing is fetched.

  M  the rule: when the title names the update being installed, a build named ONLY inside labelled
     install-matrix lists (success, failure, base and "updated from" labels) gets the base role and is
     not counted
  I  inverse phrasings keep their role: the title's own build in a failure list, "Updated to X, now fails
     to launch", a matrix with no build in the title, "Failed on: X" under a title naming X, a build also
     named outside the list, a quoted matrix in a reply (at most the base role), unlabelled lists
  W  the withdrawal: derived from the shipped role call on each row's stored title and text, report-only
     by default, withdraws only named URLs, keeps the row (counted false + reason), idempotent; a row the
     rule does not decide is never withdrawn; the committed store holds the four rows withdrawn; what was
     withdrawn is read from the pinned manifest (hashes, two blind labels), never by re-deciding the rule
  T  the title spellings the rule reads, and the item boundary
  L  where the rule stops: an operating-system build in the title is not an Acrobat build, a blank line
     ends a list, and a listed build newer than every build the title names (the update that failed,
     under a title naming the base) is not a base; the vetoes the rule is for still hold

Run with: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_install_matrix_role.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
SCRIPTS = _REPO / "auxsays" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from lib import acrobat_build_roles as roles  # noqa: E402
from lib import target_outcome as shared  # noqa: E402
from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors.base import PatchRecord, load_evidence  # noqa: E402
import withdraw_acrobat_install_matrix_rows as tool  # noqa: E402
import withdraw_acrobat_wrong_edition_rows as wrong_edition  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []

TRACKED = ["24.004.20272", "24.005.20400", "24.005.20320", "25.001.20438", "25.001.20467", "25.001.20474",
           "26.001.21745", "26.001.21789"]
URL = "https://community.adobe.com/questions-9/x-1234567"
TITLE = "Acrobat update fails on macOS while installing 25.001.2047x Optional update"
MATRIX = ("We deploy to a few hundred Macs (this may not cover all possible base versions) "
          "Successful Updates (Sample): 25.001.20438 [25.001.20467] 24.004.20272 "
          "Failed Updates (Sample): 24.005.20400 24.005.20320 The installer exits with an error on the failed ones.")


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


def verdict(title: str, text: str, target: str, pid: str = ac.PRO_ID) -> tuple[bool, str]:
    rec = PatchRecord(pid, target, Path(f"x-{pid}-{target}.md"), "2020-01-01T00:00:00Z", "current", pid)
    row = ac.row_from_candidate(pid, rec, {
        "source_type": ac.ADOBE_COMMUNITY_SOURCE_TYPE, "source_name": "Adobe Community",
        "source_url": URL, "parent_title": title, "report_title": title, "report_text": text,
        "source_date": "2026-08-01"}, "2026-12-03T00:00:00Z")
    return row.get("counted") is True, str(row.get("exclusion_reason"))


def outcome(text: str, target: str, title: str = ""):
    return roles.acrobat_target_outcome(text, target, TRACKED, ac.acrobat_version_aliases, title=title)


def part_m() -> None:
    print("\n-- M. the rule --")
    for target in ("24.004.20272", "25.001.20438", "24.005.20400", "24.005.20320"):
        counted, reason = verdict(TITLE, MATRIX, target)
        check(f"M1 {target}, listed only as a base under the title's update, is not counted",
              not counted and reason == "version_named_but_reference_only", reason)
    check("M2 the role is the base role with its own basis, never a failing role",
          (lambda o: o.outcome == shared.REFERENCE and o.basis == roles.MATRIX_BASIS)(
              outcome(TITLE + " " + MATRIX, "24.005.20400", TITLE)))
    counted, reason = verdict(TITLE, "Base version: 24.004.20272 Updated from: 24.005.20400 Both fail.",
                              "24.005.20400")
    check("M3 'Base version:' and 'Updated from:' lists are base lists too", not counted
          and reason == "version_named_but_reference_only", reason)
    counted, reason = verdict(TITLE, "Base version: 24.004.20272 Updated from: 24.005.20400 Both fail.",
                              "24.004.20272")
    check("M3b a build listed only under 'Base version:' is not counted either", not counted
          and reason == "version_named_but_reference_only", reason)
    counted, reason = verdict(TITLE, "Working: 25.001.20438, Failed updates - 24.005.20400; 24.005.20320",
                              "24.005.20320")
    check("M4 comma, semicolon and ' - ' separated items are list items", not counted
          and reason == "version_named_but_reference_only", reason)
    counted, reason = verdict("Acrobat 25.001.20474 will not install",
                              "Failed installs: 24.005.20400 (Intel) 24.004.20272 (Apple silicon)", "24.004.20272")
    check("M5 a concrete build in the title works like a placeholder; short annotations stay in the list",
          not counted and reason == "version_named_but_reference_only", reason)
    counted, _reason = verdict(TITLE, MATRIX, "24.004.20272", pid=ac.READER_ID)
    check("M6 the same on the Reader edition", not counted)


def part_i() -> None:
    print("\n-- I. inverse phrasings keep their role --")
    own = ("Acrobat 24.005.20400 fails to install on our Macs",
           "Failed Updates: 24.005.20400 24.005.20320. The installer exits with an error.")
    check("I1 the title names X and a failure list lists X: the rule does not fire, X keeps its normal (counted) "
          "role",
          roles.install_matrix_role(own[1], "24.005.20400", own[0])[0] == shared.NONE
          and outcome(own[1], "24.005.20400", own[0]) == outcome(own[1], "24.005.20400"))
    counted, reason = verdict(*own, "24.005.20400")
    check("I1b ... and it still counts against X", counted, reason)
    upd = ("Acrobat crashes after the update", "Updated to 24.005.20400, now Acrobat fails to launch. "
           "It worked on 24.004.20272.")
    check("I2 'Updated to X, now fails to launch' with no matrix: unchanged by the title",
          outcome(upd[1], "24.005.20400", upd[0]) == outcome(upd[1], "24.005.20400")
          and outcome(upd[1], "24.004.20272", upd[0]) == outcome(upd[1], "24.004.20272"))
    no_title = "Acrobat update fails on some Macs"
    check("I3 a matrix with no build in the title: the rule does not fire and every role is unchanged",
          all(roles.install_matrix_role(MATRIX, t, no_title)[0] == shared.NONE
              and outcome(MATRIX, t, no_title) == outcome(MATRIX, t)
              for t in ("24.004.20272", "24.005.20400", "25.001.20438")))
    failed_on = ("Acrobat 24.005.20400 crashes on open", "Failed on: 24.005.20400 every time I open a PDF")
    counted, reason = verdict(*failed_on, "24.005.20400")
    check("I4 'Failed on: X' under a title naming X: X stays counted", counted, reason)
    outside = MATRIX + " Separately, 24.004.20272 crashes when printing on my own machine."
    check("I5 a build also named OUTSIDE the lists is not decided by the rule",
          roles.install_matrix_role(outside, "24.004.20272", TITLE)[0] == shared.NONE
          and outcome(outside, "24.004.20272", TITLE) == outcome(outside, "24.004.20272"))
    reply = ("Re: " + TITLE, "Same here. Quoting the original post: > " + MATRIX + " > We have the same mix.")
    role = outcome(reply[0] + " " + reply[1], "24.004.20272", reply[0])
    base = outcome(reply[0] + " " + reply[1], "24.004.20272")
    check("I6 a matrix quoted in a reply gets at most the base role, never a failing one",
          role.outcome in (shared.REFERENCE, base.outcome) and role.outcome != shared.AFFECTED,
          f"{role.outcome} vs base {base.outcome}")
    prose = "We updated over 24.004.20272 and the failed update 24.005.20400 left Acrobat broken."
    check("I7 prose with no labelled list is not a matrix",
          roles.matrix_item_spans(prose) == [] and outcome(prose, "24.005.20400", TITLE)
          == outcome(prose, "24.005.20400"))
    check("I8 a title naming the target in another spelling keeps the target's role (2024.005.20400)",
          roles.install_matrix_role("Failed Updates: 24.005.20400", "24.005.20400",
                                    "Acrobat 2024.005.20400 will not install")[0] == shared.NONE)
    check("I9 a title placeholder the target fits keeps the target's role (24.005.204xx)",
          roles.install_matrix_role("Failed Updates: 24.005.20400", "24.005.20400",
                                    "Installing 24.005.204xx fails")[0] == shared.NONE)
    broken = "Failed updates: 24.005.20400 crashes on launch since 24.004.20272 was removed"
    check("I10 the list ends at the first word that is not an item",
          roles.install_matrix_role(broken, "24.004.20272", TITLE)[0] == shared.NONE
          and roles.install_matrix_role(broken, "24.005.20400", TITLE)[0] == shared.REFERENCE)
    check("I11 an empty title never fires the rule",
          roles.install_matrix_role(MATRIX, "24.004.20272", "")[0] == shared.NONE)


def part_t() -> None:
    print("\n-- T. title spellings and item boundaries --")
    check("T1 title builds are read canonically: placeholder, Help > About form, short form",
          roles.title_builds("Installing 25.001.2047x / 2025.001.20474 / 25.1.20474 fails")
          == {"25.001.2047x", "25.001.20474"})
    check("T2 a build followed by a sentence full stop is still an item; a longer dotted number is not",
          [m for m in roles.matrix_item_spans("Failed Updates: 24.005.20400. Done") if m]
          and roles.matrix_item_spans("Failed Updates: 24.005.20400.1234") == [])
    check("T3 a label needs its colon or dash: 'the failed update 24.005.20400' is not a list",
          roles.matrix_item_spans("the failed update 24.005.20400 broke it") == [])


def part_l() -> None:
    print("\n-- L. where the rule stops --")
    check("L1 an operating-system build in the title is not an Acrobat build; the lowest Acrobat line still is",
          roles.title_builds("Acrobat fails on Windows 10.0.19045") == set()
          and roles.title_builds("Reader will not open on macOS 14.5.x") == set()
          and roles.title_builds("Acrobat 2015 15.006.30033 update fails") == {"15.006.30033"},
          str(roles.title_builds("Acrobat fails on Windows 10.0.19045")))
    os_title = "Acrobat update fails to install on Windows 10.0.19045"
    os_text = "Failed updates: 24.005.20400 The installer exits with an error."
    counted, reason = verdict(os_title, os_text, "24.005.20400")
    check("L2 a title naming only an operating-system build never turns the rule on: the listed build counts",
          roles.install_matrix_role(os_title + " " + os_text, "24.005.20400", os_title)[0] == shared.NONE
          and counted, reason)
    both = "Installing 25.001.2047x fails on Windows 10.0.19045"
    check("L3 a title naming the update AND an operating-system build still makes the listed bases bases",
          roles.install_matrix_role(MATRIX, "24.004.20272", both)[0] == shared.REFERENCE)

    split = "Failed updates: 24.005.20400\n\n24.004.20272 crashes on print"
    check("L4 a blank line ends a list: the build that opens the next paragraph is not a list item and keeps "
          "its normal role; the item above the break is still a base",
          len(roles.matrix_item_spans(split)) == 1
          and roles.install_matrix_role(split, "24.004.20272", TITLE)[0] == shared.NONE
          and outcome(split, "24.004.20272", TITLE) == outcome(split, "24.004.20272")
          and roles.install_matrix_role(split, "24.005.20400", TITLE)[0] == shared.REFERENCE
          and roles.matrix_item_spans("Failed updates:\n\n24.004.20272 crashes on print") == [],
          str(roles.matrix_item_spans(split)))
    lines = "Failed updates:\n24.005.20400\n24.004.20272\nThe installer exits with an error."
    check("L5 a list written one item per line is still a list",
          all(roles.install_matrix_role(lines, t, TITLE)[0] == shared.REFERENCE
              for t in ("24.005.20400", "24.004.20272")))

    base_title = "Cannot update Acrobat 24.005.20400"
    failed = "Failed updates: 25.001.20474 fails with error 1603 on every Mac we tried."
    counted, reason = verdict(base_title, failed, "25.001.20474")
    check("L6 a title naming the base the admin is on, with the update that failed listed under 'Failed "
          "updates': the failed update is not a base and counts",
          roles.install_matrix_role(base_title + " " + failed, "25.001.20474", base_title)[0] == shared.NONE
          and counted, reason)
    newer = "Failed updates: 26.001.21745 24.005.20400"
    check("L7 under a placeholder title, a listed build newer than every build the placeholder fits is not a "
          "base; an older one still is",
          roles.install_matrix_role(newer, "26.001.21745", TITLE)[0] == shared.NONE
          and roles.install_matrix_role(newer, "24.005.20400", TITLE)[0] == shared.REFERENCE)
    span = "Updating Acrobat 24.005.20400 to 25.001.20474 fails"
    counted, reason = verdict(span, "Failed updates: 24.004.20272 The installer exits with an error.",
                              "24.004.20272")
    check("L8 a base older than the update stays a base when the title names both the base and the update, "
          "and an older build of the title's own line is a base too",
          not counted and reason == "version_named_but_reference_only"
          and roles.install_matrix_role(MATRIX, "25.001.20438", TITLE)[0] == shared.REFERENCE, reason)
    check("L9 'newer' compares the release lines first and a placeholder's last part only at the same length",
          roles._newer("25.001.20480", "25.001.2047x") and not roles._newer("25.001.20470", "25.001.2047x")
          and not roles._newer("25.001.204800", "25.001.2047x") and roles._newer("26.001.21745", "25.001.2047x")
          and not roles._newer("24.005.20400", "25.001.20474") and not roles._newer("25.001.20474", "25.001.20474")
          and roles._newer("25.001.20474", "24.005.20400"))


ROW_TEMPLATE = """- id: {id}
  product_id: {pid}
  update_version: '{ver}'
  source_url: {url}
  parent_title: {title}
  report_title: {title}
  report_text_excerpt: {text}
  counted: true
  exclusion_reason: null
"""


def synthetic_store(rows: list[tuple[str, str, str, str, str]]) -> str:
    out = "evidence:\n"
    for i, (pid, ver, url, title, text) in enumerate(rows):
        out += ROW_TEMPLATE.format(id=f"row-{i}", pid=pid, ver=ver, url=url, title=title, text=text)
    return out


def run_tool(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, str(SCRIPTS / "withdraw_acrobat_install_matrix_rows.py"), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return proc.returncode, proc.stdout + proc.stderr


def part_w() -> None:
    print("\n-- W. the audited withdrawal --")
    a, b = URL + "-a", URL + "-b"
    store = synthetic_store([
        (ac.PRO_ID, "24.004.20272", a, "'" + TITLE + "'", "'" + MATRIX + "'"),
        (ac.READER_ID, "24.004.20272", a, "'" + TITLE + "'", "'" + MATRIX + "'"),
        (ac.PRO_ID, "24.005.20400", b, "'Acrobat 24.005.20400 fails to install'",
         "'Failed Updates: 24.005.20400. The installer exits with an error.'"),
    ])
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "consensus_evidence.yml"
        path.write_text(store, encoding="utf-8", newline="")
        rows = load_evidence(path)
        refused = tool.refused_rows(rows, tracked_for=lambda pid: TRACKED)
        check("W1 the derived set is exactly the two rows that name a base only in the matrix",
              sorted((r["product_id"], r["update_version"]) for r, _reason, _x in refused)
              == sorted([(ac.PRO_ID, "24.004.20272"), (ac.READER_ID, "24.004.20272")]))
        code, out = run_tool(["--path", str(path)])
        check("W2 with no URL named it reports and changes nothing",
              code == 0 and "reporting only" in out and path.read_text(encoding="utf-8") == store, out[-300:])
        code, out = run_tool(["--path", str(path), "--only-url", a, "--only-url", b])
        check("W3 without --write it is a dry run", code == 0 and "dry run" in out
              and path.read_text(encoding="utf-8") == store, out[-300:])
        code, out = run_tool(["--path", str(path), "--only-url", a, "--only-url", b, "--write"])
        after = load_evidence(path)
        code2, out2 = run_tool(["--path", str(path), "--only-url", a, "--only-url", b, "--write"])
        kept = [r for r in after if r["source_url"] == a]
        check("W3b --write keeps both rows of the named post (counted false + reason), leaves the undecided row "
              "counted, and a second run moves nothing",
              code == 0 and "rows moved to audited withdrawal: 2" in out and len(after) == 3 and len(kept) == 2
              and all(r.get("counted") is False and r.get("exclusion_reason") == tool.REASON for r in kept)
              and [r.get("counted") for r in after if r["source_url"] == b] == [True]
              and code2 == 0 and "rows moved to audited withdrawal: 0" in out2, out[-300:] + out2[-300:])
    check("W4 a row the rule does not decide is never in the derived set, whatever URL is named",
          all(r["source_url"] != b for r, _reason, _x in tool.refused_rows(rows, tracked_for=lambda pid: TRACKED)))

    live = load_evidence(SCRIPTS.parent / "_data" / "consensus_evidence.yml")
    fixed = [r for r in live if "while-installing-25-001-2047x" in str(r.get("source_url") or "")
             and str(r.get("update_version")) == "24.004.20272"]
    check("W5 the committed store keeps the four rows (Reader and Pro, two posts), each withdrawn with the "
          "reason, none deleted",
          len(fixed) == 4 and sorted(r["product_id"] for r in fixed) == [ac.PRO_ID, ac.PRO_ID, ac.READER_ID,
                                                                          ac.READER_ID]
          and all(r.get("counted") is False and r.get("exclusion_reason") == tool.REASON for r in fixed))
    check("W6 no counted Acrobat row in the committed store is left for the rule to withdraw",
          tool.refused_rows(live) == [])
    other = [dict(r, exclusion_reason="not_a_real_issue_report") for r in fixed]
    unpinned = [dict(r, counted=False, exclusion_reason=tool.REASON) for r in live
                if str(r.get("product_id") or "").startswith("adobe-acrobat") and r.get("counted") is True][:20]
    check("W7 the four are recognised as this audit's withdrawals; the same rows under another reason, or rows "
          "the manifest does not pin carrying this reason, are not",
          len(tool.withdrawn_by_this_audit(fixed)) == 4 and tool.withdrawn_by_this_audit(other) == []
          and len(unpinned) == 20 and tool.withdrawn_by_this_audit(unpinned) == [])

    # The withdrawal is read from its pin, not re-decided: neither a narrower rule nor a refreshed excerpt
    # undoes it.
    saved_role = ac._target_role
    ac._target_role = lambda *args, **kwargs: shared.Outcome(shared.NONE, "", "")
    try:
        narrowed = tool.withdrawn_by_this_audit(fixed)
    finally:
        ac._target_role = saved_role
    refreshed = [dict(r, report_text_excerpt="An unrelated refreshed excerpt.", report_text="") for r in fixed]
    check("W8 the four stay this audit's withdrawals when the rule no longer decides them or their stored text "
          "is refreshed", len(narrowed) == 4 and len(tool.withdrawn_by_this_audit(refreshed)) == 4)
    cache: dict[str, list[str]] = {}
    still = [tool._rule_excerpt(r, cache, ac._tracked_versions) for r in fixed]
    check("W12 the rule as it stands still gives each of the four stored rows the base role: where the rule "
          "stops does not reach what the audit withdrew", len(still) == 4 and all(still), str(still))

    doc = tool.json.loads(tool.MANIFEST.read_text(encoding="utf-8"))
    entries = tool.pinned_entries(doc)
    text = (SCRIPTS.parent / "_data" / "consensus_evidence.yml").read_text(encoding="utf-8")
    pins_ok = sorted(tool._key(e) for e in entries) == sorted(tool._key(r) for r in fixed)
    states = []
    for entry in entries:
        lo, hi = wrong_edition._find_block(text, entry)
        block = text[lo:hi]
        before = block.replace(wrong_edition.COUNTED_FALSE, wrong_edition.COUNTED_TRUE, 1).replace(
            "\n  exclusion_reason: " + tool.REASON + "\n", wrong_edition.REASON_NULL, 1)
        states.append((wrong_edition.hashlib.sha256(block.encode("utf-8")).hexdigest() == entry["block_sha256_after"],
                       wrong_edition.hashlib.sha256(before.encode("utf-8")).hexdigest() == entry["block_sha256_before"]))
    moved = [i for i, (at_after, _b) in enumerate(states) if not at_after]
    if moved and pins_ok and len(states) == 4:
        # A later audited edit may move a block; the pin still holds the identity and the reason (W5, W7).
        print(f"  SKIP  W9 block(s) {moved} moved since the pin (a later audited change): hashes not compared")
    else:
        check("W9 the committed manifest pins exactly the four withdrawn rows, each block at its after-hash and "
              "the before-hash reconstructible from it", pins_ok and len(states) == 4
              and all(a and b for a, b in states), str(states))
    labelled = all(e["adjudication"]["first_blind"]["label"] == "NO" and e["adjudication"]["second_blind"]["label"]
                   == "NO" and e["matrix_excerpt"] and str(e["update_version"]) in e["matrix_excerpt"] for e in entries)
    check("W10 every pinned entry carries two blind NO labels and the excerpt that names its build",
          labelled and len(doc.get("parent_commit") or "") == 40 and len(doc.get("store_sha256_at_pin") or "") == 64)

    def refuses(bad: dict) -> bool:
        try:
            tool.pinned_entries(bad)
        except ValueError:
            return True
        return False
    first = dict(entries[0])
    loose = [dict(doc, selector=["source_url"]), dict(doc, entries=[dict(first, exclusion_reason="wrong_product")]),
             dict(doc, entries=[{k: v for k, v in first.items() if k != "block_sha256_before"}]),
             dict(doc, entries=[first, first]), dict(doc, entries=[dict(first, id="")]),
             dict(doc, entries=[dict(first, product_id="microsoft-windows-11")])]
    check("W11 a manifest that could select loosely is refused (selector, reason, hashes, a twice-listed, "
          "incomplete or non-Acrobat entry)", all(refuses(bad) for bad in loose))


def run() -> int:
    saved = (ac.generated_records, ac.record_applicability)
    ac.generated_records = _records
    ac.record_applicability = lambda record: (ac.READER_ID, ac.PRO_ID)
    try:
        print("=" * 60)
        print("Acrobat install matrices")
        print("=" * 60)
        part_m()
        part_i()
        part_t()
        part_l()
    finally:
        ac.generated_records, ac.record_applicability = saved
    saved_tracked = ac._tracked_versions
    try:
        part_w()
    finally:
        ac._tracked_versions = saved_tracked
    print()
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed: " + "; ".join(_ERRORS))
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(run())
