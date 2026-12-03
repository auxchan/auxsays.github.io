#!/usr/bin/env python3
"""Collect version-scoped OBS Studio GitHub Issue evidence.

This collector is intentionally narrow: it only reads GitHub Issues from
obsproject/obs-studio and only counts candidates that explicitly name the
requested OBS version in the issue title or body.

The shared Phase A runner wraps this collector via patch_collectors/obs.py so
OBS participates in the same automated evidence framework as other products
without changing its production behavior.
"""
from __future__ import annotations
from patch_collectors import runtime_budget as rb

import argparse
import json
import re
import sys
import textwrap
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from lib import evidence_classification as ec
from lib import evidence_facts
from lib import github_api
from lib.normalize import split_front_matter, atomic_write_text
from lib.patch_identity import patch_key
from lib.report_counts import counted_evidence_counts
from lib.target_outcome import target_is_contradicted

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_PATH = ROOT / "_data" / "consensus_evidence.yml"
GENERATED_DIR = ROOT / "updates" / "generated"
API_ROOT = github_api.API_ORIGIN
SEARCH_PER_PAGE = 100
REPO = "obsproject/obs-studio"
PRODUCT_ID = "obs-studio"
SOURCE_NAME = "obsproject/obs-studio"
VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z][0-9A-Za-z.-]*)?$")

# Deterministic "concrete user-facing issue" vocabulary. A candidate that names the
# exact version but contains none of these problem indicators is treated as a generic
# complaint / question / announcement and is NOT counted. Kept as a visible, testable
# keyword list (no AI, no external services); matched against title + scrubbed body only
# (labels are excluded because they can be auto-applied).
CONCRETE_ISSUE_TERMS = (
    "crash", "freeze", "frozen", "freezing", "hang", "hangs", "hanging",
    "black screen", "green screen", "blue screen", "bsod",
    "no audio", "no sound", "no video", "no display", "no signal", "no output",
    "won't start", "wont start", "doesn't start", "does not start", "not starting",
    "won't launch", "wont launch", "fails to launch", "won't open", "can't open", "cannot open",
    "won't install", "can't install", "cannot install", "failed to install", "install fail", "installation fail",
    "won't update", "can't update", "failed to update", "update fail",
    "fails", "failed", "failing", "failure", "fails to",
    "not working", "doesn't work", "does not work", "no longer works", "stopped working", "quit working",
    "broken", "broke", "breaks", "breaking",
    "regression", "regressed",
    "error", "errors", "glitch", "artifact", "artifacts",
    "stutter", "stuttering", "dropped frame", "dropped frames", "drop frames", "frame drop", "skipped frames",
    "corrupt", "corrupted", "corruption", "data loss",
    "lag", "laggy", "slowdown", "slow to", "very slow", "extremely slow",
    "memory leak", "high cpu", "cpu usage", "100% cpu", "gpu usage", "overheat",
    "incompatible", "not compatible", "compatibility issue",
    "vulnerability", "exploit", "security issue", "security flaw",
)

# Word-anchored match: a leading word boundary prevents internal-substring false
# positives (e.g. "changelog" must not match "hang", "terror" must not match "error")
# while allowing plural/tense suffixes (crash -> crashes/crashed/crashing).
CONCRETE_ISSUE_RE = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in CONCRETE_ISSUE_TERMS) + r")", re.I)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_date(value: Any) -> "datetime.date | None":  # type: ignore[name-defined]
    """Parse an ISO date/datetime string (e.g. '2026-04-02' or '2026-04-02T00:00:00Z')
    into a date. Returns None when the value is missing or not a recognizable date —
    the caller decides how to treat an unknown date (never invents one)."""
    text = str(value or "").strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if not match:
        return None
    try:
        return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), tzinfo=timezone.utc).date()
    except ValueError:
        return None


def issue_source_date(issue: dict[str, Any]):
    """The report's own date = the GitHub issue creation date (created_at)."""
    return parse_date(issue.get("created_at"))


# A served timestamp that names its own zone: GitHub's '2026-10-06T15:01:08Z', the forum's
# '2026-10-12T20:41:00+0100'. A value without a zone has no knowable UTC day.
_ZONED_STAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)(Z|[+-]\d{2}:?\d{2})$")


def report_source_day(issue: dict[str, Any]) -> str | None:
    """The day the report itself was posted, as the evidence row stores it in `source_date`.

    It is read from the SAME value the release-date gate reads (`issue_source_date`): the GitHub
    issue's own `created_at`, or, for a forum thread, the opening post's own <time>, which
    `obs_forum_source.parse_opening_post` hands over under the same key. Never `updated_at` or
    `closed_at`, never a later reply, never `captured_at`: each of those is last activity or
    collection time, not when the report was written.

    The format and meaning are the store's, as AUX-090 wrote them for the rows dated before this
    existed: 'YYYY-MM-DD', the UTC day of that instant. The gate keeps reading the timestamp's own
    calendar day, unchanged. The two can differ only for a post made just after local midnight (the
    forum serves +0100 in summer); GitHub serves UTC, so for an issue they are always the same day.

    None when the value is missing, is not a timestamp, or names no time zone: its UTC day is then
    unknown, and a guessed day would be a date the source never stated. The row is then stored
    without a date, exactly as before, and the gate has already decided on its own reading.
    """
    match = _ZONED_STAMP_RE.match(str(issue.get("created_at") or "").strip())
    if not match:
        return None
    zone = match.group(2)
    if zone == "Z":
        zone = "+00:00"
    elif ":" not in zone:
        zone = zone[:3] + ":" + zone[3:]
    try:
        instant = datetime.fromisoformat(match.group(1) + zone)
    except ValueError:
        return None
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%d")


def slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return value[:80].strip("-")


def request_json_with_meta(url: str) -> tuple[Any, dict[str, str]]:
    """One GitHub API GET through the shared transport (lib/github_api.py): paced, a truthful
    User-Agent, the run's runtime budget, and the first refusal stops every later GitHub request."""
    return github_api.get_json(url, endpoint_family="obs_github")


def request_json(url: str) -> Any:
    return request_json_with_meta(url)[0]


def search_issues(version: str, since: str | None, max_pages: int) -> list[dict[str, Any]]:
    """Every issue the search returns for this version, up to `max_pages` pages.

    Paging follows GitHub's contract (rel="next" in the Link header). It used to stop only on an
    EMPTY page, so every version with fewer than 100 hits spent a second search on a page that could
    only be empty -- 11 of 18 versions return nothing at all.
    """
    query = f'repo:{REPO} is:issue "{version}"'
    if since:
        query += f" created:>={since}"
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page in range(1, max(1, max_pages) + 1):
        encoded = urllib.parse.urlencode({"q": query, "per_page": str(SEARCH_PER_PAGE), "page": str(page)})
        url = f"{API_ROOT}/search/issues?{encoded}"
        payload, meta = request_json_with_meta(url)
        items = payload.get("items") or []
        if not items:
            break
        for item in items:
            if item.get("pull_request"):
                continue
            issue_url = str(item.get("url") or "")
            if issue_url and issue_url not in seen:
                seen.add(issue_url)
                results.append(item)
        if not github_api.has_next_page(meta, payload, page=page, per_page=SEARCH_PER_PAGE):
            break
    return results


def fetch_issue(item: dict[str, Any]) -> dict[str, Any]:
    """The issue as GitHub serves it now, which is what every acceptance decision reads.

    KEPT DELIBERATELY. The search item carries the same fields, but from the search INDEX, which can
    lag an edit; a reporter who later adds "fixed in 32.1.2" changes what the role check reads. That
    equivalence cannot be proven offline, so the fetch stays -- through the shared transport.

    An ordinary failure (a 404 for a moved issue, a 5xx, the network) falls back to the search item,
    exactly as before. A REFUSAL is different: the transport has stopped the run, and evaluating the
    rest of this version from search items would publish a collection GitHub cut short as a complete
    one, so it propagates and the version is reported as not collected.
    """
    url = str(item.get("url") or "")
    if not url:
        return item
    try:
        issue = request_json(url)
        return issue if isinstance(issue, dict) else item
    except github_api.GitHubError as exc:
        if github_api.is_stop(exc):
            raise
        return item
    except Exception:
        return item


def exact_version_re(version: str) -> re.Pattern[str]:
    """Match the version as its own identity, not as a prefix of a longer one.

    The right-hand guard was `(?![0-9.])`, which also refused a version at the END OF A
    SENTENCE: "I recently updated to 32.2.2." matched nothing. That costs little on GitHub,
    where the issue template carries the version on a line of its own, and costs everything on
    a forum, where prose is the only carrier.

    What the guard must exclude is a LONGER VERSION, so it refuses a following digit, or a dot
    THEN a digit. 32.2.21 and 32.2.2.1 still fail; "32.2.2." and "32.2.2," now read as the
    identity they name. Measured over 1,111 OBS issues this moves two outcomes and loses no
    acceptance: one real report is recovered, and obs #13982 stops being refused by accident
    and starts being refused as version_reported_working (see the cue added for it).

    Deliberately NOT applied to _DECLARED_VERSION_TOKEN -- see the note there.
    """
    return re.compile(rf"(?<![0-9.]){re.escape(version)}(?![0-9])(?!\.[0-9])")


def match_basis(issue: dict[str, Any], version: str) -> str | None:
    pattern = exact_version_re(version)
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    if pattern.search(title):
        return "title"
    if pattern.search(body):
        return "body"
    return None


# The issue template asks the reporter which version they are on. That answer is a structured
# self-report of the AFFECTED version, and it is what keeps this fix from being destructive: 164 of
# 188 counted OBS rows declare their version in this field (130 name it ONLY here), so a rule
# demanding defect prose beside the identity would discard most of the legitimate corpus.
DECLARED_VERSION_FIELDS = re.compile(
    r"###\s*OBS Studio Version(?:\s*\(Other\))?\s*\n(.*?)(?=\n###|\Z)", re.I | re.S)
# This KEEPS the stricter `(?![0-9.])` that exact_version_re drops, and the difference is
# deliberate. The consequences are asymmetric: R1 in lib/target_outcome makes a DECLARED
# version immune to every veto, so over-recognising one here grants immunity, while under-
# recognising prose there only drops a report. Measured: relaxing this field would read
# "32.0.0.r2.ga75fdd2-1" (an AUR git build, obs #12669) as a bare 32.0.0 declaration, and the
# nixpkgs build reports #13971/#13972 as declarations of 32.1.2. Do not unify the two.
_DECLARED_VERSION_TOKEN = re.compile(r"(?<![0-9.])\d+(?:\.\d+){1,3}(?![0-9.])")


