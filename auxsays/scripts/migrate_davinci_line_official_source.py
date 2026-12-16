#!/usr/bin/env python3
"""Give a stable DaVinci Resolve record the official source its own notes came from.

    python auxsays/scripts/migrate_davinci_line_official_source.py            # report only
    python auxsays/scripts/migrate_davinci_line_official_source.py --write    # apply, and write the receipt

THE DEFECT. The "21" record (the 21 release-line page) cited Blackmagic's Public Beta 1 press release
(`/media/release/20260414-01`) as its official source in `update_source_url`,
`official_patch_notes_source_url` and `primary_official_source`, and its classification note described
that announcement. The 21 Public Beta 1 page cites the same URL.

WHY. The record was opened on 2026-04-19 by the first DaVinci script, which had that press release
hard-coded and stored version "21" when it could not read "Public Beta" from the page. When the stable
"DaVinci Resolve 21" shipped (2026-06-03), the support-downloads adapter's entry for it matched the
record by product and version and refreshed it. The refresh replaced the notes and logged the support
page as the source it read, but by design it fills a source URL only when the field is EMPTY and never
writes the classification note. So the stable notes ended up beside the beta's URL. No scheduled writer
changes these fields on a stored record (the refresh keeps them, the consensus writer may not write
them), so the stored record is corrected here and stays corrected.

SELECTION is a predicate over every DaVinci record, never a list of versions:
  * a BETA record is one whose `update_version` says "beta"; the URLs it cites in the three fields are
    beta announcements;
  * a STABLE record (no "beta") that cites one of those URLs in any of the three fields is CORRECTED
    only when its own notes are the Blackmagic adapter's entry for a Stable release and name the support
    page they were read from ("Official support page: <url>"). That stored URL is the new source.
    Nothing is fetched.
  * anything else that cites a beta URL is REFUSED and reported, and nothing is written for it.

WHAT CHANGES on a corrected record: the three URL fields, `official_patch_notes_source_type`
(`download_portal`, what the support page is, as on every adapter-written DaVinci record),
`official_source_classification_note`, and `record_last_updated` (the run's time, as
`migrate_davinci_release_dates.py` stamps it). Nothing else: counts, verdict, reports, dates, the
attempts ledger, the filename and the permalink stay. Idempotent: a second run finds nothing to do.

THE RECEIPT names the tree it ran on (`base_commit`, and a digest of every generated record's hash
before and after), like the release-dates receipt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from lib.write_update_record import _front_matter, atomic_write_text  # noqa: E402
from migrate_davinci_release_dates import _serialize, _tree_digest, base_commit  # noqa: E402

PRODUCT_ID = "blackmagic-davinci"
SCRIPTS = Path(__file__).resolve().parent
GENERATED_DIR = SCRIPTS.parent / "updates" / "generated"
RECEIPT_PATH = SCRIPTS / "audit" / "davinci_line_official_source_receipt.json"
SOURCE_FIELDS = ("update_source_url", "official_patch_notes_source_url", "primary_official_source")
SOURCE_TYPE = "download_portal"
NOTES_HEAD = "Official Blackmagic support-download entry:"
_NOTES_ENTRY = re.compile(r"^Official Blackmagic support-download entry: (.+)$", re.M)
_NOTES_CHANNEL = re.compile(r"^Channel: (.+)$", re.M)
_NOTES_SUPPORT = re.compile(r"^Official support page: (https://www\.blackmagicdesign\.com/\S+)$", re.M)
_BETA = re.compile(r"\bbeta\b", re.I)


def is_beta_version(version: object) -> bool:
    return bool(_BETA.search(str(version or "")))


def _davinci_records(generated_dir: Path) -> list[tuple[Path, dict]]:
    out = []
    for path in sorted(generated_dir.glob("*.md")):
        front, _ = _front_matter(path)
        if str(front.get("product_id") or "").strip() == PRODUCT_ID:
            out.append((path, front))
    return out


def beta_source_urls(records: list[tuple[Path, dict]]) -> set[str]:
    """Every URL a beta record cites in the three source fields: a beta announcement."""
    urls: set[str] = set()
    for _, front in records:
        if is_beta_version(front.get("update_version")):
            urls.update(str(front.get(f) or "").strip() for f in SOURCE_FIELDS)
    urls.discard("")
    return urls


def stated_stable_source(front: dict) -> str:
    """The support page the record's own notes say they were read from, when the notes are the
    Blackmagic adapter's entry for a Stable release; otherwise ""."""
    body = str(front.get("official_patch_notes_body") or "")
    if not body.startswith(NOTES_HEAD):
        return ""
    channel = _NOTES_CHANNEL.search(body)
    support = _NOTES_SUPPORT.search(body)
    if not channel or channel.group(1).strip() != "Stable" or not support:
        return ""
    return support.group(1).strip()


