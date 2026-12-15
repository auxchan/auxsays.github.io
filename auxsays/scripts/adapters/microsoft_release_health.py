"""Microsoft Windows release-health official-ingestion adapter.

Official ingestion only for Windows 11 servicing versions from
learn.microsoft.com/windows/release-health. This sprint parses the
"windows11-release-information" page's *current versions by servicing option*
summary table into one official-only record per current General Availability
Channel servicing version (e.g. 24H2, 25H2), capturing the Windows feature
version, latest OS build, latest revision date, and — only when deterministically
matched — the KB article for that build.

Design rules:
- Official ingestion only. Never emits consensus/report fields; records stay
  official_only (report_count is left unset, so write_update_record derives
  evidence_state=official_only).
- Deterministic + conservative: only the current-versions summary table is parsed;
  Long-Term Servicing Channel (LTSC) and per-build history tables are skipped. The
  KB is included only when a single KB maps to that exact latest build; otherwise it
  is omitted (never guessed).
- Returns [] on any DOM mismatch so a page change never yields a fabricated record.
- Known-issues / safeguard-hold / resolved-issue status pages are intentionally NOT
  parsed in this sprint (a documented fast-follow).
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from lib.http import fetch_text
from lib.normalize import strip_tags, first_nonempty

TABLE_RE = re.compile(r"<table\b[^>]*>(?P<table>.*?)</table>", re.I | re.S)
ROW_RE = re.compile(r"<tr\b[^>]*>(?P<row>.*?)</tr>", re.I | re.S)
CELL_RE = re.compile(r"<t[dh]\b[^>]*>(?P<cell>.*?)</t[dh]>", re.I | re.S)
VERSION_RE = re.compile(r"\d{2}H\d")        # e.g. 24H2, 25H2, 26H1 (fullmatch used)
BUILD_RE = re.compile(r"\d{5}\.\d{3,5}")    # e.g. 26100.8737 (fullmatch used)
KB_RE = re.compile(r"KB\d{6,7}")
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Rows on non-current servicing channels are skipped so only GA current versions ship.
SKIP_SERVICING_TOKENS = ("ltsc", "long-term")
SUPPORTED_PROFILES = {"windows_release_health", "generic", ""}

# --- Known-issues / resolved-issues / safeguard-hold enrichment ---------------
# Body-only: a deterministic roll-up of each version's official Microsoft Release
# Health status page is appended to that version's record body. No structured
# fields, no known_issues_present flag, no consensus fields (Phase 1).
# A safeguard hold is only recognised when an explicit numeric Safeguard ID sits
# in the issue row, so generic "safeguard" help-footer links never create a hold.
SAFEGUARD_ID_RE = re.compile(r"safeguard\s*(?:hold)?\s*(?:id)?\s*[:#]?\s*(\d{6,9})", re.I)
MAX_ROLLUP_BULLETS = 6
MAX_SUMMARY_CHARS = 220
# The 6 bullets above are a DISPLAY cap. The rows it cuts are still stored, beside the body and as identifiers only
# (state, originating build and KB, resolving KB and build: no title, no description), with an explicit statement that
# the stored list is complete. lib/patch_decision reads that statement, not the display marker, to decide whether the
# roll-up names every issue; without it a 7th row hid the remedy for every 24H2 page.
ROWS_BEYOND_FIELD = "official_issue_rows_beyond_display"
LIST_COMPLETE_FIELD = "official_issue_list_complete"
# What a release-history row that names neither a KB nor an update type is: the source states no type for it, which is
# what the record then says, instead of the writer's generic default "official-source" (which reads like a type). Set
# only from the row's own empty cells; a KB or type is never borrowed from another row or a sibling line.
UPDATE_TYPE_NOT_STATED = "not stated by source"


def _request_options(source: dict[str, Any]) -> dict[str, Any]:
    ingestion = source.get("ingestion", {}) or {}
    request = ingestion.get("request", {}) or {}
    headers = request.get("headers") or {}
    return {
        "timeout": int(request.get("timeout_seconds") or 30),
        "retries": int(request.get("retries") or 1),
        "backoff_seconds": float(request.get("backoff_seconds") or 2.0),
        "max_bytes": int(request.get("max_bytes") or 900000),
        "headers": headers if isinstance(headers, dict) else {},
    }


def _source_candidates(source: dict[str, Any]) -> list[str]:
    ingestion = source.get("ingestion", {}) or {}
    clean: list[str] = []
    # Prefer the parseable release-information table over the landing/hub page.
    for url in (ingestion.get("secondary_official_url"), ingestion.get("official_url")):
        if isinstance(url, str) and url.strip() and url.strip() not in clean:
            clean.append(url.strip())
    return clean


def _row_cells(row_html: str) -> list[str]:
    return [re.sub(r"\s+", " ", strip_tags(c.group("cell"))).strip() for c in CELL_RE.finditer(row_html)]


def _has(header: list[str], needle: str) -> bool:
    return any(needle in h for h in header)


def _col(header: list[str], needle: str) -> int | None:
    for idx, cell in enumerate(header):
        if needle in cell:
            return idx
    return None


def _iso(cell: str) -> str:
    match = ISO_DATE_RE.search(cell or "")
    return f"{match.group(0)}T00:00:00Z" if match else ""


def _build_kb_map(html: str) -> dict[str, str]:
    """OS build -> KB, only for builds that map to exactly one KB (else omitted)."""
    mapping: dict[str, str] = {}
    ambiguous: set[str] = set()
    for row in ROW_RE.finditer(html):
        cells = _row_cells(row.group("row"))
        build = next((c for c in cells if BUILD_RE.fullmatch(c)), "")
        if not build:
            continue
        kb = ""
        for cell in cells:
            found = KB_RE.search(cell)
            if found:
                kb = found.group(0)
                break
        if not kb:
            continue
        if build in mapping and mapping[build] != kb:
            ambiguous.add(build)
        else:
            mapping[build] = kb
    for build in ambiguous:
        mapping.pop(build, None)
    return mapping


def _record(
    source: dict[str, Any],
    source_url: str,
    version: str,
    build: str,
    kb: str,
    published: str,
    update_type: str = "",
) -> dict[str, Any]:
    ingestion = source.get("ingestion", {}) or {}
    software = source["software"]
    date_str = published[:10] if published else ""
    digest = hashlib.sha256((source_url + version + build).encode("utf-8")).hexdigest()[:16]
    kb_str = f" ({kb})" if kb else ""

    official_sources = []
    for label, url in (
        ("Windows 11 release information", ingestion.get("secondary_official_url")),
        ("Windows release health", ingestion.get("official_url")),
    ):
        if isinstance(url, str) and url.strip():
            official_sources.append({
                "label": label,
                "url": url.strip(),
                "source_type": "release_health",
                "trust_level": "official",
                "extraction_status": "summary_captured" if url.strip() == source_url else "reference_only",
            })

    # One record is one cumulative update, so the prose describes THAT update rather than the
    # train's newest build. The old train wording said "latest OS build X" and rolled forward
    # monthly, which left a live page asserting two different "latest OS build" values at once --
    # the stale one in the summary and the current one in the identity fields.
    type_str = f" Update type {update_type}." if update_type else ""
    body = (
        f"{software} {version} cumulative update, OS build {build}{kb_str}."
        + (f" Released {date_str} on the General Availability Channel." if date_str
           else " Released on the General Availability Channel.")
        + type_str
        + " This is the official Microsoft Windows release-health entry"
        " (learn.microsoft.com/windows/release-health). Known-issue and safeguard-hold"
        " details are published on the per-version Windows release-health status page."
    )
    official_summary = (
        f"Windows 11 {version} OS build {build}{kb_str}"
        + (f", released {date_str}." if date_str else ".")
    )

    return {
        "record_id": f"microsoft:{source['product_id']}:{version}:{digest}",
        "company_id": source["company_id"],
        "product_id": source["product_id"],
        "company": source["company"],
        "software": software,
        "category": source.get("public_category"),
        "version": version,
        "title": first_nonempty(
            f"{software} {version} OS Build {build}" + (f" ({kb})" if kb else ""), software),
        "published_at": published,
        "source_url": source_url,
        "official_url": source_url,
        "download_url": "",
        "file_size": "",
        "file_size_status": "not_provided_by_source",
        "file_size_note": (
            "Windows 11 updates are Microsoft-managed via Windows Update; the public release-health "
            "information does not expose standalone package/installer size metadata."
        ),
        "body": body,
        "checksums_body": "",
        "summary": "",
        "source_type": "release_health",
        "official_source_type": "release_health",
        "official_note_status": "official_source_captured",
        "official_note_label": "Official release health",
        "official_sources": official_sources,
        "capture_status": "captured-from-official-windows-release-health",
        "official_summary": official_summary,
        # Structured current-patch identity (promoted from the parsed build/KB/date so
        # consensus counting can gate user reports on the exact current KB/build rather
        # than the shared feature-train version). OS build is the train-specific primary
        # identity; KB is secondary (a KB can be shared across trains) and is left empty
        # when it could not be resolved unambiguously (fail-closed downstream).
        "target_feature_version": version,
        "target_kb": kb,
        "target_os_build": build,
        # EXACT PATCH IDENTITY. Windows 11 is build-aware: one record is one cumulative update,
        # so the canonical key is (product_id, feature version, OS build). Without this the second
        # record for a train would overwrite the first in any dict keyed by (product, version) and
        # both would share one public URL -- the hazard lib/patch_identity documents.
        "target_build": build,
        # "B" (monthly security), "D" (optional preview) or "OOB" (out-of-band). Carried because
        # they are different install decisions, not cosmetic labels.
        "update_type": update_type,
        "target_release_date": published,
    }


def _records_from_windows_release_information(
    source: dict[str, Any],
    source_url: str,
    html: str,
    limit: int,
) -> list[dict[str, Any]]:
    """Pure parser (no network): current-versions summary table -> official-only records.

    Only the "current versions by servicing option" summary table is used (identified
    by its Version + Latest build columns, and by NOT being a per-build history table).
    LTSC rows are skipped. KB is resolved from the release-history build->KB map only
    when unambiguous. Returns [] when no current version row is found.
    """
    html = html or ""
    build_kb = _build_kb_map(html)
    records: list[dict[str, Any]] = []
    seen_versions: set[str] = set()

    for table in TABLE_RE.finditer(html):
        rows = list(ROW_RE.finditer(table.group("table")))
        if not rows:
            continue
        header = [c.lower() for c in _row_cells(rows[0].group("row"))]
        if not header or not (_has(header, "version") and _has(header, "latest build")):
            continue
        # Skip the per-build release-history tables (they carry KB/Update-type columns).
        if _has(header, "kb article") or _has(header, "update type"):
            continue

        idx_version = _col(header, "version")
        idx_build = _col(header, "latest build")
        idx_rev = _col(header, "latest revision")
        idx_serv = _col(header, "servicing")

        for row in rows[1:]:
            cells = _row_cells(row.group("row"))
            if idx_version is None or idx_build is None:
                break
            if idx_version >= len(cells) or idx_build >= len(cells):
                continue

            servicing = cells[idx_serv] if (idx_serv is not None and idx_serv < len(cells)) else ""
            if any(token in servicing.lower() for token in SKIP_SERVICING_TOKENS):
                continue

            version = cells[idx_version]
            build = cells[idx_build]
            if not VERSION_RE.fullmatch(version) or not BUILD_RE.fullmatch(build) or version in seen_versions:
                continue

            rev_cell = cells[idx_rev] if (idx_rev is not None and idx_rev < len(cells)) else ""
            published = _iso(rev_cell)
            kb = build_kb.get(build, "")

            seen_versions.add(version)
            records.append(_record(source, source_url, version, build, kb, published))
            if len(records) >= max(1, int(limit)):
                return records

        # The current-versions summary table is the first one that yields rows; stop
        # here so a later "end of servicing" table (same columns) can never inject
        # old / out-of-support versions.
        if records:
            return records

    return records


def _version_by_build_prefix(html: str) -> dict[str, str]:
    """Build-number prefix -> feature version, stated by the page itself.

    The per-build release-history tables carry no version column -- their columns are
    Servicing option / Update type / Availability date / Build / KB article -- so a build row
    cannot say which servicing train it belongs to. The current-versions summary table does:
    it gives each supported version's latest build, and every build in a train shares that
    build's five-digit prefix (25H2 -> 26200.x, 24H2 -> 26100.x, 26H1 -> 28000.x).

    Derived rather than hardcoded, and CURRENT versions only: a prefix that no supported
    version claims is skipped, so out-of-support trains (22621.x, 22000.x) never produce
    records, matching this adapter's existing current-versions-only doctrine.
    """
    prefixes: dict[str, str] = {}
    for table in TABLE_RE.finditer(html or ""):
        rows = list(ROW_RE.finditer(table.group("table")))
        if not rows:
            continue
        header = [c.lower() for c in _row_cells(rows[0].group("row"))]
        if not header or not (_has(header, "version") and _has(header, "latest build")):
            continue
        if _has(header, "kb article") or _has(header, "update type"):
            continue
        idx_version, idx_build = _col(header, "version"), _col(header, "latest build")
        idx_serv = _col(header, "servicing")
        if idx_version is None or idx_build is None:
            continue
        for row in rows[1:]:
            cells = _row_cells(row.group("row"))
            if idx_version >= len(cells) or idx_build >= len(cells):
                continue
            servicing = cells[idx_serv] if (idx_serv is not None and idx_serv < len(cells)) else ""
            if any(token in servicing.lower() for token in SKIP_SERVICING_TOKENS):
                continue
            version, build = cells[idx_version], cells[idx_build]
            if not VERSION_RE.fullmatch(version) or not BUILD_RE.fullmatch(build):
                continue
            prefix = build.split(".")[0]
            # Fail closed on a contested prefix rather than picking one.
            if prefixes.get(prefix, version) != version:
                prefixes[prefix] = ""
            else:
                prefixes.setdefault(prefix, version)
        if prefixes:
            break
    return {p: v for p, v in prefixes.items() if v}


def _row_build(cell: str, prefix_map: dict[str, str]) -> tuple[str, str]:
    """(build, refusal reason) for a release-history Build cell.

    A bare build ("22631.7714") is the build. A cell holding more than a bare build (two builds, a
    footnote, a channel note) yields its ONE build whose branch a current version claims; none or more
    than one is refused by name rather than guessed. A cell with no build at all is not a release row.
    """
    cell = (cell or "").strip()
    if BUILD_RE.fullmatch(cell):
        return cell, ""
    found = list(dict.fromkeys(m.group(0) for m in BUILD_RE.finditer(cell)))
    if not found:
        return "", ""
    mapped = [b for b in found if b.split(".")[0] in prefix_map]
    if len(mapped) == 1:
        return mapped[0], ""
    return "", ("build_cell_ambiguous" if mapped else "build_branch_not_current")


KB_LABELLED_RE = re.compile(r"(KB\d{6,7})\s*\(\s*(\d{2}H\d)\s*\)", re.I)
VERSION_LABEL_RE = re.compile(r"\b\d{2}H\d\b", re.I)


def _row_kb(kb_cell: str, build_cell: str, build: str, version: str) -> tuple[str, str]:
    """(KB, refusal reason) for the row's chosen build.

    One distinct KB is the KB. A cell naming several KBs is paired with the chosen build, never read
    first-KB-wins: when EVERY KB carries its own version label ("KB5136482 (22H2), KB5136483 (23H2)") the
    KB labelled with this row's version; when the cell names no version at all, the KB in the same
    position as the chosen build in the Build cell, if both cells name the same number of items. Anything
    else (labels in another form, a missing or repeated label, unequal counts) is refused by name.
    """
    kbs = list(dict.fromkeys(m.upper() for m in KB_RE.findall(kb_cell or "")))
    if len(kbs) <= 1:
        return (kbs[0] if kbs else ""), ""
    labelled = KB_LABELLED_RE.findall(kb_cell)
    if len(labelled) == len(KB_RE.findall(kb_cell)):
        picks = {kb.upper() for kb, label in labelled if label.upper() == (version or "").upper()}
        return (picks.pop(), "") if len(picks) == 1 else ("", "kb_cell_ambiguous")
    if VERSION_LABEL_RE.search(kb_cell):
        return "", "kb_cell_ambiguous"
    builds = list(dict.fromkeys(m.group(0) for m in BUILD_RE.finditer(build_cell or "")))
    if len(builds) == len(kbs) and build in builds:
        return kbs[builds.index(build)], ""
    return "", "kb_cell_ambiguous"


def _refusal(version: str, build: str, published: str, reason: str, detail: str) -> dict[str, Any]:
    return {"record_id": f"{version or 'unknown'}:{build}", "reason": reason,
            "release_date": (published or "")[:10], "detail": detail[:200]}


def _records_from_release_history(
    source: dict[str, Any],
    source_url: str,
    html: str,
    since: str,
    limit: int,
    refusals: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Per-build release-history tables -> ONE official record per cumulative update.

    WHY THIS EXISTS. A Windows record represents one cumulative update inside a servicing train,
    and `report_counts.counted_evidence_counts` gates community reports on that record's
    target_kb / target_os_build. With only one record per TRAIN, that record's identity rolled
    forward every Patch Tuesday and every report about the superseded KB became uncountable and
    invisible -- measured live, 38 counted evidence rows spanning five KBs on a page showing four.
    Reports about a superseded KB are reports about a different patch; they need that patch's page.

    Deterministic and conservative, like the summary parser above: General Availability Channel
    rows only (LTSC skipped), a real build and a real ISO date required, the feature version taken
    from the page's own current-versions table via the build prefix, and the KB read from the row
    itself rather than the ambiguity-pruned page-wide map.
    """
    prefix_map = _version_by_build_prefix(html or "")
    if not prefix_map:
        return []

    seen: set[tuple[str, str]] = set()
    records: list[dict[str, Any]] = []
    for table in TABLE_RE.finditer(html or ""):
        rows = list(ROW_RE.finditer(table.group("table")))
        if not rows:
            continue
        header = [c.lower() for c in _row_cells(rows[0].group("row"))]
        if not (_has(header, "build") and _has(header, "kb article")):
            continue
        idx_build, idx_kb = _col(header, "build"), _col(header, "kb article")
        idx_date = _col(header, "availability date")
        idx_serv = _col(header, "servicing")
        idx_type = _col(header, "update type")
        # Distinct from "update type" (which holds "2026-08 B"): "type" is the release-KIND column
        # that hotpatch tables use. `_col` matches on containment, so it is resolved from an exact
        # header cell to keep it from binding to "update type".
        idx_row_type = header.index("type") if "type" in header else None
        if idx_build is None or idx_date is None:
            continue

        for row in rows[1:]:
            cells = _row_cells(row.group("row"))
            if idx_build >= len(cells) or idx_date >= len(cells):
                continue
            build, build_refusal = _row_build(cells[idx_build], prefix_map)
            if build_refusal:
                # A row that names a build we cannot establish is REPORTED, never silently dropped: a
                # 23H2 out-of-band update (22631.7714, 2026-11-13) went 19 days without a page and the run
                # log could not say why (K5).
                # The same channel rules as an established row: a hotpatch row and an LTSC-only row are
                # other channels by rule and stay silent, as does a row outside the history window.
                published = _iso(cells[idx_date])
                hotpatch = (idx_row_type is not None and idx_row_type < len(cells)
                            and "hotpatch" in cells[idx_row_type].lower())
                serv = (cells[idx_serv] if (idx_serv is not None and idx_serv < len(cells)) else "").lower()
                ltsc_only = ("general availability" not in serv
                             and any(t in serv for t in SKIP_SERVICING_TOKENS))
                if (refusals is not None and published and not hotpatch and not ltsc_only
                        and not (since and published[:10] < since)):
                    refusals.append(_refusal("", cells[idx_build], published, build_refusal,
                                             f"build cell {cells[idx_build]!r}"))
                continue
            if not build:
                continue
            # Hotpatch is a DIFFERENT SERVICING CHANNEL, not another presentation of the same
            # update: restart-free monthly security updates for Windows 11 Enterprise / Windows 365,
            # published in their own tables whose header is
            # (month, update type, TYPE, availability date, build, kb article) -- note it carries no
            # "servicing" column at all. Those rows are excluded today only as a SIDE EFFECT of that
            # missing column leaving `servicing` empty, which is not a rule, it is an accident: let
            # the source grow one "General Availability Channel • Hotpatch" cell and every hotpatch
            # build silently becomes a GA record. That already happened once -- 10 such records
            # reached this checkout, each publishing prose reading "Released ... on the General
            # Availability Channel", which is false for a hotpatch row. Refuse on the Type column by
            # name, so the exclusion is a stated rule that survives the table gaining a column.
            row_type = cells[idx_row_type] if (idx_row_type is not None and idx_row_type < len(cells)) else ""
            if "hotpatch" in row_type.lower():
                continue
            servicing = cells[idx_serv] if (idx_serv is not None and idx_serv < len(cells)) else ""
            # POSITIVE test, not the summary table's "skip anything mentioning LTSC". In the
            # release-history tables 57 rows read "LTSC • General Availability Channel" -- one
            # update serving BOTH channels -- and a substring veto dropped every one of them,
            # including 24H2's own current build. A row ships to ordinary users when it names the
            # General Availability Channel, whatever else it also serves.
            version = prefix_map.get(build.split(".")[0], "")
            published = _iso(cells[idx_date])
            in_window = bool(published) and not (since and published[:10] < since)
            if "general availability" not in servicing.lower():
                # A CURRENT version's in-window row on no General Availability channel is reported (an
                # LTSC-only row is a different channel by rule and stays silent).
                if (refusals is not None and version and in_window
                        and not any(t in servicing.lower() for t in SKIP_SERVICING_TOKENS)):
                    refusals.append(_refusal(version, build, published, "servicing_not_general_availability",
                                             f"servicing option {servicing!r}"))
                continue
            if not published:
                if refusals is not None and version:
                    refusals.append(_refusal(version, build, "", "availability_date_unparseable",
                                             f"availability date {cells[idx_date]!r}"))
                continue
            if not in_window:
                continue
            if not version:
                continue
            kb_cell = cells[idx_kb] if (idx_kb is not None and idx_kb < len(cells)) else ""
            kb, kb_refusal = _row_kb(kb_cell, cells[idx_build], build, version)
            if kb_refusal:
                # The KB gates counted evidence (report_counts windows targets): a guessed KB would count
                # another line's reports on this page, so the row is reported instead.
                if refusals is not None:
                    refusals.append(_refusal(version, build, published, kb_refusal, f"KB cell {kb_cell!r}"))
                continue
            key = (version, build)
            if key in seen:
                continue
            seen.add(key)
            update_type = cells[idx_type] if (idx_type is not None and idx_type < len(cells)) else ""
            if not kb and not update_type.strip():
                update_type = UPDATE_TYPE_NOT_STATED
            records.append(_record(source, source_url, version, build, kb, published,
                                   update_type=update_type))
    records.sort(key=lambda r: (str(r.get("published_at") or ""), str(r.get("version") or "")),
                 reverse=True)
    return records[:max(1, int(limit))] if limit else records


