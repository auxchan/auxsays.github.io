"""One switch per forum source: the owner can stop a single source at the next run, with no code change.

WHY. AUXSAYS reads three public forums: Microsoft Learn Q&A, Adobe Community and Microsoft Tech
Community. If one of them asks us to stop, the owner must be able to stop that source alone, fast,
from the GitHub settings page, and without touching the others. Before this module the only way was
a commit to the workflow file.

THE SWITCH. One repository variable per source. The collection workflows pass ``vars.<NAME>`` into
the environment; the value ``true`` (any case, surrounding spaces ignored) switches the source OFF.
Unset, empty, ``false``, ``1``, ``yes`` or anything else leaves today's behaviour exactly as it was:
nothing in this module patches, filters or rewrites anything unless at least one source is off.

    AUXSAYS_SOURCE_OFF_MICROSOFT_LEARN_QNA   Microsoft Learn Q&A (learn.microsoft.com/answers and the
                                             Q&A search feed; the official release-notes pages on the
                                             same host are NOT this source and keep running)
    AUXSAYS_SOURCE_OFF_ADOBE_COMMUNITY       Adobe Community (community.adobe.com and the Algolia
                                             search API host its search runs on)
    AUXSAYS_SOURCE_OFF_TECH_COMMUNITY        Microsoft Tech Community (techcommunity.microsoft.com)

WHAT "OFF" DOES, in order:
  1. A product whose every forum source is off is not collected at all: its collector is never
     imported or constructed (``product_fully_off``).
  2. Inside a product that also reads other sources, the switched-off methods are not called
     (``method_source`` / ``source_off``), and their health rows are rewritten to ``disabled``
     (``mark_switched_off_rows``).
  3. A transport guard refuses, before any connection is opened, every request to a switched-off
     source that some unmapped code path might still attempt (``install_transport_guard``). This is
     the backstop that makes "no request to that host" a property of the process, not of the map.
  4. Each affected method gets a FRESH health row, status ``disabled`` (the canonical "deliberately
     switched off" state; never ``no_results``, which the monitoring ladder reads as healthy), with
     ``blocked_reason`` ``switched_off_by_owner`` and a current ``last_run``.

WHAT "OFF" NEVER DOES. It deletes, withdraws or edits no stored evidence row, record or count.
Withdrawal is a separate, later decision. Other sources keep running.

Standard library only: the runner, the orchestrator and every collector run as bare scripts.
"""
from __future__ import annotations

import http.client
import os
import re
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

LEARN_QNA = "microsoft_learn_qna"
ADOBE_COMMUNITY = "adobe_community"
TECH_COMMUNITY = "tech_community"

SWITCH_ENV = {
    LEARN_QNA: "AUXSAYS_SOURCE_OFF_MICROSOFT_LEARN_QNA",
    ADOBE_COMMUNITY: "AUXSAYS_SOURCE_OFF_ADOBE_COMMUNITY",
    TECH_COMMUNITY: "AUXSAYS_SOURCE_OFF_TECH_COMMUNITY",
}
SOURCES = tuple(SWITCH_ENV)

LABEL = {
    LEARN_QNA: "Microsoft Learn Q&A",
    ADOBE_COMMUNITY: "Adobe Community",
    TECH_COMMUNITY: "Microsoft Tech Community",
}

# The health-row source_type each source's methods write.
SOURCE_TYPE = {
    LEARN_QNA: "microsoft_learn_qna",
    ADOBE_COMMUNITY: "adobe_community_bug_report",
    TECH_COMMUNITY: "microsoft_tech_community",
}

# Every method that reads the source. A method in this map is not called while its source is off,
# and its health row becomes `disabled`. Methods that only DISCOVER a forum URL through another host
# (the Wayback recheck, Brave search) are not listed: they keep running for their other providers,
# and the transport guard refuses whatever they would send to the forum.
#
# PowerPoint's `open_web_discovery` IS listed under Learn Q&A. It is not a discover-through-another-
# host method: its first provider is Learn's own Q&A search feed, it fetches Learn question pages
# itself, and its health row is written under the Learn Q&A family (source_type
# microsoft_learn_qna). Left running with Learn off, every Learn request it made was refused by the
# guard and its row read `broken` -- a source error the owner never had -- under the Learn family.
# Its other provider, Stack Exchange, stays covered while Learn is off by PowerPoint's own
# `stack_exchange_search` primary, which reads the same Super User / Stack Overflow API.
METHODS = {
    LEARN_QNA: frozenset({
        "learn_qna_search_rss",
        "learn_qna_powerpoint_tags",
        "learn_qna_segment_context",
        "learn_qna_question_hydration",
        "learn_qna_thread_reply_harvest",
        "open_web_discovery",
    }),
    ADOBE_COMMUNITY: frozenset({
        "adobe_community_algolia_search",
        "adobe_community_search",
        "adobe_community_bug_tab_index",
        "adobe_community_known_url_recheck",
    }),
    TECH_COMMUNITY: frozenset({
        "techcommunity_windows_sitemap",
        "techcommunity_windows_site_search",
        "techcommunity_thread_hydration",
        "techcommunity_known_url_recheck",
        "tech_community_discussions",
    }),
}

