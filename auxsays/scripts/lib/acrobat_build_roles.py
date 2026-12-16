#!/usr/bin/env python3
"""Which role does an Acrobat report give ONE named build: the one failing, or a contrast?

THE DEFECTS THIS CLOSES (Acrobat lane only):

  1. Alias blindness. The version matcher accepts a build through its spellings ("26.1.21691",
     "2026.001.21771", "2500121208"), but the direction veto and the multi-build gate read only the
     canonical string. A report that named 26.001.21691 as the build that WORKED, spelled
     "26.1.21691", was counted as a failure report on it; neither rule could see the build at all.
  2. Role headers. Admins write structured reports: "Affected versions: A, B  Previous version
     working: C", "Initial version: X  Updated version: Y", "worked correctly with: X  stopped
     working after updating to: Y". The shared outcome cues are inline phrases that do not cross a
     header, so every build in such a list read as silence: a two-build report counted on the build
     that worked, and a report blaming two builds counted on neither.
  3. Phrasings the shared cues do not hold: "the last update I was able to install successfully is
     X" (X is the last GOOD build), "was working on X but broke after Y", "tried X, it also didn't
     work", and the collaboration idiom "the user I am working with is on X", which the shared
     ``works_on_target`` cue read as a claim that X works.

WHAT THIS IS NOT. It does not change ``lib/target_outcome.py``, which the OBS, DaVinci and Windows
lanes share; every Acrobat-specific rule lives here and runs only for Acrobat. It reuses the shared
classifier unchanged as one input, on a view of the text in which every spelling of a tracked build
is written canonically and contractions are written out ("didn't" -> "did not": the shared polarity
inverter's ``\\bn't`` can never match inside a contraction).

THE DOCTRINE is ``lib/build_claims.py``'s (PowerPoint R2/R3), applied to Acrobat builds:
  * only the author's own explicit language assigns a role -- no first/last build, no chronology;
  * a header governs only the builds after it, up to the next header or the end of the sentence,
    and never across a negation ("Previous version working: no, X also fails");
  * a build given two contradictory roles by headers has no role;
  * no role is ever transferred from one build to another.

Deterministic, offline, no network, no model.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable

from .target_outcome import (
    AFFECTED,
    FIXED,
    NONE,
    REFERENCE,
    ROLLBACK,
    WORKING,
    Outcome,
    classify_target_outcome,
)

_SEP = r"\s*(?::|\s[-–]\s)"          # "Label: X" or "Label - X"

# Header families. Each label is a structured statement of the role of the builds listed after it.
_CURRENT_LABEL = re.compile(
    r"\b(?:(?<!not )(?<!un)(?:affected|broken|impacted|failing|faulty|problem(?:atic)?|bad)"
    r"\s+(?:versions?|builds?|releases?)"
    r"|(?:updated|new|newer|current)\s+(?:versions?|builds?)"
    r"|(?:stopped\s+working|broke|broken|fails?|failed|failing|crash(?:es|ed|ing)?"
    r"|(?:issues?|problems?)\s+(?:started|began))"
    r"\s+(?:after|since|with|in|on)(?:\s+(?:updating|upgrading|installing|the\s+update))?"
    r"(?:\s+to)?)" + _SEP, re.I)
_WORKING_LABEL = re.compile(
    r"\b(?:work(?:s|ed|ing)?(?:\s+(?:correctly|fine|well|properly|ok|okay))?\s+(?:with|on|in)"
    r"|(?:working|good|stable|unaffected)\s+(?:versions?|builds?)"
    r"|not\s+affected(?:\s+(?:versions?|builds?))?)" + _SEP, re.I)
_ROLLBACK_LABEL = re.compile(
    r"\b(?:(?:previous|prior|older|earlier|last)\s+(?:known\s+)?(?:good|working)\s+(?:versions?|builds?)"
    r"|(?:previous|prior|older|earlier|last)\s+(?:versions?|builds?)\s+(?:working|ok|okay|fine|good))"
    + _SEP, re.I)

_LABELS = ((_ROLLBACK_LABEL, ROLLBACK), (_WORKING_LABEL, WORKING), (_CURRENT_LABEL, AFFECTED))

# ANY label-shaped token ("Unaffected: ", "Fine on: ", "Last known good: ", "Initial version: ",
# "Windows - ") ends the scope of the header before it. The scope must not depend on recognising the
# next label: a cue list of label names would let "Affected versions: A  Unaffected: B" blame B
# because "Unaffected:" is not on the list. An unrecognised label gives its builds no role at all.
_ANY_LABEL = re.compile(r"(?:^|(?<=[\s,;(]))[A-Za-z][A-Za-z' ]{0,30}?(?::|\s[-–])\s")
# "Updated version:" / "New version:" / "Current version:" blames only in a post that does not say the
# problem is resolved: "Crashed on A. Issue resolved. Updated version: B" names B as the fix.
_STATE_LABEL = re.compile(r"^(?:updated|new|newer|current)\b", re.I)
_RESOLVED = re.compile(
    r"(?<!not )(?<!never )(?<!not been )\b(?:fixed|resolved|solved|works\s+(?:again|now)|working\s+again"
    r"|(?:is|are|was|were)\s+gone|went\s+away)\b", re.I)

# A header governs builds only this far after it: a list, not the rest of the post.
_LABEL_REACH = 200
_LABEL_FIRST_BUILD = 100
# A sentence end. A version's own dots are followed by a digit, never by whitespace.
_SENTENCE_END = re.compile(r"[.!?;](?=\s|$)")
_NEGATION = re.compile(r"\b(?:no|none|nothing|not|never|neither|nor)\b", re.I)

_STOP = r"[^.;!?\n]"
_T = "%T"
# The gap after the target in a target-first failure cue. It never crosses into another clause: a
# comma (unless the clause goes on about the same subject, ", it ..."), a subordinating or contrastive
# conjunction, or a new subject ("the new update"). "Rolled back to X because the new update will not
# launch" and "X runs fine, the new update will not launch" say nothing failing about X.
_CLAUSE_BREAK = (r"(?:,(?!\s*(?:and\s+)?it\b)"
                 r"|\b(?:because|since|as|so|while|but|whereas|although|though)\b"
                 r"|\bthe\s+(?:new|newer|newest|latest|next|other)\b)")
_GAP = rf"(?:(?!{_CLAUSE_BREAK}){_STOP})"
# Reported speech: a failure someone ELSE describes is not the author's report about that build.
# "Someone in another thread said X will not launch. Mine is Y" never assigns X a failing role.
_REPORTED = re.compile(
    r"\b(?:said|says|saying|mentioned|mentions|claim(?:s|ed)?|according\s+to|another\s+(?:user|thread|post)"
    r"|other\s+(?:users|threads|posts)|someone\s+else|(?<!i )(?<!we )reported)\b", re.I)

# --- inline cues the shared classifier does not hold ---------------------------------------------

# "The last updates which I am able to install successfully is 22.002.20212": the last GOOD build.
# Requires an explicit success adverb, so "the last update I installed is X and it fails" stays
# what it says.
_LAST_GOOD = [
    (rf"\blast\s+(?:updates?|versions?|builds?|patch(?:es)?)\b{_STOP}{{0,40}}?"
     rf"\b(?:install(?:ed)?|ran|run|work(?:ed|s)?)\s+(?:successfully|fine|correctly|properly|ok|okay)\b"
     rf"{_STOP}{{0,30}}?{_T}", "last_good_install"),
    (rf"{_T}{_STOP}{{0,25}}?\b(?:is|was)\s+the\s+last\s+(?:updates?|versions?|builds?|patch)\b"
     rf"{_STOP}{{0,30}}?\b(?:install(?:ed|s)?|ran|runs|work(?:ed|s)?)\b", "target_was_last_good"),
]
# "Printing was working on 26.001.21691 but broke after 26.001.21771": the build before the
# contrastive conjunction is the one that worked. The shared cue reads "21691 but broke" as affected.
_WORKED_BEFORE_CONTRAST = [
    (rf"\b(?:work(?:s|ed|ing)?|ran|run(?:s|ning)?)(?:\s+(?:fine|well|correctly|properly|ok|okay|perfectly))?"
     rf"\s+(?:in|on|with|under)\s+(?:(?:version|build|v)\s*)?{_T}\s*,?\s*(?:but|however|until|whereas)\b",
     "worked_on_target_before_contrast"),
    (rf"{_T}\s*,?\s*(?:was|were|is)\s+(?:fine|ok|okay|working|stable)\s*,?\s*(?:but|however|whereas)\b",
     "target_fine_before_contrast"),
]
_POLARITY_LEAD = re.compile(r"\b(?:stopped|no\s+longer|never|not|ceased|quit)\b\s*$", re.I)
# "I updated to 26.001.21745 and it fixed the crash": the build is the FIX. Never under negation
# ("has not fixed this issue" is a persistence report) and never in a question.
_FIXED_AFTER = [
    (rf"{_T}{_STOP}{{0,40}}?\b(?:fix(?:ed|es)|resolv(?:ed|es)|solv(?:ed|es))\s+(?:it|this|that|the|my|our)\b",
     "target_then_fixed"),
    # "I am on 26.001.21745 now and the crash is gone": the shared cue reads "21745 ... the crash" as
    # affected, because a failure NOUN sits next to the build.
    (rf"{_T}{_STOP}{{0,40}}?\b(?:crash\w*|issues?|problems?|bugs?|errors?)\s+(?:is|are|was|were|has\s+been|have\s+been)"
     rf"\s+(?:gone|fixed|resolved)\b", "target_then_problem_gone"),
]
# Failure statements the shared cue list lacks: launch failures and "stopped working since X".
_CURRENT_CUES = [
    (rf"{_T}{_GAP}{{0,45}}?\b(?:will\s+not|cannot|can\s+not|refuses?\s+to|refused\s+to|fails?\s+to|failed\s+to)"
     rf"\s+(?:launch|open|start|install|print|load|save)\b", "target_then_launch_failure"),
    # "Reader won't open after automatically updating to version 26.003.22110": the mirror direction.
    (rf"\b(?:will\s+not|cannot|can\s+not|refuses?\s+to|fails?\s+to|failed\s+to)\s+(?:launch|open|start|print|load)\b"
     rf"{_STOP}{{0,40}}?\b(?:after|since|with|in|on)\b(?:(?!\bfrom\b){_STOP}){{0,45}}?{_T}",
     "launch_failure_then_target"),
    # "upgraded from 25.1.20813.0 to 25.1.20982.0": the build upgraded TO is the one the report is on;
    # the build upgraded FROM gets no role (and so never counts when both are named).
    (rf"\b(?:updat\w*|upgrad\w*|went|moved?)\s+(?:\w+\s+){{0,3}}?from\s+(?:(?:version|build|v)\s*)?"
     rf"\d{{2,4}}\.\d{{1,3}}\.\d{{4,6}}(?:\.0)?\s+to\s+(?:(?:version|build|v)\s*)?{_T}", "upgraded_to_target"),
    # "It was already in build 23.8.20458.0 the same": the problem was present in that build too.
    (rf"\balready\s+(?:in|on|with)\s+(?:(?:build|version|v)\s*)?{_T}", "already_in_target"),
    (rf"\b(?:stopped\s+working|no\s+longer\s+works?|stopped\s+(?:print|open|load|launch)\w*)"
     rf"{_STOP}{{0,20}}?\b(?:since|after|with|in|on)\b{_STOP}{{0,20}}?{_T}", "stopped_since_target"),
    # "I also tried 2025.001.20997, it also didn't work" (written out: "did not work").
    (rf"\btried\b{_STOP}{{0,20}}?{_T}{_GAP}{{0,30}}?\b(?:did|does|do|was|is)\s+not\s+(?:work|install|launch|open)\w*",
     "tried_target_did_not_work"),
    (rf"{_T}{_GAP}{{0,30}}?\b(?:did|was|is|were)\s+not\s+work(?:ing)?\b", "target_did_not_work"),
]
# "the latest version (25.001.21111)" in a problem report names the build the author runs. Never
# in a question ("Should I install the latest version (X)?"), never under negation ("I have not
# installed the latest version (X) yet"), and never when that sentence or the next says it fixed or
# cleared the problem.
_LATEST = rf"\b(?:latest|current|newest)\s+(?:versions?|builds?|update)\s*\(?\s*{_T}"
_LATEST_CLEARED = re.compile(
    r"\b(?:fix\w*|resolv\w*|solv\w*|gone|works?\s+(?:fine|again|now|ok)|no\s+(?:longer|more)|cleared)\b",
    re.I)

# The collaboration idiom: "the user I am working with is on X" is about a PERSON, not the build.
_COLLAB_IDIOM = re.compile(
    r"\b((?:i|we|you|they)\s+(?:am|are|was|were|have\s+been|had\s+been)|i['’]m|we['’]re)\s+working\s+with\b",
    re.I)
# A running-statement frame between the work verb and the target: "working with is on version X".
_RUNNING_FRAME = re.compile(r"\b(?:is|am|are|was|were)\s+(?:on|running|using)\b", re.I)
# A failure verb under negation inside an affected excerpt: "26.001.21745 did not crash".
_NEGATED_FAILURE = re.compile(
    r"\b(?:not|never|no\s+longer|no\s+more)\s+(?:\w+\s+)?(?:crash\w*|fail\w*|hang\w*|freez\w*|break\w*|broke\w*)",
    re.I)
# "Version attempting to install: 25.0 (e.g. 2500121208)": the example spells out the author's OWN
# build, so it is not an illustrative reference (the shared "(e.g. X)" cue, written for "(e.g.
# 32.2.0)" in a how-to). Exempt only a parenthetical "(e.g. X)" that follows, in the same sentence,
# the author's own shorter version of X's major line or an install/update failure statement.
_EG_PAREN = r"\(\s*(?:e\.?\s?g\.?|for\s+example)\s*[,:]?\s*"
_OWN_FAMILY = re.compile(r"\b(\d{1,4})(?:\.\d{1,3})?\s*$")
_INSTALL_FAILURE = re.compile(
    r"\b(?:(?:fails?|failed|failing|unable|cannot|can\s+not|will\s+not|refuses?)\s+(?:to\s+)?"
    r"(?:install|update|deploy)\w*|install(?:ation|er|s)?\s+(?:fails?|failed|errors?))\b", re.I)

# --- install matrices ------------------------------------------------------------------------------
# An admin deploying ONE update can report it across machines as labelled lists of the versions it was
# installed OVER ("Successful updates: A, B  Failed updates: C"). Every build in such a list is a base
# the update was installed on, not the build the report is about: that is the update the title names
# ("Update fails while installing X"). A failed-updates list names the bases where the TITLE's update
# failed, so read as an ordinary failure cue it blames a build that did nothing. The rule is narrow:
#   * it applies only when the title names a build or a placeholder token (the update being installed);
#   * only to a build every occurrence of which sits inside such a list, as a list item;
#   * never to a build equal to, or fitting, a build the title names -- that one keeps its normal role;
#   * never to a build NEWER than every build the title names: a base is a build the update was
#     installed over, so it is older than the update. A title can name the base the admin is on
#     ("Cannot update Acrobat 24.005.20400") with "Failed updates: 25.001.20474" naming the update that
#     failed; that update is what the report is about, so it keeps its normal role;
#   * a title number whose first part is below 15 is an operating-system build ("Windows 10.0.19045",
#     "macOS 14.5.x"), not an Acrobat build: Acrobat builds of this shape start at 15 (Acrobat DC 2015),
#     so such a number never turns the rule on;
#   * a list ends at a blank line: an item on the next paragraph is prose, not a list item;
#   * it gives the base role (reference), never a failing role.
_MATRIX_LABEL = re.compile(
    r"(?<![A-Za-z])(?:"
    r"(?:successful(?:ly)?|succeeded|working|unaffected|failed|failing|unsuccessful)\s+"
    r"(?:updates?|upgrades?|installs?|installations?|deployments?)"
    r"|(?:updates?|upgrades?|installs?|installations?)\s+(?:succeeded|successful|worked|failed)"
    r"|base\s+(?:versions?|builds?)"
    r"|(?:updated|upgraded|updating|upgrading|installed|installing|install)\s+(?:from|over)"
    r"|working|unaffected"
    r")(?:\s*\([^()]{0,30}\))?\s*(?::|\s[-–]\s)", re.I)
# One list item: a three-part dotted build (any digit grouping) or a placeholder token, optionally
# bracketed and followed by a short annotation with no version in it ("(Intel)", "(64-bit)"). A longer
# dotted number (an OS build such as 10.0.19045.1234) is not an Acrobat build, so it ends the list.
_MATRIX_ITEM = re.compile(
    r"[\[(]?(?P<build>(?<![\d.])\d{2,4}\.\d{1,3}\.(?:\d{4,6}|\d{0,5}[xX]{1,6})(?![\dxX])(?!\.\d))"
    r"[\])]?(?:\s*\([A-Za-z0-9 \-]{0,20}\))?")
_MATRIX_SEP = re.compile(r"(?:[\s,;/&|•*\-]|\band\b|\bor\b)*", re.I)
_PARAGRAPH_BREAK = re.compile(r"\n[^\S\n]*\n")
# A build or a placeholder token as a title writes it: "25.001.2047x", "2025.001.20474", "25.1.20474".
_TITLE_BUILD = re.compile(r"(?<![\d.])(?:20)?(\d{2})\.(\d{1,3})\.(\d{4,6}|\d{0,5}[xX]{1,6})(?![\dxX])(?!\.\d)")
# The lowest first part of an Acrobat build of the shape above (Acrobat DC 2015: 15.006.x, 15.007.x).
_FIRST_ACROBAT_MAJOR = 15
MATRIX_BASIS = "install_matrix_base_build"


def title_builds(title: str) -> set[str]:
    """Every Acrobat build or placeholder token the title names, written canonically (``25.001.2047x``).
    An operating-system build ("Windows 10.0.19045") is not one."""
    return {f"{m.group(1)}.{int(m.group(2)):03d}.{m.group(3).lower()}"
            for m in _TITLE_BUILD.finditer(str(title or ""))
            if int(m.group(1)) >= _FIRST_ACROBAT_MAJOR}


def _fits(build: str, named: str) -> bool:
    """``build`` is ``named``, or fits it digit for digit when ``named`` is a placeholder token."""
    return bool(re.fullmatch(re.sub(r"x", r"\\d", re.escape(named.lower())), build.lower()))


def _newer(build: str, named: str) -> bool:
    """``build`` is a later build than every build ``named`` can stand for. A placeholder's last part
    is compared at its highest fit, and only against a last part of the same length; otherwise the
    answer is no (the rule keeps deciding)."""
    shape = re.compile(r"(\d+)\.(\d+)\.(\d+|\d*x+)")
    b, n = shape.fullmatch(build.lower()), shape.fullmatch(named.lower())
    if not b or not n:
        return False
    b_major, b_minor, b_last = b.groups()
    n_major, n_minor, n_last = n.groups()
    if (int(b_major), int(b_minor)) != (int(n_major), int(n_minor)):
        return (int(b_major), int(b_minor)) > (int(n_major), int(n_minor))
    if not b_last.isdigit():
        return False
    if "x" in n_last:
        return len(b_last) == len(n_last) and int(b_last) > int(n_last.replace("x", "9"))
    return int(b_last) > int(n_last)


def matrix_item_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every build listed as an item directly under an install-matrix label."""
    spans: list[tuple[int, int]] = []
    body = str(text or "")
    for label in _MATRIX_LABEL.finditer(body):
        pos = label.end()
        while True:
            gap = _MATRIX_SEP.match(body, pos)
            if gap and _PARAGRAPH_BREAK.search(gap.group(0)):
                break
            item = _MATRIX_ITEM.match(body, gap.end() if gap else pos)
            if not item:
                break
            spans.append(item.span("build"))
            pos = item.end()
    return spans


