#!/usr/bin/env python3
"""Acrobat discovery yield: find the reports that name this exact build, at the same request count.

Three changes to the Acrobat Community (Algolia + getTopics) discovery path, pinned here:

Q  The search is asked for the build the way Acrobat's Help > About box prints it ("2026.003.22110"),
   which the acceptance matcher already accepted as this build but the search never requested. It
   replaces "<build>" "Adobe Acrobat <edition>", a strict subset of "<build>" "Acrobat <edition>".
   Still three queries, so Adobe requests per record are unchanged (1 token + 3 + 1 getTopics).
R  The per-record topic budget goes first to hits whose title or opening post matched (Algolia's own
   `_highlightResult`), then to reply-only hits. When opening-post hits alone overflow it, the cut is
   in query order (the later Help > About hits wait for the next run).
C  A post whose text names no Acrobat product is read by the forum category Adobe Community files it
   under: "Acrobat Reader" is Reader, "Acrobat" is the paid product with no edition (the shared-build
   rule decides). Any edition word in the text keeps the refusal; every later gate still applies.
F  The forum rules out the other edition for the shared-DC-build fallback, whether "Acrobat" came from
   the text or the category: an "Acrobat"-forum post is never placed on Reader by that fallback, and an
   "Acrobat Reader"-forum post is never placed on Pro by it. Text naming the edition is unaffected.

Offline: no network, no repo writes. Fixture sentences are written for this suite.
"""
from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors.base import PatchRecord, exact_version_match  # noqa: E402
from lib import acrobat_tiering as at  # noqa: E402
from patch_collectors import runtime_budget as _rb  # noqa: E402,F401

R, P = ac.READER_ID, ac.PRO_ID
VER = "26.003.22110"
HELP_ABOUT = "2026.003.22110"
SIBLING = "26.003.22075"
TRACKED = ["26.003.22075", VER, "26.003.22182"]
CAPTURED = "2026-12-08T00:00:00Z"
URL = "https://community.adobe.com/questions-12/forms-stopped-saving-after-the-update-1700001"

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


def _record(pid: str, tmp: Path, applicability: str | None) -> PatchRecord:
    path = tmp / f"2026-11-16-{pid}-26-003-22110.md"
    lines = ["---", f"update_version: {VER}"]
    if applicability is not None:
        lines.append(f"applicability: {applicability}")
    path.write_text("\n".join(lines + ["---", ""]), encoding="utf-8")
    return PatchRecord(pid, VER, path, "2026-11-16T00:00:00Z", "current", ac.EDITION_CONFIG[pid]["software"])


def _candidate(title: str, body: str, category: str | None, url: str = URL, date: str = "2026-11-20") -> dict:
    topic = {"id": int(url.rsplit("-", 1)[-1]), "url": url, "title": title,
             "firstPost": {"content": f"<p>{body}</p>", "creationDate": f"{date}T09:00:00+0000"}}
    if category is not None:
        topic["category"] = {"title": category}
    return ac._topic_to_candidate(topic)


def _row(record: PatchRecord, cand: dict) -> dict:
    return ac.row_from_candidate(record.product_id, record, cand, CAPTURED)


def _hit(tid: int, *matched: str, highlight: bool = True) -> dict:
    hit: dict = {"id": tid}
    if highlight:
        hit["_highlightResult"] = {f: {"matchLevel": "full" if f in matched else "none"}
                                   for f in ("title", "first_post", "reply", "answer", "category_title")}
    return hit


def _discover(record: PatchRecord, per_query: dict[str, list[dict]]) -> tuple[list[int], dict[str, int]]:
    """Run the shipped discovery method over stubbed transport; return the ids sent to getTopics
    and the number of calls per endpoint."""
    calls = {"token": 0, "query": 0, "topics": 0}
    sent: list[int] = []
    oc, os_, og = ac._algolia_credentials, ac._algolia_search, ac._get_topics

    def creds(errors):
        calls["token"] += 1
        return {"app_id": "A", "key": "K", "index": "i"}

    def search(c, q, errors):
        calls["query"] += 1
        return list(per_query.get(q, []))

    def topics(ids, errors):
        calls["topics"] += 1
        sent.extend(ids)
        return []

    class _Ctx:
        since, max_pages, target_versions = None, 5, None

    try:
        ac._algolia_credentials, ac._algolia_search, ac._get_topics = creds, search, topics
        ac.adobe_community_algolia_search_candidates(ac.EDITION_CONFIG[record.product_id], record, _Ctx(), [])
    finally:
        ac._algolia_credentials, ac._algolia_search, ac._get_topics = oc, os_, og
    return sent, calls


