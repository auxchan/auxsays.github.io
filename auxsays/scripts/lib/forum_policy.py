"""How forum evidence is published: one authority for which rows are forum rows, how a forum thread is
cited, and what forum rows alone may never do.

THE POLICY (owner decisions of 2026-12-12 and 2026-12-15). Forum counts stay visible. A forum source is
cited the way a formal reference is cited, in APA style, and never with its author:

    <Site>. (<Year, Month Day>). <Thread title> [Online forum post]. <URL>

with "(n.d.)" in place of the date when no ORIGINAL post date is stored. A forum "0" never reads as a
clean signal: no accepted reports reads as insufficient data. And forum reports alone never upgrade a
verdict or an evidence-maturity claim: that takes the site's own users, a GitHub report or the vendor.

WHAT IS A FORUM ROW. The four evidence source types read from the three public forums the per-source
off switch covers (lib.source_off_switch): Microsoft Q&A, Microsoft Tech Community and Adobe Community
(its bug-report threads and its listing cards). A row with no source type is classified by its link, on
the same host and path rules the off switch uses. GitHub issues, the vendor's own pages and every other
source are not forum rows here, and they do count as confirmation.

THE "FORUM REPORTS" WORDS ARE WIDER THAN THE POLICY (owner decision of 2026-12-16). A page whose counted
reports are all community-forum posts reads "Forum reports" instead of "Verified reports", whichever forum
they came from: the three above, or Reddit, the OBS forum, NVIDIA's forum, Blackmagic Design's forum,
Creative COW or Stack Exchange (COMMUNITY_FORUM_TYPES, `label_forum_only`). That is a label only. The
verdict limit and the live-maturity refusal stay keyed on `forum_only` (the three forums above), so the
label set is a superset of the forum rows and changes no verdict, count or live certificate.

WHICH STORED DATE IS AN ORIGINAL POST DATE. A feed's date moves whenever somebody replies (lib.post_dates),
so a date is printed only where EVERY lane that stores the row stores the day the thread was written, or
nothing. A lane that falls back to a listing or feed date when a page serves no creation date stores a
date whose provenance is not recorded on the row, so none of its dates is printed:
  * Adobe Community bug reports, in every file: the opening post's creationDate (or the topic's own
    creation stamp) in adobe_acrobat_community and adobe_premiere. Printed.
  * Microsoft Tech Community rows in the evidence store for Microsoft Teams: microsoft_teams.py derives
    the date from the page with no fallback (no establishable post date means no date). Printed.
  * Microsoft Tech Community rows of every other lane: the Windows lane and techcommunity_source's
    thread_candidate fall back to the sitemap <lastmod> (last activity) when a page serves no
    dateCreated, and the update-linked file stores the PowerPoint lane's `source_date`, which IS the
    last-activity stamp. Not printed.
  * Microsoft Q&A rows in every file (the evidence store and the update-linked file hold the search
    feed's date; the recent-reports file holds an original_post_date that falls back to it), and Adobe
    Community listing cards (the listing's own date text). Not printed.
A citation whose date is not printed reads "(n.d.)".
"""
from __future__ import annotations

import html
import re
from typing import Any, Iterable, Mapping


LEARN_QNA_TYPE = "microsoft_learn_qna"
TECH_COMMUNITY_TYPE = "microsoft_tech_community"
ADOBE_BUG_TYPE = "adobe_community_bug_report"
ADOBE_LISTING_TYPE = "adobe_community_listing_card"
# An Adobe Community listing page stands for several posts and has no thread title of its own; APA describes an
# untitled page in square brackets.
LISTING_TITLE = "[Adobe Community discussion listing]"
FORUM_SOURCE_TYPES = frozenset({LEARN_QNA_TYPE, TECH_COMMUNITY_TYPE, ADOBE_BUG_TYPE, ADOBE_LISTING_TYPE})
# Every other community forum the site counts posts from: read by the "Forum reports" LABEL only
# (`label_forum_only`), never by `forum_only`. A closed set: a new source type is classified on purpose
# (tests/test_forum_reports_label.py fails on a counted source type that is in neither this set nor its
# confirmed set).
COMMUNITY_FORUM_TYPES = frozenset({
    "reddit_community_report",   # Reddit
    "obs_forum_thread",          # obsproject.com forum
    "nvidia_forum_comment",      # NVIDIA GeForce forum
    "blackmagic_forum",          # Blackmagic Design forum
    "creator_forum_report",      # Creative COW (DaVinci lane)
    "creativecow_forum_report",  # Creative COW (Premiere Pro lane)
    "stack_exchange_question",   # Super User / Stack Overflow
})