def install_matrix_role(text: str, target: str, title: str) -> tuple[str, str]:
    """(REFERENCE, excerpt) when ``target`` is named only as an install-matrix base, else (NONE, "")."""
    named = title_builds(title)
    if not named or any(_fits(target, n) for n in named):
        return NONE, ""
    if all(_newer(target, n) for n in named):
        return NONE, ""
    occurrences = [m.span() for m in re.finditer(
        r"(?<![0-9])" + re.escape(target) + r"(?![0-9])(?!\.\d)", text)]
    spans = matrix_item_spans(text)
    if not occurrences or not all(any(s <= a and b <= e for s, e in spans) for a, b in occurrences):
        return NONE, ""
    start = occurrences[0][0]
    return REFERENCE, " ".join(text[max(0, start - 60):occurrences[0][1]].split())[:160]


_CONTRACTIONS = (
    (re.compile(r"\bwon['’]t\b", re.I), "will not"),
    (re.compile(r"\bcan['’]t\b", re.I), "can not"),
    (re.compile(r"\b(\w+)n['’]t\b", re.I), r"\1 not"),
)


def normalize_builds(text: str, tracked: Iterable[str],
                     aliases: Callable[[str], Iterable[str]]) -> str:
    """``text`` with every spelling of every tracked build written in its canonical form.

    An alias is replaced only where it stands alone: not inside a longer number, not after a dot or
    a letter (a ``v`` / ``ver`` / ``version`` / ``build`` prefix excepted), and not followed by a
    further version component. The canonical form itself is left as it is.
    """
    table: dict[str, str] = {}
    for version in tracked:
        version = str(version or "").strip()
        for alias in aliases(version) if version else ():
            if alias and alias != version:
                table.setdefault(alias, version)
    if not table:
        return str(text or "")
    pattern = re.compile(
        "(" + "|".join(re.escape(a) for a in sorted(table, key=len, reverse=True)) + r")(?![A-Za-z0-9])(?!\.\d)",
        re.I)
    body = str(text or "")

    def _swap(match: re.Match) -> str:
        before = body[:match.start()]
        if before and (before[-1].isdigit() or before[-1] == "."):
            return match.group(0)
        if before and before[-1].isalpha() and not re.search(r"(?:^|[^A-Za-z])(?:v|ver|version|build)$", before, re.I):
            return match.group(0)
        return table[match.group(1)]

    return pattern.sub(_swap, body)


