"""The ONE install/wait/avoid decision for a patch.

WHY THIS MODULE EXISTS. A patch page carried two decision-shaped statements produced by two
independent generators. `2026-04-14-davinci-resolve-21-public-beta-1.md` published

    update_decision_label:     "WAIT for production systems"      <- rendered as "AUXSAYS verdict"
    quick_verdict:             "WAIT for production systems: ..."
    update_consensus_summary:  "AVOID for production: ..."        <- rendered as "Evidence summary"

on the same record, and both reached readers: the detail page renders the verdict, the patch feed
renders the summary. A page cannot tell one reader to WAIT and another to AVOID.

It was not one record. Measured over the corpus at fef76436, ten records carried more than one
distinct decision phrase: eight OBS records said "TEST FIRST" in the verdict and "WAIT" in the
summary, the DaVinci beta said WAIT versus AVOID, and Premiere 26.2 (hand-authored, promoted by
nothing) says "WAIT for production systems" beside "WAIT".

THE CAUSE. `apply_consensus_to_records._record_coherence_fields` chose the verdict per product,
while `_public_summary` called `_recommendation_prefix`, which chose again from sentiment -- with
its own copy of the beta rule. A third copy lived in `build_consensus_from_evidence`. Three
implementations of one policy, free to disagree, and they did.

THE RULE. This function is the only place a decision is chosen. The verdict, the summary prefix and
anything else that names an action all read it. Supporting prose may still add nuance -- the beta
record still tells production editors to avoid it on active projects -- but nuance is a
QUALIFICATION of the decision, never a second decision.

WHICH DECISION THE BETA GETS, and why it is derived rather than preferred: of the five
decision-bearing fields on that record, four already said WAIT (`update_decision_label`,
`quick_verdict`, `update_decision_body`, `practical_recommendations`); only the summary prefix said
AVOID, and the avoid-on-active-projects sentence survives verbatim in `_affected_workflow_sentence`.
So the policy already in force is "wait before installing, and do not put it on active projects",
which is one decision plus a qualification -- not two decisions.

WHAT MOVES, STATED PLAINLY. Every one of the ten was already incoherent, but they do not all move
in the same direction, and the OBS half is the half that gets MORE permissive:

  * DaVinci 21 Public Beta 1: the feed summary goes AVOID -> WAIT for production systems. Stricter
    in wording than the verdict it now matches? No -- softer than the summary it replaces. The
    verdict does not move.
  * Eight OBS records: the feed summary goes WAIT -> TEST FIRST, following the verdict those pages
    have always shown. On `2026-04-21-obs-studio-32-1-2.md` that is 97 negative reports whose feed
    line now invites testing. This is what the deterministic policy says (maintained OBS build ->
    TEST FIRST), which is why it is here; it is not a judgement that OBS got safer.
  * Premiere 26.2 is hand-authored, carries hand commits, and is promoted by NO lane -- the
    scheduled lane's comment says it "is deliberately absent and must stay absent" (PR #77 restored
    those keys by hand after a scoped write reverted them). Its two phrasings, "WAIT for production
    systems" and "WAIT", name the SAME action, so it is a phrasing variant rather than a
    contradiction, and it stays as it is. Nothing here will repair it, by design.

A related consequence worth naming: for the four policy products the summary prefix no longer
responds to evidence sentiment at all, because the verdict never did. Sentiment still drives
`update_consensus_label`, the feed pill, the feed ordering and the home-page dot -- none of which
this module touches.

THE AVOID RUNG, AND THE POLICY ITSELF, CHANGED IN GROWTH-3. The product and sentiment branches
described above are gone: they made 233 of 235 report-bearing pages WAIT on 2026-11-06, which the
owner's verdict policy (decisions 1-3, 2026-11-06) retired. The policy now lives in `decide` at the
end of this module -- an official withdrawal (AVOID), Microsoft's monthly security classification
(SECURITY UPDATE), a reviewed and still-supported reason entry (WAIT / TEST FIRST), else
INSUFFICIENT DATA -- and AVOID is reachable again, but only from a verified lifecycle entry.
The history above is kept because it explains why one function, not three, decides.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

# Three leaves of `lib`, standard library only: the report-URL identity every count and live check uses, the
# vocabularies a row must carry to be published, and the stored duplicate-group fact of a row (G68). None
# imports the collector package.
from . import assessment_output, evidence_facts, forum_policy
from .evidence_classification import VALID_SENTIMENTS, VALID_SEVERITIES
from .source_segments import report_url_key

INSUFFICIENT_DATA = "INSUFFICIENT DATA"

# ---------------------------------------------------------------------------------------------
# THE CANONICAL VOCABULARY. Exactly eight production verdicts, MOST CAUTIONARY FIRST.
#
# The order IS the policy: the index is the risk rank the row emitter publishes as
# `data-verdict-rank`, and the sort JS orders that number rather than re-reading the words. Moving
# an entry changes what the product recommends, so it is moved here or nowhere.
# ---------------------------------------------------------------------------------------------
RISK_ORDER: tuple[str, ...] = (
    "AVOID",
    "WAIT",
    "TEST FIRST",
    "SECURITY UPDATE",
    "SAFE ENOUGH",
    "OFFICIAL ONLY",
    INSUFFICIENT_DATA,
    "MANUAL WATCH",
)
CANONICAL_DECISIONS = frozenset(RISK_ORDER)

# An unrecognised label sorts LAST and stays visible. Not 0: a phrase nobody has classified must
# never inherit the rank of the most cautionary verdict, and must never be hidden either.
UNKNOWN_RANK = 99

# LEGACY PHRASINGS. Recognised, never produced. They exist in records written before the
# vocabulary was fixed, and they must keep resolving to an action so conflict detection, audits
# and the template fallback all read an old record the same way a new one.
#
# "SECURITY UPDATE, TEST FIRST" names two of them; its ACTION is TEST FIRST, the more cautionary
# of the pair and the one that tells the reader what to do. That also matches the rank the site
# has always given it -- the Liquid `contains` chain reaches TEST FIRST first -- so recognising it
# here changes no published ordering.
LEGACY_ALIASES: dict[str, str] = {
    "AVOID for production": "AVOID",
    "WAIT for production systems": "WAIT",
    "SAFE ENOUGH to test": "SAFE ENOUGH",
    "SECURITY UPDATE, TEST FIRST": "TEST FIRST",
}

# The RECOGNISER: everything a field may legitimately open with. Wider than what this module
# produces, on purpose -- a word the authority cannot produce is still a word the site has to be
# able to read.
DECISIONS = frozenset(CANONICAL_DECISIONS | set(LEGACY_ALIASES))

# Which ACTIONS invite the reader to put the build on a machine. A POSITIVE list, so a decision
# phrase nobody has thought about yet defaults to cautious rather than to "go ahead".
#
# Keyed on the canonical action, not on phrasings, so the legacy "SAFE ENOUGH to test" is admitted
# through `action_of` instead of needing its own entry here. Listing phrasings is how a set like
# this falls behind the vocabulary.
#
# Supporting prose asks this before offering an installation. "Most users can test the update"
# under a WAIT verdict is a second, quieter recommendation -- the same defect as a second verdict,
# in a sentence that carries no colon.
INVITES_TESTING = frozenset({"SAFE ENOUGH", "TEST FIRST"})

_BETA_RE = re.compile(r"\b(?:public\s+)?beta\b|b\d+\b", re.I)

# Literals, not imports. `lib` is a leaf: pulling WINDOWS_PRODUCT_ID from patch_collectors.base
# would make the decision policy depend on the whole collector package, which imports lib itself.
# test_patch_decision_authority pins these against the canonical constant instead, so the
# duplication cannot drift silently.
DAVINCI = "blackmagic-davinci"
OBS = "obs-studio"
WINDOWS = "microsoft-windows-11"
PREMIERE = "adobe-premiere-pro"


def version_is_beta(version: str) -> bool:
    """Is this version string a beta / preview / release-candidate build?

    One definition, shared. It used to exist twice -- `_davinci_version_is_beta` in
    apply_consensus_to_records and `version_is_beta` in build_consensus_from_evidence -- which is
    how a beta could be judged by one rule in the verdict and another in the summary.
    """
    return bool(_BETA_RE.search(str(version or "")))


def permits_testing(decision: str) -> bool:
    """May supporting prose invite the reader to install or test this build?

    Asked of the ACTION, so a record still carrying the legacy "SAFE ENOUGH to test" answers the
    same as one carrying canonical "SAFE ENOUGH".
    """
    return action_of(decision) in INVITES_TESTING


_LONGEST_FIRST = tuple(sorted(DECISIONS, key=len, reverse=True))


def action_of(decision: str) -> str:
    """The instruction a decision phrase gives, with phrasing collapsed to the canonical action.

    Two fields saying "WAIT" and "WAIT for production systems" are one decision in two registers;
    "WAIT" against "TEST FIRST", or "AVOID" against "WAIT", are two instructions to the same
    reader. Anything auditing a record for coherence has to know the difference.

    AN UNRECOGNISED PHRASE IS RETURNED UNCHANGED, and that is the fail-safe direction. Collapsing
    it to "" would make it invisible to the conflict check in qa_patch_records, so a record whose
    summary opened with an unvetted decision word would read as coherent. Returned as itself it
    stays a DISTINCT action, so pairing it with a canonical one is still reported as a conflict.
    What it never does is acquire a canonical action it was not given.
    """
    text = str(decision or "").strip()
    return LEGACY_ALIASES.get(text, text)


def is_canonical(decision: str) -> bool:
    """Is this exactly one of the eight canonical production verdicts?"""
    return str(decision or "").strip() in CANONICAL_DECISIONS


def risk_rank(decision: str) -> int:
    """Position in RISK_ORDER, most cautionary first; UNKNOWN_RANK for anything unrecognised.

    Legacy phrasings rank as the action they name, so an old record sorts beside a new one. This
    is the normative definition that `_includes/patch-table-row.html` mirrors when it emits
    `data-verdict-rank`; test_patch_decision_authority pins the two against each other.
    """
    action = action_of(decision)
    try:
        return RISK_ORDER.index(action)
    except ValueError:
        return UNKNOWN_RANK


_SCOPE_PREFIX_RE = re.compile(r"^(?:if|when|for) [^\s:][^:]*$")


def leading_decision(text: str) -> str:
    """The decision a field opens with, as a reader sees it: `PHRASE:` at the start, else "".

    Longest match first, so "WAIT for production systems:" is never read as "WAIT".

    A SCOPED lead is the same decision: GROWTH-3 stores "WAIT if you use macOS 27.2: ..." so the
    feed never prints a verdict without the setup it applies to, and that field still opens with
    WAIT. The scope must read the way a reason entry's scope reads ("if/when/for ...", no colon),
    so a vendor title that merely begins with a decision word is not mistaken for one. The
    volume-based precaution's lead, "WAIT Volume-based precaution:" (G87), is WAIT too -- that exact
    label and no other.
    """
    body = str(text or "")
    if body.startswith(VOLUME_LEAD + ":"):
        return WAIT
    for phrase in _LONGEST_FIRST:
        if body.startswith(phrase + ":"):
            return phrase
    for phrase in _LONGEST_FIRST:
        if body.startswith(phrase + " ") and ":" in body:
            head = body.split(":", 1)[0]
            if _SCOPE_PREFIX_RE.match(head[len(phrase) + 1:]):
                return phrase
    return ""


# ---------------------------------------------------------------------------------------------
# GROWTH-3: THE VERDICT POLICY (owner decisions 1-3, 2026-11-06).
#
# A verdict is a pure function of STORED FACTS, decided here and nowhere else:
#
#   R1  AVOID            an applicable official withdrawal for new installations (the lifecycle
#                        file; one verified entry today, KB5079391)
#   R2  SECURITY UPDATE  Microsoft's own classification of the exact update as a monthly security
#                        release (release-health update type "YYYY-MM B", stored on the record).
#                        User reports never override it; reviewed reasons only add a warning panel
#   R3V WAIT             a VOLUME-BASED PRECAUTION (G87, below): 30 or more accepted patch-specific
#                        reports with 30 or more unique report URLs, on a product whose projections the
#                        lanes maintain. Since AUX-134 `assess` runs at 30 counted reports and PUBLISHES the
#                        basis of this WAIT. The WAIT itself is unchanged: 30 counted separate reports on
#                        such a product with no limiting fact still give it on the count alone (the
#                        owner-approved volume-based WAIT of 2026-11-22; whether that stays is owner
#                        decision D1, pending). It outranks R3-R5 whenever it is at least as cautious; the
#                        reviewed entries R3/R4 would have printed stay visible beneath it
#   R3  WAIT             a reviewed `regression` reason entry that is supported by counted rows
#   R4  TEST FIRST       a reviewed corroboration reason entry that is supported by counted rows
#   R5  INSUFFICIENT DATA, the reported problems disclosed (reports, no supported reason)
#   R6  INSUFFICIENT DATA (no reports, no official fact)
#
# WHAT IS NEVER AN INPUT. Sentiment (`update_consensus_label`), `issue_theme`, `severity`, maturity,
# collection health (`evidence_method_health.yml`, the monitoring notice), `update_status` and the
# clock. `decide` does not accept them, so no negative tone can make a WAIT (G3-D3), no theme-derived
# severity can (G3-D12), no collector outage can add or remove one, and nothing becomes SAFE ENOUGH
# because time passed or complaints stopped (G3-D2). SAFE ENOUGH, OFFICIAL ONLY and MANUAL WATCH stay
# canonical (recognised, ranked) but this policy produces none of them: no positive evidence is
# collected.
#
# THE ONE COUNT THAT IS AN INPUT (G87, owner amendment of 2026-11-21 to the 2026-11-06 policy). Until
# G87 no count could make a WAIT (G3-D4). The owner amended that for one rule: a page whose canonical
# counted population reaches VOLUME_MIN_REPORTS accepted patch-specific reports with VOLUME_MIN_UNIQUE_URLS
# unique report URLs gets a WAIT labelled "Volume-based precaution" (reason high_report_volume). It is a
# provisional policy constant, not a statistical claim: it says the volume of accepted reports warrants
# caution, never that one defect is confirmed or how often installations fail. The count is read ONLY
# from `counted_rows`, the page's population as lib.report_counts.counted_evidence_rows returns it --
# the same rows every public count uses -- never from a record's stored update_report_count, which can
# lag. Every other count rule still stands: the live rung (maturity.LIVE_MIN_ACCEPTED_REPORTS, 33) and
# the evidence-strength ladder are untouched, and a count below the volume minimum still decides nothing.
#
# THE TEMPLATES DO NOT DECIDE A REASONED VERDICT. WAIT, TEST FIRST and a security page's warning
# panel rest on reason entries that only Python can validate (counted rows, distinct reporters, a
# verbatim official confirmation). `build_verdict_projection.py` runs `decide` for every page at
# deploy, before QA and before Jekyll, and writes the result -- verdict, scope, line, panel -- to
# `_data/verdict_projection.yml` (lib/verdict_projection). `_includes/patch-verdict-gate.html` READS
# that row and prints it; it never evaluates an entry. The OFFICIAL verdicts travel the same way:
# the projection carries a row for every AVOID and SECURITY UPDATE page too (with its line, and
# AVOID's recommendations), so a zero-report security update -- which no writer touches -- still
# reads SECURITY UPDATE, and the gate re-derives nothing. Until review 2 it read the lifecycle file
# and parsed the release type itself (`slice` + `plus: 0`), and printed AVOID / SECURITY UPDATE
# where `decide` did not (LOW-1). No row, or no projection: INSUFFICIENT DATA, no panel (fail
# closed). `qa_patch_records --publish-strict` errors when the projection a deploy built disagrees
# with `decide` on any page, and test_growth3_verdict_policy pins the gate against Python over the
# whole corpus. (Round 0 mirrored the support rule in Liquid with a URL-only check, which published
# a WAIT that `decide` refused: GROWTH-3 review 1, D2.)
# ---------------------------------------------------------------------------------------------
SECURITY_UPDATE = "SECURITY UPDATE"
AVOID = "AVOID"
AVOID_SCOPE = "for new installations"
WAIT = "WAIT"
TEST_FIRST = "TEST FIRST"

# ---------------------------------------------------------------------------------------------
# G87: THE VOLUME-BASED PRECAUTION (owner-approved 2026-11-21; provisional policy constant, not a
# statistical claim). A WAIT with reason code high_report_volume, printed with the label below in the
# place every surface prints a verdict's scope. Eligibility, ALL required (`volume_problems` names each
# failure):
#   * the product is one whose projections the lanes rebuild and retract (VOLUME_PRODUCTS, the literal copy of
#     report_counts.CONSENSUS_PROMOTION_PRODUCTS pinned to it by test: ten products today);
#   * at least VOLUME_MIN_REPORTS counted rows in the page's canonical population (`counted_rows`);
#   * at least VOLUME_MIN_UNIQUE_URLS distinct report URLs among them (source_segments.report_url_key, the
#     identity every count and the live check use), and no report cited twice;
#   * every row publishable: the live gate's condition (e) per row (`publishable_row`, which
#     live_eligibility uses too), so the population can be printed under the publish-strict gate;
#   * at least VOLUME_MIN_INDEPENDENT SEPARATE reports (`independent_reports`, AUX-134): rows that carry one
#     stored excerpt are one reporter, a row with an EMPTY stored excerpt stands on its report link, and a row
#     whose stored fact is unavailable fails the page closed (QA names that page: `facts_withheld_volume`);
#   * the record is not officially identified as a security update outside Windows (`security_identified`).
# NOT an input: collection health. A blocked or stale collector changes the monitoring notice only; the
# accepted rows it already collected still count (GPT C3). Also not an input: maturity (live or pilot),
# sentiment values, themes, severity values and the clock. Recomputed from scratch every build; no state.
#
# PRECEDENCE. An official withdrawal (R1 AVOID) and Microsoft's monthly security classification (R2
# SECURITY UPDATE) always win, and so does an official security identification outside Windows (the
# volume rule does not apply there). Otherwise the volume WAIT is the PRIMARY verdict whenever it is at
# least as cautious as what the reviewed entries would print (RISK_ORDER): it replaces INSUFFICIENT DATA,
# supersedes a reviewed TEST FIRST, and stands beside an equally cautious reviewed WAIT. Those reviewed
# entries stay in `reasons` and are printed beneath it with their own scope and wording ("Also WAIT if you
# use macOS 27.2: ..."), never rewritten as a universal regression.
# ---------------------------------------------------------------------------------------------
VOLUME_REASON_CODE = "high_report_volume"
VOLUME_LABEL = "Volume-based precaution"
VOLUME_RULE = "R3V"
VOLUME_MIN_REPORTS = 30
VOLUME_MIN_UNIQUE_URLS = 30
# AUX-134: the same number, read as SEPARATE reports (`independent_reports`): rows that carry one stored
# excerpt are one reporter posting twice, exactly as the reviewed reasons' distinct-reporter rule reads them.
VOLUME_MIN_INDEPENDENT = 30
# The limit code for a page whose counted reports are all forum posts (lib.forum_policy): see volume_problems.
FORUM_ONLY_LIMIT = "forum_only_reports"
# report_counts.CONSENSUS_PROMOTION_PRODUCTS, as literals (the module comment above DAVINCI says why);
# test_volume_precaution pins the two sets equal.
VOLUME_PRODUCTS = frozenset({"microsoft-powerpoint", "microsoft-windows-11", "obs-studio", "adobe-acrobat-pro",
                             "adobe-acrobat-reader", "microsoft-teams", "adobe-premiere-pro", "comfyui",
                             "nvidia-geforce-game-ready", "nvidia-studio-driver"})
# The volume WAIT's line, ONE copy. "{n}" is the canonical count; the reviewed entries follow it as "Also ...".
VOLUME_BODY = ("{n} accepted patch-specific problem reports. "
               "AUXSAYS recommends delaying this version unless you need its changes. "
               "AUXSAYS recommends waiting because of the volume of accepted problem reports, not because one "
               "widespread defect has been confirmed. "
               "These reports do not establish how likely the update is to cause problems on your system. "
               "Next step: If your current version works, consider keeping it while you review known issues and "
               "available alternatives. A newer version is not necessarily safer.")
VOLUME_LEAD = f"{WAIT} {VOLUME_LABEL}"
# The structured fields that already mark a record as an officially identified security update outside
# Windows (the same four _includes/patch-decision.html reads for its security-sensitive wording).
SECURITY_FLAG_FIELDS = ("security_sensitive", "update_security_sensitive")
SECURITY_SOURCE_FIELDS = ("official_patch_notes_source_type", "official_source_type")
SECURITY_SOURCE_TYPE = "security_advisory"


def publishable_row(row: dict[str, Any] | None) -> bool:
    """May this counted row be printed as a citation? The live gate's condition (e), per row, and the one copy
    of it (lib/live_eligibility delegates here): an http(s) URL, a source date that did not fail, and a
    sentiment and severity inside the writer's vocabularies. Reads whether a value is IN a vocabulary, never
    which one it is, so no sentiment or severity can select a verdict."""
    r = row or {}
    url = str(r.get("source_url") or "").strip().lower()
    return (url.startswith(("http://", "https://"))
            and r.get("source_date_pass") is not False
            and str(r.get("sentiment") or "").strip().lower() in VALID_SENTIMENTS
            and (str(r.get("severity") or "").strip().lower() or "low") in VALID_SEVERITIES)


def security_identified(record: dict[str, Any] | None) -> bool:
    """Is this record officially identified as a security update by the structured fields the site already
    stores (a security flag, or an official source that is a security advisory)? Windows' monthly releases
    are decided by R2 instead; this covers every other product, where the volume WAIT must never override one."""
    rec = record or {}
    return (any(rec.get(field) is True for field in SECURITY_FLAG_FIELDS)
            or any(_text(rec.get(field)) == SECURITY_SOURCE_TYPE for field in SECURITY_SOURCE_FIELDS))


def volume_problems(record: dict[str, Any] | None, counted_rows: Any = ()) -> list[str]:
    """Why this page does NOT get the volume-based precaution; [] when it does. Every condition is evaluated,
    so a diagnostic names all of them."""
    rec = record or {}
    rows = [r for r in (counted_rows or ()) if isinstance(r, dict)]
    problems: list[str] = []
    if _text(rec.get("product_id")) not in VOLUME_PRODUCTS:
        problems.append("not_promotion_product")
    if len(rows) < VOLUME_MIN_REPORTS:
        problems.append(f"below_volume_reports:{len(rows)}")
    keys = [report_url_key(str(r.get("source_url") or "")) for r in rows]
    unique = {k for k in keys if k}
    if len(unique) < VOLUME_MIN_UNIQUE_URLS:
        problems.append(f"below_volume_unique_urls:{len(unique)}")
    if len(set(keys)) != len(keys):
        problems.append("duplicate_citation_urls")
    unpublishable = sum(1 for r in rows if not publishable_row(r))
    if unpublishable:
        problems.append(f"unpublishable_rows:{unpublishable}")
    independent, unavailable = independent_reports(rows)
    if unavailable:
        problems.append(f"report_facts_unavailable:{unavailable}")
    elif independent < VOLUME_MIN_INDEPENDENT:
        problems.append(f"below_independent_reports:{independent}")
    if security_identified(rec):
        problems.append("officially_identified_security_update")
    # FORUM REPORTS ALONE NEVER RAISE A VERDICT (owner decision of 2026-12-12, point 3): the count and the
    # stored weighing of a page whose every counted report is a forum post support no recommendation. Not a
    # scope-only limit, so it also keeps a provisional R3P/R4P result off the page. A vendor-documented known
    # issue IS the vendor's confirmation, so `assess` lifts this limit where one is declared (forum_limit).
    if forum_policy.forum_only(rows):
        problems.append(FORUM_ONLY_LIMIT)
    return problems


def independent_reports(counted_rows: Any = ()) -> tuple[int, int]:
    """(independent, unavailable): how many of the page's counted rows stand as SEPARATE reports, and how many
    rows could not be compared at all.

    The distinct-reporter rule the reviewed reasons already use (lib.verdict_reasons.support_problems), applied
    to the whole page: a distinct report URL each, and rows that carry the SAME stored excerpt are one reporter
    posting twice. The excerpt comparison reads the structured fact written with the row
    (lib.evidence_facts.duplicate_group_key), never the stored text, and never rebuilds it: a row whose fact is
    missing, malformed, of an unknown version or computed under another rule is `unavailable`, and a page with
    any such row has not shown that its reports are separate (fail closed). Thirty copies of one complaint are
    not thirty reports; this says nothing about whether separate reports describe one problem.

    AN EMPTY STORED EXCERPT PROVES NOTHING EITHER WAY (review round 1, F3). The excerpt fact can only show
    DUPLICATION: two rows with the same text are one reporter. A row whose stored excerpt is empty has no text
    to compare, so it is neither merged with another row (two reports without stored text are not shown to be
    one reporter) nor dropped: it stands on its own report link, as every row did before this condition
    existed. ONE rule for every mix: separate reports = distinct non-empty excerpts + rows with an empty
    excerpt, never more than the distinct report links. (The first version counted the empty rows only when
    EVERY row was empty: sixty links of which fifty-nine had no stored text were read as one report.)"""
    rows = [r for r in (counted_rows or ()) if isinstance(r, dict)]
    urls = {k for k in (report_url_key(str(r.get("source_url") or "")) for r in rows) if k}
    groups: set[str] = set()
    uncompared = unavailable = 0
    for r in rows:
        try:
            key = evidence_facts.duplicate_group_key(r)
        except evidence_facts.FactUnavailable:
            unavailable += 1
            continue
        if key is None:
            uncompared += 1
        else:
            groups.add(key)
    return min(len(urls), len(groups) + uncompared), unavailable


def facts_withheld_volume(decision: "Decision | None") -> int:
    """How many counted rows without a readable stored fact are the ONLY thing that keeps the volume-based
    WAIT off this page; 0 when it is not withheld, or not for that reason alone (review round 1, F4).

    `independent_reports` fails a page closed on one such row, so a facts rule change that has not been
    migrated (migrate_evidence_facts.py --write) takes the volume WAIT off every page at once. The page says so
    in its limiting evidence; this lets QA say it too, under its own code, instead of leaving it to be inferred
    from a store-wide `evidence_facts_*` warning. Never true where an official fact decides the page."""
    found = getattr(decision, "assessment", None)
    if found is None or found.basis not in (BASIS_REVIEWED, BASIS_LIMITED) or len(found.limits) != 1:
        return 0
    code, _, number = found.limits[0].partition(":")
    return int(number) if code == "report_facts_unavailable" and number.isdigit() else 0


def vendor_known_issue(record: dict[str, Any] | None, line_status: Mapping[str, Any] | None = None) -> bool:
    """Whether the record's vendor has documented a known issue for THIS exact release, read exactly as the
    writers store it (G85 consumer contract, AUX-125): `official_notes_known_issue: declared` (official release
    notes) or `official_known_issues_present: true` (Windows Release Health). An absent field never means "no
    known issue"; it only means none is declared. The one copy: lib.evidence_overview delegates here."""
    rec = record or {}
    if _text(rec.get("official_notes_known_issue")) == "declared":
        return True
    if _text(rec.get("product_id")) == WINDOWS:
        # Windows Release Health is published per VERSION: only the applicability authority says whether an active
        # issue applies to this build (release_health_issue_applies); the frozen per-record flag is never read.
        return release_health_issue_applies(rec, line_status)
    return rec.get("official_known_issues_present") is True

