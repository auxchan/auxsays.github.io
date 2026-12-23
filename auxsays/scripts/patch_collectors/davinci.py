"""DaVinci Resolve production evidence collector.

Phase A supports unattended collection from source-specific public report URLs
that can be fetched and checked deterministically. Ambiguous candidates remain
rejected; accepted rows are written only after exact-version/date/report gates.
"""
from __future__ import annotations
from . import runtime_budget as rb

import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from datetime import datetime, timezone
from typing import Any

from lib import evidence_classification as ec
from lib.reddit_access_policy import (
    POLICY_NOTE as REDDIT_POLICY_NOTE,
    POLICY_REASON as REDDIT_POLICY_REASON,
    reddit_access_authorized,
    require_reddit_access,
)
from lib.davinci_release_line import (
    REASON_POINT_RELEASE_NAMED, stated_point_releases, versions_on_disk,
)
from lib.normalize_davinci_version import normalize_davinci_version
from lib import acquisition_methods as _registry
from lib import method_routing as _routing
from lib.rejection_ledger import attach_rejections

from .base import (
    GENERATED_DIR,
    EVIDENCE_PATH,
    METHOD_HEALTH_PATH,
    load_method_health,
    load_method_probes,
    rejection_reason_counts,
    CollectorContext,
    PatchRecord,
    ProductCollector,
    ROOT,
    append_evidence_rows,
    finalize_method_health_delta,
    apply_acceptance_gates,
    counted_rows,
    date_part,
    exact_version_match,
    exact_version_match_span,
    match_provenance,
    generated_records,
    newest_first,
    load_front_matter_and_body,
    make_evidence_row,
    method_health_row,
    slug,
    utc_now,
)

PRODUCT_ID = "blackmagic-davinci"
SOURCE_NAME_REDDIT = "r/davinciresolve"
REDDIT_SUBREDDIT = "davinciresolve"
REDDIT_SEARCH = f"https://www.reddit.com/r/{REDDIT_SUBREDDIT}/search.json"
REDDIT_OLD_SEARCH = f"https://old.reddit.com/r/{REDDIT_SUBREDDIT}/search.json"
REDDIT_LISTING = f"https://www.reddit.com/r/{REDDIT_SUBREDDIT}/new.json"
REDDIT_OLD_LISTING = f"https://old.reddit.com/r/{REDDIT_SUBREDDIT}/new.json"
REDDIT_GLOBAL_SEARCH = "https://www.reddit.com/search.json"
REDDIT_SEARCH_RSS = f"https://www.reddit.com/r/{REDDIT_SUBREDDIT}/search.rss"
REDDIT_OLD_SEARCH_RSS = f"https://old.reddit.com/r/{REDDIT_SUBREDDIT}/search.rss"
REDDIT_NEW_RSS = f"https://www.reddit.com/r/{REDDIT_SUBREDDIT}/new/.rss"
REDDIT_OLD_NEW_RSS = f"https://old.reddit.com/r/{REDDIT_SUBREDDIT}/new/.rss"
REDDIT_HOT_RSS = f"https://www.reddit.com/r/{REDDIT_SUBREDDIT}/.rss"
REDDIT_OLD_HOT_RSS = f"https://old.reddit.com/r/{REDDIT_SUBREDDIT}/.rss"
FORUM_SEARCH = "https://forum.blackmagicdesign.com/search.php"
CREATIVE_COW_FORUM = "https://creativecow.net/forums/forum/davinci-resolve/"
CREATIVE_COW_SOURCE_NAME = "Creative COW DaVinci Resolve"
CREATIVE_COW_SOURCE_TYPE = "creator_forum_report"
TEXT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
    "Accept-Language": "en-US,en;q=0.9",
    "User-Agent": "Mozilla/5.0 (compatible; AUXSAYS-DaVinci-Evidence-Collector/1.0; +https://auxsays.com/)",
}
REDDIT_USER_AGENT = os.getenv(
    "AUXSAYS_REDDIT_USER_AGENT",
    "script:com.auxsays.patch-intelligence:v1.0 (by /u/auxsays)",
)
JSON_HEADERS = {
    "Accept": "application/json, text/plain;q=0.8, */*;q=0.5",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "close",
    "User-Agent": REDDIT_USER_AGENT,
}
FEED_HEADERS = {
    "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml;q=0.9, text/plain;q=0.8, */*;q=0.5",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "close",
    "User-Agent": REDDIT_USER_AGENT,
}
FORUM_DISCOVERY_ISSUE_TERMS = (
    "crash",
    "corrupt",
    "render",
    "export",
    "gpu",
    "install",
    "bug",
    "magic mask",
)
PRODUCT_CONTEXT_RE = re.compile(r"\b(?:davinci\s+resolve|resolve\s+studio|resolve)\b", flags=re.I)
VERSIONED_DAVINCI_CONTEXT_RE = re.compile(
    r"\bdavinci\s+(?:version\s+)?v?\d{1,2}(?:\.\d+){0,2}\b",
    flags=re.I,
)
BETA_CONTEXT_RE = re.compile(r"\b(?:public\s+beta|beta\s*\d*|21\.0b\d*|21b\d+|21\.0b\s+build\s+20|build\s+20)\b", flags=re.I)
DAVINCI_VERSION_CONTEXT_RE = re.compile(
    r"\b(?:davinci\s+resolve(?:\s+studio)?|resolve(?:\s+studio)?|davinci|version)\s+v?(\d{1,2})(?:\.\d+){0,2}\b",
    flags=re.I,
)
# --- bare-integer version identity -------------------------------------------------------------
# DaVinci is the only product whose update_version can be a bare 1-2 digit number ("11", "20",
# "21"); every other product's version carries dots and is self-identifying. `exact_version_match`
# is numeric-boundary containment, and both SPACE and COLON are legal neighbours of a genuine
# version mention -- so "at 11:53", "15 Solve Coins" and "20 gb of ram" all satisfied it and were
# published as exact-patch evidence. One Creative COW thread that states no version at all was
# counted simultaneously as evidence for Resolve 11 (2014), 15 (2018) and 16 (2019).
#
# This CANNOT be repaired by changing the boundary: a colon follows a real version in
# "Resolve 20: crash on launch", and spaces surround one in "on 20 the export fails". The missing
# constraint is contextual, so it lives here, product-local -- the same shape as
# `microsoft_powerpoint.version_in_context` and the OBS veto in `lib/target_outcome`, and the
# reason `base.exact_version_match` is deliberately left as containment and nothing more.
#
# It is a NOISE rule, not a positive-context rule. Measured on the live corpus, demanding an
# adjacent product word would drop 6-9 legitimate rows ("Crashing on Render After Updating to 21",
# "Since the 21 Update", "21 on iPad loses sound") while STILL admitting "davinci resolve started
# to use 20 gb of ram", whose gap to the product name is only 23 characters. Rejecting on
# demonstrable non-version shapes keeps every legitimate mention while refusing the shapes
# enumerated below.
#
# WHAT IT DOES NOT CLAIM. This refuses the enumerated shapes, not "every possible non-version
# number". A blocklist cannot be exhaustive, and two limits are known and deliberate: a bare
# integer beside an unlisted noun ("20 widgets") still passes, and a qualified alias occurring
# ANYWHERE -- including forum nav chrome that names the product -- wins the pre-pass and exempts
# the document. The rule is strictly narrowing (it never accepts anything the shared matcher
# rejected), so each gap is a missed refusal, never a new false identity.
_BARE_VERSION_RE = re.compile(r"^\d{1,2}$")
_NON_VERSION_UNIT = (
    r"gb|gib|mb|tb|kb|gigs?|megs?|ram|vram|fps|hz|bit|bits|clips?|tracks?|layers?|nodes?|"
    r"coins?|points?|credits?|karma|min(?:ute)?s?|sec(?:ond)?s?|hours?|hrs?|days?|weeks?|months?|"
    r"years?|dollars?|usd|eur|gbp|percent|files?|projects?|times?|pages?|frames?|replies|comments?"
)
_MONTH = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
          r"sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
# Other software whose version could be confused for a DaVinci major, including OS codenames --
# a NLE forum names these constantly. Adjacency is required, so this is not a deny-list on the
# number itself.
_OTHER_PRODUCT = (
    r"windows|win|macos|mac\s*os|osx|os\s*x|ios|ipados|android|ubuntu|fedora|debian|mint|nobara|"
    r"pop!?_?os|sequoia|sonoma|ventura|monterey|big\s*sur|catalina|mojave|tahoe|"
    r"nvidia|amd|intel|geforce|radeon|cuda|driver|studio\s+driver|game\s+ready|"
    r"final\s+cut(?:\s+pro)?|fcpx?|premiere(?:\s+pro)?|after\s+effects|vegas|avid|"
    r"media\s+composer|blender|xcode|python|qt|opencl|directx|unreal|unity"
)
_NON_VERSION_CONTEXT = (
    # a clock time, from EITHER side: "at 11:53" (hour) and "at 10:20" (minute) and "11:53:16".
    # Anchoring only on the hour was the original hole: every live DaVinci major (16/19/20/21) is
    # also a plausible minute, and Creative COW prints exactly this format.
    r"(?<![A-Za-z0-9.])%V\s*:\s*\d"
    r"|\d\s*:\s*%V(?![A-Za-z0-9.])"
    # a date: "2026-08-15", "15/08/2026", "August 19, 2026", "19 August"
    r"|\d{{4}}\s*[-/]\s*\d{{1,2}}\s*[-/]\s*%V(?![A-Za-z0-9.])"
    r"|(?<![A-Za-z0-9.])%V\s*[-/]\s*\d{{1,2}}\s*[-/]\s*\d{{2,4}}"
    r"|(?<![A-Za-z0-9.])\d{{1,2}}\s*[-/]\s*%V\s*[-/]\s*\d{{2,4}}"
    r"|(?:{month})\w*\.?\s+%V(?![A-Za-z0-9.])"
    r"|(?<![A-Za-z0-9.])%V\s+(?:{month})\w*\b"
    # a quantity: "20 gb of ram", "20 clips", "16 replies"
    r"|(?<![A-Za-z0-9.])%V\s*(?:{unit})\b"
    # a reputation/points counter, from either side: "15 Solve Coins", "Coins: 15"
    r"|(?<![A-Za-z0-9.])%V\s+(?:[A-Za-z]+\s+){{0,2}}(?:coins?|points?|credits?|karma|upvotes?)\b"
    r"|(?:coins?|points?|credits?|karma|upvotes?|replies|comments?)\s*:?\s*%V(?![A-Za-z0-9.])"
    # money and percentage: "$20", "20$", "20%"
    r"|[$£€]\s*%V(?![A-Za-z0-9.])"
    r"|(?<![A-Za-z0-9.])%V\s*(?:%|\$|£|€)"
    # an ordinal or index reference: "page 20", "step 20", "#20", "episode 20"
    r"|(?<![A-Za-z0-9.])(?:page|p\.|chapter|step|item|line|port|build|episode|day|part|reply|"
    r"post|no\.|number)\s+%V(?![A-Za-z0-9.])"
    r"|#\s*%V(?![A-Za-z0-9.])"
    # ANOTHER product's version: "Windows 11", "Final Cut Pro 11", "macOS Sequoia 15"
    r"|(?<![A-Za-z0-9.])(?:{other})\s+%V(?![A-Za-z0-9.])"
).format(unit=_NON_VERSION_UNIT, month=_MONTH, other=_OTHER_PRODUCT)


def bare_version_noise(text: str, version: str) -> str:
    """The non-version token a bare DaVinci version matched, or '' when the mention is usable.

    Returns the offending substring so a refusal is auditable rather than silent. Dotted versions
    are self-identifying and are never examined.
    """
    candidate = str(version or "").strip()
    if not _BARE_VERSION_RE.match(candidate):
        return ""
    pattern = re.compile(_NON_VERSION_CONTEXT.replace("%V", re.escape(candidate)), re.I)
    hit = pattern.search(str(text or ""))
    return " ".join(hit.group(0).split()) if hit else ""


def davinci_version_match(text: str, version: str) -> tuple[bool, str, str]:
    """(matched, matched_version, match_basis) -- `davinci_version_match_span` without offsets."""
    matched, matched_version, basis, _start, _end = davinci_version_match_span(text, version)
    return matched, matched_version, basis


