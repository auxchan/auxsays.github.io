#!/usr/bin/env python3
"""Tests for the Microsoft Windows release-health official-ingestion adapter.

Offline only: the pure parser _records_from_windows_release_information is fed a
canned Windows 11 "release information" page, so no live Microsoft request is made.
The fixture mirrors the real learn.microsoft.com/windows/release-health layout:
a "current versions by servicing option" summary table (Version | Servicing option |
Availability date | End of updates... | Latest update for ESU | Latest revision date |
Latest build), an LTSC editions table, a per-build "release history" table
(Servicing option | Update type | Availability date | Build | KB article), and a
trailing end-of-servicing table whose old versions must never be ingested.
"""
from __future__ import annotations

import inspect
import sys
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from adapters import microsoft_release_health as mrh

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


def source() -> dict[str, object]:
    return {
        "company_id": "microsoft",
        "product_id": "microsoft-windows-11",
        "company": "Microsoft",
        "software": "Windows 11",
        "public_category": "Operating Systems",
        "ingestion": {
            "official_url": "https://learn.microsoft.com/en-us/windows/release-health/",
            "secondary_official_url": "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information",
            "parser_profile": "windows_release_health",
        },
    }


URL = "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information"

# Mirrors the real release-information page. The current-versions summary table holds
# GA-channel rows (newest first). 24H2's "latest build" (26100.9999) is intentionally
# absent from the release-history table so its KB is omitted (never guessed). An LTSC
# row (23H2) is mixed in to prove the servicing-channel skip, and a trailing
# end-of-servicing table (21H2) must never be reached.
WIN11_HTML = """
<html><body>
<h2 id="windows-11-current-versions-by-servicing-option">Windows 11 current versions by servicing option</h2>
<table>
<thead>
<tr>
<th>Version</th><th>Servicing option</th><th>Availability date</th>
<th>End of updates: Home, Pro...</th><th>End of updates: Enterprise...</th>
<th>Latest update for ESU</th><th>Latest revision date</th><th>Latest build</th>
</tr>
</thead>
<tbody>
<tr><td>26H1</td><td>General Availability Channel</td><td>2026-02-10</td><td>2028-03-14</td><td>2029-03-13</td><td>Not applicable</td><td>2026-06-23</td><td>28000.2340</td></tr>
<tr><td>25H2</td><td>General Availability Channel</td><td>2025-09-30</td><td>2027-10-12</td><td>2028-10-10</td><td>Not applicable</td><td>2026-06-23</td><td>26200.8737</td></tr>
<tr><td>24H2</td><td>General Availability Channel</td><td>2024-10-01</td><td>2026-10-13</td><td>2027-10-12</td><td>Not applicable</td><td>2026-06-23</td><td>26100.9999</td></tr>
<tr><td>23H2</td><td>Long-Term Servicing Channel (LTSC)</td><td>2023-10-31</td><td>2028-11-10</td><td>2028-11-10</td><td>Not applicable</td><td>2026-06-23</td><td>22631.5000</td></tr>
</tbody>
</table>

<h2 id="enterprise-and-iot-enterprise-ltsc-editions">Enterprise and IoT Enterprise LTSC editions</h2>
<table>
<thead>
<tr><th>Version</th><th>Servicing option</th><th>Availability date</th><th>Mainstream support end date</th><th>Extended support end date</th><th>Latest update for ESU</th><th>Latest revision date</th><th>Latest build</th></tr>
</thead>
<tbody>
<tr><td>24H21</td><td>Long-Term Servicing Channel (LTSC)</td><td>2024-10-01</td><td>2029-10-09</td><td>2034-10-10</td><td>Not applicable</td><td>2026-06-23</td><td>26100.8737</td></tr>
</tbody>
</table>

<h2 id="windows-11-release-history">Windows 11 release history</h2>
<table>
<thead>
<tr><th>Servicing option</th><th>Update type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr>
</thead>
<tbody>
<tr><td>General Availability Channel</td><td>2026-06 D</td><td>2026-06-23</td><td>28000.2340</td><td>KB5095091</td></tr>
<tr><td>General Availability Channel</td><td>2026-06 D</td><td>2026-06-23</td><td>26200.8737</td><td>KB5095093</td></tr>
<tr><td>General Availability Channel</td><td>2026-06 B</td><td>2026-06-09</td><td>26200.8655</td><td>KB5094126</td></tr>
<tr><td>LTSC &#8226; General Availability Channel</td><td>2026-06 B</td><td>2026-06-09</td><td>26100.8500</td><td>KB5094127</td></tr>
</tbody>
</table>

<h2 id="windows-11-hotpatch-release-history">Windows 11 hotpatch release history</h2>
<table>
<thead>
<tr><th>Month</th><th>Update type</th><th>Type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr>
</thead>
<tbody>
<tr><td>June</td><td>2026.06 B</td><td>Hotpatch</td><td>2026-06-09</td><td>26200.8600</td><td>KB5094100</td></tr>
<tr><td>June</td><td>2026.06 B</td><td>Hotpatch</td><td>2026-06-09</td><td>26100.8600</td><td>KB5094100</td></tr>
</tbody>
</table>

<h2 id="windows-11-end-of-servicing">Windows 11 versions that have reached end of servicing</h2>
<table>
<thead>
<tr><th>Version</th><th>Servicing option</th><th>Availability date</th><th>End of updates: Home...</th><th>End of updates: Enterprise...</th><th>Latest update for ESU</th><th>Latest revision date</th><th>Latest build</th></tr>
</thead>
<tbody>
<tr><td>21H2</td><td>General Availability Channel</td><td>2021-10-04</td><td>2023-10-10</td><td>2024-10-08</td><td>Not applicable</td><td>2024-10-08</td><td>22000.3260</td></tr>
</tbody>
</table>
</body></html>
"""

