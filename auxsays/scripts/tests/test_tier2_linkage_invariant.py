#!/usr/bin/env python3
"""A Tier-2 row that is not update_linked carries no linkage, and never renders as update-linked.

The live defect: Super User report 1859085 was held as update_linked on PowerPoint 2409
(18025.20096). A later run re-captured it as UNRESOLVED (its excerpt was only the title). The merge
was `{**held, **fresh}`, so the fresh row's classification won but every linkage field the fresh row
does not carry -- associated_patch_key above all -- was inherited from the held row. The templates
filter Tier-2 rows on that key alone, so the patch page kept listing an unresolved report as
update-linked, and check I.8 of test_update_linked_tier2 went red on main.

  A  the invariant's field set, derived from the row builders
  B  merge_tier2_rows: the exact 1859085 shape, and the controls that linked rows keep their linkage
  C  write_tier2 strips a planted key instead of raising; so does the promotion tool's rewrite
  D  the shipped templates: an unresolved row carrying a key does not render (liquid gem)
  E  the stored data satisfies the invariant (asserted per row, never a snapshot of a class)
  F  no non-demotion rule: a fresh unresolved row demotes a held linked row

Offline: socket connect and DNS raise for the whole run; repo files are only read.
"""
from __future__ import annotations

import copy
import socket
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # auxsays/
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# ---- network refusal, installed before anything else is imported ----------------------------------
ATTEMPTS = [0]


class _NoNetSocket(socket.socket):
    def connect(self, *args, **kwargs):          # noqa: D102
        ATTEMPTS[0] += 1
        raise OSError("network refused by test_tier2_linkage_invariant")

    def connect_ex(self, *args, **kwargs):       # noqa: D102
        ATTEMPTS[0] += 1
        raise OSError("network refused by test_tier2_linkage_invariant")


def _no_dns(*args, **kwargs):
    ATTEMPTS[0] += 1
    raise OSError("DNS refused by test_tier2_linkage_invariant")


socket.socket = _NoNetSocket                     # type: ignore[misc]
socket.getaddrinfo = _no_dns                     # type: ignore[assignment]

from lib import tier2_evidence as t2  # noqa: E402

PASS = FAIL = 0
FAILURES: list[str] = []

PPT = "microsoft-powerpoint"
KEY_2409 = "microsoft-powerpoint|2409|18025.20096"
URL_1859085 = ("https://superuser.com/questions/1859085/powerpoint-shows-error-exporting-file-as-pdf-"
               "the-online-service-is-not-availab")
TITLE_1859085 = ('PowerPoint shows "Error exporting file as PDF: The online service is not available in '
                 'your region." (Germany, Mac)')

# The held row exactly as it was stored before the re-capture (af2eca9a6).
HELD_1859085 = {
    "associated_patch_key": KEY_2409,
    "associated_target_build": "18025.20096",
    "associated_update_version": "2409",
    "association_basis": "report_date_inside_release_window",
    "captured_at": "2026-12-23T09:51:20Z",
    "classification": "update_linked",
    "confirmation_state": "not_confirmed",
    "issue_summary": "export failure",
    "product_id": PPT,
    "promotion_eligible": True,
    "report_date": "2024-10-17",
    "report_excerpt": (TITLE_1859085 + " I am using Microsoft PowerPoint for Mac (Version 16.90 "
                       "(24101387)) with an \"Office LTSC Standard for Mac 2021\" License (no corporate). "
                       "I am on a MacBook Pro with..."),
    "report_id": "microsoft-powerpoint:0515ca491099c6ea",
    "report_title": TITLE_1859085,
    "source_family": "Super User / Stack Exchange",
    "source_report_id": "1859085",
    "source_type": "stack_exchange_question",
    "source_url": URL_1859085,
    "strict_exclusion_reason": "vague_latest_update",
    "update_link_evidence": ("ook Pro with Sequoia (15.0.1 (24A348)). After the latest update and "
                             "restart of PowerPoint today, I am unable to export my slides to PDF"),
    "update_link_reason": "Reporter says the problem began after an Office or PowerPoint update.",
    "update_link_signal": "explicit_update_attribution",
}


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


