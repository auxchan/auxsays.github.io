"""Shared Adobe Acrobat (Reader + Acrobat Pro) COMMUNITY-EVIDENCE collector.

One config-driven `ProductCollector` serves BOTH editions. It is registered per edition
(`AdobeAcrobatCollector(READER_ID)` and `(PRO_ID)`), so each instance discovers, filters,
and writes evidence for exactly one `product_id`. Because consensus writeback is keyed by
`(product_id, update_version)`, Reader and Pro (which share the same DC build number) can
NEVER cross-contaminate.

Doctrine (fail-closed, deterministic, no AI/manual dependency):
- Multi-method discovery: Adobe Community search (HTML) + Reddit (shared `reddit_source`).
  Each method emits diagnosable method health; a blocked method degrades and the run
  continues.
- A community report counts ONLY when it passes, in order: exact-edition attribution →
  exact current DC-build version match → specific thread/post URL → source date on/after
  the official release date → a concrete post-install user-facing issue → not an official
  announcement/release-note. Every gate failure records a precise `exclusion_reason`.
- Edition attribution never guesses: bare "Acrobat"/"Adobe Acrobat"/"PDF app"/bare "Reader"
  fail closed; the opposite edition is `wrong_product`; only an explicit both-editions report
  counts for both (with explicit `applicability`). The forum category Adobe Community files a post
  under never establishes product or edition: it can only REFUSE, and only in the shared-DC-build
  fallback, which never places a post on the edition its forum rules out (acrobat_forum_rules_out).
- Official ingestion / release notes are NEVER counted as community evidence.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import unescape
from typing import Any
from urllib.error import HTTPError, URLError

from . import reddit_source
from lib.reddit_access_policy import (
    POLICY_NOTE as REDDIT_POLICY_NOTE,
    POLICY_REASON as REDDIT_POLICY_REASON,
    reddit_access_authorized,
)
from . import runtime_budget as rb
from lib import evidence_classification as ec
from lib.rejection_ledger import attach_rejections
from lib.acrobat_build_roles import (
    acrobat_target_outcome,
    builds_named as _builds_named,
    normalize_builds as _normalize_builds,
)
from lib.target_outcome import AFFECTED as OUTCOME_AFFECTED
from lib.collector_write_surface import ACROBAT_TIER2_PATH, ACROBAT_TIER3_PATH

# Active RuntimeBudget for the collector currently running (set by AdobeAcrobatCollector.collect). Safe as
# a module global because collectors run strictly serially (no concurrent repository writes / requests).
_ACTIVE_BUDGET: Any = None
# {host: requests sent} for the collector invocation in progress; reset by AdobeAcrobatCollector.collect.
# Module global for the same reason as _ACTIVE_BUDGET: collectors run strictly serially.
_REQUEST_COUNTS: dict[str, int] = {}
# The Adobe Community + Algolia request ceiling of the collector invocation in progress (None outside one);
# set and reset by AdobeAcrobatCollector.collect, like _ACTIVE_BUDGET. The walk stops before a record that
# could cross it; this is the backstop for a record that costs more than MAX_REQUESTS_PER_RECORD (only the
# retired methods, behind their re-test flag, can): a request past the ceiling is refused unsent.
_REQUEST_CEILING: int | None = None
# True from the end of a record that sent an Adobe request until the next record starts, which then pauses
# first. Process-wide on purpose: the first Reader record waits after the last Pro record too.
_PAUSE_DUE = False
# THE ZERO-REQUEST PROBE (lib/acrobat_probe). What the primary search of the record in progress returned:
# each query's `nbHits`, the distinct topic ids received and the ids sent to getTopics. Filled from
# responses already in hand, read and cleared by the collector after the record. It never sends a
# request and never changes an order, a cut or a gate. Every line that feeds it ends in
# `# probe-telemetry`; the tests strip exactly those lines and require the same requests, in the same
# order, with the same bodies, and the same results.
_PROBE: dict[str, Any] | None = None


def _probe_reset() -> None:
    global _PROBE
    _PROBE = None


def _probe_begin() -> None:
    global _PROBE
    _PROBE = {"nbhits": [], "found": [], "fetched": [], "evaluated": [], "prerelease": []}


def _probe_query(data: Any) -> None:
    """One Algolia query's `nbHits` (None for a failed query or a response that does not state it)."""
    try:
        if _PROBE is not None:
            from lib.acrobat_probe import nbhits_of  # noqa: PLC0415
            _PROBE["nbhits"].append(nbhits_of(data))
    except Exception:  # noqa: BLE001 -- telemetry must never fail the collection
        pass


def _probe_ids(found: list[int], fetched: list[int]) -> None:
    if _PROBE is not None:
        _PROBE["found"], _PROBE["fetched"] = list(found), list(fetched)


def _probe_topic(topic: Any, kind: str) -> None:
    """One fetched topic's fate before acceptance: "evaluated" (handed to the gates) or "prerelease" (its
    opening post predates the release, dropped here). A fetched id in neither had no usable topic."""
    try:
        if _PROBE is not None:
            from lib.acrobat_probe import topic_id_of  # noqa: PLC0415
            tid = topic_id_of(topic)
            if tid is not None:
                _PROBE[kind].append(tid)
    except Exception:  # noqa: BLE001 -- telemetry must never fail the collection
        pass


def acrobat_version_aliases(version: str) -> tuple[str, ...]:
    """Other spellings of THIS build that mean the same build, and nothing else.

    Acrobat's Help > About dialog shows the year-prefixed form -- 2026.001.21789 for the build the
    release notes call 26.001.21789 -- and that is the string admins copy verbatim into a post. The
    matcher saw two different versions and refused the report. This is a spelling alias, not a
    loosening: the trailing build number must still be exactly this record's.

    Four further spellings were measured in the live corpus, each written by a real reporter about
    a build AUXSAYS tracks. Every one is a rewriting of THIS record's own digits -- none widens
    what counts as a match, and none is taught to any other product:

      25.1.20982      installer / file-version form: Adobe drops the leading zeros of the middle
                      group, and its own installer filenames use it.
      25.1.20982.0    the same, with the 4th component Windows file properties append.
      25.001.20997.0  the CANONICAL form with that 4th component -- "(Version 25.001.20997.0)" is
                      what Acrobat's own about-box copies to the clipboard. Listed explicitly
                      rather than left to the matcher, because ".0" there is a real version
                      component and the boundary rule must keep rejecting ".1" as a DIFFERENT build.
      26.001 21691    space where the second dot belongs -- a typo common enough to appear twice.
      2500121208      no separators at all: how AUSST deployment paths and RUM output write it.

    The BARE TAIL ("21208") is deliberately NOT an alias. It is five digits with no structure, so
    it collides with error codes, ticket numbers and ordinary quantities; `names_any_tracked_build`
    may treat it as a refusal cue precisely because a false match there is cheap, but confirming
    Level-1 evidence on it would not be.
    """
    text = str(version or "").strip()
    match = re.fullmatch(r"(\d{2})\.(\d{3})\.(\d{4,6})", text)
    if not match:
        return ()
    major, mid, tail = match.groups()
    short = str(int(mid))
    return (
        f"20{major}.{mid}.{tail}",      # 2026.001.21789   Help > About
        f"{major}.{short}.{tail}",      # 25.1.20982       installer / file version
        f"{major}.{short}.{tail}.0",    # 25.1.20982.0     Windows file properties
        f"{major}.{mid}.{tail}.0",      # 25.001.20997.0   Acrobat's own about-box text
        f"{major}.{mid} {tail}",        # 26.001 21691     space for the second dot
        f"{major}{mid}{tail}",          # 2500121208       AUSST / RUM, no separators
    )


def record_applicability(record: Any) -> tuple[str, ...]:
    """The editions Adobe ships THIS build to, as the record itself states.

    Read from the record's front matter rather than assumed: the Acrobat adapter derives
    `applicability` from the release-note text and narrows it when Adobe says an update is
    edition-specific. Falling back to an EMPTY tuple matters -- a record that does not declare
    shared applicability gets no shared-build attribution at all.
    """
    try:
        data, _body = load_front_matter_and_body(record.path)
    except Exception:
        return ()
    declared = data.get("applicability")
    if not isinstance(declared, list):
        return ()
    return tuple(str(item).strip() for item in declared if str(item).strip())



# Acrobat STANDARD named as the product the reporter is running. Requires a product-ish context
# ("updating to Acrobat Standard 26.x", "Acrobat Standard crashes"), so a licensing sentence like
# "signs in with a Pro or Standard license" is untouched -- that is a different claim.
_STANDARD_PRODUCT_RE = re.compile(
    r"\b(?:adobe\s+)?acrobat\s+standard\b(?!\s+licen)", re.I)


def _tracked_builds_named(text: str, product_id: str, target: str,
                          tracked: list[str] | None = None) -> set[str]:
    """Every build AUXSAYS tracks for this product that appears in the report, in ANY spelling.

    Deliberately scoped to TRACKED builds rather than anything version-shaped: a post is full of
    numbers -- dates, error codes, OS versions -- and only a real patch identity should make a
    report ambiguous about which patch it is about.

    Alias-aware: the version matcher accepts a build through its spellings ("26.1.21691",
    "2026.001.21771"), so this set must see the same spellings. Reading only the canonical string
    let a report that named a SECOND build in installer form pass as a single-build report.
    """
    versions = list(tracked) if tracked is not None else [
        str(record.update_version or "").strip() for record in generated_records(product_id)]
    target = str(target or "").strip()
    if target and target not in versions:
        versions.append(target)
    return _builds_named(_normalize_builds(text or "", versions, acrobat_version_aliases), versions)

def _newest_first(records: list[Any]) -> list[Any]:
    """Most recently released patch first.

    `generated_records` returns the corpus sorted by FILENAME, and every filename is date-prefixed,
    so the natural order is oldest-first: 2015 before 2026. This collector is bounded by a
    wall-clock budget and stops mid-corpus when it expires, so oldest-first meant it re-scraped
    2015-2017 patches on every run and never reached the current ones. Measured before this change:
    44 of the 48 Acrobat records released since 2025-12-01 had NEVER been attempted by any method,
    and the situation was getting worse, because each backfilled historical record inserts AHEAD of
    the recent tail.

    Reversing the order does not create budget, it spends it where a reader is actually looking.
    Old records keep whatever remains, and they are the ones that already carry evidence.
    Deterministic: ties break on version so two runs walk the same order.
    """
    return sorted(records,
                  key=lambda r: (str(getattr(r, "update_published_at", "") or ""),
                                 str(getattr(r, "update_version", "") or "")),
                  reverse=True)


def _now() -> datetime:
    """The instant the rotation orders against. A function so a replay can pin it."""
    return datetime.now(timezone.utc)


def _retired_methods_enabled() -> bool:
    """Re-enable the two blocked fallback methods, for a one-off reachability re-test.

    Off by default. A transport that is blocked from CI today may not be tomorrow, and the way to
    find out is a deliberate probe, not a permanent tax on every record of every run.
    """
    import os  # noqa: PLC0415
    return str(os.environ.get("AUXSAYS_ACROBAT_RETIRED_METHODS") or "").strip().lower() in {
        "1", "true", "yes", "on"}


# This module IS the Acrobat safety authority the tiering adapter re-applies. Passing it in by
# reference keeps the rules in one place -- a second copy inside lib/ would be free to drift.
_SAFETY: Any = None


def _set_active_budget(budget: Any) -> None:
    global _ACTIVE_BUDGET
    _ACTIVE_BUDGET = budget
from .base import (
    CollectorContext,
    EVIDENCE_PATH,
    FIRST_POST_ONLY,
    PatchRecord,
    ProductCollector,
    ROOT,
    append_evidence_rows,
    finalize_method_health_delta,
    counted_rows,
    date_part,
    exact_version_match,
    first_post_excerpt_span,
    generated_records,
    load_front_matter_and_body,
    load_method_health,
    make_evidence_row,
    method_health_row,
    METHOD_HEALTH_PATH,
    rejection_reason_counts,
    slug,
    source_url_is_specific,
    utc_now,
)

READER_ID = "adobe-acrobat-reader"
PRO_ID = "adobe-acrobat-pro"
ACROBAT_PRODUCT_IDS = (READER_ID, PRO_ID)

