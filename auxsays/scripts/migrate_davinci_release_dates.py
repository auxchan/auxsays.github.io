#!/usr/bin/env python3
"""Give stored DaVinci Resolve records the release day Blackmagic lists.

    python auxsays/scripts/migrate_davinci_release_dates.py            # report only
    python auxsays/scripts/migrate_davinci_release_dates.py --write    # apply, and write the receipt

THE DEFECT. The official adapter read the vendor's `numericDate` timestamp in UTC. That timestamp is
in the vendor's local time, so a release published in its evening was stored one day late (21.2:
listed 04 Nov 2026, stored 2026-11-05). The adapter now reads the listed day, and the record writer
lets a listed day correct a stored one on refresh. A refresh only reaches the newest releases, so
the records already stored are corrected here, through the writer's own `correct_publication_date`.

The "21" record has the second form of the defect: it was opened when the 21 public beta was
announced (2026-04-14) and kept that day after it became the 21 line page, while its own official
notes, captured from the vendor's "DaVinci Resolve 21" entry, say "Release date: 2026-06-03".

INPUT. `audit/davinci_vendor_listed_dates_2026-12-12.json`: the day the vendor lists for every
release, read from the support-downloads JSON on 2026-12-12. Zero network here.

SELECTION is a predicate over every DaVinci record, never a list of versions. A record whose stored
day differs from its listed day is corrected only when the store itself shows where its day came
from, in one of two ways:
  (a) utc_shift: the stored day is the listed day plus one, and the record's official notes state
      that same stored day (the adapter wrote both from the one UTC reading);
  (b) own_notes: the record's own official notes already state the listed day.
Anything else is REFUSED and reported, and nothing is written for it. The notes must be the
Blackmagic adapter's own ("Official Blackmagic support-download entry: ...").

WHAT CHANGES on a corrected record: `update_published_at`, the release event in `status_events`, the
notes' "Release date:" line when it states the old day, and `record_last_updated`, stamped with the
run's time exactly as the writer's refresh stamps a record whose day it moves (that stamp is the
page's modification date in the sitemap, the feed and its structured data). Nothing else, and no
other file. Filenames and permalinks stay. Idempotent: a second run finds nothing to do.

THE RECEIPT is tied to the tree it ran on: `base_commit` (the git commit checked out, and whether the
records on disk were exactly that commit's), and a digest of every generated record's hash before and
after the run, beside the per-record hashes. A later writer that restamps a corrected record leaves
the receipt true of the tree it names.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

import yaml  # noqa: E402

from lib.write_update_record import (  # noqa: E402
    _dump_record, _front_matter, atomic_write_text, correct_publication_date,
)

PRODUCT_ID = "blackmagic-davinci"
SCRIPTS = Path(__file__).resolve().parent
GENERATED_DIR = SCRIPTS.parent / "updates" / "generated"
LISTED_PATH = SCRIPTS / "audit" / "davinci_vendor_listed_dates_2026-12-12.json"
RECEIPT_PATH = SCRIPTS / "audit" / "davinci_release_dates_receipt.json"
NOTES_HEAD = "Official Blackmagic support-download entry:"
_NOTES_DAY = re.compile(r"^Release date: (\d{4}-\d{2}-\d{2})$", re.M)


def _serialize(front: dict, body: str, original: str) -> str:
    """The record in the line width it is already stored in, so only the corrected lines change.

    Two writers keep these files, the official writer (width 120) and the consensus writer (110); a
    few older records were written unwrapped.
    The width that reproduces the stored text byte for byte is reused; a file neither reproduces
    falls back to the official writer's own serializer."""
    head, _ = _front_matter_text(original)
    for width in (120, 110, 100000):
        def dump(data: dict, width: int = width) -> str:
            return "---\n" + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=width) + "---\n"
        if head is not None and dump(head) + body == original:
            return dump(front) + body
    return _dump_record(front, body)


def _front_matter_text(text: str) -> tuple[dict | None, str]:
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return None, text
    return (yaml.safe_load(text[4:end + 1]) or {}), text[end + 5:]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _notes_day(front: dict) -> str:
    body = str(front.get("official_patch_notes_body") or "")
    if not body.startswith(NOTES_HEAD):
        return ""
    match = _NOTES_DAY.search(body)
    return match.group(1) if match else ""