# Products whose whole collection in run_patch_evidence_collection.py reads only these sources. When
# every source listed for a product is off, the runner does not construct its collector. A product
# that also reads another source (PowerPoint reads GitHub and Stack Exchange too) is not listed and
# is gated method by method instead. Adobe Premiere's other methods (Creative COW, Brave, Wayback,
# Reddit) are all switched off in its own routing today, so Adobe Community is its only live source.
PRODUCT_SOURCES = {
    "adobe-acrobat-reader": frozenset({ADOBE_COMMUNITY}),
    "adobe-acrobat-pro": frozenset({ADOBE_COMMUNITY}),
    "adobe-premiere-pro": frozenset({ADOBE_COMMUNITY}),
    "microsoft-windows-11": frozenset({LEARN_QNA, TECH_COMMUNITY}),
    "microsoft-teams": frozenset({LEARN_QNA, TECH_COMMUNITY}),
}

OFF_REASON = "switched_off_by_owner"

# Learn Q&A is a path family on a host that also serves official documentation. Only these paths are
# the forum: /answers/... (question, tag and index pages) and the Q&A search feed /api/search/rss.
_LEARN_QNA_PATH = re.compile(r"^(?:/[a-z]{2}-[a-z]{2})?/answers(?:/|$)|^/api/search/rss/?$", re.I)


def _is_true(value: object) -> bool:
    return str(value if value is not None else "").strip().lower() == "true"


def off_sources(env: dict[str, str] | None = None) -> frozenset[str]:
    """The sources switched off for this run. Only the exact value ``true`` (any case, trimmed)
    switches a source off; every other value, and an absent variable, leaves it on."""
    source = os.environ if env is None else env
    return frozenset(s for s, name in SWITCH_ENV.items() if _is_true(source.get(name)))


def source_off(source: str, env: dict[str, str] | None = None) -> bool:
    return source in off_sources(env)


def _host(hostname: str) -> str:
    return (hostname or "").rstrip(".").lower()


