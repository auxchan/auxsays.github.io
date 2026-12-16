#!/usr/bin/env python3
"""A page whose counted reports are all forum posts reads "Forum reports", not "Verified reports".

WHY IT EXISTS. The forum policy (lib/forum_policy.py) says forum reports alone never raise a verdict or an
evidence-maturity claim; that takes the site's own users, a GitHub report or the vendor. The verdict and
the live claim already followed it, but the pilot rung still printed "Verified reports" on pages backed
by forum posts alone. The owner's decisions of 2026-12-16: those pages say "Forum reports", and so does a
page backed only by posts on any other community forum (Reddit, the OBS, NVIDIA and Blackmagic Design forums,
Creative COW, Stack Exchange); a page with at least one confirmed source keeps "Verified reports".

HOW IT IS BUILT. Nothing stored changes. The deploy-time projection that already certifies live claims
(build_live_eligibility_projection.py -> _data/live_eligibility.yml) also lists `forum_only_urls`, decided
by `live_eligibility.forum_only_urls`, which applies `forum_policy.label_forum_only` to the population live
eligibility judges. That predicate is a LABEL only: verdict limits and live eligibility still read
`forum_policy.forum_only` (the three forums), so the label list is a superset of what they refuse.
`_includes/maturity-state.html` (feeds, homepage, My Patch Stack) swaps the words at the pilot rung only, and `_includes/patch-evidence-state.html` (patch page, homepage signal rows) follows
the contract's `maturity_forum_only`.

MISSING DATA. With the projection absent, malformed, or carrying no forum list, every page keeps
"Verified reports": the words it carried before the forum rule. The other choice would print "Forum
reports" on pages backed by GitHub reports or the vendor, which is false; the absent case is a local
render or a failed projection step, and the step warns when it writes an empty list.

WHAT IS PINNED HERE.
  [F] the list: forum-only -> listed; Reddit or another community forum alone, or mixed with the three
      forums, in either spelling -> listed; one GitHub, vendor or own-user row, or a row of a type the
      label does not know -> not listed; no counted rows, no permalink or an unkeyable record -> not
      listed; a row with no source type is classified by its link (a Reddit link with no type is NOT a
      community row); the list is a superset of the set live eligibility refuses for
      `forum_only_reports`, larger by exactly the community-forum pages, which live eligibility does NOT
      refuse; the decision IS forum_policy.label_forum_only (a substituted predicate moves the list), never
      a copy; forum_only, live eligibility and the verdict limits keep reading forum_only, and the
      reason-entry limit (entry_forum_only) still lets a reason citing only Reddit posts raise the verdict.
  [C] the corpus guard: every source type in the real counted evidence is classified on purpose, either a
      community forum (the label reads it) or a source that keeps "Verified reports"; so is every source
      type a collector may store (lib.collector_ownership), so a new type fails at PR time.
  [P] the projection, run as pages.yml runs it, on a temporary tree: the forum list is written beside the
      live list; a missing store writes an empty forum list, warns and exits 0; a failure computing the
      forum list leaves the live list intact; no generated record is written.
  [R] both includes through the liquid gem: Forum reports only at the pilot rung (a stored pilot word or
      an uncertified live claim) for a listed page; Live consensus / Official source only / Insufficient
      data untouched even when listed; absent projection, absent list or unlisted page -> Verified reports;
      the class stays pilot; the patch-page words equal the contract's words; nothing leaks from one
      include call to the next; the include still emits nothing.
  [S] the patch page's evidence card: a listed page calls its sample a forum report sample, an unlisted or
      unprojected page keeps the verified report sample sentence, a certified live page prints neither, and
      the page keeps its own copy of the flag, so a later include call for another record cannot change it.
  [W] every surface takes the words from the two includes (both feed lists, My Patch Stack, the homepage,
      the patch page's sample note); no template anywhere in the site spells either label for itself except
      the methodology glossary, which defines both; the QA pins for the patch-page words bite.

Needs ruby + the liquid gem for [R]; without them those checks FAIL rather than skip.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_forum_reports_label.py
"""
from __future__ import annotations

import contextlib
import io
import re
import sys
import tempfile
import traceback
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_AUX = _HERE.parents[1]
_SCRIPTS = _AUX / "scripts"
for _p in (str(_SCRIPTS), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import yaml  # noqa: E402

import test_live_render_projection as lr  # noqa: E402 - the shared liquid bridge and synthetic world
from lib import forum_policy  # noqa: E402
from lib import live_eligibility as le  # noqa: E402
from lib import maturity  # noqa: E402
from lib import production_sources  # noqa: E402
from patch_collectors.base import write_front_matter_and_body  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))


# ------------------------------------------------------------------------------- synthetic world
def rec(product: str, version: str, **extra) -> dict:
    out = {"layout": "aux-update", "update_entry": True, "product_id": product, "update_version": version,
           "target_build": "", "update_published_at": lr.RELEASED,
           "permalink": f"/updates/test/{product}/{version.replace('.', '-')}/", **maturity.PILOT_SAMPLE.axes()}
    out.update(extra)
    return out