def vendor_issue_scope(record: dict[str, Any] | None,
                       line_status: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """What a vendor publishing known issues per VERSION lists for this record's BUILD (Windows Release Health:
    build_issue_counts, the authority vendor_known_issue reads), or None (other products, or no readable roll-up of
    the record's own line). The assessment's vendor line states these counts (vendor_issue_line)."""
    rec = record or {}
    if _text(rec.get("product_id")) != WINDOWS:
        return None
    return build_issue_counts(rec, line_status)


# ASCII ONLY (PR-A2 review, LOW-2, probe P3). Without re.ASCII, `\d` matches any Unicode digit and
# int() reads it, so a preview page whose release type was rewritten with full-width or Arabic-Indic
# digits and a " B" decided SECURITY UPDATE. Now such a value is not a release type; its shape still
# marks it as meant to be one, so release_type_problem names it (windows_update_type_malformed).
_MONTHLY_SECURITY_RE = re.compile(r"^(\d{4})-(\d{2}) B$", re.ASCII)
_PREVIEW_RE = re.compile(r"^(\d{4})-(\d{2}) D$", re.ASCII)
# Every release-health type a Windows record stores today: monthly security "B", preview "D",
# out-of-band "OOB" (43 / 32 / 21 records; the 97th carries the writer default "official-source").
_RELEASE_TYPE_RE = re.compile(r"^(\d{4})-(\d{2}) (?:B|D|OOB)$", re.ASCII)
# A value that opens like one ("YYYY-") or ends with one of its type codes is MEANT to be one.
# NOT ASCII-only, on purpose (G35-04 review 2, LOW-6): this detector decides only whether a value the
# strict patterns above refuse is REPORTED, so it must see the shape in any script. With re.ASCII here
# too, full-width digits with a full-width "B" (U+FF22), full-width digits with an ideographic space
# (U+3000) before "B", and Arabic-Indic digits with a full-width "B" matched neither the strict pattern
# nor this one: a real B page lost SECURITY UPDATE with QA silent. It reads `_release_type_shape(raw)`,
# the NFKC form, so full-width forms (the hyphen U+FF0D and the letter too) show the shape they
# imitate; Unicode `\d` and `\s` cover what NFKC leaves alone (Arabic-Indic digits and letters).
# test_growth3_verdict_policy G3-Q8 carries every one of these values.
_RELEASE_TYPE_SHAPED_RE = re.compile(r"^\s*\d{4}\s*-|\s(?:B|D|OOB)\s*$")


def _release_type_shape(raw: str) -> str:
    """The form `_RELEASE_TYPE_SHAPED_RE` reads: NFKC (full-width digits, hyphen, letters and the
    ideographic space become their ASCII look-alikes). Never used to ACCEPT a value: the strict
    patterns always read the raw text."""
    return unicodedata.normalize("NFKC", raw)

# Public wording, ONE copy. The gate include renders these exact strings; the corpus test compares
# every rendered page body with what the writer stored.
OTHER_SETUPS = "Other setups: no problem is independently reported yet; the individual reports are listed below."
TEST_FIRST_TRY = "Try it on a non-critical machine or a copy of your work first."
TEST_FIRST_INSTALL = "Install it on one machine first before rolling it out more widely."
# HISTORICAL WORDING. A release that a later release on its own track has superseded keeps its verdict, its scope
# and its finding; only the imperative is conditioned on a reader who still deploys or runs that exact version, so the
# page never tells a reader to act now on a release that is not the current one. Supersession is a fact of the tree
# (lib/evidence_overview.superseded_map: the same track-aware target as the newer-release note), never the clock and
# never collection health. decide() reads none of it.
TEST_FIRST_INSTALL_HISTORICAL = "If you still deploy this exact version, install it on one machine first."
TEST_BEFORE_RELYING = "test before relying on this update."
TEST_BEFORE_RELYING_HISTORICAL = "test before relying on it."
INSUFFICIENT_TAIL_ONE = "If it matches your setup, " + TEST_BEFORE_RELYING
INSUFFICIENT_TAIL_MANY = "If one matches your setup, " + TEST_BEFORE_RELYING
INSUFFICIENT_TAIL_ONE_HISTORICAL = "If you still run this version and it matches your setup, " + \
    TEST_BEFORE_RELYING_HISTORICAL
INSUFFICIENT_TAIL_MANY_HISTORICAL = "If you still run this version and one matches your setup, " + \
    TEST_BEFORE_RELYING_HISTORICAL
SECURITY_LEAD = ("Microsoft classifies this as a monthly security update and recommends keeping "
                 "supported systems updated.")
SECURITY_PANEL_LEAD = {
    "corroborated_install_problem": (
        "Security update - installation issues reported. Microsoft recommends keeping supported "
        "systems updated. Some users have reported installation failures on this build. Review the "
        "affected configurations and available fixes before deploying to critical systems."),
    "corroborated_issue": (
        "Security update - a problem is reported on some setups. Microsoft recommends keeping "
        "supported systems updated. Review the affected configuration before deploying to critical "
        "systems."),
    "regression": (
        "Security update - a confirmed problem affects some setups. Microsoft recommends keeping "
        "supported systems updated. Hold deployment only on the affected systems until a fix is "
        "available."),
    # G35-04: a vendor-confirmed serious defect (lib/verdict_reason_producer). Reached only while
    # PUBLIC_AUTO_ACTIVATION is on (TEMPORARY: off, pending the owner's approval).
    "vendor_confirmed_serious": (
        "Security update - Microsoft confirms a known issue on some setups. Microsoft recommends "
        "keeping supported systems updated. Hold deployment only on the affected systems until a fix "
        "is available."),
}
PANEL_KIND = {"corroborated_install_problem": "affected_configuration",
              "corroborated_issue": "affected_configuration",
              "regression": "deployment_caution",
              "vendor_confirmed_serious": "deployment_caution"}
# A vendor-confirmed reason may stand on a page with no user report, so its "other setups" line
# cannot point at reports listed below. Used only when every reason on the page is of that class and
# the page has no report (public_body).
OTHER_SETUPS_BY_CLASS = {
    "vendor_confirmed_serious": "Other setups: no problem is confirmed for them yet.",
}
PANEL_HEADING = {"affected_configuration": "Affected configuration",
                 "deployment_caution": "Deployment caution"}
# The Recommendations list under an AVOID verdict. ONE copy: the record writer stores it on a
# report-bearing page, and the verdict projection carries it for EVERY AVOID page, because the
# zero-count retraction removes the stored list from a page with no reports -- which is why the 24H2
# KB5079391 page (0 reports) printed none while 25H2 (1 report) did (GROWTH-3 review 2, LOW-4).
AVOID_RECOMMENDATIONS = (
    "If this device does not have this update yet, install the replacement update instead.",
    "Check Microsoft's known-issue and safeguard-hold list for the replacement before installing it.",
)
# The /updates/ feed card prints the page's line, but the card lists no reports under it, so a
# clause pointing at reports "listed below" is cut there (review 2, LOW-4). The patch page keeps
# it: its reports ARE listed below. `_includes/patch-feed-summary.html` applies these same pairs
# with Liquid's replace; test_growth3_verdict_policy pins the two over the corpus.
FEED_UNLISTED = (
    ("; the individual reports are listed below.", "."),
    ("; it is listed below.", "."),
    ("; they are listed below.", "."),
)


def _text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def is_monthly_security_update(record: dict[str, Any] | None) -> bool:
    """Microsoft's own classification, read from the stored release-health update type.

    "YYYY-MM B" is the monthly security release. Previews ("D") and out-of-band updates ("OOB")
    never inherit it: an OOB's security status is not in the stored data, and guessing it would be
    the inference the owner ruled out. Only Windows stores this field."""
    rec = record or {}
    if _text(rec.get("product_id")) != WINDOWS:
        return False
    match = _MONTHLY_SECURITY_RE.match(_text(rec.get("update_type")))
    return bool(match) and int(match.group(1)) >= 2000 and 1 <= int(match.group(2)) <= 12


def release_type_problem(record: dict[str, Any] | None) -> str:
    """Why a Windows record's stored release type cannot be read, or "".

    `decide` reads Microsoft's classification from `update_type` with one strict pattern, so a
    malformed value is never a SECURITY UPDATE: the page fails closed. Before GROWTH-3 review 2 the
    Liquid gate parsed the same field itself with `slice` and `plus: 0`, which reads "2026-3x B",
    "2026-+3 B" and "2026-1  B" as month numbers, and printed SECURITY UPDATE where Python did not
    (LOW-1). The gate now prints only the projection, so the page and `decide` agree; this names the
    value so QA reports it (`windows_update_type_malformed`, an ERROR under --publish-strict) instead
    of letting a security classification silently vanish.

    Only a value SHAPED like a release type (it opens "YYYY-" or ends " B" / " D" / " OOB") that
    fails the pattern is a problem. The writer's default "official-source" is not one, and an
    unrelated future word stays a fail-closed INSUFFICIENT DATA rather than a blocked lane."""
    rec = record or {}
    if _text(rec.get("product_id")) != WINDOWS:
        return ""
    raw = rec.get("update_type")
    if raw is None:
        return ""
    if not isinstance(raw, str):
        return f"update_type is a {type(raw).__name__} ({raw!r}), not a release-health type string"
    if not _RELEASE_TYPE_SHAPED_RE.search(_release_type_shape(raw)):
        return ""
    match = _RELEASE_TYPE_RE.match(raw.strip())
    if match and int(match.group(1)) >= 2000 and 1 <= int(match.group(2)) <= 12:
        return ""
    return (f"update_type {raw!r} is shaped like a release-health type but is not 'YYYY-MM B', "
            "'YYYY-MM D' or 'YYYY-MM OOB'")


def _release_context(record: dict[str, Any]) -> str:
    if is_monthly_security_update(record):
        return "It was a monthly security update."
    match = _PREVIEW_RE.match(_text(record.get("update_type")))
    if (_text(record.get("product_id")) == WINDOWS and match and int(match.group(1)) >= 2000
            and 1 <= int(match.group(2)) <= 12):
        return "It was an optional non-security preview update."
    return ""


def _lifecycle_order(entry: dict[str, Any]) -> tuple[str, str, str]:
    """Earliest verified first, then id, then the entry's whole content: a total order that file
    order never enters."""
    return (_text(entry.get("verified_at")), _text(entry.get("id")),
            repr(sorted((str(k), repr(v)) for k, v in entry.items())))


def lifecycle_for(record: dict[str, Any] | None, lifecycle: Any = ()) -> dict[str, Any] | None:
    """The applicable official withdrawal for this exact record, or None. Exact identity only: same
    product, same KB, and this record's own OS build listed. Never inferred from a newer number.

    EVERY MATCHING ENTRY IS READ (G94, AUX-131). The first match in file order used to win, so with a
    second entry for the same release (a later official statement about the same update) reordering
    the file changed the replacement KB and the source the page printed. Now the page rests on the
    EARLIEST verified matching entry (`verified_at` first; `id` only breaks a tie): an entry verified
    later never replaces one verified earlier, file order decides nothing, and the release stays
    withdrawn while any entry for it stands. "Earlier" is by `verified_at`, not by when an entry was
    added: a newly added entry with an earlier `verified_at` does take over the page's details."""
    rec = record or {}
    kb = _text(rec.get("target_kb"))
    build = _text(rec.get("target_build"))
    if not kb or not build:
        return None
    matches = [entry for entry in lifecycle or ()
               if (_text(entry.get("product_id")) == _text(rec.get("product_id"))
                   and _text(entry.get("kb")) == kb
                   and _text(entry.get("relationship")) == "withdrawn_for_new_installs"
                   and build in [_text(b) for b in entry.get("builds") or []])]
    return dict(min(matches, key=_lifecycle_order)) if matches else None


# ---------------------------------------------------------------------------------------------
# AUX-134: THE PROVISIONAL CONTEXTUAL RISK ASSESSMENT (owner order of 2026-11-23).
#
# G87 gave a page WAIT as soon as it held 30 accepted reports on a maintained product. The owner's order
# changes what the number IS: "a trigger to assess, not an automatic WAIT/AVOID verdict or statistically
# representative estimate of installer failure rate". So at ASSESSMENT_MIN_REPORTS counted reports `assess`
# RUNS, for every product and whatever the verdict turns out to be, and `decide` publishes the verdict it
# reached together with WHY (`basis`) or, when the evidence cannot support a recommendation, exactly which
# stored fact limits it (`limits`). It is the same authority and the same eight verdicts; no second rubric.
#
# WHAT IT READS. Only stored facts something already validates:
#   * the page's canonical counted population: how many reports, on how many separate report URLs, and how
#     many stand as separate reports (`independent_reports`, the G68 duplicate-group fact; NEW as a
#     condition: thirty rows carrying one stored excerpt are one reporter, not thirty reports);
#   * every other G87 condition, unchanged (`volume_problems`): a maintained product, no report cited twice,
#     every row publishable, no official security identification;
#   * the SUPPORTED reviewed reason entries (a confirmed regression, a corroborated problem) and the official
#     facts that outrank everything (a withdrawal, Microsoft's monthly security classification);
#   * the vendor's own known-issue declaration for this exact release (G85's stored field).
#
# WHAT IT DOES NOT READ, because no stored field is validated for it: severity and data loss (the stored
# `severity` is derived from the issue label), recurring problem themes (the stored labels are withheld on
# four products as wrong, lib/evidence_overview), affected platforms beyond a reviewed scope, and positive
# outcomes (none are collected; silence is not positive evidence). The published assessment says "Not
# established" for each of them instead of guessing. Collection health, sentiment, maturity and the clock are
# still not inputs: the monitoring status is its own axis on the page.
#
# THE RESULT. An official fact decides and the assessment says so. Otherwise, with no limit, the result is the
# risk-management WAIT the owner approved on 2026-11-21 (unchanged row: reason code high_report_volume, label
# "Volume-based precaution"), and its basis names what stands behind it: a reviewed problem (a supported WAIT
# or TEST FIRST entry, which stays printed beneath the WAIT) as well as the
# volume, a vendor-documented known issue as well as the volume, or the volume alone with no cause
# confirmed. With any limit the count adds nothing: the reviewed outcome stands, or the page stays
# INSUFFICIENT DATA and names the limit. No denominator, percentage, rate, severity or theme is produced.
#
# WHAT THIS IS NOT (review round 1, F1). It is an EXPLANATION layer over the unchanged rule, not the contextual
# weighing the order describes. Thirty counted separate reports on a maintained product with no limiting fact
# still give WAIT on the count alone: no assessed dimension can move the verdict word (a reviewed finding or a
# vendor known issue changes only the `basis` label), and the one new condition can only REMOVE the WAIT.
# Whether the volume-based WAIT stays where no cause is confirmed is owner decision D1 (pending); whether a
# product outside VOLUME_PRODUCTS gets it is owner decision D2 (pending). AUX-137 (the block below): where a
# CURRENT stored provisional assessment of the page exists, it is weighed in; without one, nothing here changes.
# ---------------------------------------------------------------------------------------------
ASSESSMENT_RULE = "contextual-assessment-1"
# The rule name of an assessment that weighed a CURRENT stored provisional assessment (lib.assessment_output).
ASSESSMENT_RULE_WEIGHED = "contextual-assessment-3"
ASSESSMENT_MIN_REPORTS = VOLUME_MIN_REPORTS
BASIS_OFFICIAL_WITHDRAWAL = "official_withdrawal"
BASIS_OFFICIAL_SECURITY = "official_security_classification"
BASIS_REVIEWED_AND_VOLUME = "reviewed_problem_and_report_volume"
BASIS_VENDOR_ISSUE_AND_VOLUME = "vendor_known_issue_and_report_volume"
BASIS_VOLUME = "accepted_report_volume"
BASIS_REVIEWED = "reviewed_finding"
BASIS_LIMITED = "limited_evidence"
# The bases whose verdict is the volume-based WAIT. Every other basis leaves the count out of the verdict.
VOLUME_BASES = frozenset({BASIS_REVIEWED_AND_VOLUME, BASIS_VENDOR_ISSUE_AND_VOLUME, BASIS_VOLUME})
# AUX-137 (owner ruling of 2026-11-24; output-only design approved 2026-11-25): N >= ASSESSMENT_MIN_REPORTS accepted
# reports TRIGGER A PROVISIONAL RISK ASSESSMENT for every product, and maintainer decisions are supplementary
# evidence, never a prerequisite. The weighing of the page's reports is computed by a separate scheduled step and
# stored in `_data/provisional_assessments.yml`; `lib.assessment_output.weighing_for` (called from ONE place:
# `assess`) returns it only while it is CURRENT for the page's inputs, else None. A stored weighing may support a
# recommendation of its own (`basis` in PROVISIONAL_BASES); a reviewed finding keeps its place where the stored
# result is less cautious or the same (`stored_takes_page`: never narrower), and official facts still outrank
# everything. Without a current stored weighing the page is decided exactly as
# before (the count-based assessment) and its Status line says the weighing is pending (ASSESS_PENDING).
BASIS_PROVISIONAL_MAINTAINER = assessment_output.BASIS_MAINTAINER_REGRESSION
BASIS_PROVISIONAL_REGRESSION = assessment_output.BASIS_SEVERE_REGRESSION
BASIS_PROVISIONAL_TEST_FIRST = assessment_output.BASIS_TEST_FIRST
BASIS_REVIEWED_WEIGHED = "reviewed_finding_with_provisional_assessment"
PROVISIONAL_BASES = frozenset(assessment_output.BASES)
PROVISIONAL_RULES = {WAIT: "R3P", TEST_FIRST: "R4P"}
# A limit that only says which products the VOLUME rule covers. It does not stop the provisional assessment, which
# applies to every product; every other limit says the page has not shown thirty separate publishable reports.
SCOPE_ONLY_LIMITS = frozenset({"not_promotion_product"})


class Assessment:
    """What `assess` found for one page that reached the trigger. `result` and `scope` are the verdict the
    page prints; `basis` says why; `limits` are the `volume_problems` codes that kept the count out of the
    verdict (empty when it counts, and never the reason on an official verdict). `confirmed` and
    `corroborated` count the supported reviewed WAIT and TEST FIRST entries on the page."""

    __slots__ = ("rule", "reports", "unique_urls", "independent", "limits", "result", "scope", "basis",
                 "confirmed", "corroborated", "vendor_known_issue", "weighing", "corroborated_new", "record_facts",
                 "vendor_scope")

    def __init__(self, *, reports: int, unique_urls: int, independent: int, limits: tuple, result: str,
                 scope: str, basis: str, confirmed: int, corroborated: int, vendor_known_issue: bool,
                 weighing: Any = None, corroborated_new: int = 0, record_facts: Any = None,
                 vendor_scope: Any = None) -> None:
        self.rule = ASSESSMENT_RULE_WEIGHED if weighing is not None else ASSESSMENT_RULE
        self.reports = reports
        self.unique_urls = unique_urls
        self.independent = independent
        self.limits = limits
        self.result = result
        self.scope = scope
        self.basis = basis
        self.confirmed = confirmed
        self.corroborated = corroborated
        self.vendor_known_issue = vendor_known_issue
        # AUX-137: the CURRENT stored provisional assessment of the page (lib.assessment_output), or None.
        self.weighing = weighing
        # What the stored tracker records of the page's reports establish (lib.assessment_facts.Weighing), read by
        # QA whether or not a stored weighing is current.
        self.record_facts = record_facts
        # Review 2, R2-1: how many supported TEST FIRST entries are stored as new in this version.
        self.corroborated_new = corroborated_new
        # Windows Release Health: what it lists for THIS build (build_issue_counts), the facts the "Vendor known issues"
        # line states; None on other products and when no roll-up of the record's own line is readable.
        self.vendor_scope = vendor_scope

    def __repr__(self) -> str:
        return f"Assessment({self.result!r}, {self.basis!r}, limits={self.limits!r})"


def stored_takes_page(weighing: Any, reviewed_verdict: str, reviewed_scope: str) -> bool:
    """Does a current stored result take the page from the page's most cautious reviewed finding (REVIEW3 F2)?
    When it is MORE cautious; and, at EQUAL caution, whenever its scope is not the reviewed finding's own. A reviewed
    finding is always scoped to a setup or situation (lib.verdict_reasons), so an equally cautious stored result for
    every setup (a page-wide WAIT, a TEST FIRST before relying on this version) is the wider statement, and one for
    another setup is a setup the reviewed finding does not cover: keeping the reviewed scope would narrow the page.
    The reviewed finding is then printed beneath the stored result ("Also ..."), as under the volume-based WAIT. A
    reviewed finding keeps the page only where the stored result is less cautious or says exactly the same, so its
    line ("supports nothing more cautious") is true wherever it is printed."""
    stored, reviewed = risk_rank(weighing.verdict), risk_rank(reviewed_verdict)
    return stored < reviewed or (stored == reviewed and _text(weighing.scope) != _text(reviewed_scope))


def forum_limit(limits: tuple, known_issue: bool) -> tuple:
    """The page's limits with the forum-only limit lifted where the vendor documents a known issue for this
    release: point 3 of the owner decision of 2026-12-12 counts the vendor's confirmation, and a declared known
    issue is that confirmation (ASSESS_LIMIT[FORUM_ONLY_LIMIT] says so in public)."""
    return tuple(code for code in limits if not (known_issue and code == FORUM_ONLY_LIMIT))


def assess(record: dict[str, Any] | None, reviewed_reasons: Any = (), counted_rows: Any = (), *,
           withdrawn: bool = False, security: bool = False, source_facts: Any = None,
           line_status: Mapping[str, Any] | None = None) -> Assessment | None:
    """The provisional contextual risk assessment for one page, or None below the trigger.

    `reviewed_reasons` are the page's SUPPORTED reason entries, most cautionary first (as `decide` orders
    them); `withdrawn` and `security` are the two official facts `decide` has already established. Called by
    `decide` and by nothing else: the verdict a page prints and the assessment it prints are one result."""
    rec = record or {}
    rows = [r for r in (counted_rows or ()) if isinstance(r, dict)]
    if len(rows) < ASSESSMENT_MIN_REPORTS:
        return None
    reasons = [e for e in (reviewed_reasons or ()) if isinstance(e, dict)]
    known_issue = vendor_known_issue(rec, line_status)
    limits = forum_limit(tuple(volume_problems(rec, rows)), known_issue)
    confirmed = sum(1 for e in reasons if _text(e.get("verdict")) == WAIT)
    corroborated = sum(1 for e in reasons if _text(e.get("verdict")) == TEST_FIRST)
    # The facts the vendor line states, from the same authority as `known_issue` (vendor_issue_scope).
    vendor_scope = vendor_issue_scope(rec, line_status)
    reviewed_verdict = _text(reasons[0].get("verdict")) if reasons else INSUFFICIENT_DATA
    # THE ONE CALL for the stored provisional assessment (AUX-137): the page's weighing when a CURRENT one is
    # stored for exactly these inputs, else None. `source_facts` None means the tracked facts file. No clock.
    weighing = assessment_output.weighing_for(rec, rows, source_facts=source_facts)
    structural = tuple(code for code in limits if code.partition(":")[0] not in SCOPE_ONLY_LIMITS)
    if withdrawn:
        result, scope, basis = AVOID, AVOID_SCOPE, BASIS_OFFICIAL_WITHDRAWAL
    elif security:
        result, scope, basis = SECURITY_UPDATE, "", BASIS_OFFICIAL_SECURITY
    elif weighing is not None and not structural and weighing.verdict \
            and (not (weighing.retain and not limits) or weighing.page_wide):
        # The stored weighing supports a recommendation of its own. A scoped WAIT on a page whose REST keeps the
        # volume-based WAIT (`retain`) does not narrow the page: where the product has the volume rule, the page-wide
        # volume WAIT below covers it and its limiting evidence names why. A stored WAIT for the whole page
        # (`page_wide`) is as cautious as the volume WAIT for every setup and states its cause, so it takes the page
        # either way. Against a reviewed finding: `stored_takes_page`.
        if stored_takes_page(weighing, reviewed_verdict, _text(reasons[0].get("scope")) if reasons else ""):
            result, scope, basis = weighing.verdict, weighing.scope, weighing.basis
        else:
            result, scope, basis = reviewed_verdict, _text(reasons[0].get("scope")), BASIS_REVIEWED_WEIGHED
    elif not limits and risk_rank(WAIT) <= risk_rank(reviewed_verdict):
        # No stored weighing supports a replacement (none current, or it keeps the rest of the page): the owner's
        # temporary volume-based WAIT stays, and where a stored weighing says why, its limiting evidence says so.
        result, scope = WAIT, ""
        basis = (BASIS_REVIEWED_AND_VOLUME if confirmed or corroborated
                 else BASIS_VENDOR_ISSUE_AND_VOLUME if known_issue else BASIS_VOLUME)
    elif reasons:
        result, scope, basis = reviewed_verdict, _text(reasons[0].get("scope")), BASIS_REVIEWED
    else:
        result, scope, basis = INSUFFICIENT_DATA, "", BASIS_LIMITED
    keys = {k for k in (report_url_key(str(r.get("source_url") or "")) for r in rows) if k}
    return Assessment(reports=len(rows), unique_urls=len(keys), independent=independent_reports(rows)[0],
                      limits=limits, result=result, scope=scope, basis=basis, confirmed=confirmed,
                      corroborated=corroborated, vendor_known_issue=known_issue, weighing=weighing,
                      corroborated_new=sum(1 for e in reasons if _text(e.get("verdict")) == TEST_FIRST
                                           and e.get("new_in_this_version") is True),
                      record_facts=assessment_output.record_facts(rec, rows, source_facts=source_facts),
                      vendor_scope=vendor_scope)


# The assessment's public wording, ONE copy. lib/evidence_overview carries these lines to the page
# (`risk_assessment` in its projection row) and _includes/patch-evidence-overview.html prints them; neither
# words anything. No line states the trigger, a rate, a percentage or a share of installations.
ASSESS_NOT_ESTABLISHED = "Not established."
ASSESS_VOLUME_CONFIRMED = (
    "WAIT. This is a risk-management recommendation: it rests on the number of accepted reports that name this exact "
    "version. {authority} have confirmed some of these reports as defects (stated under problem confirmation), but no "
    "confirmed defect is shown to explain the other reports, and the reports do not show how often installations "
    "fail.")
ASSESS_RECOMMENDATION = {
    BASIS_VOLUME: (
        "WAIT. This is a risk-management recommendation: it rests on the number of accepted reports that name "
        "this exact version. No single cause is confirmed, and the reports do not show how often installations "
        "fail."),
    BASIS_REVIEWED_AND_VOLUME: (
        "WAIT. {level} It is stated with the verdict above. This exact version also carries a high number of "
        "accepted reports. The other reports are not confirmed as one defect, and they do not show how often "
        "installations fail."),
    BASIS_VENDOR_ISSUE_AND_VOLUME: (
        "WAIT. {vendor} has documented a known issue affecting this version, and it also carries a high number "
        "of accepted reports. The reports are not confirmed as one defect, and they do not show how often "
        "installations fail."),
    BASIS_OFFICIAL_WITHDRAWAL: (
        "AVOID for new installations. The vendor's withdrawal of this update decides this page; the accepted "
        "reports do not change it."),
    BASIS_OFFICIAL_SECURITY: (
        "SECURITY UPDATE. Microsoft's classification of this update as a monthly security release decides this "
        "page; the accepted reports do not override it."),
    BASIS_REVIEWED: (
        "{phrase}. The reviewed finding stated with the verdict above decides this page. The number of accepted "
        "reports adds no wider recommendation here; the limiting evidence says why."),
    BASIS_LIMITED: (
        "No recommendation. The accepted reports cannot support one here; the limiting evidence says why."),
}
# One sentence per `volume_problems` code: the precise limiting evidence. "{k}" is the code's own number,
# "{n}" the counted reports, "{product}" the record's product name. A sentence prints a number only where the
# code measured exactly that number (review round 1, F6).
ASSESS_LIMIT = {
    # A RULE OF SCOPE, and the sentence says only that (review round 1, F2). VOLUME_PRODUCTS is the literal copy
    # of report_counts.CONSENSUS_PROMOTION_PRODUCTS, and what membership of THAT set grants is one thing: the
    # lane may DELETE a record's published projections when its counted population reaches zero. A product is
    # kept out of it where that deletion is judged unsafe in the collection lane (the workflow comment above the
    # scoped promotion step of the one promoted non-member says why). It is not a statement about the count on a
    # page: counts are reconciled for every product, and a page at the trigger holds thirty reports or more, so
    # the zero-count residual cannot apply to a page that prints this. The first wording ("not yet retracted
    # automatically when a report is withdrawn") said the opposite of what the code does.
    "not_promotion_product": (
        "AUXSAYS does not apply its report-volume recommendation to {product}. That is a rule about which "
        "products the recommendation covers, not a finding about these reports."),
    "below_volume_unique_urls": "Only {k} separate report links stand behind the {n} reports.",
    # No number: the condition is measured as "some link is not a row's own" (a shared link, or two rows with
    # no readable link), never as how many.
    "duplicate_citation_urls": "Not every one of the {n} reports has a report link of its own.",
    "unpublishable_rows": (
        "{k} of the {n} reports cannot be published as a citation (a missing link, a failed date check or an "
        "unreadable classification)."),
    "report_facts_unavailable": (
        "The stored comparison facts are missing for {k} of the {n} reports, so they are not shown to be "
        "separate reports."),
    # "{k}" is `independent_reports`' own result, and the sentence states the rule that produced it. (It used
    # to say "{k} of the {n} reports carry text that differs from every other report": thirty rows of which two
    # share a text printed 29, and the reports that differ from every other number 28.)
    "below_independent_reports": (
        "Reports with identical text are read as one reporter and each report link is counted once; read that "
        "way, the number of separate reports among the {n} is {k}."),
    "officially_identified_security_update": (
        "The vendor identifies this release as a security update, so a number of reports does not set its "
        "recommendation."),
    FORUM_ONLY_LIMIT: (
        "All {n} reports are public forum posts. AUXSAYS raises a recommendation only when its own users' "
        "reports, a GitHub report or the vendor confirm a problem, never on forum posts alone."),
}
ASSESS_MATURITY = "{n} accepted patch-specific reports on {u} separate report links."
ASSESS_EXCLUSIVE_ALL = "Each of those links is counted for this version only."
ASSESS_EXCLUSIVE_SOME = ("{x} of those links are counted for this version only; {y} are also counted for another "
                         "tracked version.")
# A reviewed finding is worded at the strength of ITS OWN stored verdict, never above it (review round 1, F7).
# A WAIT entry is a `regression` (lib.verdict_reasons: a version transition, a material impact,
# `new_in_this_version: true`); a TEST FIRST entry is a corroboration, which may rest on two reporters or on a
# cited official confirmation, so the line names its level and nothing about how it is supported. The page
# with both is worded by the WAIT entry, the one `decide` puts first.
ASSESS_REVIEWED_LEVEL = {
    WAIT: "A reviewed finding describes a problem new in this version on a named setup.",
    TEST_FIRST: ("A reviewed finding advises TEST FIRST on a named setup; it does not confirm a problem new in "
                 "this version."),
}
# Review 2, R2-1: whether a reviewed problem is new in the version is its own stored field, and the schema lets a
# TEST FIRST entry carry `true`. The TEST FIRST sentence above then denied what the reviewed line beneath it
# said, so a page with such an entry gets the sentence that stops at the setup.
ASSESS_REVIEWED_TEST_FIRST_NEW = "A reviewed finding advises TEST FIRST on a named setup."
ASSESS_REVIEWED_TAIL = ("Each reviewed finding is stated with the verdict above. The other reports are not "
                        "confirmed as one problem.")
ASSESS_FINDING_PREFIX = "Reviewed finding: "
ASSESS_UNCONFIRMED = ("Not established. AUXSAYS has no reviewed finding that confirms any one problem across "
                      "these reports, so their number is not a count of one defect.")
ASSESS_VENDOR_DECLARED = ("{vendor} has documented a known issue affecting this version; see its official "
                          "notes for this release.")
ASSESS_VENDOR_NONE = ("AUXSAYS has no record of a vendor-documented known issue for this version. That is not a "
                      "statement that none exists.")
# Windows Release Health is published per VERSION, and the vendor line states only what applies to THIS build
# (build_issue_counts, the authority "What breaks" and the Vendor Known Issues card read): never "for this version".
ASSESS_VENDOR_BUILD = ("{vendor}'s release-health status for {product} {line} lists {issues} that began at or before "
                       "this build.")
ASSESS_VENDOR_BUILD_RESOLVED = " It lists {issues} that applied to this build and {verb} since been resolved."
ASSESS_VENDOR_BUILD_UNDETERMINED = (" It also lists {issues} for {product} {line} whose applicability to this build is "
                                    "not established.")
ASSESS_VENDOR_BUILD_UNREAD = ("AUXSAYS has no readable {vendor} release-health status for this build's version, so it "
                              "states no vendor-documented known issue for this build. That is not a statement that "
                              "none exists.")
ASSESS_SEVERITY = ("Not established. AUXSAYS holds no verified severity or data-loss finding for these reports; "
                   "a reviewed finding, where one is shown above, states its own impact.")
ASSESS_SETUPS_REVIEWED = ("Each reviewed finding stated with the verdict above names the setup it applies to. For "
                          "the other reports: not established.")
ASSESS_SETUPS = "Not established. AUXSAYS has not verified which platforms or workflows these reports concern."
ASSESS_SETUPS_REVIEWED_TAIL = "Each reviewed finding stated with the verdict above names the setup it applies to."
ASSESS_POSITIVE = ("Not established. AUXSAYS does not collect reports of successful installations, and a lack "
                   "of complaints is not evidence that a version is safe.")
ASSESS_RELEASED = "Released {date}."
ASSESS_RELEASE = {
    "archived": "This release is archived.",
    "excluded_product": "AUXSAYS does not compare releases of this product.",
    "newer_release": ("A newer release is on record: {identity}. Newer is not necessarily safer, and a fix in "
                      "one release is not assumed to carry into a later one."),
    "newest": "AUXSAYS has no record of a newer release.",
    "not_established": "AUXSAYS has not established a better-supported alternative.",
}
ASSESS_COLLECTION = ("Shown in the monitoring status on this page. It does not change this assessment: accepted "
                     "reports stay counted while collection is degraded or stopped, and a lack of new reports "
                     "is not positive evidence.")
# Names ONLY inputs `assess` and `assessment_lines` read (review round 1, F5): the counted rows, the supported
# reviewed findings, the vendor's known-issue declaration, an official withdrawal, the release context. Nothing
# here reads a vendor FIX, so the line does not promise one.
ASSESS_PROVISIONAL = ("Provisional. Recomputed on every site build from the accepted reports, the reviewed "
                      "findings and the vendor records on file; it changes when reports arrive or are "
                      "withdrawn, when a reviewed finding is added or removed, when the vendor documents a "
                      "known issue or withdraws the update, and when a newer release is recorded.")
# AUX-137: a page that holds maintainer records also changes when the SCHEDULED read of the
# tracker (the collection lane's facts refresh) finds a record changed. Said only where records are held, and
# said as what it is: a scheduled read, not a live view.
ASSESS_PROVISIONAL_RECORDS = (
    "Provisional. Recomputed on every site build from the accepted reports, the reviewed findings, the vendor "
    "records and the maintainer records on file; it changes when reports arrive or are withdrawn, when a reviewed "
    "finding is added or removed, when the vendor documents a known issue or withdraws the update, when a "
    "scheduled read of the tracker finds that the maintainers' record of a report changed or is too old to "
    "use, and when a newer release is recorded.")
# AUX-137: said on every page at the trigger that has no CURRENT stored provisional assessment (none computed yet,
# or computed from evidence that has since changed). True in both cases; the page then shows the count-based result.
ASSESS_PENDING = ("The weighing of these reports by failure, severity, setup and regression is pending: it has not "
                  "been computed for the evidence now on file, so this page shows the count-based assessment until "
                  "it is.")
ASSESS_LABELS = ("Recommendation", "Limiting evidence", "Evidence maturity", "Representativeness",
                 "Problem confirmation", "Independent corroboration", "Maintainer response", "Recurring problems",
                 "Vendor known issues", "Severity and data loss", "Affected setups", "Positive outcomes",
                 "Fixes and open problems", "Release and alternatives", "Collection health", "Status")
# AUX-137: recommendation and evidence maturity are separate lines; this one says what the reports are a sample of.
ASSESS_REPRESENTATIVENESS = ("These are public reports from people who chose to report a problem. They are not a "
                             "sample of installations: they show that problems were reported, not how often an "
                             "installation fails or which share of users is affected.")
ASSESS_REVIEWED_WEIGHED = ("{phrase}. The reviewed finding stated with the verdict above decides this page; the "
                           "provisional assessment of the accepted reports supports nothing more cautious.")
_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[T ]|$)", re.ASCII)


