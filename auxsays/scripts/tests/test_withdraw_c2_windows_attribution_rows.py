#!/usr/bin/env python3
"""The C2 Windows attribution audit's withdrawal: exactly three Windows rows, every other audited row still counting.

C2 read the 15 Windows rows check_version_attribution.py flags `other_version_only` at b71c540ef. Three were found, by
the audit and by an independent blind reader, to be counted on a Windows update or servicing line the report is not
about; they are withdrawn by the existing AUX-088 mechanism (`withdraw_live_citation_rows.py`, unchanged) with a
version-10 manifest (audit/c2_windows_attribution_withdrawal.json). The other 12 rows (KEEP or AMBIGUOUS) stay
counted, among them q6081681 on 26H2 26300.10075: a fourth candidate until the PR #295 review (M1) showed its
exact_kb_feature_train basis means the unstored body names both the credited KB5132057 and '26H2'. Pinned here:

  A  the manifest names exactly the three rows by their five-field identity, all `identity_not_the_subject`, each with
     a first_audit and a second_blind INCORRECT label from two different named reviewers on one packet case, and the
     record's target KB/build; the scope is AUX-088's (Windows, OBS); no retain entries; the tool's reader accepts it
  B  the committed run audit is this manifest's run (its sha256 matches the committed manifest bytes)
  C  the committed store holds each withdrawn row exactly once, withdrawn with the manifest's reason and
     `evidence_valid_for_current_patch: false`, at the pinned after-hash, and the count predicate no longer counts it
  D  each record the manifest pins still targets the KB/build the manifest pins (the withdrawal is about that patch)
  E  every KEEP / AMBIGUOUS row of the audit (fixtures/c2_windows_attribution/kept_rows.json, 12 identities) is held
     exactly once and still counts, and none of them is a manifest entry
  F  the two-label rule is not vacuous: dropping one label, or adding a kept row with only one, refuses
  G  a dry run of the tool on the committed tree plans no edit and writes nothing (all three already withdrawn)

Reads the committed tree only; G runs the tool as a subprocess (it is a BARE script) in dry-run mode.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_withdraw_c2_windows_attribution_rows.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import withdraw_live_citation_rows as tool  # noqa: E402
import withdraw_windows_identity_not_the_subject_rows as aux072  # noqa: E402
from patch_collectors.base import row_is_counted  # noqa: E402

ROOT = SCRIPTS.parent
REPO = ROOT.parent
MANIFEST = SCRIPTS / "audit" / "c2_windows_attribution_withdrawal.json"
RUN_AUDIT = SCRIPTS / "audit" / "c2_windows_attribution_withdrawal_2026-12-02.json"
KEPT = SCRIPTS / "tests" / "fixtures" / "c2_windows_attribution" / "kept_rows.json"
STORE = ROOT / "_data" / "consensus_evidence.yml"
W = "microsoft-windows-11"

WITHDRAWN = {
    (W, "25H2", "26200.8875",
     "microsoft-windows-11-25h2-microsoft-learn-qna-https-techcommunity-microsoft-com-discussions-windows11-how-to-stop-"
     "the-win-11-kb5094126-install",
     "https://techcommunity.microsoft.com/discussions/windows11/how-to-stop-the-win-11-kb5094126-installation-loop-and-"
     "safely-upgrade-from-march/4539047"),
    (W, "25H2", "26200.9278",
     "microsoft-windows-11-25h2-microsoft-learn-qna-https-techcommunity-microsoft-com-discussions-windows11-kb5101650-"
     "kb5121003-thunderbolt-4-nvme-c",
     "https://techcommunity.microsoft.com/discussions/windows11/kb5101650--kb5121003-thunderbolt-4-nvme-causes-whea-"
     "pcie-errors-bugcheck-or-hang/4550826"),
    (W, "26H2", "26300.9550",
     "microsoft-windows-11-26h2-microsoft-learn-qna-https-learn-microsoft-com-en-us-answers-questions-6019205-file-"
     "explorer-stuck-in-legacy-classic",
     "https://learn.microsoft.com/en-us/answers/questions/6019205/file-explorer-stuck-in-legacy-classic-ui-no-tabs-w"),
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


def front_value(text: str, key: str) -> str:
    match = re.search(rf"^{key}:\s*['\"]?([^'\"\n]*?)['\"]?\s*$", text.split("\n---", 1)[0], re.M)
    return match.group(1).strip() if match else ""


def main() -> int:
    raw = MANIFEST.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    entries = doc["entries"]
    idents = {tool._ident(e) for e in entries}

    print("A manifest")
    check("A1 exactly the three rows", idents == WITHDRAWN, str(idents ^ WITHDRAWN))
    check("A2 all entries withdraw", all(e["role"] == "withdraw" for e in entries))
    check("A3 reason identity_not_the_subject",
          all(e["exclusion_reason"] == "identity_not_the_subject" for e in entries))
    check("A4 scope is AUX-088's", tuple(doc["products"]) == tool.PRODUCTS)
    check("A5 closed vocabulary", sorted(doc["exclusion_reasons"]) == sorted(tool.REASONS))
    cases = [e["case"] for e in entries]
    check("A6 one packet case per row", len(set(cases)) == len(cases) == 3)
    for e in entries:
        first, blind = e["adjudication"]["first_audit"], e["adjudication"]["second_blind"]
        check(f"A7 two INCORRECT labels {e['id'][-40:]}",
              first["label"] == blind["label"] == "INCORRECT" and first["by"] != blind["by"]
              and blind["reason_class"] == e["exclusion_reason"] and blind["case"] == e["case"]
              and bool(e["basis"].strip()) and bool(first["reason"].strip()) and bool(blind["reason"].strip()))
    try:
        accepted = tool.manifest_entries(copy.deepcopy(doc))
        check("A8 the tool's reader accepts it", len(accepted) == 3)
    except tool.Refusal as exc:
        check("A8 the tool's reader accepts it", False, str(exc))

    print("B run audit")
    audit = json.loads(RUN_AUDIT.read_text(encoding="utf-8"))
    check("B1 audit is this manifest's run", audit.get("manifest_sha256") == hashlib.sha256(raw).hexdigest())

    print("C store")
    text = STORE.read_text(encoding="utf-8")
    by_ident: dict[tuple, list] = {}
    for lo, hi, row in aux072.store_blocks(text):
        by_ident.setdefault(aux072.identity(row), []).append((text[lo:hi], row))
    after = {tool._ident(e): e["block_sha256_after"] for e in entries}
    for ident in sorted(WITHDRAWN):
        held = by_ident.get(ident, [])
        ok = len(held) == 1
        check(f"C1 held once {ident[1]} {ident[2]}", ok)
        if ok:
            block, row = held[0]
            check(f"C2 withdrawn {ident[1]} {ident[2]}",
                  row.get("counted") is False and row.get("exclusion_reason") == "identity_not_the_subject"
                  and row.get("evidence_valid_for_current_patch") is False)
            check(f"C3 at pinned after-hash {ident[1]} {ident[2]}", tool.sha(block) == after[ident])
            check(f"C4 not counted by the predicate {ident[1]} {ident[2]}", not row_is_counted(row))

    print("D records")
    for e in entries:
        record = (REPO / e["record_file"]).read_text(encoding="utf-8")
        check(f"D1 record still targets {e['target_kb']} {e['target_os_build']}",
              front_value(record, "target_kb") == e["target_kb"]
              and front_value(record, "target_os_build") == e["target_os_build"]
              and front_value(record, "update_version") == e["update_version"])

    print("E kept rows")
    kept = [tuple(x) for x in json.loads(KEPT.read_text(encoding="utf-8"))["rows"]]
    check("E1 twelve kept identities", len(kept) == 12 and len(set(kept)) == 12)
    check("E2 no kept row is a manifest entry", not (set(kept) & idents))
    check("E3 all kept rows are Windows", all(k[0] == W and k[2] for k in kept))
    missing = [k for k in kept if len(by_ident.get(k, [])) != 1]
    stopped = [k for k in kept if len(by_ident.get(k, [])) == 1 and not row_is_counted(by_ident[k][0][1])]
    check("E4 every kept row held once", not missing, str(missing[:3]))
    check("E5 every kept row still counts", not stopped, str(stopped[:3]))

    print("F fail closed")
    one_label = copy.deepcopy(doc)
    del one_label["entries"][0]["adjudication"]["second_blind"]
    check("F1 one label refuses", refuses(one_label))
    extra = copy.deepcopy(doc)
    extra["entries"].append({**copy.deepcopy(doc["entries"][0]), **dict(zip(tool.SELECTOR, kept[0])),
                             "adjudication": {"first_audit": doc["entries"][0]["adjudication"]["first_audit"]}})
    check("F2 an extra row with one label refuses", refuses(extra))
    check("F3 the unmodified manifest is accepted", not refuses(copy.deepcopy(doc)))

    print("G dry run")
    before = hashlib.sha256(STORE.read_bytes()).hexdigest()
    proc = subprocess.run([sys.executable, str(SCRIPTS / "withdraw_live_citation_rows.py"), "--manifest", str(MANIFEST)],
                          capture_output=True, text=True, cwd=str(REPO),
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    out = proc.stdout + proc.stderr
    check("G1 dry run exits 0", proc.returncode == 0, out[-400:])
    check("G2 plans no new withdrawal", "rows withdrawn by this run: 0" in out, out[-400:])
    check("G3 store unchanged", hashlib.sha256(STORE.read_bytes()).hexdigest() == before)

    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
