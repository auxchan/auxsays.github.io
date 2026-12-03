#!/usr/bin/env python3
"""Candidate-level rejection ledger (K1): which candidate a collector refused, at which gate.

WHY THIS EXISTS. A collector's rejections were recorded only as aggregate counters, and for two of
the four collected families (OBS, Windows) not even per gate. The 2026-12-02 production benchmark
(F05) found 8 of 60 valid OBS reports lost, six of them as silent `generic_or_no_concrete_issue`
rejections that left no trace beyond a number in a run log. A false rejection that cannot be named
cannot be audited, so it cannot be fixed.

WHAT A ROW HOLDS, AND NOTHING ELSE (a POSITIVE allow-list, `ROW_FIELDS`):
    product_id, update_version, target_build, method_id, source_type   the patch and method it was judged for
    source_url                                                         the candidate's canonical URL key
    reason                                                             the gate/reason code that refused it
    run_id, first_seen, last_seen                                      provenance (run and UTC dates)
No report text, no title, no excerpt, no author name or handle: anything a collector hands over
beyond the URL and the reason code is dropped here, never stored. This is a diagnostic record, not a
review queue: nothing reads it to accept, count or publish anything.

ONE WRITER. Rows are derived from the method-health rows a collector already returns (the runner's
`collector_rows`), so the ledger has exactly the writers `evidence_method_health.yml` has, is written
in the same place (write mode only, after a collector succeeded and passed ownership validation),
and its per-gate counts cannot drift from the health row's `rejection_reasons`: both are computed
here, from the same list, by `attach_rejections`.

THE BOUND (stated once, enforced by `merge`):
    * at most PER_IDENTITY_CAP rows per (product_id, update_version, target_build, method_id),
      newest `last_seen` first;
    * a row whose `last_seen` is more than WINDOW_DAYS days before the newest run date is evicted.
A re-run that refuses the same candidate again updates that row (reason, run_id, last_seen); it never
adds a second one.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

if __package__:
    from .single_writer import atomic_replace, write_lock
    from .source_segments import report_url_key
else:  # pragma: no cover - imported as a bare module
    from single_writer import atomic_replace, write_lock  # type: ignore[no-redef]
    from source_segments import report_url_key  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[2]
LEDGER_PATH = ROOT / "_data" / "rejection_ledger.yml"

PER_IDENTITY_CAP = 50
WINDOW_DAYS = 30

# Transient key a collector sets on a method-health row. Never persisted in the health file:
# `normalize_method_health_row` keeps only METHOD_HEALTH_FIELDS, so it is dropped on write.
CANDIDATES_KEY = "rejected_candidates"

IDENTITY_FIELDS = ("product_id", "update_version", "target_build", "method_id")
ROW_FIELDS = IDENTITY_FIELDS + ("source_type", "source_url", "reason", "run_id", "first_seen", "last_seen")
UNSPECIFIED = "unspecified"


def _text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def candidate_reason(item: dict[str, Any]) -> str:
    """The gate/reason code a collector recorded for a rejected candidate. Collectors use two
    shapes: evidence rows carry `exclusion_reason`, the OBS authority returns `reason`."""
    return _text(item.get("exclusion_reason") or item.get("reason")) or UNSPECIFIED


def attach_rejections(row: dict[str, Any], rejected: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """Set a method-health row's per-gate counts and its transient candidate list from ONE list.

    `rejection_reasons` is the existing optional health field ({code: count}); the candidates are
    reduced to (canonical URL key, reason) here, so no text field ever leaves the collector.
    Returns the same row for call-site convenience."""
    candidates: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    for item in rejected or ():
        if not isinstance(item, dict):
            continue
        reason = candidate_reason(item)
        counts[reason] = counts.get(reason, 0) + 1
        candidates.append({"source_url": report_url_key(_text(item.get("source_url"))), "reason": reason})
    if counts:
        row["rejection_reasons"] = dict(sorted(counts.items()))
    else:
        row.pop("rejection_reasons", None)
    row[CANDIDATES_KEY] = candidates
    return row


def run_id_from_env(env: dict[str, str] | None = None, *, now: datetime | None = None) -> str:
    env = os.environ if env is None else env
    run = _text(env.get("GITHUB_RUN_ID"))
    if run:
        attempt = _text(env.get("GITHUB_RUN_ATTEMPT"))
        return f"{run}-{attempt}" if attempt else run
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return f"local-{stamp}"


def identity(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return tuple(_text(row.get(f)) for f in IDENTITY_FIELDS)  # type: ignore[return-value]


def row_key(row: dict[str, Any]) -> tuple[str, ...]:
    return identity(row) + (_text(row.get("source_url")),)


def normalize_row(row: dict[str, Any]) -> dict[str, str]:
    """Exactly ROW_FIELDS, every value a string. Any other key is dropped (positive allow-list)."""
    return {field: _text(row.get(field)) for field in ROW_FIELDS}


def rows_from_health(health_rows: Iterable[dict[str, Any]], *, run_id: str, run_date: str) -> list[dict[str, str]]:
    """Ledger rows for one run, from the method-health rows collectors returned. A candidate with
    no URL has nothing to key on and is counted in the health row only."""
    out: dict[tuple[str, ...], dict[str, str]] = {}
    for health in health_rows or ():
        if not isinstance(health, dict):
            continue
        for cand in health.get(CANDIDATES_KEY) or ():
            url = _text((cand or {}).get("source_url"))
            if not url:
                continue
            row = normalize_row({
                **{f: health.get(f) for f in IDENTITY_FIELDS},
                "source_type": health.get("source_type"),
                "source_url": url,
                "reason": _text((cand or {}).get("reason")) or UNSPECIFIED,
                "run_id": run_id,
                "first_seen": run_date,
                "last_seen": run_date,
            })
            out[row_key(row)] = row
    return list(out.values())


def _as_date(text: str) -> date | None:
    try:
        return date.fromisoformat(_text(text)[:10])
    except ValueError:
        return None


def merge(existing: Iterable[dict[str, Any]], new: Iterable[dict[str, Any]], *,
          cap: int = PER_IDENTITY_CAP, window_days: int = WINDOW_DAYS) -> list[dict[str, str]]:
    """Existing rows updated by this run's rows, then bounded (see the module docstring)."""
    merged: dict[tuple[str, ...], dict[str, str]] = {}
    for row in existing or ():
        if isinstance(row, dict):
            clean = normalize_row(row)
            merged[row_key(clean)] = clean
    for row in new or ():
        if not isinstance(row, dict):
            continue
        clean = normalize_row(row)
        key = row_key(clean)
        prior = merged.get(key)
        if prior is not None and prior.get("first_seen"):
            clean["first_seen"] = min(prior["first_seen"], clean["first_seen"] or prior["first_seen"])
        merged[key] = clean
    dates = [d for d in (_as_date(r["last_seen"]) for r in merged.values()) if d is not None]
    horizon = (max(dates) - timedelta(days=window_days)) if dates else None
    groups: dict[tuple[str, str, str, str], list[dict[str, str]]] = {}
    for row in merged.values():
        seen = _as_date(row["last_seen"])
        if horizon is not None and (seen is None or seen < horizon):
            continue
        groups.setdefault(identity(row), []).append(row)
    kept: list[dict[str, str]] = []
    for ident in sorted(groups):
        rows = sorted(groups[ident], key=lambda r: (r["last_seen"], r["run_id"], r["source_url"]), reverse=True)
        kept.extend(sorted(rows[:cap], key=lambda r: r["source_url"]))
    return kept