def _on(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def source_for(host: str, path: str = "/") -> str:
    """The forum source a request to ``host`` + ``path`` reads, or "" when it reads none of them."""
    host = _host(host)
    if not host:
        return ""
    if _on(host, "community.adobe.com") or _on(host, "algolia.net") or _on(host, "algolianet.com"):
        return ADOBE_COMMUNITY
    if _on(host, "techcommunity.microsoft.com"):
        return TECH_COMMUNITY
    if host == "learn.microsoft.com" and _LEARN_QNA_PATH.search(path or "/"):
        return LEARN_QNA
    return ""


def source_for_url(url: object) -> str:
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
        return source_for(parts.hostname or "", parts.path or "/")
    except ValueError:
        return ""


def refused_source(url: object, off: Iterable[str] | None = None) -> str:
    """The switched-off source ``url`` would read, or "" when it may be requested."""
    off = off_sources() if off is None else frozenset(off)
    src = source_for_url(url)
    return src if src and src in off else ""


def method_source(method_id: str) -> str:
    for src, methods in METHODS.items():
        if method_id in methods:
            return src
    return ""


def product_fully_off(product_id: str, off: Iterable[str]) -> bool:
    sources = PRODUCT_SOURCES.get(product_id)
    return bool(sources) and sources <= frozenset(off)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def off_note(source: str) -> str:
    return (f"{LABEL[source]} was switched off by the site owner ({SWITCH_ENV[source]}=true). "
            "No request was made to it this run. Stored reports are unchanged.")


def disabled_row(*, product_id: str, update_version: str, target_build: str = "", method_id: str,
                 source: str, last_run: str, source_type: str = "") -> dict[str, Any]:
    """A fresh health row for a method its source switch stopped. Built here, never through a
    collector's own status mapper, which reads "no candidates, no errors" as a healthy no_results."""
    from patch_collectors.base import method_health_row  # noqa: PLC0415 -- bare-script import path
    return method_health_row(
        product_id=product_id, update_version=update_version, target_build=target_build or "",
        method_id=method_id, source_type=source_type or SOURCE_TYPE[source], status="disabled",
        candidates_found=0, accepted_reports=0, rejected_reports=0, blocked_reason=OFF_REASON,
        last_run=last_run, notes=off_note(source))


def row_source(row: dict[str, Any]) -> str:
    return method_source(str(row.get("method_id") or ""))


def mark_switched_off_rows(results: list[dict[str, Any]], off: Iterable[str],
                           now: str | None = None) -> int:
    """Rewrite, in place, every health row of a switched-off method to its ``disabled`` row.
    Returns how many rows changed. A no-op when nothing is off."""
    off = frozenset(off)
    if not off:
        return 0
    now = now or utc_now()
    changed = 0
    for item in results:
        rows = item.get("method_health") if isinstance(item, dict) else None
        if not isinstance(rows, list):
            continue
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            src = row_source(row)
            if src and src in off:
                rows[index] = disabled_row(
                    product_id=str(row.get("product_id") or ""),
                    update_version=str(row.get("update_version") or ""),
                    target_build=str(row.get("target_build") or ""),
                    method_id=str(row.get("method_id") or ""), source=src, last_run=now,
                    source_type=str(row.get("source_type") or ""))
                changed += 1
    return changed


def stored_off_rows(product_id: str, off: Iterable[str], stored: list[dict[str, Any]],
                    now: str | None = None) -> list[dict[str, Any]]:
    """Fresh ``disabled`` rows for every stored (patch, method) of ``product_id`` whose method reads
    a switched-off source: the rows a product that is not collected this run still owes."""
    off = frozenset(off)
    now = now or utc_now()
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in stored:
        if not isinstance(row, dict) or str(row.get("product_id") or "") != product_id:
            continue
        src = row_source(row)
        if not src or src not in off:
            continue
        key = (str(row.get("update_version") or ""), str(row.get("target_build") or ""),
               str(row.get("method_id") or ""))
        if key in seen or not key[0]:
            continue
        seen.add(key)
        rows.append(disabled_row(product_id=product_id, update_version=key[0], target_build=key[1],
                                 method_id=key[2], source=src, last_run=now,
                                 source_type=str(row.get("source_type") or "")))
    return rows


def notice_lines(off: Iterable[str]) -> list[str]:
    """One GitHub notice per switched-off source: the log line the runbook tells the owner to find."""
    return [f"::notice title=Source switched off::{LABEL[s]} is switched off by the owner "
            f"({SWITCH_ENV[s]}); no request will be made to it this run." for s in SOURCES if s in off]


# --- transport guard -------------------------------------------------------------------------------

class SourceSwitchedOff(urllib.error.URLError):
    """A request to a switched-off source, refused before any connection was opened. An OSError (via
    URLError), so every collector's ordinary network-failure handling catches it: the run goes on."""

    def __init__(self, source: str, url: str) -> None:
        super().__init__(f"{OFF_REASON}:{source}")
        self.source = source
        self.url = url


class TransportGuard:
    def __init__(self, off: frozenset[str]) -> None:
        self.off = off
        self.refused: list[tuple[str, str]] = []
        self._saved: list[tuple[Any, str, Any]] = []

    def check(self, url: str) -> None:
        src = refused_source(url, self.off)
        if src:
            self.refused.append((src, url))
            raise SourceSwitchedOff(src, url)

    def _patch(self, owner: Any, name: str, wrapper: Callable[[Any], Any]) -> None:
        original = getattr(owner, name)
        self._saved.append((owner, name, original))
        setattr(owner, name, wrapper(original))

    def install(self) -> "TransportGuard":
        guard = self

        def putrequest(original):
            def guarded(conn, method, url, *args, **kwargs):
                target = str(url)
                if not target.lower().startswith(("http://", "https://")):
                    host = getattr(conn, "_tunnel_host", None) or conn.host
                    scheme = "https" if isinstance(conn, http.client.HTTPSConnection) else "http"
                    target = f"{scheme}://{host}{target}"
                guard.check(target)
                return original(conn, method, url, *args, **kwargs)
            return guarded

        self._patch(http.client.HTTPConnection, "putrequest", putrequest)
        try:
            from lib import http as aux_http  # noqa: PLC0415
        except Exception:  # noqa: BLE001 -- the curl fallback is optional; urllib is the guard
            aux_http = None
        if aux_http is not None:
            def curl(original):
                def guarded(url, *args, **kwargs):
                    guard.check(str(url))
                    return original(url, *args, **kwargs)
                return guarded
            self._patch(aux_http, "_curl_fetch_text", curl)
        return self

    def uninstall(self) -> None:
        while self._saved:
            owner, name, original = self._saved.pop()
            setattr(owner, name, original)


def install_transport_guard(off: Iterable[str] | None = None) -> TransportGuard | None:
    """Refuse every request to a switched-off source. Returns None, and patches nothing, when no
    source is off -- so an unset switch is byte-for-byte today's behaviour."""
    off = off_sources() if off is None else frozenset(off)
    if not off:
        return None
    return TransportGuard(off).install()


def uninstall_transport_guard(guard: TransportGuard | None) -> None:
    if guard is not None:
        guard.uninstall()
