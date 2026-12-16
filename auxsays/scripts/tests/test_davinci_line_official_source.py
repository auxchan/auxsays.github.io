#!/usr/bin/env python3
"""A DaVinci Resolve release (or release-line) page never cites a beta announcement as its official source.

Run with: python auxsays/scripts/tests/test_davinci_line_official_source.py

The 21 release-line page cited Blackmagic's Public Beta 1 press release in its three official-source
fields, the URL the 21 Public Beta 1 page cites. Its notes were the stable "DaVinci Resolve 21"
support-download entry. Covers, offline:
  * PRODUCER RULES (fail the build): the support-downloads adapter cites the support page for a stable
    release; a record it creates cites that page in all three fields; a refresh keeps a stored source
    (so a corrected page stays corrected, and a stray incoming URL cannot replace it); the consensus
    writer may not write these fields; no producer script or workflow hard-codes a Blackmagic press
    release URL;
  * `migrate_davinci_line_official_source.py` on a temporary tree: what it corrects (from the record's
    own notes), what it refuses, that nothing else on the record or in the tree changes, and that it is
    idempotent;
  * the tracked corpus: WARNS (never fails) for each stable DaVinci record that cites a URL a beta
    record cites, so a future case is visible without reddening main on a runtime write.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

import yaml  # noqa: E402

import adapters.blackmagic_support_downloads as adapter  # noqa: E402
import apply_consensus_to_records as acr  # noqa: E402
import migrate_davinci_line_official_source as migration  # noqa: E402
from lib.production_sources import iter_production_sources  # noqa: E402
from lib.write_update_record import _front_matter, write_record  # noqa: E402

GENERATED = _REPO / "auxsays" / "updates" / "generated"
SUPPORT = "https://www.blackmagicdesign.com/support/family/davinci-resolve-and-fusion"
BETA_URL = "https://www.blackmagicdesign.com/media/release/20260414-01"
NOTE_FIELDS = (*migration.SOURCE_FIELDS, "official_patch_notes_source_type", "official_source_classification_note")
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
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


def warn(label: str) -> None:
    print(f"  WARN  {label}")


SOURCE = {
    "company_id": "blackmagic-design", "product_id": "blackmagic-davinci", "company": "Blackmagic Design",
    "software": "DaVinci Resolve", "public_category": "Video / Production",
    "ingestion": {"official_url": SUPPORT},
}


def vendor_record(version: str, **overrides) -> dict:
    item = {"id": f"id-{version}", "name": f"DaVinci Resolve Studio {version}", "platforms": ["Windows"],
            "desc": "This software update installs the final release.", "date": "03 Jun 2026"}
    record = adapter._record_from_download(SOURCE, item, version, {"is_beta": False},
                                           "https://example.invalid/downloads.json")
    record["source_last_checked"] = "2026-12-16T00:00:00Z"
    record.update(overrides)
    return record


def notes(entry: str, channel: str = "Stable", support: str = SUPPORT) -> str:
    return "\n".join([
        f"{migration.NOTES_HEAD} {entry}", "", f"Channel: {channel}", "", "Release date: 2026-06-03", "",
        "A vendor summary. " * 3, "", f"Official support page: {support}", "",
        "AUXSAYS note: this is official download-portal metadata, not broad community consensus.",
    ])


def _page(tmp: Path, name: str, version: str, url: str, body: str, **extra) -> Path:
    data = {
        "layout": "aux-update", "title": f"DaVinci Resolve {version} official update breakdown",
        "permalink": f"/updates/blackmagic-design/davinci-resolve/{version.lower().replace(' ', '-')}/",
        "update_entry": True, "update_product": "DaVinci Resolve", "update_source_name": "Blackmagic Design",
        "update_source_url": url, "update_version": version,
        "update_published_at": "2026-06-03T00:00:00Z", "update_report_count": 49,
        "quick_verdict": f"INSUFFICIENT DATA: DaVinci Resolve {version} has 49 user reports found.",
        "company_id": "blackmagic-design", "product_id": "blackmagic-davinci",
        "official_patch_notes_source_type": "vendor-release-page",
        "official_source_classification_note": "Blackmagic's source is a vendor release page for the announcement.",
        "official_patch_notes_source_url": url, "official_patch_notes_body": body,
        "source_last_checked": "2026-07-01T15:14:39Z", "primary_official_source": url,
        "official_source_attempts": [{"at": "2026-07-01T15:14:39Z", "url": SUPPORT, "status": "captured"}],
        "status_events": [{"at": "2026-06-03T00:00:00Z", "label": "Update released", "note": "n"}],
        "record_last_updated": "2026-01-01T00:00:00Z",
        **extra,
    }
    path = tmp / name
    path.write_text("---\n" + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120) + "---\n",
                    encoding="utf-8", newline="\n")
    return path


def front(path: Path) -> dict:
    return _front_matter(path)[0]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------- producer rules

def test_adapter_cites_support_page() -> None:
    print("\n-- producer: the adapter's stable record cites the support page")
    rec = vendor_record("21")
    for field in ("source_url", "official_url", "official_patch_notes_source_url"):
        check(f"adapter {field} is the support page", rec.get(field) == SUPPORT, repr(rec.get(field)))
    check("no adapter source field is a press-release URL",
          not any("/media/release/" in str(rec.get(f) or "") for f in
                  ("source_url", "official_url", "official_patch_notes_source_url")))
    check("the adapter's stable notes name the support page they were read from",
          migration.stated_stable_source({"official_patch_notes_body": rec["body"]}) == SUPPORT)


def test_created_record_cites_support_page() -> None:
    print("\n-- producer: a record the adapter creates cites the support page in all three fields")
    tmp = Path(tempfile.mkdtemp())
    try:
        path, action = write_record(tmp, vendor_record("22"))
        fm = front(path)
        check("created", action == "created", action)
        for field in migration.SOURCE_FIELDS:
            check(f"created {field} is the support page", fm.get(field) == SUPPORT, repr(fm.get(field)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_refresh_keeps_a_corrected_source() -> None:
    print("\n-- producer: a scheduled refresh keeps a corrected page's source")
    tmp = Path(tempfile.mkdtemp())
    try:
        path = _page(tmp, "2026-04-14-davinci-resolve-21.md", "21", SUPPORT, notes("DaVinci Resolve Studio 21"),
                     official_patch_notes_source_type="download_portal",
                     official_source_classification_note="Corrected note.", update_identity_scope="release_line")
        before = front(path)
        refreshed, action = write_record(tmp, vendor_record("21"))
        after = front(refreshed)
        check("the stable entry refreshes the same record", refreshed == path, f"{refreshed} {action}")
        for field in NOTE_FIELDS:
            check(f"refresh keeps {field}", after.get(field) == before.get(field),
                  f"{before.get(field)!r} -> {after.get(field)!r}")
        check("refresh keeps the count, the verdict and the release day",
              all(after.get(k) == before.get(k) for k in
                  ("update_report_count", "quick_verdict", "update_published_at")))
        stray = vendor_record("21", source_url=BETA_URL, official_url=BETA_URL,
                              official_patch_notes_source_url=BETA_URL, primary_official_source=BETA_URL)
        write_record(tmp, stray)
        again = front(path)
        check("an incoming beta URL cannot replace a stored source",
              all(again.get(f) == SUPPORT for f in migration.SOURCE_FIELDS),
              repr({f: again.get(f) for f in migration.SOURCE_FIELDS}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_consensus_writer_cannot_write_sources() -> None:
    print("\n-- producer: the consensus writer may not write the official-source fields")
    writable = set(acr.WRITEABLE_FIELDS) | set(acr.COLLECTOR_WRITABLE_FIELDS)
    check("no official-source field is consensus-writable", not (set(NOTE_FIELDS) & writable),
          repr(sorted(set(NOTE_FIELDS) & writable)))
    check("update_source_url is a protected field", "update_source_url" in acr.PROTECTED_FIELDS)


def test_no_producer_hardcodes_a_press_release() -> None:
    print("\n-- producer: no script or workflow hard-codes a Blackmagic press-release URL")
    pattern = re.compile(r"blackmagicdesign\.com/(?:[a-z]{2}/)?media/release/\d")
    scanned = 0
    offenders = []
    # Tests (excluded by the reader) name the URL as a fixture; a migration names it as the defect it corrects.
    sources = [(src.rel, src.text) for src in iter_production_sources(
        "**/*.py", expect=("adapters/blackmagic_support_downloads.py", "lib/write_update_record.py",
                           "fetch_davinci_updates.py")) if not src.name.startswith("migrate_")]
    sources += [(path.relative_to(_REPO).as_posix(), path.read_text(encoding="utf-8", errors="replace"))
                for path in sorted((_REPO / ".github" / "workflows").glob("*.yml"))]
    for rel, text in sources:
        scanned += 1
        if pattern.search(text):
            offenders.append(rel)
    check("scanned the producers (non-vacuous)", scanned >= 50, f"scanned {scanned}")
    check("no producer hard-codes a press-release URL", not offenders, "; ".join(offenders))


# ---------------------------------------------------------------------------- migration

def test_migration() -> None:
    print("\n-- migration on a temporary tree")
    tmp = Path(tempfile.mkdtemp())
    try:
        beta = _page(tmp, "2026-04-14-davinci-resolve-21-public-beta-1.md", "21 Public Beta 1", BETA_URL,
                     "Beta announcement text.")
        line = _page(tmp, "2026-04-14-davinci-resolve-21.md", "21", BETA_URL, notes("DaVinci Resolve Studio 21"),
                     update_identity_scope="release_line")
        unproven = _page(tmp, "2026-04-15-davinci-resolve-20-9.md", "20.9", BETA_URL, "Hand-written notes.")
        beta_notes = _page(tmp, "2026-04-16-davinci-resolve-20-8.md", "20.8", BETA_URL,
                           notes("DaVinci Resolve Studio 20.8", channel="Public beta"))
        clean = _page(tmp, "2026-06-03-davinci-resolve-21-0.md", "21.0", SUPPORT, notes("DaVinci Resolve Studio 21"))
        other = tmp / "2026-01-01-other-product-1.md"
        other.write_text("---\nproduct_id: other\nupdate_version: '1'\nupdate_source_url: " + BETA_URL + "\n---\n",
                         encoding="utf-8", newline="\n")

        items = {i["file"]: i for i in migration.plan(tmp)}
        check("the line page is corrected from its own notes",
              items.get(line.name, {}).get("action") == "correct"
              and items[line.name].get("after") == SUPPORT, repr(items.get(line.name)))
        check("a stable record whose notes are not the vendor entry is refused",
              items.get(unproven.name, {}).get("action") == "refuse", repr(items.get(unproven.name)))
        check("a record whose notes are not a Stable entry is refused",
              items.get(beta_notes.name, {}).get("action") == "refuse", repr(items.get(beta_notes.name)))
        check("beta, clean and other-product records are not selected",
              not ({beta.name, clean.name, other.name} & set(items)), repr(sorted(items)))

        before_line = front(line)
        hashes = {p.name: _sha(p) for p in tmp.glob("*.md")}
        done = migration.apply(tmp, list(items.values()), stamp="2026-12-16T00:00:00Z")
        after_line = front(line)
        check("one record corrected", [d["file"] for d in done] == [line.name], repr(done))
        check("all three source fields cite the support page",
              all(after_line.get(f) == SUPPORT for f in migration.SOURCE_FIELDS))
        check("the source type is the download portal",
              after_line.get("official_patch_notes_source_type") == "download_portal")
        note = str(after_line.get("official_source_classification_note") or "")
        check("the note names the entry and the line, and says the beta's source is the beta's",
              "DaVinci Resolve Studio 21, the first stable release of the 21 line" in note
              and "beta's own page" in note and "vendor release page" not in note, note)
        check("record_last_updated is stamped", after_line.get("record_last_updated") == "2026-12-16T00:00:00Z")
        changed = sorted(k for k in set(before_line) | set(after_line) if before_line.get(k) != after_line.get(k))
        check("nothing else on the record changes",
              changed == sorted({*NOTE_FIELDS, "record_last_updated"}), repr(changed))
        others = sorted(n for n, h in hashes.items() if n != line.name and _sha(tmp / n) != h)
        check("no other file changes (refused records included)", not others, repr(others))
        check("a second run finds nothing to correct",
              not [i for i in migration.plan(tmp) if i["action"] == "correct"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------- corpus (warn only)

def test_corpus() -> None:
    print("\n-- tracked corpus (warns, never fails)")
    records = migration._davinci_records(GENERATED)
    betas = [f for _, f in records if migration.is_beta_version(f.get("update_version"))]
    check("read the DaVinci corpus (non-vacuous)", len(records) >= 100 and len(betas) >= 1,
          f"{len(records)} records, {len(betas)} beta")
    beta_urls = migration.beta_source_urls(records)
    citing = []
    for path, fm in records:
        if migration.is_beta_version(fm.get("update_version")):
            continue
        hit = [f for f in migration.SOURCE_FIELDS if str(fm.get(f) or "").strip() in beta_urls]
        if hit:
            citing.append(f"{path.name} ({fm.get('update_identity_scope') or 'release'}): {', '.join(hit)}")
    for line in citing:
        warn(f"stable DaVinci record cites a beta announcement: {line}")
    if not citing:
        print("  info  no stable DaVinci record cites a beta announcement")


def run() -> int:
    print("=" * 60)
    print("DaVinci official source: never a beta announcement on a release page")
    print("=" * 60)
    for test in (test_adapter_cites_support_page, test_created_record_cites_support_page,
                 test_refresh_keeps_a_corrected_source, test_consensus_writer_cannot_write_sources,
                 test_no_producer_hardcodes_a_press_release, test_migration, test_corpus):
        try:
            test()
        except Exception as exc:  # a crash is a failure with its own label, never a missing Results line
            check(f"{test.__name__} ran without raising", False, "".join(traceback.format_exception(exc))[-1500:])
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
    raise SystemExit(run())
