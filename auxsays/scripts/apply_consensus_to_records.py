#!/usr/bin/env python3
"""Consensus-to-generated-record updater with dry-run-first safety gates.

Reads structured evidence rows, aggregates by canonical patch identity,
finds matching generated Markdown records, validates safety gates, and outputs
an auditable plan.

Write mode is intentionally guarded. Single-record writes require all of:
  --write --confirm-write --product-id <id> --update-version <version>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from lib import patch_decision
from lib.patch_identity import key_from, patch_display_label, patch_key
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from patch_collectors.base import (
    WINDOWS_PRODUCT_ID,
    windows_identity_gate,
    row_is_counted,
    split_front_matter,
    atomic_write_text,
)
from lib import evidence_facts, live_eligibility, maturity, monitoring_health, verdict_projection, verdict_reasons
from lib import davinci_release_line
from lib.log_redaction import log_safe
from lib.acquisition_methods import source_health_rows
from lib.report_counts import EvidenceStoreError, load_evidence_store

ROOT = Path(__file__).resolve().parents[1]
GENERATED_DIR = ROOT / "updates" / "generated"
DEFAULT_EVIDENCE_PATH = ROOT / "_data" / "consensus_evidence.yml"
METHOD_HEALTH_PATH = ROOT / "_data" / "evidence_method_health.yml"

VALID_SENTIMENTS = {"positive", "moderate", "negative"}
VALID_SEVERITIES = {"low", "medium", "high", "critical"}

PROTECTED_FIELDS = frozenset({
    "layout", "title", "description", "permalink",
    "update_entry", "company_id", "product_id",
    "update_product", "update_version",
    "update_published_at", "update_source_url", "update_download_url",
    "official_patch_notes_body", "official_checksums_body",
    "official_summary", "release_summary",
    "quick_verdict", "update_decision_label", "update_decision_body",
    "practical_recommendations", "complaint_themes", "source_freshness_note",
    "record_note", "legacy_manual_report_count", "legacy_manual_report_count_note",
    "legacy_report_count", "evidence_backfill_status",
})

CONSENSUS_COHERENCE_FIELDS = {
    "description",
    "feed_hidden",
    "update_status",
    "status_change_type",
    "notification_message",
    "update_channel_label",
    "quick_verdict",
    "update_decision_label",
    "update_decision_body",
    "record_note",
    "official_summary",
    "release_summary",
    "practical_recommendations",
    "source_freshness_note",
    # Whether the page is one exact update or a release line (lib.davinci_release_line).
    "update_identity_scope",
}

# POSITIVE collector write authority. An in-collector writeback runs BEFORE
# lib.report_counts.reconcile_record_counts and before the final consensus/coherence application,
# so at that moment it does not know the final counted-evidence population: later collectors in the
# same run still add rows, and reconciliation later rewrites the NUMBERS without rewriting the prose
# derived from them. (At #69 the two predicates also differed outright -- Windows 25H2 read 9 here
# and 29 in the authority -- until #70 put the identity gate inside the authority; they now share
# one row predicate. The timing problem is what remains.) A collector that writes count-derived
# narrative would publish "9 user reports" beside a reconciled count of 29 -- and qa_patch_records
# compares only the number, so nothing would catch it.
# It would also overwrite human-authored editorial prose: premiere-pro-26-2's quick_verdict,
# update_decision_body and practical_recommendations came from a hand commit, not the engine.
#
# So a collector may write ONLY fields whose truth is already complete when that collector finishes.
# Everything else -- counts, anything textually derived from a count, the accepted-row projections
# (accepted_report_sources / evidence_samples, whose nested source_date the collector would blank),
# and every editorial/coherence field -- belongs to a later authority.
#
# This is a POSITIVE allow-list, deliberately not "everything except PROTECTED|CONSENSUS_COHERENCE".
# A field added to _proposed_record_fields later must NOT become collector-writable by default:
# unknown field -> not collector-owned -> not written. Fail closed.
COLLECTOR_WRITABLE_FIELDS = frozenset({
    # "when did this collector last look at evidence for this patch". captured_at is stamped once
    # per RUN, not per row, so max(captured_at) over the collector's own included rows equals the
    # max over the full population -- verified across four live groups including a Windows one.
    # That is what makes it a run fact rather than a population fact. It is the field that makes
    # a collector write meaningful at all; record_last_updated alone is excluded from
    # substantiveness, so without this the in-collector write would be permanently inert.
    # (The later `promote` stage also writes it, so this is a freshness update BETWEEN collect and
    # promote, not a field only the collector can set.)
    "evidence_last_checked",
    # bookkeeping only; RECORD_SUBSTANTIVE_COMPARE_IGNORED means it can never by itself cause a write
    "record_last_updated",
})


def collector_owned_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """The subset of `fields` an in-collector writeback is authorized to apply."""
    return {key: value for key, value in fields.items() if key in COLLECTOR_WRITABLE_FIELDS}


def _is_blank_value(value: Any) -> bool:
    """True for None, "" and whitespace -- the shapes a weaker proposal uses to erase a value."""
    return value is None or (isinstance(value, str) and not value.strip())


WRITEABLE_FIELDS = {
    "update_report_count",
    "confirmed_patch_specific_report_count",
    "evidence_state",
    "evidence_state_label",
    "consensus_collection_status",
    "update_consensus_label",
    "update_consensus_confidence",
    "consensus_report_count_label",
    "update_consensus_summary",
    "consensus_report",
    "evidence_last_checked",
    "record_last_updated",
    "intelligence_stage",
    "evidence_samples",
    "accepted_report_sources",
    "evidence_source_limitations",
    "evidence_sample_visible_limit",
    "status_events",
    *CONSENSUS_COHERENCE_FIELDS,
}


def _load_yaml_list(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("evidence", "candidates"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _load_front_matter_and_body(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    front, body = split_front_matter(text)
    if front is None:
        return {}, text
    data = yaml.safe_load(front) or {}
    return (data if isinstance(data, dict) else {}, body)


def _load_front_matter(path: Path) -> dict[str, Any]:
    data, _body = _load_front_matter_and_body(path)
    return data


def _write_front_matter_and_body(path: Path, data: dict[str, Any], body: str) -> None:
    yaml_text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110)
    atomic_write_text(path, "---\n" + yaml_text + "---\n" + body)


def _record_count(data: dict[str, Any]) -> int:
    for key in ("confirmed_patch_specific_report_count", "update_report_count"):
        val = data.get(key)
        if val not in (None, ""):
            try:
                return int(val)
            except (TypeError, ValueError):
                return 0
    return 0


def _latest_captured_at(rows: list[dict[str, Any]]) -> str:
    parsed: list[datetime] = []
    for row in rows:
        value = str(row.get("captured_at") or "").strip()
        if not value:
            continue
        try:
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            parsed.append(dt.astimezone(timezone.utc))
        except ValueError:
            continue
    if not parsed:
        return ""
    return max(parsed).isoformat().replace("+00:00", "Z")


def _index_generated_records() -> dict[tuple[str, str, str], dict[str, Any]]:
    """Index generated records by canonical patch identity.

    Keyed by the identity triple rather than (product_id, version): for a build-aware product two
    records under one YYMM are two distinct keys, so the second no longer overwrites the first."""
    return _scan_generated_records()[0]


def _scan_generated_records() -> tuple[dict[tuple[str, str, str], dict[str, Any]], list[dict[str, Any]]]:
    """The index, plus every record's full front matter from the same single read. Live eligibility
    needs the whole counted population, whose Windows gate reads every record's current target;
    re-reading ~1500 records for it would double this writer's slowest step."""
    index: dict[tuple[str, str, str], dict[str, Any]] = {}
    fronts: list[dict[str, Any]] = []
    for path in sorted(GENERATED_DIR.glob("*.md")):
        data = _load_front_matter(path)
        fronts.append(data)
        if not data.get("update_entry"):
            continue
        product_id = str(data.get("product_id") or "").strip()
        version = str(data.get("update_version") or "").strip()
        if product_id and version:
            index[patch_key(product_id, version, data.get("target_build"))] = {
                "path": str(path.relative_to(ROOT)),
                "abs_path": path,
                "product_id": product_id,
                "update_version": version,
                "update_product": str(data.get("update_product") or product_id).strip(),
                "current_report_count": _record_count(data),
                "evidence_state": str(data.get("evidence_state") or "").strip(),
                "intelligence_stage": str(data.get("intelligence_stage") or "").strip(),
                "consensus_collection_status": str(data.get("consensus_collection_status") or "").strip(),
                "legacy_manual_report_count": data.get("legacy_manual_report_count"),
                "description": str(data.get("description") or "").strip(),
                "feed_hidden": data.get("feed_hidden"),
                "update_status": str(data.get("update_status") or "").strip(),
                "status_change_type": str(data.get("status_change_type") or "").strip(),
                "notification_message": str(data.get("notification_message") or "").strip(),
                "update_channel_label": str(data.get("update_channel_label") or "").strip(),
                "record_note": str(data.get("record_note") or "").strip(),
                # Structured Windows current-patch identity (empty for non-Windows records);
                # consensus counting gates Windows user reports against these.
                "target_feature_version": str(data.get("target_feature_version") or "").strip(),
                "target_kb": str(data.get("target_kb") or "").strip(),
                "target_os_build": str(data.get("target_os_build") or "").strip(),
                "target_release_date": str(data.get("target_release_date") or "").strip(),
                # GROWTH-3 policy facts: Microsoft's release type (security classification) and the
                # exact build (a lifecycle withdrawal is keyed on KB + build).
                "update_type": str(data.get("update_type") or "").strip(),
                "target_build": str(data.get("target_build") or "").strip(),
            }
    return index, fronts


def _consensus_label(counts: Counter) -> str:
    total = sum(counts.values())
    if total <= 0:
        return "Insufficient data"
    if counts["negative"] / total >= 0.55:
        return "Negative"
    if counts["positive"] / total >= 0.55 and counts["negative"] == 0:
        return "Positive"
    return "Moderate"


