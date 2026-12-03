#!/usr/bin/env python3
"""The OBS concreteness gate reads the bug-report FORM, not only a word list.

`collect_obs_reports.describes_concrete_issue` used to accept a report only when its title or body
used a word from CONCRETE_ISSUE_TERMS. Reports of a real, logged malfunction written in ordinary
words ("I am signed out every time I close it", "the timer only moves every few seconds") were
refused as `generic_or_no_concrete_issue`, silently. The obs-studio issue form asks for the log of
the session the problem occurred in and, separately, "What actually happened?". A filled form with
both is now concrete by structure, whatever words it uses.

Every guarantee below is pinned by a check that fails on the previous code or on the named mutant
(see the RESULT of the change). Fixture text is synthetic. Offline; no writes.
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

import collect_obs_reports as obs
from patch_collectors import obs_forum_source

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
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


VER = "33.0.3"
RELEASE = obs.parse_date("2026-11-22")
LOG = "https://obsproject.com/logs/AbCdEfGh12345678"
CRASH_LOG = "https://obsproject.com/logs/ZyXwVuTs87654321"


def form(log=LOG, crash="_No response_", expected="The timer should move once per second.",
         current="The timer only moves every few seconds on long files.",
         steps="1. Open a long file\n2. Watch the timer", version=VER, observed_label="Current Behavior",
         extra="_No response_"):
    """A body as GitHub renders the obs-studio bug-report form (synthetic answers)."""
    parts = [
        ("Operating System Info", "Windows 11"),
        ("Other OS", "_No response_"),
        ("OBS Studio Version", version),
        ("OBS Studio Version (Other)", "_No response_"),
        ("OBS Studio Log URL", log),
        ("OBS Studio Crash Log URL", crash),
        ("Expected Behavior", expected),
    ]
    if observed_label:
        parts.append((observed_label, current))
    parts += [("Steps to Reproduce", steps), ("Anything else we should know?", extra)]
    return "\n\n".join(f"### {label}\n\n{answer}" for label, answer in parts)


def issue(title="Timer display is slow", body="", created_at="2026-11-29T10:00:00Z", number=9001):
    return {"title": title, "body": body, "created_at": created_at, "labels": [], "number": number,
            "html_url": f"https://github.com/obsproject/obs-studio/issues/{number}"}


def accepted(i) -> bool:
    return obs.evaluate_issue(i, VER, RELEASE) == ("body", None)


def generic(i) -> bool:
    return obs.evaluate_issue(i, VER, RELEASE) == (None, "generic_or_no_concrete_issue")


def run() -> int:
    print("G1 a filled form with a session log and an observed behaviour is concrete, in any words")
    base = issue(body=form())
    title, _body, _labels, scrubbed = obs.issue_text(base)
    check("G1a no problem-vocabulary word where the word route reads (it alone refuses this)",
          not obs.CONCRETE_ISSUE_RE.search(f"{title} {scrubbed}"))
    check("G1b accepted on the form route", accepted(base), str(obs.evaluate_issue(base, VER, RELEASE)))
    signed_out = issue(title="Signed out of my account on every close",
                       body=form(expected="I should still be signed in when I reopen it.",
                                 current="I am signed out and have to connect the account again."))
    check("G1c a second ordinary-words report is accepted", accepted(signed_out))

    print("G2 the session log is required")
    for label, value in (("n/a", "n/a"), ("dot", "."), ("no response marker", "_No response_"),
                         ("a non-OBS host", "https://pastebin.com/AbCdEfGh1234"),
                         ("a bare logs path with no id", "https://obsproject.com/logs/")):
        check(f"G2 log field {label}: refused as generic", generic(issue(body=form(log=value))))

    print("G3 the link must sit in a log field, not anywhere in the body")
    elsewhere = issue(body=form(log="n/a", current=f"The timer only moves every few seconds, see {LOG}"))
    check("G3 a log link inside Current Behavior does not satisfy the log field", generic(elsewhere))

    print("G4 the observed-behaviour answer must say something")
    for label, value in (("dot", "."), ("no response marker", "_No response_"), ("no need", "no need"),
                         ("n/a", "n/a"), ("digits only", "123 456 789 0000")):
        check(f"G4 Current Behavior {label}: refused", generic(issue(body=form(current=value))))
    check("G4 eleven letters is below the floor",
          generic(issue(body=form(current="abc def ghijk"))))
    check("G4 twelve letters meets the floor", accepted(issue(body=form(current="abcd efgh ijkl"))))

    print("G5 markup is not what the reporter wrote")
    image_only = ('<img width="1920" height="1080" alt="Screenshot of the settings window" '
                  'src="https://github.com/user-attachments/assets/0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0" />')
    check("G5a an attached image alone is not an observed behaviour", generic(issue(body=form(current=image_only))))
    md_image = "![Screenshot of the settings window](https://github.com/user-attachments/assets/abc)"
    check("G5b a markdown image alone is not an observed behaviour", generic(issue(body=form(current=md_image))))

    print("G6 the observed answer must differ from the expected one")
    same = "The timer should move once per second."
    check("G6a identical expected and current answers: refused",
          generic(issue(body=form(expected=same, current=same))))
    check("G6b differing only in case/punctuation: refused",
          generic(issue(body=form(expected=same, current="the timer SHOULD move, once per second"))))

    print("G7 the crash-log field also carries the session log")
    check("G7 log field n/a, crash-log field linked: accepted",
          accepted(issue(body=form(log="n/a", crash=CRASH_LOG))))

    print("G8 the older single 'Behavior' field is the observed answer")
    check("G8 legacy Behavior field: accepted", accepted(issue(body=form(observed_label="Behavior"))))
    check("G8b no observed field at all: refused", generic(issue(body=form(observed_label=None))))

    print("G9 the form's own field wins over a same-named heading typed later in an answer")
    planted = form(current=".", extra="### Current Behavior\n\nThe timer only moves every few seconds.")
    check("G9 a later '### Current Behavior' inside 'Anything else' does not replace the form's answer",
          generic(issue(body=planted)))

    print("G10 the word route is unchanged and still sufficient on its own")
    word_only = issue(title="Crash when the timer starts", body="It crashes on 33.0.3 every time.")
    check("G10a a vocabulary report with no form is still accepted", accepted(word_only))
    word_and_bad_form = issue(title="Crash when the timer starts", body=form(log="n/a", current="."))
    check("G10b a vocabulary report with an unfilled form is still accepted", accepted(word_and_bad_form))

    print("G11 letters in any script count")
    zh = "長時間的檔案上計時器每隔幾秒才更新一次而不是每秒更新"
    check("G11 a non-Latin observed answer meets the floor", accepted(issue(body=form(current=zh, expected="每秒更新"))))

    print("G12 a forum post never takes the form route")
    html = ("<p>### OBS Studio Log URL</p><p>" + LOG + "</p><p>### Current Behavior</p>"
            "<p>The timer only moves every few seconds on long files.</p><p>I am on 33.0.3.</p>")
    forum_body = obs_forum_source._text(html)
    check("G12a the forum text normaliser leaves no line that starts a heading", "\n" not in forum_body)
    check("G12b a forum post quoting the form's headings is refused as generic",
          generic(issue(title="Timer display is slow", body=forum_body)))

    print("G13 the form route does not bypass the other gates")
    early = issue(body=form(), created_at="2026-11-01T10:00:00Z")
    check("G13a before the release date: before_release_date",
          obs.evaluate_issue(early, VER, RELEASE) == (None, "before_release_date"))
    other = issue(body=form(version="32.2.2"))
    check("G13b the version not named: missing_exact_version",
          obs.evaluate_issue(other, VER, RELEASE) == (None, "missing_exact_version"))
    dev = issue(title="cmake fails to configure", body=form())
    check("G13c a developer-only report: developer_or_build_only",
          obs.evaluate_issue(dev, VER, RELEASE) == (None, "developer_or_build_only"))

    print()
    print("=" * 60)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for error in _ERRORS:
            print(f"  - {error}")
    print("=" * 60)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