def row(product: str, version: str, i: int, source_type: str | None, url: str | None = None) -> dict:
    out = {"product_id": product, "update_version": version, "target_build": "", "id": f"{product}-{version}-{i}",
           "source_url": url or f"https://community.adobe.com/t5/acrobat-discussions/t/{version}-{i}",
           "counted": True, "patch_version_matched": True, "sentiment": "negative", "severity": "high"}
    if source_type is not None:
        out["source_type"] = source_type
    return out


def forum(product: str, version: str, n: int, *, start: int = 0) -> list[dict]:
    return [row(product, version, i, forum_policy.ADOBE_BUG_TYPE) for i in range(start, start + n)]


P = "adobe-acrobat-pro"
FORUM_ONLY = rec(P, "26.1.1")
WITH_GITHUB = rec(P, "26.1.2")
WITH_VENDOR = rec(P, "26.1.3")
WITH_OWN_USER = rec(P, "26.1.4")
NO_ROWS = rec(P, "26.1.5")
NO_PERMALINK = rec(P, "26.1.6", permalink="")
LEARN_BY_LINK = rec("microsoft-teams", "26.1.7")
TC_ONLY = rec("microsoft-teams", "26.1.8")
D = "blackmagic-davinci"
REDDIT_ONLY = rec(D, "20.1.1")
MIXED_COMMUNITY = rec(P, "26.1.9")
SPELLED = rec("obs-studio", "32.1.1")
REDDIT_WITH_GITHUB = rec(D, "20.1.2")
UNKNOWN_TYPE = rec(D, "20.1.3")
REDDIT_LINK_NO_TYPE = rec(D, "20.1.4")
RECORDS = [FORUM_ONLY, WITH_GITHUB, WITH_VENDOR, WITH_OWN_USER, NO_ROWS, NO_PERMALINK, LEARN_BY_LINK, TC_ONLY,
           REDDIT_ONLY, MIXED_COMMUNITY, SPELLED, REDDIT_WITH_GITHUB, UNKNOWN_TYPE, REDDIT_LINK_NO_TYPE]


def reddit(product: str, version: str, i: int, source_type: str | None = "reddit_community_report") -> dict:
    return row(product, version, i, source_type, f"https://www.reddit.com/r/test/comments/{version}x{i}/thread/")


# Pages backed by community forums other than the three: listed for the words, never refused by live eligibility.
COMMUNITY_ROWS = (
    [reddit(D, "20.1.1", 0), reddit(D, "20.1.1", 1)]
    + forum(P, "26.1.9", 1) + [reddit(P, "26.1.9", 5),
                               row(P, "26.1.9", 6, "stack_exchange_question", "https://superuser.com/questions/96")]
    # The record-listed spelling, with spaces and hyphens, reads the same type.
    + [row("obs-studio", "32.1.1", 0, "obs forum thread", "https://obsproject.com/forum/threads/t.1/"),
       row("obs-studio", "32.1.1", 1, "NVIDIA-Forum-Comment", "https://forums.geforce.test/t/1")]
    + [reddit(D, "20.1.2", 0), row(D, "20.1.2", 9, "github_issue", "https://github.com/example/app/issues/20")]
    # A type the label does not know is not a community row: the page keeps Verified reports.
    + [reddit(D, "20.1.3", 0), row(D, "20.1.3", 1, "curated_watchlist", "https://example.test/watch/1")]
    # No source type and a Reddit link: not a forum row by the off switch's host rules, so not a community row.
    + [reddit(D, "20.1.4", 0, None)])
COMMUNITY_LISTED = [REDDIT_ONLY, MIXED_COMMUNITY, SPELLED]
ROWS = (forum(P, "26.1.1", 3)
        + forum(P, "26.1.2", 4) + [row(P, "26.1.2", 9, "github_issue", "https://github.com/example/app/issues/9")]
        + forum(P, "26.1.3", 2) + [row(P, "26.1.3", 9, "vendor_release_notes", "https://vendor.test/notes/26-1-3")]
        + forum(P, "26.1.4", 2) + [row(P, "26.1.4", 9, "auxsays_user_report", "https://auxsays.test/reports/9")]
        + forum(P, "26.1.6", 2)
        # No source type: classified by its link, on the off switch's host rules (Microsoft Q&A).
        + [row("microsoft-teams", "26.1.7", 0, None, "https://learn.microsoft.com/en-us/answers/questions/1234/teams")]
        + [row("microsoft-teams", "26.1.8", 0, forum_policy.TECH_COMMUNITY_TYPE,
               "https://techcommunity.microsoft.com/discussions/microsoftteams/1")]
        + COMMUNITY_ROWS)
# The pages the three-forum policy (forum_only) refuses, and every page the label lists.
POLICY_LISTED = [FORUM_ONLY, LEARN_BY_LINK, TC_ONLY]
EXPECTED = sorted(r["permalink"] for r in POLICY_LISTED + COMMUNITY_LISTED)


def population() -> dict:
    return lr.groups(ROWS)


def records() -> list[tuple[Path, dict]]:
    return [(Path(f"r{i}.md"), r) for i, r in enumerate(RECORDS)]


