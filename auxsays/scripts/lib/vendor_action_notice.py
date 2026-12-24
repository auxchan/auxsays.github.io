"""Vendor action notices on GitHub changelog pages: a small, fail-closed TITLE grammar.

WHAT IT IS FOR. GitHub's changelog announces deprecations, retirements, removals and breaking changes
as ordinary entries, and AUXSAYS stores each entry as an official-only patch page. A reader landing on
"Claude Sonnet 4 deprecated" or "GitHub Actions: macOS 14 runner image retirement" has to act, but the
page said nothing beyond the release notes. This module decides, from the vendor's own entry title
(`update_version`, stored verbatim by official ingestion), whether the entry ANNOUNCES such an action,
and of which kind. The page then prints a short notice in our words with a link to the vendor's entry.

WHAT IT IS NOT. A vendor fact only: never a community report, never counted, never an input to a
verdict, a count, consensus or the evidence overview. Nothing in lib/patch_decision, lib/report_counts,
lib/verdict_projection or lib/evidence_overview imports this module. In this release it applies to the
GitHub product only (`APPLIES_TO`); every other product gets no row, so its pages are byte-identical.

THE GRAMMAR (whole title, case-insensitive, whitespace collapsed, one trailing period dropped).
A title is flagged only if it matches one POSITIVE form and no NEGATIVE guard. Kinds, and the only
words that carry them:
    deprecation      deprecation / deprecating / deprecated
    retirement       retirement / retiring / retired / sunset / sunsetting / closing down / shutting down
    removal          removal / "no longer available" / "no longer supported"
    breaking change  breaking change(s)
POSITIVE forms (P1..P7), with the stored titles they were written from:
    P1 lead noun      [upcoming|planned|scheduled] <noun> of <X>        "Upcoming deprecation of GPT-4.1",
                                                                         "Removal of code_scanning_upload field ..."
    P2 notice label   <noun> notice: <X>                                  "Deprecation notice: All-platform CodeQL bundle"
    P3 lead gerund    deprecating|retiring|sunsetting <X>                 "Retiring the Copilot Billing Preview app"
    P4 tail participle <X> [is|are|has been|have been|is being|are being|is now|are now|now|will be]
                      deprecated|retired|sunset|closing down|shutting down [<date phrase>]
                                                                         "Claude Sonnet 4 deprecated",
                                                                         "GitHub Copilot models deprecated on October 19, 2026",
                                                                         "Custom thread subscriptions are being deprecated"
    P5 tail noun      <X> retirement|deprecation|removal|sunset [from <Y>] [<date phrase>]
                                                                         "GitHub Actions: macOS 14 runner image retirement",
                                                                         "Copilot Student GPT-5.3-Codex removal from model picker"
    P6 no longer      <X> is|are no longer available|supported [to|in|for|on <Y>]
                                                                         "Node 20 is no longer available in GitHub Actions"
    P7 breaking       [upcoming|planned] breaking change(s) to|in|for <X> "Upcoming breaking changes for npm v12"
A <date phrase> is on|by|in|as of|starting|beginning|effective|after + a month name, a digit, or
early/mid/late + a month name. Nothing else may follow a tail participle or noun: "deprecated API now
faster" is not P4 (the word must END the title) and not P1 (a participle is not the lead noun).
NEGATIVE guards (G1..G4), each a title that uses the words WITHOUT announcing an action:
    G1 inverse        undeprecate; no longer / not / never / will not be + the participle
                      ("X no longer deprecated", "X will not be retired")
    G2 rescheduled    postponed, cancelled, canceled, delayed, paused, reversed, reverted, rolled back,
                      rescinded, withdrawn, extended, on hold ("Retirement of X postponed")
    G3 a question     a title ending in "?" ("Upcoming deprecation of Node 20?")
    G4 feature        a feature headline ABOUT deprecations: a third-person verb (supports, adds, shows,
                      displays, detects, flags, surfaces, highlights, tracks, warns, introduces, improves)
                      or a lead improved / better / faster / enhanced / new
                      ("Dependabot now supports npm deprecation", "Improved API deprecation")
Words NOT in the grammar, on purpose (fail closed): require / enforcement / migrate / migration /
blocked / disable / removed. Among the stored GitHub titles they mostly name new FEATURES ("Enforce
GitHub Advanced Security configurations", "Bulk migrate branch protections to rulesets", "Block users
from comments"), and a title alone cannot tell a mandate from an opt-in; "<X> removed" is as often a
limit lifted as a feature taken away. "Removing" is excluded as a lead gerund for the same reason
("Removing friction from ..." is a feature headline).

Pure: no I/O, no clock, no network. The deploy-time builder (build_vendor_action_projection.py) reads
the records and writes the projection the patch layout renders from.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

SCHEMA_VERSION = 1
RULE_VERSION = "vendor-action-title-grammar-v1"
PROJECTION_NAME = "vendor_action_notices.yml"

# Products whose changelog titles this grammar was written from and proven against. Nothing else.
APPLIES_TO = frozenset({"github"})
# The vendor's own changelog hosts as stored by official ingestion; any other link fails closed.
LINK_HOSTS = frozenset({"github.blog", "blog.github.com"})
VENDOR_NAME = {"github": "GitHub"}

DEPRECATION = "deprecation"
RETIREMENT = "retirement"
REMOVAL = "removal"
BREAKING = "breaking_change"
LABELS = {DEPRECATION: "a deprecation", RETIREMENT: "a retirement", REMOVAL: "a removal",
          BREAKING: "a breaking change"}

_NOUN_KIND = {"deprecation": DEPRECATION, "retirement": RETIREMENT, "sunset": RETIREMENT,
              "removal": REMOVAL}
_GERUND_KIND = {"deprecating": DEPRECATION, "retiring": RETIREMENT, "sunsetting": RETIREMENT}
_PART_KIND = {"deprecated": DEPRECATION, "retired": RETIREMENT, "sunset": RETIREMENT,
              "closing down": RETIREMENT, "shutting down": RETIREMENT}

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE_TAIL = (rf"(?:\s+(?:on|by|in|as\s+of|starting|beginning|effective|after)\s+"
              rf"(?:(?:early|mid|late)-?\s*)?(?:{_MONTH}\b|\d)[^?]*)?")
_AUX = r"(?:(?:is|are|has\s+been|have\s+been|is\s+being|are\s+being|is\s+now|are\s+now|now|will\s+be)\s+)?"

POSITIVE = (
    ("P1", re.compile(r"^(?:(?:upcoming|planned|scheduled)\s+)?(?P<noun>deprecation|retirement|removal|sunset)"
                      r"\s+of\s+\S", re.I)),
    ("P2", re.compile(r"^(?P<noun>deprecation|retirement|removal|sunset)\s+notice\s*:\s*\S", re.I)),
    ("P3", re.compile(r"^(?P<gerund>deprecating|retiring|sunsetting)\s+\S", re.I)),
    ("P4", re.compile(rf"^\S.*?\s+{_AUX}(?P<part>deprecated|retired|sunset|closing\s+down|"
                      rf"shutting\s+down){_DATE_TAIL}$", re.I)),
    ("P5", re.compile(rf"^\S.*?\s+(?P<noun>retirement|deprecation|removal|sunset)(?:\s+from\s+[^?]+?)?"
                      rf"{_DATE_TAIL}$", re.I)),
    ("P6", re.compile(r"^\S.*?\s+(?:is|are)\s+no\s+longer\s+(?:available|supported)"
                      r"(?:\s+(?:to|in|for|on)\s+[^?]+)?$", re.I)),
    ("P7", re.compile(r"^(?:(?:upcoming|planned)\s+)?breaking\s+changes?\s+(?:to|in|for)\s+\S", re.I)),
)

NEGATIVE = (
    ("G1", re.compile(r"\bun-?deprecat|\b(?:no\s+longer|not|never|will\s+not\s+be|won'?t\s+be)\s+(?:be\s+)?"
                      r"(?:being\s+)?(?:deprecated|retired|removed|sunset)\b", re.I)),
    ("G2", re.compile(r"\b(?:postpon\w*|cancel+ed|cancel+ing|cancel+ation|delay(?:ed|s)?|paused|revers(?:ed|al)|"
                      r"reverted|rolled\s+back|rescind\w*|withdrawn|extended|on\s+hold)\b", re.I)),
    ("G3", re.compile(r"\?\s*$")),
    ("G4", re.compile(r"\b(?:supports|adds|shows|displays|detects|flags|surfaces|highlights|tracks|warns|"
                      r"introduces|improves)\b|^(?:improved|better|faster|enhanced|new)\b", re.I)),
)


def normalise(title: Any) -> str:
    text = re.sub(r"\s+", " ", "" if title is None else str(title)).strip()
    return text[:-1].rstrip() if text.endswith(".") else text


def guard(title: Any) -> str:
    """The id of the first NEGATIVE guard the title trips, or ''."""
    text = normalise(title)
    for gid, rx in NEGATIVE:
        if rx.search(text):
            return gid
    return ""


def classify(title: Any) -> tuple[str, str]:
    """(kind, form) when the title announces a reader action, else ('', '' or the guard id as form).

    Fail closed: an empty title, a guard hit, or no positive form gives kind ''."""
    text = normalise(title)
    if not text:
        return "", ""
    hit = guard(text)
    if hit:
        return "", hit
    return positive(text)


def positive(title: Any) -> tuple[str, str]:
    """(kind, form) of the first POSITIVE form the title matches, ignoring the guards; ('', '') if none.

    Diagnostics only (which titles a guard suppresses); classify() is the decision."""
    text = normalise(title)
    for form, rx in POSITIVE:
        m = rx.search(text)
        if not m:
            continue
        groups = m.groupdict()
        if groups.get("noun"):
            return _NOUN_KIND[groups["noun"].lower()], form
        if groups.get("gerund"):
            return _GERUND_KIND[groups["gerund"].lower()], form
        if groups.get("part"):
            return _PART_KIND[re.sub(r"\s+", " ", groups["part"].lower())], form
        if form == "P6":
            return REMOVAL, form
        if form == "P7":
            return BREAKING, form
    return "", ""


def link_permitted(url: Any) -> bool:
    parsed = urlparse("" if url is None else str(url).strip())
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in LINK_HOSTS


def _announced(value: Any) -> str:
    """The vendor's publication date as YYYY-MM-DD, or '' when it does not parse (then none is printed)."""
    text = "" if value is None else str(value).strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return ""


