"""The Vendor Known Issues card agrees with the explanation block's Release Health line on a Windows 11 page.

A superseded Windows record's own counters (official_active_issue_count ...) froze when it stopped being its servicing
line's newest record, while the explanation block (K7) prints the line's CURRENT roll-up. Side by side, the card said
"No active vendor-known issues captured" while the block named active issues. The card now reads the same roll-up,
carried on the evidence overview row as `vendor_card`, and only when the block printed that very roll-up.

WHAT IS PINNED:
  [U] lib/evidence_overview.vendor_card: the roll-up's counts only when the block printed exactly that roll-up (same
      record, same header); None otherwise, so the card keeps the record's counters (fails closed).
  [R] the shipped layout's card call, rendered with the liquid gem: a page shaped like the five pages that
      contradicted themselves prints the line's active count; with no projection, no row, no vendor_card or a
      partial one, the card renders byte-identical to the card call without the override. One in-suite mutant
      (the override removed) brings the contradiction back.
  [K] this tree: every page whose block prints a Release Health line carries vendor_card with the block's active
      count, the five named pages among them; the block's text is not touched by the card (one check per property).

Needs ruby + the liquid gem (CI has both); without them the template checks FAIL rather than skip.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_vendor_card_line_status.py
"""
from __future__ import annotations

import copy
import re
import sys
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
sys.path.insert(0, str(_SCRIPTS))
sys.path.insert(0, str(_SCRIPTS / "tests"))

from lib import evidence_overview as eo  # noqa: E402
from lib import patch_decision as pd  # noqa: E402
from lib import verdict_projection as vp  # noqa: E402
from lib import verdict_reasons as vr  # noqa: E402
from test_official_notes_known_issue import CARD_CALL, SITE, render_many  # noqa: E402

WIN = pd.WINDOWS
# The five pages whose card said "No active vendor-known issues captured" beside a block naming active issues.
CONTRADICTION_PAGES = ("23H2|22631.7654", "24H2|26100.9725", "25H2|26200.9818", "26H1|28000.3365", "26H2|26300.9818")
OVERRIDE_RE = re.compile(r"\{% if vki_line\.active != nil.*?\{% endif %\}", re.S)
NO_ACTIVE = "No active vendor-known issues captured"

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: object = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"\n        {str(detail)[:700]}" if detail else ""))


def section(title: str) -> None:
    print(f"\n{title}")


def status(**kw):
    base = {"line": "25H2", "branch": "26200", "active": 2, "resolved": 3, "safeguard": 0, "issues": [],
            "origins_complete": True, "checked": "2026-12-02", "url": "https://example.test/rh",
            "record": "/updates/windows-11/25h2/26200-9974/", "header": "2 active known issue(s), 3 resolved, 0 safeguard hold(s)"}
    base.update(kw)
    return base


def expl_with(st, **cites):
    line = {"basis": pd.BASIS_LINE_STATUS, "text": "x", "links": [],
            "cites": dict({"record": st["record"], "header": st["header"], "checked": st["checked"]}, **cites)}
    return {"rule": pd.EXPLAIN_RULE, "slots": [{"label": pd.EXPLAIN_SLOTS[0], "lines": [line]},
                                               {"label": pd.EXPLAIN_SLOTS[1], "lines": [{"text": "Not established."}]},
                                               {"label": pd.EXPLAIN_SLOTS[2], "lines": [{"text": "Not established."}]}]}


def key_of(page):
    return f"{page['product_id']}|{page['update_version']}|{page['target_build']}"


def card(html: str) -> str:
    m = re.search(r"<summary>(.*?)</summary>", html or "", re.S)
    return m.group(1).strip() if m else ""