def fresh_unresolved_1859085() -> dict:
    """The re-capture, built by the real unresolved builder from a title-only rejection."""
    rejected = {"product_id": PPT, "exclusion_reason": "missing_powerpoint_version",
                "source_url": URL_1859085, "source_type": "stack_exchange_question",
                "source_date": "2024-10-17T08:00:00Z", "parent_title": TITLE_1859085,
                "report_title": TITLE_1859085, "report_text_excerpt": TITLE_1859085,
                "tier2_full_text": TITLE_1859085}
    row = t2.unresolved_row_from_rejection(rejected, captured_at="2026-12-23T16:32:09Z")
    assert row is not None
    return row.as_dict()


def linked_row(rid: str, key: str, *, version: str = "2409", build: str = "18025.20096",
               product: str = PPT) -> dict:
    return {"report_id": rid, "product_id": product, "source_url": f"https://example.test/{rid}",
            "source_type": "stack_exchange_question", "report_title": f"title {rid}",
            "report_date": "2024-10-17", "classification": "update_linked",
            "associated_patch_key": key, "associated_update_version": version,
            "associated_target_build": build, "association_basis": "report_date_inside_release_window",
            "update_link_signal": "explicit_update_attribution", "update_link_reason": "r",
            "update_link_evidence": "e", "captured_at": "x"}


def section_a() -> None:
    print("A  the invariant's field set, derived from the row builders")
    for name in ("associated_patch_key", "associated_update_version", "associated_target_build",
                 "association_basis", "update_link_signal", "update_link_reason", "update_link_evidence"):
        check(f"A1 {name} is a linked-only field", name in t2.LINKED_ONLY_FIELDS)
    rejected = {"product_id": PPT, "exclusion_reason": "vague_latest_update",
                "source_url": "https://superuser.com/questions/1/x", "source_type": "stack_exchange_question",
                "source_date": "2026-08-27T00:00:00Z", "parent_title": "PowerPoint crashes on save",
                "report_title": "PowerPoint crashes on save", "author_id": "u1", "issue_theme": "crash",
                "report_text_excerpt": "PowerPoint crashes on save since the latest Office update.",
                "tier2_full_text": "PowerPoint crashes on save since the latest Office update."}
    windows = t2.build_release_windows([{"product_id": PPT, "update_version": "2608",
                                         "target_build": "20326.20112", "released_on": "2026-08-26"}])
    linked = t2.tier2_row_from_rejection(rejected, windows=windows, captured_at="x")
    unresolved = t2.unresolved_row_from_rejection(rejected, captured_at="x")
    check("A2 the fixture builds a linked AND an unresolved row (the derivation is not vacuous)",
          linked is not None and unresolved is not None)
    if linked is None or unresolved is None:
        return
    lk, uk = set(linked.as_dict()), set(unresolved.as_dict())
    check("A3 every field the linked builder adds over the unresolved one is linked-only",
          (lk - uk) <= t2.LINKED_ONLY_FIELDS, str(sorted((lk - uk) - t2.LINKED_ONLY_FIELDS)))
    check("A4 the unresolved builder's own fields are exactly the unresolved shape",
          uk == set(t2.UNRESOLVED_ROW_FIELDS), str(sorted(uk ^ set(t2.UNRESOLVED_ROW_FIELDS))))
    check("A5 no field is both: stripping never removes an unresolved row's own data",
          not (t2.LINKED_ONLY_FIELDS & t2.UNRESOLVED_ROW_FIELDS))
    check("A6 a linked row passes strip_linkage unchanged",
          t2.strip_linkage(linked.as_dict()) == linked.as_dict())