def classification_note(front: dict) -> str:
    body = str(front.get("official_patch_notes_body") or "")
    match = _NOTES_ENTRY.search(body)
    entry = match.group(1).strip() if match else "this release"
    version = str(front.get("update_version") or "").strip()
    line = str(front.get("update_identity_scope") or "") == "release_line"
    whose = f"for {entry}, the first stable release of the {version} line" if line else f"for {entry}"
    later = " Each later release of the line has its own page and official source." if line else ""
    return (f"Blackmagic's support downloads page is the official source here: the notes on this page are "
            f"Blackmagic's support-download entry {whose}. That entry confirms version availability and summary "
            f"text; it is not full release notes.{later} The public beta announcement is the official source "
            f"of the beta's own page, not of this one.")


def plan(generated_dir: Path) -> list[dict]:
    records = _davinci_records(generated_dir)
    beta_urls = beta_source_urls(records)
    out = []
    for path, front in records:
        if is_beta_version(front.get("update_version")):
            continue
        cited = {f: str(front.get(f) or "").strip() for f in SOURCE_FIELDS}
        beta_fields = sorted(f for f, url in cited.items() if url in beta_urls)
        if not beta_fields:
            continue
        stable = stated_stable_source(front)
        item = {"file": path.name, "version": str(front.get("update_version") or ""),
                "beta_fields": beta_fields, "before": cited}
        if not stable or stable in beta_urls:
            out.append({**item, "action": "refuse", "basis": "notes_name_no_stable_support_page"})
        else:
            out.append({**item, "action": "correct", "basis": "own_notes_support_page", "after": stable})
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def apply(generated_dir: Path, items: list[dict], stamp: str | None = None) -> list[dict]:
    stamp = stamp or _now()
    done = []
    for item in items:
        if item["action"] != "correct":
            continue
        path = generated_dir / item["file"]
        before = _sha(path)
        original = path.read_text(encoding="utf-8")
        front, body = _front_matter(path)
        old = {k: front.get(k) for k in (*SOURCE_FIELDS, "official_patch_notes_source_type",
                                         "official_source_classification_note")}
        for field in SOURCE_FIELDS:
            front[field] = item["after"]
        front["official_patch_notes_source_type"] = SOURCE_TYPE
        front["official_source_classification_note"] = classification_note(front)
        if all(front.get(k) == v for k, v in old.items()):
            continue
        # The page's cited source changed: stamp it the way the release-dates migration does.
        front["record_last_updated"] = stamp
        atomic_write_text(path, _serialize(front, body, original))
        done.append({**item, "source_type_before": old["official_patch_notes_source_type"],
                     "sha256_before": before, "sha256_after": _sha(path)})
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--generated-dir", type=Path, default=GENERATED_DIR)
    parser.add_argument("--receipt", type=Path, default=RECEIPT_PATH)
    args = parser.parse_args(argv)

    items = plan(args.generated_dir)
    for item in items:
        print(f"{item['action'].upper():8} {item['version']:8} {','.join(item['beta_fields'])} "
              f"-> {item.get('after', '-')} ({item['basis']}) {item['file']}")
    refused = [i for i in items if i["action"] == "refuse"]
    if not args.write:
        print(f"report only: {sum(i['action'] == 'correct' for i in items)} to correct, {len(refused)} refused")
        return 0

    base = base_commit(args.generated_dir)
    hashes_before = {p.name: _sha(p) for p in sorted(args.generated_dir.glob("*.md"))}
    done = apply(args.generated_dir, items)
    hashes_after = {p.name: _sha(p) for p in sorted(args.generated_dir.glob("*.md"))}
    touched = {d["file"] for d in done}
    others_changed = sorted(n for n in set(hashes_before) | set(hashes_after)
                            if n not in touched and hashes_before.get(n) != hashes_after.get(n))
    receipt = {
        **base,
        "generated_tree_sha256_before": _tree_digest(hashes_before),
        "generated_tree_sha256_after": _tree_digest(hashes_after),
        "generated_records": len(hashes_before),
        "corrected": done,
        "refused": refused,
        "other_records_changed": others_changed,
    }
    atomic_write_text(args.receipt, json.dumps(receipt, indent=1) + "\n")
    print(f"corrected {len(done)}, refused {len(refused)}, other records changed {len(others_changed)}")
    return 1 if others_changed else 0


if __name__ == "__main__":
    raise SystemExit(main())
