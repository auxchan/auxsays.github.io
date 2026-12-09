#!/usr/bin/env python3
"""Audited withdrawal of Acrobat evidence rows the repaired edition authority now refuses.

AUX-027 fixed PRO_RE so a bare "Acrobat DC Pro" is recognised as Pro. Fixing the producer does not
remove a row already in the store: the evidence store is append/dedupe oriented and nothing
re-evaluates a stored row. An audited withdrawal is `counted: false` with a non-empty
`exclusion_reason` and the ROW KEPT -- never a deletion (lib/evidence_loss.py).

The verdict is DERIVED, not hard-coded: every stored Acrobat row is re-evaluated with the repaired
`acrobat_edition_attribution`, and this script REPORTS every row that authority now refuses. It
WITHDRAWS only rows whose source URL is named on the command line, so the blast radius is visible
in the invocation. Idempotent: a row already withdrawn with this reason is left alone.

The edit is a block-scoped TEXT edit. Re-serialising the store through the canonical writer
normalizes every row and drops null keys, which rendered as 44 insertions / 276 deletions across a
file where exactly one row should move. An audited withdrawal has to read as one row changing.

Forum rule: entries pinned in audit/acrobat_forum_category_withdrawal.json are re-decided every run
(one stored shared-build row naming no edition, a pinned forum that rules the product out, a
corroborating phrase present in the stored excerpt, the pinned block hash). Any failure refuses the
run. `held` rows are never withdrawn; --only-url still bounds every write.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from lib import evidence_facts  # noqa: E402
from patch_collectors.adobe_acrobat_community import (  # noqa: E402
    acrobat_edition_attribution, acrobat_forum_rules_out)
from patch_collectors.base import EVIDENCE_PATH, load_evidence  # noqa: E402

ACROBAT = ("adobe-acrobat-reader", "adobe-acrobat-pro")
FORUM_MANIFEST = Path(__file__).resolve().parent / "audit" / "acrobat_forum_category_withdrawal.json"
SHARED_BUILD_ALIAS = "acrobat (shared DC build)"
FORUM_REASON = "wrong_product"

EOL = chr(10)
NEW_ROW = EOL + "- id:"
COUNTED_TRUE = EOL + "  counted: true" + EOL
COUNTED_FALSE = EOL + "  counted: false" + EOL
REASON_NULL = EOL + "  exclusion_reason: null" + EOL


def refused_rows(rows: list[dict]) -> list[tuple[dict, str]]:
    """Stored Acrobat rows the repaired authority now refuses, with the reason it gives."""
    out: list[tuple[dict, str]] = []
    for row in rows:
        product_id = str(row.get("product_id") or "")
        if product_id not in ACROBAT:
            continue
        if row.get("counted") is False:
            continue
        text = str(row.get("report_text") or row.get("report_text_excerpt") or "")
        attributed, _alias, _appl, reason = acrobat_edition_attribution(text, product_id)
        # Only an EXPLICIT opposite-edition refusal is actionable. generic_acrobat_without_edition
        # is not a refusal at all -- the shared-DC-build policy legitimately counts those, and
        # treating them as failures would withdraw most of the Acrobat corpus.
        if not attributed and reason == "wrong_product":
            out.append((row, reason))
    return out


def _blocks(text: str) -> list[tuple[int, int]]:
    """(start, end) of every row block in the store, in file order.

    The end stops before the row's trailing structured-fact lines (G68, lib.evidence_facts): those
    are derived from the row's own text, recomputed by the writer, and never audited content. So an
    audited block, and every block hash a withdrawal manifest pins, is exactly the row's bytes as they
    stood before the facts existed, and an edit spliced into [start, end) keeps the facts after it."""
    spans = []
    i = text.find(NEW_ROW)
    while i != -1:
        nxt = text.find(NEW_ROW, i + 1)
        lo, hi = i + 1, (nxt + 1) if nxt != -1 else len(text)
        spans.append((lo, evidence_facts.audited_block_end(text, lo, hi)))
        i = nxt
    return spans


def withdraw(text: str, row: dict, reason: str) -> tuple[str, bool]:
    """Flip counted/exclusion_reason inside the ONE block matching this row's full identity.

    Selection is by (source_url, product_id, update_version), not by URL alone. One Adobe thread
    legitimately produces a row on BOTH editions -- the shared DC build -- and in those pairs only
    one row is refused. Locating by URL took whichever block came first in the file, which for
    escript-api-is-crashing-on-i9-form is the PRO row while the refused one is the READER row: it
    would have withdrawn a correctly accepted report and left the wrong one counted.
    """
    url = str(row.get("source_url") or "")
    pid = str(row.get("product_id") or "")
    lo, hi = _find_block(text, row)
    block = text[lo:hi]
    if COUNTED_FALSE in block and (EOL + "  exclusion_reason: " + reason + EOL) in block:
        return text, False
    if COUNTED_TRUE not in block:
        raise SystemExit("refusing: unexpected counted shape for " + pid + " " + url)
    if REASON_NULL not in block:
        raise SystemExit("refusing: unexpected exclusion_reason shape for " + pid + " " + url)
    block = block.replace(COUNTED_TRUE, COUNTED_FALSE, 1)
    block = block.replace(REASON_NULL, EOL + "  exclusion_reason: " + reason + EOL, 1)
    return text[:lo] + block + text[hi:], True


def _find_block(text: str, row: dict) -> tuple[int, int]:
    """The ONE block with this row's (source_url, product_id, update_version); refuses otherwise."""
    url = str(row.get("source_url") or "")
    pid = str(row.get("product_id") or "")
    ver = str(row.get("update_version") or "")
    want_pid = EOL + "  product_id: " + pid + EOL
    want_url = EOL + "  source_url: " + url + EOL
    matches = []
    for lo, hi in _blocks(text):
        block = text[lo:hi]
        if want_url in block and want_pid in block and _version_of(block) == ver:
            matches.append((lo, hi))
    if len(matches) != 1:
        raise SystemExit(
            "refusing: " + str(len(matches)) + " blocks match " + pid + " " + ver + " " + url)
    return matches[0]