def builds_named(normalized: str, tracked: Iterable[str]) -> set[str]:
    """Every tracked build the (normalized) text names. A plain containment test, as before, so the
    set can only grow: an alias spelling now names its build too."""
    body = normalized or ""
    return {str(v).strip() for v in tracked if str(v or "").strip() and str(v).strip() in body}


def _expand(text: str) -> str:
    for pattern, repl in _CONTRACTIONS:
        text = pattern.sub(repl, text)
    return text


def _find(cues, text: str, target: str):
    escaped = re.escape(target)
    for pattern, basis in cues:
        # A cue never reaches across ANOTHER build (R2) without a separate check: every gap is
        # _STOP, which excludes '.', and after normalization every tracked build is dotted. So a
        # gap that would cross a build ends at that build's first dot.
        for match in re.finditer(pattern.replace(_T, escaped), text, re.I):
            yield basis, match


def _is_question(text: str, end: int) -> bool:
    closer = re.search(r"[.!?\n]", text[end:])
    return bool(closer) and closer.group(0) == "?"


def _sentence_lead(text: str, start: int) -> str:
    """The part of the sentence before ``start``."""
    return re.split(r"[.;!?\n](?=\s|$)", text[:start])[-1]


def _is_reported(text: str, start: int) -> bool:
    return bool(_REPORTED.search(_sentence_lead(text, start)))