# The two published tier files. Per-product, deliberately: cross-product isolation would
# otherwise rest on a Liquid `where` filter, and that filter has already failed silently once
# via Float coercion of a numeric-looking key.
# (Defined in lib.collector_write_surface, so the runner can declare them without importing this module.)
TIER2_PATH = ACROBAT_TIER2_PATH
TIER3_PATH = ACROBAT_TIER3_PATH

ADOBE_COMMUNITY_SOURCE_TYPE = "adobe_community_bug_report"
REDDIT_SOURCE_TYPE = "reddit_community_report"

ADOBE_SEARCH_URL = (
    "https://community.adobe.com/t5/forums/searchpage/tab/message"
    "?advanced=false&allow_punctuation=false&q={query}&page={page}"
)
# --- inSided/Algolia keyless JSON discovery (reachable from CI; the /t5 HTML search
#     endpoint above is CloudFront-blocked from datacenter IPs, but these JSON endpoints
#     are not). searchToken issues an anonymous, secured Algolia search key; the Algolia
#     query returns thread hits (topic id + title + body + date); getTopics returns the
#     authoritative canonical URL + full first-post content for a batch of topic ids.
ADOBE_SEARCH_TOKEN_URL = "https://community.adobe.com/search/searchToken"
ADOBE_GET_TOPICS_URL = "https://community.adobe.com/search/getTopics"
ALGOLIA_QUERY_URL_TMPL = "https://{app_id}-dsn.algolia.net/1/indexes/{index}/query"
MAX_ALGOLIA_QUERIES = 3
MAX_ALGOLIA_HITS_PER_QUERY = 8
MAX_TOPICS_PER_RECORD = 20
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AUXSAYS-patch-intelligence/1.0; +https://auxsays.com)",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "close",
}
JSON_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "close",
}
MAX_SEARCH_QUERIES = 3
MAX_SEARCH_PAGES = 1

# --- edition attribution (never inferred) ------------------------------------
# Explicit product names PLUS the unambiguous macOS bundle identifiers that appear in
# crash logs (com.adobe.Acrobat.Pro == Acrobat Pro; com.adobe.Reader == Reader). The bundle
# id is a precise, non-inferred edition signal -- it is NOT a loosening of the exact-edition
# rule; a Pro crash report often carries com.adobe.Acrobat.Pro but never the literal phrase
# "Acrobat Pro". Bare "com.adobe.Acrobat" (no .Pro/.Reader) stays ambiguous and is not added.
READER_RE = re.compile(r"\b(?:adobe\s+)?acrobat\s+reader(?:\s+dc)?\b|\badobe\s+reader\b|\breader\s+dc\b|\bcom\.adobe\.reader\b", re.I)
# The `dc pro` alternative used to REQUIRE the word "Adobe" in front of it, while the `pro dc`
# alternative above has always treated that prefix as optional. So "Adobe Acrobat DC Pro" was Pro
# and bare "Acrobat DC Pro" -- which is how people actually write it -- was not: it missed
# PRO_RE, missed READER_RE, hit ACROBAT_BARE_RE, fell through to generic_acrobat_without_edition,
# and the shared-DC-build fallback then published an explicitly Pro report on the READER page.
# Reader 15.009.20071 counted exactly one report and it was "Acrobat DC Pro will not update
# beyond ..." (AUX-027).
PRO_RE = re.compile(r"\b(?:adobe\s+)?acrobat\s+pro(?:\s+dc)?\b|\b(?:adobe\s+)?acrobat\s+dc\s+pro\b|\bcom\.adobe\.acrobat\.pro\b", re.I)
ACROBAT_BARE_RE = re.compile(r"\b(?:adobe\s+)?acrobat\b", re.I)
# A licensing/entitlement TIER context: an edition name here denotes the license the user
# holds, not the patched product. E.g. "signs in with an Acrobat Pro or Standard license",
# "Reader switches to licensed Acrobat mode", "Pro or Standard mode". This lets a report whose
# only Pro mention is a license state (the failing product being Reader) be classified
# Reader-only instead of shared. Narrow on purpose -- it does not match a plain "Acrobat Pro
# crashes" failure report (no license/entitlement/"Pro or Standard" tier language nearby).
_LICENSE_TIER_RE = re.compile(
    r"licen[sc]e|licen[sc]ed|subscription|entitlement"
    r"|acrobat\s+standard|standard\s+or\s+(?:acrobat\s+)?pro|pro\s+or\s+(?:acrobat\s+)?standard"
    r"|signs?\s+in\s+with|switch(?:es|ed|ing)?\s+to\s+(?:licensed|pro\b|standard)",
    re.I,
)
_LICENSE_WINDOW = 45  # chars of context on each side of an edition mention

EDITION_CONFIG: dict[str, dict[str, Any]] = {
    READER_ID: {
        "software": "Adobe Acrobat Reader",
        "subreddits": ("Acrobat", "Adobe", "pdf"),
        "query_products": ("Acrobat Reader", "Adobe Acrobat Reader"),
    },
    PRO_ID: {
        "software": "Adobe Acrobat Pro",
        "subreddits": ("Acrobat", "Adobe", "pdf"),
        "query_products": ("Acrobat Pro", "Adobe Acrobat Pro"),
    },
}

# --- concrete post-install issue (Acrobat-specific) --------------------------
# Terminal "failure" verbs allowing common suffixes (fails/failed/failure/errors/...).
_F = r"(?:fail(?:s|ed|ure)?|error(?:s|ed)?|broke|broken|invalid|problem|issue)"
ACROBAT_STRONG_ISSUE_RE = re.compile(
    # "crash", "crashes", "crashed" were accepted but "crashING" was not, so the single most
    # common way a person titles an Acrobat crash report -- "Acrobat DC (26.001.21529) crashing
    # with eSignatures" -- was refused as not-a-real-issue after passing every other gate.
    r"\b(?:crash(?:e[sd]|ing)?"
    # "won't print" was accepted; "will not print" and "does not print" were not, though they are
    # the same claim written out. Both forms take the same verb list, so neither widens what
    # counts as a failure -- they only stop the matcher depending on a contraction.
    r"|(?:won'?t|will\s+not|do(?:es)?\s+not|doesn'?t|cannot|can'?t)\s+"
    r"(?:open|launch|install|start|print|save|load|sign|update|respond)"
    r"|stopped\s+(?:print|work|respond|open|load|sav)\w*"
    r"|(?:fail(?:s|ed|ure)?|unable)\s+to\s+(?:install|update|open|launch|print|sign|save|load|activate)"
    rf"|install(?:ation)?\s+{_F}"
    rf"|update\s+{_F}"
    rf"|print(?:ing)?\s+(?:{_F}|regression|blank)"
    r"|(?:pdf|render(?:ing)?|display)\s+(?:blank|broken|garbled|corrupt|wrong|not\s+render)"
    r"|form(?:s|\s+field)?\s+(?:broke|broken|not\s+work|fail(?:s|ed|ure)?|blank)"
    rf"|(?:signature|signing|certificate)\s+{_F}"
    r"|freeze[sd]?|frozen|hang(?:s|ing)?|not\s+responding|high\s+(?:cpu|memory)|memory\s+leak"
    r"|corrupt(?:ed|ion)?|data\s+loss"
    rf"|deploy(?:ment)?\s+{_F}|licens(?:e|ing)\s+{_F}|activation\s+{_F}"
    r"|(?:plugin|add-?in|extension)\s+(?:broke|broken|not\s+work|crash(?:e[sd])?|incompat\w*)"
    r"|regression|broke\s+after|broken\s+after|stopped\s+working\s+after|no\s+longer\s+works)\b",
    re.I,
)
# Three real post-update reports passed every other gate and were refused as
# not-a-real-issue: a performance regression ("incredibly laggy" scrolling), a present-tense failure
# ("the Share window constantly stops working") and a persistence report ("updated to 26.001.21691
# but this hasn't fixed this issue"). "a new bug has occurred" is the reporter naming a regression in
# so many words. These terms count only in a STATEMENT: "Does 26.001.21691 fix the stutter?" asks,
# it does not report, and the question form was the one false accept the probes found. A wider
# variant -- "(tool|option) missing/gone", "window blank" -- was measured and rejected: it accepted
# a UI-relocation question and a sign-in tip.
ACROBAT_STATEMENT_ISSUE_RE = re.compile(
    r"\b(?:lagg(?:y|ing)|sluggish|stutter(?:s|ing)?"
    r"|stops\s+(?:print|work|respond|open|load|sav)\w*"
    r"|(?:has|have|did)n['’]?t\s+fix(?:ed)?|(?:did|has|have)\s+not\s+fix(?:ed)?"
    r"|new\s+bug\s+(?:has\s+)?(?:occurred|appeared|been\s+introduced|was\s+introduced))\b",
    re.I,
)
_SENTENCE_RE = re.compile(r"[^.!?]+[.!?]*")
ACROBAT_NON_REPORT_RE = re.compile(
    r"\b(release\s+notes|what'?s\s+new|announcing|announcement|new\s+feature|feature\s+request|"
    r"please\s+add|would\s+be\s+nice|pric(?:e|ing)|subscription\s+cost|too\s+expensive|refund|"
    r"how\s+do\s+i|how\s+to)\b",
    re.I,
)
_GENUINE_FAILURE_RE = re.compile(r"\b(crash|fail|broke|broken|error|corrupt|freeze|hang|regression|not\s+responding)\b", re.I)

# --- vendor authority: official information is not user consensus -------------
# Adobe publishes its OWN release announcements and support documents as ordinary community
# threads, from accounts the platform ranks like any other member. There is nothing structural to
# key on: the evidence schema stores no author/rank/role/post-type field at all, and source_type,
# source_name and sentiment are constant across every stored Acrobat row. (The platform's own
# rank.name == "Adobe Employee" flag rides on LAST posts and was observed firing on none of the
# fetchable openers, both vendor threads included -- but that is a network observation, not
# something this repo can assert.) So authority has to be read off what the post IS.
#
# Deliberately NOT cancellable by _GENUINE_FAILURE_RE: a release announcement enumerates the
# defects it fixes, so a failure word is EXPECTED in vendor prose. That cancellation is precisely
# how "Adobe Acrobat and Reader DC - June 2021 Update Release" was counted as three user reports.
#
# TITLE-anchored, and only the title. A member titles a thread with the symptom they hit; only the
# publisher titles one as the release itself. Two properties make the title safe to read where the
# body is not:
#   * a title is short and is stored whole, so what this rule sees in production is exactly what the
#     corpus lets us audit. The BODY is not: collection passes ~6000 chars (`_clean_html(...)[:6000]`
#     at the fetch sites) while `report_text_excerpt` keeps only 280, an ~18x gap, so any body rule
#     is validated against ~5% of its real input.
#   * on the /t5 path the body is the whole thread page with every reply concatenated -- post
#     boundaries are already destroyed by _clean_html -- so body prose cannot be attributed to the
#     opening author at all.
#
# Deliberately NOT cancellable by _GENUINE_FAILURE_RE: a release announcement enumerates the defects
# it fixes, so a failure word is EXPECTED in vendor prose. That cancellation is precisely how
# "Adobe Acrobat and Reader DC - June 2021 Update Release" was counted as three user reports.
ACROBAT_VENDOR_ANNOUNCEMENT_TITLE_RE = re.compile(
    r"\b(?:update\s+release|release\s+notes?|what'?s\s+new|announc\w+"
    r"|(?:is|are)\s+now\s+available|release\s+is\s+now|new\s+release)\b",
    re.I,
)
# ...cancelled when the TITLE ITSELF states a problem or asks a question. Several of the tokens
# above carry no vendor semantics at all -- "update release", "new release" and "is now available"
# are ordinary English, and the last is Acrobat's own updater dialog string, which a member will
# quote. Without this, "Crashes since the June update release" and "New release 21.005.20048 breaks
# printing" were both refused as vendor-authored: 10 of 10 realistic member titles destroyed.
#
# This does NOT reopen the cancellation the announcement rule was written to defeat. That one was
# body-scoped, and an announcement's BODY enumerates the defects it fixes, so failure words there
# are expected. A publisher's TITLE names the release ("Adobe Acrobat and Reader DC - June 2021
# Update Release") and carries no symptom or question; a member's title states what broke.
ACROBAT_MEMBER_TITLE_CUE_RE = re.compile(
    r"\?"
    r"|\b(?:crash\w*|fail\w*|broke\w*|break\w*|error\w*|corrupt\w*|freez\w*|hang\w*|stuck"
    r"|regress\w*|bug|bugs|issue\w*|problem\w*|glitch\w*|loop|lag\w*|slow|blank|missing|lost"
    r"|not\s+responding|won'?t|will\s+not|can'?t|cannot|unable|doesn'?t|does\s+not|don'?t"
    r"|no\s+longer|stopped|stops|refus\w*|denied|help|anyone\s+else)\b",
    re.I,
)

