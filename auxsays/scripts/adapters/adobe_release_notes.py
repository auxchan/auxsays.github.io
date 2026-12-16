"""Dedicated Adobe release-notes adapter.

Operating rule:
- Premiere Pro remains the active Adobe test lane.
- Adobe HelpX release notes are official, but since 2026-09-08 HelpX refuses
  automated requests from CI at once (HTTP 403 "Access Denied"); before that it
  timed out with 0 response bytes.
- For Premiere, the configured secondary URL is a PINNED Adobe Community
  announcement for ONE release (26.2.2). It keeps that record current, and it
  can say nothing about any newer release.

Truthfulness rules this module keeps (GROWTH-2A closed SOURCE-BLOCKED):
- A failed primary source is REPORTED even when the fallback answers. The probe
  carries `primary_source_error`; patch ingestion records the source as
  `partial`, never as healthy, so a pinned single-release page is never read as
  coverage of the current version.
- A candidate becomes a record only with a release identity (a dotted version)
  and a release date read from the source. A missing date stays missing: the
  candidate is dropped, never dated today.
- A version with no pinned announcement gets no announcement link. It never
  inherits another release's URL.

Board discovery (Premiere only, opt-in through `ingestion.board_discovery`):
- Adobe resumed public release posts on the Adobe Community announcements board
  (26.3 June 2026, 26.5 September 2026, 27.0 November 2026). The pin above can
  only ever re-read 26.2.2, so the lane also reads page 1 of that board (the bare
  board URL: robots.txt disallows `sort=` and friends, not the board) and asks
  getTopics for the release-shaped topics it lists. Two requests per run.
- A discovered topic becomes a record only when the HYDRATED topic is on the
  configured board and category, is a vendor post type (`productUpdate`, or
  `article` as the 26.0 post is), was written by a vendor role, has an
  anchored release title naming a dotted version at or above the
  configured floor, and has a `firstPost.creationDate`. The date is that
  creation time as a UTC day. Feature posts, notices and user posts are never
  records. Last-activity fields (lastPost, lastPostId) are never read.
- Discovery CREATES records only. A discovered version that already has a
  record is skipped by patch ingestion, never refreshed or re-dated.
- Discovery fails soft: a failed or switched-off listing is reported through
  `probe["discovery_error"]` (the source reads `partial`) and the pinned chain's
  records are still returned.
"""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import sys
from datetime import datetime, timezone
from typing import Any

from lib import source_off_switch
from lib.http import fetch_text
from lib.normalize import strip_tags

VERSION_HEADING_RE = re.compile(
    r"<h(?P<level>[1-4])\b[^>]*>(?P<title>.*?(?:version|v)\s*[0-9]+(?:\.[0-9]+){0,3}.*?)</h(?P=level)>",
    re.I | re.S,
)
HEADING_RE = re.compile(r"<h[1-3]\b[^>]*>(?P<title>.*?)</h[1-3]>", re.I | re.S)
TITLE_RE = re.compile(r"<title\b[^>]*>(?P<title>.*?)</title>", re.I | re.S)
VERSION_RE = re.compile(
    r"(?:version|v|premiere(?:\s+pro)?)\s*([0-9]+(?:\.[0-9]+){1,3})",
    re.I,
)
DATE_RE = re.compile(
    r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(20\d{2})",
    re.I,
)
MONTH_RE = re.compile(
    r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})",
    re.I,
)
MONTHS = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "october": "10",
    "november": "11",
    "december": "12",
}

PREMIERE_OFFICIAL_CONTEXT_URLS = {
    "26.2": "https://community.adobe.com/announcements-727/welcome-to-premiere-26-2-1557825",
    "26.2.2": "https://community.adobe.com/announcements-727/what-s-new-in-adobe-premiere-26-2-2-may-2026-1560755",
}


def _request_options(source: dict[str, Any]) -> dict[str, Any]:
    ingestion = source.get("ingestion", {}) or {}
    request = ingestion.get("request", {}) or {}
    headers = request.get("headers") or {}
    return {
        "timeout": int(request.get("timeout_seconds") or 25),
        "retries": int(request.get("retries") or 0),
        "backoff_seconds": float(request.get("backoff_seconds") or 2.0),
        "max_bytes": int(request.get("max_bytes") or 500000),
        "headers": headers if isinstance(headers, dict) else {},
        "curl_fallback": bool(request.get("curl_fallback", False)),
    }