# K5: November 2026 on the 23H2 line. KB5136483's build cell names the 22H2 and the 23H2 build; a current
# version's row on a non-GA channel, an LTSC-only row, a hotpatch row and an ambiguous two-build cell.
K5_HTML = """
<html><body>
<table>
<thead><tr><th>Version</th><th>Servicing option</th><th>Availability date</th><th>Latest revision date</th><th>Latest build</th></tr></thead>
<tbody>
<tr><td>25H2</td><td>General Availability Channel</td><td>2025-09-30</td><td>2026-11-19</td><td>26200.10075</td></tr>
<tr><td>23H2</td><td>General Availability Channel</td><td>2023-10-31</td><td>2026-11-13</td><td>22631.7714</td></tr>
</tbody>
</table>
<table>
<thead><tr><th>Servicing option</th><th>Update type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr></thead>
<tbody>
<tr><td>General Availability Channel</td><td>2026-11 D</td><td>2026-11-22</td><td>26200.10100 and 22631.7800</td><td>KB5999999</td></tr>
<tr><td>Enterprise and Education</td><td>2026-11 OOB</td><td>2026-11-20</td><td>22631.7720</td><td>KB5999998</td></tr>
<tr><td>Long-Term Servicing Channel (LTSC)</td><td>2026-11 B</td><td>2026-11-21</td><td>26200.9999</td><td>KB5999997</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 D</td><td>2026-11-19</td><td>26200.10075</td><td>KB5132057</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 OOB</td><td>2026-11-13</td><td>22621.7714, 22631.7714</td><td>KB5136483</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 B</td><td>2026-11-10</td><td>22631.7711</td><td>KB5131087</td></tr>
</tbody>
</table>
<table>
<thead><tr><th>Month</th><th>Update type</th><th>Type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr></thead>
<tbody>
<tr><td>November</td><td>2026.11 B</td><td>Hotpatch</td><td>2026-11-10</td><td>26200.8600 (hotpatch)</td><td>KB5999996</td></tr>
</tbody>
</table>
</body></html>
"""

# K5 review (2026-12-10): 24H2 and 25H2 produced 2026-12-09; 23H2 (end of servicing 2026-11-10) produced up to
# 2026-11-12 and its 2026-11-13 row is refused. Every refusal here is OLDER than (or the same day as) the newest
# release produced for the product, so none may change the status. Also: two-KB cells, an LTSC-only and a hotpatch
# row with ambiguous build cells, an out-of-window ambiguous row and an undated row. <!--NEWER--> takes an extra row.
K5R_HTML = """
<html><body>
<table>
<thead><tr><th>Version</th><th>Servicing option</th><th>Availability date</th><th>Latest revision date</th><th>Latest build</th></tr></thead>
<tbody>
<tr><td>25H2</td><td>General Availability Channel</td><td>2025-09-30</td><td>2026-12-09</td><td>26200.10200</td></tr>
<tr><td>24H2</td><td>General Availability Channel</td><td>2024-10-01</td><td>2026-12-09</td><td>26100.10200</td></tr>
<tr><td>23H2</td><td>General Availability Channel</td><td>2023-10-31</td><td>2026-11-13</td><td>22631.7714</td></tr>
</tbody>
</table>
<table>
<thead><tr><th>Servicing option</th><th>Update type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr></thead>
<tbody>
<!--NEWER-->
<tr><td>General Availability Channel</td><td>2026-12 B</td><td>2026-12-09</td><td>26200.10200</td><td>KB5140001</td></tr>
<tr><td>General Availability Channel</td><td>2026-12 B</td><td>2026-12-09</td><td>26100.10200</td><td>KB5140002</td></tr>
<tr><td>Enterprise and Education</td><td>2026-12 OOB</td><td>2026-12-09</td><td>26100.10201</td><td>KB5140003</td></tr>
<tr><td>Long-Term Servicing Channel (LTSC)</td><td>2026-11 B</td><td>2026-11-21</td><td>26100.10210, 26200.10210</td><td>KB5999990</td></tr>
<tr><td>Enterprise and Education</td><td>2026-11 OOB</td><td>2026-11-13</td><td>22631.7714</td><td>KB5136483</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 OOB</td><td>2026-11-12</td><td>22621.7712, 22631.7712</td><td>KB5136480 (22H2), KB5136481 (23H2)</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 OOB</td><td>2026-11-12</td><td>22621.7713, 22631.7713</td><td>KB5136479 (23H2), KB5136478 (22H2)</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 OOB</td><td>2026-11-11</td><td>22621.7717, 22631.7717</td><td>KB5136492, KB5136493</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 OOB</td><td>2026-11-11</td><td>22631.7716</td><td>KB5136490, KB5136491</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 OOB</td><td>2026-11-11</td><td>22621.7718, 22631.7718</td><td>22H2: KB5136494, 23H2: KB5136495</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 B</td><td>2026-11-10</td><td>22631.7711</td><td>KB5131087</td></tr>
<tr><td>General Availability Channel</td><td>2026-11 D</td><td>To be announced</td><td>22631.7799</td><td>KB5999991</td></tr>
<tr><td>General Availability Channel</td><td>2025-10 B</td><td>2025-10-14</td><td>26100.5000, 26200.5000</td><td>KB5999992</td></tr>
</tbody>
</table>
<table>
<thead><tr><th>Month</th><th>Update type</th><th>Type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr></thead>
<tbody>
<tr><td>November</td><td>2026.11 B</td><td>Hotpatch</td><td>2026-11-10</td><td>26100.8600, 26200.8600</td><td>KB5999996</td></tr>
</tbody>
</table>
</body></html>
"""

