#!/usr/bin/env python3
"""The audited withdrawal of one stored Acrobat Reader row that is a question about a version, not a report
of a problem with it (audit/acrobat_non_report_withdrawal.json, withdraw_acrobat_non_report_rows.py).

  A  the manifest: the tool's own reader accepts it; it names exactly the one identity written out below,
     with this tool's reason, both block hashes and two blind NO labels; a manifest that could select
     loosely or that lacks the adjudication is refused
  B  the committed store holds that row exactly once, kept, counted false with the reason, its block at the
     pinned after-hash and the before-hash reconstructible from it; the pin recognises it, and recognises
     neither the same row under another reason nor unpinned rows carrying this reason
  T  the tool, a BARE script run as a subprocess, on a temporary copy of the committed store with the row put
     back as it stood: a dry run writes nothing; --write changes exactly the two withdrawal lines of that one
     block, keeps every row, moves the canonical count of Reader 24.004.20272 down by one and no other key; a
     second run changes nothing; a block at neither pin is refused with nothing written; an edit that does
     not land on the pinned after-hash is refused with nothing written
  S  the withdrawal sticks: a fresh collect of the same post builds a row with the stored identity, and the
     append authority every Acrobat collect writes through refuses it as already held -- as today's gate
     builds it and as a counted row, the decision the first collection made -- leaving the stored row
     withdrawn; with the row DELETED instead, the same counted row is stored again -- deletion and withdrawal
     are not symmetric

Offline: reads the committed tree and writes only temporary files. Nothing is fetched.
Run with: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_non_report_withdrawal.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import withdraw_acrobat_non_report_rows as tool  # noqa: E402
import withdraw_acrobat_wrong_edition_rows as wrong_edition  # noqa: E402
from lib.report_counts import counted_evidence_counts  # noqa: E402
from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors import base  # noqa: E402

STORE = SCRIPTS.parent / "_data" / "consensus_evidence.yml"
RECORD = SCRIPTS.parent / "updates" / "generated" / "2024-11-14-adobe-acrobat-reader-24-004-20272.md"
EOL = chr(10)
# The row both blind labels answered NO for, written out in full so neither the manifest nor the store can
# redefine it.
ROW = ("adobe-acrobat-reader", "24.004.20272",
       "acrobat-24-004-20272-adobe-community-bug-report-https-community-adobe-com-questions-12-adobe-acrobat-"
       "reader-version-2024-004-20272-1506254",
       "https://community.adobe.com/questions-12/adobe-acrobat-reader-version-2024-004-20272-1506254")
COUNTED_LINE = EOL + "  counted: false" + EOL
REASON_LINE = EOL + "  exclusion_reason: " + tool.REASON + EOL

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def entry_dict() -> dict:
    return dict(zip(tool.SELECTOR, ROW))


def before_text(text: str) -> str:
    """The store text with the pinned row put back as it stood before the withdrawal (the suite's own edit)."""
    lo, hi = wrong_edition._find_block(text, entry_dict())
    block = text[lo:hi]
    assert block.count(COUNTED_LINE) == 1 and block.count(REASON_LINE) == 1, block[:200]
    block = block.replace(COUNTED_LINE, EOL + "  counted: true" + EOL, 1).replace(
        REASON_LINE, EOL + "  exclusion_reason: null" + EOL, 1)
    return text[:lo] + block + text[hi:]


def counts(path: Path) -> dict:
    return counted_evidence_counts(base.load_evidence(path), windows_targets={})


def run_tool(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, str(SCRIPTS / "withdraw_acrobat_non_report_rows.py"), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return proc.returncode, proc.stdout + proc.stderr


def refuses(doc: dict) -> bool:
    try:
        tool.pinned_entries(doc)
    except ValueError:
        return True
    return False


def part_a() -> dict:
    print("\n-- A. the manifest --")
    doc = json.loads(tool.MANIFEST.read_text(encoding="utf-8"))
    try:
        entries = tool.pinned_entries(doc)
    except ValueError as exc:
        entries = []
        check("A1 the tool's own reader accepts the committed manifest", False, str(exc))
    else:
        check("A1 the tool's own reader accepts the committed manifest", True)
    check("A2 it names exactly the one identity both blind labels answered NO for",
          [tool._key(e) for e in entries] == [ROW], str([tool._key(e) for e in entries]))
    first = entries[0] if entries else {}
    labels = first.get("adjudication") or {}
    check("A3 the entry carries this tool's reason, both block hashes, two blind NO labels with a quote, and "
          "the pin's parent commit and store hash",
          first.get("exclusion_reason") == tool.REASON == "not_a_real_issue_report"
          and all(len(str(first.get(h) or "")) == 64 for h in ("block_sha256_before", "block_sha256_after"))
          and all((labels.get(k) or {}).get("label") == "NO" and (labels.get(k) or {}).get("quote")
                  for k in ("first_blind", "second_blind"))
          and len(doc.get("parent_commit") or "") == 40 and len(doc.get("store_sha256_at_pin") or "") == 64)
    if first:
        yes = copy.deepcopy(first)
        yes["adjudication"]["second_blind"]["label"] = "YES"
        loose = [dict(doc, selector=["source_url"]), dict(doc, reason="wrong_product"),
                 dict(doc, entries=[]), dict(doc, entries=[dict(first, exclusion_reason="wrong_product")]),
                 dict(doc, entries=[{k: v for k, v in first.items() if k != "block_sha256_after"}]),
                 dict(doc, entries=[first, first]), dict(doc, entries=[dict(first, id="")]),
                 dict(doc, entries=[dict(first, product_id="microsoft-windows-11")]),
                 dict(doc, entries=[yes]),
                 dict(doc, entries=[{k: v for k, v in first.items() if k != "adjudication"}])]
        check("A4 a manifest that could select loosely or lacks its adjudication is refused (selector, reason, "
              "no entry, entry reason, a hash, twice listed, empty id, non-Acrobat, one label YES, no labels)",
              all(refuses(bad) for bad in loose), str([refuses(bad) for bad in loose]))
    return first


def part_b(entry: dict) -> None:
    print("\n-- B. the committed store --")
    text = STORE.read_text(encoding="utf-8")
    rows = base.load_evidence(STORE)
    held = [r for r in rows if tool._key(r) == ROW]
    same_post = [r for r in rows if str(r.get("source_url") or "") == ROW[3]]
    check("B1 the row is held exactly once, kept, counted false with the reason (no other row of the post)",
          len(held) == 1 and len(same_post) == 1 and held[0].get("counted") is False
          and held[0].get("exclusion_reason") == tool.REASON,
          str([(r.get("product_id"), r.get("counted"), r.get("exclusion_reason")) for r in same_post]))
    try:
        lo, hi = wrong_edition._find_block(text, entry_dict())
        block = text[lo:hi]
        restored = before_text(text)
        lo2, hi2 = wrong_edition._find_block(restored, entry_dict())
        pins = (sha(block) == entry.get("block_sha256_after"), sha(restored[lo2:hi2]) == entry.get("block_sha256_before"))
    except (SystemExit, AssertionError) as exc:
        pins = (False, False)
        print("        " + str(exc)[:200])
    check("B2 its block is at the pinned after-hash and the before-hash is reconstructible from it", all(pins),
          str(pins))
    try:
        recognised = tool.withdrawn_by_this_audit(held)
        other = tool.withdrawn_by_this_audit([dict(r, exclusion_reason="wrong_product") for r in held])
        unpinned = [dict(r, counted=False, exclusion_reason=tool.REASON) for r in rows
                    if str(r.get("product_id") or "").startswith("adobe-acrobat") and r.get("counted") is True][:20]
        stray = tool.withdrawn_by_this_audit(unpinned)
    except ValueError as exc:
        recognised, other, unpinned, stray = [], ["refused"], [], ["refused"]
        print("        " + str(exc))
    check("B3 the pin recognises the row as this audit's withdrawal; not under another reason, and no unpinned "
          "row that carries the reason", len(recognised) == 1 and other == [] and len(unpinned) == 20 and stray == [])


def part_t(entry: dict) -> None:
    print("\n-- T. the tool on a temporary copy --")
    committed = STORE.read_text(encoding="utf-8")
    try:
        start = before_text(committed)
    except (SystemExit, AssertionError) as exc:
        check("T0 the row can be put back as it stood", False, str(exc)[:200])
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "consensus_evidence.yml"
        path.write_text(start, encoding="utf-8", newline="")
        base_counts = counts(path)
        code, out = run_tool(["--path", str(path)])
        check("T1 a dry run plans the one row and writes nothing",
              code == 0 and "rows moved to audited withdrawal: 1" in out and "dry run" in out
              and path.read_text(encoding="utf-8") == start, out[-400:])
        code, out = run_tool(["--path", str(path), "--write"])
        after = path.read_text(encoding="utf-8")
        old_lines, new_lines = start.split(EOL), after.split(EOL)
        changed = [(a, b) for a, b in zip(old_lines, new_lines) if a != b]
        check("T2 --write changes exactly the two withdrawal lines, keeps every row, and reproduces the committed "
              "store byte for byte",
              code == 0 and len(old_lines) == len(new_lines)
              and changed == [("  counted: true", "  counted: false"),
                              ("  exclusion_reason: null", "  exclusion_reason: " + tool.REASON)]
              and len(base.load_evidence(path)) == len(base.load_evidence(STORE)) and after == committed,
              out[-400:] + " " + str(changed[:4]))
        new_counts = counts(path)
        key = ("adobe-acrobat-reader", "24.004.20272", "")
        moved = {k for k in set(base_counts) | set(new_counts) if base_counts.get(k) != new_counts.get(k)}
        check("T3 the canonical count of Reader 24.004.20272 falls by exactly one and no other key moves",
              moved == {key} and base_counts.get(key, 0) - new_counts.get(key, 0) == 1,
              str({k: (base_counts.get(k), new_counts.get(k)) for k in moved}))
        code, out = run_tool(["--path", str(path), "--write"])
        check("T4 a second run changes nothing", code == 0 and "rows moved to audited withdrawal: 0" in out
              and path.read_text(encoding="utf-8") == committed, out[-300:])
        lo, hi = wrong_edition._find_block(start, entry_dict())
        drifted = start[:lo] + start[lo:hi].replace("  severity: medium", "  severity: high", 1) + start[hi:]
        path.write_text(drifted, encoding="utf-8", newline="")
        code, out = run_tool(["--path", str(path), "--write"])
        check("T5 a block at neither pinned hash is refused when the run is planned, and nothing is written",
              drifted != start and code != 0 and "block moved from both pins" in out
              and path.read_text(encoding="utf-8") == drifted, out[-300:])
        other_id = start[:lo] + start[lo:hi].replace("- id: " + ROW[2], "- id: " + ROW[2] + "-other", 1) + start[hi:]
        path.write_text(other_id, encoding="utf-8", newline="")
        code, out = run_tool(["--path", str(path), "--write"])
        check("T6 the block found by product, version and URL must also carry the pinned id",
              other_id != start and code != 0 and "another id" in out
              and path.read_text(encoding="utf-8") == other_id, out[-300:])
        doc = json.loads(tool.MANIFEST.read_text(encoding="utf-8"))
        doc["entries"] = [dict(e, block_sha256_after="0" * 64) for e in doc.get("entries") or []]
        manifest = Path(tmp) / "manifest.json"
        manifest.write_text(json.dumps(doc), encoding="utf-8")
        path.write_text(start, encoding="utf-8", newline="")
        code, out = run_tool(["--path", str(path), "--manifest", str(manifest), "--write"])
        check("T7 an edit that does not land on the pinned after-hash is refused, and nothing is written",
              bool(entry) and code != 0 and "did not land on the pinned after-hash" in out
              and "rows moved to audited withdrawal" not in out
              and path.read_text(encoding="utf-8") == start, out[-300:])


def fresh_collect_row(stored: dict) -> dict:
    """The row a later collect run would build for the same post, through the collector's real gate, from the
    post's stored title and text."""
    record = base.PatchRecord(ROW[0], ROW[1], RECORD, "2024-11-14T00:00:00Z", "current", ROW[0])
    candidate = {"source_type": ac.ADOBE_COMMUNITY_SOURCE_TYPE, "source_name": "Adobe Community",
                 "source_url": ROW[3], "parent_title": stored.get("parent_title"),
                 "report_title": stored.get("report_title"),
                 "report_text": stored.get("report_text") or stored.get("report_text_excerpt"),
                 "source_date": stored.get("source_date")}
    return ac.row_from_candidate(ROW[0], record, candidate, "2026-12-15T00:00:00Z")


def part_s() -> None:
    print("\n-- S. the withdrawal sticks on a later collect --")
    # What a later run reads is the live post, not the stored excerpt, so its gate decision is not pinned
    # here. The guard must hold whatever that decision is, including the one the first collection made: a
    # counted row. `accepted` is that row, rebuilt from the store as first accepted.
    stored = next((r for r in base.load_evidence(STORE) if tool._key(r) == ROW), None)
    if stored is None:
        check("S0 the committed store holds the withdrawn row to re-collect", False,
              "no stored row carries the pinned identity")
        return
    fresh = fresh_collect_row(stored)
    accepted = dict(copy.deepcopy(stored), counted=True, exclusion_reason=None)
    check("S1 a fresh collect of the post builds a row with the stored row's exact identity",
          tool._key(fresh) == ROW, str(tool._key(fresh)))
    committed = STORE.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "consensus_evidence.yml"
        path.write_text(committed, encoding="utf-8", newline="")
        n_before = len(base.load_evidence(path))
        added, total, _rows = base.append_evidence_rows([copy.deepcopy(fresh)], path)
        added_b, total_b, _rows_b = base.append_evidence_rows([copy.deepcopy(accepted)], path)
        rows = base.load_evidence(path)
        held = [r for r in rows if str(r.get("source_url") or "") == ROW[3]]
        check("S2 the append authority refuses the re-found post as already held, as the gate builds it today "
              "and as a counted row; the stored row stays withdrawn",
              added == added_b == 0 and total == total_b == n_before == len(rows) and len(held) == 1
              and held[0].get("counted") is False and held[0].get("exclusion_reason") == tool.REASON,
              str((added, added_b, total, n_before, [(r.get("counted"), r.get("exclusion_reason")) for r in held])))
        respelled = dict(copy.deepcopy(accepted), source_url=ROW[3] + "/", id=ROW[2] + "-respelled")
        added2, _total2, _rows2 = base.append_evidence_rows([respelled], path)
        check("S3 a spelling of the same post URL with a trailing slash is refused too",
              added2 == 0 and len(base.load_evidence(path)) == n_before, str(added2))

        lo, hi = wrong_edition._find_block(committed, entry_dict())
        nxt = committed.find(EOL + "- id:", lo)
        end = nxt + 1 if nxt != -1 else len(committed)
        deleted = committed[:lo] + committed[end:]
        path.write_text(deleted, encoding="utf-8", newline="")
        added3, _total3, _rows3 = base.append_evidence_rows([copy.deepcopy(accepted)], path)
        back = [r for r in base.load_evidence(path) if str(r.get("source_url") or "") == ROW[3]]
        check("S4 with the row deleted instead of withdrawn, the same counted row is stored and counts again",
              added3 == 1 and len(back) == 1 and back[0].get("counted") is True,
              str((added3, [(r.get("counted"), r.get("exclusion_reason")) for r in back])))


def run() -> int:
    print("=" * 60)
    print("Acrobat non-report withdrawal")
    print("=" * 60)
    entry = part_a()
    part_b(entry)
    part_t(entry)
    part_s()
    print()
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed: " + "; ".join(_ERRORS))
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(run())