def _version_of(block: str) -> str:
    for line in block.split(EOL):
        if line.startswith("  update_version: "):
            return line[len("  update_version: "):].strip().strip("'").strip(chr(34))
    return ""


def block_sha256(text: str, row: dict) -> str:
    """sha256 of the row's audited block (without its trailing structured-fact lines)."""
    lo, hi = _find_block(text, row)
    return hashlib.sha256(text[lo:hi].encode("utf-8")).hexdigest()


def load_forum_manifest(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("reason") != FORUM_REASON or not isinstance(doc.get("entries"), list):
        raise SystemExit("refusing: forum manifest must declare reason " + FORUM_REASON + " and a list of entries")
    return doc


def _identity(entry: dict) -> tuple[str, str, str, str]:
    return tuple(str(entry.get(k) or "") for k in ("product_id", "update_version", "id", "source_url"))  # type: ignore[return-value]


def forum_refused_rows(rows: list[dict], text: str, manifest: dict) -> list[tuple[dict, str]]:
    """Still-counted stored rows the pinned forum rule refuses; any failed condition refuses the run."""
    held = {_identity(h) for h in manifest.get("held") or []}
    out: list[tuple[dict, str]] = []
    for entry in manifest["entries"]:
        ident = _identity(entry)
        pid, ver, rid, url = ident
        if pid not in ACROBAT or not all(ident):
            raise SystemExit("refusing: forum entry is not a full Acrobat identity: " + str(ident))
        if ident in held:
            raise SystemExit("refusing: forum entry is also held: " + url)
        found = [r for r in rows if _identity(r) == ident]
        if len(found) != 1:
            raise SystemExit("refusing: " + str(len(found)) + " stored rows have forum entry identity " + url)
        row = found[0]
        if row.get("counted") is False:
            continue
        stored_text = str(row.get("report_text") or row.get("report_text_excerpt") or "")
        if str(row.get("matched_product_alias") or "") != SHARED_BUILD_ALIAS:
            raise SystemExit("refusing: not a shared-build row: " + pid + " " + url)
        if acrobat_edition_attribution(stored_text, pid)[0]:
            raise SystemExit("refusing: the stored text names this edition: " + pid + " " + url)
        if not acrobat_forum_rules_out(entry.get("forum_category"), pid):
            raise SystemExit("refusing: the pinned forum does not rule out " + pid + ": " + url)
        quote = str(entry.get("corroboration") or "")
        if not quote.strip() or quote not in str(row.get("report_text_excerpt") or ""):
            raise SystemExit("refusing: the corroborating phrase is not in the stored excerpt: " + url)
        if block_sha256(text, row) != str(entry.get("block_sha256_before") or ""):
            raise SystemExit("refusing: the stored block moved since it was reviewed: " + pid + " " + url)
        out.append((row, FORUM_REASON))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only-url", action="append", default=[],
                    help="substring of a source_url to withdraw; repeatable")
    ap.add_argument("--path", default=str(EVIDENCE_PATH))
    ap.add_argument("--forum-manifest", default=str(FORUM_MANIFEST),
                    help="pinned forum-category entries; '' to skip")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)

    path = Path(args.path)
    rows = load_evidence(path)
    refused = refused_rows(rows)
    if args.forum_manifest:
        forum = forum_refused_rows(rows, path.read_text(encoding="utf-8"),
                                   load_forum_manifest(Path(args.forum_manifest)))
        print("acrobat rows the forum rule refuses (pinned, corroborated): " + str(len(forum)))
        refused = refused + forum

    print("stored rows                  : " + str(len(rows)))
    print("acrobat rows the authority now refuses as wrong_product: " + str(len(refused)))
    for row, reason in refused:
        url = str(row.get("source_url") or "")
        mark = "WITHDRAW" if any(u in url for u in args.only_url) else "report-only"
        print("  [" + mark.ljust(11) + "] " + str(row.get("product_id")) + " "
              + str(row.get("update_version")) + " " + reason)
        print("                 " + url)

    text = path.read_text(encoding="utf-8")
    changed = 0
    for row, reason in refused:
        url = str(row.get("source_url") or "")
        if not any(u in url for u in args.only_url):
            continue
        text, did = withdraw(text, row, reason)
        changed += 1 if did else 0
    print("rows withdrawn               : " + str(changed))

    if args.write and changed:
        path.write_text(text, encoding="utf-8", newline="")
        print("written                      : " + str(path))
    elif args.write:
        print("written                      : nothing to do (idempotent)")
    else:
        print("dry run; pass --write to apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