def davinci_version_match_span(text: str, version: str) -> tuple[bool, str, str, int, int]:
    """`exact_version_match` for DaVinci, refusing a bare integer used as an ordinary number.

    A DOTTED version is self-identifying and routes through the shared matcher completely
    unchanged, basis included -- 226 of 237 live rows carry `exact_version_text`, and this must not
    silently relabel them.

    For a bare integer, a qualified form ("DaVinci Resolve 20", "Resolve 20", "v20") is tried
    first: it is unambiguous, so it wins outright and is never subject to the noise rule. Only when
    the sole evidence is the bare token itself is that token checked for a non-version shape.
    """
    aliases = version_aliases(version)
    if not _BARE_VERSION_RE.match(str(version or "").strip()):
        return exact_version_match_span(text, version, aliases)
    for alias in aliases:
        if _BARE_VERSION_RE.match(str(alias).strip()):
            continue
        matched, matched_version, _basis, start, end = exact_version_match_span(text, alias, ())
        if matched:
            return True, matched_version, "exact_version_alias", start, end
    matched, matched_version, basis, start, end = exact_version_match_span(text, version, aliases)
    if matched and bare_version_noise(text, matched_version):
        return False, "", "", -1, -1
    return matched, matched_version, basis, start, end


DAVINCI_STRONG_ISSUE_RE = re.compile(
    r"\b(?:crash(?:es|ed|ing)?|freez(?:e|es|ing|en)|hang(?:s|ing)?|fail(?:ed|s|ure|ing)?|error|bug|broke|broken|breaks|corrupt(?:ed|ion)?|regression|slow|lag(?:gy)?|won't\s+open|can't\s+open|cannot\s+open|does\s+not\s+open|decode|install(?:ation)?\s+issue|problem)\b",
    flags=re.I,
)


class SourceAccessError(RuntimeError):
    def __init__(
        self,
        reason: str,
        *,
        status: int | None = None,
        content_type: str = "",
        blocked_signature: str = "",
        endpoint_family: str = "",
        headers_strategy: str = "",
        retry_after: float | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.content_type = content_type
        self.blocked_signature = blocked_signature
        self.endpoint_family = endpoint_family
        self.headers_strategy = headers_strategy
        self.retry_after = retry_after

# Seed/fallback coverage only: these URLs are calibration examples for the
# deterministic gates, not the primary long-term DaVinci evidence mechanism.
# Productive vendor forum / Reddit discovery should reduce reliance on this list.
KNOWN_WATCHLIST = (
    {
        "source_url": "https://forum.blackmagicdesign.com/viewtopic.php?f=42&t=235117",
        "source_type": "blackmagic_forum",
        "source_name": "Blackmagic Design Community Forum",
    },
    {
        "source_url": "https://forum.blackmagicdesign.com/viewtopic.php?f=42&t=235536",
        "source_type": "blackmagic_forum",
        "source_name": "Blackmagic Design Community Forum",
    },
    {
        "source_url": "https://forum.blackmagicdesign.com/viewtopic.php?f=42&t=235458",
        "source_type": "blackmagic_forum",
        "source_name": "Blackmagic Design Community Forum",
    },
    {
        "source_url": "https://forum.blackmagicdesign.com/viewtopic.php?f=42&t=235208",
        "source_type": "blackmagic_forum",
        "source_name": "Blackmagic Design Community Forum",
    },
    {
        "source_url": "https://forum.blackmagicdesign.com/viewtopic.php?f=42&t=234870",
        "source_type": "blackmagic_forum",
        "source_name": "Blackmagic Design Community Forum",
    },
    {
        "source_url": "https://forum.blackmagicdesign.com/viewtopic.php?f=42&t=235179",
        "source_type": "blackmagic_forum",
        "source_name": "Blackmagic Design Community Forum",
    },
    {
        "source_url": "https://www.reddit.com/r/davinciresolve/comments/1sn39qf/davinci_resolve_failed_to_decode_video_frame_when/",
        "source_type": "reddit_community_report",
        "source_name": SOURCE_NAME_REDDIT,
    },
)


class DavinciCollector(ProductCollector):
    product_id = PRODUCT_ID

    def collect(self, context: CollectorContext) -> list[dict[str, Any]]:
        # NEWEST-FIRST. `generated_records` returns filename order, i.e. oldest-first from 2014,
        # and this collector `break`s when its 1200 s budget expires -- so every scheduled run spent
        # its whole budget on 2014-2018 records and never reached the current ones. Measured on run
        # 34377762747: versions 10.1.5 through 15.0.1, 77 of 77 candidates rejected as
        # `missing_exact_patch_version_match`, 87 of 120 records never reached, and the newest
        # release 21.1 never searched by any method. Acrobat (PR #102-#105) and Windows already walk
        # newest-first; DaVinci was the collector that never got it.
        records = newest_first(generated_records(
            PRODUCT_ID, context.target_versions, include_archived=bool(context.target_versions)))
        results: list[dict[str, Any]] = []
        # A returned method is served only in a WRITE run: its outcome has to reach the health file
        # for the re-probe step to settle it, and a dry run records nothing.
        returned = return_services() if context.write else {}
        global _CREATIVE_COW_RUN_CACHE
        _CREATIVE_COW_RUN_CACHE = {}
        try:
            results = self._collect_records(records, context, returned)
        finally:
            _CREATIVE_COW_RUN_CACHE = None
        return results

    def _collect_records(self, records: list[PatchRecord], context: CollectorContext,
                         returned: dict[str, "ReturnService"]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for record in records:
            _b = rb.get_run_budget()
            if _b is not None and _b.collector_finalize_expired():
                rb.emit("collector_budget_stop", product_id=PRODUCT_ID, reason="collector_finalize")
                break
            accepted, rejected, method_health = collect_for_record(record, context, returned=returned)
            result: dict[str, Any] = {
                "product_id": PRODUCT_ID,
                "version": record.update_version,
                "mode": "write" if context.write else "dry-run",
                "record_path": str(record.path.relative_to(record.path.parents[2])),
                "candidates_reviewed": len(accepted) + len(rejected),
                "accepted_count": len(accepted),
                "rejected_count": len(rejected),
                "accepted_urls": [row["source_url"] for row in accepted],
                "rejection_reasons": rejection_counts(rejected),
                "method_health": method_health,
            }
            if context.write:
                persisted: list[dict[str, Any]] = []
                already_held: list[dict[str, Any]] = []
                added, total, rows = append_evidence_rows(
                    accepted, out_added=persisted, out_already_held=already_held,
                    method_health=method_health)
                finalize_method_health_delta(method_health, persisted, already_held)
                structured_count = len(counted_rows(rows, PRODUCT_ID, record.update_version))
                record_updated = False
                if accepted:
                    record_updated = apply_consensus_writeback(record.update_version)
                result.update({
                    "evidence_rows_added": added,
                    "evidence_rows_total": total,
                    "structured_count_for_version": structured_count,
                    "davinci_record_updated": record_updated,
                })
            results.append(result)
        return results


def reddit_headers_strategy(headers: dict[str, str]) -> str:
    strategy = "reddit_descriptive_ua_json"
    if headers.get("Authorization"):
        strategy += "+bearer"
    return strategy


def reddit_diagnostics_enabled() -> bool:
    value = os.getenv("AUXSAYS_REDDIT_DIAGNOSTICS")
    if value is not None:
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true"


def sanitize_diagnostic_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    sensitive = {"access_token", "token", "client_secret", "authorization", "bearer"}
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    clean_query = urllib.parse.urlencode([
        (key, "[redacted]" if key.lower() in sensitive else value)
        for key, value in query_pairs
    ])
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, clean_query, ""))


def blocked_signature(text: str, *, status: int | None, content_type: str, headers: dict[str, str] | None = None) -> str:
    lowered = (text or "").lower()
    header_text = " ".join(f"{key}:{value}" for key, value in (headers or {}).items()).lower()
    if status == 429 or "rate limit" in lowered or "too many requests" in lowered:
        return "rate_limited"
    if "cf-ray" in header_text or "cloudflare" in lowered or "checking your browser" in lowered:
        return "cloudflare_or_browser_challenge"
    if status == 403:
        return "blocked"
    if "blocked" in lowered and "text/html" in content_type.lower():
        return "blocked"
    if "login" in lowered and "reddit" in lowered:
        return "login_or_auth_challenge"
    if "captcha" in lowered:
        return "captcha_challenge"
    if "text/html" in content_type.lower() and "application/json" not in content_type.lower():
        title = extract_title(text)
        return f"html_response:{title[:60]}" if title else "html_response"
    if not text:
        return "empty_body"
    return "none"


def emit_reddit_fetch_diagnostic(
    *,
    url: str,
    endpoint_family: str,
    status: int | None,
    content_type: str,
    signature: str,
    headers_strategy: str,
    parsed_as_feed: bool | None = None,
    candidate_count: int | None = None,
) -> None:
    if not reddit_diagnostics_enabled():
        return
    payload = {
        "event": "reddit_fetch",
        "url": sanitize_diagnostic_url(url),
        "endpoint_family": endpoint_family,
        "http_status": status,
        "content_type": content_type,
        "blocked_signature": signature,
        "headers_strategy": headers_strategy,
    }
    if parsed_as_feed is not None:
        payload["parsed_as_feed"] = parsed_as_feed
    if candidate_count is not None:
        payload["candidate_count"] = candidate_count
    print(f"[auxsays:diagnostic] {json.dumps(payload, sort_keys=True, ensure_ascii=True)}")


# Indirection so tests can stub every sleep on the Reddit path (pacing + backoff)
# without waiting on the wall clock.
reddit_sleep = time.sleep

# Transient HTTP statuses eligible for bounded retry/backoff. Deterministic 4xx blocks
# (401/403/404 etc.) are intentionally excluded — they are not retried.
REDDIT_TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


def reddit_request_delay() -> float:
    try:
        return max(0.0, float(os.getenv("AUXSAYS_REDDIT_REQUEST_DELAY_SECONDS", "0.35")))
    except ValueError:
        return 0.35


def reddit_max_retries() -> int:
    try:
        return max(0, int(os.getenv("AUXSAYS_REDDIT_MAX_RETRIES", "2")))
    except ValueError:
        return 2


def reddit_backoff_base_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("AUXSAYS_REDDIT_BACKOFF_SECONDS", "1.5")))
    except ValueError:
        return 1.5


def reddit_backoff_cap_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("AUXSAYS_REDDIT_BACKOFF_CAP_SECONDS", "20")))
    except ValueError:
        return 20.0


def pace_reddit_request() -> None:
    delay = reddit_request_delay()
    if delay > 0:
        reddit_sleep(delay)


def parse_retry_after(headers: Any) -> float | None:
    """Honor a Reddit Retry-After header (seconds form only); the HTTP-date form falls
    back to exponential backoff. Returns None when absent/unparseable."""
    if not headers:
        return None
    try:
        value = headers.get("Retry-After")
    except AttributeError:
        return None
    if value in (None, ""):
        return None
    try:
        return max(0.0, float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def is_transient_reddit_error(exc: "SourceAccessError") -> bool:
    """Only transient rate-limit / 5xx / network failures are retried; deterministic
    blocks (403/challenge/captcha, other 4xx) are not."""
    if exc.status in REDDIT_TRANSIENT_STATUSES:
        return True
    signature = str(exc.blocked_signature or "").lower()
    reason = str(exc.reason or "").lower()
    if "rate_limited" in signature or "http_429" in reason or "too many requests" in reason:
        return True
    if reason.startswith("network_"):  # URLError/TimeoutError/OSError — treat as transient
        return True
    return False


def reddit_backoff_delay(exc: "SourceAccessError", attempt: int) -> float:
    """Deterministic backoff: honor Retry-After (capped), else exponential base*2^attempt (capped)."""
    cap = reddit_backoff_cap_seconds()
    if exc.retry_after is not None and exc.retry_after >= 0:
        return min(cap, exc.retry_after)
    return min(cap, reddit_backoff_base_seconds() * (2 ** attempt))


def request_with_backoff(fetch):
    """Run a single Reddit request, retrying transient 429/5xx/network failures with a
    bounded, deterministic backoff (honoring Retry-After up to a cap). Hard blocks are
    raised immediately so the caller can fail over to the next endpoint / record blocked."""
    max_retries = reddit_max_retries()
    attempt = 0
    while True:
        _b = rb.get_run_budget()
        if _b is not None and _b.collector_finalize_expired():
            # collector budget spent -> skip the request entirely (no connect) so the in-flight record's
            # remaining requests collapse to ~0 instead of each taking a shrinking connect timeout.
            raise SourceAccessError("budget_expired", blocked_signature="budget_expired")
        try:
            return fetch()
        except SourceAccessError as exc:
            if attempt >= max_retries or not is_transient_reddit_error(exc):
                raise
            _b = rb.get_run_budget()
            if _b is not None and _b.collector_finalize_expired():
                raise  # budget spent -> stop retrying (never sleep past the collector deadline)
            reddit_sleep(rb.budget_capped_sleep(reddit_backoff_delay(exc, attempt), _b))
            attempt += 1


def with_raw_json(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if not any(key == "raw_json" for key, _value in pairs):
        pairs.append(("raw_json", "1"))
    query = urllib.parse.urlencode(pairs)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))