# NOT IMPLEMENTED, deliberately: Adobe support documents ("Problem : ... Solution: ...").
# One is counted today (thread 1288217, adobe-acrobat-pro 21.005.20058) and stays counted. A
# Problem/Solution text rule was built, measured and REJECTED: `problem:` occurs mid-sentence in
# ordinary member prose ("keep running into a problem: I'm getting the error" -- four such rows are
# counted right now), the true positive's own label sits mid-run at offset 147 so no start-anchor
# separates them, and whitespace is already collapsed so no line anchor exists. Every narrowing
# tried either lost the one true positive or kept refusing real reports. That trade is not
# recoverable: `append_evidence_rows` builds `seen_urls` from ALL rows regardless of `counted`, so a
# genuine report once stamped vendor-authored is never re-collected. Prefer counting one vendor
# document to permanently destroying real user reports. Reopen only with an author/role signal.


def acrobat_vendor_authority(title: str, text: str) -> str:
    """Vendor-authority reason for this post, or '' when it reads as a member report.

    Returns a stable reason token; never raises. Refuses exactly one shape: a title that uses
    announcement vocabulary AND states no problem of its own. `text` is accepted for call-site
    symmetry and is deliberately NOT read; see the note above on why body prose is not a sound
    authority signal on this platform.

    The refusal is narrow ON PURPOSE, because it is irreversible: `append_evidence_rows` builds its
    dedupe sets from ALL rows regardless of `counted`, so a member report refused here is never
    re-collected. Missing a vendor announcement costs one over-counted report; refusing a member
    costs that report permanently. When those trade against each other, miss the announcement.
    """
    text_title = str(title or "")
    if not ACROBAT_VENDOR_ANNOUNCEMENT_TITLE_RE.search(text_title):
        return ""
    if ACROBAT_MEMBER_TITLE_CUE_RE.search(text_title):
        return ""
    return "vendor_release_announcement"


# --- specific Adobe Community thread/message URL -----------------------------
_ADOBE_THREAD_RE = re.compile(r"/t5/[^/]+/[^/]+/(?:td-p|m-p|idi-p)/\d+", re.I)
_ADOBE_BUG_RE = re.compile(r"/bug-reports?[-\w]*/[\w%-]+/\d+", re.I)
# New inSided platform: a specific thread is /{board}-{boardId}/{slug}-{topicId} (two path
# segments, trailing numeric topic id). Board roots (/questions-9) and categories (/acrobat-7)
# have no second slug-id segment and are correctly rejected.
#
# The board segment may itself contain hyphens ("/bug-reports-601/", the Adobe bug board the
# Premiere lane already accepts) or be a percent-encoded localized board name ("/%E8%B3%AA%E5%95%8F-114/",
# the Japanese questions board). Both are thread URLs of the same platform; the old segment rule
# (letters and digits only) refused them as unspecific. A member profile ("/members/<name>-<id>")
# and a category root ("/acrobat-7") still have no second slug-id segment and are still refused.
_ADOBE_QUESTIONS_RE = re.compile(
    r"^/(?:[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*|(?:%[0-9a-f]{2})+)-\d+/[a-z0-9%\-]+-\d+/?$", re.I)
_HREF_RE = re.compile(r'href=["\'](https?://community\.adobe\.com[^"\']+)["\']', re.I)
_TAG_RE = re.compile(r"(?is)<(script|style|noscript).*?</\1>|<[^>]+>")
_OG_TITLE_RE = re.compile(r"""<meta\s+property=["']og:title["']\s+content=["']([^"']+)["']""", re.I)
_H1_RE = re.compile(r"(?is)<h1[^>]*>(.*?)</h1>")
_TITLE_RE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")


