"""Vendor action notices on GitHub changelog pages (lib/vendor_action_notice + the patch layout).

WHAT WAS MISSING. GitHub's changelog announces deprecations, retirements, removals, breaking changes and
dated required changes as ordinary entries ("Claude Sonnet 4 deprecated", "GitHub Actions: macOS 14 runner image retirement").
AUXSAYS stores each as an official-only page, and the page said nothing a reader who has to act would
notice. The page now carries a short notice, in our words, linking the vendor's entry.

WHAT IS PINNED HERE.
  [G] the grammar's positive forms: every title shape it was written from is flagged with its kind;
  [N] the negative guards: titles that use the words WITHOUT announcing an action are never flagged
      (undeprecate, "no longer deprecated", "isn't being retired", "will not happen", a retirement
      postponed, cancelled or called off, a limit or banner lifted, "deprecated API now faster", feature
      headlines about deprecations, questions), and words left out on purpose (an undated mandate) stay out;
  [P] the projection: GitHub only, the vendor's own changelog link only, one row per permalink, every
      missing piece fails closed to no row; over the committed corpus the invariants hold (no live count
      is pinned, so a data push cannot turn this suite red);
  [B] the deploy-time builder as a bare script: writes the rows, and on a failure writes an EMPTY
      projection, warns and exits 0;
  [S] the seam: pages.yml builds the projection before `jekyll build`, the file is git-ignored, and no
      verdict, count or evidence module imports the grammar (the notice can never move a verdict);
  [R] the shipped Liquid: with no row (no projection, an unflagged GitHub page, any non-GitHub page even
      with a forged row) the hero renders byte-identical to the layout without the notice block; with a
      row it prints the notice, escaped, with the vendor's link, and nothing else changes. Needs ruby +
      the liquid gem.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_vendor_action_notice.py
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402

from lib import vendor_action_notice as van  # noqa: E402
from lib.production_sources import source_of  # noqa: E402
from patch_collectors.base import load_front_matter_and_body  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print("  PASS  " + label)
    else:
        _FAIL += 1
        print("  FAIL  " + label)
        if detail:
            print("        " + str(detail)[:600])
        _ERRORS.append(label)


LAYOUT_PATH = _AUX / "_layouts" / "aux-update.html"
PAGES_YML = _REPO / ".github" / "workflows" / "pages.yml"
GITIGNORE = _REPO / ".gitignore"

# Frozen: GitHub changelog entry titles (as stored in update_version) the grammar must flag, with the kind.
FLAGGED = [
    ("Upcoming deprecation of GPT-5.2 and GPT-5.2-Codex", van.DEPRECATION),
    ("Upcoming deprecation of selected GitHub Copilot models in mid-November", van.DEPRECATION),
    ("Upcoming deprecation of selected GitHub Copilot models", van.DEPRECATION),
    ("Removal of code_scanning_upload field from rate_limit API endpoint", van.REMOVAL),
    ("Deprecation notice: All-platform CodeQL bundle", van.DEPRECATION),
    ("Deprecation notice: code_scanning_upload field will be removed from rate_limit API endpoint", van.DEPRECATION),
    ("Retiring the Copilot Billing Preview app", van.RETIREMENT),
    ("Deprecating redirect URI fragments for OAuth and GitHub Apps", van.DEPRECATION),
    ("Claude Sonnet 4 deprecated", van.DEPRECATION),
    ("GitHub Copilot models deprecated on October 19, 2026", van.DEPRECATION),
    ("Claude Opus 4.8 (fast) deprecated on November 30, 2026", van.DEPRECATION),
    ("Custom thread subscriptions are being deprecated", van.DEPRECATION),
    ("Email notifications for repository push events have been retired", van.RETIREMENT),
    ("GitHub Models is now retired", van.RETIREMENT),
    ("SHA-1 in HTTPS on GitHub sunset", van.RETIREMENT),
    ("Targeted organization model rules are closing down", van.RETIREMENT),
    ("Selected models in GitHub Copilot deprecated", van.DEPRECATION),
    ("GitHub Actions: macOS 14 runner image retirement", van.RETIREMENT),
    ("Actions for ARM32 Linux & Windows retirement", van.RETIREMENT),
    ("Copilot Student GPT-5.3-Codex removal from model picker", van.REMOVAL),
    ("GitHub Models is no longer available to new customers", van.REMOVAL),
    ("Node 20 is no longer available in GitHub Actions", van.REMOVAL),
    ("Upcoming breaking changes for npm v12", van.BREAKING),
    ("pull_request_target blocked by default December 2", van.REQUIRED),
    ("pull_request_target enforcement begins December 2", van.REQUIRED),
    ("Push protection enforced by default starting January 5, 2027", van.REQUIRED),
    ("Rate limits enforced by default January 5", van.REQUIRED),  # G5 does not refuse a required change
    ("Copilot coding agent deprecated", van.DEPRECATION),  # "agent" is not an n't contraction
    ("  Grok Code Fast 1   deprecated. ", van.DEPRECATION),  # whitespace and one trailing period
]

# Titles that use the words without announcing an action, and words left out on purpose (fail closed).
INVERSE = [
    "Deprecated API now faster",
    "Undeprecate the legacy search API",
    "Legacy search API undeprecated",
    "Un-deprecating the classic projects API",
    "Retirement of the macOS 13 runner image postponed",
    "Retirement of GitHub Classroom cancelled",
    "Deprecation of GPT-4.1 canceled",
    "Upcoming deprecation of Grok Code Fast 1 delayed",
    "Sunset of SHA-1 in HTTPS paused",
    "Deprecation of Node 20 reversed",
    "Deprecation timeline extended for selected models",
    "GitHub Classroom no longer deprecated",
    "Node 20 will not be retired",
    "Copilot models are not being deprecated",
    "Copilot Free isn't being retired",
    "GitHub Classroom isn't deprecated",
    "Copilot Chat in GitHub Mobile wasn't retired",
    "Node 20 aren't being deprecated",
    "Node 20 hasn't been deprecated",
    "Selected models haven't been retired",
    "Node 20 weren\u2019t retired",
    "Deprecation of GPT-4.1 will not happen",
    "Retirement of macOS 14 images no longer planned",
    "Deprecation of SHA-1 is no longer happening",
    "Retirement of X won't happen",
    "Retirement of macOS 14 images called off",
    "Planned deprecation of GitHub Classroom scrapped",
    "Deprecation of Classic Projects reconsidered",
    "Removal of the 100-repository limit for Copilot code review",
    "Removal of rate limits on the GraphQL API",
    "Retiring the deprecation banner for Actions",
    "pull_request_target not blocked by default December 2",
    "pull_request_target won't be blocked by default December 2",
    "pull_request_target blocked by default December 2 postponed",
    "pull_request_target enforcement begins December 2 delayed",
    "pull_request_target no longer blocked by default",
    "pull_request_target blocked by default",
    "Workflow approvals required by default may break builds",
    "Secret scanning blocks Anthropic keys by default",
    "GitHub Actions: Minimum version enforcement timeline for self-hosted runners",
    "Dependabot self-hosted runners will require Docker 23+",
    "GitHub Actions: Upcoming image migrations",
    "Deprecation warnings now shown in Actions logs",
    "Dependabot now flags deprecated packages",
    "Dependabot now supports npm deprecation",
    "Improved API deprecation",
    "Code scanning detects use of deprecated APIs",
    "Retired runner images now listed in the docs",
    "Faster builds after retiring the legacy cache",
    "No breaking changes in npm v12",
    "Is Node 20 deprecated?",
    "Upcoming deprecation of Node 20?",
    "Agentic workflows no longer need a personal access token",
    "Code scanning AI Scan no longer requires CodeQL default setup",
    "Removing friction from code review",
    "Rate limit for code search removed",
    "Secret scanning adds extended metadata for Replicate secrets",
    "Improved detection for withdrawn Dependabot alerts",
    "Bulk migrate branch protections to rulesets for a repository",
    "Enforce GitHub Advanced Security configurations",
    "New GitHub Apps and OAuth apps require expiring user tokens",
    "Deprecated",
    "",
]


def gh_record(title: str, **over) -> dict:
    slug = "".join(c if c.isalnum() else "-" for c in title.lower()).strip("-")[:60] or "x"
    rec = {"update_entry": True, "product_id": "github", "update_version": title,
           "update_source_url": f"https://github.blog/changelog/2026-11-30-{slug}",
           "update_published_at": "2026-11-30T17:00:00Z",
           "permalink": f"/updates/github/github/{slug}/"}
    rec.update(over)
    return rec


# --------------------------------------------------------------------------------------------
def section_g_grammar() -> None:
    print("\n[G] positive forms: every title shape the grammar was written from is flagged, with its kind")
    wrong = [(t, k, van.classify(t)) for t, k in FLAGGED if van.classify(t)[0] != k]
    check(f"G1 all {len(FLAGGED)} frozen action titles are flagged with the right kind", not wrong, repr(wrong[:4]))
    forms = {van.classify(t)[1] for t, _k in FLAGGED}
    check("G2 every positive form P1..P9 is exercised by a frozen title",
          forms == {f for f, _rx in van.POSITIVE}, repr(sorted(forms)))
    check("G3 the kind label is our own words for each kind",
          van.LABELS == {van.DEPRECATION: "a deprecation", van.RETIREMENT: "a retirement",
                         van.REMOVAL: "a removal", van.BREAKING: "a breaking change",
                         van.REQUIRED: "a required change"})
    check("G4 matching is case-insensitive",
          van.classify("UPCOMING DEPRECATION OF GPT-4.1")[0] == van.DEPRECATION
          and van.classify("claude sonnet 4 DEPRECATED")[0] == van.DEPRECATION)
    check("G5 a tail participle followed by anything but a date phrase is not flagged",
          van.classify("Claude Sonnet 4 deprecated models list")[0] == ""
          and van.classify("Claude Sonnet 4 deprecated on November 30, 2026")[0] == van.DEPRECATION
          and van.classify("Copilot models deprecated in mid-October")[0] == van.DEPRECATION)


def section_n_negative() -> None:
    print("\n[N] negative guards: the words without an announced action are never flagged")
    flagged = [(t, van.classify(t)) for t in INVERSE if van.classify(t)[0]]
    check(f"N1 all {len(INVERSE)} inverse probes yield no notice", not flagged, repr(flagged[:5]))
    # Each guard is load-bearing on its own: the probe matches a positive form, and only the guard refuses it.
    guarded = {
        "G1": ["GitHub Classroom no longer deprecated", "Node 20 will not be retired",
               "Copilot models are not being deprecated", "Copilot Free isn't being retired",
               "GitHub Classroom isn't deprecated", "Copilot Chat in GitHub Mobile wasn't retired",
               "Node 20 aren't being deprecated", "Node 20 hasn't been deprecated",
               "Selected models haven't been retired", "Node 20 weren\u2019t retired",
               "Deprecation of GPT-4.1 will not happen", "Retirement of macOS 14 images no longer planned",
               "Deprecation of SHA-1 is no longer happening", "Retirement of X won't happen",
               "pull_request_target not blocked by default December 2",
               "pull_request_target won't be blocked by default December 2"],
        "G2": ["Retirement of the macOS 13 runner image postponed", "Retirement of GitHub Classroom cancelled",
               "Deprecation of GPT-4.1 canceled", "Upcoming deprecation of Grok Code Fast 1 delayed",
               "Sunset of SHA-1 in HTTPS paused", "Deprecation of Node 20 reversed",
               "Retirement of macOS 14 images called off", "Planned deprecation of GitHub Classroom scrapped",
               "Deprecation of Classic Projects reconsidered",
               "Postponed: pull_request_target blocked by default December 2",
               "Delayed: pull_request_target enforcement begins December 2"],
        "G3": ["Upcoming deprecation of Node 20?"],
        "G4": ["Dependabot now supports npm deprecation", "Improved API deprecation"],
        "G5": ["Removal of the 100-repository limit for Copilot code review",
               "Removal of rate limits on the GraphQL API", "Retiring the deprecation banner for Actions"],
    }
    bad = [(gid, t, van.positive(t), van.classify(t)) for gid, ts in guarded.items() for t in ts
           if not (van.positive(t)[0] and van.classify(t) == ("", gid))]
    check("N2 each guarded probe matches a positive form and is refused by exactly its own guard",
          not bad, repr(bad[:4]))
    structural = ["Deprecated API now faster", "Deprecation warnings now shown in Actions logs",
                  "No breaking changes in npm v12", "Is Node 20 deprecated?",
                  "Retired runner images now listed in the docs", "Faster builds after retiring the legacy cache",
                  "Rate limit for code search removed", "Removing friction from code review",
                  "Agentic workflows no longer need a personal access token"]
    check("N3 word-mentions with no announcing structure match no positive form at all",
          all(van.positive(t) == ("", "") for t in structural),
          repr([(t, van.positive(t)) for t in structural if van.positive(t) != ("", "")]))
    out_of_grammar = ["Bulk migrate branch protections to rulesets for a repository",
                      "Enforce GitHub Advanced Security configurations",
                      "pull_request_target blocked by default",
                      "Workflow approvals required by default may break builds",
                      "GitHub Actions: Minimum version enforcement timeline for self-hosted runners",
                      "Dependabot self-hosted runners will require Docker 23+",
                      "GitHub Actions: Upcoming image migrations"]
    check("N4 require / enforce / migrate, and a mandate without a strict date, are not in the grammar "
          "(fail closed)", all(van.positive(t) == ("", "") for t in out_of_grammar),
          repr([(t, van.positive(t)) for t in out_of_grammar if van.positive(t) != ("", "")]))
    check("N5 the undeprecate guard does not depend on word boundaries inside the word",
          van.classify("Legacy search API undeprecated") == ("", "G1"))
    check("N6 G5 (a limit or warning lifted) refuses only the taking-away kinds, never a required change",
          van.guard("Rate limits enforced by default January 5", van.REQUIRED) == ""
          and van.guard("Removal of rate limits on the GraphQL API", van.REMOVAL) == "G5"
          and van.GUARD_KINDS == {"G5": van.TAKING_AWAY} and van.REQUIRED not in van.TAKING_AWAY)


def section_p_projection() -> None:
    print("\n[P] the projection: GitHub only, vendor link only, fail closed")
    rec = gh_record("Claude Sonnet 4 deprecated")
    row = van.notice(rec)
    check("P1 a flagged GitHub record gives the row the page renders",
          row == {"vendor": "GitHub", "kind": van.DEPRECATION, "label": "a deprecation",
                  "title": "Claude Sonnet 4 deprecated", "url": rec["update_source_url"],
                  "announced": "2026-11-30"}, repr(row))
    check("P2 an unflagged GitHub record gives no row", van.notice(gh_record("Copilot CLI now faster")) is None)
    others = [dict(rec, product_id=p) for p in ("obs-studio", "figma", "netlify", "microsoft-windows-11",
                                                  "adobe-acrobat", "", None)]
    check("P3 the same title on any other product gives no row", all(van.notice(r) is None for r in others))
    bad_links = ["http://github.blog/changelog/x", "https://evil.example/changelog/x", "", None,
                 "https://github.blog.evil.example/x", "javascript:alert(1)"]
    check("P4 only an https link on the vendor's own changelog host gives a row",
          all(van.notice(dict(rec, update_source_url=u)) is None for u in bad_links)
          and van.notice(dict(rec, update_source_url="https://blog.github.com/changelog/2019-x")) is not None)
    check("P5 no permalink, or not an update entry: no row",
          van.notice(dict(rec, permalink="")) is None and van.notice(dict(rec, update_entry=False)) is None
          and van.notice(dict(rec, update_entry="true")) is None)
    check("P6 an unparseable publication date keeps the row and states no date",
          van.notice(dict(rec, update_published_at="soon"))["announced"] == ""
          and van.notice(dict(rec, update_published_at=None))["announced"] == "")
    dup = van.project([rec, gh_record("GPT-4.1 deprecated", permalink=rec["permalink"])])
    check("P7 a permalink claimed by two records gets no row", dup["pages"] == {}, repr(dup))
    proj = van.project([rec, gh_record("Copilot CLI now faster"), dict(rec, product_id="obs-studio",
                                                                         permalink="/updates/obs/x/")])
    check("P8 project keys rows by permalink, with schema and rule version",
          list(proj["pages"]) == [rec["permalink"]] and proj["schema_version"] == van.SCHEMA_VERSION
          and proj["rule_version"] == van.RULE_VERSION)
    # Corpus invariants only: they hold for any data, so a data push cannot make this suite red.
    records = []
    for path in sorted((_AUX / "updates" / "generated").glob("*.md")):
        data, _ = load_front_matter_and_body(path)
        if isinstance(data, dict) and data.get("update_entry") is True:
            records.append(data)
    corpus = van.project(records)["pages"]
    by_link = {str(r.get("permalink")): r for r in records}
    bad = [p for p, row in corpus.items()
           if by_link.get(p, {}).get("product_id") != "github" or not van.link_permitted(row["url"])
           or row["kind"] not in van.LABELS or row["title"] != van.normalise(by_link[p].get("update_version"))]
    check("P9 committed corpus: every row is a GitHub record's, with its own title and a vendor link", not bad,
          repr(bad[:3]))
    check("P10 committed corpus: no row for any non-GitHub record",
          all(by_link[p].get("product_id") == "github" for p in corpus))


def _fake_root(td: Path, records: list[dict], extra: dict[str, str] | None = None) -> Path:
    root = td / "auxsays"
    gen = root / "updates" / "generated"
    gen.mkdir(parents=True)
    for i, rec in enumerate(records):
        front = yaml.safe_dump(rec, sort_keys=False, allow_unicode=True)
        (gen / f"2026-11-30-r{i}.md").write_text(f"---\n{front}---\n", encoding="utf-8")
    for name, text in (extra or {}).items():
        (gen / name).write_text(text, encoding="utf-8")
    return root


def section_b_builder() -> None:
    print("\n[B] the deploy-time builder, run as the bare script pages.yml runs")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        root = _fake_root(td, [gh_record("Claude Sonnet 4 deprecated"), gh_record("Copilot CLI now faster"),
                               dict(gh_record("Deprecation of OBS 30 plugin API"), product_id="obs-studio",
                                    permalink="/updates/obs/x/")])
        out = td / "out.yml"
        run = subprocess.run([sys.executable, "auxsays/scripts/build_vendor_action_projection.py",
                              "--root", str(root), "--output", str(out)],
                             cwd=_REPO, capture_output=True, text=True, env=env, timeout=120)
        doc = yaml.safe_load(out.read_text(encoding="utf-8")) if out.exists() else {}
        check("B1 the bare script writes one row: the flagged GitHub page only",
              run.returncode == 0 and list((doc or {}).get("pages") or {}) == ["/updates/github/github/claude-sonnet-4-deprecated/"],
              (run.stdout + run.stderr)[-400:])
        check("B2 the file the script writes is what lib/vendor_action_notice.project computes",
              doc == van.project([gh_record("Claude Sonnet 4 deprecated")]))
        broken = _fake_root(td / "b", [gh_record("Claude Sonnet 4 deprecated")],
                            {"2026-12-01-broken.md": "---\nupdate_entry: [unclosed\n---\n"})
        out2 = td / "out2.yml"
        run2 = subprocess.run([sys.executable, "auxsays/scripts/build_vendor_action_projection.py",
                               "--root", str(broken), "--output", str(out2)],
                              cwd=_REPO, capture_output=True, text=True, env=env, timeout=120)
        doc2 = yaml.safe_load(out2.read_text(encoding="utf-8")) if out2.exists() else {}
        check("B3 a failure writes an EMPTY projection carrying the error, warns naming the file, and exits 0",
              run2.returncode == 0 and (doc2 or {}).get("pages") == {} and (doc2 or {}).get("error")
              and "::warning::" in run2.stdout and "2026-12-01-broken.md" in run2.stdout,
              (run2.stdout + run2.stderr)[-400:])


def _imports(script_rel: str) -> set[str]:
    tree = ast.parse(source_of(script_rel))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
            names.update(f"{node.module}.{a.name}" for a in node.names)
            names.update(a.name for a in node.names)
    return names


def section_s_seam() -> None:
    print("\n[S] the seam: built before jekyll, git-ignored, and out of every verdict and count path")
    steps = (yaml.safe_load(PAGES_YML.read_text(encoding="utf-8"))["jobs"]["build"]["steps"])
    runs = [str(s.get("run") or "").strip() for s in steps]
    names = [str(s.get("name") or "") for s in steps]
    build = next((i for i, r in enumerate(runs) if r.startswith("bundle exec jekyll build")), -1)
    mine = [i for i, r in enumerate(runs) if r == "python auxsays/scripts/build_vendor_action_projection.py"]
    check("S1 pages.yml runs the builder exactly once, before `jekyll build`",
          len(mine) == 1 and 0 <= mine[0] < build, repr((mine, build)))
    check("S2 that step is unconditional and not allowed to be skipped",
          len(mine) == 1 and "if" not in steps[mine[0]] and "continue-on-error" not in steps[mine[0]],
          repr(steps[mine[0]] if mine else None))
    ignored = [ln.strip() for ln in GITIGNORE.read_text(encoding="utf-8").splitlines()]
    check("S3 the generated projection is git-ignored (generated at deploy, never committed)",
          f"auxsays/_data/{van.PROJECTION_NAME}" in ignored)
    check("S4 the projection is not committed in this tree",
          not (_AUX / "_data" / van.PROJECTION_NAME).exists()
          or subprocess.run(["git", "-C", str(_REPO), "ls-files", "--error-unmatch",
                             f"auxsays/_data/{van.PROJECTION_NAME}"], capture_output=True).returncode != 0)
    authorities = ["lib/patch_decision.py", "lib/report_counts.py", "lib/verdict_projection.py",
                   "lib/evidence_overview.py", "lib/live_eligibility.py", "lib/maturity.py",
                   "build_verdict_projection.py", "build_evidence_overview_projection.py",
                   "build_live_eligibility_projection.py", "qa_patch_records.py"]
    # source_of raises when a named module is absent, so this check can never run against nothing.
    leaks = [a for a in authorities if any("vendor_action_notice" in n for n in _imports(a))]
    check("S5 no verdict, count, live or evidence authority imports the grammar", not leaks, repr(leaks))
    layout = LAYOUT_PATH.read_text(encoding="utf-8")
    check("S6 the layout reads the projection in exactly one place, and the notice variable nowhere else",
          layout.count("site.data.vendor_action_notices") == 1 == BLOCK.count("site.data.vendor_action_notices")
          and layout.count("van_row") == BLOCK.count("van_row") > 0,
          repr((layout.count("site.data.vendor_action_notices"), layout.count("van_row"), BLOCK.count("van_row"))))


# --------------------------------------------------------------------------------------------
_RENDER_RB = r"""
require 'liquid'
require 'json'