# ------------------------------------------------------------------------------- [F] the list
def section_f() -> None:
    print("\n[F] which pages rest on forum reports alone")
    groups = population()
    got = le.forum_only_urls(records(), groups)
    check("F1 a page whose counted reports are all forum posts is listed",
          FORUM_ONLY["permalink"] in got, str(got))
    check("F2 one GitHub report among forum posts keeps the page off the list",
          WITH_GITHUB["permalink"] not in got, str(got))
    check("F3 one vendor row among forum posts keeps the page off the list",
          WITH_VENDOR["permalink"] not in got, str(got))
    check("F4 one of the site's own user reports among forum posts keeps the page off the list",
          WITH_OWN_USER["permalink"] not in got, str(got))
    check("F5 a page with no counted rows is not forum-only (the predicate needs at least one row)",
          NO_ROWS["permalink"] not in got, str(got))
    check("F6 a record with no permalink is never listed (the include joins on page.url)",
          "" not in got and len(got) == len(set(got)), str(got))
    check("F7 a row with no source type is classified by its link: a Microsoft Q&A link is a forum post",
          LEARN_BY_LINK["permalink"] in got, str(got))
    check("F8 Tech Community rows are forum posts",
          TC_ONLY["permalink"] in got, str(got))
    check("F9 the list is exactly the three-forum pages and the community-forum pages, sorted",
          got == EXPECTED, str(got))
    check("F14 a page backed by Reddit posts alone is listed",
          REDDIT_ONLY["permalink"] in got, str(got))
    check("F15 a page mixing the three forums with Reddit and Stack Exchange is listed",
          MIXED_COMMUNITY["permalink"] in got, str(got))
    check("F16 community types are read in either spelling (spaces, hyphens, capitals)",
          SPELLED["permalink"] in got, str(got))
    check("F17 one GitHub report among Reddit posts keeps the page off the list",
          REDDIT_WITH_GITHUB["permalink"] not in got, str(got))
    check("F18 a row of a type the label does not know keeps the page off the list",
          UNKNOWN_TYPE["permalink"] not in got, str(got))
    check("F19 a row with no source type and a Reddit link is not a community row: the page keeps its words",
          REDDIT_LINK_NO_TYPE["permalink"] not in got, str(got))

    class Exploding(dict):
        def get(self, key, default=None):  # noqa: ANN001
            if key[1] == "26.1.1":
                raise RuntimeError("unkeyable")
            return super().get(key, default)

    try:
        partial = le.forum_only_urls(records(), Exploding(groups))
        ok = FORUM_ONLY["permalink"] not in partial and TC_ONLY["permalink"] in partial
    except Exception as exc:  # noqa: BLE001
        ok, partial = False, f"raised {type(exc).__name__}: {exc}"
    check("F10 a record whose identity cannot be read is skipped (keeps its words) and the rest still list",
          ok, str(partial))

    # Same population as live eligibility's condition (f); a wider predicate, so a superset.
    refused = []
    for _p, r in records():
        if not r.get("permalink"):
            continue
        decision = le.evaluate(r, groups, emh_rows=[], now=lr.NOW, thresholds=lr.T)
        if "forum_only_reports" in decision.reasons:
            refused.append(r["permalink"])
    check("F11 the list is a superset of the set live eligibility refuses for forum_only_reports",
          set(refused) <= set(got) and sorted(refused) == sorted(r["permalink"] for r in POLICY_LISTED),
          f"refused={sorted(refused)} listed={got}")
    check("F20 ...larger by exactly the community-forum pages, which live eligibility does not refuse",
          sorted(set(got) - set(refused)) == sorted(r["permalink"] for r in COMMUNITY_LISTED),
          f"extra={sorted(set(got) - set(refused))}")

    real = forum_policy.label_forum_only
    try:
        forum_policy.label_forum_only = lambda rows: bool(list(rows or ()))  # every page with rows
        swapped = le.forum_only_urls(records(), groups)
    finally:
        forum_policy.label_forum_only = real
    check("F12 the decision IS forum_policy.label_forum_only: substituting the predicate moves the list",
          WITH_GITHUB["permalink"] in swapped and NO_ROWS["permalink"] not in swapped, str(swapped))
    source = production_sources.source_of("lib/live_eligibility.py")
    body = source[source.index("def forum_only_urls"):source.index("def _projectable")]
    check("F13 forum_only_urls keeps no private copy of the forum source types or hosts",
          "forum_policy.label_forum_only(" in body and "forum_policy.forum_only(" not in body and not re.search(
              r"adobe_community|microsoft_learn_qna|tech_community|learn\.microsoft|techcommunity|reddit|obs_forum"
              r"|nvidia_forum|blackmagic|creator_forum|creativecow|stack_exchange", body), body[:200])
    section_f_policy_unchanged()


