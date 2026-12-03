#!/usr/bin/env python3
"""Candidate-level rejection ledger: which candidate a collector refused, at which gate.

WHY THIS EXISTS. A collector's rejections were recorded only as aggregate counters, and for two of
the four collected families (OBS, Windows) not even per gate. A production benchmark found valid OBS
reports lost as silent `generic_or_no_concrete_issue` rejections that left no trace beyond a number
in a run log. A false rejection that cannot be named cannot be audited, so it cannot be fixed.

WHAT A ROW HOLDS, AND NOTHING ELSE (a POSITIVE allow-list, `ROW_FIELDS`):
    product_id, update_version, target_build, method_id, source_type   the patch and method it was judged for
    source_url                                                         the candidate's canonical URL key
    reason                                                             the gate/reason code that refused it
    run_id, first_seen, last_seen                                      provenance (run and UTC dates)
No report text, no title, no excerpt, no author name or handle: anything a collector hands over
beyond the URL and the reason code is dropped here, never stored. This is a diagnostic record, not a
review queue: nothing reads it to accept, count or publish anything.

COUNTS ONLY FOR SOME SOURCES. A source whose URLs may not be stored (`COUNT_ONLY_SOURCE_TYPES`, see
there) keeps its per-gate counts on the health row and leaves no ledger row and no candidate list.

ONE WRITER. Rows are derived from the method-health rows a collector already returns (the runner's
`collector_rows`), so the ledger has exactly the writers `evidence_method_health.yml` has, is written
in the same place (write mode only, after a collector succeeded and passed ownership validation),
and its per-gate counts cannot drift from the health row's `rejection_reasons`: both are computed
here, from the same list, by `attach_rejections`. The runner treats a ledger failure as a warning:
a diagnostics file never stops collection or writeback.

THE BOUND (stated once, enforced by `merge`, measured from the RUN date passed in, never from a date
found in the file):
    * a row whose `last_seen` is more than WINDOW_DAYS days before the run date is evicted; a row
      dated after the run date (a hand edit, a wrong clock) is clamped to the run date;
    * at most PER_IDENTITY_CAP rows per (product_id, update_version, target_build, method_id):
      candidates refused in THIS run first (by URL key, so the kept set does not depend on history),
      then older rows newest `last_seen` first -- the oldest are evicted.

QUIET RE-RUNS. A re-run that refuses the same candidate for the same reason leaves its row as it is:
`run_id` stays the run that first recorded that reason, and `last_seen` is refreshed only once it is
REFRESH_DAYS or more old (well inside the window, so a row still being refused is never evicted).
Two identical runs therefore leave the file byte-identical. A changed reason rewrites reason, run_id
and last_seen. A re-run never adds a second row for the same candidate.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

import yaml

if __package__:
    from .single_writer import atomic_replace, write_lock
    from .source_segments import LEARN_REPORT_KEY_PREFIX, report_url_key
else:  # pragma: no cover - imported as a bare module
    from single_writer import atomic_replace, write_lock  # type: ignore[no-redef]
    from source_segments import LEARN_REPORT_KEY_PREFIX, report_url_key  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[2]
LEDGER_PATH = ROOT / "_data" / "rejection_ledger.yml"

PER_IDENTITY_CAP = 50
WINDOW_DAYS = 30
REFRESH_DAYS = 7

# Transient key a collector sets on a method-health row. Never persisted in the health file:
# `normalize_method_health_row` keeps only METHOD_HEALTH_FIELDS, so it is dropped on write.
CANDIDATES_KEY = "rejected_candidates"

# Sources whose candidate URLs are NOT stored, only counted per gate on the health row. Microsoft
# Learn Q&A: whether its question URLs may be stored in this public repository is an open decision
# (the Learn terms of use; see the project's Learn storage decision), so until it is made, a
# rejected Learn question leaves a count and nothing else -- no ledger row, no URL in the run log.
COUNT_ONLY_SOURCE_TYPES = frozenset({"microsoft_learn_qna"})
COUNT_ONLY_HOSTS = frozenset({"learn.microsoft.com"})

IDENTITY_FIELDS = ("product_id", "update_version", "target_build", "method_id")
ROW_FIELDS = IDENTITY_FIELDS + ("source_type", "source_url", "reason", "run_id", "first_seen", "last_seen")
UNSPECIFIED = "unspecified"


def _text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def candidate_reason(item: dict[str, Any]) -> str:
    """The gate/reason code a collector recorded for a rejected candidate. Collectors use two
    shapes: evidence rows carry `exclusion_reason`, the OBS authority returns `reason`."""
    return _text(item.get("exclusion_reason") or item.get("reason")) or UNSPECIFIED


def url_is_count_only(url: str) -> bool:
    """True for a URL (raw or canonical key) from a count-only source (see COUNT_ONLY_SOURCE_TYPES)."""
    text = _text(url)
    if text.lower().startswith(LEARN_REPORT_KEY_PREFIX):
        return True
    try:
        host = (urlsplit(text).hostname or "").lower()
    except ValueError:
        return False
    return host in COUNT_ONLY_HOSTS


def is_count_only(source_type: Any, url: Any = "") -> bool:
    return _text(source_type) in COUNT_ONLY_SOURCE_TYPES or url_is_count_only(_text(url))


def attach_rejections(row: dict[str, Any], rejected: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """Set a method-health row's per-gate counts and its transient candidate list from ONE list.

    `rejection_reasons` is the existing optional health field ({code: count}); the candidates are
    reduced to (canonical URL key, reason) here, so no text field ever leaves the collector. A
    count-only source (COUNT_ONLY_SOURCE_TYPES) is counted and carries no candidate.
    Returns the same row for call-site convenience."""
    candidates: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    for item in rejected or ():
        if not isinstance(item, dict):
            continue
        reason = candidate_reason(item)
        counts[reason] = counts.get(reason, 0) + 1
        url = _text(item.get("source_url"))
        if is_count_only(row.get("source_type") or item.get("source_type"), url):
            continue
        candidates.append({"source_url": report_url_key(url), "reason": reason})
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


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def identity(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return tuple(_text(row.get(f)) for f in IDENTITY_FIELDS)  # type: ignore[return-value]


def row_key(row: dict[str, Any]) -> tuple[str, ...]:
    return identity(row) + (_text(row.get("source_url")),)


def normalize_row(row: dict[str, Any]) -> dict[str, str]:
    """Exactly ROW_FIELDS, every value a string. Any other key is dropped (positive allow-list)."""
    return {field: _text(row.get(field)) for field in ROW_FIELDS}


def rows_from_health(health_rows: Iterable[dict[str, Any]], *, run_id: str, run_date: str) -> list[dict[str, str]]:
    """Ledger rows for one run, from the method-health rows collectors returned. A candidate with
    no URL has nothing to key on, and a count-only source stores none: both are counted in the
    health row only."""
    out: dict[tuple[str, ...], dict[str, str]] = {}
    for health in health_rows or ():
        if not isinstance(health, dict):
            continue
        for cand in health.get(CANDIDATES_KEY) or ():
            url = _text((cand or {}).get("source_url"))
            if not url or is_count_only(health.get("source_type"), url):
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


def _clamp(text: str, run_day: date) -> str:
    """A date after the run date is clamped to it; anything else is kept as stored."""
    day = _as_date(text)
    return run_day.isoformat() if day is not None and day > run_day else text


def merge(existing: Iterable[dict[str, Any]], new: Iterable[dict[str, Any]], *,
          run_date: str | None = None, cap: int = PER_IDENTITY_CAP, window_days: int = WINDOW_DAYS,
          refresh_days: int = REFRESH_DAYS) -> list[dict[str, str]]:
    """Existing rows updated by this run's rows, then bounded (see the module docstring).

    `run_date` (UTC ISO date; default today) is the ONLY clock: the age window and the future-date
    clamp are measured from it, never from a date found in `existing`."""
    run_day = _as_date(run_date or "") or _as_date(today_utc())
    assert run_day is not None
    merged: dict[tuple[str, ...], dict[str, str]] = {}
    for row in existing or ():
        if isinstance(row, dict):
            clean = normalize_row(row)
            if is_count_only(clean["source_type"], clean["source_url"]):
                continue  # never kept, even if an older file stored one
            clean["first_seen"] = _clamp(clean["first_seen"], run_day)
            clean["last_seen"] = _clamp(clean["last_seen"], run_day)
            merged[row_key(clean)] = clean
    seen_now: set[tuple[str, ...]] = set()
    for row in new or ():
        if not isinstance(row, dict):
            continue
        clean = normalize_row(row)
        if is_count_only(clean["source_type"], clean["source_url"]):
            continue
        key = row_key(clean)
        seen_now.add(key)
        prior = merged.get(key)
        if prior is not None and prior["reason"] == clean["reason"]:
            # Same candidate, same gate: keep the stored row (run_id = the run that first recorded
            # this reason). last_seen moves only once it is refresh_days old, so re-runs are quiet.
            prior_seen = _as_date(prior["last_seen"])
            if prior_seen is None or (run_day - prior_seen).days >= refresh_days:
                prior["last_seen"] = clean["last_seen"]
            if not prior["first_seen"]:
                prior["first_seen"] = clean["first_seen"]
            continue
        if prior is not None and prior.get("first_seen"):
            clean["first_seen"] = min(prior["first_seen"], clean["first_seen"] or prior["first_seen"])
        merged[key] = clean
    horizon = run_day - timedelta(days=window_days)
    groups: dict[tuple[str, str, str, str], list[dict[str, str]]] = {}
    for key, row in merged.items():
        seen = _as_date(row["last_seen"])
        if seen is None or seen < horizon:
            continue
        groups.setdefault(identity(row), []).append(row)
    kept: list[dict[str, str]] = []
    for ident in sorted(groups):
        this_run = sorted((r for r in groups[ident] if row_key(r) in seen_now), key=lambda r: r["source_url"])
        older = sorted((r for r in groups[ident] if row_key(r) not in seen_now),
                       key=lambda r: (r["last_seen"], r["source_url"]), reverse=True)
        kept.extend(sorted((this_run + older)[:cap], key=lambda r: r["source_url"]))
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
    `path` defaults to the module's LEDGER_PATH at CALL time, so a test can repoint it. The file is
    rewritten only when its text changes."""
    path = Path(path) if path is not None else LEDGER_PATH
    run_id = run_id or run_id_from_env()
    run_date = run_date or today_utc()
    new = rows_from_health(health_rows, run_id=run_id, run_date=run_date)
    if not new:
        return 0, len(load(path))
    with write_lock(path):
        rows = merge(load(path), new, run_date=run_date)
        text = dump(rows)
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            atomic_replace(path, text.encode("utf-8"))
    return len(new), len(rows)


def gate_counts(rows: Iterable[dict[str, Any]], *, run_id: str | None = None) -> dict[tuple[str, str, str, str], dict[str, int]]:
    """{identity: {reason: count}} over ledger rows (only those of `run_id` when given) -- what each
    health row's `rejection_reasons` must equal for one run's URL-bearing candidates within the bound."""
    out: dict[tuple[str, str, str, str], dict[str, int]] = {}
    for row in rows or ():
        if run_id is not None and _text(row.get("run_id")) != run_id:
            continue
        bucket = out.setdefault(identity(row), {})
        reason = _text(row.get("reason")) or UNSPECIFIED
        bucket[reason] = bucket.get(reason, 0) + 1
    return {k: dict(sorted(v.items())) for k, v in out.items()}
