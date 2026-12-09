"""Product-level issue signals: the first implementation of docs/PRODUCT_LEVEL_SIGNALS_CONTRACT.md.

PILOT SCOPE. One source, one vendor: the issue notices Elgato publishes in its own Help Center about the
four Elgato apps AUXSAYS tracks (Stream Deck, Wave Link, Camera Hub, 4K Capture Utility). The articles
come from the documented anonymous Zendesk Help Center API on help.elgato.com, the same API and host the
operating Elgato official-release lane already reads (adapters/zendesk_help_center.py).

WHAT A SIGNAL IS HERE. An Elgato article is a vendor issue notice only when its TITLE does all of this:
  * names exactly one tracked Elgato app, and no other Elgato product whose name contains it
    ("Stream Deck Mobile", "Network Dock for Stream Deck", a Stream Deck plugin);
  * says something is wrong (issue, problem, not working, crash, freeze, echo, ...);
  * ties it to a change: a version number, or an update ("after updating", "and newer"). This is what
    separates a notice about something that went wrong from the help centre's standing troubleshooting
    pages ("Plugin Not Working", "How to fix ... error"), which describe permanent conditions;
  * is not release notes, a changelog, a how-to, a setup guide or a specification page.
The body is never read for identity: a troubleshooting page routinely names every product and system.

WHAT A SIGNAL IS NOT (the contract's rules, each enforced by `validate_document`):
  * never a counted report (`counted: false`) and never an input to a verdict (`affects_verdict: false`);
  * vendor-confirmed (Elgato wrote it), but not a confirmed regression: `regression: not_established`;
  * a version is carried only when the title names it right after the app's name ("Wave Link 3.0").
    "4K Capture Utility and NVIDIA Drivers Version 591.44" names NVIDIA's version, not the app's, so that
    signal stays product-scoped. A signal never attaches itself to a patch record.

LIFECYCLE (contract items 7 and 8). One signal per Elgato article id. An active signal is
  * resolved when Elgato retitles it as resolved or fixed, retitles it so it no longer reads as a notice,
    or withdraws it (draft, or absent from a COMPLETE listing). An incomplete listing withdraws nothing;
  * expired when Elgato has not edited it for FRESHNESS_DAYS (quiet past its freshness window).
Resolved and expired signals stay in the file for RETAIN_CLOSED_DAYS, then drop out.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

SCHEMA_VERSION = 1
SIGNALS_PATH = "auxsays/_data/product_signals.yml"
CONTRACT_DOC = "docs/PRODUCT_LEVEL_SIGNALS_CONTRACT.md"

SOURCE_ID = "elgato-help-center"
METHOD_ID = "elgato_help_center_issue_notice_listing"
VENDOR = "Elgato"
SOURCE_NAME = "Elgato Help Center"
HOST = "help.elgato.com"
LIST_URL = (f"https://{HOST}/api/v2/help_center/en-us/articles.json"
            "?per_page=100&sort_by=created_at&sort_order=desc")
API_PATH_MARKER = "/api/v2/help_center/"

# Bounds. The whole English help centre was 1,324 articles (14 pages of 100) on 2026-12-09; the cap
# leaves room to grow, and a listing that still has a next page at the cap is reported as incomplete,
# never swept past.
MAX_PAGES = 20
MAX_RESPONSE_BYTES = 4_000_000
# One full listing a day is enough for notices that Elgato edits over weeks; the ingest workflow runs
# more often, so a recent complete check is not repeated.
MIN_INTERVAL_HOURS = 20

FRESHNESS_DAYS = 365
RETAIN_CLOSED_DAYS = 180

# product_id -> title phrases that name it. Order is irrelevant: exactly one product must match.
PRODUCT_TERMS: dict[str, tuple[str, ...]] = {
    "elgato-stream-deck": ("stream deck",),
    "elgato-wave-link": ("wave link",),
    "elgato-camera-hub": ("camera hub",),
    "elgato-4k-capture-utility": ("4k capture utility",),
}
PRODUCTS = tuple(PRODUCT_TERMS)

# Other Elgato products whose names contain a tracked phrase. A title naming one is about that product.
PRODUCT_VETO_RE = re.compile(
    r"\bstream\s+deck\s+mobile\b|\bnetwork\s+dock\b|\bplugin\b|\bstream\s+deck\s+(?:\+|plus|neo|pedal|xl|mini|mk\.?\s?2|studio)\b",
    re.I,
)

ISSUE_CUE_RE = re.compile(
    r"\b(?:issues?|problems?|not\s+working|stops?\s+working|stopped\s+working|crash(?:es|ing|ed)?|"
    r"freez(?:e|es|ing)|froze|fails?|failing|failed|errors?|echo|flicker(?:s|ing)?|no\s+audio|no\s+sound|"
    r"no\s+video|black\s+screen|stutter(?:s|ing)?|disconnect(?:s|ing|ed)?|broken|unable\s+to|"
    r"can(?:no|')t|bug)\b",
    re.I,
)

# A change the notice is tied to: a dotted version, a version word, or an update.
CHANGE_CONTEXT_RE = re.compile(
    r"\b\d+(?:\.\d+)+\b|\bversion\s+\d+|\bafter\s+updat\w*|\bupdat(?:e|es|ed|ing)\b|\band\s+(?:newer|later)\b|"
    r"\bsince\s+\d",
    re.I,
)

NOT_A_NOTICE_RE = re.compile(
    r"\brelease\s+notes?\b|\bchangelog\b|\bhow\s+(?:to|do|can)\b|\bset\s?up\b|\bguide\b|\bspecifications?\b|"
    r"\bsystem\s+requirements\b|\bfaq\b|\btutorial\b",
    re.I,
)

RESOLVED_TITLE_RE = re.compile(r"\b(?:resolved|fixed)\b", re.I)

SIGNAL_KINDS = frozenset({"vendor_issue_notice"})
CONFIRMATIONS = frozenset({"vendor_confirmed", "community_allegation"})
REGRESSION_STATES = frozenset({"not_established", "vendor_confirmed_regression"})
SIGNAL_STATES = frozenset({"active", "resolved", "expired"})
CONFIDENCES = frozenset({"high", "medium"})
CLOSE_REASONS = frozenset({
    "vendor_marked_resolved", "vendor_retitled", "withdrawn_by_vendor", "quiet_past_freshness_window",
})
# Canonical method-health vocabulary (lib/method_routing.HEALTH_STATUSES), never a private one.
HEALTH_STATES = ("success", "partial", "broken", "blocked")


def _parse_ts(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def product_for_title(title: str) -> str:
    """The one tracked Elgato app a title names, or '' (none, several, or another product's name)."""
    lowered = re.sub(r"\s+", " ", (title or "").lower())
    if PRODUCT_VETO_RE.search(lowered):
        return ""
    found = [pid for pid, terms in PRODUCT_TERMS.items() if any(term in lowered for term in terms)]
    return found[0] if len(found) == 1 else ""


def named_version(title: str, product_id: str) -> str:
    """The app's own version when the title writes it right after the app's name, else ''."""
    for term in PRODUCT_TERMS.get(product_id, ()):
        pattern = re.compile(r"\b" + r"\s+".join(map(re.escape, term.split())) + r"\s+v?(\d+(?:\.\d+)+)\b", re.I)
        match = pattern.search(title or "")
        if match:
            return match.group(1)
    return ""


def classify_article(article: dict[str, Any]) -> dict[str, Any] | None:
    """One Help Center article -> the fields of a vendor issue notice, or None when it is not one."""
    if not isinstance(article, dict) or article.get("draft"):
        return None
    title = re.sub(r"\s+", " ", str(article.get("title") or "")).strip()
    url = str(article.get("html_url") or "").strip()
    article_id = str(article.get("id") or "").strip()
    published = _parse_ts(article.get("created_at"))
    if not (title and article_id.isdigit() and published and url.startswith(f"https://{HOST}/")):
        return None
    if NOT_A_NOTICE_RE.search(title) or not ISSUE_CUE_RE.search(title) or not CHANGE_CONTEXT_RE.search(title):
        return None
    product_id = product_for_title(title)
    if not product_id:
        return None
    edited = _parse_ts(article.get("edited_at")) or published
    version = named_version(title, product_id)
    return {
        "signal_id": f"{SOURCE_ID}:{article_id}",
        "product_id": product_id,
        "kind": "vendor_issue_notice",
        "confirmation": "vendor_confirmed",
        "regression": "not_established",
        "counted": False,
        "affects_verdict": False,
        "version_scope": "named_version" if version else "product",
        "named_version": version,
        "title": title,
        "source_name": SOURCE_NAME,
        "source_url": url,
        "source_published_at": iso(published),
        "source_edited_at": iso(edited),
        # A title that names the app's own version, or an update, says which change it is about.
        "confidence": "high" if version or re.search(r"\bafter\s+updat", title, re.I) else "medium",
        "freshness_days": FRESHNESS_DAYS,
        "fresh_until": iso(edited + timedelta(days=FRESHNESS_DAYS)),
        "resolved_by_title": bool(RESOLVED_TITLE_RE.search(title)),
    }


def merge_signals(previous: Iterable[dict[str, Any]], articles: list[dict[str, Any]], *, complete: bool,
                  now: datetime) -> list[dict[str, Any]]:
    """Fold one listing into the stored signals.

    `articles` is everything the listing returned (notices and non-notices alike), so a stored notice
    whose article is still listed but no longer reads as a notice is told apart from one that was
    withdrawn. `complete` is False when the listing stopped early: nothing is withdrawn then.
    """
    by_id: dict[str, dict[str, Any]] = {}
    for row in previous or []:
        if isinstance(row, dict) and row.get("signal_id"):
            by_id.setdefault(str(row["signal_id"]), dict(row))

    listed: dict[str, dict[str, Any]] = {}
    for article in articles:
        if isinstance(article, dict) and str(article.get("id") or "").isdigit():
            listed.setdefault(f"{SOURCE_ID}:{article['id']}", article)

    stamp = iso(now)
    seen_now: set[str] = set()
    for signal_id, article in listed.items():
        fields = classify_article(article)
        if fields is None:
            continue
        seen_now.add(signal_id)
        resolved_by_title = fields.pop("resolved_by_title")
        row = by_id.get(signal_id, {})
        merged = {**row, **fields}
        merged["first_seen_at"] = row.get("first_seen_at") or stamp
        merged["last_seen_at"] = stamp
        if resolved_by_title:
            _close(merged, "resolved", "vendor_marked_resolved", row, stamp)
        elif (_parse_ts(merged["fresh_until"]) or now) <= now:
            _close(merged, "expired", "quiet_past_freshness_window", row, stamp)
        else:
            merged["state"], merged["state_reason"], merged["closed_at"] = "active", "", ""
        by_id[signal_id] = merged

    for signal_id, row in list(by_id.items()):
        if signal_id in seen_now or row.get("state") != "active":
            continue
        if signal_id in listed and not listed[signal_id].get("draft"):
            _close(row, "resolved", "vendor_retitled", row, stamp)
        elif complete or (signal_id in listed and listed[signal_id].get("draft")):
            _close(row, "resolved", "withdrawn_by_vendor", row, stamp)
        elif (_parse_ts(row.get("fresh_until")) or now) <= now:
            _close(row, "expired", "quiet_past_freshness_window", row, stamp)

    cutoff = now - timedelta(days=RETAIN_CLOSED_DAYS)
    kept = [row for row in by_id.values()
            if row.get("state") == "active" or (_parse_ts(row.get("closed_at")) or now) > cutoff]
    return sorted(kept, key=lambda r: (r.get("state") != "active", r.get("product_id", ""),
                                       r.get("source_published_at", ""), r.get("signal_id", "")))


def _close(row: dict[str, Any], state: str, reason: str, previous: dict[str, Any], stamp: str) -> None:
    already = previous.get("state") == state and previous.get("state_reason") == reason
    row["state"], row["state_reason"] = state, reason
    row["closed_at"] = (previous.get("closed_at") or stamp) if already else stamp


def health_block(*, status: str, checked_at: datetime, requests: int, pages: int, articles: int,
                 complete: bool, error: str = "", last_success_at: str = "") -> dict[str, Any]:
    if status not in HEALTH_STATES:
        raise ValueError(f"unknown health status {status!r}")
    return {
        "method_id": METHOD_ID,
        "status": status,
        "checked_at": iso(checked_at),
        "last_success_at": iso(checked_at) if status == "success" else last_success_at,
        "requests": requests,
        "pages_fetched": pages,
        "articles_seen": articles,
        "listing_complete": complete,
        "error": error[:300],
    }


def empty_document() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "contract": CONTRACT_DOC,
        "sources": [source_entry(None)],
        "signals": [],
    }


