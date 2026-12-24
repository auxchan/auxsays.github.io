#!/usr/bin/env python3
"""Write the vendor action notice projection for the patch page, at deploy time.

`_layouts/aux-update.html` prints a GitHub changelog page's vendor action notice (a deprecation,
retirement, removal, breaking change or dated required change the vendor's entry title announces) only from the row this
script writes to `_data/vendor_action_notices.yml` under the page's permalink. See
lib/vendor_action_notice for the title grammar and its contract.

WHY A DEPLOY-TIME PROJECTION AND NOT A STORED FIELD. The notice is a pure function of fields every
GitHub record already stores verbatim from official ingestion (`update_version`, `update_source_url`,
`update_published_at`, `permalink`). Storing it would rewrite hundreds of records and widen the
official-ingestion writer's field allow-list; projecting it here changes no record and picks up every
new changelog entry at the next deploy (pages.yml runs on every push and daily).

POSITION. pages.yml runs this BEFORE `jekyll build`, which renders it. It reads no verdict, count or
evidence file and nothing reads it but the layout's notice block, so its position relative to the
verdict and evidence overview projections does not matter.

FAILURE. Any failure writes an EMPTY projection carrying the error and exits 0 with a ::warning::.
Rendered, that is fail closed: no page prints a notice, and every page is otherwise unchanged.

GENERATED AT DEPLOY, NEVER COMMITTED (git-ignored).

Run:  python auxsays/scripts/build_vendor_action_projection.py [--root DIR] [--output FILE]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Run as a bare script by pages.yml: `lib` and `patch_collectors` live beside this file.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from lib import vendor_action_notice  # noqa: E402
from patch_collectors.base import atomic_write_text, load_front_matter_and_body  # noqa: E402

AUX = Path(__file__).resolve().parents[1]


def load_records(root: Path) -> list[dict]:
    records = []
    for path in sorted((root / "updates" / "generated").glob("*.md")):
        try:
            data, _body = load_front_matter_and_body(path)
        except Exception as exc:  # noqa: BLE001 - re-raised with the file named, so the warning says which
            raise RuntimeError(f"{path.name}: {type(exc).__name__}: {exc}") from exc
        if isinstance(data, dict) and data.get("update_entry") is True:
            records.append(data)
    return records


def render(projection: dict) -> str:
    return ("# Generated at deploy by build_vendor_action_projection.py. Never committed.\n"
            + yaml.safe_dump(projection, sort_keys=False, allow_unicode=True, width=1000))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=AUX,
                    help="the site tree to read (default: this repository's auxsays/)")
    ap.add_argument("--output", type=Path, default=None,
                    help=f"where to write (default: <root>/_data/{vendor_action_notice.PROJECTION_NAME})")
    args = ap.parse_args(argv)
    output = args.output or (args.root / "_data" / vendor_action_notice.PROJECTION_NAME)
    try:
        projection = vendor_action_notice.project(load_records(args.root))
    except Exception as exc:  # noqa: BLE001 - deliberately broad; see FAILURE above
        print(f"::warning::vendor action notice projection is EMPTY, so no page prints a notice: "
              f"{type(exc).__name__}: {exc}")
        projection = {"schema_version": vendor_action_notice.SCHEMA_VERSION,
                      "rule_version": vendor_action_notice.RULE_VERSION, "pages": {},
                      "error": f"{type(exc).__name__}: {exc}"}
    atomic_write_text(output, render(projection))
    pages = projection.get("pages") or {}
    kinds: dict[str, int] = {}
    for row in pages.values():
        kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
    print(f"Wrote {output}: {len(pages)} page(s) with a vendor action notice"
          + (f" ({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))})" if kinds else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
