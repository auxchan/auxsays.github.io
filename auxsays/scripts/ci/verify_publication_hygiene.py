#!/usr/bin/env python3
"""Refuse to publish a site whose indexing signals contradict each other (G39).

WHY. Four publication defects reached production unnoticed because nothing read the built pages the
way a search engine does: 17 patch pages published "&#39;" and "&amp;" inside their structured data,
one page's source asked for noindex and its HTML never said so (it sat in the sitemap, canonical to
itself), and a stored title carried mojibake. This gate reads the exact bytes about to be served.
It does not, and cannot, say whether Google indexes a page: that needs Search Console data.

WHAT IT CHECKS, on the built site. ERROR blocks the deploy; WARN is printed and never blocks.
  SITEMAP   ERROR  every sitemap <loc> is an https://auxsays.com URL, listed once, served by a built
                   file, and (for a page) that page's single canonical names exactly that URL. A
                   sitemap URL that robots.txt disallows is an error too: the two files disagree.
  CANONICAL ERROR  no page carries more than one canonical link; every canonical is an absolute
                   https://auxsays.com URL that a built file serves.
  ROBOTS    ERROR  no page carries conflicting robots directives (index and noindex, or two robots
                   tags that disagree); no noindex page is listed in the sitemap; every page whose
                   source front matter sets an explicit `robots:` policy renders exactly that policy;
                   no page renders a robots directive its source did not ask for (an accidental
                   noindex de-lists a page silently). Header directives (X-Robots-Tag) cannot be set
                   on GitHub Pages and are a live-verification step, not a build check.
  JSONLD    ERROR  every application/ld+json block parses; no string in a patch page's block
                   (_includes/patch-search-meta.html, which this repository writes) carries an HTML
                   entity (a <script> element is raw text, so "&amp;" there is five characters, not
                   "&"); and that block states the page's own title, description and canonical URL.
                   A page with no block is fine: structured data is not required where a page needs none.
            ERROR  (R3-SEO) for a page the sitemap lists under its own URL, that block's dateModified is the
                   sitemap lastmod of that URL (both are the record's stored record_last_updated, else its
                   release date, under the same tests), or both are absent; its breadcrumb is a BreadcrumbList numbered 1..n whose every item is
                   a built https://auxsays.com page and whose last item is the page's own canonical URL;
                   and no block on any page states a Review, Rating or AggregateRating (AUXSAYS publishes
                   verdicts, not scores).
            WARN   an HTML entity in a block the site-wide SEO tag wrote (jekyll-seo-tag escapes the
                   title before it builds its JSON-LD, so any page title with "&" or an apostrophe gets
                   one). None does today; an editorial title must not be able to stop every deploy,
                   so it is reported for a template fix instead.
  HUBS      ERROR  every live-consensus patch page (its verdict box certified live) is linked by a
                   plain <a href> from its product hub page, read up to the crawl window.
            ERROR  every page the deploy-time projection (_data/live_eligibility.yml) certifies live
                   renders the live verdict box this check reads. Without it the check could go
                   vacuous: a renamed class would find 0 live pages and pass. It cannot refuse a
                   correct deploy: QA --publish-strict, which runs first, refuses any live claim that
                   lacks the live words the layout reads, so a certified page renders live.
            WARN   ... and from its company hub page (a company hub may summarise; the product
                   tracker is the page that must list it).
  FINDINGS  ERROR  (R3-SEO) every row of the homepage's "What AUXSAYS found" section links a built patch
                   page that prints the same verdict word and the same scope under its "AUXSAYS verdict"
                   eyebrow, and the row's line is a word-for-word prefix of that page's verdict line.
                   Every row sits in the group of its own verdict, and every finding anchor on the homepage
                   is one this check parsed (markup drift fails closed, never "0 rows checked").
                   A row tagged "Superseded by X" links a page whose historical line names X, and a page
                   that prints a historical line has a tagged row (both ways).
  MOJIBAKE  WARN   a title, description, h1 or JSON-LD value carrying the UTF-8-read-as-cp1252
                   pattern ("â€™"). Heuristic, so it never blocks: a source may publish such text.

Not every page must be indexable, and not every page needs structured data: an explicit noindex
policy is honoured, and only a contradiction is refused.

KNOWN LIMITS (named in AUX-101's reopen conditions).
  - The include decodes the five entities Liquid's escape_once writes. A stored title or description
    holding other literal entity text (say "&#38;" or "&rsquo;") reads correctly in HTML but reaches the
    JSON-LD as that text, and JSONLD refuses the deploy. That output is wrong, so it blocks; the fix is
    the record, through its writer. No page does today (the gate is clean on the current build).
  - An explicit robots policy is read from page front matter only. A `robots:` set through _config.yml
    `defaults:`, or on a post or collection page without a `permalink:`, is not mapped to its URL and
    would be reported as a mismatch. No page does either today.

Run:  python auxsays/scripts/ci/verify_publication_hygiene.py --site auxsays/_site [--source auxsays]
Exit: 0 clean (warnings allowed), 1 an error, 2 the site directory is unusable.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

import yaml

# Run as a bare script (the deploy) or imported as ci.verify_publication_hygiene (the tests): either way
# the crawl window, the URL rules and the link reader are the feed gate's, so "a crawlable link" means
# one thing on this site.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci.verify_feed_discovery import CRAWL_WINDOW_BYTES, SITE_HOST, Site, site_path  # noqa: E402

ORIGIN = f"https://{SITE_HOST}"
SITE_TITLE_SUFFIX = " | AUXSAYS"
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

HEAD_END_RE = re.compile(r"</head\s*>", re.I)
CANONICAL_RE = re.compile(r"<link\b[^>]*\brel=[\"']canonical[\"'][^>]*>", re.I)
HREF_RE = re.compile(r"\bhref=[\"']([^\"']*)[\"']", re.I)
ROBOTS_META_RE = re.compile(r"<meta\b[^>]*\bname=[\"'](robots|googlebot)[\"'][^>]*>", re.I)
CONTENT_RE = re.compile(r"\bcontent=[\"']([^\"']*)[\"']", re.I)
JSONLD_RE = re.compile(r"<script\b[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script\s*>", re.I | re.S)
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
DESCRIPTION_RE = re.compile(r"<meta name=\"description\" content=\"(.*?)\"", re.S)
H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.I | re.S)
BODY_CLASS_RE = re.compile(r"<body class=\"aux-page ([^\"]*)\"")
LIVE_BOX = 'class="update-decision-box update-decision-box--live"'
PATCH_SEARCH_MARKER = "<!-- Patch page search metadata"
# R3-SEO: the homepage findings rows and the patch page's own verdict box, as the templates write them.
FINDING_RE = re.compile(r'<a class="home-finding" href="([^"]*)" data-home-finding data-finding-verdict="([^"]*)" '
                        r'data-finding-scope="([^"]*)">(.*?)</a>', re.S)
FINDING_ANCHOR_RE = re.compile(r"<a\b[^>]*\bdata-home-finding(?=[\s>/])", re.I)
FINDING_LINE_RE = re.compile(r'<span class="home-finding__line" data-finding-line>(.*?)</span>', re.S)
FINDING_GROUP_RE = re.compile(r'<div class="home-findings-group" data-home-findings-group="([^"]*)">(.*?)</ul>', re.S)
PAGE_VERDICT_RE = re.compile(r'<span class="update-decision-eyebrow">AUXSAYS verdict</span>\s*<strong>(.*?)</strong>'
                             r'(?:\s*<span class="update-decision-scope">(.*?)</span>)?', re.S)
# A homepage row's supersession tag, and the patch page's own historical line it must agree with.
FINDING_SUPERSEDED_RE = re.compile(r'<span class="home-finding__superseded" data-finding-superseded>Superseded by '
                                   r'(.*?)</span>', re.S)
PAGE_HISTORY_RE = re.compile(r'<p class="update-decision-history" data-decision-history>(.*?)</p>', re.S)
PAGE_LINE_RE = re.compile(r'<p class="update-decision-recommendation(?: update-decision-continued)?">(.*?)</p>', re.S)
RATING_TYPES = {"Review", "Rating", "AggregateRating"}
LASTMOD_TAG_RE = re.compile(r"<url>\s*<loc>([^<]*)</loc>\s*(?:<lastmod>([^<]*)</lastmod>)?", re.S)
# An HTML character reference, named or numeric. Inside JSON-LD it is never decoded.
ENTITY_RE = re.compile(r"&(?:[A-Za-z][A-Za-z0-9]{1,31}|#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6});")
# UTF-8 bytes read as cp1252: a lead byte (0xE2 for typographic punctuation such as the curly quote and the
# dash, 0xC2/0xC3 for Latin-1 letters and the no-break space) followed by continuation bytes 0x80-0xBF,
# each shown as its cp1252 character. Built from byte values so no editor can decode it into the very text
# it looks for.
_CONT = "[" + re.escape(bytes(range(0x80, 0xC0)).decode("cp1252", errors="ignore")) + "]"
MOJIBAKE_RE = re.compile(chr(0xE2) + _CONT + _CONT + "|[" + chr(0xC2) + chr(0xC3) + "]" + _CONT)
# Source directories that hold no published page front matter (or are build output).
SOURCE_SKIP = {"_site", "_includes", "_layouts", "_data", "_plugins", "_sass", "scripts", "tools", "vendor",
               "node_modules", ".jekyll-cache", ".bundle", "assets", "systems-monitor"}
MAX_REPORTED = 25


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment or "")).split())


def _fold(value):  # noqa: ANN001, ANN202
    """Whitespace folded the way _text folds a page title, so a value comparison is like for like.

    The include writes the same text into <title> and into the JSON-LD, unfolded; the title is read
    through _text, which folds a no-break space or a doubled space. Folding only that side refused a
    correct page whose stored title holds one (the ingest lane writes U+00A0 from vendor text)."""
    return " ".join(value.split()) if isinstance(value, str) else value


def _directives(content: str) -> set[str]:
    return {d.strip().lower() for d in (content or "").split(",") if d.strip()}


def _index_state(directives: set[str]) -> str | None:
    """'noindex', 'index' or None (the directive says nothing about indexing)."""
    if "noindex" in directives or "none" in directives:
        return "noindex"
    if "index" in directives or "all" in directives:
        return "index"
    return None


class Page:
    """What one built HTML file says to a crawler: its head signals and its structured data."""

    def __init__(self, url: str, path: Path) -> None:
        self.url = url
        raw = path.read_text(encoding="utf-8", errors="replace")
        m = HEAD_END_RE.search(raw)
        head = raw[: m.start()] if m else raw[:200_000]
        self.canonicals = [html.unescape(h.group(1)) for tag in CANONICAL_RE.findall(head)
                           for h in [HREF_RE.search(tag)] if h]
        self.canonical_tags = len(CANONICAL_RE.findall(head))
        self.robots = [(name.lower(), _directives(html.unescape(c.group(1)) if c else ""))
                       for tag, name in ((t.group(0), t.group(1)) for t in ROBOTS_META_RE.finditer(head))
                       for c in [CONTENT_RE.search(tag)]]
        self.jsonld = JSONLD_RE.findall(raw)
        self.titles = [_text(t) for t in TITLE_RE.findall(head)]
        self.descriptions = [html.unescape(d) for d in DESCRIPTION_RE.findall(head)]
        body = BODY_CLASS_RE.search(raw)
        self.layout = body.group(1).strip() if body else ""
        self.is_patch_meta = PATCH_SEARCH_MARKER in head
        self.live = LIVE_BOX in raw
        h1 = H1_RE.search(raw[m.end():] if m else raw)
        self.h1 = _text(h1.group(1)) if h1 else ""

    def index_states(self) -> set[str]:
        return {s for _, d in self.robots for s in [_index_state(d)] if s}

    def robots_policy(self) -> str:
        """The page's robots directives as one normalised string ('' when it states none)."""
        merged = sorted({d for _, ds in self.robots for d in ds})
        return ",".join(merged)


