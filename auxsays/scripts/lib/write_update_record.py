"""Write Jekyll Markdown update records from normalized official source data."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any
import yaml

from . import maturity
from . import notes_known_issue
from .patch_identity import (
    REASON_BUILD_MISSING, REASON_FILENAME_BUILD_MISMATCH, InconsistentBuildIdentity,
    assert_build_identity, identity_build, is_build_aware, patch_display_label, permalink_path,
    record_version_slug,
)
from .normalize import (
    slugify,
    utc_now,
    summarize,
    normalize_release_notes_body,
    split_front_matter,
    atomic_write_text,
)

DEFAULT_CONSENSUS = "Insufficient data"

# What a patch with ZERO accepted patch-specific reports says in public. Named because it is also the
# state a record must be RETURNED to when its accepted population empties -- see
# lib.report_counts.reconcile_record_counts, which retracts count projections against this exact text
# so a record can never keep claiming reports it no longer has.
DEFERRED_CONSENSUS_REPORT = ("Confirmed patch-specific consensus collection is deferred. "
                             "This page currently reflects official-source ingestion only.")


def deferred_quick_verdict(software: str, version: str) -> str:
    """The headline verdict for a patch with ZERO accepted reports.

    Named for the same reason as DEFERRED_CONSENSUS_REPORT: it is also the state a record must
    be RETURNED to when its accepted population empties. On products whose coherence branch
    writes a count into this field -- obs-studio does, via "has N user reports found" -- leaving
    the old sentence behind republishes a number the record no longer stands behind."""
    return (f"{software} {version} has an official AUXSAYS record. Confirmed patch-specific "
            "consensus is deferred until the consensus refresh pipeline is active.")

# Official-source Release Health issue signals: deterministic counts produced by an
# adapter from a vendor status page. Surfaced in the UI as OFFICIAL vendor status,
# kept strictly separate from consensus/user-report fields (never derived from
# reports, never populate complaint_themes, never touch known_issues_present).
OFFICIAL_ISSUE_FIELDS = (
    "official_known_issues_present",
    "official_active_issue_count",
    "official_resolved_issue_count",
    "official_safeguard_hold_count",
)

# The Release Health roll-up rows the body's 6-bullet display cap cuts, as identifiers only, and the adapter's
# statement that the stored list is complete (adapters/microsoft_release_health.py). Kept on a record only while
# something IS cut: an empty incoming list removes both, so a list that shrinks back under the cap never leaves stale
# rows beside a body that no longer refers to them, and a record whose roll-up fits the cap never gains the keys.
OFFICIAL_ISSUE_ROW_FIELDS = (
    "official_issue_rows_beyond_display",
    "official_issue_list_complete",
)
# The adapter's roll-up header and its display marker ("- …and N more known issue(s) ..."): the stored rows are kept
# only while the stored body carries both, with N equal to the number of rows stored.
_ROLLUP_HEADER_RE = re.compile(r"^Microsoft Release Health status \(official\) for ", re.M)
_ROLLUP_MORE_RE = re.compile(r"^- …and (\d+) more known issue", re.M)


def _body_cuts_rows(body: Any, rows: Any) -> bool:
    """True when `body` carries a Release Health roll-up whose display marker says exactly len(rows) rows were cut."""
    text = str(body or "")
    header = _ROLLUP_HEADER_RE.search(text)
    more = _ROLLUP_MORE_RE.search(text, header.end()) if header else None
    return bool(more) and isinstance(rows, list) and bool(rows) and int(more.group(1)) == len(rows)


# The writer's generic default for a record whose adapter supplied no update type.
DEFAULT_UPDATE_TYPE = "official-source"

# Structured Windows current-patch identity supplied by the release-health adapter.
# Emitted/refreshed only when the adapter provides them, so non-Windows records never
# carry these keys. Unlike frozen prose (official_summary/release_summary), these MUST
# advance when the current KB/build changes so consensus counting always gates Windows
# user reports against the record's live patch identity (never a stale KB/build).
WINDOWS_IDENTITY_FIELDS = (
    "target_feature_version",
    "target_kb",
    "target_os_build",
    "target_release_date",
)

# Structured Microsoft 365 Apps (Office) app-release identity, supplied by the office
# adapter's app-attribution parser. Opt-in: only app-attributed records (e.g. PowerPoint)
# carry these; the suite update-history lane keeps channel/build in prose only.
OFFICE_APP_IDENTITY_FIELDS = (
    "target_channel",
    "target_build",
    "target_app_version",
)

# Structured Adobe Acrobat identity, supplied by the shared adobe_acrobat adapter. Opt-in:
# only Acrobat records carry these, and they are never inferred across edition/track/
# platform (fail-closed when any of them cannot be established from the official source).
ACROBAT_IDENTITY_FIELDS = (
    "target_track",
    "target_platform",
    "target_version",
    "security_bulletin_id",
)

# The Teams lane tracks ONE identity out of the many on Microsoft's version-history page, and the
# edition is a third of it: New Teams and Classic Teams ship different builds on the same day for
# the same platform and cloud. The adapter has always emitted `teams_edition`, but this allow-list
# is what reaches disk, and the field was in none of the tuples -- so every written Teams record
# carried platform and channel and silently dropped the edition. `test_teams_record_cleanup.py`
# asserts the full three-part contract on each record, which was green only because zero Teams
# records existed; activation would have made it red and invited someone to delete real records.
TEAMS_IDENTITY_FIELDS = (
    "teams_edition",
)

# NVIDIA driver records: the family NVIDIA named the driver under, its branch, NVIDIA's download id
# (provenance, not identity -- identity is product_id + update_version), the precision of the
# release date NVIDIA gives, and where the record came from and under what authority. Written to
# front matter only; no layout renders them. Same lesson as teams_edition: a field an adapter emits
# reaches disk only if it is listed here.
NVIDIA_DRIVER_FIELDS = (
    "driver_family",
    "driver_branch",
    "nvidia_download_id",
    "release_date_precision",
    "source_origin",
    "collection_method",
    "collection_authorization",
)

# Explicit cross-product applicability: the list of product_ids one official item applies
# to, plus a human label. Opt-in. Lets a single official item feed several app pages while
# preserving a common source identity and an auditable applicability list (never blind
# duplication of the same item as two unrelated patches).
APPLICABILITY_FIELDS = (
    "applicability",
    "applies_to_label",
)

# What the VENDOR's own release notes said about this app for this exact build. This is official
# capture metadata -- a statement about what the source was found to say -- not a claim about the
# software. ``not_documented_by_source`` deliberately mirrors ``not_provided_by_source``: it says
# Microsoft published nothing app-specific for this build, and it must NEVER be read or rendered as
# "there were no changes for this app". Those are different claims.
OFFICE_APP_ATTRIBUTION_FIELDS = (
    "official_app_attribution",
    "official_app_attribution_label",
)

ATTRIBUTION_NOT_DOCUMENTED = "not_documented_by_source"
ATTRIBUTION_SUITE_WIDE = "suite_wide_by_source"
ATTRIBUTION_APP_NAMED = "app_named_by_source"
ATTRIBUTION_APP_NAMED_AND_SUITE_WIDE = "app_named_and_suite_wide_by_source"

# Strength order. A refresh may only ever move UP this ladder.
#
# Precedent: ``official_patch_notes_capture_status`` is already a strengthening-only ratchet -- a
# strong capture status is never overwritten by a failed observation, and the per-run truth lives in
# the bounded ``official_source_attempts`` ledger instead. Attribution is the same kind of fact, and
# the observation channel is just as lossy (a regex over a long multi-version HTML page, fetched
# under a byte cap). "Not observed this run" must not erase "observed last run", because a build's
# release notes are a historical fact about one immutable build, not a live pointer like the Windows
# KB or an issue-lifecycle count -- the two field groups that legitimately DO accept downgrades.
ATTRIBUTION_RANK = {
    "": -1,
    ATTRIBUTION_NOT_DOCUMENTED: 0,
    ATTRIBUTION_SUITE_WIDE: 1,
    ATTRIBUTION_APP_NAMED: 2,
    ATTRIBUTION_APP_NAMED_AND_SUITE_WIDE: 3,
}

ATTRIBUTION_LABELS = {
    ATTRIBUTION_NOT_DOCUMENTED: "Not documented in the official release notes for this build",
    ATTRIBUTION_SUITE_WIDE: "Documented as an all-apps (suite-wide) change",
    ATTRIBUTION_APP_NAMED: "Named in the official release notes",
    ATTRIBUTION_APP_NAMED_AND_SUITE_WIDE: "Named in the official notes, plus an all-apps change",
}

# All opt-in structured identity/applicability fields the official adapters may supply.
#
# Attribution is deliberately NOT in this tuple: the loop that consumes it advances on any change,
# which would silently downgrade a record the moment one parse failed to see the app block.
OPTIONAL_STRUCTURED_FIELDS = (
    OFFICE_APP_IDENTITY_FIELDS + ACROBAT_IDENTITY_FIELDS + TEAMS_IDENTITY_FIELDS
    + APPLICABILITY_FIELDS + NVIDIA_DRIVER_FIELDS
)


def _shrinks_applicability(existing: Any, incoming: Any) -> bool:
    """True when the incoming applicability list drops product ids the record already claims."""
    if not isinstance(existing, list) or not isinstance(incoming, list):
        return False
    return bool(set(existing) - set(incoming))


def attribution_rank(value: Any) -> int:
    return ATTRIBUTION_RANK.get(str(value or "").strip(), -1)


def attribution_label(value: Any) -> str:
    return ATTRIBUTION_LABELS.get(str(value or "").strip(), "")


def _file_size_status(record: dict[str, Any]) -> str:
    if record.get("file_size"):
        return "captured"
    if record.get("file_size_status"):
        return str(record.get("file_size_status"))
    if record.get("file_size_note"):
        return "not_provided_by_source"
    return "pending_adapter_support"

def record_slug(record: dict[str, Any]) -> str:
    """Filename version component. Build-aware products append their exact build so two builds
    under one YYMM cannot collide on one filename; every other product is unchanged."""
    version = record.get("version") or record.get("title") or record.get("record_id")
    return record_version_slug(version, record.get("target_build"), record.get("product_id"))

class MissingPublicationDate(ValueError):
    """Raised when a record reaches the writer with no establishable publication date.

    The writer used to substitute `utc_now()` in two places -- the filename slug here and the
    front-matter `update_published_at` below. That is not a default; it is a fabrication, and it
    is indistinguishable downstream from a real vendor date: it renders as "Released <today>",
    sorts as the newest patch on the homepage and the feed, and feeds every freshness comparison.

    Every adapter that can fail to read a date now drops the candidate instead, so nothing should
    ever reach this. It is a backstop, and it is loud on purpose: a silent substitution is how the
    problem survived in the first place.
    """


class InvalidPublicationDate(MissingPublicationDate):
    """Raised when a record's publication date is present but not ISO (YYYY-MM-DD...).

    The filename is the date's first ten characters, so "November 18, 2026" wrote the file
    "November 1-netlify-....md" (3c107ec0, 2026-11-26): a malformed name, a non-ISO
    `update_published_at`, and a picker no longer in date order. patch_ingest refuses such a record
    per record, with a logged reason, before it reaches here; this is the writer's own backstop."""