def _example_is_own_build(text: str, target: str) -> bool:
    """True when a "(e.g. X)" spells out the author's own build rather than illustrating one."""
    major = target.split(".", 1)[0].lstrip("0") or "0"
    for match in re.finditer(_EG_PAREN + re.escape(target), text, re.I):
        if _is_question(text, match.end()):
            continue
        lead = _sentence_lead(text, match.start())
        family = _OWN_FAMILY.search(lead)
        if family and (family.group(1).lstrip("0") or "0") in (major, "20" + major):
            return True
        if _INSTALL_FAILURE.search(lead):
            return True
    return False


def header_role(text: str, target: str) -> tuple[str, str]:
    """(role, excerpt) that a structured header gives ``target``, or (NONE, "").

    Every occurrence of the target is checked; contradictory roles across occurrences give NONE.
    """
    labels = []
    resolved = bool(_RESOLVED.search(text))
    for pattern, role in _LABELS:
        for match in pattern.finditer(text):
            if role == AFFECTED and resolved and _STATE_LABEL.match(match.group(0)):
                continue        # still label-shaped: it ends the scope of the header before it
            labels.append((match.start(), match.end(), role))
    if not labels:
        return NONE, ""
    labels.sort()
    roles: set[str] = set()
    excerpt = ""
    for occ in re.finditer(r"(?<![0-9])" + re.escape(target) + r"(?![0-9])(?!\.\d)", text):
        governing = None
        for idx, (start, end, role) in enumerate(labels):
            if end > occ.start():
                break
            next_start = labels[idx + 1][0] if idx + 1 < len(labels) else len(text)
            if occ.start() >= next_start:
                continue
            scope = text[end:occ.start()]
            if len(scope) > _LABEL_REACH or _SENTENCE_END.search(scope) or _ANY_LABEL.search(scope):
                continue
            first = re.search(r"(?<![0-9.])\d{2,4}\.\d{1,3}\.\d{4,6}", text[end:])
            if first is None or first.start() > _LABEL_FIRST_BUILD:
                continue
            if _NEGATION.search(scope):
                continue
            governing = (start, end, role)
        if governing is not None:
            roles.add(governing[2])
            excerpt = " ".join(text[governing[0]:occ.end()].split())[:160]
    if len(roles) == 1:
        return roles.pop(), excerpt
    return NONE, ""


