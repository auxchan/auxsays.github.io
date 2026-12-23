"""Three patch-page presentation guarantees of the shipped layout (_layouts/aux-update.html), rendered with the liquid gem.

  [N] The "Official Patch Notes" summary paragraph repeats nothing and hides nothing: most records' summary IS the
      notes' opening with the markdown flattened, and the section printed both. Nothing the notes already say is
      printed again, and every summary sentence the notes do not say (a differing date, a closing sentence) is
      printed. Checked with the suite's own markdown flattening on fixtures and on every Windows, Acrobat, DaVinci,
      OBS, ComfyUI and Teams record of this tree (non-vacuous: counts and branches asserted).
  [F] The notes heading names a short body captured from a feed (under 160 characters, capture status
      captured-from-rss-feed) a feed summary from the official changelog with the full notes at the source link,
      never "vendor release notes captured from the official source". Fixtures plus every Figma and GitHub
      (rss-feed) record of this tree.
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
import html as html_lib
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
_NEW_SUMMARY = re.compile(r"      \{%- comment -%\} The summary is printed only where the notes do not already say it.*?"
                          r"\{% if summary_print != '' %\}<p>\{\{ summary_print \}\}</p>\{% endif %\}", re.S)
# Mutant 1: the line before this change (the summary printed unconditionally).
OLD_SUMMARY = "      {% if summary_text != '' %}<p>{{ summary_text }}</p>{% endif %}"
# Mutant 2: the first fix (an 80-character opening of the summary found in the raw notes suppresses all of it).
PREFIX_SUMMARY = ("      {% assign summary_in_body = false %}{% if official_body_renderable and summary_text != '' %}{% assign "
                  "summary_head = summary_text | split: ' ' | join: ' ' | slice: 0, 80 %}{% assign body_flat = "
                  "official_body_clean | split: ' ' | join: ' ' %}{% if body_flat contains summary_head %}{% assign "
                  "summary_in_body = true %}{% endif %}{% endif %}{% if summary_text != '' and summary_in_body == false "
                  "%}<p>{{ summary_text }}</p>{% endif %}")
NOTES_MUTANT = _NEW_SUMMARY.sub(lambda _m: OLD_SUMMARY, NOTES_TPL)
NOTES_PREFIX_MUTANT = _NEW_SUMMARY.sub(lambda _m: PREFIX_SUMMARY, NOTES_TPL)
# [F] the notes heading: the teaser flag is assigned just before the <details> element, so this slice starts there.
FEED_TPL = ("{% assign src_url_clean = 'x' %}" + BODY_ASSIGNS + "\n" + SUMMARY_ASSIGN + "\n"
            + between(LAYOUT, "{% assign official_body_is_feed_teaser = false %}", "</details>"))
FEED_LABEL = "feed summary from the official changelog; full notes at the source link"
NOTES_LABEL = "vendor release notes captured from the official source"
TECH = between(LAYOUT, "{%- comment -%} The official-source line", "</dd></div>{% endif %}")
TECH_TPL = ("{% assign source_checked_at = page.source_last_checked | default: '' %}{% assign source_checked_label = "
            "source_checked_at | date: \"%b %-d, %Y\" %}" + TECH)
TECH_MUTANT = ("{% assign source_checked_at = page.source_last_checked | default: '' %}{% assign source_checked_label = "
               "source_checked_at | date: \"%b %-d, %Y\" %}{% if source_checked_at != '' %}<div><dt>Official source "
               "checked</dt><dd>{{ source_checked_label }}</dd></div>{% endif %}")


# Jekyll's front-matter boundary: a line that is exactly "---". A naive split("---") cuts inside a value that holds a
# markdown rule ("33.0.1 Hotfix Changes ------"), and the OBS pages were read with no notes body at all.
_FRONT_MATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?$", re.S | re.M)


def md_flat(text: str) -> str:
    """The suite's OWN markdown flattening (not the layout's): link targets dropped, marks removed, whitespace
    collapsed, HTML tags and entities removed."""
    t = re.sub(r"<[^>]+>", " ", html_lib.unescape(text or ""))
    t = re.sub(r"\[([^\]]*)\]\([^)\s]*\)", r"\1", t)
    t = re.sub(r"[\[\]*#`_\->+]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def printed_summary(html: str) -> str:
    """The summary paragraph the notes section printed: the <p> before the notes body, or ""."""
    m = re.search(r"</summary>\s*<p>(.*?)</p>", html or "", re.S)
    return m.group(1) if m else ""


def summary_problems(page: dict, html: str) -> list[str]:
    """[] when the notes section shows nothing of the summary twice and hides nothing of it: a printed summary
    paragraph is never text the notes contain (cut short or not), and every sentence of the summary is in the notes or in the printed
    paragraph (a last fragment cut short, ending in "." or an ellipsis, counts when the notes contain it)."""
    summary = str(page.get("release_summary") or page.get("official_summary") or page.get("description") or "").strip()
    body = md_flat(str(page.get("official_patch_notes_body") or ""))
    para = md_flat(printed_summary(html))
    out = []
    if para and (para in body or para.rstrip(".…").strip() in body):
        out.append("repeat: " + para[:80])
    for sentence in summary.split(". "):
        s = md_flat(sentence).rstrip(".…").strip()
        if s and s not in body and s not in para:
            out.append("hidden: " + s[:80])
    return out


def flat(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or ""))


def head(fm: dict) -> str:
    s = str(fm.get("release_summary") or fm.get("official_summary") or fm.get("description") or "")
    return re.sub(r"\s+", " ", s).strip()[:60]


def records(products: set[str]) -> list[dict]:
    out = []
    for f in sorted((_AUX / "updates").rglob("*.md")):
        text = f.read_text(encoding="utf-8")
        m = _FRONT_MATTER.match(text)
        if not m:
            continue
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            continue
        if fm.get("update_entry") and fm.get("product_id") in products:
            out.append({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in fm.items()})
    return out


def run() -> int:
    inc = str(_AUX / "_includes")
    print("\n[N] the Official Patch Notes summary: nothing of it shown twice, nothing of it hidden")
    check("N0 the slices were found in the shipped layout", all((BODY_ASSIGNS, SUMMARY_ASSIGN, NOTES, TECH))
          and NOTES_MUTANT != NOTES_TPL and NOTES_PREFIX_MUTANT != NOTES_TPL)
    para = "Product 1.2.3 cumulative update, released 2026-11-01 with several improvements to the editor."
    same = {"official_patch_notes_body": para + "\n\n- Fixed a crash.", "release_summary": para}
    distinct = {"official_patch_notes_body": "- Fixed a crash when exporting a very large project file.",
                "release_summary": "Vendor published Product 1.2.4 with export fixes and a new codec option."}
    nobody = {"release_summary": "Vendor published Product 1.2.5 with export fixes and a new codec option."}
    # The notes keep their markdown (setext rule, bullets, links); the summary is the same text flattened and cut.
    markdown = {"official_patch_notes_body": "1.2.6 Hotfix Changes\r\n--------------------\r\n\r\n* Fixed a crash on "
                "startup when logged into a service [Dev] ([#554](https://example.test/pull/554))\r\n* Fixed a "
                "deadlock when logging into the video service [Dev] ([#556](https://example.test/pull/556))",
                "release_summary": "1.2.6 Hotfix Changes -------------------- Fixed a crash on startup when logged "
                "into a service [Dev] (#554) Fixed a deadlock when logging into the."}
    # A summary whose opening (80+ characters) matches the notes but whose date differs from the notes' date.
    dated = {"official_patch_notes_body": "Product Desktop (Windows, Public cloud) client version 26246.1604.5133.838. "
             "Release date 2026-09-28. This is the official version-history entry.",
             "release_summary": "Product Desktop (Windows, Public cloud) client version 26246.1604.5133.838. "
             "Release date 2026-09-24. This is the official version-history entry."}
    # The summary is the notes plus one closing sentence the notes do not carry.
    labelled = {"official_patch_notes_body": "Cumulative update, OS build 26200.100 (KB5000100). Released 2026-08-11.",
                "release_summary": "Cumulative update, OS build 26200.100 (KB5000100). Released 2026-08-11. "
                "Vendor status page (official) for the product."}
    fixtures = [same, distinct, nobody, markdown, dated, labelled]
    families = ("microsoft-windows-11", "adobe-acrobat-pro", "adobe-acrobat-reader", "blackmagic-davinci",
                "obs-studio", "comfyui", "microsoft-teams")
    tree = [r for r in records(set(families)) if head(r) and str(r.get("official_patch_notes_body") or "").strip()]
    pages = fixtures + tree
    cases = [{"template": t, "page": p, "site": SITE, "includes": inc}
             for t in (NOTES_TPL, NOTES_MUTANT, NOTES_PREFIX_MUTANT) for p in pages]
    out = render_many(cases) or ["ruby not found"] * len(cases)
    n = len(pages)
    new, old, prefix = out[:n], out[n:2 * n], out[2 * n:]
    shown = [md_flat(printed_summary(h)) for h in new]
    check("N1 fixtures: a summary that is the notes' opening is not printed (also when the notes keep their markdown "
          "and the summary is cut short); one the notes do not contain, or with no notes, is printed whole; one whose "
          "date differs is printed whole; one that adds a closing sentence prints only that sentence",
          shown[0] == "" and shown[3] == "" and shown[1] == md_flat(distinct["release_summary"])
          and shown[2] == md_flat(nobody["release_summary"]) and "Release date 20260924" in shown[4]
          and shown[5] == md_flat("Vendor status page (official) for the product."),
          shown[:6])
    problems = {p.get("permalink"): summary_problems(p, h) for p, h in zip(pages, new)}
    bad = {k: v for k, v in problems.items() if v}
    by_product: dict[str, int] = {}
    for p in tree:
        by_product[p["product_id"]] = by_product.get(p["product_id"], 0) + 1
    floors = {"microsoft-windows-11": 100, "adobe-acrobat-pro": 150, "blackmagic-davinci": 100, "obs-studio": 15,
              "comfyui": 40, "microsoft-teams": 8}
    check("N2 fixtures and this tree (Windows, Acrobat, DaVinci, OBS, ComfyUI, Teams): no page prints summary text "
          "its notes already contain, and no summary sentence is hidden (each is in the notes or printed); "
          "non-vacuous: every family rendered with its notes body",
          not bad and all(by_product.get(k, 0) >= v for k, v in floors.items()) and "RENDER-ERROR" not in "".join(new),
          (list(bad.items())[:4], by_product))
    kinds = [("none" if not s else "part" if s != md_flat(str(p.get("release_summary") or "")) else "whole")
             for s, p in zip(shown[6:], tree)]
    check("N3 this tree exercises every branch: most pages print no summary, some print only a closing sentence, and "
          "some (a date that differs) print it whole",
          kinds.count("none") >= 300 and kinds.count("part") >= 20 and kinds.count("whole") >= 4,
          {k: kinds.count(k) for k in ("none", "part", "whole")})
    old_bad = sum(1 for p, h in zip(tree, old[6:]) if summary_problems(p, h))
    check("N4 MUTANT (the old unconditional summary line): the fixture and most tree pages repeat the summary",
          bool(summary_problems(same, old[0])) and old_bad >= 300, old_bad)
    pre_md, pre_dated = summary_problems(markdown, prefix[3]), summary_problems(dated, prefix[4])
    pre_bad = [p.get("permalink") for p, h in zip(tree, prefix[6:]) if summary_problems(p, h)]
    check("N5 MUTANT (an 80-character opening suppresses the summary): the markdown notes repeat it and the differing "
          "date is hidden, on the fixtures and on tree pages (OBS, ComfyUI, Teams)",
          any(x.startswith("repeat") for x in pre_md) and any(x.startswith("hidden") for x in pre_dated)
          and any("/obs-studio/" in str(u) for u in pre_bad) and any("/comfyui/" in str(u) for u in pre_bad)
          and any("/microsoft-teams/" in str(u) for u in pre_bad), (pre_md, pre_dated, pre_bad[:6]))

    print("\n[F] a one-line feed teaser is named a feed summary, never the vendor's release notes")
    teaser = "Starting today, you can export frames at a new quality setting."
    long_body = ("We've added a new export quality setting to give you more control over the file size and quality "
                 "of exported frames. It is available in the export panel for every plan, on desktop and in browser.")
    fx = [{"official_patch_notes_body": teaser, "official_patch_notes_capture_status": "captured-from-rss-feed"},
          {"official_patch_notes_body": long_body, "official_patch_notes_capture_status": "captured-from-rss-feed"},
          {"official_patch_notes_body": teaser, "official_patch_notes_capture_status": "captured-from-official-html"},
          {"official_patch_notes_capture_status": "captured-from-rss-feed"}]
    figma = [r for r in records({"figma"}) if str(r.get("official_patch_notes_body") or "").strip()]
    github = [r for r in records({"github"}) if str(r.get("official_patch_notes_body") or "").strip()]
    f_out = render_many([{"template": FEED_TPL, "page": p, "site": SITE, "includes": inc}
                         for p in fx + figma + github]) or ["ruby not found"] * (len(fx) + len(figma) + len(github))

    def heading(h: str) -> str:
        m = re.search(r"<summary>(.*?)</summary>", h or "", re.S)
        return flat(m.group(1)).strip() if m else ""
    heads = [heading(h) for h in f_out]
    check("F0 the teaser slice was found in the shipped layout and renders",
          FEED_TPL.count("official_body_is_feed_teaser") >= 2 and "RENDER-ERROR" not in "".join(f_out), heads[:4])
    check("F1 a short body captured from a feed is headed 'feed summary from the official changelog; full notes at "
          "the source link', not as vendor release notes",
          heads[0].endswith(FEED_LABEL) and NOTES_LABEL not in heads[0], heads[0])
    check("F2 a full-length feed body, and a short body that is not from a feed, keep 'vendor release notes captured "
          "from the official source'; no body still reads 'not captured'",
          heads[1].endswith(NOTES_LABEL) and heads[2].endswith(NOTES_LABEL) and heads[3].endswith("not captured"),
          heads[1:4])
    def teaser_expected(pages: list[dict]) -> list[bool]:
        return [len(str(p["official_patch_notes_body"]).strip()) < 160
                and p.get("official_patch_notes_capture_status") == "captured-from-rss-feed" for p in pages]
    expect = teaser_expected(figma)
    got = [h.endswith(FEED_LABEL) for h in heads[len(fx):len(fx) + len(figma)]]
    check("F3 this tree's Figma pages: exactly the short feed bodies are headed as feed summaries (non-vacuous: "
          "150+ teasers and 30+ full bodies rendered)",
          got == expect and sum(expect) >= 150 and len(expect) - sum(expect) >= 30,
          (sum(expect), len(expect), [p.get("permalink") for p, e, g in zip(figma, expect, got) if e != g][:4]))
    gh_expect = teaser_expected(github)
    gh_got = [h.endswith(FEED_LABEL) for h in heads[len(fx) + len(figma):]]
    # The other rss-feed product: its 550 bodies are all full entries today (none under 160 characters), so the
    # relabel must leave every one of them as it was -- vendor release notes, or "not captured" where the body is
    # not renderable (17 today) -- and a future short body is still held to the same rule as Figma's.
    gh_heads = heads[len(fx) + len(figma):]
    check("F4 this tree's GitHub feed pages: exactly the short feed bodies are headed as feed summaries and every "
          "other page keeps its notes heading (non-vacuous: 500+ feed bodies headed 'vendor release notes')",
          gh_got == gh_expect and len(gh_got) == len(github)
          and all(h.endswith(NOTES_LABEL) or h.endswith("not captured")
                  for h, e in zip(gh_heads, gh_expect) if not e)
          and sum(h.endswith(NOTES_LABEL) for h in gh_heads) >= 500,
          (sum(gh_expect), len(gh_expect),
           [p.get("permalink") for p, e, g in zip(github, gh_expect, gh_got) if e != g][:4]))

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