module Shims
  def relative_url(i) = "/" + i.to_s.sub(%r{\A/}, "")
  def absolute_url(i) = "https://auxsays.test/" + i.to_s.sub(%r{\A/}, "")
end
Liquid::Template.register_filter(Shims)

payload = JSON.parse(File.read(ARGV[0], encoding: "utf-8"))
out = payload["cases"].map do |c|
  begin
    Liquid::Template.parse(c["template"]).render!({ "site" => c["site"], "page" => c["page"] })
  rescue => e
    "RENDER-ERROR #{e.class}: #{e.message}"
  end
end
print JSON.generate(out)
"""

_LAYOUT = LAYOUT_PATH.read_text(encoding="utf-8")
_HERO_START = _LAYOUT.find("      {%- comment -%}\n        VENDOR WARNING (AUX-125)")
_HERO_END = _LAYOUT.find("    </div>\n  </section>\n", _HERO_START) if _HERO_START >= 0 else -1
# The shipped hero tail: the AUX-125 warning, the vendor action notice block, and the close of the hero.
HERO = _LAYOUT[_HERO_START:_HERO_END + len("    </div>\n  </section>\n")] if _HERO_END > 0 else ""
_BLOCK_START = HERO.find("{% comment %}\n        VENDOR ACTION NOTICE")
_BLOCK_END = HERO.find("</aside>{% endif %}", _BLOCK_START) if _BLOCK_START >= 0 else -1
BLOCK = HERO[_BLOCK_START:_BLOCK_END + len("</aside>{% endif %}")] if _BLOCK_END > 0 else ""
# The same tail as it was before the notice existed: the block removed, every other byte kept.
HERO_WITHOUT = HERO.replace(BLOCK, "") if BLOCK else ""


def render_many(cases: list[dict]) -> list[str] | None:
    ruby = shutil.which("ruby")
    if not ruby:
        return None
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "r.rb").write_text(_RENDER_RB, encoding="utf-8")
        (Path(td) / "p.json").write_text(json.dumps({"cases": cases}, default=str), encoding="utf-8")
        out = subprocess.run([ruby, str(Path(td) / "r.rb"), str(Path(td) / "p.json")],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if out.returncode != 0:
        return [f"RENDER-ERROR {out.stderr[-300:]}"] * len(cases)
    return json.loads(out.stdout)


def _site(rows: dict | None) -> dict:
    site = {"title": "AUXSAYS", "data": {}}
    if rows is not None:
        site["data"]["vendor_action_notices"] = {"schema_version": 1, "pages": rows}
    return site


def section_r_render() -> None:
    print("\n[R] the shipped Liquid: byte-identical without a row, the notice with one")
    check("R0 the notice block is sliced from the shipped layout, at column 0, with no stripping tag",
          bool(HERO) and bool(BLOCK) and "\n{% comment %}\n        VENDOR ACTION NOTICE" in HERO
          and "{%-" not in BLOCK and "-%}" not in BLOCK and "include" not in BLOCK.split("{% endcomment %}")[1],
          repr((len(HERO), len(BLOCK))))
    flagged = gh_record("Claude Sonnet 4 deprecated")
    row = van.notice(flagged)
    unflagged = gh_record("Copilot CLI now faster")
    obs_page = {"product_id": "obs-studio", "permalink": "/updates/obs-studio/obs-studio/33-0-2/",
                "official_notes_known_issue": "declared",
                "update_source_url": "https://github.com/obsproject/obs-studio/releases/tag/33.0.2"}
    win_page = {"product_id": "microsoft-windows-11", "permalink": "/updates/microsoft/windows-11/kb1/",
                "update_source_url": "https://support.microsoft.com/x"}
    forged = {obs_page["permalink"]: dict(row), win_page["permalink"]: dict(row)}
    quiet = [
        (flagged, _site(None)),                                  # no projection file at all
        (flagged, _site({})),                                    # projection without this page
        (unflagged, _site({flagged["permalink"]: row})),         # unflagged GitHub page
        (obs_page, _site(forged)),                               # non-GitHub pages, even with a forged row
        (win_page, _site(forged)),
        ({"product_id": "github", "permalink": flagged["permalink"]},
         _site({flagged["permalink"]: dict(row, url="")})),      # a row without a link renders nothing
        ({"product_id": "github", "permalink": flagged["permalink"]},
         _site({flagged["permalink"]: dict(row, title="")})),    # a row without a title renders nothing
    ]
    cases = []
    for page, site in quiet:
        cases.append({"template": HERO, "page": page, "site": site})
        cases.append({"template": HERO_WITHOUT, "page": page, "site": site})
    loud_rows = {flagged["permalink"]: row}
    cases.append({"template": HERO, "page": flagged, "site": _site(loud_rows)})
    cases.append({"template": HERO_WITHOUT, "page": flagged, "site": _site(loud_rows)})
    nasty = dict(row, title='Old <script>alert("x")</script> & API deprecated', announced="")
    cases.append({"template": HERO, "page": flagged, "site": _site({flagged["permalink"]: nasty})})
    out = render_many(cases)
    if out is None:
        for n in ("R1", "R2", "R3", "R4", "R5"):
            check(f"{n} could not render: ruby/liquid unavailable", False,
                  "install ruby and the liquid gem (CI pins liquid 4.0.4)")
        return
    pairs = [(out[2 * i], out[2 * i + 1]) for i in range(len(quiet))]
    errors = [o for o in out if o.startswith("RENDER-ERROR")]
    check("R1 with no row the hero renders byte-identical to the layout without the block "
          "(no projection, unflagged GitHub, OBS and Windows with a forged row, a row with no link or title)",
          not errors and all(a == b for a, b in pairs),
          errors[:1] or next((f"{a[-300:]!r} != {b[-300:]!r}" for a, b in pairs if a != b), ""))
    loud, loud_before = out[2 * len(quiet)], out[2 * len(quiet) + 1]
    expected = ("<p><strong>Vendor action notice.</strong> GitHub's changelog announces a deprecation: "
                '<a href="https://github.blog/changelog/2026-11-30-claude-sonnet-4-deprecated">Claude Sonnet 4 '
                'deprecated ↗</a> (posted Nov 30, 2026). Check whether it affects your setup. Official vendor '
                'context; not a community report and not part of the verdict.</p>')
    check("R2 a flagged GitHub page prints the notice, in our words, with the vendor's link and title",
          expected in loud and 'class="update-evidence-freshness-notice update-vendor-action-notice"' in loud,
          loud[-700:])
    start = loud.find("\n      <aside class=\"update-evidence-freshness-notice update-vendor-action-notice\"")
    stripped = loud[:start] + loud[loud.find("</aside>", start) + len("</aside>"):] if start >= 0 else loud
    check("R3 apart from the notice, the flagged page's hero is byte-identical", stripped == loud_before,
          f"{stripped[-300:]!r} != {loud_before[-300:]!r}")
    nasty_out = out[-1]
    check("R4 the vendor title is escaped, and a row without a date states none",
          "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; API deprecated" in nasty_out
          and "<script>" not in nasty_out and "announces a deprecation:" in nasty_out
          and "(posted" not in nasty_out, nasty_out[-500:])
    check("R5 the notice says it is not a community report and not part of the verdict",
          "not a community report and not part of the verdict" in loud and "report count" not in loud.lower())


def run() -> int:
    section_g_grammar()
    section_n_negative()
    section_p_projection()
    section_b_builder()
    section_s_seam()
    section_r_render()
    print()
    print("=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    for e in _ERRORS:
        print(f"  - {e}")
    print("=" * 78)
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise SystemExit(1)