def _date_from_text(text: str) -> str:
    date_match = DATE_RE.search(text or "")
    if date_match:
        month = MONTHS.get(date_match.group(1).lower(), "01")
        day = int(date_match.group(2))
        return f"{date_match.group(3)}-{month}-{day:02d}T00:00:00Z"

    month_match = MONTH_RE.search(text or "")
    if month_match:
        return f"{month_match.group(2)}-{MONTHS.get(month_match.group(1).lower(), '01')}-01T00:00:00Z"

    # FAIL CLOSED. This used to return normalize_date(""), which is the CURRENT time: a page with no
    # readable date became a release "published today". The candidate is dropped instead (see
    # _has_release_identity), which is what the record writer's MissingPublicationDate demands.
    return ""


def _version_from_text(text: str) -> str:
    # No placeholder identity. This used to return the literal "official-update", which is not a
    # version and would have become a record of its own.
    match = VERSION_RE.search(text or "")
    return match.group(1).strip() if match else ""


def _has_release_identity(record: dict[str, Any]) -> bool:
    """A candidate is a release record only with a dotted version AND a date read from the source."""
    return bool(str(record.get("version") or "").strip()) and bool(str(record.get("published_at") or "").strip())


def _page_title(html: str) -> str:
    for regex in (VERSION_HEADING_RE, HEADING_RE, TITLE_RE):
        match = regex.search(html or "")
        if match:
            title = strip_tags(match.group("title"))
            title = re.sub(r"\s+", " ", title).strip()
            if title:
                # Adobe titles often append boilerplate after pipes/dashes.
                title = re.split(r"\s+[|]\s+|\s+[-–]\s+Adobe", title)[0].strip()
                return title
    return ""


def _first_title(html: str, software: str, version: str) -> str:
    return _page_title(html) or f"{software} {version} official update"


def _clean_body(title: str, html: str) -> str:
    """Return a readable official-note body, not the entire Adobe Community shell."""
    text = strip_tags(f"{title}\n\n{html}")
    text = re.sub(r"(?is)function\s+[a-zA-Z0-9_]+\s*\([^)]*\)\s*\{.*?\}", " ", text)
    text = re.sub(r"(?is)document\.addEventListener\s*\(.*", " ", text)
    text = re.sub(r"(?i)skip to main content\s+", " ", text)
    text = re.sub(r"(?i)featured communities\s+announcements\s+feature requests\s+", " ", text)
    text = re.sub(r"(?i)create a post\s+login\s+home\s+app communities\s+adobe premiere\s+", " ", text)

    # Adobe Community announcement pages include a useful body followed by forum chrome.
    start_markers = [
        "What’s new in Premiere Pro",
        "What's new in Premiere Pro",
        "We’ve just released",
        "We've just released",
    ]
    for marker in start_markers:
        idx = text.find(marker)
        if idx >= 0:
            text = text[idx:]
            break

    end_markers = [
        "Like Reply Subscribe",
        "Reply Subscribe",
        "Was this post helpful",
        "Related conversations",
    ]
    for marker in end_markers:
        idx = text.find(marker)
        if idx > 0:
            text = text[:idx]
            break

    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?i)welcome to premiere 26\.2!\s+welcome to premiere 26\.2!\s*\|\s*community", "Welcome to Premiere 26.2!", text)
    return text[:2600]


def _source_candidates(source: dict[str, Any]) -> list[str]:
    ingestion = source.get("ingestion", {}) or {}
    candidates = [
        ingestion.get("official_url"),
        ingestion.get("secondary_official_url"),
    ]
    clean: list[str] = []
    for url in candidates:
        if isinstance(url, str) and url.strip() and url.strip() not in clean:
            clean.append(url.strip())
    return clean


def _fetch_first_available(source: dict[str, Any]):
    """Return ``(result, failures)``: the first candidate that answered, and every earlier failure.

    The failures are RETURNED, not discarded. This used to drop them whenever a later candidate
    succeeded, so a HelpX 403 behind a working pinned fallback left no trace in any log or health
    row, and the lane reported "healthy / Fetch succeeded." while it could see nothing newer than
    the one pinned release.
    """
    options = _request_options(source)
    errors: list[str] = []
    for url in _source_candidates(source):
        try:
            result = fetch_text(url, **options)
            if result.text and result.text.strip():
                return result, list(errors)
            errors.append("empty response from official Adobe source")
        except Exception as exc:
            errors.append(str(exc))
            continue

    if errors:
        raise RuntimeError("; ".join(errors[-2:]))
    raise RuntimeError(f"{source.get('product_id', 'adobe-source')} is missing usable Adobe source URLs")