def _vendor(record: dict[str, Any]) -> str:
    return _text(record.get("update_source_name")) or "The vendor"


def assessment_limit_lines(assessment: Assessment, record: dict[str, Any] | None) -> list[str]:
    """The precise limiting evidence, one sentence per limit, or [] when the count stands or an official fact
    decides the page (the limits are then not what decides it). A code with no sentence is a programming
    error and raises, so a new limit can never be published as silence."""
    weighing = assessment.weighing
    if assessment.basis in VOLUME_BASES and weighing is not None and weighing.retain:
        # AUX-137: why the stored weighing found no replacement for the temporary WAIT, in its own words.
        return [weighing.retained()]
    if assessment.basis not in (BASIS_REVIEWED, BASIS_LIMITED):
        return []
    rec = record or {}
    product = _text(rec.get("update_product")) or _text(rec.get("product_id")) or "this product"
    lines = []
    for limit in assessment.limits:
        code, _, number = limit.partition(":")
        if code == "below_volume_reports":
            continue  # unreachable at the trigger; never a sentence
        lines.append(ASSESS_LIMIT[code].format(k=number, n=assessment.reports, product=product))
    return lines


def vendor_issue_line(assessment: Assessment, record: dict[str, Any] | None) -> str:
    """The assessment's "Vendor known issues" line. Windows Release Health (no release-notes declaration): what the
    version's status lists for THIS build (assessment.vendor_scope), the same facts as "What breaks" and the card:
    active issues that began at or before it, resolved ones that applied to it, and those whose applicability is not
    established; no readable roll-up -> none stated, never "none exists"."""
    rec = record or {}
    vendor = _vendor(rec)
    if _text(rec.get("product_id")) == WINDOWS and _text(rec.get("official_notes_known_issue")) != "declared":
        scope = assessment.vendor_scope
        if not scope:
            return ASSESS_VENDOR_BUILD_UNREAD.format(vendor=vendor)
        product = _text(rec.get("update_product")) or _text(rec.get("product_id"))
        text = ASSESS_VENDOR_BUILD.format(vendor=vendor, product=product, line=scope["line"],
                                          issues=_issues_phrase(int(scope["active"])))
        if scope["historical"]:
            k = int(scope["historical"])
            text += ASSESS_VENDOR_BUILD_RESOLVED.format(
                issues="a known issue" if k == 1 else f"{k} known issues", verb="has" if k == 1 else "have")
        if scope["undetermined"]:
            k = int(scope["undetermined"])
            text += ASSESS_VENDOR_BUILD_UNDETERMINED.format(
                issues="a known issue" if k == 1 else f"{k} known issues", product=product, line=scope["line"])
        return text
    return ASSESS_VENDOR_DECLARED.format(vendor=vendor) if assessment.vendor_known_issue else ASSESS_VENDOR_NONE


