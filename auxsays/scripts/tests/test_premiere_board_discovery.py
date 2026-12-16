#!/usr/bin/env python3
"""Premiere Pro official ingestion discovers vendor release posts on Adobe's announcements board.

THE GAP
-------
The official Premiere lane tries Adobe HelpX (refusing CI with HTTP 403 since 2026-09-08) and then a
PINNED Adobe Community announcement of ONE release (26.2.2). The site therefore had two Premiere
records, 26.2 and 26.2.2, while Adobe's own posts for 26.3 (June 2026), 26.5 (September 2026) and
27.0 (November 2026) sat on the same announcements board the pin lives on.

WHAT IS PINNED HERE
-------------------
L. Listing: page 1 of the board (bare URL, no query string) yields its topic links in every form the
   page carries them; only release-SHAPED slugs are hydrated; the feature posts and notices that
   share the board are not.
T. Gates on the HYDRATED topic: board, category, vendor content type, vendor author role, an anchored
   release title, the version floor, and a date from firstPost.creationDate as a UTC day (offset
   honoured) -- never lastPost, never "now".
F. The adapter, offline: the frozen board + getTopics replay produces 27.0, 26.5, 26.3 (and 26.2)
   with the dates the topic data states; the pinned 26.2.2 record is unchanged; two requests per
   run; failures and the owner's off switch fail soft and are reported.
W. End to end through patch_ingest.run_source on a temp copy of the real Premiere records: the new
   versions are CREATED, existing records are never duplicated, refreshed or re-dated by discovery,
   and the run result says `partial` (never `success`) beside a primary failure.
R. The acquisition-method registry describes the discovery stage.

FIXTURES (tests/fixtures/premiere_board_discovery/)
--------------------------------------------------
Trimmed from responses captured logged-out with the lane's own User-Agent on 2026-12-16:
- board727_page1.html: https://community.adobe.com/announcements-727 (no params, HTTP 200, 1.5 MB),
  cut to the 25 topic blocks (block div, title anchor and title, one reply link) and the embedded
  CategoryTopicList props (identity fields only). No author identity is kept.
- get_topics.json: /search/getTopics records for 1557825 (26.2), 1560755 (26.2.2), 1628369 (26.3),
  1639157 (a v27.0 system-requirements notice), 1641187 (26.5) and 1655028 (27.0); author reduced
  to role fields, opening-post content cut to 700 characters. 1552341 (26.0) was never captured
  through getTopics, so this replay does NOT assert 26.0's date: it shows 26.0 as listed but not
  hydrated (the source reads `partial`), and the first CI run fills it.

Run standalone. Deterministic and offline: every socket connect and DNS lookup is REFUSED by this
file itself (not by a recorder that could fall back to the network). Writes only to temp dirs.
"""
from __future__ import annotations

import socket

_REFUSED: list[str] = []


def _refuse(*args, **_kwargs):
    _REFUSED.append(repr(args[:2]))
    raise OSError("offline test: network refused")


socket.socket.connect = _refuse  # type: ignore[assignment]
socket.socket.connect_ex = _refuse  # type: ignore[assignment]
socket.getaddrinfo = _refuse  # type: ignore[assignment]
socket.gethostbyname = _refuse  # type: ignore[assignment]
socket.create_connection = _refuse  # type: ignore[assignment]

import copy  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import traceback  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import yaml  # noqa: E402

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import patch_ingest  # noqa: E402
import source_health_snapshot as shs  # noqa: E402
from adapters import adobe_release_notes as adobe  # noqa: E402
from lib import acquisition_methods as am  # noqa: E402
from lib import http as aux_http  # noqa: E402
from lib import ingest_health as H  # noqa: E402
from lib import source_off_switch as switch  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        msg = f"  FAIL  {label}"
        if detail:
            msg += f"\n        {detail}"
        print(msg)
        _ERRORS.append(label)


FIXTURES = _SCRIPTS / "tests" / "fixtures" / "premiere_board_discovery"
BOARD_HTML = (FIXTURES / "board727_page1.html").read_text(encoding="utf-8")
TOPICS = json.loads((FIXTURES / "get_topics.json").read_text(encoding="utf-8"))
TOPICS_BY_ID = {str(t["id"]): t for t in TOPICS}
GENERATED = _REPO / "auxsays" / "updates" / "generated"
RECORD_262 = GENERATED / "2026-04-30-premiere-pro-26-2.md"
RECORD_2622 = GENERATED / "2026-05-01-premiere-pro-26-2-2.md"

HELPX_URL = "https://helpx.adobe.com/premiere/desktop/whats-new/release-notes.html"
PIN_URL = "https://community.adobe.com/announcements-727/what-s-new-in-adobe-premiere-26-2-2-may-2026-1560755"
BOARD_URL = "https://community.adobe.com/announcements-727"
TOPICS_PREFIX = "https://community.adobe.com/search/getTopics?"
PRODUCTION_RECORD_ID = "adobe:adobe-premiere-pro:26.2.2:c176cc33bba85978"
HELPX_403 = ("HTTP 403 while fetching official Adobe source — <HTML><HEAD>\n<TITLE>Access Denied"
             "</TITLE>\n</HEAD><BODY>\n<H1>Access Denied</H1>")