def _records_from_version_headings(
    source: dict[str, Any],
    source_url: str,
    html: str,
    limit: int,
    dropped: list[str] | None = None,
) -> list[dict[str, Any]]:
    matches = list(VERSION_HEADING_RE.finditer(html))
    records: list[dict[str, Any]] = []

    for idx, match in enumerate(matches):
        title = strip_tags(match.group("title"))
        lowered = title.lower()
        if not title:
            continue
        if any(token in lowered for token in ["beta", "mobile", "ios", "android"]):
            continue

        section_start = match.end()
        section_end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(html), section_start + 14000)
        body = _clean_body(title, html[section_start:section_end])
        version = _version_from_text(title)
        published = _date_from_text(title + " " + body)
        record = _record(source, source_url, title, version, published, body)
        if not _has_release_identity(record):
            # Fail closed: no dotted version or no source date means no record.
            if dropped is not None:
                dropped.append(title)
            continue
        records.append(record)
        if len(records) >= limit:
            break

    return records


def _premiere_262_pilot_consensus(version: str) -> dict[str, Any]:
    if not str(version).startswith("26.2"):
        return {}
    return {
        "consensus_label": "Moderate",
        "consensus_score_percent": 38,
        "report_count": 7,
        "consensus_confidence": "Low",
        # No maturity axes here: record creation derives all four from report_count (lib.maturity)
        # and refuses a caller-supplied value.
        "known_issues_present": True,
        "quick_verdict": (
            "Premiere Pro 26.2 has an official Adobe release record and an initial AUXSAYS verified-report set of "
            "confirmed patch-specific Adobe Community reports. Treat this as a caution build for production systems "
            "until live consensus refresh is active."
        ),
        "consensus_report": (
            "Initial confirmed patch-specific sample is cautionary. Adobe Community bug reports naming Premiere Pro "
            "26.2/26.2.0 include repeated crash, UI lag, freezing, project-open delay, and system-hang reports. "
            "This is not yet live telemetry; it is a verified-report set based on explicit 26.2 community reports."
        ),
        "complaint_themes": [
            {"theme": "UI lag, freezing, or system hang", "frequency": "4 confirmed reports", "severity": "High"},
            {"theme": "Timeline/editing crashes or freezes", "frequency": "2 confirmed reports", "severity": "High"},
            {"theme": "Project launch/opening delays or hangs", "frequency": "2 confirmed reports", "severity": "Medium-High"},
            {"theme": "Program Monitor / anchor point visibility regression", "frequency": "1 confirmed report", "severity": "Medium"},
        ],
    }



def _classified_source_type(source_url: str) -> str:
    lowered = (source_url or "").lower()
    if "release-notes" in lowered or "changelog" in lowered:
        return "release_notes"
    if "whats-new" in lowered:
        return "whats_new"
    if "community.adobe.com" in lowered:
        return "community_official_post"
    return "official-source"


def _premiere_release_notes_body(version: str, fallback_body: str) -> str:
    if version == "26.2.2":
        return _premiere_2622_release_notes_body()
    if version == "26.2":
        return _premiere_262_release_notes_body()
    return fallback_body


def _premiere_262_release_notes_body() -> str:
    return """### Official Release Notes Summary

AUXSAYS classification: Adobe release notes / fixed-issue source. This section summarizes the official Adobe release notes instead of treating a marketing “What’s New” page as complete patch notes.

#### Feature updates summarized

- New Film Impact-powered effects and transitions are listed for compositing, texture work, and motion design.
- Object Masking adds edge quality controls so editors can choose sharper or smoother mask edges.
- Source Monitor audio waveforms, the Sequence Index panel, offline-media reconnection improvements, Global Mute, improved marker search, and Content Credentials export support are listed as workflow updates.

#### Fixed issues summarized

Adobe’s release notes also list fixed issues for Premiere Pro 26.2, including transcript accuracy failures on some newer macOS systems, missing label-color presets, spell-check underlining failures, marker export UI behavior, render-and-replace restoration failures, Paste Insert to Target Track failures, dialog layout problems across mixed-resolution displays, shape alignment errors, H.264 aspect-ratio display problems, RED R3D black-frame cases, M2V and Canon XF705 import failures, slow XAVC HS scrubbing, Scene Edit Detection playback hangs, HEVC media-property display errors, Lumetri Comparison View reference-frame update failures, duplicate-ID warnings in Productions, keyboard navigation failures in Project panel Icon View, transcript tab position jumps, hardware HEVC seek/scrub problems on Apple silicon, unlinking crashes with selected transitions, Essential Sound preset menu issues, disabled adaptive-audio track output still being audible, and incorrect History panel labeling.

AUXSAYS note: this is an official release-note/fixed-issue summary. Community consensus remains separate and patch-specific."""