def _confidence(total: int) -> str:
    # Community evidence strength: how strong the confirmed patch-specific report
    # sample is for supporting the displayed consensus label. This is NOT a claim
    # that the patch is safe -- a "High" strength sample can carry a Negative verdict.
    # Scale: 0 Insufficient | 1-7 Low | 8-24 Low-Medium | 25-32 Medium | 33+ High.
    if total >= maturity.HIGH_STRENGTH_MIN_REPORTS:
        return "High"
    if total >= 25:
        return "Medium"
    if total >= 8:
        return "Low-Medium"
    if total > 0:
        return "Low"
    return "Insufficient"


def _row_version(row: dict[str, Any], *, is_candidate_mode: bool) -> str:
    if is_candidate_mode:
        return str(row.get("proposed_update_version") or row.get("update_version") or "").strip()
    return str(row.get("update_version") or "").strip()


def _evaluate_gates(
    *,
    product_id: str,
    version: str,
    included_rows: list[dict[str, Any]],
    excluded_rows: list[dict[str, Any]],
    record: dict[str, Any] | None,
    is_candidate_mode: bool,
    write_requested: bool = False,
) -> dict[str, Any]:
    gates: dict[str, dict[str, Any]] = {}
    block_reasons: list[str] = []
    proposed_count = len(included_rows)

    def _gate(name: str, passed: bool, note: str, blocking: bool = True) -> None:
        gates[name] = {"passed": passed, "note": note, "blocking": blocking}
        if not passed and blocking:
            block_reasons.append(name)

    _gate("gate_01_nonzero_count_requires_rows", not (proposed_count > 0 and len(included_rows) == 0), f"Proposed count {proposed_count}; included rows {len(included_rows)}.")
    _gate("gate_02_count_equals_included_rows", proposed_count == len(included_rows), f"proposed_count={proposed_count}, included_rows={len(included_rows)}.")

    if record:
        _gate("gate_03_product_id_matches_record", record["product_id"] == product_id, f"Evidence product_id={product_id!r}, record product_id={record['product_id']!r}.")
        _gate("gate_04_version_matches_record", record["update_version"] == version, f"Evidence version={version!r}, record version={record['update_version']!r}.")
    else:
        _gate("gate_03_product_id_matches_record", False, "No generated record found for this canonical patch identity.")
        _gate("gate_04_version_matches_record", False, "No generated record found — cannot verify version match.")

    version_mismatches = [r for r in included_rows if _row_version(r, is_candidate_mode=is_candidate_mode) != version]
    _gate("gate_05_no_beta_stable_cross_match", len(version_mismatches) == 0, f"{len(version_mismatches)} included row(s) have a version mismatch vs {version!r}.")

    if record:
        legacy = record.get("legacy_manual_report_count")
        legacy_in_count = legacy not in (None, "") and proposed_count == legacy
        _gate("gate_06_legacy_count_not_verified", not legacy_in_count or len(included_rows) > 0, f"legacy_manual_report_count={legacy!r}; proposed_count={proposed_count}; backed_by_rows={len(included_rows) > 0}.", blocking=False)

        is_official_only = record.get("evidence_state") == "official_only"
        _gate("gate_07_official_only_zero_rows_stays_zero", not (is_official_only and proposed_count > 0 and len(included_rows) == 0), f"evidence_state={record.get('evidence_state')!r}, proposed_count={proposed_count}, included_rows={len(included_rows)}.")

    ambiguous_rows = [r for r in included_rows if not _row_version(r, is_candidate_mode=is_candidate_mode)]
    _gate("gate_08_no_ambiguous_versions", len(ambiguous_rows) == 0, f"{len(ambiguous_rows)} included row(s) have an empty version.")
    _gate("gate_09_record_must_exist_for_write", record is not None, "A matching generated record must exist before a write can proceed.")
    _gate("gate_10_dry_run_precedes_write", True, "Dry-run/write planning completed before any write.", blocking=False)

    missing_url = [r for r in included_rows if not str(r.get("source_url") or "").strip()]
    _gate("gate_11_source_url_required", len(missing_url) == 0, f"{len(missing_url)} included row(s) are missing source_url.")

    if is_candidate_mode:
        bad_version_match = [r for r in included_rows if r.get("exact_version_match") is not True]
        _gate("gate_12_exact_version_match_required", len(bad_version_match) == 0, f"{len(bad_version_match)} candidate row(s) do not have exact_version_match: true.")
        dry_run_false = [r for r in included_rows if r.get("include_in_dry_run") is False]
        _gate("gate_13_include_in_dry_run_required", len(dry_run_false) == 0, f"{len(dry_run_false)} included row(s) have include_in_dry_run: false.")
    else:
        bad_patch_match = [r for r in included_rows if r.get("patch_version_matched") is not True]
        _gate("gate_12_patch_version_matched_required", len(bad_patch_match) == 0, f"{len(bad_patch_match)} evidence row(s) do not have patch_version_matched: true.")
        counted_false = [r for r in included_rows if r.get("counted") is False]
        _gate("gate_13_counted_required", len(counted_false) == 0, f"{len(counted_false)} evidence row(s) have counted: false.")
        source_date_failed = [r for r in included_rows if r.get("source_date_pass") is False]
        _gate("gate_16_source_date_gate_required", len(source_date_failed) == 0, f"{len(source_date_failed)} evidence row(s) failed the source-date gate.")
        # A counted row this writer cannot classify is a defect to NAME, not a row to drop: dropping
        # it published a smaller count than the authority's. Block this identity's projection write
        # (reconciliation still publishes the authoritative count) and say which rows.
        unclassified = [
            r for r in included_rows
            if str(r.get("sentiment") or "").strip().lower() not in VALID_SENTIMENTS
            or (str(r.get("severity") or "").strip().lower() or "low") not in VALID_SEVERITIES
        ]
        _gate("gate_17_counted_rows_classified", len(unclassified) == 0,
              f"{len(unclassified)} counted row(s) have a sentiment or severity outside the vocabulary: "
              f"{[r.get('id') or r.get('source_url') for r in unclassified[:5]]}.")

    access_limited = [
        r for r in included_rows
        if "blocked" in str(r.get("access_status") or "").lower()
        or "limited" in str(r.get("access_status") or "").lower()
    ]
    _gate("gate_14_access_limited_rows_flagged", True, f"{len(access_limited)} included row(s) have limited access metadata; user verification required for promotion.", blocking=False)

    if write_requested:
        _gate("gate_15_write_requested_explicitly", True, "Write mode requested with explicit product/version/confirm flags.")

    would_write = len(block_reasons) == 0
    return {
        "gate_results": gates,
        "blocking_failures": block_reasons,
        "would_write": would_write,
        "write_blocked_reason": "; ".join(block_reasons) if block_reasons else None,
    }