# The pinned announcement's shape (see test_premiere_source_truth.py): the release in the <title>.
PIN_HTML = ("<html><head><title>What&#039;s New in Adobe Premiere 26.2.2 – May 2026 | Community</title>"
            "</head><body><div class=\"post\">We've just released Premiere 26.2.2. This update fixes a "
            "critical issue that impacted general stability. Like Reply Subscribe</div></body></html>")
HELPX_OK_HTML = "<html><body><h2>May 2026 (version 26.2.2)</h2><p>Fixed a hang.</p></body></html>"
# HelpX answering with a release heading the parser cannot date: an extraction break, not a quiet page.
HELPX_UNDATED_HTML = "<html><body><h2>Premiere version 26.9</h2><p>Fixed a hang.</p></body></html>"

RELEASE_IDS = {"1655028", "1641187", "1552341", "1628369", "1557825"}
# Board page-1 posts that are NOT release posts: notices, feature tours, tips, beta and plan posts.
NEGATIVE_IDS = {"1639157", "1634125", "1642563", "1642596", "1655030", "1655031", "1655032", "1655033",
                "1655034", "1655036", "1658599", "1629317", "1632995", "1654582"}


def premiere_source() -> dict:
    sources = yaml.safe_load((_REPO / "auxsays" / "_data" / "patch_ingestion_sources.yml").read_text(encoding="utf-8"))
    return copy.deepcopy(next(s for s in sources if s.get("product_id") == "adobe-premiere-pro"))


class _Result:
    def __init__(self, url: str, text: str) -> None:
        self.url = url
        self.final_url = url
        self.text = text


class Transport:
    """A frozen stand-in for adobe_release_notes.fetch_text. It never reaches the network: an
    unexpected URL raises, and the socket layer is refused besides."""

    def __init__(self, *, board: str | None = BOARD_HTML, topics: list | str | None = None,
                 helpx: str | None = None, pin: str | None = PIN_HTML) -> None:
        self.board = board
        self.topics = TOPICS if topics is None else topics
        self.helpx = helpx
        self.pin = pin
        self.calls: list[dict] = []

    def __call__(self, url, **kw):
        self.calls.append({"url": url, **kw})
        if url == HELPX_URL:
            if self.helpx is None:
                raise RuntimeError(HELPX_403)
            return _Result(url, self.helpx)
        if url == PIN_URL:
            if self.pin is None:
                raise RuntimeError("HTTP 403 while fetching official Adobe source")
            return _Result(url, self.pin)
        if url == BOARD_URL:
            if self.board is None:
                raise RuntimeError("Network failure while fetching community.adobe.com")
            return _Result(url, self.board)
        if url.startswith(TOPICS_PREFIX):
            if isinstance(self.topics, str):
                return _Result(url, self.topics)
            wanted = [part.split("=", 1)[1] for part in url.split("?", 1)[1].split("&")]
            return _Result(url, json.dumps([t for t in self.topics if str(t.get("id")) in wanted]))
        raise RuntimeError(f"unexpected URL in an offline test: {url}")

    def discovery_calls(self) -> list[dict]:
        return [c for c in self.calls if c["url"] == BOARD_URL or c["url"].startswith(TOPICS_PREFIX)]


def run_fetch(transport: Transport, source: dict | None = None):
    original = adobe.fetch_text
    adobe.fetch_text = transport
    try:
        probe: dict = {}
        records = adobe.fetch(source or premiere_source(), limit=200, probe=probe)
        return records, probe
    finally:
        adobe.fetch_text = original


def by_version(records):
    return {r["version"]: r for r in records}


# ---------------------------------------------------------------------------------------------------
def section_n_network() -> None:
    print("\n[N] this suite refuses the network itself")
    before = len(_REFUSED)
    try:
        socket.create_connection(("community.adobe.com", 443), timeout=1)
        reached = True
    except OSError:
        reached = False
    check("N1 a socket connection attempt is refused in-process", not reached and len(_REFUSED) == before + 1)
    try:
        aux_http.fetch_text(BOARD_URL, timeout=1)
        fetched = True
    except Exception:  # noqa: BLE001
        fetched = False
    check("N2 the real lib.http fetch of the board cannot leave this process", not fetched)