def section_f_policy_unchanged() -> None:
    """The label widened; the policy did not. forum_only, live eligibility (f) and the verdict limits keep
    reading the three forums, and nothing but the forum list reads the label predicate."""
    check("F21 the three-forum policy set is unchanged and disjoint from the community-forum set",
          forum_policy.FORUM_SOURCE_TYPES == {"microsoft_learn_qna", "microsoft_tech_community",
                                              "adobe_community_bug_report", "adobe_community_listing_card"}
          and not forum_policy.FORUM_SOURCE_TYPES & forum_policy.COMMUNITY_FORUM_TYPES,
          str(sorted(forum_policy.COMMUNITY_FORUM_TYPES)))
    check("F22 Reddit posts alone are not forum-only to the policy (no verdict or live limit), only to the label",
          not forum_policy.forum_only([reddit(D, "1", 0)]) and forum_policy.label_forum_only([reddit(D, "1", 0)]))
    samples = [forum(P, "1", 2), [reddit(D, "1", 0)], forum(P, "1", 1) + [reddit(P, "1", 1)],
               [row("microsoft-teams", "1", 0, None, "https://learn.microsoft.com/en-us/answers/questions/1/x")],
               [reddit(D, "1", 0, None)], [row(P, "1", 0, "github_issue", "https://github.com/e/a/issues/1")],
               forum(P, "1", 1) + [row(P, "1", 1, "github_issue", "https://github.com/e/a/issues/1")], []]
    check("F23 superset: every row set the policy calls forum-only, the label does too",
          all(forum_policy.label_forum_only(s) for s in samples if forum_policy.forum_only(s))
          and sum(1 for s in samples if forum_policy.forum_only(s)) >= 2)
    evaluate = production_sources.source_of("lib/live_eligibility.py")
    evaluate = evaluate[evaluate.index("def evaluate"):evaluate.index("def forum_only_urls")]
    decision = production_sources.source_of("lib/patch_decision.py")
    check("F24 live eligibility (f) and both verdict limits still read forum_policy.forum_only, not the label",
          "forum_policy.forum_only(rows)" in evaluate and "label_forum_only" not in evaluate
          and decision.count("forum_policy.forum_only(") == 1 and "forum_policy.entry_forum_only(" in decision
          and "label_forum_only" not in decision)
    # The second verdict limit decides through entry_forum_only, inside forum_policy itself: pin what it does,
    # not only that patch_decision calls it. A reason citing only Reddit posts still raises the verdict.
    reddit_rows = [reddit(D, "1", 0), reddit(D, "1", 1)]
    adobe_rows = forum(P, "1", 2)
    by_id = {"evidence": [{"id": r["id"]} for r in reddit_rows]}
    by_link = {"evidence": [{"source_url": r["source_url"], "source_type": r["source_type"]} for r in reddit_rows]}
    adobe = {"evidence": [{"id": r["id"]} for r in adobe_rows]}
    check("F26 a reason citing only Reddit posts is not forum-only to the verdict limit; only Adobe Community is",
          not forum_policy.entry_forum_only(by_id, reddit_rows) and not forum_policy.entry_forum_only(by_link)
          and forum_policy.entry_forum_only(adobe, adobe_rows),
          f"reddit_by_id={forum_policy.entry_forum_only(by_id, reddit_rows)} "
          f"reddit_by_link={forum_policy.entry_forum_only(by_link)} adobe={forum_policy.entry_forum_only(adobe, adobe_rows)}")
    # Calls, not prose: a docstring may name the predicate; only these two modules may call it.
    scanned = production_sources.iter_production_sources(
        "**/*.py", expect=["lib/forum_policy.py", "lib/live_eligibility.py", "build_live_eligibility_projection.py"])
    readers = sorted(s.rel.split("auxsays/scripts/", 1)[-1] for s in scanned
                     if re.search(r"\blabel_forum_only\(|\bis_label_forum_row\(|\bCOMMUNITY_FORUM_TYPES\b", s.text))
    check("F25 only lib/forum_policy.py and lib/live_eligibility.py call the label predicate",
          readers == ["lib/forum_policy.py", "lib/live_eligibility.py"] and len(scanned) > 100,
          f"{readers} scanned={len(scanned)}")


# ------------------------------------------------------------------------------- [C] corpus guard
# Source types that keep a page at "Verified reports": confirmed sources (GitHub, the vendor, the site's own
# users), and types that name no forum. Today both of the latter come only from forum lanes (DaVinci's
# collector falls back to `community_report`; the watchlists are DaVinci's and OBS's retired one), but the
# type alone does not say WHICH site a row came from, so the label cannot claim "Forum reports" for it and
# keeps the words the page carried before. That errs toward the old words, never toward a false "Forum".
KEEPS_VERIFIED_TYPES = frozenset({
    "github_issue", "github_officedev_issue",   # GitHub
    "curated_watchlist", "community_report",    # no forum identity
})


def _norm(stype: object) -> str:
    return re.sub(r"[\s-]+", "_", str(stype or "").strip().lower())