def _filter_rows(rows: list[dict[str, Any]], *, product_id: str, version: str, is_candidate_mode: bool, record: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    included: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for row in rows:
        row_product = str(row.get("product_id") or "").strip()
        row_version = _row_version(row, is_candidate_mode=is_candidate_mode)
        exc_reason: str | None = None

        if row_product != product_id:
            exc_reason = f"wrong_product_id (got {row_product!r})"
        elif row_version != version:
            exc_reason = f"version_mismatch (got {row_version!r}, expected {version!r})"
        elif not is_candidate_mode:
            # PRODUCTION evidence: membership is exactly the authoritative counted population
            # (`base.row_is_counted` plus the Windows gate below), so this writer can never publish
            # a count the reconciliation authority would not. It used to ALSO drop rows with a blank
            # URL or an unclassified sentiment/severity -- silently, shrinking the count below the
            # authority's. Those are now refusals of the WRITE (gate_11 / gate_17), which name the
            # row, instead of a quietly smaller number.
            if row.get("patch_version_matched") is not True:
                exc_reason = "gate_12_patch_version_matched_false"
            elif not row_is_counted(row):
                exc_reason = "gate_13_counted_false"
        elif not str(row.get("source_url") or "").strip():
            exc_reason = "gate_11_missing_source_url"
        elif row.get("exact_version_match") is not True:
            exc_reason = "gate_12_exact_version_match_false"
        elif row.get("include_in_dry_run") is False:
            exc_reason = row.get("rejection_reason") or "gate_13_include_in_dry_run_false"
        elif str(row.get("sentiment") or "").strip().lower() not in VALID_SENTIMENTS:
            exc_reason = f"invalid_sentiment ({row.get('sentiment')!r})"
        else:
            severity = str(row.get("severity") or "").strip().lower()
            if severity and severity not in VALID_SEVERITIES:
                exc_reason = f"invalid_severity ({severity!r})"

        # Windows-only fail-closed current-patch identity gate: a Windows report counts
        # only for the record's current KB/OS build, so evidence for an older KB/build
        # stops counting the moment the record rolls over. Never applied to other products.
        if exc_reason is None and row_product == WINDOWS_PRODUCT_ID:
            identity_ok, identity_reason = windows_identity_gate(row, record)
            if not identity_ok:
                exc_reason = identity_reason

        if exc_reason:
            entry = {**row, "_exclusion_reason": exc_reason}
            if row_product == WINDOWS_PRODUCT_ID:
                entry["evidence_valid_for_current_patch"] = False
                entry["stale_due_to_patch_rollover"] = exc_reason == "stale_due_to_patch_rollover"
            excluded.append(entry)
        else:
            included.append(row)

    return included, excluded


def _group_rows(rows: list[dict[str, Any]], *, is_candidate_mode: bool) -> dict[tuple[str, str, str], list[dict[str, Any]]]:
    """Group evidence rows by canonical patch identity.

    For a build-aware product the exact build participates, so evidence naming build A and evidence
    naming build B under one YYMM form two independent groups and can never aggregate into a single
    promotion decision."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        pid = str(row.get("product_id") or "").strip()
        ver = _row_version(row, is_candidate_mode=is_candidate_mode)
        if pid:
            groups[patch_key(pid, ver, row.get("target_build"))].append(row)
    return groups


def _result_for_group(pid: str, ver: str, rows: list[dict[str, Any]], *, is_candidate_mode: bool, records_index: dict[tuple[str, str, str], dict[str, Any]], write_requested: bool = False, build: str = "", live_context: Any = None, line_overlaps: dict[str, int] | None = None, method_health: MethodHealthTable | None = None) -> dict[str, Any]:
    if not ver:
        return {
            "product_id": pid,
            "update_version": "(empty)",
            "matched_generated_record_path": None,
            "evidence_row_count": len(rows),
            "included_candidate_count": 0,
            "excluded_candidate_count": len(rows),
            "confirmed_patch_specific_report_count": 0,
            "proposed_update_report_count": 0,
            "proposed_evidence_state": maturity.OFFICIAL_ONLY.evidence_state,
            "proposed_consensus_collection_status": maturity.OFFICIAL_ONLY.consensus_collection_status,
            "proposed_consensus_label": "Insufficient data",
            "proposed_confidence": "Insufficient",
            "source_urls": [],
            "rejected_candidate_reasons": [{"id": r.get("id"), "reason": r.get("rejection_reason") or "missing_version"} for r in rows],
            "safety_gate_results": {},
            "blocking_gate_failures": ["all_rows_excluded_no_version"],
            "would_write": False,
            "write_blocked_reason": "all_rows_excluded_no_version",
            "proposed_fields_if_written": {},
            "included_rows": [],
        }

    # Exact-identity lookup. For a build-aware product this selects ONLY the record whose
    # target_build matches this evidence group; there is deliberately no fallback to a version-only
    # key, so evidence with a missing or wrong build finds no record rather than promoting onto a
    # sibling build's page.
    record = records_index.get(patch_key(pid, ver, build))
    # Diagnostic + writeback results are read back (and printed) per group; carrying the build
    # keeps two same-YYMM PowerPoint groups distinguishable in the output, not just internally.
    result_build = str(build or "")
    included, excluded = _filter_rows(rows, product_id=pid, version=ver, is_candidate_mode=is_candidate_mode, record=record)
    sentiments = Counter(str(r.get("sentiment") or "").lower() for r in included)
    themes = _issue_counter(pid, included)
    count = len(included)
    gate_eval = _evaluate_gates(product_id=pid, version=ver, included_rows=included, excluded_rows=excluded, record=record, is_candidate_mode=is_candidate_mode, write_requested=write_requested)
    # The record's FULL front matter: the index entry is a summary without the release date or the
    # exact build, and eligibility reads both.
    front = (_load_front_matter(record["abs_path"])
             if record and (gate_eval["would_write"] or live_context is not None) else None)
    # Production evidence asks the maturity authority with this run's live context; staged
    # candidates are not accepted evidence and can only ever propose the count's maturity.
    if is_candidate_mode:
        group_maturity, decision = maturity.maturity_for(count), None
    else:
        group_maturity, decision = maturity.record_decision(front, included, live_context)

    evidence_last_checked = _latest_captured_at(included)
    proposed_fields: dict[str, Any] = {}
    effective_write_plan: dict[str, Any] = {}
    if gate_eval["would_write"]:
        proposed_fields = _proposed_record_fields(pid, ver, included, record, evidence_last_checked,
                                                  build=build, record_maturity=group_maturity,
                                                  line_overlaps=line_overlaps, method_health=method_health,
                                                  policy_record=front)
        if front is not None:
            effective_write_plan = _public_write_plan(front, proposed_fields)

    # Internal diagnostic only: which way this identity's maturity would move, and why.
    maturity_transition = None
    if front is not None and decision is not None and maturity.stored_axes(front) != group_maturity.axes():
        maturity_transition = {"before": maturity.stored_level(front), "after": group_maturity.level,
                               "reasons": list(decision.reasons)}

    return {
        "product_id": pid,
        "update_version": ver,
        # Exact build travels with the result so two same-YYMM PowerPoint groups stay
        # distinguishable in diagnostics and in anything that reads a promotion result back.
        "target_build": result_build,
        "matched_generated_record_path": record["path"] if record else None,
        "evidence_row_count": len(rows),
        "included_candidate_count": count,
        "excluded_candidate_count": len(excluded),
        "confirmed_patch_specific_report_count": count,
        "proposed_update_report_count": count,
        "proposed_evidence_state": group_maturity.evidence_state,
        "proposed_consensus_collection_status": group_maturity.consensus_collection_status,
        "proposed_consensus_label": _consensus_label(sentiments),
        "proposed_confidence": _confidence(count),
        "proposed_issue_themes": dict(themes.most_common()),
        "source_urls": [str(r.get("source_url") or "") for r in included],
        "included_rows": [_public_row_summary(r, is_candidate_mode=is_candidate_mode) for r in included],
        "rejected_candidate_reasons": [{"id": r.get("id"), "reason": r.get("_exclusion_reason")} for r in excluded],
        "safety_gate_results": gate_eval["gate_results"],
        "blocking_gate_failures": gate_eval["blocking_failures"],
        "would_write": gate_eval["would_write"],
        "write_blocked_reason": gate_eval["write_blocked_reason"],
        "proposed_fields_if_written": proposed_fields,
        "effective_write_plan": effective_write_plan,
        "maturity_transition": maturity_transition,
        "protected_fields_not_touched": sorted(PROTECTED_FIELDS),
    }


def _public_row_summary(row: dict[str, Any], *, is_candidate_mode: bool) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "source_url": row.get("source_url"),
        "source_title": row.get("source_title") or row.get("report_title") or row.get("parent_title"),
        "proposed_update_version": row.get("proposed_update_version") if is_candidate_mode else row.get("update_version"),
        "exact_version_match": row.get("exact_version_match"),
        "patch_version_matched": row.get("patch_version_matched"),
        "access_status": row.get("access_status"),
        "confidence": row.get("confidence"),
        "sentiment": row.get("sentiment"),
        "severity": row.get("severity"),
        "issue_theme": row.get("issue_theme"),
    }


_clean_public_phrase = evidence_facts.clean_public_phrase


def _public_date(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        return datetime.fromisoformat(iso_text).date().isoformat()
    except ValueError:
        return ""


def _truncate_public_text(value: Any, *, limit: int = 140) -> str:
    text = _clean_public_phrase(value)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def _join_public_list(items: list[str]) -> str:
    clean = [item for item in items if item]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} and {clean[1]}"
    return ", ".join(clean[:-1]) + f", and {clean[-1]}"


def _number_word(value: int) -> str:
    words = {
        0: "zero",
        1: "one",
        2: "two",
        3: "three",
        4: "four",
        5: "five",
        6: "six",
        7: "seven",
        8: "eight",
        9: "nine",
        10: "ten",
    }
    return words.get(value, str(value))


# ONE bucket function (G68): lib.evidence_facts.compute_issue_bucket, rule `issue-bucket-1`. This module
# and build_consensus_from_evidence each carried a mirrored copy, kept equal only by a test; the stored
# `issue_bucket` fact is computed by the same function. Behaviour is unchanged.
_public_issue_bucket = evidence_facts.compute_issue_bucket


def _issue_counter(pid: str, rows: list[dict[str, Any]]) -> Counter:
    return Counter(_public_issue_bucket(pid, row) for row in rows)


def _top_theme_phrases(themes: Counter, *, limit: int = 3) -> list[str]:
    phrases: list[str] = []
    for theme, _count in themes.most_common():
        phrase = _clean_public_phrase(theme)
        if not phrase or phrase.lower() in {"unspecified issue", "general workflow reports"}:
            continue
        if phrase not in phrases:
            phrases.append(phrase)
        if len(phrases) >= limit:
            break
    return phrases


def _affected_workflow_sentence(pid: str, ver: str, consensus_label: str, themes: Counter,
                                decision: str = "") -> str:
    """The qualifying sentence. It may soften the decision; it may not reverse it.

    The positive-sentiment sentence offers testing, and for the four products whose decision comes
    from product policy rather than sentiment, a positive-sentiment record can carry a WAIT. That
    combination would print "Most users can test the update" directly under a WAIT verdict -- a
    second recommendation in prose, which is the same defect as a second verdict. It is not in the
    corpus today (78 of the 80 policy-product records with evidence are Negative) but it was
    representable, so the sentence now asks the decision first.

    WHERE THE LINE IS. The moderate fallback below -- "should test first before upgrading
    production systems" -- is NOT gated, and that is deliberate. It advises how to proceed if you
    upgrade; it does not tell the reader they may. "Most users can test the update" does. A
    qualification may describe the manner of an action the decision permits; it may not grant an
    action the decision withholds. That is the whole distinction, and it is why only one of these
    two sentences moved.
    """
    label = consensus_label.lower()
    theme_words = " ".join(_top_theme_phrases(themes, limit=5)).lower()
    if pid == "blackmagic-davinci":
        if _davinci_version_is_beta(ver):
            return "Production editors should avoid it on active projects; test only in disposable or non-critical projects."
        if "export" in theme_words or "render" in theme_words:
            return "Production editors with active export deadlines should wait unless they need a specific fix."
        return "Production editors should test on copied projects before moving active work to this version."
    if pid == "obs-studio":
        return "Streamers and recording setups with stable scenes, plugins, or capture devices should wait or test on a backup profile."
    if label == "negative":
        return "Users with fragile production workflows should wait unless they need a specific fix."
    if label == "positive" and patch_decision.permits_testing(decision):
        return "Most users can test the update, while critical workflows should still keep a rollback path."
    if label == "positive":
        return "Users with fragile production workflows should wait unless they need a specific fix."
    return "Users with fragile workflows should test first before upgrading production systems."


def _source_limitation_sentence(rows: list[dict[str, Any]], confidence: str) -> str:
    if not rows:
        return "No user reports found yet."

    source_types = [str(row.get("source_type") or row.get("source_name") or "").lower() for row in rows]
    reddit_count = sum(1 for value in source_types if "reddit" in value)
    if len(rows) <= 2:
        return "Too few reports for a firm verdict yet."
    if reddit_count and reddit_count / len(rows) >= 0.6:
        return "Current reports are Reddit-heavy, so production users should test before updating."
    if confidence.lower() in {"low", "insufficient"}:
        return "Small sample size; production users should test before updating."
    return "This is a surfaced user-report sample, not a live telemetry feed."


def _issue_cluster_sentence(themes: Counter) -> str:
    theme_phrases = _top_theme_phrases(themes)
    if theme_phrases:
        return f"Current reports mention {_join_public_list(theme_phrases)}."
    return "Current reports are too varied to group cleanly."


def _load_method_health_rows() -> list[dict[str, Any]]:
    if not METHOD_HEALTH_PATH.exists():
        return []
    payload = yaml.safe_load(METHOD_HEALTH_PATH.read_text(encoding="utf-8")) or {}
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        methods = payload.get("methods") or []
        return [item for item in methods if isinstance(item, dict)]
    return []


class MethodHealthTable:
    """The method-health table as ONE dry run sees it: read on first use, then reused.

    `_data/evidence_method_health.yml` is about 2 MB and `yaml.safe_load` parses it in pure Python
    (about 1.5 s). Reading it once per evidence group made a whole-product dry run cost one parse
    per group -- 138 for Acrobat Pro -- and the Acrobat collector runs such a dry run for every
    record that gains an accepted report. `run_dry_run` creates one table per call and hands it to
    every group, so the file is read at most once per dry run.

    Scoped to one call on purpose, never module-wide: the collection runner writes this file
    (upsert_method_health) between dry runs, and the next dry run must read what was written. The
    table also reads nothing until a group asks, so a dry run in which no group would write never
    parses the file at all, exactly as before."""

    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str, str], list[dict[str, Any]]] | None = None

    def rows_for(self, target: tuple[str, str, str]) -> list[dict[str, Any]]:
        if self._by_key is None:
            by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
            # The loader is looked up at call time, so a test that swaps it still governs the table.
            for row in source_health_rows(_load_method_health_rows()):
                by_key[key_from(row)].append(row)
            self._by_key = dict(by_key)
        return list(self._by_key.get(target, ()))


def _public_source_limitations(pid: str, ver: str, rows: list[dict[str, Any]], confidence: str, *, build: str,
                               method_health: MethodHealthTable | None = None) -> list[str]:
    limitations: list[str] = []
    limitation = _source_limitation_sentence(rows, confidence)
    if limitation:
        limitations.append(limitation)

    # Method-health rows are stored per EXACT patch: patch_collectors.base.method_health_key is the
    # canonical identity triple plus method_id, so two builds under one YYMM are two independent
    # rows. Joining on (product, version) alone projected that per-build table down to a version,
    # which let a build with NO telemetry of its own publish a sibling build's limitation -- the
    # same fail-open shape already fixed in _includes/monitoring-status.html. `build` is a REQUIRED
    # keyword here: a caller that cannot state the build must fail loudly rather than silently
    # widen the join back to the whole version.
    #
    # This is deliberately NOT gated on is_build_aware(). patch_key already collapses the build slot
    # to '' for every product without a build contract, on BOTH sides of the comparison, so a
    # version-only product keeps the exact identity it had -- proven no-op across all 304 live
    # method-health identities. Branching on the product here would duplicate that one decision.
    target = patch_key(pid, ver, build)
    # The collection runner's own not-collected rows are left out (the shared source_health_rows filter):
    # no source was checked, so "unavailable during the last check" would describe a check that never
    # ran. The record stays exactly as its last collected run left it; the monitoring card says it was
    # not collected.
    # A caller outside a dry run passes no table and gets a fresh read, as it always did.
    method_rows = (method_health if method_health is not None else MethodHealthTable()).rows_for(target)
    statuses = {str(row.get("status") or "").strip().lower() for row in method_rows}
    # The monitoring authority's degraded set (stale and manual_review_needed included), not a
    # four-status subset of it: a sentence and the card must not disagree about one patch.
    if statuses & monitoring_health.DEGRADED_STATUSES:
        limitations.append("Some community sources were unavailable during the last check; unavailable sources were not counted as reports.")

    clean: list[str] = []
    for item in limitations:
        if item and item not in clean:
            clean.append(item)
    return clean


def _public_summary(
    *,
    pid: str,
    ver: str,
    product_label: str,
    rows: list[dict[str, Any]],
    consensus_label: str,
    confidence: str,
    themes: Counter,
    decision: str,
    body: str | None = None,
    policy: Any = None,
    facts: dict[str, Any] | None = None,
) -> str:
    count = len(rows)
    version_label = ver
    if count <= 0:
        return (
            # The authority's constant, not a literal. At count 0 `_record_coherence_fields`
            # returns {} and no `update_decision_label` is written, so the renderer derives the
            # DISPLAYED verdict by splitting this sentence on ":". That makes this prefix the
            # published decision, which means it has to come from the one place decisions do.
            f"{patch_decision.INSUFFICIENT_DATA}: {product_label} {version_label} has no user "
            "reports found yet. "
            "Use the official source only until reports are available."
        )
    # HANDED the decision, never choosing one. This function used to call a local
    # `_recommendation_prefix` that re-derived an action from sentiment with its own copy of the
    # beta rule, and on a negative DaVinci beta it answered "AVOID for production" while the verdict
    # said "WAIT for production systems". Both reached readers -- the verdict on the patch page, this
    # summary on the feed. The caller now computes the decision ONCE for the record and gives the
    # same string to every field, so the two cannot disagree about anything, including which version
    # string they judged.
    #
    # GROWTH-3: after the one-sentence fact, the summary carries the policy's own line -- the same
    # string the patch page prints under its verdict -- rather than sentiment-flavoured advice of
    # its own. "Users with fragile production workflows should wait" under an INSUFFICIENT DATA
    # verdict was a second recommendation, which is the defect this module's authority exists to end.
    #
    # GROWTH-3 review 1 (D1): the summary LEADS with the verdict and its scope -- "WAIT if you use
    # macOS 27.2: OBS Studio 32.2.2. <line>" -- because the /updates/ feed prints it. "WAIT: OBS
    # Studio 32.2.2 has 53 user reports found." put a verdict that applies to one setup beside a
    # count, which reads as "53 reports, so wait". It still names the EXACT patch (the build-aware
    # label: 28 Windows records share "25H2"). lib/patch_decision.summary_line is the one
    # composition; the feed prints it, or the gate's own lead when the two disagree.
    verdict = decision
    report_word = "report" if count == 1 else "reports"
    fact = f"{product_label} {version_label} has {count} user {report_word} found."
    if policy is not None:
        return patch_decision.summary_line(policy, facts or {}, count, fallback=fact,
                                           identity=f"{product_label} {version_label}")
    line = body if body is not None else ""
    return " ".join(part for part in [f"{verdict}: {fact}", line] if part)


def _public_consensus_report(
    *,
    pid: str,
    ver: str,
    product_label: str,
    rows: list[dict[str, Any]],
    consensus_label: str,
    confidence: str,
    themes: Counter,
) -> str:
    count = len(rows)
    sources = []
    for row in rows:
        source = _clean_public_phrase(row.get("source_name") or row.get("source_type") or "source")
        if source and source not in sources:
            sources.append(source)
    source_sentence = f"Sources represented: {_join_public_list(sources[:4])}." if sources else ""
    return " ".join(part for part in [
        f"{count} user report{'s' if count != 1 else ''} found for {product_label} {ver}.",
        _issue_cluster_sentence(themes),
        _source_limitation_sentence(rows, confidence),
        source_sentence,
    ] if part)


def _public_sample_issue(pid: str, row: dict[str, Any]) -> str:
    issue = _public_issue_bucket(pid, row)
    workflow = _clean_public_phrase(row.get("workflow_area"))
    if issue and workflow and workflow.lower() not in issue.lower() and not workflow.lower().startswith("general "):
        return f"{issue} in {workflow}"
    if issue:
        return issue
    return (
        _truncate_public_text(row.get("observed_issue_summary"), limit=150)
        or _truncate_public_text(row.get("report_title") or row.get("source_title") or row.get("parent_title"), limit=120)
        or _clean_public_phrase(row.get("issue_theme"), fallback="Patch-specific user report")
    )


def _severity_rank(row: dict[str, Any]) -> int:
    return {"critical": 4, "high": 3, "medium": 2, "low": 1}.get(str(row.get("severity") or "").lower(), 0)


def _representative_rows(pid: str, rows: list[dict[str, Any]], *, limit: int = 5) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    buckets = _issue_counter(pid, rows)
    ranked_rows = sorted(enumerate(rows), key=lambda item: (-_severity_rank(item[1]), item[0]))

    for bucket, _count in buckets.most_common():
        for original_index, row in ranked_rows:
            if original_index in used_ids:
                continue
            if _public_issue_bucket(pid, row) == bucket:
                selected.append(row)
                used_ids.add(original_index)
                break
        if len(selected) >= limit:
            return selected

    for original_index, row in ranked_rows:
        if original_index in used_ids:
            continue
        selected.append(row)
        used_ids.add(original_index)
        if len(selected) >= limit:
            break
    return selected


def _public_source_item(pid: str, ver: str, row: dict[str, Any]) -> dict[str, Any]:
    source_date = (
        _public_date(row.get("source_date"))
        or _public_date(row.get("source_published_at"))
        or _public_date(row.get("published_at"))
    )
    return {
        "source_name": row.get("source_name") or row.get("source_type") or "Source",
        "source_type": _clean_public_phrase(row.get("source_type"), fallback="community report"),
        "source_url": row.get("source_url"),
        "source_title": row.get("source_title") or row.get("report_title") or row.get("parent_title") or "Community report",
        "source_date": source_date,
        "version_matched": row.get("matched_version") or row.get("update_version") or ver,
        # EARNED from the row, never stamped. This was a hardcoded True, so every published source
        # asserted a patch match whether or not one was established -- and `_filter_rows` only drops
        # unmatched rows OUTSIDE candidate mode, so in candidate mode the constant could publish a
        # match that the row itself denied.
        "patch_version_matched": row.get("patch_version_matched") is True,
        "issue": _public_sample_issue(pid, row),
        "workflow_area": _clean_public_phrase(row.get("workflow_area")),
    }


def _proposed_record_fields(pid: str, ver: str, rows: list[dict[str, Any]], record: dict[str, Any] | None, evidence_last_checked: str, *, build: str, record_maturity: maturity.Maturity | None = None, line_overlaps: dict[str, int] | None = None, method_health: MethodHealthTable | None = None,
                            policy_record: dict[str, Any] | None = None) -> dict[str, Any]:
    count = len(rows)
    if record_maturity is None:
        record_maturity = maturity.record_maturity(record, rows)
    sentiments = Counter(str(r.get("sentiment") or "").lower() for r in rows)
    themes = _issue_counter(pid, rows)
    consensus_label = _consensus_label(sentiments)
    confidence = _confidence(count)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    # Build-aware products name the exact patch here, not just the version -- otherwise four
    # sibling Windows 25H2 pages each publish "25H2 has N user reports" with a different N.
    # Collapses to the bare version for every product without a build contract.
    version_label = patch_display_label(ver, build, pid)
    product_label = str((record or {}).get("update_product") or pid).strip()
    # ONE decision for this record, computed once, from the RAW version the verdict path has always
    # judged. Computing it separately in the two writers would let them judge different version
    # strings -- `ver` against `version_label` -- and quietly reacquire the ability to disagree.
    #
    # GROWTH-3: the policy reads facts, never the sentiment label or the count: an official withdrawal
    # (AVOID), Microsoft's monthly security classification (SECURITY UPDATE), or a reviewed reason
    # entry that THIS group's counted rows still support (WAIT / TEST FIRST); else INSUFFICIENT DATA.
    #
    # The decision reads the record's FULL front matter (`policy_record`), as the verdict projection the page
    # prints does. The index entry is a summary that leaves out the vendor's known-issue facts (Windows Release
    # Health's roll-up, official_notes_known_issue): deciding on it, this writer stored INSUFFICIENT DATA on a
    # page that printed the vendor-confirmed volume WAIT, and the stored line disagreed with the page.
    policy, facts = _policy_decision(pid, ver, build, rows, policy_record or record)
    decision = policy.verdict
    facts = _with_identity_scope(pid, ver, count, record, facts)
    body = patch_decision.public_body(policy, facts, count)
    summary = _public_summary(
        pid=pid,
        ver=version_label,
        product_label=product_label,
        rows=rows,
        consensus_label=consensus_label,
        confidence=confidence,
        themes=themes,
        decision=decision,
        body=body,
        policy=policy,
        facts=facts,
    )
    report = _public_consensus_report(
        pid=pid,
        ver=version_label,
        product_label=product_label,
        rows=rows,
        consensus_label=consensus_label,
        confidence=confidence,
        themes=themes,
    )
    samples = []
    for row in _representative_rows(pid, rows, limit=5):
        samples.append({
            "source_name": row.get("source_name") or row.get("source_type") or "Source",
            "source_url": row.get("source_url"),
            "source_title": row.get("source_title") or row.get("report_title") or row.get("parent_title"),
            # Both earned from the row for the reason given in `_public_source_item`: gates 12 and
            # 13 in `_filter_rows` do not run in candidate mode, so a constant could contradict it.
            "counted": row.get("counted") is not False,
            "version_matched": row.get("matched_version") or row.get("update_version") or ver,
            "patch_version_matched": row.get("patch_version_matched") is True,
            "issue": _public_sample_issue(pid, row),
            "outcome": _clean_public_phrase(row.get("severity"), fallback="medium"),
        })
    accepted_report_sources = [_public_source_item(pid, ver, row) for row in rows]
    fields = {
        "update_report_count": count,
        "confirmed_patch_specific_report_count": count,
        # All four maturity axes from the one authority, never a literal of this writer's own.
        **record_maturity.axes(),
        "update_consensus_label": consensus_label,
        "update_consensus_confidence": confidence,
        "consensus_report_count_label": "user reports found",
        "update_consensus_summary": summary,
        "consensus_report": report,
        "evidence_last_checked": evidence_last_checked,
        "record_last_updated": now,
        "evidence_samples": samples,
        "evidence_sample_visible_limit": 5,
        "accepted_report_sources": accepted_report_sources,
        "evidence_source_limitations": _public_source_limitations(pid, ver, rows, confidence, build=build,
                                                                  method_health=method_health),
        "status_events_append": {
            "at": now,
            "label": "User reports found" if count > 0 else "Insufficient data",
            "note": (
                f"User report count updated to {count}."
            ),
        },
    }
    fields.update(_record_coherence_fields(pid, ver, count, record, themes, build=build,
                                           decision=decision, policy=policy, facts=facts,
                                           line_overlaps=line_overlaps))
    return fields


def _with_identity_scope(pid: str, ver: str, count: int, record: dict[str, Any] | None,
                         facts: dict[str, Any] | None) -> dict[str, Any]:
    """``facts`` with `update_identity_scope` when this record is a DaVinci release-line page.

    The policy's line says what the reports are matched to: "this exact update", or "this release
    line" for a page whose record carries the scope (lib.patch_decision.public_body). The record
    writer decides the scope in the same pass that writes the line, so the line must be composed
    from the scope this pass is about to write, not from the one the record held before: the same
    predicate as the identity fields below (`davinci_release_line.identity_fields`, count > 0).
    Without it the stored body said "matched to this exact update" on a page whose note said "not
    one exact update" (review M1).
    """
    out = dict(facts or {})
    out.pop(davinci_release_line.SCOPE_FIELD, None)
    if pid == davinci_release_line.PRODUCT_ID and count > 0:
        label = str((record or {}).get("update_product") or pid).strip()
        out.update({k: v for k, v in davinci_release_line.identity_fields(
            label, ver, davinci_release_line.versions_on_disk(GENERATED_DIR)).items()
            if k == davinci_release_line.SCOPE_FIELD})
    return out


def _policy_decision(pid: str, ver: str, build: str, rows: list[dict[str, Any]],
                     record: dict[str, Any] | None) -> tuple[Any, dict[str, Any]]:
    """`patch_decision.decide` for one group, with the reason entries THIS group's counted rows
    support. Returns (decision, the facts it was decided on).

    FAIL CLOSED, never wedge. The two fact files change only by reviewed pull request and QA
    reports a malformed one as an error; here a malformed file contributes nothing (no reason, no
    lifecycle) rather than raising, so a lane is never discarded over it and no page gains a verdict
    the file cannot support. A reason whose rows stopped counting is simply not supported."""
    facts = dict(record or {})
    facts.setdefault("product_id", pid)
    facts.setdefault("update_version", ver)
    if build:
        facts["target_build"] = build
    try:
        reasons = verdict_reasons.load_reasons(ROOT / "_data" / "verdict_reasons.yml")
        lifecycle = verdict_reasons.load_lifecycle(ROOT / "_data" / "patch_lifecycle.yml")
    except verdict_reasons.FactFileError as exc:
        print(f"::warning::verdict fact file unreadable, no reasoned verdicts this run: {exc}")
        reasons, lifecycle = [], []
    if verdict_reasons.schema_errors(reasons):
        reasons = []
    if verdict_reasons.lifecycle_errors(lifecycle):
        lifecycle = []
    ident = verdict_reasons.record_identity(facts)
    mine = [e for e in reasons if verdict_reasons.reason_identity(e) == ident]
    confirmations = _confirmation_records(mine)
    valid = [e for e in mine if not verdict_reasons.support_problems(e, rows, confirmations)]
    # The page's reasons as the projection gathers them: the reason producer's candidates join only while
    # its (temporary, owner-gated) switch is on, so the prose stored here is the page's verdict (AUX-099).
    valid = verdict_projection.page_supported_reasons(facts, rows, valid, _all_entry_records)
    # G87: the volume-based precaution reads this group's counted rows -- the authoritative population this
    # writer stores as the count -- never the record's stored update_report_count.
    return patch_decision.decide(facts, valid_reasons=valid, lifecycle=lifecycle, counted_rows=rows), facts


_ALL_ENTRY_RECORDS: list[dict[str, Any]] = []


def _all_entry_records() -> list[dict[str, Any]]:
    """Every generated record's front matter, read once per run -- and only when the reason producer's
    switch is on (verdict_projection.page_supported_reasons calls this; off, nothing is read)."""
    if not _ALL_ENTRY_RECORDS:
        for path in sorted(GENERATED_DIR.glob("*.md")):
            data = _load_front_matter(path)
            if data.get("update_entry") is True:
                _ALL_ENTRY_RECORDS.append(data)
    return list(_ALL_ENTRY_RECORDS)


def _confirmation_records(entries: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Front matter of the records an entry's official confirmation names -- read only when this
    page has such an entry (two pages today), never a scan per group. Keyed on the confirmation's FULL
    identity, build included, exactly as verdict_reasons.support_problems looks it up (G84, D-1): keyed on
    (product, version, "") a Windows or PowerPoint confirming record was never fetched."""
    wanted = {verdict_reasons.confirmation_identity(e.get("official_confirmation"))
              for e in entries if e.get("official_confirmation")}
    found: dict[tuple[str, str, str], dict[str, Any]] = {}
    if not wanted:
        return found
    for path in sorted(GENERATED_DIR.glob("*.md")):
        data = _load_front_matter(path)
        ident = verdict_reasons.record_identity(data)
        if data.get("update_entry") and ident in wanted:
            found[ident] = data
    return found


def _record_coherence_fields(pid: str, ver: str, count: int, record: dict[str, Any] | None, themes: Counter, *, build: str = "", decision: str | None = None, policy: Any = None, facts: dict[str, Any] | None = None, line_overlaps: dict[str, int] | None = None) -> dict[str, Any]:
    """The verdict fields. `decision` arrives from the caller; this function does not choose one.

    Each branch used to name its own action ("WAIT for production systems" here, "TEST FIRST" for
    OBS) while `_public_summary` named another. Both are now the SAME string, because the caller
    computes it once and hands it to both.

    Omitting `decision` asks the same authority for it rather than inventing a policy: every branch
    that consumes it is product-branded, so the sentiment label those branches never read is the
    only input missing. `_proposed_record_fields` always passes it explicitly.
    """
    if count <= 0:
        return {}
    if not record:
        return {}

    if policy is None:
        # No counted rows in hand, so no reason entry can be shown to be supported: the policy
        # answers from the official facts alone (AVOID / SECURITY UPDATE) or INSUFFICIENT DATA.
        policy, facts = _policy_decision(pid, ver, build, [], record)
    decision = policy.verdict
    facts = _with_identity_scope(pid, ver, count, record, facts if facts is not None else dict(record))
    # GROWTH-3: the body IS the policy's line, the same string the patch page renders under the
    # verdict (test_growth3_verdict_policy compares them over the corpus). Product branches below
    # keep only what is product-specific and verdict-neutral: recommendations and DaVinci 21's
    # release framing.
    body = patch_decision.public_body(policy, facts, count)
    # The verdict as printed: its scope travels with it in every stored verdict sentence (D1).
    phrase = patch_decision.verdict_phrase(policy)
    product_label = str(record.get("update_product") or pid).strip()

    if pid == "blackmagic-davinci":
        if _davinci_version_is_beta(ver):
            return {
                "quick_verdict": (
                    f"{phrase}: {product_label} {ver} is a beta build with {count} user reports found."
                ),
                "update_decision_label": decision,
                "update_decision_body": body,
                "practical_recommendations": [
                    "This is a beta build: keep it off active client projects and test it in disposable projects.",
                    "Keep a known-good stable Resolve version available.",
                ],
                "source_freshness_note": "",
            }

        fields = {
            "quick_verdict": (
                f"{phrase}: {product_label} {ver} has {count} user reports found."
            ),
            "update_decision_label": decision,
            "update_decision_body": body,
            "practical_recommendations": [
                "Test on copied projects before moving client work to this version.",
                "Keep a known-good Resolve version available.",
            ],
            "source_freshness_note": "",
        }
        # RELEASE-LINE IDENTITY (lib.davinci_release_line). A bare version with point releases under
        # it counts reports that name the LINE, so the page says it is the line and names its range.
        # This runs only at count > 0: with no reports the record is the vendor's first release.
        # `line_overlaps` is derived from the whole store in this same run (run_dry_run), so the
        # note's statement about reports also counted on an exact release is never a stale claim.
        tracked = davinci_release_line.versions_on_disk(GENERATED_DIR)
        line_identity = davinci_release_line.identity_fields(
            product_label, ver, tracked,
            shared=(line_overlaps or {}).get(str(ver).strip(), 0))
        fields.update(line_identity)
        # "21.0" is the vendor's "DaVinci Resolve 21" stored under its full spelling beside the 21
        # line page: the page says which release it is, and no report moves.
        fields.update(davinci_release_line.first_release_fields(product_label, ver, tracked))
        if str(ver).strip() == "21":
            # "21" used to call itself "the stable DaVinci Resolve 21 release, published Apr 14,
            # 2026". Its 73 reports were posted between 2026-04-14 and 2026-10-30 and name no point
            # release; the page is the 21 line. The release framing below no longer claims otherwise.
            fields.update({
                "feed_hidden": False,
                "status_change_type": "new",
                "notification_message": "",
                "official_summary": (
                    f"{product_label} {ver} is tracked here as the stable/Studio release line: user reports "
                    f"that name {ver} without a point release. Public beta reports are excluded."
                ),
                "release_summary": (
                    f"{product_label} {ver} stable/Studio release line. Each exact release has its own page with its own reports."
                ),
            })
            if not line_identity:
                # "21" with no point release under it is one exact update: the first release.
                fields["update_channel_label"] = "Stable / Studio release"
                # The day comes from the record: "Apr 14, 2026" was written here as a literal, and
                # that was the public beta's date, not the release's (2026-06-03).
                fields["description"] = (
                    f"{_published_phrase(record)}This page covers the stable {product_label} {ver} release. "
                    f"Public beta reports are excluded."
                )
            # ARCHIVAL IS NOT OWNED HERE (AUX-065). This projection used to write
            # `update_status: current`, which flipped an archived "21" back to current as soon as a
            # stable 23 made it archivable. It no longer writes update_status at all; the archive
            # policy (lib/davinci_archive_policy) is the only authority. The two fields below are
            # a "new, visible" signal that has no meaning on a retired release, so they are not
            # proposed for a record that is already archived.
            if str(record.get("update_status") or "").strip().lower() == "archived":
                fields.pop("feed_hidden", None)
                fields.pop("status_change_type", None)
        return fields

    if pid == "obs-studio":
        # THE PROSE FOLLOWS THE DECISION, and `archived` only qualifies it (AUX-029).
        #
        # This branch used to pick the body from `update_status` alone. Once AUX-007 made the OBS
        # decision evidence-driven, that produced a record whose verdict says WAIT and whose body
        # says "Test on a backup profile before using this OBS build" -- an invitation to install
        # under a decision that withholds one, which is the second-recommendation defect
        # `permits_testing` exists to prevent. It was live: all eight OBS records that move to WAIT
        # are maintained builds, so every one of them took the testing body.
        #
        # `update_status` stays DESCRIPTIVE: it appends a qualification, never selects the
        # instruction.
        # GROWTH-3: the body is the policy's line (above); `update_status` stays descriptive and the
        # archived notice is rendered by its own include, so it no longer appends to the verdict.
        if decision == patch_decision.WAIT and policy.volume:
            # G87: a volume-based WAIT applies to every setup, so "if your setup matches" would misstate it;
            # the line above already says to keep a working version while reviewing known issues.
            steps = [
                "Keep a backup of your scene collection and profile before updating.",
            ]
        elif decision == patch_decision.WAIT:
            steps = [
                "If your setup matches, keep your current OBS version until a release fixes it.",
                "Keep a backup of your scene collection and profile before updating.",
            ]
        elif decision == patch_decision.TEST_FIRST:
            steps = [
                "Test with a backup scene collection and profile before production use.",
                "Keep a rollback installer available if your setup is already stable.",
            ]
        else:
            steps = [
                "Check whether one of the listed reports matches your scenes, plugins, capture devices or audio routing.",
                "Keep a backup of your scene collection and profile before updating.",
            ]
        return {
            "quick_verdict": f"{phrase}: {product_label} {ver} has {count} user reports found.",
            "update_decision_label": decision,
            "update_decision_body": body,
            "practical_recommendations": steps,
            "source_freshness_note": "",
        }

    if pid == WINDOWS_PRODUCT_ID:
        # Without this branch the function fell through to `return {}`, so a Windows record kept
        # the DEFERRED shape it was born with no matter how much evidence it accumulated: the live
        # 25H2 page published `quick_verdict: "... Confirmed patch-specific consensus is deferred
        # until the consensus refresh pipeline is active."` directly above `consensus_report: "14
        # user reports found"`. Both sentences came from this writer, in the same run. The verdict
        # is a count projection (PR #75); leaving it frozen at "deferred" while the count moves is
        # the same incoherence the zero-count retraction fence prevents, running the other way.
        report_word = "report" if count == 1 else "reports"
        # Name the exact cumulative update, never the train: 28 records share "25H2".
        patch_label = patch_display_label(ver, build, pid)
        return {
            "quick_verdict": f"{phrase}: {product_label} {patch_label} has {count} user {report_word} found.",
            "update_decision_label": decision,
            "update_decision_body": body,
            # GROWTH-3 (owner decision 3): no advice to pause or disable Windows Update, on any page.
            # The AVOID list is the authority's one copy: the verdict projection carries the same
            # list to the zero-report sibling page no writer reaches (review 2, LOW-4).
            "practical_recommendations": (
                list(patch_decision.AVOID_RECOMMENDATIONS) if decision == patch_decision.AVOID else [
                    "Check Microsoft's known-issue and safeguard-hold list for this KB before installing.",
                    "Keep the uninstall path in mind: a cumulative update can be removed from Settings "
                    "> Windows Update > Update history for a limited window after installation.",
                ]),
            "source_freshness_note": "",
        }

    if pid == "adobe-premiere-pro":
        report_word = "report" if count == 1 else "reports"
        return {
            "quick_verdict": f"{phrase}: {product_label} {ver} has {count} user {report_word} found.",
            "update_decision_label": decision,
            "update_decision_body": body,
            "practical_recommendations": [
                "Test on copied projects before moving active client timelines to this version.",
                "Keep a rollback path available if your current Premiere Pro build is stable.",
            ],
            "source_freshness_note": "",
        }

    return {}


def _published_phrase(record: dict[str, Any] | None) -> str:
    """"Published Jun 3, 2026. " from the record's own `update_published_at`, or "" without one."""
    day = str((record or {}).get("update_published_at") or "").strip()[:10]
    try:
        parsed = datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return ""
    return f"Published {parsed.strftime('%b')} {parsed.day}, {parsed.year}. "


def _davinci_version_is_beta(version: str) -> bool:
    # One beta definition for the repo (lib.patch_decision), shared with the summary path and with
    # build_consensus_from_evidence. Kept as a name here because the prose helpers below read it.
    return patch_decision.version_is_beta(version)


def run_dry_run(*, evidence_path: Path, product_id_filter: str | None, is_candidate_mode: bool, records_index: dict[tuple[str, str, str], dict[str, Any]], write_requested: bool = False, rows: list[dict[str, Any]] | None = None, live_context: Any = None) -> list[dict[str, Any]]:
    # `live_context` is only ever honoured for production evidence: candidates never promote.
    all_rows = rows if rows is not None else _load_yaml_list(evidence_path)
    groups = _group_rows(all_rows, is_candidate_mode=is_candidate_mode)
    if product_id_filter:
        groups = {k: v for k, v in groups.items() if k[0] == product_id_filter}
    context = None if is_candidate_mode else live_context
    # Over the WHOLE store, before the product filter: a DaVinci line page's note states how many of
    # its reports are also counted on a point release, derived here on every run.
    overlaps = {} if is_candidate_mode else davinci_release_line.line_overlaps(all_rows)
    # ONE method-health table for every group of this dry run (MethodHealthTable): read once, not once
    # per group, and never carried over to the next dry run.
    method_health = MethodHealthTable()
    return [_result_for_group(pid, ver, rows, is_candidate_mode=is_candidate_mode, records_index=records_index, write_requested=write_requested, build=build, live_context=context, line_overlaps=overlaps, method_health=method_health)
            for (pid, ver, build), rows in sorted(groups.items())]


def _payload(results: list[dict[str, Any]], *, evidence_path: Path, is_candidate_mode: bool, product_id_filter: str | None, version_filter: str | None, records_index: dict[tuple[str, str, str], dict[str, Any]], write_mode_active: bool) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "mode": "write_back" if write_mode_active else ("dry_run_candidate_staging" if is_candidate_mode else "dry_run_production_evidence"),
        "write_mode_active": write_mode_active,
        "evidence_source": str(evidence_path.relative_to(ROOT) if evidence_path.is_relative_to(ROOT) else evidence_path),
        "product_id_filter": product_id_filter,
        "version_filter": version_filter,
        "generated_records_indexed": len(records_index),
        "aggregate_groups_evaluated": len(results),
        "groups_would_write": sum(1 for r in results if r["would_write"]),
        "groups_write_blocked": sum(1 for r in results if not r["would_write"]),
        "total_included_candidates": sum(r["included_candidate_count"] for r in results),
        "total_excluded_candidates": sum(r["excluded_candidate_count"] for r in results),
        "results": results,
    }


