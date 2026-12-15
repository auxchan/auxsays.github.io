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
from patch_collectors import base as collector_base  # noqa: E402
from lib.collector_txn import CollectorTransaction, UnexpectedMutation, GitUnavailable  # noqa: E402
from lib.acquisition_methods import RUNNER_HEALTH_METHODS  # noqa: E402
from lib import rejection_ledger  # noqa: E402
from lib import collector_ownership as ownership  # noqa: E402
from lib import source_off_switch as source_switch  # noqa: E402
from lib import lockbox_capture  # noqa: E402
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
    if kind == "LockboxError":
        # The product's encrypted code could not be loaded. The code comes from the loader's fixed
        # vocabulary; anything else (never expected) is reported as unspecified, never as text.
        code = getattr(exc, "code", None)
        return f"{LOCKBOX_UNAVAILABLE}:{code if code in _lockbox_codes() else 'unspecified'}"
    if kind == "DisclosureHold":
        return DISCLOSURE_HOLD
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


# --- Encrypted product code ----------------------------------------------------
# A product's collector may need modules that ship encrypted (lib/lockbox.py). The loader is imported by
# `lib` only when a trust file or an encrypted bundle exists, and installs itself only when something is
# locked, so with nothing locked every helper below does nothing and every run is exactly as before.
#
# When a product's locked code cannot be loaded (no key, a wrong key, a damaged or outdated bundle, code
# that fails at import), that product alone fails, before it makes a request: its transaction rolls
# back, so its evidence, records and pages are untouched. It is reported as
# `lockbox_unavailable:<code>`, with an ::error annotation and a summary line, and named in the
# `lockbox_unavailable` step output, which the workflow's last step turns into a failed run AFTER the
# healthy products have been written back and deployed. Its method health gets one fresh `broken` row
# per patch under a method of its own (`locked_code_load`), so the product reads as not collected rather
# than as fresh from rows its last good run left behind. Those rows are removed once its code loads.
LOCKBOX_UNAVAILABLE = "lockbox_unavailable"
LOCKED_CODE_METHOD = "locked_code_load"
if LOCKED_CODE_METHOD not in RUNNER_HEALTH_METHODS:  # the validator accepts only the registry's runner ids
    raise RuntimeError("locked-code health method is not a registered runner method")
LOCKED_CODE_NOTE = ("Not collected: this product's code could not be loaded for this run, so none of its "
                    "sources was checked.")


def _lockbox():
    """The loader, when `lib` imported it (a trust file or a bundle exists); otherwise None."""
    return sys.modules.get("lib.lockbox")


def _lockbox_codes() -> frozenset[str]:
    return getattr(_lockbox(), "CODES", frozenset())


def _lockbox_mark() -> int:
    lockbox = _lockbox()
    return lockbox.raised_count() if lockbox is not None else 0


def _lockbox_preflight(product_id: str) -> None:
    """Load the product's locked modules before its collector is imported or makes a request."""
    lockbox = _lockbox()
    if lockbox is not None:
        lockbox.load_product(product_id)


def _lockbox_reason_since(mark: int) -> str | None:
    """`lockbox_unavailable:<code>` for the first LockboxError raised since ``mark``, or None."""
    lockbox = _lockbox()
    code = lockbox.raised_since(mark) if lockbox is not None else None
    if code is None:
        return None
    return f"{LOCKBOX_UNAVAILABLE}:{code if code in _lockbox_codes() else 'unspecified'}"


def _lockbox_recheck(mark: int) -> None:
    """Fail the product if its run raised a LockboxError that something inside it caught: its locked
    code did not run, whatever the collector returned."""
    lockbox = _lockbox()
    code = lockbox.raised_since(mark) if lockbox is not None else None
    if code is not None:
        raise lockbox.LockboxError(code)