_ISO_PUBLISHED_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:$|[T ])")


def publication_date_problem(record: dict[str, Any]) -> str:
    """Why this record's `published_at` cannot be written, or "" when it can.

    Accepted: "YYYY-MM-DD" alone or followed by "T..." (or a space) where YYYY-MM-DD is a real calendar date.
    Everything else -- empty, "November 18, 2026", "2026-02-30" -- is a reason string."""
    published = str(record.get("published_at") or "").strip()
    if not published:
        return "missing publication date"
    m = _ISO_PUBLISHED_RE.match(published)
    if not m:
        return "non-ISO publication date %r" % published
    try:
        dt.date.fromisoformat(m.group(1))
    except ValueError:
        return "impossible publication date %r" % published
    return ""


def _require_published(record: dict[str, Any]) -> str:
    published = str(record.get("published_at") or "").strip()
    if not published:
        raise MissingPublicationDate(
            "record %r (%s) has no publication date; an adapter must drop an undated candidate "
            "rather than let the writer invent one"
            % (record.get("record_id") or record.get("version"), record.get("product_id")))
    problem = publication_date_problem(record)
    if problem:
        raise InvalidPublicationDate(
            "record %r (%s): %s; the filename and update_published_at must start YYYY-MM-DD"
            % (record.get("record_id") or record.get("version"), record.get("product_id"), problem))
    return published