def assessment_lines(assessment: Assessment, record: dict[str, Any] | None, *, finding: str = "",
                     exclusive: int | None = None, release_kind: str = "",
                     newer_identity: str = "") -> list[dict[str, str]]:
    """The published assessment: {"label", "text"} lines in print order. The caller supplies only facts this
    module cannot see from one page: a still-valid reviewed finding about the population (`finding`), how many
    of the page's report URLs no other tracked version counts (`exclusive`, None when unknown: the line then
    says nothing about it), and the release context the page's way forward already computes (`release_kind`,
    one of ASSESS_RELEASE, with the newer release's name)."""
    rec = record or {}
    out: list[dict[str, str]] = []

    def add(label: str, text: str) -> None:
        if text:
            out.append({"label": label, "text": text})

    phrase = f"{assessment.result} {assessment.scope}".strip()
    level = (ASSESS_REVIEWED_LEVEL[WAIT] if assessment.confirmed
             else ASSESS_REVIEWED_TEST_FIRST_NEW if assessment.corroborated_new else ASSESS_REVIEWED_LEVEL[TEST_FIRST])
    weighing = assessment.weighing
    # The dimension lines the stored weighing words, by label; {} when there is none (the count-based wording).
    facts = weighing.lines() if weighing is not None else {}
    if weighing is not None:
        facts["Representativeness"] = ASSESS_REPRESENTATIVENESS
    if assessment.basis in PROVISIONAL_BASES:
        add("Recommendation", weighing.recommendation(phrase))
    elif assessment.basis == BASIS_REVIEWED_WEIGHED:
        add("Recommendation", ASSESS_REVIEWED_WEIGHED.format(phrase=phrase))
    elif assessment.basis == BASIS_VOLUME and weighing is not None and weighing.facts.confirmed:
        # Review of 2026-11-24, N3: never "No single cause is confirmed" beside the maintainers' own confirmations.
        add("Recommendation", ASSESS_VOLUME_CONFIRMED.format(authority=weighing.facts.cap()))
    else:
        add("Recommendation", ASSESS_RECOMMENDATION[assessment.basis].format(vendor=_vendor(rec), phrase=phrase,
                                                                             level=level))
    add("Limiting evidence", " ".join(assessment_limit_lines(assessment, rec)))
    maturity = ASSESS_MATURITY.format(n=assessment.reports, u=assessment.unique_urls)
    if exclusive is not None:
        shared = max(assessment.unique_urls - int(exclusive), 0)
        maturity += " " + (ASSESS_EXCLUSIVE_SOME.format(x=int(exclusive), y=shared) if shared
                           else ASSESS_EXCLUSIVE_ALL)
    add("Evidence maturity", maturity)
    add("Representativeness", facts.get("Representativeness", ""))
    reviewed = bool(assessment.confirmed or assessment.corroborated)
    confirmation = (f"{level} {ASSESS_REVIEWED_TAIL}" if reviewed
                    else f"{ASSESS_FINDING_PREFIX}{finding}" if finding else ASSESS_UNCONFIRMED)
    if weighing is not None and weighing.facts.confirmed:
        # The maintainers' own confirmations are a stored fact; the reviewed sentence, where there is one, follows.
        f = weighing.facts
        confirmation = (f"{f.cap()} have confirmed {f.confirmed} of the accepted reports as "
                        f"{'a defect' if f.confirmed == 1 else 'defects'} and label {f.regressions or 'none'} of them a "
                        f"regression; filed against an earlier version: {f.confirmed_earlier}, against a later "
                        f"version: {f.confirmed_later}. A confirmation says the maintainers treat a report as a real "
                        f"defect, not how many users it affects. {f.dated()}".strip()
                        + (f" {level} {ASSESS_REVIEWED_TAIL}" if reviewed else ""))
    add("Problem confirmation", confirmation)
    add("Independent corroboration", facts.get("Independent corroboration", ""))
    add("Maintainer response", facts.get("Maintainer response", ""))
    add("Recurring problems", facts.get("Recurring problems", ""))
    add("Vendor known issues", vendor_issue_line(assessment, rec))
    add("Severity and data loss", facts.get("Severity and data loss", ASSESS_SEVERITY))
    setups = ASSESS_SETUPS_REVIEWED if reviewed else ASSESS_SETUPS
    if "Affected setups" in facts:
        setups = facts["Affected setups"] + (f" {ASSESS_SETUPS_REVIEWED_TAIL}" if reviewed else "")
    add("Affected setups", setups)
    add("Positive outcomes", facts.get("Positive outcomes", ASSESS_POSITIVE))
    add("Fixes and open problems", facts.get("Fixes and open problems", ""))
    released = _ISO_DATE_RE.match(_text(rec.get("update_published_at")))
    release = [ASSESS_RELEASED.format(date=released.group(1))] if released else []
    if release_kind:
        release.append(ASSESS_RELEASE[release_kind].format(identity=newer_identity))
    add("Release and alternatives", " ".join(release))
    add("Collection health", facts.get("Collection health", ASSESS_COLLECTION))
    add("Status", ASSESS_PROVISIONAL_RECORDS if weighing is not None and weighing.facts.records
        else ASSESS_PROVISIONAL if weighing is not None else f"{ASSESS_PROVISIONAL} {ASSESS_PENDING}")
    return out


class Decision:
    """What `decide` returns. `reasons` are the SUPPORTED reason entries for the page, most
    cautionary first (file order breaks ties, exactly as the template iterates). A volume-based WAIT
    (G87) carries `reason_code` high_report_volume, its `label`, and `reports`, the canonical count it
    rests on; its scope is empty (it applies to every setup), and its `reasons` are the reviewed entries
    it stands above, still shown."""

    __slots__ = ("verdict", "rule", "scope", "reasons", "lifecycle", "security", "reason_code", "label",
                 "reports", "assessment", "withheld")

    def __init__(self, verdict: str, rule: str, *, scope: str = "", reasons: tuple = (),
                 lifecycle: dict[str, Any] | None = None, security: bool = False, reason_code: str = "",
                 label: str = "", reports: int = 0, assessment: "Assessment | None" = None,
                 withheld: str = "") -> None:
        self.verdict = verdict
        self.rule = rule
        self.scope = scope
        self.reasons = reasons
        self.lifecycle = lifecycle
        self.security = security
        self.reason_code = reason_code
        self.label = label
        self.reports = reports
        # AUX-134: the provisional contextual risk assessment the page's counted reports triggered, or None
        # below the trigger. `assessment.result` is ALWAYS this decision's verdict: `decide` builds both.
        self.assessment = assessment
        # FORUM_ONLY_LIMIT on an INSUFFICIENT DATA decision whose reviewed entries were set aside because every
        # report they cite is a forum post (lib.forum_policy); "" otherwise. Its line says so (public_body).
        self.withheld = withheld

    def __repr__(self) -> str:
        return f"Decision({self.verdict!r}, {self.rule!r}, scope={self.scope!r})"

    @property
    def panel_kind(self) -> str:
        if self.verdict == SECURITY_UPDATE and self.reasons:
            return PANEL_KIND.get(_text(self.reasons[0].get("reason_class")), "")
        return ""

    @property
    def volume(self) -> bool:
        """Is this the volume-based precaution (a WAIT with reason code high_report_volume)?"""
        return self.verdict == WAIT and self.reason_code == VOLUME_REASON_CODE

    @property
    def facts(self) -> bool:
        """Is this a verdict the provisional assessment of the page's reports decides (AUX-137)?"""
        return self.reason_code in PROVISIONAL_BASES

    @property
    def qualifier(self) -> str:
        """What every surface prints beside the verdict word: the setup scope, or -- for the volume-based
        precaution, which has none -- its label."""
        return self.scope or (self.label if self.volume else "")


def decide(record: dict[str, Any] | None, *, valid_reasons: Any = (), lifecycle: Any = (),
           counted_rows: Any = (), source_facts: Any = None,
           line_status: Mapping[str, Any] | None = None) -> Decision:
    """THE decision for one patch. `valid_reasons` must already be the entries SUPPORTED by the
    page's counted rows (lib.verdict_reasons.valid_reasons_by_identity); `lifecycle` the validated
    lifecycle entries; `counted_rows` the page's canonical counted population
    (lib.report_counts.counted_evidence_rows for this identity), read ONLY by the volume rule. No stored
    count, sentiment, theme, severity, maturity, collection health or clock is accepted. A caller that
    passes no rows gets no volume-based WAIT: it fails closed to the reviewed outcome. `source_facts` are the
    stored source records of reports (lib.assessment_facts), None meaning the tracked file; they are read ONLY
    at the trigger, by `assess`. At
    ASSESSMENT_MIN_REPORTS counted rows the result carries `assessment` (AUX-134): the provisional
    contextual risk assessment that reached this verdict, with its basis and its limits."""
    rec = record or {}
    ordered = tuple(sorted((dict(e) for e in valid_reasons or ()),
                           key=lambda e: risk_rank(_text(e.get("verdict")))))
    security = is_monthly_security_update(rec)
    life = lifecycle_for(rec, lifecycle)
    rows = [r for r in (counted_rows or ()) if isinstance(r, dict)]
    # FORUM REPORTS ALONE NEVER RAISE A VERDICT (owner decision of 2026-12-12, point 3: a verdict is upgraded
    # once the site's own users, GitHub or the vendor confirm it). A reviewed entry with no official
    # confirmation whose every cited report is a forum post (lib.forum_policy) supports no WAIT or TEST FIRST.
    # The official verdicts below are facts, not upgrades: AVOID and SECURITY UPDATE keep every entry they had.
    upgradable = tuple(e for e in ordered if not forum_policy.entry_forum_only(e, rows))
    # AUX-134: at ASSESSMENT_MIN_REPORTS counted reports `assess` runs for every product and every outcome,
    # and the verdict below is the one it reached, with its basis and its limiting evidence; below the trigger
    # it is None and nothing here reads the count. With no limit its result is still the volume WAIT, on the
    # count alone (see WHAT THIS IS NOT above).
    assessment = assess(rec, ordered if (life or security) else upgradable, rows, withdrawn=bool(life),
                        security=security, source_facts=source_facts, line_status=line_status)
    if life:
        # Scoped like every non-default verdict: the withdrawal applies to INSTALLING the update,
        # not to a device that already has it (owner decision 2).
        return Decision(AVOID, "R1", scope=AVOID_SCOPE, lifecycle=life, reasons=ordered, security=security,
                        assessment=assessment)
    if security:
        return Decision(SECURITY_UPDATE, "R2", reasons=ordered, security=True, assessment=assessment)
    if assessment is not None and assessment.basis in VOLUME_BASES:
        return Decision(WAIT, VOLUME_RULE, reasons=upgradable, reason_code=VOLUME_REASON_CODE,
                        label=VOLUME_LABEL, reports=len(rows), assessment=assessment)
    if assessment is not None and assessment.basis in PROVISIONAL_BASES:
        # AUX-137: the provisional assessment of the page's reports decides. Scoped like every reasoned verdict;
        # the reviewed entries it stands above stay printed beneath it.
        return Decision(assessment.result, PROVISIONAL_RULES[assessment.result], scope=assessment.scope,
                        reasons=upgradable,
                        reason_code=assessment.basis, reports=len(rows), assessment=assessment)
    if upgradable:
        head = upgradable[0]
        verdict = _text(head.get("verdict"))
        return Decision(verdict, "R3" if verdict == WAIT else "R4", scope=_text(head.get("scope")),
                        reasons=upgradable, assessment=assessment)
    # Reviewed entries existed and every one was set aside as forum-only: the page's line names that reason.
    return Decision(INSUFFICIENT_DATA, "R5", assessment=assessment,
                    withheld=FORUM_ONLY_LIMIT if ordered else "")


def _reports_phrase(count: int) -> str:
    return "one user report is" if count == 1 else f"{count} user reports are"


# The line of a page whose reviewed problem was set aside because every report it rests on is a forum post
# (Decision.withheld). _includes/patch-verdict-gate.html prints it from the verdict projection's `withheld` map.
FORUM_WITHHELD_BODY = (
    "No verdict yet: {reports} matched to {matched_to}. A problem in {them} was reviewed, but every report it rests "
    "on is a public forum post, and AUXSAYS raises a recommendation only when its own users' reports, a GitHub "
    "report or the vendor confirm a problem, never on forum posts alone. {tail}")


def _matched_to(rec: Mapping[str, Any]) -> str:
    return ("this release line" if _text(rec.get("update_identity_scope")) == "release_line"
            else "this exact update")