def built_pages(site: Path) -> dict[str, Path]:
    """Every built HTML file by the site URL that serves it (a directory URL for index.html)."""
    out: dict[str, Path] = {}
    for f in site.rglob("*.html"):
        rel = f.relative_to(site).as_posix()
        if rel.startswith("assets/"):
            continue
        if f.name == "index.html":
            parent = rel[: -len("index.html")]
            out["/" + parent] = f
        else:
            out["/" + rel] = f
    return out


def _url_path(url: str) -> str | None:
    """The site path of an absolute auxsays.com URL, or None if it is not one."""
    u = urlparse(url)
    if u.scheme != "https" or u.netloc != SITE_HOST or u.query or u.fragment:
        return None
    return u.path or "/"


def sitemap_urls(site: Path) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    f = site / "sitemap.xml"
    if not f.is_file():
        return [], ["SITEMAP sitemap.xml is missing from the built site"]
    try:
        root = ET.fromstring(f.read_bytes())
    except ET.ParseError as exc:
        return [], [f"SITEMAP sitemap.xml does not parse: {exc}"]
    locs = [(e.text or "").strip() for e in root.iter(f"{SITEMAP_NS}loc")]
    return locs, problems


def robots_txt_disallows(site: Path) -> list[str]:
    """The Disallow prefixes robots.txt applies to every crawler (User-agent: *)."""
    f = site / "robots.txt"
    if not f.is_file():
        return []
    prefixes: list[str] = []
    applies = False
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (x.strip() for x in line.split(":", 1))
        if key.lower() == "user-agent":
            applies = value == "*"
        elif key.lower() == "disallow" and applies and value:
            prefixes.append(value)
    return prefixes