SITE = {
    LEARN_QNA_TYPE: "Microsoft Q&A",
    TECH_COMMUNITY_TYPE: "Microsoft Tech Community",
    ADOBE_BUG_TYPE: "Adobe Community",
    ADOBE_LISTING_TYPE: "Adobe Community",
}
# Keyed by lib/source_off_switch.py's source names (LEARN_QNA, TECH_COMMUNITY, ADOBE_COMMUNITY); a test pins the
# keys to those constants. The module itself is imported only where a row has no source_type, because it
# imports http.client and several suites put scripts/lib itself on sys.path, where lib/http.py shadows it.
_TYPE_BY_SOURCE = {"microsoft_learn_qna": LEARN_QNA_TYPE, "tech_community": TECH_COMMUNITY_TYPE,
                   "adobe_community": ADOBE_BUG_TYPE}

# The source types whose stored date is the day the thread was written in every file (module docstring).
ORIGINAL_DATE_TYPES = frozenset({ADOBE_BUG_TYPE})
# Source types whose EVIDENCE STORE rows carry an original date only for these products' lanes (module docstring).
ORIGINAL_DATE_STORE_PRODUCTS = {TECH_COMMUNITY_TYPE: frozenset({"microsoft-teams"})}
# Which file a row was read from: the counted evidence store (and the rows records list from it), the
# update-linked file, or the recent-reports file.
LANE_STORE = "store"
LANE_TIER2 = "update_linked"
LANE_LEVEL3 = "recent_reports"

POST_TYPE = "Online forum post"
NO_DATE = "n.d."

# Site suffixes the forums append to a page title; a citation prints the thread title alone.
_TITLE_SUFFIX_RE = re.compile(r"\s+[-|–—]\s+(?:Microsoft Q&A|Microsoft Community Hub|Microsoft Tech Community"
                              r"|Adobe (?:Support )?Community(?:\s*-\s*\d+)?)\s*$", re.I)
_MASKED_EMAIL_RE = re.compile(r"\S*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December")


def _text(value: Any) -> str:
    return str(value or "").strip()


def forum_type(row: Mapping[str, Any] | None) -> str:
    """The forum source type of this row, or "" when it is not a forum row. The type is read in either
    spelling the site stores: the evidence store's "adobe_community_bug_report" and a record's listed
    "adobe community bug report"."""
    r = row or {}
    stype = re.sub(r"[\s-]+", "_", _text(r.get("source_type")).lower())
    if stype:
        return stype if stype in FORUM_SOURCE_TYPES else ""
    from .source_off_switch import source_for_url  # noqa: PLC0415 - see _TYPE_BY_SOURCE
    source = source_for_url(r.get("source_url") or r.get("url"))
    return _TYPE_BY_SOURCE.get(source, "")


def is_forum_row(row: Mapping[str, Any] | None) -> bool:
    return bool(forum_type(row))


def forum_only(rows: Iterable[Mapping[str, Any]] | None) -> bool:
    """True when there is at least one row and every row is a forum row: evidence that by this policy can
    never by itself raise a verdict or an evidence-maturity claim."""
    listed = [r for r in (rows or ()) if isinstance(r, Mapping)]
    return bool(listed) and all(is_forum_row(r) for r in listed)


def is_label_forum_row(row: Mapping[str, Any] | None) -> bool:
    """A row the "Forum reports" label treats as a community-forum post: a forum row (`is_forum_row`), or a
    row whose source type, in either spelling, is in COMMUNITY_FORUM_TYPES. A row with NO source type is a
    community row only if it is a forum row by the off switch's host rules; otherwise it is not, so it keeps
    the page at "Verified reports"."""
    if is_forum_row(row):
        return True
    stype = re.sub(r"[\s-]+", "_", _text((row or {}).get("source_type")).lower())
    return stype in COMMUNITY_FORUM_TYPES


def label_forum_only(rows: Iterable[Mapping[str, Any]] | None) -> bool:
    """The "Forum reports" LABEL predicate: at least one row, and every row a community-forum post
    (`is_label_forum_row`). Every row set `forum_only` accepts, this accepts too (a superset). It decides
    words only; verdict limits and live eligibility read `forum_only`."""
    listed = [r for r in (rows or ()) if isinstance(r, Mapping)]
    return bool(listed) and all(is_label_forum_row(r) for r in listed)


def entry_forum_only(entry: Mapping[str, Any] | None, counted_rows: Iterable[Mapping[str, Any]] = ()) -> bool:
    """Does this reviewed reason entry rest on forum reports alone? True when it carries no official
    confirmation and every report it cites is a forum report. Each cited report is read from the page's
    counted row with the same id or link where there is one, else from its link."""
    e = entry or {}
    if isinstance(e.get("official_confirmation"), Mapping) and e.get("official_confirmation"):
        return False
    by_id: dict[str, Mapping[str, Any]] = {}
    by_url: dict[str, Mapping[str, Any]] = {}
    for row in counted_rows or ():
        if isinstance(row, Mapping):
            if _text(row.get("id")):
                by_id[_text(row.get("id"))] = row
            if _text(row.get("source_url")):
                by_url[_text(row.get("source_url"))] = row
    cited = []
    for ev in e.get("evidence") or ():
        if not isinstance(ev, Mapping):
            continue
        cited.append(by_id.get(_text(ev.get("id"))) or by_url.get(_text(ev.get("source_url"))) or ev)
    return forum_only(cited)


