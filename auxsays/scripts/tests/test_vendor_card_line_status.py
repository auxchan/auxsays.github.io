"""The Vendor Known Issues card agrees with the explanation block's Release Health line on a Windows 11 page.

A superseded Windows record's own counters (official_active_issue_count ...) froze when it stopped being its servicing
line's newest record, while the explanation block (K7) prints the line's CURRENT roll-up. Side by side, the card said
"No active vendor-known issues captured" while the block named active issues. The card now reads the same roll-up,
carried on the evidence overview row as `vendor_card`, and only when the block printed that very roll-up.

WHAT IS PINNED:
  [U] lib/evidence_overview.vendor_card: only when the block printed exactly that roll-up (same record, same header),
      the counts of the roll-up's issues that APPLY TO THIS BUILD (patch_decision.known_issue_applicability: an issue
      of a later build or one resolved by this build is never counted; one dated by the sibling branch's build is
      placed by its revision; one that cannot be placed on the line is undetermined); None otherwise.
  [R] the shipped layout's card call, rendered with the liquid gem: every page of this tree that would contradict
      itself (below) prints the line's active count; with no projection, no row, no vendor_card or a partial one,
      the card renders byte-identical to the card call without the override, and on a Windows page that states no
      count from the record's frozen counters (fails closed); another product keeps its record counters. One
      in-suite mutant (the override removed) brings the contradiction back.
  [K] this tree: every page whose block prints a Release Health line carries vendor_card with the block's active
      count; every page that would contradict itself carries it; the block's text is not touched by the card (one
      check per property). The block's count is read from its one sentence about THIS build ("... lists N active
      known issues that began at or before this build"), never from a remedy line's caution, which counts the issues
      at or before the build of the fixing update named there.

A page "would contradict itself" when its block prints its servicing line's Release Health count and its record's
own (frozen) active counter states another number. The set is read from the tree the suite runs on, never a list of
page names: when the suite was written it was five pages (23H2 22631.7654, 24H2 26100.9725, 25H2 26200.9818, 26H1
28000.3365, 26H2 26300.9818), and on 2026-12-08 Microsoft marked the 23H2 issue resolved by a KB with no 23H2 build
on record yet, so 22631.7654 rightly stopped printing a Release Health line (the span is undecidable: fail closed)
and stopped being one of them. The render checks always add one page of the original shape built here, so they
never pass on an empty set whatever the tree holds.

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


def own_active(rec) -> int:
    """The record's own active counter, as the card reads it without the override (absent or unreadable -> 0)."""
    try:
        return int(rec.get("official_active_issue_count") or 0)
    except (TypeError, ValueError):
        return 0


NO_ACTIVE_BUILD = "No active vendor-known issue applies to this build in the official source."
NO_DATA = "No vendor-known issue data captured for this patch."


def summary_for(active: int, safeguard: int, build: bool = False, undetermined: int = 0) -> str:
    """The card summary the shipped include prints for these counts (a page with Release Health data); `build` when
    the counts are the build-scoped vendor_card's. With no active issue and an undetermined one, a build-scoped card
    says none is ESTABLISHED (never that none applies)."""
    if active <= 0 and safeguard <= 0 and build and undetermined > 0:
        return (f"Vendor Known Issues — No active vendor-known issue is established for this build; {undetermined} "
                "listed for this version with applicability not established.")
    if active <= 0 and safeguard <= 0:
        return f"Vendor Known Issues — {NO_ACTIVE_BUILD}" if build else             f"Vendor Known Issues — {NO_ACTIVE} from the official source."
    parts = []
    if active > 0:
        parts.append(f"{active} active vendor-known issue{'' if active == 1 else 's'}")
    if safeguard > 0:
        parts.append(f"{safeguard} safeguard hold{'' if safeguard == 1 else 's'}")
    return "Vendor Known Issues — " + ", ".join(parts)