def _front_matter(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return None
    try:
        data = yaml.load(m.group(1), Loader=yaml.SafeLoader)  # noqa: S506 -- SafeLoader
    except Exception:  # noqa: BLE001 -- a malformed record is QA's to report
        return None
    return data if isinstance(data, dict) else None


def explicit_robots_policies(source: Path | None) -> dict[str, str]:
    """{site URL: normalised directives} for every source page whose front matter sets `robots:`.

    Only an EXPLICIT field is a policy. Generated patch records never carry one, so the scan reads
    the text first and parses only files that mention the key."""
    policies: dict[str, str] = {}
    if source is None:
        return policies
    candidates: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(source):
        if Path(dirpath) == source:  # prune build output and non-page trees (vendor/bundle is large)
            dirnames[:] = [d for d in dirnames if d not in SOURCE_SKIP]
        candidates += [Path(dirpath) / n for n in filenames if n.endswith((".md", ".html"))]
    for f in sorted(candidates):
        rel = f.relative_to(source).parts
        if b"\nrobots:" not in f.read_bytes()[:20_000]:
            continue
        data = _front_matter(f)
        if not data or "robots" not in data:
            continue
        url = str(data.get("permalink") or "").strip()
        if not url:
            stem = "/".join(rel)[: -len(f.suffix)]
            url = "/" + (stem[: -len("index")] if stem.endswith("index") else stem + "/")
        policies[url] = ",".join(sorted(_directives(str(data.get("robots") or ""))))
    return policies


def certified_live_urls(source: Path | None) -> tuple[list[str] | None, str]:
    """(URLs the deploy-time live projection certifies, '') -- or (None, why) when there is none to read:
    no source, or a render without the projection (a local build). It is generated before Jekyll runs,
    so in a deploy it is always there."""
    if source is None:
        return None, "no source"
    f = source / "_data" / "live_eligibility.yml"
    if not f.is_file():
        return None, "no projection"
    try:
        data = yaml.load(f.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)  # noqa: S506 -- SafeLoader
    except Exception as exc:  # noqa: BLE001 -- any failure to read it is reported, never a crash
        return None, f"projection unreadable: {exc.__class__.__name__}"
    urls = data.get("urls") if isinstance(data, dict) else None
    if not isinstance(urls, list):
        return None, "projection has no urls list"
    return [str(u).strip() for u in urls if str(u or "").strip()], ""


def _strings(value) -> list[str]:  # noqa: ANN001
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


def sitemap_lastmods(site: Path) -> dict[str, str]:
    """{sitemap loc: its lastmod text} for every listed URL that carries one (R3-SEO)."""
    f = site / "sitemap.xml"
    if not f.is_file():
        return {}
    text = f.read_text(encoding="utf-8", errors="replace")
    return {html.unescape(loc.strip()): mod.strip() for loc, mod in LASTMOD_TAG_RE.findall(text) if mod.strip()}


def _types(value) -> set[str]:  # noqa: ANN001
    """Every @type stated anywhere in a JSON-LD document."""
    out: set[str] = set()
    if isinstance(value, dict):
        t = value.get("@type")
        out |= {t} if isinstance(t, str) else {x for x in t if isinstance(x, str)} if isinstance(t, list) else set()
        for v in value.values():
            out |= _types(v)
    elif isinstance(value, list):
        for v in value:
            out |= _types(v)
    return out


def breadcrumb_problems(crumb, canonical: str | None, pages: dict, site_dir: Path) -> list[str]:  # noqa: ANN001
    """What is wrong with a patch page's breadcrumb, or [] (R3-SEO)."""
    if not isinstance(crumb, dict) or crumb.get("@type") != "BreadcrumbList":
        return ["breadcrumb is not a BreadcrumbList"]
    items = crumb.get("itemListElement")
    if not isinstance(items, list) or len(items) < 2:
        return ["breadcrumb lists fewer than 2 items"]
    out = []
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict) or it.get("@type") != "ListItem" or it.get("position") != i:
            out.append(f"breadcrumb item {i} is not ListItem position {i}")
            continue
        name, target = it.get("name"), it.get("item")
        if not isinstance(name, str) or not name.strip():
            out.append(f"breadcrumb item {i} has no name")
        path = _url_path(target) if isinstance(target, str) else None
        if path is None:
            out.append(f"breadcrumb item {i} names {target!r}, not an https://{SITE_HOST} URL")
        elif path not in pages and not (site_dir / path.lstrip("/")).is_file():
            out.append(f"breadcrumb item {i} names {target}, which no built file serves")
    if isinstance(items[-1], dict) and items[-1].get("item") != canonical:
        out.append(f"breadcrumb ends at {items[-1].get('item')!r}, not the page's canonical {canonical!r}")
    return out