# --- Readable locked code in a product's output ------------------------------------
# Once a module is locked, nothing a collector writes or prints may carry it in readable form. Before a
# product's transaction commits, what it added to its write surface, and the method-health rows, the
# rejection-ledger rows and the payload part it returned (written or printed after the loop), are
# scanned against fingerprints of the locked modules, built in memory from their decrypted source
# (lib/lockbox_disclosure.py). A hit is reported as where only (a path, or the run log) and counted;
# never which fingerprints or how many. It is report-only unless the trust file lists the
# module in `disclosure_blocking`: then the product is rolled back as `disclosure_hold`, exactly like a
# product whose code could not load (records byte-identical, a not-collected health row), named in the
# `disclosure_hold` step output, and the workflow's last step fails the run. With nothing locked no
# finder is installed, the scanner is never imported and none of this does anything.
DISCLOSURE_HOLD = "disclosure_hold"
DISCLOSURE_NOTE = ("Not collected: this run's output for this product was held back because it may contain "
                   "readable locked code, so its evidence is unchanged.")
_DISCLOSURE: list[Any] = []  # [fingerprints or None], built once per process


class DisclosureHold(Exception):
    """A product's output matched locked code whose disclosure hits hold output. Carries no text."""


def _disclosure_fingerprints() -> Any:
    lockbox = _lockbox()
    finder = lockbox.active_finder() if lockbox is not None else None
    if finder is None:
        return None
    if not _DISCLOSURE:
        from lib import lockbox_disclosure as disclosure
        modules, _unreadable = disclosure.finder_modules(finder, SCRIPT_DIR)
        fp = None
        if modules:
            # Baseline: the checked-out commit, public already, so a module's fixed labels and lines that
            # earlier runs wrote into records are not reported again; only what this run adds is new.
            own = {"auxsays/scripts/" + m[1] for m in modules}
            fp = disclosure.Fingerprints(modules, disclosure.checkout_baseline(REPO_ROOT.resolve().parent, own),
                                         finder.disclosure_blocking(), shadow=finder.shadow - finder.locked)
        _DISCLOSURE.append(fp)
    return _DISCLOSURE[0]


def _check_disclosure(product_id: str, txn, results: list[dict[str, Any]], hits: list[str]) -> None:
    """Scan what this product added to its write surface and what it returned (health rows, the ledger
    rows built from them, the payload part printed to the log); append each hit's log line to ``hits``.
    Raises DisclosureHold when any hit belongs to a module whose hits hold output, and when the check
    itself fails while any module's hits hold output (fail closed); report-only, a failure is a warning."""
    try:
        _scan_surface(product_id, txn, results, hits)
    except DisclosureHold:
        raise
    except Exception as exc:  # noqa: BLE001 -- the type name only, never the message
        finder = _lockbox().active_finder() if _lockbox() is not None else None
        blocking = bool(finder is not None and finder.disclosure_blocking())
        print(f"::warning title=Disclosure check could not run::{product_id}: {type(exc).__name__}", flush=True)
        if blocking:
            raise DisclosureHold() from None


def _repo_rel(path: Path) -> str:
    """Repository-relative (REPO_ROOT is the site directory, one below the repository root); the file
    name alone for a path outside it."""
    try:
        return Path(path).resolve().relative_to(REPO_ROOT.resolve().parent).as_posix()
    except ValueError:
        return Path(path).name


def _scan_surface(product_id: str, txn, results: list[dict[str, Any]], hits: list[str]) -> None:
    fp = _disclosure_fingerprints()
    if fp is None:
        return
    from lib import lockbox_disclosure as disclosure
    found_at: list[tuple[str, Any]] = []
    for path in sorted(txn.declared_mutations()):
        rel = _repo_rel(path)
        if fp.excluded(rel) or not Path(path).is_file():
            continue
        after = disclosure.text_of(Path(path).read_bytes())
        if after is None:  # too large to read: the check cannot say it is clean (fails closed when blocking)
            raise RuntimeError("unreadable")
        before_bytes = txn.baseline_bytes(path)
        before = disclosure.text_of(before_bytes) if before_bytes is not None else None
        found_at.append((rel, fp.scan_file_change(rel, before, after)))
    # What the product returned reaches public files and the log after the loop: its method-health rows
    # (evidence_method_health.yml), the rejection-ledger rows built from them, and the payload part
    # printed to the run log. The checked-out commit is the baseline, as for the files above.
    rows = [row for item in results or () if isinstance(item, dict)
            for row in (item.get("method_health") or []) if isinstance(row, dict)]
    ledger_rows = rejection_ledger.rows_from_health(rows, run_id=rejection_ledger.run_id_from_env(),
                                                    run_date=rejection_ledger.today_utc())
    for where, doc in ((_repo_rel(collector_base.METHOD_HEALTH_PATH), rows),
                       (_repo_rel(rejection_ledger.LEDGER_PATH), ledger_rows),
                       ("run log", log_safe(results))):
        found_at.append((where, fp.scan_lines(disclosure.value_lines(doc))))
    hold = False
    for where, found in found_at:
        if found:
            hit = fp.hit(where, "", found)
            hold = hold or hit.blocking
            line = disclosure.report_line(hit)
            hits.append(f"{product_id}: {line}")
            print(f"::warning title=Readable locked code in collected output "
                  f"({'held back' if hit.blocking else 'report-only'})::{product_id}: {line}", flush=True)
    if hold:
        raise DisclosureHold()