def section_c() -> None:
    print("\n[C] every counted source type is classified on purpose")
    community = forum_policy.FORUM_SOURCE_TYPES | forum_policy.COMMUNITY_FORUM_TYPES
    check("C1 the keeps-Verified set and the community set are disjoint",
          not community & KEEPS_VERIFIED_TYPES, str(sorted(community & KEEPS_VERIFIED_TYPES)))
    inputs = le.load_inputs(_AUX)
    counted = {}
    for rows in inputs.counted_groups.values():
        for r in rows:
            counted[_norm(r.get("source_type"))] = counted.get(_norm(r.get("source_type")), 0) + 1
    untyped = counted.pop("", 0)
    unclassified = sorted(t for t in counted if t not in community and t not in KEEPS_VERIFIED_TYPES)
    check("C2 every source type in the counted evidence is a community forum or keeps Verified reports",
          not unclassified and "reddit_community_report" in counted and "github_issue" in counted
          and len(counted) >= 6, f"unclassified={unclassified} types={sorted(counted)}")
    print(f"        counted types: {dict(sorted(counted.items()))}; rows with no type: {untyped}")
    from lib import collector_ownership  # noqa: PLC0415
    allowed = {_norm(t) for types in collector_ownership.ALLOWED_SOURCE_TYPES.values() for t in types}
    unclassified = sorted(t for t in allowed if t not in community and t not in KEEPS_VERIFIED_TYPES)
    check("C3 every source type a collector may store is classified too, so a new type fails at PR time",
          not unclassified and set(counted) <= allowed | community, f"unclassified={unclassified}")
    stale = sorted(t for t in forum_policy.COMMUNITY_FORUM_TYPES | KEEPS_VERIFIED_TYPES if t not in allowed)
    check("C4 no classified type is a stray spelling no collector stores", not stale, str(stale))


# ------------------------------------------------------------------------------- [P] projection
def _write_tree(root: Path, rows: list[dict]) -> None:
    gen = root / "updates" / "generated"
    gen.mkdir(parents=True)
    for i, r in enumerate(RECORDS):
        write_front_matter_and_body(gen / f"r{i}.md", r, "\nbody\n")
    data = root / "_data"
    data.mkdir()
    (data / "consensus_evidence.yml").write_bytes(yaml.safe_dump({"evidence": rows}, sort_keys=False).encode("utf-8"))
    (data / "evidence_method_health.yml").write_bytes(yaml.safe_dump({"methods": []}).encode("utf-8"))
    (root / "_config.yml").write_bytes(b"monitoring_min_healthy_methods: 2\nmonitoring_max_age_days: 14\n")


def section_p() -> None:
    print("\n[P] the deploy-time projection, run as pages.yml runs it")
    repo_before = lr._stat(lr.REPO_PROJECTION)
    expected = EXPECTED
    with tempfile.TemporaryDirectory(prefix="auxsays-forum-label-") as td:
        root = Path(td) / "auxsays"
        _write_tree(root, ROWS)
        out_path = root / "_data" / "live_eligibility.yml"
        before = lr._tree_hashes(root, out_path)
        proc = lr._run_script(root)
        payload = lr._projection(root)
        check("P1 the bare script exits 0 and writes forum_only_urls beside urls",
              proc.returncode == 0 and payload.get("forum_only_urls") == expected and payload.get("urls") == [],
              (proc.stdout + proc.stderr)[-400:] + str(payload))
        check("P2 the run log names how many pages rest on forum reports alone",
              f"{len(EXPECTED)} page(s) rest on forum reports alone" in proc.stdout, proc.stdout[-300:])
        check("P3 nothing but the projection was written: every generated record hashes the same",
              lr._tree_hashes(root, out_path) == before)

        (root / "_data" / "consensus_evidence.yml").unlink()
        missing = lr._run_script(root)
        payload = lr._projection(root)
        check("P4 a missing evidence store writes an EMPTY forum list, warns, and exits 0",
              missing.returncode == 0 and payload.get("forum_only_urls") == []
              and "::warning::forum-only list is EMPTY" in missing.stdout,
              (missing.stdout + missing.stderr)[-400:])

    # In process, so the forum computation alone can be made to fail.
    import build_live_eligibility_projection as proj  # noqa: PLC0415
    live_rec = lr.record(version="99.0.0")
    with tempfile.TemporaryDirectory(prefix="auxsays-forum-label-") as td:
        root = Path(td) / "auxsays"
        gen = root / "updates" / "generated"
        gen.mkdir(parents=True)
        write_front_matter_and_body(gen / "live.md", live_rec, "\nbody\n")
        data = root / "_data"
        data.mkdir()
        (data / "consensus_evidence.yml").write_bytes(yaml.safe_dump(
            {"evidence": lr.reports("obs-studio", "99.0.0", lr.HIGH)}, sort_keys=False).encode("utf-8"))
        (data / "evidence_method_health.yml").write_bytes(yaml.safe_dump(
            {"methods": lr.health("obs-studio", "99.0.0")}, sort_keys=False).encode("utf-8"))
        (root / "_config.yml").write_bytes(b"monitoring_min_healthy_methods: 2\nmonitoring_max_age_days: 14\n")
        real = proj.live_eligibility.forum_only_urls

        def boom(*_a, **_k):
            raise RuntimeError("forum list defect")

        buf = io.StringIO()
        try:
            proj.live_eligibility.forum_only_urls = boom
            with contextlib.redirect_stdout(buf):
                rc_ = proj.main(["--root", str(root), "--now", lr.NOW_ISO])
        finally:
            proj.live_eligibility.forum_only_urls = real
        payload = lr._projection(root)
        check("P5 a failure computing the forum list empties only that list: the live list survives",
              rc_ == 0 and payload.get("urls") == [live_rec["permalink"]] and payload.get("forum_only_urls") == []
              and "::warning::forum-only list is EMPTY" in buf.getvalue(), buf.getvalue()[-300:] + str(payload))
    check("P6 the repository's own projection file was not written by this suite",
          lr._stat(lr.REPO_PROJECTION) == repo_before)