def run() -> int:
    orig_tracked = ac._tracked_versions
    ac._tracked_versions = lambda product_id: list(TRACKED)  # a fixed tracked corpus: offline and fast
    try:
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            (tmp / "r").mkdir()
            (tmp / "p").mkdir()
            (tmp / "n").mkdir()
            shared_r = _record(R, tmp / "r", "[adobe-acrobat-reader, adobe-acrobat-pro]")
            shared_p = _record(P, tmp / "p", "[adobe-acrobat-reader, adobe-acrobat-pro]")
            unshared_p = _record(P, tmp / "n", None)
            _queries(shared_r, shared_p)
            _ranking(shared_p)
            _category(shared_r, shared_p, unshared_p)
            _forum_rules_out(shared_r, shared_p)
    finally:
        ac._tracked_versions = orig_tracked
    print("=" * 96)
    print(f"Results: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    if FAILURES:
        print("Failed: " + ", ".join(FAILURES))
    print("=" * 96)
    return 1 if FAIL else 0


def _queries(rec_r: PatchRecord, rec_p: PatchRecord) -> None:
    print("Q  query plan")
    rq = ac._algolia_search_queries(ac.EDITION_CONFIG[R], VER)
    pq = ac._algolia_search_queries(ac.EDITION_CONFIG[P], VER)
    check("Q1 Reader plan: edition-constrained, bare, Help > About form, in that order",
          rq == [f'"{VER}" "Acrobat Reader"', f'"{VER}"', f'"{HELP_ABOUT}"'], str(rq))
    check("Q2 Pro plan: edition-constrained, bare, Help > About form, in that order",
          pq == [f'"{VER}" "Acrobat Pro"', f'"{VER}"', f'"{HELP_ABOUT}"'], str(pq))
    check("Q3 still exactly MAX_ALGOLIA_QUERIES (3) queries: no new Adobe requests",
          len(rq) == len(pq) == ac.MAX_ALGOLIA_QUERIES == 3)
    check("Q4 the subset query \"Adobe Acrobat <edition>\" is no longer sent",
          not any("Adobe Acrobat" in q for q in rq + pq), str(rq + pq))
    check("Q5 the searched Help > About spelling is one the acceptance matcher accepts as THIS build",
          exact_version_match(f"Version {HELP_ABOUT} crashes", VER, ac.acrobat_version_aliases(VER))[0])
    check("Q6 a version with no DC shape gets no invented alias query",
          ac._algolia_search_queries(ac.EDITION_CONFIG[P], "21.2.1") == ['"21.2.1" "Acrobat Pro"', '"21.2.1"'])
    _sent, calls = _discover(rec_p, {q: [_hit(1, "first_post")] for q in pq})
    check("Q7 one record costs 1 token + 3 searches + 1 getTopics, as before",
          calls == {"token": 1, "query": 3, "topics": 1}, str(calls))


def _ranking(rec_p: PatchRecord) -> None:
    print("R  topic budget ranking")
    q1, q2, q3 = ac._algolia_search_queries(ac.EDITION_CONFIG[P], VER)
    sent, _ = _discover(rec_p, {q1: [_hit(10, "reply"), _hit(11, "category_title", "reply")],
                                q2: [_hit(20, "title")],
                                q3: [_hit(30, "first_post"), _hit(31, "answer")]})
    check("R1 opening-post matches are fetched before reply-only matches from an earlier query",
          sent == [20, 30, 10, 11, 31], str(sent))
    many = {q1: [_hit(100 + i, "reply") for i in range(8)],
            q2: [_hit(200 + i, "first_post") for i in range(8)],
            q3: [_hit(300 + i, "title") for i in range(8)]}
    sent, _ = _discover(rec_p, many)
    check("R2 at the 20-topic cap every opening-post match is kept and only reply-only hits overflow",
          len(sent) == ac.MAX_TOPICS_PER_RECORD and set(range(200, 208)) | set(range(300, 308)) <= set(sent)
          and sent[16:] == [100, 101, 102, 103], str(sent))
    all_opening = {q: [_hit(base + i, "first_post") for i in range(8)]
                   for q, base in ((q1, 100), (q2, 200), (q3, 300))}
    sent, _ = _discover(rec_p, all_opening)
    check("R2b when 24 opening-post hits overflow the 20-topic cap, the cut is in query order: "
          "the last 4 Help > About hits are the ones left for the next run",
          sent == list(range(100, 108)) + list(range(200, 208)) + list(range(300, 304)), str(sent))
    sent, _ = _discover(rec_p, {q1: [_hit(1, "reply")], q2: [], q3: []})
    check("R3 a reply-only hit is still fetched when the budget allows (ranked, never dropped)", sent == [1], str(sent))
    sent, _ = _discover(rec_p, {q1: [_hit(5, highlight=False), _hit(6, "title")]})
    check("R4 a hit with no _highlightResult waits behind a known opening-post match, and is kept",
          sent == [6, 5], str(sent))
    check("R5 matchLevel none in title/first_post is not an opening-post match",
          ac._opening_post_matched(_hit(1)) is False)
    check("R6 partial match in first_post is an opening-post match",
          ac._opening_post_matched({"id": 1, "_highlightResult": {"first_post": {"matchLevel": "partial"}}}))
    check("R7 a category-title-only match is not an opening-post match",
          ac._opening_post_matched(_hit(1, "category_title")) is False)
    sent, _ = _discover(rec_p, {q1: [_hit(7, "title")], q2: [_hit(7, "reply")], q3: [{"id": "7"}]})
    check("R8 one topic found by several queries is fetched once", sent == [7], str(sent))


def _category(rec_r: PatchRecord, rec_p: PatchRecord, unshared_p: PatchRecord) -> None:
    print("C  forum-category attribution")
    body = f"Since updating to {VER} our fillable forms will not save; the save dialog closes and the changes are lost."
    title = "Fillable forms will not save after the update"
    c_reader = _candidate(title, body, "Acrobat Reader")
    check("C1 getTopics category title is carried on the candidate", c_reader.get("source_category") == "Acrobat Reader")
    check("C2 a topic without a category carries an empty one", _candidate(title, body, None).get("source_category") == "")
    row = _row(rec_r, c_reader)
    check("C3 Reader-forum post naming no product, exact build, concrete failure: counted on Reader",
          row["counted"] is True and row.get("matched_product_alias") == "acrobat reader (forum category)"
          and row.get("applicability") == R, f"{row.get('exclusion_reason')} {row.get('matched_product_alias')}")
    row = _row(rec_p, c_reader)
    check("C4 the same Reader-forum post is the other edition on Pro (wrong_product)",
          row["counted"] is False and row["exclusion_reason"] == "wrong_product", str(row["exclusion_reason"]))
    c_acro = _candidate(title, body, "Acrobat", url=URL.replace("questions-12", "questions-9"))
    row = _row(rec_p, c_acro)
    check("C5 Acrobat-forum post naming no product, shared build: counts on Pro through the shared-build rule",
          row["counted"] is True and row.get("matched_product_alias") == "acrobat forum category (shared DC build)",
          f"{row.get('exclusion_reason')} {row.get('matched_product_alias')}")
    row = _row(rec_r, c_acro)
    check("C5b the same Acrobat-forum post is NOT placed on Reader by the shared build (wrong_product)",
          row["counted"] is False and row["exclusion_reason"] == "wrong_product",
          f"{row.get('exclusion_reason')} {row.get('matched_product_alias')}")
    row = _row(unshared_p, c_acro)
    check("C6 Acrobat-forum post on a record that declares no shared build is refused (rule unchanged)",
          row["counted"] is False and row["exclusion_reason"] == "generic_acrobat_without_edition",
          str(row["exclusion_reason"]))
    for words, cat, label in (
            (f"Adobe Pro {VER} freezes every time I add a text box.", "Acrobat", "Adobe Pro"),
            (f"The reader app crashes on start since {VER}.", "Acrobat", "reader"),
            (f"Standard 2020 build {VER} will not print any page.", "Acrobat", "Standard"),
            (f"After {VER} the PRO tools panel crashes the program.", "Acrobat Reader", "PRO in a Reader forum")):
        row_r, row_p = _row(rec_r, _candidate("Crash", words, cat)), _row(rec_p, _candidate("Crash", words, cat))
        check(f"C7 an edition word the edition rules do not resolve keeps the refusal ({label})",
              row_r["counted"] is False and row_p["counted"] is False
              and row_r["exclusion_reason"] == row_p["exclusion_reason"] == "missing_product_attribution",
              f"{row_r.get('exclusion_reason')} / {row_p.get('exclusion_reason')}")
    for cat in ("Acrobat SDK", "Acrobat Reader Mobile", "Enterprise & Teams", "Adobe Acrobat Sign", "Photoshop", ""):
        row = _row(rec_r, _candidate(title, body, cat))
        check(f"C8 category {cat or '(none)'!r} attributes nothing",
              row["counted"] is False and row["exclusion_reason"] == "missing_product_attribution",
              str(row["exclusion_reason"]))
    pro_text = _candidate(title, f"Acrobat Pro {VER} will not save fillable forms; the save fails every time.",
                          "Acrobat Reader")
    check("C9 the category never overrules the text: an explicit Pro report in the Reader forum stays Pro",
          _row(rec_p, pro_text)["counted"] is True and _row(rec_r, pro_text)["exclusion_reason"] == "wrong_product")
    check("C10 category keys are compared case- and space-insensitively",
          ac.acrobat_category_attribution("  ACROBAT   reader ", "x", R) == ("edition", None))
    row = _row(rec_r, _candidate(title, "Since the last update our fillable forms will not save.", "Acrobat Reader"))
    check("C11 later gates still apply: no exact build -> missing_exact_patch_version_match",
          row["exclusion_reason"] == "missing_exact_patch_version_match", str(row["exclusion_reason"]))
    sibling = PatchRecord(R, SIBLING, rec_r.path, "2026-11-02T00:00:00Z", "current", "Adobe Acrobat Reader")
    row = _row(sibling, _candidate("Rolled back", f"Forms broke on {VER}, so I went back to {SIBLING} and it works fine there.",
                                   "Acrobat Reader"))
    check("C12 later gates still apply: the build named as the working one is not counted on it",
          row["counted"] is False and row["exclusion_reason"] in {
              "version_named_but_working", "version_named_but_rollback_target",
              "multiple_builds_named_target_not_blamed"}, str(row["exclusion_reason"]))
    row = _row(rec_r, _candidate("How do I", f"How do I change the default zoom in {VER}?", "Acrobat Reader"))
    check("C13 later gates still apply: a how-to question is not a report",
          row["exclusion_reason"] == "not_a_real_issue_report", str(row["exclusion_reason"]))
    old = _row(rec_r, _candidate(title, body, "Acrobat Reader", date="2026-11-01"))
    check("C14 later gates still apply: a post dated before the release is refused",
          old["counted"] is False, str(old["exclusion_reason"]))
    # Levels 2/3 re-derive the edition from the TEXT. A category-only post that failed the build gate
    # must not reach the published tiers through the category: the tier authority still refuses it.
    refused = _row(rec_r, _candidate(title, "Since the last update our fillable forms will not save.", "Acrobat Reader"))
    tier_reason = at._authority_refusal(refused, "Since the last update our fillable forms will not save.",
                                        product_id=R, safety=ac)
    check("C15 Levels 2/3 do not inherit the category: the tier authority refuses a text with no product",
          tier_reason == "missing_product_attribution", tier_reason)


def _forum_rules_out(rec_r: PatchRecord, rec_p: PatchRecord) -> None:
    print("F  the forum rules out the other edition for the shared-build fallback")
    acro_url = URL.replace("questions-12", "questions-9")
    # The text path: the author wrote bare "Adobe Acrobat", which the shared-build rule used to place
    # on both editions. Filed in the paid "Acrobat" forum, it is not a Reader report.
    paid = f"Adobe Acrobat {VER}: Create PDF from Scanner hangs and the scanner stays locked until I restart."
    for cat, ok_pid, ok_rec, no_rec, label in (
            ("Acrobat", P, rec_p, rec_r, "Acrobat forum"),
            ("Acrobat Reader", R, rec_r, rec_p, "Acrobat Reader forum")):
        cand = _candidate("Scanner hangs", paid, cat, url=acro_url)
        kept, refused = _row(ok_rec, cand), _row(no_rec, cand)
        check(f"F1 bare 'Adobe Acrobat' text in the {label}: counted on {'Pro' if ok_pid == P else 'Reader'} "
              "by the shared-build rule",
              kept["counted"] is True and kept.get("matched_product_alias") == "acrobat (shared DC build)",
              f"{kept.get('exclusion_reason')} {kept.get('matched_product_alias')}")
        check(f"F2 bare 'Adobe Acrobat' text in the {label}: the other edition is wrong_product, not counted",
              refused["counted"] is False and refused["exclusion_reason"] == "wrong_product",
              str(refused["exclusion_reason"]))
    # The reviewer's reproduction, as a synthetic sentence: no product word at all, Acrobat forum.
    edit = _candidate("Edit tool crashes", f"Since {VER} the Edit PDF tool crashes every time I add a text box.",
                      "Acrobat", url=acro_url)
    row = _row(rec_r, edit)
    check("F3 category path: an Acrobat-forum post with no product word is not counted on Reader",
          row["counted"] is False and row["exclusion_reason"] == "wrong_product", str(row["exclusion_reason"]))
    for cat in (None, "", "Acrobat SDK", "Adobe Acrobat Sign"):
        cand = _candidate("Scanner hangs", paid, cat, url=acro_url)
        both = [_row(rec, cand) for rec in (rec_r, rec_p)]
        check(f"F4 bare 'Adobe Acrobat' with category {cat!r}: nothing ruled out, counted on both as before",
              all(r["counted"] is True and r.get("matched_product_alias") == "acrobat (shared DC build)"
                  for r in both), " / ".join(str(r.get("exclusion_reason")) for r in both))
    named = _candidate("Forms crash", f"Acrobat Reader {VER} crashes when I open any fillable form.", "Acrobat",
                       url=acro_url)
    row = _row(rec_r, named)
    check("F5 text that names Reader still counts on Reader when filed in the Acrobat forum (text wins)",
          row["counted"] is True and row.get("matched_product_alias") == "acrobat reader",
          f"{row.get('exclusion_reason')} {row.get('matched_product_alias')}")
    check("F6 the rule is the forum's, compared case- and space-insensitively",
          ac.acrobat_forum_rules_out("  ACROBAT ", R) and ac.acrobat_forum_rules_out("acrobat  reader", P)
          and not ac.acrobat_forum_rules_out("Acrobat", P) and not ac.acrobat_forum_rules_out("Acrobat Reader", R)
          and not ac.acrobat_forum_rules_out("Acrobat SDK", R) and not ac.acrobat_forum_rules_out(None, R))
    # Levels 2/3: an Acrobat-forum post that blames the update without the build is refused on Reader
    # at Level 1 as the other edition, and the tier authority never recovers that reason.
    text = "Adobe Acrobat: since the last update Create PDF from Scanner hangs every time."
    refused = _row(rec_r, _candidate("Scanner hangs", text, "Acrobat", url=acro_url))
    tier_reason = at._authority_refusal(refused, text, product_id=R, safety=ac)
    check("F7 a Reader refusal from the forum rule does not reach Levels 2/3 on Reader",
          refused["exclusion_reason"] == "wrong_product" and tier_reason == "wrong_product",
          f"{refused['exclusion_reason']} / {tier_reason}")


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
