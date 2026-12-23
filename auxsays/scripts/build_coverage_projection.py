#!/usr/bin/env python3
"""Coverage truth: what AUXSAYS actually monitors for each catalog product (AUX-102).

WHAT WAS WRONG. Putting a product in the catalog was decoupled from collecting anything for it.
`_data/patch_products.yml` carried a hand-written `coverage_state: active_watch` and
`coverage_status_label: Monitoring active` for products whose ingestion source was switched off,
and nothing checked the two against each other. Measured on main d6e691cc: 47 catalog products, 17
with an enabled official lane, 30 without, 18 of those 30 Core (NVIDIA among them), and 29 of the 30
labelled "Monitoring active" in the catalog. The company page told readers "NVIDIA is tracked by
AUXSAYS" while nothing could have produced a record for GeForce 621.14 (2026-11-04) or 621.24
(2026-11-12), and nothing reported that either. The official-update pill was already derived
(`build_monitoring_projection.py`, AUX-039); the prose around it, the catalog fields and the
community side were not.

FOUR CAPABILITIES, NOT ONE LABEL. A product can have any combination of:
  * official release detection  -- `build_monitoring_projection.derive_state`, unchanged and reused;
  * community report discovery   -- derived here from `_data/evidence_method_health.yml`;
  * patch consensus              -- per patch, owned by `lib/maturity.py` and the live projection;
  * product-level issue signals  -- a pilot for the four Elgato apps only (see
                                    docs/PRODUCT_LEVEL_SIGNALS_CONTRACT.md).
This file derives the first two per product and ONE plain-language coverage label from them. The
label describes coverage only. It is never a verdict, an evidence state or a statement about the
software.

FAIL CLOSED. "Official updates monitored" is earned only by an official lane the monitoring
projection calls `healthy`. A configured URL, a catalog entry, a product page, a queued backfill or a
green workflow run that contains other products is never monitoring. An enabled lane that is not
healthy is impaired, never current. A switched-off lane is "Not currently monitored" -- not broken,
because a source that was never monitored is not a collector that broke -- unless the reviewed
coverage debt file (`_data/coverage_debt.yml`) records a plan, in which case it is "Monitoring
planned; not active". A plan never makes anything affirmative.

GENERATED AT DEPLOY, NEVER COMMITTED. `pages.yml` runs this before `jekyll build`, like the monitoring
and live-eligibility projections, because its answer moves with the clock and with files every lane
rewrites. The output is git-ignored. Where it is absent (a local render), the layouts read "Coverage
status unknown", which `ci/verify_coverage_claims.py` refuses on a deploy build.

Run:  python auxsays/scripts/build_coverage_projection.py
      python auxsays/scripts/build_coverage_projection.py --output PATH   (write elsewhere)
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

# Run as a bare script by pages.yml: the sibling modules live beside this file.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

import build_monitoring_projection as official  # noqa: E402
from lib.acquisition_methods import is_runner_health_row  # noqa: E402
from lib.monitoring_health import DISABLED, HEALTHY_STATUSES, load_thresholds  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PRODUCTS_PATH = ROOT / "_data" / "patch_products.yml"
COMPANIES_PATH = ROOT / "_data" / "patch_companies.yml"
METHOD_HEALTH_PATH = ROOT / "_data" / "evidence_method_health.yml"
DEBT_PATH = ROOT / "_data" / "coverage_debt.yml"
EVIDENCE_PATH = ROOT / "_data" / "consensus_evidence.yml"
RECORDS_DIR = ROOT / "updates" / "generated"
CONFIG_PATH = ROOT / "_config.yml"
OUTPUT_PATH = ROOT / "_data" / "coverage_state.yml"

# The CLOSED coverage vocabulary, and the only words a page may use to describe it.
COVERAGE_LABELS = {
    "full": "Official updates monitored",
    "official_only": "Official updates monitored; community reports not monitored",
    "impaired": "Monitoring temporarily impaired",
    "planned": "Monitoring planned; not active",
    "not_monitored": "Not currently monitored",
}
COVERAGE_STATES = tuple(COVERAGE_LABELS)
# A company holds products in different states; a mixed company is described by counts.
COMPANY_STATES = COVERAGE_STATES + ("mixed",)
# What a page renders when the projection is ABSENT. Never emitted by this file, and refused on a
# deploy build by ci/verify_coverage_claims.py -- so it can only ever appear on a local render.
UNKNOWN_STATE = "unknown"
UNKNOWN_LABEL = "Coverage status unknown"
# States in which at least one capability is actually operating.
OPERATING_STATES = ("full", "official_only")

COMMUNITY_STATES = ("operating", "limited", "impaired", "absent")
COMMUNITY_LABELS = {
    "operating": "Community reports monitored",
    "limited": "Community report collection limited",
    "impaired": "Community report collection impaired",
    "absent": "Community reports not monitored",
}
# States in which at least one community method is actually collecting (K8). `limited` collects, so its
# reports are counted, but the page must not call the product's community reports "monitored".
COMMUNITY_COLLECTING = ("operating", "limited")

# K8 (2026-12-02): DaVinci read "Community reports monitored" because ONE method (Creative
# COW) reported fresh successes, while the method that produced 308 of its 318 counted reports (Reddit) and
# every other method were switched off. A working method is necessary for "monitored", not sufficient.
# `limited` names WHY with one closed code, checked in this order. Neither looks at how many reports a
# method ACCEPTED: zero accepted reports alone never makes a product limited or impaired (a quiet release is
# not a broken collector), and a product with no counted reports at all can never be limited by (b).
COMMUNITY_LIMITATIONS = {
    # (a) latest-release coverage: no working method has a health row for the product's newest release.
    "latest_release_not_checked": "no working community method has checked the newest release",
    # (b) source availability: most counted reports came from sources no working method collects.
    "main_sources_not_collected": "most counted reports came from sources that are no longer collected",
}
# Rule (a) waits this long after the newest patch record's publication date before it may limit a product.
# The community collection cycle runs every 6 hours (obs-evidence-collection.yml, `17 */6 * * *`), some
# collectors keep their own 12-hour cadence, and scheduled runs arrive hours late or are recovered by
# missed-run-recovery.yml. Two days covers several missed cycles, so a release published since the last
# community run does not flip the label until collection had a normal chance to check it.
LATEST_RELEASE_GRACE_DAYS = 2
# The bucket a counted evidence row with no `source_type` falls in. Unknown is not evidence either way: rule
# (b) leaves such rows out of both the uncollected count and the total.
UNKNOWN_SOURCE = "unknown"
# Which stored evidence `source_type` each community method can DISCOVER. Explicit, not inferred: a method
# missing here (or one that only re-checks known URLs: watchlists, archive rechecks, generic web search)
# discovers nothing for rule (b), which can only make a product LESS affirmative -- never more.
METHOD_SOURCE_TYPES = {
    "reddit_search": ("reddit_community_report",),
    "creative_cow_forum_search": ("creator_forum_report",),
    "vendor_forum_search": ("blackmagic_forum",),
    "github_issues": ("github_issue",),
    "obs_forum": ("obs_forum_thread",),
    "learn_qna_search_rss": ("microsoft_learn_qna",),
    "learn_qna_segment_context": ("microsoft_learn_qna",),
    "learn_qna_powerpoint_tags": ("microsoft_learn_qna",),
    "tech_community_discussions": ("microsoft_tech_community",),
    "techcommunity_windows_sitemap": ("microsoft_tech_community",),
    "stack_exchange_search": ("stack_exchange_question",),
    "github_officedev_issues": ("github_officedev_issue",),
    "adobe_community_algolia_search": ("adobe_community_bug_report",),
    "adobe_community_search": ("adobe_community_bug_report",),
    "adobe_community_bug_tab_index": ("adobe_community_bug_report", "adobe_community_listing_card"),
    "creativecow_forum_index": ("creativecow_forum_report",),
    "creativecow_brave_search": ("creativecow_forum_report",),
    "nvidia_forum_default_views": ("nvidia_forum_comment",),
}

# Official states that mean "switched off by configuration" (including a manual-only source, which
# derive_state reports as disabled). Everything else that is not `healthy` is a RUNTIME failure of an
# enabled lane: it changes the label and never blocks a deploy.
OFFICIAL_OFF = ("disabled", "unconfigured")

PLAN_VALUES = ("planned", "not_planned")
BLOCKING_REASONS = {
    "vendor_terms_unresolved": "the vendor's terms restrict automated access; an owner rights decision is pending",
    "source_blocks_automation": "the official source refuses automated requests from the collection runners",
    "adapter_not_built": "an official source is mapped, but no adapter for it has been built and validated",
    "no_machine_readable_source": "no official release source suitable for automated detection is mapped",
}
PRIORITIES = ("P1", "P2", "P3")


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None


def parse_instant(value: Any) -> datetime | None:
    return official.parse_instant(value)


def _count(value: Any) -> int:
    """A non-negative int from a stored count; anything unreadable is 0 (a measurement, never a claim)."""
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------------------------
# Community report discovery
# ---------------------------------------------------------------------------------------------

def community_state(rows: Iterable[Mapping[str, Any]], *, now: datetime, max_age_days: int) -> str:
    """Whether community report discovery is operating for ONE product's method-health rows.

    The newest row per method decides that method's status. `disabled` methods are switched off and
    say nothing. A product is `operating` only when at least one active method's newest row is a
    healthy status (the per-patch authority's own set: success / no_results) AND ran within the
    published freshness window (`monitoring_max_age_days`) and not in the future. Active methods with
    none of that are `impaired`; no active method at all is `absent`.

    The collection runner's own rows (RUNNER_HEALTH_METHODS) are no method: when the newest of them says
    the product's last run collected nothing (`not_collected`), the product is `impaired` whatever its
    methods' last good rows say.
    """
    rows = list(rows)
    newest = _newest_by_method(r for r in rows if not _is_runner_row(r))
    active = {m: r for m, r in newest.items()
              if str(r.get("status") or "").strip().lower() != DISABLED}
    if not active:
        return "absent"
    if not_collected(rows, now=now, max_age_days=max_age_days):
        return "impaired"
    return "operating" if working_methods(active, now=now, max_age_days=max_age_days) else "impaired"


def _is_runner_row(row: Mapping[str, Any]) -> bool:
    return is_runner_health_row(row)  # the one shared test (acquisition_methods.source_health_rows)


def not_collected(rows: Iterable[Mapping[str, Any]], *, now: datetime, max_age_days: int) -> bool:
    """True when the runner recorded, within the freshness window, that this product was not collected
    (its code could not be loaded), and no method has run for it since. The runner removes those rows
    once the product is collected again."""
    rows = list(rows)
    window = timedelta(days=max_age_days)
    marks = [at for r in rows if _is_runner_row(r)
             and str(r.get("status") or "").strip().lower() not in HEALTHY_STATUSES
             for at in [parse_instant(r.get("last_run"))] if at is not None and at <= now and now - at <= window]
    if not marks:
        return False
    newest_mark = max(marks)
    return not any(at is not None and at > newest_mark
                   for r in rows if not _is_runner_row(r) for at in [parse_instant(r.get("last_run"))])


def working_methods(newest: Mapping[str, Mapping[str, Any]], *, now: datetime, max_age_days: int) -> set[str]:
    """The methods whose newest row is a healthy status that ran within the freshness window (not ahead)."""
    window = timedelta(days=max_age_days)
    out = set()
    for method, row in newest.items():
        status = str(row.get("status") or "").strip().lower()
        at = parse_instant(row.get("last_run"))
        if status in HEALTHY_STATUSES and at is not None and at <= now and now - at <= window:
            out.add(method)
    return out


def _is_healthy_row(row: Mapping[str, Any]) -> bool:
    return str(row.get("status") or "").strip().lower() in HEALTHY_STATUSES


def _newest_by_method(rows: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """The newest row per method.

    One collector run writes one row per version with the SAME last_run, so a tie is the normal case,
    not an edge. On an exact tie a healthy row wins over an unhealthy one: the run demonstrably worked
    for that method, and which row came first in the file is array position, not chronology (one
    NVIDIA run's first row was `partial` by design while six rows of the same run were `no_results`,
    and the product read impaired). A strictly newer row still always wins, whatever its status.

    A tied `disabled` row is never displaced: switching a method off is a deliberate retirement, not
    a degraded run, so the tie-break leaves it exactly as file order decided before it existed."""
    newest: dict[str, Mapping[str, Any]] = {}
    newest_at: dict[str, datetime] = {}
    for row in rows:
        method = str(row.get("method_id") or "").strip()
        if not method:
            continue
        at = parse_instant(row.get("last_run")) or datetime.min.replace(tzinfo=timezone.utc)
        if (method not in newest or at > newest_at[method]
                or (at == newest_at[method] and _is_healthy_row(row) and not _is_healthy_row(newest[method])
                    and str(newest[method].get("status") or "").strip().lower() != DISABLED)):
            newest[method], newest_at[method] = row, at
    return newest


def _version_key(value: Any) -> str:
    """A version compared for rule (a): trimmed, case-folded, without a leading "v"."""
    text = str(value or "").strip().lower()
    return text[1:] if text.startswith("v") and text[1:2].isdigit() else text


def community_limitation(rows: list[Mapping[str, Any]], *, now: datetime, max_age_days: int,
                         latest_version: str | None, counted_by_source: Mapping[str, int],
                         latest_published: datetime | None = None) -> str | None:
    """K8: why an OPERATING product's community collection is only `limited`, or None.

    Called only for a product `community_state` calls operating. Unknown inputs never limit.
    (a) The newest release (`latest_version`, the newest patch record; None when unknown) has no row from
        any working method. Not checked while that record is younger than LATEST_RELEASE_GRACE_DAYS (from
        `latest_published`), nor when some working method's rows carry no version at all (whether it
        checked the newest release is then unknown). A working method's row counts however old it is
        within the freshness window: the method is working and has checked that release.
    (b) More than half of the product's COUNTED reports (`counted_by_source`, source_type -> count) are of
        source types no working method discovers (METHOD_SOURCE_TYPES). Rows of unknown source type
        (UNKNOWN_SOURCE) are left out of both sides. No accepted-report count is read: a working method that
        accepts nothing for the newest release leaves the product `operating`.
    """
    working = working_methods(_newest_by_method(rows), now=now, max_age_days=max_age_days)
    latest = _version_key(latest_version)
    in_grace = latest_published is not None and now - latest_published < timedelta(days=LATEST_RELEASE_GRACE_DAYS)
    working_rows = [r for r in rows if str(r.get("method_id") or "").strip() in working]
    versioned = {str(r.get("method_id") or "").strip() for r in working_rows if _version_key(r.get("update_version"))}
    if latest and not in_grace and working and versioned == working \
            and not any(_version_key(r.get("update_version")) == latest for r in working_rows):
        return "latest_release_not_checked"
    collected = {t for m in working for t in METHOD_SOURCE_TYPES.get(m, ())}
    known = {t: _count(n) for t, n in counted_by_source.items() if str(t).strip() != UNKNOWN_SOURCE}
    total = sum(known.values())
    uncollected = sum(n for t, n in known.items() if t not in collected)
    if total > 0 and uncollected * 2 > total:
        return "main_sources_not_collected"
    return None


def collection_measurement(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """Measured collection, recorded beside the label and never deciding it: summed over the product's
    method-health rows, candidates evaluated and reports accepted, plus active vs configured methods."""
    rows = [r for r in rows if not _is_runner_row(r)]  # the runner's own rows are no method
    newest = _newest_by_method(rows)
    return {
        "methods_configured": len(newest),
        "methods_active": sum(1 for r in newest.values()
                              if str(r.get("status") or "").strip().lower() != DISABLED),
        "candidates_evaluated": sum(_count(r.get("candidates_found")) for r in rows),
        "reports_accepted": sum(_count(r.get("accepted_reports")) for r in rows),
    }


# ---------------------------------------------------------------------------------------------
# The coverage label
# ---------------------------------------------------------------------------------------------

def derive_coverage(official_state: str, community: str, *, planned: bool) -> str:
    """One COVERAGE_STATES member from the official state, the community state and the plan.

    `healthy` is checked first and is the only path to an affirmative state. An official lane that is
    switched off is never "monitored" whatever else is configured; it is impaired only when community
    discovery still operates for it (partial coverage is not none). A `limited` community collects, so it
    reads like an operating one here; the community line, not this label, says it is limited (K8).
    """
    if official_state == "healthy":
        if community in COMMUNITY_COLLECTING:
            return "full"
        if community == "absent":
            return "official_only"
        return "impaired"            # community methods exist and none is working
    if official_state in OFFICIAL_OFF:
        if community in COMMUNITY_COLLECTING:
            return "impaired"
        return "planned" if planned else "not_monitored"
    # stale, blocked, unreachable, broken, unverified -- or anything this file does not recognise:
    # an enabled lane that is not working is never current.
    return "impaired"


def company_coverage(children: list[tuple[str, ...]]) -> tuple[str, str]:
    """(state, label) for a company from its products' (coverage state, official state[, community]) tuples.

    A product counts as community-monitored only when its coverage is `full` AND its community state, when
    given, is `operating` -- a `limited` product is never counted as monitored (K8)."""
    total = len(children)
    if total == 0:
        return "not_monitored", COVERAGE_LABELS["not_monitored"]
    states = [c[0] for c in children]
    if len(set(states)) == 1:
        return states[0], COVERAGE_LABELS.get(states[0], UNKNOWN_LABEL)
    official_ok = sum(1 for s in states if s in OPERATING_STATES)
    community_ok = sum(1 for c in children
                       if c[0] == "full" and (len(c) < 3 or c[2] == "operating"))
    if official_ok == total:
        return "mixed", (f"Official updates monitored; community reports monitored for "
                         f"{community_ok} of {total} products")
    if official_ok:
        return "mixed", f"Official updates monitored for {official_ok} of {total} products"
    for state in ("impaired", "planned"):
        if state in states:
            return state, COVERAGE_LABELS[state]
    return "not_monitored", COVERAGE_LABELS["not_monitored"]


# ---------------------------------------------------------------------------------------------
# The reviewed coverage debt
# ---------------------------------------------------------------------------------------------

def load_debt(path: Path = DEBT_PATH) -> list[dict]:
    """The debt entries, or [] when the file is absent. A malformed file raises ValueError."""
    if not path.exists():
        return []
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if payload is None:
        return []
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError(f"{path}: expected a mapping with an `entries` list")
    entries = payload["entries"]
    bad = [i for i, e in enumerate(entries) if not isinstance(e, dict)]
    if bad:
        raise ValueError(f"{path}: entry {bad[0]} is not a mapping")
    return entries


def debt_errors(entries: list[dict], catalog_ids: set[str]) -> list[str]:
    """Structural problems with the debt file. Each is a reason to refuse it."""
    errors = []
    seen: set[str] = set()
    for i, entry in enumerate(entries):
        pid = str(entry.get("product_id") or "").strip()
        where = f"coverage debt entry {i} ({pid or 'no product_id'})"
        if not pid:
            errors.append(f"{where}: missing product_id")
            continue
        if pid in seen:
            errors.append(f"{where}: product listed twice")
        seen.add(pid)
        if pid not in catalog_ids:
            errors.append(f"{where}: not a catalog product")
        if entry.get("remediation_priority") not in PRIORITIES:
            errors.append(f"{where}: remediation_priority must be one of {list(PRIORITIES)}")
        if entry.get("blocking_reason") not in BLOCKING_REASONS:
            errors.append(f"{where}: blocking_reason must be one of {sorted(BLOCKING_REASONS)}")
        if not str(entry.get("next_action") or "").strip():
            errors.append(f"{where}: next_action is empty")
        if entry.get("plan") not in PLAN_VALUES:
            errors.append(f"{where}: plan must be one of {list(PLAN_VALUES)}")
        if parse_instant(entry.get("review_by")) is None:
            errors.append(f"{where}: review_by must be a date")
        for j, rel in enumerate(entry.get("observed_official_releases") or []):
            if not isinstance(rel, dict) or not str(rel.get("version") or "").strip() \
                    or not str(rel.get("reference") or "").strip():
                errors.append(f"{where}: observed_official_releases[{j}] needs a version and a reference")
    return errors


# ---------------------------------------------------------------------------------------------
# Building the projection
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Inputs:
    products: list[dict]
    companies: list[dict]
    sources: list[dict]
    official_rows: list[dict]      # build_monitoring_projection.build_rows output
    method_rows: list[dict] | None  # None when the method-health file could not be read
    debt: list[dict]
    max_age_days: int
    # K8 inputs. None = unknown, which never limits a product (fail toward the existing state, never toward
    # "monitored": `limited` is only ever reachable FROM operating).
    latest_versions: dict[str, str] | None = None        # product_id -> newest patch record's version
    counted_sources: dict[str, dict[str, int]] | None = None  # product_id -> source_type -> counted rows
    latest_published: dict[str, datetime] | None = None   # product_id -> that record's publication instant


def load_inputs(*, now: datetime) -> Inputs:
    products = [p for p in (load_yaml(PRODUCTS_PATH) or []) if isinstance(p, dict)]
    companies = [c for c in (load_yaml(COMPANIES_PATH) or []) if isinstance(c, dict)]
    sources = [s for s in (load_yaml(official.SOURCES_PATH) or []) if isinstance(s, dict)]
    official_rows = official.build_rows(now=now)
    try:
        payload = load_yaml(METHOD_HEALTH_PATH) or {}
        rows = payload.get("methods") if isinstance(payload, dict) else payload
        method_rows = [r for r in rows or [] if isinstance(r, dict)]
    except Exception as exc:  # noqa: BLE001 -- unreadable telemetry fails closed, never as "absent"
        print(f"WARNING: method health unreadable, community discovery reads impaired: {exc!r}"[:300])
        method_rows = None
    thresholds = load_thresholds(CONFIG_PATH)
    latest = load_latest_releases()
    return Inputs(products, companies, sources, official_rows, method_rows, load_debt(),
                  thresholds.max_age_days,
                  None if latest is None else {pid: v for pid, (v, _at) in latest.items()},
                  load_counted_sources(),
                  None if latest is None else {pid: at for pid, (_v, at) in latest.items()})


def load_latest_versions(records_dir: Path = RECORDS_DIR) -> dict[str, str] | None:
    """product_id -> version of its newest patch record (by `update_published_at`); None if unreadable."""
    latest = load_latest_releases(records_dir)
    return None if latest is None else {pid: v for pid, (v, _at) in latest.items()}


def load_latest_releases(records_dir: Path = RECORDS_DIR) -> dict[str, tuple[str, datetime]] | None:
    """product_id -> (version, published) of its newest patch record; None if unreadable."""
    try:
        import assess_coverage  # lazy: assess_coverage imports this module
        records = assess_coverage.load_records(records_dir)
    except Exception as exc:  # noqa: BLE001 -- unknown never limits; say so
        print(f"WARNING: patch records unreadable, latest-release coverage not checked: {exc!r}"[:300])
        return None
    out = {}
    floor = datetime.min.replace(tzinfo=timezone.utc)
    for pid, recs in records.items():
        dated = [r for r in recs if r.get("published") is not None and r.get("version")]
        if dated:
            newest = max(dated, key=lambda r: (r["published"], r["version"]))
            out[pid] = (newest["version"], newest["published"])
    return out


def load_counted_sources(path: Path = EVIDENCE_PATH) -> dict[str, dict[str, int]] | None:
    """product_id -> {source_type: COUNTED evidence rows}; None when the store is unreadable."""
    try:
        payload = load_yaml(path) or {}
        rows = payload.get("evidence") if isinstance(payload, dict) else payload
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: evidence store unreadable, source availability not checked: {exc!r}"[:300])
        return None
    out: dict[str, dict[str, int]] = {}
    for row in rows or []:
        if not isinstance(row, dict) or row.get("counted") is not True:
            continue
        pid = str(row.get("product_id") or "").strip()
        kind = str(row.get("source_type") or "").strip() or UNKNOWN_SOURCE
        if pid:
            out.setdefault(pid, {})
            out[pid][kind] = out[pid].get(kind, 0) + 1
    return out


def product_id_of(product: Mapping[str, Any]) -> str:
    return str(product.get("product_id") or product.get("id") or "").strip()


def build(inputs: Inputs, *, now: datetime) -> tuple[list[dict], list[dict]]:
    """-> (product rows, company rows), both sorted, both from closed vocabularies."""
    official_by_pid = {r["product_id"]: r["state"] for r in inputs.official_rows}
    rows_by_pid: dict[str, list[dict]] = {}
    for row in inputs.method_rows or []:
        rows_by_pid.setdefault(str(row.get("product_id") or ""), []).append(row)
    planned = {str(e.get("product_id")) for e in inputs.debt if e.get("plan") == "planned"}

    product_rows = []
    children: dict[str, list[tuple[str, str]]] = {}
    for product in inputs.products:
        pid = product_id_of(product)
        if not pid:
            continue
        off = official_by_pid.get(pid, "unverified")
        limitation = None
        if inputs.method_rows is None:
            comm = "impaired"
        else:
            comm = community_state(rows_by_pid.get(pid, []), now=now,
                                   max_age_days=inputs.max_age_days)
            if comm == "operating":
                latest = (inputs.latest_versions or {}).get(pid)
                counted = (inputs.counted_sources or {}).get(pid, {})
                limitation = community_limitation(rows_by_pid.get(pid, []), now=now,
                                                  max_age_days=inputs.max_age_days,
                                                  latest_version=latest, counted_by_source=counted,
                                                  latest_published=(inputs.latest_published or {}).get(pid))
                if limitation:
                    comm = "limited"
        state = derive_coverage(off, comm, planned=pid in planned)
        if state not in COVERAGE_STATES:      # belt: derive_coverage must never do this
            state = "impaired"
        row = {"product_id": pid, "state": state, "label": COVERAGE_LABELS[state],
               "official": off, "community": comm}
        if limitation:
            row["community_limitation"] = limitation
        if inputs.method_rows is not None and rows_by_pid.get(pid):
            row["community_measured"] = collection_measurement(rows_by_pid[pid])
        product_rows.append(row)
        cid = str(product.get("company_id") or "").strip()
        if cid:
            children.setdefault(cid, []).append((state, off, comm))
    product_rows.sort(key=lambda r: r["product_id"])

    company_rows = []
    for company in inputs.companies:
        cid = str(company.get("id") or company.get("company_id") or "").strip()
        if not cid:
            continue
        kids = children.get(cid, [])
        state, label = company_coverage(kids)
        company_rows.append({"company_id": cid, "state": state, "label": label,
                             "official_monitored": sum(1 for k in kids if k[0] in OPERATING_STATES),
                             "total": len(kids)})
    company_rows.sort(key=lambda r: r["company_id"])
    return product_rows, company_rows


HEADER = (
    "# GENERATED by auxsays/scripts/build_coverage_projection.py -- do not edit by hand.\n"
    "#\n"
    "# What AUXSAYS actually monitors, per catalog product and company, derived at deploy time from\n"
    "# the ingestion sources, the recorded ingest state and the community method health. The pages\n"
    "# read their coverage labels from THIS file only. Never committed (git-ignored).\n"
)


def render(product_rows: list[dict], company_rows: list[dict]) -> str:
    body = yaml.safe_dump({"products": product_rows, "companies": company_rows},
                          sort_keys=False, allow_unicode=True, width=100)
    return HEADER + body


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    inputs = load_inputs(now=now)
    catalog = {product_id_of(p) for p in inputs.products}
    problems = debt_errors(inputs.debt, catalog)
    if problems:
        for p in problems:
            print(f"ERROR: {p}")
        return 1
    product_rows, company_rows = build(inputs, now=now)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8", newline="") as fh:
        fh.write(render(product_rows, company_rows))
    counts: dict[str, int] = {}
    for r in product_rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    print(f"Wrote {len(product_rows)} product and {len(company_rows)} company coverage rows to "
          f"{args.output} ({', '.join(f'{k} {v}' for k, v in sorted(counts.items()))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
