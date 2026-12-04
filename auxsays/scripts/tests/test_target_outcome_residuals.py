#!/usr/bin/env python3
"""Three readings in which a failure cue names a version the author does NOT report failing.

THE DEFECT. lib/target_outcome's affected cues ("X crashes", "fails ... on X") are proximity cues.
Three phrasings matched them although the author reports nothing about X failing, and so counted
a report against X in every lane that reads the shared classifier:

  1. Rollback target, another subject failing: "Rolled back to X and the newer one still fails to
     open". X is where the author went back to; the failure belongs to the newer update.
  2. A question about what would happen: "Is it safe to update to X, or will it fail to launch
     too?". Nothing has failed yet.
  3. Someone else's report, relayed: "Someone in another thread said X crashes on launch". A
     stranger's build is never transferred to the author.

THE FIX keeps the cue lists and adds three structural readings of an affected match (rollback
target followed by a new subject or a reason clause; a failure verb governed by an inverted modal
in a question; reported speech whose speaker is not the author). A skipped match is not evidence
either way: the scan resumes at the next character, and the excluding cues run as before. Case 1
becomes the rollback veto; cases 2 and 3 become silence (NONE), which the positive-gate lanes
(Acrobat, ComfyUI, Elgato, NVIDIA) reject and the veto-only lanes (OBS, Premiere, Teams) keep, by
the module's documented contract that only explicit contradictory language vetoes.

Each reading is scoped to what it governs: the rollback reading needs a subject with a newness word
or a reason word that reaches the failure; the question reading needs the modal to govern the
failure verb with only subject filler between them; the relayed reading needs the speech to govern
the failure and ends at an endorsement, a first-person word or a next-sentence agreement. The
first-hand reports that a looser reading silenced are pinned as controls.

Every guard has its inverse phrasing pinned beside it, and each guard is pinned by a sentence that
only it decides (one mutant per guard).

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_target_outcome_residuals.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from lib import target_outcome as to  # noqa: E402
from lib.acrobat_build_roles import acrobat_target_outcome  # noqa: E402

NEWLINE = chr(10)
_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []

BUILD = "26.001.21745"   # an Acrobat-shaped build
OBS = "32.1.2"           # an OBS-shaped version


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"{NEWLINE}        {detail}" if detail else ""))


def outcome(sentence: str, target: str = BUILD) -> to.Outcome:
    return to.classify_target_outcome(sentence.replace("X", target), target)


def expect(label: str, sentence: str, wanted: str, target: str = BUILD) -> None:
    got = outcome(sentence, target)
    check(f"{label}: {sentence!r} -> {wanted}", got.outcome == wanted, str(got))


# (label, sentence, expected outcome). X is replaced by the target.
ROLLBACK_TARGET = [
    ("rollback rollback + newer one", "Rolled back to X and the newer one still fails to open", to.ROLLBACK),
    ("rollback went back + newer one", "Went back to X and the newer one still fails to open", to.ROLLBACK),
    ("rollback comma + newer update", "Rolled back to X, the newer update crashes on launch", to.ROLLBACK),
    ("rollback because + latest version", "I reverted to X because the latest version keeps crashing", to.ROLLBACK),
    ("rollback since + new build", "Downgraded to X since the new build freezes constantly", to.ROLLBACK),
    ("rollback staying on + as", "Staying on X as the latest release crashes on every PDF", to.ROLLBACK),
    # a reason clause with no new noun: only the causal reading decides it
    ("rollback reason clause only", "Rolled back to X because it kept crashing", to.ROLLBACK),
    # inverse: the problem followed the author onto X
    ("rollback control: it still crashes", "Rolled back to X and it still crashes", to.AFFECTED),
    ("rollback control: X also crashes", "Rolled back to X but X also crashes", to.AFFECTED),
    # inverse: not a rollback target, an apposition about X itself
    ("rollback control: apposition", "X, the latest update, crashes on launch", to.AFFECTED),
    # inverse: "this"/"that" + noun point back at X, and a subject without a newness word is X itself
    ("rollback control: this version", "Rolled back to X and this version also crashes", to.AFFECTED),
    ("rollback control: that build", "Rolled back to X but that build crashes too", to.AFFECTED),
    ("rollback control: this one", "Went back to X but this one fails to open as well", to.AFFECTED),
    ("rollback control: the build", "Rolled back to X but the build crashes too", to.AFFECTED),
    ("rollback control: the update", "Rolled back to X and the update still crashes", to.AFFECTED),
    # inverse: "as" and "since" of manner or time, not of reason
    ("rollback control: as suggested", "Rolled back to X as suggested, same issue", to.AFFECTED),
    ("rollback control: as recommended", "Reverted to X as recommended and it still crashes", to.AFFECTED),
    ("rollback control: as a test", "Downgraded to X as a test and it also crashes", to.AFFECTED),
    ("rollback control: since yesterday", "Rolled back to X since yesterday and it still crashes", to.AFFECTED),
    ("rollback control: since then", "Rolled back to X and since then it crashes on every PDF", to.AFFECTED),
    # inverse: the reason clause ends before the failure
    ("rollback control: reason ends at the comma",
     "Rolled back to X because support told me to, and it still crashes", to.AFFECTED),
]

QUESTION = [
    ("question review sentence", "Is it safe to update to X, or will it fail to launch too?", to.NONE),
    ("question or will it crash", "Should I install X or will it crash like the last one?", to.NONE),
    ("question will X crash", "Will X crash on launch as well?", to.NONE),
    ("question would updating break", "I'm on 25.1, would updating to X break my plugins?", to.NONE),
    ("question can X freeze", "Can X freeze on older GPUs?", to.NONE),
    ("question verb-first cue", "Will it crash on X too?", to.NONE),
    ("question will it then crash", "Will it then crash on X?", to.NONE),
    # inverse: a report followed by a question
    ("question control: still crashes, is there a fix", "X still crashes, is there a fix?", to.AFFECTED),
    ("question control: any fix", "X crashes on launch. Any fix?", to.AFFECTED),
    ("question control: anyone else", "Since X, Premiere freezes. Anyone else?", to.AFFECTED),
    # inverse: a statement, not a question
    ("question control: no question mark", "X will crash if you open a large PDF.", to.AFFECTED),
    ("question control: and will crash, a statement", "X is unstable and will crash on launch.", to.AFFECTED),
    # inverse: a statement whose modal does not open its segment, with a question tacked on
    ("question control: it will crash, why?", "Updated to X and it will crash on launch every time now, why?",
     to.AFFECTED),
    # inverse: the modal governs another verb; the failure is presupposed
    ("question control: can someone tell me why", "Can someone tell me why X crashes on launch?", to.AFFECTED),
    ("question control: can anyone explain why", "Can anyone explain why X keeps crashing?", to.AFFECTED),
    ("question control: could someone help", "Could someone help me figure out why X fails to open?",
     to.AFFECTED),
    ("question control: would anyone know", "Would anyone know why X freezes when printing?", to.AFFECTED),
    ("question control: should I be worried", "Should I be worried that X crashes on launch every time?",
     to.AFFECTED),
    ("question control: will Adobe fix", "Will Adobe fix the bug where X crashes on launch?", to.AFFECTED),
    ("question control: will X ever stop", "Will X ever stop crashing on launch?", to.AFFECTED),
    ("question control: will X keep crashing", "So will X keep crashing until the next patch?", to.AFFECTED),
    # inverse: the modal governs a later segment, not the failure
    ("question control: will there be a fix", "X crashes on launch, will there be a fix?", to.AFFECTED),
    # inverse: the modal governs an earlier segment, not the failure
    ("question control: should I roll back, since", "Should I roll back, since X crashes on launch every time?",
     to.AFFECTED),
    # documented: a question without a modal is routinely a report and keeps counting
    ("question kept: does X fail for anyone else", "Does X fail to open for anyone else?", to.AFFECTED),
    ("question kept: is it just me", "Is it just me or does X crash constantly?", to.AFFECTED),
    # documented: both blind labelers read this as not a report (2/2). It keeps counting because it
    # presupposes the crash and the modal does not open the question; reading it as silence would
    # also silence real "why would X do this?" complaints.
    ("question kept: why would", "Why would X crash on launch?", to.AFFECTED),
]

REPORTED = [
    ("relayed review: someone said", "Someone in another thread said X crashes on launch", to.NONE),
    ("relayed review: another user says", "Another user says X freezes", to.NONE),
    ("relayed review: according to a post", "According to a post on the forum, X crashes", to.NONE),
    ("relayed a colleague mentioned", "A colleague mentioned that X fails to open", to.NONE),
    ("relayed people are saying", "People are saying X breaks the export", to.NONE),
    ("relayed someone else reported", "Someone else reported X crashes when printing", to.NONE),
    ("relayed verb-first cue", "Users on the forum report that it crashes on X", to.NONE),
    # inverse: the author's own statement
    ("relayed control: I reported", "I reported that X crashes", to.AFFECTED),
    ("relayed control: as I said", "As I said, X crashes", to.AFFECTED),
    # decided: the author states it, to whoever; their own statement counts
    ("relayed control: I said to my team", "I said to my team X crashes", to.AFFECTED),
    ("relayed control: I already said it", "I already said it: X crashes on launch", to.AFFECTED),
    ("relayed control: according to my tests", "According to my tests, X crashes on launch", to.AFFECTED),
    ("relayed control: according to the event log", "According to the event log, X crashes on launch",
     to.AFFECTED),
    # inverse: the author's own environment
    ("relayed control: our users report", "Our users report X crashes on launch", to.AFFECTED),
    # inverse: the author endorses it
    ("relayed control: as another user said", "As another user said, X crashes on launch", to.AFFECTED),
    # inverse: the author speaks again after a contrast
    ("relayed control: but X crashes", "A colleague said the update was fine, but X crashes on launch", to.AFFECTED),
    # inverse: the author endorses it with a verb
    ("relayed control: I can confirm what others reported",
     "I can confirm what others reported, X crashes on launch", to.AFFECTED),
    ("relayed control: I agree with what others said", "I agree with what others said: X crashes on launch",
     to.AFFECTED),
    ("relayed control: confirming what others posted", "Confirming what others posted, X crashes on launch",
     to.AFFECTED),
    # inverse: the speech relays advice or sits in another clause; the failure is the author's
    ("relayed control: they said to update", "They said to update to X and it crashes on launch", to.AFFECTED),
    ("relayed control: did what they said", "I did what they said and updated to X, now it crashes on launch",
     to.AFFECTED),
    ("relayed control: the post says to reinstall",
     "The post says to reinstall, did that and X still crashes on launch", to.AFFECTED),
    ("relayed control: he said it would help", "He said it would help, I updated to X and it crashes",
     to.AFFECTED),
    # inverse: first person in the failure's own clause
    ("relayed control: for me as well", "Others report X crashes on launch for me as well", to.AFFECTED),
    # inverse: the author agrees in the next sentence
    ("relayed control: same here", "Someone said X crashes on launch. Same here.", to.AFFECTED),
    ("relayed control: me too", "Someone said X crashes on launch. Me too.", to.AFFECTED),
    ("relayed: asks whether it is true", "Someone said X crashes on launch. Is that true?", to.NONE),
    # inverse: the first failure is relayed, the second is the author's; a cue match that starts in
    # the relayed part must not hide the author's own statement after it
    ("relayed control: own failure after a relayed one", "Someone said it freezes, but here it crashes on X",
     to.AFFECTED),
    ("relayed control: relayed working claim, own failure", "Someone said X runs fine, but X crashes on launch",
     to.AFFECTED),
]

UNCHANGED = [
    ("control: crashes on launch", "X crashes on launch", to.AFFECTED),
    ("control: after updating", "After updating to X it fails to open", to.AFFECTED),
    ("control: since X", "Since X, Premiere freezes", to.AFFECTED),
    ("control: updated yesterday", "Updated to X yesterday and it crashes every time I open a PDF", to.AFFECTED),
    # only AFFECTED cues are read this way: a rollback question keeps its rollback veto
    ("control: excluding cue in a question", "Should I roll back to X?", to.ROLLBACK),
    ("control: excluding cue relayed", "Someone said X works fine", to.WORKING),
    # a relayed failure no longer pre-empts the author's own working claim
    ("relayed failure, own working claim", "Another user says X crashes. X works fine for me.", to.WORKING),
]


def run() -> int:  # noqa: PLR0915
    print("=" * 78)
    print("Failure cues that name a version the author does not report failing")
    print("=" * 78)

    for title, table in (("[1] Rollback target, another subject failing", ROLLBACK_TARGET),
                         ("[2] A question about what would happen", QUESTION),
                         ("[3] Someone else's report, relayed", REPORTED),
                         ("[4] Unchanged readings", UNCHANGED)):
        print(NEWLINE + title)
        for label, sentence, wanted in table:
            expect(label, sentence, wanted)

    print(NEWLINE + "[5] The review sentences on an OBS-shaped version")
    expect("rollback OBS", "Went back to X and the newer one still fails to open", to.ROLLBACK, OBS)
    expect("question OBS", "Is it safe to update to X, or will it fail to launch too?", to.NONE, OBS)
    expect("relayed OBS", "Another user says X freezes", to.NONE, OBS)

    print(NEWLINE + "[6] What the lanes do with it")
    rb = to.target_is_contradicted(f"Rolled back to {BUILD} and the newer one still fails to open", BUILD)
    check("veto lanes: the rollback reading is a contradiction (ROLLBACK)",
          rb is not None and rb.outcome == to.ROLLBACK, str(rb))
    for sentence in ("Is it safe to update to X, or will it fail to launch too?",
                     "According to a post on the forum, X crashes"):
        text = sentence.replace("X", BUILD)
        check(f"veto lanes: silence, not a contradiction: {sentence!r}",
              to.target_is_contradicted(text, BUILD) is None, str(to.target_is_contradicted(text, BUILD)))
    for sentence, wanted in (("Rolled back to X and the newer one still fails to open", to.ROLLBACK),
                             ("Is it safe to update to X, or will it fail to launch too?", to.NONE),
                             ("Someone in another thread said X crashes on launch", to.NONE),
                             ("Another user says X freezes", to.NONE),
                             ("X crashes on launch", to.AFFECTED)):
        got = acrobat_target_outcome(sentence.replace("X", BUILD), BUILD, [BUILD], lambda _v: [])
        check(f"Acrobat role read: {sentence!r} -> {wanted}", got.outcome == wanted, str(got))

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
    except Exception:
        traceback.print_exc()
        print("Results: 0/1 passed, 1 failed")
        raise SystemExit(1)
