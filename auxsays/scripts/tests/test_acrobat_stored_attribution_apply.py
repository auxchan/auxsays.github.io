"""The merged Acrobat attribution rules (#306) applied to STORED rows, through the two audited tools only.

Stored rows never change through collection (append_evidence_rows keeps the stored row), so the rows the merged rules
re-decide move only by an audited manifest. Strict D4: a row moves only when its two blind labels judged STORED text
that carries the match. Pinned here:

  W  withdraw_live_citation_rows.py accepts the scope (Acrobat Reader, Acrobat Pro) and its manifest
     (audit/k3_acrobat_last_good_withdrawal.json: 1282639 on 22.002.20212, both editions, version_named_but_working);
     an Acrobat Pro row outside its exact grant refuses; a granted Pro row without its second blind label refuses;
     the earlier Reader/Premiere scope is unchanged; 1636630 is held, not an entry
  R  readmit_adjudicated_rows.py reads the version-1 manifest exactly as before; the replayed reason
     (multiple_builds_named_target_not_blamed) is valid only in a version-2 manifest; a row stored with it is
     re-admitted only when the shipped collector, replayed on the stored row, counts it (a stub replay that refuses
     blocks the run; one that counts lets it through); the five rows whose build is only in the unstored post are held
  S  the replay is real: the stored 1548715 row counts under the shipped collector, a held 1635555 row does not
  D  each entry's committed block is at its pinned before- or after-hash (reported SKIP otherwise, as in K6)

Reads the committed tree; writes nothing. No live-corpus count is asserted.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_stored_attribution_apply.py
"""
from __future__ import annotations

import copy
import json
import sys
import traceback
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import readmit_adjudicated_rows as ra  # noqa: E402
import withdraw_live_citation_rows as tool  # noqa: E402
import withdraw_windows_identity_not_the_subject_rows as aux072  # noqa: E402
from withdraw_acrobat_wrong_edition_rows import COUNTED_FALSE, COUNTED_TRUE, REASON_NULL  # noqa: E402

AUDIT = SCRIPTS / "audit"
W_MANIFEST = AUDIT / "k3_acrobat_last_good_withdrawal.json"
R_MANIFEST = AUDIT / "k3_acrobat_readmission.json"
STORE = SCRIPTS.parent / "_data" / "consensus_evidence.yml"
URL_1282639 = "https://community.adobe.com/questions-9/unable-to-install-acrobat-enterprise-updates-1282639"

results: list[tuple[str, bool, str]] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    results.append((label, bool(condition), detail))


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def refuses(fn, *args) -> str:
    try:
        fn(*args)
    except (tool.Refusal, ra.Refusal) as exc:
        return str(exc) or "refused"
    return ""


def ident(entry: dict) -> tuple[str, ...]:
    return tuple(str(entry.get(k) or "") for k in aux072.SELECTOR)