def section_l_listing() -> None:
    print("\n[L] page 1 of the board: topic links, release-shaped slugs, negative controls")
    links = adobe.board_topic_links(BOARD_HTML, BOARD_URL)
    ids = [link["topic_id"] for link in links]
    check("L1 the frozen board page lists 25 distinct topics", len(ids) == 25 and len(set(ids)) == 25, str(ids))
    check("L2 every listed URL is canonical: https, the board path, slug-id",
          all(link["url"] == f"{BOARD_URL}/{link['slug']}-{link['topic_id']}" for link in links))
    escaped = adobe.board_topic_links(
        '{"destination":"https:\\/\\/community.adobe.com\\/announcements-727\\/welcome-to-adobe-premiere-27-0-1655028"}',
        BOARD_URL)
    relative = adobe.board_topic_links('<a href="/announcements-727/welcome-to-adobe-premiere-27-0-1655028?postid=7#post7">',
                                       BOARD_URL)
    check("L3 the JSON-escaped and the relative reply-link forms reduce to the same canonical topic",
          escaped == relative == [{"topic_id": "1655028", "slug": "welcome-to-adobe-premiere-27-0",
                                   "url": f"{BOARD_URL}/welcome-to-adobe-premiere-27-0-1655028"}], str((escaped, relative)))
    check("L4 the pagination link (index2.html) and the board link itself are not topics",
          adobe.board_topic_links(f'<a href="{BOARD_URL}/index2.html">2</a><a href="{BOARD_URL}">b</a>', BOARD_URL) == [])
    check("L5 another board's topics are not this board's",
          adobe.board_topic_links('<a href="https://community.adobe.com/bug-reports-728/crash-1650000">', BOARD_URL) == [])
    shaped = {link["topic_id"] for link in links if adobe.slug_is_release_shaped(link["slug"])}
    check("L6 exactly the five release posts on page 1 are release-shaped (26.0, 26.2, 26.3, 26.5, 27.0)",
          shaped == RELEASE_IDS, str(sorted(shaped)))
    listed_negatives = NEGATIVE_IDS & set(ids)
    check("L7 every named negative control is on the frozen page 1 (so L8 is not vacuous)",
          listed_negatives == NEGATIVE_IDS, str(sorted(NEGATIVE_IDS - set(ids))))
    check("L8 no feature post, notice or tips post is release-shaped",
          not (shaped & NEGATIVE_IDS), str(sorted(shaped & NEGATIVE_IDS)))
    check("L9 the 26.2.2 slug is release-shaped (it is reachable through the pin, not page 1)",
          adobe.slug_is_release_shaped("what-s-new-in-adobe-premiere-26-2-2-may-2026")
          and "1560755" not in ids)
    tails = ["welcome-to-adobe-premiere-27-0-known-issues", "what-s-new-in-adobe-premiere-26-3-june-2026-known-issues"]
    check("L10 the slug prefilter is anchored at its end: a release slug with a trailing tail is not release-shaped",
          not any(adobe.slug_is_release_shaped(s) for s in tails)
          and adobe.slug_is_release_shaped("welcome-to-adobe-premiere-27-0"),
          str([s for s in tails if adobe.slug_is_release_shaped(s)]))