def acrobat_target_outcome(text: str, target: str, tracked: Iterable[str],
                           aliases: Callable[[str], Iterable[str]], title: str = "") -> Outcome:
    """What an Acrobat report says about ``target``, with the role rules above applied.

    Outcomes use ``lib.target_outcome``'s vocabulary, so callers keep its veto set and its reason
    names: WORKING / ROLLBACK / FIXED / REFERENCE veto; AFFECTED blames; NONE is silence.
    ``title`` is the report's own title, read only by the install-matrix rule.
    """
    identity = str(target or "").strip()
    tracked = list(tracked)
    if identity and identity not in tracked:
        tracked.append(identity)
    body = _expand(normalize_builds(str(text or ""), tracked, aliases))
    if not identity or identity not in body:
        return Outcome(NONE, "target_not_in_text", "")

    # 0. A build listed only as an install-matrix base, in a report whose title names the update
    #    being installed, is a base the update went onto -- never the build the report is about.
    matrix, matrix_excerpt = install_matrix_role(
        body, identity, normalize_builds(str(title or ""), tracked, aliases))
    if matrix == REFERENCE:
        return Outcome(REFERENCE, MATRIX_BASIS, matrix_excerpt)

    # 1. A structured header that names the target as working or last-good is the author's own
    #    explicit role statement. It outranks proximity cues.
    header, header_excerpt = header_role(body, identity)
    if header in (WORKING, ROLLBACK):
        return Outcome(header, f"header_{header}", header_excerpt)

    # 2. Acrobat contrast phrasings the shared list does not hold.
    for cues, outcome in ((_LAST_GOOD, ROLLBACK), (_WORKED_BEFORE_CONTRAST, WORKING), (_FIXED_AFTER, FIXED)):
        for basis, match in _find(cues, body, identity):
            lead = re.split(r"[.;!?\n]", body[max(0, match.start() - 28):match.start()])[-1]
            if _POLARITY_LEAD.search(lead) or _is_question(body, match.end()):
                continue
            if outcome == FIXED and _NEGATION.search(match.group(0)):
                continue
            return Outcome(outcome, basis, " ".join(match.group(0).split())[:160])

    # 3. The shared classifier, on the normalized text with the collaboration idiom neutralised.
    shared_view = _COLLAB_IDIOM.sub(lambda m: m.group(1) + " assisting", body)
    shared = classify_target_outcome(shared_view, identity)
    if shared.outcome == REFERENCE and _example_is_own_build(body, identity):
        shared = Outcome(NONE, "example_spells_own_build", shared.excerpt)
    current = next(((basis, match) for basis, match in _find(_CURRENT_CUES, body, identity)
                    if not _is_question(body, match.end()) and not _is_reported(body, match.start())),
                   None)
    if shared.vetoes:
        # R3, as the shared module applies it to its own cues: an explicit failure statement about
        # the target beats a WORKING cue. "will not open in Protected Mode on 26.001.21771, works on
        # 26.001.21745" read as "21771, works" -- the shared cue reaches the NEXT clause's verb. Only
        # a working cue: a rollback, fix or reference statement is never overridden ("Rolled back to
        # X because the new update will not launch" keeps X a rollback target).
        if current is not None and shared.outcome == WORKING:
            return Outcome(AFFECTED, current[0], " ".join(current[1].group(0).split())[:160])
        if not (shared.basis == "works_on_target" and _RUNNING_FRAME.search(shared.excerpt)):
            return shared
    elif shared.outcome == AFFECTED and not _NEGATED_FAILURE.search(shared.excerpt):
        return shared

    # 4. Failure statements the shared list lacks.
    if current is not None:
        return Outcome(AFFECTED, current[0], " ".join(current[1].group(0).split())[:160])
    for match in re.finditer(_LATEST.replace(_T, re.escape(identity)), body, re.I):
        lead = _sentence_lead(body, match.start())
        if _is_question(body, match.end()) or _NEGATION.search(lead) or _REPORTED.search(lead):
            continue
        # The rest of this sentence and the whole next one: "The latest version (X) is out. It fixed
        # the crash." names X as the fix.
        ends = list(re.finditer(r"[.!?](?=\s|$)", body[match.end():]))
        stop = ends[1].start() if len(ends) > 1 else len(body) - match.end()
        rest = body[match.end():match.end() + stop]
        if not _LATEST_CLEARED.search(rest):
            return Outcome(AFFECTED, "latest_version_is_target", " ".join(match.group(0).split())[:160])

    # 5. A failing-role header ("Affected versions:", "Updated version:").
    if header == AFFECTED:
        return Outcome(AFFECTED, "header_affected", header_excerpt)
    return Outcome(NONE, "no_outcome_language", "")
