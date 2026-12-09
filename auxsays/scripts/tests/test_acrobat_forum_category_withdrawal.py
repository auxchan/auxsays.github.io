#!/usr/bin/env python3
"""Audited withdrawal of one stored paid-Acrobat row counted on Acrobat Reader (pinned forum manifest).

A manifest; B dry run; C two-line write, other rows untouched, evidence-loss guard clean; D idempotent;
E each refusal condition on its own, held row and unnamed URL never written; G committed store state.
Offline; the fixture is the committed blocks with the withdrawal reversed. The tool runs as a bare script.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_forum_category_withdrawal.py
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import withdraw_acrobat_wrong_edition_rows as tool  # noqa: E402
from lib.evidence_loss import losses_between  # noqa: E402
from patch_collectors.adobe_acrobat_community import acrobat_forum_rules_out  # noqa: E402
from patch_collectors.base import load_evidence  # noqa: E402

TOOL = SCRIPTS / "withdraw_acrobat_wrong_edition_rows.py"
MANIFEST = SCRIPTS / "audit" / "acrobat_forum_category_withdrawal.json"
STORE = SCRIPTS.parent / "_data" / "consensus_evidence.yml"
R, P = "adobe-acrobat-reader", "adobe-acrobat-pro"
TARGET_TOPIC, HELD_TOPIC = "1643484", "1653071"
EOL = chr(10)

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


def _raw_blocks(text: str) -> list[str]:
    """Every row block of a store, whole (fact lines included), in file order."""
    head, _, rest = text.partition(EOL + "- id:")
    return ["- id:" + part + EOL if not part.endswith(EOL) else "- id:" + part
            for part in rest.split(EOL + "- id:")] if rest else []


def _block_for(text: str, pid: str, topic: str) -> str:
    found = [b for b in _raw_blocks(text)
             if (EOL + "  product_id: " + pid + EOL) in b and b.split("  source_url: ", 1)[-1].split(EOL, 1)[0].endswith("-" + topic)]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} committed blocks for {pid} {topic}")
    return found[0]


def _unwithdraw(block: str) -> str:
    """The block as it stood before this withdrawal: the exact inverse of the tool's two-line edit."""
    if (EOL + "  exclusion_reason: wrong_product" + EOL) in block:
        block = block.replace(EOL + "  counted: false" + EOL, EOL + "  counted: true" + EOL, 1)
        block = block.replace(EOL + "  exclusion_reason: wrong_product" + EOL, EOL + "  exclusion_reason: null" + EOL, 1)
    return block


def _fixture(committed: str) -> str:
    blocks = [_unwithdraw(_block_for(committed, R, TARGET_TOPIC)), _block_for(committed, P, TARGET_TOPIC),
              _block_for(committed, R, HELD_TOPIC), _block_for(committed, P, HELD_TOPIC)]
    return "schema_version: 1" + EOL + "evidence:" + EOL + "".join(blocks)


def _run(store: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, str(TOOL), "--path", str(store), *args],
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=300)


def _refuses(rows: list[dict], text: str, manifest: dict) -> bool:
    try:
        tool.forum_refused_rows(rows, text, manifest)
    except SystemExit:
        return True
    return False


def _changed_lines(a: str, b: str) -> list[tuple[str, str]]:
    la, lb = a.split(EOL), b.split(EOL)
    if len(la) != len(lb):
        return [("<line count>", f"{len(la)} -> {len(lb)}")]
    return [(x, y) for x, y in zip(la, lb) if x != y]