def _premiere_2622_release_notes_body() -> str:
    return """### Official Release Notes Summary

AUXSAYS classification: Adobe release notes / fixed-issue source. This section summarizes the official Adobe release notes and official Adobe Community announcement for Premiere Pro 26.2.2. Official Adobe posts are not counted as user consensus evidence.

#### Fixed issue summarized

- Adobe lists May 2026 (version 26.2.2) as a Premiere Pro update.
- Adobe says this update fixes a critical issue that impacted general stability and could cause Premiere Pro to hang.

AUXSAYS note: this is an official fixed-issue record. Community/user consensus remains separate and patch-specific."""

def _record(
    source: dict[str, Any],
    source_url: str,
    title: str,
    version: str,
    published: str,
    body: str,
    announcement_url: str = "",
) -> dict[str, Any]:
    digest = hashlib.sha256((source_url + version + title).encode("utf-8")).hexdigest()[:16]
    source_type = _classified_source_type(source_url)
    # Only a version with its OWN announcement gets an announcement link: a pinned one, or the
    # discovered topic the record was built from. This used to fall back to the 26.2 announcement
    # for every other version, so 26.3 or 26.5 would have cited a page about a different release.
    premiere_context_url = announcement_url or PREMIERE_OFFICIAL_CONTEXT_URLS.get(str(version), "")
    official_sources = [
        {
            "label": "Adobe Premiere Pro release notes",
            "url": "https://helpx.adobe.com/premiere/desktop/whats-new/release-notes.html",
            "source_type": "release_notes",
            "trust_level": "official",
            "extraction_status": "summary_captured" if source_type == "release_notes" else "reference_only",
        },
    ] if source.get("product_id") == "adobe-premiere-pro" else []
    if official_sources and premiere_context_url:
        official_sources.append({
            "label": "Adobe Premiere Pro community announcement",
            "url": premiere_context_url,
            "source_type": "community_official_post",
            "trust_level": "official",
            "extraction_status": "summary_captured" if source_type == "community_official_post" else "reference_only",
        })

    if source.get("product_id") == "adobe-premiere-pro" and (source_type == "release_notes" or str(version) == "26.2.2"):
        body = _premiere_release_notes_body(str(version), body)

    record = {
        "record_id": f"adobe:{source['product_id']}:{version}:{digest}",
        "company_id": source["company_id"],
        "product_id": source["product_id"],
        "company": source["company"],
        "software": source["software"],
        "category": source.get("public_category"),
        "version": version,
        "title": title,
        "published_at": published,
        "source_url": source_url,
        "official_url": source_url,
        "download_url": "",
        "file_size": "",
        "file_size_status": "not_provided_by_source",
        "file_size_note": "Adobe's public release source does not expose standalone Creative Cloud installer/package size metadata.",
        "body": body or title,
        "checksums_body": "",
        "summary": "",
        "source_type": source_type,
        "official_source_type": source_type,
        "official_note_status": "release_notes_captured" if source_type == "release_notes" else "official_source_captured",
        "official_note_label": "Official release notes" if source_type == "release_notes" else "Official source summary",
        "official_sources": official_sources,
        "capture_status": "captured-from-official-adobe-source",
        "official_summary": _official_summary(source, version),
    }
    if source.get("product_id") == "adobe-premiere-pro" and source.get("ingestion", {}).get("allow_legacy_premiere_pilot_consensus_seed"):
        record.update(_premiere_262_pilot_consensus(version))
    return record


def _official_summary(source: dict[str, Any], version: str) -> str:
    if source.get("product_id") == "adobe-premiere-pro" and str(version) == "26.2.2":
        return "Adobe published Premiere Pro 26.2.2 as a May 2026 update that fixes a critical general-stability issue that could cause Premiere Pro to hang."
    return f"Adobe published {source['software']} {version} release information."