def _locked_code_rows(product_id: str, reason: str, existing: list[dict[str, Any]], now: str) -> list[dict[str, Any]]:
    """One fresh `broken` row per patch this product has active method health for, in file order."""
    patches: list[tuple[str, str]] = []
    for row in existing:
        if (str(row.get("product_id") or "") != product_id or row.get("method_id") == LOCKED_CODE_METHOD
                or str(row.get("status") or "") == "disabled"):
            continue
        _pid, version, build, _method = collector_base.method_health_key(row)
        if version and (version, build) not in patches:
            patches.append((version, build))
    return [collector_base.method_health_row(
        product_id=product_id, update_version=version, target_build=build, method_id=LOCKED_CODE_METHOD,
        source_type="collection_runner", status="broken", candidates_found=0, accepted_reports=0,
        rejected_reports=0, blocked_reason=reason, last_run=now,
        notes=DISCLOSURE_NOTE if reason == DISCLOSURE_HOLD else LOCKED_CODE_NOTE)
        for version, build in patches]


def _settle_locked_code_health(unavailable: dict[str, str], collected: set[str]) -> int:
    """Write the not-collected rows of each unavailable product and remove those of each product
    collected this run. Rows changed; 0 (and the file untouched) when there is nothing to do."""
    path = collector_base.METHOD_HEALTH_PATH
    existing = collector_base.load_method_health(path)
    kept = [row for row in existing
            if not (row.get("method_id") == LOCKED_CODE_METHOD and str(row.get("product_id") or "") in collected)]
    changed = len(existing) - len(kept)
    if changed:
        collector_base.write_method_health_file(kept, path)
    now = collector_base.utc_now()
    fresh = [row for pid, reason in unavailable.items() for row in _locked_code_rows(pid, reason, kept, now)]
    if fresh:
        changed += collector_base.upsert_method_health(fresh, path)[0]
    return changed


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


