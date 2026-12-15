#!/usr/bin/env python3
"""Audited withdrawal of Acrobat evidence rows that name a build only as an install-matrix base.

An administrator reporting that ONE update failed to install across machines can list the versions
that update was installed over, as labelled lists ("Successful updates: A, B  Failed updates: C").
Every build in such a list is a base the update went onto; the update the report is about is the one
the title names. Read as an ordinary failure cue, a listed base was counted as a failing report
against a build that did nothing. The Acrobat role authority (lib/acrobat_build_roles.py) now gives
such a build the base role, which vetoes it at collection.

Fixing the producer does not remove a row already stored: nothing re-evaluates a stored row. An
audited withdrawal is `counted: false` with a non-empty `exclusion_reason` and the ROW KEPT -- never
a deletion (lib/evidence_loss.py), and never a re-attribution to another build.

The verdict is DERIVED, not hard-coded: every counted Acrobat row is re-decided from its own stored
title and text by the collector's shipped role call, and this script REPORTS every row the
install-matrix rule now gives the base role. It WITHDRAWS only rows whose source URL is named on
the command line, so the blast radius is visible in the invocation; a row the rule does not decide
is never withdrawn, whatever URL is named. Idempotent: a row already withdrawn is left alone. The
block-scoped text edit is imported from the Acrobat wrong-edition tool, so there is one selector.

What was withdrawn is PINNED in audit/acrobat_install_matrix_withdrawal.json: each row's identity, the
hashes of its block before and after, the reason, the commit the store was taken from and two blind
labels. Whether a stored row stopped counting through this audit is read from that pin, never by
re-deciding today's rule: a later change to the rule or a refreshed excerpt neither undoes nor widens it.

Run:   python auxsays/scripts/withdraw_acrobat_install_matrix_rows.py                  (report only)
       python auxsays/scripts/withdraw_acrobat_install_matrix_rows.py --only-url URL   (dry run)
       ... --only-url URL --write                                                      (persist)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from lib.acrobat_build_roles import MATRIX_BASIS  # noqa: E402
from patch_collectors import adobe_acrobat_community as collector  # noqa: E402
from patch_collectors.base import EVIDENCE_PATH, load_evidence  # noqa: E402
from withdraw_acrobat_wrong_edition_rows import withdraw  # noqa: E402

ACROBAT = ("adobe-acrobat-reader", "adobe-acrobat-pro")
REASON = "version_named_but_reference_only"
MANIFEST = Path(__file__).resolve().parent / "audit" / "acrobat_install_matrix_withdrawal.json"
SELECTOR = ("product_id", "update_version", "id", "source_url")


def _key(row: dict) -> tuple[str, ...]:
    return tuple(str(row.get(field) or "").strip() for field in SELECTOR)


def pinned_entries(doc: dict | None = None) -> list[dict]:
    """The withdrawal entries of the committed manifest (or of ``doc``), refusing one that could select
    loosely: the four-field selector, an Acrobat product, a full identity, both block hashes and this
    tool's reason on every entry, no identity twice."""
    if doc is None:
        doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if list(doc.get("selector") or []) != list(SELECTOR) or doc.get("reason") != REASON:
        raise ValueError("install-matrix manifest: unexpected selector or reason")
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("install-matrix manifest: no entries")
    seen: set[tuple[str, ...]] = set()
    for entry in entries:
        key = _key(entry)
        if not all(key) or key[0] not in ACROBAT or entry.get("role") != "withdraw":
            raise ValueError(f"install-matrix manifest: incomplete or out-of-scope entry {key}")
        if entry.get("exclusion_reason") != REASON:
            raise ValueError(f"install-matrix manifest: entry reason is not {REASON}: {key}")
        if not all(len(str(entry.get(h) or "")) == 64 for h in ("block_sha256_before", "block_sha256_after")):
            raise ValueError(f"install-matrix manifest: entry lacks its block hashes: {key}")
        if key in seen:
            raise ValueError(f"install-matrix manifest: identity listed twice: {key}")
        seen.add(key)
    return entries


