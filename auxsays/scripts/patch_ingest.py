#!/usr/bin/env python3
"""AUXSAYS official patch ingestion runner.

Default behavior:
- Loads auxsays/_data/patch_ingestion_sources.yml.
- Runs enabled sources only.
- Writes new Markdown records to auxsays/updates/generated.
- Refreshes existing generated records with safe official-source freshness/body fields.
- Tracks dedupe state in auxsays/_data/patch_ingest_state.json.
- Does not overwrite manually curated verdict/report/evidence fields on existing records.

This is official-source ingestion only. Confirmed patch-specific consensus is intentionally deferred.
"""
from __future__ import annotations

import argparse
import copy
import importlib
import inspect
import json
import os
import sys
import time
from pathlib import Path
from typing import Any
import re

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.http import fetch_text
from lib.normalize import split_front_matter, strip_tags, utc_now
from lib.state import load_state, save_state, is_seen, mark_seen, update_source_success, update_source_error, source_state, SEEN_RETENTION, record_provenance, listing_refusals_block
from lib import ingest_health
from lib import source_off_switch as source_switch
from lib.write_update_record import existing_record_versions, publication_date_problem, refresh_existing_record, write_record
from lib.version_landing import ensure_for_record

DEFAULT_CONFIG = Path("auxsays/_data/patch_ingestion_sources.yml")
DEFAULT_STATE = Path("auxsays/_data/patch_ingest_state.json")
DEFAULT_OUTPUT = Path("auxsays/updates/generated")
# Root of the public /updates tree. Version landing pages for build-aware products live under
# <updates_dir>/<company>/<product>/<version>/index.md -- one segment above the build records.
DEFAULT_UPDATES_DIR = Path("auxsays/updates")

URL_RE = re.compile(r"https?://[^\s\])}>\"']+")
RETRY_CAPTURE_STATUSES = {
    "",
    "partial-existing-record",
    "official-source-linked-body-not-captured",
    "official-source-unreachable",
    "official-source-parser-failed",
    "manual-watch-required",
}


def sanitize_error_message(message: object) -> str:
    """Keep Action headlines readable while preserving URLs in source config/state.

    GitHub Actions auto-links URLs in log output. For fetch failures, that makes
    the URL dominate the error and has repeatedly made punctuation look like
    part of the URL. The source URL remains auditable in configuration and source
    health metadata; the top-level error should explain the failure.
    """
    text = str(message)
    return URL_RE.sub("[source URL]", text)