def section_b() -> None:
    print("B  merge_tier2_rows")
    fresh = fresh_unresolved_1859085()
    check("B0 the fresh re-capture carries no patch key of its own (the inherited key is the bug)",
          "associated_patch_key" not in fresh and fresh["classification"] == "unresolved")
    merged, stats = t2.merge_tier2_rows([copy.deepcopy(HELD_1859085)], [fresh], confirmed_urls=set())
    row = merged[0] if len(merged) == 1 else {}
    check("B1 the 1859085 shape: an unresolved result carries NO patch key",
          row.get("classification") == "unresolved" and "associated_patch_key" not in row, str(row)[:200])
    check("B2 and none of the linked-only fields",
          not (set(row) & t2.LINKED_ONLY_FIELDS), str(sorted(set(row) & t2.LINKED_ONLY_FIELDS)))
    check("B3 it is still one row under the held id, counted as updated",
          len(merged) == 1 and row.get("report_id") == HELD_1859085["report_id"]
          and stats["updated"] == 1 and stats["added"] == 0, str(stats))
    check("B4 the fresh row's own fields win (excerpt, reason, captured_at)",
          row.get("report_excerpt") == TITLE_1859085
          and row.get("strict_exclusion_reason") == "missing_powerpoint_version"
          and row.get("captured_at") == "2026-12-23T16:32:09Z")

    # Controls: the strip touches only non-linked results.
    held = linked_row("r1", KEY_2409)
    again = dict(held, captured_at="y")
    merged, _ = t2.merge_tier2_rows([held], [again], confirmed_urls=set())
    check("B5 control: a linked re-capture over a linked row keeps its key",
          merged[0].get("associated_patch_key") == KEY_2409 and merged[0].get("captured_at") == "y")
    unresolved_held = {k: v for k, v in fresh.items()}
    unresolved_held["report_id"] = "r2"
    promoted = linked_row("r2", KEY_2409)
    merged, _ = t2.merge_tier2_rows([unresolved_held], [promoted], confirmed_urls=set())
    check("B6 control: a held unresolved row re-captured as linked is promoted WITH its key",
          merged[0].get("classification") == "update_linked"
          and merged[0].get("associated_patch_key") == KEY_2409)
    planted = dict(fresh, associated_patch_key=KEY_2409, update_link_signal="explicit_update_attribution")
    merged, _ = t2.merge_tier2_rows([planted], [fresh], confirmed_urls=set())
    check("B7 a held unresolved row that already carries a key is cleaned by the next merge",
          not (set(merged[0]) & t2.LINKED_ONLY_FIELDS))
    merged, stats = t2.merge_tier2_rows([copy.deepcopy(HELD_1859085)], [], confirmed_urls=set())
    check("B8 a held linked row that is not re-captured is kept unchanged",
          merged == [HELD_1859085] and stats["updated"] == 0)


def section_c() -> None:
    print("C  write_tier2 strips, never raises")
    planted = dict(fresh_unresolved_1859085(), associated_patch_key=KEY_2409,
                   associated_target_build="18025.20096", associated_update_version="2409",
                   association_basis="report_date_inside_release_window", issue_summary="export failure",
                   update_link_signal="explicit_update_attribution", update_link_reason="r",
                   update_link_evidence="e")
    linked = linked_row("r1", KEY_2409)
    no_class = {k: v for k, v in linked_row("r3", KEY_2409).items() if k != "classification"}
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / "t2.yml"
        try:
            t2.write_tier2([planted, linked, no_class], target)
            raised = ""
        except Exception as exc:  # noqa: BLE001
            raised = repr(exc)
        check("C1 writing a row that breaks the invariant does not raise", not raised, raised)
        stored = {r["report_id"]: r for r in t2.load_tier2(target)} if not raised else {}
    row = stored.get(planted["report_id"], {})
    check("C2 the planted key is stripped from the unresolved row on write",
          bool(row) and "associated_patch_key" not in row
          and not (set(row) & t2.LINKED_ONLY_FIELDS), str(row)[:200])
    check("C3 and its own fields are written exactly",
          row == fresh_unresolved_1859085(), str(set(row) ^ set(fresh_unresolved_1859085())))
    check("C4 control: a linked row is written with its key and every linkage field",
          stored.get("r1") == linked)
    check("C5 a row with no classification is not linked, so it is written without linkage",
          bool(stored.get("r3")) and not (set(stored["r3"]) & t2.LINKED_ONLY_FIELDS))

    # The promotion tool rewrites a tier file through its own dump_tier_file, not write_tier2.
    import yaml  # noqa: PLC0415

    import promote_update_linked_evidence as promo  # noqa: PLC0415
    dumped = yaml.safe_load(promo.dump_tier_file({"schema_version": 1, "note": "fixture"},
                                                 [planted, linked]))
    by_id = {r.get("report_id"): r for r in dumped.get("reports") or []}
    check("C6 the promotion tool's rewrite strips a planted key too, and keeps a linked row's",
          by_id.get(planted["report_id"]) == fresh_unresolved_1859085() and by_id.get("r1") == linked,
          str(by_id.get(planted["report_id"]))[:200])