def run() -> None:  # noqa: PLR0915
    wdoc, rdoc = load(W_MANIFEST), load(R_MANIFEST)
    text = STORE.read_text(encoding="utf-8")
    blocks = {aux072.identity(row): (text[lo:hi], row) for lo, hi, row in aux072.store_blocks(text)}

    # W -- the withdrawal scope, grant and labels.
    went = refuses(tool.manifest_entries, wdoc)
    check("W1 the withdrawal tool reads the (Acrobat Reader, Acrobat Pro) manifest", not went, went)
    names = sorted((e["product_id"], e["update_version"], e["source_url"], e["exclusion_reason"]) for e in wdoc["entries"])
    check("W2 the entries are exactly 1282639 on 22.002.20212, Reader and Pro, version_named_but_working",
          names == [(p, "22.002.20212", URL_1282639, "version_named_but_working")
                    for p in ("adobe-acrobat-pro", "adobe-acrobat-reader")], str(names))
    stray = copy.deepcopy(wdoc)
    pro = next(e for e in stray["entries"] if e["product_id"] == "adobe-acrobat-pro")
    pro["update_version"], pro["id"] = "22.003.20258", pro["id"].replace("22-002-20212", "22-003-20258")
    why = refuses(tool.manifest_entries, {**stray, "entries": [pro]})
    check("W3 an Acrobat Pro row outside its exact grant refuses", "not an identity this tool grants" in why, why)
    unlabelled = copy.deepcopy(wdoc)
    for e in unlabelled["entries"]:
        if e["product_id"] == "adobe-acrobat-pro":
            e["adjudication"].pop("third_blind")
    why = refuses(tool.manifest_entries, unlabelled)
    check("W4 a granted Acrobat Pro row without two blind INCORRECT labels refuses", "two blind INCORRECT" in why, why)
    earlier = load(AUDIT / "live_citation_withdrawal_v5.json")
    why = refuses(tool.manifest_entries, earlier)
    check("W5 the earlier (Acrobat Reader, Premiere Pro) manifest still reads", not why, why)
    widened = dict(wdoc, products=["adobe-acrobat-reader", "adobe-acrobat-pro", "adobe-premiere-pro"])
    check("W6 a wider Adobe scope refuses", "product scope" in refuses(tool.manifest_entries, widened))
    held = {h["source_url"].rsplit("-", 1)[-1] for h in wdoc.get("held") or []}
    check("W7 1636630 is held (labels rest on the unstored post), not an entry",
          held == {"1636630"} and all("1636630" not in e["source_url"] for e in wdoc["entries"]), str(held))

    # R -- the readmission vocabulary and the replay gate.
    old = load(ra.MANIFEST)
    why = refuses(ra.manifest_entries, old)
    check("R1 the version-1 readmission manifest reads exactly as before", not why, why)
    why = refuses(ra.manifest_entries, rdoc)
    check("R2 the version-2 manifest with the replayed reason reads", not why, why)
    v1 = dict(rdoc, version=1)
    check("R3 the replayed reason in a version-1 manifest refuses",
          "from-reasons" in refuses(ra.manifest_entries, v1))
    check("R4 version 2 alone widens nothing: a version-2 manifest listing only the old reason still refuses the "
          "replayed entry", "outside the closed" in refuses(
              ra.manifest_entries, dict(rdoc, readmit_from_reasons=sorted(ra.FROM_REASONS))))
    entry = rdoc["entries"][0]
    block, row = blocks.get(ident(entry), ("", {}))
    if aux072.sha(block) == entry["block_sha256_after"]:
        before_block = block.replace(COUNTED_TRUE, COUNTED_FALSE, 1).replace(
            REASON_NULL, ra.reason_line(entry["exclusion_reason_before"]), 1)
        before_text = text.replace(block, before_block, 1)
    else:
        before_block, before_text = block, text
    check("R5 the pinned before-state is reconstructible from the store", aux072.sha(before_block) == entry["block_sha256_before"])
    records = ra.patch_records(ra.GENERATED)
    entries = ra.manifest_entries(rdoc)
    why = refuses(ra.plan, before_text, entries, records, lambda r: (False, "missing_exact_patch_version_match"))
    check("R6 a replay that does not count the stored row refuses the run", "replayed on the stored row" in why, why)
    why = refuses(ra.plan, before_text, entries, records, lambda r: (True, ""))
    check("R7 a replay that counts it, plus the two CORRECT labels, lets it through", not why, why)
    held_r = {(h["product_id"], h["update_version"], h["source_url"].rsplit("-", 1)[-1]) for h in rdoc.get("held") or []}
    check("R8 the five full-post-only rows are held, not entries", held_r == {
        ("adobe-acrobat-reader", "26.001.21771", "1635555"), ("adobe-acrobat-pro", "26.001.21771", "1635555"),
        ("adobe-acrobat-reader", "26.001.21745", "1635555"), ("adobe-acrobat-pro", "26.001.21745", "1635555"),
        ("adobe-acrobat-reader", "26.001.21651", "1627235")}, str(sorted(held_r)))
    named = dict(rdoc, entries=rdoc["entries"] + [dict(entry, **{k: rdoc["held"][0][k] for k in aux072.SELECTOR})])
    check("R9 a held row named as an entry refuses", "held row" in refuses(ra.manifest_entries, named))

    # S -- the replay is the shipped collector on stored text.
    counts, reason = ra.collector_replay(row)
    check("S1 the stored 1548715 row counts under the shipped collector", counts, reason)
    held_row = blocks.get(tuple(str(rdoc["held"][0].get(k) or "") for k in aux072.SELECTOR), ("", {}))[1]
    counts, reason = ra.collector_replay(held_row)
    check("S2 a held 1635555 row does not count on its stored text", held_row and not counts, reason)

    # D -- the committed blocks are at a pinned state.
    for e in wdoc["entries"] + rdoc["entries"]:
        digest = aux072.sha(blocks.get(ident(e), ("", {}))[0])
        ok = digest in (e["block_sha256_before"], e["block_sha256_after"])
        if ok:
            check(f"D {e['product_id']} {e['update_version']} block is at a pinned hash", True)
        else:
            print(f"SKIP D {e['product_id']} {e['update_version']}: block moved since the pin (a later audited change)")


def main() -> int:
    try:
        run()
    except Exception:  # noqa: BLE001 - an exception is a failure, never a pass
        traceback.print_exc()
        results.append(("no exception", False, "see traceback"))
    failed = [r for r in results if not r[1]]
    for label, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + label + ("" if ok or not detail else f" -- {detail[:300]}"))
    print(f"Results: {len(results) - len(failed)}/{len(results)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