def finding_problems(home_raw: str, files: dict[str, Path]) -> tuple[list[str], int]:
    """Every homepage finding row that says something its linked patch page does not (R3-SEO)."""
    problems: list[str] = []
    rows = 0
    grouped: dict[str, str] = {}
    for group, body in FINDING_GROUP_RE.findall(home_raw):
        for href, *_rest in FINDING_RE.findall(body):
            grouped[href] = html.unescape(group)
    for href, verdict, scope, inner in FINDING_RE.findall(home_raw):
        rows += 1
        verdict, scope = html.unescape(verdict), html.unescape(scope)
        line_m = FINDING_LINE_RE.search(inner)
        line = _text(line_m.group(1)) if line_m else ""
        if grouped.get(href) != verdict:
            problems.append(f"FINDINGS {href} is listed under {grouped.get(href)!r} but its row says {verdict!r}")
        f = files.get(href)
        if f is None:
            problems.append(f"FINDINGS {href} is listed on the homepage but no built page serves it")
            continue
        raw = f.read_text(encoding="utf-8", errors="replace")
        boxes = PAGE_VERDICT_RE.findall(raw)
        if len(boxes) != 1:
            problems.append(f"FINDINGS {href}: its page carries {len(boxes)} verdict boxes, not 1")
            continue
        page_verdict, page_scope = _text(boxes[0][0]), _text(boxes[0][1])
        page_line = " ".join(_text(t) for t in PAGE_LINE_RE.findall(raw))
        if page_verdict != verdict or page_scope != _text(scope):
            problems.append(f"FINDINGS {href}: the homepage says {verdict!r} {scope!r}, its page says "
                            f"{page_verdict!r} {page_scope!r}")
        tag_m = FINDING_SUPERSEDED_RE.search(inner)
        tag = _text(tag_m.group(1)) if tag_m else ""
        history_m = PAGE_HISTORY_RE.search(raw)
        history = _text(history_m.group(1)) if history_m else ""
        if tag and (not history or f", {tag}" not in history):
            problems.append(f"FINDINGS {href}: the homepage tags it superseded by {tag!r}, but its page's historical "
                            f"line does not say so ({history[:80]!r})")
        elif history and not tag:
            problems.append(f"FINDINGS {href}: its page says it is a superseded release, but its homepage row carries "
                            "no superseded tag")
        stem = line[:-1] if line.endswith(".") else line
        if not stem or not page_line.startswith(stem):
            problems.append(f"FINDINGS {href}: the homepage line {line[:80]!r} is not how its page's verdict line "
                            f"begins ({page_line[:80]!r})")
    # Fail closed on markup drift: a row this check cannot parse is a row it cannot hold to its page, so it
    # is an error, never a silent skip (an unparsed row once read as "0 rows checked", clean).
    anchors = len(FINDING_ANCHOR_RE.findall(home_raw))
    if anchors != rows:
        problems.append(f"FINDINGS the homepage carries {anchors} finding rows but this check parsed {rows}: "
                        f"the row markup and FINDING_RE disagree")
    return problems, rows