# --- Board discovery ------------------------------------------------------------------------------
# Measured on the board page (bare URL, 200, ~1.5 MB, 2026-12-16): 25 topic links, each as a plain
# href and again JSON-escaped (`https:\/\/community.adobe.com\/announcements-727\/...`) in the
# page's embedded props. The first topic link sits ~300 KB into the page, so the listing gets its
# own byte cap rather than the source's 500 KB one, which would silently cut the list short.
DISCOVERY_DEFAULT_LISTING_MAX_BYTES = 3_000_000
DISCOVERY_DEFAULT_TOPICS_MAX_BYTES = 1_500_000
DISCOVERY_DEFAULT_MAX_RELEASE_TOPICS = 20  # one getTopics request; it truncates long id lists
DISCOVERY_JSON_ACCEPT = "application/json, text/plain;q=0.9, */*;q=0.5"
DISCOVERY_HOSTS = frozenset({"community.adobe.com"})
# The platform's content type for vendor posts on the board. Almost every release post is a
# `productUpdate`; the 26.0 post ("Welcome to Adobe Premiere 26.0!", topic 1552341) is listed as an
# `article`. Neither type is enough on its own: the anchored release title and a vendor author role
# are required as well. Questions, ideas and bug reports are never accepted.
DISCOVERY_DEFAULT_CONTENT_TYPES = ("productUpdate", "article")

_MONTH_NAMES = "january|february|march|april|may|june|july|august|september|october|november|december"
_DOTTED = r"[0-9]+(?:-[0-9]+){1,3}"

# A SLUG prefilter on the listing, so only release-shaped topics are hydrated (one request, at most
# DISCOVERY_DEFAULT_MAX_RELEASE_TOPICS ids). It is not the authority: the hydrated TITLE is gated
# again below. Anchored at both ends, so "new-in-adobe-premiere-27-0-meet-color-mode" (a feature
# post) and "important-notice-...-in-v27-0" (a notice) never qualify.
RELEASE_SLUG_RE = re.compile(
    rf"^(?:welcome-to-(?:adobe-)?premiere(?:-pro)?-{_DOTTED}"
    rf"|what-s-new-in-adobe-premiere(?:-pro)?-{_DOTTED}-(?:{_MONTH_NAMES})-20[0-9]{{2}})$",
    re.I,
)

# The release-title shapes Adobe uses for these posts, anchored at both ends:
#   "Welcome to Premiere 26.2!" / "Welcome to Adobe Premiere 27.0!"
#   "What's New in Adobe Premiere 26.3 - June 2026" (hyphen, en dash or em dash; straight or curly
#   apostrophe -- the 26.2.2 title carries an en dash).
_VERSION_GROUP = r"(?P<version>[0-9]+\.[0-9]+(?:\.[0-9]+){0,2})"
RELEASE_TITLE_RES = (
    re.compile(rf"^welcome to (?:adobe )?premiere(?: pro)? {_VERSION_GROUP}\s*!?$", re.I),
    re.compile(
        rf"^what['’]s new in adobe premiere(?: pro)? {_VERSION_GROUP}\s*[-–—]\s*"
        rf"(?:{_MONTH_NAMES})\s+20[0-9]{{2}}$",
        re.I,
    ),
)

# Vendor roles, from the platform's own author fields (userTitle / rank.name), never from prose.
# Release posts carry "Community Manager". A "Community Expert" is a USER and does not match.
VENDOR_ROLE_RE = re.compile(
    r"\b(?:community\s+manager|adobe\s+(?:employee|staff|team)|product\s+manager|"
    r"program\s+manager|engineering\s+manager)\b",
    re.I,
)

_CREATION_RE = re.compile(
    r"^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})T(?P<h>[0-9]{2}):(?P<m>[0-9]{2})(?::(?P<s>[0-9]{2}))?"
    r"(?:\.[0-9]+)?\s*(?P<tz>Z|[+-][0-9]{2}:?[0-9]{2})$"
)


class DiscoveryError(RuntimeError):
    """The board listing or its hydration failed; the source is partial, the chain's records stand."""


def _board_config(source: dict[str, Any]) -> dict[str, Any] | None:
    cfg = (source.get("ingestion") or {}).get("board_discovery")
    if not isinstance(cfg, dict) or not str(cfg.get("board_url") or "").strip():
        return None
    return cfg


def _board_path(board_url: str) -> str:
    match = re.match(r"^https://community\.adobe\.com(?P<path>/[a-z0-9-]+)/?$", board_url.strip(), re.I)
    if not match:
        raise DiscoveryError(f"board_url_not_an_adobe_community_board:{board_url}")
    return match.group("path")


