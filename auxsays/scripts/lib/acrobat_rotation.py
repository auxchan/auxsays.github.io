"""Rotating record coverage for the Acrobat community collector (R4-ACR).

THE DEFECT THIS CLOSES
----------------------
The collector walked its 199 records per edition newest-first and stopped on a 1200 s deadline after
about 10 of them. Measured on 12 scheduled runs (2026-11-20..26): Pro attempted 11.0 records a run on
average, Reader 10.1, always the same newest handful. On 2026-11-26 that left 202 of 398 Acrobat pages
reading COLLECTION STALE (last reached by a one-off dispatch in August-October) and 153 more that the
collector had NEVER attempted. A newest-first walk under a fixed budget is a ceiling on reach, not an
order: everything below the head is stranded for good.

WHAT THIS DOES INSTEAD
----------------------
It reallocates the SAME budget. Per edition and per untargeted run:

  1. Recent window: the `RECENT_WINDOW` newest records by release. Its `RECENT_SLOTS` least-recently-
     checked members go first, so each recent release is revisited every ceil(W / R) runs.
  2. Fill: every other record, least-recently-checked first.
  3. Cap: the walk stops after `max_records_per_run()` records (default 10, below the measured mean),
     so Adobe Community requests per run cannot rise: the method's per-record request count is fixed.
  4. Request ceiling and pause: the walk also stops before a record that could take the run's Adobe
     requests past `max_adobe_requests_per_run()` (40), and consecutive records are at least
     `MIN_RECORD_PAUSE_SECONDS` apart. The order is planned for the walk the ceiling allows
     (`order_cap`), so the retry slots never take the fill's share.

The walk state is the `last_run` the collector already writes on each record's
`adobe_community_algolia_search` row in `_data/evidence_method_health.yml`. No new file and no new
writer: the store the writeback already commits IS the rotation cursor.

STALE FAILURES ARE RETRIED (K4). A failed attempt is a check, so a record whose search broke sits in the
least-recently-checked queue like any other -- and when the failure is older than the queue is long it
waits behind every record checked before it. Measured 2026-12-02: 33 Pro rows stuck `broken` for 35
days from ONE run (2026-10-28, 32 network errors, 1 invalid JSON), positions 51-83 of the next order.
A record whose newest primary row is `broken`/`blocked` and older than `RETRY_FAILED_AFTER_DAYS` is
RETRY-DUE: it takes up to `retry_slots_for(cap)` slots ahead of the fill, oldest failure first. The
slots are carved out of the SAME cap, never added to it, and are at most half the fill, so a refusing
source cannot starve the rest of the corpus, and a retried failure is stamped again and is not due for
another `RETRY_FAILED_AFTER_DAYS`. Requests per run are unchanged: the walk still stops at the cap.

DETERMINISM. Every order is a sort on (last check, release date, version) -- never on array position,
whose ties are arbitrary (memory array-position-is-not-chronology). A missing, unparseable or future
timestamp counts as "never checked", which sorts first: a record whose telemetry is unusable is the one
that most needs a visit, and a future stamp must not hide a record for ever.

Pure module: callers pass the records, the stored rows and `now`. Nothing here reads the network.
"""
from __future__ import annotations

import math
import os
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

from .patch_identity import patch_key

