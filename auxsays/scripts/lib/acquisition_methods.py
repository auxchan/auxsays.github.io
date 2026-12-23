#!/usr/bin/env python3
"""Canonical registry of the data-acquisition METHODS AUXSAYS has implemented or measured.

WHY THIS EXISTS. The knowledge of why each acquisition method works, what it systematically misses,
how it fails, and what a meaningfully different fallback looks like was spread across collector
docstrings, source config, method-health logic, probes, tests, PR bodies and ledger entries. This
file is the one place that knowledge lives, so a new collector reuses a proven strategy instead of
rediscovering it -- and so a method that FAILED stays on the record rather than being quietly
forgotten and retried from scratch.

WHAT THIS IS NOT.

  * NOT runtime health. `_data/evidence_method_health.yml`, source health and the ingest health rows
    answer "what happened THIS run". This file answers "what CAN this method do, and how does it
    tend to fail". Nothing here is updated by a run. It is JOINED to runtime health, though: every
    method id a health row names must be an entry here, every entry says which telemetry store it
    reports to (`TELEMETRY_STORES` / `telemetry_store`), and every entry that says `method_health`
    must actually have rows. The registry test fails on either side of that join.
  * NOT routing. `lib/method_routing.py` decides which method executes for a product and stays
    authoritative for execution. This is a catalogue. The one thing execution reads from it is the
    RE-PROBE POLICY (`reprobe_refusal`): whether automation may ever re-test a switched-off method
    is a fact about the source and its terms, which is what this file records.
  * NOT a scraping taxonomy. Every entry describes something this repository actually implements or
    has concretely measured. Unimplemented technology belongs in FUTURE_CAPABILITIES, which is
    deliberately separate so nothing unbuilt can read as operational.

THREE THINGS THAT ARE NOT THE SAME, and are kept apart on purpose:

  1. METHOD FAMILY -- HOW information is acquired (`rss_search`, `html_table_enumeration`). Reusable
     mechanics. A vendor name is never a family: `microsoft_learn` describes nobody's mechanics.
  2. IMPLEMENTATION -- that family pointed at a concrete site.
  3. PURPOSE / EVIDENCE AUTHORITY -- what the result is allowed to COUNT as. A search result can
     DISCOVER a URL without being evidence for anything. Discovery diversity is not acceptance
     divergence: every method's candidates pass the SAME downstream acceptance gates.

LOCATION. Control-plane configuration, not site data -- the same reasoning `lib/method_routing.py`
records for itself: a Python literal is deterministic and import-checked, and `_data/` is published
to the Jekyll site, so internal method knowledge does not belong there.

Validated by `auxsays/scripts/tests/test_acquisition_method_registry.py`.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

# --- controlled vocabularies -------------------------------------------------------------------
# Enums, not free text: an unknown value is a typo or a new concept that deserves a decision, and
# the validator refuses both rather than letting the registry drift into prose.

METHOD_FAMILIES = frozenset({
    "archive_recheck",
    "capability_probe",
    "direct_fetch",
    "forum_tab_enumeration",
    "issue_tracker_search_api",
    "html_link_enumeration",
    "html_release_history",
    "html_search_result_scrape",
    "html_table_enumeration",
    "in_page_harvest",
    "json_api_listing",
    "json_api_search",
    "known_url_recheck",
    "manual_watch",
    "open_web_federation",
    "open_web_search_api",
    "paginated_listing_enumeration",
    "rss_feed_poll",
    "rss_search",
    "sitemap_walk",
    "transport_failover",
})

PURPOSES = frozenset({
    "archive",
    "candidate_discovery",
    "capability_probe",
    "community_discovery",
    "context_resolution",
    "enrichment",
    "fallback",
    "official_ingestion",
    "product_signal",
    "recheck",
})

DISCOVERY_MODELS = frozenset({
    "api_pagination",
    "archive_lookup",
    "direct_fetch",
    "enumeration",
    "federated_search",
    "hierarchy_walk",
    "incremental_feed",
    "known_url",
    "query_search",
    "sitemap",
})

# Only transports this repository actually speaks. GraphQL, JSON-LD, browser-rendered DOM and
# embedded SPA state are NOT here, because nothing implements them -- see FUTURE_CAPABILITIES.
TRANSPORTS = frozenset({
    "github_api",
    "html",
    "rest_json",
    "rss_xml",
    "subprocess_curl",
})

FALLBACK_RELATIONSHIPS = frozenset({
    "archive_recheck",
    "control",
    "fallback",
    "independent_primary",
    "none",
    "primary",
    "transport_fallback",
})

# active     -- runs in production today
# blocked    -- implemented and measured, but the source refuses production egress
# disabled   -- implemented, deliberately switched off
# staged     -- implemented and unit-tested, never activated
# historical -- removed or superseded; kept because the measurement still teaches something
STATUSES = frozenset({"active", "blocked", "disabled", "staged", "historical"})

# OPTIONAL `rights_status`: what is known about the right to collect from the source. That is a
# different question from `status` (whether the source answers), and a method can be `active` with
# its rights unresolved.
# unresolved -- the source's own terms appear to restrict this access and nothing settles it yet
#               (no permission from the source, no owner decision). Collection may continue
#               provisionally; `rights_note` says on what basis and what stops it. Never a clearance.
# An entry WITHOUT the field records nothing about rights. Absence is not a clearance either.
RIGHTS_STATUSES = frozenset({"unresolved"})

# Canonical health vocabulary. Imported from the routing module rather than restated, so the two
# cannot drift: a status this registry claims a method can report must be one routing can evaluate.
from lib.method_routing import HEALTH_STATUSES  # noqa: E402  (re-exported on purpose)

REQUIRED_FIELDS = (
    "method_id", "method_family", "implementation", "purpose", "discovery_model",
    "transport", "status", "fallback_relationship", "evidence",
)

# The rights note shared by every method whose requests go to Adobe Community (community.adobe.com).
# Stated once so the entries that carry it cannot drift apart. Ledger: AUX-113.
_ADOBE_COMMUNITY_RIGHTS_NOTE = (
    "Unresolved since 2026-11-19. Adobe's General Terms of Use (effective 2025-10-03) count discussion "
    "forums as Services. On a plain reading, s6.18 (no data mining or similar data gathering and "
    "extraction in connection with the Services) and s6.6 (access only through an interface Adobe "
    "provides or permits) cover this access. Where robots.txt does not disallow an endpoint, that "
    "settles nothing about the terms. The owner's decision on Adobe Community collection is pending. "
    "Until it is made, the methods that run continue unchanged and the switched-off ones stay off, as "
    "a temporary position, not a clearance: no new method, query, host or scope; the no-evasion "
    "safeguards stay; a method Adobe refuses or objects to is suspended, "
    "never worked around. An owner risk acceptance, if given, would not be permission from Adobe. The "
    "same status covers the Acrobat Pro, Acrobat Reader and Premiere Pro lanes."
)

# --- the registry ------------------------------------------------------------------------------
#
# One entry per DISTINCT acquisition method. A single module may appear several times when it
# implements several mechanics (a search path and an enumeration path are different methods,
# even in one file), because that is the distinction a future collector needs.

METHODS: list[dict[str, Any]] = [
    {
        "method_id": "wayback_snapshot_recheck",
        "method_family": "archive_recheck",
        "implementation": "wayback_cdx_snapshot_refetch_of_blocked_adobe_report",
        "source_family": "internet_archive_snapshots_of_adobe_community",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["community_discovery", "candidate_discovery", "archive"],
        "discovery_model": ["archive_lookup", "query_search", "known_url"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "The only method in either collector that can produce a COUNTED row while every live Adobe detail fetch is blocked -- test-proven end to end...",
        "`id_` raw-snapshot fetch avoids the archive's injected toolbar contaminating the extracted text",
        "Dual seeding (stored URLs + Brave) means it degrades rather than dies when one seed source is gone",
        "sort=reverse + collapse=digest gives the newest distinct capture deterministically",
    ],
        "blind_spots": [
        "Cannot DISCOVER anything on its own -- every URL it touches came from the evidence store or from Brave, so a report nobody has ever linked...",
        "An archived page is a point-in-time copy: a thread that gained the decisive reply after the capture reads as it did then",
        "Adobe pages blocked at the edge may also have poor or no archive coverage, and the method has no way to request a capture",
        "Depends on the same Brave subscription that is currently 402, so half its seeding is down for a reason unrelated to the archive",
    ],
        "failure_modes": [
        "No usable snapshot: wayback_latest_timestamp returns \"\" for a header-only CDX payload, and the method records wayback_no_snapshot and skips...",
        "CDX unavailable: the live health row records wayback_cdx_fetch_failed:http_503_error x2; wayback_cdx_fetch_failed:TimeoutError",
        "Brave seeding dead: the other live health row records wayback_brave_search_fetch_failed:http_402_error x2 -- the archive path never even...",
        "Archived snapshot fetch failure recorded as wayback_snapshot_fetch_failed:<reason>",
        "A non-list or too-short CDX payload returns \"\" rather than raising",
    ],
        "execution": "Keyless for the archive itself; the Brave seeding half needs BRAVE_SEARCH_API_KEY. A test pins that it still works with NO Brave key when the evidence store already holds the URL (\"Wayback can recheck known URLs without Brave secret\"). Wayback 401/403/429 raise WaybackAccessError via...",
        "evidence_rules": "Archive-sourced but NOT a weaker authority: the candidate is gated identically and, when accepted, is an ordinary counted row. The identity discipline is what keeps it sound -- the row's source_url is the original community.adobe.com report URL (pinned by test: \"Wayback candidate keeps original Adobe source URL\"), and...",
        "measured_notes": "Live _data/evidence_method_health.yml: adobe-premiere-pro, 2 rows, both status broken -- 26.2.2 blocked_reason wayback_brave_search_fetch_failed:http_402_error x2 (yml:86-97); 26.2 blocked_reason wayback_cdx_fetch_failed:http_503_error x2; wayback_cdx_fetch_failed:TimeoutError (yml:198-208). 0 candidates / 0 accepted on both. CDX request is capped at limit=5 captures. Test fixture CDX timestamp 20260502120000 parsed correctly and used to build the id_ snapshot URL.",
        "revisit_trigger": "wayback_cdx_fetch_failed:http_503 clearing, or the Brave 402 clearing -- either restores one of its two seed paths and makes its real recall measurable.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_premiere.py:55-56, :109-113, :256-292, :679-720, :750-767, :800, :825-831, :969-996, :498-499; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_premiere_collector.py:88-92, :470, :492-507, :537-539, :560,...",
    },
    {
        "method_id": "adobe_helpx_aem_model_json_probe",
        "method_family": "capability_probe",
        "implementation": "probe_photoshop_sources.py candidate 'aem-model-json' -- the .model.json sibling of the canonical HelpX release-notes page",
        "source_family": "helpx.adobe.com official Adobe documentation served by Adobe Experience Manager",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion", "recheck", "capability_probe"],
        "discovery_model": ["enumeration"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "disabled"],
        "proven_on": [],
        "strengths": [
        "a structural sibling endpoint is a near-zero-cost hypothesis to test: one extra row in the same probe, no new host, no new credentials",
        "if it ever answers, it is more parse-stable than scraping the rendered HTML -- an explicitly stated, testable reason to prefer it",
        "probing it alongside the HTML routes is what proves the block is host-scoped and not a property of the document",
    ],
        "blind_spots": [
        "never observed to return content from any egress, so nothing is known about whether the model endpoint actually carries release identity...",
        "no schema, no parser and no test fixture exist for the JSON shape",
    ],
        "failure_modes": [
        "HTTP 403 from the same helpx.adobe.com edge filter -- the JSON sibling is blocked exactly like the HTML routes, confirming the block is...",
        "even if reachable, there is no implemented JSON parser, so a 200 would not by itself unblock ingestion",
        "VERSION_RE (\\b2[0-9]\\.[0-9]+(\\.[0-9]+)?\\b) is applied to raw JSON text, so identity detection here is textual, not structural",
    ],
        "execution": "No auth, no API key, no pagination. Manual workflow_dispatch only. Measured 403 from CI, so the JSON shape has never been observed from the production egress and no parse contract exists for it.",
        "evidence_rules": "Same acceptance gates as the HTML route -- the probe applies carries_release_identity (product name AND a version token) and CHALLENGE_RE to the JSON body exactly as to HTML, so a reachable-but-contentless model endpoint would not be reported usable. IMPORTANT LIMIT: the repo implements the PROBE of this endpoint, not...",
        "measured_notes": "Included in the 2026-09-27 CI re-measurement: the AEM .model.json answered HTTP 403 Access Denied along with every other helpx.adobe.com route, in 0.08-0.14s (_data/patch_ingestion_sources.yml:1216-1220).",
        "revisit_trigger": "If any helpx.adobe.com route ever answers 200 from CI, probe this endpoint first: a reachable .model.json would replace the HTML parser rather than supplement it.",
        "evidence": "probe_photoshop_sources.py:57-61 (the candidate and its rationale), :103-129 (the same probe function and markers apply), role 'release-history'; _data/patch_ingestion_sources.yml:1216-1218 (the .model.json route is named among the routes that answered 403)....",
    },
    {
        "method_id": "adobe_www_host_substitution_probe",
        "method_family": "capability_probe",
        "implementation": "probe_photoshop_sources.py candidates www-same-path / www-en-same-path / www-product-release-notes / www-cc-release-notes",
        "source_family": "www.adobe.com official Adobe product pages",
        "status": "blocked",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion", "capability_probe", "fallback"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "disabled"],
        "proven_on": [],
        "strengths": [
        "a cheap, legitimate second avenue whenever a vendor's documentation host blocks datacenter egress but its marketing host does not",
        "refutation is durable: four 404s is a conclusive answer that the content is not published there, so the avenue never needs re-litigating...",
        "keeps the attempt inside official hosts -- no mirrors, no caches, no Wayback",
    ],
        "blind_spots": [
        "only four shapes were tried; no sitemap walk or link-graph search on www.adobe.com was performed to look for an equivalent document",
        "says nothing about whether www.adobe.com carries release history for OTHER Adobe products (Premiere, Media Encoder, Lightroom Classic all...",
    ],
        "failure_modes": [
        "HTTP 404 on all four candidate paths -- the content does not exist on that host; this is an ABSENCE, not a filter, and must not be recorded...",
        "risk of confusing reachability with availability: a reachable host that 404s is easy to misread as 'the source is fine', which is exactly...",
        "the shape list is hand-enumerated, so a fifth URL shape Adobe uses would be missed silently",
    ],
        "execution": "No auth, no API key, no pagination. www.adobe.com is reachable from GitHub Actions egress (the transport control returns 200 in the same job), so this path is NOT blocked at the transport layer -- the four candidate paths simply return HTTP 404. Manual workflow_dispatch only.",
        "evidence_rules": "Same gates as every other probe row: a 200 counts as a usable release-history endpoint only when role == release-history, carries_release_identity is true and looks_like_challenge is false. Host substitution changes WHERE the document is fetched, never what it must contain to be accepted -- an equivalent page on...",
        "measured_notes": "2026-09-27 from GitHub Actions: all four www.adobe.com candidate paths answer HTTP 404 while www.adobe.com itself answers 200 from the same job, so 'Adobe does not publish equivalent desktop release history there' (_data/patch_ingestion_sources.yml:1219-1222).",
        "revisit_trigger": "Re-run only if Adobe reorganises its documentation hosting; a 200 on any of the four paths would immediately reopen activation under the same enabled-flip condition (200 from CI + byte-clean adapter dry-run).",
        "evidence": "probe_photoshop_sources.py:66-80 (the four www candidates and the stated premise), :103-129 (shared probe and markers); _data/patch_ingestion_sources.yml:1220-1222 ('The four candidate paths on the reachable www.adobe.com host answer HTTP 404, so Adobe does...",
    },
    {
        "method_id": "official_source_transport_control_probe",
        "method_family": "capability_probe",
        "implementation": "probe_photoshop_sources.py role='transport-control' rows: control-adobe-www (different host) and control-helpx-known-issues (same host, different document)",
        "source_family": "any official vendor documentation host; implemented here against helpx.adobe.com and www.adobe.com",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery", "recheck", "capability_probe"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["blocked", "success"],
        "proven_on": ["adobe-photoshop"],
        "strengths": [
        "converts an ambiguous failure into a located one. Without it the Photoshop finding would still read 'Adobe is unreachable'; with it the...",
        "directly falsified a previously recorded blocker ('times out, zero bytes'), which is the highest-value thing a control can do",
        "reusable verbatim for any vendor source that starts failing: pair a different-host control with a same-host different-document control,...",
        "costs two requests",
    ],
        "blind_spots": [
        "does not identify the filter vendor with certainty; CHALLENGE_RE looks for akamai/incapsula/cloudflare markers in the BODY, and a bare 403...",
        "cannot separate IP reputation from ASN reputation from rate limiting on its own -- the local-vs-CI comparison (67,998 bytes cold, then...",
    ],
        "failure_modes": [
        "a control that is itself blocked yields no discrimination (here control-helpx-known-issues also answered 403, which is the informative...",
        "controls share the probe's own rate-limit exposure, so a burst can make a healthy control look blocked -- the 6-8s gap protects them too",
        "a control proves the shape of the block at one moment from one IP; it cannot prove the block is permanent",
    ],
        "execution": "No auth, no API key, no pagination. Runs in the same job, from the same egress, with the same gap, which is the entire point. The workflow additionally prints the runner's public IP via api.ipify.org before probing, so a block can be attributed to a specific egress address (runner 132.196.54.161 in...",
        "evidence_rules": "Discovery-only, and not even that: a transport control may never become evidence. It is structurally fenced off by the role tag -- the usable-endpoint summary counts only role == 'release-history' rows, so a control that returns 200 can never be mistaken for a source. Snippet prohibited: nothing from a control page is...",
        "measured_notes": "2026-09-27, GitHub Actions runner 132.196.54.161: control-adobe-www (www.adobe.com/products/photoshop.html) answered 200 while control-helpx-known-issues and every helpx release-history route answered HTTP 403 Access Denied in 0.08-0.14s, reproduced over two runs -- establishing a host-scoped block on helpx.adobe.com rather than a dead endpoint or a dead vendor (_data/patch_ingestion_sources.yml:1213-1222).",
        "break_history": "This control is the reason the recorded Photoshop blocker was corrected: the workflow header states it exists because the ground recorded in patch_ingestion_sources.yml 'was wrong about the mechanism -- it said the canonical page \"times out, zero bytes\", while measurement from CI shows a fast HTTP 403 from an edge...",
        "revisit_trigger": "Run this pair whenever an enabled official source's health row turns blocked (lib/state.classify_error maps a 403/forbidden error to 'blocked'), before concluding that the vendor is unreachable.",
        "evidence": "probe_photoshop_sources.py:81-90 (both controls, each with the discrimination it provides), :103-129 (same probe function), :158-162 (controls excluded from the usable summary); photoshop-source-probe.yml:41-45 (the Egress identity step printing the runner's...",
    },
    {
        "method_id": "help_center_article_detail_sweep",
        "method_family": "direct_fetch",
        "implementation": "elgato_help_center_bounded_ledgered_article_fetch",
        "source_family": "Zendesk-style help centre article pages (help.elgato.com/hc/en-us/articles/...)",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion", "community_discovery"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "partial", "success"],
        "proven_on": ["elgato-stream-deck", "elgato-wave-link", "elgato-camera-hub", "elgato-4k-capture-utility"],
        "strengths": [
        "cost is bounded by the adapter itself, not by trust in the caller: limit=200 still fetches at most 12 articles",
        "progress is guaranteed across runs and convergence is measured, not assumed",
        "honest diagnostics distinguish request failure from parser miss from product non-match",
    ],
        "blind_spots": [
        "only articles linked from the configured section page",
        "no JS execution; an article whose body is client-rendered falls back to a whole-page strip_tags",
        "version extraction depends entirely on the source's configured version_pattern",
    ],
        "failure_modes": [
        "fixed-prefix starvation: re-fetching the same prefix every run starves any match beyond the budget - solved by the forward-sweeping ledger",
        "a transport failure on an article does NOT mark it inspected, so it is retried next run",
        "a record-write failure must not advance committed state: the ledger advance is STAGED as pending_inspected and the runner promotes it only...",
        "resetting the ledger after a TRUNCATED discovery would falsely claim a full-section sweep",
        "parser/DOM miss (missing version, empty article DOM) must never fabricate a record",
        "a bot-protection interstitial is not an empty section: Cloudflare serves help.elgato.com an HTTP 403 whose body is a Just a moment interstitial, and before the lib.http challenge guard the adapter parsed it, matched no product, and booked the run no_results -- a source actively refusing us read as a source with nothing new to say",
    ],
        "execution": "One HTTP request per inspected article, hard-capped at 12 per run regardless of caller input (the runner's backfill window is 200). Diagnostics go to stderr as one structured line per run with article_budget, total_discovered, retained_count, discovery_truncated, candidate_pool, selected,...",
        "evidence_rules": "official_ingestion only - 'Elgato Help Center articles can prove that a vendor release exists and describe official changes, but they are not community reports and must not create consensus evidence' (:1-6). A record requires a title, a product-term match against PRODUCT_TERMS for that product_id, and a version...",
        "measured_notes": "ARTICLE_SCAN_CEILING = 12 (:37); scan_limit 8 is chosen because '8 (> record_limit 2) keeps progressive backfill advancing while bounding network cost' against the default 200-candidate backfill window (yml:3449-3453; patch_ingest.py:205 BACKFILL_SCAN_LIMIT = 200). The test harness runs the real patch_ingest.run_source against 40 mocked links with matches at positions 2,6,9,14,21,33 and asserts max requests/run and max successful runs to inspect all 40; a dense-window gate uses 6 matches inside the first 8 links...",
        "revisit_trigger": "An elgato-* bucket in patch_ingest_state.json reports last_error_type other than challenged, or consecutive_failures returns to 0. Measured 2026-10-18T18:30:12Z: all four Elgato sources status failing, last_error_type blocked (reclassified to challenged by lib.state once this ships), consecutive_failures 217/217/137/93 for wave-link/4k-capture/stream-deck/camera-hub, last_success_at 2026-08-18T20:05:42Z.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/elgato_help_center.py:37 (ARTICLE_SCAN_CEILING), :135-190 (_title_from_html/_body_from_html/_date_from_html/_product_matches/_version_from_pattern), :193-216 (_record), :219-228 (_emit_diagnostics), :231-248...",
    },
    {
        "method_id": "html_changelog_listing_snapshot",
        "method_family": "direct_fetch",
        "implementation": "changelog_listing_page_snapshot",
        "source_family": "vendor changelog / release-notes listing pages",
        "status": "staged",
        "fallback_relationship": "fallback",
        "purpose": ["archive"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["disabled", "no_results", "success"],
        "proven_on": [],
        "strengths": [
        "default-off: the dangerous behaviour must be declared per source",
        "clearly labelled as a snapshot in both source_type and capture_status",
    ],
        "blind_spots": [
        "no per-release granularity whatsoever",
    ],
        "failure_modes": [
        "version and title are the same string (the page title), so the record has no real version identity",
        "the date is whatever the first date-shaped token in the first 8000 characters of the page happens to be",
        "any page edit changes the digest and therefore the record id",
    ],
        "execution": "No extra HTTP. No auth/JS.",
        "evidence_rules": "Explicitly opt-in: without ingestion.allow_listing_snapshot the adapter returns [] rather than emitting a snapshot (:234-236). The record is marked distinctly - source_type 'html-changelog-snapshot', capture_status 'captured-from-official-html-snapshot' - so a snapshot can never be mistaken for a parsed release entry...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/html_changelog.py:234-260 (the allow_listing_snapshot branch), :42-49 (_title_from_html), :52-55 (_date_from_html), :58-65 (_body_from_html). Reachable through the download_portal_snapshot and official_forum_watch...",
    },
    {
        "method_id": "html_listing_snapshot_fallback",
        "method_family": "direct_fetch",
        "implementation": "changelog_listing_whole_page_snapshot",
        "source_family": "same vendor changelog listing pages as html_listing_link_enumeration",
        "status": "staged",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion", "archive"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["disabled"],
        "proven_on": [],
        "strengths": [
        "Opt-in and fail-closed: absent the flag the adapter returns an empty list rather than a low-quality record",
        "Costs nothing — it reuses the bytes the enumeration path already read",
    ],
        "blind_spots": [
        "Never measured in production. `allow_listing_snapshot` appears in exactly one place in the repository — the guard that reads it — and in NO...",
    ],
        "failure_modes": [
        "Page-digest identity means boilerplate churn (a rotating banner, a build hash, a cookie-consent nonce) produces a brand-new record every run",
        "A snapshot record has no per-entry version, date or body; version is set to the page TITLE",
    ],
        "execution": "No extra network. No auth. Inert until a source sets the flag.",
        "evidence_rules": "official_ingestion authority, but the record self-declares as a snapshot (capture_status 'captured-from-official-html-snapshot'), which is the weaker capture class patch_ingest.py:48-55 lists among RETRY_CAPTURE_STATUSES for later re-capture.",
        "measured_notes": "grep across the repo for allow_listing_snapshot returns a single hit, adapters/html_changelog.py:235; it is absent from auxsays/_data/patch_ingestion_sources.yml entirely. Therefore every html_changelog/html_blog/official_forum_watch/download_portal_snapshot source currently takes the `return []` branch when no links match — which is exactly what leaves netlify at fetched=0 rather than emitting a snapshot.",
        "revisit_trigger": "Any source sets ingestion.allow_listing_snapshot: true — at that moment page-digest identity starts minting records.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/html_changelog.py:234-260; absence of `allow_listing_snapshot` from D:/Auxsays/.am/auxsays/_data/patch_ingestion_sources.yml (repo-wide grep hits only html_changelog.py:235);...",
    },
    {
        "method_id": "single_page_prose_extraction",
        "method_family": "direct_fetch",
        "implementation": "adobe_community_announcement_prose_parser",
        "source_family": "community.adobe.com official announcement threads (vendor-authored posts on a forum platform)",
        "status": "active",
        "rights_status": "unresolved",
        "rights_note": _ADOBE_COMMUNITY_RIGHTS_NOTE + " This entry is the official lane's pinned announcement page and, since 2026-12-16, its board discovery (page 1 of the Premiere announcements board plus one getTopics request), not community collection; it carries the status because the terms cover the forum host, whoever wrote the post.",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion"],
        "discovery_model": ["direct_fetch", "enumeration"],
        "transport": ["html", "rest_json"],
        "health_statuses": ["low_confidence", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "It is the path that keeps the Adobe lane producing records at all while HelpX is unreliable from CI — the live 2026-09-29 run is a success...",
        "The end markers are forum-platform artefacts ('Like Reply Subscribe', 'Was this post helpful', 'Related conversations'), which is a...",
        "Both apostrophe forms are handled explicitly, curly and straight — the marker list carries each phrase twice",
    ],
        "blind_spots": [
        "test_premiere_source_truth.py exercises this fallback offline (a frozen page of the pinned announcement's shape behind a frozen HelpX 403); before it, no test reached fetch()'s prose path",
        "Because the page is a forum thread, replies below the vendor post are on the same URL; only the end markers keep them out of the body",
        "Board discovery reads page 1 of the board only (25 topics, ordered by last activity): a release post with no recent reply can fall to page 2 before the first run after it is posted; 26.2.2 (topic 1560755) is not on page 1 of the 2026-12-16 capture and stays reachable only through the pin",
        "Discovery creates records and never refreshes them: a discovered record's last-checked time does not advance after it is created",
    ],
        "failure_modes": [
        "Every marker is a hardcoded English string, several of them PRODUCT-specific (\"What's new in Premiere Pro\"); a different Adobe product's...",
        "Identity and date come from the page TITLE only; a title without a dotted version or a date yields NO record and reports an extraction mismatch (until 2026-11-06 it minted the literal version 'official-update' and dated a dateless page today)",
        "One cleanup rule is a literal one-off: a regex that rewrites 'welcome to premiere 26.2! welcome to premiere 26.2! | community' to a single...",
        "The 2600-character body cap is tighter than every other path in the fleet (6000 in html_changelog, 7000 for the html_changelog Adobe path,...",
        "A community-hosted URL sets official_source_type 'community_official_post', which downgrades the HelpX entry in official_sources[] to...",
        "Board discovery fails soft and says so: a failed, empty (no topic links) or switched-off listing, a non-JSON getTopics answer, or a listed release post that getTopics does not return or that has no creationDate sets discovery_error and the source reads `partial`; the pinned record is still produced",
    ],
        "execution": "No auth, no key, no JS, no pagination. Reachable from CI — this is the fetch-stable host the lane was redesigned around. Board discovery adds two requests per run: the bare board URL https://community.adobe.com/announcements-727 (robots.txt disallows sort=, userid, postid, search?q=, search_type=tag and member pages, not the board) and one /search/getTopics request for at most 20 release-shaped topic ids. It makes no request while the Adobe Community off switch is on.",
        "evidence_rules": "official_ingestion authority ONLY. The module states it directly at adobe_release_notes.py:272: 'Official Adobe posts are not counted as user consensus evidence.' A vendor post on a community platform must not be read as a user report — the record sets official_note_status 'official_source_captured' and...",
        "measured_notes": "This is the production path for adobe-premiere-pro today: secondary_official_url is a community.adobe.com announcement and the live run at 2026-09-29T08:02:18Z produced exactly 1 record (fetched 1, written 1, seen ledger 2, status healthy). PREMIERE_OFFICIAL_CONTEXT_URLS pins the two real announcement URLs it has been built against: 26.2 -> community.adobe.com/announcements-727/welcome-to-premiere-26-2-1557825 and 26.2.2 -> .../what-s-new-in-adobe-premiere-26-2-2-may-2026-1560755 (adobe_release_notes.py:53-56). 2026-11-06: HelpX has refused CI with HTTP 403 since 2026-09-08 (run 34252632666), so this fallback is the only page that answers, and it is ONE release's announcement: the source now records `partial`, never healthy, and nothing newer than 26.2.2 can be discovered from it (GROWTH-2A closed SOURCE-BLOCKED). 2026-11-19 (AUX-087 reopened): reachable is not complete. The 2026-09-29 'written 1' created nothing new: CI has created one Premiere record ever, 26.2 on 2026-04-30 (ae96e579), and 26.2.2 was added by hand (2774273e) and is only refreshed. Until 2026-12-16 the lane could only re-read 26.2.2: vendor posts for 26.3 (June 2026), 26.5 (September 2026) and 27.0 (posted 2026-11-10 per the board's topic data) sat on the same board and were never fetched. 2026-12-16: board discovery added (adapters/adobe_release_notes.py discover_board_releases; config ingestion.board_discovery). It lists page 1 of the board, keeps release-SHAPED slugs, hydrates them with ONE getTopics request, and creates a record only for a topic on forum 727 / category 726, of a vendor post type (productUpdate, or article as the 26.0 post is), by a vendor role, with an anchored release title ('Welcome to (Adobe) Premiere X' or 'What's New in Adobe Premiere X - Month YYYY') at or above 26.0, dated by firstPost.creationDate as a UTC day (26.3: 2026-06-18T01:39+02:00 -> 2026-06-17). Create-only: patch_ingest skips a discovered version that already has a record, so 26.2 (post 2026-04-16) and 26.2.2 (post 2026-05-08, stored 2026-05-01) are never re-dated. The captured page 1 of 2026-12-16 lists 25 topics, 5 of them release posts (26.0, 26.2, 26.3, 26.5, 27.0); the replay creates 26.3, 26.5 and 27.0 (test_premiere_board_discovery.py). The 26.2.2 pin stays: its post is not on page 1.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/adobe_release_notes.py:53-56, :87-102, :105-141, :232-240, :281-341, :353-366; D:/Auxsays/.am/auxsays/_data/patch_ingest_state.json (adobe-premiere-pro bucket, 2026-09-29T08:02:18Z).",
    },
    {
        "method_id": "techcommunity_thread_hydration",
        "method_family": "direct_fetch",
        "implementation": "techcommunity_jsonld_qapage_opening_post_extraction",
        "source_family": "Microsoft Tech Community (techcommunity.microsoft.com)",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["sitemap", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "microsoft-windows-11", "techcommunity.microsoft.com"],
        "strengths": [
        "Server-rendered JSON-LD means no browser automation is needed",
        "The opening-post rule gives one author per candidate by construction, not by later filtering",
        "Carries a true original post date, which the listing stamp cannot",
    ],
        "blind_spots": [
        "A thread whose build appears only in a reply is unreachable by design",
        "A thread page with no QAPage block yields nothing at all, however real the discussion is (measured 7 of 132)",
    ],
        "failure_modes": [
        "HTTP 403 on thread pages while sitemaps on the SAME host returned 200 — the first production run to hydrate threads got '403 on all 133 of...",
        "A page serving only a BreadcrumbList JSON-LD (no QAPage, no mainEntity) used to fall through to og:title and produce a candidate whose...",
        "rate_limited on 429/503, network_unreachable, http_<code>_error",
    ],
        "execution": "Bounded per run: TECH_COMMUNITY_MAX_HYDRATIONS = 30 for PowerPoint (microsoft_powerpoint.py:117, 1260) and TECHCOMMUNITY_MAX_HYDRATIONS = 400 for Windows (microsoft_windows.py:127-129). Hydration results are cached per run alongside the enumeration (microsoft_powerpoint.py:1274). Each hydration...",
        "evidence_rules": "OPENING POST ONLY: 'The JSON-LD QAPage carries the whole thread including every reply. Only mainEntity is read: replies belong to other people, and folding them in would let another participant's build become this reporter's patch identity' (techcommunity_source.py:203-207). NO OPENING POST, NO CANDIDATE — a body-less...",
        "measured_notes": "'the first production run to actually hydrate threads from this host got HTTP 403 on all 133 of them while the sitemaps under the SAME host returned 200. A conformant Accept plus an Accept-Language is the ordinary-client request; it is not an attempt to defeat a challenge, and if the refusal is by address rather than by header it will not change anything' (techcommunity_source.py:111-115). 'Measured: 7 of 132 Windows threads serve only a BreadcrumbList JSON-LD -- no QAPage, no mainEntity'; one of them reached...",
        "break_history": "Two separate regressions. (1) A CI-only HTTP 403 on all 133 hydrated threads, caused by an 'Accept: application/xml,text/html' header no browser sends; fixed by sending a conformant Accept plus Accept-Language. (2) A body-less thread fell through to og:title and a browser tab title was counted as evidence for build...",
        "evidence": "auxsays/scripts/patch_collectors/techcommunity_source.py:107-135 (fetch + header history), :200-254 (JSON-LD opening-post extraction, body-less refusal, date authority), :30 (lib/post_dates import);...",
    },
    {
        "method_id": "windows_status_page_issue_rollup",
        "method_family": "direct_fetch",
        "implementation": "microsoft_learn_release_health_status_page_known_issues",
        "source_family": "vendor release-health status pages (learn.microsoft.com/windows/release-health/status-windows-11-{version_slug})",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion", "enrichment"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["no_results", "partial", "success"],
        "proven_on": ["microsoft-windows-11"],
        "strengths": [
        "deterministic classification: resolved iff the Status cell starts with 'resolved'; resolving KB read only from a resolved status",
        "bounded output: at most 6 bullets plus an '...and N more' line, each summary truncated at 220 chars",
        "every non-enriched record still links the per-version status page in its body prose, so nothing is hidden",
    ],
        "blind_spots": [
        "Phase 1 scope: no structured known-issue fields beyond the four official_* counters, no known_issues_present beyond the derived boolean, no...",
        "only the train's newest record is enriched",
    ],
        "failure_modes": [
        "generic 'safeguard' help-footer links creating false holds",
        "status is published PER VERSION, not per build: copying it onto every build's record makes a months-old build claim today's issue list, and...",
        "status-page fetch failure must leave the base record intact",
        "no known-issues table on the page -> no enrichment, record unchanged",
    ],
        "execution": "One extra HTTP request per feature version per run, not per record. No auth/JS. Skipped entirely when known_issues_capture is unset.",
        "evidence_rules": "Vendor-published operational status, explicitly 'not user reports' (:526-528). Best-effort and body-only: fetch/parse failures are swallowed per version so the base official record is never dropped or mutated beyond its body (:555-561, :591-600). Only the 'Known issues' summary table (header contains Summary + Status)...",
        "measured_notes": "Without per-version scoping the product page would publish '223 active official known issues' for Windows 11 where there are 11 - 11 distinct issues spread over 71 records (:567-576; tests/test_microsoft_release_health_adapter.py:391-396).",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/microsoft_release_health.py:437-494 (_known_issues_from_status_page), :497-544 (_originating_label/_issue_counts/_issue_rollup_text), :547-552 (_status_url_for), :555-608 (_enrich_records_with_status), :43-51...",
    },
    {
        "method_id": "adobe_community_bug_tab_index",
        "method_family": "forum_tab_enumeration",
        "implementation": "adobe_community_premiere_bug_tab_listing_walk",
        "source_family": "adobe_community_premiere_pro_product_hub",
        "status": "blocked",
        "rights_status": "unresolved",
        "rights_note": _ADOBE_COMMUNITY_RIGHTS_NOTE + " This method's listing URL carries sort=latest_replies, which community.adobe.com/robots.txt disallows (Disallow: *&sort=*, read 2026-11-19): it must not be re-enabled as written.",
        "fallback_relationship": "archive_recheck",
        "purpose": ["candidate_discovery", "fallback"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "Enumeration does not depend on a search index or a query language, so it survives a blocked search endpoint -- the test pins exactly this:...",
        "Fixed-point pagination stop makes the walk deterministic and self-limiting",
        "Scoped to the product's own bug tab, so the listing is already topically filtered before any gate runs",
    ],
        "blind_spots": [
        "Only reaches what the bug tab paginates; a report filed on a general Premiere board is invisible",
        "latest_replies ordering means a long-dormant thread bumped by a reply outranks a fresh report",
        "No date filter at listing level -- freshness is only enforced later by context.since against the per-candidate extracted date",
    ],
        "failure_modes": [
        "Rate limiting: the live health row records blocked_reason: adobe_community_bug_tab_fetch_failed:rate_limited",
        "A blocked error breaks the page loop immediately (break), a non-blocked error continues to the next page",
        "An empty first page is tolerated (continue) but an empty later page ends the walk",
        "Detail-page fetch failures are recorded per URL as adobe_community_bug_tab_index_report_fetch_failed:<reason> and skipped",
    ],
        "execution": "No key, no auth, no JS. sort=latest_replies means the listing is ordered by LAST ACTIVITY, so the ordering is not the original post order (the repo's post_dates lesson applies: a listing stamp moves when someone replies). Page budget comes straight from context.max_pages with no separate cap.",
        "evidence_rules": "Discovery only; the emitted health note states accepted rows still require exact product, version, date, URL and issue gates. Its candidates go through the same apply_acceptance_gates + Premiere-specific post-gates as every other Premiere method.",
        "measured_notes": "Live _data/evidence_method_health.yml: adobe-premiere-pro, 2 rows, both status blocked, 0 candidates / 0 accepted, blocked_reason adobe_community_bug_tab_fetch_failed:rate_limited (yml:38-49). Test evidence: \"search rate limit does not stop fallback bug-tab method\" (1 accepted row) and \"method health records bug-tab separately\" == success under mocked HTML. The fixture also pins that the bug-tab extractor ignores the product landing URL and the search URL present in the same page.",
        "revisit_trigger": "A run where adobe_community_bug_tab_index reports success or no_results rather than rate_limited -- i.e. the listing is reachable again and the enumeration can be measured for real yield.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_premiere.py:53, :213-234, :344-353, :315-341, :723-732, :486-487; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_premiere_collector.py:62-71, :345-347, :372-375;...",
    },
    {
        "method_id": "github_officedev_issues",
        "method_family": "issue_tracker_search_api",
        "implementation": "officedev_office_js_issue_search_build_token_route",
        "source_family": "GitHub issues on OfficeDev/office-js (Microsoft's public Office JavaScript tracker)",
        "status": "active",
        "fallback_relationship": "control",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search"],
        "transport": ["github_api", "rest_json", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "github.com/OfficeDev/office-js"],
        "strengths": [
        "Structured fields beat prose: 'Host: is a far stronger product signal than the word PowerPoint appearing somewhere'",
        "Both the product and the build arrive as declared template answers rather than as inferred free text",
        "created_at is a stable original-post date",
    ],
        "blind_spots": [
        "Covers only the Office JavaScript add-in platform tracker; desktop regressions with no add-in surface are out of scope for this repository",
        "'web:' is only ONE of the ways a reporter marks a web build; the guard had to be widened from that literal form to the bare word",
        "Issue comments are unreadable by design",
    ],
        "failure_modes": [
        "Refusals through the shared transport (lib/github_api.py, G49): rate_limited (429; 403 with x-ratelimit-remaining 0, retry-after or a rate-limit body), access_denied (401; a 403 refusing the credentials), http_403_error (any other 403). The first stops every GitHub request for the rest of the run and ends the query loop; health reads blocked",
        "http_<code>_error, network_unreachable, payload_parse_failed",
        "request_budget_exhausted_after_<n>",
        "A bare build token finds nothing: 'repo:OfficeDev/office-js \"20228.20124\" returns 0 results' — GitHub's tokenizer does not match the dotted...",
        "The template's own placeholder '[Excel, Word, PowerPoint, etc.]' puts other products in every body; only the FIRST real application word...",
        "A version line naming both a web and a desktop build: taking whichever token appeared first 'would have attributed a web build to a desktop...",
        "Crash/event-log vocabulary (AppName, ModName, Faulting application/module) means the version token is a FAULTING BINARY's version, so the...",
    ],
        "execution": "Through lib/github_api.py (G49): truthful User-Agent, api.github.com only, paced at MIN_INTERVAL = 2.1 s, about 28 requests/minute, strictly under the documented 30/min authenticated search allowance. The issue author's login and id are not read. Unauthenticated search allows only 10 requests/minute, so a token is used when the environment offers one and the query budget stays...",
        "evidence_rules": "'Search is DISCOVERY ONLY -- a search hit is not evidence; the issue is fetched and adjudicated by the unchanged PowerPoint authority' (github_officedev_source.py:11-12). report_text is title + body + the desktop version field promoted to the front; comments are never folded in, because 'a maintainer's or another...",
        "measured_notes": "'a bare build token finds nothing. repo:OfficeDev/office-js \"20228.20124\" returns 0 results, while \"16.0.20228.20124\" returns 6 including the calibration issue' (github_officedev_source.py:14-17). 'unauthenticated search allows only 10 requests/minute' (github_officedev_source.py:17-19). 'Authenticated GitHub SEARCH is 30 requests/minute. 0.8s paced at 75/min, and the real merged run drained \"rate remaining\" by 4 per record until two records came back blocked. 2.1s is 28/min.' (github_officedev_source.py:47-49)....",
        "break_history": "Pacing was 0.8 s (75/min) against a 30/min authenticated allowance; a real merged run drained the rate budget by 4 per record until two records came back blocked, and the interval was raised to 2.1 s. Separately, the web/desktop guard keyed on the literal 'web:' form, letting 'web 16.0...', 'Office on the web...",
        "evidence": "auxsays/scripts/patch_collectors/github_officedev_source.py:1-26 (docstring: transport, two measured facts, structured fields), :38-68 (endpoint, pacing, field regexes), :106-127 (transport + 403/429 mapping), :130-163 (Host and desktop-version extraction),...",
    },
    {
        "method_id": "github_officedev_symptom_search",
        "method_family": "issue_tracker_search_api",
        "implementation": "officedev_office_js_issue_search_symptom_route",
        "source_family": "GitHub issues on OfficeDev/office-js",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search"],
        "transport": ["github_api", "rest_json"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "github.com/OfficeDev/office-js"],
        "strengths": [
        "Constant cost regardless of how many patch records a run covers",
        "Catches issues that state a build only in the structured version field while the title and body describe a symptom",
    ],
        "blind_spots": [
        "Only three query phrasings; recall is bounded by what someone thought to ask",
        "Product-level caching means a per-record symptom nuance is never queried",
    ],
        "failure_modes": [
        "Before the scope split, issuing all four queries per record sent '~75 of every 100 search requests as exact duplicates and exhausted the...",
        "Fixed phrasings: a symptom nobody worded as crash/settings/slideshow is unreachable",
        "Inherits the lib/github_api refusal taxonomy (rate_limited, access_denied, http_403_error) and request_budget_exhausted_after_<n>; since G49 the route's errors are carried to every record that reuses the cached result, so a refused route never reads as complete",
    ],
        "execution": "3 requests per run in total (one per symptom query), max_requests = len(GITHUB_SYMPTOM_QUERIES). The cache is per-run, not permanent: the graph — the only production path — calls reset_symptom_cache() each run (tests/test_powerpoint_evidence_integrity.py:250-261).",
        "evidence_rules": "Discovery only; identical Host-field product gate, identical desktop-only version rule and identical acceptance authority as the build route. Telemetry is reported as the RUN's cost as this record saw it: the record-specific request is added to the cached symptom cost, and the rate headers come from the most recent...",
        "measured_notes": "Control G4.3 pins at least 3 symptom queries, all repo-scoped, and G4.2 pins that no query hardcodes an issue number or URL (tests/test_powerpoint_github_officedev.py:127-131). MAX_GITHUB_QUERIES = 4 per record: 1 build query plus 3 symptom queries (microsoft_powerpoint.py:98-104). A real run's note reads 'Queries 4, requests 4, issues discovered 61, rate remaining 26/30' — 61 issues discovered reduced to 11 candidates after the PR and Host gates.",
        "break_history": "Originally all four queries were issued per record across 25 records, sending roughly 75% duplicate search requests and exhausting the 30/min allowance mid-run; fixed by splitting on SCOPE (record-specific build query vs product-level symptom queries) and caching the symptom half per run...",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_powerpoint.py:98-104 (queries + ceiling), :1451-1484 (scope split, caching, cross-route dedupe); auxsays/scripts/patch_collectors/github_officedev_source.py:228-272;...",
    },
    {
        "method_id": "github_issues",
        "method_family": "issue_tracker_search_api",
        "implementation": "project_repository_issues_search: obs-studio queries per version; comfyui enumerates issues by creation window",
        "source_family": "GitHub issues of the product's own public repository (obsproject/obs-studio, Comfy-Org/ComfyUI)",
        "status": "active",
        "fallback_relationship": "independent_primary",
        "purpose": ["community_discovery", "candidate_discovery"],
        "discovery_model": ["query_search", "enumeration", "api_pagination"],
        "transport": ["github_api", "rest_json"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["obs-studio", "comfyui"],
        "strengths": [
        "The project's own tracker: reporters are users of exactly this product, and created_at is the issue's own creation time, which a later comment never moves",
        "ComfyUI enumeration (created:>=<since>, newest first) reaches every issue in the window for all records in about eight requests, whatever spelling the reporter used for the version",
        "Opening posts only: a reply's version never becomes the reporter's identity",
    ],
        "blind_spots": [
        "Issue comments are never read",
        "ComfyUI's issue forms ask no version question, so identity rests on the version output ComfyUI itself prints (startup log, error-report system information, ComfyUI-Manager describe) or the reporter naming ComfyUI beside the number",
        "Patch tags with no GitHub Release (v0.45.1-v0.45.6 and similar) have no record, so reports declaring them cannot attach anywhere",
        "The OBS per-version query misses spellings GitHub tokenizes differently ('v0.44.0' is not '0.44.0')",
    ],
        "failure_modes": [
        "rate_limited / access_denied / http_403_error from lib/github_api; the first refusal stops every GitHub request for the rest of the run; a walk that read no page reports blocked and one cut short partial, never no_results; an OBS version whose issue fetch was refused is not evaluated and reads blocked",
        "A search result window over 1000 issues, or incomplete_results, is reported partial (search_result_window_truncated / search_incomplete_results)",
        "100-issue pages of log-heavy ComfyUI bodies measured about 1 MB against the 2 MB read cap, so ComfyUI pages hold 50",
    ],
        "execution": "Authenticated with the job's GITHUB_TOKEN when present (api.github.com only). Both products go through lib/github_api.py (G49): paced at 2.1 s, truthful User-Agent, pages followed by the Link header's rel=next (OBS no longer spends a search on an empty second page). One walk per run is shared by every ComfyUI record. OBS keeps its per-issue GET, because the search index can lag an edit the acceptance rules read.",
        "evidence_rules": "Discovery only. OBS candidates go to collect_obs_reports.evaluate_issue; ComfyUI candidates go through product identity resolution (patch_collectors/comfyui.py resolve_identity: core version only, never a package, custom-node, frontend or Desktop version, never a build past the release tag) and then the shared base.apply_acceptance_gates and lib.target_outcome role veto. Exclusions are stored as counted: false rows with their reason.",
        "measured_notes": "G42 (2026-11-18), Comfy-Org/ComfyUI, issues created 2026-09-29..11-19: 368 issues, 115 name one of the 10 newest releases exactly; a per-version search for the bare number found 78 of them, the bare and v-prefixed searches together all 115; offline replay through the shipped adapter accepted 60 across 9 of 10 releases (exclusions: not core identity 23, untagged build 23, custom node in failure path 5, one each concreteness, date, packages behind, repost).",
        "revisit_trigger": "A ComfyUI run reporting partial with search_result_window_truncated (the window outgrew 1000 issues), or ComfyUI adding a version field to its issue forms.",
        "evidence": "auxsays/scripts/patch_collectors/comfyui.py (enumerate_issues, resolve_identity, evaluate_issue, method_status); auxsays/scripts/collect_obs_reports.py:156-176 (OBS per-version search); auxsays/scripts/tests/test_comfyui_github_issues.py",
    },
    {
        "method_id": "creativecow_forum_index",
        "method_family": "html_link_enumeration",
        "implementation": "creativecow_premiere_forum_paginated_index_walk",
        "source_family": "creativecow_independent_editor_forum",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["api_pagination", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "Genuinely independent source family and transport -- an Adobe-wide block does not touch it",
        "Test-proven to carry the lane alone: \"Creative COW fallback can accept when Adobe methods are blocked\" accepts a row with source_type...",
        "Enumeration needs no query language, so there is no query-construction recall gap",
        "Its own canonicalizer refuses any host that is not creativecow.net, so a redirect off-site cannot smuggle a URL in",
    ],
        "blind_spots": [
        "Index-ordered, not version-ordered: the enumeration has no way to ask for threads about one patch, so exact-version recall depends entirely...",
        "Capped at 3 pages, so anything deeper in the forum is unreachable in a single run",
        "Cloudflare-style challenges are not solvable by this transport at all",
    ],
        "failure_modes": [
        "Bot-challenge wall: the live health row records blocked_reason creativecow_forum_index_fetch_failed:browser_challenge, produced by...",
        "A blocked error breaks the page loop; a non-blocked error continues to the next page",
        "An index page with no thread links ends the walk immediately",
        "unexpected_content_type:<type> is a distinct signature here (Premiere's blocked_signature checks Content-Type, unlike Acrobat's)",
    ],
        "execution": "No key, no auth. Hard page cap of 3. Fetches the thread page directly; source_date comes from <time datetime>, article:published_time/date/dc.date meta, or a \"Month D, YYYY\" text fallback.",
        "evidence_rules": "A distinct source_type (creativecow_forum_report) is preserved onto the accepted row, so the source family is visible in the stored evidence rather than laundered into the Adobe type. The emitted health note constrains it explicitly: \"This non-Adobe source is used only for specific Creative COW Premiere Pro forum...",
        "measured_notes": "Live _data/evidence_method_health.yml: adobe-premiere-pro, 2 rows, both status blocked, blocked_reason creativecow_forum_index_fetch_failed:browser_challenge, 0 candidates / 0 accepted (yml:102-113, :214-224). Test fixture: a 3-link index (thread, tracked duplicate of the same thread, forum root) yields exactly ONE thread URL and one candidate with no errors.",
        "revisit_trigger": "creativecow_forum_index_fetch_failed:browser_challenge clearing from the health rows -- the repo has already learned once that a CI-only refusal can be a request-header problem rather than an IP problem, so the header...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_premiere.py:48-49, :57, :79, :374-393, :417-443, :615-618, :635-644, :661-677, :894-906, :835-837, :500-501, :1013-1014; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_premiere_collector.py:104-126,...",
    },
    {
        "method_id": "help_center_section_link_enumeration",
        "method_family": "html_link_enumeration",
        "implementation": "elgato_help_center_section_article_links",
        "source_family": "Zendesk-style help centre section pages (help.elgato.com/hc/en-us/sections/...)",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search"],
        "transport": ["html"],
        "health_statuses": ["no_results", "partial", "success"],
        "proven_on": ["elgato-stream-deck", "elgato-wave-link", "elgato-camera-hub", "elgato-4k-capture-utility"],
        "strengths": [
        "discovery is cheap and total, so the expensive budget can be spent only on links not yet inspected",
        "order-preserving and URL-keyed, so section reordering neither starves nor duplicates",
    ],
        "blind_spots": [
        "only links present in the section HTML; no pagination walk, no sitemap",
        "a help-centre that renders its article list client-side would yield nothing (no JS execution)",
    ],
        "failure_modes": [
        "wrong-domain links must be ignored and never fetched",
        "query/fragment variants of the same article would otherwise duplicate work - hence _clean_url",
        "discovery truncation past MAX_DISCOVERED_LINKS makes links past the cap visibly unreachable, so the caller must NOT treat the sweep as...",
        "a bot-protection interstitial is not an empty section: Cloudflare serves help.elgato.com an HTTP 403 whose body is a Just a moment interstitial, and before the lib.http challenge guard the adapter parsed it, matched no product, and booked the run no_results -- a source actively refusing us read as a source with nothing new to say",
    ],
        "execution": "Zero HTTP requests. Bounded by the already-fetched, size-limited section HTML. A failure fetching the section page propagates so the source is booked as failing, unlike per-article failures (:259-261).",
        "evidence_rules": "Discovery-only. The count of VALID links is kept separately from the retained slice so a truncated discovery (total_valid > cap) is surfaced explicitly and never reported as a complete section sweep (:102-111, :265-266).",
        "measured_notes": "MAX_DISCOVERED_LINKS = 200 (:41); the discovery-ceiling test builds 250 valid same-domain links to prove a truncated section must not fake a complete sweep (tests/test_elgato_help_center_adapter.py:525-540).",
        "revisit_trigger": "Section discovery returns a non-empty link set from a CI runner. Today the section fetch itself is challenged, so enumeration never reaches its MAX_DISCOVERED_LINKS logic at all -- the ceiling test proves the truncation contract, not that the sweep runs.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/elgato_help_center.py:17-41 (the two-mechanism BOUND/PROGRESS comment, ARTICLE_SCAN_CEILING=12, MAX_DISCOVERED_LINKS=200), :84-99 (_clean_url/_is_elgato_article_url), :102-132 (_discover_article_links/_article_links),...",
    },
    {
        "method_id": "html_changelog_link_crawl",
        "method_family": "html_link_enumeration",
        "implementation": "generic_changelog_listing_to_detail_crawl",
        "source_family": "vendor changelog / release-notes listing pages (generic, plus a netlify_changelog profile)",
        "status": "disabled",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion", "archive", "fallback"],
        "discovery_model": ["incremental_feed", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "disabled", "no_results", "success"],
        "proven_on": ["netlify (profile netlify_changelog, breakage documented)", "openai-chatgpt / make / epic-unreal / unity / blender..."],
        "strengths": [
        "changelog_probe emits structural evidence about the listing itself - upstream_candidates vs matched_candidates vs extraction_mismatch - so...",
        "the probe cannot fire for a `generic` profile because there the family test IS the candidate test; the asymmetry is intended - the signal...",
    ],
        "blind_spots": [
        "no version pattern, no date validation, no product attribution on this path",
        "a vendor download portal (AMD/Intel drivers) or a forum news group has none of the /changelog/ URL shapes this crawler looks for, which is...",
        "10-link cap with no ledger, so there is no cross-run sweep (unlike the Elgato adapter)",
    ],
        "failure_modes": [
        "tag/category/author/pagination pages becoming patch records",
        "feeds and downloadable assets (.xml/.rss/.atom/.json/.zip/.pdf/.dmg/.exe/.pkg/images) are never changelog ENTRIES whatever path they sit...",
        "'?page=2' and '#top' are the SAME page - comparing raw URLs let a listing that has published nothing point at its own pagination and claim...",
        "EXTRACTION MISMATCH: the page still publishes entries and the configured extractor maps none of them - 'that is Netlify exactly: the...",
        "a title-derived version means a redesigned detail page silently changes record identity",
    ],
        "execution": "No auth/JS. Up to 1 + 10 HTTP requests per run. Retry/timeout come from ingestion.request or the flat ingestion.* fallbacks (:29-39).",
        "evidence_rules": "Deliberately avoids broad 'any /changelog link' scraping; source-specific profiles opt into narrow URL patterns 'so tag/archive pages do not become patch records' (:1-5). Records carry source_type 'html-changelog' and capture_status 'captured-from-official-html'. Version is whatever the detail page's title yields...",
        "measured_notes": "_candidate_links returns at most 10 links (:162). The Netlify breakage is recorded concretely: entries moved to slug-only URLs while NETLIFY_DETAIL_RE still demands the dated path (:200-206).",
        "break_history": "Netlify changed its changelog URL scheme to slug-only, which made every entry invisible to the netlify_changelog profile while fetches kept succeeding; that failure is what changelog_probe/extraction_mismatch was built to detect.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/download_portal_snapshot.py:1-4 and D:/Auxsays/.am/auxsays/scripts/adapters/official_forum_watch.py:1-4 - both are 4-line compatibility wrappers: `from adapters.html_changelog import fetch`. Neither implements an...",
    },
    {
        "method_id": "html_listing_link_enumeration",
        "method_family": "html_link_enumeration",
        "implementation": "changelog_listing_then_detail_fetch",
        "source_family": "vendor /changelog/, /release-notes/ and /releases/ listing pages (Netlify, plus every html_blog / official_forum_watch...",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion", "archive", "capability_probe"],
        "discovery_model": ["incremental_feed", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "stale", "success"],
        "proven_on": ["netlify"],
        "strengths": [
        "It is the only adapter in the fleet that can distinguish 'the page published nothing' from 'the page published entries my extractor cannot...",
        "The probe's family test is deliberately asymmetric: it 'cannot fire for a generic profile, because there the family test IS the candidate...",
        "_family_links has two hard-won exclusions. Feeds and assets are excluded by FEED_OR_ASSET_RE because 'Netlify's listing links...",
        "A mismatch claim is disarmed if any record came back that run: extraction_mismatch = probe flag AND candidate_count == 0 (patch_ingest.py,...",
        "A later fetch FAILURE clears a previously persisted mismatch, because 'a run that never reached the page observed nothing about the...",
    ],
        "blind_spots": [
        "No JS execution, so a listing whose entries are client-rendered yields zero links and (correctly) claims nothing",
        "The probe measures link SHAPE only; it cannot tell a listing that moved to a different path family (e.g. /blog/) from one that stopped...",
    ],
        "failure_modes": [
        "THIS IS THE FLEET'S LIVE BREAKAGE. Netlify moved to slug-only changelog URLs; NETLIFY_DETAIL_RE still demands a date path, so the fetch is...",
        "The per-profile filter is a two-way branch, not a registry: _candidate_links only special-cases 'netlify_changelog'; EVERY other...",
        "Hard cap of 10 candidate links per run (html_changelog.py:162), and one HTTP request per candidate, so deep backfill is impossible and the...",
        "Date extraction is a first-match regex over the first 8 KB of text (html_changelog.py:52-55); any earlier date-shaped string on the page...",
        "html_blog.py, official_forum_watch.py and download_portal_snapshot.py add NO acquisition logic — each is a four-line re-export of...",
    ],
        "execution": "Unauthenticated (lib/http.py:123-137 cannot mint an Authorization header). No API key, no JS. Network fan-out is 1 + up to 10 requests per run. CI-reachable — netlify fetches successfully on every scheduled run.",
        "evidence_rules": "official_ingestion authority. The probe output is health telemetry, never evidence — it lands in patch_ingest_state.json and the health row, and mismatch_note() exists so 'the persisted bucket, the health row, the ::warning annotation and the step summary cannot drift into four hand-maintained wordings of the same...",
        "measured_notes": "Measured on Netlify at commit 3a47e1f8 and recorded in lib/state.py:139-143: 'www.netlify.com/changelog/ returns HTTP 200 and 152 KB containing 41 /changelog/ links, and NETLIFY_DETAIL_RE in adapters/html_changelog.py requires /changelog/YYYY/M/D/slug/. Zero of the 41 match'. Live state 2026-09-29T08:02:22Z: netlify status 'broken', extraction_mismatch true, last_upstream_candidates 9, consecutive_empty_extractions 80, consecutive_failures 0, last_success_at equal to last_checked_at, run 438 ms. lib/state.py:76-79...",
        "break_history": "Worked, then broke structurally when Netlify changed its URL scheme. Before PR #136 the classifier returned 'degraded' for every zero-extraction run with a note admitting it could not tell a quiet source from a dead parser, and the run still reported success; classify_success now splits healthy / no_results / stale /...",
        "revisit_trigger": "Netlify's NETLIFY_DETAIL_RE is widened to slug-only URLs, or any source is enabled whose parser_profile name implies a rule _candidate_links does not actually implement.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/html_changelog.py:1-5, :15-22, :29-39, :42-65, :68-73, :138-147, :150-162, :165-168, :171-197, :200-217, :220-232, :262-292; D:/Auxsays/.am/auxsays/scripts/lib/state.py:75-79, :82-91, :94-111, :114-168, :171-235,...",
    },
    {
        "method_id": "adobe_acrobat_etk_release_notes",
        "method_family": "html_release_history",
        "implementation": "adobe_acrobat_dc_etk_release_notes",
        "source_family": "vendor developer/ETK documentation (www.adobe.com/devnet-docs/acrobatetk/tools/ReleaseNotesDC/)",
        "status": "active",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["adobe-acrobat-reader", "adobe-acrobat-pro"],
        "strengths": [
        "one adapter, two product identities, no duplicated fetch",
        "the two fixes (abbreviated dates + unnamed track sections) are deliberately COUPLED: admitting abbreviated rows without the track guard...",
        "platform and track are inherited from headings only when the block itself states neither",
    ],
        "blind_spots": [
        "tracks other than Continuous/Classic cannot be named, so their releases are dropped by design rather than mislabelled",
        "no installer size/checksum - Adobe-managed deployment exposes none",
        "shared-build attribution across Reader/Pro remains a known hazard class (widening WHO widens WHAT)",
    ],
        "failure_modes": [
        "abbreviated month names were silently discarded: _date_from_text returned '' and the fail-closed guard dropped every abbreviated row, with...",
        "an unmapped month token must fail closed rather than default to January, which would publish a confidently wrong release date",
        "a track heading the adapter cannot NAME ('Adobe Acrobat 2024 Track') must CLEAR the inherited track, or that section's releases are...",
        "Reader-only and Pro-only notes cross-contaminating",
        "(track, version) dedupe means a genuine second platform row for the same track+version is not emitted separately",
    ],
        "execution": "No auth/JS. fetch() is inert for any product_id outside {adobe-acrobat-reader, adobe-acrobat-pro} (:311-314). All candidates failing transport raises RuntimeError; a fetched-but-unparseable page returns [] (:339-342).",
        "evidence_rules": "official_ingestion only (official_only; :17-18). Fail closed: a release must establish track AND version AND date or it is skipped (:281-284). Applicability is data-driven: the default DC set is both Reader and Pro, narrowed only by an explicit 'reader only' / 'acrobat only' restriction in the release text; a release...",
        "measured_notes": "The date-format regression test pins 14 spellings including 'Jan 5, 2026', 'Sept 9, 2026' and 'Oct. 14, 2026', and asserts 'Smarch 4, 2026' -> '' (tests/test_adobe_acrobat_adapter.py:147-169). The MIXED fixture proves releases under an unnamed '2024 Track' heading are NOT published as Continuous and that a named track after an unnamed one is still labelled correctly (tests/test_adobe_acrobat_adapter.py:176-214).",
        "break_history": "Abbreviated-month rows were being dropped wholesale by the fail-closed date guard; fixed by DATE_MONTH_RE plus the abbreviated MONTHS entries, coupled with UNNAMED_TRACK_HEADING_RE.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/adobe_acrobat.py:1-23 (docstring), :33-69 (version/track/platform/APSB/date regexes + SECTION_TOKEN_RE), :80-90 (_request_options), :102-113 (_date_from_text), :127-141 (_applicability_for), :235-308...",
    },
    {
        "method_id": "adobe_helpx_release_history_direct_fetch",
        "method_family": "html_release_history",
        "implementation": "probe_photoshop_sources.py -- official Adobe HelpX desktop release-notes routes (canonical, /en/ locale, legacy release-note, whats-new, Creative Cloud release notes)",
        "source_family": "helpx.adobe.com official Adobe product release-notes / what's-new documentation (AEM-served)",
        "status": "blocked",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion"],
        "discovery_model": ["archive_lookup", "query_search", "enumeration"],
        "transport": ["rest_json", "rss_xml", "subprocess_curl"],
        "health_statuses": ["blocked", "disabled"],
        "proven_on": ["adobe-photoshop"],
        "strengths": [
        "cheap, bounded, honest: one JSON object per endpoint on stdout so a local run and a CI run can be compared line for line",
        "turns a remembered blocker into a re-measurable one, and the source config is required by test to name the script that re-measures it",
        "separates reachability from usefulness with two independent predicates (challenge detection and release identity)",
        "no repository mutation and no write permissions, so the measurement can never corrupt production data",
    ],
        "blind_spots": [
        "the probe never exercises the curl fallback that lib/http.fetch_text can enable for Adobe URLs, so it measures the urllib path only",
        "it cannot distinguish an IP-reputation block from a datacenter-ASN block -- only that the same runner gets 200 from www.adobe.com",
        "no JS rendering: if HelpX ever moved release history behind client-side hydration, the probe would report a 200 that fails...",
    ],
        "failure_modes": [
        "HTTP 403 from an Akamai-shaped edge filter on helpx.adobe.com for datacenter/GitHub Actions egress -- host-scoped, not endpoint-scoped",
        "reputation/rate-based blocking rather than request-shaped: no User-Agent or Accept variation fixes it, and the file states that...",
        "a 200 that is actually a challenge page, a redirect landing, or a client-side shell -- caught by CHALLENGE_RE (captcha|are you a...",
        "a 200 that responds but carries no release identity (no product name or no version token) -- caught by carries_release_identity",
        "bursting the host measures the probe's own rate limit instead of what a 24-hour production poll would see",
        "the original recorded blocker was WRONG ABOUT THE MECHANISM -- it said 'connection times out, zero bytes' while measurement shows a fast 403",
    ],
        "execution": "No auth, no API key (vendor documentation fetches are never authenticated; lib/http._headers is structurally incapable of minting an Authorization header, lib/http.py:123-137). No pagination, no JavaScript required (the canonical page loads normally in a real browser carrying version 27.10 plus its...",
        "evidence_rules": "Discovery-only? No -- this family is official_ingestion, i.e. the record itself. Must refetch the original? It IS the original. Snippet prohibited? Not applicable; the adapter is fail-closed on attribution instead: explicit desktop-Photoshop attribution, exact stable-version extraction (2X.Y / 2X.Y.Z) rejecting...",
        "measured_notes": "Re-measured 2026-09-27 from GitHub Actions (runner public IP 132.196.54.161) with 8s between requests, reproduced over two runs: EVERY helpx.adobe.com route answers HTTP 403 Access Denied from an edge filter in 0.08-0.14s -- canonical desktop release notes, the /en/ locale path, the legacy release-note path, whats-new, the AEM .model.json, the Creative Cloud release notes, and a known-issues control. www.adobe.com answers 200 from the same job. The canonical page loads normally in a real browser carrying version...",
        "break_history": "The configured blocker text claimed the canonical page 'is not reachable ... (connection times out, zero bytes)'. Measurement from CI refuted the MECHANISM: it is a fast HTTP 403 from an edge filter on helpx.adobe.com specifically, not a timeout, and www.adobe.com answers 200 in the same job. The probe workflow exists...",
        "revisit_trigger": "enabled flips to true only once an official Adobe route carrying release identity answers 200 from CI AND the adapter dry-run is byte-clean (_data/patch_ingestion_sources.yml:1224-1226).",
        "evidence": "probe_photoshop_sources.py:1-16 (why it exists), :34-65 (the HelpX candidate routes), :93-100 (challenge/version markers), :103-129 (probe row), :144-148 (the measured burst behaviour), :158-168 (usable-endpoint summary, exit 0 by design);...",
    },
    {
        "method_id": "adobe_photoshop_heading_release_notes",
        "method_family": "html_release_history",
        "implementation": "adobe_helpx_photoshop_desktop_release_notes",
        "source_family": "vendor help documentation (helpx.adobe.com/photoshop/desktop/whats-new/)",
        "status": "blocked",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["blocked", "disabled", "no_results", "success"],
        "proven_on": ["adobe-photoshop (parser proven on fixtures; ingestion never..."],
        "strengths": [
        "positive attribution instead of a deny-list",
        "three adversarial verification passes are pinned as regression tests, each case an empirically reproduced false positive",
        "over-rejection is explicitly tested against: benign feature words must not drop a genuine dated desktop release",
    ],
        "blind_spots": [
        "Adobe's canonical granularity is sometimes month-only, so some records can never carry a release day",
        "only the desktop line; every other Photoshop edition is out of scope by design",
        "community consensus is intentionally NOT implemented for Photoshop",
    ],
        "failure_modes": [
        "a foreign/dependency/older-version date in surrounding prose dating an undated release heading - prevented by heading-only extraction",
        "another Adobe product's version leaking because 'Photoshop' merely co-occurs - prevented by POSITIVE anchoring (the version must follow...",
        "non-desktop editions (web / iPad / Android / mobile / Elements / Express) detected by edition phrase, availability phrase, or parenthetical...",
        "a Unicode/non-breaking hyphen smuggling a prerelease term past BETA_RE - normalised to ASCII in _clean first",
        "a bare 'preview' is deliberately NOT a beta marker (it is a common feature word); only qualified prerelease forms count",
        "impossible calendar dates (Feb 30) rejected instead of emitted as an authoritative day-precision timestamp",
        "more than one distinct month in a heading, or conflicting days in the one month -> ambiguous -> dropped",
    ],
        "execution": "BLOCKED from CI egress. Every helpx.adobe.com route answers HTTP 403 Access Denied from an edge filter; www.adobe.com answers 200 from the same job, so the block is host-scoped rather than a dead endpoint. No auth is involved and no header variation fixes it. fetch() raises when every configured...",
        "evidence_rules": "official_ingestion only; records never carry consensus/community fields so write_update_record derives evidence_state=official_only and report count stays zero (:29-31). Four coupled fail-closed conditions: explicit desktop-Photoshop attribution, an exact stable 2X.Y[.Z] version, a deterministic date (day precision...",
        "measured_notes": "Re-measured 2026-09-27 from GitHub Actions (runner 132.196.54.161) with 8s between requests, reproduced over two runs: every helpx.adobe.com route answers HTTP 403 Access Denied from an edge filter in 0.08-0.14s - canonical desktop release notes, the /en/ locale path, the legacy release-note path, whats-new, the AEM .model.json, the Creative Cloud release notes, and a known-issues control. www.adobe.com answers 200 from the same job and the canonical page loads normally in a real browser carrying version 27.10...",
        "break_history": "Not a code break - the lane has never been activated. enabled stays false purely on source reachability.",
        "revisit_trigger": "enabled flips to true only once an official Adobe route carrying release identity answers HTTP 200 from CI and the adapter dry-run is byte-clean; re-measure with auxsays/scripts/probe_photoshop_sources.py via the...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/adobe_photoshop.py:1-38 (docstring incl. the CI-unreachability statement :35-37), :52-103 (version/non-desktop/beta regexes), :117-120 (HEADING_RE with the heading-only rationale), :158-205 (_release_date with precision...",
    },
    {
        "method_id": "adobe_version_heading_enumeration",
        "method_family": "html_release_history",
        "implementation": "helpx_release_notes_heading_parser",
        "source_family": "Adobe HelpX release-notes documents (one page, many versions)",
        "status": "blocked",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion"],
        "discovery_model": ["query_search"],
        "transport": ["html"],
        "health_statuses": ["blocked", "no_results", "success"],
        "proven_on": ["adobe-premiere-pro (parser proven on test fixtures only; CI has never received a HelpX page)"],
        "strengths": [
        "Test-pinned on real HelpX heading shapes: two <h2> headings 'May 2026 (version 26.2.2)' and 'April 2026 (version 26.2)' produce two...",
        "The test explicitly pins that an official record carries NO report_count: '26.2.2 remains official-only before community evidence' asserts...",
    ],
        "blind_spots": [
        "No known-issues extraction despite extractable_fields.known_issues being true in config; download_url, file_size and checksums are always...",
        "This path only fires when the fetched document actually contains version headings — against the community announcement that currently wins...",
    ],
        "failure_modes": [
        "Month-only headings pin published_at to the 1st: the test asserts published_at == '2026-05-01T00:00:00Z' for a 'May 2026' heading",
        "The last section is bounded by a 14000-character magic window",
        "The body of a Premiere record can be REPLACED by a hand-authored constant: when product_id == 'adobe-premiere-pro' and (source_type ==...",
        "A dormant hardcoded consensus seed exists: _premiere_262_pilot_consensus returns a fixed consensus_label 'Moderate',...",
    ],
        "execution": "BLOCKED from CI egress: helpx.adobe.com has answered every collection run with HTTP 403 Access Denied since 2026-09-08 (run 34252632666); before that the request timed out. No auth, no key, no pagination, no JS. Runs on whatever bytes the failover produced, which since then are always the pinned community announcement's, never a HelpX page.",
        "evidence_rules": "official_ingestion. The record carries official_note_status 'release_notes_captured', official_note_label 'Official release notes', capture_status 'captured-from-official-adobe-source', and the hand-authored bodies state their own class: 'AUXSAYS note: this is an official release-note/fixed-issue summary. Community...",
        "measured_notes": "The pilot-consensus seed is INERT in production: it is gated on ingestion.allow_legacy_premiere_pilot_consensus_seed (adobe_release_notes.py:342) and a repo-wide grep finds that key ONLY at that line — it appears in no YAML file. Live 2026-09-29 run produced 1 record for adobe-premiere-pro, and the seen ledger holds 2 identities total. 2026-11-19 (AUX-087 reopened): status corrected from active to blocked. CI has never received a HelpX page: runs took about 25 s (the HelpX timeout) until 2026-09-08 and get a fast 403 since, and the runs examined refresh the title-derived 26.2.2 id with upstream_candidates 0 (for example run 44502299432, 2026-11-19). That 2026-09-29 record was the pinned fallback's refresh, not this path. Two parser hazards stay open for the day this path first sees real bytes: the version-heading pattern's lazy span can cross element boundaries, and the release date is then read from the next 14,000 characters, which on a forum page are replies.",
        "revisit_trigger": "HelpX, or another official Adobe route carrying Premiere release identity, answers HTTP 200 from CI: this path then sees real markup for the first time and must be re-verified against that capture before its records are trusted. Separately: a Premiere version other than 26.2 / 26.2.2 is captured from a release_notes-classified URL — _premiere_release_notes_body will fall through to the parsed body and the record's substance will change shape without any...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/adobe_release_notes.py:20-37, :73-89, :175-196, :199-228, :243-279, :281-344; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_release_notes_adapter.py:47-80; repo-wide grep for allow_legacy_premiere_pilot_consensus_seed...",
    },
    {
        "method_id": "html_changelog_version_heading_enumeration",
        "method_family": "html_release_history",
        "implementation": "adobe_profile_heading_parser_in_html_changelog",
        "source_family": "Adobe HelpX-style release-note pages, addressed through the generic html_changelog adapter",
        "status": "staged",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["disabled"],
        "proven_on": [],
        "strengths": [
        "One page yields many patch records, which is the correct shape for a vendor that appends versions to a single document",
        "Explicitly exempted from the probe: the comment states it is 'Heading-driven, not link-driven: there is no candidate-link population to...",
    ],
        "blind_spots": [
        "UNREACHABLE in the current configuration. No source configured with adapter: html_changelog carries an adobe_* profile — the html_changelog...",
    ],
        "failure_modes": [
        "Month-only dates are pinned to the 1st of the month, so ordering within a month is lost",
        "The last section is bounded by a magic 18000-character window, not by document structure",
        "It is a SECOND implementation of the same mechanic as adobe_release_notes.py's _records_from_version_headings, with a different heading...",
    ],
        "execution": "No auth, no JS, single page fetch. Not currently reachable from configuration.",
        "evidence_rules": "official_ingestion authority; sets official_summary 'Adobe published {software} {version} release notes.' and capture_status 'captured-from-official-adobe-release-notes' (html_changelog.py:130-131).",
        "measured_notes": "Config cross-check of auxsays/_data/patch_ingestion_sources.yml: adapter html_changelog appears at lines 10, 95, 1937, 2022, 2420, 2837, 2922, 3092 and none of those profiles begins with 'adobe_'; the four adobe_*_release_notes profiles sit on adapter adobe_release_notes (lines 927, 1023, 1237, 1333). Of those four, only adobe-premiere-pro is enabled: true.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/html_changelog.py:20-26, :76-86, :89-135, :220-226; D:/Auxsays/.am/auxsays/_data/patch_ingestion_sources.yml:10, :95, :927, :1023, :1237, :1333, :1937, :2022, :2420, :2837, :2922, :3092.",
    },
    {
        "method_id": "office_app_release_notes_sections",
        "method_family": "html_release_history",
        "implementation": "microsoft_learn_current_channel_per_app_attribution",
        "source_family": "vendor documentation site (learn.microsoft.com/officeupdates/current-channel)",
        "status": "active",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion"],
        "discovery_model": ["query_search"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "heading-anchored identity: version, build and date all come from the section's own heading/pairing, never from surrounding prose",
        "forward-only ingestion floor is declared per source in YAML - explicit, auditable, repo-owned, not a side effect of the per-run record limit",
        "suite-wide entries carry BOTH the app id and microsoft-365-apps in an explicit applicability list rather than being blindly duplicated",
        "attribution is rendered as one of four labelled states (app_named / suite_wide / app_named_and_suite_wide / not_documented)",
    ],
        "blind_spots": [
        "only the configured channel and only the configured target_app",
        "record_floor_date '2026-07-23' means no build older than the oldest tracked 2607 build is ever created; widening history is a deliberate...",
        "suite-wide detection depends on a fixed phrase list",
    ],
        "failure_modes": [
        "build hijack: an unanchored 'Build N.N' search let prose ('Known issue: present since Build X', 'requires Build Y or later') become the...",
        "date drift: scanning the whole section for a full 'Month DD, YYYY' picks up dates quoted in feature prose",
        "cross-app credit: matching a bare app mention anywhere in the section credited another app's bullet to this app - 'pasting a chart from...",
        "a version heading read as an app sub-heading would take ownership of every bullet beneath it on a page that writes versions as <h3>",
        "unbounded historical backfill: relaxing the attribution gate makes every historical build on the page a candidate at once",
        "a malformed ingestion.record_floor_date raises instead of being ignored, because ignoring it would REMOVE the guard a one-character typo...",
    ],
        "execution": "No auth/JS. The sibling index page .../release-notes-microsoft365-apps returns a JavaScript shell to the urllib adapter -> 0 records; current-channel is fully server-rendered and parseable (patch_ingestion_sources.yml:3360-3363).",
        "evidence_rules": "official_ingestion only (official_only records, report_count unset). Fail-closed identity: a section must yield BOTH its own 'Version <ver> (Build <build>)' pairing and a release date or it is skipped (:882-897). Dedupe is per BUILD, not per version, because the canonical patch identity is (product_id, update_version,...",
        "measured_notes": "Measured on the live page, the unanchored whole-section date scan 'produced exactly one wrong date (2408 dated from an \"October 1, 2024\" service note) and zero right ones' (:888-892). record_floor_date '2026-07-23' is the release date of the oldest 2607 build already tracked, so the forward set is exactly the 2607 siblings and everything newer (yml:3374-3375).",
        "break_history": "Build hijack and prose-date attribution were both live defects fixed by anchoring to the section's own 'Version X (Build Y)' pairing and heading date; cross-app bullet credit was fixed by scoping attribution to the owning app sub-heading (:875-892, :627-639).",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/microsoft_office_updates.py:837-920 (_records_from_office_app_release_notes), :127-151 attribution constants, :591-614 _section_build, :617-682 _attribute_section, :685-705 _record_floor_date, :708-834 _app_record;...",
    },
    {
        "method_id": "adobe_community_search",
        "method_family": "html_search_result_scrape",
        "implementation": "adobe_community_t5_searchpage_html_scrape",
        "source_family": "adobe_community_legacy_t5_forums",
        "status": "blocked",
        "rights_status": "unresolved",
        "rights_note": _ADOBE_COMMUNITY_RIGHTS_NOTE,
        "fallback_relationship": "archive_recheck",
        "purpose": ["context_resolution", "candidate_discovery"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "broken", "disabled", "no_results", "partial", "success"],
        "proven_on": ["adobe-acrobat-reader", "adobe-acrobat-pro", "adobe-premiere-pro"],
        "strengths": [
        "Requests are deliberately capped so rate limiting moves the collector to fallback methods instead of retrying the blocked endpoint...",
        "Failure is diagnosable: the blocked_reason string carries the exact signature and a repeat count (\"reason xN\")",
        "Keeping it retired-not-deleted keeps the block re-testable with one env var (AUX-026 had to make the honesty half true: retiring it ALONE froze 286 Acrobat rows at `blocked` for months, because the health store retains what a run does not emit -- a retired method now reports `disabled` every run)",
    ],
        "blind_spots": [
        "Cannot see the inSided platform's newer content at all where it is not exposed as /t5 HTML",
        "Thread text has no post structure, so no author, rank, or per-post date is recoverable",
        "Premiere's copy has no per-method wall-clock deadline (only the collector-level rb.get_run_budget() check before each record), so its...",
    ],
        "failure_modes": [
        "HTTP 403 from the CloudFront edge -> _blocked_signature maps 401/403 to \"blocked\"; the live Premiere health row records blocked_reason:...",
        "429 / \"rate limit\" / \"too many requests\" -> rate_limited; \"captcha\" -> captcha_challenge; \"checking your browser\"/\"cloudflare\" ->...",
        "Even when the search page returns, the per-thread detail fetch is a second chance to be blocked, and a blocked detail fetch aborts the...",
        "On the /t5 path _clean_html concatenates the ENTIRE thread page including every reply, so post boundaries are destroyed and body prose...",
    ],
        "execution": "No key, no auth. Blocked from CI datacenter egress by CloudFront. Acrobat's copy is DISABLED BY DEFAULT and only re-enters the method tuple when AUXSAYS_ACROBAT_RETIRED_METHODS is set to 1/true/yes/on -- described as a deliberate one-off reachability probe, because \"a transport that is blocked from...",
        "evidence_rules": "Discovery only; identical downstream gates. Premiere's method_notes spell it out for every method: \"discovers candidate URLs only; accepted rows still require exact product, version, date, URL, and issue gates\" (adobe_premiere.py:493). URL specificity is enforced per-site and is STRICTER than...",
        "measured_notes": "Live _data/evidence_method_health.yml BEFORE AUX-026: adobe-acrobat-reader 69 blocked rows, adobe-acrobat-pro 74 blocked rows -- all FROZEN, not 143 attempts. They were the method's last real result before retirement and the store retains what a run does not emit, so they sat at `blocked` from 2026-08-07/09-01 while the active method refreshed daily. Since AUX-026 a retired Acrobat method reports `disabled` with a fresh last_run on every record the walk reaches, so a `blocked` row here now means a real current refusal.",
        "break_history": "Retired from the Acrobat collector after 143 recorded runs with a 100% block rate and zero accepted reports, on the explicit reasoning that the time it spent failing was a RECENT record at the end of the wall-clock-bounded walk that was never reached at all -- \"they were costing the reach they were supposed to widen\".",
        "revisit_trigger": "Run the Acrobat collector once with AUXSAYS_ACROBAT_RETIRED_METHODS=1 and check whether _blocked_signature still returns \"blocked\" on the /t5 searchpage from CI egress.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_acrobat_community.py:203-206, :230-231, :673-718, :151-159 (_retired_methods_enabled), :1277-1290 (retirement + measurement), :390-395, :461-468, :597-611;...",
    },
    {
        "method_id": "office_suite_update_history_table",
        "method_family": "html_table_enumeration",
        "implementation": "microsoft_learn_officeupdates_update_history_by_date",
        "source_family": "vendor documentation site (learn.microsoft.com/officeupdates)",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["microsoft-365-apps"],
        "strengths": [
        "conservative by construction: only real rows with BOTH a version and a build become records",
        "profile dispatch keeps three unrelated Office lanes in one file without a new adapter per lane",
        "an unknown parser_profile is simply not dispatched (fetch returns []) - declaration is not capability",
    ],
        "blind_spots": [
        "only the single configured mainstream channel is ingested; every other channel is deliberately invisible",
        "no per-app attribution on this path - generic suite channel/build rows are never attributed to an individual app",
        "no installer size/checksum: Click-to-Run managed, the public history exposes no package size",
    ],
        "failure_modes": [
        "DOM change / landing page with no table -> returns [] rather than fabricating a record",
        "preview / insider / beta channel rows are skipped so version numbers stay 1:1 with a record and canonical URLs cannot collide",
        "a non-date table cell could win the per-row date scan, so _date_from_text returns \"\" on no match instead of normalize_date(\"\") which...",
        "an impossible calendar date (e.g. 'March 40, 2026') is rejected by _iso_date rather than emitted",
        "all candidate URLs failing transport raises RuntimeError so source health reflects it; fetched-but-unparseable returns []",
    ],
        "execution": "No auth, no API key, no JS. Retry is only attempted for 408/429/500/502/503/504 (lib/http.py:280-281); hard 4xx is not retried. Browser-shaped User-Agent because 'some vendor documentation pages treat minimal script UAs more harshly' (lib/http.py:14-20). Vendor documentation fetches are never...",
        "evidence_rules": "official_ingestion only - the adapter never emits consensus/report fields, so write_update_record derives evidence_state=official_only (docstring :9-12). A row becomes a record only when the channel cell equals the configured channel AND a bare 3-4 digit version AND a build (\\d{3,6}\\.\\d{3,6}) are both present...",
        "measured_notes": "max_bytes default 900000; timeout 30s; retries 1; backoff 2.0s (:159-162).",
        "break_history": "Not recorded for this path in-file; the file's documented breakages sit on the per-app and Teams paths.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/microsoft_office_updates.py:304-351 (_records_from_office_release_notes), :39-40 ROW_RE/CELL_RE, :47-48 VERSION_CELL_RE/BUILD_CELL_RE, :67-68 DEFAULT_CHANNEL + EXCLUDE_CHANNEL_TOKENS, :154-164 _request_options, :926-934...",
    },
    {
        "method_id": "teams_version_history_table_anchored",
        "method_family": "html_table_enumeration",
        "implementation": "microsoft_learn_teams_app_versioning_identity_scoped",
        "source_family": "vendor documentation site (learn.microsoft.com/officeupdates/teams-app-versioning)",
        "status": "active",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion"],
        "discovery_model": ["hierarchy_walk", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["microsoft-teams"],
        "strengths": [
        "table-anchored identity: arming is per-table and single-use, so nothing is inherited",
        "defence in depth - section hierarchy is primary, the YYDDD build shape is a secondary guard",
        "the forward-only floor is the SAME helper the per-build PowerPoint lane uses; the boundary is a declared release DATE in config, never a...",
    ],
        "blind_spots": [
        "every other identity on the page (Mac / Web / VDI / Mobile, GCC/GCCH/DoD, Sovereign Gallatin, Classic Teams, preview rings) is deliberately...",
        "community consensus is intentionally NOT implemented for Teams",
    ],
        "failure_modes": [
        "identity leakage is 'the one failure this lane cannot absorb': a commented-out <h4>Windows</h4> would arm the next table and publish a Mac...",
        "an orphan foreign table whose only marker is its own header row, or one separated by prose, would leak if identity were inherited",
        "a ring/edition qualifier ('Public cloud offerings (Preview)') passing as production - headings are matched EXACTLY, not startswith",
        "an inline ring row inside the production table (caught on the normalized caption and per-row cell text, separator-flexible so...",
        "a rowspan-grouped 'Release year' header row must update the carried year at the TOP of the row or a build inherits a neighbouring...",
        "undated or impossible-date rows (February 30) fail closed",
        "unbounded historical backfill on activation",
    ],
        "execution": "No auth/JS. Source is CI-reachable: HTTP 200, server-rendered, 481 KB (yml:3337-3338).",
        "evidence_rules": "official_ingestion only. A row emits only when it establishes exactly ONE valid new-Teams Windows build (5-digit YYDDD, day-of-year 1-366), a calendar-VALID date from the split 'Release year' + 'Month DD' cells, and carries no inline ring/platform marker. Zero builds -> not a Teams Windows build; more than one ->...",
        "measured_notes": "The Windows/Public table carries the full history: 63 builds back to 2023-10-12 at activation; the runner writes record_limit new records per scheduled run while scanning a 200-wide window, so without the floor activation walks three years of builds onto the site two at a time (:556-566, yml:3306-3314). The page has 37 tables and the parser trusts exactly one (yml:3339-3341). Today's page has 43 HTML comments and none contains a heading, so comment stripping is hardening not a fix for observed markup (:483-485)....",
        "break_history": "The prior non-identity-scoped parser mislabeled Mac builds as generic 'Microsoft Teams'; that corpus was removed in commit 7787548d - 25 records deleted, the microsoft-teams state entry reset, zero replacements left behind, and the clean baseline is re-asserted every run by test_teams_record_cleanup.py (yml:3342-3347).",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/microsoft_office_updates.py:70-125 (identity constants + TEAMS_TOKEN_RE + TEAMS_FOREIGN_SECTION_RE), :354-361 _is_new_teams_windows_build, :364-373 _teams_published, :453-579 _records_from_teams_version_history,...",
    },
    {
        "method_id": "windows_current_versions_summary",
        "method_family": "html_table_enumeration",
        "implementation": "microsoft_learn_windows11_current_versions_summary_table",
        "source_family": "vendor release-health documentation (learn.microsoft.com/windows/release-health)",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["official_ingestion", "fallback"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["microsoft-windows-11"],
        "strengths": [
        "degrades gracefully: the lane keeps emitting the previous shape of record instead of emitting nothing",
        "KB is never guessed",
    ],
        "blind_spots": [
        "one record per TRAIN means the record's identity rolls forward every Patch Tuesday - the exact defect the primary path exists to fix",
        "known-issues / safeguard-hold / resolved-issue status pages are not parsed here (a documented fast-follow)",
    ],
        "failure_modes": [
        "a later 'end of servicing' table with the same columns could inject old / out-of-support versions, so the parser returns as soon as the...",
        "per-build history tables are excluded by their KB/Update-type columns",
        "DOM mismatch -> []",
    ],
        "execution": "No auth/JS. fetch() gates on parser_profile in {windows_release_health, generic, ''} and returns [] before any network call otherwise (:41, :611-615).",
        "evidence_rules": "official_ingestion only. LTSC / long-term rows are skipped. KB is attached only when exactly one KB maps to that exact latest build; a build mapped to two different KBs is dropped from the map entirely and the record carries an empty target_kb (fail-closed downstream) (:97-120, :201-208).",
        "measured_notes": "The test fixture deliberately keeps 24H2's latest build (26100.9999) out of the release-history table so its KB is omitted rather than guessed (tests/test_microsoft_release_health_adapter.py:60-64).",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/microsoft_release_health.py:221-286 (_records_from_windows_release_information), :97-120 (_build_kb_map), :39-41 SKIP_SERVICING_TOKENS/SUPPORTED_PROFILES, :636-639 (invoked only when the history parser returns nothing).",
    },
    {
        "method_id": "windows_release_history_per_update",
        "method_family": "html_table_enumeration",
        "implementation": "microsoft_learn_windows11_release_information_history_tables",
        "source_family": "vendor release-health documentation (learn.microsoft.com/windows/release-health)",
        "status": "active",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion", "community_discovery"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["microsoft-windows-11"],
        "strengths": [
        "derived, not hardcoded: the train->prefix mapping is stated by the page itself and fails closed on a contested prefix",
        "records are sorted newest-first and truncated by history_limit",
        "one record per cumulative update is what makes a superseded KB's reports countable on their own page",
    ],
        "blind_spots": [
        "current-supported versions only by design",
        "only tables whose header names both 'build' and 'kb article' are considered",
        "the ingestion window starts at history_since; nothing older is ever created",
    ],
        "failure_modes": [
        "hotpatch rows are a DIFFERENT servicing channel and were previously excluded only as a SIDE EFFECT of their tables having no 'servicing'...",
        "a substring veto on 'LTSC' dropped rows serving BOTH channels, including a train's own current build - the test is POSITIVE ('general...",
        "a build row carries no version column at all, so a missing/contested prefix map means the row is skipped rather than guessed",
        "no prefix map at all -> returns [] and the summary-table fallback takes over",
        "out-of-support trains (22621.x, 22000.x) never produce records because no supported version claims their prefix",
    ],
        "execution": "No auth/JS. canonical_url_pattern includes {target_build} (yml:3283).",
        "evidence_rules": "official_ingestion only - never emits consensus/report fields (docstring :11-14). A row must carry a real build (\\d{5}\\.\\d{3,5}), a real ISO availability date, a feature version resolvable from the prefix map, and must POSITIVELY name the General Availability Channel. KB is read from the row itself, not from the...",
        "measured_notes": "Measured live, one-record-per-train produced '38 counted evidence rows spanning five KBs on a page showing four' (:344-352). A substring LTSC veto dropped 57 rows reading 'LTSC - General Availability Channel', including 24H2's own current build (:404-408). 10 hotpatch records reached this checkout, each publishing prose claiming the General Availability Channel, which is false for a hotpatch row (:394-399); the test fixture carries two such rows so the rule is proven not merely asserted...",
        "break_history": "Hotpatch contamination (10 live records) and the LTSC substring veto (57 rows dropped) were both live defects; each was replaced by an explicit named-column rule.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/microsoft_release_health.py:337-429 (_records_from_release_history), :289-334 (_version_by_build_prefix), :123-218 (_record incl. EXACT PATCH IDENTITY comment :209-217), :67-74 candidate ordering, :611-651 fetch();...",
    },
    {
        "method_id": "learn_qna_thread_reply_harvest",
        "method_family": "in_page_harvest",
        "implementation": "context_resolution.independent_reports (lib/context_resolution.py:405-453), consumed by orchestrate_evidence_run.py:637-647",
        "source_family": "learn.microsoft.com/answers Microsoft Q&A question threads (source_type microsoft_learn_qna)",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["context_resolution", "candidate_discovery", "recheck"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "free recall: extra countable reports with no additional request, no additional rate-limit exposure and no additional blocking surface",
        "the strongest structural answer to the attribution problem -- instead of transferring a stranger's build onto the OP, it promotes the...",
        "module stays product-independent: the issue predicate is injected, so lib/ never imports a product collector",
    ],
        "blind_spots": [
        "answers only -- comments are not modelled by the segment parser, so replies made as comments are invisible",
        "the reply must state its build itself; a reply agreeing with a build named upthread is correctly but permanently lost",
        "yield is not separable in telemetry: independents share the learn_qna_segment_context health row, so the published numbers cannot say how...",
    ],
        "failure_modes": [
        "thread not in the budget cache or parse failed -> returns nothing at all (silent zero)",
        "machine-generated segment -> skipped (sentinel author id a1a1a1a1-a1a1-a1a1-a1a1-a1a1a1a1a1a1; bylines 'ai answer', 'ai-generated answer',...",
        "segment carries no segment_url -> skipped (it would fail source_url_is_specific downstream anyway)",
        "zero or ambiguous builds in the reply's own text -> skipped",
        "reply fails the injected concrete-issue predicate -> skipped, deliberately, to stop issue-borrowing",
        "bounded entirely by whatever the origin fetch already retrieved: if the thread fetch was blocked, this yields nothing",
    ],
        "execution": "No auth, no key, no rate limit of its own (it issues no request). Health is reported under the learn_qna_segment_context method_id rather than its own: an independent reply counts in BOTH candidates_found and accepted_candidates because validate_evidence_method_health enforces accepted_candidates...",
        "evidence_rules": "Discovery-only? No -- these become countable evidence, but only through the same unchanged authority: 'concrete issue, date and version gates all still apply, and a segment that fails them simply produces nothing' (lib/context_resolution.py:413-415). Must refetch the original? No, and it must NOT: refetching would...",
        "measured_notes": "Test-proven zero-cost property: with one origin resolution, budget.fetched == 1 after offering independent reports (tests/test_powerpoint_context_resolution.py:331). Production yield is folded into the 29 learn_qna_segment_context rows (4 accepted reports in total across the corpus), and the orchestrator separately records independent_accepted in method_plan['context_resolution'] (orchestrate_evidence_run.py:727-731).",
        "break_history": "Introduced with the R2 attribution correction as the alternative to the rejected design of pasting a reply's build onto the question. The counter-accounting had to be stated explicitly after per-key grouping removed the run-wide dilution that had hidden a latent accepted_candidates > candidates_found violation, which...",
        "revisit_trigger": "When independent_accepted in method_plan['context_resolution'] is consistently 0 across runs while independent_reports are being offered, the issue_predicate or the single-build requirement is the binding constraint,...",
        "evidence": "lib/context_resolution.py:138-154 (IndependentReport), :405-453 (implementation), :23-27 (doctrine); orchestrate_evidence_run.py:634-647 (production wiring and dedup), :700-716 (why independents are counted in both candidates_found and accepted_candidates);...",
    },
    {
        "method_id": "blackmagic_downloads_json_listing",
        "method_family": "json_api_listing",
        "implementation": "blackmagic_support_downloads_json",
        "source_family": "vendor download-portal JSON model (www.blackmagicdesign.com/api/support/us/downloads.json)",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion"],
        "discovery_model": ["enumeration"],
        "transport": ["rest_json"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["blackmagic-davinci"],
        "strengths": [
        "a durable vendor JSON model instead of a JS-rendered UI - no browser automation needed",
        "version candidates are tried in order (name, releaseNotesTitle, then every platform downloadTitle) so one missing field does not lose the...",
        "beta records, when enabled, keep a separate release_channel_label 'Public beta' rather than being merged with stable",
    ],
        "blind_spots": [
        "US locale endpoint only (/api/support/us/)",
        "no release-note body from the endpoint beyond the item's 'desc' field",
        "no checksum / per-platform installer metadata is captured",
    ],
        "failure_modes": [
        "Fusion Studio and Fairlight Live siblings share the family and must be excluded by name",
        "public betas are excluded unless ingestion.include_prereleases is explicitly set",
        "numericDate may be missing/garbage: _published_at falls back to a '28 Apr 2026' style string and returns '' if neither parses",
        "the endpoint exposes no installer file size -> file_size_status 'not_provided_by_source' with an explicit note",
        "duplicate canonical versions are collapsed via seen_versions",
    ],
        "execution": "No auth, no API key, no pagination - one document. A missing/none-list 'downloads' key raises ValueError rather than returning empty (:32-34).",
        "evidence_rules": "official_ingestion only, classified as a download portal: official_source_type 'download_portal', capture_status 'captured-from-official-blackmagic-support-api', and an explicit official_source_classification_note saying it confirms version availability and summary text while 'community evidence remains separate'...",
        "measured_notes": "Tests prove stable-only mode emits exactly one record from a three-item payload, skips 'DaVinci Resolve 21 Public Beta 2', keeps the Fusion Studio sibling out, and that prerelease mode preserves '21 Public Beta 2' as its own record with release_channel_label 'Public beta' (tests/test_blackmagic_support_downloads.py:123-137). CAUTION: D:/Auxsays/.am/auxsays/_data/source_health.yml:509-530 still describes this source as adapter_type html_blog, enabled: false, 'Manual watch', last_checked 2026-04-29 - that projection...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/blackmagic_support_downloads.py:1-7 (docstring), :24-51 (fetch), :54-65 (_fetch_json), :68-74 (_sort_key), :77-102 (_is_davinci_resolve_download/_download_titles), :105-125 (_normalized_version), :128-191...",
    },
    {
        "method_id": "nvidia_driver_lookup_json_listing",
        "method_family": "json_api_listing",
        "implementation": "nvidia_driver_lookup_json",
        "source_family": "vendor driver-listing JSON (gfwsl.geforce.com DriverManualLookup, one pinned desktop/Windows 11/DCH query per driver family) plus the per-driver details JSON on www.nvidia.com",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion"],
        "discovery_model": ["enumeration"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "no_results", "success"],
        "proven_on": ["nvidia-geforce-game-ready", "nvidia-studio-driver"],
        "strengths": [
        "the driver family is NVIDIA's own query parameter AND NVIDIA's own name for every row, both required, so a shared version number (621.14, 621.24) yields one record per family and never crosses",
        "version, branch, release date and driver page are supplied by the listing, never inferred; the details record for a NEW driver is an independent cross-check of the same download id",
        "one request per family when nothing is new",
    ],
        "blind_spots": [
        "the 12 newest stable desktop DCH drivers only; hotfix, beta and notebook packages are outside the query",
        "release date only (no time of day)",
        "Studio rows are not flagged WHQL by the listing, so WHQL gates Game Ready rows only",
        "NVIDIA App has its own version line and is not covered",
    ],
        "failure_modes": [
        "the lookup answers with Content-Type text/html although the body is JSON, so HTML is detected by content, not by header",
        "HTTP 401/403/429/451, a bot challenge, an HTML body or a refusing body suspend the method in this run and every later one until a reviewed config change clears it (a clearing time counts once it has passed, and once); a run that failed outright still commits the suspension",
        "a changed envelope, request echo or identity field is a schema stop (no records); a listing with rows but none of the family reads broken immediately",
        "a configured URL other than the pinned query, a redirect to another host, or a driver page off www.nvidia.com is a source-authority stop; redirects are bounded to the host asked and checked before they are followed (lib.http redirect_hosts), so nothing is sent to the other host",
    ],
        "execution": "Unauthenticated, honest client name, no retries, no downloads. Per family per run: one lookup plus at most two details reads, each for a driver not verified before (adapters/nvidia_driver_lookup.py DETAILS_PER_RUN).",
        "evidence_rules": "official_ingestion only: records are official_only with zero reports and carry driver_family, driver_branch, nvidia_download_id and provenance (source_origin, collection_method, collection_authorization). Any future user-report path must use lib/nvidia_driver_identity.report_family, under which an explicit other-family mention vetoes a thread's family.",
        "measured_notes": "Local reads 2026-11-19: both family lookups 200 in about 6 s, 12 rows each, Akamai-fronted; details 200 application/json in about 0.3 s and identical to the lookup row except a server tag. CI reachability is unmeasured until the first scheduled ingestion run, which is the probe.",
        "evidence": "auxsays/scripts/adapters/nvidia_driver_lookup.py (fetch, stop rules); auxsays/scripts/lib/nvidia_driver_identity.py (listing_matches, report_family); auxsays/scripts/tests/test_nvidia_driver_lookup.py; auxsays/_data/patch_ingestion_sources.yml (nvidia-geforce-game-ready, nvidia-studio-driver)",
    },
    {
        "method_id": "nvidia_forum_default_views",
        "method_family": "json_api_listing",
        "implementation": "nvidia_geforce_forum_default_views",
        "source_family": "NVIDIA GeForce forum (www.nvidia.com/en-us/geforce/forums), read through the calls its own pages make for the two default views: a community's pinned and 15 most recently active topics, and a topic's latest 25 top-level comments with the replies the forum embeds",
        "status": "active",
        "fallback_relationship": "primary",
        "purpose": ["community_discovery", "candidate_discovery"],
        "discovery_model": ["enumeration"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "disabled", "no_results", "partial", "success"],
        "proven_on": ["nvidia-geforce-game-ready", "nvidia-studio-driver"],
        "strengths": [
        "NVIDIA posts a feedback thread for every Game Ready release; users report problems there within hours, with the exact driver version and often a rollback or a contrast version",
        "each comment carries its own creation time, which replies, votes and edits never move",
        "one cycle per 12 hours of at most 16 requests serves both driver families; a thread whose last activity has not moved is not re-read",
    ],
        "blind_spots": [
        "only the latest 25 top-level comments of a thread and the replies the forum embeds are visible; older comments, later replies and other pages are never read, so coverage is a window, never the whole thread",
        "user topics are read only while the community's default listing shows them, or later if the thread cap, the request ceiling or the time budget deferred them (the deferred-thread queue keeps them until they are read, invalidated or quarantined)",
        "Studio drivers have no feedback thread; Studio reports appear as family-named comments in Game Ready threads or user topics",
        "a comment naming no driver family in a user topic (the shared-component defects) is stored unassigned and counts for neither family",
    ],
        "failure_modes": [
        "HTTP 401/403/429/451, a bot challenge, an HTML page where JSON was expected or a refusing body suspend the method in this run and every later one until a reviewed change clears it",
        "no redirect is followed, not even on the same host (an empty lib.http redirect bound, checked before the hop): any redirect is a source-authority stop with nothing sent to its destination",
        "a response missing the fields identity rests on is a schema stop: no rows that cycle, the last windows kept",
        "robots.txt of www.nvidia.com and of the API host is re-read every cycle; a policy that disallows the view, or one that cannot be read, skips the cycle",
        "possible missed comments between two cycles (no overlap with the last window, a boundary tie, a comment appearing inside the span already read, more new comments than the window shows) report partial with the reason; the number or content of missed comments is never inferred and never fetched",
        "a thread the thread cap, the request ceiling or the time budget could not reach reports partial for the versions its title names (every version, for a seed whose title is not known yet) and is kept in the state file with its reason until a later cycle reads it, longest-waiting first, or invalidates it with a recorded reason; queue depth and oldest deferral are in every health note a cycle writes after reading its state file",
        "a queued thread whose topic view answers 404/410 is quarantined: kept in the state file with its reason, never read again until a reviewed change releases it; a queued thread the listing does not show (other than a seed never read) cannot stop the cycle for the others: a success:false confirmed by another thread read in full that cycle quarantines it and the cycle goes on; a refusal of its own view still suspends the method and also quarantines it, except a 429, which keeps it queued; a 5xx, a timeout, another shape or a redirect keep it queued and send it to the end; quarantined threads are counted in every health note a cycle writes after reading its state file",
    ],
        "execution": "Unauthenticated, honest client name, no retries, at least 4 s between requests, at most 16 requests and 5 threads per cycle, one cycle per 12 hours whatever the lane's cron (patch_collectors/nvidia_forum_source.py). Every request must be one of the default-view calls or a robots file; anything else (page 2 and later, oldest-first, comment anchors, reply expansion, search, user pages, the all-communities listing) is refused before it is sent.",
        "evidence_rules": "Discovery only. A comment is a candidate only when its own text names a tracked version exactly. Family comes from a staff feedback thread whose title names exactly one version and one family (for that version only) or from the reporter naming it (lib/nvidia_driver_identity.report_family); otherwise the row is stored excluded for both families. Notebook reports (a first-person notebook always, and an unowned 'another laptop' too; another person's only through a possessive owner or inside an other-machine phrase's description), versions named only on a specification line, disclaimed attribution, module crashes without regression evidence for the record's own version and fine-only posts are excluded with their reasons. A row is keyed on the comment, so a comment served again under another thread is never a second row. Members' @handles and display names are removed from stored comment text and stored thread titles. Then base.apply_acceptance_gates and lib.target_outcome unchanged.",
        "measured_notes": "G46 Lane 2 measurement (2026-11-19, 14 requests, no refusal): the 621.14 feedback thread's earliest SSD-write report (comment 3633066, 2026-11-08 16:08Z) sat inside the latest-25 window from posting onward. Offline replay of the captured windows through the shipped path: Game Ready 621.14 7 counted, 621.24 2 counted (comment 3634344, a module crash that began on 621.01 and persisted on 617.42, is investigated); every SSD-topic comment family-unassigned. CI reachability is unmeasured until the first scheduled run.",
        "revisit_trigger": "A run reporting partial with possible_missed_comments on a feedback thread in its first days, or NVIDIA posting Studio feedback threads.",
        "evidence": "auxsays/scripts/patch_collectors/nvidia_forum_source.py (permitted_request, robots, Transport, compare_windows, state); auxsays/scripts/patch_collectors/nvidia_forum.py (evaluate_comment, family_reason, run_cycle, health); auxsays/scripts/tests/test_nvidia_forum_evidence.py",
    },
    {
        "method_id": "github_releases_api_listing",
        "method_family": "json_api_listing",
        "implementation": "github_rest_releases_api",
        "source_family": "github.com release pages of a single configured repository (api.github.com REST v3)",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion"],
        "discovery_model": ["api_pagination", "query_search", "enumeration"],
        "transport": ["github_api", "rest_json"],
        "health_statuses": ["blocked", "broken", "no_results", "stale", "success"],
        "proven_on": ["obs-studio", "comfyui"],
        "strengths": [
        "Structured JSON: version, date, body, asset name, asset byte size and checksum block all arrive as fields, so nothing depends on page...",
        "Breakage risk is recorded as Low and scrape_feasibility High for both configured products",
        "No HTML parsing at all, so it is immune to the extraction-mismatch class of failure that html_changelog has to instrument against",
    ],
        "blind_spots": [
        "Only two products are wired to this method (obs-studio, comfyui); it has never been exercised against a repo whose asset naming differs...",
        "No pagination means release history older than one API page is unreachable by this adapter, so the progressive-backfill design in...",
    ],
        "failure_modes": [
        "_preferred_asset carries a HARDCODED product allow-list: only obs-studio ('Windows-x64-Installer.exe', 'Windows-x64', '.exe') and comfyui...",
        "version = tag_name.lstrip('v') strips a CHARACTER SET, not a prefix (github_releases.py:46) — it is only safe for tags of the form vN.N",
        "A missing ingestion.api_url raises RuntimeError rather than degrading",
        "If the release body is empty the record ships a literal placeholder string, 'No official release body was returned by the GitHub Releases...",
        "An HTTP 403 (the shape an exhausted anonymous rate limit takes) is classified by lib/state.py:classify_error as error_type 'blocked' and...",
    ],
        "execution": "Through lib/github_api.py since G49: authenticated when GITHUB_TOKEN/GH_TOKEN is present, ONLY for https://api.github.com:443, truthful User-Agent, and the first refusal stops the other GitHub release source in the same run. Release bodies are stored without contributor handles (lib/contributor_credits.py). No JS. CI-reachable — it is running on schedule today.",
        "evidence_rules": "official_ingestion authority only. patch_ingest.py:12 states 'This is official-source ingestion only. Confirmed patch-specific consensus is intentionally deferred.' and patch_ingest.py:10 'Does not overwrite manually curated verdict/report/evidence fields on existing records.' None of the six adapters in this task map...",
        "measured_notes": "Live state 2026-09-29T08:02:19Z (auxsays/_data/patch_ingest_state.json): obs-studio status healthy, last_records_fetched 15, written 2, skipped 13, seen ledger 16, run 1198 ms. comfyui 2026-09-29T08:02:21Z status healthy, fetched 30, written 2, skipped 28, seen ledger 40, run 930 ms. patch_ingest.py calls the adapter with limit = max(record_limit, BACKFILL_SCAN_LIMIT) where BACKFILL_SCAN_LIMIT = 200 (patch_ingest.py:204) and SEEN_RETENTION = 200 (lib/state.py:25) — yet the runs returned 30 and 15, which is the...",
        "revisit_trigger": "A third product is configured with adapter github_releases — _preferred_asset will silently hand it assets[0].",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/github_releases.py:12-24 (asset preference), :26-31 (checksum split), :33-38 (single api_url fetch), :42-46 (draft/prerelease filter, tag normalisation), :52 (record identity), :66 (empty-body placeholder);...",
    },
    {
        "method_id": "reddit_listing_enumeration",
        "method_family": "json_api_listing",
        "implementation": "reddit_subreddit_new_listing_walk",
        "source_family": "reddit_subreddit_corpus",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["api_pagination", "enumeration"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "disabled", "no_results", "partial", "success"],
        "proven_on": ["blackmagic-davinci", "adobe-acrobat-pro", "adobe-acrobat-reader", "adobe-premiere-pro", "microsoft-powerpoint"],
        "strengths": [
        "Phrasing-independent: it reads what the community actually posted rather than what a query anticipated",
        "The single most expensive repeated fetch in the old design is now provably done once -- 'D1 version-invariant listing (new.json) fetched...",
        "Caching is semantically justified in-code as reuse of an invariant resource, not as a suppressed retry, so it cannot be mistaken for...",
    ],
        "blind_spots": [
        "Recency-bounded: /new only reaches back as far as the pages walked, so an older post is unreachable however well it matches",
        "Hint-gated: with version_hints supplied, a genuine report that spells the version differently than the hint is filtered out before the...",
        "limit=100 with max_pages typically 1 caps one subreddit at ~100 posts per run",
        "The since filter only applies when the candidate carries a source_date; a dateless candidate passes the window check",
    ],
        "failure_modes": [
        "HTTP 403 on both JSON listing endpoints:...",
        "Re-fetch amplification when no budget is attached: the pre-fix behaviour re-fetched the listing once per record (~130x) and helped run the...",
        "Pagination stops silently when `after` is absent, so a short first page ends the walk",
        "A listing fetch error breaks out of the page loop immediately -- there is no per-page retry",
    ],
        "execution": "Keyless. Cache lives on the RuntimeBudget and resets per collector invocation, so cross-product leakage is impossible ('B8 cache resets per collector invocation', tests/test_runtime_budget.py:257). Without a budget the cache is bypassed entirely and the listing is re-fetched per record...",
        "evidence_rules": "Discovery-only, identical to the search path: candidates are unfiltered discovery rows and the caller still applies exact version / product / issue / URL / date gates (reddit_source.py:744-752). The version-hint prefilter here is a cost control, not an acceptance decision -- the module never marks a candidate accepted.",
        "measured_notes": "limit=100 per page (reddit_source.py:848). Cache key 'reddit_listing_raw:<subreddit>'. The dedup test drives two records against r/Acrobat and asserts exactly one fetch of 'https://www.reddit.com/r/Acrobat/new.json?limit=100&raw_json=1' (tests/test_runtime_budget.py:323-329). Production blocked rows for this path show 1 listing failure per run alongside 3 search failures and 12-24 feed failures, totalling 'Fetch failures: 32' or 56 (evidence_method_health.yml:272-274, :432-434).",
        "break_history": "The per-record re-fetch is named in the runtime_budget docstring as a decisive contributor to the collect-step timeout in run 31086662777: 'the subreddit listing was re-fetched once per record (~130x)' (runtime_budget.py:5-6). _fetch_listing_raw's docstring records the fix and calls the old behaviour 'the proven...",
        "revisit_trigger": "www.reddit.com/r/<sub>/new.json stops returning 403 to the CI runner, or context.max_pages is raised above 1 for any product.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/reddit_source.py:681-691, :712-732, :835-898; D:/Auxsays/.am/auxsays/scripts/patch_collectors/runtime_budget.py:1-30; D:/Auxsays/.am/auxsays/scripts/tests/test_runtime_budget.py:303-330;...",
    },
    {
        "method_id": "stack_exchange_tag_listing",
        "method_family": "json_api_listing",
        "implementation": "stack_exchange_advanced_search_api_tag_route",
        "source_family": "Stack Exchange network (Super User + Stack Overflow)",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "superuser.com", "stackoverflow.com"],
        "strengths": [
        "Reaches reports worded in a way no query anticipated — the same argument method_routing.py:48-52 makes for keeping an inventory walk as a...",
        "Cheap and constant-cost: one request per site per run regardless of how many patch records a run covers",
    ],
        "blind_spots": [
        "Bounded by tag hygiene: a PowerPoint question filed under no PowerPoint tag is unreachable by this route",
        "No pagination beyond pagesize=50 newest-first, so a burst of tagged questions can push older ones out of a single run's view",
    ],
        "failure_modes": [
        "Sending one site's tag to the other site 'returns nothing and still costs a request'",
        "A `[:1]` slice over the sites once made the second site's tag dead configuration — declared but never queried",
        "Inherits every transport failure of the text route: rate_limited, request_budget_exhausted_after_<n>, quota_low_<n>",
    ],
        "execution": "Two HTTP requests per run in total (one per site), because the route is product-scoped and cached for the whole run; all record-specific cost is carried by the text route (microsoft_powerpoint.py:1082-1090). Keyless, same ~300/day shared quota and same 0.4 s pacing as the text route.",
        "evidence_rules": "Discovery only — shares the identical candidate builder, the identical attribution rule (question title and body only, never answers) and the identical unchanged PowerPoint acceptance authority as the text route. It emits into the SAME health row under method_id stack_exchange_search; the live note names it...",
        "measured_notes": "Controls S4.8/S4.9 assert exactly one Super User request carrying 'microsoft-powerpoint' and exactly one Stack Overflow request carrying 'tagged=powerpoint' (tests/test_powerpoint_evidence_integrity.py:290-311). Route composition is visible in the live health note: 'Queried: 17126.20126, PowerPoint 2312; plus the PowerPoint tag route' (auxsays/_data/evidence_method_health.yml:18006+).",
        "break_history": "A `[:1]` slice in the collector meant only the first site's tag was ever sent, making the second site's declared tag dead configuration; fixed and pinned by controls S4.8/S4.9.",
        "evidence": "auxsays/scripts/patch_collectors/stack_exchange_source.py:186-218 (two-route rationale + per-site tag), :135-145 (URL builder); auxsays/scripts/patch_collectors/microsoft_powerpoint.py:89-92, :1082-1095;...",
    },
    {
        "method_id": "adobe_community_algolia_search",
        "method_family": "json_api_search",
        "implementation": "adobe_community_insided_algolia_search_plus_gettopics_hydration",
        "source_family": "adobe_community_insided_forums",
        "status": "active",
        "rights_status": "unresolved",
        "rights_note": _ADOBE_COMMUNITY_RIGHTS_NOTE,
        "fallback_relationship": "fallback",
        "purpose": ["community_discovery", "candidate_discovery", "fallback"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["adobe-acrobat-reader", "adobe-acrobat-pro", "adobe-premiere-pro"],
        "strengths": [
        "The only Adobe acquisition path in this repo that has ever produced counted evidence",
        "Authoritative content: getTopics returns the canonical URL and the FIRST POST, so URL identity and post date are structural rather than...",
        "Post boundaries survive, unlike the /t5 HTML path where _clean_html concatenates every reply and destroys attribution to the opening author",
        "Carries author_rank (\"Participant\", \"Community Manager\") from the platform, so vendor-authored posts are distinguishable without inferring...",
        "original_post_date is taken from firstPost.creationDate, not from a listing stamp a later reply bumps",
        "Exact-patch lifetime window means a valid post-release report for an older-but-current patch cannot be hidden by the runner's 45-day...",
    ],
        "blind_spots": [
        "The searchToken key is anonymous and issued per call; if Adobe ever scopes or rotates the index name, availableIndexes[0] is taken blindly...",
        "Only the FIRST post is read. A defect reported for the first time in reply #7 of an existing thread is invisible to this method",
        "Body is truncated to 6000 chars at collection while report_text_excerpt stores only 280 -- an ~18x gap the module calls out as the reason...",
        "The bare five-digit build tail (e.g. \"21208\") is deliberately NOT an alias, so a reporter who writes only the tail is not matched at Level 1",
        "Adobe support documents in \"Problem: ... Solution:\" shape are NOT detected; one (thread 1288217, adobe-acrobat-pro 21.005.20058) is...",
    ],
        "failure_modes": [
        "searchToken blocked (401/403) -> no credentials, method returns [] with a recorded adobe_search_token_fetch_failed error and _method_status...",
        "searchToken payload incomplete (any of client_id / token / availableIndexes missing or empty) -> adobe_search_token_incomplete, no creds,...",
        "Malformed JSON at any hop: non-dict token response, non-dict Algolia response, non-list getTopics response -> empty result + recorded...",
        "invalid_json raised explicitly by _request_json rather than swallowed",
        "A topic with no canonical url, or with empty title AND body, yields no candidate",
        "Rate limiting / CAPTCHA / Cloudflare challenge detected by _blocked_signature (:597-611) mapping 401/403 -> blocked, 429 or \"rate...",
        "Wall-clock exhaustion mid-corpus: the collector stops and commits what it has (rb.emit(\"collector_budget_stop\")), a NORMAL partial outcome,...",
    ],
        "execution": "Keyless and CI-reachable: no API key, no account, no OAuth. The module names this as the whole point -- \"reachable from CI; the /t5 HTML search endpoint above is CloudFront-blocked from datacenter IPs, but these JSON endpoints are not\" (:207-209). No JS rendering needed (pure JSON). Hard caps per...",
        "evidence_rules": "Discovery only. The module states it explicitly: \"All acceptance gates are applied downstream by row_from_candidate; this method never widens them\" (adobe_acrobat_community.py:823-824) and \"Discovery only -- row_from_candidate still applies the unchanged edition/version/URL/date/issue gates\" (:786-787). Fail-closed...",
        "measured_notes": "Module, measured over the whole recorded history, 143 runs each (adobe_acrobat_community.py:1277-1285): adobe_community_algolia_search 0 blocked, 83 success, 128 accepted reports. Live _data/evidence_method_health.yml today: adobe-acrobat-reader 66 success / 38 no_results, 158 accepted over 1108 candidates; adobe-acrobat-pro 54 success / 54 no_results, 107 accepted over 1100 candidates; ZERO blocked rows for this method across both editions. Caps: MAX_ALGOLIA_QUERIES=3, MAX_ALGOLIA_HITS_PER_QUERY=8,...",
        "break_history": "The /t5 HTML search endpoint it replaced is CloudFront-blocked from datacenter IPs; these JSON endpoints were found to be reachable from the same CI egress. Two later fixes to this path: the exact-patch lifetime window (the global 45-day cutoff was hiding valid post-release reports for older-but-current patches, e.g....",
        "revisit_trigger": "A sustained run of `blocked` health rows for adobe_community_algolia_search (searchToken 401/403), or an adobe_search_token_incomplete streak indicating the searchToken payload shape changed.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_acrobat_community.py:207-217 (endpoint comment + constants), :730-747 (_algolia_credentials), :750-760 (_algolia_search), :763-775 (_get_topics), :785-815 (_topic_to_candidate), :818-868...",
    },
    {
        "method_id": "open_web_provider_issue_tracker_search",
        "method_family": "json_api_search",
        "implementation": "search_github_officedev_issues",
        "source_family": "github_officedev_office_js",
        "status": "historical",
        "fallback_relationship": "fallback",
        "purpose": ["context_resolution", "candidate_discovery"],
        "discovery_model": ["federated_search", "query_search"],
        "transport": ["github_api", "rest_json", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "Structured fields rather than prose: 'Host [Excel, Word, PowerPoint, etc.]: PowerPoint' and 'Office version number: web: 16.0.20329.45605;...",
        "An issue whose Host is Excel stays Excel however often it mentions PowerPoint",
        "Web-vs-desktop build disambiguation is explicit: 'Taking whichever token appeared first would have attributed a web build to a desktop...",
        "Token is optional and never logged, so the lane stays autonomous without credentials",
    ],
        "blind_spots": [
        "Query-form mismatch (see failure_modes) means the federation is very likely asking GitHub the one build spelling this module measured as...",
        "Single repo only: OfficeDev/office-js, which covers the Office JavaScript platform rather than PowerPoint desktop generally",
        "max_requests=1 means no pagination -- only the first 25 results of one search page can ever be seen per query",
        "Only issues matching the supported-host marker github.com/OfficeDev/office-js/issues/ are kept; a pull request or discussion URL is...",
    ],
        "failure_modes": [
        "Unauthenticated rate limit of 10 requests/minute -- the binding constraint on this provider",
        "Tokenizer mismatch on bare build tokens: 'repo:OfficeDev/office-js \"20228.20124\" returns 0 results, while \"16.0.20228.20124\" returns 6...",
        "The federation's build_queries emits the bare build form ('PowerPoint \"<build>\"'), not the 16.0.<build> form, so the single most...",
        "Provider-internal errors are swallowed into a discarded list and only an exception reaches the federation",
    ],
        "execution": "Works keyless; a token is used when present because 'unauthenticated search allows only 10 requests/minute' (github_officedev_source.py:18-19). Hard-capped at max_requests=1 per federation query, so one query is one GitHub search request (open_web_source.py:153-154). The native lane's default is...",
        "evidence_rules": "Discovery-only; the errors list passed in by this provider is a throwaway ([]), so provider-internal failures surface to the federation only as an exception with a reason token (open_web_source.py:153-154). Acceptance is the unchanged PowerPoint authority. The underlying module enforces two structural rules the...",
        "measured_notes": "Two measurements stated in-module: (1) 'repo:OfficeDev/office-js \"20228.20124\"' returns 0 results while '\"16.0.20228.20124\"' returns 6 including the calibration issue; (2) unauthenticated GitHub search allows 10 requests/minute (github_officedev_source.py:14-19). Search page size 25, sort=created, order=desc (github_officedev_source.py:188-190). Native-lane default max_requests=6 vs the federation's 1 (github_officedev_source.py:232; open_web_source.py:154). Supported-host marker maps to source_type...",
        "break_history": "REMOVED in G49 (2026-11-19): open_web_source.PROVIDERS no longer has github_search. Every URL it returned was discarded -- hydrate_discovered_url has no GitHub branch, so a GitHub URL hydrated to None without a single request and was never read (a code fact, pinned by suite test_github_api_transport P3.1/P3.2). The stored telemetry cannot show this on its own: 'hydrated' counts non-None results among the first 120 discovered URLs, and on 2026-11-19 32 of the 37 open_web_discovery rows read 'hydrated 120' and 5 read 'hydrated 119'. It cost about 296 searches a run (about 80% of all AUXSAYS GitHub search traffic) and passed errors=[], so GitHub refusals were invisible. OfficeDev issues stay covered by github_officedev_issues. Earlier: build-first search MUST use the full 16.0.<build> form or it silently returns nothing (github_officedev_source.py:14-17).",
        "revisit_trigger": "Only if hydrate_discovered_url gains a GitHub branch AND a measured report is reachable through the federation that github_officedev_issues cannot reach; any return goes through lib/github_api.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/open_web_source.py:52-59, :147-162, :220-247, :269-300; D:/Auxsays/.am/auxsays/scripts/patch_collectors/github_officedev_source.py:1-26, :40-45, :89-111, :188-190, :232-246.",
    },
    {
        "method_id": "open_web_provider_stack_exchange_api",
        "method_family": "json_api_search",
        "implementation": "search_stack_exchange_advanced_api",
        "source_family": "stack_exchange_network",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "Two sites in one provider, so Super User and Stack Overflow never need separate scheduling",
        "Uses the official API rather than scraping, which is the only transport that answers a scripted client at all",
        "Quota is observable and acted on before it runs out, rather than being discovered by a hard failure",
    ],
        "blind_spots": [
        "The provider makes two requests but the federation increments requests_made once, so telemetry['requests'] understates real API consumption",
        "No fromdate/tagged narrowing is passed from the federation, so the query alone must do all the scoping",
        "Answers and comments are out of reach by design, so a build named only in an answer is invisible -- a deliberate attribution-safety trade,...",
    ],
        "failure_modes": [
        "Daily quota exhaustion on a keyless client (300/day), signalled in advance by quota_remaining <= 10",
        "rate_limited via the federation's error_reason token",
        "HTML transport is not an option: the scripted-UA HTML page answers 403",
        "Request accounting undercount: two network calls are made per federation request slot, so the effective request budget for this provider is...",
    ],
        "execution": "Keyless, but quota-bounded: 'A keyless client gets a per-day quota (300 at time of writing) and the response carries quota_remaining; the collector reports it as telemetry and stops early rather than burning the budget' (stack_exchange_source.py:12-14). A run-wide stop (stack_exchange_source._STOP) covers all three PowerPoint callers: once the quota is clearly gone (quota_remaining <= 0, an HTTP 400 throttle_violation / error_id 502, rate_limited after the native lane's retry ladder, or a backoff above _MAX_BACKOFF_WAIT) every later call in the run raises rate_limited without sending, and this provider checks the stop before counting a request. The native lane raises a 'quota_low_<n>'...",
        "evidence_rules": "Discovery-only in this path. At hydration the collector re-fetches the single question through stack_exchange_source.request_json with BODY_FILTER and builds the candidate with item_candidate (microsoft_powerpoint.py:1336-1351). The load-bearing attribution rule lives in that module: report_text is the QUESTION title...",
        "measured_notes": "PAGE_SIZE=50, BODY_FILTER applied to both search and hydration (stack_exchange_source.py:56, :135-145). Keyless daily quota 300 'at time of writing'; low-quota threshold 10 (stack_exchange_source.py:12-14, :266-267). The module records the motivating find: PowerPoint 'had exactly one active discovery method (Microsoft Learn Q&A), and the live PowerPoint pages showed one accepted report in total ... for example a slideshow-annotation report on Build 20228.20124 that AUXSAYS could never see because nothing fetched...",
        "revisit_trigger": "A run records a 'quota_low_' error for the Stack Exchange source family, or open_web telemetry['requests'] is reconciled against actual API calls.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/open_web_source.py:52-59, :133-144, :158-162, :269-284; D:/Auxsays/.am/auxsays/scripts/patch_collectors/stack_exchange_source.py:1-27, :56, :135-153, :206, :250-267;...",
    },
    {
        "method_id": "reddit_search",
        "method_family": "json_api_search",
        "implementation": "reddit_subreddit_search_json",
        "source_family": "reddit_subreddit_corpus",
        "status": "blocked",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery", "fallback"],
        "discovery_model": ["api_pagination", "query_search"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "disabled", "no_results", "partial", "success"],
        "proven_on": ["blackmagic-davinci", "adobe-acrobat-pro", "adobe-acrobat-reader", "adobe-premiere-pro", "microsoft-powerpoint"],
        "strengths": [
        "Product-agnostic: the same function serves four collectors with only subreddits/queries/source_type/version_hints changed",
        "Fails soft by construction: fetch failures are appended to `errors` and never raised, so method health degrades to blocked/partial instead...",
        "Bounded fallback policy under a budget: at most 2 network attempts per logical discovery -- primary, then ONE documented alternate on a...",
        "Blocking is diagnosed, not guessed: blocked_signature() returns a stable token and emit_reddit_fetch_diagnostic() prints a URL-sanitized...",
        "Consecutive-failure circuit breaker: three consecutive failed query fetches abandon the subreddit",
    ],
        "blind_spots": [
        "Query-bound: a post that never uses the queried phrasing is invisible to this path; the listing and feed paths exist to cover that",
        "A version hint is NOT applied to search results -- _matches_hint is used only on the listing and feed paths, so the search path relies...",
        "Comments are never fetched; only title + selftext reach report_text, so a build named in a reply is unreachable",
        "reddit_failure_summary truncates to the first 4 endpoint failures, so a wide failure set is partly summarized away",
        "For PowerPoint the lane is disabled by default, so its recall is structurally zero there until the env flag is set",
    ],
        "failure_modes": [
        "HTTP 403 on every JSON search endpoint from CI: blocked_reason...",
        "HTTP 429 rate limiting, classified separately from a block by blocked_signature()",
        "Cloudflare / interactive browser challenge, detected from a cf-ray header or 'checking your browser' body text",
        "Login/auth interstitial ('login' + 'reddit' in the body) and captcha challenge",
        "HTML served where JSON was requested -> signature 'html_response:<page title>' rather than a silent parse error",
        "json_decode_failed when a 200 body is not JSON",
        "Endpoint-permutation storm: the unbounded ladder multiplies attempts per record, one of the causes of the 240-minute collect-step timeout",
    ],
        "execution": "Keyless by default; no API key required. Paced by AUXSAYS_REDDIT_REQUEST_DELAY_SECONDS (default 0.35s) between attempts on the unbounded path (reddit_source.py:212-223). CI-reachability is the problem, not auth: production health rows record all three JSON search endpoints answering HTTP 403 from...",
        "evidence_rules": "Discovery-only. The module docstring states it 'never accepts, counts, or gates anything on its own -- every product collector still applies its own deterministic acceptance gates (exact version, product context, concrete issue, specific URL, date) downstream via row_from_candidate / apply_acceptance_gates. More...",
        "measured_notes": "Production health, 2026-09-29 runs: reddit_search rows total 265 -- blackmagic-davinci 119 blocked + 1 partial, adobe-acrobat-pro 73 blocked + 1 broken, adobe-acrobat-reader 69 blocked, adobe-premiere-pro 2 blocked, microsoft-powerpoint 29 disabled (auxsays/_data/evidence_method_health.yml). A representative blocked row records candidates_found 0, accepted_reports 0, 'Fetch failures: 32' and the full endpoint ladder answering 403 (evidence_method_health.yml:262-274). Subreddit sets in production: PowerPoint...",
        "break_history": "PR #23 established the CI-blocked status that still gates the PowerPoint fallback off by default (microsoft_powerpoint.py:1024, :1049-1052). Production incident run 31086662777: the scheduled collect step ran to the 240-min timeout and never reached consensus/QA/writeback; forensics named 'Acrobat/Reddit discovery is...",
        "revisit_trigger": "A reddit_search health row stops carrying http_403_Blocked in blocked_reason from a CI runner, or AUXSAYS_POWERPOINT_REDDIT_FALLBACK is set true and a run produces candidates_found > 0.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/reddit_source.py:1-14, :33-50, :160-180, :212-231, :236-305, :321-393, :543-557, :638-646, :664-678, :735-832; D:/Auxsays/.am/auxsays/scripts/patch_collectors/microsoft_powerpoint.py:169-173, :982-984,...",
    },
    {
        "method_id": "stack_exchange_search",
        "method_family": "json_api_search",
        "implementation": "stack_exchange_advanced_search_api_text_route",
        "source_family": "Stack Exchange network (Super User + Stack Overflow)",
        "status": "active",
        "fallback_relationship": "independent_primary",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "superuser.com", "stackoverflow.com"],
        "strengths": [
        "Keyless and CI-reachable; no token to provision or leak",
        "creation_date is a true original-post date, so the release-window gate is not fooled by late replies",
        "Two independent sites in one adapter, each with its own tag namespace",
    ],
        "blind_spots": [
        "The plain HTML question page returns 403 to a scripted user agent — there is no HTML fallback transport for this source",
        "Answers and comments are unreadable by design, so a build that only appears in a follow-up answer is invisible here; same-author follow-up...",
        "Tag and text routes are the only shapes; there is no user-scoped or revision-history route",
    ],
        "failure_modes": [
        "rate_limited — HTTP 429/503 named distinctly from http_4xx so method health reads 'capacity-limited', not 'broken endpoint'",
        "http_<code>_error for any other HTTP status",
        "network_unreachable on URLError",
        "payload_parse_failed / payload_not_object on a non-JSON or non-dict body",
        "api_error_<error_id> when the API answers 200 with an error envelope",
        "request_budget_exhausted_after_<n> — recorded as an error and returns early",
        "quota_low_<n> when the shared daily keyless quota nears exhaustion",
    ],
        "execution": "Keyless, no credential needed; CI-reachable because 'the plain HTML page returns 403 to a scripted user agent, so the API is the only viable transport' (stack_exchange_source.py:10-12). Quota is ~300/day for a keyless client, SHARED by every AUXSAYS run from the same IP, and quota_remaining is read...",
        "evidence_rules": "DISCOVERY ONLY: 'It performs no acceptance decision: every candidate goes through the same unchanged PowerPoint authority as Learn Q&A, so discovery diversity never becomes acceptance divergence' (stack_exchange_source.py:16-19). report_text is the QUESTION's own title and body; answers and comments are deliberately...",
        "measured_notes": "Keyless per-day quota '300 at time of writing' (stack_exchange_source.py:12). Budget regression measured at '18 calls against a declared budget of 4' when the counter counted only successful payloads during a 429 storm (stack_exchange_source.py:228-230). Live health row 2026-09-29T07:18:06Z for microsoft-powerpoint 2312/17126.20126: status low_confidence, candidates_found 100, accepted 0, rejected 100, top rejections missing_powerpoint_version=69, product_not_powerpoint=24, different_version_not_target=4,...",
        "break_history": "The request budget originally counted successful payloads, so a 429 storm retried each route three times while the counter stayed at zero — measured at 18 calls against a declared budget of 4 (stack_exchange_source.py:226-234). Later (2026-12-23): the quota ran out part-way through a run and every later record still sent its calls; a run-wide stop now ends Stack Exchange traffic for the run once the quota is clearly gone (pinned by tests/test_stack_exchange_quota_stop.py). Pinned by control S4.7 in tests/test_powerpoint_evidence_integrity.py ('a 429 storm...",
        "evidence": "auxsays/scripts/patch_collectors/stack_exchange_source.py:1-27 (module docstring: why/transport/attribution), :39-57 (endpoint + limits), :102-127 (transport + error taxonomy), :135-145 (search/advanced URL), :148-183 (candidate shape), :186-268 (route loop +...",
    },
    {
        "method_id": "adobe_community_known_url_recheck",
        "method_family": "known_url_recheck",
        "implementation": "premiere_stored_evidence_url_refetch",
        "source_family": "auxsays_own_consensus_evidence_store",
        "status": "active",
        "rights_status": "unresolved",
        "rights_note": _ADOBE_COMMUNITY_RIGHTS_NOTE + " The URLs come from AUXSAYS's own evidence store, but each recheck fetches the report page from Adobe Community again.",
        "fallback_relationship": "archive_recheck",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search", "direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "Immune to search-endpoint and listing blocks -- it needs only the detail page",
        "Canonicalization means a stored URL with stale tracking params still resolves (pinned by the test fixture, which stores ...?utm=old and...",
        "Cheap and deterministic: no query language, no ranking, no pagination",
    ],
        "blind_spots": [
        "Strictly backward-looking: it can only re-see what was already found",
        "Scoped to the record's exact update_version, so it will not surface a stored URL filed against a sibling version",
        "A 404 on a deleted thread is recorded as a fetch failure, not as an explicit retraction signal",
    ],
        "failure_modes": [
        "Per-URL fetch failure recorded as adobe_community_known_url_recheck_report_fetch_failed:<reason>; the live health file shows exactly this...",
        "load_evidence() failure is swallowed to an empty list (try/except Exception -> rows = []), so a broken store silently yields zero URLs...",
        "Cold-start vacuity: for a version with no stored evidence there is nothing to recheck, so the method can never bootstrap a new patch",
    ],
        "execution": "No key, no auth. Cost is bounded by how many rows the store already holds for that exact (product, version), which is typically small or zero -- hence no_results is its normal healthy state when the version has no stored rows yet.",
        "evidence_rules": "Discovery only -- it re-supplies a candidate, it does not re-assert the stored verdict. The refetched candidate goes through row_from_candidate exactly like a newly discovered one, so a previously counted report that no longer passes a gate comes back rejected. Note this is a discovery input, not the repo's...",
        "measured_notes": "Live _data/evidence_method_health.yml: adobe-premiere-pro, 2 rows -- one no_results (26.2.2, blocked_reason empty) and one blocked (26.2) with blocked_reason: adobe_community_known_url_recheck_report_fetch_failed:rate_limited x2; adobe_community_known_url_recheck_report_fetch_failed:http_404_none (yml:54-64, :166-176). 0 accepted over both.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_premiere.py:237-240, :356-370, :315-341, :886-891, :487; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_premiere_collector.py:325-351; D:/Auxsays/.am/auxsays/_data/evidence_method_health.yml:54-64,...",
    },
    {
        "method_id": "learn_qna_question_hydration",
        "method_family": "known_url_recheck",
        "implementation": "microsoft_qna_question_page_hydration",
        "source_family": "Microsoft Learn Q&A (learn.microsoft.com/answers) — individual question pages with schema.org QAPage JSON-LD",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["context_resolution", "candidate_discovery", "recheck"],
        "discovery_model": ["enumeration", "direct_fetch"],
        "transport": ["rest_json", "rss_xml", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [],
        "blind_spots": [
        "Captures only the opening post, so a build the SAME author states in a follow-up is left entirely to lib/context_resolution re-reading the...",
        "author_id is taken only from the question segment; a thread whose JSON-LD omits authorId yields an empty id and same-author resolution...",
        "One request per question makes this the cost centre of the lane; at 45 hydrations against 561 enumerated questions in the sampled run, most...",
        "Depends on Learn serving schema.org QAPage JSON-LD; if that structured data disappears, the page still fetches 200 and the candidate...",
    ],
        "failure_modes": [
        "Emits NO health row of its own — every transport failure is appended to the owning lane's error list and surfaces as...",
        "A page with no parsable thread AND no title yields None rather than an empty candidate",
        "Answers and comments are deliberately excluded from report_text: 'a question is one author's report, and merging an answerer's words would...",
        "source_date is deliberately the tag listing's LAST-ACTIVITY date, not the asked date — stamping the asked date made the authority refuse a...",
        "original_post_date is recovered from the page itself and falls back to the listing date when it cannot be established",
        "report_text is truncated to 6000 characters",
        "Hydration is the expensive half and is the first thing truncated under budget: the cap is 45 per run and the truncation is recorded as an...",
    ],
        "execution": "No auth, no API key, no JS. One HTTPS GET per question, paced at 0.35s, capped at 45 per run and memoised product-level so 25 records share one hydration set. CI-reachable — the owning lane's 29 stored health rows are all no_results, never blocked.",
        "evidence_rules": "Enrichment, not authority: the hydrated candidate 'goes through the same unchanged PowerPoint authority as every other method' and 'Nothing is counted until the unchanged authority proves exact patch identity' (:12-14, :24-25). The page must be refetched from its ORIGINAL source — the open-web dispatcher stores 'the...",
        "measured_notes": "Measured on live thread 5976427: 'the only build on the page is the reporter's EXCEL version string. It is the same author, so same-author resolution WOULD reach it -- the protection is that lib.build_claims withholds the 16.0. full form until the application is proven' — asserted by tests T6.1 (build_tokens on the Excel string returns []) and T6.2 (the bare form 'Build 20228.20124' still returns ['20228.20124'], so the guard is not blanket suppression) (test_powerpoint_qna_tag_enumeration.py:204-214). Measured on...",
        "break_history": "Originally stamped candidates with the ASKED date, which made the authority refuse reports as date_before_release_or_undated even after context resolution had correctly recovered the build (measured on 5956657). Changed to the last-activity date, with the true creation date carried separately as original_post_date via...",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_qna_tags_source.py:15-19 (two-stage cost rationale), :31 (lib.post_dates import), :121-139 (shared HTML fetch), :147-156 (shared canonicaliser, dedupe-by-URL rationale), :230-266 (question_candidate:...",
    },
    {
        "method_id": "learn_qna_segment_context",
        "method_family": "known_url_recheck",
        "implementation": "learn_qna_thread_segment_resolution (lib/context_resolution.py + lib/source_segments.parse_learn_qna_thread, driven by orchestrate_evidence_run.Pipeline.resolve_context)",
        "source_family": "learn.microsoft.com/answers Microsoft Q&A question threads (source_type microsoft_learn_qna)",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["context_resolution", "candidate_discovery", "recheck"],
        "discovery_model": ["query_search"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "recovers reports that a search-RSS item structurally cannot demonstrate: the title says '2607 crashes on save' and the build is further...",
        "attribution is by AUTHOR ID, so a reporter may complete their OWN report in a later comment, while a stranger's build is still never...",
        "zero inference: release-date proximity, 'latest update', rollout chronology and any LLM reasoning are explicitly forbidden and structurally...",
        "fully auditable: every attempt returns a ResolutionOutcome naming source URL, segment, author, builds found, per-role counts and the excerpt",
        "deterministic and offline-testable because the transport is injected",
    ],
        "blind_spots": [
        "COMMENTS ARE NOT MODELLED. They are absent from the structured data and carry no data-comment-id in the markup, so a build stated in a...",
        "the question segment carries NO timestamp of its own; callers must supply one from the discovery candidate",
        "answer permalinks (/answers/a/<id>) do not satisfy the repo's source_url_is_specific gate, so segments are addressed by a #answer-<id>...",
        "within one community read by several methods, the evidence_rows_added split between methods is approximate -- only the family total and 'no...",
    ],
        "failure_modes": [
        "fetch_blocked -- HTTP 401/403/429, or a 200 body containing 'captcha' / 'access denied' / 'request blocked'",
        "fetch_broken -- non-200, any transport exception (caught as telemetry, never a crash), or a page with no QAPage block / an unexpected...",
        "segment_not_identified -- the fetched page is not the thread the candidate came from (question id mismatch), or an #answer-<id> anchor...",
        "cross_segment_build_ignored -- a build exists on the thread but a DIFFERENT author stated it; nothing is borrowed, and the event is...",
        "conflicting_build -- two or more builds in the reporter's own text with no single one placed in the current/failing role by its own author",
        "no_explicit_build -- including the case where the ONLY build named is positively placed elsewhere (rolled back to, other machine,...",
        "budget exhaustion -- fetches=200 on every recorded production run, i.e. the stage is saturated rather than complete",
        "a machine-generated ('AI answer') segment is never offered as evidence; detection is fail-closed on a sentinel author id and on bylines...",
    ],
        "execution": "No auth, no API key, no token (this transport is hand-rolled urllib and cannot carry credentials). No pagination -- one fetch per thread. No JavaScript needed: learn.microsoft.com/answers question pages are server-rendered and embed the QAPage JSON-LD (lib/source_segments.py:10-12). CI-reachable...",
        "evidence_rules": "Discovery-only? No -- this stage produces COUNTABLE evidence, but only by handing the candidate back to the unchanged authority (ppt.row_from_candidate) which re-decides product, version, channel, build, date and concrete issue for itself (lib/context_resolution.py:78-80, orchestrate_evidence_run.py:626-632). Must...",
        "measured_notes": "Production: 29 evidence_method_health rows for this method_id -- 27 status=partial, 2 status=success; accepted_reports 0 on 27 rows, 1 on one, 3 on one (4 accepted reports total); every row carries blocked_reason: context_fetch_blocked and notes 'segment-scoped exact-build resolution; fetches=200', with candidates_found 204-211 (_data/evidence_method_health.yml:17782-17794 and 28 sibling rows). Widening the resolvable set to missing_powerpoint_version took the resolvable population from 15 rows to 2155; a budget...",
        "break_history": "(1) Attribution was scoped by segment_key, so a reporter's OWN later post counted as a stranger's and the build was discarded; rescoped to author_id (lib/context_resolution.py:311-326, test_powerpoint_same_author_context.py:1-10). (2) Segments were joined with a bare space; _CLAUSE_SPLIT_RE breaks on newline but not...",
        "revisit_trigger": "Every recorded production run ends with budget.fetched == max_fetches (notes: fetches=200) while eligible threads exceed it; revisit the budget when a run finishes with fetches < max_fetches, or when blocked_reason:...",
        "evidence": "lib/context_resolution.py:100 (METHOD_ID = \"learn_qna_segment_context\"), :1-46 (doctrine), :240-402 (resolve_candidate), :456-473 (augmented_candidate); lib/source_segments.py:1-33 (what was measured on learn.microsoft.com/answers);...",
    },
    {
        "method_id": "stack_exchange_question_refetch",
        "method_family": "known_url_recheck",
        "implementation": "stack_exchange_questions_endpoint_rehydration",
        "source_family": "Stack Exchange network (Super User + Stack Overflow)",
        "status": "active",
        "fallback_relationship": "control",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "superuser.com", "stackoverflow.com"],
        "strengths": [
        "One canonical spelling per report: the native lanes and the federated lane converge on the same candidate shape, so the same thread found...",
    ],
        "blind_spots": [
        "Consumes the shared daily keyless quota on top of the search routes",
        "No conditional / If-Modified-Since request — every rehydration is a full fetch",
    ],
        "failure_modes": [
        "Identical transport taxonomy to the search routes (rate_limited, http_<code>_error, network_unreachable, payload_parse_failed)",
        "A URL whose /questions/<id> segment is absent silently yields None",
        "Hydration exceptions are caught at the caller and recorded as method-health errors against open_web_discovery",
    ],
        "execution": "One paced API request per URL, drawing on the same ~300/day keyless quota as the search routes. Bounded by OPEN_WEB_MAX_HYDRATIONS = 120 per run at the caller, with per-row exception capture into method-health errors (microsoft_powerpoint.py:120-123, 1380-1392).",
        "evidence_rules": "'Fetch a discovered URL from its ORIGINAL source and build a candidate' — a search result is never the evidence (microsoft_powerpoint.py:1298-1305). Attribution safety is inherited unchanged: title and body only, never answers or comments. Returns None when no id can be parsed or the API returns no items, so a missing...",
        "measured_notes": "Tier-2 file _data/update_linked_evidence.yml holds 26 stack_exchange_question rows, the population these federated/known-URL paths feed. open_web_source maps 'superuser.com/questions/' and 'stackoverflow.com/questions/' to source_type stack_exchange_question so the dispatch can select the right adapter (open_web_source.py:55-58).",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_powerpoint.py:1298-1305 (dispatch docstring), :1338-1351 (Stack Exchange branch), :1380-1392 (bounded hydration loop); auxsays/scripts/patch_collectors/stack_exchange_source.py:102-132, :148-183;...",
    },
    {
        "method_id": "techcommunity_known_url_recheck",
        "method_family": "known_url_recheck",
        "implementation": "techcommunity_discovered_url_rehydration",
        "source_family": "Microsoft Tech Community (techcommunity.microsoft.com)",
        "status": "active",
        "fallback_relationship": "control",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["sitemap"],
        "transport": ["html"],
        "health_statuses": ["blocked", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "techcommunity.microsoft.com"],
        "strengths": [
        "Canonicalisation at rehydration is what keeps a federated hit and a native hit from becoming two rows",
        "Not bounded by the enumerator's board list or its 45/60-day window — it is bounded by what the search ASKS",
    ],
        "blind_spots": [
        "Depends entirely on another method for discovery; it can never find a thread on its own",
        "Full refetch every time; no conditional request",
    ],
        "failure_modes": [
        "Inherits the thread-page 403 / rate_limited / network_unreachable taxonomy",
        "Returns None for a page with no QAPage opening post, exactly as the native path does",
        "A page with no dateCreated falls back to an empty listing date, leaving original_post_date to lib/post_dates",
    ],
        "execution": "Bounded by OPEN_WEB_MAX_HYDRATIONS = 120 per run; exceptions are caught per row and recorded as open-web method-health errors (microsoft_powerpoint.py:120-123, 1380-1392). No auth.",
        "evidence_rules": "'The candidate's source_url is the URL the PAGE declares, not the one search returned: a search result is id-only while the native lanes store the slugged form, and two spellings of one thread would become two evidence rows' (microsoft_powerpoint.py:1298-1305). Same opening-post-only attribution and same body-less...",
        "measured_notes": "_data/update_linked_evidence.yml holds 6 microsoft_tech_community rows (Tier 2), the population these federated / known-URL paths feed. open_web_source.PROVIDERS are learn_qna_search and stack_exchange_search (github_search was removed in G49), so Tech Community is reached as a RESULT of those searches (one query shape is 'site:techcommunity.microsoft.com', open_web_source.py:158-162, 217) and never by querying Tech Community's own search, which silently returns the same ids for pages 1-3 (techcommunity_source.py:18-20).",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_powerpoint.py:1298-1305 (dispatch contract), :1330-1336 (Tech Community branch), :1380-1392 (bounded loop); auxsays/scripts/patch_collectors/techcommunity_source.py:107-135, :200-254;...",
    },
    {
        "method_id": "manual_watch_placeholder",
        "method_family": "manual_watch",
        "implementation": "no_op_manual_watch_adapter",
        "source_family": "vendors with no machine-readable update surface (midjourney, pika, kick as configured)",
        "status": "disabled",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["direct_fetch"],
        "transport": ["html"],
        "health_statuses": ["disabled", "manual_review_needed"],
        "proven_on": [],
        "strengths": [
        "Honest by construction: it cannot produce a low-quality record, and it cannot report a fetch success it did not have",
        "It is excluded from bulk runs by an explicit rule rather than by luck: patch_ingest.should_run returns `source.get('ingestion',...",
        "source_health_snapshot.py:61 branches on `adapter == 'manual_watch' or 'manual' in recommended`, so the manual class is visible in health...",
    ],
        "blind_spots": [
        "It records no reason per source. Why a given vendor is manual-only lives in the config's recommended_priority/parser_profile...",
    ],
        "failure_modes": [
        "Returns an empty list, which in the health model is indistinguishable from a real extraction failure if it ever ran — this is why the --all...",
        "patch_ingest.py:48-55 lists 'manual-watch-required' among RETRY_CAPTURE_STATUSES, i.e. records in that state are re-attempted by the...",
    ],
        "execution": "No network, no auth, no CI dependency. Explicitly skipped by --all.",
        "evidence_rules": "No authority: it emits no record, so it can count as nothing. Any evidence for these products has to be captured by a human and enters through the curated fields that patch_ingest.py:10 refuses to overwrite.",
        "measured_notes": "Three sources are configured on this adapter — midjourney (patch_ingestion_sources.yml:350), pika (:596) and kick (:1776) — all with parser_profile 'manual_watch' and all enabled: false. None of the three has a bucket in auxsays/_data/patch_ingest_state.json, confirming none has ever been run.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/manual_watch.py:1-5; D:/Auxsays/.am/auxsays/scripts/patch_ingest.py:48-55, :117-122; D:/Auxsays/.am/auxsays/scripts/source_health_snapshot.py:61; D:/Auxsays/.am/auxsays/_data/patch_ingestion_sources.yml:350, :596, :1776.",
    },
    {
        "method_id": "open_web_discovery",
        "method_family": "open_web_federation",
        "implementation": "federated_permitted_search_endpoints",
        "source_family": "multi_corpus_permitted_search_endpoints",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "It is the only lane that is not bounded by an enumeration window; it reaches 'threads outside a recency window, outside an enumerated tag,...",
        "Provider independence is enforced by design, not by luck: the loop never breaks on first success",
        "One canonical spelling per report: the page's own rel=canonical / og:url beats the id-only search URL, which is what stops a search hit and...",
        "Every rejected general index has its REASON recorded in source, and the suite asserts the reasons are present, not merely the decisions",
        "Uningestable venues are named and counted rather than lost, so telemetry can say WHY a result was dropped",
    ],
        "blind_spots": [
        "The health row for this method is written with source_type 'microsoft_learn_qna' regardless of which provider found the URL, so a Stack...",
        "Discovery breadth vastly exceeds hydration depth (≈640 supported URLs vs 120 hydrated), and the first 120 are taken in discovery order with...",
        "The query vocabulary is PowerPoint-hardcoded (PRODUCT_TERMS, UPDATE_TERMS, SYMPTOM_TERMS, SITE_SCOPES), so the module is not yet...",
        "SITE_SCOPES are embedded in the query string, but two of the three providers (Stack Exchange API, GitHub search) do not honour a 'site:'...",
        "_pace() uses a module-global timestamp, so pacing is process-wide and not per-provider -- a slow provider delays the others",
    ],
        "failure_modes": [
        "http_400_error from a provider, recorded as the blocked_reason on 14 PowerPoint rows (evidence_method_health.yml, open_web_discovery rows)",
        "rate_limited, raised for HTTP 429 and 503 alike",
        "network_unreachable on URLError",
        "Request-budget exhaustion before the query set is finished: 'request_budget_exhausted_after_<n>'",
        "Massive over-supply relative to hydration capacity: a run discovers ~600-645 supported URLs but hydrates only the first 120, so most...",
        "Discovery reaching venues that cannot be ingested at all -- reddit.com and answers.microsoft.com are counted as 'uningestable' rather than...",
    ],
        "execution": "Keyless -- every provider is an endpoint the repo already queries in production; no paid key and no login. Bounded by max_requests (default 14 in the module, 16 as wired for PowerPoint: up to 10 queries; Learn is asked every query, while Stack Exchange is asked only the product-level ones -- a query carrying the record's build or version is skipped for Stack Exchange, uses no budget and records no error, because the stack_exchange_search lane already asks that API for the same identity on the same keyless quota) with an explicit 'request_budget_exhausted_after_<n>' error row when the cap bites (open_web_source.py:251-267;...",
        "evidence_rules": "A snippet is never evidence. The docstring is explicit: 'Search output is used for ONE thing: producing candidate URLs. Titles and summaries are discarded immediately. The original page is fetched, hydrated and classified by the same unchanged gates as every other lane, or the candidate is dropped.'...",
        "measured_notes": "29 open_web_discovery rows for microsoft-powerpoint on the 2026-09-29 runs: 14 blocked, 14 low_confidence, 1 partial. Representative low_confidence row: 'Queries 8, requests 24, results 1083, supported URLs 642, hydrated 120, accepted 0, rejected 116. Top rejections: different_version_not_target=9, missing_powerpoint_version=90, official_announcement_not_user_report=1, product_not_powerpoint=16' (evidence_method_health.yml:19942-19954). The one partial row (2501 / 18429.20132) records 'results 1086, supported URLs...",
        "break_history": "No regression recorded for this lane in the repo; the measured history is of alternatives being rejected before implementation (see future_note). The 14 blocked rows carrying http_400_error are the only recurring live failure.",
        "revisit_trigger": "The http_400_error blocked_reason appears on more than half of open_web_discovery rows in a run, or the hydrated:supported ratio (currently 120:~640) is raised, since accepted counts are capped by hydration, not by...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/open_web_source.py:1-28, :39-65, :78-113, :158-204, :208-247, :251-321; D:/Auxsays/.am/auxsays/scripts/patch_collectors/microsoft_powerpoint.py:70, :121-124, :1297-1352, :1356-1410;...",
    },
    {
        "method_id": "brave_search_api",
        "method_family": "open_web_search_api",
        "implementation": "brave_web_search_site_scoped_adobe_bug_board",
        "source_family": "open_web_index_over_adobe_community",
        "status": "blocked",
        "fallback_relationship": "transport_fallback",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "broken", "disabled", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "Independent transport and independent index: it does not touch Adobe's blocked search or listing endpoints to FIND anything",
        "site: scoping pins discovery to the Premiere bug board, so the result set is pre-filtered before the URL regex runs",
        "Test-proven to rescue the lane: \"Brave fallback runs when Adobe direct methods are blocked\" accepts 1 row while both Adobe direct methods...",
    ],
        "blind_spots": [
        "Still needs a live GET of the Adobe report page to build the candidate, so a blocked detail fetch defeats it -- that gap is exactly what...",
        "Index freshness is the vendor's, not ours: a report filed hours ago may not be indexed",
        "Costs money; a lapsed subscription silently degrades the whole fallback chain (it takes BOTH brave_search_api and the Brave-fed half of...",
    ],
        "failure_modes": [
        "Missing key -> missing_BRAVE_SEARCH_API_KEY, method returns [], health maps specifically to `disabled` (a configured-but-uncredentialed...",
        "HTTP 402 Payment Required -> brave_status_reason returns \"error\", so the health row lands on `broken` with blocked_reason...",
        "429 -> rate_limited -> blocked; 401/403 -> blocked; on a blocked error the query loop breaks immediately",
        "invalid_json and unexpected_json_shape are raised explicitly (a non-dict payload is an error, not an empty result)",
    ],
        "execution": "REQUIRES a paid/keyed API. This is the only keyed method in either collector. The key is read from the workflow env; a test asserts it is passed as api_key and never appears in the request URL. Rate/quota errors are classified by brave_status_reason: 429 -> rate_limited, 401/403 -> blocked,...",
        "evidence_rules": "Pure URL discovery. The emitted health note says so and adds a secret-handling clause: \"This method reads BRAVE_SEARCH_API_KEY from the workflow environment, uses it only as an API header, and never logs the token.\" A Brave result that is not a specific bug-report URL is discarded before any fetch, so the open-web...",
        "measured_notes": "Live _data/evidence_method_health.yml: adobe-premiere-pro, 2 rows, both status broken, blocked_reason brave_search_fetch_failed:http_402_error x2, 0 candidates / 0 accepted (yml:70-81, :182-...). MAX_BRAVE_QUERIES_PER_RUN=4; Brave count=10 per query. Tests pin: missing secret -> status disabled; 429 -> status blocked; token passed as header only; the 3-result fixture (one tracked duplicate, one forum root, one clean) extracts exactly ONE specific report URL.",
        "revisit_trigger": "The http_402 disappearing from brave_search_fetch_failed (i.e. the subscription is live again) -- at which point the method's real recall can finally be measured, since it has never returned a candidate in the recorded...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_premiere.py:54, :58-59, :243-253, :295-312, :589-611, :735-747, :943-966, :991-996, :1040-1041, :496-497; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_premiere_collector.py:381-385, :396, :407-409,...",
    },
    {
        "method_id": "creativecow_brave_search",
        "method_family": "open_web_search_api",
        "implementation": "brave_web_search_site_scoped_creativecow_threads",
        "source_family": "open_web_index_over_creativecow_forum",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["rest_json", "html"],
        "health_statuses": ["blocked", "broken", "disabled", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "Version-targeted where the sibling enumeration is not: it can ask the index for one exact patch string",
        "Independent of BOTH Adobe's infrastructure and Creative COW's own index/challenge layer for the DISCOVERY step",
        "Test-proven: with a mocked Brave payload containing a thread URL and a forum root, it extracts exactly one thread and yields one candidate...",
    ],
        "blind_spots": [
        "Still needs a live GET of the Creative COW thread page, which is the same surface that answers browser_challenge to the forum index -- so a...",
        "Third-party index freshness",
        "No archive fallback exists for Creative COW (wayback_snapshot_recheck is Adobe-only: it filters on adobe_report_url_is_specific)",
    ],
        "failure_modes": [
        "HTTP 402 Payment Required -> status broken, blocked_reason creativecow_brave_search_fetch_failed:http_402_error x3 (26.2.2) and x4 (26.2)...",
        "Missing key -> `disabled`, not broken",
        "Blocked/rate-limited -> loop breaks after the first such error",
        "Thread fetch failures recorded as creativecow_brave_search_thread_fetch_failed:<reason>",
        "Correlated outage: the same dead subscription takes brave_search_api, the Brave half of wayback_snapshot_recheck, and this method down...",
    ],
        "execution": "Keyed (shares BRAVE_SEARCH_API_KEY with brave_search_api and the Wayback seeder). Same brave_status_reason mapping: 429 -> rate_limited, 401/403 -> blocked, other -> error.",
        "evidence_rules": "Discovery only, same source_type preservation and same creativecow-specific URL re-check as creativecow_forum_index. The \"PPro\" query alias exists only to widen DISCOVERY -- the downstream gate still requires PREMIERE_PRODUCT_RE (\\b(?:adobe\\s+)?premiere\\s+pro\\b) in the report text, so a thread that only ever says...",
        "measured_notes": "Live _data/evidence_method_health.yml: adobe-premiere-pro, 2 rows, both status broken, blocked_reason creativecow_brave_search_fetch_failed:http_402_error x3 and x4, 0 candidates / 0 accepted (yml:118-129, :230-241). MAX_BRAVE_QUERIES_PER_RUN=4. Test: \"Creative COW Brave fallback discovers specific thread\" (1 candidate, no errors) and \"method health records Creative COW separately\" == success under mocks.",
        "revisit_trigger": "The Brave http_402 clearing.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/adobe_premiere.py:396-414, :417-443, :621-632, :647-658, :661-677, :471-473, :500-501; D:/Auxsays/.am/auxsays/scripts/tests/test_adobe_premiere_collector.py:128-136, :584-586, :650-651, :673-674;...",
    },
    {
        "method_id": "learn_qna_powerpoint_tags",
        "method_family": "paginated_listing_enumeration",
        "implementation": "microsoft_qna_powerpoint_tag_listing_walk",
        "source_family": "Microsoft Learn Q&A (learn.microsoft.com/answers) — server-rendered, paginated community tag inventories",
        "status": "active",
        "fallback_relationship": "independent_primary",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["enumeration"],
        "transport": ["rest_json", "rss_xml", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [],
        "blind_spots": [
        "Regex parsing is markup-shape dependent: the card anchor pattern and the `(asked|answered)\\s*<local-time ... datetime=` stamp pattern both...",
        "Admission reads the LISTING TITLE only. A report with a bland title and a concrete body is never hydrated, so it is invisible to this lane",
        "The frozen inventory's measured counts are a point-in-time snapshot, and the four surfaces found on the second pass carry 0 (:70-73) —...",
        "Mobile inventories (9 tags) are structurally unreachable by design",
        "Per-tag cap of 8 pages ≈ 160 questions per tag per run; a burst larger than that in one window is truncated at the tag level with no...",
        "Shares source_type `microsoft_learn_qna` with the RSS lane on purpose, so it does NOT count toward the two-family coverage floor",
    ],
        "failure_modes": [
        "A retired or renamed tag does NOT 404 — it redirects to the tag index with `disclaimer=tag-not-found` in the final URL. 'That is a silent...",
        "HTTP 429 and 503 → reason `rate_limited` → method health `blocked`",
        "Other HTTP → `http_<code>_error`; URLError → `network_unreachable`",
        "Enumerated NOTHING and errored → `broken`, never a quiet no_results; enumerated nothing with no errors → no_results. 'Reading thousands of...",
        "Frozen-inventory drift: the first pass walked the tag index only to page 35 when it runs to 41, hiding six live surfaces — including tag...",
        "A card with no stamp keeps an empty date rather than borrowing its neighbour's, 'because a wrong date silently moves a report into or out...",
        "Hydration truncation is recorded, not hidden: exceeding the cap appends `hydration_cap_reached_45_of_<n>` so 'a truncated run' cannot 'read...",
        "A near-miss rejection (different_version_not_target) → low_confidence, but a corpus where nothing named a version at all → no_results, 'an...",
    ],
        "execution": "No auth, no API key, no JS, no browser automation. CI-reachable (29 stored health rows, none blocked). Cost model: enumeration is one request per 20 questions, capped at 8 pages per tag across 15 tags; hydration is one request per question capped at 45. A global 0.35s minimum interval paces every...",
        "evidence_rules": "Discovery only. 'It performs no acceptance decision: every candidate goes through the same unchanged PowerPoint authority as every other method, so broader discovery never becomes looser acceptance' (:12-14). 'DISCOVERY IS BROAD, ACCEPTANCE STAYS STRICT. A candidate is admitted here on a recent date plus a concrete...",
        "measured_notes": "'measured at 12,969 questions in \"For home | Windows\" alone' (tag 1464) (:7-8, :55). Full declared inventory: 15 enumerated tags + 9 excluded mobile tags = 24 PowerPoint surfaces, pinned by test T1.7 which fails if it drifts. Measured volumes as enumerated: 12969, 2805, 819, 670, 658, 332, 237, 152, 121, 100, 27, and four late-found surfaces at 0. The tag index 'runs to 41' pages; the first pass stopped at 35 (:66-70). Tag 1320 carried '27 questions asked in the last 60 days' (:68-69). Budget constants:...",
        "break_history": "The inventory was first taken by walking the tag index to page 35 when the index runs to 41, which silently omitted six live PowerPoint surfaces — one of them a Windows desktop community with more recent volume than eight of the tags that WERE listed. Fixed by re-walking to the true end and pinning the total (15 + 9 =...",
        "revisit_trigger": "Test T1.7 failing (len(POWERPOINT_TAGS) + len(EXCLUDED_TAGS) != 24), or any tag returning `tag_not_found` — re-walk the tag index to its true end rather than trusting the frozen inventory.",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_qna_tags_source.py:1-26 (why-it-exists, two-stage design, 12,969 measurement), :38-49 (endpoints, UA, timeout, byte cap, 0.35s interval), :51-74 (enumerated inventory with measured counts + the page-35/41 note),...",
    },
    {
        "method_id": "reddit_feed_fallback",
        "method_family": "rss_feed_poll",
        "implementation": "reddit_search_and_new_atom_rss_feeds",
        "source_family": "reddit_subreddit_corpus",
        "status": "blocked",
        "fallback_relationship": "transport_fallback",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search", "incremental_feed"],
        "transport": ["rss_xml"],
        "health_statuses": ["blocked", "disabled", "no_results", "partial", "success"],
        "proven_on": ["blackmagic-davinci", "adobe-acrobat-pro", "adobe-acrobat-reader", "adobe-premiere-pro", "microsoft-powerpoint"],
        "strengths": [
        "Handles Atom and RSS 2.0 from one parser, dispatching on the root tag rather than on the URL",
        "Namespace-tolerant child lookup strips any XML namespace and accepts a 'prefix:tag' spelling, so a feed that changes namespaces does not...",
        "Date normalization degrades to the raw string instead of dropping the candidate when parsedate_to_datetime raises...",
        "A ParseError is reported as a distinct signature ('feed_parse_failed:ParseError'), so a throttled feed is never mistaken for an empty...",
    ],
        "blind_spots": [
        "Only the first 6 queries get feed coverage; queries 7+ are search/listing-only",
        "Feed entries carry a summary, not the full post body, so a build stated deep in a long post may be truncated at the 4000-character...",
        "Feed date semantics are not re-derived here -- the repo has lib/post_dates.py for original post dates, but this module takes...",
        "The 429 + ParseError pairing means one throttle inflates the recorded failure count by 2x, which makes 'Fetch failures: 32' read as more...",
    ],
        "failure_modes": [
        "HTTP 429 Too Many Requests, recorded 12 times per run for search feeds and 2 times for listing feeds in a typical blocked row, and 24/2 in...",
        "feed_parse_failed:ParseError at exactly the same multiplicities as the 429s (12 and 12, or 24 and 24) -- the error body is not XML, so the...",
        "401/403 on the bounded path raises before parsing",
        "No early exit: unlike the search path there is no consecutive-failure breaker, so every configured feed URL is attempted even after the...",
    ],
        "execution": "Keyless. Every feed URL is attempted independently -- a failure is recorded as 'reddit_feed_fetch_failed:<reason>' and the loop CONTINUES to the next attempt rather than breaking, which is why this path generates the largest failure counts of the three (reddit_source.py:918-928). In production it...",
        "evidence_rules": "Discovery-only; the same downstream acceptance gates apply. Feed candidates are additionally prefiltered by context.since and by version hints before being added (reddit_source.py:929-934). The production notes string states it explicitly: 'RSS/Atom candidates are prefiltered to exact version hints, and accepted rows...",
        "measured_notes": "Production blocked rows (2026-09-29): 'reddit_search_feed_fetch_failed:http_429_Too Many Requests x12; reddit_search_feed_fetch_failed:feed_parse_failed:ParseError x12; reddit_listing_feed_fetch_failed:http_429_Too Many Requests x2; reddit_listing_feed_fetch_failed:feed_parse_failed:ParseError x2' -> 'Fetch failures: 32' (evidence_method_health.yml:272-274); a heavier row records x24/x24 and 'Fetch failures: 56' (evidence_method_health.yml:432-434). Offline parser tests confirm both formats yield exactly one...",
        "break_history": "No repo-recorded regression specific to this path; it has been blocked/throttled for as long as the health file records, and it is the only one of the three Reddit paths whose failures are 429-shaped rather than 403-shaped -- evidence that the feed surface is governed by a rate limiter while the JSON surface is...",
        "revisit_trigger": "reddit feed rows stop carrying http_429 in blocked_reason, or the paired feed_parse_failed:ParseError count stops equalling the 429 count (which would mean a genuine feed-format change rather than a throttle).",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/reddit_source.py:44-50, :103-116, :128-132, :418-538, :560-659, :694-707, :901-934; D:/Auxsays/.am/auxsays/_data/evidence_method_health.yml:262-274, :422-434;...",
    },
    {
        "method_id": "rss_feed_configured_poll",
        "method_family": "rss_feed_poll",
        "implementation": "configured_feed_url_poll",
        "source_family": "vendor changelog/blog RSS 2.0 and Atom feeds",
        "status": "active",
        "fallback_relationship": "primary",
        "purpose": ["official_ingestion"],
        "discovery_model": ["incremental_feed"],
        "transport": ["rest_json", "rss_xml"],
        "health_statuses": ["broken", "no_results", "stale", "success"],
        "proven_on": ["github", "figma"],
        "strengths": [
        "Cheapest working method in the fleet: one request per run, no detail-page fan-out. Measured 302 ms for 10 records (github) and 1141 ms for...",
        "The explicit feed Accept header is the countermeasure to the class of defect recorded in this repo's own history, where a CI-only 403...",
        "Namespace-agnostic tag matching means a feed that moves between RSS and Atom, or adds a namespace prefix, keeps parsing",
    ],
        "blind_spots": [
        "No conditional GET: no ETag, no If-Modified-Since. Every run re-downloads the whole feed and relies on the seen ledger for dedupe",
        "No detail-page follow: whatever the feed truncates is lost",
    ],
        "failure_modes": [
        "The record's `version` field is set to the item TITLE, not a parsed version (rss_feed.py:90-91). The source config is honest about this:...",
        "If the item body is empty the record ships a placeholder admitting incompleteness: 'RSS item detected for {title}. Full body may require...",
        "download_url, file_size and checksums are always empty for this family",
        "A feed's source_date is last-activity, not original-post date, for any feed that re-dates on reply — this repo keeps lib/post_dates.py for...",
    ],
        "execution": "Unauthenticated, no API key, no JS, no pagination. CI-reachable and running on schedule today.",
        "evidence_rules": "official_ingestion authority. Writes go through lib.write_update_record and never touch curated verdict/report/evidence fields (patch_ingest.py:10).",
        "measured_notes": "Live state 2026-09-29 (auxsays/_data/patch_ingest_state.json): github (feed_url https://github.blog/changelog/feed/) status healthy, fetched 10, written 2, skipped 8, 302 ms, seen ledger 200 (at SEEN_RETENTION). figma status healthy, fetched 200, written 4, skipped 196, 1141 ms, seen ledger 200 — figma hits the BACKFILL_SCAN_LIMIT of 200 exactly, so its scan window is limit-bound, not source-bound. Declared polling_frequency 12h for both; update_detection_method 'RSS GUID/title-date comparison'; reliability High,...",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/rss_feed.py:41-42, :50-59, :61-66, :68-72, :74-109 (esp. :76 configured feed_url, :77 Accept override, :87 identity, :90-91 version=title, :101 placeholder body); D:/Auxsays/.am/auxsays/scripts/lib/http.py:123-137;...",
    },
    {
        "method_id": "rss_feed_html_autodiscovery",
        "method_family": "rss_feed_poll",
        "implementation": "html_link_rel_feed_discovery",
        "source_family": "vendor release-notes HTML pages that advertise (or conventionally host) a feed",
        "status": "active",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["incremental_feed"],
        "transport": ["rss_xml"],
        "health_statuses": ["broken", "no_results", "success"],
        "proven_on": ["figma"],
        "strengths": [
        "Two independent shapes are tried (link rel, then anchor text/href), so a site that does not advertise a feed in <head> can still be found...",
    ],
        "blind_spots": [
        "No validation that the discovered/guessed URL actually parses as a feed before it is handed to ET.fromstring — an HTML 404 page returned...",
        "Only figma is configured without a feed_url, and figma's live state shows 200 records fetched, so this path is working there; it has not...",
    ],
        "failure_modes": [
        "The guess path returns candidates[0] only. The other two guesses are never tried — the code comment says failed candidates are 'handled by...",
        "Discovery costs an extra full HTML fetch on every run for any source without feed_url, because nothing caches the discovered URL back into...",
        "The github.blog special case is a hardcoded vendor branch inside a generic mechanic",
    ],
        "execution": "Unauthenticated, no JS execution — a site that renders its feed link client-side is invisible to the regexes. CI-reachable.",
        "evidence_rules": "Discovery-only: this method produces a URL, never a record. The record is produced by rss_feed_configured_poll from the feed it returns.",
        "measured_notes": "figma is the only production source that reaches this path (ingestion.feed_url is null, official_url https://www.figma.com/release-notes/, patch_ingestion_sources.yml:757). Its 2026-09-29T08:02:17Z run fetched 200 records in 1141 ms with status healthy, so discovery resolved to a working feed.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/rss_feed.py:1, :12-15, :17-19, :21-36, :76; D:/Auxsays/.am/auxsays/_data/patch_ingestion_sources.yml:757 (figma, feed_url null).",
    },
    {
        "method_id": "learn_qna_search_rss",
        "method_family": "rss_search",
        "implementation": "microsoft_learn_qna_search_rss",
        "source_family": "Microsoft Learn Q&A (learn.microsoft.com/answers) — search-RSS API at /api/search/rss",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["community_discovery", "candidate_discovery"],
        "discovery_model": ["query_search", "enumeration"],
        "transport": ["rest_json", "rss_xml"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-windows-11", "microsoft-powerpoint",
            "microsoft-teams"],
        "strengths": [],
        "blind_spots": [
        "Recall is whatever the search index ranks for the phrasings chosen — 'a report is only ever as findable as the words its author happened to...",
        "A network/DNS failure and a refusal both land as method health 'blocked': the callers' mapping only splits out 'broken' (feed_parse_failed...",
        "blocked_signature is only shown the first 4000 characters of the body, which is why the old false-block 'looked intermittent rather than...",
        "No pagination at all: one request returns whatever the feed contains; there is no page walk and no way to reach older results",
        "source_date comes from the feed pubDate, which is LAST ACTIVITY, not the original post date. This lane does not call lib/post_dates, so a consumer that cares about WHICH patch a report can be evidence about has to re-derive the date itself -- microsoft_teams.py does this per segment and leaves the date empty when it cannot be established, because last activity is always later than the post and therefore makes a release-date gate permissive",
        "runtime_budget endpoint_family is hardcoded to 'windows_learn' even when the caller is PowerPoint, so budget telemetry attributes...",
    ],
        "failure_modes": [
        "HTTP 401/403 → 'blocked'; HTTP 429 → 'rate_limited'; status is authoritative whatever the body says",
        "A well-formed XML document that is not a feed root (rss/feed/rdf) raises ET.ParseError → signature 'broken'. This exists specifically to...",
        "Malformed XML → feed_parse_failed → 'broken'",
        "HTML challenge pages detected by phrase only when the content type is HTML: rate limit / too many requests, captcha, access denied /...",
        "The $filter=category eq 'QnA' facet is NOT always respected — 'a known Learn bug' — so docs/category/search URLs come back in the feed and...",
        "Empty body → 'empty_body' (treated as reachable, not a refusal)",
        "Transport/DNS/timeout → LearnQnaAccessError(signature='network'); every failure is appended to errors, never raised, so the caller's health...",
        "HISTORIC (fixed): the challenge-phrase rules were applied to FEED BODIES, where 'every phrase is somebody's question' — a false 'blocked'...",
    ],
        "execution": "No authentication, no API key, no cookie, no JS — 'no login, no HTML scraping, no AI' (:3-5). CI-reachable: 111 stored health rows show success/no_results only, never blocked. Cost is one request per query term; PowerPoint issues at most 5 symptom queries plus its identity queries per run, Windows...",
        "evidence_rules": "Discovery-only, by explicit design: 'It never accepts, counts, or gates anything — every product collector still applies its own deterministic acceptance gates (exact KB/build identity, concrete issue, specific URL, date) downstream. More discovery, same gates' (:7-11). Candidates are handed to the SAME...",
        "measured_notes": "Live measurement recorded in the module and re-asserted in the test: the search for OS build 26100.8737 returns HTTP 200 application/rss+xml with FIVE real Q&A results, one titled 'Xbox Live sign-in suspended error ... WAM/ADD broker issue' whose description mentions 'a brand new Microsoft account'. Two words from a user's report made AUXSAYS discard the whole feed as a login wall — including a 'WINDOWS UPDATE not functioning' thread and a KB5095093 report — and publish `partial` / `login_or_auth_challenge` health...",
        "break_history": "Shipped with a challenge-phrase scan applied to feed bodies, which discarded whole feeds of real results and published false `partial` / `login_or_auth_challenge` health. Fixed by making the response — not its content — decide: status is authoritative for 401/403/429, a body the server labels as a feed is DATA, and...",
        "revisit_trigger": "Any stored health row for learn_qna_search_rss showing `blocked` or `broken` (zero of 111 today) — before writing the endpoint off, re-test with a different Accept header, since a CI-only 403 on another source turned...",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_learn_qna_source.py:1-18 (docstring), :36-51 (endpoint/UA/headers), :74-87 (query builder + QnA facet bug), :129-177 (blocked_signature + the live measurement), :182-208 (transport seam, runtime budget, error...",
    },
    {
        "method_id": "open_web_provider_qna_search_rss",
        "method_family": "rss_search",
        "implementation": "search_learn_qna_url_harvest",
        "source_family": "microsoft_learn_qna",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["query_search", "incremental_feed"],
        "transport": ["rest_json", "rss_xml", "html"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint"],
        "strengths": [
        "Reuses a transport already proven CI-reachable in production rather than inventing a second one",
        "Regex harvest is format-tolerant: it does not care whether the body is Atom, RSS or HTML, only that Learn question ids appear in it",
        "dict.fromkeys preserves first-seen order while de-duplicating, so the query's own ranking survives",
    ],
        "blind_spots": [
        "Silent-zero: an empty harvest is reported as a successful provider call with 0 hits, not as an impairment",
        "Bypasses base.source_url_is_specific that the native lane applies at discovery; it relies on the regex shape alone to guarantee specificity",
        "Only en-us URLs are constructed, so a locale-specific thread id that does not exist under en-us would 404 at hydration",
    ],
        "failure_modes": [
        "http_400_error surfaced through the federation's error_reason",
        "The $filter QnA facet 'is not always fully respected' due to a known Learn bug, so non-Q&A URLs can appear -- the regex shape plus...",
        "A regex over raw markup will silently return zero URLs if Learn changes its link format, and zero URLs is indistinguishable here from an...",
    ],
        "execution": "Keyless, CI-reachable (the native learn_qna_search_rss lane runs in production on the same endpoint). Paced by the federation's shared 1.1s interval before the call (open_web_source.py:126). One request per query.",
        "evidence_rules": "Discovery-only, and weaker than the native lane by design: only the question id survives, so nothing the feed says about the thread can influence acceptance. Hydration re-fetches the page and the candidate is then judged by the unchanged PowerPoint authority (microsoft_powerpoint.py:1307-1327).",
        "measured_notes": "Named 'learn_qna_search_rss' in the federation's PROVIDERS tuple and pinned by the suite: 'J.2 the providers are endpoints this repo already queries in production' asserts the provider set is exactly {learn_qna_search, stack_exchange_search} since G49 removed github_search (tests/test_update_linked_tier2.py J.2). Measured before G49, across a PowerPoint run the three providers together return ~800-1090 raw results of which ~490-645 are supported URLs (evidence_method_health.yml open_web_discovery notes).",
        "revisit_trigger": "search_learn_qna returns 0 URLs on a run where the native learn_qna_search_rss lane reports candidates_found > 0 -- that divergence means the regex, not the endpoint, has broken.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/patch_collectors/open_web_source.py:122-130, :158-162; D:/Auxsays/.am/auxsays/scripts/patch_collectors/microsoft_learn_qna_source.py:1-18, :35-39, :74-86; D:/Auxsays/.am/auxsays/scripts/tests/test_update_linked_tier2.py:498-499.",
    },
    {
        "method_id": "tech_community_discussions",
        "method_family": "sitemap_walk",
        "implementation": "techcommunity_board_sitemap_enumeration_powerpoint",
        "source_family": "Microsoft Tech Community (techcommunity.microsoft.com)",
        "status": "active",
        "fallback_relationship": "control",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["sitemap", "enumeration"],
        "transport": ["rss_xml"],
        "health_statuses": ["blocked", "broken", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["microsoft-powerpoint", "techcommunity.microsoft.com",
            "microsoft-teams"],
        "strengths": [
        "Every sitemap URL carries a <lastmod>, so the corpus is date-enumerable — 'which is the one thing needed'",
        "Server-rendered HTTP 200 content; no SPA state, no auth, no browser automation",
        "One shared walk serves multiple products by swapping only the subject regex",
    ],
        "blind_spots": [
        "The board list is a measured snapshot: a PowerPoint thread on an unlisted board is unreachable",
        "URL-pattern filtering means a thread about PowerPoint whose URL slug never says so is invisible at the enumeration stage",
        "<lastmod> is last activity, so the window admits old threads with new replies; the date placed on evidence comes from hydration, not from the listing -- but thread_candidate FALLS BACK to the listing date when a page serves no dateCreated, so a consumer whose release-date gate depends on that date must derive it itself rather than trust original_post_date. microsoft_teams.py does, and leaves the date empty instead of falling back",
    ],
        "failure_modes": [
        "rate_limited on HTTP 429/503; http_<code>_error otherwise; network_unreachable on URLError",
        "sitemap_decompress_failed when gzip.decompress raises OSError",
        "Board pagination and on-site search both silently lie: '?page=2 returns the same thread ids as ?page=1, and the on-site search returns the...",
        "The legacy PowerPoint board URL 301s to a category path that then 302s onward; there is no dedicated PowerPoint board today",
        "Ranking by all-time volume is NOT the same order as recent yield: 'sharepoint_general and onedriveforbusiness are small archives that...",
    ],
        "execution": "10 sitemap fetches per run for PowerPoint; walking all 621 board sitemaps 'would cost hundreds of multi-megabyte fetches to reach the same handful of threads' (techcommunity_source.py:50-53). No auth, no API key; sitemaps are allowed by robots.txt and explicitly advertised there...",
        "evidence_rules": "Enumeration yields URLs and dates only; no candidate and no evidence text comes from this step. Vendor blog posts are refused at discovery rather than argued about later — 'a vendor announcement is not a user report' (microsoft_powerpoint.py:1283-1285). A thread with NO <lastmod> is SKIPPED rather than assumed recent,...",
        "measured_notes": "'Measured: 621 board sitemaps, and microsoft-365 alone carries 272 PowerPoint threads, all HTTP 200 and server-rendered' (techcommunity_source.py:9-10). Measured PowerPoint discussion counts per board: microsoft-365 272, microsoft365insider 112, microsoftteams 85, sharepoint_general 47, microsoft365copilot 39, microsoft365apps 27, 1_excelgeneral 25, onedriveforbusiness 8, microsoft-learn-for-educators 1, drivingadoption 1 (techcommunity_source.py:58-69). Audit correction 1: 'the \"302 into SSO\" is the NOT-FOUND...",
        "break_history": "A prior AUXSAYS audit declared this source 'structurally unusable: there is NO PowerPoint board at all' and closed it. The board half was true; the conclusion was not — PowerPoint discussions are DISPERSED across general boards and the sitemaps expose them (techcommunity_source.py:4-16).",
        "revisit_trigger": "The board list is a measured-yield snapshot selected on RECENT yield; re-measure when a run's 'Threads found' collapses toward zero while other PowerPoint methods still return candidates.",
        "evidence": "auxsays/scripts/patch_collectors/techcommunity_source.py:1-24 (measured audit corrections, sitemap-only rule, discussions-only rule), :37-76 (endpoint, pacing, board table, regexes), :107-135 (fetch + gzip magic), :142-197 (window walk + dedupe);...",
    },
    {
        "method_id": "techcommunity_windows_sitemap",
        "method_family": "sitemap_walk",
        "implementation": "techcommunity_board_sitemap_enumeration_windows",
        "source_family": "Microsoft Tech Community (techcommunity.microsoft.com)",
        "status": "active",
        "fallback_relationship": "fallback",
        "purpose": ["candidate_discovery", "recheck"],
        "discovery_model": ["sitemap", "enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "no_results", "partial", "success"],
        "proven_on": ["microsoft-windows-11", "techcommunity.microsoft.com"],
        "strengths": [
        "Zero overlap with Learn Q&A (different domain), so it is genuine coverage rather than a method counter",
        "The URL-slug prefilter turns an unaffordable corpus into a bounded walk",
        "Cross-space slug dedupe stops one cross-posted thread becoming several evidence rows",
    ],
        "blind_spots": [
        "Threads that name their KB only in the body are unreachable by the slug prefilter; the techcommunity_windows_site_search sub-step reaches some of them, for records released inside the window only",
        "Only Windows 11 client spaces are enumerated; adjacent server/deployment boards outside the list are out of scope",
    ],
        "failure_modes": [
        "Same transport taxonomy as the PowerPoint walk (rate_limited, http_<code>_error, network_unreachable, sitemap_decompress_failed)",
        "Recall cost stated openly: 'a thread naming its KB only in the body is not reachable this way, and the report says so'",
        "A failed sitemap walk with nothing hydrated is blocked; one that still hydrated is partial; an isolated dead thread is not degradation",
        "A zero-value method is never reported as success",
    ],
        "execution": "6 sitemap fetches per run; hydration hard-capped at TECHCOMMUNITY_MAX_HYDRATIONS = 400 so an unbounded --since cannot turn one run into thousands of fetches (microsoft_windows.py:127-129). Default window is 45 days (TECHCOMMUNITY_DEFAULT_WINDOW_DAYS), matching the workflow's routine --since-days...",
        "evidence_rules": "Discovery only; the unchanged fail-closed Windows identity authority (from PR #14) decides which patch each thread belongs to (microsoft_windows.py:12-18). 'DISCOVERY DIVERSITY IS NOT ACCEPTANCE DIVERGENCE. Both methods feed evaluate_candidates, sharing one claims map, so one report is one row on one patch whichever...",
        "measured_notes": "Five candidate sources were measured end to end before this one was chosen (microsoft_windows.py:76-97): Tech Community CHOSEN — '624 board sitemaps... 132 identity-bearing threads since 2025-12-01, 22 accepted by the UNCHANGED authority across 11 records, zero overlap with Learn Q&A (different domain)'; Super User via the Stack Exchange API — 'reachable, keyless, 300/day quota. 176 questions since 2025-12-01, 16 carrying any KB/build token, ~2 that would survive exact-patch authority... an order of magnitude...",
        "evidence": "auxsays/scripts/patch_collectors/microsoft_windows.py:1-33 (two communities, one authority), :76-131 (five measured candidate sources, spaces, slug prefilter, ceilings, window), :763-860 (slug dedupe, pool build, status), :1075-1087 (one enumeration per run);...",
    },
    {
        "method_id": "techcommunity_windows_site_search",
        "method_family": "html_search_result_scrape",
        "implementation": "techcommunity_site_search_exact_kb_and_build_page_one_windows",
        "source_family": "Microsoft Tech Community (techcommunity.microsoft.com)",
        "status": "staged",
        "rights_status": "unresolved",
        "rights_note": "Unresolved. Tech Community's terms of use have not been assessed, and the standing owner rule is to decide before expanding use of a host whose rights are unresolved. This stage is a new endpoint (/search) and about 30 more requests a run on a host the sitemap method already reads, so it ships switched off (AUXSAYS_ENABLE_WINDOWS_TECHCOMMUNITY_SEARCH unset) and only the owner turns it on. The sitemap walk that already runs is unchanged.",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search"],
        "transport": ["html"],
        "health_statuses": ["blocked", "no_results", "partial", "success"],
        "proven_on": ["microsoft-windows-11", "techcommunity.microsoft.com"],
        "strengths": [
        "Reads post bodies, which the sitemap slug prefilter cannot: threads that name their patch only in the body become reachable",
        "Driven by exact identities already on the generated records (KB, OS build), never by symptom words",
        "Bounded by the record window and TECHCOMMUNITY_MAX_SEARCHES = 40, one page per term",
    ],
        "blind_spots": [
        "Page 1 only (about 9 results): a busy KB can have more threads than one page shows",
        "The site search is fuzzy and returned nothing for some exact KBs that do have threads",
        "Records released before the window are never searched",
    ],
        "failure_modes": [
        "Same transport taxonomy as the sitemap walk (rate_limited, http_<code>_error, network_unreachable); a 403 or rate limit stops the stage for the run",
        "Near-miss hits (a neighbouring KB) are candidates only; the unchanged authority refuses them",
        "A search-found thread whose page carries no post date is refused before any record sees it",
        "A 200 page with no thread link that states a positive result count, or carries no empty-result notice, is unparseable_search_page and stops the stage, so a challenge page or template change cannot read as 'no results'",
        "A body-only identity can be the fix, a not-installed update, an installed-list entry or beside the build the author actually runs; search hits therefore pass four more role rules (microsoft_windows.search_hit_reason) that sitemap rows do not",
    ],
        "execution": "STAGED: runs only when AUXSAYS_ENABLE_WINDOWS_TECHCOMMUNITY_SEARCH is exactly 'true' (unset in every workflow). Then it runs inside techcommunity_windows_sitemap, once per run, after the sitemap walk: one search per exact KB or OS build of each record released on or after --since, newest first, capped at 40. New threads join the same hydration queue behind the sitemap's and share its 400 ceiling. Hits are admitted only from the six Windows spaces the sitemap stage enumerates.",
        "evidence_rules": "Candidate discovery only. Every thread is hydrated through techcommunity_thread_hydration (opening post only) and judged by the unchanged Windows identity authority with the shared claims map, so one report is one row on one patch whichever stage found it. A row the authority would count is then refused when the search-hit role rules apply: the title names another update (S1), a KB-only match beside another stated build of the same train (S2), the identity offered as the fix for a problem placed on another identity (S3), or a first-person statement that the update is not installed (S4). The stage's failures stay out of the pool errors, so they never set blocked_reason and never make the method blocked.",
        "measured_notes": "2026-12-08, 45-day window: the slug prefilter admitted 28 of 1,109 listed Windows discussions; a 45-thread sample of the rest gave 0 accepted reports. 13 exact searches (12 KBs and 1 build) found 38 threads and, under the unchanged authority, 11 accepted (record, thread) pairs: 3 already stored, 1 from a board outside the six spaces, 7 new. Two blind labelers agreed on all 7: 5 COUNT, 2 UNCLEAR. With the search-hit role rules the 2 UNCLEAR are refused and the 5 COUNT kept (5 of 5). Never run from CI.",
        "revisit_trigger": "The pool telemetry's search_errors reaching searched (the stage refused from CI), or search_new staying at 0 across a release that the slug stage shows is discussed.",
        "evidence": "auxsays/scripts/patch_collectors/techcommunity_source.py (search_url, search_result_threads, search_threads); auxsays/scripts/patch_collectors/microsoft_windows.py (TECHCOMMUNITY_MAX_SEARCHES, TECHCOMMUNITY_SEARCH_BOARDS, techcommunity_search_terms, techcommunity_search_rows, collect_techcommunity_candidates, techcommunity_method_status); auxsays/scripts/tests/test_windows_techcommunity_search.py.",
    },
    {
        "method_id": "elevenforum_windows_listing",
        "method_family": "paginated_listing_enumeration",
        "implementation": "xenforo_support_listing_walk_windows_opening_posts",
        "source_family": "Windows 11 Forum (www.elevenforum.com, XenForo)",
        "status": "disabled",
        "fallback_relationship": "independent_primary",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "no_results", "partial", "success"],
        "proven_on": ["microsoft-windows-11", "elevenforum.com"],
        "strengths": [
            "A different community and different authors from Learn Q&A and Tech Community, so it would be a real third source family, not a method counter",
            "Opening post and its ORIGINAL date come from one JSON-LD block (WebPage.mainEntity DiscussionForumPosting, datePublished), with no reply content in it",
            "Hard request budget enforced in the one function every request passes through: 9 listing pages, 40 hydrations, at least 1.5 s apart",
        ],
        "blind_spots": [
            "A thread whose listing TITLE carries no KB, build, feature train, 'update' or 'patch' is never hydrated",
            "Opening posts only: a reporter who names the build in a reply is out of reach by design",
            "Depth is bounded at three listing pages per category, so a quiet month can fall off the end",
        ],
        "failure_modes": [
            "challenge_page: a 200 whose body is a bot-check page; classified blocked and discovery stops, never retried or worked around",
            "http_403_blocked, http_401_blocked and rate_limited (429/503) are blocked; three consecutive refused hydrations stop the walk",
            "no_valid_date_published / no_opening_post_text / thread_url_mismatch: the thread yields no candidate, with no fallback to a listing time",
            "ACTIVATION CAVEAT (AUX-063, closed for the thread-50506 shape by AUX-067): the shared Windows authority counts a record's build token wherever it appears in the opening post; identity_not_the_subject now rejects a build-only identity whose title names another KB or build, but a baseline mention with no competing token in the title is NOT closed (AUX-067 residual R1)",
        ],
        "execution": "Shipped DISABLED behind AUXSAYS_ENABLE_WINDOWS_ELEVENFORUM_DISCOVERY (exactly 'true'); with it absent no request is made and no health row is emitted. Unauthenticated, ordinary Accept and Accept-Language headers. At most 49 requests per cycle.",
        "evidence_rules": "Discovery only. Candidates go through the UNCHANGED microsoft_windows.evaluate_candidates and the shared claims map. The ownership manifest does not list this method id or its source type, so a --write fails closed until a reviewed activation PR adds them.",
        "measured_notes": "Recon 2026-11-04: HTTP 200 on 20/20 requests, no challenge; 2 of 11 opening posts accepted by the authority (thread 50447 clean on 26H2 26300.9711, thread 50506 was misattributed to 25H2 until AUX-067, which now rejects it as identity_not_the_subject). The published RSS feed was measured and not used: 15 items per category, pubDate is last activity (a 2021 sticky stamped the day of the fetch), content is a truncated preview. Fixture replay of 20 hydrated threads: 2 accepted, 18 rejected at recon; after AUX-067, 1 accepted (50447) and 19 rejected. CI reachability is UNVERIFIED.",
        "break_history": "None yet. The hand-off called the page JSON-LD a QAPage; the live pages are a WebPage whose mainEntity is a DiscussionForumPosting, so the parser accepts both shapes.",
        "revisit_trigger": "Before activation: the remaining AUX-067 residual R1 (baseline mention with no competing token in the title) is measured against this source, and CI reachability is measured through the existing source-health route.",
        "evidence": "auxsays/scripts/patch_collectors/elevenforum_source.py (budget, allow-list, challenge classification, parser), auxsays/scripts/patch_collectors/microsoft_windows.py (flag, pool, health), auxsays/scripts/tests/test_elevenforum_adapter.py, docs/ENGINEERING_LEDGER.md AUX-063",
    },
    {
        "method_id": "curl_subprocess_fallback",
        "method_family": "transport_failover",
        "implementation": "narrow_curl_fallback_for_adobe",
        "source_family": "Adobe documentation hosts that stall urllib before returning body bytes",
        "status": "disabled",
        "fallback_relationship": "transport_fallback",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["direct_fetch"],
        "transport": ["subprocess_curl"],
        "health_statuses": ["disabled"],
        "proven_on": [],
        "strengths": [
        "--http1.1 and --ipv4 are deliberate: both are the classic workarounds for an edge that stalls on HTTP/2 negotiation or on IPv6 egress,...",
        "--fail-with-body keeps the error body available instead of discarding it",
        "Byte-capped via --range rather than by reading and discarding",
    ],
        "blind_spots": [
        "Never exercised in production: the only source that could enable it sets curl_fallback: false",
        "No test under tests/ covers the curl path",
    ],
        "failure_modes": [
        "The gate does not do what its docstring says. lib/http.py:241-243 promises 'For Adobe URLs only, a narrow curl fallback can be enabled by...",
        "The result is a fabricated FetchResult: status is always 200 and final_url is always the requested URL, so an adapter that classifies a...",
        "Requires curl on PATH; a missing binary raises from subprocess.run and is wrapped as 'fallback failed'",
    ],
        "execution": "Requires the curl binary in the runner image. No auth. Honours the byte cap. Enabled by source config only, and currently enabled nowhere.",
        "evidence_rules": "Transport only; it changes nothing about what the resulting record may count as. The credential rule survives it — the argv builder drops Authorization explicitly (lib/http.py:206-207).",
        "measured_notes": "Repo-wide grep for curl_fallback returns exactly three code sites and ONE config site: adapters/adobe_release_notes.py:69, lib/http.py:232 and lib/http.py:291, and auxsays/_data/patch_ingestion_sources.yml:972 — where adobe-premiere-pro sets `curl_fallback: false`. The other three adobe_release_notes sources do not set the key at all, and _request_options defaults it to False. So this transport is currently dead everywhere.",
        "break_history": "Written for the failure the Adobe adapter docstring records — HelpX 'repeatedly timed out from GitHub Actions with 0 response bytes' (adobe_release_notes.py:5-6) — and then left switched off in favour of the ordered source failover to a fetch-stable community host.",
        "revisit_trigger": "Any source sets curl_fallback: true — at that moment the fallback becomes host-unrestricted, because the adobe.com clause in lib/http.py:291 is inoperative.",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/lib/http.py:175-221, :232, :241-243, :291-298; D:/Auxsays/.am/auxsays/scripts/adapters/adobe_release_notes.py:59-70, :157-172; D:/Auxsays/.am/auxsays/_data/patch_ingestion_sources.yml:972.",
    },
    {
        "method_id": "obs_forum",
        "method_family": "paginated_listing_enumeration",
        "implementation": "xenforo_support_subforum_listing_walk_obs",
        "source_family": "obsproject.com official support forum (XenForo), Windows/Mac/Linux support subforums",
        "status": "active",
        "fallback_relationship": "control",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "broken", "no_results", "partial", "success"],
        "proven_on": ["obs-studio"],
        "strengths": [
        "A genuinely different source FAMILY from the GitHub Issues method -- different platform, different authors, and the place a user who will never open a GitHub account goes",
        "No auth, no API key, no pagination tokens; server-rendered HTTP 200 HTML",
        "Thread ids are stable in the URL, so a renamed title cannot produce a second evidence row for one thread",
        "Opening-post-only reading makes the no-inherited-version rule structural rather than a cue list",
    ],
        "blind_spots": [
        "Reach is the most recently ACTIVE ~60 threads per subforum. Listing order is last-activity so a revived old thread resurfaces, but a patch whose reports have gone quiet is unreachable -- deliberately, because widening it is the newest-first-walk tail problem",
        "robots.txt disallows /forum/search/, /forum/whats-new/, /forum/find-new/ and /forum/posts/, so there is NO server-side version query: the version filter is local and the listing must be enumerated",
        "Only the three OBS Studio support subforums are walked; a report posted in General or Development is not seen (Development is developer territory the authority refuses anyway)",
        "A reply is never read, so a thread whose opening post names no version is invisible even when a reply names one",
    ],
        "failure_modes": [
        "http_<code> from HTTPError, url_error_<reason-type> from URLError, timeout, os_error_<type>; ForumUnavailable carries the reason to the health row",
        "all_listings_failed is raised ONLY when every listing request failed, so a total outage reports blocked rather than an empty forum",
        "A bbWrapper class rename would degrade the family to titles only. An empty opening-post body is therefore classified by cause (classify_body, with an independent stdlib-parser scan of the wrapper): a missing wrapper, a wrapper whose text the extractor failed to return, or a wrapper with nothing explainable in it counts in threads_bodyless and forces partial on any count, because that degradation is otherwise silent",
        "A legitimately textless opening post -- only an image, embed or attachment, or only a quote (quotes are stripped by design) -- counts in threads_textless instead, stays in the pool and is still judged on its title. It degrades the pool only when empty bodies are a material share of it (empty_body_collapse), which is what a site-wide markup change looks like. Each empty-body thread is named, with its class, in a bounded obs_forum_empty_body diagnostic",
        "A budget stop inside the pool emits obs_forum_budget_stop with fetched, parsed, failed and skipped counts; the version walk that follows hits the same deadline, so a cut-short pool writes no version rows and their committed rows age under the staleness rule",
        "The page renders THREE timestamps on an old thread and the last is last-activity (thread 8870: 2013, 2013, 2025); reading page-wide would date a 2013 thread to 2025",
    ],
        "execution": "Per run: 3 listing requests (page 1 of each support subforum, raised to 3 pages by listing_pages) plus one request per enumerated thread, capped at 60 threads per subforum. ONE pool per run, evaluated against every tracked version offline -- per-version fetching would multiply the request count by the number of tracked patches. Measured locally at ~1s/request: 36 threads in 35.6s with 0 failures.",
        "evidence_rules": "This method DISCOVERS only. Acceptance is collect_obs_reports.evaluate_issue, the same authority the GitHub Issues method uses, and rows are built by collect_obs_reports.evidence_row with a forum identity -- so a forum report and a GitHub issue differ in where they were found, not in what counting them means. source_weight is 1 on both. Sticky threads are excluded at DISCOVERY: they are staff advice guides written in the vocabulary of the problems they are about, they sit on page 1 forever, and the authority would accept them on that vocabulary. Quoted blocks are stripped with a balanced scan before the text is read, so a quoted member version is never attributed to the quoting author.",
        "measured_notes": "Feasibility pass 2026-10-09: 200 and no auth. Subforum node ids Windows 32, Mac 33, Linux 34; listing page 1 carries 24 thread links in ~120 KB. Windows Support has 5 pinned threads, every one a Read this first style guide. Live bounded run over 36 threads: 10 candidates across 16 tracked versions, 5 accepted on 3 patches, 5 refused as generic_or_no_concrete_issue, 0 transport failures, 0 body-less. Thread 196545 is the case that proves the R3 counterweight: the author downgraded to 32.1.2 and says the exact same issue happens, so the rollback destination counts for the version it rolled back to rather than being vetoed.",
        "break_history": "Reddit and GitHub Discussions were measured in the same pass and rejected -- Reddit on robots policy (Disallow: /), Discussions on content (312 discussions, no user bug-report category, same platform as Issues). The slot this method fills was previously held by known_watchlist, which emitted disabled and never discovered a candidate; it is now retired with blocked_reason retired_superseded_by_obs_forum. The sibling GitHub Issues evidence method for OBS predates this catalogue; it is catalogued as github_issues since G42 (AUX-103). 2026-11-11: one embed-only opening post (thread 196879, a wrapper holding only a video player) made threads_bodyless 1 of 180, which turned every OBS version's forum row partial and revoked live consensus on three patches whose evidence had not changed; the empty-body counter was split by cause (AUX-100).",
        "revisit_trigger": "Re-measure if accepted forum reports stay at zero across a full week of scheduled runs while threads_in_pool stays healthy -- that moves the limit from reach to acceptance. Also re-measure the robots policy before adding any query-shaped endpoint.",
        "evidence": "auxsays/scripts/patch_collectors/obs_forum_source.py:1-40 (robots measurement, enumeration-not-query rule, opening-post-only rule, date trap), :SUPPORT_FORUMS (pinned node ids), sticky_thread_paths/list_thread_paths (sticky exclusion), parse_opening_post (own-extent bound), _strip_blockquotes (balanced quote strip), build_pool/get_pool (stats and blocked vs partial); auxsays/scripts/patch_collectors/obs.py (forum_candidates uses match_basis, evaluate_forum_candidates, forum_status, github_health, retired_watchlist_row); auxsays/scripts/tests/test_obs_forum_evidence_family.py (122 checks, 20 mutants).",
    },
    {
        "method_id": "ordered_official_source_failover",
        "method_family": "transport_failover",
        "implementation": "adobe_official_then_secondary_candidate_chain",
        "source_family": "Adobe: helpx.adobe.com release notes (primary) and community.adobe.com announcement posts (secondary)",
        "status": "active",
        "rights_status": "unresolved",
        "rights_note": _ADOBE_COMMUNITY_RIGHTS_NOTE + " This entry makes the request to the pinned community.adobe.com announcement (its secondary candidate) that single_page_prose_extraction parses. Its primary, HelpX, is not Adobe Community.",
        "fallback_relationship": "none",
        "purpose": ["official_ingestion"],
        "discovery_model": ["enumeration"],
        "transport": ["subprocess_curl"],
        "health_statuses": ["blocked", "no_results", "partial", "success"],
        "proven_on": ["adobe-premiere-pro"],
        "strengths": [
        "The failover is DECLARED in source config, not inferred: patch_ingestion_sources.yml records update_detection_method 'Adobe HelpX release...",
        "The record keeps BOTH sources visible. official_sources[] always carries the HelpX release-notes URL and the community announcement URL...",
        "An empty 200 counts as a failure, which is the precise failure shape the module docstring says HelpX exhibits",
    ],
        "blind_spots": [
        "PREMIERE_OFFICIAL_CONTEXT_URLS hardcodes two community announcement URLs keyed by version string '26.2' and '26.2.2'; any other version gets no announcement link (until 2026-11-06 it inherited the 26.2 URL)",
        "official_sources[] is populated only when product_id == 'adobe-premiere-pro' (adobe_release_notes.py:310); the other three Adobe sources on...",
    ],
        "failure_modes": [
        "HelpX refused CI with a fast HTTP 403 from 2026-09-08 (it had timed out before); until 2026-11-06 the failover DISCARDED that error whenever the fallback answered, so the lane read healthy. The primary's error is now kept and the source records `partial`",
        "Only 2 candidates are ever tried; there is no third tier. Since 2026-12-16 a chain in which BOTH candidates fail no longer ends the source when board discovery is configured: the chain's error is reported as the primary's and the discovered releases are still produced; only when discovery produces nothing either is the chain's error raised",
        "retries defaults to 0 for this adapter, and adobe-premiere-pro's config leaves it at 0 — so a single transient failure on HelpX immediately...",
        "Only the last two error strings survive into the raised message (adobe_release_notes.py:171), so with a longer candidate list the earliest...",
    ],
        "execution": "Unauthenticated. No API key. No pagination. No JS. CI reachability is the whole reason this method exists — the primary host is the one the docstring records as failing from GitHub Actions with zero response bytes.",
        "evidence_rules": "official_ingestion only, and the module is explicit that an official community post is NOT user evidence: 'Official Adobe posts are not counted as user consensus evidence.' (adobe_release_notes.py:272). Consensus stays patch-specific and separate.",
        "measured_notes": "Live state 2026-09-29T08:02:18Z: adobe-premiere-pro status healthy, last_adapter adobe_release_notes, fetched 1, written 1, skipped 0, 1013 ms, seen ledger 2, consecutive_failures 0. Config: official_url https://helpx.adobe.com/premiere/desktop/whats-new/release-notes.html, secondary_official_url https://community.adobe.com/announcements-727/what-s-new-in-adobe-premiere-26-2-2-may-2026-1560755, request {timeout_seconds 25, retries 0, backoff_seconds 2.0, max_bytes 500000, curl_fallback false, headers...",
        "break_history": "The lane exists because the canonical Adobe documentation host became unreliable from CI; the module was written to keep HelpX as a 'secondary official reference' while a fetch-stable community announcement carries the fetch (adobe_release_notes.py:1-10).",
        "revisit_trigger": "An official Adobe route carrying Premiere release identity answers 200 from CI. (The other reopen condition, Adobe resuming public release posts, was met: 26.5 and 27.0 were posted on the announcements board, and board discovery was added on 2026-12-16 -- see single_page_prose_extraction.)",
        "evidence": "D:/Auxsays/.am/auxsays/scripts/adapters/adobe_release_notes.py:1-10, :53-56, :59-70, :144-154, :157-172, :232-240, :281-310, :336-338, :353-357; D:/Auxsays/.am/auxsays/_data/patch_ingestion_sources.yml:927 (adobe-premiere-pro block, incl....",
    },
    {
        "method_id": "creative_cow_forum_search",
        "method_family": "html_link_enumeration",
        "implementation": "creativecow_davinci_resolve_forum_listing_walk_with_thread_fetch",
        "source_family": "creativecow_independent_editor_forum",
        "status": "active",
        "fallback_relationship": "independent_primary",
        "purpose": ["candidate_discovery", "community_discovery"],
        "discovery_model": ["enumeration"],
        "transport": ["html"],
        "health_statuses": ["blocked", "no_results", "partial", "success"],
        "proven_on": ["blackmagic-davinci"],
        "strengths": [
        "The only DaVinci community source still answering automated requests after Reddit was switched off by access policy and the Blackmagic forum by refusal",
        "A listing walk reaches a thread however it is worded; it asks the forum what is new rather than asking a search index for a phrasing",
        "robots.txt (read 2026-11-24) disallows only /cdn-cgi/, /wp-admin/, /wp-json/ and query-string endpoints; the forum listing and thread paths are not disallowed and no crawl-delay is set",
    ],
        "blind_spots": [
        "Low volume: the DaVinci Resolve board is slow, and very few threads name an exact point release",
        "Enumeration is bounded by listing depth (max_pages) and a 25-thread cap per run, so an old thread that gains a decisive reply is not revisited",
        "Thread text is cut at 4,000 characters; a version named only deep in a long thread is not seen",
    ],
        "failure_modes": [
        "HTTP 429 Too Many Requests. Until the 2026-11-24 change the listing and up to 25 threads were re-fetched for EVERY record (about 690 requests in a scheduled run of 23 live records; up to ~3,690 if all 123 records are targeted), and the newest records -- walked first -- were the ones refused",
        "creative_cow_thread_unparseable when a thread page has no extractable text",
        "A listing page with no thread links yields no candidates and no error, which reads as no_results",
    ],
        "execution": "Keyless HTML over urllib. The listing pages and threads are fetched ONCE per run and shared by every record (patch_collectors/davinci.py creative_cow_forum_search_candidates); the per-record work is evaluation only.",
        "evidence_rules": "Candidate discovery only. Every candidate passes DaVinci's ordinary acceptance authority (row_from_candidate): exact version, dated on or after the release, a specific thread URL, a concrete problem. Accepted rows are ordinary counted rows of source_type creator_forum_report, weight 1.",
        "measured_notes": "_data/evidence_method_health.yml at 12d207ba (2026-11-24): 123 rows, 106 success, 7 partial, 10 blocked; 352 candidates, 1 accepted. All 10 blocked rows carry creative_cow_listing_fetch_failed:http_429 or creative_cow_thread_fetch_failed:http_429 and are among the 18 newest records. 4 counted creator_forum_report rows are stored for DaVinci in total (the consensus evidence store).",
        "revisit_trigger": "A run after the once-per-run fetch still reporting http_429, or the accepted count staying at 0 for a release that the forum demonstrably discusses.",
        "evidence": "auxsays/scripts/patch_collectors/davinci.py:70-72 (source constants), creative_cow_forum_search_candidates, creative_cow_method_status; auxsays/scripts/tests/test_davinci_creative_cow_source.py; auxsays/_data/evidence_method_health.yml.",
    },
    {
        "method_id": "vendor_forum_search",
        "method_family": "html_search_result_scrape",
        "implementation": "blackmagic_forum_phpbb_search_result_scrape",
        "source_family": "forum.blackmagicdesign.com (Blackmagic Design's own phpBB forum)",
        "status": "blocked",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search"],
        "transport": ["html"],
        "health_statuses": ["blocked", "disabled", "low_confidence", "no_results", "partial", "success"],
        "proven_on": ["blackmagic-davinci"],
        "strengths": [
        "The vendor's own forum is where DaVinci release threads live; 6 counted rows were collected from it in 2026-05 before the refusal began",
    ],
        "blind_spots": [
        "A search route finds only what its query words anticipate",
    ],
        "failure_modes": [
        "An AWS WAF challenge (window.gokuProps / awswaf) served in place of forum content, at HTTP 200 or 403/405 -- detected on CONTENT by blackmagic_access_challenge_reason",
        "Measured 2026-08-01 to 2026-11-19: blocked on 6,725 of 6,725 executions (davinci.py AUX-117 note)",
        "2026-11-24: even /robots.txt answers HTTP 403 from awselb/2.0",
    ],
        "execution": "Switched off (AUX-117): the adapter is kept but not called, and the method writes a fresh `disabled` row every cycle. It is the one method the re-probe step may re-test (see REPROBE): one robots.txt request, then at most one search request, weekly at most, backing off to 30 days. If a probe answers, the collector serves it under the declared service bounds only: a granted budget of 6, 12, 20 then 30 requests a run (robots.txt included, 6 a record, 2 s apart), and a run the forum refuses is a relapse that needs a new probe.",
        "evidence_rules": "Candidate discovery only; when it ran, its candidates passed the same DaVinci acceptance authority as every other method. A challenge page is never a report.",
        "measured_notes": "123 health rows, all `disabled` with blocked_reason blackmagic_forum_refuses_automated_requests (evidence_method_health.yml at 12d207ba). Probe 2026-11-24T06:56:34Z: GET /robots.txt -> 403.",
        "revisit_trigger": "The re-probe record for (blackmagic-davinci, vendor_forum_search) reading `recovered`: robots.txt answers and does not disallow the listing, and the listing returns forum content rather than a challenge.",
        "break_history": "Refused since at least 2026-08-01; switched off 2026-11-19 (#263, AUX-117).",
        "evidence": "auxsays/scripts/patch_collectors/davinci.py:69 (FORUM_SEARCH), REFUSED_SOURCE_DISABLED_NOTE, vendor_forum_search_candidates, blackmagic_access_challenge_reason; docs/ENGINEERING_LEDGER.md AUX-117.",
    },
    {
        "method_id": "known_watchlist",
        "method_family": "known_url_recheck",
        "implementation": "curated_watchlist_url_refetch",
        "source_family": "hand-curated thread URLs (Blackmagic forum and Reddit for DaVinci; a retired curated list for OBS)",
        "status": "disabled",
        "fallback_relationship": "none",
        "purpose": ["recheck"],
        "discovery_model": ["known_url"],
        "transport": ["html"],
        "health_statuses": ["disabled", "partial", "blocked"],
        "proven_on": ["blackmagic-davinci", "obs-studio"],
        "strengths": [
        "Re-reads specific threads a person already judged relevant, so it needs no discovery at all",
    ],
        "blind_spots": [
        "Discovers nothing: a report nobody put on the list does not exist to it",
        "A hand-kept list is a routine human step, which production must not depend on",
    ],
        "failure_modes": [
        "DaVinci: no Blackmagic watchlist URL ever answered (AWS WAF); its only `partial` results came from Reddit URLs, which the access policy has skipped since 2026-11-04",
    ],
        "execution": "Not run. Emits a fresh `disabled` row every cycle on DaVinci and OBS so its last real row cannot sit frozen and read as current (AUX-026).",
        "evidence_rules": "When it ran, a re-read thread passed the ordinary acceptance gates. It has no authority of its own.",
        "measured_notes": "143 health rows, all `disabled` (123 DaVinci, 20 OBS) at 12d207ba.",
        "break_history": "DaVinci: switched off 2026-11-19 with vendor_forum_search (#263, AUX-117). OBS: retired, kept emitting `disabled` (lib/collector_ownership.py).",
        "evidence": "auxsays/scripts/patch_collectors/davinci.py (known_watchlist_candidates, REFUSED_SOURCE_DISABLED_METHODS); auxsays/scripts/lib/collector_ownership.py:76-78; docs/ENGINEERING_LEDGER.md AUX-117.",
    },
    {
        "method_id": "web_search",
        "method_family": "open_web_search_api",
        "implementation": "davinci_web_search_placeholder_adapter",
        "source_family": "general web search (no provider bound)",
        "status": "disabled",
        "fallback_relationship": "none",
        "purpose": ["candidate_discovery"],
        "discovery_model": ["query_search"],
        "transport": ["html"],
        "health_statuses": ["disabled"],
        "proven_on": [],
        "strengths": [
        "None measured: it has never made a request",
    ],
        "blind_spots": [
        "No provider is bound. The keyless routes that exist are catalogued under open_web_discovery; the paid one (brave_search_api) is blocked on a lapsed subscription",
    ],
        "failure_modes": [
        "Returns no candidates by construction; its row is forced to `disabled` so an empty result cannot read as a healthy no_results",
    ],
        "execution": "A placeholder adapter that returns nothing. Listed so the 123 `disabled` rows it writes have a catalogue entry.",
        "evidence_rules": "None: it yields no candidate.",
        "measured_notes": "123 health rows, all `disabled` with blocked_reason web_search_adapter_disabled_in_phase_a (evidence_method_health.yml at 12d207ba).",
        "evidence": "auxsays/scripts/patch_collectors/davinci.py (web_search_candidates; `if method_id == \"web_search\": status = \"disabled\"`).",
    },
    {
        "method_id": "elgato_help_center_issue_notice_listing",
        "method_family": "json_api_listing",
        "implementation": "zendesk_help_center_article_listing_issue_notices",
        "source_family": "vendor Help Center articles JSON API (help.elgato.com/api/v2/help_center/en-us/articles.json)",
        "status": "disabled",
        "rights_status": "unresolved",
        "rights_note": "Unresolved. The source owner's terms of use cover this host and restrict automated collection and reuse; robots.txt allowance and an open API are not permission. Held by _data/acquisition_holds.yml (lib/acquisition_holds.py): no request on any route, code and committed data kept, until permission is established and the hold is lifted by a reviewed change.",
        "fallback_relationship": "none",
        "purpose": ["product_signal"],
        "discovery_model": ["api_pagination"],
        "transport": ["rest_json"],
        "health_statuses": ["blocked", "broken", "partial", "success"],
        "proven_on": ["elgato-stream-deck", "elgato-wave-link", "elgato-camera-hub", "elgato-4k-capture-utility"],
        "strengths": [
        "the vendor's own issue notices, with source-native created and edited times",
        "the same host and anonymous API the Elgato official lane already reads",
    ],
        "blind_spots": [
        "attribution is read from the title only",
        "English help centre only",
    ],
        "failure_modes": [
        "refused first page `blocked`; empty, unparseable or mostly unusable listing `broken`; early stop or page cap `partial`. None reads as \"no issues\"",
    ],
        "execution": "ON HOLD (_data/acquisition_holds.yml): makes no request. When not held: no auth, no key, up to 20 paginated GETs, 1 s apart, at most one complete listing per 20 hours, run by patch-ingest.yml, fail-soft.",
        "evidence_rules": "product_signal only: a signal is never a counted report and never a verdict input (counted: false, affects_verdict: false, enforced by lib/product_signals.validate_document). It never attaches itself to a patch record.",
        "measured_notes": "Offline on the real 2026-12-09 listing (1,324 articles): 2 active signals (4K Capture Utility, Wave Link).",
        "evidence": "auxsays/scripts/lib/product_signals.py (classify_article, merge_signals, validate_document); auxsays/scripts/collect_product_signals.py (collect, live_pages); auxsays/scripts/tests/test_product_signals.py.",
    },
]

# --- accessors ---------------------------------------------------------------------------------

def by_id(method_id: str) -> dict[str, Any] | None:
    """The registry entry for a method id, or None. Read-only convenience; nothing routes on it."""
    wanted = str(method_id or "").strip()
    return next((m for m in METHODS if m["method_id"] == wanted), None)


def by_family(family: str) -> list[dict[str, Any]]:
    wanted = str(family or "").strip()
    return [m for m in METHODS if m["method_family"] == wanted]


def families() -> list[str]:
    return sorted({m["method_family"] for m in METHODS})


# --- future capabilities -----------------------------------------------------------------------
# Deliberately NOT in METHODS. Nothing here is implemented; listing it beside working methods would
# make unbuilt capability read as operational. Each entry names the concrete web-architecture change
# that would force the question, so the answer is a probe rather than a rewrite.
FUTURE_CAPABILITIES: list[dict[str, str]] = [
    {
        "capability": "browser_rendered_dom",
        "would_be_needed_when": "A server-rendered source becomes a JavaScript shell whose release "
                               "history is only present after hydration.",
        "status": "not_implemented",
        "note": "Every current HTML method assumes server-rendered markup and asserts it "
                "(requires_javascript: false in the source config). No collector drives a browser.",
    },
    {
        "capability": "graphql_query",
        "would_be_needed_when": "A vendor replaces a REST listing with a GraphQL endpoint.",
        "status": "not_implemented",
        "note": "All JSON transports here are REST. No GraphQL client exists.",
    },
    {
        "capability": "json_ld_extraction",
        "would_be_needed_when": "Structured release metadata moves into JSON-LD in the page head "
                               "while the visible HTML stops carrying it.",
        "status": "not_implemented",
        "note": "Parsers read visible markup and tables, not embedded structured data.",
    },
    {
        "capability": "embedded_application_state",
        "would_be_needed_when": "Data appears only in an embedded state blob (__NEXT_DATA__ and "
                               "similar) rather than in markup or an API.",
        "status": "not_implemented",
        "note": "Adjacent to json_ld_extraction: same 'parse a blob the page ships' shape.",
    },
    {
        "capability": "authenticated_api_access",
        "would_be_needed_when": "A public API makes authentication mandatory.",
        "status": "not_implemented",
        "note": "Only api.github.com may ever receive a credential, and that is an ORIGIN-scoped "
                "allowance in lib/http.py, not a general capability. Vendor documentation and "
                "community fetches are never authenticated.",
    },
]


# --- rights notes shared by a source's methods ---------------------------------------------------
# Same pattern as _ADOBE_COMMUNITY_RIGHTS_NOTE: stated once, attached to every method whose requests
# go to that source, so a reader of ANY of them sees the open question. `unresolved` is never a
# clearance, and nothing here widens what runs today.
_MICROSOFT_LEARN_RIGHTS_NOTE = (
    "Unresolved. Microsoft Learn's terms of use describe personal, non-commercial use, and nothing "
    "from Microsoft settles whether this collection fits. Owner decision O1 (ledger AUX-073): the "
    "Q&A lanes that already run continue unchanged; NEW Microsoft Learn Q&A collection stays off -- "
    "no new product, query, route or hydration. Automation never re-probes or re-enables a Learn "
    "Q&A method on its own."
)
_REDDIT_RIGHTS_NOTE = (
    "Unresolved. Reddit's terms require written permission for automated data access and AUXSAYS has "
    "none, so every Reddit method is switched off by lib/reddit_access_policy.py (ledger AUX-064). "
    "Only the owner can change that, in writing; automation never re-probes Reddit."
)
_RIGHTS_BY_METHOD: dict[str, str] = {
    **{mid: _MICROSOFT_LEARN_RIGHTS_NOTE for mid in (
        "learn_qna_search_rss", "learn_qna_powerpoint_tags", "learn_qna_question_hydration",
        "learn_qna_segment_context", "learn_qna_thread_reply_harvest",
        "open_web_provider_qna_search_rss")},
    **{mid: _REDDIT_RIGHTS_NOTE for mid in (
        "reddit_search", "reddit_listing_enumeration", "reddit_feed_fallback")},
}
for _entry in METHODS:
    _note = _RIGHTS_BY_METHOD.get(_entry["method_id"])
    if _note and "rights_status" not in _entry:
        _entry["rights_status"] = "unresolved"
        _entry["rights_note"] = _note
del _entry, _note


# --- telemetry: where each method reports ---------------------------------------------------------
# The join between this catalogue and runtime health. Every method resolves to exactly one store:
#
#   method_health     emits rows under its OWN id in _data/evidence_method_health.yml
#   parent:<id>       a step inside another method; its attempts are counted in that method's rows
#   ingest_state      official-ingestion lane; reports per source in _data/patch_ingest_state.json
#                     (a transient file, so this one is declared, not checked against a corpus)
#   workflow_artifact runs only in a dispatch-only probe workflow; its result is that run's report
#   none              does not run (blocked / disabled / staged / historical) and so reports nothing
#
# `method_health` is the checked one, both ways (tests/test_acquisition_method_registry.py R24-R27):
# an id in the health file that is not in HEALTH_REPORTING_METHODS fails, and so does an id listed
# here that has no row. An `active` method may never resolve to `none`: something that runs in
# production and reports nowhere is exactly how DaVinci's only working method went uncatalogued.
TELEMETRY_STORES = frozenset({"method_health", "ingest_state", "workflow_artifact", "product_signals", "none"})

HEALTH_REPORTING_METHODS = frozenset({
    "adobe_community_algolia_search", "adobe_community_bug_tab_index",
    "adobe_community_known_url_recheck", "adobe_community_search", "brave_search_api",
    "creative_cow_forum_search", "creativecow_brave_search", "creativecow_forum_index",
    "github_issues", "github_officedev_issues", "known_watchlist", "learn_qna_powerpoint_tags",
    "learn_qna_search_rss", "learn_qna_segment_context", "nvidia_forum_default_views", "obs_forum",
    "open_web_discovery", "reddit_search", "stack_exchange_search", "tech_community_discussions",
    "techcommunity_windows_sitemap", "vendor_forum_search", "wayback_snapshot_recheck", "web_search",
})

# ACTIVATING A NEW METHOD ID. A declared reporter with no row yet used to fail the join, and a row
# from an undeclared id fails the writeback, so a new id could only be activated by hand-writing a
# telemetry row first. The activation change now lists the id here as well: it is then a declared
# reporter (the lane's own first run may write its row, `disabled` or attempted, and the validator
# accepts it) that is ALLOWED to have no row yet (the registry suite stays green before that run
# and after it). Remove the id in a later change once its row is committed; the suite prints a
# reminder but does not fail, because the committed corpus changes under it at run time.
# Every id here must also be in HEALTH_REPORTING_METHODS. Empty today.
HEALTH_REPORTERS_AWAITING_FIRST_ROW: frozenset[str] = frozenset()


# NOT A SOURCE. The collection runner writes this method id itself, never a collector: one `broken` row
# per patch of a product whose encrypted code could not be loaded, so the product reads as not collected
# instead of keeping only its last good rows, which would read as fresh. It finds nothing and is no
# acquisition method, so it is not in METHODS; the health-file validator accepts it and the join below
# never expects one. The runner removes the rows once that product's code loads again.
RUNNER_HEALTH_METHODS = frozenset({"locked_code_load"})


def is_runner_health_row(row: Any) -> bool:
    """True for a row the collection runner wrote itself (RUNNER_HEALTH_METHODS), never a source's."""
    return isinstance(row, Mapping) and str(row.get("method_id") or "").strip() in RUNNER_HEALTH_METHODS