def load(path: Path = LEDGER_PATH) -> list[dict[str, str]]:
    if not path.exists():
        return []
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rows = payload.get("rejections") if isinstance(payload, dict) else None
    return [normalize_row(r) for r in rows or () if isinstance(r, dict)]


def dump(rows: list[dict[str, str]]) -> str:
    payload = {"schema_version": 1, "per_identity_cap": PER_IDENTITY_CAP, "window_days": WINDOW_DAYS,
               "rejections": [normalize_row(r) for r in rows]}
    return yaml.safe_dump(payload, sort_keys=False, allow_unicode=True, width=1000)


def record_run(health_rows: Iterable[dict[str, Any]], *, path: Path | None = None,
               run_id: str | None = None, run_date: str | None = None) -> tuple[int, int]:
    """Merge one run's rejections into the ledger under the write lock. Returns (rows this run, total).

    The merge re-reads the file INSIDE the lock, so there is no stale baseline to reinstate.
    `path` defaults to the module's LEDGER_PATH at CALL time, so a test can repoint it."""
    path = Path(path) if path is not None else LEDGER_PATH
    run_id = run_id or run_id_from_env()
    run_date = run_date or datetime.now(timezone.utc).date().isoformat()
    new = rows_from_health(health_rows, run_id=run_id, run_date=run_date)
    if not new:
        return 0, len(load(path))
    with write_lock(path):
        rows = merge(load(path), new)
        text = dump(rows)
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            atomic_replace(path, text.encode("utf-8"))
    return len(new), len(rows)


def gate_counts(rows: Iterable[dict[str, Any]], *, run_id: str) -> dict[tuple[str, str, str, str], dict[str, int]]:
    """{identity: {reason: count}} for one run's ledger rows -- what each health row's
    `rejection_reasons` must equal (for URL-bearing candidates within the bound)."""
    out: dict[tuple[str, str, str, str], dict[str, int]] = {}
    for row in rows or ():
        if _text(row.get("run_id")) != run_id:
            continue
        bucket = out.setdefault(identity(row), {})
        reason = _text(row.get("reason")) or UNSPECIFIED
        bucket[reason] = bucket.get(reason, 0) + 1
    return {k: dict(sorted(v.items())) for k, v in out.items()}