PRIMARY_METHOD = "adobe_community_algolia_search"
RECENT_WINDOW = 4
RECENT_SLOTS = 2
DEFAULT_MAX_RECORDS_PER_RUN = 10
MAX_RECORDS_ENV = "AUXSAYS_ACROBAT_MAX_RECORDS_PER_RUN"
# Collection runs that actually walked Acrobat, measured 2026-12-23 from the rotation cursor itself (the
# distinct `last_run` stamps on the adobe_community_algolia_search rows in _data/evidence_method_health.yml,
# Pro and Reader alike): from 2026-12-13T00:00Z, 39 stamps in 10.43 days = 3.64/day; from 2026-12-17T00:00Z,
# 26-27 stamps in 6.57 days = 3.8-4.0/day; the Patch Evidence Collection run list, 23 runs in 5.96 days =
# 3.86/day. Scheduled runs plus the missed-run recovery dispatches, which walk the same rotation. The rate
# depends on the window, so this is the lowest of them rounded down: 3.6. Was 2.0 (20 scheduled runs in
# 9.4 days, 2026-11-17..26), which made every run warn `revisit_bound_exceeds_freshness_window` once an
# edition passed 172 records (the walk reaches 8 records a run at the 40-request ceiling): at 223 records
# it stated 37 runs = 18.5 days, where the delivered cadence gives 10.3. Records still stale from the
# slower weeks before 2026-12-17 are reported on the same line as `stale_remaining` /
# `oldest_last_checked`, which this constant does not touch.
# Used ONLY to state the revisit bound in days against the freshness window on the `acrobat_coverage`
# line (adobe_acrobat_community._emit_coverage): it feeds no order, no cap, no ceiling and no schedule.
DELIVERED_RUNS_PER_DAY = 3.6
# Requests one record can cost the primary method: 1 searchToken + up to MAX_ALGOLIA_QUERIES (3)
# Algolia queries + 1 getTopics batch. Stated here for the ceiling arithmetic; the collector's own
# constants are what bound it, and the replay test pins that the two agree.
MAX_REQUESTS_PER_RECORD = 5
# THE REQUEST CEILING. The owner's rule for the Adobe collectors is "logged out and at a slow, polite
# rate (no rate increase)". Until the collector stopped re-parsing the same files, CPU time held a run
# to 3-5 records and at most 30 Adobe Community + Algolia requests per edition (the highest observed
# in the recorded runs); with the CPU waste gone the record cap of 10 would allow up to 50. So every
# run, rotation or targeted, also stops starting records once the next one could take the edition's
# Adobe requests for the run past this ceiling. The unvisited records wait for a later run, exactly as
# a deadline stop leaves them. Configuration can lower it, never raise it.
# Raised from 30 to 40 on 2026-12-17 as an owner-approved trial: 8 records of 5 requests per run instead
# of 6, which shortens the worst-case revisit of the older records from about 25.5 to about 17 days.
# To undo, set this back to 30 (or lower it per run with the environment variable below).
DEFAULT_MAX_ADOBE_REQUESTS_PER_RUN = 40
MAX_ADOBE_REQUESTS_ENV = "AUXSAYS_ACROBAT_MAX_REQUESTS_PER_RUN"
# THE PAUSE. Consecutive Acrobat records are at least this far apart, so the requests the faster run
# keeps are not sent closer together than one record's own searches. Without the CPU gaps a run's
# average spacing is still denser than before (about 24 s per request on CI instead of 64-77 s); the
# owner approved that increase in rate, and later the per-run volume above at 40.
MIN_RECORD_PAUSE_SECONDS = 60.0
NEVER = float("-inf")
# A failed primary search older than this is retried ahead of the least-recently-checked fill.
RETRY_FAILED_AFTER_DAYS = 7
FAILED_STATUSES = frozenset({"broken", "blocked"})
# A row the per-source off switch wrote (lib/source_off_switch.py: status `disabled`, this reason) is
# NOT A CHECK. While Adobe Community is switched off, every stored record gets one such row per run,
# all with that run's `last_run`; read as checks they collapsed the cursor (measured on Acrobat Pro:
# 60 distinct check times became 1), so on switching back on every record tied and the walk fell back
# to release order -- the stranded tail this module exists to prevent -- and the run's summary
# claimed ~200 records attempted when none was. Such a row speaks for its record by the last time the
# source ANSWERED it, `last_good_at`, which upsert_method_health carries through a disabled row
# unchanged; a record whose last real attempt failed therefore reads older, and is visited sooner.
SWITCHED_OFF_REASON = "switched_off_by_owner"


def is_switched_off_row(row: Mapping[str, Any]) -> bool:
    return (str(row.get("status") or "").strip().lower() == "disabled"
            and str(row.get("blocked_reason") or "").strip() == SWITCHED_OFF_REASON)


def _check_stamp(row: Mapping[str, Any], now: datetime) -> float:
    return _epoch(row.get("last_good_at") if is_switched_off_row(row) else row.get("last_run"), now)