def source_health_rows(rows: Any) -> list:
    """The method-health rows written by sources: the runner's own not-collected rows left out.

    The one filter for every reader that judges a patch from what its sources found: live consensus
    certification (lib.monitoring_health.certify_monitoring), the record limitation sentence and product
    coverage. A not-collected row says no source was checked, so it can neither stand for a failing
    source nor take a live claim away: the records stay exactly as the last collected run left them,
    until the sources' own rows age out of the freshness window. Only the monitoring card shows it."""
    return [row for row in rows if not is_runner_health_row(row)]


def unregistered_health_methods(emitted: set[str] | frozenset[str]) -> list[str]:
    """Method ids that have health rows but are no registry entry. The runner's own rows are not
    sources, so they are never reported here: a committed not-collected row must not fail the suites
    that read the committed health file."""
    return sorted(set(emitted) - {m["method_id"] for m in METHODS} - RUNNER_HEALTH_METHODS)


def health_join_errors(emitted: set[str] | frozenset[str], *,
                       manual_writers: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """The registry <-> health-file join, both directions, as one function the registry suite and
    an activation rehearsal both call. `emitted` is the set of method ids that have a row."""
    errors: list[str] = []
    undeclared = sorted(set(emitted) - HEALTH_REPORTING_METHODS - set(manual_writers)
                        - RUNNER_HEALTH_METHODS)
    if undeclared:
        errors.append(f"emitted, undeclared: {undeclared}")
    silent = sorted(HEALTH_REPORTING_METHODS - set(emitted) - HEALTH_REPORTERS_AWAITING_FIRST_ROW)
    if silent:
        errors.append(f"declared, no rows: {silent}")
    stray = sorted(HEALTH_REPORTERS_AWAITING_FIRST_ROW - HEALTH_REPORTING_METHODS)
    if stray:
        errors.append(f"awaiting a first row but not a declared reporter: {stray}")
    return errors

# Sub-steps: each runs INSIDE the named method and has no row of its own (a staged one only when
# its switch is on).
TELEMETRY_PARENTS: dict[str, str] = {
    "learn_qna_question_hydration": "learn_qna_search_rss",
    "learn_qna_thread_reply_harvest": "learn_qna_segment_context",
    "github_officedev_symptom_search": "github_officedev_issues",
    "open_web_provider_qna_search_rss": "open_web_discovery",
    "open_web_provider_stack_exchange_api": "open_web_discovery",
    "stack_exchange_question_refetch": "stack_exchange_search",
    "stack_exchange_tag_listing": "stack_exchange_search",
    "techcommunity_known_url_recheck": "tech_community_discussions",
    "techcommunity_thread_hydration": "tech_community_discussions",
    "techcommunity_windows_site_search": "techcommunity_windows_sitemap",
}

# Active methods that are neither health reporters, sub-steps nor official ingestion.
TELEMETRY_OVERRIDES: dict[str, str] = {
    # probe_photoshop_sources.py, run by the dispatch-only photoshop-source-probe workflow.
    "official_source_transport_control_probe": "workflow_artifact",
    # Feed discovery for an official source (Figma); the ingest lane records the source's bucket.
    "rss_feed_html_autodiscovery": "ingest_state",
    # The product-signal pilot writes its health into its own file's `health` block
    # (_data/product_signals.yml), beside the signals it governs.
    "elgato_help_center_issue_notice_listing": "product_signals",
}


def telemetry_store(method_id: str) -> str:
    """Where this method's runtime telemetry lives. Raises KeyError for an id not in the registry
    and ValueError for an active method that would report nowhere -- both are registry defects."""
    entry = by_id(method_id)
    if entry is None:
        raise KeyError(method_id)
    mid = entry["method_id"]
    if mid in HEALTH_REPORTING_METHODS:
        return "method_health"
    if mid in TELEMETRY_PARENTS:
        return "parent:" + TELEMETRY_PARENTS[mid]
    if mid in TELEMETRY_OVERRIDES:
        return TELEMETRY_OVERRIDES[mid]
    if entry["status"] != "active":
        return "none"
    if "official_ingestion" in (entry.get("purpose") or []):
        return "ingest_state"
    raise ValueError(f"active method {mid!r} declares no telemetry store")


# --- re-probe policy -----------------------------------------------------------------------------
# Whether automation may EVER re-test a method that is switched off, and how. Two layers, and the
# first cannot be edited around by the second:
#
#   1. THE FLOOR (`_REPROBE_FLOOR`). A method whose id, source family or implementation names one of
#      these sources is never re-probed, whatever its REPROBE entry says. These are the sources the
#      owner or the source's own terms closed: Reddit (no written permission, AUX-064), Microsoft
#      Learn Q&A (owner decision O1: no new collection, AUX-073), Adobe (terms unresolved: no new
#      method, query, host or scope, AUX-113) and the paid search API (no spending approved). A
#      method with a recorded `rights_status` is closed for the same reason.
#   2. THE DECLARATION (`REPROBE`). Everything else is closed too unless it is declared `allowed`
#      with a probe that can be answered in a couple of requests. Fail closed: no entry, no probe.
#
# A re-probe is not collection. It makes at most `max_requests` requests (robots.txt first, so the
# source's own crawl rules are read before anything else is asked of it), stores no page content,
# writes no evidence, and never works around a refusal: a challenge page is the answer `still_refused`.
_REPROBE_FLOOR: tuple[tuple[str, str], ...] = (
    ("reddit", "reddit_access_policy_no_written_permission_AUX-064"),
    ("learn_qna", "microsoft_learn_qna_owner_decision_O1_AUX-073"),
    ("learn.microsoft.com", "microsoft_learn_qna_owner_decision_O1_AUX-073"),
    ("adobe", "adobe_terms_unresolved_no_expansion_AUX-113"),
    ("helpx", "adobe_terms_unresolved_no_expansion_AUX-113"),
    ("brave", "paid_search_api_no_spending_approved"),
)

# THE FLOOR, BY HOST. The token list above reads a method's own identity. A probe's DESTINATION is
# read separately, from the PARSED host of its URLs (never a substring of the URL text: a
# `redd.it` link holds no "reddit", and "adobe" in a query string is not a host). A host that is,
# or is a subdomain of, one of these is closed whatever is declared.
_REPROBE_CLOSED_HOSTS: tuple[tuple[str, str], ...] = (
    ("reddit.com", "reddit_access_policy_no_written_permission_AUX-064"),
    ("redd.it", "reddit_access_policy_no_written_permission_AUX-064"),
    ("redditmedia.com", "reddit_access_policy_no_written_permission_AUX-064"),
    ("redditstatic.com", "reddit_access_policy_no_written_permission_AUX-064"),
    ("learn.microsoft.com", "microsoft_learn_qna_owner_decision_O1_AUX-073"),
    ("adobe.com", "adobe_terms_unresolved_no_expansion_AUX-113"),
    ("adobe.io", "adobe_terms_unresolved_no_expansion_AUX-113"),
    ("archive.org", "archived_copy_of_a_closed_source_AUX-113"),
    ("brave.com", "paid_search_api_no_spending_approved"),
)

# THE PIN. The one host each re-probable method may be probed on and served from: the method's own
# source. A declaration is not enough to name a destination; its URL hosts must EQUAL this entry,
# and a method without an entry is closed. Opening a new host therefore takes a reviewed edit here
# as well as in REPROBE, and the re-probe suite pins both tables to today's single method.
REPROBE_HOST_PINS: dict[str, str] = {
    "vendor_forum_search": "forum.blackmagicdesign.com",
}

REPROBE_COOLDOWN_HOURS_DEFAULT = 168      # one week between probes of one method
REPROBE_COOLDOWN_HOURS_MAX = 720          # back-off ceiling: 30 days
REPROBE_MAX_REQUESTS_PER_METHOD = 2       # robots.txt + one content request, never more

# SERVICE BOUNDS of a method a probe returned. No declaration may exceed these, and a declaration
# without a complete `service` block is closed: a method with no stated bound is not re-probed,
# because a probe that answers would release it unbounded.
SERVICE_MAX_REQUESTS_PER_RUN = 30         # the same order as the Creative COW single pass
SERVICE_MAX_REQUESTS_PER_RECORD = 6
SERVICE_MIN_SPACING_SECONDS = 2.0
SERVICE_MIN_RAMP_RUNS = 3                 # at least this many answered runs before the steady cap
SERVICE_FIELDS = ("user_agent", "robots_agent", "robots_sample_urls", "ramp_requests",
                  "max_requests_per_run", "max_requests_per_record", "min_spacing_seconds")

REPROBE: dict[str, dict[str, Any]] = {
    "vendor_forum_search": {
        "policy": "allowed",
        "basis": "Switched off for a TECHNICAL refusal (AWS WAF challenge), not for rights or an owner "
                 "decision; AUX-117 records that it can be restored if the forum starts answering "
                 "automated requests. The probe reads robots.txt first, for the search and thread "
                 "paths the method requests and for the agent it sends, and stops there if the forum "
                 "disallows either or still refuses.",
        "robots_url": "https://forum.blackmagicdesign.com/robots.txt",
        # The request the METHOD makes (davinci.vendor_forum_search_candidates): the search form.
        # The board listing (/viewforum.php) answering says nothing about /search.php.
        "url": "https://forum.blackmagicdesign.com/search.php?keywords=DaVinci+Resolve&terms=all&author=&sc=1&sf=all",
        "expect_any": ["viewtopic.php", "No suitable matches were found"],
        "refusal_markers": ["awswaf", "window.gokuprops"],
        "cooldown_hours": REPROBE_COOLDOWN_HOURS_DEFAULT,
        "max_requests": 2,
        "service": {
            # The agent the collector really sends (davinci.TEXT_HEADERS; pinned by the suite), and
            # the token robots.txt groups are matched against.
            "user_agent": "Mozilla/5.0 (compatible; AUXSAYS-DaVinci-Evidence-Collector/1.0; +https://auxsays.com/)",
            "robots_agent": "AUXSAYS-DaVinci-Evidence-Collector",
            # One URL of each shape the method requests; robots.txt must allow them all.
            "robots_sample_urls": [
                "https://forum.blackmagicdesign.com/search.php?keywords=21.2&terms=all&author=&sc=1&sf=all",
                "https://forum.blackmagicdesign.com/viewtopic.php?f=21&t=1",
            ],
            # Requests per run, robots.txt included: 6, 12, 20 in the first three answered runs
            # after a recovery, then 30. Never the 1,127 an unbounded run of 23 records would send.
            "ramp_requests": [6, 12, 20],
            "max_requests_per_run": 30,
            "max_requests_per_record": 6,
            "min_spacing_seconds": 2.0,
        },
    },
    "known_watchlist": {
        "policy": "never",
        "basis": "A hand-curated URL list is a routine human step; half of DaVinci's list is Reddit. "
                 "It returns only by a reviewed change, never by automation.",
    },
    "web_search": {
        "policy": "never",
        "basis": "A placeholder with no provider bound; the only search API is paid and no spending is approved.",
    },
    "creativecow_forum_index": {
        "policy": "never",
        "basis": "A Premiere Pro lane method. The Adobe lanes run under a temporary no-expansion "
                 "position until the owner decides AUX-113, so nothing is restored to them automatically.",
    },
    "elevenforum_windows_listing": {
        "policy": "never",
        "basis": "Never activated. Activation needs the AUX-067 residual measured and an owner-reviewed "
                 "change; it was not switched off for a refusal, so there is nothing to re-probe.",
    },
    "help_center_article_detail_sweep": {
        "policy": "never",
        "basis": "Official-ingestion method: the ingest lane already retries its source every run and "
                 "records the result in patch_ingest_state.json. Not a community method.",
    },
    "help_center_section_link_enumeration": {
        "policy": "never",
        "basis": "Official-ingestion method: retried by the ingest lane every run. Not a community method.",
    },
    "html_changelog_link_crawl": {
        "policy": "never",
        "basis": "Disabled for a parser break (Netlify URL shape), not a refusal; a probe cannot fix a parser.",
    },
    "manual_watch_placeholder": {
        "policy": "never",
        "basis": "A no-op adapter for vendors with no machine-readable surface; there is no source to probe.",
    },
    "curl_subprocess_fallback": {
        "policy": "never",
        "basis": "A transport fallback for Adobe documentation hosts; closed with the Adobe lanes (AUX-113).",
    },
}


def reprobe_refusal(method_id: str) -> str:
    """'' when automation may re-probe this method; otherwise the reason it must not.

    Fail closed at every step: an id the registry does not know, a floor source, a recorded rights
    status, a missing or non-`allowed` declaration, or a declaration without a usable probe all
    refuse. The floor is evaluated BEFORE the declaration, so editing REPROBE cannot open a source
    the owner or its terms closed."""
    entry = by_id(method_id)
    if entry is None:
        return "not_in_registry"
    haystack = " ".join(str(entry.get(k) or "") for k in ("method_id", "source_family", "implementation")).lower()
    for token, reason in _REPROBE_FLOOR:
        if token in haystack:
            return reason
    if entry.get("rights_status"):
        return "rights_status_" + str(entry["rights_status"])
    spec = REPROBE.get(entry["method_id"])
    if not spec:
        return "no_reprobe_declared"
    if spec.get("policy") != "allowed":
        return "declared_never"
    service = spec.get("service") if isinstance(spec.get("service"), dict) else {}
    urls = [str(spec.get("url") or ""), str(spec.get("robots_url") or "")]
    if not (all(urls) and spec.get("expect_any")):
        return "probe_incomplete"
    urls += [str(u) for u in (service.get("robots_sample_urls") or [])]
    hosts = [probe_host(u) for u in urls]
    if not all(hosts):
        return "probe_incomplete"          # not https, no host, credentials or a port in the URL
    # The floor on the DESTINATION, by parsed host, before the pin is even read.
    for host in hosts:
        closed = closed_host_reason(host)
        if closed:
            return closed
    pin = str(REPROBE_HOST_PINS.get(entry["method_id"]) or "").lower()
    if not pin:
        return "no_host_pin"
    if closed_host_reason(pin):
        return closed_host_reason(pin)
    if any(host != pin for host in hosts):
        return "host_not_pinned"           # url, robots_url and every service URL: one host, the pin
    if urlsplit(urls[1]).path != "/robots.txt":
        return "probe_incomplete"
    if service_bounds_error(service):
        return "service_bounds_missing"
    return ""


def probe_host(url: str) -> str:
    """The lowercased host of an https URL with no credentials and no explicit port, else ''."""
    try:
        parts = urlsplit(str(url or ""))
        if parts.scheme != "https" or parts.username or parts.password or parts.port:
            return ""
        return (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def closed_host_reason(host: str) -> str:
    """The floor's reason when `host` is, or is a subdomain of, a closed source's host; else ''."""
    host = str(host or "").lower().rstrip(".")
    for closed, reason in _REPROBE_CLOSED_HOSTS:
        if host == closed or host.endswith("." + closed):
            return reason
    return ""


def service_bounds_error(service: dict[str, Any]) -> str:
    """'' when a `service` block states every bound of a returned method; else what is missing."""
    if not isinstance(service, dict):
        return "no_service_block"
    for field in SERVICE_FIELDS:
        if not service.get(field):
            return f"missing_{field}"
    ramp = service["ramp_requests"]
    if not (isinstance(ramp, list) and len(ramp) >= SERVICE_MIN_RAMP_RUNS
            and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in ramp)
            and ramp == sorted(ramp)):
        return "ramp_not_increasing"
    if str(service["robots_agent"]).lower() not in str(service["user_agent"]).lower():
        return "robots_agent_not_in_user_agent"
    return ""


def reprobe_spec(method_id: str) -> dict[str, Any] | None:
    """The probe of a method automation MAY re-test, with its bounds applied; None otherwise.
    Every bound is clamped to this module's ceilings: a declaration can tighten, never loosen."""
    if reprobe_refusal(method_id):
        return None
    spec = dict(REPROBE[method_id])
    spec["host"] = REPROBE_HOST_PINS[method_id]
    spec["max_requests"] = max(1, min(int(spec.get("max_requests") or REPROBE_MAX_REQUESTS_PER_METHOD),
                                      REPROBE_MAX_REQUESTS_PER_METHOD))
    spec["cooldown_hours"] = max(REPROBE_COOLDOWN_HOURS_DEFAULT,
                                 min(int(spec.get("cooldown_hours") or REPROBE_COOLDOWN_HOURS_DEFAULT),
                                     REPROBE_COOLDOWN_HOURS_MAX))
    service = dict(spec["service"])
    steady = max(1, min(int(service["max_requests_per_run"]), SERVICE_MAX_REQUESTS_PER_RUN))
    service["max_requests_per_run"] = steady
    service["ramp_requests"] = [max(1, min(int(n), steady)) for n in service["ramp_requests"]]
    service["max_requests_per_record"] = max(1, min(int(service["max_requests_per_record"]),
                                                    SERVICE_MAX_REQUESTS_PER_RECORD))
    service["min_spacing_seconds"] = max(SERVICE_MIN_SPACING_SECONDS, float(service["min_spacing_seconds"]))
    spec["service"] = service
    return spec
