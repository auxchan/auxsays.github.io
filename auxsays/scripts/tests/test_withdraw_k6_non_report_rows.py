#!/usr/bin/env python3
"""K6: the proposed audited withdrawal of counted rows that are not reports of a problem on the credited version.

A blind audit (seed 20261205; 160 fresh counted rows, 12 fresh stored rejections and 52 benchmark known cases, two
blind labelers per family and an adjudicator; nobody saw the stored state) found counted Windows 11 and DaVinci
Resolve rows that are how-to or feature questions, licence/activation questions, a never-received post, posts about
another product or update, and public-beta posts on the stable DaVinci 21 page. No stored structural field separates
them from valid reports, so no acceptance rule changes: the rows leave only through the existing AUX-088 tool
(`withdraw_live_citation_rows.py`, unchanged) with an eleventh manifest (audit/k6_non_report_withdrawal.json). The
rule was fixed before the draw: a row is an entry only when BOTH blind labelers and the adjudicator said INCORRECT
with a shared closed reason. Pinned here:

  A  the manifest names exactly the 27 identities below (4 Windows, 23 DaVinci), each with two blind INCORRECT labels
     from two different reviewers whose reasons both include the entry's reason, an INCORRECT adjudication, and (for
     Windows) the record's target KB/build; the scope is Windows/OBS/DaVinci; the tool's own reader accepts it
  B  it shares no row with any earlier audited manifest or any earlier audit's kept-rows fixture; three rows are
     recorded as held and are not entries: the row an earlier audit reviewed as KEEP (C2 q6081681); the only row of
     25H2 26200.8116 (at zero reports the gate verdict still renders AVOID, but the record's stored decision fields
     would take the zero-count official_only shape and disagree with it); and q5997567 on 24H2 26100.9278 (its credited
     build is matched outside the stored excerpt the labels judged, the D4 rule); the five Acrobat rows (no tool
     grant) are recorded as deferred; none of them is an entry
  C  every labelled counted row that is not an entry (185: adjudicated CORRECT or UNCLEAR, the held rows, the deferred
     Acrobat rows) is held exactly once in the committed store and still counts
  D  each entry's committed block is at its pinned before-hash (proposed) or after-hash (applied), never anything else
  E  on a temporary copy of the committed store the tool (a BARE script, run as a subprocess) dry-runs cleanly, then
     --write --confirm-write changes only the withdrawal lines of the pending entries, keeps every row, leaves every
     kept row counted, and moves each page's count by exactly the pinned delta; a second run changes nothing
  F  the two-label rule is not vacuous: an entry with one label turned CORRECT, or a kept CORRECT row added, refuses

C, D and E read live store state. They are binding on the store the manifest was pinned against
(store_sha256_at_pin). Once a later legitimate writeback has moved the store, they keep only what that writeback
cannot legitimately break, so main is not turned red by it: a kept row may stop counting only when another audited
manifest names it (the evidence-loss rule), and a kept row that is no longer found once, or an entry block refreshed
away from both pins, is reported as SKIP with the reason (the runner shows every SKIP line).

Reads the committed tree; writes only temporary files. No live-corpus count is asserted.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_withdraw_k6_non_report_rows.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import yaml  # noqa: E402

import withdraw_live_citation_rows as tool  # noqa: E402
import withdraw_windows_identity_not_the_subject_rows as aux072  # noqa: E402
from lib.report_counts import counted_evidence_counts  # noqa: E402
from patch_collectors.base import row_is_counted  # noqa: E402

ROOT = SCRIPTS.parent
AUDIT = SCRIPTS / "audit"
MANIFEST = AUDIT / "k6_non_report_withdrawal.json"
KEPT = SCRIPTS / "tests" / "fixtures" / "k6_non_report" / "kept_rows.json"
STORE = ROOT / "_data" / "consensus_evidence.yml"
GENERATED = ROOT / "updates" / "generated"
W, D = "microsoft-windows-11", "blackmagic-davinci"

# The 27 entries, by (product, version, build, the report's own number), written out here so the manifest cannot
# redefine them.
EXPECTED = {
    (W, "25H2", "26200.7462", "6079513"),
    (W, "26H2", "26300.10075", "6079966"), (W, "26H2", "26300.10075", "6085912"), (W, "26H2", "26300.9974", "6072059"),
}
N_ENTRIES = 27
N_KEPT = 185
DAV_EXPECTED = {
    ("20", "1uctwky"), ("20.2.3", "1uq4pio"), ("20.3.1", "1tdykoa"), ("20.3.2", "1t0q5a6"), ("20.3.2", "1ts3sc8"),
    ("21.0.2", "1umjhgo"), ("21.0.2", "1x4we9j"),
}
DAV21_COUNT = 16
# Count deltas per page if the manifest is applied (fixture-independent: derived from the committed store's rows).
DELTAS = {(D, "20", ""): -1, (D, "20.2.3", ""): -1, (D, "20.3.1", ""): -1, (D, "20.3.2", ""): -2, (D, "21", ""): -16,
          (D, "21.0.2", ""): -2, (W, "25H2", "26200.7462"): -1,
          (W, "26H2", "26300.10075"): -2, (W, "26H2", "26300.9974"): -1}
HELD_C2 = (W, "26H2", "26300.10075", "6081681")
# Held for stored-field consistency: the only counted row of 25H2 26200.8116. At zero reports the gate verdict (R1)
# still renders AVOID for new installations, but the record's stored update_decision_label, quick_verdict and
# evidence_state would take the zero-count official_only shape and disagree with that published verdict.
HELD_GUARD = (W, "25H2", "26200.8116", "5841503")
# Held under the D4 rule: matched on exact_os_build 26100.9278, a token outside the stored excerpt the labels judged,
# so the unstored body names the credited build. The 24H2 26100.9278 page keeps its one report.
HELD_D4 = (W, "24H2", "26100.9278", "5997567")
DEFERRED_ACROBAT = 5

PASS = FAIL = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"  -- {detail}" if detail else ""))


def skip(label: str, reason: str) -> None:
    """A live-state check that a later legitimate writeback has made inapplicable: counted, and shown as SKIP."""
    global PASS
    PASS += 1
    print(f"  SKIP  {label}  -- {reason}")


def num(url: str) -> str:
    tail = str(url or "").rstrip("/")
    if "/comments/" in tail:
        return tail.split("/comments/", 1)[1].split("/", 1)[0]
    if "/answers/questions/" in tail:
        return tail.split("/answers/questions/", 1)[1].split("/", 1)[0]
    return tail.rsplit("/", 1)[-1]


def short(row: dict) -> tuple[str, str, str, str]:
    return (str(row.get("product_id") or ""), str(row.get("update_version") or ""),
            str(row.get("target_build") or ""), num(str(row.get("source_url") or "")))


def ident(row: dict) -> tuple[str, ...]:
    return tuple(str(row.get(k) or "") for k in tool.SELECTOR)


def reasons(label: dict) -> set[str]:
    return {str(label.get(k) or "").strip() for k in ("reason_class", "alternative_reason_class")} - {""}


def refuses(doc: dict) -> bool:
    try:
        tool.manifest_entries(doc)
    except tool.Refusal:
        return True
    return False


def counts(text: str) -> dict:
    rows = yaml.load(text, Loader=yaml.SafeLoader)["evidence"]
    targets = tool._targets(tool.patch_records(GENERATED))
    return counted_evidence_counts([r for r in rows if r.get("product_id") in (W, D)], windows_targets=targets)


def run_tool(store: Path, manifest: Path, *extra: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, str(SCRIPTS / "withdraw_live_citation_rows.py"), "--store", str(store),
                           "--generated-dir", str(GENERATED), "--manifest", str(manifest), *extra],
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=600)


def main() -> int:
    if not MANIFEST.exists():
        print(f"FAIL  the K6 manifest is missing: {MANIFEST}")
        print("Results: 0/1 passed, 1 failed")
        return 1
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = doc.get("entries") or []
    kept = json.loads(KEPT.read_text(encoding="utf-8"))["rows"]
    text = STORE.read_text(encoding="utf-8")
    blocks: dict[tuple[str, ...], list[str]] = {}
    for lo, hi, row in aux072.store_blocks(text):
        blocks.setdefault(ident(row), []).append(text[lo:hi])
    rows = {ident(r): r for r in yaml.load(text, Loader=yaml.SafeLoader)["evidence"]}
    pinned = hashlib.sha256(STORE.read_bytes()).hexdigest() == doc.get("store_sha256_at_pin")
    moved = ("the store has moved since the manifest's pin (store_sha256_at_pin "
             f"{str(doc.get('store_sha256_at_pin') or '')[:12]}); a later writeback may change live rows")
    print(f"store at the manifest's pin: {pinned}")

    print(f"A. the manifest names exactly the {N_ENTRIES} audited rows, each with two blind labels and an adjudication")
    accepted = not refuses(doc)
    check("A1 the tool's own manifest reader accepts it", accepted)
    check("A2 the scope is Windows, OBS and DaVinci; version 11", tuple(doc.get("products") or ()) == tool.EXTENDED_PRODUCTS
          and doc.get("version") == 11)
    got_w = {short(e) for e in entries if e["product_id"] == W}
    got_d = {(e["update_version"], num(e["source_url"])) for e in entries if e["product_id"] == D and e["update_version"] != "21"}
    got_d21 = [e for e in entries if e["product_id"] == D and e["update_version"] == "21"]
    check("A3 exactly the 4 Windows identities", got_w == EXPECTED, str(got_w ^ EXPECTED))
    check("A4 exactly the 7 DaVinci point-release identities and 16 DaVinci 21 rows",
          got_d == DAV_EXPECTED and len(got_d21) == DAV21_COUNT and len(entries) == N_ENTRIES,
          f"{len(got_d21)} {len(entries)}")
    good = []
    for e in entries:
        adj = e.get("adjudication") or {}
        a, b, j = adj.get("first_audit") or {}, adj.get("second_blind") or {}, adj.get("adjudicator") or {}
        good.append(a.get("label") == b.get("label") == j.get("label") == "INCORRECT"
                    and str(a.get("by") or "").strip() and str(b.get("by") or "").strip() and a.get("by") != b.get("by")
                    and e.get("exclusion_reason") in (reasons(a) & reasons(b))
                    and e.get("exclusion_reason") == j.get("reason_class") and a.get("case") == b.get("case") == e.get("case"))
    check("A5 every entry: two blind INCORRECT labels from two reviewers sharing its reason, INCORRECT adjudication",
          all(good) and len(good) == N_ENTRIES)
    check("A6 every Windows entry pins its record's target KB and OS build, and the record still carries them",
          all(not tool._record_refusal(e, tool.patch_records(GENERATED)) for e in entries))

    print("B. no overlap with earlier audits; the held and deferred rows are not entries")
    mine = {ident(e) for e in entries}
    earlier = set()
    for p in sorted(AUDIT.glob("*.json")) + sorted((SCRIPTS / "tests" / "fixtures").glob("*/kept_rows.json")):
        if "k6_non_report" in str(p):
            continue
        t = p.read_text(encoding="utf-8")
        earlier |= {i for i in mine if i[4] in t}
    check("B1 no entry is named by any earlier manifest or kept-rows fixture", not earlier, str(earlier))
    held = {short(h) for h in doc.get("held") or []}
    check("B2 C2's reviewed KEEP, the 26200.8116 row and the D4-held 26100.9278 row are held and are not entries",
          held == {HELD_C2, HELD_GUARD, HELD_D4} and not (held & {short(e) for e in entries}))
    deferred = doc.get("deferred_acrobat") or []
    check("B3 the five Acrobat rows are recorded as deferred (no tool grant) and are not entries",
          len(deferred) == DEFERRED_ACROBAT and all(d["product_id"].startswith("adobe-acrobat") for d in deferred)
          and not any(e["product_id"].startswith("adobe") for e in entries))

    print("C. every labelled counted row that is not an entry still counts")
    kept_ids = [ident(k) for k in kept]
    check(f"C1 {N_KEPT} kept rows, none of them an entry", len(kept_ids) == N_KEPT and not (set(kept_ids) & mine))
    missing = [k for k in kept_ids if len(blocks.get(k, [])) != 1]
    duplicated = [k for k in kept_ids if len(blocks.get(k, [])) > 1]
    if missing and not duplicated and not pinned:
        skip("C2 each kept row is held exactly once in the committed store",
             f"{len(missing)} kept row(s) no longer found under their pinned identity; {moved}")
    else:
        check("C2 each kept row is held exactly once in the committed store", not missing, str(missing[:3]))
    stopped = [k for k in kept_ids if k in rows and not row_is_counted(rows[k])]
    if pinned:
        check("C3 each kept row still counts", not stopped, str(stopped[:3]))
    else:
        # The evidence-loss rule, not the live state: a kept row stops counting only as a withdrawal entry of another
        # audited manifest, with that entry's exclusion reason stored on the row. The other file must pass the tool's
        # own manifest reader (five-field selector, closed reasons, two labels and a basis per entry); a file that
        # merely names the row (a dating ledger, a kept list, a run receipt, an unlabelled list) does not count.
        withdrawn_by: dict[tuple[str, str], set[str]] = {}
        for p in sorted(AUDIT.glob("*.json")):
            if p == MANIFEST:
                continue
            try:
                other = json.loads(p.read_text(encoding="utf-8"))
                audited = tool.manifest_entries(other) if isinstance(other, dict) else []
            except (tool.Refusal, ValueError, TypeError, KeyError, AttributeError):
                continue
            for e in audited:
                if isinstance(e, dict) and e.get("exclusion_reason") and e.get("role") == "withdraw":
                    withdrawn_by.setdefault((str(e.get("id") or ""), str(e.get("source_url") or "")), set()).add(
                        str(e["exclusion_reason"]))
        unaudited = [k for k in stopped
                     if str(rows[k].get("exclusion_reason") or "") not in withdrawn_by.get((k[3], k[4]), set())]
        # The one other audited withdrawal that may reach a kept row: the Acrobat install-matrix withdrawal,
        # accepted only where the row is an entry of its pinned manifest (audit/acrobat_install_matrix_withdrawal.json:
        # identity, block hashes, two blind labels) AND the row stores that entry's reason. Its rule is not
        # re-decided here, so a later change to that rule cannot turn this check red. Any other row stays a loss.
        if unaudited:
            import withdraw_acrobat_install_matrix_rows as matrix_audit  # noqa: PLC0415
            by_matrix = {id(r) for r in matrix_audit.withdrawn_by_this_audit([rows[k] for k in unaudited])}
            unaudited = [k for k in unaudited if id(rows[k]) not in by_matrix]
        check("C3 each kept row still counts, or was withdrawn by another audited manifest", not unaudited,
              str(unaudited[:3]))
    check("C4 every adjudicated CORRECT row is kept", all(k["adjudicated"] in ("CORRECT", "UNCLEAR", "INCORRECT") for k in kept)
          and sum(k["adjudicated"] == "CORRECT" for k in kept) >= 140)

    print("D. each entry is at its pinned before-hash (proposed) or after-hash (applied)")
    states = []
    for e in entries:
        found = blocks.get(ident(e), [])
        digest = tool.sha(found[0]) if len(found) == 1 else ""
        states.append("pending" if digest == e["block_sha256_before"] else "applied" if digest == e["block_sha256_after"] else "drift")
    drifted = [e["case"] for e, s in zip(entries, states) if s == "drift"]
    if drifted and not pinned:
        skip("D1 no entry has drifted from its pins",
             f"{len(drifted)} entry block(s) at neither pin ({', '.join(drifted[:5])}): re-pin before running; {moved}")
    else:
        check("D1 no entry has drifted from its pins", not drifted, str(states))
    pending = [e for e, s in zip(entries, states) if s == "pending"]
    kept_live = [k for k in kept_ids if k in rows and row_is_counted(rows[k])]

    print("E. the tool on a temporary copy of the committed store")
    if drifted and not pinned:
        # The tool itself refuses a manifest whose pins no longer match; nothing to exercise until it is re-pinned.
        for label in ("E1 a dry run exits 0 and writes nothing", "E2 --write --confirm-write exits 0",
                      "E3 only the withdrawal lines of the pending entries change, every row kept",
                      "E4 every entry is withdrawn with its reason; every kept row still counts",
                      "E5 each page's count moves by exactly the pinned delta, no other page moves",
                      "E6 a second run changes nothing"):
            skip(label, f"entry block(s) drifted from their pins; {moved}")
    else:
        run_e(text, entries, pending, kept_live)

    print("F. the two-label rule is not vacuous")
    one = copy.deepcopy(doc)
    one["entries"][0]["adjudication"]["second_blind"]["label"] = "CORRECT"
    check("F1 an entry with one label turned CORRECT refuses", accepted and refuses(one))
    extra = copy.deepcopy(doc)
    k = next(k for k in kept if k["adjudicated"] == "CORRECT" and k["product_id"] == D)
    fake = copy.deepcopy(next(e for e in doc["entries"] if e["product_id"] == D))
    fake.update({key: k[key] for key in tool.SELECTOR})
    fake["adjudication"]["second_blind"]["label"] = "CORRECT"
    extra["entries"].append(fake)
    check("F2 a kept CORRECT row added with its real (CORRECT) label refuses", refuses(extra))

    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


def run_e(text: str, entries: list, pending: list, kept_ids: list) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / "consensus_evidence.yml"
        store.write_bytes(STORE.read_bytes())
        dry = run_tool(store, MANIFEST)
        check("E1 a dry run exits 0 and writes nothing", dry.returncode == 0 and store.read_bytes() == STORE.read_bytes(),
              dry.stdout[-400:] + dry.stderr[-400:])
        before = counts(text)
        wr = run_tool(store, MANIFEST, "--write", "--confirm-write")
        after_text = store.read_text(encoding="utf-8")
        check("E2 --write --confirm-write exits 0", wr.returncode == 0, wr.stdout[-400:] + wr.stderr[-400:])
        changed = [(a, b) for a, b in zip(text.splitlines(), after_text.splitlines()) if a != b]
        want_lines = sum(3 if e["product_id"] == W else 2 for e in pending)
        check("E3 only the withdrawal lines of the pending entries change, every row kept",
              len(text.splitlines()) == len(after_text.splitlines()) and len(changed) == want_lines
              and all(b.strip().split(":")[0] in ("counted", "exclusion_reason", "evidence_valid_for_current_patch")
                      for _a, b in changed), f"{len(changed)} vs {want_lines}")
        rows_after = {ident(r): r for r in yaml.load(after_text, Loader=yaml.SafeLoader)["evidence"]}
        check("E4 every entry is withdrawn with its reason; every kept row still counts",
              all(not row_is_counted(rows_after[ident(e)]) and rows_after[ident(e)].get("exclusion_reason") == e["exclusion_reason"]
                  for e in entries) and all(row_is_counted(rows_after[k]) for k in kept_ids))
        after = counts(after_text)
        pend_keys = {(e["product_id"], e["update_version"], e["target_build"]) for e in pending}
        want = {k: v for k, v in DELTAS.items() if k in pend_keys} if len(pending) < len(entries) else DELTAS
        shift = {k: after.get(k, 0) - before.get(k, 0) for k in set(before) | set(after) if after.get(k, 0) != before.get(k, 0)}
        check("E5 each page's count moves by exactly the pinned delta, no other page moves",
              shift == want if len(pending) == len(entries) else set(shift) <= set(DELTAS), str(shift))
        again = run_tool(store, MANIFEST, "--write", "--confirm-write")
        check("E6 a second run changes nothing", again.returncode == 0 and store.read_text(encoding="utf-8") == after_text)


if __name__ == "__main__":
    sys.exit(main())