def run() -> int:
    section("[U] vendor_card reads the roll-up only when the block printed it")
    def issue(state, build, kb, resolved_by="", resolved_build="", safeguard=False):
        return {"state": state, "build": build, "kb": kb, "resolved_by": resolved_by,
                "resolved_build": resolved_build, "safeguard": safeguard, "statement": "x"}
    st = status(active=4, resolved=3, safeguard=1, issues=[
        issue("active", "26200.100", "KB5000100", safeguard=True),     # began before this build: applies
        issue("active", "26200.900", "KB5000900"),                     # began AFTER this build: never counted
        issue("active", "26100.400", "KB5000400"),                     # sibling branch, began before: applies
        issue("active", "22631.400", "KB5000401"),                     # cannot be placed on this line: undetermined
        issue("resolved", "26200.200", "KB5000200", "KB5000600", "26200.600"),  # spans this build: resolved, counted
        issue("resolved", "26200.150", "KB5000150", "KB5000300", "26200.300"),  # resolved before this build
        issue("resolved", "26200.120", "KB5000120")])                  # resolving build unknown: undetermined
    page = {"product_id": WIN, "update_version": "25H2", "target_build": "26200.500"}
    got = eo.vendor_card(expl_with(st), st, page)
    check("U1 the block printed this roll-up -> the card carries the counts of the issues that apply to THIS build "
          "(an issue that began later or was resolved before it is never counted; one dated by the sibling branch's "
          "build is placed by its revision; one on a branch that cannot be placed, or whose resolving build is "
          "unknown, is 'undetermined', never active and never dropped) and the date; this page is not the record "
          "that carries the roll-up (line_newest false), the roll-up's own record is",
          got == {"active": 2, "resolved": 1, "safeguard": 1, "undetermined": 2, "checked": "2026-12-02",
                  "scope": "build", "line_newest": False}
          and eo.vendor_card(expl_with(st), st, dict(page, permalink=st["record"]))["line_newest"] is True, got)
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
    # The block's count for THIS build is the one sentence that says so (EXPLAIN_LINE_APPLIES). Other Release Health
    # lines also say "lists N active": a "What you can do" line's caution counts the issues at or before the build of
    # the FIXING update, a later build than this page's, and must never be read as this page's count.
    applies_re = re.compile(r"lists (no|\d+) active known issues? that began at or before this build[.:]")
    assert "lists {issues} that began at or before this build." in pd.EXPLAIN_LINE_APPLIES, pd.EXPLAIN_LINE_APPLIES
    block, found = {}, {}
    for k, row in proj.items():
        for slot in (row.get("explanation") or {}).get("slots") or []:
            for ln in slot["lines"]:
                m = applies_re.search(ln.get("text", ""))
                if ln.get("basis") == pd.BASIS_LINE_STATUS and m:
                    found.setdefault(k, []).append(0 if m.group(1) == "no" else int(m.group(1)))
    block = {k: ns[0] for k, ns in found.items()}
    twice = [k for k, ns in found.items() if len(ns) != 1]
    off = [k for k, n in block.items() if (proj[k].get("vendor_card") or {}).get("active") != n]
    stray = [k for k, row in proj.items() if "vendor_card" in row and k not in block]
    check("K1 every page whose block prints a Release Health line for this build (exactly one) carries vendor_card "
          "with the block's active count, and no other page carries one",
          block and not twice and not off and not stray, (len(block), twice[:5], off[:5], stray[:5]))
    # The pages that would contradict themselves: the block prints the line's count, the record's own counter
    # states another one. Read from this tree (see the module docstring), never named.
    keys = sorted(k for k in block if k in by_key and own_active(by_key[k]) != block[k])
    print(f"        (pages on this tree that would contradict themselves: {len(keys)})")
    check("K2 every page that would contradict itself (the block's count differs from its record's own counter) "
          "carries vendor_card with the block's active count",
          all(proj[k].get("vendor_card", {}).get("active") == block[k] for k in keys),
          [(k, block.get(k), own_active(by_key[k]), proj.get(k, {}).get("vendor_card")) for k in keys
           if proj[k].get("vendor_card", {}).get("active") != block[k]][:5])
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
    fixture = {"product_id": WIN, "update_version": "25H2", "target_build": "26200.9818",
               "official_known_issues_present": True, "official_active_issue_count": 0,
               "official_resolved_issue_count": 4, "official_safeguard_hold_count": 0,
               "update_source_url": "https://example.test/release-health"}
    fk = key_of(fixture)
    pages = []
    for k in keys:
        rec = by_key.get(k) or {}
        pages.append({f: rec.get(f) for f in ("product_id", "update_version", "target_build",
                                              "official_known_issues_present", "official_active_issue_count",
                                              "official_resolved_issue_count", "official_safeguard_hold_count",
                                              "update_source_url", "official_source_type")})
    rows = {k: proj[k] for k in keys if k in proj}
    page_keys = list(keys)
    # Always one page of the original shape too (its record has Release Health data and says no active issue, its
    # line's roll-up says two; a build no real record has), so R1 and R2 never pass on an empty set and the exact
    # 'No active vendor-known issues captured' contradiction is pinned whatever this tree holds.
    synth = dict(fixture, target_build="26200.1")
    pages.append(synth)
    page_keys.append(key_of(synth))
    rows[key_of(synth)] = {"url": "/x/", "vendor_card": {"active": 2, "resolved": 3, "safeguard": 0,
                                                         "checked": "2026-12-02"}}
    site = copy.deepcopy(SITE)
    site["data"]["evidence_overview_projection"] = {"pages": rows}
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
    other = dict(fixture, product_id="other-product")
    cases += [{"template": CARD_CALL, "page": other, "site": SITE, "includes": str(_AUX / "_includes")}]
    out = render_many(cases)
    if out is None:
        check("R1 ruby + liquid available to render the shipped card", False, "ruby not found")
        out = [""] * len(cases)
    n = len(pages)
    real, mutant = out[:n], out[n:2 * n]
    fx = dict(zip(names, out[2 * n:2 * n + len(names)]))
    plain, other_card = out[-2], out[-1]
    # Each page's card must state the active count its block printed (the synthetic page's line says two), with
    # the safeguard count of the same roll-up.
    counts = [block[k] if k in block else 2 for k in page_keys]
    want = [summary_for(n, int(((rows.get(k) or {}).get("vendor_card") or {}).get("safeguard", 0)),
                        ((rows.get(k) or {}).get("vendor_card") or {}).get("scope") == "build",
                        int(((rows.get(k) or {}).get("vendor_card") or {}).get("undetermined") or 0))
            for k, n in zip(page_keys, counts)]
    check("R1 the card of every page that would contradict itself states the block's active count, and never 'No "
          "active vendor-known issues' beside a block that names active issues",
          bool(real) and all(card(h) == w and not (n > 0 and NO_ACTIVE in h)
                             for h, w, n in zip(real, want, counts)),
          [(k, card(h), w) for k, h, w in zip(page_keys, real, want) if card(h) != w][:5])
    # Without the override each card falls back to its record's own counter, which by construction differs; where
    # that counter is zero and the block names active issues, the card states no active issue beside them ('No
    # active vendor-known issues captured', or 'No vendor-known issue data' on a record older than the roll-up).
    silent = [own_active(p) == 0 and n > 0 for p, n in zip(pages, counts)]
    names_count = re.compile(r"\d+ active vendor-known issue")
    check("R2 MUTANT (the override removed from the card call): every one of those pages states another count than "
          "the block, and those whose record says none state no active issue beside a block that names some -- "
          "the contradiction this suite exists to stop",
          bool(mutant) and all(card(h) != w and (not s or not names_count.search(card(h)))
                               for h, w, s in zip(mutant, want, silent))
          and any(NO_ACTIVE in card(h) for h, s in zip(mutant, silent) if s),
          [(k, card(h), w) for k, h, w, s in zip(page_keys, mutant, want, silent)
           if card(h) == w or (s and names_count.search(card(h)))][:5])
    check("R3 a vendor_card row replaces all three counts (active, resolved, safeguard) and opens the card",
          "2 active vendor-known issues, 1 safeguard hold" in card(fx["row"]) and "3 resolved" in fx["row"]
          and " open " in fx["row"].split(">", 1)[0] + " ", card(fx["row"]))
    same = {n2: fx[n2] == plain for n2 in ("none", "norow", "nocard", "partial")}
    check("R4 FAIL CLOSED: no projection, no row, no vendor_card or a partial one -> the card renders byte-identical "
          "to the card call without the override; on a Windows page that states no count from the record's frozen "
          "counters (they describe the whole version, not this build), while another product keeps its record's "
          "own counters and wording",
          all(same.values()) and NO_DATA in card(plain) and "4 resolved" not in plain
          and NO_ACTIVE in card(other_card) and "4 resolved" in other_card, (same, card(plain), card(other_card)))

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