def _short(text: str, limit: int = MAX_SUMMARY_CHARS) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _known_issues_from_status_page(html: str, version: str) -> list[dict[str, Any]]:
    """Pure parser (no network): a Release Health status page -> known-issue rows.

    Reads only the "Known issues" summary table (header contains Summary + Status);
    footer/help tables that merely mention "safeguard" are never touched. Each issue
    is classified deterministically as active or resolved from its Status cell.
    Returns [] on any DOM mismatch so a page change never fabricates an issue.
    """
    html = html or ""
    issues: list[dict[str, Any]] = []

    for table in TABLE_RE.finditer(html):
        rows = list(ROW_RE.finditer(table.group("table")))
        if not rows:
            continue
        header = [c.lower() for c in _row_cells(rows[0].group("row"))]
        if not header or not (_has(header, "summary") and _has(header, "status")):
            continue

        i_sum = _col(header, "summary")
        i_stat = _col(header, "status")
        i_orig = _col(header, "originating")
        i_upd = _col(header, "last updated")

        for row in rows[1:]:
            cells = _row_cells(row.group("row"))
            if i_sum is None or i_stat is None or i_sum >= len(cells) or i_stat >= len(cells):
                continue
            summary = cells[i_sum]
            status_raw = cells[i_stat]
            if not summary or not status_raw:
                continue

            originating = cells[i_orig] if (i_orig is not None and i_orig < len(cells)) else ""
            last_updated = cells[i_upd] if (i_upd is not None and i_upd < len(cells)) else ""

            resolved = status_raw.strip().lower().startswith("resolved")
            resolving_match = KB_RE.search(status_raw) if resolved else None
            build_match = BUILD_RE.search(originating)
            kb_match = KB_RE.search(originating)
            safeguard_match = SAFEGUARD_ID_RE.search(f"{summary} {status_raw}")

            issues.append({
                "summary": summary,
                "status_raw": status_raw,
                "state": "resolved" if resolved else "active",
                "originating_build": build_match.group(0) if build_match else "",
                "originating_kb": kb_match.group(0) if kb_match else "",
                "resolving_kb": resolving_match.group(0) if resolving_match else "",
                "last_updated": last_updated,
                "safeguard_id": safeguard_match.group(1) if safeguard_match else "",
            })

        # The known-issues summary table is the first Summary+Status table; stop here.
        if issues:
            return issues

    return issues