# ------------------------------------------------------------------------------- [R] rendering
URL = lr.URL
LISTED = {"data": {"live_eligibility": {"urls": [], "forum_only_urls": [URL]}}}
LISTED_AND_LIVE = {"data": {"live_eligibility": {"urls": [URL], "forum_only_urls": [URL]}}}
UNLISTED = {"data": {"live_eligibility": {"urls": [], "forum_only_urls": ["/updates/other/"]}}}
NO_LIST = {"data": {"live_eligibility": {"urls": []}}}
ABSENT = {"data": {}}
PROBE = ("{% include patch-evidence-state.html record=page %}"
         "[{{ maturity_class }}|{{ maturity_label }}|{{ maturity_forum_only }}|{{ evidence_state }}|"
         "{{ evidence_state_class }}]")
OFFICIAL_SRC = {"update_source_url": "https://vendor.test/notes"}
PILOT = maturity.PILOT_SAMPLE.axes()
LIVE = maturity.CONSENSUS_LIVE.axes()
RENDER_CASES = {
    "R1 a listed pilot page reads Forum reports on every surface; the class stays pilot":
        (lr.page(**PILOT), LISTED, "[pilot|Forum reports|true|Forum reports|pilot]"),
    "R2 an unlisted pilot page keeps Verified reports":
        (lr.page(**PILOT), UNLISTED, "[pilot|Verified reports|false|Verified reports|pilot]"),
    "R3 projection present but carrying no forum list: Verified reports":
        (lr.page(**PILOT), NO_LIST, "[pilot|Verified reports|false|Verified reports|pilot]"),
    "R4 projection absent: Verified reports":
        (lr.page(**PILOT), ABSENT, "[pilot|Verified reports|false|Verified reports|pilot]"),
    "R5 no site data at all: Verified reports":
        (lr.page(**PILOT), {}, "[pilot|Verified reports|false|Verified reports|pilot]"),
    "R6 an uncertified live claim on a listed page sits at the pilot rung, so it reads Forum reports":
        (lr.page(**LIVE), LISTED, "[pilot|Forum reports|true|Forum reports|pilot]"),
    "R7 a certified live page is untouched even if listed":
        (lr.page(**LIVE), LISTED_AND_LIVE, "[live|Live consensus|false|Live consensus|live]"),
    "R8 an official-only page is untouched even if listed":
        (lr.page(**maturity.OFFICIAL_ONLY.axes(), **OFFICIAL_SRC), LISTED,
         "[official|Official source only|false|Official source only|official]"),
    "R9 an insufficient-data page is untouched even if listed":
        (lr.page(evidence_state="insufficient_data"), LISTED,
         "[insufficient|Insufficient data|false|Insufficient data|insufficient]"),
    "R10 a legacy pilot word (static_sample) on a listed page reads Forum reports":
        (lr.page(evidence_state="static_sample"), LISTED, "[pilot|Forum reports|true|Forum reports|pilot]"),
}


def section_r() -> None:
    print("\n[R] both includes, rendered through Liquid with a Jekyll include tag")
    cases = {name: {"page": p, "site": s} for name, (p, s, _e) in RENDER_CASES.items()}
    out = lr.render(PROBE, cases)
    for name, (_p, _s, expected) in RENDER_CASES.items():
        got = out.get(name, "<<missing>>")
        got = got if got.startswith("<<ERR") else got[got.rfind("["):]
        check(f"{name} -> {expected}", got == expected, got[:300])
    other = dict(lr.page(**PILOT), url="/updates/other-page/")
    # The bridge passes only page and site, so the second record rides on a key of page.
    leak = lr.render("{% include maturity-state.html record=page %}[{{ maturity_label }}]"
                     "{% include maturity-state.html record=page.next %}[{{ maturity_label }}|{{ maturity_forum_only }}]",
                     {"x": {"page": dict(lr.page(**PILOT), next=other), "site": LISTED}})
    check("R11 nothing leaks from one include call to the next: a listed page, then an unlisted one",
          leak.get("x") == "[Forum reports][Verified reports|false]", str(leak.get("x"))[:300])
    silent = lr.render("<{% include maturity-state.html record=page %}>",
                       {"x": {"page": lr.page(**PILOT), "site": LISTED}})
    check("R12 the include still emits nothing, so it is safe inside My Patch Stack's JSON",
          silent.get("x") == "<>", str(silent.get("x"))[:300])


