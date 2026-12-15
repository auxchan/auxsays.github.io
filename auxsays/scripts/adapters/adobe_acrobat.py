"""Shared Adobe Acrobat (Reader + Acrobat Pro) official release-notes adapter.

One config-driven adapter serves BOTH product identities (`adobe-acrobat-reader` and
`adobe-acrobat-pro`). Adobe Acrobat DC releases are versioned per DC track
(Continuous / Classic) and, by default, ship at the same DC version for both Acrobat
Reader and Acrobat (Pro). Attribution is therefore data-driven, not inferred:

- A release generates a record for a product ONLY when the source establishes that the
  release applies to that product. Default DC applicability is both Reader and Pro; an
  explicit "Reader only" / "Acrobat only" restriction in the release text narrows it.
  Reader-only and Pro-only notes never cross-contaminate.
- Continuous and Classic tracks are kept distinct; Windows and macOS are kept distinct.
- Fail closed: a release whose track, version, or release date cannot be established is
  skipped. A security advisory (APSB…) becomes a patch record ONLY when a concrete release
  identity (track + version + date) is established for it; a bare advisory number is stored
  as official security context, never inferred into a patch record on its own.
- Official ingestion only: never emits consensus/report fields, so write_update_record
  derives evidence_state=official_only.

The adapter exposes the standard `fetch(source, limit)` contract. Because the two product
sources point at the same official URL, the fetched HTML is memoized per-URL for the
lifetime of the process so a run never double-fetches the (slow) Adobe pages.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from lib.http import fetch_text
from lib.normalize import strip_tags, first_nonempty

# DC versions look like 24.005.20320 (Continuous) or 20.005.30748 (Classic 2020).
ACROBAT_VERSION_RE = re.compile(r"\b(\d{2}\.\d{3}\.\d{4,6})\b")
TRACK_RE = re.compile(r"\b(Continuous|Classic)\b", re.I)
# A heading that declares a release track this adapter cannot NAME (e.g. "Adobe Acrobat 2024
# Track"). It must not be silently ignored: leaving ``current_track`` at the previous section's
# value publishes that section's releases under the wrong track. Naming these tracks requires
# source evidence we do not have, so the heading clears the inherited track and its releases
# fail closed instead (see the track/version/date guard in _parse_records).
UNNAMED_TRACK_HEADING_RE = re.compile(r"\bTrack\b", re.I)
PLATFORM_WIN_RE = re.compile(r"\b(Windows|Win32|Win64)\b", re.I)
PLATFORM_MAC_RE = re.compile(r"\b(macOS|Mac ?OS|Macintosh)\b", re.I)
APSB_RE = re.compile(r"\bAPSB\d{2}-\d{2,3}\b", re.I)
# The ETK release notes write dates both in full ("January 5, 2026") and abbreviated ("Jan 5,
# 2026", "Sept 9, 2026", "Oct. 14, 2026") form. Accepting only full names silently discarded every
# abbreviated row: _date_from_text returned "" and the fail-closed guard in _parse_records dropped
# the release. "May" was the sole survivor because its abbreviation equals its full name.
DATE_MONTH_RE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?"
    r"|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
    r"\s+(\d{1,2}),\s+(20\d{2})",
    re.I,
)
DATE_ISO_RE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")
MONTHS = {
    "january": "01", "february": "02", "march": "03", "april": "04", "may": "05", "june": "06",
    "july": "07", "august": "08", "september": "09", "october": "10", "november": "11", "december": "12",
    # Abbreviated forms emitted by the same source ("sept" as well as "sep").
    "jan": "01", "feb": "02", "mar": "03", "apr": "04", "jun": "06", "jul": "07",
    "aug": "08", "sep": "09", "sept": "09", "oct": "10", "nov": "11", "dec": "12",
}
# A DATED release row whose build Adobe has not filled in: "26.002.2xxxx Planned update, Oct 06, 2026".
# ACROBAT_VERSION_RE cannot match it, and before K4 the row was dropped with no trace while the source
# read "Fetch succeeded." -- which is how Continuous 26.002.21996 (shipped 2026-10-06) never got a page.
# The vendor index and the release's own heading still carry the placeholder (2026-12-02); only that
# release's detail page names the builds, in its installer captions.
PLACEHOLDER_VERSION_RE = re.compile(r"\b(\d{2}\.\d{3}\.\d{0,5}[xX]{1,6})(?![\w.])")
# The installer tables on a release detail page: "Windows installers (32-bit) (26.002.21996)",
# "Macintosh installers (Unified) (26.002.22008)". The build is the LAST parenthesised group.
INSTALLER_BUILD_RE = re.compile(
    r"\b(Windows|Macintosh|macOS)\s+installers\b(?:\s*\([^()]*\))*?\s*\((\d{2}\.\d{3}\.\d{4,6})\)", re.I)
CAPTION_RE = re.compile(r"<caption\b[^>]*>(.*?)</caption>|<h[1-6]\b[^>]*>(.*?)</h[1-6]>", re.I | re.S)
# Many detail pages leave the build out of every caption ("Windows installers (32-bit)") and name it only
# in the installer FILE NAMES in the table under it: AcrobatDCUpd2500120531.msp is 25.001.20531. A file
# name is read only from the "Installer" column of a table whose caption declares a platform's installers,
# never from an "Install over" base, a link target, a navigation link or any other table.
TABLE_RE = re.compile(r"<table\b[^>]*>(.*?)</table>", re.I | re.S)
TABLE_ROW_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
TABLE_CELL_RE = re.compile(r"<t([hd])\b[^>]*>(.*?)</t\1>", re.I | re.S)
TABLE_CAPTION_RE = re.compile(r"<caption\b[^>]*>(.*?)</caption>", re.I | re.S)
INSTALLER_TABLE_RE = re.compile(r"^(Windows|Macintosh|macOS)\s+installers\b", re.I)
# A file name: a name part, the build's digits with no separators, optional "_MUI"-style suffixes, an
# extension. The digits are the LAST run before the suffixes, so "AcrobatDCx64Upd" keeps its "64".
INSTALLER_FILE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]*?)(\d+)((?:_[A-Za-z]{2,8})*)\.([A-Za-z0-9]{2,4})$")
# The platform an installer file runs on, from its extension. Any other extension on a file that names
# the release's build leaves its platform unknown, and the release is refused.
INSTALLER_EXTENSION_PLATFORM = {"msp": "Windows", "exe": "Windows", "dmg": "macOS", "pkg": "macOS"}
# The edition an installer belongs to: the table's "Product" column and the file name's own prefix.
INSTALLER_PRODUCT_EDITION = {"reader": "adobe-acrobat-reader", "acrobat": "adobe-acrobat-pro"}
INSTALLER_PREFIX_EDITION = (("acrordr", "adobe-acrobat-reader"), ("adberdr", "adobe-acrobat-reader"),
                            ("acrobat", "adobe-acrobat-pro"))
HREF_RE = re.compile(r"""href\s*=\s*["']([^"'#]+)""", re.I)
# Detail pages ONE fetch() may request to resolve placeholder rows. Off (0) unless a source opts in
# with `ingestion.placeholder_detail_fetch_limit`: with no follow the row is refused, never dropped.
# Clamped, so configuration cannot widen it past MAX.
DEFAULT_PLACEHOLDER_DETAIL_FETCHES = 0
MAX_PLACEHOLDER_DETAIL_FETCHES = 1
# Every detail page read -- resolved OR refused -- is remembered in the source's persisted scan state,
# so no page is requested twice and each run moves on to the next unread placeholder. Steady state is
# the one index request a run made before this change. The limit sits well above the 22 dated
# placeholder rows the index carried on 2026-12-02; past it the oldest entry is re-read, still at most
# MAX_PLACEHOLDER_DETAIL_FETCHES per run.
PLACEHOLDER_MEMO_KEY = "placeholder_builds"
PLACEHOLDER_MEMO_LIMIT = 64
# Refusal reasons a listing row can carry. A refusal is REPORTED (probe -> source health), never silent.
REFUSE_PLACEHOLDER_UNRESOLVED = "placeholder_build_unresolved"
REFUSE_PLACEHOLDER_AMBIGUOUS = "placeholder_build_ambiguous"
REFUSE_PLACEHOLDER_NO_LINK = "placeholder_build_no_detail_link"
REFUSE_PLACEHOLDER_NOT_FETCHED = "placeholder_build_detail_not_fetched"
REFUSE_PLACEHOLDER_FETCH_FAILED = "placeholder_build_detail_fetch_failed"
# The row links more than one page: which one describes this release cannot be told, so none is read.
REFUSE_PLACEHOLDER_LINKS = "placeholder_build_detail_link_ambiguous"
# A build the detail page names that the index already lists for ANOTHER row (or that an earlier row
# already produced): the page describes a sibling release, so this row's build is not established.
REFUSE_PLACEHOLDER_NAMES_LISTED = "placeholder_build_names_listed_release"
# A remembered answer expires: a failed request is retried after FETCH_RETRY days (as the Community
# rotation retries a stale failure), a page that named no fitting build is re-read after REREAD days
# (Adobe fills in captions after publication). An expired page is read only when no unread placeholder
# is waiting, and still within the one follow per run. A resolved page never expires.
PLACEHOLDER_FETCH_RETRY_DAYS = 7
PLACEHOLDER_REREAD_DAYS = 14
# The detail-page reader that produced a remembered answer. A page that named no build to an OLDER
# reader is due for a re-read at once (still inside the one follow per run, oldest answer first), because
# the newer reader may find the build the older one could not. Every answer is stamped with it.
PLACEHOLDER_PARSER_VERSION = 2
# Headings (set the current track/platform section) or table rows / list items (a release).
SECTION_TOKEN_RE = re.compile(
    r"<h[1-6]\b[^>]*>(?P<heading>.*?)</h[1-6]>"
    r"|<tr\b[^>]*>(?P<row>.*?)</tr>"
    r"|<li\b[^>]*>(?P<li>.*?)</li>",
    re.I | re.S,
)

READER_ID = "adobe-acrobat-reader"
PRO_ID = "adobe-acrobat-pro"
DEFAULT_APPLICABILITY = (READER_ID, PRO_ID)
_PRODUCT_LABELS = {READER_ID: "Adobe Acrobat Reader", PRO_ID: "Adobe Acrobat Pro"}

# Process-lifetime fetch cache so the Reader and Pro sources (same URL) fetch once.
_FETCH_CACHE: dict[str, str] = {}
# Placeholder detail requests sent in THIS process (one ingest run serves Reader and Pro), so the
# follow bound is per run, not per source: a failing detail page cannot be requested once per edition.
_FOLLOWS = {"sent": 0}
# Detail pages whose request failed in THIS process: the other edition records the same failure
# without asking again.
_FAILED_FOLLOWS: dict[str, str] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def reset_process_state() -> None:
    """Forget the per-process fetch cache and follow count (tests; a new run starts clean anyway)."""
    _FETCH_CACHE.clear()
    _FAILED_FOLLOWS.clear()
    _FOLLOWS["sent"] = 0


def _request_options(source: dict[str, Any]) -> dict[str, Any]:
    ingestion = source.get("ingestion", {}) or {}
    request = ingestion.get("request", {}) or {}
    headers = request.get("headers") or {}
    return {
        "timeout": int(request.get("timeout_seconds") or 40),
        "retries": int(request.get("retries") or 2),
        "backoff_seconds": float(request.get("backoff_seconds") or 3.0),
        "max_bytes": int(request.get("max_bytes") or 1_500_000),
        "headers": headers if isinstance(headers, dict) else {},
    }


def _source_candidates(source: dict[str, Any]) -> list[str]:
    ingestion = source.get("ingestion", {}) or {}
    clean: list[str] = []
    for url in (ingestion.get("official_url"), ingestion.get("secondary_official_url")):
        if isinstance(url, str) and url.strip() and url.strip() not in clean:
            clean.append(url.strip())
    return clean


def _date_from_text(text: str) -> str:
    match = DATE_MONTH_RE.search(text or "")
    if match:
        # Fail closed rather than defaulting to January: an unmapped month token would publish a
        # confidently wrong release date, which is worse than dropping the row.
        month = MONTHS.get(match.group(1).lower().rstrip("."))
        if month:
            return f"{match.group(3)}-{month}-{int(match.group(2)):02d}T00:00:00Z"
    iso = DATE_ISO_RE.search(text or "")
    if iso:
        return f"{iso.group(1)}-{iso.group(2)}-{iso.group(3)}T00:00:00Z"
    return ""


def _platforms(text: str) -> str:
    win = bool(PLATFORM_WIN_RE.search(text))
    mac = bool(PLATFORM_MAC_RE.search(text))
    if win and not mac:
        return "Windows"
    if mac and not win:
        return "macOS"
    # DC releases target both desktop platforms unless the notes restrict to one.
    return "Windows, macOS"


def _applicability_for(text: str, configured: list[str]) -> list[str]:
    """Explicit, non-inferred applicability. Start from the configured/default set, then
    narrow only on an explicit single-product restriction in the release text."""
    base = [p for p in (configured or list(DEFAULT_APPLICABILITY)) if p in DEFAULT_APPLICABILITY]
    if not base:
        base = list(DEFAULT_APPLICABILITY)
    lowered = text.lower()
    reader_only = ("reader only" in lowered) or ("reader-only" in lowered)
    pro_only = ("acrobat only" in lowered or "acrobat pro only" in lowered
                or "acrobat-only" in lowered or "pro only" in lowered)
    if reader_only and not pro_only:
        return [READER_ID]
    if pro_only and not reader_only:
        return [PRO_ID]
    return base


def _record(
    source: dict[str, Any],
    source_url: str,
    product_id: str,
    version: str,
    track: str,
    platform: str,
    published: str,
    applicability: list[str],
    security_bulletin_id: str,
    security: bool,
) -> dict[str, Any]:
    software = _PRODUCT_LABELS.get(product_id, source.get("software") or "Adobe Acrobat")
    ingestion = source.get("ingestion", {}) or {}
    digest = hashlib.sha256(
        (source_url + product_id + version + track + platform).encode("utf-8")
    ).hexdigest()[:16]
    date_str = published[:10] if published else ""
    track_label = track.title()

    official_sources = []
    for label, url in (
        ("Adobe Acrobat release notes", ingestion.get("official_url")),
        ("Adobe Acrobat security bulletins", ingestion.get("secondary_official_url")),
    ):
        if isinstance(url, str) and url.strip():
            official_sources.append({
                "label": label,
                "url": url.strip(),
                "source_type": "security_advisory" if "security" in label.lower() else "release_notes",
                "trust_level": "official",
                "extraction_status": "summary_captured" if url.strip() == source_url else "reference_only",
            })

    applies_to_label = " + ".join(_PRODUCT_LABELS.get(p, p) for p in applicability)
    bulletin_clause = f" Security bulletin {security_bulletin_id}." if security_bulletin_id else ""
    body = (
        f"{software} {version} ({track_label} track, {platform})."
        + (f" Release date {date_str}." if date_str else "")
        + bulletin_clause
        + f" Official Adobe Acrobat release note; applies to {applies_to_label}."
    )
    official_summary = (
        f"Adobe released {software} {version} on the {track_label} track ({platform})"
        + (f" ({date_str})." if date_str else ".")
        + bulletin_clause
    )

    official_source_type = "security_advisory" if security and security_bulletin_id else "release_notes"

    record: dict[str, Any] = {
        "record_id": f"adobe:{product_id}:{track.lower()}:{version}:{digest}",
        "company_id": source["company_id"],
        "product_id": product_id,
        "company": source["company"],
        "software": software,
        "category": source.get("public_category"),
        "version": version,
        "title": first_nonempty(f"{software} {version}", software),
        "published_at": published,
        "source_url": source_url,
        "official_url": source_url,
        "download_url": "",
        "file_size": "",
        "file_size_status": "not_provided_by_source",
        "file_size_note": (
            "Adobe Acrobat updates are Adobe-managed (Creative Cloud / enterprise deployment); "
            "the release notes do not expose standalone installer/package size metadata."
        ),
        "body": body,
        "checksums_body": "",
        "summary": "",
        "source_type": official_source_type,
        "official_source_type": official_source_type,
        "official_note_status": "security_advisory_captured" if official_source_type == "security_advisory" else "release_notes_captured",
        "official_note_label": "Official Acrobat security advisory" if official_source_type == "security_advisory" else "Official Acrobat release notes",
        "official_sources": official_sources,
        "capture_status": "captured-from-official-adobe-acrobat-release-notes",
        "official_summary": official_summary,
        # Structured, non-inferred identity.
        "target_track": track_label,
        "target_platform": platform,
        "target_version": version,
        "applicability": applicability,
        "applies_to_label": applies_to_label,
    }
    if security_bulletin_id:
        record["security_bulletin_id"] = security_bulletin_id
    return record


def _records_from_acrobat_release_notes(
    source: dict[str, Any],
    source_url: str,
    html: str,
    limit: int,
    product_id: str,
    *,
    resolver: Any = None,
    refusals: list[dict[str, str]] | None = None,
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Pure parser (no network): Adobe Acrobat DC release notes -> official-only records for
    ``product_id``. Only releases whose track + version + date are established, and whose
    applicability includes ``product_id``, are emitted. Returns [] on DOM-miss (no fabrication).

    A dated placeholder row ("26.002.2xxxx Planned update, Oct 06, 2026") is handed to ``resolver``
    (row html, placeholder token) -> ([(build, platform), ...], refusal reason). Without a resolver,
    or when it establishes no build, the row is appended to ``refusals`` -- never silently dropped."""
    html = html or ""
    ingestion = source.get("ingestion", {}) or {}
    configured = ingestion.get("applicability")
    configured = configured if isinstance(configured, list) else None

    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    current_track = ""
    current_platform = ""
    # Every concrete build the page names anywhere: a placeholder's detail page naming one of these
    # describes a sibling release, not the placeholder.
    listed_builds = set(ACROBAT_VERSION_RE.findall(html))

    for token in SECTION_TOKEN_RE.finditer(html):
        heading = token.group("heading")
        if heading is not None:
            htext = re.sub(r"\s+", " ", strip_tags(heading)).strip()
            tmatch = TRACK_RE.search(htext)
            if tmatch:
                current_track = tmatch.group(1)
            elif UNNAMED_TRACK_HEADING_RE.search(htext):
                # Track section we cannot name: clear the inherited track so its releases fail
                # closed instead of inheriting the previous section's track label.
                current_track = ""
            if PLATFORM_WIN_RE.search(htext) or PLATFORM_MAC_RE.search(htext):
                current_platform = _platforms(htext)
            continue

        block = token.group("row") or token.group("li") or ""
        text = re.sub(r"\s+", " ", strip_tags(block)).strip()
        if not text:
            continue
        vmatch = ACROBAT_VERSION_RE.search(text)
        track = (TRACK_RE.search(text).group(1) if TRACK_RE.search(text) else current_track)
        published = _date_from_text(text)
        if not vmatch:
            pmatch = PLACEHOLDER_VERSION_RE.search(text)
            # A placeholder on a DATED row of a NAMED track is a release we cannot see the build of.
            # Undated rows (the system-requirements table) are not release entries, and rows under an
            # unnamed track stay out of scope by design, exactly as their versioned siblings do.
            if not pmatch or not track or not published:
                continue
            if stats is not None:
                stats["listed_rows"] = stats.get("listed_rows", 0) + 1
            token = pmatch.group(1)
            builds, reason = (resolver(block, token) if resolver is not None
                              else ({}, REFUSE_PLACEHOLDER_NOT_FETCHED))
            if builds and any(b in listed_builds or (track.lower(), b) in seen for b, _p in builds):
                # The page names a build the index lists for another row, or that an earlier row
                # already produced: a sibling release's build, never this row's. Refused, not skipped
                # (skipping it as `seen` made the row vanish with neither record nor refusal).
                builds, reason = [], REFUSE_PLACEHOLDER_NAMES_LISTED
            if not builds:
                if refusals is not None:
                    refusals.append({"record_id": f"adobe:{product_id}:{track.lower()}:{token}",
                                     "reason": reason or REFUSE_PLACEHOLDER_UNRESOLVED,
                                     "release_date": published[:10],
                                     "detail": text[:160]})
                continue
            for build, build_platform in builds:
                key = (track.lower(), build)
                if key in seen:
                    continue
                applicability = _applicability_for(text, configured)
                if product_id not in applicability:
                    continue
                seen.add(key)
                records.append(_record(source, source_url, product_id, build, track, build_platform,
                                       published, applicability, "", "security" in text.lower()))
            if len(records) >= max(1, int(limit)):
                break
            continue
        version = vmatch.group(1)

        # Fail closed: a release must establish track, version, and release date.
        if not track or not version or not published:
            continue
        if stats is not None:
            stats["listed_rows"] = stats.get("listed_rows", 0) + 1

        key = (track.lower(), version)
        if key in seen:
            continue

        platform = _platforms(text) if (PLATFORM_WIN_RE.search(text) or PLATFORM_MAC_RE.search(text)) else (current_platform or "Windows, macOS")
        applicability = _applicability_for(text, configured)
        if product_id not in applicability:
            continue  # this release does not apply to the product this source drives

        apsb = APSB_RE.search(text)
        bulletin = apsb.group(0).upper() if apsb else ""
        security = bool(bulletin) or ("security" in text.lower())
        # Constraint: a security advisory becomes a record only with full release identity
        # (track+version+date already required above); a bare advisory number never does.

        seen.add(key)
        records.append(
            _record(source, source_url, product_id, version, track, platform, published,
                    applicability, bulletin, security)
        )
        if len(records) >= max(1, int(limit)):
            break

    return records


def _cell_text(html: str) -> str:
    return re.sub(r"\s+", " ", strip_tags(html or "")).strip()


def _installer_edition(product_cell: str, name_part: str) -> tuple[str, bool]:
    """(edition, conflict) of one installer row: from the table's Product column and from the file
    name's own prefix. Either alone decides; both must agree; neither leaves the edition unknown ("")."""
    by_cell = INSTALLER_PRODUCT_EDITION.get(product_cell.strip().lower(), "")
    lowered = name_part.lower()
    by_name = next((edition for prefix, edition in INSTALLER_PREFIX_EDITION if lowered.startswith(prefix)), "")
    if by_cell and by_name and by_cell != by_name:
        return "", True
    return by_cell or by_name, False


def installer_file_builds(html: str, token: str) -> tuple[dict[tuple[str, str], set[str]], str]:
    """{(edition, platform): builds} the installer FILE NAMES on a release detail page name for
    placeholder ``token``, or ({}, refusal reason).

    Only the "Installer" column of a table captioned as a platform's installers is read. A file name
    counts only when its digits fit the placeholder digit for digit (``25.001.205xx`` needs exactly
    ``25001205dd``): a file for any other build -- an older package, a prerequisite, a base -- is not this
    release's and is ignored. A file that does fit is associated exactly or the release is refused: its
    extension must name a known platform that agrees with its table's caption, and its edition, when the
    Product column and the name prefix both state one, must agree. An unknown edition is kept under ""
    (it still counts against a second build on its platform, but backs no edition). A name that carries a
    fitting digit run the file-name shape does not parse as its build (a separator before the digits, text
    after them) cannot be associated, so it refuses the release rather than being skipped."""
    head, _, tail = str(token or "").rpartition(".")
    major, _, minor = head.partition(".")
    if not (major.isdigit() and minor.isdigit() and tail):
        return {}, REFUSE_PLACEHOLDER_UNRESOLVED
    digits = re.compile("^" + re.escape(major + minor) + re.sub(r"[xX]", r"\\d", re.escape(tail)) + "$")
    found: dict[tuple[str, str], set[str]] = {}
    for table in TABLE_RE.finditer(html or ""):
        body = table.group(1)
        caption = TABLE_CAPTION_RE.search(body)
        cap = INSTALLER_TABLE_RE.match(_cell_text(caption.group(1))) if caption else None
        if not cap:
            continue
        caption_platform = "Windows" if cap.group(1).lower() == "windows" else "macOS"
        installer_col = product_col = None
        for row in TABLE_ROW_RE.finditer(body):
            cells = [(kind.lower(), _cell_text(inner)) for kind, inner in TABLE_CELL_RE.findall(row.group(1))]
            if cells and all(kind == "h" for kind, _ in cells):
                names = [text.lower() for _, text in cells]
                installer_col = next((i for i, n in enumerate(names) if n.startswith("installer")), None)
                product_col = next((i for i, n in enumerate(names) if n.startswith("product")), None)
                continue
            if installer_col is None or installer_col >= len(cells):
                continue
            product = cells[product_col][1] if product_col is not None and product_col < len(cells) else ""
            for name in cells[installer_col][1].split():
                parts = INSTALLER_FILE_RE.match(name)
                if not parts or not digits.match(parts.group(2)):
                    if any(digits.match(run) for run in re.findall(r"\d+", name)):
                        return {}, REFUSE_PLACEHOLDER_AMBIGUOUS
                    continue
                platform = INSTALLER_EXTENSION_PLATFORM.get(parts.group(4).lower())
                if platform is None or platform != caption_platform:
                    return {}, REFUSE_PLACEHOLDER_AMBIGUOUS
                edition, conflict = _installer_edition(product, parts.group(1))
                if conflict:
                    return {}, REFUSE_PLACEHOLDER_AMBIGUOUS
                run = parts.group(2)
                build = f"{run[:len(major)]}.{run[len(major):len(major) + len(minor)]}.{run[len(major) + len(minor):]}"
                found.setdefault((edition, platform), set()).add(build)
    return found, ""


def builds_from_detail(html: str, token: str, product_id: str = "") -> tuple[list[tuple[str, str]], str]:
    """The builds a release detail page names for placeholder ``token``: from its installer captions,
    and from the installer file names in its installer tables (``installer_file_builds``).

    Each build must fit the placeholder digit for digit (``26.002.2xxxx`` -> ``26.002.2dddd``); a
    caption or file naming any other build is ignored. One build per platform or nothing: two different
    Windows builds for one release -- across captions, file names and editions -- are ambiguous and
    refused; the 32-bit, 64-bit, MUI and non-MUI installers of ONE build are one build. Identical builds
    on both platforms are one release ("Windows, macOS"); different ones are kept apart, each on its own
    platform, as the adapter keeps every platform-specific release.

    With ``product_id``, a platform known only from file names is kept only when an installer of THAT
    edition names it: a Reader page row never backs an Acrobat Pro record, or the reverse. A caption
    names no edition, so a caption build stands for both, as before."""
    pattern = re.compile("^" + re.sub(r"[xX]", r"\\d", re.escape(token)) + "$")
    found: dict[str, set[str]] = {"Windows": set(), "macOS": set()}
    for match in CAPTION_RE.finditer(html or ""):
        text = re.sub(r"\s+", " ", strip_tags(match.group(1) or match.group(2) or "")).strip()
        for cap in INSTALLER_BUILD_RE.finditer(text):
            if pattern.match(cap.group(2)):
                found["Windows" if cap.group(1).lower() == "windows" else "macOS"].add(cap.group(2))
    files, why = installer_file_builds(html, token)
    if why == REFUSE_PLACEHOLDER_AMBIGUOUS:
        return [], why
    every = {platform: set(builds) for platform, builds in found.items()}
    for (_edition, platform), builds in files.items():
        every[platform] |= builds
    if any(len(builds) > 1 for builds in every.values()):
        return [], REFUSE_PLACEHOLDER_AMBIGUOUS
    if product_id:
        for platform in every:
            if not found[platform] and not files.get((product_id, platform)):
                every[platform] = set()
    win, mac = sorted(every["Windows"]), sorted(every["macOS"])
    if not win and not mac:
        return [], REFUSE_PLACEHOLDER_UNRESOLVED
    if win == mac:
        return [(win[0], "Windows, macOS")], ""
    return [(b, "Windows") for b in win] + [(b, "macOS") for b in mac], ""


def _detail_url(row_html: str, index_url: str) -> tuple[str, str]:
    """(url, refusal reason). The row's own link, only when it is the row's ONLY link and stays inside
    the index's directory on the same host: the follow can reach the release notes this source already
    reads, nothing else. A row linking two different pages is refused rather than guessed."""
    links = {h.strip() for h in HREF_RE.findall(row_html or "") if h.strip()}
    if not links:
        return "", REFUSE_PLACEHOLDER_NO_LINK
    if len(links) > 1:
        return "", REFUSE_PLACEHOLDER_LINKS
    url = urllib.parse.urljoin(index_url, links.pop())
    base, target = urllib.parse.urlsplit(index_url), urllib.parse.urlsplit(url)
    folder = base.path.rsplit("/", 1)[0] + "/"
    path = urllib.parse.unquote(target.path)
    if (target.scheme, target.netloc) != (base.scheme, base.netloc) or not target.path.startswith(folder) \
            or target.query or ".." in path:
        return "", REFUSE_PLACEHOLDER_NO_LINK
    return urllib.parse.urlunsplit((target.scheme, target.netloc, target.path, "", "")), ""


def placeholder_fetch_limit(source: dict[str, Any]) -> int:
    raw = (source.get("ingestion", {}) or {}).get("placeholder_detail_fetch_limit")
    if raw is None:
        return DEFAULT_PLACEHOLDER_DETAIL_FETCHES
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_PLACEHOLDER_DETAIL_FETCHES
    return max(0, min(value, MAX_PLACEHOLDER_DETAIL_FETCHES))


def _memo_expired(entry: dict[str, Any], now: datetime) -> bool:
    """A remembered answer is due for another read: a failed request after
    PLACEHOLDER_FETCH_RETRY_DAYS, a page that named no fitting build after PLACEHOLDER_REREAD_DAYS.
    A resolved page never expires; an entry with no readable timestamp is due, and so is a page that
    named no build to an older reader (PLACEHOLDER_PARSER_VERSION). Once re-read it carries the current
    stamp and a new read time, so it waits its full interval and the next oldest answer is read first."""
    if entry.get("builds"):
        return False
    failed = entry.get("reason") == REFUSE_PLACEHOLDER_FETCH_FAILED
    if not failed and entry.get("parser") != PLACEHOLDER_PARSER_VERSION:
        return True
    days = PLACEHOLDER_FETCH_RETRY_DAYS if failed else PLACEHOLDER_REREAD_DAYS
    try:
        read_at = datetime.fromisoformat(str(entry.get("read_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    if read_at.tzinfo is None:
        read_at = read_at.replace(tzinfo=timezone.utc)
    return now - read_at >= timedelta(days=days)


def _make_resolver(index_url: str, options: dict[str, Any], scan_state: dict[str, Any] | None,
                   limit: int, *, allow: frozenset[str] = frozenset(),
                   wanted: list[tuple[str, str, str]] | None = None, now: datetime | None = None,
                   product_id: str = ""):
    """A resolver for the parser. Order: the persisted memo while its answer is current (no request),
    the process cache and this process's failures (no request), then a real request ONLY for a URL in
    ``allow`` and only while this PROCESS has sent fewer than ``limit``. A page that would need a
    request but is not allowed is appended to ``wanted`` as (url, "unread"|"expired", read_at), so
    ``fetch`` can choose the one page this run reads."""
    memo = scan_state.setdefault(PLACEHOLDER_MEMO_KEY, {}) if isinstance(scan_state, dict) else {}
    now = now or _now()
    host = urllib.parse.urlsplit(index_url).hostname or ""

    def remember(url: str, token: str, builds: list[tuple[str, str]], reason: str) -> None:
        if not isinstance(scan_state, dict):
            return
        # Every answer is remembered with the time it was read -- a page that names no build and a
        # request that failed too: re-reading either every run would spend the one follow on it and
        # starve the placeholders behind it. Both expire (see _memo_expired).
        memo.pop(url, None)
        memo[url] = ({"token": token, "builds": [[b, p] for b, p in builds], "read_at": now.strftime(
            "%Y-%m-%dT%H:%M:%SZ")} if builds else {"token": token, "builds": [], "reason": reason,
                                                     "read_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
        memo[url]["parser"] = PLACEHOLDER_PARSER_VERSION
        while len(memo) > PLACEHOLDER_MEMO_LIMIT:
            memo.pop(next(iter(memo)))

    def resolve(row_html: str, token: str) -> tuple[list[tuple[str, str]], str]:
        url, why = _detail_url(row_html, index_url)
        if not url:
            return [], why
        stored = memo.get(url)
        known = isinstance(stored, dict) and stored.get("token") == token
        if known:
            builds = [(str(b), str(p)) for b, p in (stored.get("builds") or [])]
            answer = (builds, "" if builds else str(stored.get("reason") or REFUSE_PLACEHOLDER_UNRESOLVED))
            if not _memo_expired(stored, now):
                return answer
        html = _FETCH_CACHE.get(url)
        if html is None and url in _FAILED_FOLLOWS:
            remember(url, token, [], REFUSE_PLACEHOLDER_FETCH_FAILED)
            return [], REFUSE_PLACEHOLDER_FETCH_FAILED
        if html is None:
            if url not in allow or _FOLLOWS["sent"] >= limit:
                if wanted is not None:
                    wanted.append((url, "expired" if known else "unread",
                                   str(stored.get("read_at") or "") if known else ""))
                # Not read this run: an expired answer is still the best one known.
                return answer if known else ([], REFUSE_PLACEHOLDER_NOT_FETCHED)
            _FOLLOWS["sent"] += 1
            try:
                # One request per follow: no retries, and no redirect off the index's host, so a
                # follow is exactly one request to the release-notes host.
                html = fetch_text(url, **{**options, "retries": 0,
                                          "redirect_hosts": frozenset({host})}).text or ""
            except Exception:  # noqa: BLE001 - a failed follow is a reported refusal, not a crash
                _FAILED_FOLLOWS[url] = REFUSE_PLACEHOLDER_FETCH_FAILED
                remember(url, token, [], REFUSE_PLACEHOLDER_FETCH_FAILED)
                return [], REFUSE_PLACEHOLDER_FETCH_FAILED
            _FETCH_CACHE[url] = html
        builds, reason = builds_from_detail(html, token, product_id)
        remember(url, token, builds, reason)
        return builds, reason

    return resolve


def _choose_follow(wanted: list[tuple[str, str, str]]) -> str:
    """The one detail page this run may read: the newest UNREAD placeholder first (walk order); only
    when none is waiting, the expired answer read longest ago."""
    unread = [url for url, kind, _at in wanted if kind == "unread"]
    if unread:
        return unread[0]
    expired = sorted(((at, url) for url, kind, at in wanted if kind == "expired"))
    return expired[0][1] if expired else ""


def _mark_newer_than_produced(refusals: list[dict[str, str]], records: list[dict[str, Any]]) -> None:
    """MUST-1: a refused listed release keeps the source short of `healthy` only when it is NEWER than
    the newest release this check produced -- then the newest release really is missing. An older
    refusal (e.g. 25.001.20xx, whose 4-digit mask no 5-digit build can fit) is listed and counted but
    leaves the status alone. With no record at all every refusal counts."""
    newest = max((str(r.get("published_at") or "")[:10] for r in records), default="")
    for refusal in refusals:
        refusal["newer_than_produced"] = (not newest) or str(refusal.get("release_date") or "") > newest


def fetch(source: dict[str, Any], limit: int = 3, *, scan_state: dict[str, Any] | None = None,
          probe: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Fetch and parse. ``probe`` (filled when the runner passes one) reports what source health needs:
    ``primary_source_error`` ("" when the release-notes index answered), ``listing_refusals`` (dated
    release rows that produced no record, with the reason), ``upstream_candidates`` and
    ``extraction_mismatch``. A refusal or a failed primary therefore cannot read as healthy."""
    product_id = str(source.get("product_id") or "").strip()
    if product_id not in DEFAULT_APPLICABILITY:
        return []
    options = _request_options(source)
    candidates = _source_candidates(source)
    fetch_errors: list[str] = []
    follow_limit = placeholder_fetch_limit(source)
    probe = probe if probe is not None else {}
    probe["listing_refusals"] = []

    for index, url in enumerate(candidates):
        html = _FETCH_CACHE.get(url)
        final_url = url
        if html is None:
            try:
                result = fetch_text(url, **options)
            except Exception as exc:  # noqa: BLE001 - surface transport failures below
                fetch_errors.append(f"{url}: {exc}")
                continue
            html = result.text or ""
            final_url = result.final_url or url
            if not html.strip():
                fetch_errors.append(f"{url}: empty response")
                continue
            _FETCH_CACHE[url] = html
        if index == 0:
            probe["primary_source_error"] = ""
        elif "primary_source_error" not in probe:
            probe["primary_source_error"] = (fetch_errors[0] if fetch_errors else "primary returned no records")[:300]
        # Pass 1 sends nothing: it learns which placeholder pages would need a request. Pass 2 may
        # read exactly one of them (_choose_follow), within the per-process bound.
        now = _now()
        wanted: list[tuple[str, str, str]] = []
        _records_from_acrobat_release_notes(
            source, final_url, html, limit, product_id,
            resolver=_make_resolver(final_url, options, scan_state, follow_limit, wanted=wanted, now=now,
                                product_id=product_id))
        choice = _choose_follow(wanted)
        refusals: list[dict[str, str]] = []
        stats: dict[str, int] = {}
        records = _records_from_acrobat_release_notes(
            source, final_url, html, limit, product_id,
            resolver=_make_resolver(final_url, options, scan_state, follow_limit,
                                    allow=frozenset({choice} if choice else ()), now=now,
                                    product_id=product_id),
            refusals=refusals, stats=stats)
        probe["listing_refusals"] = probe["listing_refusals"] + refusals
        # Judged against the records this check returns (all candidates' refusals, last candidate's records).
        _mark_newer_than_produced(probe["listing_refusals"], records)
        probe["upstream_candidates"] = max(int(probe.get("upstream_candidates") or 0), int(stats.get("listed_rows", 0)))
        probe["extraction_mismatch"] = bool(probe["upstream_candidates"]) and not records
        probe["placeholder_detail_requests_this_process"] = _FOLLOWS["sent"]
        if records:
            return records
        # Fetched OK but nothing parsed for this product: try the next official URL.

    # Every candidate failed transport -> raise so source health reflects it. A fetched-but-
    # unparseable page (or a page with no records for this product) returns [] (graceful).
    if candidates and len(fetch_errors) == len(candidates):
        raise RuntimeError("; ".join(fetch_errors[-2:]) or "adobe acrobat fetch failed")
    return []