def public_body(decision: Decision, record: dict[str, Any] | None, report_count: int, *,
                superseded: bool = False) -> str:
    """The verdict box's recommendation line. "" means: keep the zero-report page's existing line
    (a non-official page with no reports, which this policy does not reword). `superseded`: a later release on this
    release's own track is on record (evidence_overview.superseded_map); it changes only the imperative, into
    its historical form (TEST_FIRST_INSTALL_HISTORICAL, the INSUFFICIENT_TAIL_*_HISTORICAL tails), never the
    verdict, its scope or its finding."""
    rec = record or {}
    n = max(int(report_count or 0), 0)
    if decision.volume:
        # The canonical count the decision rests on, never the caller's (a stored count can lag). The
        # reviewed entries it stands above follow with their own verdict, scope and wording.
        parts = [VOLUME_BODY.format(n=decision.reports)]
        for other in decision.reasons:
            parts.append(f"Also {_text(other.get('verdict'))} {_text(other.get('scope'))}: "
                         f"{_text(other.get('reason'))}")
        return " ".join(parts)
    if decision.facts:
        # Worded by the weighing module from the records it read; the reviewed entries follow as under a
        # volume-based WAIT.
        parts = [decision.assessment.weighing.body(decision.reports)]
        if decision.verdict == TEST_FIRST:
            parts.append(TEST_FIRST_TRY)
        for other in decision.reasons:
            parts.append(f"Also {_text(other.get('verdict'))} {_text(other.get('scope'))}: "
                         f"{_text(other.get('reason'))}")
        return " ".join(parts)
    if decision.verdict == AVOID and decision.lifecycle:
        parts = [f"Microsoft withdrew this update for new installations. Replacement: "
                 f"{_text(decision.lifecycle.get('replacement_kb'))}."]
        context = _release_context(rec)
        if context:
            parts.append(context)
        parts.append("This applies to installing it, not to devices that already installed it.")
        return " ".join(parts)
    if decision.verdict == SECURITY_UPDATE:
        if decision.reasons:
            return SECURITY_PANEL_LEAD[_text(decision.reasons[0].get("reason_class"))]
        if n == 0:
            return f"{SECURITY_LEAD} No user reports are matched to this update yet."
        if n == 1:
            return (f"{SECURITY_LEAD} One user report is matched to this update, and one report does "
                    "not show a pattern; it is listed below.")
        return (f"{SECURITY_LEAD} {n} user reports are matched to this update, and no problem in them "
                "has been reviewed and confirmed; they are listed below.")
    if decision.verdict in (WAIT, TEST_FIRST) and decision.reasons:
        head = decision.reasons[0]
        install = _text(head.get("reason_class")) == "corroborated_install_problem"
        parts = [_text(head.get("reason"))]
        if decision.verdict == TEST_FIRST:
            parts.append((TEST_FIRST_INSTALL_HISTORICAL if superseded else TEST_FIRST_INSTALL) if install
                         else TEST_FIRST_TRY)
        for other in decision.reasons[1:]:
            parts.append(f"Also {_text(other.get('verdict'))} {_text(other.get('scope'))}: "
                         f"{_text(other.get('reason'))}")
        if not install:
            # The vendor line only where nothing else stands: no user-report reason and no report.
            # Beside reports (or an "Also ... users independently report" reason) the usual line is
            # the true one (G35-04 review 1, LOW-5).
            alone = n == 0 and len({_text(e.get("reason_class")) for e in decision.reasons}) == 1
            # AUX-137: where the maintainers' records are on file and confirm reports of their own, "no problem is
            # independently reported yet" would be false beside them; the weighing words that sentence instead.
            weighed = (decision.assessment.weighing.other_setups()
                       if decision.assessment is not None and decision.assessment.basis == BASIS_REVIEWED_WEIGHED
                       else "")
            parts.append(weighed or (OTHER_SETUPS_BY_CLASS.get(_text(head.get("reason_class")), OTHER_SETUPS)
                                     if alone else OTHER_SETUPS))
        return " ".join(parts)
    if n == 0:
        return ""
    if decision.withheld == FORUM_ONLY_LIMIT:
        return FORUM_WITHHELD_BODY.format(
            reports=_reports_phrase(n), matched_to=_matched_to(rec), them="it" if n == 1 else "them",
            tail=(INSUFFICIENT_TAIL_ONE_HISTORICAL if superseded else INSUFFICIENT_TAIL_ONE) if n == 1
            else (INSUFFICIENT_TAIL_MANY_HISTORICAL if superseded else INSUFFICIENT_TAIL_MANY))
    # A release-line page (a bare version that collects every report naming the line) is not one
    # exact update, and its reports are matched to the line (lib.davinci_release_line).
    matched_to = ("this release line" if _text(rec.get("update_identity_scope")) == "release_line"
                  else "this exact update")
    if n == 1:
        return (f"No verdict yet: one user report is matched to {matched_to}, and one report does "
                f"not show a pattern. {INSUFFICIENT_TAIL_ONE_HISTORICAL if superseded else INSUFFICIENT_TAIL_ONE}")
    # K7: this line used to say no problem was "confirmed as reported independently by two or more users" --
    # beside some 30 counted reports of the same install failure. That is not the rule. What actually decides
    # is a reviewed, validated reason entry, or (VOLUME_PRODUCTS only) the volume rule; this line states
    # exactly that, and on a product outside VOLUME_PRODUCTS says the count rule does not apply to it (a page
    # with 65 reports must not read "65 >= 30, so why no verdict?"). _includes/patch-verdict-gate.html carries
    # the identical sentence and the same product list (both pinned by test_community_coverage_honesty).
    not_in_scope = ("" if _text(rec.get("product_id")) in VOLUME_PRODUCTS
                    else "; this product is not one of them")
    return (f"No verdict yet: {n} user reports are matched to {matched_to}, but no problem in them has been "
            "reviewed and confirmed for a verdict, and the number of reports alone sets a verdict only for some "
            f"products, at {VOLUME_MIN_INDEPENDENT} or more separate accepted reports{not_in_scope}. "
            f"{INSUFFICIENT_TAIL_MANY_HISTORICAL if superseded else INSUFFICIENT_TAIL_MANY}")


def panel_text(decision: Decision) -> str:
    """The security page's affected-configuration / deployment-caution box, or ""."""
    if not decision.panel_kind:
        return ""
    head = decision.reasons[0]
    scope = _text(head.get("scope"))
    return f"{scope[:1].upper()}{scope[1:]}: {_text(head.get('reason'))}"


def recommendations(decision: Decision) -> list[str]:
    """The Recommendations list an OFFICIAL verdict carries on every page it decides, or [].

    Only AVOID has one: the stored `practical_recommendations` exist only where a writer ran (a page
    with reports), so a zero-report withdrawal page would otherwise tell a reader to avoid the update
    without telling them what to install instead (review 2, LOW-4)."""
    if decision.verdict == AVOID and decision.lifecycle:
        return list(AVOID_RECOMMENDATIONS)
    return []


def official_source(decision: Decision) -> dict[str, str]:
    """The official statement an AVOID rests on, for the patch page to link (G66), else empty strings.

    A plain deep link to the article's own URL -- the one use of a Microsoft support article the
    2026-11-10 source assessment rated PERMITTED (the link lands on the originating page) -- with an
    AUXSAYS label and the date the statement was verified. Never the article's text. It decides
    nothing: the verdict is chosen above and is the same with or without it."""
    empty = {"url": "", "label": "", "checked": ""}
    if decision.verdict != AVOID or not decision.lifecycle:
        return empty
    url = _text(decision.lifecycle.get("official_url"))
    kb = _text(decision.lifecycle.get("kb"))
    if not url.startswith("https://") or not kb:
        return empty
    return {"url": url, "label": f"Microsoft support article for {kb}",
            "checked": _text(decision.lifecycle.get("verified_at"))}


def feed_body(body: str) -> str:
    """The page's line as the /updates/ feed card prints it: no pointer to reports "listed below",
    because nothing is listed below a card (review 2, LOW-4)."""
    text = str(body or "")
    for old, new in FEED_UNLISTED:
        text = text.replace(old, new)
    return text


def verdict_phrase(decision: Decision) -> str:
    """The verdict as every surface prints it: the word and its scope, never one without the other.

    "WAIT if you use macOS 27.2", "TEST FIRST when installing it", "AVOID for new installations";
    an unscoped verdict (SECURITY UPDATE, INSUFFICIENT DATA) is the word alone. GROWTH-3 review 1
    (D1) found three surfaces printing the word without its scope -- a WAIT that applies to one
    setup read as a WAIT for everyone. The volume-based precaution (G87) applies to every setup and
    has no scope; its label stands in that place: "WAIT Volume-based precaution"."""
    return f"{decision.verdict} {decision.qualifier}".strip()


_NO_VERDICT_LEAD = "No verdict yet: "


def summary_line(decision: Decision, record: dict[str, Any] | None, report_count: int,
                 fallback: str = "", identity: str = "", *, superseded: bool = False) -> str:
    """The stored `update_consensus_summary`, which the /updates/ feed card prints: the verdict and
    its scope FIRST, then the exact patch it is about, then the page's own recommendation line.

    "WAIT if you use macOS 27.2: OBS Studio 32.2.2. A user reports, and OBS confirms, ..." -- not
    "WAIT: OBS Studio 32.2.2 has 53 user reports found.", where an unscoped verdict beside a count
    reads as "53 reports, so wait", the inference the policy forbids (counts never decide). The line
    states the count where it is the point (no verdict yet, a security update) and the card prints
    the confirmed count beside it. `identity` names the exact patch (a Windows build, not just its
    train: 28 records share "25H2"). `fallback` is used only when the policy has no line (a
    zero-report page, which no writer stores a summary for). The feed prints this string while its
    lead equals the page's verdict and scope, and composes the same lead from the gate when it does
    not, so the feed never shows a verdict the page does not. The line is the FEED's form of the
    page's line (`feed_body`): a feed card lists no reports, so it never says they are listed below."""
    body = feed_body(public_body(decision, record, report_count, superseded=superseded))
    if body.startswith(_NO_VERDICT_LEAD):
        body = body[len(_NO_VERDICT_LEAD):]
        body = body[:1].upper() + body[1:]
    text = body or fallback
    if identity and body:
        text = f"{identity.strip().rstrip('.')}. {body}"
    return f"{verdict_phrase(decision)}: {text}".strip()


def decision_label(product_id: str, version: str, consensus_label: str = "", count: int = 0,
                   *, record: dict[str, Any] | None = None, valid_reasons: Any = (),
                   lifecycle: Any = (), counted_rows: Any = ()) -> str:
    """The canonical verdict word -- `decide(...).verdict`, kept under its historical name.

    `consensus_label` and `count` are ACCEPTED AND IGNORED. They are the two inputs the old policy
    read -- a negative sentiment made OBS, Acrobat and every branchless product WAIT, and the
    product branches made every DaVinci, Windows and Premiere record WAIT with any count at all
    (233 of 235 report-bearing pages on 2026-11-06). The owner's rule is that neither decides a
    verdict; the parameters stay only so existing callers keep their shape, and G3-D3/G3-D4 prove
    that changing them changes nothing. The volume-based precaution (G87) reads the page's canonical
    population from `counted_rows`, never `count` (a caller's number, often a stale stored one)."""
    rec = dict(record or {})
    rec.setdefault("product_id", product_id)
    rec.setdefault("update_version", version)
    return decide(rec, valid_reasons=valid_reasons, lifecycle=lifecycle, counted_rows=counted_rows).verdict


# ===================================================================================== K7: the explanation block
# WHAT A VISITOR CAN ACT ON (benchmark F08: 1 of 18 pages said what breaks, who is affected and what to do). Three
# fixed slots, in this order, each holding only lines that cite a STORED STRUCTURED FACT, or exactly "Not
# established.". Nothing here summarises report text, nothing reads issue_bucket, theme, severity, platform,
# sentiment, a stored title or a producer candidate, and nothing here decides or changes a verdict or a count: the
# block is worded from the decision the gate already prints and from the page's canonical counted rows.
#
# The closed list of bases (anything else is "Not established."):
#   install_error_code    the SAME install error code, read by the install-context readers
#                         (verdict_reason_producer.windows_install_row / acrobat_install_row: the row names this
#                         update, install wording owns the code, crash and bugcheck context refused), in
#                         EXPLAIN_MIN_ROWS or more of the page's counted rows that are separate reports
#                         (verdict_reason_producer.same_reporter finds no copy among them, and independent_reports
#                         counts each one). Worded as a count of counted reports, never of users or incidents:
#                         no reporter identity is stored, so nothing here can say who or how many people.
#   reviewed_finding      a pointer to the reviewed reason the verdict line prints, with its reviewed scope and,
#                         where the verdict box prints it, where the problem was fixed.
#   official_withdrawal   the verified lifecycle entry behind an AVOID: whom the withdrawal covers (new
#                         installations) and the replacement the vendor names. Its reason is not stored, so it
#                         never fills "What breaks".
#   vendor_line_status    Windows Release Health for the page's SERVICING LINE, read from the roll-up stored on that
#                         line's newest record (the only record the adapter keeps it on): the active-issue count
#                         for the version as a whole, the date it was checked, the builds Microsoft says the active
#                         issues began in (each placed relative to this page's build), and each resolved issue that
#                         spans this build (began in it, or earlier on this line and resolved by a KB whose build on
#                         this line is later; undecidable spans print no Release Health line at all). Only for the
#                         page's own servicing line. Never an issue title or description: publication of Microsoft's
#                         text is not permitted on record (evidence_overview.PUBLICATION_PERMITTED_HOSTS). Never the
#                         per-record counters: they freeze when a record stops being the newest.
#   vendor_notes_declared a pointer to the vendor warning the verdict box already prints (G85).
#   report_observation    "What breaks" only: a group of the page's counted reports that describe the same kind of
#                         failure or name the same error identifier, read from the stored report observations
#                         (lib/report_facts_output.observations_for: every cited row counted here now, unchanged
#                         since the group was computed, an identifier verbatim in its stored text, EXPLAIN_MIN_ROWS
#                         or more separate reports). Printed in a fixed template with the file's own noun phrase;
#                         never a cause, never a verdict input. An identifier an install-code line already states
#                         is not repeated; at most EXPLAIN_MAX_OBSERVATIONS lines.
EXPLAIN_RULE = "explanation-1"
EXPLAIN_SLOTS = ("What breaks", "Who is affected", "What you can do")
EXPLAIN_NOT_ESTABLISHED = "Not established."
BASIS_INSTALL_CODE = "install_error_code"
BASIS_REVIEWED_FINDING = "reviewed_finding"
BASIS_WITHDRAWAL = "official_withdrawal"
BASIS_LINE_STATUS = "vendor_line_status"
BASIS_NOTES_DECLARED = "vendor_notes_declared"
BASIS_REPORT_OBSERVATION = "report_observation"
EXPLAIN_BASES = (BASIS_INSTALL_CODE, BASIS_REVIEWED_FINDING, BASIS_WITHDRAWAL, BASIS_LINE_STATUS,
                 BASIS_NOTES_DECLARED, BASIS_REPORT_OBSERVATION)
# The two fixed templates of a report observation, by kind (lib/report_facts_output.KINDS). "describe" and "name":
# what the reports say, never that they share one cause (the page's limitation sentence says so beside them).
EXPLAIN_OBSERVATION = {
    "symptom": "{k} of the {n} counted reports describe {label}.",
    "identifier": "{k} of the {n} counted reports name error {label}.",
}
EXPLAIN_MAX_OBSERVATIONS = 3
EXPLAIN_MIN_ROWS = 2
EXPLAIN_MAX_CODES = 3
ACROBAT_PRODUCTS = frozenset({"adobe-acrobat-pro", "adobe-acrobat-reader"})
# The Acrobat installer prints its summary Exit Code 7 for every failure and lists the specific errors under it, so an
# Acrobat line states both, related (the specific error is listed under the exit code), never as rival answers. The
# exit code is the value the install reader gates on (acrobat_install_row's exit_code); it is never a grouping key.
EXPLAIN_CODE = {
    WINDOWS: "{k} of the {n} counted reports say installing this update fails with error {code}.",
    "acrobat": ("{k} of the {n} counted reports say installing this version fails with installer Exit Code {exit}, "
                "listing specific error {code}."),
}
# A code group whose rows are all rows of an earlier group on the page is stated INSIDE that group's line ("2 of those
# 3 also list DW006"), never as a separate "k of n" line: two separate lines over the same reports read as two
# problems and as more reports than there are.
EXPLAIN_CODE_NESTED = {
    WINDOWS: "{j} of those {k} also name error {code}.",
    "acrobat": "{j} of those {k} also list {code}.",
}
EXPLAIN_REVIEWED_WHAT = "A reviewed finding about this release is stated with the verdict above."
# The pointer names the identifier the reviewed finding states only where the install reader itself finds that
# identifier in EXPLAIN_MIN_ROWS or more of the rows the finding cites, and says when the finding cites the same
# reports as a code line above it (matched by row ids, never by text).
EXPLAIN_REVIEWED_WHAT_NAMED = "A reviewed finding about this release, naming {ids}, is stated with the verdict above."
EXPLAIN_REVIEWED_SAME = "it cites the same {k} reports."
EXPLAIN_REVIEWED_AMONG = "the {k} reports above are among the {m} it cites."
EXPLAIN_REVIEWED_PART = "it cites {m} of the {k} reports above."
# "What you can do" under a verdict whose line gives an install precaution: still not established (no remedy is
# stored), but it says why the slot is empty beside an instruction. Never a basis: it is not counted as established.
EXPLAIN_PRECAUTION_ONLY = "Not established. The verdict above gives a precaution, not a remedy."
# Identifiers a reviewed reason can state, in the install readers' own forms.
REVIEWED_ID_RE = re.compile(r"\bExit Code:?\s*(?P<exit>\d+)\b|\b(?P<dw>D[WF]\d{3})\b|\b(?P<hex>0x[0-9a-fA-F]{8})\b")
EXPLAIN_REVIEWED_WHAT_MANY = "Reviewed findings about this release are stated with the verdict above."
EXPLAIN_REVIEWED_WHO = "The reviewed finding stated with the verdict above applies {scope}."
# A page whose verdict names several reviewed findings: each scope line and each fixed-in line says WHICH finding it
# is about, so no line reads as covering them all (a fixed-in line with no scope to name it by is not printed).
EXPLAIN_REVIEWED_WHO_MANY = "{k} of the {m} reviewed findings stated with the verdict above {verb} {scope}."
EXPLAIN_REVIEWED_FIXED = "The verdict above states that the reviewed problem was fixed in {product} {fixed_in}."
EXPLAIN_REVIEWED_FIXED_SCOPED = ("The verdict above states that the reviewed problem that applies {scope} was fixed in "
                                 "{product} {fixed_in}.")
EXPLAIN_WITHDRAWAL_WHO = "{vendor}'s withdrawal applies to new installations of {kb}."
EXPLAIN_WITHDRAWAL_DO = "{vendor} names {replacement} as its replacement."
EXPLAIN_LINE_STATUS = ("{vendor}'s release-health status for {product} {line} lists {issues} for that version as a "
                       "whole, checked {date}.")
EXPLAIN_LINE_ORIGINS = "By {vendor}'s account, {pronoun} began in {builds}."
# The page's own build only (known_issue_applicability): the active issues that began at or before this build on its
# build line, each placed by build and KB. An issue that began later, on another build line, or was resolved by this
# build is never stated as this build's; one whose applicability cannot be decided is stated only as such.
EXPLAIN_LINE_APPLIES = ("{vendor}'s release-health status for {product} {line}, checked {date}, lists {issues} that "
                        "began at or before this build.")
EXPLAIN_LINE_SAFEGUARD = "{k} of them {verb} {holds}."
EXPLAIN_LINE_UNDETERMINED = ("{vendor} also lists {issues} for {product} {line} whose applicability to this build is "
                             "not established.")
# A RESOLVED issue that spans this build: it began in this build, or earlier on this build line and is marked
# resolved by a KB whose build on this line is later than this build. Stated under "What breaks" (the active-issue
# line alone would read as "everything Microsoft lists began after my build"), and its resolving KB under "What you
# can do". Structured fields only: builds, KBs and their relation to this page's build.
EXPLAIN_LINE_SPAN = ("{vendor}'s release-health status also lists a resolved known issue that began in Build {build} "
                     "({kb}, {relation}); {vendor} marks it resolved{by}.")
EXPLAIN_LINE_RESOLVED_DO = "{vendor} marks the known issue that began in Build {build} ({relation}) as resolved by {kb}."
EXPLAIN_NOTES_DECLARED = ("{vendor}'s release notes for this release identify a known issue; see the vendor warning "
                          "with the verdict above.")
# Words no explanation line may use (K7 contract): a count of reports is not a count of people or incidents, and
# AUXSAYS has not established that an update causes, or is safe from, anything.
EXPLAIN_FORBIDDEN_RE = re.compile(r"\b(?:users?|people|persons?|independent(?:ly)?|confirmed|incidents?|safe|safer|"
                                  r"causes?|caused|fixes|guarantee\w*)\b", re.I)
# The Release Health status page of a Windows 11 version. The same template as the adapter's
# `status_url_template` in _data/patch_ingestion_sources.yml (pinned equal by test_explanation_k7): a plain link,
# never fetched here.
RH_STATUS_URL = "https://learn.microsoft.com/en-us/windows/release-health/status-windows-11-{version_slug}"
_RH_COUNTS_RE = re.compile(r"^Microsoft Release Health status \(official\) for Windows 11 (?P<line>[0-9]{2}H[12]): "
                           r"(?P<active>\d+) active known issue\(s\), (?P<resolved>\d+) resolved, "
                           r"(?P<safeguard>\d+) safeguard hold\(s\)\.", re.M | re.ASCII)
_RH_MORE_RE = re.compile(r"^- …and (?P<n>\d+) more known issue", re.M)
# The rows the roll-up's 6-bullet display cut, stored beside it by the adapter as IDENTIFIERS ONLY (state, originating
# build and KB, resolving KB and build; never Microsoft's title or description), and the adapter's explicit statement
# that every row the status page listed is stored, displayed or not. That flag, not the display marker, is what tells
# a reader the roll-up is complete: a record written before the identifiers were kept has the marker and no flag, and
# stays cut short (fails closed).
RH_ROWS_BEYOND_FIELD = "official_issue_rows_beyond_display"
RH_LIST_COMPLETE_FIELD = "official_issue_list_complete"
_RH_ID_BUILD_RE = re.compile(r"^[0-9]{5}\.[0-9]{1,5}$", re.ASCII)
_RH_ID_KB_RE = re.compile(r"^KB[0-9]{7}$", re.ASCII)
_RH_SAFEGUARD_RE = re.compile(r"; safeguard ID [0-9]+\.$", re.ASCII)
_BUILD_RE = re.compile(r"^(\d+)\.(\d+)$", re.ASCII)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date_text(value: Any) -> str:
    """"Dec 3, 2026" from a stored ISO timestamp, or "" (fails closed)."""
    m = _ISO_DATE_RE.match(_text(value.isoformat() if hasattr(value, "isoformat") else value))
    if not m:
        return ""
    year, month, day = m.group(1).split("-")
    return f"{_MONTHS[int(month) - 1]} {int(day)}, {year}"


def _issues_phrase(n: int, word: str = "active known issue") -> str:
    return f"no {word}" if n == 0 else f"{n} {word}{'' if n == 1 else 's'}"