K5R_NEWER_ROW = ("<tr><td>Enterprise and Education</td><td>2026-12 OOB</td><td>2026-12-10</td>"
                 "<td>26200.10201</td><td>KB5140004</td></tr>")

LANDING_ONLY_HTML = """
<html><body>
  <h1>Windows release health</h1>
  <p>Stay informed about the latest known issues. Choose a version to view its status. No table on this hub page.</p>
</body></html>
"""

# For the KB-map ambiguity check: a build mapped to two different KBs must be dropped.
AMBIGUOUS_HISTORY_HTML = """
<table>
<tr><th>Servicing option</th><th>Update type</th><th>Availability date</th><th>Build</th><th>KB article</th></tr>
<tr><td>GA</td><td>2026-06 D</td><td>2026-06-23</td><td>26200.8737</td><td>KB5095093</td></tr>
<tr><td>GA</td><td>2026-06 C</td><td>2026-06-20</td><td>26200.8737</td><td>KB5099999</td></tr>
<tr><td>GA</td><td>2026-06 B</td><td>2026-06-09</td><td>26100.8655</td><td>KB5094126</td></tr>
</table>
"""

STATUS_URL_TEMPLATE = "https://learn.microsoft.com/en-us/windows/release-health/status-windows-11-{version_slug}"

# Mirrors a Release Health status page: a "Known issues" summary table
# (Summary | Originating update | Status | Last updated) plus a help footer that
# merely LINKS to a safeguard-holds article (must never create a false hold).
STATUS_MIXED_HTML = """
<html><body>
<h1>Windows 11, version 24H2 known issues and notifications</h1>
<h2>Known issues</h2>
<table>
<tr><th>Summary</th><th>Originating update</th><th>Status</th><th>Last updated</th></tr>
<tr><td>GIF functionality in the Windows Emoji Panel might become unavailable</td><td>N/A</td><td>Resolved KB5095093</td><td>2026-06-30 10:55 PT</td></tr>
<tr><td>Audio playback might stop after installing the June update</td><td>OS Build 26100.8655 KB5094126 2026-06-09</td><td>Confirmed</td><td>2026-06-23 10:07 PT</td></tr>
</table>
<h2>Report a problem with Windows updates</h2>
<p>Learn how to <a href="https://support.microsoft.com/topic/kb5006965-how-to-check-information-about-safeguard-holds-affecting-your-device">check safeguard holds affecting your device</a>.</p>
</body></html>
"""

# A status page whose single known issue is an actual safeguard hold (explicit ID).
STATUS_SAFEGUARD_HTML = """
<html><body>
<h1>Windows 11, version 23H2 known issues and notifications</h1>
<h2>Known issues</h2>
<table>
<tr><th>Summary</th><th>Originating update</th><th>Status</th><th>Last updated</th></tr>
<tr><td>Devices with a specific display driver are held from the update. Safeguard ID: 56789012</td><td>OS Build 22631.7219 KB5093998 2026-06-09</td><td>Confirmed</td><td>2026-06-18 20:53 PT</td></tr>
</table>
</body></html>
"""

# A status page with NO known-issues table, only a footer safeguard link.
STATUS_FOOTER_ONLY_HTML = """
<html><body>
<h1>Windows 11, version 26H1 known issues and notifications</h1>
<p>There are currently no known issues. See <a href="https://support.microsoft.com/topic/kb5006965-safeguard-holds">safeguard holds</a> help.</p>
</body></html>
"""

# A status page whose issues are all resolved (should NOT raise an active-issue warning).
STATUS_RESOLVED_ONLY_HTML = """
<html><body>
<h1>Windows 11, version 24H2 known issues and notifications</h1>
<h2>Known issues</h2>
<table>
<tr><th>Summary</th><th>Originating update</th><th>Status</th><th>Last updated</th></tr>
<tr><td>GIF functionality in the Windows Emoji Panel might become unavailable</td><td>N/A</td><td>Resolved KB5095093</td><td>2026-06-30 10:55 PT</td></tr>
<tr><td>Deleting a file from the Recycle Bin shows an internal filename</td><td>OS Build 26100.8655 KB5094126</td><td>Resolved KB5095093</td><td>2026-06-23 10:07 PT</td></tr>
</table>
</body></html>
"""


class _FakeResult:
    def __init__(self, text: str, url: str) -> None:
        self.text = text
        self.final_url = url
        self.url = url
        self.status = 200


def _fake_http(url_to_html: dict, raise_on: str = ""):
    def fake(url, *args, **kwargs):
        if raise_on and raise_on in url:
            raise RuntimeError("simulated status-page fetch failure")
        return _FakeResult(url_to_html.get(url, ""), url)
    return fake


def enriched_source() -> dict[str, object]:
    src = source()
    src["ingestion"] = {
        **src["ingestion"],
        "known_issues_capture": True,
        "status_url_template": STATUS_URL_TEMPLATE,
    }
    return src