def max_records_per_run(env: Mapping[str, str] | None = None) -> int:
    """The per-edition, per-run record cap. Invalid or non-positive values fall back to the default:
    a typo must not silently remove the bound that keeps Adobe requests from rising."""
    raw = str((os.environ if env is None else env).get(MAX_RECORDS_ENV) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_RECORDS_PER_RUN
    return value if 0 < value <= DEFAULT_MAX_RECORDS_PER_RUN else DEFAULT_MAX_RECORDS_PER_RUN


def max_adobe_requests_per_run(env: Mapping[str, str] | None = None) -> int:
    """The per-edition, per-run ceiling on Adobe Community + Algolia requests. As with the record cap,
    an invalid, non-positive or higher value falls back to the default: configuration can only lower it.
    A value below one record's cost is raised to MAX_REQUESTS_PER_RECORD: a ceiling no record fits under
    would stop every walk before its first record, silently switching collection off with no `disabled`
    row, and a budget setting must never do that (switching off is the per-source off switch's job)."""
    raw = str((os.environ if env is None else env).get(MAX_ADOBE_REQUESTS_ENV) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_ADOBE_REQUESTS_PER_RUN
    if not 0 < value <= DEFAULT_MAX_ADOBE_REQUESTS_PER_RUN:
        return DEFAULT_MAX_ADOBE_REQUESTS_PER_RUN
    return max(value, MAX_REQUESTS_PER_RECORD)


def records_per_run_at_ceiling(ceiling: int) -> int:
    """Records a run is sure to reach under the request ceiling: each record can cost up to
    MAX_REQUESTS_PER_RECORD, so this many always fit (records that cost less can leave room for one more)."""
    return max(1, int(ceiling) // MAX_REQUESTS_PER_RECORD)


def order_cap(cap: int | None, ceiling: int | None) -> int | None:
    """The walk length the rotation order is planned for: the record cap, or fewer when the request
    ceiling stops the walk sooner. Planning for 10 slots when only 6 are reached would let the retry
    slots (carved as half of what the recent picks leave) take every slot the fill was meant to keep."""
    if cap is None or ceiling is None:
        return cap
    return min(int(cap), records_per_run_at_ceiling(ceiling))


def _epoch(value: Any, now: datetime) -> float:
    raw = str(value or "").strip()
    if not raw:
        return NEVER
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return NEVER
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    stamp = moment.timestamp()
    return NEVER if stamp > now.timestamp() else stamp


def last_checked(product_id: str, rows: Iterable[Mapping[str, Any]], now: datetime) -> dict[tuple[str, str, str], float]:
    """{patch key: epoch of the latest usable primary-method attempt} for one edition."""
    out: dict[tuple[str, str, str], float] = {}
    for row in rows:
        if str(row.get("product_id") or "") != product_id or row.get("method_id") != PRIMARY_METHOD:
            continue
        key = patch_key(product_id, row.get("update_version"), row.get("target_build"))
        stamp = _check_stamp(row, now)
        if stamp > out.get(key, NEVER):
            out[key] = stamp
    return out


def retry_due(product_id: str, rows: Iterable[Mapping[str, Any]], now: datetime, *,
              after_days: float = RETRY_FAILED_AFTER_DAYS) -> dict[tuple[str, str, str], float]:
    """{patch key: epoch of its failed check} for records whose NEWEST usable primary-method row is a
    failure (`broken`/`blocked`) older than `after_days`. Only the newest row speaks: a record that
    failed once and then succeeded is not due, and a record that failed again yesterday is not due."""
    newest: dict[tuple[str, str, str], tuple[float, str]] = {}
    for row in rows:
        if str(row.get("product_id") or "") != product_id or row.get("method_id") != PRIMARY_METHOD:
            continue
        key = patch_key(product_id, row.get("update_version"), row.get("target_build"))
        stamp = _epoch(row.get("last_run"), now)
        if stamp == NEVER:
            continue
        status = str(row.get("status") or "").strip().lower()
        if key not in newest or stamp > newest[key][0]:
            newest[key] = (stamp, status)
    limit = now.timestamp() - after_days * 86400
    return {key: stamp for key, (stamp, status) in newest.items()
            if status in FAILED_STATUSES and stamp < limit}


def retry_slots_for(cap: int | None, picks: int) -> int:
    """Slots a run gives retry-due records: at most HALF of what the recent picks leave, so the
    least-recently-checked fill always keeps the other half (0 at caps of 3 or less, where the fill
    alone still reaches every record within the revisit bound). Carved out of the cap, never added."""
    cap = DEFAULT_MAX_RECORDS_PER_RUN if cap is None else int(cap)
    return max(0, (cap - picks) // 2)


def _key(record: Any) -> tuple[str, str, str]:
    return patch_key(record.product_id, record.update_version, getattr(record, "target_build", ""))


def _release_desc(record: Any) -> tuple[str, str]:
    return (str(getattr(record, "update_published_at", "") or ""), str(record.update_version or ""))


def _lru_sorted(records: Sequence[Any], checked: Mapping[tuple[str, str, str], float]) -> list[Any]:
    # Release date and version DESCENDING inside a timestamp tie, done as two stable sorts so no
    # string has to be negated: first newest-first, then (stable) by last check ascending.
    by_release = sorted(records, key=_release_desc, reverse=True)
    return sorted(by_release, key=lambda r: checked.get(_key(r), NEVER))


def recent_slots_for(cap: int | None, slots: int = RECENT_SLOTS) -> int:
    """Recent-window picks a run can afford while leaving at least ONE slot for the rest of the corpus.

    A lowered cap (the documented way to shed Adobe load) must not hand every slot to the newest
    records: at cap 1 or 2 with two recent picks the fill got nothing and 195 of 199 records were never
    reached again. So the recent window keeps at most cap - 1 picks; at cap 1 it gets none and the
    whole corpus is one least-recently-checked pool, the newest included, so nothing starves."""
    if cap is None:
        return max(0, slots)
    return max(0, min(slots, cap - 1))


def rotation_order(records: Sequence[Any], rows: Iterable[Mapping[str, Any]], now: datetime, *,
                   window: int = RECENT_WINDOW, slots: int = RECENT_SLOTS,
                   cap: int | None = None) -> list[Any]:
    """Every record exactly once: recent picks, then the least-recently-checked fill, then the
    recent-window members not picked this run. The caller's cap decides how far the walk gets; passing
    it here also keeps at least one fill slot (see `recent_slots_for`).

    A FAILED attempt counts as a check. The collector stamps `last_run` on a blocked/broken row as on a
    successful one, and the rotation does not move failed records to the front: a failure here is
    almost always the source refusing or an outage, and re-trying the same records first would spend a
    capped budget against a refusing source while the tail stalls. The failed row stays visible as
    broken/blocked, and the record is retried within one revisit bound.

    EXCEPT A STALE FAILURE (K4): once a failure is older than `RETRY_FAILED_AFTER_DAYS` the record is
    retry-due and takes one of `retry_slots_for(cap, picks)` slots ahead of the fill, oldest failure
    first. The order is still every record exactly once, so the cap alone bounds the requests."""
    if not records:
        return []
    product_id = records[0].product_id
    rows = list(rows)
    checked = last_checked(product_id, rows, now)
    due = retry_due(product_id, rows, now)
    picks_n = recent_slots_for(cap, slots)
    if picks_n == 0 and cap is not None:
        return _with_retries(_lru_sorted(list(records), checked), due, retry_slots_for(cap, 0))
    newest = sorted(records, key=_release_desc, reverse=True)
    recent = newest[:max(0, window)]
    recent_ids = {id(r) for r in recent}
    recent_lru = _lru_sorted(recent, checked)
    picks, held = recent_lru[:picks_n], recent_lru[picks_n:]
    fill = _lru_sorted([r for r in records if id(r) not in recent_ids], checked)
    return picks + _with_retries(fill, due, retry_slots_for(cap, picks_n)) + held


def _with_retries(fill: list[Any], due: Mapping[tuple[str, str, str], float], slots: int) -> list[Any]:
    """`fill` with up to `slots` retry-due members moved to its front, oldest failure first (ties keep
    the fill's own deterministic order). Nothing is added or dropped."""
    if slots <= 0 or not due:
        return fill
    ranked = sorted((r for r in fill if _key(r) in due), key=lambda r: due[_key(r)])[:slots]
    chosen = {id(r) for r in ranked}
    return ranked + [r for r in fill if id(r) not in chosen]


def revisit_bound_runs(total: int, cap: int, *, window: int = RECENT_WINDOW,
                       slots: int = RECENT_SLOTS) -> int:
    """Worst case, in runs, before a record outside the recent window is attempted again, when every
    run attempts `cap` records. Always finite for cap >= 1 (see `recent_slots_for`)."""
    cap = max(1, int(cap))
    recent = min(window, total)
    picks = min(recent_slots_for(cap, slots), recent)
    if picks == 0:
        return math.ceil(total / cap) if total else 0
    fill_population = total - recent
    if fill_population <= 0:
        return math.ceil(recent / picks)
    return math.ceil(fill_population / (cap - picks))


def revisit_bound_days(bound_runs: int, runs_per_day: float) -> float:
    return round(bound_runs / runs_per_day, 1) if runs_per_day > 0 else float("inf")


def coverage_state(records: Sequence[Any], rows: Iterable[Mapping[str, Any]], now: datetime,
                   thresholds: Any) -> dict[str, Any]:
    """Stale / never-attempted counts for one edition, by the repo's own monitoring ladder."""
    from . import monitoring_health as mh  # noqa: PLC0415
    rows = list(rows)
    states: Counter[str] = Counter()
    never = 0
    oldest = None
    if records:
        checked = last_checked(records[0].product_id, rows, now)
    else:
        checked = {}
    for record in records:
        ident = {"product_id": record.product_id, "update_version": record.update_version,
                 "target_build": getattr(record, "target_build", "")}
        states[mh.ladder(mh.rows_for(ident, rows), published_at=record.update_published_at,
                         report_count=0, now=now, thresholds=thresholds)] += 1
        stamp = checked.get(_key(record), NEVER)
        if stamp == NEVER:
            never += 1
        elif oldest is None or stamp < oldest:
            oldest = stamp
    return {
        "records_total": len(records),
        "stale_remaining": states.get(mh.COLLECTION_STALE, 0),
        "never_attempted_remaining": never,
        "oldest_last_checked": (datetime.fromtimestamp(oldest, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                                if oldest is not None else ""),
    }


def coverage_summary(product_id: str, rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The latest run's telemetry for one edition, recomputed from the PERSISTED primary-method rows
    (those carrying the newest `last_run`). This is what makes the stored rows the telemetry: a run
    summary can be rebuilt from the committed store without the run's log."""
    # A switched-off row is not an attempt, so it is not part of any run's telemetry.
    primary = [r for r in rows if str(r.get("product_id") or "") == product_id
               and r.get("method_id") == PRIMARY_METHOD and not is_switched_off_row(r)]
    if not primary:
        return {"product_id": product_id, "last_run": "", "records_attempted": 0}
    latest = max(str(r.get("last_run") or "") for r in primary)
    run = [r for r in primary if str(r.get("last_run") or "") == latest]
    reasons: Counter[str] = Counter()
    for r in run:
        reasons.update({str(k): int(v) for k, v in (r.get("rejection_reasons") or {}).items()})
    measured = [r for r in run if r.get("requests") is not None]
    return {
        "product_id": product_id,
        "last_run": latest,
        "records_attempted": len(run),
        "successful_searches": sum(1 for r in run if str(r.get("status") or "") in
                                   {"success", "no_results", "partial", "low_confidence"}),
        "accepted_reports": sum(int(r.get("accepted_reports") or 0) for r in run),
        "rejection_reasons": dict(sorted(reasons.items())),
        # None, not 0, when no row of the run measured requests: an unmeasured cost is not a free one.
        "requests": sum(int(r["requests"]) for r in measured) if measured else None,
    }