# ------------------------------------------------------------------------------- [W] surfaces
SURFACES = {
    # file: (the include it takes the words from, how many calls, the variable it prints)
    "_layouts/aux-updates.html": ("maturity-state.html", 2, "{% assign feed_evidence_label = maturity_label %}"),
    "updates/my-stack.md": ("maturity-state.html", 2, "maturity_label -%}"),
    "_layouts/aux-home.html": ("patch-evidence-state.html", 1, "<span data-home-evidence-state>{{ evidence_state }}</span>"),
    "_layouts/aux-update.html": ("patch-evidence-state.html", 1,
                                 "{% if page_forum_reports %}This is a forum report sample"),
}
LABEL_RE = re.compile(r"Verified reports|Forum reports")
# Every published template in the site, front matter stripped (a generated record STORES the pilot word in a
# field; that is data the contract reads, not a template spelling it). scripts/ and _data/ are not templates.
TEMPLATE_SUFFIXES = (".html", ".md", ".liquid", ".xml", ".json", ".js")
NOT_TEMPLATES = ("scripts/", "_data/", "_site/", "node_modules/", ".jekyll-cache/", "vendor/")
CONTRACT_FILES = ("_includes/maturity-state.html", "_includes/patch-evidence-state.html")
GLOSSARY = "updates/methodology/index.md"
FRONT_MATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)


def _template_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    return lr.COMMENT_RE.sub("", FRONT_MATTER_RE.sub("", text, count=1))


# ------------------------------------------------------------------------------- [S] the patch page's sample note
LAYOUT = _AUX / "_layouts" / "aux-update.html"
INCLUDE_LINE = "{% include patch-evidence-state.html record=page %}{% assign page_forum_reports = maturity_forum_only %}\n"
ESTABLISHED_RE = re.compile(r"\{% assign consensus_established = false %\}\n\{% if evidence_state_class == 'live' %\}"
                            r"\{% assign consensus_established = true %\}\{% endif %\}")
NOTE_RE = re.compile(r"\{% if consensus_established == false and report_count > 0 %\}\s*"
                     r"<p class=\"consensus-chart-meta consensus-sample-note\">Community consensus not established &mdash;"
                     r".*?</p>\s*\{% endif %\}", re.S)
FORUM_NOTE = "This is a forum report sample, not live consensus telemetry."
VERIFIED_NOTE = "This is a verified report sample, not live consensus telemetry."


def _note_probe() -> str | None:
    """The layout's own lines, in the layout's order, with a second include call for ANOTHER record in
    between (the base layout's search meta renders one after the page body). None if a piece is missing."""
    layout = LAYOUT.read_text(encoding="utf-8")
    established, note = ESTABLISHED_RE.search(layout), NOTE_RE.search(layout)
    if INCLUDE_LINE not in layout or not established or not note:
        return None
    return (INCLUDE_LINE + "{% include maturity-state.html record=page.next %}"
            + established.group(0) + "{% assign report_count = page.update_report_count %}" + note.group(0))


def section_s() -> None:
    print("\n[S] the patch page's evidence card names the sample by its sources")
    probe = _note_probe()
    check("S1 the layout copies the contract's flag on the include's own line (no byte added) and keeps "
          "the consensus gate and the sample note", probe is not None)
    if probe is None:
        return
    other = dict(lr.page(**PILOT), url="/updates/other-page/")
    pilot = dict(lr.page(**PILOT), update_report_count=3, next=other)
    live = dict(lr.page(**LIVE), update_report_count=30, next=other)
    cases = {
        "listed": {"page": pilot, "site": LISTED},
        "unlisted": {"page": pilot, "site": UNLISTED},
        "absent": {"page": pilot, "site": ABSENT},
        "live": {"page": live, "site": LISTED_AND_LIVE},
        "one": {"page": dict(pilot, update_report_count=1), "site": LISTED},
    }
    out = lr.render(probe, cases)
    got = {k: " ".join(v.split()) for k, v in out.items()}
    check("S2 a listed page calls its sample a forum report sample, never a verified one",
          FORUM_NOTE in got["listed"] and "verified report sample" not in got["listed"].lower(), got["listed"][:300])
    check("S3 ...even after a later include call for an unlisted record reset the contract's flag",
          "3 user reports. " + FORUM_NOTE in got["listed"], got["listed"][:300])
    check("S4 an unlisted page keeps the verified report sample sentence",
          VERIFIED_NOTE in got["unlisted"] and "forum report" not in got["unlisted"], got["unlisted"][:300])
    check("S5 with the projection absent the page keeps the verified report sample sentence",
          VERIFIED_NOTE in got["absent"] and "forum report" not in got["absent"], got["absent"][:300])
    check("S6 a certified live page prints no sample note at all",
          "report sample" not in got["live"] and "<<ERR" not in got["live"], got["live"][:300])
    check("S7 the count wording is unchanged: one report reads 'report', then the forum note",
          "1 user report. " + FORUM_NOTE in got["one"], got["one"][:300])