def board_topic_links(listing: str, board_url: str) -> list[dict[str, str]]:
    """Topic links on a board page, in page order, one per topic id.

    Shape-agnostic on purpose: an absolute href, a relative href and the JSON-escaped form in the
    page's embedded props all reduce to the same canonical topic URL. Pagination links
    (`/index2.html`) and reply links (`?postid=`) resolve to no topic or to the topic itself."""
    path = _board_path(board_url)
    text = (listing or "").replace("\\/", "/")
    pattern = re.compile(
        rf"(?:https://community\.adobe\.com)?{re.escape(path)}/(?P<slug>[a-z0-9][a-z0-9-]*?)-(?P<id>[0-9]{{5,9}})(?![0-9a-z-])",
        re.I,
    )
    seen: dict[str, dict[str, str]] = {}
    for match in pattern.finditer(text):
        topic_id = match.group("id")
        if topic_id in seen:
            continue
        slug = match.group("slug").lower()
        seen[topic_id] = {
            "topic_id": topic_id,
            "slug": slug,
            "url": f"https://community.adobe.com{path}/{slug}-{topic_id}",
        }
    return list(seen.values())


def slug_is_release_shaped(slug: str) -> bool:
    return bool(RELEASE_SLUG_RE.match(str(slug or "").strip()))


def _clean_title(title: Any) -> str:
    text = html_lib.unescape(str(title or "")).replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip()


def release_title_version(title: Any) -> str:
    """The dotted version an ANCHORED release title names, or "" for any other post."""
    clean = _clean_title(title)
    for regex in RELEASE_TITLE_RES:
        match = regex.match(clean)
        if match:
            return match.group("version")
    return ""


def version_tuple(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(version).strip().split("."))
    except ValueError:
        return ()


def creation_day_utc(value: Any) -> str:
    """`firstPost.creationDate` -> "YYYY-MM-DDT00:00:00Z" for its UTC day, or "" when unreadable.

    The offset is honoured, never sliced off: 26.3's post was created 2026-06-18T01:39:06+02:00,
    which is 2026-06-17 in UTC."""
    match = _CREATION_RE.match(str(value or "").strip())
    if not match:
        return ""
    tz = match.group("tz")
    if tz == "Z":
        tz = "+0000"
    tz = tz.replace(":", "")
    stamp = f"{match.group('date')}T{match.group('h')}:{match.group('m')}:{match.group('s') or '00'}{tz}"
    try:
        moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return ""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def author_is_vendor(author: Any) -> bool:
    if not isinstance(author, dict):
        return False
    rank = author.get("rank") if isinstance(author.get("rank"), dict) else {}
    return any(value and VENDOR_ROLE_RE.search(str(value)) for value in (author.get("userTitle"), rank.get("name")))


def _as_int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def topic_release(topic: dict[str, Any], cfg: dict[str, Any]) -> tuple[str, str, str]:
    """``(version, published, "")`` for a hydrated vendor release post, else ``("", "", reason)``.

    Every gate reads the HYDRATED topic. Only `firstPost` is read for the date and the author:
    `lastPost` / `lastPostId` are last-activity and move with every reply."""
    forum = topic.get("forum") if isinstance(topic.get("forum"), dict) else {}
    category = topic.get("category") if isinstance(topic.get("category"), dict) else {}
    first = topic.get("firstPost") if isinstance(topic.get("firstPost"), dict) else {}
    if _as_int(forum.get("id")) != _as_int(cfg.get("forum_id")):
        return "", "", "not_on_board"
    if cfg.get("category_id") is not None and _as_int(category.get("categoryId")) != _as_int(cfg.get("category_id")):
        return "", "", "not_in_category"
    allowed_types = cfg.get("content_types") or DISCOVERY_DEFAULT_CONTENT_TYPES
    if str(topic.get("contentType") or "") not in allowed_types:
        return "", "", "content_type_not_allowed"
    if not author_is_vendor(first.get("author")):
        return "", "", "not_vendor_authored"
    version = release_title_version(topic.get("title"))
    if not version:
        return "", "", "title_not_a_release"
    floor = version_tuple(str(cfg.get("version_floor") or "0.0"))
    if version_tuple(version) < floor:
        return "", "", "below_version_floor"
    published = creation_day_utc(first.get("creationDate"))
    if not published:
        # A release post we cannot date is a gap, not a negative: reported, never dated today.
        return version, "", "undated"
    return version, published, ""