def run() -> int:
    committed = STORE.read_text(encoding="utf-8")
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    fixture = _fixture(committed)

    print("A  the committed manifest")
    entries, held = doc.get("entries") or [], doc.get("held") or []
    check("A1 reason wrong_product, exactly one entry: Acrobat Reader 26.002.21931, topic 1643484",
          doc.get("reason") == "wrong_product" and len(entries) == 1 and entries[0]["product_id"] == R
          and entries[0]["update_version"] == "26.002.21931" and entries[0]["source_url"].endswith("-" + TARGET_TOPIC))
    check("A2 the Reader 26.002.22031 row (topic 1653071) is held with a reason, and is not an entry",
          len(held) == 1 and held[0]["product_id"] == R and held[0]["source_url"].endswith("-" + HELD_TOPIC)
          and str(held[0].get("why_held") or "").strip() != ""
          and not any(e["source_url"] == held[0]["source_url"] for e in entries))
    check("A3 each entry's pinned forum rules its product out under the collector's own rule",
          all(acrobat_forum_rules_out(e.get("forum_category"), e["product_id"]) for e in entries))
    check("A4 the corroborating phrase names the paid product (a Creative Cloud subscription)",
          entries[0].get("corroboration") == "Creative Cloud subscription")

    rows = load_evidence_text(fixture)
    target = next(r for r in rows if r["product_id"] == R and r["source_url"].endswith("-" + TARGET_TOPIC))
    check("A5 the fixture block rebuilt from the committed store hashes to the pinned before-hash",
          tool.block_sha256(fixture, target) == entries[0]["block_sha256_before"],
          tool.block_sha256(fixture, target))

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        store = tmp / "store.yml"
        store.write_text(fixture, encoding="utf-8", newline="")
        only = ("--only-url", TARGET_TOPIC, "--only-url", HELD_TOPIC)

        print("B  dry run")
        res = _run(store, *only)
        check("B1 a dry run exits 0, plans exactly the one Reader row, and writes nothing",
              res.returncode == 0 and "rows withdrawn               : 1" in res.stdout
              and store.read_text(encoding="utf-8") == fixture, res.stdout[-400:] + res.stderr[-400:])

        print("C  write")
        res = _run(store, *only, "--write")
        after = store.read_text(encoding="utf-8")
        changed = _changed_lines(fixture, after)
        check("C1 --write exits 0 and changes exactly two lines: counted and exclusion_reason",
              res.returncode == 0 and changed == [("  counted: true", "  counted: false"),
                                                  ("  exclusion_reason: null", "  exclusion_reason: wrong_product")],
              str(changed) + res.stderr[-300:])
        after_rows = load_evidence_text(after)
        by = {(r["product_id"], r["source_url"].rsplit("-", 1)[-1]): r for r in after_rows}
        check("C2 the Reader 26.002.21931 row is withdrawn as wrong_product and kept",
              by[(R, TARGET_TOPIC)]["counted"] is False and by[(R, TARGET_TOPIC)]["exclusion_reason"] == "wrong_product"
              and len(after_rows) == 4)
        check("C3 the same report on Acrobat Pro and both held rows are byte-identical and still counted",
              all(_block_for(after, pid, t) == _block_for(fixture, pid, t) and by[(pid, t)]["counted"] is True
                  for pid, t in ((P, TARGET_TOPIC), (R, HELD_TOPIC), (P, HELD_TOPIC))))
        check("C4 the evidence-loss guard reads the change as an audited withdrawal (no loss)",
              losses_between(fixture, after) == [], str(losses_between(fixture, after)))

        print("D  idempotent")
        res = _run(store, *only, "--write")
        check("D1 a second run withdraws nothing and leaves the store byte-identical",
              res.returncode == 0 and "rows withdrawn               : 0" in res.stdout
              and store.read_text(encoding="utf-8") == after, res.stdout[-300:])

        print("E  every condition refuses on its own")
        base_rows = load_evidence_text(fixture)

        def mutate(**changes) -> dict:
            m = copy.deepcopy(doc)
            m["entries"][0].update(changes)
            return m

        check("E0 the unmutated manifest is accepted on the fixture (the refusals below are not vacuous)",
              [(r["product_id"], r["update_version"]) for r, _ in tool.forum_refused_rows(base_rows, fixture, doc)]
              == [(R, "26.002.21931")])
        check("E1 a corroborating phrase that is not in the STORED excerpt refuses",
              _refuses(base_rows, fixture, mutate(corroboration="Acrobat Pro subscription")))
        check("E1b an empty corroborating phrase refuses (the forum alone is not enough)",
              _refuses(base_rows, fixture, mutate(corroboration="")))
        check("E2 a pinned forum that does not rule Reader out refuses",
              _refuses(base_rows, fixture, mutate(forum_category="Acrobat Reader")))
        check("E3 a block that moved since review (hash differs) refuses",
              _refuses(base_rows, fixture, mutate(block_sha256_before="0" * 64)))
        not_shared = [dict(r, matched_product_alias="acrobat reader") if r is target_of(base_rows) else r
                      for r in base_rows]
        check("E4 a row that is not a shared-build row refuses", _refuses(not_shared, fixture, doc))
        names = [dict(r, report_text_excerpt="Acrobat Reader " + str(r.get("report_text_excerpt") or ""))
                 if r is target_of(base_rows) else r for r in base_rows]
        check("E5 stored text that names this edition refuses", _refuses(names, fixture, doc))
        both = copy.deepcopy(doc)
        both["held"].append({k: doc["entries"][0][k] for k in ("product_id", "update_version", "id", "source_url")})
        check("E6 an entry that is also held refuses", _refuses(base_rows, fixture, both))
        check("E7 an identity the store does not hold refuses",
              _refuses(base_rows, fixture, mutate(update_version="26.002.22031")))
        check("E7b a non-Acrobat product refuses", _refuses(base_rows, fixture, mutate(product_id="adobe-photoshop")))
        bad = copy.deepcopy(doc)
        bad["reason"] = "not_a_real_issue_report"
        try:
            tool_path = tmp / "bad.json"
            tool_path.write_text(json.dumps(bad), encoding="utf-8")
            tool.load_forum_manifest(tool_path)
            refused = False
        except SystemExit:
            refused = True
        check("E8 a manifest with another reason refuses", refused)

        store.write_text(fixture, encoding="utf-8", newline="")
        res = _run(store, "--only-url", HELD_TOPIC, "--write")
        check("E9 naming only the HELD row on the command line withdraws nothing",
              res.returncode == 0 and store.read_text(encoding="utf-8") == fixture, res.stdout[-300:])
        res = _run(store, "--write")
        check("E10 with no URL named, nothing is written (the command line bounds every write)",
              res.returncode == 0 and store.read_text(encoding="utf-8") == fixture, res.stdout[-300:])
        res = _run(store, "--only-url", TARGET_TOPIC, "--forum-manifest", "", "--write")
        check("E11 without the pinned manifest the row is not withdrawn (the text alone does not refuse it)",
              res.returncode == 0 and store.read_text(encoding="utf-8") == fixture, res.stdout[-300:])

    print("G  the committed store")
    reader = _block_for(committed, R, TARGET_TOPIC)
    check("G1 the committed Reader 26.002.21931 row is withdrawn as wrong_product and kept",
          (EOL + "  counted: false" + EOL) in reader and (EOL + "  exclusion_reason: wrong_product" + EOL) in reader)
    check("G2 it is exactly the pinned block plus the two-line edit",
          tool.block_sha256(fixture, target) == entries[0]["block_sha256_before"]
          and _changed_lines(_unwithdraw(reader), reader) == [
              ("  counted: true", "  counted: false"), ("  exclusion_reason: null", "  exclusion_reason: wrong_product")])
    pro = _block_for(committed, P, TARGET_TOPIC)
    check("G3 the same report still counts on Acrobat Pro 26.002.21931",
          (EOL + "  counted: true" + EOL) in pro and (EOL + "  exclusion_reason: null" + EOL) in pro)

    print("=" * 96)
    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    if FAILURES:
        print("Failed: " + ", ".join(FAILURES))
    print("=" * 96)
    return 1 if FAIL else 0


def target_of(rows: list[dict]) -> dict:
    return next(r for r in rows if r["product_id"] == R and r["source_url"].endswith("-" + TARGET_TOPIC))


def load_evidence_text(text: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp_name:
        path = Path(tmp_name) / "store.yml"
        path.write_text(text, encoding="utf-8", newline="")
        return load_evidence(path)


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