def verify(site_dir: Path, source: Path | None) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    stats: dict = {}
    files = built_pages(site_dir)
    pages = {url: Page(url, path) for url, path in files.items()}
    stats["pages"] = len(pages)

    # SITEMAP
    locs, found = sitemap_urls(site_dir)
    errors.extend(found)
    stats["sitemap_urls"] = len(locs)
    in_sitemap: set[str] = set()
    disallowed = robots_txt_disallows(site_dir)
    for loc in locs:
        path = _url_path(loc)
        if path is None:
            errors.append(f"SITEMAP {loc!r} is not an https://{SITE_HOST} URL")
            continue
        if path in in_sitemap:
            errors.append(f"SITEMAP {loc} is listed more than once")
            continue
        in_sitemap.add(path)
        if any(path.startswith(p) for p in disallowed):
            errors.append(f"SITEMAP {loc} is listed but robots.txt disallows it")
        page = pages.get(path)
        if page is None:
            if not (site_dir / path.lstrip("/")).is_file():
                errors.append(f"SITEMAP {loc} is listed but no built file serves it")
            continue
        if page.canonicals != [loc]:
            errors.append(f"SITEMAP {loc} is listed but its page's canonical is {page.canonicals!r}")

    # CANONICAL
    with_canonical = 0
    for url, page in sorted(pages.items()):
        if not page.canonical_tags:
            continue
        with_canonical += 1
        if page.canonical_tags > 1:
            errors.append(f"CANONICAL {url} carries {page.canonical_tags} canonical links")
        for target in page.canonicals:
            path = _url_path(target)
            if path is None:
                errors.append(f"CANONICAL {url} names {target!r}, not an absolute https://{SITE_HOST} URL")
            elif path not in pages and not (site_dir / path.lstrip("/")).is_file():
                errors.append(f"CANONICAL {url} names {target}, which no built file serves")
    stats["with_canonical"] = with_canonical

    # ROBOTS
    policies = explicit_robots_policies(source)
    stats["explicit_policies"] = len(policies)
    noindex = 0
    for url, page in sorted(pages.items()):
        states = page.index_states()
        if len(states) > 1:
            errors.append(f"ROBOTS {url} carries conflicting robots directives {page.robots!r}")
        if "noindex" in states:
            noindex += 1
            if url in in_sitemap:
                errors.append(f"ROBOTS {url} renders noindex but the sitemap lists it")
        rendered = page.robots_policy()
        if source is not None and url not in policies and rendered:
            errors.append(f"ROBOTS {url} renders robots {rendered!r} but its source sets no robots policy")
    for url, policy in sorted(policies.items()):
        page = pages.get(url)
        if page is None:
            errors.append(f"ROBOTS the source sets robots {policy!r} for {url}, which is not a built page")
        elif page.robots_policy() != policy:
            errors.append(f"ROBOTS {url}: its source sets robots {policy!r}, the page renders "
                          f"{page.robots_policy() or 'none'!r}")
    stats["noindex_pages"] = noindex

    # JSONLD
    blocks = parsed_ok = crumbed = 0
    entity_pages: list[str] = []
    lastmods = sitemap_lastmods(site_dir)
    for url, page in sorted(pages.items()):
        docs = []
        for raw in page.jsonld:
            blocks += 1
            try:
                docs.append(json.loads(raw))
                parsed_ok += 1
            except ValueError as exc:
                errors.append(f"JSONLD {url} has a block that does not parse: {exc}")
        leaked = sorted({m for d in docs for s in _strings(d) for m in ENTITY_RE.findall(s)})
        if leaked:
            entity_pages.append(url)
            if page.is_patch_meta:
                errors.append(f"JSONLD {url} carries HTML entities {leaked[:4]!r} in its structured data")
            else:
                warnings.append(f"JSONLD {url} carries HTML entities {leaked[:4]!r} in the SEO tag's structured "
                                f"data (its title is escaped before the JSON is built)")
        if page.is_patch_meta:
            web = [d for d in docs if isinstance(d, dict) and d.get("@type") == "WebPage"]
            title = page.titles[0][: -len(SITE_TITLE_SUFFIX)] if page.titles and page.titles[0].endswith(
                SITE_TITLE_SUFFIX) else None
            want = {"headline": title, "description": page.descriptions[0] if page.descriptions else None,
                    "url": page.canonicals[0] if page.canonicals else None}
            if len(web) != 1:
                errors.append(f"JSONLD {url} is a patch page with {len(web)} WebPage blocks, not 1")
            else:
                wrong = {k: (web[0].get(k), v) for k, v in want.items() if _fold(web[0].get(k)) != _fold(v)}
                if wrong:
                    errors.append(f"JSONLD {url} states values its page does not: "
                                  + "; ".join(f"{k} {got!r} vs page {exp!r}" for k, (got, exp) in wrong.items()))
                canon = page.canonicals[0] if page.canonicals else None
                # Only a page the sitemap lists under its own URL has a lastmod to agree with; a page kept out
                # of the sitemap, or canonical to another URL, is not refused for stating its stored date.
                if (url in in_sitemap and canon == ORIGIN + url
                        and web[0].get("dateModified") != lastmods.get(canon)):
                    errors.append(f"JSONLD {url} states dateModified {web[0].get('dateModified')!r}, its sitemap "
                                  f"lastmod is {lastmods.get(canon)!r}")
                if "breadcrumb" in web[0]:
                    crumbed += 1
                    for problem in breadcrumb_problems(web[0]["breadcrumb"], canon, pages, site_dir):
                        errors.append(f"JSONLD {url}: {problem}")
        rated = sorted(t for d in docs for t in _types(d) if t in RATING_TYPES)
        if rated:
            errors.append(f"JSONLD {url} states {rated!r}: AUXSAYS publishes verdicts, not ratings")
        for s in [*page.titles, *page.descriptions, page.h1, *(s for d in docs for s in _strings(d))]:
            if s and MOJIBAKE_RE.search(s):
                warnings.append(f"MOJIBAKE {url}: {MOJIBAKE_RE.search(s).group(0)!r} in {s[:90]!r}")
                break
    stats.update(jsonld_blocks=blocks, jsonld_parsed=parsed_ok, jsonld_entity_pages=len(entity_pages),
                 jsonld_breadcrumb_pages=crumbed)

    # FINDINGS (R3-SEO)
    home = files.get("/")
    found_problems, finding_rows = finding_problems(
        home.read_text(encoding="utf-8", errors="replace") if home else "", files)
    errors.extend(found_problems)
    stats["finding_rows"] = finding_rows

    # HUBS
    site = Site(site_dir)
    live = sorted(url for url, page in pages.items() if page.live and page.layout == "aux-update")
    hub_ok = 0
    for url in live:
        hubs = {"aux-patch-product": [], "aux-patch-company": []}
        for link in site.links(url):
            target = pages.get(link)
            if target is not None and target.layout in hubs and link not in hubs[target.layout]:
                hubs[target.layout].append(link)
        products = hubs["aux-patch-product"]
        if not products:
            errors.append(f"HUBS live page {url} links no product hub page")
        for hub in products:
            if url not in site.links(hub):
                errors.append(f"HUBS live page {url} is not linked from its product hub {hub} "
                              f"(read up to {CRAWL_WINDOW_BYTES:,} bytes)")
        for hub in hubs["aux-patch-company"]:
            if url not in site.links(hub):
                warnings.append(f"HUBS live page {url} is not linked from its company hub {hub}")
        if products and all(url in site.links(h) for h in products):
            hub_ok += 1
    certified, why = certified_live_urls(source)
    if certified is not None:
        for url in sorted(set(certified) - set(live)):
            errors.append(f"HUBS the deploy-time projection certifies {url} live, but "
                          + ("no built page serves it" if url not in pages
                             else "its page does not render the live verdict box this check reads")
                          + ", so its hub links go unchecked")
    elif source is not None and why != "no projection":
        warnings.append(f"HUBS the live projection was not compared ({why})")
    stats.update(live_pages=len(live), live_linked_from_product_hub=hub_ok, live_urls=live,
                 live_certified=len(certified) if certified is not None else None)
    return errors, warnings, stats