def run() -> int:
    print("=" * 60)
    print("Microsoft Windows release-health adapter tests")
    print("=" * 60)

    records = mrh._records_from_windows_release_information(source(), URL, WIN11_HTML, 5)

    check("three current GA versions produce three records", len(records) == 3, str([r.get("version") for r in records]))

    if records:
        first = records[0]
        check("newest current GA version is first (26H1)", first.get("version") == "26H1", str(first.get("version")))
        check("latest OS build captured in official_summary", "28000.2340" in str(first.get("official_summary")), str(first.get("official_summary")))
        check("latest OS build captured in body", "28000.2340" in str(first.get("body")), str(first.get("body"))[:200])
        check("KB resolved from release-history build match (KB5095091)", "KB5095091" in str(first.get("official_summary")) and "KB5095091" in str(first.get("body")), str(first.get("official_summary")))
        check("latest revision date normalized to ISO (2026-06-23)", first.get("published_at") == "2026-06-23T00:00:00Z", str(first.get("published_at")))
        # The title names the exact CUMULATIVE UPDATE, not just the train. It used to be
        # "Windows 11 26H1", which was a complete identity while one record tracked a whole
        # servicing train; with one record per update, dozens of pages would share that title.
        check("title carries software, feature version, build and KB",
              first.get("title") == "Windows 11 26H1 OS Build 28000.2340 (KB5095091)",
              str(first.get("title")))
        check("version field is the feature version (26H1)", first.get("version") == "26H1", str(first.get("version")))
        check("record is official-only: no report_count", first.get("report_count") is None and first.get("update_report_count") is None, str({k: first.get(k) for k in ("report_count", "update_report_count")}))
        check("record is official-only: no evidence/consensus state", first.get("evidence_state") is None and first.get("consensus_label") is None and first.get("consensus_collection_status") is None, str({k: first.get(k) for k in ("evidence_state", "consensus_label", "consensus_collection_status")}))
        check("record classified as official release_health", first.get("source_type") == "release_health" and first.get("official_source_type") == "release_health", str(first.get("source_type")))
        check("record does NOT claim release_notes_captured", first.get("official_note_status") == "official_source_captured", str(first.get("official_note_status")))
        check("record carries official url + capture status", str(first.get("official_url")).startswith("https://learn.microsoft.com") and first.get("capture_status") == "captured-from-official-windows-release-health", str(first.get("capture_status")))
        check("record carries reference official_sources list", isinstance(first.get("official_sources"), list) and len(first.get("official_sources")) >= 1, str(first.get("official_sources")))

    versions = [r.get("version") for r in records]
    check("record order is newest-first (26H1, 25H2, 24H2)", versions == ["26H1", "25H2", "24H2"], str(versions))

    if len(records) >= 2:
        check("second record resolves its own KB (25H2 -> KB5095093)", records[1].get("version") == "25H2" and "KB5095093" in str(records[1].get("official_summary")), str(records[1].get("official_summary")))

    if len(records) >= 3:
        third = records[2]
        check("KB omitted (not guessed) when build has no release-history match (24H2)", third.get("version") == "24H2" and "KB" not in str(third.get("official_summary")) and "26100.9999" in str(third.get("official_summary")), str(third.get("official_summary")))

    check("LTSC servicing row excluded (no 23H2 record)", all(r.get("version") != "23H2" for r in records), str(versions))
    check("footnote-suffixed LTSC version '24H21' never parsed as a version", all(r.get("version") != "24H21" for r in records), str(versions))
    check("end-of-servicing table never reached (no old 21H2 record)", all(r.get("version") != "21H2" for r in records), str(versions))

    # --- structured current-patch identity (target_* fields) ----------------
    if len(records) >= 3:
        first_rec, second_rec, third_rec = records[0], records[1], records[2]
        check("target_feature_version = feature train (26H1)", first_rec.get("target_feature_version") == "26H1", str(first_rec.get("target_feature_version")))
        check("target_os_build = latest OS build (28000.2340)", first_rec.get("target_os_build") == "28000.2340", str(first_rec.get("target_os_build")))
        check("target_kb = unambiguously-mapped KB (KB5095091)", first_rec.get("target_kb") == "KB5095091", str(first_rec.get("target_kb")))
        check("target_release_date = ISO revision date (2026-06-23)", first_rec.get("target_release_date") == "2026-06-23T00:00:00Z", str(first_rec.get("target_release_date")))
        check("target_os_build is train-specific (25H2 -> 26200.8737 / KB5095093)", second_rec.get("target_os_build") == "26200.8737" and second_rec.get("target_kb") == "KB5095093", str({k: second_rec.get(k) for k in ("target_os_build", "target_kb")}))
        check("target_kb empty (never guessed) when build has no unambiguous KB (24H2)", third_rec.get("target_os_build") == "26100.9999" and (third_rec.get("target_kb") or "") == "", str({k: third_rec.get(k) for k in ("target_os_build", "target_kb")}))

    limited = mrh._records_from_windows_release_information(source(), URL, WIN11_HTML, 1)
    check("limit respected (limit=1 -> one record, 26H1)", len(limited) == 1 and limited[0].get("version") == "26H1", str([r.get("version") for r in limited]))

    check("empty HTML yields no records", mrh._records_from_windows_release_information(source(), URL, "", 5) == [], "empty string")
    check("landing/hub page with no table yields no records", mrh._records_from_windows_release_information(source(), URL, LANDING_ONLY_HTML, 5) == [], "landing-only")

    # --- regex + KB-map unit guards -----------------------------------------
    check("version regex fullmatches 24H2 but not the 24H21 footnote form", mrh.VERSION_RE.fullmatch("24H2") is not None and mrh.VERSION_RE.fullmatch("24H21") is None)
    check("version regex matches 26H1 / 25H2", mrh.VERSION_RE.fullmatch("26H1") is not None and mrh.VERSION_RE.fullmatch("25H2") is not None)
    check("build regex fullmatches 26100.8737 but not the ESU token '2026-06 D'", mrh.BUILD_RE.fullmatch("26100.8737") is not None and mrh.BUILD_RE.fullmatch("2026-06 D") is None)
    check("servicing text 'General Availability Channel' is not a version", mrh.VERSION_RE.fullmatch("General Availability Channel") is None)

    kb_map = mrh._build_kb_map(WIN11_HTML)
    check("build->KB map resolves an unambiguous build", kb_map.get("28000.2340") == "KB5095091" and kb_map.get("26200.8737") == "KB5095093", str(kb_map))
    check("build->KB map omits a build with no KB row (26100.9999)", "26100.9999" not in kb_map, str(kb_map))

    # --- per-cumulative-update records, and what is NOT one -----------------
    hist = mrh._records_from_release_history(source(), URL, WIN11_HTML, "", 0)
    builds = [r.get("target_build") for r in hist]
    check("release history yields ONE record per cumulative update",
          sorted(builds) == ["26100.8500", "26200.8655", "26200.8737", "28000.2340"], str(builds))
    check("every history record carries its exact build and its own KB",
          all(r.get("target_build") and r.get("target_kb") for r in hist),
          str([(r.get("target_build"), r.get("target_kb")) for r in hist]))
    check("two updates in one train are two records, not one",
          len([r for r in hist if r.get("version") == "25H2"]) == 2, str(builds))
    check("the feature version is derived from the build prefix, never from row order",
          {r["target_build"]: r["version"] for r in hist}
          == {"28000.2340": "26H1", "26200.8737": "25H2", "26200.8655": "25H2",
              "26100.8500": "24H2"},
          str({r["target_build"]: r["version"] for r in hist}))
    # HOTPATCH is a different servicing channel, not a different view of the same update. Its
    # tables carry no "servicing" column at all, so excluding them was previously an accident of
    # `servicing` being empty rather than a rule -- and 10 hotpatch builds reached the live tree
    # publishing prose that claimed the General Availability Channel. The fixture contains two
    # such rows so the rule is proven, not merely asserted.
    check("hotpatch rows produce no record",
          not [r for r in hist if r.get("target_build") in {"26200.8600", "26100.8600"}],
          str(builds))
    check("...and the fixture really does contain them, so that check is not vacuous",
          WIN11_HTML.count("Hotpatch") == 2, str(WIN11_HTML.count("Hotpatch")))
    # An update serving BOTH channels ships to ordinary users: a substring veto on "LTSC" dropped
    # 57 such rows live, including a train's own current build.
    check("an 'LTSC - General Availability Channel' row is kept, not vetoed",
          "26100.8500" in builds, str(builds))
    # `since` is the window, and it is applied to the row's own availability date.
    windowed = mrh._records_from_release_history(source(), URL, WIN11_HTML, "2026-06-20", 0)
    check("history respects the `since` window",
          sorted(r.get("target_build") for r in windowed) == ["26200.8737", "28000.2340"],
          str([r.get("target_build") for r in windowed]))

    ambiguous_map = mrh._build_kb_map(AMBIGUOUS_HISTORY_HTML)
    check("build->KB map drops ambiguous build (two KBs -> omitted)", "26200.8737" not in ambiguous_map and ambiguous_map.get("26100.8655") == "KB5094126", str(ambiguous_map))

    # --- fetch() profile gate (offline: returns [] before any network call) --
    bad_profile = source()
    bad_profile["ingestion"] = {**bad_profile["ingestion"], "parser_profile": "manual_watch"}
    check("fetch() ignores unsupported parser_profile (returns [] offline)", mrh.fetch(bad_profile, limit=3) == [], "unsupported profile")

    # --- Release Health status-page parser (known / resolved / safeguard) ----
    mixed = mrh._known_issues_from_status_page(STATUS_MIXED_HTML, "24H2")
    check("status parser returns one row per known issue (2)", len(mixed) == 2, str(len(mixed)))
    if len(mixed) == 2:
        resolved_issue, active_issue = mixed[0], mixed[1]
        check("resolved issue -> state resolved + resolving KB extracted", resolved_issue["state"] == "resolved" and resolved_issue["resolving_kb"] == "KB5095093", str(resolved_issue))
        check("N/A originating update parsed as empty build+kb", resolved_issue["originating_build"] == "" and resolved_issue["originating_kb"] == "", str(resolved_issue))
        check("Confirmed issue -> state active, no resolving KB", active_issue["state"] == "active" and active_issue["resolving_kb"] == "", str(active_issue))
        check("originating OS build and KB parsed", active_issue["originating_build"] == "26100.8655" and active_issue["originating_kb"] == "KB5094126", str(active_issue))
        check("last_updated captured", active_issue["last_updated"] == "2026-06-23 10:07 PT", str(active_issue.get("last_updated")))
        check("footer/help safeguard link does NOT create a safeguard hold", all(i["safeguard_id"] == "" for i in mixed), str([i["safeguard_id"] for i in mixed]))

    sg = mrh._known_issues_from_status_page(STATUS_SAFEGUARD_HTML, "23H2")
    check("safeguard ID captured only when explicitly present in the row", len(sg) == 1 and sg[0]["safeguard_id"] == "56789012", str(sg))
    check("empty status HTML -> no issues", mrh._known_issues_from_status_page("", "24H2") == [], "empty")
    check("footer-only status page (no summary table) -> no issues", mrh._known_issues_from_status_page(STATUS_FOOTER_ONLY_HTML, "26H1") == [], "footer-only")

    # --- deterministic roll-up text -----------------------------------------
    roll1 = mrh._issue_rollup_text("Windows 11", "24H2", mixed)
    roll2 = mrh._issue_rollup_text("Windows 11", "24H2", mixed)
    check("roll-up is deterministic (stable across calls)", roll1 == roll2 and roll1 != "", "determinism")
    check("roll-up header counts active/resolved/safeguard correctly", "1 active known issue(s), 1 resolved, 0 safeguard hold(s)" in roll1, roll1.splitlines()[0] if roll1 else "")
    check("roll-up labels it official Microsoft Release Health, not user reports", "Microsoft Release Health status (official)" in roll1 and "not user reports" in roll1, roll1.splitlines()[0] if roll1 else "")
    check("roll-up bullet carries status + originating + last updated + resolving KB", "resolved by KB5095093" in roll1 and "OS Build 26100.8655 KB5094126" in roll1 and "last updated" in roll1, roll1)
    check("empty issue list -> no roll-up text", mrh._issue_rollup_text("Windows 11", "24H2", []) == "", "empty roll")
    sg_roll = mrh._issue_rollup_text("Windows 11", "23H2", sg)
    check("safeguard roll-up counts the hold and shows the ID", "1 safeguard hold(s)" in sg_roll and "safeguard ID 56789012" in sg_roll, sg_roll)

    # --- deterministic issue counts (drive the official_* fields) ------------
    check("_issue_counts returns (active, resolved, safeguard) for mixed page", mrh._issue_counts(mixed) == (1, 1, 0), str(mrh._issue_counts(mixed)))
    check("_issue_counts counts a real safeguard hold", mrh._issue_counts(sg) == (1, 0, 1), str(mrh._issue_counts(sg)))
    check("_issue_counts of empty list is all zeros", mrh._issue_counts([]) == (0, 0, 0), "empty")
    resolved_only = mrh._known_issues_from_status_page(STATUS_RESOLVED_ONLY_HTML, "24H2")
    ra, rr, rs = mrh._issue_counts(resolved_only)
    check("resolved-only page -> 0 active, present would be False (no active warning)", ra == 0 and rr == 2 and rs == 0 and bool(ra or rs) is False, str((ra, rr, rs)))

    # --- fetch() body enrichment (offline via monkeypatched HTTP) -----------
    RELEASE_URL = "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information"
    fake_map = {
        RELEASE_URL: WIN11_HTML,
        STATUS_URL_TEMPLATE.replace("{version_slug}", "26h1"): STATUS_FOOTER_ONLY_HTML,
        STATUS_URL_TEMPLATE.replace("{version_slug}", "25h2"): STATUS_MIXED_HTML,
        STATUS_URL_TEMPLATE.replace("{version_slug}", "24h2"): STATUS_MIXED_HTML,
    }
    _orig = mrh.fetch_text
    try:
        mrh.fetch_text = _fake_http(fake_map)
        enriched = mrh.fetch(enriched_source(), limit=6)
    finally:
        mrh.fetch_text = _orig
    by_ver = {r.get("version"): r for r in enriched}
    check("fetch() still returns the base current versions", set(by_ver) == {"26H1", "25H2", "24H2"}, str(sorted(by_ver)))
    # OFFICIAL KNOWN ISSUES ARE PER VERSION, NOT PER BUILD. Microsoft publishes one status page
    # per servicing train describing its CURRENT state. Copying it onto every build's record makes
    # two false claims at once: a months-old build's page claims today's issue list as its own, and
    # the product page -- which SUMS official_active_issue_count across records -- would publish
    # "223 active official known issues" for Windows 11 where there are 11. Enrich the train's
    # current update only.
    enriched_25 = [r for r in enriched if r.get("version") == "25H2"]
    carriers = [r for r in enriched_25 if r.get("official_active_issue_count") is not None]
    check("known issues attach to exactly ONE record per version",
          len(enriched_25) == 2 and len(carriers) == 1,
          str([(r.get("target_build"), r.get("official_active_issue_count")) for r in enriched_25]))
    check("...and it is the NEWEST update of that train",
          carriers and carriers[0].get("target_build") == "26200.8737",
          str([(r.get("target_build"), r.get("published_at")) for r in enriched_25]))
    check("the superseded build claims no issue counts of its own",
          all(r.get("official_active_issue_count") is None
              and r.get("official_known_issues_present") is None
              for r in enriched_25 if r is not carriers[0]),
          str([(r.get("target_build"), r.get("official_known_issues_present")) for r in enriched_25]))
    # It still tells the reader where that train's issues are published, so nothing is hidden.
    check("every record still points at the per-version status page in its body",
          all("per-version Windows release-health status page" in str(r.get("body"))
              for r in enriched_25), str(enriched_25[-1].get("body"))[-120:])
    if "24H2" in by_ver:
        body24 = str(by_ver["24H2"].get("body"))
        check("24H2 body enriched with official issue roll-up", "Microsoft Release Health status (official)" in body24 and "1 active known issue(s), 1 resolved" in body24, body24[-160:])
        check("enriched record stays official-only (no report/consensus/known_issues fields)", by_ver["24H2"].get("report_count") is None and by_ver["24H2"].get("evidence_state") is None and by_ver["24H2"].get("consensus_collection_status") is None and by_ver["24H2"].get("known_issues_present") is None, str({k: by_ver["24H2"].get(k) for k in ("report_count", "evidence_state", "known_issues_present")}))
        check("24H2 emits official_* count fields (1 active, 1 resolved, 0 safeguard)", by_ver["24H2"].get("official_active_issue_count") == 1 and by_ver["24H2"].get("official_resolved_issue_count") == 1 and by_ver["24H2"].get("official_safeguard_hold_count") == 0, str({k: by_ver["24H2"].get(k) for k in ("official_active_issue_count", "official_resolved_issue_count", "official_safeguard_hold_count")}))
        check("24H2 official_known_issues_present true when active issues exist", by_ver["24H2"].get("official_known_issues_present") is True, str(by_ver["24H2"].get("official_known_issues_present")))
        check("official_* fields never populate known_issues_present or complaint_themes", by_ver["24H2"].get("known_issues_present") is None and by_ver["24H2"].get("complaint_themes") is None, "separation")
    if "26H1" in by_ver:
        body26 = str(by_ver["26H1"].get("body"))
        check("26H1 (no known issues) body NOT enriched, base intact", "Microsoft Release Health status (official)" not in body26 and "on the General Availability Channel" in body26, body26[-120:])
        check("26H1 (no issues parsed) emits NO official_* fields", by_ver["26H1"].get("official_active_issue_count") is None and by_ver["26H1"].get("official_known_issues_present") is None, str(by_ver["26H1"].get("official_active_issue_count")))

    # --- status-page fetch failure must leave the base record intact --------
    _orig2 = mrh.fetch_text
    try:
        mrh.fetch_text = _fake_http({RELEASE_URL: WIN11_HTML}, raise_on="status-windows-11")
        failed = mrh.fetch(enriched_source(), limit=6)
    finally:
        mrh.fetch_text = _orig2
    fby = {r.get("version"): r for r in failed}
    check("status fetch failure still yields the base records", set(fby) == {"26H1", "25H2", "24H2"}, str(sorted(fby)))
    if "24H2" in fby:
        fbody = str(fby["24H2"].get("body"))
        check("status fetch failure leaves base body unmodified (no roll-up)", "Microsoft Release Health status (official)" not in fbody and "on the General Availability Channel" in fbody, fbody[-120:])

    # --- known_issues_capture unset -> no enrichment attempt at all ----------
    _orig3 = mrh.fetch_text
    try:
        mrh.fetch_text = _fake_http({RELEASE_URL: WIN11_HTML}, raise_on="status-windows-11")
        no_capture = mrh.fetch(source(), limit=6)  # source() has no known_issues_capture
    finally:
        mrh.fetch_text = _orig3
    check("known_issues_capture unset -> no status fetch, base records returned", {r.get("version") for r in no_capture} == {"26H1", "25H2", "24H2"}, str(sorted({r.get("version") for r in no_capture})))

    # --- K5: a listed release is recovered or REPORTED, never silently dropped ----------------------
    # The 23H2 out-of-band update KB5136483 (22631.7714, 2026-11-13) went 19 days without a page while
    # the run log named nothing. A build cell that names more than a bare build yields its ONE current
    # build; a row that cannot be established is a listing refusal with its reason and date.
    k5_html = K5_HTML
    k5_refusals: list = []
    k5 = mrh._records_from_release_history(source(), URL, k5_html, "2025-12-01", 0, k5_refusals)
    k5_by = {(r["version"], r["target_build"]): r for r in k5}
    oob = k5_by.get(("23H2", "22631.7714"), {})
    check("K5a a 23H2 out-of-band row whose build cell names the 22H2 and 23H2 builds yields the 23H2 record "
          "(version, build, KB, OOB type, date) through the normal record path",
          oob.get("target_kb") == "KB5136483" and oob.get("update_type") == "2026-11 OOB"
          and oob.get("published_at") == "2026-11-13T00:00:00Z" and oob.get("target_build") == "22631.7714"
          and ("23H2", "22621.7714") not in k5_by, sorted(k5_by))
    by_reason = {r["reason"]: r for r in k5_refusals}
    na = by_reason.get("servicing_not_general_availability", {})
    check("K5b a current version's in-window row on no General Availability channel is a listing refusal "
          "with its version, build, date and reason; an LTSC-only row and a hotpatch row stay silent",
          na.get("record_id") == "23H2:22631.7720" and na.get("release_date") == "2026-11-20"
          and not any("26200.9999" in r["record_id"] or "26200.8600" in r["record_id"] for r in k5_refusals),
          k5_refusals)
    amb = by_reason.get("build_cell_ambiguous", {})
    check("K5c a build cell naming two current builds is refused by name, not guessed, and yields no record",
          amb.get("release_date") == "2026-11-22" and ("25H2", "26200.10100") not in k5_by
          and ("23H2", "22631.7800") not in k5_by, (amb, sorted(k5_by)))
    _orig5 = mrh.fetch_text
    k5_probe: dict = {}
    try:
        mrh.fetch_text = _fake_http({RELEASE_URL: k5_html})
        k5_fetched = mrh.fetch(source(), limit=6, probe=k5_probe)
    finally:
        mrh.fetch_text = _orig5
    lr = {r["reason"]: r for r in k5_probe.get("listing_refusals") or []}
    check("K5d fetch() hands the runner its listing refusals (patch_ingest passes probe to adapters that "
          "declare it); one newer than every produced record (11-20 after 25H2's 11-19) is flagged newer_than_produced",
          "probe" in inspect.signature(mrh.fetch).parameters
          and any(r.get("target_build") == "22631.7714" for r in k5_fetched)
          and lr.get("servicing_not_general_availability", {}).get("newer_than_produced") is True
          and set(lr) == {"servicing_not_general_availability", "build_cell_ambiguous"}, k5_probe)

    # --- K5 review: the refusal floor is the PRODUCT's newest release; channel rules; KB pairing -----------
    def k5r_fetch(html: str) -> tuple[list, list]:
        src = source()
        src["ingestion"] = {**src["ingestion"], "history_since": "2025-12-01"}
        probe: dict = {}
        orig = mrh.fetch_text
        try:
            mrh.fetch_text = _fake_http({RELEASE_URL: html})
            recs = mrh.fetch(src, limit=6, probe=probe)
        finally:
            mrh.fetch_text = orig
        return recs, list(probe.get("listing_refusals") or [])

    k5r_recs, k5r_refs = k5r_fetch(K5R_HTML)
    k5r_by = {(r["version"], r["target_build"]): r for r in k5r_recs}
    k5r_ref = {(r["record_id"], r["reason"]): r for r in k5r_refs}
    k5r_expected = {
        ("24H2:26100.10201", "servicing_not_general_availability"),
        ("23H2:22631.7714", "servicing_not_general_availability"),
        ("23H2:22631.7716", "kb_cell_ambiguous"),
        ("23H2:22631.7718", "kb_cell_ambiguous"),
        ("23H2:22631.7799", "availability_date_unparseable"),
    }
    check("K5e (review MUST-1) a 23H2 row of 2026-11-13, the newest on its line, is refused while 24H2/25H2 produced "
          "2026-12-09: it is listed but NOT newer_than_produced (the floor is the product's newest release, not the "
          "line's)", k5r_ref.get(("23H2:22631.7714", "servicing_not_general_availability"), {}).get("release_date")
          == "2026-11-13"
          and k5r_ref[("23H2:22631.7714", "servicing_not_general_availability")].get("newer_than_produced") is False
          and max(r["published_at"] for r in k5r_recs if r["version"] == "23H2") == "2026-11-12T00:00:00Z", k5r_refs)
    check("K5f (review A5 + A8) a refusal dated the SAME day as the newest release produced (24H2, 2026-12-09) and an "
          "undated one are not newer; no refusal of this fixture is newer_than_produced",
          k5r_ref.get(("24H2:26100.10201", "servicing_not_general_availability"), {}).get("newer_than_produced")
          is False and len(k5r_refs) == 5
          and all(r.get("newer_than_produced") is False for r in k5r_refs), k5r_refs)
    check("K5g (review SHOULD-2, A2, A3, A7) exactly the expected refusals: an LTSC-only row and a hotpatch row with an "
          "ambiguous build cell and an ambiguous row older than history_since stay silent; an undated GA row of a "
          "current version is reported", set(k5r_ref) == k5r_expected
          and k5r_ref.get(("23H2:22631.7799", "availability_date_unparseable"), {}).get("release_date") == "",
          sorted(k5r_ref))
    check("K5h (review SHOULD-1) a two-KB cell is paired with the chosen build: by each KB's own version label in "
          "either order, else by the same position as the build; a label in another form or unequal counts is "
          "refused (kb_cell_ambiguous), never the first KB",
          k5r_by.get(("23H2", "22631.7712"), {}).get("target_kb") == "KB5136481"
          and k5r_by.get(("23H2", "22631.7713"), {}).get("target_kb") == "KB5136479"
          and k5r_by.get(("23H2", "22631.7717"), {}).get("target_kb") == "KB5136493"
          and ("23H2", "22631.7716") not in k5r_by and ("23H2", "22631.7718") not in k5r_by
          and mrh._row_kb("KB5136482 (22H2), KB5136483 (23H2)", "22621.7714, 22631.7714", "22631.7714", "23H2")
          == ("KB5136483", "")
          and mrh._row_kb("KB5136483 (23H2), KB5136482 (22H2)", "22621.7714, 22631.7714", "22631.7714", "23H2")
          == ("KB5136483", "")
          and mrh._row_kb("KB5136482 (22H2), KB5136484 (22H2)", "22621.7714, 22631.7714", "22631.7714", "23H2")
          == ("", "kb_cell_ambiguous")
          and mrh._row_kb("KB5136483", "22631.7714", "22631.7714", "23H2") == ("KB5136483", ""),
          sorted((k, v.get("target_kb")) for k, v in k5r_by.items()))

    def consumer_label(refs: list) -> tuple[str, dict]:
        """The REAL state writer and public-state reader over Windows' own configured source."""
        import yaml
        import build_monitoring_projection as mon
        from datetime import datetime, timezone
        from lib import state as st
        sources = yaml.load((_REPO / "auxsays" / "_data" / "patch_ingestion_sources.yml").read_text(encoding="utf-8"),
                            Loader=yaml.SafeLoader)
        win = next(s for s in sources if isinstance(s, dict) and s.get("product_id") == "microsoft-windows-11")
        state: dict = {}
        st.update_source_success(state, "microsoft-windows-11", checked_at="2026-12-10T09:00:00Z", duration_ms=1,
                                 adapter="microsoft_release_health", fetched=len(k5r_recs), written=0,
                                 skipped=len(k5r_recs), listing_refusals=refs)
        bucket = state["sources"]["microsoft-windows-11"]
        now = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
        return mon.STATE_LABELS[mon.derive_state(win, bucket, now=now)], bucket

    older_label, older_bucket = consumer_label(k5r_refs)
    _newer_recs, newer_refs = k5r_fetch(K5R_HTML.replace("<!--NEWER-->", K5R_NEWER_ROW))
    newer_label, _nb = consumer_label(newer_refs)
    check("K5i (review MUST-1, consumer side) with only older refusals the real update_source_success + derive_state "
          "keep Windows at 'Official updates monitored' and the bucket still lists all five refusals with the "
          "'older release(s)' note; a refusal dated after the newest release produced (2026-12-10) is not "
          "'monitored'", older_label == "Official updates monitored"
          and older_bucket.get("status") == "healthy" and older_bucket.get("listing_refused_count") == 5
          and "older release(s)" in str(older_bucket.get("last_health_note"))
          and newer_label != "Official updates monitored"
          and any(r.get("newer_than_produced") is True and r.get("release_date") == "2026-12-10" for r in newer_refs),
          (older_label, newer_label, older_bucket.get("last_health_note")))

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