def section_t_gates() -> None:
    print("\n[T] gates on the hydrated topic")
    cfg = premiere_source()["ingestion"]["board_discovery"]
    titles = {
        "Welcome to Adobe Premiere 27.0!": "27.0",
        "Welcome to Premiere 26.2!": "26.2",
        "What's New in Adobe Premiere 26.3 - June 2026": "26.3",
        "What's New in Adobe Premiere 26.5 - September 2026": "26.5",
        "What’s New in Adobe Premiere 26.2.2 – May 2026": "26.2.2",
        "What&#039;s New in Adobe Premiere 26.4 — August 2026": "26.4",
    }
    got = {t: adobe.release_title_version(t) for t in titles}
    check("T1 anchored release titles name their version (hyphen, en and em dash; both apostrophes)",
          got == titles, str(got))
    negatives = [
        TOPICS_BY_ID["1639157"]["title"],
        "New in Adobe Premiere 27.0: Meet Color Mode",
        "5 Tips for Better Audio with Enhance Audio in Premiere 27.0",
        "Camera & Format Updates in Adobe Premiere 26.5",
        "Why ProRes RAW media may look different in Premiere v26.5 - and how to change it",
        "Find Effects Faster with the Updated Effects Panel in Adobe Premiere 27.0",
        "What's New in Adobe Premiere 26.3",
        "Welcome to Adobe Premiere 27.0! Known issues",
        "What's New in Adobe Premiere 26.3 - June 2026 Known Issues",
        "Re: Welcome to Adobe Premiere 27.0!",
    ]
    bad = [t for t in negatives if adobe.release_title_version(t)]
    check("T2 notices, feature and tips posts, a dateless what's-new and a reply title name no release",
          not bad, str(bad))
    check("T3 the real v27.0 system-requirements notice is refused on its HYDRATED title "
          "(on the board, a product update, vendor-authored)",
          adobe.topic_release(TOPICS_BY_ID["1639157"], cfg) == ("", "", "title_not_a_release"),
          str(adobe.topic_release(TOPICS_BY_ID["1639157"], cfg)))

    t27 = TOPICS_BY_ID["1655028"]
    user = copy.deepcopy(t27)
    user["firstPost"]["author"] = {"userTitle": "Participant", "rank": {"name": "Participant"}}
    expert = copy.deepcopy(t27)
    expert["firstPost"]["author"] = {"userTitle": "Community Expert", "rank": {"name": "Community Expert"}}
    check("T4 a release-titled post by a user (Participant, Community Expert) is not a vendor release",
          adobe.topic_release(user, cfg)[2] == "not_vendor_authored"
          and adobe.topic_release(expert, cfg)[2] == "not_vendor_authored")
    question = dict(copy.deepcopy(t27), contentType="question")
    check("T5 a question is never a release post, whatever its title",
          adobe.topic_release(question, cfg)[2] == "content_type_not_allowed")
    other_board = copy.deepcopy(t27)
    other_board["forum"]["id"] = 728
    other_cat = copy.deepcopy(t27)
    other_cat["category"]["categoryId"] = 526
    check("T6 a topic on another board or in another product's category is refused",
          adobe.topic_release(other_board, cfg)[2] == "not_on_board"
          and adobe.topic_release(other_cat, cfg)[2] == "not_in_category")
    old = dict(copy.deepcopy(t27), title="Welcome to Adobe Premiere 25.5!")
    check("T7 a vendor release post below the 26.0 floor is not created", adobe.topic_release(old, cfg)[2] == "below_version_floor")
    check("T8 the configured floor is 26.0", cfg.get("version_floor") == "26.0", str(cfg.get("version_floor")))

    days = {
        "2026-06-18T01:39:06+0200": "2026-06-17T00:00:00Z",
        "2026-06-18T01:39:06+02:00": "2026-06-17T00:00:00Z",
        "2026-09-10T00:13:05+0000": "2026-09-10T00:00:00Z",
        "2026-11-10T00:09:39Z": "2026-11-10T00:00:00Z",
        "2026-05-08T02:39:10+0200": "2026-05-08T00:00:00Z",
        "": "", "June 2026": "", "2026-06-18": "", "2026-13-40T00:00:00+0000": "",
    }
    got_days = {k: adobe.creation_day_utc(k) for k in days}
    check("T9 creationDate becomes its UTC day: the offset is honoured, never sliced off; garbage is ''",
          got_days == days, str({k: v for k, v in got_days.items() if days[k] != v}))
    check("T10 26.3's real creationDate (01:39 +02:00 on the 18th) is 2026-06-17 in UTC",
          adobe.topic_release(TOPICS_BY_ID["1628369"], cfg) == ("26.3", "2026-06-17T00:00:00Z", ""),
          str(adobe.topic_release(TOPICS_BY_ID["1628369"], cfg)))
    check("T11 27.0's date is its firstPost.creationDate, not its lastPost (2026-12-11 in the frozen data)",
          adobe.topic_release(t27, cfg)[1] == "2026-11-10T00:00:00Z"
          and str(t27["lastPost"]["creationDate"]).startswith("2026-12-11"))
    undated = copy.deepcopy(t27)
    undated["firstPost"]["creationDate"] = ""
    undated["lastPost"]["creationDate"] = "2026-12-11T22:46:07+0000"
    check("T12 an undated release post is reported 'undated', never dated from lastPost or today",
          adobe.topic_release(undated, cfg) == ("27.0", "", "undated"), str(adobe.topic_release(undated, cfg)))
    article = dict(copy.deepcopy(t27), contentType="article", title="Welcome to Adobe Premiere 26.0!")
    check("T13 the 26.0 post's platform type (article) is a vendor post type, with the same title and role gates",
          adobe.topic_release(article, cfg)[:1] == ("26.0",) and adobe.topic_release(article, cfg)[2] == "")