def classify(front: dict, listed: str) -> tuple[str, str]:
    """(action, basis): action is "ok", "correct" or "refuse"."""
    stored = str(front.get("update_published_at") or "")[:10]
    if stored == listed:
        return "ok", ""
    notes = _notes_day(front)
    if not notes:
        return "refuse", "notes_not_the_vendor_entry"
    try:
        shifted = (date.fromisoformat(listed) + timedelta(days=1)).isoformat()
    except ValueError:
        return "refuse", "listed_day_invalid"
    if stored == shifted and notes == stored:
        return "correct", "utc_shift"
    if notes == listed:
        return "correct", "own_notes"
    return "refuse", "day_source_not_shown_by_store"


def plan(generated_dir: Path, listed_versions: dict) -> list[dict]:
    out = []
    for path in sorted(generated_dir.glob("*.md")):
        front, _ = _front_matter(path)
        if str(front.get("product_id") or "").strip() != PRODUCT_ID:
            continue
        version = str(front.get("update_version") or "").strip()
        entry = listed_versions.get(version)
        if not entry:
            continue
        listed = entry["listed"]
        action, basis = classify(front, listed)
        if action == "ok":
            continue
        out.append({"file": path.name, "version": version, "action": action, "basis": basis,
                    "stored": str(front.get("update_published_at") or "")[:10], "listed": listed,
                    "notes_day": _notes_day(front)})
    return out


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tree_digest(hashes: dict[str, str]) -> str:
    """One hash over every record's name and hash: names the exact record tree a run saw."""
    lines = "".join(f"{name} {digest}\n" for name, digest in sorted(hashes.items()))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None


def base_commit(generated_dir: Path) -> dict:
    """The commit checked out where the records live, and whether the records on disk are exactly
    that commit's (no tracked record changed, no untracked record). Local git only; None outside a
    repository."""
    head = _git(generated_dir, "rev-parse", "HEAD")
    if head is None or head.returncode != 0:
        return {"base_commit": None, "records_match_base_commit": False}
    diff = _git(generated_dir, "diff", "--quiet", "HEAD", "--", ".")
    untracked = _git(generated_dir, "ls-files", "--others", "--exclude-standard", "--", ".")
    clean = (diff is not None and diff.returncode == 0
             and untracked is not None and untracked.returncode == 0 and not untracked.stdout.strip())
    return {"base_commit": head.stdout.strip(), "records_match_base_commit": clean}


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
        old_events = json.dumps(front.get("status_events"), default=str)
        old_notes = front.get("official_patch_notes_body")
        moved = correct_publication_date(front, item["listed"] + "T00:00:00Z")
        if not moved:
            continue
        # The page's visible release day changed: say so the way the refresh does.
        front["record_last_updated"] = stamp
        atomic_write_text(path, _serialize(front, body, original))
        done.append({**item, "sha256_before": before, "sha256_after": _sha(path),
                     "release_event_moved": old_events != json.dumps(front.get("status_events"), default=str),
                     "notes_line_moved": old_notes != front.get("official_patch_notes_body")})
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--generated-dir", type=Path, default=GENERATED_DIR)
    parser.add_argument("--listed", type=Path, default=LISTED_PATH)
    parser.add_argument("--receipt", type=Path, default=RECEIPT_PATH)
    args = parser.parse_args(argv)

    listed_versions = json.loads(args.listed.read_text(encoding="utf-8"))["versions"]
    items = plan(args.generated_dir, listed_versions)
    for item in items:
        print(f"{item['action'].upper():8} {item['version']:8} stored {item['stored']} listed {item['listed']} "
              f"notes {item['notes_day'] or '-'} ({item['basis']}) {item['file']}")
    refused = [i for i in items if i["action"] == "refuse"]
    if not args.write:
        print(f"report only: {sum(i['action'] == 'correct' for i in items)} to correct, {len(refused)} refused")
        return 0

    base = base_commit(args.generated_dir)
    every = sorted(args.generated_dir.glob("*.md"))
    hashes_before = {p.name: _sha(p) for p in every}
    done = apply(args.generated_dir, items)
    hashes_after = {p.name: _sha(p) for p in sorted(args.generated_dir.glob("*.md"))}
    touched = {d["file"] for d in done}
    others_changed = sorted(n for n in set(hashes_before) | set(hashes_after)
                            if n not in touched and hashes_before.get(n) != hashes_after.get(n))
    receipt = {
        **base,
        "generated_tree_sha256_before": _tree_digest(hashes_before),
        "generated_tree_sha256_after": _tree_digest(hashes_after),
        "listed_input": args.listed.name,
        "listed_input_sha256": _sha(args.listed),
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