def _originating_label(issue: dict[str, Any]) -> str:
    build, kb = issue.get("originating_build"), issue.get("originating_kb")
    if build and kb:
        return f"OS Build {build} {kb}"
    if kb:
        return kb
    if build:
        return f"OS Build {build}"
    return "N/A"


def _issue_counts(issues: list[dict[str, Any]]) -> tuple[int, int, int]:
    """(active, resolved, safeguard-hold) counts. Safeguard requires an explicit ID."""
    active = sum(1 for i in issues if i.get("state") == "active")
    resolved = sum(1 for i in issues if i.get("state") == "resolved")
    safeguards = sum(1 for i in issues if i.get("safeguard_id"))
    return active, resolved, safeguards


def _issue_rollup_text(software: str, version: str, issues: list[dict[str, Any]]) -> str:
    """Deterministic, official-only body roll-up. Returns "" when there are no issues."""
    if not issues:
        return ""

    active, resolved, safeguards = _issue_counts(issues)

    lines = [
        f"Microsoft Release Health status (official) for {software} {version}: "
        f"{active} active known issue(s), {resolved} resolved, {safeguards} safeguard hold(s). "
        "Source: official Microsoft Windows release-health status page. This is vendor-published "
        "operational status, not user reports."
    ]
    for issue in issues[:MAX_ROLLUP_BULLETS]:
        label = "Active" if issue["state"] == "active" else "Resolved"
        parts = [f"status {issue['status_raw']}", f"originating {_originating_label(issue)}"]
        if issue["last_updated"]:
            parts.append(f"last updated {issue['last_updated']}")
        if issue["resolving_kb"]:
            parts.append(f"resolved by {issue['resolving_kb']}")
        if issue["safeguard_id"]:
            parts.append(f"safeguard ID {issue['safeguard_id']}")
        lines.append(f"- {label}: {_short(issue['summary'])} — " + "; ".join(parts) + ".")

    extra = len(issues) - MAX_ROLLUP_BULLETS
    if extra > 0:
        lines.append(f"- …and {extra} more known issue(s) on the official status page.")

    return "\n".join(lines)


