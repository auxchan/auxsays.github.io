"""Two patch-page presentation guarantees of the shipped layout (_layouts/aux-update.html), rendered with the liquid gem.

  [N] The "Official Patch Notes" summary paragraph is not printed a second time: most records' summary IS the first
      paragraph of the stored notes, and the section printed both. The summary is printed only when the rendered
      notes do not already contain its opening; a summary the notes do not contain is still printed. Checked on
      fixtures and on every Windows, Acrobat, DaVinci and OBS record of this tree (non-vacuous: counts asserted).
  [S] The Technical Details official-source line reads the same status authority as the product page
      (site.data.monitoring_state): "Official source checked" only when that status is healthy; otherwise the
      status label with the date as the last collection attempt, so a source that refuses checks never reads as
      successfully checked. No row -> status unknown (fails closed).
Each has an in-suite mutant (the old line restored) that the checks kill.

Needs ruby + the liquid gem (CI has both); without them the checks FAIL rather than skip.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_patch_page_notes_and_source_status.py
"""
from __future__ import annotations

import copy
import re
import sys
import traceback
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
sys.path.insert(0, str(_AUX / "scripts" / "tests"))

from test_official_notes_known_issue import SITE, render_many  # noqa: E402

LAYOUT = (_AUX / "_layouts" / "aux-update.html").read_text(encoding="utf-8")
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


def between(text: str, start: str, end: str, *, include_end: bool = True) -> str:
    i = text.find(start)
    j = text.find(end, i)
    return text[i:j + (len(end) if include_end else 0)] if i >= 0 and j >= 0 else ""


BODY_ASSIGNS = between(LAYOUT, "{% assign official_body_clean =", "{% assign official_body_missing_renderable = true %}{% endif %}")
SUMMARY_ASSIGN = next((ln for ln in LAYOUT.splitlines() if ln.startswith("{% assign summary_text =")), "")
NOTES = between(LAYOUT, '<details id="official-patch-notes"', "</details>")
NOTES_TPL = "{% assign src_url_clean = 'x' %}" + BODY_ASSIGNS + "\n" + SUMMARY_ASSIGN + "\n" + NOTES
OLD_SUMMARY = "      {% if summary_text != '' %}<p>{{ summary_text }}</p>{% endif %}"
NOTES_MUTANT = re.sub(r"      \{%- comment -%\} The summary is printed only.*?\{% if summary_text != '' and summary_in_body == "
                      r"false %\}<p>\{\{ summary_text \}\}</p>\{% endif %\}", lambda _m: OLD_SUMMARY, NOTES_TPL, flags=re.S)
TECH = between(LAYOUT, "{%- comment -%} The official-source line", "</dd></div>{% endif %}")
TECH_TPL = ("{% assign source_checked_at = page.source_last_checked | default: '' %}{% assign source_checked_label = "
            "source_checked_at | date: \"%b %-d, %Y\" %}" + TECH)
TECH_MUTANT = ("{% assign source_checked_at = page.source_last_checked | default: '' %}{% assign source_checked_label = "
               "source_checked_at | date: \"%b %-d, %Y\" %}{% if source_checked_at != '' %}<div><dt>Official source "
               "checked</dt><dd>{{ source_checked_label }}</dd></div>{% endif %}")


def flat(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or ""))


def head(fm: dict) -> str:
    s = str(fm.get("release_summary") or fm.get("official_summary") or fm.get("description") or "")
    return re.sub(r"\s+", " ", s).strip()[:60]


def records(products: set[str]) -> list[dict]:
    out = []
    for f in sorted((_AUX / "updates").rglob("*.md")):
        text = f.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue
        try:
            fm = yaml.safe_load(text.split("---", 2)[1]) or {}
        except yaml.YAMLError:
            continue
        if fm.get("update_entry") and fm.get("product_id") in products:
            out.append({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in fm.items()})
    return out