def section_f_adapter() -> None:
    print("\n[F] the adapter on the frozen board + getTopics replay (HelpX refused, the pin answers)")
    transport = Transport()
    records, probe = run_fetch(transport)
    versions = [r["version"] for r in records]
    check("F1 records: the pinned 26.2.2, then 27.0, 26.5, 26.3 and 26.2 newest first; no feature post",
          versions == ["26.2.2", "27.0", "26.5", "26.3", "26.2"], str(versions))
    recs = by_version(records)
    dates = {v: recs[v]["published_at"] for v in ("27.0", "26.5", "26.3", "26.2") if v in recs}
    check("F2 dates come from each topic's creationDate as a UTC day: 27.0 11-10, 26.5 09-10, 26.3 06-17, 26.2 04-16",
          dates == {"27.0": "2026-11-10T00:00:00Z", "26.5": "2026-09-10T00:00:00Z",
                    "26.3": "2026-06-17T00:00:00Z", "26.2": "2026-04-16T00:00:00Z"}, str(dates))
    expected_urls = {
        "27.0": f"{BOARD_URL}/welcome-to-adobe-premiere-27-0-1655028",
        "26.5": f"{BOARD_URL}/what-s-new-in-adobe-premiere-26-5-september-2026-1641187",
        "26.3": f"{BOARD_URL}/what-s-new-in-adobe-premiere-26-3-june-2026-1628369",
    }
    own = all(recs.get(v, {}).get("source_url") == url
              and [s["url"] for s in recs[v]["official_sources"] if s["source_type"] == "community_official_post"] == [url]
              for v, url in expected_urls.items())
    check("F3 each discovered record cites its OWN topic as source and announcement, never another release's",
          own, str({v: recs.get(v, {}).get("source_url") for v in expected_urls}))
    pin = recs.get("26.2.2") or {}
    check("F4 the pinned 26.2.2 record is unchanged: production record id and its 'May 2026' title date",
          pin.get("record_id") == PRODUCTION_RECORD_ID and pin.get("published_at") == "2026-05-01T00:00:00Z"
          and not pin.get("_create_only"), str((pin.get("record_id"), pin.get("published_at"))))
    check("F5 discovered records are marked create-only; the pinned one is not",
          all(recs[v].get("_create_only") is True for v in ("27.0", "26.5", "26.3", "26.2")))
    calls = transport.discovery_calls()
    urls = [c["url"] for c in calls]
    check("F6 discovery makes two requests: the bare board URL, then one getTopics", len(calls) == 2
          and urls[0] == BOARD_URL and urls[1].startswith(TOPICS_PREFIX) and probe["discovery"]["requests"] == 2, str(urls))
    check("F7 nothing requested carries a robots-disallowed parameter (sort=, userid, postid, search?q=)",
          not any(token in u for u in urls for token in ("sort=", "userid", "postid", "search?q=", "search_type=tag")))
    asked = sorted(part.split("=", 1)[1] for part in urls[1].split("?", 1)[1].split("&")) if len(urls) > 1 else []
    check("F8 getTopics is asked only for the release-shaped topics", set(asked) == RELEASE_IDS, str(asked))
    check("F9 the listing gets its own byte cap (the 500 KB source cap would cut the 1.5 MB page short)",
          calls[0].get("max_bytes", 0) >= 2_000_000 and calls[0].get("redirect_hosts") == frozenset({"community.adobe.com"}),
          str({k: calls[0].get(k) for k in ("max_bytes", "redirect_hosts")}))
    check("F10 the HelpX refusal is still reported as the primary's error", "HTTP 403" in str(probe.get("primary_source_error")))
    check("F11 26.0 was listed but never captured through getTopics: reported, not invented, not dropped silently",
          "1552341" in str(probe.get("discovery_error")) and "26.0" not in recs, str(probe.get("discovery_error")))
    leaked = [v for v, r in recs.items()
              if any(token in json.dumps(r) for token in ('"author"', "members/", '"userId"', '"firstPost"'))]
    extra_author_fields = sorted({k for t in TOPICS for k in ((t.get("firstPost") or {}).get("author") or {})}
                                 - {"userTitle", "rank"})
    check("F12 no record carries an author's identity, and the fixture keeps only the author's role fields",
          not leaked and not extra_author_fields, str((leaked, extra_author_fields)))

    # 26.0 hydrated (synthetic copy of the 27.0 record with 26.0's identity): created with its own date.
    t26 = copy.deepcopy(TOPICS_BY_ID["1655028"])
    t26.update(id=1552341, contentType="article", title="Welcome to Adobe Premiere 26.0!",
               url=f"{BOARD_URL}/welcome-to-adobe-premiere-26-0-1552341")
    t26["firstPost"]["creationDate"] = "2026-03-04T01:00:20+0000"
    full, full_probe = run_fetch(Transport(topics=TOPICS + [t26]))
    check("F13 with every listed release hydrated: 26.0 is created too and discovery reports no error",
          [r["version"] for r in full] == ["26.2.2", "27.0", "26.5", "26.3", "26.2", "26.0"]
          and full_probe.get("discovery_error") == "", str(([r["version"] for r in full], full_probe.get("discovery_error"))))

    no_board = premiere_source()
    no_board["ingestion"].pop("board_discovery")
    plain = Transport()
    plain_records, plain_probe = run_fetch(plain, no_board)
    check("F14 a source without board_discovery makes no discovery request and reports no discovery field",
          [r["version"] for r in plain_records] == ["26.2.2"] and not plain.discovery_calls()
          and "discovery_error" not in plain_probe)

    down, down_probe = run_fetch(Transport(board=None))
    check("F15 a failed board listing fails soft: the pinned record stands, the failure is reported",
          [r["version"] for r in down] == ["26.2.2"]
          and str(down_probe.get("discovery_error")).startswith("board_listing_failed"), str(down_probe.get("discovery_error")))
    empty, empty_probe = run_fetch(Transport(board="<html><body>Maintenance</body></html>"))
    check("F16 a board page with no topic links is a changed page, reported, not a quiet board",
          [r["version"] for r in empty] == ["26.2.2"]
          and str(empty_probe.get("discovery_error")).startswith("board_listing_shape_unrecognised"))
    cut, cut_probe = run_fetch(Transport(topics=json.dumps(TOPICS)[:5000]))
    check("F17 a truncated or non-JSON getTopics answer is reported; the pinned record stands",
          [r["version"] for r in cut] == ["26.2.2"]
          and str(cut_probe.get("discovery_error")).startswith("get_topics_not_json"))

    os.environ[switch.SWITCH_ENV[switch.ADOBE_COMMUNITY]] = "true"
    try:
        off = Transport(helpx=HELPX_OK_HTML)
        off_records, off_probe = run_fetch(off)
    finally:
        os.environ.pop(switch.SWITCH_ENV[switch.ADOBE_COMMUNITY], None)
    check("F18 the owner's Adobe Community switch: no board or getTopics request is made at all",
          not off.discovery_calls(), str(off.discovery_calls()))
    check("F19 ...the source says why (switched off) and the primary's record stands",
          off_probe.get("discovery_error") == f"{switch.OFF_REASON}:{switch.ADOBE_COMMUNITY}"
          and [r["version"] for r in off_records] == ["26.2.2"], str(off_probe.get("discovery_error")))
    guard = switch.install_transport_guard({switch.ADOBE_COMMUNITY})
    try:
        try:
            aux_http.fetch_text(BOARD_URL, timeout=1)
            refused = False
        except Exception as exc:  # noqa: BLE001
            refused = switch.OFF_REASON in str(exc)
    finally:
        switch.uninstall_transport_guard(guard)
    check("F20 and the run's transport guard refuses the board URL itself before any connection", refused)

    dead, dead_probe = run_fetch(Transport(pin=None))
    check("F21 HelpX refused AND the pin refused: discovery still produces the releases it can establish",
          [r["version"] for r in dead] == ["27.0", "26.5", "26.3", "26.2"] and "403" in str(dead_probe.get("primary_source_error")),
          str([r["version"] for r in dead]))
    try:
        run_fetch(Transport(pin=None, board=None))
        raised = False
    except RuntimeError:
        raised = True
    check("F22 nothing answered at all: the chain's error is raised, as before", raised)

    listed_2622 = BOARD_HTML.replace("</main>", f'<a href="{PIN_URL}">26.2.2</a></main>')
    again, again_probe = run_fetch(Transport(board=listed_2622))
    check("F23 a listed 26.2.2 post is not produced twice: the pinned record keeps its identity and date",
          [r["version"] for r in again].count("26.2.2") == 1
          and by_version(again)["26.2.2"]["record_id"] == PRODUCTION_RECORD_ID
          and again_probe["discovery"].get("excluded", {}).get("version_already_produced") == 1,
          str(again_probe.get("discovery")))

    capped_source = premiere_source()
    capped_source["ingestion"]["board_discovery"]["max_release_topics"] = 2
    capped = Transport()
    _capped_records, capped_probe = run_fetch(capped, capped_source)
    capped_calls = [c["url"] for c in capped.discovery_calls()]
    capped_ids = capped_calls[1].split("?", 1)[1].split("&") if len(capped_calls) > 1 else []
    check("F24 max_release_topics caps the getTopics ids; the overflow is counted, not silently dropped",
          len(capped_ids) == 2 and capped_probe["discovery"].get("release_shaped_beyond_cap") == 3,
          str((capped_ids, capped_probe.get("discovery"))))

    hidden, hidden_probe = run_fetch(Transport(helpx=HELPX_UNDATED_HTML))
    check("F25 HelpX answers but its parser matches nothing: discovery's records do not hide it -- the "
          "mismatch is kept and reported as the primary's error",
          [r["version"] for r in hidden] == ["27.0", "26.5", "26.3", "26.2"]
          and hidden_probe.get("extraction_mismatch") is True
          and "extraction mismatch" in str(hidden_probe.get("primary_source_error")),
          str((hidden_probe.get("extraction_mismatch"), hidden_probe.get("primary_source_error"))))