# An adapter that reads its date from the vendor's own LISTED day says so in `published_at_basis`.
# Only such a date may correct a stored one on refresh: a date read from a timestamp, a feed or a
# page heading is not stated by the vendor as the release day, so it never moves a published record.
LISTED_DATE_BASIS = "vendor_listed_date"
RELEASE_EVENT_LABELS = frozenset({"Published", "Update released"})
_RELEASE_DATE_LINE = "Release date: "


def correct_publication_date(front: dict[str, Any], published: Any) -> dict[str, str] | None:
    """Move a record's publication date to ``published`` in every place the writer put it.

    Returns ``{"from": old_day, "to": new_day}`` when ``front`` changed, None when it already held
    that day. Three places carry the day, and they must not disagree:
      * ``update_published_at``;
      * the release event in ``status_events`` (label Published or Update released, at the old day);
      * the official notes' own "Release date: <day>" line, ONLY when it states the old day.
    Neither the filename nor the permalink moves: the permalink is explicit, the filename is quoted
    by audit receipts, and ``_matching_existing_path`` finds the record by identity, not by name.
    """
    new = str(published or "").strip()
    problem = publication_date_problem({"published_at": new})
    if problem:
        raise InvalidPublicationDate(f"refusing to correct a publication date to {new!r}: {problem}")
    new_day = new[:10]
    old = str(front.get("update_published_at") or "").strip()
    old_day = old[:10]
    if old_day == new_day:
        return None
    front["update_published_at"] = f"{new_day}T00:00:00Z"
    events = front.get("status_events")
    if isinstance(events, list) and old_day:
        for event in events:
            if (isinstance(event, dict) and str(event.get("label") or "") in RELEASE_EVENT_LABELS
                    and str(event.get("at") or "")[:10] == old_day):
                event["at"] = f"{new_day}T00:00:00Z"
                break
    body = front.get("official_patch_notes_body")
    if isinstance(body, str) and old_day:
        lines = body.split("\n")
        for index, line in enumerate(lines):
            if line.strip() == _RELEASE_DATE_LINE + old_day:
                lines[index] = line.replace(old_day, new_day)
                front["official_patch_notes_body"] = "\n".join(lines)
                break
    return {"from": old_day, "to": new_day}


def output_path(output_dir: Path, record: dict[str, Any]) -> Path:
    published = _require_published(record)
    date_slug = published[:10]
    product_slug = slugify(record.get("software") or record.get("product_id"))
    return output_dir / f"{date_slug}-{product_slug}-{record_slug(record)}.md"


def _front_matter(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    front, body = split_front_matter(text)
    if front is None:
        return {}, text
    data = yaml.safe_load(front) or {}
    return data if isinstance(data, dict) else {}, body


def _dump_record(front: dict[str, Any], body: str = "") -> str:
    return "---\n" + yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=120) + "---\n" + body


def _matching_existing_path(output_dir: Path, record: dict[str, Any]) -> Path | None:
    """The existing record this incoming record refreshes, or None to create a new one.

    The exact canonical filename is tried first. The scan below exists because that filename embeds
    the publication DATE: when a vendor corrects a release date the expected name changes, and
    without the scan the same patch would be written twice. It matches on identity, not on filename.

    For a BUILD-AWARE product the identity includes the exact build. Matching on version alone here
    meant an incoming sibling build resolved to a DIFFERENT build's record and refreshed it --
    ``target_build`` advanced to the sibling while the filename and permalink stayed behind, leaving
    a record whose declared build no longer matched the evidence keyed to it. Version-only products
    are unaffected: their build slot is always '' on both sides, so the comparison is a no-op and
    date-drift refresh behaves exactly as it always has."""
    expected = output_path(output_dir, record)
    if expected.exists():
        return expected

    product_id = str(record.get("product_id") or "").strip()
    version = str(record.get("version") or record.get("update_version") or "").strip()
    if not product_id or not version:
        return None

    build_aware = is_build_aware(product_id)
    incoming_build = identity_build(record, product_id)
    incoming_url = _incoming_entry_url(record)
    url_holders: list[tuple[Path, dict[str, Any]]] = []
    # One pass serves both matches: a version match returns at once; the entry-URL candidates are
    # only consulted when no record of this product carries the version.
    for path in sorted(output_dir.glob("*.md")):
        front, _ = _front_matter(path)
        if str(front.get("product_id") or "").strip() != product_id:
            continue
        if str(front.get("update_version") or "").strip() == version:
            if build_aware and identity_build(front, product_id) != incoming_build:
                continue  # a sibling build is a DIFFERENT patch, never this record
            return path
        if incoming_url and incoming_url in _record_entry_urls(front):
            url_holders.append((path, front))
    return _matching_entry_url_path(record, url_holders)


# Adapters whose `version` IS the vendor's entry title, and whose `source_url` is the entry's own
# page (one URL per entry). Only these may be matched by URL: a retitled entry keeps its URL.
ENTRY_URL_SOURCE_TYPES = frozenset({"rss-feed", "html-changelog"})


def _entry_url_key(value: Any) -> str:
    return str(value or "").strip().rstrip("/")


def _record_entry_urls(front: dict[str, Any]) -> set[str]:
    return {_entry_url_key(front.get("official_patch_notes_source_url")),
            _entry_url_key(front.get("update_source_url"))} - {""}