def load_sources(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Missing ingestion config: {path}")
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(payload, list):
        raise ValueError(f"{path} must contain a YAML list")
    return payload

def adapter_module(adapter_name: str):
    safe_name = adapter_name.replace("-", "_")
    return importlib.import_module(f"adapters.{safe_name}")


def load_front_matter(path: Path) -> dict[str, Any]:
    """Read a generated record's front matter via the shared delimiter-line-exact parser.

    ``split_front_matter`` only treats a line whose ENTIRE content is ``---`` as a fence, so a
    serialized scalar that folds onto a line ending in a hyphen run (e.g. an OBS
    ``release_summary`` carrying ``Hotfix Changes ------------------``) can never be mistaken
    for the closing fence -- the substring-split reader this replaces truncated such records
    mid-scalar and crashed scheduled ingestion with a YAML ScannerError.
    """
    text = path.read_text(encoding="utf-8")
    front, _body = split_front_matter(text)
    if front is None:
        return {}
    data = yaml.safe_load(front) or {}
    return data if isinstance(data, dict) else {}


def body_from_html(html: str) -> str:
    for pattern in [r"<article\b[^>]*>(.*?)</article>", r"<main\b[^>]*>(.*?)</main>"]:
        match = re.search(pattern, html, flags=re.I | re.S)
        if match:
            body = strip_tags(match.group(1)).strip()
            if len(body) > 300:
                return body[:9000]
    return ""


def body_matches_record(body: str, front: dict[str, Any]) -> bool:
    if len(body.strip()) < 300:
        return False
    haystack = body.lower()
    product = str(front.get("update_product") or "").lower()
    version = str(front.get("update_version") or "").lower()
    return bool((product and product in haystack) or (version and version in haystack))

def should_run(source: dict[str, Any], args: argparse.Namespace) -> bool:
    if args.source and source.get("product_id") not in args.source and source.get("company_id") not in args.source:
        return False
    if args.all:
        return source.get("ingestion", {}).get("adapter") != "manual_watch"
    return bool(source.get("enabled"))


def refresh_linked_official_bodies(sources: list[dict[str, Any]], args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.dry_run or args.no_refresh_linked_bodies:
        return []

    source_by_product = {str(item.get("product_id")): item for item in sources if isinstance(item, dict)}
    results: list[dict[str, Any]] = []
    for path in sorted(args.output.glob("*.md")):
        front = load_front_matter(path)
        if not front.get("update_entry") or str(front.get("official_patch_notes_body") or "").strip():
            continue
        status = str(front.get("official_patch_notes_capture_status") or "").strip()
        if status not in RETRY_CAPTURE_STATUSES:
            continue
        source_url = str(front.get("official_patch_notes_source_url") or front.get("update_source_url") or "").strip()
        if not source_url.startswith(("http://", "https://")):
            continue

        source = source_by_product.get(str(front.get("product_id") or ""))
        ingestion = (source or {}).get("ingestion") or {}
        request = ingestion.get("request") or {}
        checked_at = utc_now()
        record = {
            "company_id": front.get("company_id"),
            "product_id": front.get("product_id"),
            "version": front.get("update_version"),
            "source_url": source_url,
            "official_url": ingestion.get("official_url") or source_url,
            "primary_official_source": source_url,
            "fallback_official_sources": [],
            "source_last_checked": checked_at,
            "_source_checked_at": checked_at,
        }

        try:
            fetched = fetch_text(
                source_url,
                timeout=int(request.get("timeout_seconds") or 30),
                retries=int(request.get("retries") or 0),
                backoff_seconds=float(request.get("backoff_seconds") or 2),
                max_bytes=int(request.get("max_bytes") or 0) or None,
            )
            body = body_from_html(fetched.text)
            if body_matches_record(body, front):
                record["body"] = body
                record["capture_status"] = "captured-from-primary"
            else:
                record["body"] = ""
                record["capture_status"] = "official-source-parser-failed"
        except Exception:
            record["body"] = ""
            record["capture_status"] = "official-source-unreachable"

        refreshed_path, action = refresh_existing_record(path, record)
        results.append({"path": str(refreshed_path), "action": action, "source_url": source_url})
    return results

def resolve_record_limit(source: dict[str, Any], args: argparse.Namespace) -> int:
    """Records to request from a source's adapter.

    A source may cap its own output via ``ingestion.record_limit`` (e.g. an OS
    whose release-health page legitimately lists several current servicing
    versions). When absent or invalid the global ``--limit`` default applies, so
    every other source keeps its existing behaviour. The adapter contract is
    unchanged: fetch(source, limit=N) still returns at most N records.
    """
    ingestion = source.get("ingestion", {}) or {}
    override = ingestion.get("record_limit")
    if override is None:
        return args.limit
    try:
        value = int(override)
    except (TypeError, ValueError):
        return args.limit
    return value if value > 0 else args.limit


# Progressive backfill: a run WRITES at most `record_limit` NEW records, but SCANS a wider
# window so a source with more history than the per-run limit is ingested across scheduled runs
# (instead of forever repeating only the newest `record_limit` records). Official release-note
# pages carry well under this many versions; the adapter still returns at most this count.
BACKFILL_SCAN_LIMIT = 200

# The seen-history ledger must retain at least one identity per candidate the widest
# scan window can surface, or in-window records get evicted and re-ingested every run.
# A configured ingestion.scan_limit may only narrow the window (validation caps it at
# SEEN_RETENTION), so this invariant guarantees retention covers every permitted window.
assert BACKFILL_SCAN_LIMIT <= SEEN_RETENTION, (
    f"BACKFILL_SCAN_LIMIT ({BACKFILL_SCAN_LIMIT}) exceeds seen-history retention "
    f"({SEEN_RETENTION}); raise lib.state.SEEN_RETENTION to match."
)


def resolve_scan_limit(source: dict[str, Any], args: argparse.Namespace) -> int:
    """Candidate records to fetch/scan per run.

    A run WRITES at most ``record_limit`` new records but SCANS a wider window so
    older history is backfilled across scheduled runs. The default window is
    ``max(record_limit, BACKFILL_SCAN_LIMIT)``. A source whose adapter turns the
    scan window into remote network fan-out (e.g. one HTTP request per discovered
    article) may NARROW it with ``ingestion.scan_limit``:

    - absent          -> the default backfill window (unchanged behaviour);
    - a valid int     -> honoured, provided ``record_limit <= scan_limit <= SEEN_RETENTION``;
    - invalid / out of range -> resolved conservatively to ``record_limit`` (never
      broadening network activity) and rejected up front by validate_ingestion_sources.

    ``scan_limit`` never exceeds ``SEEN_RETENTION`` (enforced by validation), so the
    seen ledger always covers whatever window is used.
    """
    record_limit = resolve_record_limit(source, args)
    default_window = max(record_limit, BACKFILL_SCAN_LIMIT)
    raw = (source.get("ingestion", {}) or {}).get("scan_limit")
    if raw is None:
        return default_window
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return record_limit
    if value < record_limit or value > SEEN_RETENTION:
        return record_limit
    return value


def access_refusals(state: dict[str, Any]) -> dict[str, str]:
    """{product_id: refusal time} for every source whose persisted scan state records an access refusal.

    An adapter that stops on an access refusal (nvidia_driver_lookup) writes
    ``scan.access_refused = {"at": ..., "detail": ...}`` and makes no request while it is there."""
    found: dict[str, str] = {}
    for product_id, bucket in ((state or {}).get("sources") or {}).items():
        scan = bucket.get("scan") if isinstance(bucket, dict) else None
        refused = scan.get("access_refused") if isinstance(scan, dict) else None
        if isinstance(refused, dict) and refused.get("at"):
            found[str(product_id)] = str(refused.get("at"))
    return found


def write_step_output(name: str, value: str) -> None:
    """Append ``name=value`` to $GITHUB_OUTPUT when it is set (a workflow step); otherwise do nothing."""
    out_path = os.environ.get("GITHUB_OUTPUT")
    if not out_path:
        return
    try:
        with open(out_path, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")
    except OSError:
        pass


def _adapter_fetch(module: Any, source: dict[str, Any], limit: int, state: dict[str, Any], product_id: str, *, write: bool, probe: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Call ``module.fetch``, giving adapters that sweep detail requests across runs a
    persisted per-source scan-progress dict.

    Adapters whose ``fetch`` accepts a ``scan_state`` parameter (currently the
    per-article help-center adapter) receive ``state["sources"][product_id]["scan"]`` —
    a bounded ledger they use to advance across candidates each run instead of forever
    re-fetching the same prefix. The ledger lives inside the ingestion state, so it is
    committed atomically with the generated records and the ``seen`` ledger, and a run
    that never commits never advances it. Adapters without the parameter are called
    exactly as before. In a dry-run a deep copy is passed, so no progression state is
    mutated while a dry-run still reports the same candidate selection as production.
    """
    fetch = module.fetch
    try:
        params = inspect.signature(fetch).parameters
    except (TypeError, ValueError):
        params = {}
    kwargs: dict[str, Any] = {"limit": limit}
    if "scan_state" in params:
        if write:
            kwargs["scan_state"] = source_state(state, product_id).setdefault("scan", {})
        else:
            kwargs["scan_state"] = copy.deepcopy((source_state(state, product_id).get("scan") or {}))
    # An adapter that can tell "the listing had entries I could not map" from "the listing had
    # nothing" fills this dict. Passed only to adapters that declare the parameter, exactly like
    # scan_state above, so every other adapter is called as before and reports no signal at all --
    # and no signal means the tolerance path decides, never "broken".
    if "probe" in params and probe is not None:
        kwargs["probe"] = probe
    return fetch(source, **kwargs)


def run_source(source: dict[str, Any], args: argparse.Namespace, state: dict[str, Any], *, write: bool = True) -> dict[str, Any]:
    product_id = source["product_id"]
    adapter_name = source.get("ingestion", {}).get("adapter") or source.get("ingestion", {}).get("type")
    if not adapter_name:
        raise RuntimeError(f"{product_id} is missing ingestion.adapter")

    started = time.monotonic()
    checked_at = utc_now()
    module = adapter_module(adapter_name)
    per_run_limit = resolve_record_limit(source, args)
    scan_limit = resolve_scan_limit(source, args)
    probe: dict[str, Any] = {}
    records = _adapter_fetch(module, source, scan_limit, state, product_id, write=write, probe=probe)
    candidate_count = len(records)
    upstream_candidates = int(probe.get("upstream_candidates") or 0)
    # A mismatch claim only means anything when the extractor produced nothing. If records came
    # back, extraction worked on this run whatever else the listing contained.
    extraction_mismatch = bool(probe.get("extraction_mismatch")) and candidate_count == 0
    # An adapter with an ordered primary/fallback chain reports its primary's error here even when
    # the fallback answered ("" = the primary answered). Absent = no such chain. A primary failure
    # makes the source `partial`, never `healthy`: the Premiere lane read "healthy / Fetch
    # succeeded." for two months while HelpX refused every request and only a pinned announcement
    # of one release answered.
    primary_source_error = None
    if "primary_source_error" in probe:
        primary_source_error = sanitize_error_message(probe.get("primary_source_error") or "")[:300]
    # An adapter with a release-DISCOVERY stage (Premiere's announcements board) reports here whether
    # that stage failed ("" = it ran and established what it listed; absent = no such stage). A failed
    # or switched-off discovery makes the source `partial`: the check cannot show newer releases.
    discovery_error = None
    if "discovery_error" in probe:
        discovery_error = sanitize_error_message(probe.get("discovery_error") or "")[:300]
    discovery_stats = probe.get("discovery") if isinstance(probe.get("discovery"), dict) else None
    existing_versions: set[str] | None = None  # loaded once, only if a create-only record arrives
    written = []
    skipped = []
    refreshed = []
    landings: list[dict[str, str]] = []
    deferred = []
    deferred_source_urls: set[str] = set()  # URLs of accepted-but-deferred records (see promote below)
    refused_source_urls: set[str] = set()   # URLs of date-refused records (kept un-inspected the same way)
    would_create = []     # dry-run: unseen records this run WOULD create (no disk/state write)
    new_created = 0       # NEW (not-yet-ingested) records written this run
    refreshed_recent = 0  # already-ingested records refreshed this run (bounded churn)
    for record in records:
        record_id = record.get("record_id")
        if not record_id:
            record_id = f"{product_id}:{record.get('source_url') or record.get('title') or record.get('version')}"
            record["record_id"] = record_id

        # WRITE-SIDE DATE GUARD. A present-but-non-ISO date ("November 18, 2026") becomes the
        # record's filename prefix and its update_published_at (3c107ec0 wrote "November 1-....md").
        # Refuse THAT record, say why, keep the rest of the run; it takes no creation slot and is not
        # marked seen, so a fixed adapter creates it on a later run. Checked before the selection so
        # a dry run reports it exactly as a write run would. An EMPTY date is not handled here: the
        # writer's MissingPublicationDate stays loud on purpose.
        date_problem = publication_date_problem(record) if str(record.get("published_at") or "").strip() else ""
        if date_problem:
            skipped.append({"record_id": record_id, "reason": "refused-invalid-publication-date",
                            "detail": date_problem})
            if record.get("source_url"):
                refused_source_urls.add(record["source_url"])
            print(f"[WARN] {product_id}: refused record {record_id}: {date_problem}", file=sys.stderr)
            continue

        # CREATE-ONLY records (board discovery). A discovered version that already has a record on
        # disk is skipped: discovery never refreshes, rewrites or re-dates a published record (26.2's
        # post was created 2026-04-16 and 26.2.2's 2026-05-08; the stored records say otherwise and
        # stay as they are). Decided before the selection, so a dry run reports it exactly as a write
        # run would, and it takes no creation slot.
        if record.pop("_create_only", False):
            if existing_versions is None:
                existing_versions = existing_record_versions(Path(args.output), product_id)
            if str(record.get("version") or "").strip() in existing_versions:
                skipped.append({"record_id": record_id, "reason": "discovered-version-already-recorded"})
                continue

        # State/ordering for progressive backfill (records arrive newest-first):
        #   - already-ingested records: refresh only the newest `per_run_limit` (keeps their
        #     freshness current without rewriting the whole history every run);
        #   - not-yet-ingested records: create at most `per_run_limit` per run and DEFER the
        #     rest to a later scheduled run (so all of them are eventually ingested, and the
        #     newest few never starve the older backlog).
        # This selection is identical whether writing or dry-running, so a dry-run reports
        # exactly what a production run at the same scan_limit would create/refresh/defer.
        already_ingested = is_seen(state, product_id, record_id)
        if already_ingested:
            if refreshed_recent >= per_run_limit:
                skipped.append({"record_id": record_id, "reason": "state-seen-outside-refresh-window"})
                continue
            refreshed_recent += 1
        else:
            if new_created >= per_run_limit:
                deferred.append(record_id)
                # An accepted-but-unwritten (deferred) record must NOT be recorded as
                # "inspected" for a per-item-fetch adapter, or it would be skipped until the
                # next full sweep. Track its source URL so promotion leaves it un-inspected,
                # making it eligible for creation again on the very next run.
                deferred_url = record.get("source_url")
                if deferred_url:
                    deferred_source_urls.add(deferred_url)
                continue
            new_created += 1

        if not write:
            # Dry-run: record the selection without touching disk or state.
            if already_ingested:
                refreshed.append({"record_id": record_id, "action": "would-refresh"})
            else:
                would_create.append(record_id)
            continue

        ingestion = source.get("ingestion", {}) or {}
        record["source_last_checked"] = checked_at
        record["_source_checked_at"] = checked_at
        record.setdefault("primary_official_source", ingestion.get("official_url") or record.get("official_url") or record.get("source_url"))
        fallback_sources = [url for url in [ingestion.get("secondary_official_url")] if url]
        record.setdefault("fallback_official_sources", fallback_sources)

        path, action = write_record(args.output, record, overwrite_existing=args.overwrite_existing)
        # A build-aware product's record lives one segment BELOW the version URL, so the version URL
        # needs a landing page that lists the builds. Generated strictly AFTER a successful write --
        # never from a candidate -- so a landing page can never exist for a version with no records.
        # Idempotent: unchanged bytes are not rewritten, so a steady-state run touches nothing.
        # Landing pages follow the RECORD output, not a fixed repo path: a caller writing records
        # into a temporary directory must not have landing pages appear in the real tree. Only an
        # explicit --updates-dir overrides that.
        landing_root = getattr(args, "updates_dir", None) or Path(args.output).parent
        landing_path, landing_action = ensure_for_record(landing_root, record)
        if landing_action in {"created", "updated"}:
            landings.append({"path": str(landing_path), "action": landing_action})
        mark_seen(state, product_id, record_id)
        if action == "created":
            written.append(str(path))
        elif action in {"refreshed", "freshness-updated"}:
            refreshed.append({"record_id": record_id, "action": action, "path": str(path)})
        else:
            reason = "state-seen-unchanged" if is_seen(state, product_id, record_id) else action
            skipped.append({"record_id": record_id, "reason": reason, "path": str(path)})

    duration_ms = int((time.monotonic() - started) * 1000)
    # The write guard's refusals, as source health reports them. The detail quotes vendor text, so it
    # is flattened to one line (it reaches a GitHub annotation) and bounded.
    refused_records = [
        {"record_id": " ".join(str(s["record_id"]).split())[:200], "detail": " ".join(str(s["detail"]).split())[:200]}
        for s in skipped if s.get("reason") == "refused-invalid-publication-date"]
    # K4: releases the adapter saw LISTED but could not establish (an Acrobat placeholder build). Same
    # flattening and bound; reported beside the records. Only a refusal NEWER than the newest release
    # the check produced makes the source `partial` (MUST-1); an absent flag is read as newer (fail closed).
    listing_refusals = [
        {"record_id": " ".join(str(r.get("record_id") or "").split())[:200],
         "reason": " ".join(str(r.get("reason") or "").split())[:80],
         "release_date": " ".join(str(r.get("release_date") or "").split())[:10],
         "newer_than_produced": bool(r.get("newer_than_produced", True)),
         "detail": " ".join(str(r.get("detail") or "").split())[:200]}
        for r in (probe.get("listing_refusals") or []) if isinstance(r, dict)]
    # Every refusal is in the run log, older ones too: only the STATUS ignores those (GPT 2026-12-03).
    for r in listing_refusals:
        print(f"[INFO] {product_id}: listed release refused {r['record_id']} ({r['reason']}, "
              f"{r['release_date'] or 'undated'}"
              f"{'' if r['newer_than_produced'] else ', older than the newest release produced'})",
              file=sys.stderr)
    if write:
        # Reaching here means the per-source fetch/write loop completed without raising.
        # Promote any staged adapter scan-progression (e.g. the help-center inspected-URL
        # ledger) to its committed key, so a run that failed mid-loop never advances it and
        # its candidate window is re-processed deterministically on the next run. Deferred
        # (accepted-but-unwritten) records are excluded from the committed ledger so they are
        # re-fetched and created next run rather than waiting for a full sweep cycle. Date-refused
        # records are excluded too: inspected, the next check would skip them and clear the refusal
        # while the record is still missing.
        scan = source_state(state, product_id).get("scan")
        if isinstance(scan, dict) and "pending_inspected" in scan:
            promoted = scan.pop("pending_inspected")
            excluded_urls = deferred_source_urls | refused_source_urls
            if excluded_urls:
                promoted = [url for url in promoted if url not in excluded_urls]
            scan["inspected"] = promoted
        # A source may declare how long its own silence stays plausible. Without an override the
        # shared default applies; a source that genuinely publishes rarely can raise it rather than
        # forcing a universal cadence threshold onto every vendor.
        tolerance = source.get("ingestion", {}).get("empty_extraction_tolerance")
        update_source_success(
            state,
            product_id,
            checked_at=checked_at,
            duration_ms=duration_ms,
            adapter=adapter_name,
            fetched=candidate_count,
            written=len(written) + len(refreshed),
            skipped=len(skipped),
            extraction_mismatch=extraction_mismatch,
            upstream_candidates=upstream_candidates,
            primary_source_error=primary_source_error,
            refused_records=refused_records,
            listing_refusals=listing_refusals,
            discovery_error=discovery_error,
            **({"tolerance": int(tolerance)} if tolerance is not None else {}),
        )
        # Declared provenance rides on the health bucket (only for a source that declares it).
        record_provenance(state, product_id, (source.get("ingestion") or {}).get("provenance"))

    created_count = len(written) if write else len(would_create)
    result = {
        "product_id": product_id,
        "adapter": adapter_name,
        # Resolved ingestion diagnostics (record vs candidate windows are now distinct):
        "record_limit": per_run_limit,
        "scan_limit": scan_limit,
        "candidate_count": candidate_count,
        "upstream_candidates": upstream_candidates,
        "extraction_mismatch": extraction_mismatch,
        # Observed this run, so a dry run grades the source exactly as a write run would. Only
        # present for an adapter that reports a primary/fallback chain.
        **({"primary_source_error": primary_source_error} if primary_source_error is not None else {}),
        **({"discovery_error": discovery_error} if discovery_error is not None else {}),
        **({"discovery": discovery_stats} if discovery_stats is not None else {}),
        **({"refused_records": refused_records} if refused_records else {}),
        **({"listing_refusals": listing_refusals} if listing_refusals else {}),
        "created": created_count,
        "skipped_existing": len(skipped),
        "deferred_count": len(deferred),
        # Detailed lists (kept for existing consumers / state["last_results"]):
        "fetched": candidate_count,
        "written": written,
        "refreshed": refreshed,
        "skipped": skipped,
        "deferred": deferred,
        # Version landing routes created/repaired this run. Reported because the lane publishes
        # them: an artifact the pipeline writes but never mentions is invisible to the operator.
        "version_landings": landings,
        # Never "success" beside a primary failure, a failed discovery stage or a blocking listing
        # refusal: the health row calls the same run `partial`, and the two must not disagree.
        "status": ("partial" if (primary_source_error or discovery_error
                                 or listing_refusals_block(listing_refusals)) else "success"),
        "duration_ms": duration_ms,
    }
    if not write:
        result["dry_run"] = True
        result["would_create"] = would_create
    return result

def main() -> int:
    parser = argparse.ArgumentParser(description="Run AUXSAYS official patch ingestion.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--updates-dir", type=Path, default=None,
                        help="Root of the public /updates tree (version landing pages). "
                             "Defaults to the parent of --output, so redirecting record output "
                             "also redirects landing pages.")
    parser.add_argument("--source", action="append", help="Run a specific product_id or company_id. May be used multiple times.")
    parser.add_argument("--all", action="store_true", help="Run all non-manual sources, including P2/P3 experimental sources.")
    parser.add_argument("--limit", type=int, default=2, help="Max records per source.")
    parser.add_argument("--overwrite-existing", action="store_true", help="Overwrite existing generated Markdown records.")
    parser.add_argument("--no-refresh-linked-bodies", action="store_true", help="Skip exact-URL body retry for linked-only existing records.")
    parser.add_argument("--strict", action="store_true", help="Fail the run if any enabled source errors.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and report records but do not write state or Markdown.")
    args = parser.parse_args()

    sources = load_sources(args.config)
    state = load_state(args.state)
    state["last_run_started_at"] = utc_now()
    refusals_before = access_refusals(state)

    results = []
    errors = []
    attempted: list[dict[str, Any]] = []
    # Owner's per-source forum switch (lib/source_off_switch.py). Official pages are not forum
    # sources, but one configured fallback (a vendor announcement) lives on community.adobe.com, so a
    # switched-off forum host is refused here too. Nothing is patched when no source is off.
    switched_off = source_switch.off_sources()
    for line in source_switch.notice_lines(switched_off):
        print(line, flush=True)
    source_switch.install_transport_guard(switched_off)
    for source in sources:
        if not should_run(source, args):
            continue
        attempted.append(source)
        try:
            # Dry-run and production share run_source (write=False vs True) so a dry-run
            # scans the SAME resolved candidate window and reports the exact create/refresh/
            # defer selection a real run would make — while writing no files and no state.
            results.append(run_source(source, args, state, write=not args.dry_run))
        except Exception as exc:
            product_id = source.get("product_id")
            adapter_name = source.get("ingestion", {}).get("adapter") or source.get("ingestion", {}).get("type") or "unknown"
            error = {"product_id": product_id, "adapter": adapter_name, "error": sanitize_error_message(exc)}
            errors.append(error)
            if not args.dry_run and product_id:
                update_source_error(
                    state,
                    product_id,
                    checked_at=utc_now(),
                    duration_ms=0,
                    adapter=adapter_name,
                    error=sanitize_error_message(exc),
                )
                record_provenance(state, product_id, (source.get("ingestion") or {}).get("provenance"))
            print(f"[ERROR] {error['product_id']}: {error['error']}", file=sys.stderr)
            # DELIBERATELY NO `break` HERE. `--strict` used to abandon the loop on the first error,
            # so one blocked vendor discarded the valid discovery of every source that had not run
            # yet. Strictness is about what the run REPORTS, not about how much work it throws away;
            # the exit code is decided once, below, from the health of everything that ran.

    state["last_run_finished_at"] = utc_now()
    state["last_results"] = results
    state["last_errors"] = errors
    linked_body_refreshes = refresh_linked_official_bodies(sources, args)
    if not args.dry_run:
        save_state(args.state, state)

    # RUN-LEVEL HEALTH. Per-source state was already honest -- Elgato has carried
    # `status: failing, consecutive_failures: 13` for days -- but nothing read it back at the end of
    # the run, so the process exited 0 and the workflow reported success regardless. This is the
    # step that makes the conclusion agree with the telemetry.
    # On a write run the per-source buckets were already advanced during the loop; on a dry
    # run nothing was persisted and the streaks must be projected forward here instead.
    health_rows = ingest_health.source_rows(state, attempted, results, errors,
                                            already_persisted=not args.dry_run)
    verdict = ingest_health.classify_run(health_rows)
    # A run that scored nothing must not overwrite a real verdict. A `--source` typo, or a probe of
    # a staged `enabled: false` product, used to persist `healthy` over a stored `failed` -- into a
    # file the writeback commits to main, while the per-source buckets in that same file still read
    # `failing, consecutive_failures: 13`.
    if verdict != ingest_health.RUN_NOT_EVALUATED:
        state["last_run_health"] = verdict
        state["last_run_source_health"] = health_rows
        if not args.dry_run:
            save_state(args.state, state)
    ingest_health.annotate(health_rows, verdict)
    ingest_health.write_step_summary(ingest_health.summarise(health_rows, verdict))

    print(json.dumps({"results": results, "errors": errors,
                      "linked_body_refreshes": linked_body_refreshes,
                      "run_health": verdict, "source_health": health_rows}, indent=2))

    # A DEGRADED run exits 0 on purpose: healthy vendors produced real records this run and
    # discarding them would be a worse failure than the one being fixed. It is not silent -- the
    # annotation and step summary above make it visible on the run page. Only a run with nothing
    # trustworthy in it fails the lane.
    if verdict == ingest_health.RUN_FAILED:
        # A FAILED run exits 1, and the workflow skips the writeback after a failed step. An access
        # refusal recorded in THIS run would then never reach main, and the next run would ask the
        # refusing source again. So a failed run that recorded a new refusal says so; the workflow's
        # commit step reads `access_refusal_recorded` and still commits the state (through the same
        # QA-validated writeback), while the job itself stays failed. A refusal that was already
        # persisted before this run is not new and changes nothing here.
        new_refusals = sorted(pid for pid, at in access_refusals(state).items()
                              if refusals_before.get(pid) != at)
        if new_refusals and not args.dry_run:
            write_step_output("access_refusal_recorded", "true")
            print("Access refusal recorded this run for " + ", ".join(new_refusals)
                  + "; the state is committed so the suspension holds on the next run.", file=sys.stderr)
        return 1
    if errors and args.strict:
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