def _discovery_get(source: dict[str, Any], url: str, *, accept: str | None, max_bytes: int, timeout: int) -> str:
    # The lane's own request headers (and lib.http's User-Agent), so the board sees the same client
    # as the pinned announcement fetch; getTopics only asks for JSON instead of HTML.
    headers = dict(_request_options(source)["headers"])
    if accept:
        headers["Accept"] = accept
    result = fetch_text(url, timeout=timeout, headers=headers or None, retries=0, max_bytes=max_bytes,
                        curl_fallback=False, redirect_hosts=DISCOVERY_HOSTS)
    return result.text or ""


def discover_board_releases(
    source: dict[str, Any],
    cfg: dict[str, Any],
    *,
    known_versions: set[str],
    stats: dict[str, Any],
) -> list[dict[str, Any]]:
    """Records for vendor release posts listed on page 1 of the board. Raises DiscoveryError.

    `stats` is filled as the stage runs (requests made, topics listed, refusals), so a failure
    halfway still reports what was done."""
    board_url = str(cfg.get("board_url") or "").strip()
    topics_url = str(cfg.get("get_topics_url") or "https://community.adobe.com/search/getTopics").strip()
    timeout = int(((source.get("ingestion") or {}).get("request") or {}).get("timeout_seconds") or 25)
    stats.setdefault("requests", 0)
    stats.setdefault("refused", [])

    off = source_off_switch.refused_source(board_url) or source_off_switch.refused_source(topics_url)
    if off:
        # The owner's switch: no request at all, and the source says why it is partial.
        raise DiscoveryError(f"{source_off_switch.OFF_REASON}:{off}")

    stats["requests"] += 1
    try:
        listing = _discovery_get(source, board_url, accept=None, timeout=timeout,
                                 max_bytes=int(cfg.get("listing_max_bytes") or DISCOVERY_DEFAULT_LISTING_MAX_BYTES))
    except Exception as exc:  # noqa: BLE001 -- any transport failure is a discovery failure
        raise DiscoveryError(f"board_listing_failed: {exc}") from exc
    links = board_topic_links(listing, board_url)
    stats["listed"] = len(links)
    if not links:
        # A board page with no topic link at all is a changed page, not a quiet board.
        raise DiscoveryError("board_listing_shape_unrecognised: no topic links on the board page")

    shaped = [link for link in links if slug_is_release_shaped(link["slug"])]
    cap = int(cfg.get("max_release_topics") or DISCOVERY_DEFAULT_MAX_RELEASE_TOPICS)
    stats["release_shaped"] = len(shaped)
    if len(shaped) > cap:
        stats["release_shaped_beyond_cap"] = len(shaped) - cap
        shaped = shaped[:cap]
    if not shaped:
        return []

    query = "&".join(f"topicIds%5B%5D={link['topic_id']}" for link in shaped)
    stats["requests"] += 1
    try:
        raw = _discovery_get(source, f"{topics_url}?{query}", accept=DISCOVERY_JSON_ACCEPT, timeout=timeout,
                             max_bytes=int(cfg.get("topics_max_bytes") or DISCOVERY_DEFAULT_TOPICS_MAX_BYTES))
    except Exception as exc:  # noqa: BLE001
        raise DiscoveryError(f"get_topics_failed: {exc}") from exc
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise DiscoveryError("get_topics_not_json (truncated or not JSON)") from exc
    if not isinstance(payload, list):
        raise DiscoveryError("get_topics_schema_unexpected")

    by_id: dict[str, dict[str, Any]] = {}
    for topic in payload:
        if isinstance(topic, dict):
            by_id[str(topic.get("id") or "").strip()] = topic

    records: list[dict[str, Any]] = []
    excluded: dict[str, int] = {}
    for link in shaped:
        topic = by_id.get(link["topic_id"])
        if topic is None:
            stats["refused"].append({"topic_id": link["topic_id"], "reason": "not_hydrated"})
            continue
        version, published, reason = topic_release(topic, cfg)
        if reason == "undated":
            stats["refused"].append({"topic_id": link["topic_id"], "version": version, "reason": "undated"})
            continue
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
            continue
        if version in known_versions:
            excluded["version_already_produced"] = excluded.get("version_already_produced", 0) + 1
            continue
        first = topic.get("firstPost") if isinstance(topic.get("firstPost"), dict) else {}
        # The hydrated URL when it names this same topic on this board; otherwise the listed one.
        parsed = board_topic_links(str(topic.get("url") or ""), board_url)
        url = parsed[0]["url"] if parsed and parsed[0]["topic_id"] == link["topic_id"] else link["url"]
        title = _clean_title(topic.get("title"))
        body = _clean_body(title, str(first.get("content") or ""))
        record = _record(source, url, title, version, published, body, announcement_url=url)
        record["_create_only"] = True
        known_versions.add(version)
        records.append(record)
    if excluded:
        stats["excluded"] = excluded
    stats["accepted"] = [{"version": r["version"], "published_at": r["published_at"][:10], "url": r["source_url"]}
                         for r in records]
    records.sort(key=lambda r: (r["published_at"], version_tuple(r["version"])), reverse=True)
    return records


