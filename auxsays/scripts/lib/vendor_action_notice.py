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
A title is flagged only if it matches one POSITIVE form and no NEGATIVE guard that applies to its kind.
Kinds, and the only words that carry them:
    deprecation      deprecation / deprecating / deprecated
    retirement       retirement / retiring / retired / sunset / sunsetting / closing down / shutting down
    removal          removal / "no longer available" / "no longer supported"
    breaking change  breaking change(s)
    required change  blocked / enforced / required / disabled "by default" + a DATE, or
                     "enforcement begins|starts|takes effect" + a DATE (a dated mandate; nothing undated)
POSITIVE forms (P1..P9), with the stored titles they were written from:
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
    P8 dated default  <X> blocked|enforced|required|disabled by default [on|from|starting|beginning|effective]
                      <strict date>                                     "pull_request_target blocked by default December 2"
    P9 dated enforcement <X> enforcement begins|starts|takes effect [on] <strict date>
                                                                         "pull_request_target enforcement begins December 2"
A <date phrase> is on|by|in|as of|starting|beginning|effective|after + a month name, a digit, or
early/mid/late + a month name. A <strict date> (P8, P9) is a month name, then optionally a day and a
year, and then the END of the title: "<X> required by default may break builds" is not a date.
Nothing else may follow a tail participle or noun: "deprecated API now faster" is not P4 (the word must
END the title) and not P1 (a participle is not the lead noun).
NEGATIVE guards (G1..G5), each a title that uses the words WITHOUT announcing an action:
    G1 inverse        undeprecate; no longer / not / never / will not / won't / any n't contraction (isn't,
                      aren't, wasn't, weren't, hasn't, haven't, doesn't ...), then optionally be / been /
                      being, then a participle of the grammar (deprecated, retired, removed, sunset,
                      blocked, enforced, required, disabled) or a word that says the action is off
                      (happen..., planned, proceed..., going ahead, moving forward)
                      ("X no longer deprecated", "X isn't being retired", "Deprecation of X will not happen",
                      "Retirement of X no longer planned")
    G2 rescheduled    postponed, cancelled, canceled, delayed, paused, reversed, reverted, rolled back,
                      rescinded, withdrawn, extended, on hold, called off, scrapped, abandoned, dropped,
                      reconsidered, deferred, rescheduled, halted, suspended ("Retirement of X postponed")
    G3 a question     a title ending in "?" ("Upcoming deprecation of Node 20?")
    G4 feature        a feature headline ABOUT deprecations: a third-person verb (supports, adds, shows,
                      displays, detects, flags, surfaces, highlights, tracks, warns, introduces, improves)
                      or a lead improved / better / faster / enhanced / new
                      ("Dependabot now supports npm deprecation", "Improved API deprecation")
    G5 lifted         a limit, restriction, requirement, banner, warning, cap or quota is what goes away:
                      the reader gains something and has nothing to do ("Removal of rate limits on the
                      GraphQL API", "Retiring the deprecation banner for Actions"). Applies to the four
                      taking-away kinds, NOT to a required change ("Rate limits enforced by default
                      January 5" is a mandate the reader must act on).
Words NOT in the grammar, on purpose (fail closed): require(s) / migrate / migration / enforce / block /
removed, and blocked / enforced / required / disabled / enforcement outside P8 and P9. Among the stored
GitHub titles they mostly name new FEATURES ("Enforce GitHub Advanced Security configurations", "Bulk
migrate branch protections to rulesets", "Block users from comments"), and a title alone cannot tell a
mandate from an opt-in unless it carries a date ("New GitHub Apps and OAuth apps require expiring user
tokens", "Dependabot self-hosted runners will require Docker 23+", "GitHub Actions: Upcoming image
migrations" stay out: no date, or a feature lead). "<X> removed" is as often a limit lifted as a feature
taken away. "Removing" is excluded as a lead gerund for the same reason ("Removing friction from ..." is
a feature headline).

Pure: no I/O, no clock, no network. The deploy-time builder (build_vendor_action_projection.py) reads
the records and writes the projection the patch layout renders from.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

SCHEMA_VERSION = 1
RULE_VERSION = "vendor-action-title-grammar-v2"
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
REQUIRED = "required_change"
LABELS = {DEPRECATION: "a deprecation", RETIREMENT: "a retirement", REMOVAL: "a removal",
          BREAKING: "a breaking change", REQUIRED: "a required change"}
# The kinds that take something away from the reader; G5 (a limit or warning lifted) refuses only these.
TAKING_AWAY = frozenset({DEPRECATION, RETIREMENT, REMOVAL, BREAKING})

_NOUN_KIND = {"deprecation": DEPRECATION, "retirement": RETIREMENT, "sunset": RETIREMENT,
              "removal": REMOVAL}
_GERUND_KIND = {"deprecating": DEPRECATION, "retiring": RETIREMENT, "sunsetting": RETIREMENT}
_PART_KIND = {"deprecated": DEPRECATION, "retired": RETIREMENT, "sunset": RETIREMENT,
              "closing down": RETIREMENT, "shutting down": RETIREMENT}

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE_TAIL = (rf"(?:\s+(?:on|by|in|as\s+of|starting|beginning|effective|after)\s+"
              rf"(?:(?:early|mid|late)-?\s*)?(?:{_MONTH}\b|\d)[^?]*)?")
# P8/P9: a month name, optionally a day and a year, and then the END of the title (no free text after it).
_STRICT_DATE = (r"(?:(?:early|mid|late)-?\s*)?" + _MONTH
                + r"(?:\s+\d{1,2}(?:st|nd|rd|th)?)?(?:,?\s+\d{4})?")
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
    ("P8", re.compile(r"^\S.*?\s+(?:blocked|enforced|required|disabled)\s+by\s+default\s+"
                      r"(?:(?:on|from|starting|beginning|effective)\s+)?" + _STRICT_DATE + r"$", re.I)),
    ("P9", re.compile(r"^\S.*?\s+enforcement\s+(?:begins|starts|takes\s+effect)\s+(?:on\s+)?"
                      + _STRICT_DATE + r"$", re.I)),
)

NEGATIVE = (
    ("G1", re.compile(r"\bun-?deprecat|\b(?:no\s+longer|not|never|will\s+not|won['\u2019]?t|\w+n['\u2019]t)\s+"
                      r"(?:be\s+|been\s+)?(?:being\s+)?(?:deprecated|retired|removed|sunset|blocked|enforced|"
                      r"required|disabled|happen\w*|planned|proceed\w*|going\s+ahead|moving\s+forward)\b", re.I)),
    ("G2", re.compile(r"\b(?:postpon\w*|cancel+ed|cancel+ing|cancel+ation|delay(?:ed|s)?|paused|revers(?:ed|al)|"
                      r"reverted|rolled\s+back|rescind\w*|withdrawn|extended|on\s+hold|called\s+off|scrapped|"
                      r"abandoned|dropped|reconsidered|deferred|rescheduled|halted|suspended)\b", re.I)),
    ("G3", re.compile(r"\?\s*$")),
    ("G4", re.compile(r"\b(?:supports|adds|shows|displays|detects|flags|surfaces|highlights|tracks|warns|"
                      r"introduces|improves)\b|^(?:improved|better|faster|enhanced|new)\b", re.I)),
    ("G5", re.compile(r"\b(?:limits?|restrictions?|requirements?|banners?|warnings?|caps?|quotas?)\b", re.I)),
)
# A guard listed here refuses only titles of these kinds; every other guard refuses every kind.
GUARD_KINDS = {"G5": TAKING_AWAY}


def normalise(title: Any) -> str:
    text = re.sub(r"\s+", " ", "" if title is None else str(title)).strip()
    return text[:-1].rstrip() if text.endswith(".") else text


def guard(title: Any, kind: str = "") -> str:
    """The id of the first NEGATIVE guard the title trips for this kind ('' = every guard), or ''."""
    text = normalise(title)
    for gid, rx in NEGATIVE:
        if kind and gid in GUARD_KINDS and kind not in GUARD_KINDS[gid]:
            continue
        if rx.search(text):
            return gid
    return ""


def classify(title: Any) -> tuple[str, str]:
    """(kind, form) when the title announces a reader action, else ('', '' or the guard id as form).

    Fail closed: an empty title, a guard hit, or no positive form gives kind ''."""
    text = normalise(title)
    if not text:
        return "", ""
    kind, form = positive(text)
    hit = guard(text, kind)
    if hit:
        return "", hit
    return kind, form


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
        if form in ("P8", "P9"):
            return REQUIRED, form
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