def _slice(text: str, start_marker: str, end_marker: str) -> str:
    lines = text.splitlines()
    s = next(i for i, ln in enumerate(lines) if start_marker in ln)
    e = next(i for i, ln in enumerate(lines) if i >= s and end_marker in ln)
    return "\n".join(lines[s:e + 1])


def section_d() -> None:
    print("D  the shipped templates (rendered with the liquid gem)")
    layout = (ROOT / "_layouts" / "aux-update.html").read_text(encoding="utf-8")
    row_inc = (ROOT / "_includes" / "patch-table-row.html").read_text(encoding="utf-8")
    page_tpl = _slice(layout, "assign t2_all = site.data.update_linked_evidence.reports",
                      "assign t2_count = t2_rows | size") + "\nT2COUNT={{ t2_count }}"
    row_tpl = ("{%- assign item = page -%}{%- assign row_build = page.target_build -%}\n"
               + _slice(row_inc, "assign row_tier_build = row_build", "assign row_t2_count = row_t2 | size")
               + "\nROWCOUNT={{ row_t2_count }}")
    bad = dict(fresh_unresolved_1859085(), associated_patch_key=KEY_2409)
    good = linked_row("r1", KEY_2409)
    other = linked_row("r9", "microsoft-powerpoint|2410|18129.20116", version="2410", build="18129.20116")
    acro_key = "adobe-acrobat-pro|25.001.20531|25.001.20531"
    acro = [linked_row(f"a{i}", acro_key, version="25.001.20531", build="25.001.20531",
                       product="adobe-acrobat-pro") for i in range(2)]
    ppt_page = {"product_id": PPT, "update_version": "2409", "target_build": "18025.20096"}
    acro_page = {"product_id": "adobe-acrobat-pro", "update_version": "25.001.20531", "target_build": ""}
    datasets = {
        "defect": {"update_linked_evidence": {"reports": [good, bad, other]}},
        "control": {"update_linked_evidence": {"reports": [good, linked_row("r2", KEY_2409), other]}},
        "acrobat": {"acrobat_update_linked_evidence": {"reports": acro}},
    }
    order, cases = [], []
    includes = str(ROOT / "_includes")
    for kind, tpl in (("page", page_tpl), ("row", row_tpl)):
        for name, data in datasets.items():
            order.append((kind, name))
            cases.append({"template": tpl, "page": acro_page if name == "acrobat" else ppt_page,
                          "site": {"data": data}, "includes": includes})
    tests_dir = str(SCRIPTS / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    try:
        import test_official_notes_known_issue as harness  # noqa: PLC0415
        out = harness.render_many(cases)
        err = "ruby/liquid unavailable" if out is None else ""
    except Exception as exc:  # noqa: BLE001 -- an unusable harness is a failure, reported as one
        out, err = None, repr(exc)
    r = dict(zip(order, out or []))
    if out is None or any(v.startswith("RENDER-ERROR") for v in r.values()):
        why = err or str([v[:200] for v in r.values() if v.startswith("RENDER-ERROR")])
        for n in range(1, 7):
            check(f"D{n} could not render the templates: {why}", False,
                  "install ruby and the liquid gem (CI pins liquid 4.0.4)")
        return

    def count(kind: str, name: str) -> str:
        marker = "T2COUNT=" if kind == "page" else "ROWCOUNT="
        text = r[(kind, name)]
        return text.split(marker, 1)[1].strip() if marker in text else f"<no {marker}>"

    check("D1 patch page: an unresolved row carrying the page's key is not listed",
          count("page", "defect") == "1", count("page", "defect"))
    check("D2 control: two linked rows with the page's key are both listed (not vacuous)",
          count("page", "control") == "2", count("page", "control"))
    check("D3 patch page: Acrobat's linked rows still render",
          count("page", "acrobat") == "2", count("page", "acrobat"))
    check("D4 listing row: the unresolved row is not counted as update-linked",
          count("row", "defect") == "1", count("row", "defect"))
    check("D5 control: the listing counts both linked rows",
          count("row", "control") == "2", count("row", "control"))
    check("D6 listing row: Acrobat's linked rows still count",
          count("row", "acrobat") == "2", count("row", "acrobat"))


def section_e() -> None:
    print("E  the stored data")
    for name, expect_class in (("update_linked_evidence.yml", None),
                               ("acrobat_update_linked_evidence.yml", "update_linked")):
        rows = t2.load_tier2(ROOT / "_data" / name)
        broken = [r.get("report_id") for r in rows if t2.strip_linkage(r) != r]
        check(f"E1 {name}: no non-linked row carries a linked-only field", bool(rows) and not broken,
              str(broken[:5]))
        if expect_class:
            check(f"E2 {name}: every row carries classification update_linked, so the template's "
                  "class filter hides none of them",
                  all(r.get("classification") == expect_class for r in rows), str(len(rows)))
    # The invariant for 1859085, NOT a snapshot of its classification: a later run that gets the
    # question body may legitimately re-link it, and a data commit must not turn this suite red.
    rows = {r.get("report_id"): r for r in t2.load_tier2(ROOT / "_data" / "update_linked_evidence.yml")}
    row = rows.get(HELD_1859085["report_id"])
    if row is None:
        ok = True                       # evicted or promoted out: nothing left to render wrongly
    elif row.get("classification") == "update_linked":
        ok = bool(row.get("associated_patch_key"))
    else:
        ok = not (set(row) & t2.LINKED_ONLY_FIELDS)
    check("E3 report 1859085 is stored either linked WITH a patch key, or not linked with no "
          "linked-only field", ok, str(row)[:200])


def section_f() -> None:
    print("F  no non-demotion rule: the fresh row decides")
    # A fresh row carries no reliable marker that it was built without the report body, so a
    # title-only re-capture is not treated specially: it demotes, and the invariant strips.
    fresh = fresh_unresolved_1859085()
    check("F1 the fresh row has no body/hydration marker to key a non-demotion rule on",
          set(fresh) <= t2.UNRESOLVED_ROW_FIELDS, str(sorted(set(fresh) - t2.UNRESOLVED_ROW_FIELDS)))
    merged, _ = t2.merge_tier2_rows([copy.deepcopy(HELD_1859085)], [fresh], confirmed_urls=set())
    check("F2 a title-only unresolved re-capture demotes the held linked row",
          merged[0].get("classification") == "unresolved")


def main() -> int:
    for section in (section_a, section_b, section_c, section_d, section_e, section_f):
        section()
        print()
    check("Z no socket connect or DNS lookup was attempted", ATTEMPTS[0] == 0, str(ATTEMPTS[0]))
    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    if FAILURES:
        print("Failed: " + ", ".join(FAILURES))
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