def _write_json(payload: dict[str, Any], output: str | None) -> None:
    # The report is printed into public workflow logs (every workflow step runs this without
    # --output), so it carries row ids, URLs, counts and gate results but never a report's stored
    # title or excerpt (G66, lib.log_redaction). The in-memory payload keeps them: the record write
    # path reads `proposed_fields_if_written` from it, not from this text.
    json_text = json.dumps(log_safe(payload), indent=2, ensure_ascii=False) + "\n"
    if output:
        out_path = Path(output)
        if not out_path.is_absolute():
            out_path = Path.cwd() / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_text, encoding="utf-8")
        print(f"Output written to: {out_path}")
    else:
        print(json_text)


PUBLIC_INTERNAL_TERMS = (
    "consensus_evidence.yml",
    "deterministically accepted",
    "source-backed",
    "source_weight",
    "promoted evidence rows",
    "promoted rows",
    "write-back",
    "writeback",
    "verified reports set",
    "not broad consensus",
    "low-confidence",
    "low confidence",
    "broad consensus",
    "yaml",
    "collector",
    "candidate rows",
)


def _contains_internal_public_term(value: Any) -> bool:
    text = str(value or "").lower()
    return any(term.lower() in text for term in PUBLIC_INTERNAL_TERMS)


def _sanitize_status_events(events: Any) -> list[dict[str, Any]]:
    if not isinstance(events, list):
        return []
    sanitized: list[dict[str, Any]] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        clean_event = dict(event)
        label = str(clean_event.get("label") or "").lower()
        note = str(clean_event.get("note") or "").lower()
        dirty_label = _contains_internal_public_term(clean_event.get("label"))
        dirty_note = (
            _contains_internal_public_term(clean_event.get("note"))
            or "evidence state" in note
        )
        if dirty_label:
            if "insufficient" in label:
                clean_event["label"] = "Insufficient data"
            elif "report" in label or "verified" in label:
                clean_event["label"] = "User reports found"
            else:
                clean_event["label"] = "Record updated"
        if dirty_note:
            if "insufficient" in label:
                clean_event["note"] = "Record status updated after the latest source check."
            elif "report" in label or "verified" in label:
                clean_event["note"] = "User report count updated after the latest evidence pass."
            else:
                clean_event["note"] = "Record status updated after the latest evidence pass."
        sanitized.append(clean_event)
    return sanitized