# ---------------------------------------------------------------------------------------------------
def _seed(td: Path) -> Path:
    out = td / "generated"
    out.mkdir(parents=True)
    shutil.copy2(RECORD_262, out / RECORD_262.name)
    shutil.copy2(RECORD_2622, out / RECORD_2622.name)
    return out


def _run(out: Path, state: dict, transport: Transport, *, write: bool = True, source: dict | None = None) -> dict:
    original = adobe.fetch_text
    adobe.fetch_text = transport
    try:
        args = SimpleNamespace(limit=2, output=out, overwrite_existing=False, updates_dir=out.parent)
        return patch_ingest.run_source(source or premiere_source(), args, state, write=write)
    finally:
        adobe.fetch_text = original


def _front(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---", 2)[1]) or {}


def _premiere_files(out: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(out.glob("*.md")):
        front = _front(path)
        if front.get("product_id") == "adobe-premiere-pro":
            found.setdefault(str(front.get("update_version")), []).append(path.name)
    return found


def section_w_end_to_end() -> None:
    print("\n[W] end to end through patch_ingest.run_source on a copy of the real Premiere records")
    check("W0 the two real Premiere records exist to seed from", RECORD_262.is_file() and RECORD_2622.is_file())
    with tempfile.TemporaryDirectory() as tmp:
        out = _seed(Path(tmp))
        before = _premiere_files(out)
        bytes_262 = (out / RECORD_262.name).read_bytes()
        front_2622 = _front(out / RECORD_2622.name)
        state = {"sources": {"adobe-premiere-pro": {"seen": [PRODUCTION_RECORD_ID]}}}

        dry_state = copy.deepcopy(state)
        dry = _run(out, dry_state, Transport(), write=False)
        check("W1 a dry run would create exactly 27.0, 26.5 and 26.3 and writes nothing",
              len(dry.get("would_create") or []) == 3 and _premiere_files(out) == before
              and dry_state == state, str(dry.get("would_create")))

        result = _run(out, state, Transport())
        after = _premiere_files(out)
        created = sorted(Path(p).name for p in result.get("written") or [])
        check("W2 Premiere records 2 -> 5: 26.3, 26.5 and 27.0 created, named by their UTC post day",
              created == ["2026-06-17-premiere-pro-26-3.md", "2026-09-10-premiere-pro-26-5.md",
                          "2026-11-10-premiere-pro-27-0.md"]
              and sorted(after) == ["26.2", "26.2.2", "26.3", "26.5", "27.0"], str((created, after)))
        check("W3 no version has two records", all(len(v) == 1 for v in after.values()), str(after))
        check("W4 26.2 was listed and established but is SKIPPED as already recorded: bytes unchanged",
              (out / RECORD_262.name).read_bytes() == bytes_262
              and any(s.get("reason") == "discovered-version-already-recorded" for s in result.get("skipped") or []),
              str(result.get("skipped")))
        front_after = _front(out / RECORD_2622.name)
        check("W5 26.2.2 keeps its file name and its publication date (the pin refreshed it, nothing re-dated it)",
              after.get("26.2.2") == [RECORD_2622.name]
              and front_after.get("update_published_at") == front_2622.get("update_published_at")
              and [(r.get("record_id"), r.get("action")) for r in result.get("refreshed") or []]
              == [(PRODUCTION_RECORD_ID, "freshness-updated")],
              str((after.get("26.2.2"), front_after.get("update_published_at"), result.get("refreshed"))))
        f27 = _front(out / "2026-11-10-premiere-pro-27-0.md")
        check("W6 the 27.0 record: version 27.0, published 2026-11-10, sourced to its own announcement",
              str(f27.get("update_version")) == "27.0" and str(f27.get("update_published_at")).startswith("2026-11-10")
              and f27.get("update_source_url") == f"{BOARD_URL}/welcome-to-adobe-premiere-27-0-1655028",
              str({k: f27.get(k) for k in ("update_version", "update_published_at", "update_source_url")}))
        check("W7 the run result says partial (HelpX refused, 26.0 not hydrated), never success",
              result.get("status") == "partial" and "HTTP 403" in str(result.get("primary_source_error"))
              and "1552341" in str(result.get("discovery_error")), str(result.get("status")))
        bucket = state["sources"]["adobe-premiere-pro"]
        check("W8 the stored bucket is partial and keeps the discovery error",
              bucket.get("status") == "partial" and "1552341" in str(bucket.get("discovery_error")), str(bucket.get("status")))
        check("W9 the record limit lets one run create every new version (no deferral)",
              result.get("deferred_count") == 0 and result.get("record_limit") == 6, str(result.get("record_limit")))

        snapshot = {p: (out / p).read_bytes() for p in sorted(x.name for x in out.glob("*.md"))}
        second = _run(out, state, Transport())
        check("W10 a second run creates nothing and leaves every discovered record byte-identical (create-only)",
              not second.get("written")
              and all((out / p).read_bytes() == snapshot[p] for p in snapshot if p != RECORD_2622.name)
              and sum(1 for s in second.get("skipped") or [] if s.get("reason") == "discovered-version-already-recorded") == 4,
              str(second.get("skipped")))

    # Re-date guard: the pin is down, so 26.2.2 reaches the writer ONLY through discovery, carrying its post's
    # creationDate (2026-05-08). The stored record says 2026-05-01 and must keep saying it.
    with tempfile.TemporaryDirectory() as tmp:
        out = _seed(Path(tmp))
        bytes_2622 = (out / RECORD_2622.name).read_bytes()
        listed_2622 = BOARD_HTML.replace("</main>", f'<a href="{PIN_URL}">26.2.2</a></main>')
        state = {"sources": {"adobe-premiere-pro": {"seen": [PRODUCTION_RECORD_ID]}}}
        res = _run(out, state, Transport(board=listed_2622, pin=None))
        files = _premiere_files(out)
        check("W11 a discovered 26.2.2 (post created 2026-05-08) never re-dates or renames the stored 26.2.2",
              files.get("26.2.2") == [RECORD_2622.name] and (out / RECORD_2622.name).read_bytes() == bytes_2622,
              str((files.get("26.2.2"), res.get("skipped"))))

    # Defect (c): a primary refusal with an otherwise clean run used to read "success".
    t26 = copy.deepcopy(TOPICS_BY_ID["1655028"])
    t26.update(id=1552341, contentType="article", title="Welcome to Adobe Premiere 26.0!",
               url=f"{BOARD_URL}/welcome-to-adobe-premiere-26-0-1552341")
    t26["firstPost"]["creationDate"] = "2026-03-04T01:00:20+0000"
    with tempfile.TemporaryDirectory() as tmp:
        out = _seed(Path(tmp))
        state: dict = {}
        res = _run(out, state, Transport(topics=TOPICS + [t26]))
        check("W12 HelpX refused, discovery clean: the per-product result says partial, like the health row",
              res.get("discovery_error") == "" and res.get("status") == "partial"
              and state["sources"]["adobe-premiere-pro"]["status"] == "partial", str(res.get("status")))
        ok_state: dict = {}
        ok = _run(out, ok_state, Transport(topics=TOPICS + [t26], helpx=HELPX_OK_HTML))
        check("W13 HelpX answering and discovery clean: success / healthy",
              ok.get("status") == "success" and ok_state["sources"]["adobe-premiere-pro"]["status"] == "healthy",
              str((ok.get("status"), ok_state["sources"]["adobe-premiere-pro"].get("status"))))
        bad_state: dict = {}
        bad = _run(out, bad_state, Transport(helpx=HELPX_OK_HTML, board=None))
        rows = H.source_rows(bad_state, [premiere_source()], [bad], [], already_persisted=True)
        check("W14 HelpX answering but the board failing: partial, with the discovery sentence, not 'Fetch succeeded.' alone",
              bad.get("status") == "partial" and rows[0]["status"] == "partial"
              and "Release discovery failed" in rows[0]["health_note"], str((bad.get("status"), rows[0]["health_note"])))
        dry_rows = H.source_rows({}, [premiere_source()], [bad], [], already_persisted=False)
        check("W15 a dry run grades the same observation partial too", dry_rows[0]["status"] == "partial")
        label = shs.status_for(premiere_source(), bad_state["sources"]["adobe-premiere-pro"], "")
        check("W16 the source-health snapshot names the discovery failure, not a primary failure",
              label == ("Partial", "Release discovery failed; newer releases may be missing"), str(label))

        hid_state: dict = {}
        hid = _run(out, hid_state, Transport(topics=TOPICS + [t26], helpx=HELPX_UNDATED_HTML))
        hid_bucket = hid_state["sources"]["adobe-premiere-pro"]
        hid_rows = H.source_rows(hid_state, [premiere_source()], [hid], [], already_persisted=True)
        check("W17 HelpX answers with nothing the parser can date and the board answers: partial (parser_error), "
              "never success / healthy / 'Fetch succeeded.'",
              hid.get("status") == "partial" and hid_bucket.get("status") == "partial"
              and hid_bucket.get("primary_source_error_type") == "parser_error"
              and "Fetch succeeded" not in str(hid_bucket.get("last_health_note"))
              and hid_rows[0]["status"] == "partial",
              str((hid.get("status"), hid_bucket.get("status"), hid_bucket.get("primary_source_error_type"),
                   hid_bucket.get("last_health_note"))))
        gone_state: dict = {}
        _run(out, gone_state, Transport(helpx=HELPX_UNDATED_HTML, board=None))
        check("W18 the same HelpX page with the board down: broken, as before discovery existed",
              gone_state["sources"]["adobe-premiere-pro"].get("status") == "broken",
              str(gone_state["sources"]["adobe-premiere-pro"].get("status")))


def section_r_registry() -> None:
    print("\n[R] the acquisition-method registry describes the discovery stage")
    entries = {m["method_id"]: m for m in am.METHODS}
    prose = entries.get("single_page_prose_extraction") or {}
    failover = entries.get("ordered_official_source_failover") or {}
    text = json.dumps(prose) + json.dumps(failover)
    check("R1 the registry no longer says the lane has no discovery stage",
          "has no discovery stage" not in text, "")
    check("R2 it names the board discovery, its two requests and its create-only rule",
          "board" in text.lower() and "getTopics" in text and "create" in text.lower())
    check("R3 the community entry declares enumeration among its discovery models",
          "enumeration" in (prose.get("discovery_model") or []), str(prose.get("discovery_model")))


def run() -> int:
    print("=" * 60)
    print("Premiere Pro official ingestion: announcements-board discovery")
    print("=" * 60)
    section_n_network()
    section_l_listing()
    section_t_gates()
    section_f_adapter()
    section_w_end_to_end()
    section_r_registry()
    print()
    print("=" * 60)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for error in _ERRORS:
            print(f"  - {error}")
    print("=" * 60)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
