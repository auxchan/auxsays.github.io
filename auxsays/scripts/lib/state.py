"""State helpers for idempotent patch ingestion and source health.

The ingestion state is the operational ledger for AUXSAYS official-source
fetching. It should answer two separate questions:

1. Have we already written this specific patch record?
2. Is this source currently healthy, degraded, failing, disabled, or staged?
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Seen-history retention per source. This MUST be at least as large as the widest
# candidate scan window any enabled source can use, so that no record identity that
# is still inside an active scan window is evicted from `seen` and then re-ingested
# on the next run (which would burn the per-run write budget and churn files).
#
# The default scan window is patch_ingest.BACKFILL_SCAN_LIMIT (200); a source may
# only NARROW it via ingestion.scan_limit (validated to be <= this value), so 200
# covers every permitted window. Kept as an explicit constant here (rather than
# imported from patch_ingest) to avoid a circular import; patch_ingest asserts
# BACKFILL_SCAN_LIMIT <= SEEN_RETENTION so the two cannot silently drift apart.
SEEN_RETENTION = 200


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # newline="" so Python's text layer does not translate "\n" to the platform separator. This is
    # a TRACKED data file, and `test_teams_record_cleanup` requires it to be LF-only; an ingestion
    # run on Windows rewrote all 2034 line endings as CRLF and turned that suite red, with a diff
    # touching every line of the file. Production runs on Linux, where the bug is invisible.
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8", newline="")


def source_state(state: dict[str, Any], product_id: str) -> dict[str, Any]:
    sources = state.setdefault("sources", {})
    return sources.setdefault(product_id, {"seen": []})


def mark_seen(state: dict[str, Any], product_id: str, record_id: str) -> None:
    bucket = source_state(state, product_id)
    seen = bucket.setdefault("seen", [])
    if record_id not in seen:
        seen.insert(0, record_id)
        del seen[SEEN_RETENTION:]


def is_seen(state: dict[str, Any], product_id: str, record_id: str) -> bool:
    return record_id in source_state(state, product_id).get("seen", [])


# How many consecutive checks a source may produce NO RECORD on before that silence is treated as
# rot rather than as a quiet period. This is not a release-cadence threshold and must not be read as
# one: it counts CHECKS, not days, so it means "this source has been asked N times in a row and
# produced nothing". A source may override it when its own publishing rhythm makes a longer silence
# normal (`ingestion.empty_extraction_tolerance`).
#
# A FAILED FETCH COUNTS TOO. The question this counter answers is "how long since this source last
# gave us a record", and a 403 answers it just as much as an empty parse does. Counting only the
# empty parses would restart the clock whenever a source changed failure mode -- which is exactly
# what the four Elgato sources did: they served HTTP 403 for 13 consecutive runs, then recovered
# transport and began fetching 30 articles and extracting 0 from them. Nothing about that sequence
# is a source that has been quiet for one check.
#
# 12 is deliberately generous. Ingestion runs on a 6-hourly chain, so 12 consecutive empties is
# roughly three days of a source returning a page that yields no record at all. Netlify has been in
# that state since 2026-04-29.
DEFAULT_EMPTY_EXTRACTION_TOLERANCE = 12


def mismatch_note(upstream_candidates: int) -> str:
    """The one sentence that describes a structural extraction mismatch.

    Shared so the persisted bucket, the health row, the `::warning` annotation and the step
    summary cannot drift into four hand-maintained wordings of the same finding.
    """
    return (f"Fetch succeeded and the source still lists {int(upstream_candidates)} upstream "
            "entries, but the extractor matched none of them. That is a parser/extractor "
            "mismatch, not a quiet period: the page is reachable and its contents no longer fit "
            "this source's extraction rules.")


def partial_note(primary_error_type: str) -> str:
    """The one sentence for a source whose PRIMARY failed while a fallback answered.

    Shared by the persisted bucket and the run's health row, like `mismatch_note`. It never says
    "Fetch succeeded": the fetch that succeeded was the fallback, and a fallback (for Premiere Pro,
    a pinned announcement of one release) cannot show whether newer releases exist.
    """
    kind = str(primary_error_type or "").strip() or "error"
    return (f"The primary official source failed on this check ({kind}). Only the fallback source "
            "answered, so this check does not show whether newer releases exist.")


def refusal_note(count: int) -> str:
    """The one sentence for records refused for an invalid publication date. Shared by the persisted
    bucket, the health row and the run annotation, like `mismatch_note`."""
    return (f"{int(count)} official record(s) refused on this check: the publication date is not an ISO "
            "date. Nothing was written for them.")


def listing_refusal_note(count: int, blocking: bool = True) -> str:
    """The one sentence for releases the official source LISTED but the adapter could not establish
    (K4). Shared by the persisted bucket and the health row, like `refusal_note`. ``blocking`` says
    whether one of them is newer than the newest release the check produced (see
    `listing_refusals_block`); when none is, the sentence says so instead of implying a gap at the top."""
    if blocking:
        return (f"{int(count)} release(s) listed by the official source produced no record on this check: "
                "the build could not be established. They are refused and listed, not dropped.")
    return (f"{int(count)} older release(s) listed by the official source produced no record: the build "
            "could not be established. They are refused and listed, not dropped; the newest listed "
            "release was produced.")


def listing_refusals_block(listing_refusals: list[dict[str, Any]] | None) -> bool:
    """MUST-1: does a listing refusal keep this check short of `healthy`? Only one NEWER than the
    newest release the check produced (`newer_than_produced`, set by the adapter) -- then the newest
    release really is missing. A known historical refusal (Acrobat 25.001.20xx, a mask no real build
    fits) never does, or it would hold the public labels at "checks failing" for good. A refusal that
    does not say is read as newer (fail closed)."""
    return any(bool(r.get("newer_than_produced", True)) for r in (listing_refusals or [])
               if isinstance(r, dict))


def discovery_note() -> str:
    """The one sentence for a failed release-discovery stage. Shared by the persisted bucket and the
    health row, like `partial_note`."""
    return ("Release discovery failed on this check, so it does not show whether newer releases "
            "were published.")


# Written only when a source's discovery stage failed; absent otherwise, so other buckets stay
# byte-identical.
DISCOVERY_FIELDS = ("discovery_error",)


# Written only when a check refused a listed release (K4); same retention rule as REFUSAL_FIELDS.
LISTING_REFUSAL_FIELDS = ("listing_refused_count", "listing_refused")


# Written only when a check refused something, so the other buckets stay byte-identical; at most
# this many refusals are kept by name, the count is always complete.
REFUSAL_FIELDS = ("refused_record_count", "refused_records")
REFUSALS_LISTED = 5


def has_ever_extracted(bucket: dict[str, Any]) -> bool:
    """Has this source EVER produced a record, over its whole life?

    `last_extraction_at` only exists from PR #136 onwards. A source that extracted records for
    months before that field was invented carries no `last_extraction_at` at all, so a threshold
    reading that field alone treats a veteran source as one that has never worked -- and would
    report `broken` ("the extractor never fitted") for what is really `stale` ("it used to work").
    The `seen` ledger is the durable lifetime record that predates the field, so it bootstraps the
    answer for those sources.

    It is a bootstrap, not a second opinion: a source with a `seen` ledger HAS extracted the
    records in it, whenever that was. On the live fleet today the two agree everywhere -- every
    bucket with `seen` also has `last_extraction_at` -- so this changes no current classification.
    It exists so that the next source whose history predates the field is not mislabelled, which is
    the general form of the defect recorded in `telemetry-defaults-that-flatter`: a new counter
    starts at zero at deployment and lies about every subject older than itself.
    """
    return bool(bucket.get("last_extraction_at")) or bool(bucket.get("seen"))


def classify_success(fetched: int, written: int, skipped: int,
                     *, consecutive_empty: int = 0,
                     tolerance: int = DEFAULT_EMPTY_EXTRACTION_TOLERANCE,
                     ever_extracted: bool = False,
                     extraction_mismatch: bool = False,
                     primary_failed: bool = False,
                     listing_refused: bool = False,
                     discovery_failed: bool = False) -> str:
    """Classify a successful adapter run without pretending every success is equal.

    A FETCH that succeeds is not an EXTRACTION that succeeded, and the difference is the whole
    point of this function. Four outcomes, where there used to be two:

      healthy     records came back.
      no_results  the fetch worked and produced nothing, and that is still plausibly normal --
                  the source simply has not published since the last check.
      stale       it USED to extract records and has now produced nothing `tolerance` times in a
                  row. Something changed after it was working.
      broken      it has produced nothing `tolerance` times in a row and has NEVER extracted a
                  record. That is not a quiet period; the extractor has never matched this source.

    `stale` and `broken` are separated on purpose. They need different repairs -- one is a source
    that moved, the other is an extractor that never fitted -- and collapsing them would hide which
    of the two you are looking at.

    THIS DISTINCTION IS THE DEFECT THIS FUNCTION EXISTS TO CLOSE. It used to return `degraded` for
    every zero-extraction run, with a note that said the state "can mean no new updates or that the
    parser needs review" -- i.e. it recorded that it could not tell the two apart, and then let the
    run report success anyway. Measured on Netlify at 3a47e1f8: `www.netlify.com/changelog/` returns
    HTTP 200 and 152 KB containing 41 `/changelog/` links, and `NETLIFY_DETAIL_RE` in
    `adapters/html_changelog.py` requires `/changelog/YYYY/M/D/slug/`. Zero of the 41 match, because
    the site moved to slug-only URLs. The fetch is perfect, the extractor matches nothing, and every
    run since has reported `status: "success"`.

    partial     (`primary_failed`) the source's PRIMARY failed and a fallback answered. It replaces
                `healthy` and `no_results` only; `stale` and `broken` are worse and stay. Measured
                on Premiere Pro: HelpX has refused CI with HTTP 403 since 2026-09-08, the pinned
                26.2.2 announcement answered every run, and the lane read `healthy` while it could
                see nothing newer than May.
    """
    # listing_refused (K4): the source LISTED a release the adapter could not turn into a record (an
    # Acrobat "26.002.2xxxx" placeholder build). The check answered but did not cover the source, so
    # it reads `partial` like a primary failure -- never `healthy` while a listed release is missing.
    # discovery_failed: the source's release DISCOVERY stage (Premiere's announcements-board listing)
    # failed or was switched off, so newer releases may exist that this check could not see.
    impaired = primary_failed or listing_refused or discovery_failed
    if fetched > 0:
        return "partial" if impaired else "healthy"
    # STRUCTURAL EVIDENCE BEATS THE CLOCK. `extraction_mismatch` means the adapter looked at the
    # upstream listing, recognised entries that belong to this source, and mapped NONE of them --
    # Netlify's 9 changelog entries against a detail pattern that requires a date path, or an
    # Elgato help-center article whose version line the parser cannot read. That is not a quiet
    # period that might end tomorrow; it is an extractor that does not fit the source as it is
    # now, and waiting `tolerance` more checks to say so only delays the repair.
    #
    # The tolerance path below stays exactly as it was for every source that reports no such
    # evidence, which is what keeps a genuinely new source that simply has not published yet --
    # fetch fine, listing empty, nothing to map -- inside its grace period instead of being
    # called broken on its first quiet check.
    if extraction_mismatch:
        # Impaired IMMEDIATELY -- that is the whole point -- but still labelled by the same
        # vocabulary as the tolerance branch below. `broken` means "the extractor never fitted
        # this source" and `stale` means "it did, and no longer does"; a source that has extracted
        # before and whose upstream has now moved is the second, and calling it `broken` would
        # throw away the distinction the docstring above draws and `has_ever_extracted` protects.
        # Both are impaired, both publish as an error, and neither waits for the streak.
        return "stale" if ever_extracted else "broken"
    if consecutive_empty > max(0, int(tolerance)):
        return "stale" if ever_extracted else "broken"
    # A quiet check is only "quiet" when the source that would show a new release answered.
    return "partial" if impaired else "no_results"


def update_source_success(
    state: dict[str, Any],
    product_id: str,
    *,
    checked_at: str,
    duration_ms: int,
    adapter: str,
    fetched: int,
    written: int,
    skipped: int,
    tolerance: int = DEFAULT_EMPTY_EXTRACTION_TOLERANCE,
    extraction_mismatch: bool = False,
    upstream_candidates: int = 0,
    primary_source_error: str | None = None,
    refused_records: list[dict[str, str]] | None = None,
    listing_refusals: list[dict[str, str]] | None = None,
    discovery_error: str | None = None,
) -> None:
    """Persist a run that did not raise.

    `discovery_error` is None for a source with no discovery stage, "" when discovery ran and
    established everything it listed, and the reason otherwise. Only the last makes it `partial`.

    `listing_refusals` are releases the source listed that the adapter could not establish (K4). Unlike
    the write guard's refusals they DO change the status: the check did not cover the source, so it is
    `partial`, never `healthy`.

    `refused_records` are candidates the write guard refused (nothing was written for them). They are
    recorded beside the status, which they do not change.

    `primary_source_error` is None for an adapter with no primary/fallback chain (every source but
    the Adobe release-notes lane), "" when the primary answered, and the primary's error when a
    fallback answered after it. Only the last makes the source `partial`.
    """
    bucket = source_state(state, product_id)
    previous_failures = int(bucket.get("consecutive_failures") or 0)
    consecutive_empty = 0 if fetched > 0 else int(bucket.get("consecutive_empty_extractions") or 0) + 1
    status = classify_success(fetched, written, skipped,
                              consecutive_empty=consecutive_empty, tolerance=tolerance,
                              ever_extracted=has_ever_extracted(bucket),
                              extraction_mismatch=extraction_mismatch,
                              primary_failed=bool(primary_source_error),
                              listing_refused=listing_refusals_block(listing_refusals),
                              discovery_failed=bool(discovery_error))
    bucket.update({
        "status": status,
        "last_checked_at": checked_at,
        # `last_success_at` means the FETCH succeeded. It deliberately no longer carries the weight
        # of "this source is working": Netlify's fetch has succeeded on every run for months while
        # extracting nothing, so a reader looking only at this field saw a source that was healthy
        # as of today. `last_extraction_at` below is the field that answers "when did this source
        # last actually produce a record".
        "last_success_at": checked_at,
        "last_error_at": "",
        "last_error": "",
        "last_error_type": "",
        "consecutive_failures": 0,
        "previous_consecutive_failures": previous_failures,
        "consecutive_empty_extractions": consecutive_empty,
        "last_adapter": adapter,
        "last_records_fetched": int(fetched),
        "last_records_written": int(written),
        "last_records_skipped": int(skipped),
        "last_run_duration_ms": int(duration_ms),
        # What the adapter saw upstream, kept separate from what it managed to map. Two scalars,
        # not a link dump: this file is committed on every write run.
        "extraction_mismatch": bool(extraction_mismatch),
        "last_upstream_candidates": int(upstream_candidates),
    })
    _record_primary_source(bucket, primary_source_error, checked_at)
    if fetched > 0:
        bucket["last_extraction_at"] = checked_at
        bucket["last_extraction_records"] = int(fetched)
    if status == "partial" and primary_source_error:
        # Never "Fetch succeeded.": the fetch that succeeded was the fallback.
        bucket["last_health_note"] = partial_note(bucket.get("primary_source_error_type"))
    elif fetched > 0:
        bucket["last_health_note"] = "Fetch succeeded."
    elif extraction_mismatch:
        # Said in terms of what was measured this run, not how long it has been going on. The
        # streak is irrelevant here -- the evidence is that entries exist and none of them map.
        bucket["last_health_note"] = mismatch_note(upstream_candidates)
    elif status in ("broken", "stale"):
        ever = "has never extracted a record" if status == "broken" else (
            f"last extracted a record at {bucket.get('last_extraction_at')}")
        bucket["last_health_note"] = (
            f"Fetch succeeded but extracted no records on {consecutive_empty} consecutive checks, "
            f"and this source {ever}. The page is reachable and the extractor is matching nothing "
            "in it, which points at a changed page structure rather than a quiet period.")
    else:
        bucket["last_health_note"] = (
            "Fetch succeeded and extracted no records. Still within the tolerated quiet window for "
            "this source.")
    refused = list(refused_records or [])
    if refused:
        bucket["refused_record_count"] = len(refused)
        bucket["refused_records"] = refused[:REFUSALS_LISTED]
        bucket["last_health_note"] = f"{bucket['last_health_note']} {refusal_note(len(refused))}"
    else:
        for key in REFUSAL_FIELDS:
            bucket.pop(key, None)
    if discovery_error:
        bucket["discovery_error"] = str(discovery_error)
        bucket["last_health_note"] = f"{bucket['last_health_note']} {discovery_note()}"
    else:
        for key in DISCOVERY_FIELDS:
            bucket.pop(key, None)
    listed = list(listing_refusals or [])
    if listed:
        bucket["listing_refused_count"] = len(listed)
        bucket["listing_refused"] = listed[:REFUSALS_LISTED]
        bucket["last_health_note"] = (f"{bucket['last_health_note']} "
                                      f"{listing_refusal_note(len(listed), listing_refusals_block(listed))}")
    else:
        for key in LISTING_REFUSAL_FIELDS:
            bucket.pop(key, None)


# Written only for an adapter that reports a primary/fallback chain, so the other buckets in this
# committed file stay byte-identical.
PRIMARY_SOURCE_FIELDS = ("primary_source_error", "primary_source_error_type", "primary_last_success_at")


def _record_primary_source(bucket: dict[str, Any], primary_source_error: str | None, checked_at: str) -> None:
    if primary_source_error is None:
        for key in PRIMARY_SOURCE_FIELDS:
            bucket.pop(key, None)
        return
    error = str(primary_source_error)
    bucket["primary_source_error"] = error
    bucket["primary_source_error_type"] = classify_error(error) if error else ""
    if error:
        # When the PRIMARY last answered. A fallback success is not one, so a partial source can
        # never publish "last successful check: today" about a source that refused it today.
        bucket.setdefault("primary_last_success_at", "")
    else:
        bucket["primary_last_success_at"] = checked_at


PROVENANCE_FIELDS = ("source_origin", "collection_method", "collection_authorization")


def record_provenance(state: dict[str, Any], product_id: str, provenance: Any) -> None:
    """Carry a source's declared provenance on its persisted health bucket.

    Only a source whose config declares ``ingestion.provenance`` gets the key, and only the named
    fields are copied, so every other bucket in this committed file stays byte-identical. A source
    that stops declaring it loses the key rather than keeping a stale statement.
    """
    bucket = source_state(state, product_id)
    values = {}
    if isinstance(provenance, dict):
        values = {key: str(provenance.get(key) or "").strip() for key in PROVENANCE_FIELDS
                  if str(provenance.get(key) or "").strip()}
    if values:
        bucket["provenance"] = values
    else:
        bucket.pop("provenance", None)


def update_source_error(
    state: dict[str, Any],
    product_id: str,
    *,
    checked_at: str,
    duration_ms: int,
    adapter: str,
    error: str,
) -> None:
    bucket = source_state(state, product_id)
    failures = int(bucket.get("consecutive_failures") or 0) + 1
    # A failed fetch inspected no record, so an earlier run's refusals are not restated.
    for key in REFUSAL_FIELDS + LISTING_REFUSAL_FIELDS:
        bucket.pop(key, None)
    # A failed fetch produced no record, so it advances the no-record streak as well. Resetting it
    # only on a real extraction is what keeps a mode-change (blocked -> fetches-but-parses-nothing)
    # from looking like a fresh, quiet source.
    empty_streak = int(bucket.get("consecutive_empty_extractions") or 0) + 1
    bucket.update({
        "consecutive_empty_extractions": empty_streak,
        "status": "failing" if failures >= 2 else "degraded",
        "last_checked_at": checked_at,
        "last_error_at": checked_at,
        "last_error": error,
        "last_error_type": classify_error(error),
        "consecutive_failures": failures,
        "last_adapter": adapter,
        "last_records_fetched": 0,
        "last_records_written": 0,
        "last_records_skipped": 0,
        "last_run_duration_ms": int(duration_ms),
        "last_health_note": "Fetch failed. Review source availability, adapter timeout, or parser behavior.",
        # A run that never reached the page observed nothing about the extractor. Leaving the
        # previous run's finding in place would keep asserting, in a committed file, that N
        # upstream entries went unmapped on a run that never fetched them.
        "extraction_mismatch": False,
        "last_upstream_candidates": 0,
    })


def classify_error(error: str) -> str:
    text = (error or "").lower()
    if "timed out" in text or "timeout" in text:
        return "timeout"
    # A browser challenge is its OWN state, checked before the status-code branches. It is served
    # at 403 AND at 200, so folding it into "blocked" loses the distinction that matters: a 403 is
    # a server refusing a request, while a challenge is bot protection that a different transport
    # (the JSON API rather than the HTML page) may not be subject to at all. The recovery is
    # different, so the classification has to be.
    if "browser challenge" in text or "just a moment" in text or "cdn-cgi/challenge-platform" in text:
        return "challenged"
    # An adapter that recognises a refusal itself (HTTP 401/429, an HTML page where JSON was
    # expected, a body refusing automated access, or a suspension it recorded after one) says
    # "access refused". That is the same fact as a 403 -- the source is refusing automated checks --
    # and must not fall through to a generic "error" that reads as "status unknown" in public.
    if "access refused" in text:
        return "blocked"
    if "403" in text or "forbidden" in text:
        return "blocked"
    if "404" in text or "not found" in text:
        return "not_found"
    if "ssl" in text or "certificate" in text:
        return "tls_error"
    if "parse" in text or "selector" in text:
        return "parser_error"
    if "connection" in text or "network" in text:
        return "network_error"
    return "error"