def clean_title(title: Any) -> str:
    """The thread title as the forum wrote it, without the site name the page title appends, and without a
    contact address a poster typed into it (the forum masks it as "******@gmail.com"; even masked, it is a
    fragment of a user's contact detail, so a citation drops it)."""
    text = html.unescape(_text(title))
    text = _MASKED_EMAIL_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    previous = None
    while previous != text:
        previous = text
        text = _TITLE_SUFFIX_RE.sub("", text).strip()
    return text


def date_is_original(row: Mapping[str, Any] | None, lane: str = LANE_STORE) -> bool:
    """Is the date this forum row stores, read from `lane`, the day the thread was written (module docstring)?"""
    r = row or {}
    ftype = forum_type(r)
    if ftype in ORIGINAL_DATE_TYPES:
        return True
    return lane == LANE_STORE and _text(r.get("product_id")) in ORIGINAL_DATE_STORE_PRODUCTS.get(ftype, ())


def original_date(row: Mapping[str, Any] | None, *, date_field: str = "source_date", lane: str = LANE_STORE) -> str:
    """The stored ORIGINAL post date of this forum row as YYYY-MM-DD, or "" when none is stored."""
    r = row or {}
    if not date_is_original(r, lane):
        return ""
    match = _DAY_RE.match(_text(r.get(date_field)))
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}" if match else ""


def apa_date(day: str) -> str:
    """"2025, December 3" for 2025-12-03; "n.d." when there is no date."""
    match = _DAY_RE.match(_text(day))
    if not match:
        return NO_DATE
    month = int(match.group(2))
    if not 1 <= month <= 12:
        return NO_DATE
    return f"{match.group(1)}, {_MONTHS[month - 1]} {int(match.group(3))}"


def site_for(row: Mapping[str, Any] | None) -> str:
    return SITE.get(forum_type(row), "")


def citation(site: str, day: str, title: str, url: str) -> str:
    """The APA-style reference, as plain text. No author, by policy."""
    return f"{site}. ({apa_date(day)}). {clean_title(title)} [{POST_TYPE}]. {_text(url)}"


def row_citation(row: Mapping[str, Any], *, title_field: str = "parent_title", date_field: str = "source_date",
                 lane: str = LANE_STORE) -> str:
    r = row or {}
    title = r.get(title_field) or r.get("report_title") or r.get("source_title") or ""
    return citation(site_for(r), original_date(r, date_field=date_field, lane=lane),
                    title, _text(r.get("source_url")))


def citation_map(evidence_rows: Iterable[Mapping[str, Any]] = (), tier2_rows: Iterable[Mapping[str, Any]] = (),
                 level3_rows: Iterable[Mapping[str, Any]] = ()) -> dict[str, dict[str, str]]:
    """Every forum link the site can list, mapped to the parts of its citation the templates print:
    `site`, `day` (the YYYY-MM-DD original post date, or ""), `date` (that day as an APA date, or "n.d.") and
    `title` (the cleaned thread title; LISTING_TITLE where one link stands for several posts, as an Adobe
    Community listing page does). Keyed by the stored link exactly as
    the lists print it.

    A thread's original post date is a property of the thread, so a date established by any lane that
    stores one answers for the link wherever it is listed; when two lanes disagree the earlier day stands
    (the original post precedes every reply)."""
    out: dict[str, dict[str, str]] = {}

    def add(row: Mapping[str, Any], title: Any, day: str) -> None:
        url = _text(row.get("source_url"))
        ftype = forum_type(row)
        if not url or not ftype:
            return
        entry = out.setdefault(url, {"site": SITE[ftype], "day": "", "title": ""})
        if day and (not entry["day"] or day < entry["day"]):
            entry["day"] = day
        if ftype == ADOBE_LISTING_TYPE:
            entry["title"] = LISTING_TITLE
            entry["listing"] = "true"
        elif not entry["title"] and not entry.get("listing"):
            entry["title"] = clean_title(title)

    for row in evidence_rows or ():
        if isinstance(row, Mapping):
            add(row, row.get("parent_title") or row.get("report_title"), original_date(row))
    for row in tier2_rows or ():
        if isinstance(row, Mapping):
            add(row, row.get("report_title"), original_date(row, date_field="report_date", lane=LANE_TIER2))
    for row in level3_rows or ():
        if isinstance(row, Mapping):
            add(row, row.get("report_title"), original_date(row, date_field="report_date", lane=LANE_LEVEL3))
    for entry in out.values():
        entry.pop("listing", None)
        entry["date"] = apa_date(entry["day"])
    return {url: {k: out[url][k] for k in ("site", "day", "date", "title")} for url in sorted(out)}