def section_w() -> None:
    print("\n[W] every surface takes the words from the contract")
    for rel, (include, n, printed) in SURFACES.items():
        text = lr.COMMENT_RE.sub("", (_AUX / rel).read_text(encoding="utf-8"))
        calls = len(re.findall(r"\{%-?\s*include\s+" + re.escape(include) + r"\s+record=\w+", text))
        check(f"W1 {rel} renders {include} {n}x and prints its words", calls == n and printed in text,
              f"calls={calls}")
    spelled, scanned = [], 0
    for path in sorted(_AUX.rglob("*")):
        rel = path.relative_to(_AUX).as_posix()
        if path.suffix not in TEMPLATE_SUFFIXES or rel.startswith(NOT_TEMPLATES) or not path.is_file():
            continue
        scanned += 1
        if rel in CONTRACT_FILES or rel == GLOSSARY:
            continue
        if LABEL_RE.search(_template_text(path)):
            spelled.append(rel)
    check("W2 no other template anywhere in the site spells either label for itself (nested pages included)",
          not spelled and scanned > 100, f"scanned={scanned} spelled={spelled}")
    glossary = _template_text(_AUX / GLOSSARY)
    check("W6 the methodology glossary defines both labels as evidence states",
          "<dt>Verified reports</dt>" in glossary and "<dt>Forum reports</dt>" in glossary
          and glossary.index("<dt>Verified reports</dt>") < glossary.index("<dt>Forum reports</dt>")
          < glossary.index("<dt>Live consensus</dt>"))
    contract = lr.COMMENT_RE.sub("", (_AUX / "_includes" / "maturity-state.html").read_text(encoding="utf-8"))
    check("W3 the contract keys the words on the projection's forum list, inside the pilot rung only",
          re.search(r"assign maturity_label = 'Verified reports' -%\}\s*\{%- if site\.data\.live_eligibility\."
                    r"forum_only_urls contains maturity_record\.url -%\}\s*\{%- assign maturity_forum_only = true -%\}"
                    r"\s*\{%- assign maturity_label = 'Forum reports' -%\}", contract) is not None
          and contract.count("'Forum reports'") == 1)

    import qa_patch_records as qa  # noqa: PLC0415
    errors, _ = qa.scan_update_layout_public_copy()
    codes = {str(e.get("code", "")) for e in errors}
    check("W4 the shipped patch layout passes the QA pin for the forum words",
          "layout_forum_reports_label_missing" not in codes and "layout_pilot_sample_label_missing" not in codes,
          str(sorted(codes)))
    real = qa.UPDATE_LAYOUT_INCLUDES
    with tempfile.TemporaryDirectory(prefix="auxsays-forum-qa-") as td:
        copies = []
        for inc in real:
            text = inc.read_text(encoding="utf-8")
            if inc.name == "patch-evidence-state.html":
                text = text.replace("{% if maturity_forum_only %}{% assign evidence_state = 'Forum reports' %}{% endif %}", "")
            (Path(td) / inc.name).write_text(text, encoding="utf-8")
            copies.append(Path(td) / inc.name)
        try:
            qa.UPDATE_LAYOUT_INCLUDES = tuple(copies)
            mutant, _ = qa.scan_update_layout_public_copy()
        finally:
            qa.UPDATE_LAYOUT_INCLUDES = real
    check("W5 ...and the pin bites: a rung without the forum words is a QA error",
          "layout_forum_reports_label_missing" in {str(e.get("code", "")) for e in mutant})
    check("W7 the shipped patch layout passes the QA pin for the forum sample note",
          "layout_forum_sample_note_missing" not in codes, str(sorted(codes)))
    real_layout = qa.UPDATE_LAYOUT_PATH
    with tempfile.TemporaryDirectory(prefix="auxsays-forum-qa-") as td:
        copy = Path(td) / real_layout.name
        copy.write_text(real_layout.read_text(encoding="utf-8").replace(
            "{% if page_forum_reports %}This is a forum report sample, not live consensus telemetry.{% else %}", "")
            .replace("not live consensus telemetry.{% endif %}</p>", "not live consensus telemetry.</p>"),
            encoding="utf-8")
        try:
            qa.UPDATE_LAYOUT_PATH = copy
            mutant, _ = qa.scan_update_layout_public_copy()
        finally:
            qa.UPDATE_LAYOUT_PATH = real_layout
    mutant_codes = {str(e.get("code", "")) for e in mutant}
    check("W8 ...and that pin bites: a layout whose sample note always says verified is a QA error",
          "layout_forum_sample_note_missing" in mutant_codes and "layout_required_label_missing" not in mutant_codes,
          str(sorted(mutant_codes)))


def main() -> int:
    for section in (section_f, section_c, section_p, section_r, section_s, section_w):
        try:
            section()
        except Exception:  # noqa: BLE001 - a crashed section is a failure, never a silent pass
            check(f"{section.__name__} ran to completion", False, traceback.format_exc()[-800:])
    print()
    print("=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    for e in _ERRORS:
        print(f"  - {e}")
    print("=" * 78)
    return 1 if _FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