def _issue_rows_beyond_display(issues: list[dict[str, Any]]) -> tuple[list[dict[str, str]], bool]:
    """(rows, complete) for the issues the display cap cuts: IDENTIFIERS ONLY, never the summary or the raw status
    text. `complete` says every listed row is stored. It is False when a cut row carries a safeguard ID, because a
    hold is not one of the identifiers stored here and a reader of the list would otherwise miss it (fails closed:
    the roll-up then reads as cut short, as before)."""
    rows: list[dict[str, str]] = []
    complete = True
    for issue in issues[MAX_ROLLUP_BULLETS:]:
        resolved = issue.get("state") == "resolved"
        resolving_build = BUILD_RE.search(issue.get("status_raw") or "") if resolved else None
        rows.append({
            "state": "resolved" if resolved else "active",
            "originating_build": issue.get("originating_build") or "",
            "originating_kb": issue.get("originating_kb") or "",
            "resolving_kb": issue.get("resolving_kb") or "",
            "resolving_build": resolving_build.group(0) if resolving_build else "",
        })
        if issue.get("safeguard_id"):
            complete = False
    return rows, complete


def _status_url_for(source: dict[str, Any], version: str) -> str:
    ingestion = source.get("ingestion", {}) or {}
    template = ingestion.get("status_url_template")
    if not isinstance(template, str) or "{version_slug}" not in template or not version:
        return ""
    return template.replace("{version_slug}", version.lower())


