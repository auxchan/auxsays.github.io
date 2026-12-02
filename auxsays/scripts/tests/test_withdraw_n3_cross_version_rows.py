#!/usr/bin/env python3
"""The N3 cross-version audit's withdrawal: exactly two OBS rows, every other audited row still counting.

The N3 audit read every report counted on two or more versions of one product (30 reports, 62 rows at
ff94dfa53). Two occurrences were found, by the audit and by an independent blind reader of the stored text, to be
counted on a version the report is not about; they are withdrawn by the existing AUX-088 mechanism
(`withdraw_live_citation_rows.py`, unchanged) with a version-9 manifest
(audit/n3_cross_version_withdrawal.json). The other 60 rows (KEEP or AMBIGUOUS) stay counted. Pinned here:

  A  the manifest names exactly the two rows by their five-field identity, both `identity_not_the_subject`, each with
     a first_audit and a second_blind INCORRECT label from two different named reviewers on one packet case; the
     scope is AUX-088's (Windows, OBS); no retain entries; the tool's own manifest reader accepts it
  B  the committed run audit is this manifest's run (its sha256 matches the committed manifest bytes)
  C  the committed store holds each withdrawn row exactly once, `counted: false` with the manifest's reason, at the
     manifest's pinned after-hash, and the authoritative count predicate no longer counts it
  D  the same reports' rows on the versions they ARE about (33.0.2 for both) still count
  E  every KEEP / AMBIGUOUS row of the audit (fixtures/n3_cross_version/kept_rows.json, 60 identities) is held
     exactly once and still counts, and none of them is a manifest entry
  F  the two-label rule is not vacuous: dropping one label, or labelling an extra kept row with only one, refuses
  G  a dry run of the tool on the committed tree plans no edit and writes nothing (both rows already withdrawn)

Reads the committed tree only; G runs the tool as a subprocess (it is a BARE script) in dry-run mode.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_withdraw_n3_cross_version_rows.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import withdraw_live_citation_rows as tool  # noqa: E402
import withdraw_windows_identity_not_the_subject_rows as aux072  # noqa: E402
from patch_collectors.base import row_is_counted  # noqa: E402

ROOT = SCRIPTS.parent
MANIFEST = SCRIPTS / "audit" / "n3_cross_version_withdrawal.json"
RUN_AUDIT = SCRIPTS / "audit" / "n3_cross_version_withdrawal_2026-12-01.json"
KEPT = SCRIPTS / "tests" / "fixtures" / "n3_cross_version" / "kept_rows.json"
STORE = ROOT / "_data" / "consensus_evidence.yml"

WITHDRAWN = {
    ("obs-studio", "33.0.1", "", "obs-studio-33-0-1-obs-forum-thread-196954",
     "https://obsproject.com/forum/threads/33-0-2-crashes.196954/"),
    ("obs-studio", "32.0.3", "", "obs-studio-32-0-3-github-issue-14238",
     "https://github.com/obsproject/obs-studio/issues/14238"),
}
STILL_COUNTED_TWINS = {
    ("obs-studio", "33.0.2", "", "obs-studio-33-0-2-obs-forum-thread-196954",
     "https://obsproject.com/forum/threads/33-0-2-crashes.196954/"),
    ("obs-studio", "33.0.2", "", "obs-studio-33-0-2-github-issue-14238",
     "https://github.com/obsproject/obs-studio/issues/14238"),
}

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def refuses(doc: dict) -> bool:
    try:
        tool.manifest_entries(doc)
    except tool.Refusal:
        return True
    return False


def main() -> int:
    raw = MANIFEST.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    entries = doc["entries"]
    idents = {tool._ident(e) for e in entries}

    print("A manifest")
    check("A1 exactly the two rows", idents == WITHDRAWN, str(idents))
    check("A2 all entries withdraw", all(e["role"] == "withdraw" for e in entries))
    check("A3 reason identity_not_the_subject",
          all(e["exclusion_reason"] == "identity_not_the_subject" for e in entries))
    check("A4 scope is AUX-088's", tuple(doc["products"]) == tool.PRODUCTS)
    check("A5 closed vocabulary", sorted(doc["exclusion_reasons"]) == sorted(tool.REASONS))
    for e in entries:
        first, blind = e["adjudication"]["first_audit"], e["adjudication"]["second_blind"]
        check(f"A6 two INCORRECT labels {e['id']}",
              first["label"] == blind["label"] == "INCORRECT" and first["by"] != blind["by"]
              and blind["reason_class"] == e["exclusion_reason"] and blind["case"] == e["case"]
              and bool(e["basis"].strip()))
    try:
        accepted = tool.manifest_entries(copy.deepcopy(doc))
        check("A7 the tool's reader accepts it", len(accepted) == 2)
    except tool.Refusal as exc:
        check("A7 the tool's reader accepts it", False, str(exc))

    print("B run audit")
    audit = json.loads(RUN_AUDIT.read_text(encoding="utf-8"))
    check("B1 audit is this manifest's run", audit.get("manifest_sha256") == hashlib.sha256(raw).hexdigest())

    print("C/D/E store")
    text = STORE.read_text(encoding="utf-8")
    blocks = aux072.store_blocks(text)
    by_ident: dict[tuple, list] = {}
    for lo, hi, row in blocks:
        by_ident.setdefault(aux072.identity(row), []).append((text[lo:hi], row))
    after = {tool._ident(e): e["block_sha256_after"] for e in entries}
    for ident in sorted(WITHDRAWN):
        held = by_ident.get(ident, [])
        ok = len(held) == 1
        check(f"C1 held once {ident[3]}", ok)
        if ok:
            block, row = held[0]
            check(f"C2 withdrawn {ident[3]}",
                  row.get("counted") is False and row.get("exclusion_reason") == "identity_not_the_subject")
            check(f"C3 at pinned after-hash {ident[3]}", tool.sha(block) == after[ident])
            check(f"C4 not counted by the predicate {ident[3]}", not row_is_counted(row))
    for ident in sorted(STILL_COUNTED_TWINS):
        held = by_ident.get(ident, [])
        check(f"D1 twin still counts {ident[3]}", len(held) == 1 and row_is_counted(held[0][1]))
    kept = [tuple(x) for x in json.loads(KEPT.read_text(encoding="utf-8"))["rows"]]
    check("E1 sixty kept identities", len(kept) == 60 and len(set(kept)) == 60)
    check("E2 no kept row is a manifest entry", not (set(kept) & idents))
    check("E3 twins are among the kept", STILL_COUNTED_TWINS <= set(kept))
    missing = [k for k in kept if len(by_ident.get(k, [])) != 1]
    stopped = [k for k in kept if len(by_ident.get(k, [])) == 1 and not row_is_counted(by_ident[k][0][1])]
    check("E4 every kept row held once", not missing, str(missing[:3]))
    check("E5 every kept row still counts", not stopped, str(stopped[:3]))

    print("F fail closed")
    one_label = copy.deepcopy(doc)
    del one_label["entries"][0]["adjudication"]["second_blind"]
    check("F1 one label refuses", refuses(one_label))
    extra = copy.deepcopy(doc)
    twin = dict(zip(tool.SELECTOR, sorted(STILL_COUNTED_TWINS)[0]))
    extra["entries"].append({**copy.deepcopy(doc["entries"][0]), **twin,
                             "adjudication": {"first_audit": doc["entries"][0]["adjudication"]["first_audit"]}})
    check("F2 an extra row with one label refuses", refuses(extra))
    check("F3 the unmodified manifest is accepted", not refuses(copy.deepcopy(doc)))

    print("G dry run")
    before = hashlib.sha256(STORE.read_bytes()).hexdigest()
    proc = subprocess.run([sys.executable, str(SCRIPTS / "withdraw_live_citation_rows.py"), "--manifest", str(MANIFEST)],
                          capture_output=True, text=True, cwd=str(ROOT.parent),
                          env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1"})
    out = proc.stdout + proc.stderr
    check("G1 dry run exits 0", proc.returncode == 0, out[-400:])
    check("G2 plans no new withdrawal", "rows withdrawn by this run: 0" in out, out[-400:])
    check("G3 store unchanged", hashlib.sha256(STORE.read_bytes()).hexdigest() == before)

    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