def request_json(url: str, *, endpoint_family: str = "reddit_json") -> Any:
    require_reddit_access()  # AUX D2: refuse before any socket is opened
    headers = dict(JSON_HEADERS)
    token = os.getenv("REDDIT_BEARER_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    headers_strategy = reddit_headers_strategy(headers)
    request_url = with_raw_json(url)
    request = urllib.request.Request(request_url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=rb.request_timeout(rb.get_run_budget(), 30)) as response:
            raw = rb.bounded_read(response, budget=rb.get_run_budget(), endpoint_family="davinci_json")
            content_type = response.headers.get("content-type", "")
            status = int(getattr(response, "status", 200) or 200)
            charset = response.headers.get_content_charset() or "utf-8"
            text = raw.decode(charset, errors="replace")
            signature = blocked_signature(text[:4000], status=status, content_type=content_type, headers=dict(response.headers.items()))
            emit_reddit_fetch_diagnostic(
                url=request_url,
                endpoint_family=endpoint_family,
                status=status,
                content_type=content_type,
                signature=signature,
                headers_strategy=headers_strategy,
            )
            try:
                return json.loads(text)
            except json.JSONDecodeError as exc:
                raise SourceAccessError(
                    f"json_decode_failed:{type(exc).__name__}",
                    status=status,
                    content_type=content_type,
                    blocked_signature=signature,
                    endpoint_family=endpoint_family,
                    headers_strategy=headers_strategy,
                ) from exc
    except HTTPError as exc:
        body = exc.read(8000).decode("utf-8", errors="replace")
        content_type = exc.headers.get("content-type", "") if exc.headers else ""
        signature = blocked_signature(body, status=exc.code, content_type=content_type, headers=dict(exc.headers.items()) if exc.headers else {})
        emit_reddit_fetch_diagnostic(
            url=request_url,
            endpoint_family=endpoint_family,
            status=exc.code,
            content_type=content_type,
            signature=signature,
            headers_strategy=headers_strategy,
        )
        raise SourceAccessError(
            f"http_{exc.code}_{exc.reason}",
            status=exc.code,
            content_type=content_type,
            blocked_signature=signature,
            endpoint_family=endpoint_family,
            headers_strategy=headers_strategy,
            retry_after=parse_retry_after(exc.headers if exc.headers else None),
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        emit_reddit_fetch_diagnostic(
            url=request_url,
            endpoint_family=endpoint_family,
            status=None,
            content_type="",
            signature=type(exc).__name__,
            headers_strategy=headers_strategy,
        )
        raise SourceAccessError(
            f"network_{type(exc).__name__}",
            endpoint_family=endpoint_family,
            blocked_signature=type(exc).__name__,
            headers_strategy=headers_strategy,
        ) from exc


def reddit_failure_summary(failures: list[dict[str, Any]]) -> str:
    pieces: list[str] = []
    for failure in failures:
        family = str(failure.get("endpoint_family") or "reddit_json")
        reason = str(failure.get("reason") or "fetch_failed")
        signature = str(failure.get("blocked_signature") or "")
        piece = f"{family}={reason}"
        if signature and signature != "none":
            piece += f":{signature}"
        pieces.append(piece)
    return "all_reddit_endpoint_attempts_failed[" + ";".join(pieces[:4]) + "]"


def request_reddit_json_with_fallback(attempts: list[tuple[str, str]]) -> Any:
    require_reddit_access()  # AUX D2: refuse before any socket is opened
    failures: list[dict[str, Any]] = []
    for endpoint_family, url in attempts:
        try:
            payload = request_with_backoff(lambda: request_json(url, endpoint_family=endpoint_family))
            pace_reddit_request()
            return payload
        except SourceAccessError as exc:
            failures.append({
                "endpoint_family": endpoint_family,
                "reason": exc.reason,
                "status": exc.status,
                "content_type": exc.content_type,
                "blocked_signature": exc.blocked_signature,
            })
            pace_reddit_request()
            continue
    raise SourceAccessError(reddit_failure_summary(failures), status=failures[0].get("status") if failures else None)


def request_reddit_feed(url: str, *, endpoint_family: str) -> list[dict[str, Any]]:
    require_reddit_access()  # AUX D2: refuse before any socket is opened
    headers = dict(FEED_HEADERS)
    headers_strategy = "reddit_descriptive_ua_feed"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=rb.request_timeout(rb.get_run_budget(), 30)) as response:
            raw = rb.bounded_read(response, budget=rb.get_run_budget(), endpoint_family="davinci_feed", max_bytes=1_000_000)
            content_type = response.headers.get("content-type", "")
            status = int(getattr(response, "status", 200) or 200)
            charset = response.headers.get_content_charset() or "utf-8"
            text = raw.decode(charset, errors="replace")
            candidates = reddit_feed_candidates(text)
            signature = blocked_signature(text[:4000], status=status, content_type=content_type, headers=dict(response.headers.items()))
            emit_reddit_fetch_diagnostic(
                url=url,
                endpoint_family=endpoint_family,
                status=status,
                content_type=content_type,
                signature=signature,
                headers_strategy=headers_strategy,
                parsed_as_feed=True,
                candidate_count=len(candidates),
            )
            return candidates
    except HTTPError as exc:
        body = exc.read(8000).decode("utf-8", errors="replace")
        content_type = exc.headers.get("content-type", "") if exc.headers else ""
        signature = blocked_signature(body, status=exc.code, content_type=content_type, headers=dict(exc.headers.items()) if exc.headers else {})
        emit_reddit_fetch_diagnostic(
            url=url,
            endpoint_family=endpoint_family,
            status=exc.code,
            content_type=content_type,
            signature=signature,
            headers_strategy=headers_strategy,
            parsed_as_feed=False,
            candidate_count=0,
        )
        raise SourceAccessError(
            f"http_{exc.code}_{exc.reason}",
            status=exc.code,
            content_type=content_type,
            blocked_signature=signature,
            endpoint_family=endpoint_family,
            headers_strategy=headers_strategy,
            retry_after=parse_retry_after(exc.headers if exc.headers else None),
        ) from exc
    except ET.ParseError as exc:
        emit_reddit_fetch_diagnostic(
            url=url,
            endpoint_family=endpoint_family,
            status=None,
            content_type="",
            signature=f"feed_parse_failed:{type(exc).__name__}",
            headers_strategy=headers_strategy,
            parsed_as_feed=False,
            candidate_count=0,
        )
        raise SourceAccessError(
            f"feed_parse_failed:{type(exc).__name__}",
            endpoint_family=endpoint_family,
            blocked_signature=type(exc).__name__,
            headers_strategy=headers_strategy,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        emit_reddit_fetch_diagnostic(
            url=url,
            endpoint_family=endpoint_family,
            status=None,
            content_type="",
            signature=type(exc).__name__,
            headers_strategy=headers_strategy,
            parsed_as_feed=False,
            candidate_count=0,
        )
        raise SourceAccessError(
            f"network_{type(exc).__name__}",
            endpoint_family=endpoint_family,
            blocked_signature=type(exc).__name__,
            headers_strategy=headers_strategy,
        ) from exc


def request_reddit_feed_with_fallback(attempts: list[tuple[str, str]]) -> list[dict[str, Any]]:
    require_reddit_access()  # AUX D2: refuse before any socket is opened
    failures: list[dict[str, Any]] = []
    for endpoint_family, url in attempts:
        try:
            candidates = request_with_backoff(lambda: request_reddit_feed(url, endpoint_family=endpoint_family))
            pace_reddit_request()
            return candidates
        except SourceAccessError as exc:
            failures.append({
                "endpoint_family": endpoint_family,
                "reason": exc.reason,
                "status": exc.status,
                "content_type": exc.content_type,
                "blocked_signature": exc.blocked_signature,
            })
            pace_reddit_request()
            continue
    raise SourceAccessError(reddit_failure_summary(failures), status=failures[0].get("status") if failures else None)


def request_text(url: str) -> str:
    request = urllib.request.Request(url, headers=TEXT_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=rb.request_timeout(rb.get_run_budget(), 30)) as response:
            raw = rb.bounded_read(response, budget=rb.get_run_budget(), endpoint_family="davinci_web", max_bytes=500_000)
            content_type = response.headers.get("content-type", "")
            status = response.status
    except HTTPError as exc:
        body = exc.read(8000).decode("utf-8", errors="replace")
        reason = blackmagic_access_challenge_reason(body) if is_blackmagic_forum_url(url) else ""
        raise SourceAccessError(reason or f"http_{exc.code}_{exc.reason}", status=exc.code) from exc
    charset = "utf-8"
    match = re.search(r"charset=([A-Za-z0-9_\-]+)", content_type)
    if match:
        charset = match.group(1)
    text = raw.decode(charset, errors="replace")
    if is_blackmagic_forum_url(url) and blackmagic_access_challenge(text):
        raise SourceAccessError(blackmagic_access_challenge_reason(text), status=status)
    return text


def is_blackmagic_forum_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(str(url or ""))
    return parsed.netloc.lower() == "forum.blackmagicdesign.com"


def blackmagic_access_challenge(text: str) -> bool:
    return blackmagic_access_challenge_reason(text) != ""


def blackmagic_access_challenge_reason(text: str) -> str:
    lowered = text.lower()
    if "window.gokuprops" in lowered or "awswaf" in lowered:
        return "http_202_aws_waf_challenge"
    if "<title></title>" in lowered and "please enable javascript" in lowered:
        return "http_202_javascript_challenge"
    if "checking your browser" in lowered:
        return "http_202_browser_challenge"
    return ""


def blackmagic_forum_unusable_reason(text: str) -> str:
    access_reason = blackmagic_access_challenge_reason(text)
    if access_reason:
        return access_reason
    lowered = (text or "").lower()
    if not lowered.strip():
        return "source_unusable_response"
    if "captcha" in lowered:
        return "blackmagic_forum_captcha_challenge"
    if "access denied" in lowered or "forbidden" in lowered:
        return "blackmagic_forum_access_denied"
    forum_markers = (
        "forum.blackmagicdesign.com",
        "blackmagic design community forum",
        "viewtopic.php",
        "search.php",
        "phpbb",
        "board index",
        "no suitable matches were found",
    )
    if any(marker in lowered for marker in forum_markers):
        return ""
    return "source_returned_non_forum_content"


def version_aliases(version: str) -> list[str]:
    normalized = normalize_davinci_version(version)
    aliases = [
        f"DaVinci Resolve {version}",
        f"Resolve {version}",
        f"DaVinci Resolve Studio {version}",
    ]
    aliases.extend(str(alias) for alias in normalized.get("normalized_aliases") or [])
    if normalized.get("is_beta") and int(normalized.get("beta_number") or 0) == 1:
        aliases.extend([
            "DaVinci Resolve 21.0 Public Beta 1",
            "DaVinci Resolve Studio 21.0 Public Beta 1",
            "Resolve 21.0 Public Beta 1",
            "Resolve Studio 21.0B Build 20",
            "DaVinci Resolve Studio 21.0B Build 20",
            "DaVinci Resolve 21.0b1",
            "Resolve 21.0b1",
            "DaVinci Resolve public beta 21",
            "Resolve public beta 21",
            "public beta 21",
            "DaVinci Resolve 21 beta",
            "Resolve 21 beta",
            "DaVinci Resolve Studio 21 beta",
            "DR 21 Public Beta 1",
            "DR 21 Beta 1",
            "DR 21b1",
        ])
    elif normalized.get("is_beta") is False and normalized.get("minor_version") is None:
        major = int(normalized.get("major_version") or 0)
        if major:
            aliases.extend([
                f"{major}.0",
                f"DaVinci Resolve {major}.0",
                f"DaVinci Resolve Studio {major}.0",
                f"Resolve {major}.0",
                f"Resolve Studio {major}.0",
                f"DaVinci {major}.0",
                f"version {major}",
                f"version {major}.0",
                f"DaVinci Resolve version {major}",
                f"DaVinci Resolve version {major}.0",
                f"Resolve Studio {major}",
            ])
    deduped: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        alias = re.sub(r"\s+", " ", str(alias or "")).strip()
        if alias and alias.lower() not in seen:
            seen.add(alias.lower())
            deduped.append(alias)
    return deduped


# AUX-117 (G67). Two methods read only the Blackmagic Design forum, and that forum refuses automated
# requests. Measured over every method-health row committed from 2026-08-01 to 2026-11-19 (333
# passes, 6,725 executions of each method): vendor_forum_search was blocked on 6,725 of 6,725, nearly
# all by an AWS WAF challenge served in place of forum content; known_watchlist never had one
# Blackmagic probe answer (its only `partial` results came from the Reddit watchlist URLs, which the
# Reddit access policy has skipped since 2026-11-04). Together they sent about 161 refused requests
# per pass. They are switched OFF, not deleted: the adapters below stay, unused, so the methods can be
# restored if the forum starts answering automated requests.
#
# Switching them off does not make a page healthier. A `disabled` row is neither healthy nor failing
# (lib/monitoring_health), so a page whose only working community source is Creative COW now reads
# INSUFFICIENT COVERAGE -- a shortfall the blocked rows were hiding behind MONITORING DEGRADED.
REFUSED_SOURCE_DISABLED_METHODS = frozenset({"known_watchlist", "vendor_forum_search"})
REFUSED_SOURCE_DISABLED_REASON = "blackmagic_forum_refuses_automated_requests"
REFUSED_SOURCE_DISABLED_NOTE = (
    "Not run. The Blackmagic Design forum has refused AUXSAYS's automated requests since at least "
    "2026-08-01: it returns an access challenge (AWS WAF) instead of forum content. This method is "
    "switched off rather than being refused on every run. Nothing it could not read was counted as a "
    "report. It can be restored if the forum starts answering automated requests."
)


def refused_source_disabled_row(record: PatchRecord, method_id: str, source_type: str,
                                 captured_at: str) -> dict[str, Any]:
    """The health row of a method switched off because its source refuses automated requests.

    `disabled` with zero counters and the refusal as its reason. `last_run` is the time this record was
    walked: the record WAS reached, and the validator requires a timestamp on every row except a
    Reddit access-policy row. Built here, never through `method_status`."""
    return method_health_row(
        product_id=PRODUCT_ID,
        update_version=record.update_version,
        method_id=method_id,
        source_type=source_type,
        status="disabled",
        candidates_found=0,
        accepted_reports=0,
        rejected_reports=0,
        blocked_reason=REFUSED_SOURCE_DISABLED_REASON,
        last_run=captured_at,
        notes=REFUSED_SOURCE_DISABLED_NOTE,
    )


# A RETURNED METHOD IS SERVED UNDER BOUNDS, OR NOT AT ALL. The first version of the return path ran
# the forum adapter for every live record as soon as one probe answered: 24 searches and 25 thread
# pages a record, 23 records, 1,127 requests in one run with no pause and no robots.txt check for
# the pages actually requested. That is the per-record re-fetch this collector stopped doing to
# Creative COW after it drew HTTP 429. The bounds below are declared in the registry
# (lib.acquisition_methods.REPROBE[...]["service"]) and enforced here, on every request:
#   * a request budget for the RUN, granted by the re-probe step from a ramp (6, 12, 20, then 30),
#     robots.txt included, and a smaller budget per record;
#   * robots.txt read first, every run, with this collector's own agent; each URL is checked
#     against it before it is requested, and Crawl-delay raises the spacing;
#   * a pause before every request after the first;
#   * the pinned host only;
#   * one refusal ends the method's run: nothing is retried and the remaining records are not asked.
RETURN_SERVICE_BUDGET_REASON = "returned_source_request_budget_spent"
RETURN_SERVICE_STOPPED_REASON = "returned_source_stopped_after_refusal"
RETURN_SERVICE_NOTE = (
    "Not run for this record in this pass. The Blackmagic Design forum answered a re-probe and is being "
    "returned to service under a per-run request budget; this record was not reached within it. "
    "Nothing was requested for it and nothing was counted."
)
RETURN_SERVICE_MAX_CRAWL_DELAY_SECONDS = 30.0
service_sleep = time.sleep          # replaced by the suites; never by production code


class ReturnService:
    """The bounds of ONE run of ONE method a probe returned to service."""

    def __init__(self, method_id: str, spec: dict[str, Any], grant_requests: int) -> None:
        service = spec["service"]
        self.method_id = method_id
        self.host = str(spec["host"])
        self.robots_url = str(spec["robots_url"])
        self.agent = str(service["robots_agent"])
        self.budget = max(0, min(int(grant_requests), int(service["max_requests_per_run"])))
        self.per_record = int(service["max_requests_per_record"])
        self.spacing = float(service["min_spacing_seconds"])
        self.requests = 0               # requests this run, robots.txt included
        self.record_requests = 0
        self.robots: dict[str, Any] | None = None
        self.refused_reason = ""

    def can_serve(self) -> bool:
        return not self.refused_reason and self.requests < self.budget

    def begin_record(self) -> None:
        self.record_requests = 0

    def stop(self, reason: str) -> None:
        self.refused_reason = self.refused_reason or reason

    def _spend(self) -> None:
        if self.requests:
            service_sleep(self.spacing)
        self.requests += 1

    def _read_robots(self) -> None:
        if self.requests >= self.budget:
            return
        self._spend()
        try:
            text = request_text(self.robots_url)
        except SourceAccessError as exc:
            if exc.status in (404, 410):
                text = ""               # no robots.txt: nothing is disallowed
            else:
                self.stop(f"robots_blocked:{exc.reason}")
                return
        except Exception as exc:  # noqa: BLE001 -- no answer about the rules: do not proceed
            self.stop(f"robots_blocked:{error_reason(exc)}")
            return
        robots = _routing.parse_robots(text, self.agent)
        if not robots["readable"]:
            self.stop("robots_blocked:not_a_robots_file")
            return
        delay = float(robots.get("crawl_delay") or 0.0)
        if delay > RETURN_SERVICE_MAX_CRAWL_DELAY_SECONDS:
            self.stop("robots_blocked:crawl_delay_too_long")
            return
        self.spacing = max(self.spacing, delay)
        self.robots = robots

    def admit(self, url: str, *, record_cap: int | None = None) -> bool:
        """May this URL be requested now? Counts the request and waits out the spacing when True.
        False ends the adapter's loop: a spent budget, the wrong host, a robots.txt rule, or an
        earlier refusal. Only the last two set `refused_reason`."""
        if self.refused_reason or _registry.probe_host(url) != self.host:
            return False
        if self.robots is None:
            self._read_robots()
            if self.robots is None:
                return False
        if not _routing.robots_allows(self.robots, url):
            self.stop("robots_blocked:robots_disallow")
            return False
        cap = self.per_record if record_cap is None else min(self.per_record, int(record_cap))
        if self.requests >= self.budget or self.record_requests >= cap:
            return False
        self._spend()
        self.record_requests += 1
        return True


_ACTIVE_RETURN_SERVICE: ReturnService | None = None


def return_services(health_path: Any = None, *, now: datetime | None = None) -> dict[str, ReturnService]:
    """The refused methods the re-probe step returned to service FOR THIS RUN, each with its bounds.

    Read once per run from the stored health file. A method is here only when the registry's policy
    allows it to be re-probed at all, its probe record says `recovered`, the re-probe step granted
    this run a request budget (`lib.method_routing.recovered_in_service`), and the agent the
    registry declares for it is the agent this collector sends. Any failure to read that state
    returns nothing: with no evidence of a grant the method stays off."""
    path = health_path or METHOD_HEALTH_PATH
    try:
        probes = load_method_probes(path)
        plan = _routing.effective_plan(PRODUCT_ID, load_method_health(path), probes,
                                       reprobe_refusal=_registry.reprobe_refusal, now=now)
        services: dict[str, ReturnService] = {}
        for method_id in plan.get("returned_to_service") or ():
            spec = _registry.reprobe_spec(method_id)
            probe = next((p for p in probes if p.get("product_id") == PRODUCT_ID
                          and p.get("method_id") == method_id), None)
            if (method_id not in REFUSED_SOURCE_DISABLED_METHODS or spec is None or probe is None
                    or spec["service"]["user_agent"] != TEXT_HEADERS["User-Agent"]):
                continue
            services[method_id] = ReturnService(method_id, spec, int(probe.get("grant_requests") or 0))
        return services
    except Exception:  # noqa: BLE001 -- unreadable telemetry must never switch a refused method on
        return {}


def returned_to_service(health_path: Any = None, *, now: datetime | None = None) -> frozenset[str]:
    """The ids of `return_services`. An id alone runs nothing: `collect_for_record` serves a refused
    method only when it is handed that method's ReturnService."""
    return frozenset(return_services(health_path, now=now))


def return_service_unserved_row(record: PatchRecord, method_id: str, source_type: str,
                                captured_at: str, reason: str) -> dict[str, Any]:
    """The row of a returned method for a record its run did not reach. `disabled`, zero counters:
    nothing was asked, so it is neither an answer nor a refusal, and settles nothing."""
    return method_health_row(
        product_id=PRODUCT_ID, update_version=record.update_version, method_id=method_id,
        source_type=source_type, status="disabled", candidates_found=0, accepted_reports=0,
        rejected_reports=0, blocked_reason=reason, last_run=captured_at, notes=RETURN_SERVICE_NOTE)


def collect_for_record(record: PatchRecord, context: CollectorContext,
                       *, returned: Any = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    global _ACTIVE_RETURN_SERVICE
    captured_at = utc_now()
    # Only a mapping of ReturnService objects can serve a refused method. A bare set of ids (the
    # shape this parameter had before the bounds existed) serves nothing.
    services: dict[str, ReturnService] = returned if isinstance(returned, dict) else {}
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    health: list[dict[str, Any]] = []

    method_stack = (
        ("known_watchlist", "curated_watchlist", known_watchlist_candidates),
        ("reddit_search", "reddit_community_report", reddit_search_candidates),
        ("creative_cow_forum_search", CREATIVE_COW_SOURCE_TYPE, creative_cow_forum_search_candidates),
        ("vendor_forum_search", "blackmagic_forum", vendor_forum_search_candidates),
        ("web_search", "web_search", web_search_candidates),
    )

    reddit_unauthorised = not reddit_access_authorized()
    for method_id, source_type, method in method_stack:
        service = services.get(method_id) if method_id in REFUSED_SOURCE_DISABLED_METHODS else None
        if not isinstance(service, ReturnService):
            service = None
        if method_id in REFUSED_SOURCE_DISABLED_METHODS and service is None:
            # AUX-117: the Blackmagic forum refuses automated requests, so these two methods are
            # switched off. NOTHING is requested -- the adapter is not called at all, unlike the
            # web_search branch below, which labels its row `disabled` after calling its adapter.
            # The row is built by its own function, never through `method_status`: that returns
            # `no_results` (healthy) for a method with no candidates and no errors, which would
            # publish a source nobody reads as a working one.
            health.append(refused_source_disabled_row(record, method_id, source_type, captured_at))
            continue
        if method_id == "reddit_search" and reddit_unauthorised:
            # AUX D2: no written Reddit data-access authorisation, so nothing is requested. The row
            # says `disabled` for POLICY, never no_results/success, and carries no last_run of its
            # own: the writer keeps the prior row's real last attempt (base.upsert_method_health).
            health.append(method_health_row(
                product_id=PRODUCT_ID,
                update_version=record.update_version,
                method_id=method_id,
                source_type=source_type,
                status="disabled",
                candidates_found=0,
                accepted_reports=0,
                rejected_reports=0,
                blocked_reason=REDDIT_POLICY_REASON,
                last_run="",
                notes=REDDIT_POLICY_NOTE,
            ))
            continue
        if service is not None and not service.can_serve():
            # The run's budget is spent, or the source refused earlier in this run: this record is
            # not asked. The adapter is not called at all.
            health.append(return_service_unserved_row(
                record, method_id, source_type, captured_at,
                RETURN_SERVICE_STOPPED_REASON if service.refused_reason else RETURN_SERVICE_BUDGET_REASON))
            continue
        errors: list[dict[str, Any]] = []
        _cost = _MethodCost()
        if service is not None:
            service.begin_record()
        _ACTIVE_RETURN_SERVICE = service
        try:
            candidates = _cost.run(method_id, method, record, context, errors)
        finally:
            _ACTIVE_RETURN_SERVICE = None
        method_accepted, method_rejected = evaluate_candidates(record, candidates, captured_at, seen_urls)
        accepted.extend(method_accepted)
        rejected.extend(method_rejected)
        fetch_failure_count = len(errors)
        blocked_reason = blocked_reason_from_errors(errors)
        notes = method_notes(method_id)
        if fetch_failure_count:
            notes = f"{notes} Fetch failures: {fetch_failure_count}."
        if method_rejected and not method_accepted:
            notes = f"{notes} Rejected candidates: {format_rejection_counts(method_rejected)}."
        if method_id == "web_search":
            status = "disabled"
        elif method_id == "creative_cow_forum_search":
            status = creative_cow_method_status(candidates, method_accepted, method_rejected, errors)
        else:
            status = method_status(candidates, method_accepted, method_rejected, errors)
        if service is not None and status in {"blocked", "broken", "low_confidence"}:
            service.stop("refused_in_this_run")        # one refusal ends this method's run
        if method_id == "vendor_forum_search" and status in {"blocked", "low_confidence"}:
            notes = f"Blackmagic forum acquisition did not return usable forum content. No unusable source checks were counted as reports. {blocked_reason}"
        health.append(attach_rejections(method_health_row(
            product_id=PRODUCT_ID,
            update_version=record.update_version,
            method_id=method_id,
            source_type=source_type,
            status=status,
            candidates_found=len(candidates),
            accepted_reports=len(method_accepted),
            rejected_reports=len(method_rejected),
            blocked_reason=blocked_reason,
            last_run=captured_at,
            notes=notes,
            duration_ms=_cost.duration_ms,
            requests=_cost.requests,
            rejection_reasons=rejection_reason_counts(method_rejected),
        ), method_rejected))

    return accepted, rejected, health


class _MethodCost:
    """Measured cost of ONE method call for ONE record: wall time, and requests when known.

    `requests` is the number of `request_text` calls the method made, counted by wrapping the
    module's own transport for the duration of the call. A method that uses another transport
    (Reddit) leaves it None -- not measured -- rather than reporting a zero it did not earn."""
    COUNTED = frozenset({"creative_cow_forum_search", "vendor_forum_search", "known_watchlist"})

    def __init__(self) -> None:
        self.duration_ms: int | None = None
        self.requests: int | None = None

    def run(self, method_id: str, method: Any, record: PatchRecord, context: CollectorContext,
            errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
        global request_text
        original = request_text
        calls = [0]

        def counting(url: str) -> str:
            calls[0] += 1
            return original(url)

        started = time.monotonic()
        request_text = counting
        try:
            return method(record, context, errors)
        finally:
            request_text = original
            self.duration_ms = int((time.monotonic() - started) * 1000)
            if method_id in self.COUNTED:
                self.requests = calls[0]


def evaluate_candidates(
    record: PatchRecord,
    candidates: list[dict[str, Any]],
    captured_at: str,
    seen_urls: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for candidate in candidates:
        url = str(candidate.get("source_url") or "").strip().rstrip("/")
        if not url or url.lower() in seen_urls:
            continue
        seen_urls.add(url.lower())
        row = row_from_candidate(record, candidate, captured_at)
        if row.get("counted") is True:
            accepted.append(row)
        else:
            rejected.append(row)
    return accepted, rejected


def reddit_search_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not reddit_access_authorized():
        return []  # AUX D2: backstop; collect_for_record reports the method `disabled`
    queries = reddit_search_queries(record)
    candidates: list[dict[str, Any]] = []
    seen_queries: set[str] = set()
    consecutive_fetch_failures = 0
    for query in queries:
        if query.lower() in seen_queries:
            continue
        seen_queries.add(query.lower())
        after: str | None = None
        for _page in range(max(1, context.max_pages)):
            params = {
                "q": query,
                "restrict_sr": "1",
                "sort": "new",
                "t": "year",
                "limit": "50",
            }
            if after:
                params["after"] = after
            try:
                payload = request_reddit_json_with_fallback(reddit_search_attempts(query, params))
            except Exception as exc:
                errors.append({
                    "query": query,
                    "source_url": f"{REDDIT_SEARCH}?{urllib.parse.urlencode(params)}",
                    "reason": f"reddit_search_fetch_failed:{error_reason(exc)}",
                })
                consecutive_fetch_failures += 1
                break
            consecutive_fetch_failures = 0
            children = (((payload or {}).get("data") or {}).get("children") or [])
            for child in children:
                data = child.get("data") if isinstance(child, dict) else None
                if isinstance(data, dict):
                    candidates.append(reddit_candidate(data))
            after = ((payload or {}).get("data") or {}).get("after")
            if not after:
                break
        if consecutive_fetch_failures >= 3:
            break
    listing_errors: list[dict[str, Any]] = []
    listing_candidates = reddit_listing_candidates(record, context, listing_errors)
    if listing_candidates:
        candidates.extend(listing_candidates)
    else:
        errors.extend(listing_errors)
    feed_errors: list[dict[str, Any]] = []
    feed_candidates = reddit_feed_discovery_candidates(record, context, feed_errors)
    if feed_candidates:
        candidates.extend(feed_candidates)
    else:
        errors.extend(feed_errors)
    return candidates


def reddit_search_attempts(query: str, params: dict[str, str]) -> list[tuple[str, str]]:
    attempts: list[tuple[str, str]] = []
    encoded = urllib.parse.urlencode(params)
    token = os.getenv("REDDIT_BEARER_TOKEN")
    if token:
        attempts.append((
            "reddit_search_oauth",
            f"https://oauth.reddit.com/r/{REDDIT_SUBREDDIT}/search?{encoded}",
        ))
    attempts.extend([
        ("reddit_search_www_json", f"{REDDIT_SEARCH}?{encoded}"),
        ("reddit_search_old_json", f"{REDDIT_OLD_SEARCH}?{encoded}"),
        ("reddit_search_global_json", f"{REDDIT_GLOBAL_SEARCH}?{urllib.parse.urlencode(global_reddit_search_params(query, params))}"),
    ])
    return attempts


def global_reddit_search_params(query: str, params: dict[str, str]) -> dict[str, str]:
    global_params = dict(params)
    global_params.pop("restrict_sr", None)
    global_params["q"] = f"subreddit:{REDDIT_SUBREDDIT} {query}"
    return global_params


def reddit_listing_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    after: str | None = None
    for _page in range(max(1, context.max_pages)):
        params = {"limit": "100"}
        if after:
            params["after"] = after
        try:
            payload = request_reddit_json_with_fallback(reddit_listing_attempts(params))
        except Exception as exc:
            errors.append({
                "source_url": f"{REDDIT_LISTING}?{urllib.parse.urlencode(params)}",
                "reason": f"reddit_listing_fetch_failed:{error_reason(exc)}",
            })
            break
        children = (((payload or {}).get("data") or {}).get("children") or [])
        for child in children:
            data = child.get("data") if isinstance(child, dict) else None
            if not isinstance(data, dict):
                continue
            candidate = reddit_candidate(data)
            if context.since and candidate.get("source_date") and date_part(candidate.get("source_date")) < context.since:
                continue
            candidates.append(candidate)
        after = ((payload or {}).get("data") or {}).get("after")
        if not after:
            break
    return candidates


def reddit_listing_attempts(params: dict[str, str]) -> list[tuple[str, str]]:
    encoded = urllib.parse.urlencode(params)
    attempts: list[tuple[str, str]] = []
    token = os.getenv("REDDIT_BEARER_TOKEN")
    if token:
        attempts.append((
            "reddit_listing_oauth",
            f"https://oauth.reddit.com/r/{REDDIT_SUBREDDIT}/new?{encoded}",
        ))
    attempts.extend([
        ("reddit_listing_www_json", f"{REDDIT_LISTING}?{encoded}"),
        ("reddit_listing_old_json", f"{REDDIT_OLD_LISTING}?{encoded}"),
    ])
    return attempts


def reddit_feed_discovery_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for query in reddit_feed_search_queries(record):
        for family, url in reddit_search_feed_attempts(query):
            try:
                feed_candidates = request_reddit_feed(url, endpoint_family=family)
            except Exception as exc:
                errors.append({
                    "query": query,
                    "source_url": url,
                    "reason": f"reddit_search_feed_fetch_failed:{error_reason(exc)}",
                })
                continue
            for candidate in feed_candidates:
                candidate_url = str(candidate.get("source_url") or "").strip().rstrip("/").lower()
                if not candidate_url or candidate_url in seen_urls:
                    continue
                if not candidate_has_version_hint(record, candidate):
                    continue
                seen_urls.add(candidate_url)
                candidates.append(candidate)
    for family, url in reddit_listing_feed_attempts():
        try:
            feed_candidates = request_reddit_feed(url, endpoint_family=family)
        except Exception as exc:
            errors.append({
                "source_url": url,
                "reason": f"reddit_listing_feed_fetch_failed:{error_reason(exc)}",
            })
            continue
        for candidate in feed_candidates:
            if context.since and candidate.get("source_date") and date_part(candidate.get("source_date")) < context.since:
                continue
            candidate_url = str(candidate.get("source_url") or "").strip().rstrip("/").lower()
            if not candidate_url or candidate_url in seen_urls:
                continue
            if not candidate_has_version_hint(record, candidate):
                continue
            seen_urls.add(candidate_url)
            candidates.append(candidate)
    return candidates


def reddit_feed_search_queries(record: PatchRecord) -> list[str]:
    normalized = normalize_davinci_version(record.update_version)
    if normalized.get("is_beta") and int(normalized.get("beta_number") or 0) == 1:
        base_queries = [
            '"21 Public Beta 1"',
            '"DaVinci Resolve 21 Public Beta 1"',
            '"Resolve 21 Public Beta 1"',
            '"public beta 21"',
            '"Resolve 21 beta"',
            '"DaVinci Resolve 21 beta"',
            '"21.0B"',
            '"21b1"',
        ]
    else:
        base_queries = [
            f'"DaVinci Resolve {record.update_version}"',
            f'"Resolve {record.update_version}"',
            f'"DaVinci Resolve Studio {record.update_version}"',
        ]
    issue_terms = ("crash", "render", "export", "bug")
    queries = list(base_queries)
    for base in base_queries[:6]:
        for issue_term in issue_terms[:3]:
            queries.append(f"{base} {issue_term}")
    deduped: list[str] = []
    seen: set[str] = set()
    for query in queries:
        normalized_query = re.sub(r"\s+", " ", query).strip()
        if normalized_query and normalized_query.lower() not in seen:
            seen.add(normalized_query.lower())
            deduped.append(normalized_query)
    return deduped[:24]


def candidate_has_version_hint(record: PatchRecord, candidate: dict[str, Any]) -> bool:
    text = " ".join([
        str(candidate.get("parent_title") or ""),
        str(candidate.get("report_title") or ""),
        str(candidate.get("report_text") or ""),
    ])
    matched, _matched_version, _basis = exact_version_match(text, record.update_version, version_aliases(record.update_version))
    return matched


def reddit_search_feed_attempts(query: str) -> list[tuple[str, str]]:
    params = {
        "q": query,
        "restrict_sr": "1",
        "sort": "new",
        "t": "year",
    }
    encoded = urllib.parse.urlencode(params)
    return [
        ("reddit_search_www_atom", f"{REDDIT_SEARCH_RSS}?{encoded}"),
        ("reddit_search_old_atom", f"{REDDIT_OLD_SEARCH_RSS}?{encoded}"),
    ]


def reddit_listing_feed_attempts() -> list[tuple[str, str]]:
    return [
        ("reddit_new_www_atom", REDDIT_NEW_RSS),
        ("reddit_new_old_atom", REDDIT_OLD_NEW_RSS),
        ("reddit_hot_www_atom", REDDIT_HOT_RSS),
        ("reddit_hot_old_atom", REDDIT_OLD_HOT_RSS),
    ]


def reddit_search_queries(record: PatchRecord) -> list[str]:
    aliases = [record.update_version, *version_aliases(record.update_version)]
    queries: list[str] = []
    for alias in aliases:
        alias = str(alias or "").strip()
        if alias:
            queries.append(f'"{alias}"')
    normalized = normalize_davinci_version(record.update_version)
    if normalized.get("is_beta"):
        queries.extend([
            '"public beta 21"',
            '"21.0B"',
            '"21b1"',
            "davinci resolve public beta render",
            "davinci resolve public beta crash",
        ])
    else:
        queries.extend([
            '"DaVinci Resolve 21"',
            '"Resolve Studio 21"',
            "davinci resolve 21 crash",
            "davinci resolve 21 render",
        ])
    deduped: list[str] = []
    seen: set[str] = set()
    for query in queries:
        if query.lower() not in seen:
            seen.add(query.lower())
            deduped.append(query)
    return deduped


def known_watchlist_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return source_probe_candidates(record, context, errors, KNOWN_WATCHLIST)


def vendor_forum_search_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Under a ReturnService (the only way the collector reaches this adapter) every request is
    # admitted first: budget, spacing, host and robots.txt. Half a record's budget goes to
    # searches so that the threads they find can still be read. A direct call, with no service,
    # is a test or a probe script with a stubbed transport and behaves as it always did.
    service = _ACTIVE_RETURN_SERVICE if (_ACTIVE_RETURN_SERVICE is not None
                                         and _ACTIVE_RETURN_SERVICE.method_id == "vendor_forum_search") else None
    links: list[str] = []
    for term in forum_search_terms(record):
        params = urllib.parse.urlencode({"keywords": term, "terms": "all", "author": "", "sc": "1", "sf": "all"})
        url = f"{FORUM_SEARCH}?{params}"
        if service is not None and not service.admit(url, record_cap=max(1, service.per_record // 2)):
            if service.refused_reason:
                errors.append({"source_url": url, "reason": f"vendor_forum_search_blocked_or_failed:{service.refused_reason}"})
            break
        try:
            text = request_text(url)
        except Exception as exc:
            errors.append({"source_url": url, "reason": f"vendor_forum_search_blocked_or_failed:{error_reason(exc)}"})
            if blackmagic_error_is_access_limited(error_reason(exc)):
                break
            continue
        unusable_reason = blackmagic_forum_unusable_reason(text)
        if unusable_reason:
            errors.append({"source_url": url, "reason": f"vendor_forum_search_unusable:{unusable_reason}"})
            break
        links.extend(re.findall(r"href=\"(viewtopic\.php\?[^\"#]+t=\d+[^\"#]*)", text, flags=re.I))
    candidates: list[dict[str, Any]] = []
    for link in sorted(set(links))[:25]:
        source_url = urllib.parse.urljoin("https://forum.blackmagicdesign.com/", html.unescape(link))
        if service is not None and not service.admit(source_url):
            if service.refused_reason:
                errors.append({"source_url": source_url, "reason": f"vendor_forum_thread_fetch_failed:blocked:{service.refused_reason}"})
            break
        try:
            page = request_text(source_url)
        except Exception as exc:
            errors.append({"source_url": source_url, "reason": f"vendor_forum_thread_fetch_failed:{error_reason(exc)}"})
            continue
        unusable_reason = blackmagic_forum_unusable_reason(page)
        if unusable_reason:
            errors.append({"source_url": source_url, "reason": f"vendor_forum_thread_unusable:{unusable_reason}"})
            continue
        clean = clean_html(page)
        title = extract_title(page) or source_url
        candidates.append({
            "source_type": "blackmagic_forum",
            "source_name": "Blackmagic Design Community Forum",
            "source_url": source_url,
            "parent_title": title,
            "report_title": title,
            "report_text": clean[:4000],
            "source_date": extract_source_date(clean),
        })
    return candidates


# ONE FETCH PASS PER RUN. The board listing and its threads do not depend on which record is being
# evaluated, but this method used to fetch them again for EVERY record: 5 listing pages and up to 25
# threads. A scheduled run walks the 23 live records, so that was about 690 requests a run against one
# small forum (up to about 3,690 only when all 123 records, archived ones included, are targeted). The forum answered
# HTTP 429, and because records are walked newest-first, the refused records were the newest ones
# (10 of the 18 newest rows `blocked` on 2026-11-24). The pass is now made once per collector run and
# every record is evaluated against the same candidates: at most 30 requests a run, and no record is
# starved by an earlier record's requests.
#
# The cache is set by DavinciCollector.collect for the duration of one run and is None otherwise, so
# a direct call (a test, a probe) fetches exactly as before. A pass that had fetch failures hands the
# SAME failures to every record it serves: each record's row then says `partial` or `blocked`
# truthfully, because the pass that produced its candidates is the one that failed.
_CREATIVE_COW_RUN_CACHE: dict[tuple[Any, ...], tuple[list[dict[str, Any]], list[dict[str, Any]]]] | None = None


def creative_cow_forum_search_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cache = _CREATIVE_COW_RUN_CACHE
    if cache is None:
        return _creative_cow_fetch_pass(context, errors)
    key = (context.since, context.max_pages)
    if key not in cache:
        pass_errors: list[dict[str, Any]] = []
        cache[key] = (_creative_cow_fetch_pass(context, pass_errors), pass_errors)
    candidates, pass_errors = cache[key]
    errors.extend(dict(error) for error in pass_errors)
    return [dict(candidate) for candidate in candidates]


# A REFUSAL ENDS THE PASS. HTTP 403 and 429 are the forum saying stop, so the pass does not ask for
# the remaining listing pages or threads once it has heard one. A refused listing page ends the pass
# with no candidates; a refused thread ends the thread walk and keeps the candidates already read
# (the row then says `partial`). Other failures (timeouts, 5xx) are not a refusal and keep the walk
# going, as before.
_CREATIVE_COW_REFUSAL_STATUSES = frozenset({403, 429})


def _creative_cow_fetch_pass(context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    thread_urls: list[str] = []
    seen_urls: set[str] = set()
    for listing_url in creative_cow_listing_urls(context):
        try:
            text = request_text(listing_url)
        except Exception as exc:
            errors.append({"source_url": listing_url, "reason": f"creative_cow_listing_fetch_failed:{error_reason(exc)}"})
            if getattr(exc, "status", None) in _CREATIVE_COW_REFUSAL_STATUSES:
                return []
            continue
        links = creative_cow_thread_links(text)
        if not links:
            continue
        for link in links:
            url = canonical_creative_cow_thread_url(urllib.parse.urljoin(CREATIVE_COW_FORUM, link))
            key = url.lower()
            if url and key not in seen_urls:
                seen_urls.add(key)
                thread_urls.append(url)

    candidates: list[dict[str, Any]] = []
    for source_url in thread_urls[:25]:
        try:
            page = request_text(source_url)
        except Exception as exc:
            errors.append({"source_url": source_url, "reason": f"creative_cow_thread_fetch_failed:{error_reason(exc)}"})
            if getattr(exc, "status", None) in _CREATIVE_COW_REFUSAL_STATUSES:
                break
            continue
        candidate = creative_cow_thread_candidate(source_url, page)
        if not candidate:
            errors.append({"source_url": source_url, "reason": "creative_cow_thread_unparseable"})
            continue
        if context.since and candidate.get("source_date") and date_part(candidate.get("source_date")) < context.since:
            continue
        candidates.append(candidate)
    return candidates


def creative_cow_method_status(
    candidates: list[dict[str, Any]],
    accepted: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
    errors: list[dict[str, Any]],
) -> str:
    if candidates and errors:
        return "partial"
    if candidates:
        return "success"
    # A 403 is a refusal, not an unreadable answer. Python's reason text for it is "Forbidden", which
    # carries none of the generic blocked tokens, so without this it fell through to `broken`, a
    # status this method does not declare. Scoped to Creative COW; other callers are unchanged.
    if any(re.search(r":http_403_", str(error.get("reason") or "")) for error in errors):
        return "blocked"
    return method_status(candidates, accepted, rejected, errors)


def creative_cow_listing_urls(context: CollectorContext) -> list[str]:
    pages = max(1, context.max_pages)
    urls = [CREATIVE_COW_FORUM]
    for page in range(2, pages + 1):
        urls.append(urllib.parse.urljoin(CREATIVE_COW_FORUM, f"page/{page}/"))
    return urls


def creative_cow_thread_links(text: str) -> list[str]:
    links: list[str] = []
    for match in re.finditer(r"""href=["']([^"']*/forums/thread/[^"'#?]+/?)(?:[?#][^"']*)?["']""", text or "", flags=re.I):
        links.append(html.unescape(match.group(1)))
    return links


def canonical_creative_cow_thread_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if "creativecow.net" not in parsed.netloc.lower():
        return ""
    path = parsed.path
    match = re.match(r"^/forums/thread/([^/]+)/?", path, flags=re.I)
    if not match:
        return ""
    slug_part = match.group(1)
    return urllib.parse.urlunsplit(("https", "creativecow.net", f"/forums/thread/{slug_part}/", "", ""))


def creative_cow_thread_candidate(source_url: str, text: str) -> dict[str, Any] | None:
    canonical_url = canonical_creative_cow_thread_url(source_url)
    if not canonical_url:
        return None
    clean = clean_html(text)
    if not clean:
        return None
    title = extract_h1(text) or extract_meta_content(text, "og:title") or extract_title(text) or canonical_url
    title = clean_creative_cow_title(title)
    return {
        "source_type": CREATIVE_COW_SOURCE_TYPE,
        "source_name": CREATIVE_COW_SOURCE_NAME,
        "source_url": canonical_url,
        "parent_title": title,
        "report_title": title,
        "report_text": clean[:4000],
        "source_date": extract_creative_cow_source_date(text, clean),
    }


def clean_creative_cow_title(title: str) -> str:
    title = html.unescape(re.sub(r"\s+", " ", str(title or ""))).strip()
    title = re.sub(r"\s+[-|]\s+Creative COW.*$", "", title, flags=re.I).strip()
    return title


def extract_h1(text: str) -> str:
    match = re.search(r"<h1[^>]*>(.*?)</h1>", text or "", flags=re.I | re.S)
    return clean_html(match.group(1)) if match else ""


def extract_meta_content(text: str, property_name: str) -> str:
    pattern = rf"<meta[^>]+(?:property|name)=['\"]{re.escape(property_name)}['\"][^>]+content=['\"]([^'\"]+)['\"]"
    match = re.search(pattern, text or "", flags=re.I | re.S)
    if not match:
        pattern = rf"<meta[^>]+content=['\"]([^'\"]+)['\"][^>]+(?:property|name)=['\"]{re.escape(property_name)}['\"]"
        match = re.search(pattern, text or "", flags=re.I | re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def extract_creative_cow_source_date(raw_html: str, clean_text: str) -> str:
    for pattern in (
        r"<time[^>]+datetime=['\"]([^'\"]+)['\"]",
        r"<meta[^>]+(?:property|name)=['\"](?:article:published_time|date|dc.date)['\"][^>]+content=['\"]([^'\"]+)['\"]",
        r"<meta[^>]+content=['\"]([^'\"]+)['\"][^>]+(?:property|name)=['\"](?:article:published_time|date|dc.date)['\"]",
    ):
        match = re.search(pattern, raw_html or "", flags=re.I | re.S)
        if match:
            parsed = date_part(match.group(1))
            if parsed:
                return parsed
    month_names = (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
        "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sep", "Sept", "Oct", "Nov", "Dec",
    )
    month_pattern = "|".join(month_names)
    match = re.search(rf"\b({month_pattern})\s+(\d{{1,2}}),\s+(20\d{{2}})\b", clean_text or "", flags=re.I)
    if not match:
        return ""
    month_lookup = {
        "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
        "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
        "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
        "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
    }
    month = month_lookup.get(match.group(1).lower())
    if not month:
        return ""
    return datetime(int(match.group(3)), month, int(match.group(2)), tzinfo=timezone.utc).date().isoformat()


def blackmagic_error_is_access_limited(reason: str) -> bool:
    lowered = str(reason or "").lower()
    return any(token in lowered for token in ("blocked", "challenge", "waf", "captcha", "access_denied", "unusable"))


def forum_search_terms(record: PatchRecord) -> list[str]:
    version_terms: list[str] = []
    seen: set[str] = set()
    for term in [record.update_version, *version_aliases(record.update_version)]:
        term = re.sub(r"\s+", " ", str(term or "")).strip()
        if term and term.lower() not in seen:
            seen.add(term.lower())
            version_terms.append(term)
    queries = list(version_terms)
    for version_term in version_terms[:6]:
        for issue_term in FORUM_DISCOVERY_ISSUE_TERMS[:4]:
            queries.append(f"{version_term} {issue_term}")
    return queries[:24]


def web_search_candidates(record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    errors.append({
        "query": f"DaVinci Resolve {record.update_version} issue report",
        "reason": "web_search_adapter_disabled_in_phase_a",
    })
    return []


def reddit_candidate(data: dict[str, Any]) -> dict[str, Any]:
    created = data.get("created_utc")
    source_date = ""
    if isinstance(created, (int, float)):
        source_date = datetime.fromtimestamp(float(created), tz=timezone.utc).isoformat().replace("+00:00", "Z")
    permalink = str(data.get("permalink") or "")
    return {
        "source_type": "reddit_community_report",
        "source_name": SOURCE_NAME_REDDIT,
        "source_url": f"https://www.reddit.com{permalink}" if permalink.startswith("/") else str(data.get("url") or ""),
        "parent_title": str(data.get("title") or ""),
        "report_title": str(data.get("title") or ""),
        "report_text": " ".join([str(data.get("title") or ""), str(data.get("selftext") or "")]).strip(),
        "source_date": source_date,
    }


def reddit_feed_candidates(text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(text)
    candidates: list[dict[str, Any]] = []
    if root.tag.endswith("feed"):
        for entry in root.findall("{http://www.w3.org/2005/Atom}entry"):
            candidate = reddit_atom_entry_candidate(entry)
            if candidate:
                candidates.append(candidate)
        return candidates
    channel = root.find("channel")
    if channel is not None:
        for item in channel.findall("item"):
            candidate = reddit_rss_item_candidate(item)
            if candidate:
                candidates.append(candidate)
    return candidates


def reddit_atom_entry_candidate(entry: ET.Element) -> dict[str, Any] | None:
    title = xml_child_text(entry, "title")
    url = atom_entry_link(entry)
    if not reddit_source_url_is_usable(url):
        return None
    summary = xml_child_text(entry, "summary") or xml_child_text(entry, "content")
    source_date = xml_child_text(entry, "published") or xml_child_text(entry, "updated")
    text = clean_html(" ".join([title, summary]).strip())
    return {
        "source_type": "reddit_community_report",
        "source_name": SOURCE_NAME_REDDIT,
        "source_url": canonical_reddit_url(url),
        "parent_title": title,
        "report_title": title,
        "report_text": text[:4000],
        "source_date": source_date,
    }


def reddit_rss_item_candidate(item: ET.Element) -> dict[str, Any] | None:
    title = xml_child_text(item, "title")
    url = xml_child_text(item, "link")
    if not reddit_source_url_is_usable(url):
        return None
    description = xml_child_text(item, "description")
    source_date = normalize_feed_date(xml_child_text(item, "pubDate") or xml_child_text(item, "dc:date"))
    text = clean_html(" ".join([title, description]).strip())
    return {
        "source_type": "reddit_community_report",
        "source_name": SOURCE_NAME_REDDIT,
        "source_url": canonical_reddit_url(url),
        "parent_title": title,
        "report_title": title,
        "report_text": text[:4000],
        "source_date": source_date,
    }


def xml_child_text(parent: ET.Element, tag_name: str) -> str:
    if ":" in tag_name:
        tag_name = tag_name.split(":", 1)[1]
    for child in list(parent):
        if child.tag.split("}", 1)[-1] == tag_name:
            return "".join(child.itertext()).strip()
    return ""


def atom_entry_link(entry: ET.Element) -> str:
    fallback = ""
    for link in entry.findall("{http://www.w3.org/2005/Atom}link"):
        href = str(link.attrib.get("href") or "").strip()
        rel = str(link.attrib.get("rel") or "alternate").strip()
        if not href:
            continue
        if rel == "alternate":
            return href
        fallback = fallback or href
    return fallback


def reddit_source_url_is_usable(url: str) -> bool:
    parsed = urllib.parse.urlsplit(str(url or ""))
    return "reddit.com" in parsed.netloc.lower() and "/comments/" in parsed.path.lower()


def canonical_reddit_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    host = "www.reddit.com" if "reddit.com" in parsed.netloc.lower() else parsed.netloc
    return urllib.parse.urlunsplit(("https", host, parsed.path, "", ""))


def normalize_feed_date(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def reddit_post_candidate(url: str, source_name: str) -> dict[str, Any]:
    try:
        payload = request_reddit_json_with_fallback(reddit_post_attempts(url))
        post = (((payload or [{}])[0].get("data") or {}).get("children") or [{}])[0].get("data") or {}
        candidate = reddit_candidate(post)
    except SourceAccessError:
        feed_candidates = request_reddit_feed_with_fallback(reddit_post_feed_attempts(url))
        if not feed_candidates:
            raise SourceAccessError("reddit_post_feed_empty")
        candidate = feed_candidates[0]
    candidate["source_name"] = source_name or SOURCE_NAME_REDDIT
    candidate["source_url"] = url
    return candidate


def reddit_post_attempts(url: str) -> list[tuple[str, str]]:
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path.rstrip("/")
    if path.endswith(".json"):
        path = path[:-5].rstrip("/")
    json_path = f"{path}/.json"
    attempts: list[tuple[str, str]] = []
    token = os.getenv("REDDIT_BEARER_TOKEN")
    if token:
        oauth_path = path
        attempts.append(("reddit_post_oauth", urllib.parse.urlunsplit(("https", "oauth.reddit.com", oauth_path, "", ""))))
    attempts.extend([
        ("reddit_post_www_json", urllib.parse.urlunsplit(("https", "www.reddit.com", json_path, "", ""))),
        ("reddit_post_old_json", urllib.parse.urlunsplit(("https", "old.reddit.com", json_path, "", ""))),
    ])
    post_id = reddit_post_id(url)
    if post_id:
        compact_path = f"/r/{REDDIT_SUBREDDIT}/comments/{post_id}/.json"
        attempts.extend([
            ("reddit_post_www_comments_json", urllib.parse.urlunsplit(("https", "www.reddit.com", compact_path, "", ""))),
            ("reddit_post_old_comments_json", urllib.parse.urlunsplit(("https", "old.reddit.com", compact_path, "", ""))),
        ])
    return attempts


def reddit_post_feed_attempts(url: str) -> list[tuple[str, str]]:
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path.rstrip("/")
    if path.endswith(".rss"):
        path = path[:-4].rstrip("/")
    attempts = [
        ("reddit_post_www_atom", urllib.parse.urlunsplit(("https", "www.reddit.com", f"{path}/.rss", "", ""))),
        ("reddit_post_old_atom", urllib.parse.urlunsplit(("https", "old.reddit.com", f"{path}/.rss", "", ""))),
        ("reddit_post_www_rss_suffix", urllib.parse.urlunsplit(("https", "www.reddit.com", f"{path}.rss", "", ""))),
        ("reddit_post_old_rss_suffix", urllib.parse.urlunsplit(("https", "old.reddit.com", f"{path}.rss", "", ""))),
    ]
    post_id = reddit_post_id(url)
    if post_id:
        compact_path = f"/r/{REDDIT_SUBREDDIT}/comments/{post_id}"
        attempts.extend([
            ("reddit_post_www_comments_atom", urllib.parse.urlunsplit(("https", "www.reddit.com", f"{compact_path}/.rss", "", ""))),
            ("reddit_post_old_comments_atom", urllib.parse.urlunsplit(("https", "old.reddit.com", f"{compact_path}/.rss", "", ""))),
        ])
    return attempts


def reddit_post_id(url: str) -> str:
    parts = [part for part in urllib.parse.urlsplit(url).path.split("/") if part]
    for idx, part in enumerate(parts):
        if part == "comments" and idx + 1 < len(parts):
            candidate = parts[idx + 1].strip()
            if re.fullmatch(r"[A-Za-z0-9_]+", candidate):
                return candidate
    return ""


def source_probe_candidates(
    record: PatchRecord,
    context: CollectorContext,
    errors: list[dict[str, Any]],
    probes: tuple[dict[str, str], ...],
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for probe in probes:
        if "reddit.com" in probe["source_url"]:
            if not reddit_access_authorized():
                continue  # AUX D2: watchlist hydration of a Reddit post is a Reddit request
            try:
                candidates.append(reddit_post_candidate(probe["source_url"], probe.get("source_name", "")))
            except Exception as exc:
                errors.append({"source_url": probe["source_url"], "reason": f"reddit_post_fetch_failed:{error_reason(exc)}"})
            continue
        try:
            text = request_text(probe["source_url"])
        except Exception as exc:
            errors.append({"source_url": probe["source_url"], "reason": f"probe_fetch_failed:{error_reason(exc)}"})
            continue
        title = extract_title(text) or probe["source_url"]
        clean = clean_html(text)
        candidates.append({
            "source_type": probe["source_type"],
            "source_name": probe["source_name"],
            "source_url": probe["source_url"],
            "parent_title": title,
            "report_title": title,
            "report_text": clean[:4000],
            "source_date": extract_source_date(clean),
        })
    return candidates


def method_status(
    candidates: list[dict[str, Any]],
    accepted: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
    errors: list[dict[str, Any]],
) -> str:
    if accepted and errors:
        return "partial"
    if accepted:
        return "success"
    if candidates and errors:
        return "partial"
    if candidates and rejected:
        return "no_results"
    if errors:
        reasons = " ".join(str(error.get("reason") or "") for error in errors).lower()
        if any(token in reasons for token in ("blocked", "challenge", "waf", "captcha", "access_denied", "rate_limited", "http_429", "429", "too many requests")):
            return "blocked"
        if "unusable" in reasons or "source_returned_non_forum_content" in reasons or "source_unusable_response" in reasons:
            return "low_confidence"
        return "broken"
    return "no_results"


def blocked_reason_from_errors(errors: list[dict[str, Any]]) -> str:
    if not errors:
        return ""
    counts: dict[str, int] = {}
    for error in errors:
        reason = str(error.get("reason") or "fetch_failed")
        counts[reason] = counts.get(reason, 0) + 1
    return "; ".join(
        f"{reason} x{count}" if count > 1 else reason
        for reason, count in counts.items()
    )


def method_notes(method_id: str) -> str:
    notes = {
        "known_watchlist": "Temporary seed/calibration fallback. Specific known report URLs are fetched and passed through the same deterministic evidence gates, but this must not be the primary long-term DaVinci discovery method.",
        "reddit_search": "Subreddit search discovers candidate posts; RSS/Atom candidates are prefiltered to exact version hints, and accepted rows still require exact version/date/report gates.",
        "creative_cow_forum_search": "Creative COW DaVinci Resolve forum listing discovers public thread URLs, fetches specific threads, and passes candidates through exact version/date/report gates. This is community/creator evidence, not official vendor evidence.",
        "vendor_forum_search": "Blackmagic forum search uses exact version aliases plus issue-language terms to discover candidate threads; accepted rows still require exact version/date/report gates.",
        "web_search": "Reserved fallback discovery method; no adapter is configured in Phase A.",
    }
    return notes.get(method_id, "")


def row_from_candidate(record: PatchRecord, candidate: dict[str, Any], captured_at: str) -> dict[str, Any]:
    parts = [
        ("parent_title", str(candidate.get("parent_title") or "")),
        ("report_title", str(candidate.get("report_title") or "")),
        ("report_text", str(candidate.get("report_text") or "")),
    ]
    report_text = " ".join(value for _name, value in parts)
    # The bare-integer noise rule belongs HERE, in the version decision itself, not in a later
    # gate: patch_version_matched / matched_version / match_basis must all be false together, so a
    # refused row never asserts a version match it cannot demonstrate. `apply_consensus_to_records`
    # reads patch_version_matched as an acceptance input.
    matched, matched_version, basis, m_start, m_end = davinci_version_match_span(
        report_text, record.update_version)
    # The exact occurrence the matcher accepted, retained so the row carries its own evidence: the
    # stored excerpt is truncated and on its own cannot show which occurrence established the match.
    provenance = match_provenance(parts, m_start, m_end) if matched else {}
    # Classification sees the title and the body SEPARATELY, so the reporter's own headline can
    # outweigh a passing body mention. Acceptance above still reads the joined text.
    titles = [str(candidate.get(name) or "").strip() for name in ("report_title", "parent_title")]
    heading = " ".join(dict.fromkeys(title for title in titles if title))
    theme, workflow_area, platform, severity, sentiment = classify(
        heading, str(candidate.get("report_text") or ""))
    row = make_evidence_row(
        product_id=PRODUCT_ID,
        update_version=record.update_version,
        source_type=str(candidate.get("source_type") or "community_report"),
        source_name=str(candidate.get("source_name") or "Community report"),
        source_url=str(candidate.get("source_url") or ""),
        parent_title=str(candidate.get("parent_title") or ""),
        report_title=str(candidate.get("report_title") or ""),
        report_text=str(candidate.get("report_text") or ""),
        captured_at=captured_at,
        source_date=date_part(candidate.get("source_date")),
        target_release_date=date_part(record.update_published_at),
        patch_version_matched=matched,
        matched_version=matched_version,
        match_basis=basis,
        counted=False,
        exclusion_reason=None,
        issue_theme=theme,
        workflow_area=workflow_area,
        platform=platform,
        severity=severity,
        sentiment=sentiment,
        row_id=f"{PRODUCT_ID}-{slug(record.update_version)}-{slug(str(candidate.get('source_type') or 'source'))}-{slug(str(candidate.get('source_url') or ''))}",
        matched_text=provenance.get("matched_text", ""),
        matched_field=provenance.get("matched_field", ""),
        matched_context=provenance.get("matched_context", ""),
    )
    gated = apply_acceptance_gates(row, report_text=report_text)
    if gated.get("counted") is True and is_stable_record(record.update_version) and beta_context_present(report_text):
        gated["counted"] = False
        gated["exclusion_reason"] = "beta_context_for_stable_record"
    if gated.get("counted") is True and not davinci_product_match(report_text):
        gated["counted"] = False
        gated["exclusion_reason"] = "missing_davinci_product_context"
    if gated.get("counted") is True and is_stable_record(record.update_version) and conflicting_stable_major_context(record.update_version, report_text):
        gated["counted"] = False
        gated["exclusion_reason"] = "conflicting_davinci_version_context"
    if gated.get("counted") is True and not davinci_strong_issue_match(report_text):
        gated["counted"] = False
        gated["exclusion_reason"] = "not_a_real_issue_report"
    # RELEASE-LINE IDENTITY. A bare version ("21") is also the name of the whole 21 line, so its
    # record collects every report that names the line. A report whose text names an exact point
    # release of that line ("21.1", "21.0.3") has said which release it is about: it is evaluated
    # for that release's own record, and it is never counted on the line page. Strictly narrowing:
    # this can only refuse a row the gates above accepted (lib.davinci_release_line).
    if gated.get("counted") is True and stated_point_releases(
            report_text, record.update_version, versions_on_disk(GENERATED_DIR)):
        gated["counted"] = False
        gated["exclusion_reason"] = REASON_POINT_RELEASE_NAMED
    return gated


def davinci_product_match(text: str) -> bool:
    return bool(PRODUCT_CONTEXT_RE.search(text or "") or VERSIONED_DAVINCI_CONTEXT_RE.search(text or ""))


def is_stable_record(version: str) -> bool:
    normalized = normalize_davinci_version(version)
    return bool(normalized.get("major_version")) and normalized.get("is_beta") is False


def beta_context_present(text: str) -> bool:
    return bool(BETA_CONTEXT_RE.search(text or ""))


def conflicting_stable_major_context(version: str, text: str) -> bool:
    normalized = normalize_davinci_version(version)
    major = int(normalized.get("major_version") or 0)
    if not major:
        return False
    for match in DAVINCI_VERSION_CONTEXT_RE.finditer(text or ""):
        try:
            matched_major = int(match.group(1))
        except (TypeError, ValueError):
            continue
        if matched_major != major:
            return True
    return False


def davinci_strong_issue_match(text: str) -> bool:
    return bool(DAVINCI_STRONG_ISSUE_RE.search(text or ""))


def error_reason(exc: Exception) -> str:
    if isinstance(exc, SourceAccessError):
        return exc.reason
    return type(exc).__name__


# DaVinci's published theme vocabulary: the same themes, areas and severities as the if-chain this
# replaces, in the same priority order (the first rule wins a tied score). What changed is that the
# words are matched on word boundaries, scored, and weighted toward the reporter's own title. The
# old substring chain read "lag" inside "flag" and "install" inside every "I installed 20.3", and
# took the theme from whichever rule came first anywhere in the text.
_DAVINCI_THEME_RULES: tuple[ec.ThemeRule, ...] = (
    # Both cues within 120 characters, in either order. The old chain accepted "magic mask" at the
    # start of a long body and "crash" at the end of it as one claim.
    ec.ThemeRule("magic mask crash", "color grading / Magic Mask", "high", "magic_mask",
                 re.compile(r"(?:\bmagic\s+mask\b(?=[\s\S]{0,120}?\bcrash\w*\b)"
                            r"|\bcrash\w*\b(?=[\s\S]{0,120}?\bmagic\s+mask\b))", re.I)),
    # `negatable`: a DENIED crash ("no crash since the update") is not evidence of one. "won't open"
    # and "does not open" are how a failure is reported, and a negation inside the rule's own match
    # is never read as a denial.
    ec.ThemeRule("startup or application crash", "application stability", "high", "crash",
                 re.compile(r"\b(?:crash\w*|won't\s+open|does\s+not\s+open)\b", re.I),
                 negatable=True),
    ec.ThemeRule("render/export failure", "render/export", "medium", "render",
                 re.compile(r"\b(?:decode\w*|render\w*|export\w*)\b", re.I)),
    ec.ThemeRule("performance regression", "timeline / GPU performance", "medium", "performance",
                 re.compile(r"\b(?:performance|lag(?:s|gy|ging|ged)?|slow\w*)\b", re.I)),
    ec.ThemeRule("compatibility issue", "plugins / codecs", "medium", "compatibility",
                 re.compile(r"\b(?:plugin\w*|codec\w*)\b", re.I)),
    ec.ThemeRule("install issue", "installation", "medium", "install",
                 re.compile(r"\b(?:install\w*|uninstall\w*|reinstall\w*)\b", re.I)),
)
# An out-of-vocabulary severity silently un-counts a row downstream; refuse the table instead.
ec.validate_rules(_DAVINCI_THEME_RULES)

# The replaced chain's substring triggers, verbatim. Sentiment still follows THEM, not the scored
# theme -- see `ec.legacy_substring_sentiment`.
_DAVINCI_SENTIMENT_TRIGGERS = ("crash", "won't open", "does not open", "decode", "render", "export",
                               "gpu", "performance", "lag", "slow", "plugin", "codec", "install")


def classify(heading: str, body: str) -> tuple[str, str, str, str, str]:
    """(theme, workflow_area, platform, severity, sentiment) for one DaVinci report.

    PLATFORM is positive operating-system evidence or `unknown` (`ec.resolve_platform`). The old
    scan returned the first of windows/mac/linux found anywhere: "mac" inside "machine" read as
    macOS, a Fusion "Spline window" as Windows, and a report titled "[Linux] ..." whose body
    mentioned windows was published as a Windows report.

    SENTIMENT IS UNCHANGED, exactly: it is what the old chain returned for the same text --
    `negative` when any of its substring triggers appears, `moderate` otherwise -- even where the
    scored theme now differs. It is verdict-bearing, so the scorer cannot reach it.
    """
    verdict = ec.score_themes(heading, body, _DAVINCI_THEME_RULES)
    platform = ec.resolve_platform(body, heading=heading).label
    sentiment = ec.legacy_substring_sentiment(f"{heading} {body}", _DAVINCI_SENTIMENT_TRIGGERS)
    if verdict is None:
        return "unspecified issue", "general DaVinci Resolve workflow", platform, "medium", sentiment
    return verdict.theme, verdict.area, platform, verdict.severity, sentiment


def extract_title(text: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.I | re.S)
    if not match:
        return ""
    return html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()


def clean_html(text: str) -> str:
    text = re.sub(r"(?is)<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_source_date(text: str) -> str:
    match = re.search(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+([A-Z][a-z]{2})\s+(\d{1,2}),\s+(20\d{2})", text)
    if not match:
        return ""
    month = {
        "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
        "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
    }.get(match.group(1))
    if not month:
        return ""
    return datetime(int(match.group(3)), month, int(match.group(2)), tzinfo=timezone.utc).date().isoformat()


def rejection_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        reason = str(row.get("exclusion_reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return counts


def format_rejection_counts(rows: list[dict[str, Any]]) -> str:
    counts = rejection_counts(rows)
    return ", ".join(f"{reason}={count}" for reason, count in sorted(counts.items()))


def record_needs_count_update(record: PatchRecord, count: int) -> bool:
    data, _body = load_front_matter_and_body(record.path)
    for key in ("confirmed_patch_specific_report_count", "update_report_count"):
        value = data.get(key)
        if value not in (None, ""):
            try:
                return int(value) != count
            except (TypeError, ValueError):
                return True
    return count != 0


def apply_consensus_writeback(update_version: str) -> bool:
    from apply_consensus_to_records import _index_generated_records, apply_collector_record_fields, run_dry_run

    records_index = _index_generated_records()
    results = run_dry_run(
        evidence_path=EVIDENCE_PATH,
        product_id_filter=PRODUCT_ID,
        is_candidate_mode=False,
        records_index=records_index,
        write_requested=True,
    )
    matches = [item for item in results if item["update_version"] == update_version]
    if len(matches) != 1 or not matches[0].get("would_write"):
        return False
    result = matches[0]
    # The dry-run already resolved this group's record by CANONICAL identity
    # (apply_consensus_to_records._result_for_group -> records_index.get(patch_key(pid, ver, build))),
    # so reuse that resolution instead of re-deriving a key here. Re-deriving is what broke: the index
    # has been keyed by the identity TRIPLE since #58 (4fe9e415), while this 2-tuple predates it and
    # therefore misses every record. Reusing the resolved path also guarantees the write lands on the
    # same record the gates were evaluated against, and is build-exact for free. Fail closed when the
    # group resolved to no record -- never fall back to a version-level pick.
    record_rel = result.get("matched_generated_record_path")
    if not record_rel:
        return False
    record_path = ROOT / record_rel
    fields = dict(result["proposed_fields_if_written"])
    data, _body = load_front_matter_and_body(record_path)
    comparable = {k: v for k, v in fields.items() if k != "status_events_append"}
    if all(data.get(k) == v for k, v in comparable.items()):
        return False
    # Report whether bytes actually changed, not merely that we reached the write.
    # `comparable` above always differs (proposed_fields carries a fresh record_last_updated), so
    # the early-exit never fires; the collector boundary then recomputes substantiveness EXCLUDING
    # that timestamp and can legitimately write nothing. Returning True regardless would report
    # record_updated for a no-op -- and in the OBS caller it would suppress the count fallback that
    # runs only `if not record_updated`.
    return bool(apply_collector_record_fields(record_path, fields)["write_plan"]["fields"])
