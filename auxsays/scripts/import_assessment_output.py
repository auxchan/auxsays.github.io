"""IMPORT THE STORED PROVISIONAL ASSESSMENTS: the one public writer of `_data/provisional_assessments.yml`.

WHY THIS EXISTS. The provisional assessments are computed outside this repository and published as ONE file in a
separate output-only repository. No credential held outside this repository can write here: this repository's
own scheduled lane (`.github/workflows/assessment-import.yml`) reads that file anonymously, checks it here with
this repository's own code, and commits it with its own token through lib/automation_writeback.py. Whoever can
write the output repository can therefore change, at most, the content of this one file, and only to a document
that passes every check below; never a workflow, a script, a page or any other data file.

THE CHECKS (all must hold, else nothing is installed and the lane fails):
  * the candidate exists, is at most MAX_BYTES, is UTF-8 text and parses with the safe loader;
  * its header passes `assessment_output.file_errors` and EVERY entry passes `entry_errors` (the reader drops a
    bad entry and keeps the rest; the import refuses the whole file), with no page listed twice and at most
    MAX_PAGES entries;
  * it is byte-for-byte the canonical text `assessment_output.render` gives for its own content, so it carries
    no comment, anchor, alias, tag or layout of its own;
  * `generated_at` is not in the future (CLOCK_SKEW of slack);
  * it names none of the private component's files or folders (the publish gate's own list);
  * (install only) it is not generated earlier than the file already installed.
The private step runs this same script with --check-only BEFORE it publishes the file, so a refusal here is
normally caught before the file ever reaches the public output repository.
A fingerprint that does not match the current tree is NOT a refusal: the reader already treats such an entry as
stale and the page shows the count-based result, exactly as with no file.

THE SECOND FILE (`--observations`): `_data/report_observations_output.yml`, the stored report observations
(lib/report_facts_output), published by the same step in the same output repository. The same checks with that
module's contract: size, UTF-8, safe loader, `report_facts_output.all_errors` (header, vocabulary, every
observation, none listed twice), at most MAX_OBSERVATIONS, byte-canonical against `report_facts_output.render`, no
future stamp, no private names, never older than the installed file. Whether a cited row is still counted on its
page, and unchanged, is NOT checked here: the reader drops such a row on its own (a stale row is never a refusal).

Prints fixed status lines only (`IMPORT_STATUS: ...`, `OBSERVATIONS_IMPORT_STATUS: ...`), never the file's
content. Exit 0 when the candidate is installed or already identical, 1 when it is refused, 2 on a usage error. No
network.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from ci import verify_published_payload as vpp
from lib import assessment_output as ao
from lib import report_facts_output as rfo

MAX_BYTES = 1024 * 1024
MAX_PAGES = 1000
MAX_OBSERVATIONS = rfo.MAX_OBSERVATIONS
CLOCK_SKEW = timedelta(minutes=15)

# Whole names only, so the public output's own name (`provisional_assessments`) is not a private stem.
_PRIVATE_NAME_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:" + "|".join(sorted(map(re.escape, (*vpp.PRIVATE_COMPONENT_DIRS,
                                                            *vpp.PRIVATE_COMPONENT_STEMS)), key=len, reverse=True))
    + r")(?![A-Za-z0-9_])", re.IGNORECASE)

INSTALLED = "installed"
UNCHANGED = "unchanged"
REFUSED = "refused"


def candidate_errors(raw: bytes, *, now: datetime | None = None) -> list[str]:
    """Why the candidate may not be installed ([] when it may). Reason codes only, never file content."""
    if len(raw) > MAX_BYTES:
        return ["too_large"]
    if not raw:
        return ["empty"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["not_utf8"]
    try:
        doc: Any = yaml.load(text, Loader=yaml.SafeLoader)
    except Exception:  # noqa: BLE001 - ANY parser failure (libyaml or pure) is a refusal, never a crash
        return ["does_not_parse"]
    if ao.file_errors(doc):
        return ["header_invalid"]
    pages = doc["pages"]
    if len(pages) > MAX_PAGES:
        return ["too_many_pages"]
    try:
        if any(ao.entry_errors(e) for e in pages):
            return ["entry_invalid"]
        keys = [e["page"] for e in pages]
        twice = len(keys) != len(set(keys))
    except Exception:  # noqa: BLE001 - an entry shape the contract did not foresee is a refusal, never a crash
        return ["entry_invalid"]
    if twice:
        return ["page_listed_twice"]
    stamp = generated_at(doc)
    if stamp is None:
        return ["header_invalid"]
    errors = []
    try:
        canonical = ao.render(pages, rule_version=doc["rule_version"], generated_at=doc["generated_at"],
                              source_commit=doc["source_commit"])
    except Exception:  # noqa: BLE001
        return ["not_renderable"]
    if canonical != text:
        errors.append("not_canonical")
    if stamp > (now or datetime.now(timezone.utc)) + CLOCK_SKEW:
        errors.append("generated_in_future")
    if _PRIVATE_NAME_RE.search(text):
        errors.append("names_private_component")
    return errors


def observation_candidate_errors(raw: bytes, *, now: datetime | None = None) -> list[str]:
    """Why a report-observations candidate may not be installed ([] when it may). Reason codes only, never file
    content. The same checks as candidate_errors, under lib/report_facts_output's contract."""
    if len(raw) > MAX_BYTES:
        return ["too_large"]
    if not raw:
        return ["empty"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["not_utf8"]
    try:
        doc: Any = yaml.load(text, Loader=yaml.SafeLoader)
    except Exception:  # noqa: BLE001 - ANY parser failure (libyaml or pure) is a refusal, never a crash
        return ["does_not_parse"]
    try:
        if rfo.file_errors(doc):
            return ["header_invalid"]
        if len(doc["observations"]) > MAX_OBSERVATIONS:
            return ["too_many_observations"]
        problems = rfo.all_errors(doc)
    except Exception:  # noqa: BLE001 - a shape the contract did not foresee is a refusal, never a crash
        return ["entry_invalid"]
    if problems:
        return ["observation_listed_twice" if problems == ["an observation listed twice"] else "entry_invalid"]
    stamp = generated_at(doc)
    if stamp is None:
        return ["header_invalid"]
    errors = []
    try:
        canonical = rfo.render(doc["observations"], vocabulary=doc["vocabulary"], rule_version=doc["rule_version"],
                               generated_at=doc["generated_at"], source_commit=doc["source_commit"])
    except Exception:  # noqa: BLE001
        return ["not_renderable"]
    if canonical != text:
        errors.append("not_canonical")
    if stamp > (now or datetime.now(timezone.utc)) + CLOCK_SKEW:
        errors.append("generated_in_future")
    if _PRIVATE_NAME_RE.search(text):
        errors.append("names_private_component")
    return errors


def generated_at(doc: Any) -> datetime | None:
    """The document's `generated_at` as an aware UTC time, or None when it is missing or not a real time."""
    try:
        return datetime.strptime(doc["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001 - a regex-valid but impossible stamp (month 13) is simply not a time
        return None


def _installed_stamp(current: bytes) -> datetime | None:
    """`generated_at` of the installed file, or None when there is none to compare with (never a refusal)."""
    try:
        return generated_at(yaml.load(current.decode("utf-8"), Loader=yaml.SafeLoader))
    except Exception:  # noqa: BLE001
        return None


def install(candidate: Path, target: Path, *, now: datetime | None = None,
            checker: Any = None) -> tuple[str, list[str]]:
    """(status, reasons). Writes `target` only when the candidate passes `checker` (default candidate_errors; the
    report observations: observation_candidate_errors) and differs from it.

    A valid candidate generated EARLIER than the installed file is refused (`older_than_installed`): an accidental
    revert of the output repository, or a replay of an old file, never silently moves the site backwards. A newer
    run of the private step always supersedes it, so this never blocks the normal flow."""
    try:
        raw = Path(candidate).read_bytes()
    except OSError:
        return REFUSED, ["candidate_unreadable"]
    if len(raw) > MAX_BYTES:  # checked before anything else reads it
        return REFUSED, ["too_large"]
    errors = (checker or candidate_errors)(raw, now=now)
    if errors:
        return REFUSED, errors
    try:
        current = Path(target).read_bytes()
    except OSError:
        current = None
    if current == raw:
        return UNCHANGED, []
    if current is not None:
        before = _installed_stamp(current)
        after = generated_at(yaml.load(raw.decode("utf-8"), Loader=yaml.SafeLoader))
        if before is not None and after is not None and after < before:
            return REFUSED, ["older_than_installed"]
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    Path(target).write_bytes(raw)
    return INSTALLED, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--candidate", required=True, help="the file read from the output repository")
    parser.add_argument("--target", default=None, help="where it is installed (default: the tracked file)")
    parser.add_argument("--check-only", action="store_true", help="validate, never write")
    parser.add_argument("--observations", action="store_true",
                        help="the candidate is the stored report observations (lib/report_facts_output)")
    args = parser.parse_args(argv)
    checker = observation_candidate_errors if args.observations else candidate_errors
    label = "OBSERVATIONS_IMPORT_STATUS" if args.observations else "IMPORT_STATUS"
    target = args.target or str(rfo.OUTPUT_PATH if args.observations else ao.OUTPUT_PATH)
    if args.check_only:
        try:
            raw = Path(args.candidate).read_bytes()
        except OSError:
            print(f"{label}: refused reasons=candidate_unreadable")
            return 1
        errors = checker(raw)
        print(f"{label}: {'refused reasons=' + ','.join(errors) if errors else 'valid'}")
        return 1 if errors else 0
    status, reasons = install(Path(args.candidate), Path(target), checker=checker)
    print(f"{label}: {status}" + (f" reasons={','.join(reasons)}" if reasons else ""))
    return 1 if status == REFUSED else 0


if __name__ == "__main__":
    sys.exit(main())