def _incoming_entry_url(record: dict[str, Any]) -> str:
    """The incoming record's own entry URL when it may identify the entry, else ''.

    Gated narrowly, because a shared URL would merge DIFFERENT patches: only the per-entry adapters
    (ENTRY_URL_SOURCE_TYPES), and never when the incoming URL is the product's listing URL
    (`official_url`) -- an rss item with no link falls back to it, and Microsoft 365 Apps /
    PowerPoint records all cite one shared release-notes page. Those types are never rss-feed or
    html-changelog, and the listing-URL guard refuses the shared page regardless."""
    source_type = str(record.get("official_source_type") or record.get("source_type") or "").strip()
    if source_type not in ENTRY_URL_SOURCE_TYPES:
        return ""
    incoming = _entry_url_key(record.get("source_url"))
    if not incoming or incoming == _entry_url_key(record.get("official_url")):
        return ""
    return incoming


def _day(value: Any) -> str:
    return str(value or "").strip()[:10]


def _matching_entry_url_path(record: dict[str, Any], url_holders: list[tuple[Path, dict[str, Any]]]) -> Path | None:
    """The existing record of the SAME product whose source URL is the incoming entry's own URL.

    For changelog feeds the record identity is the vendor's headline, so when a vendor edits a
    headline the version scan finds nothing and the same entry was written a second time under the
    new title. The entry URL does not change with the headline, so it identifies the entry -- but
    only while it really is one entry's URL. The generic html_changelog adapter keeps any same-host
    /changelog/, /release-notes/ or /releases/ link, so a stable alias (/releases/latest) can stand
    in for every entry; matching on it would make each new version overwrite the previous record.
    Two guards keep a URL match to a retitle:
      * exactly ONE record of the product holds the URL (two holders mean the URL is not unique);
      * that record's publication DAY equals the incoming entry's day (a retitle keeps its date; a
        new entry behind an alias does not)."""
    if len(url_holders) != 1:
        return None
    path, front = url_holders[0]
    incoming_day = _day(record.get("published_at"))
    if not incoming_day or _day(front.get("update_published_at")) != incoming_day:
        return None
    return path


def existing_record_versions(output_dir: Path, product_id: str) -> set[str]:
    """Every `update_version` already recorded for ``product_id`` in ``output_dir`` (one scan).

    Used by create-only candidates (board discovery): the same product+version identity
    `_matching_existing_path` refreshes on, read once per run instead of once per candidate."""
    product_id = str(product_id or "").strip()
    found: set[str] = set()
    if not product_id or not output_dir.is_dir():
        return found
    for path in sorted(output_dir.glob("*.md")):
        front, _ = _front_matter(path)
        if str(front.get("product_id") or "").strip() == product_id:
            version = str(front.get("update_version") or "").strip()
            if version:
                found.add(version)
    return found


def _useful_body(value: Any) -> str:
    body = normalize_release_notes_body(value or "").strip()
    lowered = body.lower()
    placeholders = (
        "no official release-note body was captured",
        "no official release body was returned",
        "official source linked, but full patch-note body has not been captured yet",
    )
    if not body or any(marker in lowered for marker in placeholders):
        return ""
    return body


def _capture_status(record: dict[str, Any], *, body: str) -> str:
    if not body:
        return str(record.get("capture_status") or "official-source-linked-body-not-captured")
    if record.get("captured_from_fallback"):
        return "captured-from-fallback"
    return str(record.get("capture_status") or "captured-from-primary")


def _public_version_label(record: dict[str, Any], version: Any) -> str:
    """Public label for a patch: 'X' normally, 'X (Build Y)' for a build-aware product.

    Several builds ship under one marketing version, so a version-only label made sibling pages
    indistinguishable -- same title, same feed card, same meta description, four different verdicts.
    """
    build = identity_build(record, record.get("product_id"))
    return f"{version} (Build {build})" if build else str(version)


# WHOSE NOTES A RECORD HOLDS. Some vendors publish one version's notes per platform, and a record
# built from the macOS article must say it holds the macOS notes -- not that the version is
# macOS-only, which the article does not establish. A closed vocabulary, checked on create AND
# refresh rather than copied verbatim like OPTIONAL_STRUCTURED_FIELDS, so an adapter bug cannot
# publish free text. Not `target_platform`: that is part of other products' structured identity.
# `windows_macos` means the official notes document THIS version for both (installer evidence); it
# adds no title suffix, because notes for both platforms are what an unsuffixed title already reads
# as. Only the single-platform values are spelled out in titles.
NOTES_PLATFORM_LABELS = {"windows": "Windows", "macos": "macOS"}
NOTES_PLATFORMS = frozenset(NOTES_PLATFORM_LABELS) | {"windows_macos"}
# How the platform was established, so every label can be audited back to its evidence.
NOTES_PLATFORM_BASES = frozenset({"title_token", "installer_downloads"})


def notes_platform(value: Any) -> str:
    """The checked platform value, or '' for anything outside the vocabulary."""
    candidate = str(value or "").strip().lower()
    return candidate if candidate in NOTES_PLATFORMS else ""


def notes_platform_basis(value: Any) -> str:
    candidate = str(value or "").strip().lower()
    return candidate if candidate in NOTES_PLATFORM_BASES else ""


def public_titles(software: Any, company: Any, label: str, platform: str) -> dict[str, str]:
    """The four public title fields, for create and refresh alike.

    One builder, so a refresh can recognise titles in exactly the generated form and relabel only
    those. The platform is STORED in the titles rather than composed in a template because the SEO
    <title> and og:title come from front-matter `title` alone.
    """
    notes = f"{NOTES_PLATFORM_LABELS[platform]} release notes" if platform in NOTES_PLATFORM_LABELS else ""
    headline = f"{software} {label}" + (f" — {notes}" if notes else "")
    return {
        "title": f"{software} {label} official update breakdown" + (f" ({notes})" if notes else ""),
        "description": (f"Official {software} update record captured from {company} for {label}"
                        + (f" ({notes})" if notes else "") + "."),
        "update_feed_title": headline,
        "update_detail_title": headline,
    }