def source_entry(health: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "source_id": SOURCE_ID,
        "vendor": VENDOR,
        "source_name": SOURCE_NAME,
        "kind": "vendor_issue_notice",
        "products": list(PRODUCTS),
        "health": health or {
            "method_id": METHOD_ID, "status": "never_run", "checked_at": "", "last_success_at": "",
            "requests": 0, "pages_fetched": 0, "articles_seen": 0, "listing_complete": False, "error": "",
        },
    }


def validate_document(doc: Any) -> list[str]:
    """Every contract rule this file can break, as messages. An empty list means the file is sound."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["the document is not a mapping"]
    if doc.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version is {doc.get('schema_version')!r}, expected {SCHEMA_VERSION}")
    sources = doc.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("no sources block")
        sources = []
    covered: set[str] = set()
    for source in sources:
        health = (source or {}).get("health") or {}
        status = health.get("status")
        if status not in HEALTH_STATES and status != "never_run":
            errors.append(f"source {source.get('source_id')!r}: health status {status!r} is not canonical")
        if status == "success" and not health.get("listing_complete"):
            errors.append(f"source {source.get('source_id')!r}: success claimed for an incomplete listing")
        if status == "success" and not health.get("articles_seen"):
            errors.append(f"source {source.get('source_id')!r}: success claimed with zero articles read")
        covered.update(source.get("products") or [])
    signals = doc.get("signals")
    if not isinstance(signals, list):
        return errors + ["signals is not a list"]
    ids: set[str] = set()
    for row in signals:
        sid = str((row or {}).get("signal_id") or "")
        where = f"signal {sid or '?'}"
        if not sid or sid in ids:
            errors.append(f"{where}: missing or duplicate signal_id")
        ids.add(sid)
        if row.get("product_id") not in covered:
            errors.append(f"{where}: product {row.get('product_id')!r} is not covered by any source")
        if row.get("counted") is not False:
            errors.append(f"{where}: a signal is never a counted report (counted must be false)")
        if row.get("affects_verdict") is not False:
            errors.append(f"{where}: a signal never moves a verdict (affects_verdict must be false)")
        for field, allowed in (("kind", SIGNAL_KINDS), ("confirmation", CONFIRMATIONS),
                               ("regression", REGRESSION_STATES), ("state", SIGNAL_STATES),
                               ("confidence", CONFIDENCES)):
            if row.get(field) not in allowed:
                errors.append(f"{where}: {field} {row.get(field)!r} is not one of {sorted(allowed)}")
        if not str(row.get("source_url") or "").startswith("https://"):
            errors.append(f"{where}: no https source link")
        for field in ("source_published_at", "source_edited_at", "fresh_until", "first_seen_at", "last_seen_at"):
            if _parse_ts(row.get(field)) is None:
                errors.append(f"{where}: {field} is not a timestamp")
        if row.get("version_scope") == "named_version" and not row.get("named_version"):
            errors.append(f"{where}: version-scoped without a version")
        if row.get("version_scope") == "product" and row.get("named_version"):
            errors.append(f"{where}: product-scoped but carries a version")
        if row.get("state") == "active" and (row.get("state_reason") or row.get("closed_at")):
            errors.append(f"{where}: active but carries a close reason")
        if row.get("state") in ("resolved", "expired"):
            if row.get("state_reason") not in CLOSE_REASONS or _parse_ts(row.get("closed_at")) is None:
                errors.append(f"{where}: closed without a recorded reason and time")
    return errors


def active_signals(doc: dict[str, Any], product_id: str) -> list[dict[str, Any]]:
    return [row for row in (doc or {}).get("signals") or []
            if row.get("product_id") == product_id and row.get("state") == "active"]
