#!/usr/bin/env python3
"""DaVinci Resolve release days and the 21 / 21.0 names.

Run with: python auxsays/scripts/tests/test_davinci_release_dates.py

Covers, offline:
  * the record writer's `correct_publication_date` and the refresh that lets a vendor-LISTED day
    correct a stored one (and nothing else does);
  * `migrate_davinci_release_dates.py` on a temporary tree: what it corrects, what it refuses, that it
    is idempotent and touches no other file;
  * the "N.0" first-release label and the line page's sentence about it, and that the scoped
    consensus writer actually writes that label;
  * the tracked corpus: every DaVinci record states one release day, and 21.0 carries its label.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

import yaml  # noqa: E402

import adapters.blackmagic_support_downloads as adapter  # noqa: E402
import migrate_davinci_release_dates as migration  # noqa: E402
from apply_consensus_to_records import _published_phrase  # noqa: E402
import apply_consensus_to_records as acr  # noqa: E402
from collections import Counter  # noqa: E402
from lib import davinci_release_line as drl  # noqa: E402
from lib.write_update_record import (  # noqa: E402
    InvalidPublicationDate, _front_matter, correct_publication_date, write_record,
)

GENERATED = _REPO / "auxsays" / "updates" / "generated"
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


SOURCE = {
    "company_id": "blackmagic-design", "product_id": "blackmagic-davinci", "company": "Blackmagic Design",
    "software": "DaVinci Resolve", "public_category": "Video / Production",
    "ingestion": {"official_url": "https://www.blackmagicdesign.com/support/family/davinci-resolve-and-fusion"},
}


def vendor_record(version: str, item: dict) -> dict:
    base = {"id": f"id-{version}", "name": f"DaVinci Resolve Studio {version} Update", "platforms": ["Windows"],
            "desc": "Update."}
    record = adapter._record_from_download(SOURCE, {**base, **item}, version, {"is_beta": False},
                                           "https://example.invalid/downloads.json")
    record["source_last_checked"] = "2026-12-16T00:00:00Z"
    return record


def front(path: Path) -> dict:
    return _front_matter(path)[0]


def test_correct_publication_date() -> None:
    print("\n-- correct_publication_date")
    rec = {
        "update_published_at": "2026-11-05T00:00:00Z",
        "status_events": [{"at": "2026-11-05T00:00:00Z", "label": "Published", "note": "x"},
                          {"at": "2026-11-05T09:02:58Z", "label": "User reports found", "note": "y"}],
        "official_patch_notes_body": "Official Blackmagic support-download entry: X\nRelease date: 2026-11-05\n\nDesc",
    }
    moved = correct_publication_date(rec, "2026-11-04T00:00:00Z")
    check("returns the move", moved == {"from": "2026-11-05", "to": "2026-11-04"}, repr(moved))
    check("update_published_at moves", rec["update_published_at"] == "2026-11-04T00:00:00Z")
    check("the release event moves", rec["status_events"][0]["at"] == "2026-11-04T00:00:00Z")
    check("a later event on the old day keeps its time", rec["status_events"][1]["at"] == "2026-11-05T09:02:58Z")
    check("the notes' release-date line moves", "Release date: 2026-11-04" in rec["official_patch_notes_body"]
          and "2026-11-05" not in rec["official_patch_notes_body"])
    check("the same day again changes nothing", correct_publication_date(rec, "2026-11-04") is None)
    other = {"update_published_at": "2026-04-14T00:00:00Z",
             "official_patch_notes_body": "Release date: 2026-06-03"}
    correct_publication_date(other, "2026-06-03")
    check("a notes line stating another day is left alone", other["official_patch_notes_body"] == "Release date: 2026-06-03")
    try:
        correct_publication_date({"update_published_at": "2026-11-05T00:00:00Z"}, "November 4, 2026")
        refused = False
    except InvalidPublicationDate:
        refused = True
    check("a non-ISO day is refused", refused)


def test_refresh_carries_listed_day() -> None:
    print("\n-- refresh: only a listed day corrects a stored one")
    tmp = Path(tempfile.mkdtemp())
    try:
        first = vendor_record("21.2", {"date": "", "numericDate": 1793840400000})  # timestamp only: 11-05
        path, action = write_record(tmp, first)
        check("created from the timestamp day", action == "created" and front(path)["update_published_at"].startswith("2026-11-05"))
        check("the basis is not written to the page", "published_at_basis" not in front(path))
        stamped = vendor_record("21.2", {"date": "", "numericDate": 1793926800000})  # timestamp: 11-06
        write_record(tmp, stamped)
        check("a timestamp day never moves a stored day", front(path)["update_published_at"].startswith("2026-11-05"))
        listed = vendor_record("21.2", {"date": "04 Nov 2026", "numericDate": 1793840400000})
        path2, action2 = write_record(tmp, listed)
        fm = front(path2)
        check("the listed day corrects the stored day in place", path2 == path and action2 == "refreshed"
              and fm["update_published_at"] == "2026-11-04T00:00:00Z", f"{path2} {action2} {fm.get('update_published_at')}")
        check("its release event moves with it", fm["status_events"][0]["at"] == "2026-11-04T00:00:00Z")
        check("its notes state the listed day", "Release date: 2026-11-04" in fm["official_patch_notes_body"])
        check("the file keeps its name", sorted(p.name for p in tmp.glob("*.md")) == [path.name])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _write(tmp: Path, name: str, version: str, published: str, notes_day: str, width: int = 110) -> Path:
    data = {
        "product_id": "blackmagic-davinci", "update_version": version,
        "update_published_at": f"{published}T00:00:00Z",
        "status_events": [{"at": f"{published}T00:00:00Z", "label": "Update released", "note": "n"}],
        "official_patch_notes_body": (f"{migration.NOTES_HEAD} DaVinci Resolve Studio {version}\nChannel: Stable\n"
                                      f"Release date: {notes_day}\n\n" + "A long vendor summary line. " * 8),
        "record_note": "A long sentence that a narrow writer wraps differently from a wide one, on purpose " * 2,
        "record_last_updated": "2026-01-01T00:00:00Z",
    }
    path = tmp / name
    path.write_text("---\n" + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=width) + "---\n",
                    encoding="utf-8", newline="\n")
    return path


def test_migration() -> None:
    print("\n-- migrate_davinci_release_dates on a temporary tree")
    tmp = Path(tempfile.mkdtemp())
    try:
        gen = tmp / "generated"
        gen.mkdir()
        shift = _write(gen, "2026-11-05-davinci-resolve-21-2.md", "21.2", "2026-11-05", "2026-11-05")
        line = _write(gen, "2026-04-14-davinci-resolve-21.md", "21", "2026-04-14", "2026-06-03", width=120)
        odd = _write(gen, "2026-11-07-davinci-resolve-21-1.md", "21.1", "2026-11-07", "2026-11-07")
        fine = _write(gen, "2026-10-02-davinci-resolve-21-1-1.md", "21.1.1", "2026-10-02", "2026-10-02")
        other = gen / "2026-11-05-other.md"
        other.write_text("---\nproduct_id: obs-studio\nupdate_version: '21.2'\nupdate_published_at: '2026-11-05'\n---\n",
                         encoding="utf-8", newline="\n")
        listed = tmp / "listed.json"
        listed.write_text(json.dumps({"versions": {
            "21.2": {"listed": "2026-11-04"}, "21": {"listed": "2026-06-03"},
            "21.1": {"listed": "2026-09-08"}, "21.1.1": {"listed": "2026-10-02"}}}), encoding="utf-8")
        receipt = tmp / "receipt.json"
        before = {p.name: p.read_bytes() for p in gen.glob("*.md")}
        started = migration._now()
        plan = {i["version"]: (i["action"], i["basis"]) for i in migration.plan(gen, json.loads(listed.read_text())["versions"])}
        check("a stored day one after the listed day, stated by the notes, is a UTC shift",
              plan.get("21.2") == ("correct", "utc_shift"), repr(plan))
        check("a stored day the record's own notes contradict with the listed day is corrected",
              plan.get("21") == ("correct", "own_notes"), repr(plan))
        check("a difference the store cannot explain is refused",
              plan.get("21.1") == ("refuse", "day_source_not_shown_by_store"), repr(plan))
        check("a record already on its listed day is not planned", "21.1.1" not in plan, repr(plan))
        rc = migration.main(["--write", "--generated-dir", str(gen), "--listed", str(listed), "--receipt", str(receipt)])
        got = json.loads(receipt.read_text(encoding="utf-8"))
        check("the write run succeeds with no other record changed", rc == 0 and got["other_records_changed"] == [], repr(got))
        check("exactly the two explained records are corrected",
              sorted(d["version"] for d in got["corrected"]) == ["21", "21.2"], repr(got["corrected"]))
        check("the refused record is listed in the receipt", [r["version"] for r in got["refused"]] == ["21.1"])
        check("21.2 now states the listed day", front(shift)["update_published_at"] == "2026-11-04T00:00:00Z")
        check("21 now states its notes' day", front(line)["update_published_at"] == "2026-06-03T00:00:00Z")
        stamps = {path.name: str(front(path).get("record_last_updated")) for path in (shift, line)}
        check("a corrected record is stamped as modified by this run, like a refresh that moves its day",
              all(stamp >= started and stamp.endswith("Z") for stamp in stamps.values()), repr(stamps))
        check("the receipt names the commit it ran on (none outside a repository) and whether the records were it",
              "base_commit" in got and got.get("records_match_base_commit") is (got.get("base_commit") is not None)
              and got.get("records_match_base_commit") is False, repr({k: got.get(k) for k in ("base_commit", "records_match_base_commit")}))
        digest = lambda files: hashlib.sha256("".join(  # noqa: E731
            f"{name} {hashlib.sha256(data).hexdigest()}\n" for name, data in sorted(files.items())).encode()).hexdigest()
        after = {p.name: p.read_bytes() for p in gen.glob("*.md")}
        check("the receipt's tree digests are the exact record trees before and after the run",
              got.get("generated_tree_sha256_before") == digest(before)
              and got.get("generated_tree_sha256_after") == digest(after) and digest(before) != digest(after),
              repr({k: got.get(k) for k in ("generated_tree_sha256_before", "generated_tree_sha256_after")}))
        check("the refused, unplanned and other-product files are byte-identical",
              all(p.read_bytes() == before[p.name] for p in (odd, fine, other)))
        changed = [ln for ln in __import__("difflib").unified_diff(
            before[shift.name].decode().splitlines(), shift.read_text(encoding="utf-8").splitlines(), n=0)
            if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
        check("only the three day lines and the modification stamp change, in the width the file was stored in",
              len(changed) == 8 and all("record_last_updated" in ln or "2026-11-0" in ln for ln in changed),
              "\n".join(changed))
        again = migration.plan(gen, json.loads(listed.read_text())["versions"])
        check("a second run finds only the refused record", [(i["version"], i["action"]) for i in again] == [("21.1", "refuse")])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_first_release_label() -> None:
    print("\n-- the first release of a line, spelled N.0")
    tracked = ["20", "20.0.1", "21", "21.0", "21.0.1", "21.2", "12.0", "12.1"]
    fields = drl.first_release_fields("DaVinci Resolve", "21.0", tracked)
    check("21.0 is labelled the first stable release of the 21 line",
          fields.get("update_channel_label") == "First stable release of the 21 line", repr(fields))
    check("its note names the vendor's name for it and the line page",
          '"DaVinci Resolve 21"' in fields.get("record_note", "") and "whole 21 line" in fields.get("record_note", ""))
    check("an N.0 with no bare N record is not labelled", drl.first_release_fields("DaVinci Resolve", "12.0", tracked) == {})
    check("a point release is not labelled", drl.first_release_fields("DaVinci Resolve", "21.0.1", tracked) == {})
    pair = ["22", "22.0"]
    check("the label and the line page's note always agree on which page is the first release",
          bool(drl.first_release_fields("DaVinci Resolve", "22.0", pair))
          == ("own page as 22.0" in drl.identity_fields("DaVinci Resolve", "22", pair).get("record_note", "")))
    note21 = drl.identity_fields("DaVinci Resolve", "21", tracked)["record_note"]
    note20 = drl.identity_fields("DaVinci Resolve", "20", tracked)["record_note"]
    check("the 21 line page names its first release's page", "has its own page as 21.0" in note21, note21)
    check("a line whose first release IS the line page says nothing of the kind", "own page as" not in note20, note20)
    check("the published phrase comes from the record",
          _published_phrase({"update_published_at": "2026-06-03T00:00:00Z"}) == "Published Jun 3, 2026. "
          and _published_phrase({}) == "")


def test_scoped_writer_writes_the_label() -> None:
    print("\n-- the scoped consensus writer writes the first-release label")
    tmp = Path(tempfile.mkdtemp())
    saved = acr.GENERATED_DIR
    try:
        for name, version in (("2026-04-14-davinci-resolve-21.md", "21"), ("2026-06-03-davinci-resolve-21-0.md", "21.0"),
                              ("2026-11-04-davinci-resolve-21-2.md", "21.2"), ("2026-05-14-davinci-resolve-20-3-3.md", "20.3.3")):
            _write(tmp, name, version, "2026-06-03", "2026-06-03")
        acr.GENERATED_DIR = tmp
        record = {"product_id": drl.PRODUCT_ID, "update_product": "DaVinci Resolve", "update_version": "21.0",
                  "update_published_at": "2026-06-03T00:00:00Z"}
        fields = acr._record_coherence_fields(drl.PRODUCT_ID, "21.0", 4, record, Counter())
        want = drl.first_release_fields("DaVinci Resolve", "21.0", ["21", "21.0", "21.2", "20.3.3"])
        check("21.0 beside a 21 line gets its first-release label from the writer's own fields",
              bool(want) and fields.get("update_channel_label") == want["update_channel_label"],
              repr(fields.get("update_channel_label")))
        check("and the note that names the vendor's name for it",
              bool(want) and fields.get("record_note") == want["record_note"], repr(fields.get("record_note")))
        point = acr._record_coherence_fields(drl.PRODUCT_ID, "20.3.3", 4, {**record, "update_version": "20.3.3"}, Counter())
        check("a point release gets no first-release label from the writer",
              "First stable release" not in str(point.get("update_channel_label") or ""), repr(point.get("update_channel_label")))
    finally:
        acr.GENERATED_DIR = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_corpus() -> None:
    print("\n-- tracked corpus")
    records = {}
    for path in sorted(GENERATED.glob("*.md")):
        fm = front(path)
        if fm.get("product_id") == drl.PRODUCT_ID:
            records[str(fm.get("update_version"))] = fm
    disagree = []
    for version, fm in records.items():
        day = str(fm.get("update_published_at") or "")[:10]
        notes = migration._notes_day(fm)
        if notes and notes != day:
            disagree.append(f"{version}: header {day}, notes {notes}")
    check("every DaVinci record's notes state the record's own release day", not disagree, "; ".join(disagree))
    listed = json.loads(migration.LISTED_PATH.read_text(encoding="utf-8"))["versions"]
    pending = migration.plan(GENERATED, listed)
    check("no stored DaVinci day differs from the day the vendor lists", not pending,
          "; ".join(f"{i['version']} {i['stored']}->{i['listed']} {i['action']}" for i in pending))
    check("the 21 page is dated by the vendor's release, not the public beta",
          str(records.get("21", {}).get("update_published_at", ""))[:10] == "2026-06-03")
    if "21.0" in records and drl.is_release_line("21", list(records)):
        check("21.0 carries its first-release label",
              records["21.0"].get("update_channel_label") == "First stable release of the 21 line",
              repr(records["21.0"].get("update_channel_label")))
    else:
        check("21.0 carries its first-release label (not applicable: no 21.0 beside a 21 line)", True)


def run() -> int:
    print("=" * 60)
    print("DaVinci Resolve release days and first-release label")
    print("=" * 60)
    for test in (test_correct_publication_date, test_refresh_carries_listed_day, test_migration,
                 test_first_release_label, test_scoped_writer_writes_the_label, test_corpus):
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