def _switched_off_result(product_id: str, write: bool, switched_off: frozenset[str],
                         target_versions: set[str] | None = None) -> dict[str, Any]:
    """The result of a product whose every source is switched off: no candidates, and one fresh
    `disabled` health row per stored (patch, method) of a switched-off source -- limited, like a
    collector, to --update-version when given. A row the ownership check would refuse (a method the
    product may not report, or a patch no record has any more) is left out rather than allowed to fail
    the product; the patch set is read once, not once per row."""
    stored = collector_base.load_method_health(collector_base.METHOD_HEALTH_PATH)
    permitted = ownership.allowed_methods(product_id)
    existing = ownership._existing_patch_keys(product_id)  # noqa: SLF001 -- the check's own patch set
    rows = [row for row in source_switch.stored_off_rows(product_id, switched_off, stored)
            if row["method_id"] in permitted
            and (not target_versions or row["update_version"] in target_versions)
            and ownership._patch_resolves(product_id, row["update_version"],  # noqa: SLF001
                                          row.get("target_build") or "", existing)]
    return {
        "product_id": product_id,
        "mode": "write" if write else "dry-run",
        "switched_off": sorted(switched_off & source_switch.PRODUCT_SOURCES.get(product_id, frozenset())),
        "candidates_reviewed": 0,
        "accepted_count": 0,
        "rejected_count": 0,
        "method_health": rows,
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
    if reason == DISCLOSURE_HOLD:
        print(f"::error title=Product output held back (not collected; evidence unchanged)::{product_id}: {reason}",
              flush=True)
        return
    if reason.startswith(LOCKBOX_UNAVAILABLE + ":"):
        # An error, not a warning: this product was not collected at all, and the run will be failed
        # once the healthy products are written back. Only the product id and the code are printed.
        print(f"::error title=Product code unavailable (not collected; evidence unchanged)::{product_id}: {reason}",
              flush=True)
        return
    # GitHub Actions warning annotation: a partial run is loudly visible, never silent.
    print(f"::warning title=Collector failed (last-known-good retained)::{product_id}: {reason}", flush=True)


def _lockbox_unavailable_ids(per_collector: list[dict[str, Any]]) -> list[str]:
    return [c["product_id"] for c in per_collector
            if not c["ok"] and str(c["failure_reason"] or "").startswith(LOCKBOX_UNAVAILABLE + ":")]


def _write_github_outputs(outcome: str, writeback_eligible: bool, lockbox_unavailable: list[str] | None = None,
                          disclosure_held: list[str] | None = None) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        try:
            with open(out_path, "a", encoding="utf-8") as handle:
                handle.write(f"outcome={outcome}\n")
                handle.write(f"writeback_eligible={'true' if writeback_eligible else 'false'}\n")
                # Product ids only (the workflow's last step fails the run when this is not empty).
                handle.write(f"lockbox_unavailable={','.join(lockbox_unavailable or [])}\n")
                if disclosure_held:  # written only when a product was held back
                    handle.write(f"disclosure_hold={','.join(disclosure_held)}\n")
        except OSError:
            pass


def _write_github_summary(outcome: str, writeback_eligible: bool, per_collector: list[dict[str, Any]],
                          runtime: dict[str, Any] | None = None, disclosure_hits: list[str] | None = None) -> None:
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
            locked = _lockbox_unavailable_ids(per_collector)
            if locked:
                h.write(f"- Product code could not be loaded, so these were NOT collected (their method health "
                        f"says so; the run is marked failed after writeback): **{', '.join(locked)}**\n")
            if disclosure_hits:  # where only: product and path, never what matched or how much
                h.write(f"- Readable locked code found in collected output: **{len(disclosure_hits)}** file(s)\n")
                for line in disclosure_hits:
                    h.write(f"  - {line}\n")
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
    # PER-SOURCE OFF SWITCH (lib/source_off_switch.py). Read once, before any collector exists. With no
    # source switched off this is an empty set, the guard is None and nothing below changes behaviour.
    switched_off = source_switch.off_sources()
    for line in source_switch.notice_lines(switched_off):
        print(line, flush=True)
    transport_guard = source_switch.install_transport_guard(switched_off)
    # CAPTURE (lib/lockbox_capture.py): records Acrobat Reader's and Pro's inputs once, for the offline
    # replay step after writeback. None, with nothing touched, unless the capture directory is set.
    capture = lockbox_capture.start(os.environ, sys.modules[__name__])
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
    disclosure_hits: list[str] = []  # where readable locked code was found (product and path only)
    succeeded_any = False
    hard_abort = False  # a rollback failure leaves the tree in an unknown state -> refuse writeback
    if context.write:
        # Fingerprint the locked modules before any product runs, so a module that cannot be read here
        # is never charged to a product (each product's own check reports a failure to build them).
        try:
            _disclosure_fingerprints()
        except Exception:  # noqa: BLE001
            pass
    run_started = time.monotonic()
    for product_id in product_ids:
        # Run-level reserve: once the run collection deadline is spent, stop STARTING new collectors so
        # reconciliation / QA / consensus-audit / EMH / transactional writeback stay reachable inside the
        # workflow step. Not-yet-run collectors keep their last-known-good rows (keyed upsert, fail-soft).
        if budget.run_expired():
            rb.emit("run_budget_stop", reason="run_collection_deadline", not_started=product_id)
            break
        if capture is not None:
            capture.product_start(product_id, context, product_ids)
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
        # Its encrypted modules, if it has any, are loaded first, before its collector is imported or
        # sends a request; a LockboxError raised anywhere in its run, even one its own code caught,
        # fails it the same way.
        txn = None
        lockbox_mark = _lockbox_mark()
        try:
            surface = [EVIDENCE_PATH, GENERATED_DIR]
            surface.extend(_extra_write_surface(product_id))
            txn = CollectorTransaction(REPO_ROOT, surface, require_git=True) if context.write else None
            if txn is not None:
                txn.begin()  # raises GitUnavailable (fail closed) if git is missing / not a work tree
            _lockbox_preflight(product_id)
            if source_switch.product_fully_off(product_id, switched_off):
                # Every source this product reads is switched off: its collector is never imported
                # or built, so it cannot send a request. It still owes a fresh `disabled` row per
                # stored (patch, method); its stored evidence and records are not touched.
                results = [_switched_off_result(product_id, context.write, switched_off,
                                                context.target_versions)]
            else:
                collector = collectors[product_id]()
                results = collector.collect(context)
                source_switch.mark_switched_off_rows(results, switched_off)
            _lockbox_recheck(lockbox_mark)
            if txn is not None:
                undeclared = txn.undeclared_mutations()
                if undeclared:
                    raise UnexpectedMutation(undeclared)
                # SEMANTIC OWNERSHIP (Part D): a collector may only own its product's records,
                # evidence, and method-health; a violation rolls back the whole transaction.
                _validate_ownership(product_id, txn, results)
                _check_disclosure(product_id, txn, results, disclosure_hits)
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
            # A LockboxError raised during this product's run decides its reason even when the product
            # caught it and then failed some other way: its locked code never ran.
            failure_reason = _lockbox_reason_since(lockbox_mark) or normalize_failure_reason(exc)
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
        if capture is not None:
            capture.product_end(product_id)

    if capture is not None:
        capture.finish()
    source_switch.uninstall_transport_guard(transport_guard)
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
    lockbox_unavailable = _lockbox_unavailable_ids(per_collector)
    disclosure_held = [c["product_id"] for c in per_collector
                       if not c["ok"] and c["failure_reason"] == DISCLOSURE_HOLD]
    unavailable_reasons = {c["product_id"]: c["failure_reason"] for c in per_collector
                           if c["product_id"] in lockbox_unavailable or c["product_id"] in disclosure_held}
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

    # Method health of products whose encrypted code could not be loaded: written only when the run
    # writes anything at all (all products unavailable -> exit 1, nothing written). Not-collected rows are
    # removed only for a product that was COLLECTED this run: one whose code loaded but whose collector
    # then failed another way still collected nothing, so its rows stay until a run collects it.
    locked_code_rows_changed = 0
    collected = {c["product_id"] for c in per_collector if c["ok"]}
    # A failure here never holds back the healthy products' writeback: it is a warning, and the run is
    # failed anyway by the workflow's last step whenever a product was unavailable.
    if context.write and writeback_eligible:
        try:
            locked_code_rows_changed = _settle_locked_code_health(unavailable_reasons, collected)
        except Exception as exc:  # noqa: BLE001 -- the type name only, never the message
            print(f"::warning title=Not-collected health rows not written (writeback proceeds)::"
                  f"{type(exc).__name__}", flush=True)

    runtime = {"total_runtime_s": total_runtime_s, "attempted": attempted,
               "completed": completed, "failed": len(failed)}
    _write_github_outputs(outcome, writeback_eligible, lockbox_unavailable, disclosure_held)
    _write_github_summary(outcome, writeback_eligible, per_collector, runtime, disclosure_hits)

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
        "lockbox_unavailable": lockbox_unavailable,
        "locked_code_health_rows_changed": locked_code_rows_changed,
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
    if _DISCLOSURE and _DISCLOSURE[0] is not None:  # only when something locked was fingerprinted
        payload["disclosure_hits"] = len(disclosure_hits)
        payload["disclosure_hold"] = disclosure_held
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