def _official_source_attempt(record: dict[str, Any], checked_at: str, *, body: str, checksums_body: str) -> dict[str, Any]:
    source_url = record.get("source_url") or record.get("official_patch_notes_source_url") or record.get("official_url") or ""
    attempt = {
        "at": checked_at,
        "url": source_url,
        "status": _capture_status(record, body=body),
        "body_captured": bool(body),
        "checksums_captured": bool(checksums_body),
    }
    # What THIS observation saw for app attribution. The headline field only ratchets upward, so
    # without this the run that saw a weaker state left no trace at all and the refusal to downgrade
    # was unauditable -- an operator could not tell a lossy parse from a vendor rewording.
    observed = str(record.get("official_app_attribution") or "").strip()
    if observed:
        attempt["app_attribution_observed"] = observed
    return attempt

def build_front_matter(record: dict[str, Any]) -> dict[str, Any]:
    version = record.get("version") or record.get("title") or "Update"
    version_slug = record_slug(record)
    software = record.get("software") or record.get("product_id")
    company = record.get("company") or record.get("company_id")
    published = _require_published(record)
    checked_at = record.get("source_last_checked") or record.get("_source_checked_at") or utc_now()
    source_url = record.get("source_url") or record.get("official_url")
    body = normalize_release_notes_body(record.get("body") or "No official release-note body was captured.")
    useful_body = _useful_body(body)
    checksums_body = record.get("checksums_body") or ""
    summary = record.get("summary") or summarize(body)
    report_count = int(record.get("report_count") or record.get("update_report_count") or 0)
    consensus_label = record.get("consensus_label") or record.get("update_consensus_label") or DEFAULT_CONSENSUS
    consensus_confidence = record.get("consensus_confidence") or record.get("update_consensus_confidence") or "Low"
    # Maturity is DERIVED from the count by the one authority, never trusted from the caller. Create
    # used to copy each axis verbatim when supplied, so an adapter could open a record claiming
    # `consensus_live` at zero reports. A supplied value that disagrees is refused, the same rule the
    # attribution label below follows; a supplied value that agrees is redundant and harmless.
    derived_maturity = maturity.maturity_for(report_count).axes()
    conflicting = {axis: record.get(axis) for axis in maturity.AXES
                   if record.get(axis) not in (None, "") and str(record.get(axis)) != derived_maturity[axis]}
    if conflicting:
        raise ValueError(f"Refusing caller-supplied maturity {conflicting} for a record with "
                         f"{report_count} report(s): maturity is derived by lib.maturity, never "
                         "supplied by an adapter.")
    consensus_status = derived_maturity["consensus_collection_status"]
    evidence_state = derived_maturity["evidence_state"]
    evidence_state_label = derived_maturity["evidence_state_label"]
    intelligence_stage = derived_maturity["intelligence_stage"]
    official_sources = record.get("official_sources") or []
    official_source_type = record.get("official_source_type") or record.get("source_type") or "official-source"
    official_note_status = record.get("official_note_status") or ("release_notes_captured" if official_source_type in {"release_notes", "fixed_issues", "security_advisory", "changelog"} else "official_source_captured")
    official_note_label = record.get("official_note_label") or ("Official release notes" if official_source_type == "release_notes" else "Official source summary")
    # Build-aware products name the exact patch even at zero reports: 64 Windows records would
    # otherwise each publish "Windows 11 25H2 has an official AUXSAYS record", one sentence
    # for 23 different cumulative updates.
    quick_verdict = record.get("quick_verdict") or deferred_quick_verdict(
        software, patch_display_label(version, record.get("target_build"), record.get("product_id")))
    consensus_report = record.get("consensus_report") or DEFERRED_CONSENSUS_REPORT
    known_issues_present = record.get("known_issues_present")
    if known_issues_present is None and record.get("complaint_themes"):
        known_issues_present = True
    status_events = record.get("status_events") or [
        {"at": published, "label": "Published", "note": "Official source entry detected."},
        {"at": utc_now(), "label": consensus_label, "note": "AUXSAYS official-ingestion record initialized."},
    ]
    platform = notes_platform(record.get("official_notes_platform"))
    titles = public_titles(software, company, _public_version_label(record, version), platform)
    front = {
        "layout": "aux-update",
        "title": titles["title"],
        "description": titles["description"],
        # Canonical public URL. Version-only products keep the established four-segment shape;
        # a build-aware product gains one exact-build segment, so two builds under one YYMM are
        # two distinct public pages instead of silently sharing one.
        "permalink": permalink_path(record["company_id"], record["product_id"], version,
                                    record.get("target_build")),
        "update_entry": True,
        "company_id": record["company_id"],
        "product_id": record["product_id"],
        "update_brand_id": record["product_id"],
        "update_product": software,
        "update_category": record.get("category") or "creator-software",
        "update_type": record.get("update_type") or DEFAULT_UPDATE_TYPE,
        "update_source_name": company,
        "update_source_url": source_url,
        "update_download_url": record.get("download_url") or "",
        "update_version": str(version),
        "update_logo_text": record.get("logo_text") or str(software)[:3].upper(),
        "update_published_at": published,
        "update_last_checked": checked_at,
        "source_last_checked": checked_at,
        "official_body_last_checked": checked_at,
        "record_last_updated": checked_at,
        "patch_file_size": record.get("file_size") or "",
        "patch_file_size_note": record.get("file_size_note") or "",
        "patch_file_size_status": _file_size_status(record),
        "update_status": "current",
        "update_feed_title": titles["update_feed_title"],
        "update_detail_title": titles["update_detail_title"],
        "update_consensus_label": consensus_label,
        "update_report_count": report_count,
        "update_consensus_confidence": consensus_confidence,
        "quick_verdict": quick_verdict,
        "official_summary": record.get("official_summary") or f"{company} published {software} {version}.",
        "release_summary": summary,
        "consensus_report": consensus_report,
        "evidence_state": evidence_state,
        "evidence_state_label": evidence_state_label,
        "intelligence_stage": intelligence_stage,
        "official_source_captured": bool(source_url or body),
        "confirmed_patch_specific_report_count": report_count,
        "evidence_last_checked": record.get("evidence_last_checked") or record.get("consensus_last_checked") or "",
        "known_issues_present": known_issues_present,
        "consensus_collection_status": consensus_status,
        "consensus_match_policy": "confirmed_patch_specific_reports_v1",
        "consensus_match_policy_label": "Confirmed patch-specific reports only",
        "consensus_report_count_label": "confirmed patch-specific reports",
        "consensus_report_weighting": "equal_per_confirmed_report",
        "consensus_low_context_policy": "excluded",
        "complaint_themes": record.get("complaint_themes") or [],
        "status_events": status_events,
        "official_patch_notes_source_type": official_source_type,
        "primary_official_source": record.get("primary_official_source") or record.get("official_url") or source_url,
        "fallback_official_sources": record.get("fallback_official_sources") or [],
        "official_patch_notes_capture_status": _capture_status(record, body=useful_body),
        "official_patch_notes_source_url": record.get("official_patch_notes_source_url") or source_url,
        "official_note_status": official_note_status,
        "official_note_label": official_note_label,
        "official_source_type": official_source_type,
        "official_source_classification_note": record.get("official_source_classification_note") or "Official vendor sources are classified before display so feature summaries, release notes, fixed issues, and vendor announcements are not mislabeled.",
        "official_sources": official_sources,
        "official_source_attempts": [_official_source_attempt(record, checked_at, body=useful_body, checksums_body=checksums_body)],
        "official_patch_notes_body": useful_body,
        "official_checksums_body": checksums_body,
        "official_checksums_capture_status": "captured-from-official-release" if checksums_body else "not-present",
    }
    # Emit official Release Health issue counts only when the adapter supplied them;
    # non-issue records (M365/Teams/etc.) never carry these keys.
    for field in OFFICIAL_ISSUE_FIELDS:
        if record.get(field) is not None:
            front[field] = record[field]
    if record.get(OFFICIAL_ISSUE_ROW_FIELDS[0]):
        for field in OFFICIAL_ISSUE_ROW_FIELDS:
            front[field] = record.get(field)
    # Structured Windows current-patch identity (only present on Windows release-health records).
    for field in WINDOWS_IDENTITY_FIELDS:
        if record.get(field) is not None:
            front[field] = record[field]
    # Structured Office/Acrobat identity + explicit applicability (only present when the
    # app-attribution / Acrobat adapters supply them). Additive; other records never carry these.
    for field in OPTIONAL_STRUCTURED_FIELDS:
        if record.get(field) is not None:
            front[field] = record[field]
    # Official app attribution. Emitted on CREATE here and ratcheted on REFRESH in
    # refresh_existing_record -- both halves are required, or a field that only ever appears at
    # creation would be frozen forever, and one that only ever appears on refresh would never
    # appear at all.
    # Vocabulary-checked on CREATE too. The refresh ratchet rejects anything outside the ladder,
    # but create copied the incoming value verbatim -- so an adapter bug could have written a
    # free-text claim (including the substantive-negative one this field exists to avoid) straight
    # into front matter. The label is always derived, never trusted from the caller.
    attribution = str(record.get("official_app_attribution") or "").strip()
    if attribution_rank(attribution) >= 0:
        front["official_app_attribution"] = attribution
        front["official_app_attribution_label"] = attribution_label(attribution)
    if platform:
        front["official_notes_platform"] = platform
        basis = notes_platform_basis(record.get("official_notes_platform_basis"))
        if basis:
            front["official_notes_platform_basis"] = basis
    # A known issue the vendor's own GitHub release notes declare for THIS release (AUX-125). Derived
    # from the body this record stores, never taken from the caller, and refreshed in
    # refresh_existing_record from the merged body -- so the field cannot disagree with the notes on
    # the page. Not an issue count, not a Release Health field, not the user-report known_issues_present.
    if notes_known_issue.is_github_release(front) and notes_known_issue.field_value(useful_body, version):
        front[notes_known_issue.FIELD] = notes_known_issue.DECLARED
    return front