def declared_versions(issue: dict[str, Any]) -> set[str]:
    """Versions the reporter declared running, from the issue template's own version fields."""
    body = str(issue.get("body") or "")
    found: set[str] = set()
    for block in DECLARED_VERSION_FIELDS.finditer(body):
        found |= set(_DECLARED_VERSION_TOKEN.findall(block.group(1)))
    return found


# One rejection reason per contradicted role, so a refusal stays diagnosable in method health
# rather than collapsing into a single opaque bucket.
CONTRADICTED_REASONS = {
    "working": "version_reported_working",
    "rollback_target": "version_is_rollback_target",
    "fixed_in_target": "version_reported_fixed",
    "reference_only": "version_reference_only",
}


def contradiction_reason(issue: dict[str, Any], version: str) -> str | None:
    """Refuse a version the report itself says is NOT affected.

    ``match_basis`` is pure containment, so "I downgraded to 32.1.2, which doesn't have this
    problem" made 32.1.2 -- the author's fix -- count as a report AGAINST 32.1.2. This asks what
    the report actually says about that version, and vetoes only on explicit contradictory
    language. Silence keeps the existing decision.
    """
    text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
    outcome = target_is_contradicted(text, version, declared_versions(issue))
    if outcome is None:
        return None
    return CONTRADICTED_REASONS.get(outcome.outcome, "version_not_affected_by_report")