def _enrich_records_with_status(source: dict[str, Any], records: list[dict[str, Any]], options: dict[str, Any]) -> None:
    """Best-effort, body-only: append each version's Release Health issue roll-up.

    Fetch/parse failures are swallowed per version so the base official record is
    never dropped or mutated beyond its body. Only record["body"] is touched; no
    structured/consensus/known_issues fields are added (Phase 1 scope).
    """
    ingestion = source.get("ingestion", {}) or {}
    if not ingestion.get("known_issues_capture"):
        return
    software = source.get("software") or ""

    # ONE record per feature version, the newest. Microsoft's release-health status page is
    # published per VERSION, not per build: it describes the current state of a servicing train.
    # While one record WAS a train, copying it onto that record was exact. With one record per
    # cumulative update it stops being exact in two ways at once. A December 2025 build's page
    # would claim today's issue list as its own -- the same over-attribution this sprint removes
    # from community reports -- and, worse, the product page SUMS official_active_issue_count
    # across records, so 11 distinct issues spread over 71 records would publish "223 active
    # official known issues" for Windows 11. Attaching the train's status to the train's current
    # update keeps the number true and the attribution honest; every other record still links the
    # per-version status page in its body prose.
    newest_by_version: dict[str, dict[str, Any]] = {}
    for record in records:
        version = str(record.get("version") or "")
        if not version:
            continue
        current = newest_by_version.get(version)
        if current is None or str(record.get("published_at") or "") > str(current.get("published_at") or ""):
            newest_by_version[version] = record

    for record in newest_by_version.values():
        version = str(record.get("version") or "")
        url = _status_url_for(source, version)
        if not url:
            continue
        try:
            result = fetch_text(url, **options)
            html = result.text or ""
        except Exception:  # noqa: BLE001 - best-effort: keep the base record intact
            continue
        if not html.strip():
            continue
        issues = _known_issues_from_status_page(html, version)
        if not issues:
            continue
        active, resolved, safeguards = _issue_counts(issues)
        # Official-source signal fields (deterministic counts) — surfaced by the UI as
        # official Microsoft status, kept separate from consensus/report fields.
        record["official_active_issue_count"] = active
        record["official_resolved_issue_count"] = resolved
        record["official_safeguard_hold_count"] = safeguards
        record["official_known_issues_present"] = bool(active or safeguards)
        # Always supplied with a roll-up (an empty list when nothing was cut), so a list that shrinks back under the
        # cap clears the stored rows instead of leaving stale ones (write_update_record handles the empty case).
        beyond, complete = _issue_rows_beyond_display(issues)
        record[ROWS_BEYOND_FIELD] = beyond
        record[LIST_COMPLETE_FIELD] = complete
        record["body"] = (str(record.get("body") or "").rstrip() + "\n\n" + _issue_rollup_text(software, version, issues)).strip()