class AcrobatCommunityAccessError(RuntimeError):
    def __init__(self, reason: str, *, status: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


def _has_non_license_mention(text: str, edition_re: "re.Pattern[str]") -> bool:
    """True when the edition has at least one PRODUCT-level mention -- i.e. a mention that is
    not merely a licensing/entitlement tier state. If every mention sits in a license context,
    the edition is not the patched product and is not attributed."""
    for match in edition_re.finditer(text or ""):
        window = text[max(0, match.start() - _LICENSE_WINDOW): match.end() + _LICENSE_WINDOW]
        if not _LICENSE_TIER_RE.search(window):
            return True
    return False


def acrobat_edition_attribution(text: str, product_id: str) -> tuple[bool, str, str, str | None]:
    """Deterministic, non-inferred edition attribution.

    Returns (attributed, matched_alias, applicability_csv, exclusion_reason). A report counts
    for an edition only when that edition is explicitly named AS THE PATCHED PRODUCT. Merely
    mentioning an edition as a licensing tier (e.g. "signs in with an Acrobat Pro license",
    "Reader switches to licensed Acrobat mode") does not attribute the patch failure to it, so
    a Reader update whose only Pro reference is a later license transition is Reader-only, not
    shared. Shared applicability requires BOTH editions to have a real product-level mention;
    bare Acrobat / bare Reader / the opposite edition fail closed.
    """
    text = text or ""
    reader_attributed = bool(READER_RE.search(text)) and _has_non_license_mention(text, READER_RE)
    pro_attributed = bool(PRO_RE.search(text)) and _has_non_license_mention(text, PRO_RE)
    if reader_attributed and pro_attributed:
        return True, "acrobat reader + acrobat pro", f"{READER_ID},{PRO_ID}", None
    if product_id == READER_ID:
        if reader_attributed:
            return True, "acrobat reader", READER_ID, None
        if pro_attributed:
            return False, "", "", "wrong_product"
    if product_id == PRO_ID:
        if pro_attributed:
            return True, "acrobat pro", PRO_ID, None
        if reader_attributed:
            return False, "", "", "wrong_product"
    if ACROBAT_BARE_RE.search(text):
        return False, "", "", "generic_acrobat_without_edition"
    return False, "", "", "missing_product_attribution"


# Forum category: an exclusion only. It never supplies product or edition (product identity comes from
# the text); it only stops the shared-DC-build fallback placing a post on the edition its forum rules out.
ACROBAT_FORUM_RULES_OUT: dict[str, str] = {
    "acrobat": READER_ID,
    "acrobat reader": PRO_ID,
}


def _forum_key(category: Any) -> str:
    return " ".join(str(category or "").lower().split())


def acrobat_forum_rules_out(category: Any, product_id: str) -> bool:
    """True when the post's forum category names the OTHER tracked edition than ``product_id``.

    Consulted only by the shared-DC-build fallback (text with no edition). A missing or unknown
    category rules nothing out, so a candidate without one is decided exactly as before.
    """
    return ACROBAT_FORUM_RULES_OUT.get(_forum_key(category)) == product_id


def acrobat_strong_issue_match(text: str) -> bool:
    lowered = (text or "").lower()
    if not ACROBAT_STRONG_ISSUE_RE.search(lowered) and not any(
            ACROBAT_STATEMENT_ISSUE_RE.search(sentence) and not sentence.rstrip().endswith("?")
            for sentence in _SENTENCE_RE.findall(lowered)):
        return False
    if ACROBAT_NON_REPORT_RE.search(lowered) and not _GENUINE_FAILURE_RE.search(lowered):
        return False
    return True


def acrobat_url_is_specific(url: str) -> bool:
    parsed = urllib.parse.urlparse(url or "")
    if "community.adobe.com" not in parsed.netloc.lower():
        return False
    path = parsed.path.lower()
    # "/product-announcements-12/..." does not contain the substring "/announcement", and the wider
    # board rule above would otherwise admit it; a vendor announcement board is never a member report.
    if ("/announcement" in path or "announcements-" in path
            or path.rstrip("/").endswith(("/search", "/searchpage"))):
        return False
    return bool(_ADOBE_THREAD_RE.search(path) or _ADOBE_BUG_RE.search(path) or _ADOBE_QUESTIONS_RE.match(path))


def _url_specific(url: str, source_type: str) -> bool:
    """Adobe Community requires a specific thread/message/bug URL (stricter than base's
    generic community.adobe.com fallback); Reddit and other hosts use the shared gate."""
    if source_type == ADOBE_COMMUNITY_SOURCE_TYPE:
        return acrobat_url_is_specific(url)
    return source_url_is_specific(url)


# What a report is ABOUT, scored rather than first-match.
#
# The previous rule was a bare substring scan in a fixed order with `crash` checked LAST, over the
# whole ~6000-character body. Two consequences, both measured on published rows: "sign" matched
# "de-SIGN", "SIGN in" and "signature pad", and any mention of printing anywhere -- including in a
# workaround the reporter had tried -- won outright. 59 of 63 counted rows whose own TITLE says
# crash/freeze/hang published a different theme, and that theme is the sentence the patch page
# prints as "Current reports mention ...".
#
# Three changes: word boundaries, the reporter's own TITLE weighted far above the body, and stability
# scored alongside everything else instead of last.
#
# The rules now carry the shared ThemeRule type and the shared scorer, so one implementation of
# "score word-boundary rules, title weighted above body, best match wins" serves both Adobe
# collectors. The WORDS, their ORDER and the weight are unchanged -- the five shipped checks below
# Part F are the proof of that -- and the TABLE stays here, because Acrobat's taxonomy names
# Acrobat workflows and feeds a different published sentence than Premiere's.
_THEME_RULES: tuple[ec.ThemeRule, ...] = (
    # `negatable`: an explicitly DENIED crash is not evidence of a crash. Only this rule opts in,
    # and only plain denials suppress -- "won't launch" is matched BY this pattern and is a failure
    # report, so an inability modal must never be read as a denial.
    ec.ThemeRule("crash or launch failure", "application stability", "high",
                 "crash", re.compile(r"\b(?:crash\w*|freez\w*|hang(?:s|ing|ed)?|not\s+responding|"
                                     r"appcrash|fails?\s+to\s+launch|won'?t\s+(?:launch|start|open))\b", re.I),
                 negatable=True),
    ec.ThemeRule("printing regression", "printing", "high",
                 "print", re.compile(r"\b(?:print\w*|printer|print\s+queue|spooler)\b", re.I)),
    ec.ThemeRule("signing/certificate failure", "e-signatures", "high",
                 "sign", re.compile(r"\b(?:e-?sign\w*|signature\w*|signing|certificat\w*|digital\s+id)\b", re.I)),
    ec.ThemeRule("form behavior regression", "forms", "high",
                 "form", re.compile(r"\b(?:form\s+field\w*|fillable|form\w*)\b", re.I)),
    ec.ThemeRule("install/update failure", "deployment", "high",
                 "install", re.compile(r"\b(?:install\w*|uninstall\w*|deploy\w*|msi|silent\s+update|"
                                       r"update\s+fail\w*|patch\s+fail\w*)\b", re.I)),
    ec.ThemeRule("PDF rendering regression", "PDF rendering", "high",
                 "render", re.compile(r"\b(?:render\w*|blank\s+page|garbled|corrupt\w*|display\s+issue)\b", re.I)),
    ec.ThemeRule("browser/plugin handoff failure", "browser integration", "medium",
                 "browser", re.compile(r"\b(?:browser|plugin|plug-in|add-?in|extension|edge|chrome|firefox)\b", re.I)),
    ec.ThemeRule("performance regression", "performance", "medium",
                 "perf", re.compile(r"\b(?:high\s+cpu|memory\s+leak|slow\w*|sluggish|performance)\b", re.I)),
)
ec.validate_rules(_THEME_RULES)
# Everything after one of these headings is what the reporter has ALREADY TRIED, not what failed.
#
# `steps to reproduce:` USED to be in this list and was removed, for two independent reasons.
#
# It is not the same kind of heading. Troubleshooting notes and workarounds describe things that did
# NOT fail; reproduction steps are often the clearest affirmative description of the failure in the
# whole report, so truncating them discards the best evidence rather than noise.
#
# And it never worked. The alternation sat inside a group closed by `\b`, and that boundary followed
# the literal `:` -- so it could only match when a word character came immediately after the colon.
# Measured: "Steps to reproduce: open the file" did NOT match the shipped pattern, while
# "steps to reproduce:open" did. The cue was unreachable for every realistic phrasing, which is why
# removing it changes no stored classification. Keeping it would have been a latent trap: anyone
# fixing the boundary later would have silently switched on truncation nobody had evaluated.
_TRIED_SPLIT_RE = re.compile(
    r"(?is)\b(?:troubleshooting|already\s+tried|things?\s+i(?:'ve)?\s+tried|what\s+i(?:'ve)?\s+tried|"
    r"work\s?around)\b")


def acrobat_classify(text: str, title: str = "") -> tuple[str, str, str, str, str]:
    """(theme, workflow_area, platform, severity, sentiment) for one report."""
    body = str(text or "")
    heading = str(title or "")
    if not heading:
        # No title supplied: treat the first line as one, which is how these candidates are built.
        heading = body.splitlines()[0][:200] if body.strip() else ""
    # Whatever the heading turned out to be, it stops at the point the reporter starts listing what
    # they already tried -- otherwise a one-line post carries its own workaround into the title.
    heading = _TRIED_SPLIT_RE.split(heading, maxsplit=1)[0]
    scored_body = _TRIED_SPLIT_RE.split(body, maxsplit=1)[0]

    # Platform was the same ordered membership scan Premiere used: the first token found anywhere
    # won and stopped the loop, so `windows` beat a stated macOS whenever the word appeared --
    # including as a UI noun, and including inside an unfilled "[Windows 11 / macOS version]"
    # template. The shared resolver requires POSITIVE operating-system evidence and returns
    # `unknown` when two platforms are named, because one evidence row is one person's one machine.
    # It is given the same text as before: `body` here is already the deduped
    # parent_title + report_title + report_text concatenation built by the caller.
    platform = ec.resolve_platform(body).label

    verdict = ec.score_themes(heading, scored_body, _THEME_RULES)
    if verdict is None:
        return "unspecified Acrobat issue", "Acrobat workflow", platform, "medium", "negative"
    return verdict.theme, verdict.area, platform, verdict.severity, "negative"


# --- HTTP (Adobe Community) ---------------------------------------------------

def _count_request(url: str) -> None:
    host = urllib.parse.urlsplit(url).netloc.lower()
    _REQUEST_COUNTS[host] = _REQUEST_COUNTS.get(host, 0) + 1


def _is_adobe_host(host: str) -> bool:
    """Adobe Community (its pages, searchToken, getTopics) and the Algolia index it searches through.
    Takes a URL's netloc; an explicit port (`community.adobe.com:443`) is still that host."""
    host = host.lower().rpartition("@")[2].partition(":")[0]
    return host == "adobe.com" or host.endswith(".adobe.com") or host.endswith(".algolia.net")


def _adobe_requests_sent() -> int:
    """Adobe Community + Algolia requests sent so far by the collector invocation in progress."""
    return sum(n for host, n in _REQUEST_COUNTS.items() if _is_adobe_host(host))


def _refuse_past_ceiling(url: str) -> None:
    if (_REQUEST_CEILING is not None and _is_adobe_host(urllib.parse.urlsplit(url).netloc)
            and _adobe_requests_sent() >= _REQUEST_CEILING):
        raise AcrobatCommunityAccessError("request_ceiling")


def _pause_between_records(seconds: float, budget: Any) -> float:
    """Sleep `seconds` (never past the collector's discovery deadline) and return what was slept.

    The sleep goes through this module's `time` global, looked up at call time. A lock-box replay serves
    this module's clock from the recording and answers the sleep at once, so a replay never waits, and
    the clock values after the pause are the recorded ones."""
    wait = rb.budget_capped_sleep(seconds, budget)
    if wait > 0:
        time.sleep(wait)
    return wait


def _bounded_fetch(url: str, *, budget: Any, headers: dict[str, str], data: bytes | None, method: str | None,
                   max_bytes: int, family: str) -> tuple[int, str, str]:
    """Hard-bounded (total wall-clock deadline, byte-capped) Acrobat Community/Algolia fetch. Converts a
    method-budget breach into an AcrobatCommunityAccessError so it flows through the existing degradation
    path (method-health survives)."""
    _refuse_past_ceiling(url)
    try:
        budget.note_request()
    except rb.MethodBudgetExhausted as exc:
        raise AcrobatCommunityAccessError(f"budget_{exc.reason}") from exc
    # Counted once the request is actually sent (a budget refusal above sends nothing), by host, so
    # each record's method-health row and the run's coverage event carry the MEASURED Adobe cost.
    _count_request(url)
    try:
        resp = rb.bounded_request(url, budget=budget, endpoint_family=family, headers=headers, data=data, method=method, max_bytes=max_bytes)
    except rb.RequestDeadlineExceeded as exc:
        raise AcrobatCommunityAccessError("request_deadline") from exc
    except rb.BudgetError as exc:
        raise AcrobatCommunityAccessError(f"network_{exc.reason}") from exc
    content_type = resp.headers.get("Content-Type", "") if resp.headers is not None else ""
    return resp.status, content_type, resp.body.decode("utf-8", errors="replace")


def _request_text(url: str, timeout: int = 30, max_bytes: int = 800000) -> str:
    if _ACTIVE_BUDGET is not None:
        status, content_type, body = _bounded_fetch(url, budget=_ACTIVE_BUDGET, headers=HEADERS, data=None,
                                                    method=None, max_bytes=max_bytes, family="adobe_community_html")
        signature = _blocked_signature(body, status=status, content_type=content_type)
        if signature != "none":
            raise AcrobatCommunityAccessError(signature, status=status)
        return body
    _refuse_past_ceiling(url)
    req = urllib.request.Request(url, headers=HEADERS)
    _count_request(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status = getattr(response, "status", None)
            content_type = response.headers.get("Content-Type", "")
            body = response.read(max_bytes).decode("utf-8", errors="replace")
    except HTTPError as exc:
        try:
            body = exc.read(8000).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            body = ""
        raise AcrobatCommunityAccessError(_blocked_signature(body, status=exc.code), status=exc.code) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise AcrobatCommunityAccessError(f"network_{type(exc).__name__}") from exc
    signature = _blocked_signature(body, status=status, content_type=content_type)
    if signature != "none":
        raise AcrobatCommunityAccessError(signature, status=status)
    return body


def _blocked_signature(text: str, *, status: int | None = None, content_type: str = "") -> str:
    lowered = (text or "").lower()
    if status in {401, 403}:
        return "blocked"
    if status == 429 or "rate limit" in lowered or "too many requests" in lowered:
        return "rate_limited"
    if "captcha" in lowered:
        return "captcha_challenge"
    if "access denied" in lowered or "request blocked" in lowered:
        return "blocked"
    if "checking your browser" in lowered or "cloudflare" in lowered:
        return "browser_challenge"
    if not text:
        return "empty_body"
    return "none"


def _error_is_blocked(exc: Exception) -> bool:
    reason = getattr(exc, "reason", type(exc).__name__).lower()
    return any(token in reason for token in ("blocked", "challenge", "captcha", "rate_limited", "http_401", "http_403", "http_429"))


def _request_json(url: str, *, headers: dict[str, str], data: bytes | None = None, timeout: int = 30, max_bytes: int = 1200000) -> Any:
    """GET (or POST when ``data`` is given) a JSON endpoint, raising AcrobatCommunityAccessError
    with a block/rate-limit/network signature on failure so method health degrades honestly."""
    method = "POST" if data is not None else "GET"
    if _ACTIVE_BUDGET is not None:
        status, _content_type, body = _bounded_fetch(url, budget=_ACTIVE_BUDGET, headers=headers, data=data,
                                                     method=method, max_bytes=max_bytes, family="adobe_algolia")
        if status in {401, 403, 429}:
            raise AcrobatCommunityAccessError(_blocked_signature(body, status=status), status=status)
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise AcrobatCommunityAccessError("invalid_json") from exc
    _refuse_past_ceiling(url)
    req = urllib.request.Request(url, headers=headers, data=data, method=method)
    _count_request(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status = getattr(response, "status", None)
            body = response.read(max_bytes).decode("utf-8", errors="replace")
    except HTTPError as exc:
        raise AcrobatCommunityAccessError(f"http_{exc.code}_{_blocked_signature('', status=exc.code)}", status=exc.code) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise AcrobatCommunityAccessError(f"network_{type(exc).__name__}") from exc
    if status in {401, 403, 429}:
        raise AcrobatCommunityAccessError(_blocked_signature(body, status=status), status=status)
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise AcrobatCommunityAccessError("invalid_json") from exc


def _clean_html(html_text: str) -> str:
    return re.sub(r"\s+", " ", unescape(_TAG_RE.sub(" ", html_text or ""))).strip()


def _extract_title(html_text: str) -> str:
    for pattern in (_OG_TITLE_RE, _H1_RE, _TITLE_RE):
        match = pattern.search(html_text or "")
        if match:
            title = unescape(_TAG_RE.sub(" ", match.group(1))).strip()
            title = re.sub(r"\s*[-|]\s*Adobe (?:Community|Support Community).*$", "", title).strip()
            if title:
                return title
    return ""


def _canonical_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url or "")
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return urllib.parse.urlunsplit(("https", parsed.netloc.lower(), parsed.path.rstrip("/"), "", ""))


# --- discovery methods --------------------------------------------------------

def _search_queries(edition: dict[str, Any], version: str) -> list[str]:
    queries: list[str] = []
    for product in edition["query_products"]:
        queries.append(f'"{product} {version}"')
    return queries[:MAX_SEARCH_QUERIES]


def adobe_community_search_candidates(
    edition: dict[str, Any], record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for query in _search_queries(edition, record.update_version):
        for page in range(1, min(MAX_SEARCH_PAGES, max(1, context.max_pages)) + 1):
            url = ADOBE_SEARCH_URL.format(query=urllib.parse.quote(query), page=page)
            try:
                html_text = _request_text(url)
            except Exception as exc:  # noqa: BLE001
                errors.append({"source_url": url, "reason": f"adobe_community_search_fetch_failed:{getattr(exc, 'reason', type(exc).__name__)}"})
                if _error_is_blocked(exc):
                    return candidates
                break
            for link in _HREF_RE.findall(html_text):
                canonical = _canonical_url(link)
                if not canonical or not acrobat_url_is_specific(canonical) or canonical.lower() in seen:
                    continue
                seen.add(canonical.lower())
                try:
                    thread_html = _request_text(canonical)
                except Exception as exc:  # noqa: BLE001
                    errors.append({"source_url": canonical, "reason": f"adobe_community_thread_fetch_failed:{getattr(exc, 'reason', type(exc).__name__)}"})
                    if _error_is_blocked(exc):
                        return candidates
                    continue
                title = _extract_title(thread_html)
                text = _clean_html(thread_html)[:6000]
                candidates.append({
                    "source_type": ADOBE_COMMUNITY_SOURCE_TYPE,
                    "source_name": "Adobe Community",
                    "source_url": canonical,
                    "parent_title": title,
                    "report_title": title,
                    "report_text": text,
                    "source_date": "",
                })
    return candidates


def _algolia_search_queries(edition: dict[str, Any], version: str) -> list[str]:
    """Exact-version, product-constrained Algolia queries (quoted so the token is matched as
    a phrase). No site: operator is needed -- the anonymous searchToken already scopes the
    index to the Adobe community forums.

    Three queries, the same number as before, so Adobe requests per record do not change:
      1. the build + this edition's name          ("26.003.22110" "Acrobat Pro")
      2. the build alone                          ("26.003.22110")
      3. the build as Acrobat's Help > About box prints it ("2026.003.22110")
    The third used to be a second product phrase ("Adobe Acrobat Pro"), which only ever matches
    a subset of query 1. People paste the about-box string, and the acceptance matcher already
    accepts it as this build (acrobat_version_aliases), but the search was never asked for it:
    for 26.003.22110 the about-box query returned 61 posts and its first eight shared none with
    the canonical query's first eight.
    """
    queries = [f'"{version}" "{edition["query_products"][0]}"', f'"{version}"']
    help_about = acrobat_version_aliases(version)[:1]  # "20YY.mmm.ttttt"; () for a non-DC version
    queries.extend(f'"{alias}"' for alias in help_about)
    return queries[:MAX_ALGOLIA_QUERIES]


def _opening_post_matched(hit: dict[str, Any]) -> bool:
    """True when Algolia says the query matched this hit's TITLE or OPENING POST.

    A hit whose only match is in a reply (`reply`, `answer`) or in the category name cannot name
    the build where acceptance reads it -- the opening post -- so it is ranked after the ones that
    can. Read from the response's own `_highlightResult`; a hit without one is treated as not
    known to match, which only moves it later in the queue, never out of it.
    """
    highlight = hit.get("_highlightResult")
    if not isinstance(highlight, dict):
        return False
    return any(isinstance(highlight.get(field), dict)
               and highlight[field].get("matchLevel") not in (None, "", "none")
               for field in ("title", "first_post"))


def _algolia_credentials(errors: list[dict[str, Any]]) -> dict[str, str] | None:
    """Fetch the anonymous inSided/Algolia search credentials (app id, secured search key,
    index) from the keyless /search/searchToken endpoint. Returns None (with a recorded error)
    when the endpoint is blocked or the payload is incomplete."""
    try:
        data = _request_json(ADOBE_SEARCH_TOKEN_URL, headers=JSON_HEADERS)
    except Exception as exc:  # noqa: BLE001
        errors.append({"source_url": ADOBE_SEARCH_TOKEN_URL, "reason": f"adobe_search_token_fetch_failed:{getattr(exc, 'reason', type(exc).__name__)}"})
        return None
    payload = data if isinstance(data, dict) else {}
    app_id = str(payload.get("client_id") or "").strip()
    key = str(payload.get("token") or "").strip()
    indexes = payload.get("availableIndexes")
    index = str(indexes[0]).strip() if isinstance(indexes, list) and indexes else ""
    if not (app_id and key and index):
        errors.append({"source_url": ADOBE_SEARCH_TOKEN_URL, "reason": "adobe_search_token_incomplete"})
        return None
    return {"app_id": app_id, "key": key, "index": index}


def _algolia_search(creds: dict[str, str], query: str, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    url = ALGOLIA_QUERY_URL_TMPL.format(app_id=urllib.parse.quote(creds["app_id"]), index=urllib.parse.quote(creds["index"]))
    headers = {**JSON_HEADERS, "X-Algolia-Application-Id": creds["app_id"], "X-Algolia-API-Key": creds["key"], "Content-Type": "application/json"}
    body = json.dumps({"params": urllib.parse.urlencode({"query": query, "hitsPerPage": MAX_ALGOLIA_HITS_PER_QUERY})}).encode("utf-8")
    try:
        data = _request_json(url, headers=headers, data=body)
    except Exception as exc:  # noqa: BLE001
        errors.append({"source_url": url, "reason": f"adobe_algolia_search_failed:{getattr(exc, 'reason', type(exc).__name__)}"})
        _probe_query(None)  # probe-telemetry
        return []
    _probe_query(data)  # probe-telemetry
    hits = data.get("hits") if isinstance(data, dict) else None
    return [h for h in hits if isinstance(h, dict)] if isinstance(hits, list) else []


def _get_topics(topic_ids: list[int], errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Batch-fetch authoritative topic records (canonical URL + full first-post content + date)
    for the discovered topic ids from the keyless /search/getTopics endpoint."""
    if not topic_ids:
        return []
    params = urllib.parse.urlencode([("topicIds[]", str(tid)) for tid in topic_ids[:MAX_TOPICS_PER_RECORD]])
    url = f"{ADOBE_GET_TOPICS_URL}?{params}"
    try:
        data = _request_json(url, headers=JSON_HEADERS)
    except Exception as exc:  # noqa: BLE001
        errors.append({"source_url": ADOBE_GET_TOPICS_URL, "reason": f"adobe_get_topics_failed:{getattr(exc, 'reason', type(exc).__name__)}"})
        return []
    return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []


def _unix_to_date(value: Any) -> str:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _topic_to_candidate(topic: dict[str, Any]) -> dict[str, Any] | None:
    """Turn one authoritative getTopics record into a discovery candidate. Discovery only --
    row_from_candidate still applies the unchanged edition/version/URL/date/issue gates."""
    url = _canonical_url(str(topic.get("url") or ""))
    if not url:
        return None
    first_post = topic.get("firstPost") if isinstance(topic.get("firstPost"), dict) else {}
    title = str(topic.get("title") or "").strip()
    body = _clean_html(str(first_post.get("content") or ""))[:6000]
    if not title and not body:
        return None
    source_date = date_part(first_post.get("creationDate")) or _unix_to_date(topic.get("dateAdded") or topic.get("date_added"))
    return {
        "source_type": ADOBE_COMMUNITY_SOURCE_TYPE,
        "source_name": "Adobe Community",
        "source_url": url,
        "parent_title": title,
        "report_title": title,
        "report_text": f"{title} {body}".strip(),
        "source_date": source_date,
        # When the QUESTION was written, taken structurally from the opening post rather than from
        # a listing stamp that a later reply bumps. Release-window ownership uses this. `report_text`
        # above is the first post ONLY -- no answers, no comments -- so a reply can neither enrich
        # this report's identity nor drift it into a newer window.
        "original_post_date": date_part(first_post.get("creationDate")) or source_date,
        # The opening author's forum rank, as the platform states it ("Participant",
        # "Community Manager"). Carried so vendor-authored posts are distinguishable from user
        # reports without inferring it from wording.
        "author_rank": str((first_post.get("author") or {}).get("rank", {}).get("name") or "")
        if isinstance(first_post.get("author"), dict) else "",
        # The forum category; only ever used to refuse an edition (acrobat_forum_rules_out).
        "source_category": str(topic["category"].get("title") or "").strip()
        if isinstance(topic.get("category"), dict) else "",
        # `report_text` is the opening post alone, so a new row's excerpt may be centred on the
        # version it names (AUX-109). The retired /t5 thread path reads whole pages and never sets it.
        FIRST_POST_ONLY: True,
    }


def adobe_community_algolia_search_candidates(
    edition: dict[str, Any], record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keyless, CI-reachable discovery: anonymous Algolia search (exact version + product) to
    find candidate topic ids, then the getTopics content endpoint for authoritative URL/body/date.
    Neither endpoint is the CloudFront-blocked /t5 HTML search path. All acceptance gates are
    applied downstream by row_from_candidate; this method never widens them.

    Exact-patch lifetime window: this method's lower date bound is the patch's OFFICIAL RELEASE
    DATE, not the runner's global --since-days lookback. The exact full version already scopes
    the query to one patch, so the applicable window is [release_date, now]. Using the global
    45-day cutoff here would hide valid post-release reports for an older-but-current patch
    (e.g. 26.001.21529, released May 1, whose May 12/15 Pro reports are >45 days old). Reports
    dated before the release date are still rejected -- both here and, authoritatively, by the
    source_date gate in row_from_candidate."""
    _probe_begin()  # probe-telemetry
    creds = _algolia_credentials(errors)
    if not creds:
        return []
    # Authoritative lower bound = the record's official release date (never the global cutoff).
    release_lower_bound = date_part(record.update_published_at)
    # The per-record topic budget (one getTopics request, MAX_TOPICS_PER_RECORD ids) goes first to
    # hits whose title or opening post matched, in query order, and only then to hits that matched
    # in a reply. Three queries of up to 8 hits can return more unique topics than the budget holds
    # (the Help > About query finds posts the other two do not), and acceptance reads only the
    # opening post, so a reply-only hit is the one to leave out when something must be. When every
    # hit is an opening-post match, the overflow is cut in query order: the later Help > About hits
    # are the ones that wait for the next run.
    opening: list[int] = []
    other: list[int] = []
    seen_ids: set[int] = set()
    for query in _algolia_search_queries(edition, record.update_version):
        for hit in _algolia_search(creds, query, errors):
            raw_id = hit.get("id")
            tid = int(raw_id) if isinstance(raw_id, int) or (isinstance(raw_id, str) and raw_id.isdigit()) else None
            if tid is not None and tid not in seen_ids:
                seen_ids.add(tid)
                (opening if _opening_post_matched(hit) else other).append(tid)
    topic_ids = (opening + other)[:MAX_TOPICS_PER_RECORD]
    _probe_ids(opening + other, topic_ids)  # probe-telemetry
    if not topic_ids:
        return []
    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for topic in _get_topics(topic_ids, errors):
        candidate = _topic_to_candidate(topic)
        if not candidate:
            continue
        url = candidate["source_url"].lower()
        if url in seen_urls:
            continue
        seen_urls.add(url)
        # Discovery pre-filter on the patch's own release date (NOT context.since). Pre-release
        # candidates are dropped here to avoid processing them; the same rule is re-applied
        # authoritatively by the source_date gate in row_from_candidate.
        if release_lower_bound and candidate.get("source_date") and date_part(candidate["source_date"]) < release_lower_bound:
            _probe_topic(topic, "prerelease")  # probe-telemetry
            continue
        _probe_topic(topic, "evaluated")  # probe-telemetry
        candidates.append(candidate)
    return candidates


def reddit_search_candidates(
    edition: dict[str, Any], record: PatchRecord, context: CollectorContext, errors: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    queries: list[str] = []
    for product in edition["query_products"]:
        queries.append(f'{product} {record.update_version}')
    return reddit_source.collect_reddit_candidates(
        subreddits=edition["subreddits"],
        queries=queries,
        context=context,
        errors=errors,
        source_type=REDDIT_SOURCE_TYPE,
        version_hints=[record.update_version],
    )


# --- acceptance ---------------------------------------------------------------

def _tracked_versions(product_id: str) -> list[str]:
    """Every build this product tracks. `generated_records` parses the front matter of the whole
    generated corpus on every call, so a candidate reads it ONCE and hands the list to each gate."""
    return [str(record.update_version or "").strip() for record in generated_records(product_id)]


class TrackedVersionsForRun:
    """`_tracked_versions`, read at most once per product for ONE collector run.

    Every candidate that passes the edition and version gates needs this list, and each read parses
    the front matter of the whole generated corpus (about 1,750 files). Read per candidate, that was
    most of a record's time. The collector creates one of these per run and every candidate shares it.

    It cannot go stale within a run. The list depends only on which generated records exist and on
    their `update_entry`, `product_id`, `update_status` and `update_version`. Nothing in a collector
    run creates, renames or deletes a generated record, and the only record write a run makes is the
    in-collector writeback, which apply_consensus_to_records.COLLECTOR_WRITABLE_FIELDS restricts to
    `evidence_last_checked` and `record_last_updated`. A test pins that the two sets stay disjoint, so
    widening the writeback to an identity field fails there first. A new run gets a fresh instance."""

    def __init__(self) -> None:
        self._lists: dict[str, list[str]] = {}

    def __call__(self, product_id: str) -> list[str]:
        if product_id not in self._lists:
            # Looked up at call time, so a test that swaps `_tracked_versions` still governs the run.
            self._lists[product_id] = _tracked_versions(product_id)
        return list(self._lists[product_id])


def _target_role(report_text: str, product_id: str, target: str, tracked: list[str] | None = None,
                 title: str = ""):
    """The role the report gives ``target`` (lib/acrobat_build_roles.py), read over every spelling
    of every build this product tracks. Naming the build is not the same as blaming it:
    "26.001.21745 works fine, it is .21789 that crashes", "rolled back to 26.001.21745", "The
    integration worked correctly with: ... 26.1.21691" and "the last update I was able to install
    successfully is 22.002.20212" all name a build as the one that WORKS. This is the defect PR #79
    fixed for OBS and DaVinci; the Acrobat role rules sit on top of that shared classifier.
    ``title`` is the post's own title: the update it names decides which listed builds are bases."""
    tracked = list(tracked) if tracked is not None else _tracked_versions(product_id)
    return acrobat_target_outcome(report_text, target, tracked, acrobat_version_aliases, title=title)


def _post_title(candidate: dict[str, Any]) -> str:
    """The thread's own title(s): the parent title and, when it differs, the report title."""
    parts: list[str] = []
    for field in ("parent_title", "report_title"):
        value = str(candidate.get(field) or "").strip()
        if value and value not in parts:
            parts.append(value)
    return " | ".join(parts)


def row_from_candidate(product_id: str, record: PatchRecord, candidate: dict[str, Any], captured_at: str,
                       *, tracked_versions: Any = None) -> dict[str, Any]:
    # `tracked_versions`: a TrackedVersionsForRun shared by one collector run, or None to read the
    # corpus here (every other caller). Only WHEN the list is read changes, never what it holds.
    # De-duplicate the parts before joining. Every Adobe candidate sets parent_title and
    # report_title to the SAME thread title, so the naive join repeated it, and repetition is not
    # harmless for any rule that reads word order: "…rolled back to 26.001.21745" followed by a
    # second copy beginning "Acrobat crashes…" puts a failure word next to the build the reporter
    # rolled back TO, and the outcome classifier then reads it as affected rather than as a
    # rollback. One copy of each distinct part says exactly what the reporter said.
    seen_parts: set[str] = set()
    parts: list[str] = []
    named_parts: list[tuple[str, str]] = []
    for field in ("parent_title", "report_title", "report_text"):
        value = str(candidate.get(field) or "").strip()
        key = " ".join(value.lower().split())
        if not value or key in seen_parts:
            continue
        seen_parts.add(key)
        parts.append(value)
        named_parts.append((field, value))
    report_text = " ".join(parts)
    matched, matched_version, basis = exact_version_match(
        report_text, record.update_version, aliases=acrobat_version_aliases(record.update_version))
    attributed, alias, applicability, edition_reason = acrobat_edition_attribution(report_text, product_id)
    # SHARED BUILD. Adobe ships ONE DC build to Reader and to Pro, and every Acrobat record states
    # so itself in a structured `applicability` field derived from the release note -- not guessed
    # here. Users write what Adobe's own UI and forum call the product: bare "Acrobat", or
    # "Acrobat DC", or "Acrobat Standard". Requiring the words "Reader" or "Pro" refused 73 of 98
    # recent candidates, including reports that named the exact build and described a concrete
    # post-install failure. Naming the edition is not what makes a report about this patch; naming
    # the build is, and gate 2 below still demands it.
    edition_basis = "explicit_edition" if attributed else ""
    if not attributed and edition_reason == "generic_acrobat_without_edition":
        shared = record_applicability(record)
        # "Acrobat Standard" is a NAMED edition, not a generic mention. It is treated as licensing
        # language by the tier rule, so it fell through to "generic" and the shared-build fallback
        # then published it on both tracked editions. Adobe ships Standard from the Pro binary, and
        # Reader is a separate installer, so a Standard report on a READER page is simply wrong --
        # one such report was the entire evidentiary basis of the 26.001.21789 Reader page.
        if _STANDARD_PRODUCT_RE.search(report_text):
            edition_reason = "acrobat_standard_edition_not_tracked"
        elif acrobat_forum_rules_out(candidate.get("source_category"), product_id):
            # Filed in the other edition's forum (ACROBAT_FORUM_RULES_OUT).
            edition_reason = "wrong_product"
        elif product_id in shared:
            attributed = True
            alias = "acrobat (shared DC build)"
            applicability = ",".join(shared)
            edition_reason, edition_basis = None, "shared_build_generic_acrobat"
    # Pass the reporter's OWN title, not a guess at the first line: the title is the one-line
    # summary of what went wrong and the classifier weights it far above the body.
    theme, workflow_area, platform, severity, sentiment = acrobat_classify(
        report_text,
        title=str(candidate.get("report_title") or candidate.get("parent_title") or ""))
    source_date = date_part(candidate.get("source_date"))
    source_type = str(candidate.get("source_type") or ADOBE_COMMUNITY_SOURCE_TYPE)
    # Where the stored excerpt sits (AUX-109): around the occurrence acceptance just accepted, for an
    # opening-post candidate whose head does not already show it. Decides nothing -- no gate below
    # reads the excerpt -- and None keeps today's head excerpt.
    excerpt_span = first_post_excerpt_span(
        candidate, named_parts, report_text, record.update_version,
        acrobat_version_aliases(record.update_version), accepted=(matched, matched_version, basis))

    row = make_evidence_row(
        product_id=product_id,
        update_version=record.update_version,
        source_type=source_type,
        source_name=str(candidate.get("source_name") or "Adobe Community"),
        source_url=str(candidate.get("source_url") or ""),
        parent_title=str(candidate.get("parent_title") or ""),
        report_title=str(candidate.get("report_title") or ""),
        report_text=str(candidate.get("report_text") or ""),
        captured_at=captured_at,
        source_date=source_date,
        target_release_date=date_part(record.update_published_at),
        patch_version_matched=matched,
        matched_version=matched_version,
        match_basis=basis,
        matched_product_alias=alias,
        applicability=applicability,
        counted=False,
        exclusion_reason=None,
        issue_theme=theme,
        workflow_area=workflow_area,
        platform=platform,
        severity=severity,
        sentiment=sentiment,
        # Canonical, product-INDEPENDENT evidence id: version + source_type + URL. A genuinely
        # shared report (applicability = both editions) therefore carries the SAME id and URL on
        # both the Reader and Pro product paths -- one canonical identity, not two unrelated ones
        # -- while append_evidence_rows still keys dedup by (product_id, version, url) so each
        # applicable product stores exactly one row and counts it once.
        row_id=f"acrobat-{slug(record.update_version)}-{slug(source_type)}-{slug(str(candidate.get('source_url') or ''))}",
        excerpt_span=excerpt_span,
    )
    source_date_pass = row.get("source_date_pass")
    if not source_date:
        row["source_date_pass"] = None
        source_date_pass = None

    # Fail-closed gate order (Part C): 1 exact-edition attribution -> 2 exact current
    # DC-build version -> 3 specific thread/post URL -> 4 source date >= release date ->
    # 5 concrete post-install issue. The FIRST failing gate sets the exclusion reason, so an
    # ambiguous / wrong-edition report is never masked by a later reason.
    reason: str | None = None
    if not attributed:
        reason = edition_reason or "missing_product_attribution"
    elif not matched:
        reason = "missing_exact_patch_version_match"
    # Naming the build is not the same as blaming it. "26.001.21745 works fine, it is .21789 that
    # crashes" and "rolled back to 26.001.21745 and it works" both satisfy the version match above,
    # and both say the OPPOSITE of what counting them would publish. This is the defect PR #79
    # fixed for OBS and DaVinci; the shared-build relaxation above widens acceptance, so the veto
    # has to be in place with it, not after it. Silence and any affirmative statement pass through.
    elif (role := _target_role(report_text, product_id, record.update_version,
                               tracked := (tracked_versions if tracked_versions is not None else _tracked_versions)(product_id),
                               title=_post_title(candidate))).vetoes:
        reason = f"version_named_but_{role.outcome}"
    # MULTIPLE BUILDS NAMED. A person comparing versions names several: the one that broke, the one
    # they want to revert to, the one a release note mentions, the one they were on before. The
    # directional veto above only catches phrasings it has cues for, and it missed all of these --
    # one live thread was published as a confirmed report against THREE builds, two of which its
    # author explicitly did not blame ("Can I get the installer for 26.001.21771 to revert in the
    # meantime?" and a release-note citation of 26.001.21651). Where more than one tracked build is
    # named, silence is no longer enough: the report has to say THIS build is the one failing --
    # inline, or by listing it under a failing-role header ("Affected versions:", "Updated
    # version:"). A report that blames two builds counts on each; a contrast build counts on none.
    elif (len(_tracked_builds_named(report_text, product_id, record.update_version, tracked)) > 1
          and role.outcome != OUTCOME_AFFECTED):
        reason = "multiple_builds_named_target_not_blamed"
    elif not _url_specific(str(row.get("source_url") or ""), source_type):
        reason = "source_url_not_specific_report"
    elif source_date_pass is False:
        reason = "source_date_before_or_unverified_against_release"
    elif vendor_reason := acrobat_vendor_authority(str(row.get("report_title") or ""), report_text):
        reason = vendor_reason
    elif not acrobat_strong_issue_match(report_text):
        reason = "not_a_real_issue_report"

    row["counted"] = reason is None
    row["exclusion_reason"] = reason
    row["source_weight"] = 1
    return row


def evaluate_candidates(product_id: str, record: PatchRecord, candidates: list[dict[str, Any]], captured_at: str,
                        *, tracked_versions: Any = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        url = _canonical_url(str(candidate.get("source_url") or ""))
        if not url or url.lower() in seen:
            continue
        seen.add(url.lower())
        row = row_from_candidate(product_id, record, {**candidate, "source_url": url}, captured_at,
                                 tracked_versions=tracked_versions)
        if row.get("counted") is True:
            accepted.append(row)
            continue
        # Carry the FULL candidate text and the original post date on the REJECTED row only.
        # The persisted row keeps a truncated excerpt, and an update attribution is routinely
        # stated further into a post than the excerpt reaches -- classifying the excerpt would
        # silently discard the reports Levels 2 and 3 exist to recover. Transient by design:
        # rejected rows are never written to the evidence file.
        rejected.append({**row,
                         "tier2_full_text": str(candidate.get("report_text") or "")[:8000],
                         "original_post_date": str(candidate.get("original_post_date") or ""),
                         "author_rank": str(candidate.get("author_rank") or "")})
    return accepted, rejected


def _method_status(candidates: list[dict[str, Any]], accepted: list[dict[str, Any]], rejected: list[dict[str, Any]], errors: list[dict[str, Any]]) -> str:
    if accepted and errors:
        return "partial"
    if accepted:
        return "success"
    if candidates and errors:
        return "partial"
    if candidates:
        return "no_results"
    if errors:
        reasons = " ".join(str(e.get("reason") or "") for e in errors).lower()
        if any(token in reasons for token in ("blocked", "challenge", "captcha", "rate_limited", "http_401", "http_403", "http_429")):
            return "blocked"
        return "broken"
    return "no_results"


def _blocked_reason(errors: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for error in errors:
        reason = str(error.get("reason") or "fetch_failed")
        counts[reason] = counts.get(reason, 0) + 1
    return "; ".join(f"{reason} x{count}" if count > 1 else reason for reason, count in counts.items())


def apply_consensus_writeback(product_id: str, update_version: str) -> bool:
    from apply_consensus_to_records import _index_generated_records, apply_collector_record_fields, run_dry_run
    from patch_collectors.base import load_front_matter_and_body

    records_index = _index_generated_records()
    results = run_dry_run(
        evidence_path=EVIDENCE_PATH,
        product_id_filter=product_id,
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
    # therefore missed every record, leaving this writeback silently inert. Reusing the resolved path also guarantees the write lands on the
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


class AdobeAcrobatCollector(ProductCollector):
    """Community-evidence collector for one Acrobat edition (Reader or Pro)."""

    def __init__(self, product_id: str) -> None:
        if product_id not in EDITION_CONFIG:
            raise ValueError(f"unsupported acrobat product_id: {product_id}")
        self.product_id = product_id
        self.edition = EDITION_CONFIG[product_id]

    def collect(self, context: CollectorContext) -> list[dict[str, Any]]:
        global _REQUEST_CEILING
        from lib import acrobat_rotation as rot  # noqa: PLC0415
        budget = getattr(context, "budget", None)
        _set_active_budget(budget)  # bounds every Acrobat Community/Algolia/Reddit request in this collector
        # The finally resets on EVERY exit -- success, ordinary bounded termination, ownership violation,
        # any exception, or a collector-deadline breach -- so a second Acrobat invocation (Reader then Pro)
        # can never inherit the first's active budget. Serial execution makes this module global safe.
        try:
            captured_at = utc_now()
            results: list[dict[str, Any]] = []
            _REQUEST_COUNTS.clear()
            # Every run, rotation or targeted, is held to the edition's Adobe request ceiling.
            ceiling = _REQUEST_CEILING = rot.max_adobe_requests_per_run()
            records = generated_records(self.product_id, context.target_versions, include_archived=bool(context.target_versions))
            if context.target_versions:
                # An operator's explicit version list keeps the old order and no record cap.
                records, cap, stored, now = _newest_first(records), None, None, None
            else:
                # ROTATION (R4-ACR, lib/acrobat_rotation): recent releases first, then the records
                # checked longest ago, capped so Adobe Community requests per run cannot rise. The
                # cursor is the stored method-health `last_run`, which this collector already writes.
                now = _now()
                stored = load_method_health(METHOD_HEALTH_PATH)
                cap = rot.max_records_per_run()
                # Planned for the walk the request ceiling allows, which can be shorter than the cap.
                records = rot.rotation_order(records, stored, now, cap=rot.order_cap(cap, ceiling))
            results = self._collect_records(records, context, captured_at, budget, results, cap=cap,
                                            ceiling=ceiling)
            self._emit_coverage(records, results, cap=cap, stored=stored, now=now, ceiling=ceiling)
            return results
        finally:
            _set_active_budget(None)
            _REQUEST_CEILING = None

    def _emit_coverage(self, records: list[Any], results: list[dict[str, Any]], *, cap: int | None,
                       stored: list[dict[str, Any]] | None, now: datetime | None,
                       ceiling: int | None = None) -> dict[str, Any]:
        """One `acrobat_coverage` event per run: what the walk reached and what it cost. Every
        number is counted from this run's own results and request counter; stale/never-attempted
        remaining are the monitoring ladder over the stored rows as this run leaves them."""
        from lib import acrobat_rotation as rot  # noqa: PLC0415
        reasons: dict[str, int] = {}
        successful = 0
        for result in results:
            for code, n in (result.get("rejection_reasons") or {}).items():
                reasons[code] = reasons.get(code, 0) + int(n)
            if any(row.get("method_id") == rot.PRIMARY_METHOD
                   and row.get("status") in {"success", "no_results", "partial", "low_confidence"}
                   for row in result.get("method_health") or ()):
                successful += 1
        # str()-coerced like the rotation module: a record with no date must not raise here, after all
        # the network work, and roll the collector back.
        recent = {r.update_version for r in sorted(
            records, key=lambda r: (str(getattr(r, "update_published_at", "") or ""), str(r.update_version or "")),
            reverse=True)[:rot.RECENT_WINDOW]}
        event: dict[str, Any] = {
            "order": "targeted" if cap is None else "rotation",
            "cap": cap,
            "records_total": len(records),
            "records_attempted": len(results),
            "recent_attempted": sum(1 for r in results if r.get("version") in recent),
            "successful_searches": successful,
            "accepted_reports": sum(int(r.get("accepted_count") or 0) for r in results),
            "rejection_reasons": dict(sorted(reasons.items())),
            "requests_by_host": dict(sorted(_REQUEST_COUNTS.items())),
            "requests_total": sum(_REQUEST_COUNTS.values()),
            # The owner's no-rate-increase rule, as this run kept it: the ceiling, the Adobe requests sent
            # under it, why the walk ended (record_cap, request_ceiling, collector_finalize, or complete
            # when every record was reached) and the pauses taken between records.
            "request_ceiling": ceiling,
            "adobe_requests_total": _adobe_requests_sent(),
            "stop_reason": getattr(self, "_stop_reason", None),
            "record_pauses": getattr(self, "_pauses", 0),
            # The configured pause, and the seconds actually slept over the run (a budget-capped pause
            # would be shorter; today the walk ends instead of taking one).
            "record_pause_seconds": int(rot.MIN_RECORD_PAUSE_SECONDS),
            "record_pause_seconds_total": round(getattr(self, "_paused_seconds", 0.0), 3),
            # Stated over the walk the ceiling allows, not the cap: that is the throughput a run delivers.
            "revisit_bound_runs": rot.revisit_bound_runs(len(records), rot.order_cap(cap, ceiling)) if cap else None,
        }
        if cap and ceiling is not None:
            event["records_per_run_at_ceiling"] = rot.records_per_run_at_ceiling(ceiling)
        if stored is not None and now is not None:
            try:
                from lib import monitoring_health as mh  # noqa: PLC0415
                from lib.patch_identity import key_from  # noqa: PLC0415
                fresh = [row for r in results for row in (r.get("method_health") or ())]
                replaced = {(key_from(row), row.get("method_id")) for row in fresh}
                after = [row for row in stored if (key_from(row), row.get("method_id")) not in replaced] + fresh
                thresholds = mh.load_thresholds(ROOT / "_config.yml")
                event.update(rot.coverage_state(records, after, now, thresholds))
                if cap:
                    # The design limit, stated per run rather than assumed: when the worst-case revisit
                    # at the delivered cadence outgrows the freshness window (corpus growth, a lowered
                    # cap), pages will cycle back into COLLECTION STALE. Say so loudly.
                    days = rot.revisit_bound_days(event["revisit_bound_runs"], rot.DELIVERED_RUNS_PER_DAY)
                    event["revisit_bound_days_at_delivered_cadence"] = days
                    event["freshness_window_days"] = thresholds.max_age_days
                    if days > thresholds.max_age_days:
                        event["warning"] = "revisit_bound_exceeds_freshness_window"
                        rb.emit("acrobat_coverage_warning", product_id=self.product_id,
                                reason=event["warning"], revisit_bound_runs=event["revisit_bound_runs"],
                                revisit_bound_days=days, freshness_window_days=thresholds.max_age_days)
            except Exception as exc:  # noqa: BLE001 -- telemetry must never fail the collection
                event["coverage_state_error"] = type(exc).__name__
        event.update(self._probe_fields())  # probe-telemetry
        rb.emit("acrobat_coverage", product_id=self.product_id, **event)
        self.last_coverage = event
        return event

    # --- the zero-request probe (lib/acrobat_probe) ------------------------------------------------
    def _probe_seen(self, record: PatchRecord) -> tuple[frozenset[int], frozenset[int]]:
        """Topic ids already read for this record's identity: (stored evidence rows, counted or not;
        rejection-ledger entries). The evidence index is built once per run, at the first record that
        needs it, before that record writes anything; the ledger is written only after the collectors."""
        from lib import acrobat_probe as ap  # noqa: PLC0415
        from lib import rejection_ledger  # noqa: PLC0415
        from .base import load_evidence  # noqa: PLC0415
        if getattr(self, "_probe_evidence_index", None) is None:
            self._probe_evidence_index = ap.ids_from_file(EVIDENCE_PATH, ACROBAT_PRODUCT_IDS, load_evidence)
        ledger = ap.ids_from_file(rejection_ledger.LEDGER_PATH, ACROBAT_PRODUCT_IDS, rejection_ledger.load)
        key = (self.product_id, str(record.update_version or "").strip())
        return self._probe_evidence_index.get(key, frozenset()), ledger.get(key, frozenset())

    def _probe_record(self, record: PatchRecord) -> None:
        """Turn what the record's primary search returned into its probe row. Never raises."""
        global _PROBE
        probe, _PROBE = _PROBE, None
        if probe is None:
            return
        try:
            from lib import acrobat_probe as ap  # noqa: PLC0415
            found, fetched = probe.get("found") or [], probe.get("fetched") or []
            evidence, ledger = self._probe_seen(record) if (found or fetched) else (frozenset(), frozenset())
            self._probes.append(ap.record_probe(record.update_version, probe.get("nbhits") or [], found, fetched,
                                                evidence, ledger, evaluated=probe.get("evaluated") or [],
                                                prerelease=probe.get("prerelease") or []))
        except Exception as exc:  # noqa: BLE001 -- telemetry must never fail the collection
            self._probe_error = type(exc).__name__

    def _probe_fields(self) -> dict[str, Any]:
        try:
            from lib import acrobat_probe as ap  # noqa: PLC0415
            fields = ap.run_fields(list(getattr(self, "_probes", None) or ()), MAX_ALGOLIA_HITS_PER_QUERY)
        except Exception as exc:  # noqa: BLE001 -- telemetry must never fail the collection
            return {"probe_error": type(exc).__name__}
        if getattr(self, "_probe_error", None):
            fields["probe_error"] = self._probe_error
        return fields

    def _collect_records(self, records: Any, context: CollectorContext, captured_at: str, budget: Any,
                         results: list[dict[str, Any]], *, cap: int | None = None,
                         ceiling: int | None = None) -> list[dict[str, Any]]:
        global _PAUSE_DUE
        from lib import acrobat_rotation as rot  # noqa: PLC0415
        self._stop_reason, self._pauses, self._paused_seconds = "complete", 0, 0.0
        self._probes, self._probe_error, self._probe_evidence_index = [], None, None  # probe-telemetry
        # One tracked-build list for the whole run, read when the first candidate needs it.
        tracked_versions = TrackedVersionsForRun()
        for record in records:
            # Record cap (rotation only): the per-run allowance that keeps Adobe Community requests
            # at or below the newest-first walk's measured volume. A normal outcome, like the stop below.
            if cap is not None and len(results) >= cap:
                rb.emit("acrobat_record_cap_stop", product_id=self.product_id, cap=cap,
                        remaining_records=len(records) - len(results))
                self._stop_reason = "record_cap"
                break
            # Request ceiling (every run): no record starts that could take this edition's Adobe requests
            # for the run past the ceiling. A normal outcome: the records not reached wait for a later
            # run, exactly as they do after the deadline stop below.
            sent = _adobe_requests_sent()
            if ceiling is not None and sent + rot.MAX_REQUESTS_PER_RECORD > ceiling:
                rb.emit("acrobat_request_ceiling_stop", product_id=self.product_id, ceiling=ceiling,
                        requests_sent=sent, remaining_records=len(records) - len(results))
                self._stop_reason = "request_ceiling"
                break
            # Bounded stop: once the collector's discovery budget (deadline minus the reserved
            # finalization tail) is spent, stop processing further records and return what we have. This
            # is a NORMAL partial outcome -- prior records' evidence + health survive; the collector
            # commits. (The hard collector deadline breach -> CollectorBudgetExhausted is the emergency
            # backstop, raised by the runner, that rolls back.)
            if budget is not None and budget.collector_finalize_expired():
                rb.emit("collector_budget_stop", product_id=self.product_id,
                        remaining_records=len(records) - len(results), reason="collector_finalize")
                self._stop_reason = "collector_finalize"
                break
            # The pause between records: only BEFORE a record that is about to start, never after the
            # last one. When the budget left could not hold the pause, the walk ends here instead (a
            # record started with nothing left would be stopped by the check above anyway).
            if _PAUSE_DUE:
                pause = rot.MIN_RECORD_PAUSE_SECONDS
                if budget is not None and budget.remaining_collector_finalize() <= pause:
                    rb.emit("collector_budget_stop", product_id=self.product_id,
                            remaining_records=len(records) - len(results), reason="collector_finalize")
                    self._stop_reason = "collector_finalize"
                    break
                self._paused_seconds += _pause_between_records(pause, budget)
                self._pauses += 1
                _PAUSE_DUE = False
            _probe_reset()  # probe-telemetry
            try:
                accepted, rejected, method_health = self.collect_for_record(
                    record, context, captured_at, tracked_versions=tracked_versions)
            finally:
                # A record that reached Adobe makes the next one wait, whichever product it belongs to.
                _PAUSE_DUE = _adobe_requests_sent() > sent
            # Before this record's own evidence is written, so its new rows never read as "seen".
            self._probe_record(record)  # probe-telemetry
            result: dict[str, Any] = {
                "product_id": self.product_id,
                "version": record.update_version,
                "mode": "write" if context.write else "dry-run",
                "candidates_reviewed": len(accepted) + len(rejected),
                "accepted_count": len(accepted),
                "rejected_count": len(rejected),
                "accepted_urls": [row["source_url"] for row in accepted],
                "rejection_reasons": _rejection_counts(rejected),
                "method_health": method_health,
            }
            if context.write:
                persisted: list[dict[str, Any]] = []
                already_held: list[dict[str, Any]] = []
                added, total, rows = append_evidence_rows(
                    accepted, out_added=persisted, out_already_held=already_held,
                    method_health=method_health)
                finalize_method_health_delta(method_health, persisted, already_held)
                structured = len(counted_rows(rows, self.product_id, record.update_version))
                record_updated = apply_consensus_writeback(self.product_id, record.update_version) if accepted else False
                result.update({
                    "evidence_rows_added": added,
                    "evidence_rows_total": total,
                    "counted_for_version": structured,
                    "record_updated": record_updated,
                })
            results.append(result)
            # Levels 2 and 3, from THIS record's rejections while they are still in hand. Rejected
            # rows are transient by design, so the tiers are built here rather than in the runner,
            # which only ever sees counts. See lib/acrobat_tiering.
            self._collect_tiers(record, rejected, captured_at)
        self._write_tiers(context)
        return results

    # --- Levels 2 and 3 ---------------------------------------------------------------------
    # Kept on the collector so Acrobat stays on its existing production routing: no runner change,
    # no orchestration-graph onboarding (the graph binds product_ids[0], which would promote Reader
    # and silently skip Pro). The tiering rules themselves live in lib/acrobat_tiering, over the
    # product-neutral primitives PowerPoint already uses.

    def _tier_windows(self) -> list[Any]:
        from lib.acrobat_tiering import build_release_windows  # noqa: PLC0415
        if getattr(self, "_windows_cache", None) is None:
            patches = [{"product_id": pid, "update_version": rec.update_version,
                        # Acrobat's canonical identity is the DC version; there is no second build
                        # token, so the window key carries the version in both slots.
                        "target_build": rec.update_version,
                        "released_on": rec.update_published_at[:10]}
                       for pid in ACROBAT_PRODUCT_IDS for rec in generated_records(pid)]
            self._windows_cache = build_release_windows(patches)
        return self._windows_cache

    def _confirmed_urls(self) -> set[str]:
        """URLs already visible at Level 1 for THIS product. One report, one level."""
        if getattr(self, "_confirmed_cache", None) is None:
            from .base import load_evidence  # noqa: PLC0415
            rows = load_evidence(EVIDENCE_PATH) if EVIDENCE_PATH.exists() else []
            self._confirmed_cache = {
                str(r.get("source_url") or "").strip().rstrip("/").lower()
                for r in rows if r.get("counted") is True and r.get("product_id") == self.product_id}
        return self._confirmed_cache

    def _collect_tiers(self, record: PatchRecord, rejected: list[dict[str, Any]],
                       captured_at: str) -> None:
        from lib import acrobat_tiering as at  # noqa: PLC0415
        if getattr(self, "_tier2_rows", None) is None:
            self._tier2_rows, self._tier3_rows = [], []
            self._tier_seen2, self._tier_seen3 = set(), set()
        windows = self._tier_windows()
        applicability = record_applicability(record)
        confirmed = self._confirmed_urls()
        for row in rejected:
            linked = at.acrobat_update_linked_from_rejection(
                row, windows=windows, captured_at=captured_at, safety=_SAFETY,
                applicability=applicability, exclude_urls=confirmed)
            if linked is not None:
                if linked.report_id not in self._tier_seen2:
                    self._tier_seen2.add(linked.report_id)
                    self._tier2_rows.append(linked.as_dict())
                continue
            recent = at.acrobat_recent_from_rejection(
                row, windows=windows, captured_at=captured_at, safety=_SAFETY,
                applicability=applicability, exclude_urls=confirmed)
            if recent is not None and recent.report_id not in self._tier_seen3:
                self._tier_seen3.add(recent.report_id)
                self._tier3_rows.append(recent.as_dict())

    def _write_tiers(self, context: CollectorContext) -> None:
        """Merge this run's tier rows into the two published files, evicting on promotion."""
        from lib import acrobat_tiering as at  # noqa: PLC0415
        from lib.recent_reports import load_recent, merge_recent_reports, write_recent  # noqa: PLC0415
        fresh2 = list(getattr(self, "_tier2_rows", None) or [])
        fresh3 = list(getattr(self, "_tier3_rows", None) or [])
        confirmed = self._confirmed_urls()
        merged2, stats2 = at.merge_tier2_rows(
            [r for r in at.load_tier2(TIER2_PATH) if r.get("product_id") == self.product_id]
            if TIER2_PATH.exists() else [], fresh2, confirmed_urls=confirmed)
        # A report that has since become Level 1 OR Level 2 is no longer a Level-3 row. Only rows
        # visible at a HIGHER level evict -- never the whole of the other file, which is what made
        # the PowerPoint layer delete itself on the run after it was populated.
        higher = set(confirmed) | {str(r.get("source_url") or "").strip().rstrip("/").lower()
                                   for r in merged2
                                   if r.get("classification") == at.TIER_UPDATE_LINKED}
        merged3, stats3 = merge_recent_reports(
            [r for r in load_recent(TIER3_PATH) if r.get("product_id") == self.product_id]
            if TIER3_PATH.exists() else [], fresh3, promoted_urls=higher)
        rb.emit("acrobat_tiers", product_id=self.product_id, mode="write" if context.write else "dry",
                level2_fresh=len(fresh2), level2_stored=len(merged2), level2_stats=stats2,
                level3_fresh=len(fresh3), level3_stored=len(merged3), level3_stats=stats3)
        if not context.write:
            return
        # SINGLE WRITER. Both editions write these two shared files, and a local backfill can be
        # running against the same repo. Each write states the fingerprint of the content it was
        # derived from, so a writer whose baseline has since been replaced FAILS rather than
        # silently reinstating stale adjudication -- which is how two corrected rows were lost once.
        # Read and write happen under the SAME lock, so the fingerprint cannot go stale between them.
        from lib.single_writer import replace_via, write_lock  # noqa: PLC0415
        for path, loader, writer_fn, own_rows in (
                (TIER2_PATH, at.load_tier2, at.write_tier2, merged2),
                (TIER3_PATH, load_recent, write_recent, merged3)):
            with write_lock(path):
                # Re-read INSIDE the lock rather than reusing a baseline from before the network
                # work: whatever another writer published meanwhile is merged rather than
                # overwritten, so this path has nothing stale to reinstate and needs no fingerprint.
                # Each edition owns only its own rows here, so a Reader run must not drop Pro's.
                others = [r for r in loader(path)
                          if r.get("product_id") != self.product_id] if path.exists() else []
                payload = others + own_rows
                replace_via(path, lambda tmp, f=writer_fn, rows=payload: f(rows, tmp))

    def collect_for_record(self, record: PatchRecord, context: CollectorContext, captured_at: str,
                           *, tracked_versions: Any = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        methods = (
            # Primary, CI-reachable: keyless inSided/Algolia JSON discovery + getTopics content.
            ("adobe_community_algolia_search", ADOBE_COMMUNITY_SOURCE_TYPE, adobe_community_algolia_search_candidates),
        )
        # RETIRED, not deleted. They stop costing time, and -- since AUX-026 -- they still report
        # their own state every run. The comment here used to claim "their health rows stay
        # honest"; measured against the live store they did not. A method that stops emitting
        # leaves its last row frozen, because upsert_method_health keys on
        # (product, version, build, method) and retains what a run does not give it. 286 rows
        # sat at status `blocked`, last_run 2026-08-07/2026-09-01, next to algolia rows that
        # refreshed daily -- and three public surfaces read status with no freshness check, so
        # 84 records published "Collection blocked", "methods are CURRENTLY blocked" and
        # "sources were unavailable during the last check" about checks that never happened.
        # Measured over the whole recorded history, 143 runs each:
        #   adobe_community_algolia_search  0 blocked, 83 success, 128 accepted reports
        #   adobe_community_search        143 blocked (100%),        0 accepted   <- CloudFront
        #   reddit_search                 142 blocked (99%),         0 accepted   <- robots + 403
        # Keeping a method that has never once returned a candidate is not free: this collector is
        # bounded by a wall-clock budget and stops mid-corpus when it expires, so every second the
        # two dead methods spend failing is a record at the END of the list -- the RECENT one -- that
        # is never reached at all. They were costing the reach they were supposed to widen.
        retired = (
            ("adobe_community_search", ADOBE_COMMUNITY_SOURCE_TYPE, adobe_community_search_candidates),
            ("reddit_search", REDDIT_SOURCE_TYPE, reddit_search_candidates),
        )
        if _retired_methods_enabled():
            # AUX D2: the reachability re-test flag can restore the Adobe Community path, but it
            # can never restore Reddit without written data-access authorisation.
            restorable = tuple(m for m in retired if m[0] != "reddit_search" or reddit_access_authorized())
            methods = methods + restorable
            retired = tuple(m for m in retired if m not in restorable)
        all_accepted: list[dict[str, Any]] = []
        all_rejected: list[dict[str, Any]] = []
        method_health: list[dict[str, Any]] = []
        accepted_urls: set[str] = set()
        budget = getattr(context, "budget", None)
        for method_id, source_type, fn in methods:
            errors: list[dict[str, Any]] = []
            if budget is not None:
                budget.start_method(method_id)  # per-method deadline (capped by remaining collector-finalize)
            sent_before, started = sum(_REQUEST_COUNTS.values()), time.monotonic()
            candidates = fn(self.edition, record, context, errors)
            requests_sent = sum(_REQUEST_COUNTS.values()) - sent_before
            accepted, rejected = evaluate_candidates(self.product_id, record, candidates, captured_at,
                                                     tracked_versions=tracked_versions)
            duration_ms = int((time.monotonic() - started) * 1000)
            for row in accepted:
                url = str(row.get("source_url") or "").lower()
                if url in accepted_urls:
                    continue
                accepted_urls.add(url)
                all_accepted.append(row)
            all_rejected.extend(rejected)
            method_health.append(attach_rejections(method_health_row(
                product_id=self.product_id,
                update_version=record.update_version,
                method_id=method_id,
                source_type=source_type,
                status=_method_status(candidates, accepted, rejected, errors),
                candidates_found=len(candidates),
                accepted_reports=len(accepted),
                rejected_reports=len(rejected),
                blocked_reason=_blocked_reason(errors) or None,
                last_run=captured_at,
                notes=f"acrobat community collector; edition={self.product_id}",
                # MEASURED cost and outcome of this attempt (optional fields the row already supports).
                duration_ms=duration_ms,
                requests=requests_sent,
                rejection_reasons=rejection_reason_counts(rejected),
            ), rejected))
        # Each retired method still reports, with the one status that says what is true:
        # implemented, deliberately not executed. This is what stops its last real row from
        # freezing at `blocked` and reading as a current failure forever. `disabled` is
        # canonical and is counted as neither healthy nor attempted-and-failed, so it cannot
        # inflate coverage either. If the env flag re-enables a method, its real row replaces
        # this one under the same identity key -- and `retired` is emptied above, so a run can
        # never emit both for the same method.
        for method_id, source_type, _fn in retired:
            method_health.append(method_health_row(
                product_id=self.product_id,
                update_version=record.update_version,
                method_id=method_id,
                source_type=source_type,
                status="disabled",
                candidates_found=0,
                accepted_reports=0,
                rejected_reports=0,
                blocked_reason=REDDIT_POLICY_REASON if method_id == "reddit_search" else None,
                # A policy-disabled Reddit row carries no last_run of its own: the writer keeps the
                # prior row's real last attempt rather than restamping it.
                last_run="" if method_id == "reddit_search" else captured_at,
                # PUBLIC COPY. updates/methodology/index.md prints `notes` as the primary cell
                # whenever blocked_reason is empty, which for these rows is always, so the
                # reader-facing sentence leads and the collector attribution trails it.
                notes=(REDDIT_POLICY_NOTE + f" (acrobat community collector; edition={self.product_id})"
                       if method_id == "reddit_search" else
                       "Not run. This source refused every request it was given over a "
                       "sustained period, so AUXSAYS deliberately stopped calling it rather "
                       "than spending each cycle timing out against it. The method is "
                       "retained and can be restored if the source starts answering again. "
                       f"(acrobat community collector; edition={self.product_id})"),
            ))
        return all_accepted, all_rejected, method_health


def _rejection_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        reason = str(row.get("exclusion_reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return counts


_SAFETY = sys.modules[__name__]