def issue_text(issue: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return normalized title/body/labels plus body with template headings removed."""
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    labels = " ".join(str(label.get("name") or "") for label in issue.get("labels") or [] if isinstance(label, dict))
    scrubbed_body = re.sub(
        r"###\s*(OBS Studio Log URL|OBS Studio Crash Log URL|Other OS|Operating System Info|OBS Studio Version(?: \(Other\))?)",
        " ",
        body,
        flags=re.I,
    )
    return title.lower(), body.lower(), labels.lower(), scrubbed_body.lower()


def likely_developer_only(issue: dict[str, Any]) -> bool:
    title, body, labels, scrubbed_body = issue_text(issue)
    combined = f"{title} {scrubbed_body} {labels}"

    developer_terms = (
        "build failure",
        "build fails",
        "fails to build",
        "fails to configure",
        "configure when",
        "compile",
        "compiler",
        "cmake",
        "enable_plugins",
        "github actions",
        "developer",
        "libobs-metal fails",
        "there is no build log",
    )
    end_user_terms = (
        "crashes on quit",
        "crash if",
        "freeze",
        "hang",
        "lag",
        "recording",
        "streaming",
        "audio mixer",
        "web camera",
        "screen capture",
        "black screen",
        "black square",
        "hotkey",
        "pipewire",
        "xcomposite",
        "rescale output",
        "mouse cursor",
    )
    return any(term in combined for term in developer_terms) and not any(term in combined for term in end_user_terms)


# --- The bug-report form as structural evidence of a concrete problem -------------------------------
#
# Every obs-studio issue is filed through ONE issue form (obsproject/.github, ISSUE_TEMPLATE/
# bug_report.yaml; blank issues are disabled). GitHub renders each answer under its field label as a
# `### <label>` heading, and an empty optional field as `_No response_`. Two of the form's fields
# make a report concrete by what they ARE, not by the words in them:
#   - "OBS Studio Log URL": "the obsproject.com URL ... to the OBS log file where this issue
#     occurred" (the crash-log field likewise). An obsproject.com/logs/ link there is the log of
#     the session the reporter says it happened in, uploaded from OBS's own Help menu.
#   - "Current Behavior": "What actually happened?" -- the reporter's own account of the observed
#     behaviour, a separate answer from "Expected Behavior". Older issues carry one "Behavior" field.
# The keyword list alone missed reports that describe a real, logged malfunction in ordinary words
# ("I am signed out of Twitch", "only update every 3 or 4 seconds", "a pop happens in audio"): 6 of
# 60 valid benchmark reports, and 9 of 26 counted reference issues admitted before the list existed.
# Nothing here reads WHICH words the answers use: only that the answers exist, where the form puts
# them. The length floor is a count of letters in any script, so it does not favour English.
#
# A forum post never reaches this path: obs_forum_source collapses all whitespace, so a forum body
# has no line that starts a `###` heading.
_FORM_SECTION_RE = re.compile(r"^###[ \t]+(.+?)[ \t]*$", re.M)
_FORM_LOG_FIELDS = ("obs studio log url", "obs studio crash log url")
_FORM_OBSERVED_FIELDS = ("current behavior", "behavior")
_FORM_EXPECTED_FIELD = "expected behavior"
_OBS_LOG_LINK_RE = re.compile(r"https?://(?:www\.)?obsproject\.com/logs/[A-Za-z0-9_-]{6,}", re.I)
_FORM_NO_RESPONSE_RE = re.compile(r"_no response_", re.I)
_FORM_MARKUP_RE = re.compile(r"<[^>]*>|!?\[[^\]]*\]\([^)]*\)|https?://\S+", re.I)
_LETTER_RE = re.compile(r"[^\W\d_]", re.U)
# "i dont have this option" has 18 letters; "n/a", ".", "no need" and an image-only answer have
# fewer than 12, and none of them states what happened.
MIN_OBSERVED_LETTERS = 12


def form_sections(body: str) -> dict[str, str]:
    """The issue form's answers, keyed by lower-cased field label. The FIRST heading of a label
    wins, so a reporter's later `### Behavior` heading inside an answer cannot replace the form's."""
    text = str(body or "").replace("\r\n", "\n")
    marks = list(_FORM_SECTION_RE.finditer(text))
    sections: dict[str, str] = {}
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        sections.setdefault(mark.group(1).strip().lower(), text[mark.end():end].strip())
    return sections


def _answer_letters(answer: str) -> str:
    """The letters of a form answer once the form's empty marker, HTML tags (an attached
    image), markdown images/links and bare URLs are removed: what the reporter actually wrote."""
    text = _FORM_NO_RESPONSE_RE.sub(" ", answer or "")
    text = _FORM_MARKUP_RE.sub(" ", text)
    return "".join(_LETTER_RE.findall(text)).casefold()


def form_states_logged_observation(issue: dict[str, Any]) -> bool:
    """True when the issue is a filled bug-report form whose log field links the obsproject.com
    log of the session the problem occurred in AND whose observed-behaviour answer states, in at
    least MIN_OBSERVED_LETTERS letters, something other than its expected-behaviour answer."""
    sections = form_sections(str(issue.get("body") or ""))
    if not any(_OBS_LOG_LINK_RE.search(sections.get(field, "")) for field in _FORM_LOG_FIELDS):
        return False
    observed = next((sections[field] for field in _FORM_OBSERVED_FIELDS if field in sections), "")
    observed_letters = _answer_letters(observed)
    if len(observed_letters) < MIN_OBSERVED_LETTERS:
        return False
    return observed_letters != _answer_letters(sections.get(_FORM_EXPECTED_FIELD, ""))


def describes_concrete_issue(issue: dict[str, Any]) -> bool:
    """True when the report names a concrete user-facing problem, by either of two routes:

    - its title or body uses the problem vocabulary (CONCRETE_ISSUE_TERMS: crash, install/update
      failure, capture/encoder/audio/hotkey/plugin regression, performance regression, ...); or
    - it is a filled bug-report form that links the session log and says what actually happened
      (`form_states_logged_observation`), whatever words it uses to say so.

    Generic questions ("anyone having issues?", "is this safe?"), generic dislike ("this version
    sucks"), release announcements, and changelog/official-notes text satisfy neither and return
    False. The second route only ADDS reports: it never refuses one the first route accepts."""
    title, body, labels, scrubbed_body = issue_text(issue)
    if CONCRETE_ISSUE_RE.search(f"{title} {scrubbed_body}"):
        return True
    return form_states_logged_observation(issue)


def release_date_gate(issue: dict[str, Any], release_date) -> str | None:
    """Return a rejection reason when a report must be excluded by the release-date
    gate, else None. A report counts only if its source date is on or after the patch
    release date. When the release date is unknown, the gate is inactive (no date is
    invented). When the release date is known but the report has no parseable source
    date, the report is rejected conservatively (the gate cannot be verified)."""
    if release_date is None:
        return None
    source_date = issue_source_date(issue)
    if source_date is None:
        return "missing_source_date"
    if source_date < release_date:
        return "before_release_date"
    return None


def evaluate_issue(issue: dict[str, Any], version: str, release_date=None) -> tuple[str | None, str | None]:
    """Deterministic acceptance decision for one candidate issue.
    Returns (match_basis, None) when accepted, or (None, rejection_reason) when rejected.
    Order: exact-version -> version-not-contradicted -> developer-only -> generic/no-concrete-issue
    -> release-date.

    The contradiction gate sits immediately after the version match because it answers the same
    question -- is this report about THIS version -- and a version the report names as its fix must
    not reach the later gates at all."""
    basis = match_basis(issue, version)
    if not basis:
        return None, "missing_exact_version"
    contradicted = contradiction_reason(issue, version)
    if contradicted:
        return None, contradicted
    if likely_developer_only(issue):
        return None, "developer_or_build_only"
    if not describes_concrete_issue(issue):
        return None, "generic_or_no_concrete_issue"
    date_reason = release_date_gate(issue, release_date)
    if date_reason:
        return None, date_reason
    return basis, None


# OBS's published theme vocabulary: the same themes, areas and severities as the if-chain this
# replaces, in the same priority order (the first rule wins a tied score). What changed is that the
# words are matched on word boundaries, scored, and weighted toward the issue title. The old
# substring chain read "hang" inside every "change" and "changed", so an issue that mentioned a
# settings change and nothing else was published as "freeze / hang".
_OBS_THEME_RULES: tuple[ec.ThemeRule, ...] = (
    ec.ThemeRule("crash / stability", "application stability", "high", "crash",
                 re.compile(r"\b(?:crash(?:es)?\s+on\s+quit|crash\s+if)\b", re.I), negatable=True),
    ec.ThemeRule("screen capture regression", "screen/window capture", "high", "screen_capture",
                 re.compile(r"\b(?:screen\s+capture|xcomposite|black\s+screen)\b", re.I)),
    ec.ThemeRule("visual capture artifact", "display capture / HDR workflow", "medium", "artifact",
                 re.compile(r"\b(?:black\s+square|mouse\s+cursor)\b", re.I)),
    ec.ThemeRule("audio mixer regression", "audio mixer UI", "medium", "audio",
                 re.compile(r"\baudio\b", re.I)),
    ec.ThemeRule("hotkey regression", "keyboard shortcuts", "medium", "hotkey",
                 re.compile(r"\bhotkeys?\b", re.I)),
    ec.ThemeRule("camera/source regression", "camera source workflow", "medium", "camera",
                 re.compile(r"\b(?:web\s*)?cameras?\b", re.I)),
    ec.ThemeRule("output configuration regression", "output settings", "medium", "output",
                 re.compile(r"\brescale\s+output\b", re.I)),
    # `negatable`: "no freeze since 32.1.2" is not a freeze report.
    ec.ThemeRule("freeze / hang", "application stability", "high", "freeze",
                 re.compile(r"\b(?:freeze\w*|hang(?:s|ing|ed)?)\b", re.I), negatable=True),
    ec.ThemeRule("plugin compatibility", "plugins", "medium", "plugin",
                 re.compile(r"\bplugin\w*\b", re.I)),
)
ec.validate_rules(_OBS_THEME_RULES)

# The replaced chain's substring triggers, verbatim. Sentiment still follows THEM, not the scored
# theme -- see `ec.legacy_substring_sentiment`.
_OBS_SENTIMENT_TRIGGERS = ("crashes on quit", "crash if", "screen capture", "xcomposite", "black screen",
                           "black square", "mouse cursor", "audio", "hotkey", "camera", "rescale output",
                           "freeze", "hang", "plugin")


def classify(issue: dict[str, Any]) -> tuple[str, str, str, str, str]:
    """(theme, workflow_area, platform, severity, sentiment) for one OBS report.

    PLATFORM is positive operating-system evidence or `unknown` (`ec.resolve_platform`), read from
    the title, the body with its template headings removed, and the labels -- a maintainer's
    `platform/windows` triage label is OS evidence. The old scan returned the first of
    windows/macos/linux found anywhere, so "spawns numerous small windows" on a Flatpak (Linux)
    report and an issue naming "Arch Linux and Windows 10" were both published as Windows.

    SENTIMENT IS UNCHANGED, exactly: it is what the old chain returned for the same text --
    `negative` when any of its substring triggers appears, `moderate` otherwise -- even where the
    scored theme now differs. It is verdict-bearing, so the scorer cannot reach it.
    """
    title, _body, labels, scrubbed_body = issue_text(issue)
    body = f"{scrubbed_body} {labels}".strip()
    verdict = ec.score_themes(title, body, _OBS_THEME_RULES)
    platform = ec.resolve_platform(body, heading=title).label
    sentiment = ec.legacy_substring_sentiment(f"{title} {body}", _OBS_SENTIMENT_TRIGGERS)
    if verdict is None:
        return "unspecified issue", "general OBS workflow", platform, "medium", sentiment
    return verdict.theme, verdict.area, platform, verdict.severity, sentiment


def excerpt(text: str, version: str, width: int = 280) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    idx = text.lower().find(version.lower())
    if idx < 0:
        return textwrap.shorten(text, width=width, placeholder="...")
    start = max(0, idx - 90)
    end = min(len(text), idx + width - 90)
    snippet = text[start:end].strip()
    return textwrap.shorten(snippet, width=width, placeholder="...")


def evidence_row(issue: dict[str, Any], version: str, basis: str, captured_at: str,
                 identity: dict[str, str] | None = None) -> dict[str, Any]:
    """One accepted report as an evidence row.

    `identity` lets a second source family supply its own row id, source type/name and URL
    while every other field -- and every acceptance decision upstream -- stays identical. The
    point is that there is ONE set of OBS evidence semantics: a forum report and a GitHub
    issue differ in where they were found, not in what counting them means. Omitting
    `identity` reproduces the GitHub row byte for byte.

    `source_date` is the day the report was posted (`report_source_day`), placed directly after
    `captured_at` as in every OBS row AUX-090 dated. It is a display fact only: no acceptance or
    count reads it, and `evaluate_issue` has decided before this row is built. A report whose
    timestamp gives no UTC day gets no `source_date` key at all, so its row is what it always was.
    """
    number = issue.get("number")
    title = str(issue.get("title") or f"GitHub issue {number}").strip()
    body = str(issue.get("body") or "")
    theme, workflow_area, platform, severity, sentiment = classify(issue)
    ident = identity or {}
    source_day = report_source_day(issue)
    return {
        "id": ident.get("row_id") or f"obs-studio-{slug(version)}-github-issue-{number}",
        "product_id": PRODUCT_ID,
        "update_version": version,
        "source_type": ident.get("source_type") or "github_issue",
        "source_name": ident.get("source_name") or SOURCE_NAME,
        "source_url": (ident.get("source_url") or issue.get("html_url")
                       or f"https://github.com/{REPO}/issues/{number}"),
        "parent_title": title,
        "report_title": title,
        "report_text_excerpt": excerpt(body or title, version),
        "captured_at": captured_at,
        **({"source_date": source_day} if source_day else {}),
        "patch_version_matched": True,
        "matched_version": version,
        "match_basis": basis,
        "counted": True,
        "exclusion_reason": None,
        "issue_theme": theme,
        "workflow_area": workflow_area,
        "platform": platform,
        "severity": severity,
        "sentiment": sentiment,
        "source_weight": 1,
    }


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(row)
    string_fields = {
        "id",
        "product_id",
        "update_version",
        "source_type",
        "source_name",
        "source_url",
        "parent_title",
        "report_title",
        "report_text_excerpt",
        "captured_at",
        "matched_version",
        "match_basis",
        "exclusion_reason",
        "issue_theme",
        "workflow_area",
        "platform",
        "severity",
        "sentiment",
    }
    for field in string_fields:
        value = normalized.get(field)
        if value is not None:
            normalized[field] = str(value)
    if "source_weight" in normalized:
        normalized["source_weight"] = int(normalized["source_weight"] or 1)
    if "counted" in normalized:
        normalized["counted"] = bool(normalized["counted"])
    if "patch_version_matched" in normalized:
        normalized["patch_version_matched"] = bool(normalized["patch_version_matched"])
    return normalized


def parse_existing_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if isinstance(payload, list):
        return [normalize_row(item) for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        evidence = payload.get("evidence") or []
        if not isinstance(evidence, list):
            raise ValueError(f"{path} field 'evidence' must be a list")
        return [normalize_row(item) for item in evidence if isinstance(item, dict)]
    raise ValueError(f"{path} must contain a YAML list or a mapping with an evidence list")


def write_evidence_file(path: Path, rows: list[dict[str, Any]]) -> None:
    payload = {"schema_version": 1, "evidence": [normalize_row(row) for row in rows]}
    atomic_write_text(path, yaml.safe_dump(payload, sort_keys=False, allow_unicode=True, width=1000))


def evidence_key(row: dict[str, Any], field: str) -> tuple[str, str, str]:
    return (
        str(row.get("product_id") or "").strip(),
        str(row.get("update_version") or "").strip(),
        str(row.get(field) or "").strip(),
    )


DISCOVERY_METHOD_BY_SOURCE_TYPE = {"github_issue": "github_issues", "obs_forum_thread": "obs_forum"}


def write_evidence(rows: list[dict[str, Any]],
                   added_out: list[dict[str, Any]] | None = None) -> tuple[int, int, list[dict[str, Any]]]:
    """Append rows that are not already stored, and report the real delta.

    This is the ONE dedupe authority for OBS evidence, and it is what makes a second discovery
    method safe: suppression is keyed on (product, version, id) and (product, version, url), and
    the seen-sets are updated AS the batch is walked, so two methods that hand the same physical
    report to the same call cannot both land it. A cross-method rediscovery therefore becomes
    duplicate telemetry -- accepted minus added -- rather than a second counted row.

    `added_out`, when given, receives exactly the rows that were appended, so a caller can
    attribute the delta per source family without re-deriving the suppression rule itself.
    Re-deriving it is how two predicates drift apart.
    """
    existing = parse_existing_rows(EVIDENCE_PATH)
    seen_ids = {evidence_key(row, "id") for row in existing if row.get("id")}
    seen_urls = {evidence_key(row, "source_url") for row in existing if row.get("source_url")}
    added = 0
    for row in rows:
        id_key = evidence_key(row, "id")
        url_key = evidence_key(row, "source_url")
        if id_key in seen_ids or url_key in seen_urls:
            continue
        # This is OBS's own persistence boundary, so the structured facts are written here (G68), from
        # the row as it will be serialised. Existing rows keep theirs untouched.
        facts = evidence_facts.compute_facts(normalize_row(row))
        row = {k: v for k, v in row.items()
               if k not in evidence_facts.STORED_FIELDS and k != "discovery_method_id"}
        # Which discovery method found the row (provenance only; nothing counts or gates on it).
        # OBS has exactly one method per source family, so the family names the method. A source
        # type with no such mapping is stored unstamped rather than guessed.
        finder = DISCOVERY_METHOD_BY_SOURCE_TYPE.get(str(row.get("source_type") or ""))
        if finder:
            row["discovery_method_id"] = finder
        row = {**row, **facts}
        existing.append(row)
        seen_ids.add(id_key)
        seen_urls.add(url_key)
        added += 1
        if added_out is not None:
            added_out.append(row)
    if added:
        write_evidence_file(EVIDENCE_PATH, existing)
    return added, len(existing), existing


def counted_evidence_count(rows: list[dict[str, Any]], version: str) -> int:
    """This collector's count of accepted reports -- from the ONE canonical population.

    It used to apply its own looser predicate (`counted is not False`, without
    `patch_version_matched`) and then write the result straight into the record's
    `update_report_count`: a private count authority for one product. It happens to agree with the
    canonical predicate on the whole live corpus (all 9 OBS versions, zero delta -- measured, and
    pinned by test), so delegating changes no published number today and stops the two drifting
    tomorrow. Rows are narrowed to this collector's own product FIRST, so no other product's
    evidence can influence -- or, via the build-identity guard, fail -- an OBS count."""
    own = [row for row in rows
           if str(row.get("product_id") or "").strip() == PRODUCT_ID]
    return counted_evidence_counts(own, windows_targets={}).get(
        patch_key(PRODUCT_ID, version, ""), 0)


def front_matter_parts(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    front, body = split_front_matter(text)
    if front is None:
        return {}, text
    data = yaml.safe_load(front) or {}
    return (data if isinstance(data, dict) else {}), body


def write_front_matter(path: Path, data: dict[str, Any], body: str) -> None:
    front = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000).strip()
    atomic_write_text(path, f"---\n{front}\n---\n{body}")


def report_count(data: dict[str, Any]) -> int:
    for key in ("confirmed_patch_specific_report_count", "update_report_count"):
        value = data.get(key)
        if value not in (None, ""):
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
    return 0


def update_obs_record(record_path: Path, count: int, captured_at: str) -> bool:
    data, body = front_matter_parts(record_path)
    if not data:
        return False
    current_count = report_count(data)
    updates: dict[str, Any] = {
        "update_report_count": count,
        "confirmed_patch_specific_report_count": count,
        "evidence_last_checked": captured_at,
        "record_last_updated": captured_at,
        "evidence_scope": "github_issues_pilot",
    }
    if current_count != count and data.get("legacy_report_count") in (None, ""):
        updates["legacy_report_count"] = current_count
        updates["evidence_backfill_status"] = "legacy_manual_count_pending_source_rows"

    changed = any(data.get(key) != value for key, value in updates.items())
    if not changed:
        return False
    data.update(updates)
    write_front_matter(record_path, data, body)
    return True


def apply_consensus_writeback(version: str) -> bool:
    from apply_consensus_to_records import _index_generated_records, apply_collector_record_fields, run_dry_run

    records_index = _index_generated_records()
    results = run_dry_run(
        evidence_path=EVIDENCE_PATH,
        product_id_filter=PRODUCT_ID,
        is_candidate_mode=False,
        records_index=records_index,
        write_requested=True,
    )
    matches = [item for item in results if item["update_version"] == version]
    if len(matches) != 1 or not matches[0].get("would_write"):
        return False
    result = matches[0]
    # Reuse the record the dry-run already resolved by CANONICAL identity rather than re-deriving a
    # key. The index has been keyed by the identity TRIPLE since #58 (4fe9e415); this 2-tuple
    # predates it, so the membership test above never matched and this writeback has been silently
    # inert. Reusing the resolved path is build-exact and cannot drift from the gated group.
    record_rel = result.get("matched_generated_record_path")
    if not record_rel:
        return False
    record_path = ROOT / record_rel
    fields = dict(result["proposed_fields_if_written"])
    data, _body = front_matter_parts(record_path)
    comparable = {k: v for k, v in fields.items() if k != "status_events_append"}
    if all(data.get(k) == v for k, v in comparable.items()):
        return False
    # Report whether bytes actually changed, not merely that we reached the write.
    # `comparable` above always differs (proposed_fields carries a fresh record_last_updated), so
    # the early-exit never fires; the collector boundary then recomputes substantiveness EXCLUDING
    # that timestamp and can legitimately write nothing. Returning True regardless would report
    # record_updated for a no-op -- and in the OBS caller it would suppress the count fallback that
    # runs only `if not record_updated`.
    return bool(apply_collector_record_fields(record_path, fields)["write_plan"]["fields"])


def valid_update_version(value: Any) -> bool:
    return bool(VERSION_RE.fullmatch(str(value or "").strip()))


def active_obs_records() -> list[tuple[str, Path]]:
    records: list[tuple[str, Path]] = []
    for path in sorted(GENERATED_DIR.glob("*.md")):
        data, _body = front_matter_parts(path)
        version = str(data.get("update_version") or "").strip()
        if data.get("update_entry") is True and data.get("product_id") == PRODUCT_ID and valid_update_version(version):
            records.append((version, path))
    return records


def collect(version: str, since: str | None, max_pages: int, release_date=None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candidates = [fetch_issue(item) for item in search_issues(version, since, max_pages)]
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    captured_at = utc_now()
    for issue in candidates:
        basis, reason = evaluate_issue(issue, version, release_date)
        if reason:
            rejected.append({"source_url": issue.get("html_url"), "reason": reason})
            continue
        accepted.append(evidence_row(issue, version, basis, captured_at))
    return accepted, rejected


def release_date_for_record(record_path: Path | None):
    """Patch release date from the generated record's update_published_at, or None."""
    if not record_path:
        return None
    data, _body = front_matter_parts(record_path)
    return parse_date(data.get("update_published_at"))


def since_from_days(days: int | None) -> str | None:
    if days is None:
        return None
    return (datetime.now(timezone.utc) - timedelta(days=max(0, days))).date().isoformat()


def summarize(version: str, mode: str, accepted: list[dict[str, Any]], rejected: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "version": version,
        "mode": mode,
        "candidates_reviewed": len(accepted) + len(rejected),
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "rejection_reasons": {},
        "accepted_urls": [row["source_url"] for row in accepted],
    }
    for item in rejected:
        reason = item["reason"]
        result["rejection_reasons"][reason] = result["rejection_reasons"].get(reason, 0) + 1
    return result


def collect_one(
    version: str,
    record_path: Path | None,
    since: str | None,
    max_pages: int,
    write: bool,
    extra_accepted: list[dict[str, Any]] | None = None,
    extra_rejected: list[dict[str, Any]] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Collect one version from GitHub, merge in any already-evaluated rows from another method,
    and persist the union through the single dedupe authority.

    `extra_accepted` rows must already have passed `evaluate_issue` -- this merges, it does not
    judge. Two properties matter here. The union is written in ONE `write_evidence` call, so
    cross-method duplicate suppression is structural rather than a rule each method remembers.
    And a GitHub outage no longer discards the other family's work: that is the entire reason for
    having a second family, so it reports per-family status instead of one verdict for both.
    """
    release_date = release_date_for_record(record_path)
    extra_accepted = list(extra_accepted or [])
    extra_rejected = list(extra_rejected or [])
    github_error: str | None = None
    try:
        accepted, rejected = collect(version, since, max_pages, release_date)
    except Exception as exc:
        accepted, rejected, github_error = [], [], str(exc) or type(exc).__name__

    if github_error is not None and not extra_accepted and not extra_rejected:
        return 1, {
            "version": version,
            "mode": "write" if write else "dry-run",
            "status": "fetch_failed",
            "error": github_error,
            "candidates_reviewed": 0,
            "accepted_count": 0,
            "rejected_count": 0,
            "github_status": "failed",
            "github_error": github_error,
            "github_accepted_count": 0,
            "github_rejected_count": 0,
        }

    github_accepted_count = len(accepted)
    github_rejected_count = len(rejected)
    # GitHub's own refusals, kept apart from the forum's so each method's health row (and the
    # rejection ledger derived from it, lib.rejection_ledger) names only its own candidates.
    github_rejected = [{"source_url": item.get("source_url"), "reason": item.get("reason")}
                       for item in rejected]
    accepted = accepted + extra_accepted
    rejected = rejected + extra_rejected

    result = summarize(version, "write" if write else "dry-run", accepted, rejected)
    # Per-family status, because one overall status would report a GitHub outage as green the
    # moment the forum returned anything -- a source that failed must never read as healthy.
    result["github_status"] = "failed" if github_error else "ok"
    result["github_accepted_count"] = github_accepted_count
    result["github_rejected_count"] = github_rejected_count
    result["github_rejected"] = github_rejected
    if github_error:
        result["github_error"] = github_error
    if write:
        added_rows: list[dict[str, Any]] = []
        added, total, rows = write_evidence(accepted, added_out=added_rows)
        result["added_rows_by_source_type"] = {
            source_type: sum(1 for row in added_rows
                             if str(row.get("source_type") or "") == source_type)
            for source_type in sorted({str(row.get("source_type") or "") for row in added_rows})
        }
        structured_count = counted_evidence_count(rows, version)
        record_updated = False
        if record_path:
            record_updated = apply_consensus_writeback(version)
            # These two writes are ORTHOGONAL now, so they must not be mutually exclusive. The
            # consensus writeback is bounded to collector-owned fields (freshness) and returns True
            # whenever evidence_last_checked advances -- which is exactly when new evidence arrived,
            # and therefore exactly when the count is most likely stale. Gating the count repair on
            # `not record_updated` would suppress it precisely then. Gate it on the count instead,
            # which is the condition it actually exists for.
            if record_needs_count_update(record_path, structured_count):
                record_updated = update_obs_record(record_path, structured_count,
                                                   utc_now()) or record_updated
        result["evidence_rows_added"] = added
        result["evidence_rows_total"] = total
        result["structured_count_for_version"] = structured_count
        result["obs_record_updated"] = record_updated
    return 0, result


def record_needs_count_update(record_path: Path, count: int) -> bool:
    data, _body = front_matter_parts(record_path)
    if not data:
        return False
    return report_count(data) != count


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect OBS Studio GitHub Issue evidence for patch versions.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--version", help="OBS Studio update_version to collect.")
    target.add_argument("--all-active-obs", action="store_true", help="Collect all generated OBS update records with valid versions.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--write", action="store_true")
    parser.add_argument("--since", help="Optional YYYY-MM-DD issue creation lower bound.")
    parser.add_argument("--since-days", type=int, help="Optional issue creation lower bound relative to today.")
    parser.add_argument("--max-pages", type=int, default=2)
    args = parser.parse_args()

    write = bool(args.write)
    since = args.since or since_from_days(args.since_days)

    if args.version:
        version = str(args.version).strip()
        if not valid_update_version(version):
            print(f"Invalid OBS update_version: {version}", file=sys.stderr)
            return 2
        matching_records = [item for item in active_obs_records() if item[0] == version]
        record_path = matching_records[0][1] if matching_records else None
        status, result = collect_one(version, record_path, since, args.max_pages, write)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return status

    records = active_obs_records()
    results: list[dict[str, Any]] = []
    status = 0
    for version, record_path in records:
        item_status, result = collect_one(version, record_path, since, args.max_pages, write)
        status = max(status, item_status)
        result["record_path"] = str(record_path.relative_to(ROOT))
        results.append(result)

    print(json.dumps({
        "mode": "write" if write else "dry-run",
        "since": since,
        "max_pages": args.max_pages,
        "records_scanned": len(records),
        "results": results,
    }, indent=2, ensure_ascii=False))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
