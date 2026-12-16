"""The forum citation map the patch pages print forum threads from.

Kept apart from the count path on purpose. The update-linked (Tier 2) and recent-report (Level 3) files are
context that is never counted, and the isolation tests require that nothing which reads the counted evidence
store also reads them. This module reads those two files, takes the counted rows it is handed, and returns
only what a citation prints for each link -- site, original post day, APA date and thread title -- so no field
that counts, scores or weighs a report can leave it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from . import forum_policy

TIER2_FILES = ("update_linked_evidence.yml", "acrobat_update_linked_evidence.yml")
LEVEL3_FILES = ("recent_powerpoint_reports.yml", "recent_acrobat_reports.yml")


def report_rows(path: Path) -> list[dict[str, Any]]:
    """The `reports` rows of one Tier 2 / Level 3 file; [] when the file is absent."""
    path = Path(path)
    if not path.is_file():
        return []
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rows = payload.get("reports") if isinstance(payload, dict) else payload
    return [r for r in rows or () if isinstance(r, dict)]


def build(data_dir: Path, evidence_rows: Iterable[Mapping[str, Any]] = ()) -> dict[str, dict[str, str]]:
    """The citation map for a site's `_data` directory: the evidence rows given (the store and the links the
    records list) plus every Tier 2 and Level 3 row."""
    data_dir = Path(data_dir)
    tier2 = [r for name in TIER2_FILES for r in report_rows(data_dir / name)]
    level3 = [r for name in LEVEL3_FILES for r in report_rows(data_dir / name)]
    return forum_policy.citation_map(evidence_rows, tier2, level3)