def release_health_line_status(record: dict[str, Any] | None,
                               kb_builds: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """The Release Health roll-up stored on `record` (the NEWEST record of its servicing line: the caller decides
    that), parsed with the producer's closed grammar, or None (fails closed). None when: no roll-up for exactly
    this record's version, its header counts unreadable, no check date, no dotted build on the record, or a bullet
    line that the row grammar does not read. `origins_complete` is False when the roll-up was cut short or an active
    row is missing, so no sentence may list where the active issues began. `kb_builds` maps a KB to the builds this
    servicing line's records give it; a resolved issue's `resolved_build` is that build when there is exactly one,
    else "" (unknown: a sentence that needs it fails closed)."""
    # The producer's closed roll-up GRAMMAR only, by name: never its candidates (test_producer_shadow PS-N1).
    from .verdict_reason_producer import _WIN_HEADER_RE, _WIN_ROW_RE  # noqa: PLC0415
    rec = record or {}
    body = str(rec.get("official_patch_notes_body") or "")
    version = _text(rec.get("update_version"))
    header = _WIN_HEADER_RE.search(body)
    counts = _RH_COUNTS_RE.search(body)
    checked = _date_text(rec.get("official_body_last_checked"))
    own = _BUILD_RE.match(_text(rec.get("target_build")))
    if not header or not counts or header.start() != counts.start() or header.group(1) != version or not checked \
            or not own:
        return None
    tail = body[header.end():]
    bullets = [line for line in tail.splitlines() if line.startswith("- ")]
    rows = list(_WIN_ROW_RE.finditer(body, header.end()))
    more = _RH_MORE_RE.search(tail)
    if len(rows) + (1 if more else 0) != len(bullets):
        return None

    def resolved_build(kb: str) -> str:
        builds = {_text(b) for b in (kb_builds or {}).get(kb) or ()} - {""}
        return next(iter(builds)) if len(builds) == 1 else ""
    issues = [{"state": m.group("state").lower(), "build": m.group("build") or "", "kb": m.group("kb") or "",
               "resolved_by": m.group("resolved") or "",
               "resolved_build": resolved_build(m.group("resolved")) if m.group("resolved") else "",
               "safeguard": bool(_RH_SAFEGUARD_RE.search(m.group(0))),
               "statement": re.sub(r"\s+", " ", m.group(0)).strip()}
              for m in rows]
    active = int(counts.group("active"))
    complete = not more
    if more:
        beyond = rows_beyond_display(rec, int(more.group("n")))
        if beyond is not None:
            issues += [dict(row, resolved_build=resolved_build(row["resolved_by"]) if row["resolved_by"] else "")
                       for row in beyond]
            complete = (sum(1 for i in issues if i["state"] == "active") == active
                        and sum(1 for i in issues if i["state"] == "resolved") == int(counts.group("resolved")))
            if not complete:
                issues = issues[:len(rows)]
    return {
        "line": version,
        "branch": own.group(1),
        "active": active,
        "resolved": int(counts.group("resolved")),
        "safeguard": int(counts.group("safeguard")),
        "issues": issues,
        "rows_complete": complete,
        "origins_complete": complete and sum(1 for i in issues if i["state"] == "active") == active,
        "checked": checked,
        "url": RH_STATUS_URL.format(version_slug=version.lower()),
        "record": _text(rec.get("permalink") or rec.get("url")),
        "header": re.sub(r"\s+", " ", body[counts.start():counts.end()]).strip(),
    }


def _issue_source_field(issue: Mapping[str, Any]) -> str:
    """The stored field a roll-up row was read from: the identifiers kept beside the body for a row the display cap
    cut, else the body itself."""
    return RH_ROWS_BEYOND_FIELD if issue.get("identifiers_only") else "official_patch_notes_body"


def rows_beyond_display(record: Mapping[str, Any] | None, expected: int) -> list[dict[str, Any]] | None:
    """The roll-up rows beyond the display cap, read from the identifiers the adapter stored beside the body, or None
    (fails closed: the roll-up then stays cut short). None unless the record states its list is complete
    (RH_LIST_COMPLETE_FIELD is exactly True) and stores exactly `expected` rows -- the number the body's own marker
    says were cut -- each with a closed-grammar state, build and KBs. Identifiers only: a row carries no title or
    description, so its `statement` is built from those identifiers alone."""
    rec = record or {}
    stored = rec.get(RH_ROWS_BEYOND_FIELD)
    if rec.get(RH_LIST_COMPLETE_FIELD) is not True or not isinstance(stored, list) or len(stored) != expected \
            or expected < 1:
        return None
    out = []
    for row in stored:
        if not isinstance(row, Mapping):
            return None
        state = _text(row.get("state")).lower()
        build, kb = _text(row.get("originating_build")), _text(row.get("originating_kb"))
        resolved = _text(row.get("resolving_kb"))
        if state not in ("active", "resolved") or (build and not _RH_ID_BUILD_RE.match(build)) \
                or (kb and not _RH_ID_KB_RE.match(kb)) or (resolved and not _RH_ID_KB_RE.match(resolved)) \
                or (resolved and state != "resolved") or (build and not kb):
            return None
        origin = f"originating OS Build {build} {kb}" if build else (f"originating {kb}" if kb else "originating N/A")
        out.append({"state": state, "build": build, "kb": kb if build else "", "resolved_by": resolved,
                    "safeguard": False, "identifiers_only": True,
                    "statement": f"- {state.capitalize()} (identifiers only): {origin}"
                                 + (f"; resolved by {resolved}" if resolved else "") + "."})
    return out


# Sibling servicing branches: one cumulative update ships to both branches of a pair under ONE KB with the SAME
# revision (KB5124008 = 26100.9445 = 26200.9445; 22621.x = 22631.x likewise), and Microsoft's status page for one
# version often names the originating build on the other branch. A build on the sibling branch is therefore the same
# build event as the page-branch build with the same revision. Any other branch pair is not mappable.
SIBLING_BRANCHES = (frozenset({"22621", "22631"}), frozenset({"26100", "26200"}))


def same_build_line(branch: str, page_branch: str) -> bool:
    """Whether builds on `branch` sit on `page_branch`'s build line: the same branch, or its sibling branch."""
    return bool(branch) and (branch == page_branch or frozenset({branch, page_branch}) in SIBLING_BRANCHES)


def _build_relation(build: str, page_build: str) -> str:
    """Where Microsoft's originating build stands relative to this page's build, on this page's build line (its own
    branch or the sibling branch, by revision); "another build line" when it cannot be placed on it."""
    a, b = _BUILD_RE.match(build or ""), _BUILD_RE.match(page_build or "")
    if not a or not b or not same_build_line(a.group(1), b.group(1)):
        return "another build line"
    x, y = int(a.group(2)), int(b.group(2))
    return "this build" if x == y else "before this build" if x < y else "after this build"


def named_once(items: list[str]) -> str:
    """"A", "A and B", "A, B and C": each item once, in first-seen order. Two active issues that began in one build
    are two issues but one build: the sentence's count ("2 active known issues") counts the issues, and the list
    names where they began, so a repeated "Build X (KB Y)" names nothing new and reads as a defect."""
    parts = list(dict.fromkeys(items))
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def line_origins(status: dict[str, Any], page_build: str) -> str:
    """"Build 26300.9818 (KB5127936, this build) and Build 26300.9711 (KB5127648, before this build)", or "" when
    the roll-up does not state an originating build for every active issue (fails closed)."""
    if not status or not status.get("origins_complete"):
        return ""
    active = [i for i in status.get("issues") or [] if i.get("state") == "active"]
    if not active or any(not (i.get("build") and i.get("kb")) for i in active):
        return ""
    return named_once([f"Build {i['build']} ({i['kb']}, {_build_relation(i['build'], page_build)})" for i in active])


def status_on_line(status: Mapping[str, Any] | None, record: Mapping[str, Any] | None) -> bool:
    """Whether a Release Health roll-up is `record`'s OWN servicing line's: the same Windows version and the same
    OS build branch (24H2 and 25H2 share KBs, so a roll-up handed to the wrong line would read as this one's)."""
    rec = record or {}
    own = _BUILD_RE.match(_text(rec.get("target_build")))
    return bool(status) and bool(own) and _text((status or {}).get("line")) == _text(rec.get("update_version")) \
        and bool(_text(rec.get("update_version"))) and _text((status or {}).get("branch")) == own.group(1)


def resolved_spans(status: Mapping[str, Any] | None, page_build: str) -> list[dict[str, Any]] | None:
    """The RESOLVED issues of the roll-up that span `page_build`: each began in this build, or earlier on this build
    line and is marked resolved by a KB whose build on this line is later than this build. [] when none; None when
    it cannot be decided (an issue began earlier on this line and its resolving KB, or that KB's build on this line,
    is unknown; or the stated builds contradict each other) -- the caller then prints no Release Health line at all,
    since the active-issue line alone could read as the whole story (fails closed)."""
    out: list[dict[str, Any]] = []
    for issue in (status or {}).get("issues") or []:
        if issue.get("state") != "resolved" or not issue.get("build"):
            continue
        applies = issue_applicability(issue, page_build)
        if applies == KI_UNDETERMINED:
            return None
        if applies == KI_HISTORICAL:
            out.append(_span(issue, page_build))
    return out


# ---------------------------------------------------------------- known-issue applicability (THE one authority)
# Whether one vendor known issue applies to one build. Windows Release Health is published per VERSION (25H2), so a
# version's roll-up lists issues that began in builds before, at or after any given page's build, and issues already
# resolved. Every surface that states a Release Health issue for a page -- "What breaks", the Vendor Known Issues card,
# the assessment's vendor line and its WAIT basis, the newer-release note's flag -- reads this classification and
# nothing else, so no surface can call an issue active on a build it does not apply to.
#   active               Microsoft lists it active and it began at or before this build, on this build line.
#   historical           it applied to this build (began at or before it on this line) and Microsoft marks it resolved
#                        by a later build on this line (or it began in this build): shown only labelled resolved.
#   introduced_later     it began in a later build on this line: never this build's.
#   resolved_at_or_before it began earlier and is resolved by this build or an earlier one: never this build's.
#   undetermined         the introducing build is unknown or cannot be placed on this build line, the resolving build
#                        is unknown for an issue that began earlier, or the stated builds contradict each other: never
#                        active, never historical; stated only as reported for the version with its applicability to
#                        this build not established. Never dropped.
# "This build line" is the page's branch or its sibling branch (SIBLING_BRANCHES: same KB, same revision), so an issue
# the version's status page dates by the sibling branch's build is placed by its revision, never dropped.
# Affected configuration: the roll-up's structured fields carry none (Microsoft's text is not publishable on record),
# so no line names one and none claims an issue applies to every device on a build.
KI_ACTIVE = "active"
KI_HISTORICAL = "historical"
KI_INTRODUCED_LATER = "introduced_later"
KI_RESOLVED_BEFORE = "resolved_at_or_before"
KI_UNDETERMINED = "undetermined"
KI_CLASSES = (KI_ACTIVE, KI_HISTORICAL, KI_INTRODUCED_LATER, KI_RESOLVED_BEFORE, KI_UNDETERMINED)


def issue_applicability(issue: Mapping[str, Any] | None, page_build: str) -> str:
    """One of KI_CLASSES for one roll-up row (release_health_line_status's structured fields) against `page_build`."""
    row = issue or {}
    state = _text(row.get("state")).lower()
    if not _BUILD_RE.match(_text(page_build)) or not _BUILD_RE.match(_text(row.get("build"))) \
            or state not in ("active", "resolved"):
        return KI_UNDETERMINED
    began = _build_relation(_text(row.get("build")), _text(page_build))
    if began == "another build line":
        return KI_UNDETERMINED  # not placeable on this build line: applicability not established, never dropped
    if began == "after this build":
        return KI_INTRODUCED_LATER
    if state == "active":
        return KI_ACTIVE
    fixed = ""
    if _text(row.get("resolved_by")) and _BUILD_RE.match(_text(row.get("resolved_build"))):
        fixed = _build_relation(_text(row.get("resolved_build")), _text(page_build))
        if fixed == "another build line":
            fixed = ""
    if fixed == "after this build":
        return KI_HISTORICAL
    if fixed:  # resolved at or before this build
        return KI_UNDETERMINED if began == "this build" else KI_RESOLVED_BEFORE
    return KI_HISTORICAL if began == "this build" else KI_UNDETERMINED


def _span(issue: Mapping[str, Any], page_build: str) -> dict[str, Any]:
    fixed = ""
    if issue.get("resolved_by") and _BUILD_RE.match(_text(issue.get("resolved_build"))):
        fixed = _build_relation(_text(issue.get("resolved_build")), page_build)
        fixed = "" if fixed == "another build line" else fixed
    return {"issue": issue, "began": _build_relation(_text(issue.get("build")), page_build), "fixed": fixed}


def known_issue_applicability(status: Mapping[str, Any] | None,
                              record: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The roll-up `status` (release_health_line_status) classified against `record`'s build, or None when the
    roll-up is not the record's own servicing line's (status_on_line; the caller's keying is not trusted). Keys:
    `active` and `historical` (the rows that apply, in roll-up order), `undetermined` (rows plus `unlisted`, the
    issues a cut-short roll-up counted but did not list), `not_applicable` (introduced later, resolved at or
    before), `safeguard` (applicable active rows carrying a safeguard ID), `on_line_active` (every active row,
    the remedy guard's citation)."""
    if not status_on_line(status, record):
        return None
    st = status or {}
    page_build = _text((record or {}).get("target_build"))
    rows = [dict(i) for i in st.get("issues") or [] if isinstance(i, Mapping)]
    by_class: dict[str, list[dict[str, Any]]] = {c: [] for c in KI_CLASSES}
    for row in rows:
        by_class[issue_applicability(row, page_build)].append(row)
    unlisted = max(0, int(st.get("active") or 0) + int(st.get("resolved") or 0) - len(rows))
    return {
        "line": _text(st.get("line")), "checked": _text(st.get("checked")), "url": _text(st.get("url")),
        "record": _text(st.get("record")), "header": _text(st.get("header")), "build": page_build,
        "active": by_class[KI_ACTIVE],
        "historical": [_span(i, page_build) for i in by_class[KI_HISTORICAL]],
        "undetermined": by_class[KI_UNDETERMINED], "unlisted": unlisted,
        "not_applicable": by_class[KI_INTRODUCED_LATER] + by_class[KI_RESOLVED_BEFORE],
        "safeguard": sum(1 for i in by_class[KI_ACTIVE] if i.get("safeguard")),
        "on_line_active": [i for i in rows if i.get("state") == "active"],
    }


def own_line_status(record: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The Release Health roll-up `record` itself carries, when it carries one for its own line (only the line's
    newest record does: the adapter attaches the roll-up there and nowhere else), else None."""
    status = release_health_line_status(dict(record or {}))
    return status if status_on_line(status, record) else None


def build_issue_counts(record: Mapping[str, Any] | None,
                       status: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """What Windows Release Health lists for `record`'s BUILD (known_issue_applicability), as counts: `active` (active
    and began at or before this build on its build line), `historical` (applied to this build, since resolved),
    `undetermined` (applicability to this build not established, cut-short rows included) and `safeguard`, with the
    version `line`. Read from `status` (the line's roll-up) when given and on the record's own line, else from the
    roll-up the record itself carries; None when neither is readable. A record's own frozen counters
    (official_known_issues_present, official_active_issue_count) are never read: they describe the whole version on
    the day the record was the line's newest, not this build (fails closed)."""
    found = known_issue_applicability(status, record) if status else None
    if found is None:
        found = known_issue_applicability(own_line_status(record), record)
    if not found:
        return None
    return {"line": found["line"], "active": len(found["active"]), "historical": len(found["historical"]),
            "undetermined": len(found["undetermined"]) + int(found["unlisted"]), "safeguard": int(found["safeguard"])}


def release_health_issue_applies(record: Mapping[str, Any] | None,
                                 status: Mapping[str, Any] | None = None) -> bool:
    """Whether Windows Release Health lists an ACTIVE known issue (or safeguard hold) that applies to `record`'s build
    (build_issue_counts)."""
    counts = build_issue_counts(record, status)
    return bool(counts and counts["active"])


# A "What you can do" line that points to an update (a KB or a build) never sends a reader into a still-ACTIVE
# Release Health issue on the same servicing line without saying so in that same line: every active issue that began
# AT or BEFORE the update's build is named by its build and KB, from the roll-up's structured fields only (never
# Microsoft's title or description: see vendor_line_status above). When that cannot be decided -- no readable
# roll-up for the line, a cut-short roll-up, an active issue with no build or KB or on another build branch, or an
# update whose build on the line is unknown -- the line is not printed at all (fails closed).
EXPLAIN_REMEDY_CAUTION = (" Caution: {vendor}'s release-health status lists {issues} for this version that began at or "
                          "before Build {target}: {builds}; check the official release notes before installing {kb}.")
REMEDY_TOKEN_RE = re.compile(r"\bKB\d+\b|\b\d{5}\.\d+\b", re.ASCII)


def remedy_caution(status: Mapping[str, Any] | None, remedy_build: str, remedy_kb: str, vendor: str) -> str | None:
    """The caution a "What you can do" line pointing to `remedy_kb` (Build `remedy_build`) must carry: "" when the
    line's roll-up lists no active issue that began at or before that build; the EXPLAIN_REMEDY_CAUTION sentence
    naming each one that did; None when it cannot be decided (the caller then prints no such line)."""
    st = status or {}
    if not st:
        return None
    active = [i for i in st.get("issues") or [] if isinstance(i, Mapping) and i.get("state") == "active"]
    if not active and int(st.get("active") or 0) == 0:
        return ""
    if not st.get("origins_complete"):
        return None
    target = _BUILD_RE.match(_text(remedy_build))
    if not target or not _text(remedy_kb):
        return None
    hits = []
    for issue in active:
        began = _BUILD_RE.match(_text(issue.get("build")))
        if not began or not _text(issue.get("kb")) or not same_build_line(began.group(1), target.group(1)):
            return None
        if int(began.group(2)) <= int(target.group(2)):
            hits.append(issue)
    if not hits:
        return ""
    return EXPLAIN_REMEDY_CAUTION.format(
        vendor=vendor, issues="an active known issue" if len(hits) == 1 else f"{len(hits)} active known issues",
        target=_text(remedy_build), kb=_text(remedy_kb),
        builds=named_once([f"Build {_text(i.get('build'))} ({_text(i.get('kb'))})" for i in hits]))


def _remedy_cites(status: Mapping[str, Any] | None, remedy_build: str, remedy_kb: str,
                  vendor: str) -> dict[str, Any]:
    """What a remedy line cites so the guard can re-derive its caution: the update it points to and every active
    issue the line's roll-up lists (build and KB only)."""
    return {"remedy": {"build": _text(remedy_build), "kb": _text(remedy_kb), "vendor": vendor},
            "active_on_line": [{"build": _text(i.get("build")), "kb": _text(i.get("kb"))}
                               for i in (status or {}).get("issues") or []
                               if isinstance(i, Mapping) and i.get("state") == "active"]}


CAUTION_TAIL = " Review the official release notes before upgrading."
CAUTION_LINE = ("{vendor}'s release-health status lists {issues} for {product} {line} as a whole, the version of this "
                "page's build and of the newer one.")
CAUTION_LINE_UNREAD = ("{vendor}'s release-health status lists known issues for {product} {line} as a whole, the "
                       "version of this page's build and of the newer one.")
CAUTION_ORIGINS = " By {vendor}'s account, {pronoun} began in {builds}."
CAUTION_NOTES = "{vendor}'s release notes for {identity} identify a known issue in that release."
# Release Health on a product that is not published per servicing line (none in the corpus today): the release only.
CAUTION_RELEASE = "{vendor}'s release-health status lists known issues for {identity}."
_CAUTION_SHAPES = (
    re.compile(r"^.+'s release-health status lists (?:no active known issue|\d+ active known issues?|known issues) for "
               r".+ as a whole, the version of this page's build and of the newer one\."
               r"(?: By .+'s account, (?:it|they) began in Build .+\.)?"
               + re.escape(CAUTION_TAIL) + r"$"),
    re.compile(r"^.+'s release notes for .+ identify a known issue in that release\." + re.escape(CAUTION_TAIL) + r"$"),
    re.compile(r"^.+'s release-health status lists known issues for [^,]+\." + re.escape(CAUTION_TAIL) + r"$"),
)


def known_issue_caution(target: dict[str, Any] | None, reader_build: str = "",
                        line_status: dict[str, Any] | None = None, reader_version: str = "") -> str:
    """The newer-release note's caution when the NEWER record declares a known issue (vendor_known_issue), naming
    WHICH release it belongs to (K7): the release notes of the newer release itself, or -- Windows Release Health,
    which is published per VERSION -- the whole version, which is this page's build's version too, with the builds
    Microsoft says the active issues began in placed relative to this page's build. "" when it declares none.

    It does not trust its caller's keying (fails closed): the "version of this page's build and of the newer one"
    wording needs the reader (`reader_version`, `reader_build`) on the target's own servicing line, else only the
    newer release is named; a `line_status` that is not the target's own line's is not read."""
    rec = target or {}
    # The SAME call, with the same roll-up, as the newer-release row's flag (evidence_overview.newer_row): the flag
    # and its caution can never disagree about whether a known issue applies to the newer build.
    if not vendor_known_issue(rec, line_status):
        return ""
    vendor = _vendor(rec)
    product = _text(rec.get("update_product")) or _text(rec.get("product_id"))
    build = _text(rec.get("target_build"))
    line = _text(rec.get("update_version"))
    identity = f"{product} {line}{f' (Build {build})' if build else ''}".strip()
    if _text(rec.get("official_notes_known_issue")) == "declared":
        return CAUTION_NOTES.format(vendor=vendor, identity=identity) + CAUTION_TAIL
    reader = {"update_version": reader_version, "target_build": reader_build}
    same_line = bool(_BUILD_RE.match(build)) and status_on_line(
        {"line": line, "branch": build.split(".")[0]}, reader)
    if _text(rec.get("product_id")) != WINDOWS or not line or not build or not same_line:
        return CAUTION_RELEASE.format(vendor=vendor, identity=identity) + CAUTION_TAIL
    if line_status and not status_on_line(line_status, rec):
        line_status = None
    if not line_status:
        return CAUTION_LINE_UNREAD.format(vendor=vendor, product=product, line=line) + CAUTION_TAIL
    text = CAUTION_LINE.format(vendor=vendor, issues=_issues_phrase(line_status["active"]), product=product,
                               line=line)
    builds = line_origins(line_status, reader_build)
    if builds:
        text += CAUTION_ORIGINS.format(vendor=vendor, pronoun="it" if line_status["active"] == 1 else "they",
                                       builds=builds)
    return text + CAUTION_TAIL


def caution_shape_ok(caution: str) -> bool:
    return any(rx.match(caution or "") for rx in _CAUTION_SHAPES)


def install_code_groups(record: dict[str, Any] | None, counted_rows: Any = ()) -> list[dict[str, Any]]:
    """The install error codes stated in EXPLAIN_MIN_ROWS or more of this page's counted rows, as separate reports:
    [{code, rows}] sorted by row count then code, at most EXPLAIN_MAX_CODES. Windows 11 and Acrobat only. A group
    loses a row that same_reporter finds to be a copy of an earlier one; a group whose rows are not each a
    separate report by independent_reports (distinct link, distinct stored excerpt fact, no unreadable fact) is
    dropped whole (fails closed)."""
    # The install-context readers and the copy detector only, by name: never the candidates (PS-N1).
    from .verdict_reason_producer import acrobat_install_row, same_reporter, windows_install_row  # noqa: PLC0415
    rec = record or {}
    pid = _text(rec.get("product_id"))
    if pid != WINDOWS and pid not in ACROBAT_PRODUCTS:
        return []
    rows = [r for r in (counted_rows or ()) if isinstance(r, dict)]
    if len(rows) < EXPLAIN_MIN_ROWS:
        return []
    by_code: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if pid == WINDOWS:
            info = windows_install_row(row, rec)
        else:
            info = acrobat_install_row(row, pid, _text(rec.get("update_version")))
        for code in (info.get("codes") or []) if info.get("ok") else []:
            by_code.setdefault(code, []).append(row)
    out = []
    for code, group in by_code.items():
        kept: list[dict[str, Any]] = []
        for row in sorted(group, key=lambda r: _text(r.get("id"))):
            if not any(same_reporter(k, row, pid) for k in kept):
                kept.append(row)
        separate, unavailable = independent_reports(kept)
        if len(kept) >= EXPLAIN_MIN_ROWS and unavailable == 0 and separate == len(kept):
            out.append({"code": code, "rows": kept})
    out.sort(key=lambda g: (-len(g["rows"]), g["code"]))
    return out[:EXPLAIN_MAX_CODES]


def _code_kind(pid: str) -> str:
    return WINDOWS if pid == WINDOWS else "acrobat"


def install_code_text(kind: str, k: int, n: int, code: str, exit_code: str = "",
                      nested: Any = ()) -> str:
    """One install-code line: the group's count and code (with the Acrobat installer's exit code), then each group
    nested inside it ("{j} of those {k} also list {code}"). The one composition, for explanation and its checker."""
    text = EXPLAIN_CODE[kind].format(k=k, n=n, code=code, exit=exit_code)
    for inner in nested or ():
        text = text[:-1] + "; " + EXPLAIN_CODE_NESTED[kind].format(j=inner[0], k=k, code=inner[1])
    return text


def nest_code_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """install_code_groups' groups as printed lines: a group whose rows are all rows of an earlier (larger or equal)
    top-level group goes inside that group as {code, rows, within}; every other group is its own line. Disjoint or
    partly overlapping groups stay separate (neither is a part of the other)."""
    lines: list[dict[str, Any]] = []
    for group in groups:
        ids = {_text(r.get("id")) for r in group["rows"]}
        parent = next((line for line in lines if ids <= {_text(r.get("id")) for r in line["rows"]}), None)
        if parent is None:
            lines.append(dict(group, nested=[]))
        else:
            parent["nested"].append({"code": group["code"], "rows": group["rows"], "within": parent["code"]})
    return lines


def reviewed_identifiers(text: str) -> list[str]:
    """The identifiers a reviewed reason states, in the install readers' forms ("Exit Code 7", "DW003",
    "0x800f0991"), in order, without repeats."""
    out: list[str] = []
    for m in REVIEWED_ID_RE.finditer(_text(text)):
        token = (f"Exit Code {m.group('exit')}" if m.group("exit") else
                 m.group("dw").upper() if m.group("dw") else m.group("hex").lower())
        if token not in out:
            out.append(token)
    return out


def reviewed_reader_support(record: dict[str, Any] | None, reason: Mapping[str, Any] | None,
                            counted_rows: Any = ()) -> dict[str, Any]:
    """What the public install reader reads in the rows a reviewed reason cites on this page (Windows 11 and Acrobat
    only): {"cited": [ids], "refused": [[id, why]], "found": {identifier: [ids]}, "named": [identifiers the reader
    finds in EXPLAIN_MIN_ROWS or more cited rows], "shared": [specific codes in EXPLAIN_MIN_ROWS or more cited rows]}.
    Reads; decides nothing."""
    from .verdict_reason_producer import acrobat_install_row, windows_install_row  # noqa: PLC0415
    rec = record or {}
    pid = _text(rec.get("product_id"))
    out: dict[str, Any] = {"cited": [], "refused": [], "found": {}, "named": [], "shared": []}
    if (pid != WINDOWS and pid not in ACROBAT_PRODUCTS) or not isinstance(reason, Mapping):
        return out
    rows = {_text(r.get("id")): r for r in (counted_rows or ()) if isinstance(r, dict)}
    wanted = reviewed_identifiers(_text(reason.get("reason")))
    codes: dict[str, list[str]] = {}
    for ev in reason.get("evidence") or []:
        rid = _text(ev.get("id")) if isinstance(ev, Mapping) else ""
        if rid not in rows or rid in out["cited"]:
            continue
        out["cited"].append(rid)
        if pid == WINDOWS:
            info = windows_install_row(rows[rid], rec)
        else:
            info = acrobat_install_row(rows[rid], pid, _text(rec.get("update_version")))
        if not info.get("ok"):
            out["refused"].append([rid, _text(info.get("why"))])
            continue
        tokens = {_text(c).lower() if _text(c).lower().startswith("0x") else _text(c).upper()
                  for c in info.get("codes") or []}
        for code in tokens:
            codes.setdefault(code, []).append(rid)
        if _text(info.get("exit_code")):
            tokens.add(f"Exit Code {_text(info.get('exit_code'))}")
        for token in wanted:
            if token in tokens:
                out["found"].setdefault(token, []).append(rid)
    out["named"] = [t for t in wanted if len(out["found"].get(t, [])) >= EXPLAIN_MIN_ROWS]
    out["shared"] = sorted(c for c, ids in codes.items() if len(ids) >= EXPLAIN_MIN_ROWS)
    return out


def reviewed_reason_warnings(record: dict[str, Any] | None, reason: Mapping[str, Any] | None,
                             counted_rows: Any = ()) -> list[str]:
    """QA WARNINGS, never errors, for a printed reviewed install finding whose own rows the public install reader
    does not bear out: an identifier the reason names that the reader does not find in two or more of its cited
    rows, a cited row the reader refuses, or (Acrobat) cited rows that share no specific installer error under the
    generic exit code. A warning, because refusing the reason would change a live verdict: it asks a person to re-read
    the entry. Only for corroborated_install_problem reasons on Windows 11 and Acrobat pages."""
    if not isinstance(reason, Mapping) or _text(reason.get("reason_class")) != "corroborated_install_problem":
        return []
    rec = record or {}
    pid = _text(rec.get("product_id"))
    if pid != WINDOWS and pid not in ACROBAT_PRODUCTS:
        return []
    support = reviewed_reader_support(rec, reason, counted_rows)
    rid = _text(reason.get("id"))
    out = []
    for token in reviewed_identifiers(_text(reason.get("reason"))):
        if token not in support["named"]:
            out.append(f"{rid}: names {token}, which the install reader finds in "
                       f"{len(support['found'].get(token, []))} of its {len(support['cited'])} cited rows")
    if support["refused"]:
        out.append(f"{rid}: the install reader refuses {len(support['refused'])} of its {len(support['cited'])} cited "
                   f"rows: " + "; ".join(f"{i} ({why})" for i, why in support["refused"]))
    if pid in ACROBAT_PRODUCTS and not support["refused"] and not support["shared"] and support["cited"]:
        out.append(f"{rid}: its cited rows share no specific installer error under the generic exit code")
    return out


def reviewed_pointer(reason: Mapping[str, Any], support: Mapping[str, Any],
                     code_lines: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """The What-breaks pointer for ONE printed reviewed finding: its text and the extra cites it carries (the
    identifiers the reader confirmed; the relation of its cited rows to the first code line whose rows they equal,
    contain or are part of)."""
    named = list(support.get("named") or [])
    kinds = []
    for token in named:
        kinds.append(f"installer {token}" if token.startswith("Exit Code") else f"error {token}")
    ids = kinds[0] if len(kinds) == 1 else (", ".join(kinds[:-1]) + " and " + kinds[-1] if kinds else "")
    text = EXPLAIN_REVIEWED_WHAT_NAMED.format(ids=ids) if ids else EXPLAIN_REVIEWED_WHAT
    cites: dict[str, Any] = {"named": named}
    mine = set(support.get("cited") or [])
    for line in code_lines:
        theirs = {_text(r.get("id")) for r in line["rows"]}
        if not mine or not theirs:
            continue
        if mine == theirs:
            tail = EXPLAIN_REVIEWED_SAME.format(k=len(theirs))
            relation = "same"
        elif theirs < mine:
            tail = EXPLAIN_REVIEWED_AMONG.format(k=len(theirs), m=len(mine))
            relation = "among"
        elif mine < theirs:
            tail = EXPLAIN_REVIEWED_PART.format(k=len(theirs), m=len(mine))
            relation = "part"
        else:
            continue
        text = text[:-1] + "; " + tail
        cites.update({"relation": relation, "code": line["code"], "rows": sorted(mine)})
        break
    return text, cites


def reviewed_pointer_text(cites: Mapping[str, Any], code_rows: Mapping[str, set[str]]) -> str | None:
    """The pointer text its cites state, re-derived for the checker; None when the cites are inconsistent with the
    page's code lines."""
    named = [_text(t) for t in cites.get("named") or []]
    if any(not REVIEWED_ID_RE.fullmatch(t) for t in named):
        return None
    support = {"named": named, "cited": [_text(i) for i in cites.get("rows") or []]}
    relation = _text(cites.get("relation"))
    if relation:
        rows = code_rows.get(_text(cites.get("code")))
        if rows is None:
            return None
        lines = [{"code": _text(cites.get("code")), "rows": [{"id": i} for i in sorted(rows)]}]
    else:
        lines = []
    text, derived = reviewed_pointer({}, support, lines)
    if _text(derived.get("relation")) != relation:
        return None
    return text


def same_report_copy(kept: Mapping[str, Any], row: Mapping[str, Any], product_id: str) -> bool:
    """Whether `row` is a copy of the already kept `kept`, by the install readers' own copy detector (the same one
    install_code_lines uses), for lib/report_facts_output, which reaches it only through here."""
    from .verdict_reason_producer import same_reporter  # noqa: PLC0415
    return bool(same_reporter(kept, row, product_id))


def observation_text(kind: str, k: int, n: int, phrase: str) -> str:
    """One report-observation line: the fixed template of its kind. The one composition, for explanation and its
    checker."""
    return EXPLAIN_OBSERVATION[kind].format(k=k, n=n, label=phrase)


def _install_tokens(code_lines: list[dict[str, Any]]) -> set[str]:
    """Every identifier the page's install-code lines state (their own and their nested groups' codes), lowered."""
    out: set[str] = set()
    for line in code_lines:
        out.add(_text(line.get("code")).lower())
        for inner in line.get("nested") or []:
            out.add(_text(inner.get("code")).lower())
    return out


def observation_lines(observations: Any, code_lines: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """The page's report-observation lines, in the reader's order (lib/report_facts_output.observations_for): an
    identifier an install-code line or an earlier line already states, in any case, is left out (stated once),
    then at most EXPLAIN_MAX_OBSERVATIONS lines. Links are the cited rows' own report links."""
    stated = _install_tokens(code_lines)
    lines = []
    for obs in observations or ():
        if not isinstance(obs, Mapping) or _text(obs.get("kind")) not in EXPLAIN_OBSERVATION:
            continue
        kind, label, phrase = _text(obs.get("kind")), _text(obs.get("label")), _text(obs.get("phrase"))
        rows = [r for r in obs.get("rows") or () if isinstance(r, Mapping)]
        if not phrase or len(rows) < EXPLAIN_MIN_ROWS or (kind == "identifier" and label.lower() in stated):
            continue
        cites = {"kind": kind, "label": label, "phrase": phrase, "rows": [_text(r.get("id")) for r in rows],
                 "count": len(rows), "of": n}
        lines.append(_line(EXPLAIN_SLOTS[0], BASIS_REPORT_OBSERVATION, observation_text(kind, len(rows), n, phrase),
                           links=[{"url": _text(r.get("source_url")), "text": str(i + 1)} for i, r in enumerate(rows)],
                           cites=cites))
        if kind == "identifier":
            stated.add(label.lower())  # stated once: a case variant later in the list is the same identifier
        if len(lines) == EXPLAIN_MAX_OBSERVATIONS:
            break
    return lines


def reviewed_observation_warnings(reason: Mapping[str, Any] | None, tokens: Any) -> list[str]:
    """QA WARNINGS, never errors: a printed reviewed reason that names identifiers, on a page whose report
    observations name an identifier the reason does not. Both stay printed (two findings are kept as two); the
    warning asks a person to re-read the entry."""
    if not isinstance(reason, Mapping):
        return []
    named = reviewed_identifiers(_text(reason.get("reason")))
    if not named:
        return []
    mine = {t.lower() for t in named}
    out = []
    for token in sorted({_text(t) for t in tokens or () if _text(t)}):
        if token.lower() not in mine:
            out.append(f"{_text(reason.get('id'))}: names {', '.join(named)}; a report observation on this page "
                       f"names {token}, which it does not")
    return out



def _issue_fields(issue: Mapping[str, Any]) -> dict[str, str]:
    """A roll-up row's structured fields only: never Microsoft's title or description (not publishable)."""
    return {k: _text(issue.get(k)) for k in ("state", "build", "kb", "resolved_by")}


def _line(slot: str, basis: str, text: str, *, links: list[dict[str, str]] | None = None,
          cites: dict[str, Any]) -> dict[str, Any]:
    return {"slot": slot, "basis": basis, "text": text, "links": list(links or []), "cites": cites}


def explanation(record: dict[str, Any] | None, *, printed: dict[str, Any] | None = None, reasons: Any = (),
                fixed_reason_ids: Any = (), lifecycle_entry: dict[str, Any] | None = None, counted_rows: Any = (),
                line_status: dict[str, Any] | None = None, observations: Any = ()) -> dict[str, Any]:
    """THE explanation block for one page: {"rule", "slots": [{"label", "lines": [{text, basis, links, cites}]}]}
    in EXPLAIN_SLOTS order, every slot holding cited lines or exactly one "Not established." line.

    Inputs are what the page already prints or counts: `printed` the verdict row the gate prints (None: no verdict),
    `reasons` the reviewed entries it names (in its order), `fixed_reason_ids` those whose fixed-in line the verdict
    box prints, `lifecycle_entry` the verified withdrawal behind a printed AVOID, `counted_rows` the canonical counted
    population, `line_status` the servicing line's Release Health roll-up (release_health_line_status of that line's
    newest record), `observations` the page's admissible report observations (lib/report_facts_output.
    observations_for; none: no line). Decides nothing."""
    rec = record or {}
    rows = [r for r in (counted_rows or ()) if isinstance(r, dict)]
    n = len(rows)
    pid = _text(rec.get("product_id"))
    vendor = _vendor(rec)
    product = _text(rec.get("update_product")) or pid
    page_build = _text(rec.get("target_build"))
    lines: list[dict[str, Any]] = []
    verdict = _text((printed or {}).get("verdict"))
    # The roll-up must be this page's OWN servicing line's (the caller's keying is not trusted), and every resolved
    # issue's span over this build must be decidable; otherwise no Release Health line at all (fails closed).
    # The roll-up the remedy lines are checked against: this page's own line's, read even when a span is undecidable
    # (the active issues do not depend on it). None on a Windows page = no remedy line that names an update.
    own_status = line_status if status_on_line(line_status, rec) else None
    # THE applicability authority: which of the line's issues apply to THIS build (known_issue_applicability).
    applies = known_issue_applicability(own_status, rec) if own_status else None
    status_link = [{"url": applies["url"], "text": f"{vendor} release-health status"}] if applies else []

    # What breaks
    kind = _code_kind(pid)
    code_lines = nest_code_groups(install_code_groups(rec, rows))
    for group in code_lines:
        cited = group["rows"]
        exit_code = "7" if kind == "acrobat" else ""
        nested = [(len(inner["rows"]), inner["code"]) for inner in group["nested"]]
        cites: dict[str, Any] = {"rows": [_text(r.get("id")) for r in cited], "count": len(cited), "of": n,
                                 "code": group["code"]}
        if exit_code:
            cites["exit_code"] = exit_code
        if group["nested"]:
            cites["nested"] = [{"code": inner["code"], "rows": [_text(r.get("id")) for r in inner["rows"]],
                                "count": len(inner["rows"]), "within": inner["within"]} for inner in group["nested"]]
        lines.append(_line(EXPLAIN_SLOTS[0], BASIS_INSTALL_CODE,
                           install_code_text(kind, len(cited), n, group["code"], exit_code, nested),
                           links=[{"url": _text(r.get("source_url")), "text": str(i + 1)} for i, r in enumerate(cited)],
                           cites=cites))
    reasons = [dict(e) for e in reasons or () if isinstance(e, Mapping)]
    if printed is not None and reasons:
        ids = [_text(e.get("id")) for e in reasons]
        if len(reasons) == 1:
            text, extra = reviewed_pointer(reasons[0], reviewed_reader_support(rec, reasons[0], rows), code_lines)
            lines.append(_line(EXPLAIN_SLOTS[0], BASIS_REVIEWED_FINDING, text, cites=dict({"reasons": ids}, **extra)))
        else:
            lines.append(_line(EXPLAIN_SLOTS[0], BASIS_REVIEWED_FINDING, EXPLAIN_REVIEWED_WHAT_MANY,
                               cites={"reasons": ids}))
    # After the reviewed pointer, never between it and the code line its "reports above" refers to.
    lines += observation_lines(observations, code_lines, n)
    if applies:
        active = applies["active"]
        text = EXPLAIN_LINE_APPLIES.format(vendor=vendor, product=product, line=applies["line"],
                                           date=applies["checked"], issues=_issues_phrase(len(active)))
        if active:
            text = text[:-1] + ": " + named_once(
                [f"Build {i['build']} ({i['kb']}, {_build_relation(i['build'], page_build)})" for i in active]) + "."
        if applies["safeguard"]:
            text += " " + EXPLAIN_LINE_SAFEGUARD.format(
                k=applies["safeguard"], verb="carries" if applies["safeguard"] == 1 else "carry",
                holds="a safeguard hold" if applies["safeguard"] == 1 else "safeguard holds")
        base = {"record": applies["record"], "field": "official_patch_notes_body", "checked": applies["checked"]}
        lines.append(_line(EXPLAIN_SLOTS[0], BASIS_LINE_STATUS, text, links=status_link,
                           cites=dict(base, header=applies["header"],
                                      issues=[_issue_fields(i) for i in applies["on_line_active"]],
                                      applicable=[_issue_fields(i) for i in active])))
        for span in applies["historical"]:
            issue = span["issue"]
            by = ""
            if issue["resolved_by"]:
                by = f" by {issue['resolved_by']}" + (f" (Build {issue['resolved_build']}, {span['fixed']})"
                                                      if span["fixed"] else "")
            lines.append(_line(EXPLAIN_SLOTS[0], BASIS_LINE_STATUS,
                               EXPLAIN_LINE_SPAN.format(vendor=vendor, build=issue["build"], kb=issue["kb"],
                                                        relation=span["began"], by=by),
                               links=status_link, cites=dict(base, field=_issue_source_field(issue),
                                                             issues=[_issue_fields(issue)])))
        unknown = len(applies["undetermined"]) + applies["unlisted"]
        if unknown:
            lines.append(_line(EXPLAIN_SLOTS[0], BASIS_LINE_STATUS,
                               EXPLAIN_LINE_UNDETERMINED.format(
                                   vendor=vendor, product=product, line=applies["line"],
                                   issues="a known issue" if unknown == 1 else f"{unknown} known issues"),
                               links=status_link,
                               cites=dict(base, undetermined=[_issue_fields(i) for i in applies["undetermined"]],
                                          unlisted=applies["unlisted"])))
    if _text(rec.get("official_notes_known_issue")) == "declared":
        url = _text(rec.get("official_patch_notes_source_url")) or _text(rec.get("update_source_url"))
        lines.append(_line(EXPLAIN_SLOTS[0], BASIS_NOTES_DECLARED, EXPLAIN_NOTES_DECLARED.format(vendor=vendor),
                           links=[{"url": url, "text": f"{vendor} release notes"}] if url else [],
                           cites={"record": _text(rec.get("permalink")), "field": "official_notes_known_issue"}))

    # Who is affected
    if printed is not None:
        seen: set[str] = set()
        for entry in reasons:
            scope = _text(entry.get("scope"))
            if scope and scope not in seen:
                seen.add(scope)
                same = [_text(e.get("id")) for e in reasons if _text(e.get("scope")) == scope]
                text = EXPLAIN_REVIEWED_WHO.format(scope=scope) if len(reasons) == 1 else \
                    EXPLAIN_REVIEWED_WHO_MANY.format(k="One" if len(same) == 1 else len(same), m=len(reasons),
                                                     verb="applies" if len(same) == 1 else "apply", scope=scope)
                lines.append(_line(EXPLAIN_SLOTS[1], BASIS_REVIEWED_FINDING, text,
                                   cites={"reasons": same, "scope": scope}))
    life = lifecycle_entry if verdict == AVOID and isinstance(lifecycle_entry, dict) else None
    life_url = _text((life or {}).get("official_url"))
    if life and life_url.startswith("https://") and _text(life.get("kb")):
        link = [{"url": life_url, "text": f"{vendor} support article for {_text(life.get('kb'))}"}]
        cite = {"lifecycle": _text(life.get("id")), "checked": _text(life.get("verified_at")),
                "relationship": _text(life.get("relationship"))}
        lines.append(_line(EXPLAIN_SLOTS[1], BASIS_WITHDRAWAL,
                           EXPLAIN_WITHDRAWAL_WHO.format(vendor=vendor, kb=_text(life.get("kb"))),
                           links=link, cites=cite))

    # What you can do
    fixed = {str(x) for x in fixed_reason_ids or ()}
    for entry in reasons:
        if printed is not None and _text(entry.get("id")) in fixed and _text(entry.get("fixed_in")):
            scope = _text(entry.get("scope"))
            if len(reasons) == 1:
                text = EXPLAIN_REVIEWED_FIXED.format(product=product, fixed_in=_text(entry.get("fixed_in")))
            elif scope and sum(1 for e in reasons if _text(e.get("scope")) == scope) == 1:
                text = EXPLAIN_REVIEWED_FIXED_SCOPED.format(scope=scope, product=product,
                                                            fixed_in=_text(entry.get("fixed_in")))
            else:
                continue  # several findings and no scope that names this one alone: no line (fails closed)
            cites = {"reasons": [_text(entry.get("id"))], "fixed_in": _text(entry.get("fixed_in"))}
            if pid == WINDOWS:
                # A Windows fixed-in names an update: it carries the active-issue check (undecidable: no line).
                caution = remedy_caution(own_status, _text(entry.get("fixed_in")), _text(entry.get("fixed_in")),
                                         vendor)
                if caution is None:
                    continue
                text += caution
                cites.update(_remedy_cites(own_status, _text(entry.get("fixed_in")), _text(entry.get("fixed_in")),
                                           vendor))
            lines.append(_line(EXPLAIN_SLOTS[2], BASIS_REVIEWED_FINDING, text, cites=cites))
    if life and life_url.startswith("https://") and _text(life.get("replacement_kb")):
        branch = page_build.split(".")[0] if page_build else ""
        builds = [b for b in life.get("replacement_builds") or [] if branch and _text(b).split(".")[0] == branch]
        replacement = _text(life.get("replacement_kb")) + (f" (Build {_text(builds[0])})" if len(builds) == 1 else "")
        text = EXPLAIN_WITHDRAWAL_DO.format(vendor=vendor, replacement=replacement)
        cites = dict(cite, replacement_kb=_text(life.get("replacement_kb")))
        caution = ""
        if pid == WINDOWS:
            target = _text(builds[0]) if len(builds) == 1 else ""
            caution = remedy_caution(own_status, target, _text(life.get("replacement_kb")), vendor)
            cites.update(_remedy_cites(own_status, target, _text(life.get("replacement_kb")), vendor))
        if caution is not None:
            lines.append(_line(EXPLAIN_SLOTS[2], BASIS_WITHDRAWAL, text + caution, links=link, cites=cites))
    for span in (applies or {}).get("historical") or []:
        issue = span["issue"]
        if issue["resolved_by"]:
            target = issue["resolved_build"] if span["fixed"] else ""
            caution = remedy_caution(own_status, target, issue["resolved_by"], vendor)
            if caution is None:
                continue  # where the resolving KB stands against the line's active issues is unknown: no line
            kb = issue["resolved_by"] + (f" (Build {issue['resolved_build']})" if span["fixed"] else "")
            lines.append(_line(EXPLAIN_SLOTS[2], BASIS_LINE_STATUS,
                               EXPLAIN_LINE_RESOLVED_DO.format(vendor=vendor, build=issue["build"],
                                                               relation=span["began"], kb=kb) + caution,
                               links=status_link,
                               cites=dict({"record": applies["record"], "field": _issue_source_field(issue),
                                           "checked": applies["checked"], "issues": [_issue_fields(issue)]},
                                          **_remedy_cites(own_status, target, issue["resolved_by"], vendor))))

    body = _text((printed or {}).get("body"))
    precaution = printed is not None and (TEST_FIRST_INSTALL in body or TEST_FIRST_INSTALL_HISTORICAL in body)
    slots = []
    for label in EXPLAIN_SLOTS:
        mine = [{k: v for k, v in line.items() if k != "slot"} for line in lines if line["slot"] == label]
        empty = EXPLAIN_PRECAUTION_ONLY if label == EXPLAIN_SLOTS[2] and precaution else EXPLAIN_NOT_ESTABLISHED
        slots.append({"label": label, "lines": mine or [{"text": empty}]})
    return {"rule": EXPLAIN_RULE, "slots": slots}


def explanation_established(expl: Any) -> bool:
    """Whether any slot carries a cited line."""
    return isinstance(expl, Mapping) and any(
        _text(line.get("basis")) for slot in expl.get("slots") or [] if isinstance(slot, Mapping)
        for line in slot.get("lines") or [] if isinstance(line, Mapping))


def observation_problems(line: Mapping[str, Any], rows: Mapping[str, Mapping[str, Any]], stated: set[str],
                         vocabulary: Mapping[str, Any] | None = None) -> list[str]:
    """Why one report-observation line may not be printed, recounted from its own citation and the page's counted
    rows (by id): a kind with no template; fewer than EXPLAIN_MIN_ROWS cited rows, a row cited twice or not counted
    here; a count, total, text or links that are not its cited rows'; cited rows that are not separate reports; a
    phrase outside the file's allowed form or (with `vocabulary`) not the one its label id stands for; an identifier
    absent from a cited row's stored text, or one an install-code line on the page already states."""
    from . import report_facts_output as rfo  # noqa: PLC0415 - it imports this module
    text = _text(line.get("text"))
    cites = line.get("cites") if isinstance(line.get("cites"), Mapping) else {}
    kind, label, phrase = _text(cites.get("kind")), _text(cites.get("label")), _text(cites.get("phrase"))
    if kind not in EXPLAIN_OBSERVATION:
        return [f"a report-observation line of kind {kind!r}, which has no template: {text[:80]!r}"]
    ids = [_text(i) for i in cites.get("rows") or []]
    if len(ids) < EXPLAIN_MIN_ROWS or len(set(ids)) != len(ids) or any(i not in rows for i in ids):
        return [f"a report-observation line cites rows this page does not count: {ids}"]
    cited = [rows[i] for i in ids]
    urls = [_text(link.get("url")) for link in line.get("links") or [] if isinstance(link, Mapping)]
    problems = []
    if cites.get("count") != len(ids) or cites.get("of") != len(rows) \
            or text != observation_text(kind, len(ids), len(rows), phrase) \
            or urls != [_text(r.get("source_url")) for r in cited]:
        problems.append(f"a report-observation line whose count, total, text or links are not its cited rows': "
                        f"{text[:80]!r}")
    if len(rfo.separate_reports(cited, _text(cited[0].get("product_id")))) != len(ids):
        problems.append(f"a report-observation line whose cited rows are not each a separate report: {text[:80]!r}")
    if kind == "identifier":
        if label != phrase or rfo.token_problems(label):
            problems.append(f"a report-observation line naming an identifier outside the allowed form: {text[:80]!r}")
        elif not all(rfo.token_present(r, label) for r in cited):
            problems.append(f"a report-observation line naming an identifier absent from a cited report: {ids}")
        elif label.lower() in stated:
            problems.append(f"a report-observation line repeating an install-code line's identifier: {label}")
    elif not rfo.LABEL_ID_RE.match(label) or rfo.phrase_problems(phrase) \
            or (vocabulary is not None and _text(vocabulary.get(label)) != phrase):
        problems.append(f"a report-observation line whose phrase is not its label's: {text[:80]!r}")
    return problems


def explanation_problems(expl: Any, counted_rows: Any = (), vocabulary: Mapping[str, Any] | None = None) -> list[str]:
    """Why an explanation block may not be printed (fail closed): another slot order; an empty slot; a line with no
    basis or one outside EXPLAIN_BASES; a "Not established." line beside a cited one; a line with no citation; an
    install-code line whose rows are not all counted on this page, number fewer than EXPLAIN_MIN_ROWS, or whose
    count, total, code or links disagree with them; a report-observation line outside "What breaks", beyond
    EXPLAIN_MAX_OBSERVATIONS, stated twice, or that observation_problems refuses (`vocabulary`: the installed
    report observations' wording, when known); a link that is not https; a forbidden word."""
    if not isinstance(expl, Mapping):
        return ["the explanation is not a mapping"]
    problems: list[str] = []
    slots = expl.get("slots")
    if not isinstance(slots, list) or [_text(s.get("label")) if isinstance(s, Mapping) else "" for s in slots] \
            != list(EXPLAIN_SLOTS):
        return [f"the explanation's slots are not {list(EXPLAIN_SLOTS)} in that order"]
    rows = {_text(r.get("id")): r for r in (counted_rows or ()) if isinstance(r, dict)}
    # The page's install-code lines by code (with their nested groups), for the subset and pointer checks.
    code_rows: dict[str, set[str]] = {}
    code_sets: list[tuple[str, set[str]]] = []
    for line in (slots[0].get("lines") or []) if isinstance(slots[0], Mapping) else []:
        if isinstance(line, Mapping) and _text(line.get("basis")) == BASIS_INSTALL_CODE \
                and isinstance(line.get("cites"), Mapping):
            mine = {_text(i) for i in line["cites"].get("rows") or []}
            code_rows[_text(line["cites"].get("code"))] = mine
            code_sets.append((_text(line["cites"].get("code")), mine))
    for i, (code, mine) in enumerate(code_sets):
        if any(j != i and mine <= theirs for j, (_c, theirs) in enumerate(code_sets)):
            problems.append(f"What breaks: the install-code group {code} is part of another group's reports but is "
                            "printed as a separate line")
    # Every identifier the install-code lines state (nested groups included): an observation never repeats one.
    stated = {code.lower() for code, _mine in code_sets}
    for line in (slots[0].get("lines") or []) if isinstance(slots[0], Mapping) else []:
        if isinstance(line, Mapping) and _text(line.get("basis")) == BASIS_INSTALL_CODE \
                and isinstance(line.get("cites"), Mapping):
            stated |= {_text(inner.get("code")).lower() for inner in line["cites"].get("nested") or []
                       if isinstance(inner, Mapping)}
    # An identifier in any case is the same identifier: two case variants are one observation stated twice.
    observed = [(kind, label.lower() if kind == "identifier" else label)
                for kind, label in ((_text(line["cites"].get("kind")), _text(line["cites"].get("label")))
                                    for slot in slots if isinstance(slot, Mapping) for line in slot.get("lines") or []
                                    if isinstance(line, Mapping)
                                    and _text(line.get("basis")) == BASIS_REPORT_OBSERVATION
                                    and isinstance(line.get("cites"), Mapping))]
    if len(observed) > EXPLAIN_MAX_OBSERVATIONS:
        problems.append(f"What breaks: {len(observed)} report-observation lines, more than "
                        f"{EXPLAIN_MAX_OBSERVATIONS}")
    if len(set(observed)) != len(observed):
        problems.append("What breaks: a report observation stated twice")
    for slot in slots:
        label = _text(slot.get("label"))
        lines = slot.get("lines")
        if not isinstance(lines, list) or not lines or not all(isinstance(x, Mapping) for x in lines):
            problems.append(f"{label}: no lines")
            continue
        plain = [x for x in lines if not _text(x.get("basis"))]
        allowed = {EXPLAIN_NOT_ESTABLISHED, EXPLAIN_PRECAUTION_ONLY} if label == EXPLAIN_SLOTS[2] \
            else {EXPLAIN_NOT_ESTABLISHED}
        if plain and (len(lines) != 1 or _text(plain[0].get("text")) not in allowed or plain[0].get("links")):
            problems.append(f"{label}: a line without a cited basis that is not exactly {EXPLAIN_NOT_ESTABLISHED!r}")
        for line in lines:
            text, basis = _text(line.get("text")), _text(line.get("basis"))
            bad = EXPLAIN_FORBIDDEN_RE.search(text)
            if bad:
                problems.append(f"{label}: says {bad.group(0)!r}: {text[:80]!r}")
            for link in line.get("links") or []:
                if not isinstance(link, Mapping) or not _text(link.get("url")).startswith("https://") \
                        or not _text(link.get("text")):
                    problems.append(f"{label}: a link that is not an https URL with text")
            if not basis:
                continue
            cites = line.get("cites")
            if basis not in EXPLAIN_BASES:
                problems.append(f"{label}: basis {basis!r} is not one this rule writes")
            elif not isinstance(cites, Mapping) or not cites:
                problems.append(f"{label}: a {basis} line cites nothing")
            elif basis == BASIS_INSTALL_CODE:
                ids = [_text(i) for i in cites.get("rows") or []]
                code = _text(cites.get("code"))
                urls = [_text(link.get("url")) for link in line.get("links") or [] if isinstance(link, Mapping)]
                exit_code = _text(cites.get("exit_code"))
                kind = "acrobat" if exit_code else WINDOWS
                nested_ok = True
                nested: list[tuple[int, str]] = []
                for inner in cites.get("nested") or []:
                    inner_ids = [_text(i) for i in (inner.get("rows") or [])] if isinstance(inner, Mapping) else []
                    if not inner_ids or len(inner_ids) < EXPLAIN_MIN_ROWS or len(set(inner_ids)) != len(inner_ids) \
                            or not set(inner_ids) <= set(ids) or inner.get("count") != len(inner_ids) \
                            or _text(inner.get("within")) != code or not _text(inner.get("code")):
                        nested_ok = False
                        break
                    nested.append((len(inner_ids), _text(inner.get("code"))))
                if len(ids) < EXPLAIN_MIN_ROWS or len(set(ids)) != len(ids) or any(i not in rows for i in ids):
                    problems.append(f"{label}: an install-code line cites rows this page does not count: {ids}")
                elif not nested_ok:
                    problems.append(f"{label}: an install-code line whose nested group is not part of its reports or "
                                    f"names another group than its own: {text[:80]!r}")
                elif cites.get("count") != len(ids) or cites.get("of") != len(rows) \
                        or (exit_code and not exit_code.isdigit()) \
                        or text != install_code_text(kind, len(ids), len(rows), code, exit_code, nested) \
                        or urls != [_text((rows.get(i) or {}).get("source_url")) for i in ids] or not code:
                    problems.append(f"{label}: an install-code line whose count, total, code or links are not its "
                                    f"cited rows': {text[:80]!r}")
            elif basis == BASIS_REPORT_OBSERVATION:
                if label != EXPLAIN_SLOTS[0]:
                    problems.append(f"{label}: a report-observation line outside {EXPLAIN_SLOTS[0]!r}")
                else:
                    problems += [f"{label}: {p}" for p in observation_problems(line, rows, stated, vocabulary)]
            elif basis == BASIS_REVIEWED_FINDING and label == EXPLAIN_SLOTS[0] \
                    and len(cites.get("reasons") or []) == 1 and text != EXPLAIN_REVIEWED_WHAT_MANY:
                want = reviewed_pointer_text(cites, code_rows)
                if want is None or text != want:
                    problems.append(f"{label}: a reviewed-finding pointer that its citation does not state: "
                                    f"{text[:80]!r}")
            elif basis in (BASIS_LINE_STATUS, BASIS_WITHDRAWAL) and not (line.get("links") and _text(cites.get("checked"))):
                problems.append(f"{label}: a {basis} line without its official link and checked date")
    problems += _remedy_problems(slots)
    return problems


def _remedy_problems(slots: list[Any]) -> list[str]:
    """The remedy rule, re-derived from each line's own citation: a "What you can do" line that names an update (a
    KB or a dotted build) must cite the update and the line's active issues, and its text must end with exactly the
    caution remedy_caution words from them (none when none applies; an undecidable one is never printed). Its active
    issues must be the ones the page's Release Health line cites."""
    problems: list[str] = []
    stated = {tuple(sorted((_text(i.get("build")), _text(i.get("kb"))) for i in (line.get("cites") or {}).get("issues")
                           or [] if isinstance(i, Mapping)))
              for line in (slots[0].get("lines") or []) if isinstance(line, Mapping)
              and line.get("basis") == BASIS_LINE_STATUS and _text((line.get("cites") or {}).get("header"))}
    for line in slots[2].get("lines") or []:
        if not isinstance(line, Mapping) or not _text(line.get("basis")):
            continue
        text = _text(line.get("text"))
        cites = line.get("cites") if isinstance(line.get("cites"), Mapping) else {}
        remedy = cites.get("remedy")
        if not isinstance(remedy, Mapping):
            if REMEDY_TOKEN_RE.search(text):
                problems.append(f"What you can do: names an update without its active-issue check: {text[:80]!r}")
            continue
        active = [dict(i, state="active") for i in cites.get("active_on_line") or [] if isinstance(i, Mapping)]
        want = remedy_caution({"active": len(active), "origins_complete": True, "issues": active},
                              _text(remedy.get("build")), _text(remedy.get("kb")), _text(remedy.get("vendor")))
        if want is None:
            problems.append(f"What you can do: an update whose place against the active issues is unknown: {text[:80]!r}")
        elif (want and not text.endswith(want)) or (not want and "Caution:" in text):
            problems.append(f"What you can do: an update at or after an active issue's start without the caution "
                            f"naming it: {text[:80]!r}")
        mine = tuple(sorted((_text(i.get("build")), _text(i.get("kb"))) for i in active))
        if stated and stated != {mine}:
            problems.append(f"What you can do: cites other active issues than the Release Health line: {text[:80]!r}")
    return problems