def fetch(source: dict[str, Any], limit: int = 3, probe: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    board = _board_config(source)
    chain_error: Exception | None = None
    try:
        result, failures = _fetch_first_available(source)
    except RuntimeError as exc:
        # Without board discovery a dead chain is the source's error, exactly as before. With it,
        # the board may still show releases, so the chain's failure is reported as the primary's
        # and discovery still runs; if discovery finds nothing either, the chain's error is raised.
        if board is None:
            raise
        chain_error = exc
        result, failures = None, [str(exc)]
    if probe is not None:
        # Always set, so patch ingestion knows this adapter has an ordered primary/fallback chain:
        # "" means the primary answered; anything else is the primary's error, kept even though a
        # fallback answered after it.
        probe["primary_source_error"] = failures[0] if failures else ""

    records: list[dict[str, Any]] = []
    dropped: list[str] = []
    if result is not None:
        html = result.text
        source_url = result.final_url or result.url
        records = _records_from_version_headings(source, source_url, html, limit, dropped)
        if not records:
            # Fetch-stable Adobe Community announcement pages carry the release in the page title
            # rather than in a HelpX-style version heading. Identity AND date come from that title
            # only: the rest of a forum page holds replies, sidebars and links to other releases, and
            # none of that is this release's identity or date.
            page_title = _page_title(html)
            version = _version_from_text(page_title)
            title = _first_title(html, source.get("software") or "Adobe product", version)
            published = _date_from_text(page_title)
            body = _clean_body(title, html)
            record = _record(source, source_url, title, version, published, body)
            if _has_release_identity(record):
                records = [record]
            else:
                dropped.append(title)

    if probe is not None and dropped:
        # The page listed candidates and none of the dropped ones could be dated or identified.
        # When nothing survived, that is an extraction mismatch, reported now instead of after a
        # streak of quiet checks.
        probe["upstream_candidates"] = len(records) + len(dropped)
        probe["extraction_mismatch"] = not records

    if board is None:
        return records

    stats: dict[str, Any] = {"requests": 0, "refused": []}
    discovery_error = ""
    discovered: list[dict[str, Any]] = []
    try:
        discovered = discover_board_releases(
            source, board, known_versions={str(r.get("version") or "") for r in records}, stats=stats)
    except DiscoveryError as exc:
        discovery_error = str(exc)
    if not discovery_error and stats.get("refused"):
        # Listed release posts that could not be established keep the check short of healthy.
        discovery_error = "listed_release_posts_not_established: " + ", ".join(
            f"{r.get('topic_id')} ({r.get('reason')})" for r in stats["refused"])
    if probe is not None:
        probe["discovery_error"] = discovery_error
        probe["discovery"] = stats
    print(f"[INFO] {source.get('product_id')}: board discovery made {stats.get('requests', 0)} request(s), "
          f"listed {stats.get('listed', 0)}, release-shaped {stats.get('release_shaped', 0)}, "
          f"new {len(discovered)}" + (f", error: {discovery_error}" if discovery_error else ""),
          file=sys.stderr)

    combined = records + discovered
    if chain_error is not None and not combined:
        raise chain_error
    if probe is not None and discovered and dropped and not records:
        # The official page that answered (HelpX, or the pin) listed release entries and its parser
        # matched none of them. Discovery's records must not turn that green: run_source ignores
        # `extraction_mismatch` once any record came back, so the break is reported as the PRIMARY's
        # error instead, and the source reads `partial` rather than "healthy / Fetch succeeded.".
        # `extraction_mismatch` itself stays as the chain measured it.
        mismatch = (f"official page extraction mismatch: the parser matched none of the {len(dropped)} "
                    "release entries the answering page listed")
        prior = str(probe.get("primary_source_error") or "")
        probe["primary_source_error"] = f"{prior}; {mismatch}" if prior else mismatch
    return combined