def run() -> int:
    section("[U] vendor_card reads the roll-up only when the block printed it")
    st = status()
    got = eo.vendor_card(expl_with(st), st)
    check("U1 the block printed this roll-up -> the card carries its active, resolved and safeguard counts and date",
          got == {"active": 2, "resolved": 3, "safeguard": 0, "checked": "2026-12-02"}, got)
    check("U2 FAIL CLOSED: no roll-up for the line -> None (the card keeps the record's counters)",
          eo.vendor_card(expl_with(st), None) is None)
    no_line = expl_with(st)
    no_line["slots"][0]["lines"] = [{"text": "Not established."}]
    check("U3 FAIL CLOSED: the block printed no Release Health line (another version's roll-up, an undecidable span) "
          "-> None", eo.vendor_card(no_line, st) is None)
    check("U4 FAIL CLOSED: the block cites another record or another header than this roll-up -> None",
          eo.vendor_card(expl_with(st, record="/updates/windows-11/25h2/26200-9818/"), st) is None
          and eo.vendor_card(expl_with(st, header="1 active known issue(s), 3 resolved, 0 safeguard hold(s)"),
                             st) is None)

    section("[K] this tree")
    records, groups = vp.load_inputs(_AUX)
    reasons, lifecycle, _problems = vp.load_fact_files(_AUX)
    verdict, _ = vp.project(records, groups, reasons, lifecycle)
    proj = eo.project(records, groups, verdict["pages"], reasons, eo.load_reviewed(_AUX / "_data" / eo.REVIEWED_NAME),
                      eo.split_products_from(_AUX), lifecycle=lifecycle)["pages"]
    by_key = {vp.page_key(r): r for r in records}
    block = {}
    for k, row in proj.items():
        for slot in (row.get("explanation") or {}).get("slots") or []:
            for ln in slot["lines"]:
                m = re.search(r"lists (no|\d+) active", ln.get("text", ""))
                if ln.get("basis") == pd.BASIS_LINE_STATUS and m:
                    block[k] = 0 if m.group(1) == "no" else int(m.group(1))
    off = [k for k, n in block.items() if (proj[k].get("vendor_card") or {}).get("active") != n]
    stray = [k for k, row in proj.items() if "vendor_card" in row and k not in block]
    check("K1 every page whose block prints a Release Health line carries vendor_card with the block's active count, "
          "and no other page carries one", block and not off and not stray, (len(block), off[:5], stray[:5]))
    keys = [f"{WIN}|{p}" for p in CONTRADICTION_PAGES]
    check("K2 the five pages that contradicted themselves carry vendor_card with the block's active count",
          all(k in block and proj[k].get("vendor_card", {}).get("active") == block[k] for k in keys),
          [(k, block.get(k), proj.get(k, {}).get("vendor_card")) for k in keys])
    regress = {k: (r.get("explanation"), r.get("vendor_card")) for k, r in proj.items() if "vendor_card" in r}
    bare = [k for k, (ex, vc) in regress.items()
            if eo.vendor_card(ex, {**vc, "record": "", "header": ""}) is not None]
    check("K3 on every carrying page, a roll-up other than the one the block cites (another record and header) "
          "yields no card", regress and not bare, bare[:5])

    section("[R] the shipped card call, rendered")
    check("R0 the layout's card call carries the override, after the record's counters and before the include",
          bool(OVERRIDE_RE.search(CARD_CALL))
          and CARD_CALL.find("{% if vki_line.active") > CARD_CALL.find("assign vki_has_data = false")
          and CARD_CALL.find("{% if vki_line.active") < CARD_CALL.find("{% include aux-vendor-known-issues.html"))
    plain_call = OVERRIDE_RE.sub("", CARD_CALL)
    pages = []
    for k in keys:
        rec = by_key.get(k) or {}
        pages.append({f: rec.get(f) for f in ("product_id", "update_version", "target_build",
                                              "official_known_issues_present", "official_active_issue_count",
                                              "official_resolved_issue_count", "official_safeguard_hold_count",
                                              "update_source_url", "official_source_type")})
    site = copy.deepcopy(SITE)
    site["data"]["evidence_overview_projection"] = {"pages": {k: proj[k] for k in keys if k in proj}}
    fixture = {"product_id": WIN, "update_version": "25H2", "target_build": "26200.9818",
               "official_known_issues_present": True, "official_active_issue_count": 0,
               "official_resolved_issue_count": 4, "official_safeguard_hold_count": 0,
               "update_source_url": "https://example.test/release-health"}
    fk = key_of(fixture)
    sites = {
        "row": {**SITE, "data": {**SITE["data"], "evidence_overview_projection": {"pages": {fk: {
            "url": "/x/", "vendor_card": {"active": 2, "resolved": 3, "safeguard": 1, "checked": "2026-12-02"}}}}}},
        "none": SITE,
        "norow": {**SITE, "data": {**SITE["data"], "evidence_overview_projection": {"pages": {}}}},
        "nocard": {**SITE, "data": {**SITE["data"], "evidence_overview_projection": {"pages": {fk: {"url": "/x/"}}}}},
        "partial": {**SITE, "data": {**SITE["data"], "evidence_overview_projection": {"pages": {fk: {
            "url": "/x/", "vendor_card": {"active": 2}}}}}},
    }
    cases = [{"template": CARD_CALL, "page": p, "site": site, "includes": str(_AUX / "_includes")} for p in pages]
    cases += [{"template": plain_call, "page": p, "site": site, "includes": str(_AUX / "_includes")} for p in pages]
    names = list(sites)
    cases += [{"template": CARD_CALL, "page": fixture, "site": sites[n], "includes": str(_AUX / "_includes")}
              for n in names]
    cases += [{"template": plain_call, "page": fixture, "site": SITE, "includes": str(_AUX / "_includes")}]
    out = render_many(cases)
    if out is None:
        check("R1 ruby + liquid available to render the shipped card", False, "ruby not found")
        out = [""] * len(cases)
    n = len(pages)
    real, mutant = out[:n], out[n:2 * n]
    fx = dict(zip(names, out[2 * n:2 * n + len(names)]))
    plain = out[-1]
    want = [f"Vendor Known Issues — {block.get(k)} active vendor-known issue{'s' if block.get(k) != 1 else ''}"
            for k in keys]
    check("R1 the five pages' card states the block's active count and never 'No active vendor-known issues'",
          all(card(h) == w and NO_ACTIVE not in h for h, w in zip(real, want)), [card(h) for h in real])
    check("R2 MUTANT (the override removed from the card call): the same five pages say 'No active vendor-known "
          "issues captured' -- the contradiction this suite exists to stop",
          all(NO_ACTIVE in h for h in mutant), [card(h) for h in mutant])
    check("R3 a vendor_card row replaces all three counts (active, resolved, safeguard) and opens the card",
          "2 active vendor-known issues, 1 safeguard hold" in card(fx["row"]) and "3 resolved" in fx["row"]
          and " open " in fx["row"].split(">", 1)[0] + " ", card(fx["row"]))
    same = {n2: fx[n2] == plain for n2 in ("none", "norow", "nocard", "partial")}
    check("R4 FAIL CLOSED: no projection, no row, no vendor_card or a partial one -> the card renders byte-identical "
          "to the card call without the override (the record's own counters and wording)",
          all(same.values()) and NO_ACTIVE in plain, same)

    print()
    print("=" * 96)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed:")
        for e in _ERRORS:
            print(f"  - {e}")
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise SystemExit(2) from None
