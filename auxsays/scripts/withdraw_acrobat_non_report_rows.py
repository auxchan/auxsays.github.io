#!/usr/bin/env python3
"""Audited withdrawal of stored Acrobat rows that are not problem reports, pinned row by row.

A counted Acrobat row is a user report that the build it is counted against has a problem. Some stored
rows passed the collector's gate although the post reports no problem at all: the author asks what a
version is, or how to get one. No stored structural field separates such a post from a real report, so no
acceptance rule changes here and none is re-decided: the selection IS the blind adjudication, pinned per
row in audit/acrobat_non_report_withdrawal.json. A row is an entry only when two independent blind
labellers, given the stored title and text and a neutral question, both answered NO (the author reports
no problem with that build).

An audited withdrawal is `counted: false` with the reason `not_a_real_issue_report` and the ROW KEPT --
never a deletion (lib/evidence_loss.py), never a re-attribution to another build. The kept row is also what
keeps it withdrawn: the append authority (patch_collectors.base.append_evidence_rows) dedups a newly found
row against EVERY stored row, counted or not, so the same post found again by a later collect run is
"already held" and is not stored a second time. A deleted row would free its key and come back counted.

`not_a_real_issue_report` is the collector's own rejection name for a post that is not an issue report,
and the Acrobat tier layers never recover it (lib/acrobat_tiering.ACROBAT_NEVER_TIER).

Selection is by the full identity (product_id, update_version, id, source_url): the block edit is the
Acrobat wrong-edition tool's, imported rather than copied, which finds the ONE block with that product,
version and URL and refuses otherwise; this tool also requires the block's own id line. Each entry pins
the block's hash before and after the edit: a pending block must be at its before-hash, an applied one at
its after-hash, anything else refuses the whole run before a byte is written. Dry run by default;
`--write` persists. Idempotent: an applied entry is left alone.

Run:   python auxsays/scripts/withdraw_acrobat_non_report_rows.py            (dry run)
       python auxsays/scripts/withdraw_acrobat_non_report_rows.py --write    (persist)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from patch_collectors.base import EVIDENCE_PATH  # noqa: E402
from withdraw_acrobat_wrong_edition_rows import _find_block, withdraw  # noqa: E402

ACROBAT = ("adobe-acrobat-reader", "adobe-acrobat-pro")
REASON = "not_a_real_issue_report"
MANIFEST = Path(__file__).resolve().parent / "audit" / "acrobat_non_report_withdrawal.json"
SELECTOR = ("product_id", "update_version", "id", "source_url")
EOL = chr(10)


class Refusal(Exception):
    """The run cannot proceed; nothing has been written."""


def _key(row: dict) -> tuple[str, ...]:
    return tuple(str(row.get(field) or "").strip() for field in SELECTOR)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pinned_entries(doc: dict | None = None) -> list[dict]:
    """The withdrawal entries of the committed manifest (or of ``doc``), refusing one that could select
    loosely or that lacks its adjudication: the four-field selector, an Acrobat product, a full identity,
    both block hashes, this tool's reason and two blind NO labels on every entry, no identity twice."""
    if doc is None:
        doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if list(doc.get("selector") or []) != list(SELECTOR) or doc.get("reason") != REASON:
        raise ValueError("non-report manifest: unexpected selector or reason")
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("non-report manifest: no entries")
    seen: set[tuple[str, ...]] = set()
    for entry in entries:
        key = _key(entry)
        if not all(key) or key[0] not in ACROBAT or entry.get("role") != "withdraw":
            raise ValueError(f"non-report manifest: incomplete or out-of-scope entry {key}")
        if entry.get("exclusion_reason") != REASON:
            raise ValueError(f"non-report manifest: entry reason is not {REASON}: {key}")
        if not all(len(str(entry.get(h) or "")) == 64 for h in ("block_sha256_before", "block_sha256_after")):
            raise ValueError(f"non-report manifest: entry lacks its block hashes: {key}")
        labels = entry.get("adjudication") or {}
        blind = [labels.get("first_blind") or {}, labels.get("second_blind") or {}]
        if not all(b.get("label") == "NO" and b.get("counted") is False and str(b.get("quote") or "").strip()
                   for b in blind):
            raise ValueError(f"non-report manifest: entry lacks two blind NO labels: {key}")
        if key in seen:
            raise ValueError(f"non-report manifest: identity listed twice: {key}")
        seen.add(key)
    return entries


def plan(text: str, entries: list[dict]) -> list[tuple[dict, str]]:
    """(entry, state) per entry, state "pending" (block at its before-hash) or "applied" (at its after-hash).
    Refuses, before anything is written, an entry whose block is missing, ambiguous, carries another id, or
    sits at neither pinned hash."""
    out: list[tuple[dict, str]] = []
    for entry in entries:
        try:
            lo, hi = _find_block(text, entry)
        except SystemExit as exc:
            raise Refusal(str(exc)) from None
        block = text[lo:hi]
        if not block.startswith("- id: " + str(entry["id"]) + EOL):
            raise Refusal("refusing: the block found for " + str(entry["source_url"]) + " carries another id")
        digest = _sha(block)
        if digest == entry["block_sha256_before"]:
            out.append((entry, "pending"))
        elif digest == entry["block_sha256_after"]:
            out.append((entry, "applied"))
        else:
            raise Refusal("refusing: block moved from both pins for " + " ".join(_key(entry)))
    return out


def apply(text: str, entries: list[dict]) -> tuple[str, int]:
    """The store text with every pending entry withdrawn, and how many moved. All or nothing: each edit must
    land exactly on its pinned after-hash, or the whole run refuses."""
    moved = 0
    for entry, state in plan(text, entries):
        if state != "pending":
            continue
        try:
            text, changed = withdraw(text, entry, REASON)
        except SystemExit as exc:
            raise Refusal(str(exc)) from None
        lo, hi = _find_block(text, entry)
        if not changed or _sha(text[lo:hi]) != entry["block_sha256_after"]:
            raise Refusal("refusing: the edit did not land on the pinned after-hash for " + " ".join(_key(entry)))
        moved += 1
    return text, moved


def withdrawn_by_this_audit(rows: list[dict], doc: dict | None = None) -> list[dict]:
    """Stored rows that stopped counting through THIS audited withdrawal: the row's identity is a pinned
    entry of the manifest and the row stores that entry's reason. Read from the pin, never re-decided."""
    pinned = {_key(entry): str(entry["exclusion_reason"]) for entry in pinned_entries(doc)}
    return [row for row in rows
            if row.get("counted") is not True and _key(row) in pinned
            and str(row.get("exclusion_reason") or "") == pinned[_key(row)]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--path", default=str(EVIDENCE_PATH))
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)

    path = Path(args.path)
    text = path.read_text(encoding="utf-8")
    try:
        entries = pinned_entries(json.loads(Path(args.manifest).read_text(encoding="utf-8")))
        states = plan(text, entries)
        new_text, moved = apply(text, entries)
    except (Refusal, ValueError) as exc:
        print(str(exc))
        return 2
    for entry, state in states:
        print("  [" + state + "] " + str(entry["product_id"]) + " " + str(entry["update_version"]) + "  " + REASON)
        print("             " + str(entry["source_url"]))
    print("rows moved to audited withdrawal: " + str(moved))
    if moved and args.write:
        path.write_text(new_text, encoding="utf-8", newline="")
        print("WROTE " + str(path))
    elif moved:
        print("dry run: pass --write to persist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