def notice(record: Mapping[str, Any]) -> dict[str, str] | None:
    """The projection row for one record, or None. Every missing piece fails closed to None."""
    if not isinstance(record, Mapping) or record.get("update_entry") is not True:
        return None
    product = str(record.get("product_id") or "").strip()
    if product not in APPLIES_TO:
        return None
    title = normalise(record.get("update_version"))
    kind, _form = classify(title)
    url = str(record.get("update_source_url") or "").strip()
    permalink = str(record.get("permalink") or "").strip()
    if not kind or not link_permitted(url) or not permalink.startswith("/"):
        return None
    return {"vendor": VENDOR_NAME[product], "kind": kind, "label": LABELS[kind], "title": title,
            "url": url, "announced": _announced(record.get("update_published_at"))}


def project(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """{schema_version, rule_version, pages: {permalink: row}} over the given records.

    A permalink claimed by two records gets no row (the page cannot be told apart)."""
    pages: dict[str, dict[str, str]] = {}
    seen: dict[str, int] = {}
    for record in records:
        if not isinstance(record, Mapping):
            continue
        permalink = str(record.get("permalink") or "").strip()
        if permalink:
            seen[permalink] = seen.get(permalink, 0) + 1
        row = notice(record)
        if row is not None:
            pages[permalink] = row
    for permalink, n in seen.items():
        if n > 1:
            pages.pop(permalink, None)
    return {"schema_version": SCHEMA_VERSION, "rule_version": RULE_VERSION,
            "pages": dict(sorted(pages.items()))}