def run() -> int:
    inc = str(_AUX / "_includes")
    print("\n[N] the Official Patch Notes summary is printed once")
    check("N0 the slices were found in the shipped layout", all((BODY_ASSIGNS, SUMMARY_ASSIGN, NOTES, TECH))
          and NOTES_MUTANT != NOTES_TPL)
    para = "Product 1.2.3 cumulative update, released 2026-11-01 with several improvements to the editor."
    same = {"official_patch_notes_body": para + "\n\n- Fixed a crash.", "release_summary": para}
    distinct = {"official_patch_notes_body": "- Fixed a crash when exporting a very large project file.",
                "release_summary": "Vendor published Product 1.2.4 with export fixes and a new codec option."}
    nobody = {"release_summary": "Vendor published Product 1.2.5 with export fixes and a new codec option."}
    tree = records({"microsoft-windows-11", "adobe-acrobat-pro", "adobe-acrobat-reader", "blackmagic-davinci",
                    "obs-studio"})
    tree = [r for r in tree if head(r) and str(r.get("official_patch_notes_body") or "").strip()]
    fixtures = [same, distinct, nobody]
    cases = [{"template": t, "page": p, "site": SITE, "includes": inc}
             for t in (NOTES_TPL, NOTES_MUTANT) for p in fixtures + tree]
    out = render_many(cases) or ["ruby not found"] * len(cases)
    n = len(fixtures) + len(tree)
    new, old = out[:n], out[n:]
    pages = fixtures + tree
    counts = [flat(h).count(head(p)) for h, p in zip(new, pages)]
    check("N1 a summary that is the notes' first paragraph is printed once; one the notes do not contain is still "
          "printed; with no notes body the summary is printed",
          counts[:3] == [1, 1, 1], counts[:3])
    by_product: dict[str, int] = {}
    for p in tree:
        by_product[p["product_id"]] = by_product.get(p["product_id"], 0) + 1
    twice = [p.get("permalink") for p, c in zip(tree, counts[3:]) if c > 1]
    check("N2 this tree: no Windows, Acrobat, DaVinci or OBS page prints its summary twice in the notes section "
          "(non-vacuous: at least 50 Windows, 100 Acrobat and 50 DaVinci pages rendered)",
          not twice and by_product.get("microsoft-windows-11", 0) >= 50 and by_product.get("adobe-acrobat-pro", 0)
          >= 100 and by_product.get("blackmagic-davinci", 0) >= 50, (twice[:5], by_product))
    old_twice = sum(1 for h, p in zip(old[3:], tree) if flat(h).count(head(p)) > 1)
    check("N3 MUTANT (the old unconditional summary line): the fixture and most tree pages print it twice",
          flat(old[0]).count(head(same)) == 2 and old_twice >= 100, old_twice)

    print("\n[S] the official-source line reads the product page's status authority")
    page = {"product_id": "adobe-premiere-pro", "source_last_checked": "2026-12-08T10:00:00Z"}

    def site(state, label, success=""):
        s = copy.deepcopy(SITE)
        s["data"]["monitoring_state"] = [{"product_id": "adobe-premiere-pro", "state": state, "label": label,
                                          "last_success": success}]
        return s
    sites = [site("blocked", "Official source is refusing automated checks", "2026-09-08T00:00:00Z"),
             site("healthy", "Official updates monitored", "2026-12-08T10:00:00Z"), SITE]
    cases = [{"template": TECH_TPL, "page": page, "site": s, "includes": inc} for s in sites]
    cases.append({"template": TECH_MUTANT, "page": page, "site": sites[0], "includes": inc})
    out = [flat(h).strip() for h in (render_many(cases) or ["ruby not found"] * len(cases))]
    check("S1 a source the status authority calls blocked never reads 'Official source checked': the line names "
          "the refusal, the date is the last collection attempt, and the last successful check is stated",
          "Official source checked" not in out[0] and out[0] == (
              "Official source status Official source is refusing automated checks (last collection attempt Dec 8, "
              "2026; last successful check Sep 8, 2026)"), out[0])
    check("S2 a healthy source keeps 'Official source checked <date>'; no status row reads as status unknown "
          "(fails closed), never as checked",
          out[1] == "Official source checked Dec 8, 2026" and "Official update monitoring status unknown" in out[2]
          and "Official source checked" not in out[2], out[1:3])
    check("S3 MUTANT (the old line): the blocked source reads 'Official source checked Dec 8, 2026' again",
          out[3] == "Official source checked Dec 8, 2026", out[3])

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
