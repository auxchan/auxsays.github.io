#!/usr/bin/env python3
"""Run automated patch evidence collectors through one shared entry point."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from patch_collectors.base import (  # noqa: E402
    CollectorContext,
    upsert_method_health,
    ROOT as REPO_ROOT,
    EVIDENCE_PATH,
    GENERATED_DIR,
)
from lib.collector_write_surface import (  # noqa: E402
    ACROBAT_TIER2_PATH,
    ACROBAT_TIER3_PATH,
    NVIDIA_FORUM_STATE_PATH,
)
from lib.collector_txn import CollectorTransaction, UnexpectedMutation, GitUnavailable  # noqa: E402
from lib import rejection_ledger  # noqa: E402
from lib import collector_ownership as ownership  # noqa: E402
from lib.log_redaction import log_safe  # noqa: E402
from patch_collectors import runtime_budget as rb  # noqa: E402


class LazyCollector:
    """A registry entry that imports its collector module only when the runner calls it.

    The runner calls ``collectors[product_id]()`` zero-arg, inside that product's own isolation
    boundary. Importing a collector module therefore happens there too: a module that cannot be
    imported (a syntax error, a missing dependency, anything its import raises) fails ONE product,
    exactly like a collector that raises mid-collection, and every other product still runs. With
    module-level imports the same fault killed the runner before any product started.

    ``load()`` returns the collector class itself, for code that needs the class rather than an
    instance. ``args`` are passed to the class on each call (a shared collector bound per product).
    """

    __slots__ = ("module", "attr", "args")

    def __init__(self, module: str, attr: str, *args: Any) -> None:
        self.module = module
        self.attr = attr
        self.args = args

    def load(self) -> Any:
        return getattr(importlib.import_module(f"patch_collectors.{self.module}"), self.attr)

    def __call__(self) -> Any:
        return self.load()(*self.args)

    def __repr__(self) -> str:
        bound = f", {', '.join(repr(a) for a in self.args)}" if self.args else ""
        return f"LazyCollector({self.module!r}, {self.attr!r}{bound})"


def collector_class(entry: Any) -> Any:
    """The collector class behind a registry entry (a LazyCollector, or a class placed directly)."""
    return entry.load() if isinstance(entry, LazyCollector) else entry


COLLECTORS = {
    "adobe-premiere-pro": LazyCollector("adobe_premiere", "AdobePremiereCollector"),
    "obs-studio": LazyCollector("obs", "ObsCollector"),
    "blackmagic-davinci": LazyCollector("davinci", "DavinciCollector"),
}

# --- Windows Learn Q&A: default-off activation gate --------------------------
# The scheduled "Patch Evidence Collection" workflow runs this module with --write and NO
# --product-id, so it invokes every REGISTERED collector. To keep the dormant Windows Learn
# Q&A collector from ever being invoked accidentally by that hourly writeback, it is NOT part
# of the static COLLECTORS base; it is registered ONLY when an explicit enable flag is set.
# The default (flag absent) is always "not registered" -> no Windows writeback. NOTE: this flag
# IS set in production -- obs-evidence-collection.yml sets it to "true" in the env of the scheduled
# `--write` "Collect patch evidence" step, so the Windows collector IS registered on every 6-hourly
# run. (An earlier version of this comment claimed no workflow set it; that was stale, and it made
# the Windows writeback look unreachable during a reachability audit.)
WINDOWS_LEARN_QNA_PRODUCT_ID = "microsoft-windows-11"
WINDOWS_LEARN_QNA_ENABLE_ENV = "AUXSAYS_ENABLE_WINDOWS_LEARN_QNA_WRITEBACK"


def windows_learn_qna_writeback_enabled(env: dict[str, str] | None = None) -> bool:
    """Deterministic default-off gate for registering the Windows Learn Q&A collector.

    Returns True ONLY when ``AUXSAYS_ENABLE_WINDOWS_LEARN_QNA_WRITEBACK`` resolves to the
    exact canonical boolean ``true`` (case-insensitive, surrounding whitespace trimmed).
    Every other value -- absent, empty, ``false``, ``0``, ``1``, ``yes``, ``on``, or any
    other string -- returns False. Explicit true-only: this deliberately avoids the classic
    ``bool(os.getenv(...))`` pitfall where the string ``"false"`` is truthy.
    """
    source = os.environ if env is None else env
    return str(source.get(WINDOWS_LEARN_QNA_ENABLE_ENV, "")).strip().lower() == "true"


# --- Adobe Acrobat community consensus: default-off activation gate -----------
# GitHub Actions dry-runs (2026-07-18, PR #23) proved that BOTH discovery methods are
# blocked from CI for both editions and every current version: Adobe Community search
# returns an HTTP 403 CloudFront block, and Reddit returns HTTP 403/429 across every JSON
# and Atom endpoint. The activation minimum -- at least one method per product completing
# a dry-run as success or no_results from a reachable source -- is therefore NOT met. The
# shared Acrobat collector is fully implemented and tested, but registering it in the
# always-on base would make the hourly scheduled ``--write`` writeback treat Acrobat
# consensus as active while every source is blocked. So, exactly like the Windows Learn Q&A
# collector above, it is registered ONLY when an explicit enable flag is set. The default
# (flag absent) is always "not registered". NOTE: this flag IS set in production -- Acrobat
# consensus was activated once the keyless inSided/Algolia discovery method proved reachable from
# CI (PR #23), and obs-evidence-collection.yml sets it to "true" in the env of the scheduled
# `--write` step. The paragraph above records why it was originally held off, not today's state.
ACROBAT_CONSENSUS_PRODUCT_IDS = ("adobe-acrobat-reader", "adobe-acrobat-pro")
ACROBAT_CONSENSUS_ENABLE_ENV = "AUXSAYS_ENABLE_ACROBAT_CONSENSUS"


def acrobat_consensus_enabled(env: dict[str, str] | None = None) -> bool:
    """Deterministic default-off gate for registering the Acrobat consensus collectors.

    Returns True ONLY when ``AUXSAYS_ENABLE_ACROBAT_CONSENSUS`` resolves to the exact
    canonical boolean ``true`` (case-insensitive, surrounding whitespace trimmed). Every
    other value -- absent, empty, ``false``, ``0``, ``1``, ``yes``, ``on`` -- returns False.
    Explicit true-only, avoiding the ``bool(os.getenv(...))`` pitfall where ``"false"`` is
    truthy."""
    source = os.environ if env is None else env
    return str(source.get(ACROBAT_CONSENSUS_ENABLE_ENV, "")).strip().lower() == "true"


# --- PowerPoint community consensus: default-off activation gate --------------
# A default-off community-evidence PILOT. Its Learn Q&A discovery is proven CI-reachable, but
# it deliberately does NOT activate scheduled production consensus: exactly like the gates
# above, the collector is registered ONLY when the explicit enable flag resolves to the
# canonical ``true``. The evidence-collection workflow further gates this flag to a MANUAL
# dry_run dispatch, so a scheduled ``--write`` never registers or writes PowerPoint evidence.
POWERPOINT_CONSENSUS_PRODUCT_ID = "microsoft-powerpoint"
POWERPOINT_CONSENSUS_ENABLE_ENV = "AUXSAYS_ENABLE_POWERPOINT_CONSENSUS"
TEAMS_CONSENSUS_PRODUCT_ID = "microsoft-teams"
TEAMS_CONSENSUS_ENABLE_ENV = "AUXSAYS_ENABLE_TEAMS_CONSENSUS"
# ComfyUI community evidence from its own public GitHub issues. Same registration shape as Teams:
# default off here, set "true" on the scheduled --write step of obs-evidence-collection.yml.
COMFYUI_CONSENSUS_PRODUCT_ID = "comfyui"
COMFYUI_CONSENSUS_ENABLE_ENV = "AUXSAYS_ENABLE_COMFYUI_CONSENSUS"
# NVIDIA driver community evidence from the NVIDIA GeForce forum's default views. One collector
# class registered once per driver family (Game Ready, Studio), the Acrobat shape; both share one
# forum cycle per run. Default off here, set "true" on the scheduled --write step.
NVIDIA_FORUM_PRODUCT_IDS = ("nvidia-geforce-game-ready", "nvidia-studio-driver")
NVIDIA_FORUM_ENABLE_ENV = "AUXSAYS_ENABLE_NVIDIA_FORUM_CONSENSUS"


def powerpoint_consensus_enabled(env: dict[str, str] | None = None) -> bool:
    """Deterministic default-off gate for registering the PowerPoint consensus collector.

    Returns True ONLY when ``AUXSAYS_ENABLE_POWERPOINT_CONSENSUS`` resolves to the exact
    canonical boolean ``true`` (case-insensitive, surrounding whitespace trimmed). Every other
    value -- absent, empty, ``false``, ``0``, ``1``, ``yes``, ``on`` -- returns False.
    Explicit true-only, avoiding the ``bool(os.getenv(...))`` pitfall where ``"false"`` is
    truthy."""
    source = os.environ if env is None else env
    return str(source.get(POWERPOINT_CONSENSUS_ENABLE_ENV, "")).strip().lower() == "true"


ORCHESTRATED_PRODUCTS_ENV = "AUXSAYS_ORCHESTRATED_PRODUCTS"


def teams_consensus_enabled(env: dict[str, str] | None = None) -> bool:
    """Deterministic default-off gate for registering the Teams community collector.

    Explicit true-only, the same shape as the other gated collectors: every other value --
    absent, empty, "false", "0", "1", "yes", "on" -- returns False. This avoids the
    bool(os.getenv(...)) pitfall where the string "false" is truthy."""
    source = os.environ if env is None else env
    return str(source.get(TEAMS_CONSENSUS_ENABLE_ENV, "")).strip().lower() == "true"


def comfyui_consensus_enabled(env: dict[str, str] | None = None) -> bool:
    """Deterministic default-off gate for registering the ComfyUI GitHub-issues collector.

    Explicit true-only, the same shape as every other gated collector: "false", "0", "1", "yes",
    "on", empty and absent all return False."""
    source = os.environ if env is None else env
    return str(source.get(COMFYUI_CONSENSUS_ENABLE_ENV, "")).strip().lower() == "true"


def nvidia_forum_enabled(env: dict[str, str] | None = None) -> bool:
    """Deterministic default-off gate for registering the NVIDIA forum collector (both families).

    Explicit true-only, the same shape as every other gated collector."""
    source = os.environ if env is None else env
    return str(source.get(NVIDIA_FORUM_ENABLE_ENV, "")).strip().lower() == "true"


def orchestrated_products(env: dict[str, str] | None = None) -> set[str]:
    """Products whose collection is owned by the orchestration graph, not by this runner.

    Comma-separated product ids. A product listed here is removed from the collector registry so
    the legacy path physically cannot collect it -- the single-authoritative-path guarantee is
    structural, not a convention."""
    source = os.environ if env is None else env
    raw = str(source.get(ORCHESTRATED_PRODUCTS_ENV, "") or "")
    return {p.strip() for p in raw.split(",") if p.strip()}


def build_collectors(env: dict[str, str] | None = None) -> dict[str, Any]:
    """Return the runtime collector registry: the always-on base plus each default-off
    collector IFF its activation flag is explicitly enabled. This is the single place that
    decides registration, so no scheduled ``--write`` run can reach a gated collector while
    its flag is off. No collector module is imported here: every entry is a LazyCollector that
    imports its module only when the runner calls it, inside that product's isolation boundary, so
    a collector that cannot be imported costs only its own product the cycle.

    All three flags below are SET to "true" in production, in the env of the scheduled ``--write``
    step of obs-evidence-collection.yml. "Default off" describes the default, not the deployment.

    - Windows Learn Q&A: ``AUXSAYS_ENABLE_WINDOWS_LEARN_QNA_WRITEBACK`` -- registered on every
      scheduled run.
    - Adobe Acrobat (Reader + Pro) consensus: ``AUXSAYS_ENABLE_ACROBAT_CONSENSUS`` -- activated
      once the keyless inSided/Algolia discovery proved reachable from CI (PR #23); registered on
      every scheduled run.
    - Microsoft PowerPoint consensus: ``AUXSAYS_ENABLE_POWERPOINT_CONSENSUS`` -- default off, but
      SET to "true" on the scheduled ``--write`` step in production. PowerPoint is nonetheless not
      collected here: ``AUXSAYS_ORCHESTRATED_PRODUCTS`` removes it from this registry because the
      orchestration graph owns it (no double collection). The exclusion, not the flag, is what
      keeps it out."""
    collectors: dict[str, Any] = dict(COLLECTORS)
    if windows_learn_qna_writeback_enabled(env):
        collectors[WINDOWS_LEARN_QNA_PRODUCT_ID] = LazyCollector("microsoft_windows", "WindowsLearnQnaCollector")
    if acrobat_consensus_enabled(env):
        # Shared collector, registered once per edition. The runner calls
        # collectors[product_id]() zero-arg, so each entry binds its product_id; writeback
        # is keyed by (product_id, update_version), so Reader/Pro never cross-contaminate.
        for pid in ACROBAT_CONSENSUS_PRODUCT_IDS:
            collectors[pid] = LazyCollector("adobe_acrobat_community", "AdobeAcrobatCollector", pid)
    if powerpoint_consensus_enabled(env):
        collectors[POWERPOINT_CONSENSUS_PRODUCT_ID] = LazyCollector("microsoft_powerpoint", "PowerPointLearnQnaCollector")
    if teams_consensus_enabled(env):
        collectors[TEAMS_CONSENSUS_PRODUCT_ID] = LazyCollector("microsoft_teams", "TeamsCommunityCollector")
    if comfyui_consensus_enabled(env):
        collectors[COMFYUI_CONSENSUS_PRODUCT_ID] = LazyCollector("comfyui", "ComfyUICollector")
    if nvidia_forum_enabled(env):
        for pid in NVIDIA_FORUM_PRODUCT_IDS:
            collectors[pid] = LazyCollector("nvidia_forum", "NvidiaForumCollector", pid)
    # NO DOUBLE COLLECTION. A product driven by the orchestration graph is REMOVED from this
    # registry, so the legacy path cannot also collect it in the same run. Enforcing it here rather
    # than by workflow discipline means there is exactly one authoritative execution path per
    # product no matter how the runner is invoked -- including an explicit --product-id.
    for product_id in orchestrated_products(env):
        collectors.pop(product_id, None)
    return collectors


def since_from_days(days: int | None) -> str | None:
    if days is None:
        return None
    return (datetime.now(timezone.utc) - timedelta(days=max(0, days))).date().isoformat()


_PARSE_ERROR_KINDS = {
    "ScannerError", "ParserError", "ComposerError", "ReaderError", "YAMLError",
    "ConstructorError", "EmitterError", "RepresenterError",
}
_FETCH_ERROR_KINDS = {
    "HTTPError", "URLError", "TimeoutError", "ConnectionError", "ConnectionResetError",
    "ConnectionError", "socket_timeout", "IncompleteRead", "RemoteDisconnected",
}


def normalize_failure_reason(exc: Exception) -> str:
    """Map a collector exception to a NORMALIZED, safe reason for public/repository-facing output.

    Returns ``<category>:<ExceptionType>`` -- never the raw message, path, URL, header, token, or
    stack trace (Requirement: no raw exception text in public/repo-facing summaries). The category
    lets triage distinguish a bad record from a blocked/failed source without leaking specifics."""
    kind = type(exc).__name__
    low = kind.lower()
    if kind == "UnexpectedMutation":
        category = "unexpected_mutation"
    elif kind == "OwnershipViolation":
        # Surface the PUBLIC-SAFE structured rule code (e.g. ownership_violation:record_version_
        # unresolved) instead of the bare type, so a production run reveals WHICH ownership rule
        # failed without leaking the raw message/path/url. Falls back to the type if code is absent.
        return f"ownership_violation:{getattr(exc, 'code', None) or 'unspecified'}"
    elif kind == "GitUnavailable":
        category = "git_unavailable"
    elif kind in _PARSE_ERROR_KINDS or any(t in low for t in ("yaml", "scanner", "parser", "composer")):
        category = "record_parse_error"
    elif kind == "CollectorBudgetExhausted":
        category = "collector_budget_exhausted"
    elif kind in _FETCH_ERROR_KINDS or any(t in low for t in ("http", "url", "timeout", "connection", "socket")):
        category = "source_fetch_error"
    else:
        category = "collector_error"
    return f"{category}:{kind}"


def _failure_result(product_id: str, write: bool, failure_reason: str) -> dict[str, Any]:
    return {
        "product_id": product_id,
        "mode": "write" if write else "dry-run",
        "status": "collector_failed",
        "failure_reason": failure_reason,  # normalized; NO raw message/path/token/stack
        "accepted_count": 0,
        "rejected_count": 0,
        "method_health": [],
    }


def _under(path, base) -> bool:
    from pathlib import Path as _P
    try:
        _P(path).resolve().relative_to(_P(base).resolve())
        return True
    except ValueError:
        return False


def _validate_ownership(product_id: str, txn, results: list[dict[str, Any]]) -> None:
    """Semantic ownership gate (Part D): records, evidence, and method-health must all belong to
    this collector's product + declared methods, or the whole transaction is rolled back."""
    rows = [row for item in results for row in (item.get("method_health") or []) if isinstance(row, dict)]
    mutated_records = {p for p in txn.declared_mutations() if _under(p, GENERATED_DIR)}
    ownership.validate_records(product_id, GENERATED_DIR, mutated_records, txn.baseline_bytes)
    before = txn.baseline_bytes(EVIDENCE_PATH)
    after = EVIDENCE_PATH.read_text(encoding="utf-8") if EVIDENCE_PATH.exists() else None
    ownership.validate_evidence(product_id, before.decode("utf-8") if before is not None else None, after)
    ownership.validate_method_health(product_id, rows)


def _emit_github_annotation(product_id: str, reason: str) -> None:
    # GitHub Actions warning annotation: a partial run is loudly visible, never silent.
    print(f"::warning title=Collector failed (last-known-good retained)::{product_id}: {reason}", flush=True)


def _write_github_outputs(outcome: str, writeback_eligible: bool) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        try:
            with open(out_path, "a", encoding="utf-8") as handle:
                handle.write(f"outcome={outcome}\n")
                handle.write(f"writeback_eligible={'true' if writeback_eligible else 'false'}\n")
        except OSError:
            pass


def _write_github_summary(outcome: str, writeback_eligible: bool, per_collector: list[dict[str, Any]],
                          runtime: dict[str, Any] | None = None) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    icon = {"success": "✅", "partial": "⚠️", "failed": "❌"}.get(outcome, "•")
    bad = [c for c in per_collector if not c["ok"]]
    rt = runtime or {}
    try:
        with open(summary_path, "a", encoding="utf-8") as h:
            h.write(f"### {icon} Patch evidence collection: **{outcome.upper()}**\n\n")
            if rt:
                h.write(f"- Total collection runtime: **{rt.get('total_runtime_s', '?')}s**\n")
                h.write(f"- Collectors attempted / completed / failed: "
                        f"**{rt.get('attempted', '?')} / {rt.get('completed', '?')} / {rt.get('failed', '?')}**\n")
            h.write(f"- Collection completed (reached end of run): **yes**\n")
            h.write(f"- Writeback of healthy collectors recommended: "
                    f"**{'yes' if writeback_eligible else 'no (nothing succeeded)'}**\n")
            if bad:
                h.write(f"- Failed collectors (last-known-good retained, no rows overwritten): "
                        f"**{', '.join(c['product_id'] for c in bad)}**\n")
            h.write("\n| Collector | Result | Runtime (s) | Methods | Accepted | Rejected | Health rows | Reason |\n")
            h.write("|---|---|---|---|---|---|---|---|\n")
            for c in per_collector:
                res = "ok" if c["ok"] else "FAILED"
                h.write(f"| {c['product_id']} | {res} | {c.get('duration_s', '?')} | {c.get('methods_attempted', '?')} "
                        f"| {c['accepted_count']} | {c['rejected_count']} "
                        f"| {c['method_health_rows']} | {c['failure_reason'] or ''} |\n")
    except OSError:
        pass


def _extra_write_surface(product_id: str) -> list[Path]:
    """Additional files a specific collector is allowed to write, beyond evidence + records.

    Kept here beside the transaction rather than inside the collector: the surface is what
    the RUNNER promises to snapshot and restore, so it has to be declared where the
    transaction is built. The paths come from lib.collector_write_surface, never from the collector:
    declaring a product's surface must not import the product's collector.
    """
    if product_id in ("adobe-acrobat-reader", "adobe-acrobat-pro"):
        return [ACROBAT_TIER2_PATH, ACROBAT_TIER3_PATH]
    if product_id in NVIDIA_FORUM_PRODUCT_IDS:
        # The forum cycle's own state (last windows, refusal, cadence). Whichever family runs first
        # in a run writes it; both declare it so either may.
        return [NVIDIA_FORUM_STATE_PATH]
    return []


def main(argv: list[str] | None = None) -> int:
    collectors = build_collectors()
    parser = argparse.ArgumentParser(description="Run AUXSAYS patch evidence collection.")
    parser.add_argument(
        "--product-id",
        action="append",
        # Orchestrated products stay ACCEPTABLE on the CLI even though this runner will not collect
        # them: the workflow forwards a dispatch input verbatim, and moving a product to the graph
        # must not turn a previously valid invocation into an argument error. They are skipped with
        # a notice below instead.
        choices=sorted(set(collectors) | orchestrated_products()),
        help="Product to collect. May be passed more than once. Defaults to all registered collectors.",
    )
    parser.add_argument("--update-version", action="append", help="Exact update_version filter. May be passed more than once.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Fetch and report without writing evidence or records.")
    mode.add_argument("--write", action="store_true", help="Write accepted evidence and update matching generated records.")
    parser.add_argument("--since", help="Optional YYYY-MM-DD lower bound for collectors that support it.")
    parser.add_argument("--since-days", type=int, help="Optional lower bound relative to today.")
    parser.add_argument("--max-pages", type=int, default=2)
    args = parser.parse_args(argv)

    product_ids = args.product_id or sorted(collectors)
    # An EXPLICIT --product-id for a product the orchestration graph owns is not an error and is
    # certainly not a reason to collect it here anyway -- that would be the double collection the
    # exclusion exists to prevent. Drop it with a visible notice; the graph's own job collects it.
    orchestrated = orchestrated_products() & set(product_ids)
    if orchestrated:
        for product_id in sorted(orchestrated):
            print(f"::notice title=Orchestrated lane::{product_id} is collected by the "
                  f"orchestration graph, not this runner; skipping here.", flush=True)
        product_ids = [p for p in product_ids if p not in orchestrated]
    if not product_ids:
        print("[auxsays] nothing to collect in this runner (all requested products are "
              "orchestrated).", flush=True)
        return 0
    budget = rb.RuntimeBudget()
    rb.set_run_budget(budget)  # cleared after the collector loop; lets DaVinci/OBS/Windows/Premiere total-bound their body reads via bounded_read
    context = CollectorContext(
        write=bool(args.write),
        since=args.since or since_from_days(args.since_days),
        max_pages=args.max_pages,
        target_versions=set(args.update_version) if args.update_version else None,
        budget=budget,
    )

    # FAIL-SOFT: each collector is isolated. A collector that raises does NOT abort the run and does
    # NOT contribute any method-health rows -- its last-known-good rows are retained by the keyed
    # upsert (never overwritten with no_results, never inferred to have found zero reports). Only
    # successful collectors' rows are merged. Broken telemetry is emitted per exact patch/method
    # only by a collector that ran far enough to return such a row itself (identity known).
    product_results: list[dict[str, Any]] = []
    per_collector: list[dict[str, Any]] = []
    method_health: list[dict[str, Any]] = []
    succeeded_any = False
    hard_abort = False  # a rollback failure leaves the tree in an unknown state -> refuse writeback
    run_started = time.monotonic()
    for product_id in product_ids:
        # Run-level reserve: once the run collection deadline is spent, stop STARTING new collectors so
        # reconciliation / QA / consensus-audit / EMH / transactional writeback stay reachable inside the
        # workflow step. Not-yet-run collectors keep their last-known-good rows (keyed upsert, fail-soft).
        if budget.run_expired():
            rb.emit("run_budget_stop", reason="run_collection_deadline", not_started=product_id)
            break
        budget.start_collector(product_id)
        rb.emit("collector_start", product_id=product_id, remaining_run_s=round(budget.remaining_run(), 1))
        ok = True
        failure_reason: str | None = None
        collector_started = time.monotonic()
        # Per-collector transaction (write mode only): snapshot the declared mutable surface
        # (evidence + generated records) BEFORE the collector, so a collector that writes then
        # raises -- or writes outside its declared surface -- is fully rolled back and contributes
        # ZERO current-run output. Earlier successful collectors' writes are preserved (they are in
        # this collector's baseline). Exception catching alone is insufficient; this is the isolation.
        # Production write mode REQUIRES git-based mutation detection (require_git=True): if git is
        # unavailable the transaction is unsafe and the run hard-aborts -- never a silent degrade.
        # The Acrobat collector also writes its own Level-2/Level-3 context files, so those are
        # part of ITS declared surface -- otherwise the transaction correctly reads them as an
        # undeclared mutation and rolls the whole collector back, which is exactly what the
        # first production run did. Declared per product, not globally: no other collector may
        # touch them, and rollback still has to restore them byte-for-byte.
        # Everything product-specific happens INSIDE this product's try: declaring its surface,
        # building its transaction, and importing and constructing its collector (registry entries
        # import their module only when called). A fault in any of them fails this product alone.
        txn = None
        try:
            surface = [EVIDENCE_PATH, GENERATED_DIR]
            surface.extend(_extra_write_surface(product_id))
            txn = CollectorTransaction(REPO_ROOT, surface, require_git=True) if context.write else None
            if txn is not None:
                txn.begin()  # raises GitUnavailable (fail closed) if git is missing / not a work tree
            collector = collectors[product_id]()
            results = collector.collect(context)
            if txn is not None:
                undeclared = txn.undeclared_mutations()
                if undeclared:
                    raise UnexpectedMutation(undeclared)
                # SEMANTIC OWNERSHIP (Part D): a collector may only own its product's records,
                # evidence, and method-health; a violation rolls back the whole transaction.
                _validate_ownership(product_id, txn, results)
        except GitUnavailable as exc:
            ok = False
            hard_abort = True  # git-detection unavailable -> unsafe -> refuse writeback for the run
            failure_reason = normalize_failure_reason(exc)
            results = [_failure_result(product_id, context.write, failure_reason)]
            if txn is not None:
                try:
                    txn.rollback()
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001 -- isolate one collector; never crash the run
            ok = False
            failure_reason = normalize_failure_reason(exc)
            results = [_failure_result(product_id, context.write, failure_reason)]
            if type(exc).__name__ == "OwnershipViolation" and hasattr(exc, "public_reason"):
                # bounded, public-safe structured diagnostic so the exact rule/surface/target is
                # visible in logs on the next run (no path/url/token/exception text).
                print(f"[auxsays:ownership] {product_id}: {exc.public_reason()}", flush=True)
            if txn is not None:
                try:
                    txn.rollback()  # restore the surface byte-for-byte; discard ALL of this collector's writes
                except Exception as rollback_exc:  # noqa: BLE001 -- rollback itself failed -> tree state unknown
                    hard_abort = True
                    failure_reason = "rollback_failed:" + type(rollback_exc).__name__
        else:
            if txn is not None:
                txn.commit()  # collector succeeded within its surface -> keep changes as the next baseline
        collector_duration_s = round(time.monotonic() - collector_started, 1)
        rb.emit("collector_end", product_id=product_id, ok=ok, duration_s=collector_duration_s,
                failure_reason=failure_reason)
        accepted_count = sum(int(item.get("accepted_count") or 0) for item in results)
        rejected_count = sum(int(item.get("rejected_count") or 0) for item in results)
        collector_rows = [row for item in results for row in (item.get("method_health") or []) if isinstance(row, dict)]
        methods_attempted = len({str(row.get("method_id")) for row in collector_rows if row.get("method_id")})
        # Merge health rows ONLY from a collector that did not raise. A raised collector's rows are
        # discarded so its committed rows survive untouched.
        if ok:
            method_health.extend(collector_rows)
            succeeded_any = True
        else:
            _emit_github_annotation(product_id, failure_reason or "collector_error")
        per_collector.append({
            "product_id": product_id,
            "ok": ok,
            "accepted_count": accepted_count,
            "rejected_count": rejected_count,
            "method_health_rows": len(collector_rows) if ok else 0,
            "methods_attempted": methods_attempted,
            "duration_s": collector_duration_s,
            "failure_reason": failure_reason,
        })
        product_results.append({
            "product_id": product_id,
            "result_count": len(results),
            "accepted_count": accepted_count,
            "rejected_count": rejected_count,
            "results": results,
        })

    rb.set_run_budget(None)  # clear the module-global active budget (test isolation; next run sets its own)
    total_runtime_s = round(time.monotonic() - run_started, 1)
    attempted = len(per_collector)
    completed = sum(1 for c in per_collector if c["ok"])
    failed = [c["product_id"] for c in per_collector if not c["ok"]]
    if hard_abort:
        # A collector's rollback failed -> the working tree may be inconsistent. Refuse writeback
        # entirely and report failed; the transactional writeback gate is a second line of defense.
        outcome = "failed"
        writeback_eligible = False
    else:
        outcome = "success" if not failed else ("partial" if succeeded_any else "failed")
        writeback_eligible = succeeded_any  # publish healthy collectors on success OR partial

    method_health_changed = 0
    method_health_total = 0
    ledger_rows_this_run = 0
    ledger_rows_total = 0
    ledger_error = ""
    if context.write and method_health:
        method_health_changed, method_health_total, _rows = upsert_method_health(method_health)
        # One bounded ledger row per rejected candidate, derived from the SAME health rows
        # (successful, ownership-validated collectors only) and written by this same writer, in
        # write mode only. Diagnostics: nothing reads it to accept, count or publish -- so it must
        # never stop the lane. An unreadable ledger, a busy lock or a write error is a warning in
        # the run log and a note in the payload; collection results and writeback go on.
        try:
            ledger_rows_this_run, ledger_rows_total = rejection_ledger.record_run(method_health)
        except Exception as exc:  # noqa: BLE001 - fail-soft by design (diagnostics only)
            ledger_error = f"{type(exc).__name__}: {exc}".replace("\n", " ")[:300]
            print(f"::warning title=Rejection ledger not written (collection and writeback proceed)::"
                  f"{ledger_error}", flush=True)

    runtime = {"total_runtime_s": total_runtime_s, "attempted": attempted,
               "completed": completed, "failed": len(failed)}
    _write_github_outputs(outcome, writeback_eligible)
    _write_github_summary(outcome, writeback_eligible, per_collector, runtime)

    payload = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "mode": "write" if context.write else "dry-run",
        "outcome": outcome,
        "writeback_eligible": writeback_eligible,
        "total_runtime_s": total_runtime_s,
        "collectors_attempted": attempted,
        "collectors_completed": completed,
        "collectors_failed": len(failed),
        "failed_collectors": failed,
        "since": context.since,
        "max_pages": context.max_pages,
        "product_ids": product_ids,
        "target_versions": sorted(context.target_versions) if context.target_versions else None,
        "collectors": per_collector,
        "products": product_results,
        "accepted_count": sum(item["accepted_count"] for item in product_results),
        "rejected_count": sum(item["rejected_count"] for item in product_results),
        "method_health_rows": len(method_health),
        "method_health_rows_changed": method_health_changed,
        "method_health_rows_total": method_health_total,
        "rejection_ledger_rows_this_run": ledger_rows_this_run,
        "rejection_ledger_rows_total": ledger_rows_total,
        "rejection_ledger_error": ledger_error,
    }
    # Printed into the public run log. Each collector returns its own free-form result dicts, so a
    # stored report title or excerpt riding along in one is removed here, at the one place they are
    # all printed (G66, lib.log_redaction). None carries one today; this keeps it that way.
    print(json.dumps(log_safe(payload), indent=2, ensure_ascii=False))
    # Exit 0 for success AND partial (so healthy collectors publish); non-zero ONLY for a total
    # failure (nothing succeeded -> nothing safe to write). This is NOT "merely forcing exit 0":
    # a partial is emitted as outcome=partial + ::warning:: annotations + a job-summary table.
    return 0 if writeback_eligible else 1


if __name__ == "__main__":
    raise SystemExit(main())
