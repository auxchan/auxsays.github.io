#!/usr/bin/env python3
"""Microsoft Tech Community discussions, enumerated by sitemap.

WHY THIS EXISTS, AND WHY A PRIOR AUDIT WAS WRONG. An earlier AUXSAYS audit concluded Tech Community
was "structurally unusable: there is NO PowerPoint board at all". The board half of that is still
true -- the legacy PowerPoint board URL 301s to a category path that then 302s onward, and there is
no dedicated PowerPoint board today. The conclusion drawn from it was not: PowerPoint discussions
are simply DISPERSED across general boards rather than absent, and the sitemaps expose them.
Measured: 621 board sitemaps, and `microsoft-365` alone carries 272 PowerPoint threads, all
HTTP 200 and server-rendered.

Two further corrections to that audit, both measured:
  * the "302 into SSO" is the NOT-FOUND handler, not an auth wall -- a deliberately bogus category
    produces the identical redirect chain as a real one.
  * "621 sitemaps, zero PowerPoint" is true of sitemap NAMES only. At content level those sitemaps
    hold hundreds of thousands of URLs, and the PowerPoint threads are in there.

ENUMERATION IS BY SITEMAP, AND ONLY BY SITEMAP. Board pagination silently lies: ?page=2 returns the
same thread ids as ?page=1, and the on-site search returns the same ids for pages 1-3. Every
sitemap URL carries a <lastmod>, so the corpus is date-enumerable -- which is the one thing needed.
The search is still useful for something else: asking for ONE exact KB or build reads post bodies,
which the sitemap cannot. Windows uses page 1 of it for that (`search_threads` below); it is never
used to page through a board.

DISCUSSIONS ONLY. `/blog/` paths are Microsoft writing about its own product; official announcements
are not user consensus and are excluded here at discovery rather than argued about later.
"""
from __future__ import annotations

import gzip
import re

from lib.post_dates import original_post_date_from_html
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from typing import Any