def _report(kind: str, items: list[str]) -> None:
    for item in items[:MAX_REPORTED]:
        print(f"{kind} {item}")
    if len(items) > MAX_REPORTED:
        print(f"{kind} ... and {len(items) - MAX_REPORTED} more")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--site", required=True, type=Path, help="the built site directory")
    ap.add_argument("--source", type=Path, default=None,
                    help="the Jekyll source (for explicit robots policies); default: the site's parent")
    args = ap.parse_args(argv)
    site_dir = args.site
    if not (site_dir / "index.html").is_file():
        print(f"verify_publication_hygiene: {site_dir} has no index.html", file=sys.stderr)
        return 2
    source = args.source if args.source is not None else site_dir.resolve().parent
    if not (source / "_config.yml").is_file():
        source = None
    started = time.monotonic()
    errors, warnings, stats = verify(site_dir, source)
    print(f"pages {stats['pages']}; sitemap URLs {stats['sitemap_urls']}; pages with a canonical "
          f"{stats['with_canonical']}; noindex pages {stats['noindex_pages']}; explicit robots policies "
          f"{stats['explicit_policies'] if source is not None else 'not checked (no source)'}")
    print(f"JSON-LD blocks {stats['jsonld_blocks']}, parsed {stats['jsonld_parsed']}, pages with HTML entities "
          f"{stats['jsonld_entity_pages']}; patch pages with a breadcrumb {stats['jsonld_breadcrumb_pages']}")
    print(f"homepage findings rows checked against their pages {stats['finding_rows']}")
    certified = stats["live_certified"]
    print(f"live-consensus pages {stats['live_pages']} (the deploy-time projection certifies "
          f"{certified if certified is not None else 'n/a: not present'}); linked from their product hub "
          f"{stats['live_linked_from_product_hub']}")
    _report("WARN", warnings)
    _report("FAIL", errors)
    print(f"verify_publication_hygiene: {time.monotonic() - started:.1f}s")
    if errors:
        print(f"verify_publication_hygiene: {len(errors)} error(s), {len(warnings)} warning(s)")
        return 1
    print(f"verify_publication_hygiene: clean ({len(warnings)} warning(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
