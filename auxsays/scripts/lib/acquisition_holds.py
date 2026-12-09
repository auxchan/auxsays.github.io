"""Acquisition holds: a reviewable switch that stops a method from fetching anything.

The switch is data (auxsays/_data/acquisition_holds.yml), edited by hand through a reviewed pull request
and listed in no writeback allow-list, so no workflow can lift it. A collector that consults it asks
`hold_for(method_id)` BEFORE its first request and stops when it gets a hold back.

FAIL CLOSED. A missing, unreadable or malformed file, or an entry whose `held` is not literally
false, is a hold: an unreadable switch must never read as permission to fetch.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

HOLDS_PATH = Path(__file__).resolve().parents[2] / "_data" / "acquisition_holds.yml"
REASONS = frozenset({"permission_pending"})


def load_holds(path: Path | None = None) -> tuple[dict[str, Any], str]:
    """(holds by method id, problem). A non-empty problem means the file could not be trusted."""
    path = Path(path) if path is not None else HOLDS_PATH
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - any failure to read the switch is a hold
        return {}, f"{path.name} unreadable: {type(exc).__name__}: {exc}"
    holds = doc.get("holds") if isinstance(doc, dict) else None
    if not isinstance(holds, dict):
        return {}, f"{path.name} has no `holds` mapping"
    return {str(k): v for k, v in holds.items()}, ""


def hold_for(method_id: str, path: Path | None = None) -> dict[str, Any] | None:
    """The hold that applies to `method_id`, or None when it may fetch.

    A method with no entry in a sound file is not held. Everything else that is not an explicit
    `held: false` returns a hold, with `reason` saying why."""
    holds, problem = load_holds(path)
    if problem:
        return {"held": True, "reason": "holds_file_unreadable", "detail": problem}
    entry = holds.get(str(method_id))
    if entry is None:
        return None
    if not isinstance(entry, dict):
        return {"held": True, "reason": "hold_entry_malformed", "detail": repr(entry)}
    if entry.get("held") is False:
        return None
    return {**entry, "held": True, "reason": str(entry.get("reason") or "unspecified")}


def validate(path: Path | None = None) -> list[str]:
    """Problems with the holds file (for tests and reviews). Empty means sound."""
    holds, problem = load_holds(path)
    if problem:
        return [problem]
    problems = []
    for method_id, entry in holds.items():
        if not isinstance(entry, dict):
            problems.append(f"{method_id}: entry is not a mapping")
            continue
        if not isinstance(entry.get("held"), bool):
            problems.append(f"{method_id}: `held` must be true or false")
        if entry.get("held") is True:
            if entry.get("reason") not in REASONS:
                problems.append(f"{method_id}: reason {entry.get('reason')!r} not in {sorted(REASONS)}")
            if not str(entry.get("public_status") or "").strip():
                problems.append(f"{method_id}: a hold needs a public_status sentence")
            if not str(entry.get("since") or "").strip():
                problems.append(f"{method_id}: a hold needs a `since` date")
    return problems