def stored_post(row: dict) -> tuple[str, str]:
    """(text, title) of the stored row, assembled as the collector assembles them at acceptance:
    each distinct part once, title(s) first; the stored body is the full text when kept, else the
    stored excerpt."""
    body = str(row.get("report_text") or "").strip() or str(row.get("report_text_excerpt") or "").strip()
    candidate = {"parent_title": row.get("parent_title"), "report_title": row.get("report_title"),
                 "report_text": body}
    seen: set[str] = set()
    parts: list[str] = []
    for field in ("parent_title", "report_title", "report_text"):
        value = str(candidate.get(field) or "").strip()
        key = " ".join(value.lower().split())
        if value and key not in seen:
            seen.add(key)
            parts.append(value)
    return " ".join(parts), collector._post_title(candidate)


def refused_rows(rows: list[dict], tracked_for=None) -> list[tuple[dict, str, str]]:
    """(row, reason, excerpt) for every COUNTED Acrobat row the install-matrix rule gives the base
    role. ``tracked_for(product_id)`` lists the builds the product tracks (default: its records)."""
    tracked_for = tracked_for or collector._tracked_versions
    cache: dict[str, list[str]] = {}
    out: list[tuple[dict, str, str]] = []
    for row in rows:
        if row.get("counted") is not True:
            continue
        excerpt = _rule_excerpt(row, cache, tracked_for)
        if excerpt is not None:
            out.append((row, REASON, excerpt))
    return out


def _rule_excerpt(row: dict, cache: dict[str, list[str]], tracked_for) -> str | None:
    pid = str(row.get("product_id") or "")
    version = str(row.get("update_version") or "").strip()
    if pid not in ACROBAT or not version:
        return None
    text, title = stored_post(row)
    if pid not in cache:
        cache[pid] = list(tracked_for(pid))
    role = collector._target_role(text, pid, version, cache[pid], title=title)
    return role.excerpt if role.vetoes and role.basis == MATRIX_BASIS else None


def withdrawn_by_this_audit(rows: list[dict], doc: dict | None = None) -> list[dict]:
    """Stored rows that stopped counting through THIS audited withdrawal: the row's identity is a pinned
    entry of the manifest and the row stores that entry's reason. The rule is not re-decided, so the answer
    does not move when the rule or the stored excerpt later changes. Another audit's evidence-loss check
    uses this to tell this withdrawal from an unaudited loss."""
    pinned = {_key(entry): str(entry["exclusion_reason"]) for entry in pinned_entries(doc)}
    return [row for row in rows
            if row.get("counted") is not True and _key(row) in pinned
            and str(row.get("exclusion_reason") or "") == pinned[_key(row)]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only-url", action="append", default=[],
                    help="Withdraw ONLY rows with this source_url. Repeatable.")
    ap.add_argument("--path", default=str(EVIDENCE_PATH))
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)

    path = Path(args.path)
    text = path.read_text(encoding="utf-8")
    rows = load_evidence(path)
    refused = refused_rows(rows)
    targeted = set(args.only_url)

    print("stored Acrobat rows: " + str(sum(1 for r in rows if str(r.get("product_id") or "") in ACROBAT)))
    print("counted rows naming a build only as an install-matrix base: " + str(len(refused)))
    for row, reason, excerpt in refused:
        url = str(row.get("source_url") or "")
        mark = "WITHDRAW   " if url in targeted else "report-only"
        print("  [" + mark + "] " + str(row.get("product_id")) + " " + str(row.get("update_version")) + "  " + reason)
        print("                 " + url)
        print("                 " + excerpt)

    if not targeted:
        print("no --only-url given: reporting only, nothing withdrawn")
        return 0

    changed = 0
    for row, reason, _excerpt in refused:
        if str(row.get("source_url") or "") not in targeted:
            continue
        text, moved = withdraw(text, row, reason)
        changed += 1 if moved else 0

    print("rows moved to audited withdrawal: " + str(changed))
    if changed and args.write:
        path.write_text(text, encoding="utf-8", newline="")
        print("WROTE " + str(path))
    elif changed:
        print("dry run: pass --write to persist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
