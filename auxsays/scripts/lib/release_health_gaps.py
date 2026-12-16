"""Official releases a stored Release Health roll-up names as a fix, with no record on that line: TELEMETRY ONLY.

WHY. Each Windows 11 servicing line's newest record carries Microsoft's Release Health roll-up for that version. A
resolved row names the KB that resolves it. When no record of that line carries that KB, the release the vendor points
readers to is missing from the store: its build is unknown, so no "What you can do" line can point at it, and nothing
said so -- a 23H2 out-of-band update went 26 days unnoticed.

WHAT IT IS. A pure read of records already stored: no fetch, no write, no record created, no source-health status
changed (a missing release is a coverage finding, never a reason to call the source partial). The daily coverage
assessment (assess_coverage.py) reports each finding as `resolving_release_missing`; its job summary and artifact are
the only outputs.

KEYED ON THE LINE'S OWN BRANCH. A finding is (product, version, build branch, KB), and a record "for that KB" means a
record of that same line carrying it as its target_kb. 24H2 and 25H2 share KBs, but each line needs its own record, so a
25H2 record never answers for 24H2. Only the KB a row names as RESOLVING is checked: an originating KB can sit on the
sibling branch (Microsoft dates some 24H2 issues by their 25H2 build), and is never flagged.

OLDER GAPS ARE NOT FINDINGS. The store keeps a line's records from a history cutoff on, so a fix released before the
line's oldest record has no record by design. A row is checked only when its originating build sits on this build line
(its branch or the sibling branch, by revision: patch_decision.same_build_line) at or after the line's oldest record; a
row with no originating build, or one that began before the store reaches, is never flagged.

THE ROLL-UP READ is lib/evidence_overview.line_statuses (the line's newest record, the parser's closed grammar, the rows
beyond the display cap when the record stores them as identifiers): the same read every page uses, never a second
parser.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from . import evidence_overview, patch_decision

FLAG_CODE = "resolving_release_missing"


def missing_resolving_releases(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every (line, KB) where the line's stored roll-up names KB as resolving a known issue and no record of that line
    carries KB. Sorted by product, version, branch, KB. Each finding names the record whose roll-up it was read from."""
    payloads: dict[str, list[Mapping[str, Any]]] = {}
    for rec in records:
        if isinstance(rec, Mapping):
            payloads.setdefault(str(rec.get("product_id") or "").strip(), []).append(rec)
    statuses = evidence_overview.line_statuses(payloads)
    held: dict[tuple[str, str, str], set[str]] = {}
    oldest: dict[tuple[str, str, str], int] = {}
    for recs in payloads.values():
        for rec in recs:
            key = evidence_overview.line_key(rec)
            if key is None:
                continue
            kb = str(rec.get("target_kb") or "").strip().upper()
            if kb:
                held.setdefault(key, set()).add(kb)
            rev = _revision(str(rec.get("target_build") or ""), key[2])
            if rev is not None:
                oldest[key] = min(rev, oldest.get(key, rev))
    out: list[dict[str, Any]] = []
    for key in sorted(statuses):
        status = statuses[key]
        named = []
        for issue in status.get("issues") or []:
            kb = str(issue.get("resolved_by") or "").strip().upper()
            began = _revision(str(issue.get("build") or ""), key[2])
            if (issue.get("state") == "resolved" and kb and kb not in held.get(key, set()) and kb not in named
                    and began is not None and key in oldest and began >= oldest[key]):
                named.append(kb)
        for kb in named:
            out.append({"product_id": key[0], "update_version": key[1], "branch": key[2], "kb": kb,
                        "named_by": str(status.get("record") or ""), "checked": str(status.get("checked") or "")})
    return out


def _revision(build: str, branch: str) -> int | None:
    """The revision of `build` when it sits on `branch`'s build line (the branch or its sibling), else None."""
    parts = build.strip().split(".")
    if len(parts) != 2 or not all(p.isdigit() for p in parts) or not patch_decision.same_build_line(parts[0], branch):
        return None
    return int(parts[1])


def _front(path: Path) -> dict[str, Any] | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    try:
        front = yaml.load(text[3:end], Loader=yaml.SafeLoader)  # SafeLoader: never the C loader (deep nesting)
    except Exception:  # noqa: BLE001 - one unreadable record is skipped, never fatal to telemetry
        return None
    return front if isinstance(front, dict) else None


def load_line_records(records_dir: Path) -> list[dict[str, Any]]:
    """The stored records of every servicing-line product (front matter only)."""
    out = []
    for path in sorted(Path(records_dir).glob("*.md")):
        head = path.read_text(encoding="utf-8", errors="replace")[:4000]
        if not any(f"product_id: {pid}" in head for pid in evidence_overview.SERVICING_LINE_PRODUCTS):
            continue
        front = _front(path)
        if front and str(front.get("product_id") or "") in evidence_overview.SERVICING_LINE_PRODUCTS:
            out.append(front)
    return out