def _status_events_need_sanitization(events: Any) -> bool:
    if not isinstance(events, list):
        return False
    return _sanitize_status_events(events) != events


RECORD_SUBSTANTIVE_COMPARE_IGNORED = {"record_last_updated", "status_events_append"}
STATUS_EVENT_SUBSTANTIVE_COMPARE_IGNORED = {"at", "timestamp", "captured_at", "updated_at"}


def _substantive_changes(data: dict[str, Any], fields: dict[str, Any]) -> list[str]:
    return [key for key, value in fields.items()
            if key not in RECORD_SUBSTANTIVE_COMPARE_IGNORED and data.get(key) != value]


def _has_substantive_record_change(data: dict[str, Any], fields: dict[str, Any]) -> bool:
    return bool(_substantive_changes(data, fields))


def _status_event_signature(event: Any) -> dict[str, Any] | None:
    if not isinstance(event, dict):
        return None
    sanitized = _sanitize_status_events([event])
    if not sanitized:
        return None
    signature: dict[str, Any] = {}
    for key, value in sanitized[0].items():
        if key in STATUS_EVENT_SUBSTANTIVE_COMPARE_IGNORED:
            continue
        if isinstance(value, str):
            signature[key] = re.sub(r"\s+", " ", value).strip().lower()
        else:
            signature[key] = value
    return signature


