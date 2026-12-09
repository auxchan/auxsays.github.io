"""Files a collector writes besides the shared evidence store and the generated records.

The runner snapshots and restores a collector's whole write surface around that collector, so it
has to know these paths before the collector runs. They are plain paths, not collection method, and
they live here rather than in the collectors so the runner can declare a product's surface without
importing that product's collector: a collector that cannot be imported must cost only its own
product the cycle.

The collectors import their paths from here, so there is one definition of each. The runner copies
these values into its own names when it is imported, so a test that wants to redirect a product's
declared surface must patch the runner's names; patching a collector module's attribute (or this
module's) after that import does not change what the runner snapshots.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "_data"

# Adobe Acrobat (Reader and Pro): the two published context tiers.
ACROBAT_TIER2_PATH = DATA_DIR / "acrobat_update_linked_evidence.yml"
ACROBAT_TIER3_PATH = DATA_DIR / "recent_acrobat_reports.yml"

# NVIDIA driver forum: the shared forum cycle's own state file.
NVIDIA_FORUM_STATE_PATH = DATA_DIR / "nvidia_forum_state.json"