BASE = "https://techcommunity.microsoft.com"
SITEMAP_INDEX = f"{BASE}/sitemap.xml"
DEFAULT_SOURCE_TYPE = "microsoft_tech_community"
DEFAULT_SOURCE_NAME = "Microsoft Tech Community"
ENDPOINT_FAMILY = "techcommunity_sitemap"

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AUXSAYS-patch-evidence/1.0 (+https://auxsays.com)")
REQUEST_TIMEOUT = 45
MAX_BYTES = 12_000_000
_MIN_REQUEST_INTERVAL = 0.35
_last_request_at = 0.0

# The boards that actually carry PowerPoint discussions, chosen by MEASURED yield rather than by
# name. Walking all 621 sitemaps per run would cost hundreds of multi-megabyte fetches to reach the
# same handful of threads.  (sitemap basename, measured PowerPoint thread count)
# Ranked by ALL-TIME volume, but SELECTED on recent yield -- those are different orders, and using
# the first as a proxy for the second is what a measured-once list gets wrong. `sharepoint_general`
# and `onedriveforbusiness` are small archives that nonetheless carried the only two PowerPoint
# discussions in the most recent window, while three of the largest boards carried none.
# (sitemap basename, measured all-time PowerPoint discussions, measured recent ones)
POWERPOINT_BOARDS: tuple[tuple[str, int], ...] = (
    ("sitemap_microsoft-365.xml.gz", 272),
    ("sitemap_microsoft365insider.xml.gz", 112),
    ("sitemap_microsoftteams.xml.gz", 85),
    ("sitemap_sharepoint_general.xml.gz", 47),
    ("sitemap_microsoft365copilot.xml.gz", 39),
    ("sitemap_microsoft365apps.xml.gz", 27),
    ("sitemap_1_excelgeneral.xml.gz", 25),
    ("sitemap_onedriveforbusiness.xml.gz", 8),
    ("sitemap_microsoft-learn-for-educators.xml.gz", 1),
    ("sitemap_drivingadoption.xml.gz", 1),
)

POWERPOINT_URL_RE = re.compile(r"powerpoint|pptx|/ppt\b", re.I)
# Only user-authored threads. A blog post is the vendor talking about itself.
DISCUSSION_PATH_RE = re.compile(r"/(discussions|forum|t5)/", re.I)
_URL_BLOCK_RE = re.compile(r"<url>(.*?)</url>", re.S)
_LOC_RE = re.compile(r"<loc>([^<]+)</loc>")
_LASTMOD_RE = re.compile(r"<lastmod>(\d{4}-\d{2}-\d{2})")


class TechCommunityError(Exception):
    """Transport failure carrying a stable reason token for method health."""

    def __init__(self, reason: str, *, status: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.endpoint_family = ENDPOINT_FAMILY


def error_reason(exc: Exception) -> str:
    if isinstance(exc, TechCommunityError):
        return exc.reason
    if isinstance(exc, urllib.error.HTTPError):
        return f"http_{exc.code}_error"
    if isinstance(exc, urllib.error.URLError):
        return "network_unreachable"
    return type(exc).__name__


def _pace() -> None:
    global _last_request_at
    delta = time.monotonic() - _last_request_at
    if delta < _MIN_REQUEST_INTERVAL:
        time.sleep(_MIN_REQUEST_INTERVAL - delta)
    _last_request_at = time.monotonic()


def fetch(url: str) -> str:
    """Fetch and decode. The .gz sitemaps are sometimes served already decompressed, so the
    gzip magic number decides rather than the file extension."""
    _pace()
    # `Accept: application/xml,text/html` is not a header any browser sends for a discussion page,
    # and the first production run to actually hydrate threads from this host got HTTP 403 on all
    # 133 of them while the sitemaps under the SAME host returned 200. A conformant Accept plus an
    # Accept-Language is the ordinary-client request; it is not an attempt to defeat a challenge,
    # and if the refusal is by address rather than by header it will not change anything.
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            raw = response.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        if exc.code in (429, 503):
            raise TechCommunityError("rate_limited", status=exc.code) from exc
        raise TechCommunityError(f"http_{exc.code}_error", status=exc.code) from exc
    except urllib.error.URLError as exc:
        raise TechCommunityError("network_unreachable") from exc
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError as exc:
            raise TechCommunityError("sitemap_decompress_failed") from exc
    return raw.decode("utf-8", "replace")


def board_sitemap_url(basename: str) -> str:
    return f"{BASE}/{basename}"


def matching_threads(sitemap_xml: str, *, since: str, url_pattern: re.Pattern[str]) -> list[dict[str, str]]:
    """DISCUSSION urls from one board sitemap that match ``url_pattern``, inside the window.

    A thread with no <lastmod> is skipped rather than assumed recent: an undated entry would
    otherwise be hydrated on every run forever.

    ``url_pattern`` is the caller's SUBJECT filter and the only product-specific input. It is a
    parameter rather than a module constant because a second product now enumerates these same
    sitemaps for a different subject; the walk, the window and the discussions-only rule are
    identical for both and must not be forked.
    """
    rows: list[dict[str, str]] = []
    for block in _URL_BLOCK_RE.findall(sitemap_xml):
        loc = _LOC_RE.search(block)
        if not loc:
            continue
        url = loc.group(1).strip()
        if not url_pattern.search(url) or not DISCUSSION_PATH_RE.search(url):
            continue
        stamp = _LASTMOD_RE.search(block)
        if not stamp or stamp.group(1) < since:
            continue
        rows.append({"source_url": url, "date": stamp.group(1)})
    return rows


def powerpoint_threads(sitemap_xml: str, *, since: str) -> list[dict[str, str]]:
    """PowerPoint DISCUSSION urls from one board sitemap, filtered to the window."""
    return matching_threads(sitemap_xml, since=since, url_pattern=POWERPOINT_URL_RE)


def enumerate_sitemaps(basenames: Iterable[str], *, since: str, url_pattern: re.Pattern[str],
                       errors: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Every recent matching discussion across the named board sitemaps, de-duplicated by URL."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for basename in basenames:
        url = board_sitemap_url(basename)
        try:
            xml = fetch(url)
        except Exception as exc:  # noqa: BLE001 - recorded for method health
            errors.append({"source_url": url, "reason": error_reason(exc)})
            continue
        for row in matching_threads(xml, since=since, url_pattern=url_pattern):
            key = row["source_url"].rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            rows.append({**row, "board": basename})
    return rows


def enumerate_boards(*, since: str, errors: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Every recent PowerPoint discussion across the measured boards, de-duplicated by URL."""
    return enumerate_sitemaps([basename for basename, _yield in POWERPOINT_BOARDS],
                              since=since, url_pattern=POWERPOINT_URL_RE, errors=errors)


# --- on-site search by exact identity (Windows) ---------------------------------------------------
#
# WHAT THE SEARCH IS FOR. The sitemap walk can only choose threads by their URL, and a URL is the
# title. Most people do not put the KB in the title: measured on 2026-12-08, 28 of 1,109 Windows
# discussions active in a 45-day window had a KB or build in the slug, and 7 of the 8 new reports the
# search found named their update only in the opening post. The site's own search reads the post body.
#
# WHAT IT IS NOT. Page 1 only: the site returns the same ids for later pages (see the module docstring),
# and about nine results per query. The search is approximate: a query for one KB also returns threads
# about a neighbouring KB number. Both are fine for DISCOVERY because nothing found here is evidence:
# each hit is hydrated, its opening post is read, and the unchanged acceptance authority decides. A reply
# anchor on the result page is reduced to its thread, so a reply's text never becomes a candidate.
# `/search` is not disallowed by robots.txt (2026-12-08). The RSS path IS disallowed and is not used.
_SEARCH_HIT_RE = re.compile(
    r'href="(?P<path>/discussions/[A-Za-z0-9_-]+/[^"/?#\s]+/\d+)(?:/replies/\d+)?/?"')


def search_url(term: str) -> str:
    return f"{BASE}/search?q={urllib.parse.quote(str(term or '').strip())}"


def search_result_threads(page_html: str) -> list[str]:
    """Distinct discussion THREAD urls on one search result page, in page order. Blog posts, category
    pages and anything that is not /discussions/<board>/<slug>/<id> are not threads and are ignored."""
    urls: list[str] = []
    for match in _SEARCH_HIT_RE.finditer(page_html or ""):
        url = f"{BASE}{match.group('path')}"
        if url not in urls:
            urls.append(url)
    return urls


# PARSE HEALTH. A 200 that yields no thread link is either a genuinely empty result or a page this
# parser cannot read (a bot challenge, a template change). Without telling them apart, a broken parser
# reads as "nothing found" for ever. Measured on 12 real result pages (2026-12-08): every page with
# results states its count ("12 Results") just before the first link, and every empty one says "No
# results found". So no links plus a stated positive count, or no links and no empty-result notice,
# is a page we did not understand, and it is raised as one.
_SEARCH_COUNT_RE = re.compile(r"\b([1-9]\d*)\s+Results?\b")
_SEARCH_EMPTY_RE = re.compile(r"no\s+results\s+found", re.I)
UNPARSEABLE_SEARCH_PAGE = "unparseable_search_page"


def search_page_threads(page_html: str) -> list[str]:
    """The thread urls on one search page; raises when the page is not a result page we can read."""
    urls = search_result_threads(page_html)
    if not urls and (_SEARCH_COUNT_RE.search(page_html or "")
                     or not _SEARCH_EMPTY_RE.search(page_html or "")):
        raise TechCommunityError(UNPARSEABLE_SEARCH_PAGE)
    return urls


def search_threads(term: str) -> list[str]:
    """One search request for one exact identity term (a KB or an OS build)."""
    return search_page_threads(fetch(search_url(term)))


def thread_candidate(url: str, *, date: str, page_html: str, source_type: str,
                     source_name: str) -> dict[str, Any] | None:
    """One thread page -> one candidate built from the OPENING POST only.

    The JSON-LD QAPage carries the whole thread including every reply. Only `mainEntity` is read:
    replies belong to other people, and folding them in would let another participant's build
    become this reporter's patch identity.
    """
    import json  # noqa: PLC0415

    title = ""
    body = ""
    for match in re.finditer(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', page_html, re.S):
        try:
            data = json.loads(match.group(1))
        except ValueError:
            continue
        for node in (data if isinstance(data, list) else [data]):
            if not isinstance(node, dict) or node.get("@type") != "QAPage":
                continue
            main = node.get("mainEntity") or {}
            if isinstance(main, dict):
                title = str(main.get("name") or "").strip()
                body = re.sub(r"<[^>]+>", " ", str(main.get("text") or ""))
                body = " ".join(body.split())
        if title or body:
            break
    if not title:
        meta = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', page_html)
        title = meta.group(1).strip() if meta else ""
    # NO OPENING POST, NO CANDIDATE. A title is a headline, not a report. Measured: 7 of 132
    # Windows threads serve only a BreadcrumbList JSON-LD -- no QAPage, no mainEntity -- so this
    # function fell through to the og:title meta and returned a candidate whose entire report_text
    # was the browser tab title, "... | Microsoft Community Hub". One of them reached production and
    # was counted for build 26200.8655 on the strength of the words "hang" and "bugcheck" in that
    # title, while the title's actual claim is "(Z790, 26200.8655 clean)" -- the reporter naming
    # that build as the one WITHOUT the defect. With no body there is nothing for any downstream
    # role or contrast rule to read, so the only safe reading of a body-less thread is that it is
    # not a report. The other 6 were refused by the authority anyway, so this costs no yield.
    if not body:
        return None
    return {
        "source_type": source_type,
        "source_name": source_name,
        "source_url": url.rstrip("/"),
        "parent_title": title,
        "report_title": title,
        "report_text": " ".join(x for x in (title, body) if x)[:6000],
        "source_date": date,
        # When the question was WRITTEN. The listing date moves with the newest reply, and the
        # page also carries a dateCreated per answer, so both are the wrong thing to place a
        # release window on. See lib/post_dates.
        "original_post_date": original_post_date_from_html(page_html) or date,
    }