def _latest_status_event_equivalent(events: Any, proposed_event: Any) -> bool:
    sanitized_events = _sanitize_status_events(events)
    if not sanitized_events:
        return False
    proposed_signature = _status_event_signature(proposed_event)
    if proposed_signature is None:
        return False
    return _status_event_signature(sanitized_events[-1]) == proposed_signature


def _record_write_plan(data: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    fields_to_write = dict(fields)
    status_event = fields_to_write.get("status_events_append")
    status_event_requested = status_event is not None
    changes = _substantive_changes(data, fields)
    substantive_change = bool(changes)
    # A promotion or revocation is not news about the patch: no report was added or withdrawn, and
    # the event's "User reports found / count updated to N" would repeat what the page already says
    # every time monitoring flips. So a change confined to the four maturity axes is written without
    # an event.
    maturity_only = substantive_change and set(changes) <= set(maturity.AXES)
    latest_event_equivalent = (
        _latest_status_event_equivalent(data.get("status_events"), status_event)
        if status_event_requested
        else False
    )

    status_event_would_apply = False
    status_event_reason = "not_requested"
    if status_event_requested:
        status_event_would_apply = substantive_change and not maturity_only and not latest_event_equivalent
        if not substantive_change:
            status_event_reason = "skipped_no_substantive_record_change"
        elif maturity_only:
            status_event_reason = "skipped_maturity_only_change"
        elif latest_event_equivalent:
            status_event_reason = "skipped_latest_status_event_equivalent"
        else:
            status_event_reason = "applied_substantive_record_change"
        if not status_event_would_apply:
            fields_to_write.pop("status_events_append", None)

    if not substantive_change:
        if _status_events_need_sanitization(data.get("status_events")):
            fields_to_write = {"status_events": _sanitize_status_events(data.get("status_events"))}
        else:
            fields_to_write = {}

    return {
        "fields": fields_to_write,
        "substantive_record_change": substantive_change,
        "status_events_append": {
            "requested": status_event_requested,
            "would_apply": status_event_would_apply,
            "reason": status_event_reason,
            "latest_existing_event_equivalent": latest_event_equivalent,
        },
    }


def _fields_for_record_write(data: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    return _record_write_plan(data, fields)["fields"]


def _public_write_plan(data: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    plan = _record_write_plan(data, fields)
    return {
        "fields_that_would_write": _fields_written_labels(plan["fields"]),
        "substantive_record_change": plan["substantive_record_change"],
        "status_events_append": plan["status_events_append"],
    }


def _fields_written_labels(fields: dict[str, Any]) -> list[str]:
    labels = sorted(k for k in fields.keys() if k != "status_events_append")
    if "status_events_append" in fields:
        labels.append("status_events")
    return labels


def _is_earlier_iso(candidate: Any, existing: Any) -> bool:
    """True when `candidate` is a strictly older timestamp than `existing`.

    evidence_last_checked answers "how fresh is this patch's evidence", and audit_consensus_evidence
    gates on it (stale_/missing_evidence_last_checked) as a --validate command. It is derived from
    max(captured_at) over the collector's INCLUDED rows, so a gate change that newly excludes the
    newest run -- a Windows KB rollover, say -- could hand back an older maximum. Freshness must only
    ever advance; an unparseable value on either side is left to the normal write path."""
    def _utc(value: Any) -> datetime | None:
        text = str(value or "").strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None
                else dt.astimezone(timezone.utc))

    a, b = _utc(candidate), _utc(existing)
    return a is not None and b is not None and a < b


def apply_collector_record_fields(record_path: Path, fields: dict[str, Any]) -> dict[str, Any]:
    """The ONLY sanctioned record write for an in-collector writeback.

    Filters `fields` through COLLECTOR_WRITABLE_FIELDS once, then applies the remainder through the
    normal write plan, so a collector cannot publish a claim it does not yet have the authority to
    make. Collectors must call this rather than _apply_record_fields directly -- that is what makes
    the boundary a boundary. Returns the same shape as _apply_record_fields, so
    ``bool(result["write_plan"]["fields"])`` still reports truthfully whether bytes changed.

    PROVENANCE: an owned field whose proposed value is empty is dropped when the record already
    holds a meaningful one. `_latest_captured_at([])` returns "" when a collector's gates exclude
    every row, and premiere/davinci/obs do not gate their writeback on a non-empty accepted list --
    so without this an unlucky run could blank the one field the collector is trusted with. Preserve
    rather than destructively blank; a later stage with the full population can still set it.

    ONE CARVE-OUT, deliberate: when nothing owned changed, `_record_write_plan` may still redact
    banned internal terms out of the record's EXISTING `status_events` (see its non-substantive
    branch). That is a doctrine-protective redaction of content already published, never an append
    and never a new count -- `status_events_append` is filtered out here like any other unowned key.
    """
    owned = collector_owned_fields(fields)
    current = _load_front_matter(record_path)
    kept: dict[str, Any] = {}
    for key, value in owned.items():
        existing = current.get(key)
        if _is_blank_value(value) and not _is_blank_value(existing):
            continue                                  # never blank a meaningful value
        if key == "evidence_last_checked" and _is_earlier_iso(value, existing):
            continue                                  # freshness only ever advances
        kept[key] = value
    return _apply_record_fields(record_path, kept)


def _apply_record_fields(record_path: Path, fields: dict[str, Any]) -> dict[str, Any]:
    data, body = _load_front_matter_and_body(record_path)
    before = deepcopy(data)
    illegal = sorted(k for k in fields if k in PROTECTED_FIELDS and k not in CONSENSUS_COHERENCE_FIELDS)
    if illegal:
        raise RuntimeError(f"Refusing to overwrite protected fields: {illegal}")
    write_plan = _record_write_plan(data, fields)
    fields_to_apply = write_plan["fields"]
    if not fields_to_apply:
        return {"before": before, "after": data, "write_plan": write_plan}
    for key, value in fields_to_apply.items():
        if key == "status_events_append":
            events = _sanitize_status_events(data.get("status_events"))
            events.append(value)
            data["status_events"] = events
        elif key in WRITEABLE_FIELDS:
            data[key] = value
        else:
            raise RuntimeError(f"Refusing to write unapproved field: {key}")
    _write_front_matter_and_body(record_path, data, body)
    return {"before": before, "after": data, "write_plan": write_plan}


def _written_transition(result: dict[str, Any], fields_written: dict[str, Any]) -> dict[str, Any] | None:
    """The result's maturity transition, only when this write actually carried the axes."""
    move = result.get("maturity_transition")
    return move if move and any(axis in fields_written for axis in maturity.AXES) else None


def _print_transitions(payload: dict[str, Any]) -> None:
    """One stderr line per maturity transition this run WROTE (or, in a dry run, would write).
    Stderr, because stdout may be the JSON payload a caller parses."""
    if payload.get("write_mode_active"):
        written = [*(payload.get("write_all_results") or []),
                   *([payload["write_result"]] if payload.get("write_result") else [])]
        moves = [(item.get("record_path"), item.get("maturity_transition"), "") for item in written]
    else:
        moves = [(item.get("matched_generated_record_path"), item.get("maturity_transition"),
                  " (dry run)") for item in payload.get("results") or [] if item.get("would_write")]
    for path, move, suffix in moves:
        if move:
            why = ", ".join(move.get("reasons") or []) or "certified"
            print(f"[apply_consensus_to_records] maturity {path}: {move['before']} -> "
                  f"{move['after']} ({why}){suffix}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Consensus-to-generated-record dry-run/write-back updater.")
    parser.add_argument("--dry-run", action="store_true", default=False, help="Show proposed changes without writing.")
    parser.add_argument("--write", action="store_true", default=False, help="Write matching generated record after all safety gates pass.")
    parser.add_argument("--write-all", action="store_true", default=False, help="Reconcile all matching generated records after all safety gates pass.")
    parser.add_argument("--confirm-write", action="store_true", default=False, help="Required with --write or --write-all.")
    parser.add_argument("--product-id", default=None, help="Filter to a single product_id.")
    parser.add_argument("--update-version", default=None, help="Required with --write. Exact generated record update_version.")
    parser.add_argument("--candidate-file", default=None, help="Candidate staging file instead of production evidence.")
    parser.add_argument("--output", default=None, help="Path to write JSON output.")
    parser.add_argument("--version-filter", default=None, help="Dry-run filter to a specific update_version string.")
    args = parser.parse_args(argv)
    run_started = datetime.now(timezone.utc)

    if args.write and args.write_all:
        print("ERROR: Choose either --write or --write-all, not both.", file=sys.stderr)
        return 2

    write_requested = bool(args.write or args.write_all)

    if write_requested:
        if not args.confirm_write:
            print("ERROR: Write mode requires --confirm-write.", file=sys.stderr)
            return 2
        if args.candidate_file:
            print("ERROR: Write mode cannot use --candidate-file. Promote rows to production evidence first.", file=sys.stderr)
            return 2

    # An explicitly supplied but EMPTY --product-id must never mean "every product". The filter is
    # applied as `if product_id_filter:` (run_dry_run), so an empty string is falsy and silently
    # widens the run to the whole corpus -- measured: `--product-id ""` with --write-all rewrites 8
    # records across 4 products, byte-identical to passing no scope at all, while a MISSPELLED id
    # correctly writes nothing. A caller that meant to scope and expanded a variable to nothing would
    # get the unscoped blast radius and no error. Identity is uncertain here, so fail closed.
    if args.product_id is not None and not str(args.product_id).strip():
        print("ERROR: --product-id was supplied but is empty. Give a product id, or omit the flag "
              "entirely to act on every product.", file=sys.stderr)
        return 2

    if args.write:
        if not args.product_id:
            print("ERROR: --write requires --product-id.", file=sys.stderr)
            return 2
        if not args.update_version:
            print("ERROR: --write requires --update-version.", file=sys.stderr)
            return 2

    if args.candidate_file:
        evidence_path = Path(args.candidate_file)
        if not evidence_path.is_absolute():
            evidence_path = Path.cwd() / evidence_path
        is_candidate_mode = True
    else:
        evidence_path = DEFAULT_EVIDENCE_PATH
        is_candidate_mode = False

    if not evidence_path.exists():
        print(f"ERROR: Evidence file not found: {evidence_path}", file=sys.stderr)
        return 1
    production_rows: list[dict[str, Any]] | None = None
    if not is_candidate_mode:
        # The accepted-evidence store must be well formed before ANY record is touched: a key-less
        # or wrongly typed store used to read as an empty population and demote every record.
        try:
            production_rows = load_evidence_store(evidence_path)
        except EvidenceStoreError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    records_index, record_fronts = _scan_generated_records()
    # This run's live context, PRODUCTION evidence only. Eligibility needs the WHOLE counted
    # population -- exclusivity is judged against every product, not the one this run is scoped to
    # -- plus the telemetry and config beside the store, all read once at one instant. Without it
    # this writer would propose the non-live tuple for a certified identity and undo, every cycle,
    # the promotion reconciliation just made.
    live_context = None
    if production_rows is not None:
        live_context = live_eligibility.load_run_context(
            evidence_path.parent.parent, now=run_started).bind_evidence(
                production_rows, record_fronts)
        if live_context.unavailable:
            print(f"::warning::live eligibility unavailable, so no record is written live this run: "
                  f"{live_context.unavailable}", file=sys.stderr)
    results = run_dry_run(evidence_path=evidence_path, product_id_filter=args.product_id, is_candidate_mode=is_candidate_mode, records_index=records_index, write_requested=write_requested, rows=production_rows, live_context=live_context)

    version_filter = args.update_version if args.update_version else args.version_filter
    if version_filter:
        results = [r for r in results if r["update_version"] == version_filter]

    payload = _payload(results, evidence_path=evidence_path, is_candidate_mode=is_candidate_mode, product_id_filter=args.product_id, version_filter=version_filter, records_index=records_index, write_mode_active=write_requested)

    if args.write:
        if len(results) != 1:
            payload["write_result"] = {"success": False, "reason": f"Expected exactly one group to write; found {len(results)}."}
            _write_json(payload, args.output)
            return 2
        result = results[0]
        if not result["would_write"]:
            payload["write_result"] = {"success": False, "reason": result.get("write_blocked_reason")}
            _write_json(payload, args.output)
            return 2
        record_rel = result.get("matched_generated_record_path")
        if not record_rel:
            payload["write_result"] = {"success": False, "reason": "No matching generated record path."}
            _write_json(payload, args.output)
            return 2
        record_path = ROOT / record_rel
        current_data = _load_front_matter(record_path)
        fields_to_write = _fields_for_record_write(current_data, result["proposed_fields_if_written"])
        effective_write_plan = _public_write_plan(current_data, result["proposed_fields_if_written"])
        if not fields_to_write:
            payload["write_result"] = {
                "success": True,
                "record_path": str(record_path.relative_to(ROOT)),
                "skipped": True,
                "reason": "Already current.",
                "fields_written": [],
                "pre_write_report_count": current_data.get("update_report_count"),
                "post_write_report_count": current_data.get("update_report_count"),
                "pre_write_evidence_state": current_data.get("evidence_state"),
                "post_write_evidence_state": current_data.get("evidence_state"),
                "effective_write_plan": effective_write_plan,
            }
            _write_json(payload, args.output)
            print(
                f"[apply_consensus_to_records] {payload['mode']}: {len(results)} group(s); "
                f"{payload['groups_would_write']} would write; {payload['groups_write_blocked']} blocked; "
                f"{payload['total_included_candidates']} included; {payload['total_excluded_candidates']} excluded.",
                file=sys.stderr,
            )
            return 0
        snapshot = _apply_record_fields(record_path, fields_to_write)
        payload["write_result"] = {
            "success": True,
            "record_path": str(record_path.relative_to(ROOT)),
            "skipped": False,
            "fields_written": _fields_written_labels(fields_to_write),
            "pre_write_report_count": snapshot["before"].get("update_report_count"),
            "post_write_report_count": snapshot["after"].get("update_report_count"),
            "pre_write_evidence_state": snapshot["before"].get("evidence_state"),
            "post_write_evidence_state": snapshot["after"].get("evidence_state"),
            "effective_write_plan": effective_write_plan,
            "maturity_transition": _written_transition(result, fields_to_write),
        }

    if args.write_all:
        write_results: list[dict[str, Any]] = []
        for result in results:
            record_rel = result.get("matched_generated_record_path")
            if int(result.get("confirmed_patch_specific_report_count") or 0) <= 0:
                write_results.append({
                    "success": True,
                    "record_path": record_rel,
                    "product_id": result["product_id"],
                    "update_version": result["update_version"],
                    "skipped": True,
                    "reason": "No counted user reports for this group.",
                })
                continue
            if not result["would_write"]:
                write_results.append({
                    "success": False,
                    "record_path": record_rel,
                    "product_id": result["product_id"],
                    "update_version": result["update_version"],
                    "skipped": True,
                    "reason": result.get("write_blocked_reason"),
                })
                continue
            if not record_rel:
                write_results.append({
                    "success": False,
                    "record_path": None,
                    "product_id": result["product_id"],
                    "update_version": result["update_version"],
                    "skipped": True,
                    "reason": "No matching generated record path.",
                })
                continue
            record_path = ROOT / record_rel
            current_data = _load_front_matter(record_path)
            fields_to_write = _fields_for_record_write(current_data, result["proposed_fields_if_written"])
            if not fields_to_write:
                write_results.append({
                    "success": True,
                    "record_path": record_rel,
                    "product_id": result["product_id"],
                    "update_version": result["update_version"],
                    "skipped": True,
                    "reason": "Already current.",
                })
                continue
            snapshot = _apply_record_fields(record_path, fields_to_write)
            write_results.append({
                "success": True,
                "record_path": str(record_path.relative_to(ROOT)),
                "product_id": result["product_id"],
                "update_version": result["update_version"],
                "skipped": False,
                "fields_written": _fields_written_labels(fields_to_write),
                "pre_write_report_count": snapshot["before"].get("update_report_count"),
                "post_write_report_count": snapshot["after"].get("update_report_count"),
                "maturity_transition": _written_transition(result, fields_to_write),
            })
        payload["write_all_results"] = write_results
        payload["records_written"] = sum(1 for item in write_results if item.get("success") and not item.get("skipped"))
        payload["records_skipped"] = sum(1 for item in write_results if item.get("skipped"))

    _write_json(payload, args.output)
    print(
        f"[apply_consensus_to_records] {payload['mode']}: {len(results)} group(s); "
        f"{payload['groups_would_write']} would write; {payload['groups_write_blocked']} blocked; "
        f"{payload['total_included_candidates']} included; {payload['total_excluded_candidates']} excluded.",
        file=sys.stderr,
    )
    _print_transitions(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