def _mark_newer_than_produced(refusals: list[dict[str, Any]], records: list[dict[str, Any]]) -> None:
    """A refusal is NEWER than what the run produced only when it is dated after the newest release the
    check produced for the PRODUCT, on any servicing line (patch_ingest K4 contract, as for Acrobat).
    Only those make the source partial; older ones stay listed in the bucket, the run log and the
    snapshot text and change no status.

    Deliberately not per servicing line: a line reaches end of servicing (23H2 on 2026-11-10) and ships
    no further build, so a per-line floor let one older refusal on that line hold Windows' public label
    at "status unknown" for good while every other line was monitored. An undated refusal is never
    newer. With no record at all every dated refusal counts."""
    newest = max((str(r.get("published_at") or "")[:10] for r in records), default="")
    for refusal in refusals:
        date = str(refusal.get("release_date") or "")
        refusal["newer_than_produced"] = bool(date) and (not newest or date > newest)


def fetch(source: dict[str, Any], limit: int = 3, *, probe: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Fetch and parse. ``probe`` (filled when the runner passes one): ``listing_refusals``, the in-window
    release-history rows of a current version this adapter saw LISTED but could not turn into a record,
    each with its reason and date, so a listed release can never again vanish without a log line."""
    ingestion = source.get("ingestion", {}) or {}
    profile = str(ingestion.get("parser_profile") or "").strip()
    if profile not in SUPPORTED_PROFILES:
        return []

    options = _request_options(source)
    candidates = _source_candidates(source)
    fetch_errors: list[str] = []

    for url in candidates:
        try:
            result = fetch_text(url, **options)
        except Exception as exc:  # noqa: BLE001 - surface transport failures below
            fetch_errors.append(f"{url}: {exc}")
            continue
        html = result.text or ""
        if not html.strip():
            fetch_errors.append(f"{url}: empty response")
            continue
        # Per-cumulative-update records first: one record per servicing update is what makes a
        # superseded KB's reports countable on their own page. Fall back to the current-versions
        # summary parser when the history tables are absent or unparseable, so a page change
        # degrades to the previous behaviour rather than emitting nothing.
        since = str((source.get("ingestion", {}) or {}).get("history_since") or "").strip()
        refusals: list[dict[str, Any]] = []
        records = _records_from_release_history(source, result.final_url or url, html, since,
                                                int(ingestion.get("history_limit") or 0), refusals)
        if probe is not None and records:
            _mark_newer_than_produced(refusals, records)
            probe["listing_refusals"] = refusals
        if not records:
            records = _records_from_windows_release_information(source, result.final_url or url, html, limit)
        if records:
            # Best-effort body enrichment; never drops or blocks the base records.
            _enrich_records_with_status(source, records, options)
            return records
        # Fetched OK but no current-version row matched (e.g. the landing/hub page):
        # try the next official URL rather than emitting a snapshot/bad record.

    # Every candidate URL failed to fetch -> surface as a transport error so source
    # health reflects it. Fetched-but-unparseable pages return [] (graceful).
    if candidates and len(fetch_errors) == len(candidates):
        raise RuntimeError("; ".join(fetch_errors[-2:]) or "windows release health fetch failed")
    return []