def _assert_record_consistent(path: Path, front: dict[str, Any]) -> None:
    """Refuse a record whose target_build, canonical permalink and canonical filename disagree.

    Uses the identity authority's shared rule -- the same one the consensus lane's ownership
    validator delegates to -- so official ingestion and consensus cannot hold two different notions
    of a valid build-aware record."""
    assert_build_identity(
        front.get("product_id"), front.get("update_version"), front.get("target_build"),
        front.get("permalink"), path.name,
        detail=f"generated record {path.name}",
    )


def refresh_existing_record(path: Path, record: dict[str, Any]) -> tuple[Path, str]:
    existing, body_text = _front_matter(path)
    if not existing:
        return path, "skipped-unreadable"

    checked_at = str(record.get("source_last_checked") or record.get("_source_checked_at") or utc_now())
    incoming_body = _useful_body(record.get("body"))
    incoming_checksums = str(record.get("checksums_body") or "").strip()
    incoming_source_url = str(record.get("source_url") or record.get("official_patch_notes_source_url") or "").strip()
    incoming_download_url = str(record.get("download_url") or "").strip()
    original = dict(existing)
    material_changed = False

    existing["source_last_checked"] = checked_at
    existing["official_body_last_checked"] = checked_at
    existing.setdefault("primary_official_source", record.get("primary_official_source") or record.get("official_url") or incoming_source_url)
    existing.setdefault("fallback_official_sources", record.get("fallback_official_sources") or [])

    attempts = existing.get("official_source_attempts")
    if not isinstance(attempts, list):
        attempts = []
    attempts.append(_official_source_attempt(record, checked_at, body=incoming_body, checksums_body=incoming_checksums))
    existing["official_source_attempts"] = attempts[-5:]

    if incoming_source_url:
        if not existing.get("official_patch_notes_source_url"):
            existing["official_patch_notes_source_url"] = incoming_source_url
            material_changed = True
        if not existing.get("update_source_url"):
            existing["update_source_url"] = incoming_source_url
            material_changed = True
    if incoming_download_url and not existing.get("update_download_url"):
        existing["update_download_url"] = incoming_download_url
        material_changed = True

    # A date the vendor LISTS corrects the stored one (Blackmagic stored 8 releases one day late by
    # reading its timestamp in UTC). Any other basis, or none, never moves a published date.
    if str(record.get("published_at_basis") or "") == LISTED_DATE_BASIS and record.get("published_at"):
        if correct_publication_date(existing, record.get("published_at")):
            material_changed = True

    if incoming_body:
        if str(existing.get("official_patch_notes_body") or "").strip() != incoming_body:
            existing["official_patch_notes_body"] = incoming_body
            existing["official_patch_notes_capture_status"] = _capture_status(record, body=incoming_body)
            material_changed = True
        elif str(existing.get("official_patch_notes_capture_status") or "").strip() in {
            "",
            "partial-existing-record",
            "official-source-linked-body-not-captured",
            "official-source-parser-failed",
            "manual-watch-required",
        }:
            existing["official_patch_notes_capture_status"] = _capture_status(record, body=incoming_body)
            material_changed = True
    else:
        status = str(record.get("capture_status") or existing.get("official_patch_notes_capture_status") or "").strip()
        if status in {"", "partial-existing-record"}:
            existing["official_patch_notes_capture_status"] = "official-source-linked-body-not-captured"
            material_changed = True

    if incoming_checksums and str(existing.get("official_checksums_body") or "").strip() != incoming_checksums:
        existing["official_checksums_body"] = incoming_checksums
        existing["official_checksums_capture_status"] = "captured-from-official-release"
        material_changed = True

    # Vendor-declared known issue in GitHub release notes (AUX-125): follows the body this record now
    # stores, in BOTH directions. A vendor that adds a known-issue notice after publication sets the
    # field on the next refresh that captures the edit; one that removes it clears the field. Read
    # from the MERGED body, not the incoming one, so an observation whose body the block above refused
    # (a placeholder, a failed capture) cannot clear a notice the stored notes still carry. Written
    # only on change, so an unchanged record gains no churn from it.
    if notes_known_issue.is_github_release(existing) or notes_known_issue.is_github_release(record):
        wanted = notes_known_issue.field_value(existing.get("official_patch_notes_body"),
                                               existing.get("update_version") or record.get("version"))
        if wanted and existing.get(notes_known_issue.FIELD) != wanted:
            existing[notes_known_issue.FIELD] = wanted
            material_changed = True
        elif not wanted and notes_known_issue.FIELD in existing:
            existing.pop(notes_known_issue.FIELD)
            material_changed = True

    # Official Release Health issue counts change over time (active -> resolved), so
    # update-on-change (not setdefault). Only fields the incoming record supplied are
    # touched; a transient status-page miss leaves the last-known counts intact.
    for field in OFFICIAL_ISSUE_FIELDS:
        if field in record and record[field] is not None and existing.get(field) != record[field]:
            existing[field] = record[field]
            material_changed = True
    # The cut rows travel with the roll-up that cut them: replaced when supplied, removed when the incoming roll-up
    # cuts nothing, untouched when the adapter supplied no roll-up at all and the stored body still carries it.
    if isinstance(record.get(OFFICIAL_ISSUE_ROW_FIELDS[0]), list):
        if record[OFFICIAL_ISSUE_ROW_FIELDS[0]]:
            for field in OFFICIAL_ISSUE_ROW_FIELDS:
                if existing.get(field) != record.get(field):
                    existing[field] = record.get(field)
                    material_changed = True
        else:
            for field in OFFICIAL_ISSUE_ROW_FIELDS:
                if field in existing:
                    existing.pop(field)
                    material_changed = True
    # ...and removed whenever the body this record now stores no longer cuts exactly those rows: a record that stopped
    # being its line's newest is refreshed without a roll-up, its body is replaced, and rows left beside it would be
    # stale vendor-derived data that nothing on the page refers to.
    if any(field in existing for field in OFFICIAL_ISSUE_ROW_FIELDS) and not _body_cuts_rows(
            existing.get("official_patch_notes_body"), existing.get(OFFICIAL_ISSUE_ROW_FIELDS[0])):
        for field in OFFICIAL_ISSUE_ROW_FIELDS:
            if field in existing:
                existing.pop(field)
                material_changed = True

    # A record created before its source row's update type was carried holds the writer's generic default. The
    # release-health adapter now states what the row says (a type, or that the source states none), so that value
    # replaces the default -- and ONLY the default: a stored type is never rewritten by a later read.
    incoming_type = str(record.get("update_type") or "").strip()
    if (str(record.get("official_source_type") or "") == "release_health" and incoming_type
            and incoming_type != DEFAULT_UPDATE_TYPE
            and str(existing.get("update_type") or "").strip() == DEFAULT_UPDATE_TYPE):
        existing["update_type"] = incoming_type
        material_changed = True

    # Windows current-patch identity must track the live KB/build: update on change so a
    # build advance (KB-A/build-A -> KB-B/build-B) never leaves a stale target_* on the
    # record. Consensus counting gates Windows user reports against these fields, so a
    # stale value here would be exactly the rollover bug this sprint prevents.
    #
    # EXCEPT the build itself, once the product is build-aware. That in-place advance was the
    # right repair while ONE record tracked a whole servicing train and had to roll every Patch
    # Tuesday. Now one record IS one cumulative update: its build is its identity, fixed at
    # creation and stamped into its permalink and its filename. Advancing `target_os_build` here
    # would leave the page's own `target_build`, URL and filename saying build A while the fields
    # the counting gate actually reads say build B -- so A's counted reports would silently stop
    # counting and B's would land on A's page. A rollover is a NEW record now, not an edit to a
    # published one. Same shape as the PowerPoint sibling-build write guard.
    for field in WINDOWS_IDENTITY_FIELDS:
        if field not in record or record[field] is None or existing.get(field) == record[field]:
            continue
        if (field == "target_os_build" and is_build_aware(existing.get("product_id"))
                and str(existing.get("target_build") or "").strip()):
            raise InconsistentBuildIdentity(
                REASON_BUILD_MISSING if not str(record[field] or "").strip()
                else REASON_FILENAME_BUILD_MISMATCH,
                f"refresh would move {path.name} from build "
                f"{existing.get('target_build')!r} to {record[field]!r}; a new cumulative "
                "update needs its own record, not an edit to this one",
            )
        existing[field] = record[field]
        material_changed = True

    # Office/Acrobat structured identity + applicability advance on change so a channel/
    # build/track/version rollover never leaves a stale identity on the record.
    for field in OPTIONAL_STRUCTURED_FIELDS:
        if field in record and record[field] is not None and existing.get(field) != record[field]:
            if field in APPLICABILITY_FIELDS and _shrinks_applicability(
                    existing.get("applicability"), record.get("applicability")):
                # A re-parse that happened to match only the app block must not drop an
                # already-established suite-wide applicability. Widening is fine; narrowing is a
                # lost observation, not a vendor change. The LABEL is held back with the list --
                # protecting one and letting the other advance just desyncs them.
                continue
            existing[field] = record[field]
            material_changed = True

    # Official app attribution: strengthening-only ratchet (see ATTRIBUTION_RANK). A weaker
    # observation is recorded in the attempts ledger by the block above and never touches the
    # headline field, so one failed parse cannot downgrade a record.
    incoming_attr = str(record.get("official_app_attribution") or "").strip()
    existing_attr = str(existing.get("official_app_attribution") or "").strip()
    if incoming_attr and attribution_rank(incoming_attr) > attribution_rank(existing_attr):
        existing["official_app_attribution"] = incoming_attr
        existing["official_app_attribution_label"] = attribution_label(incoming_attr)
        material_changed = True
    elif existing_attr and not str(existing.get("official_app_attribution_label") or "").strip():
        # Equal rank never rewrites the value, so a record whose label is missing would keep an
        # unreadable state forever. Repair the derived label without touching the claim.
        existing["official_app_attribution_label"] = attribution_label(existing_attr)
        material_changed = True

    # Whose notes the record holds. Set when the incoming observation is new or different, and
    # KEPT when absent: refresh paths that rebuild a minimal record from front matter carry no
    # title, and must not read as "this record covers no particular platform".
    incoming_platform = notes_platform(record.get("official_notes_platform"))
    existing_platform = notes_platform(existing.get("official_notes_platform"))
    if (not incoming_platform and record.get("official_notes_body_captured") is True
            and str(existing.get("official_notes_platform_basis") or "") == "installer_downloads"):
        # The installers in the notes WERE the evidence, and this observation re-read the notes without
        # establishing joint coverage (the adapter then sends no platform): the label goes with its
        # evidence. Only an observation whose notes were actually captured may do this -- the adapter
        # substitutes the title for a missing body, so `incoming_body` alone cannot tell a re-read from
        # a failed one, and a lost body must not erase what an earlier capture established. A
        # title-token label is unaffected -- absent still means "keep" for it.
        existing.pop("official_notes_platform", None)
        existing.pop("official_notes_platform_basis", None)
        existing_platform = ""
        material_changed = True
    if incoming_platform and incoming_platform != existing_platform:
        existing["official_notes_platform"] = incoming_platform
        material_changed = True
    incoming_basis = notes_platform_basis(record.get("official_notes_platform_basis"))
    if (incoming_platform and incoming_basis
            and existing.get("official_notes_platform") == incoming_platform
            and existing.get("official_notes_platform_basis") != incoming_basis):
        existing["official_notes_platform_basis"] = incoming_basis
        material_changed = True
    # The public titles then follow the field, ONLY on a record that carries a valid platform, and
    # field by field: a title is relabelled when it is missing or still in a generated form (the
    # unlabelled one, or the one for the previous platform). That also repairs a record left
    # partially labelled. A curated or legacy title matches no generated form and is never
    # touched -- the field and the page's applicability line still land.
    platform = incoming_platform or existing_platform
    if platform:
        software = existing.get("update_product")
        company = existing.get("update_source_name")
        label = _public_version_label(record, existing.get("update_version") or record.get("version"))
        labelled = public_titles(software, company, label, platform)
        replaceable = [public_titles(software, company, label, "")]
        if existing_platform and existing_platform != platform:
            replaceable.append(public_titles(software, company, label, existing_platform))
        for key, value in labelled.items():
            current = existing.get(key)
            if current != value and (not current or any(current == form[key] for form in replaceable)):
                existing[key] = value
                material_changed = True

    if material_changed:
        existing["record_last_updated"] = checked_at

    # STRUCTURAL GATE. The merged record must describe ONE build. This catches both an already-
    # corrupt record on disk and any future path that lets an incoming build advance in place --
    # ``target_build`` is identity for a build-aware product, so it can never move while the
    # filename and permalink stay behind. Checked BEFORE the write, and before the unchanged
    # early-return: a record that is already inconsistent must be refused even when this refresh
    # would have changed nothing, otherwise the corruption is silently accepted every run.
    _assert_record_consistent(path, existing)

    if existing == original:
        return path, "unchanged"

    atomic_write_text(path, _dump_record(existing, body_text))
    return path, "refreshed" if material_changed else "freshness-updated"


def write_record(output_dir: Path, record: dict[str, Any], overwrite_existing: bool = False) -> tuple[Path, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = _matching_existing_path(output_dir, record) or output_path(output_dir, record)
    if path.exists() and not overwrite_existing:
        return refresh_existing_record(path, record)
    front = build_front_matter(record)
    # Same structural gate on the create path: nothing inconsistent is ever written.
    _assert_record_consistent(path, front)
    atomic_write_text(path, _dump_record(front))
    return path, "created"
