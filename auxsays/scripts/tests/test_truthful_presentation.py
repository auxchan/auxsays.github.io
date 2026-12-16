"""Truthful presentation of existing findings: historical framing of superseded releases, nested install-code
lines, a reviewed finding named only where its own reports support it, and the precaution-only remedy slot.

WHAT IS PINNED, and the guarantee each section protects:

  [V] verdict invariance: supersession words a page's closing instruction historically and changes nothing else.
      decide() takes no supersession input; a verdict row built for a superseded page differs from the same row
      built for a current page in `body` only, and the label, scope, rule, reasons and count are byte-identical.
      The supersession fact is the newer-release note's target (same train, line and track), read from the tree.
  [K] clock independence: the verdict projection and the evidence overview projection are identical when built
      under two build clocks fifteen years apart (the stale/current wording is the page's monitoring card, not
      these projections).
  [N] nesting: an install-code group whose reports are all reports of a larger group prints inside that group's
      line ("{j} of those {k} also list {code}"), never as a second line that reads like a second problem;
      disjoint groups stay separate; the checker refuses a subset printed separately and a wrong `within`.
  [S] shared-row safety: a Reader page whose reports name Acrobat Pro gets no install-code line (unchanged).
  [P] the reviewed pointer names an identifier only when the install reader finds it in two or more of the
      finding's cited reports; an unsupported identifier is a QA WARNING (never an error) and the verdict still
      prints; the remedy slot says the verdict gives a precaution, not a remedy, when the body is the precaution.
  [L] the historical tails are one sentence in Python and in the Liquid gate (no-verdict pages are composed in
      Liquid), and the gate switches on the evidence overview projection's currency.historical.
  [E] beside install-code lines the report list says AUXSAYS has not established one underlying problem.
  [R] the shipped layout's historical line, rendered with the liquid gem: what supersedes the page, the finding's
      report and review dates, no later fix established, not advice to install; nothing on a current page. A page
      with no reports never says "these reports"; a release-line page is never called an exact version, and a member
      of its own line never supersedes it ([V]).
  [W] on a superseded page the report wording drops the present tense ("Reports mention", "this page's evidence")
      and the capture date is followed by the reports' own dates; a current page keeps its wording.
  [H] the homepage hygiene check holds a row's "Superseded by" tag to its page's historical line, both ways.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_truthful_presentation.py
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
sys.path.insert(0, str(_SCRIPTS))

from lib import evidence_facts as ef  # noqa: E402
from lib import evidence_overview as eo  # noqa: E402
from lib import patch_decision as pd  # noqa: E402
from lib import verdict_projection as vp  # noqa: E402
from lib import verdict_reasons as vr  # noqa: E402

sys.path.insert(0, str(_SCRIPTS / "ci"))
import verify_publication_hygiene as hygiene  # noqa: E402

GATE = _AUX / "_includes" / "patch-verdict-gate.html"
QA = _SCRIPTS / "qa_patch_records.py"
NE = pd.EXPLAIN_NOT_ESTABLISHED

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


def section(title: str) -> None:
    print(f"\n{title}")


# --------------------------------------------------------------------------- fixtures

PRO = "adobe-acrobat-pro"
READER = "adobe-acrobat-reader"
OLD, NEW = "26.001.10000", "26.001.20000"


def acro(version, pid=PRO, date="2026-10-01T00:00:00Z"):
    name = "Adobe Acrobat Pro" if pid == PRO else "Adobe Acrobat Reader"
    return {"update_entry": True, "product_id": pid, "update_product": name, "update_version": version,
            "update_published_at": date, "update_status": "current", "update_source_name": "Adobe",
            "target_track": "continuous", "permalink": f"/updates/adobe/{pid}/{version.replace('.', '-')}/"}


def dav(version, day, *, whole_line=False):
    """A DaVinci Resolve page; whole_line=True is a release-line page ("21" covers every 21.x point release)."""
    return {"update_entry": True, "product_id": "blackmagic-davinci", "update_product": "DaVinci Resolve",
            "update_version": version, "update_published_at": f"{day}T00:00:00Z", "update_status": "current",
            "update_source_name": "Blackmagic Design", "update_identity_scope": "release_line" if whole_line else "",
            "permalink": f"/updates/blackmagic/davinci/{version.replace('.', '-')}/"}


CONTEXTS = ("my office desktop rejected it twice after a reboot", "a home laptop stopped half way through",
            "the deployment server logged it on every client", "a fresh virtual machine showed it straight away",
            "the second workstation in our lab failed overnight", "a colleague's tablet gave up at the end",
            "the kiosk machine repeated it after a clean boot", "an older tower failed during the night run",
            "my test box failed while nothing else was running", "the support desk saw it on a loaner")


TITLES = ("install fails", "will not install", "setup stops", "update rejected", "installer error",
          "cannot update", "upgrade aborted", "patch refused", "install broken", "setup failure")


def arow(i, codes, *, version=OLD, pid=PRO, product="Acrobat Pro", date="2016-01-20"):
    listed = " and ".join(f"ERROR: {c}" for c in codes)
    return ef.with_facts({"id": f"{pid}-{version}-{i}", "product_id": pid, "update_version": version,
                          "source_type": "adobe_community_bug_report", "applicability": pid,
                          "source_url": f"https://reports.test/acro/{i}", "source_date": date,
                          "report_title": f"{product} {version} {TITLES[i % len(TITLES)]}",
                          "report_text_excerpt": f"{CONTEXTS[i % len(CONTEXTS)]}; Exit Code: 7 with {listed}.",
                          "counted": True, "patch_version_matched": True})


def lines_of(expl, label):
    return [ln for s in expl["slots"] if s["label"] == label for ln in s["lines"]]


def texts(expl, label):
    return [ln["text"] for ln in lines_of(expl, label)]


def reason(rid, text, rows, *, product=PRO, version=OLD, cls="corroborated_install_problem"):
    return {"id": rid, "product_id": product, "update_version": version, "verdict": "TEST FIRST",
            "reason_class": cls, "reason": text, "scope": "", "reviewed_at": "2026-11-06",
            "evidence": [{"id": r["id"], "source_url": r["source_url"]} for r in rows]}


BODY = "Three reports say that installing this version fails with installer Exit Code 7."
INSTALL_REASON = {"id": "acrobat:x", "product_id": PRO, "update_version": OLD, "verdict": "TEST FIRST",
                  "reason_class": "corroborated_install_problem", "reason": BODY, "scope": "",
                  "reviewed_at": "2026-11-06", "evidence": []}


def printed(rid, body):
    return {"verdict": "TEST FIRST", "reasons": [rid], "body": body}


# --------------------------------------------------------------------------- [V] verdict invariance

def section_v() -> None:
    section("[V] supersession changes the closing instruction and nothing else")
    import inspect
    params = set(inspect.signature(pd.decide).parameters)
    check("V1 decide() takes no supersession input (the verdict cannot depend on it)",
          not {p for p in params if "supersed" in p or "histor" in p or "current" in p}, params)
    rec = dict(acro(OLD), update_report_count=3)
    decisions = [pd.Decision(pd.TEST_FIRST, "R3", reasons=(INSTALL_REASON,)),
                 pd.Decision(pd.INSUFFICIENT_DATA, "R5"), pd.Decision(pd.WAIT, "R3", reasons=(INSTALL_REASON,)),
                 pd.Decision(pd.SECURITY_UPDATE, "R2", security=True)]
    diffs = []
    for d in decisions:
        a, b = vp.row_for(d, rec, superseded=False), vp.row_for(d, rec, superseded=True)
        diffs.append(sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k)))
    check("V2 a row built for a superseded page differs from the current page's row in `body` at most (label, scope, "
          "rule, reasons and count byte-identical)", all(set(d) <= {"body"} for d in diffs), diffs)
    tf = pd.Decision(pd.TEST_FIRST, "R3", reasons=(INSTALL_REASON,))
    cur = pd.public_body(tf, rec, 3)
    old = pd.public_body(tf, rec, 3, superseded=True)
    check("V3 the TEST FIRST precaution takes its historical form on a superseded page and only there",
          cur.endswith(pd.TEST_FIRST_INSTALL) and old.endswith(pd.TEST_FIRST_INSTALL_HISTORICAL)
          and cur[:-len(pd.TEST_FIRST_INSTALL)] == old[:-len(pd.TEST_FIRST_INSTALL_HISTORICAL)], (cur, old))
    one = pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"), rec, 1, superseded=True)
    many = pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"), rec, 4, superseded=True)
    check("V4 the no-verdict tails take their historical form ('If you still run this version ...') when superseded",
          one.endswith(pd.INSUFFICIENT_TAIL_ONE_HISTORICAL) and many.endswith(pd.INSUFFICIENT_TAIL_MANY_HISTORICAL)
          and pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"), rec, 4).endswith(pd.INSUFFICIENT_TAIL_MANY),
          (one, many))
    records = [acro(OLD), acro(NEW, date="2026-11-01T00:00:00Z")]
    sup = eo.superseded_map(records)
    check("V5 the supersession map names the older release on the track (superseded by the newer one) and never "
          "the newest", list(sup) == [vp.page_key(records[0])]
          and sup[vp.page_key(records[0])].get("update_version") == NEW, {k: v.get("update_version")
                                                                            for k, v in sup.items()})
    other_track = [acro(OLD), dict(acro(NEW, date="2026-11-01T00:00:00Z"), target_track="classic-2020")]
    check("V6 a newer release on ANOTHER track does not supersede (the newer-note rule, not 'any later release')",
          eo.superseded_map(other_track) == {} or vp.page_key(other_track[0]) not in eo.superseded_map(other_track),
          list(eo.superseded_map(other_track)))
    line = [dav("20", "2025-05-28", whole_line=True), dav("21", "2026-04-14", whole_line=True),
            dav("21.1", "2026-06-01"), dav("21.2.1", "2026-12-02")]
    lsup = {k: v.get("update_version") for k, v in eo.superseded_map(line).items()}
    k20, k21, k211 = (vp.page_key(r) for r in line[:3])
    check("V9 a release-line page is never superseded by a member of its own line ('21' is not superseded by 21.2.1), "
          "while an older line and a point release still are", k21 not in lsup and lsup.get(k20) == "21.2.1"
          and lsup.get(k211) == "21.2.1", lsup)
    as_point = [line[0], dict(line[1], update_identity_scope=""), line[2], line[3]]
    check("V10 the release-line rule is what keeps '21' current: the same record without the release-line scope is "
          "superseded (the check is not vacuous)", vp.page_key(as_point[1]) in eo.superseded_map(as_point),
          list(eo.superseded_map(as_point)))
    maint = line + [dav("20.3.3", "2026-05-14")]
    msup = {k: v.get("update_version") for k, v in eo.superseded_map(maint).items()}
    check("V11 a maintenance release of an OLDER line published after a release-line page (20.3.3 after '21') does "
          "not supersede it; only a later line does", k21 not in msup and msup.get(k20) == "21.2.1", msup)
    pages = eo.project(maint, {}, {}, [], {"schema_version": 1, "label_withheld_products": [], "assessments": []},
                       ())["pages"]
    row21 = pages.get(k21) or {}
    check("V12 the release-line page keeps its newer-release note exactly as before (it names the newest release) and "
          "gets no historical currency", (row21.get("newer") or {}).get("identity") == "DaVinci Resolve 21.2.1"
          and "currency" not in row21 and (pages.get(k20) or {}).get("currency", {}).get("historical") is True,
          {k: (v.get("newer") or {}).get("identity") for k, v in pages.items()})
    reasons = [reason("acrobat:x", "Three reports say that installing this version fails with installer Exit Code 7.",
                      [arow(i, ["DW003"]) for i in (1, 2, 3)])]
    # GitHub-typed: forum posts alone never raise a verdict, and this check is about the superseded body.
    rows3 = [dict(arow(i, ["DW003"]), source_type="github_issue") for i in (1, 2, 3)]
    for r in records:
        r["update_report_count"] = 3 if r["update_version"] == OLD else 0
    groups = {vr.record_identity(records[0]): rows3}
    with_new, _ = vp.project(records, groups, reasons, [])
    alone, _ = vp.project(records[:1], groups, reasons, [])
    key = vp.page_key(records[0])
    a, b = alone["pages"].get(key) or {}, with_new["pages"].get(key) or {}
    check("V7 projected end to end: adding the superseding release changes the page's verdict row in `body` only "
          "(and the body really changes, so the check is not vacuous)",
          a and b and sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k)) == ["body"]
          and pd.TEST_FIRST_INSTALL_HISTORICAL in b["body"] and pd.TEST_FIRST_INSTALL in a["body"], (a, b))
    nv = dict(records[0], update_report_count=4)
    feed_a = vp.feed_line(nv, {}, "A stored line.")
    feed_b = vp.feed_line(nv, {}, "A stored line.", superseded=True)
    check("V8 the feed line of a no-verdict page follows the same tail (historical when superseded)",
          feed_b.endswith(pd.INSUFFICIENT_TAIL_MANY_HISTORICAL) and feed_a.endswith(pd.INSUFFICIENT_TAIL_MANY)
          and feed_a[:-len(pd.INSUFFICIENT_TAIL_MANY)] == feed_b[:-len(pd.INSUFFICIENT_TAIL_MANY_HISTORICAL)],
          (feed_a, feed_b))


# --------------------------------------------------------------------------- [K] clock independence

_CLOCK_SCRIPT = r"""
import datetime as _dt, json, sys, time
year = int(sys.argv[2])
class FakeDT(_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(year, 6, 1, 12, 0, 0, tzinfo=tz)
    @classmethod
    def utcnow(cls):
        return cls(year, 6, 1, 12, 0, 0)
    @classmethod
    def today(cls):
        return cls(year, 6, 1, 12, 0, 0)
class FakeDate(_dt.date):
    @classmethod
    def today(cls):
        return cls(year, 6, 1)
_dt.datetime = FakeDT
_dt.date = FakeDate
time.time = lambda: FakeDT(year, 6, 1).timestamp()
sys.path.insert(0, sys.argv[1])
from lib import evidence_overview as eo, verdict_projection as vp, verdict_reasons as vr
spec = json.loads(sys.stdin.read())
groups = {vr.record_identity(r): spec["rows"] for r in spec["records"] if r["update_version"] == spec["old"]}
verdicts, _ = vp.project(spec["records"], groups, spec["reasons"], [])
overview = eo.project(spec["records"], groups, verdicts["pages"], spec["reasons"],
                      {"schema_version": 1, "label_withheld_products": [], "assessments": []}, ())
print(json.dumps([verdicts, overview], sort_keys=True, default=str))
"""


def section_k() -> None:
    section("[K] the projections are the same under two build clocks fifteen years apart")
    rows = [arow(i, ["DW003"]) for i in (1, 2, 3)]
    records = [dict(acro(OLD), update_report_count=3), dict(acro(NEW, date="2026-11-01T00:00:00Z"),
                                                            update_report_count=0)]
    spec = {"records": records, "rows": rows, "old": OLD,
            "reasons": [reason("acrobat:x", "Three reports say that installing this version fails with installer "
                                            "Exit Code 7.", rows)]}
    outs = []
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "clock_run.py"
        script.write_text(_CLOCK_SCRIPT, encoding="utf-8")
        for year in (2020, 2035):
            p = subprocess.run([sys.executable, str(script), str(_SCRIPTS), str(year)], input=json.dumps(spec),
                               capture_output=True, text=True, encoding="utf-8", timeout=300,
                               env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1"})
            outs.append(p.stdout if p.returncode == 0 else f"ERROR {p.stderr[-500:]}")
    hist = '"historical": true' in outs[0]
    check("K1 the verdict and evidence overview projections are byte-identical under a 2020 and a 2035 clock, and "
          "the superseded page carries its currency block (not vacuous)",
          outs[0] == outs[1] and not outs[0].startswith("ERROR") and hist, outs[0][:300] if not hist else outs[1][:300])


# --------------------------------------------------------------------------- [N] nesting

def section_n() -> None:
    section("[N] a code group that is part of a larger group prints inside it, never as a second problem")
    rec = acro(OLD)
    rows = [arow(1, ["DW003", "DW006"]), arow(2, ["DW003", "DW006"]), arow(3, ["DW003"]),
            arow(4, ["DW010"]), arow(5, ["DW010"])]
    expl = pd.explanation(rec, counted_rows=rows)
    what = texts(expl, "What breaks")
    nested = ("3 of the 5 counted reports say installing this version fails with installer Exit Code 7, listing "
              "specific error DW003; 2 of those 3 also list DW006.")
    disjoint = ("2 of the 5 counted reports say installing this version fails with installer Exit Code 7, listing "
                "specific error DW010.")
    check("N1 the subset group (DW006 in 2 of DW003's 3 reports) prints inside DW003's line; the disjoint group "
          "(DW010) keeps its own line; no separate DW006 line", what == [nested, disjoint], what)
    groups = pd.install_code_groups(rec, rows)
    lines = pd.nest_code_groups(groups)
    check("N2 nest_code_groups: two printed lines, the subset carried with `within` its parent",
          [ln["code"] for ln in lines] == ["DW003", "DW010"]
          and [(n["code"], n["within"]) for n in lines[0]["nested"]] == [("DW006", "DW003")] and not lines[1]["nested"],
          lines)
    check("N3 the checker accepts the page as printed", pd.explanation_problems(expl, rows) == [],
          pd.explanation_problems(expl, rows))
    # The pre-fix shape: DW006 printed as its own well-formed line (its own count, total, links), DW003 without it.
    split = json.loads(json.dumps(expl))
    slot = next(s for s in split["slots"] if s["label"] == "What breaks")
    first = slot["lines"][0]
    inner = first["cites"]["nested"][0]
    first["cites"]["nested"] = []
    first["text"] = first["text"].split("; ")[0] + "."
    by_url = {r["id"]: r["source_url"] for r in rows}
    own = json.loads(json.dumps(slot["lines"][1]))
    own["text"] = pd.install_code_text("acrobat", len(inner["rows"]), len(rows), "DW006", "7")
    own["links"] = [ln for ln in first["links"] if ln.get("url") in {by_url[i] for i in inner["rows"]}]
    own["cites"] = dict(own["cites"], code="DW006", rows=list(inner["rows"]), count=len(inner["rows"]))
    slot["lines"].insert(1, own)
    only_subset = [p_ for p_ in pd.explanation_problems(split, rows) if "part of another group" in p_]
    check("N4 the checker refuses the subset printed as its own line (the pre-fix shape), and for that reason only",
          len(only_subset) == 1 and only_subset == pd.explanation_problems(split, rows),
          pd.explanation_problems(split, rows))
    wrong = json.loads(json.dumps(expl))
    w_first = next(s for s in wrong["slots"] if s["label"] == "What breaks")["lines"][0]
    w_first["cites"]["nested"][0]["within"] = "DW010"
    check("N5 the checker refuses a nested group whose `within` is not its line's code",
          bool(pd.explanation_problems(wrong, rows)), pd.explanation_problems(wrong, rows))
    partly = [arow(1, ["DW003", "DW006"]), arow(2, ["DW003", "DW006"]), arow(3, ["DW003"]),
              arow(4, ["DW006"])]
    pl = pd.nest_code_groups(pd.install_code_groups(rec, partly))
    check("N6 partly overlapping groups (neither inside the other) stay separate lines",
          len(pl) == 2 and not any(ln["nested"] for ln in pl), pl)


# --------------------------------------------------------------------------- [S] shared-row safety

def section_s() -> None:
    section("[S] the Reader twin of an Acrobat Pro page is unchanged")
    rows = [arow(i, ["DW003", "DW006"], pid=READER, product="Acrobat Pro") for i in (1, 2, 3)]
    expl = pd.explanation(acro(OLD, READER), counted_rows=rows)
    check("S1 a Reader page whose reports name Acrobat Pro prints no install-code line (all three slots not "
          "established)", [t for s in expl["slots"] for t in [ln["text"] for ln in s["lines"]]] == [NE, NE, NE],
          expl)


# --------------------------------------------------------------------------- [P] reviewed pointer, QA warning

def section_p() -> None:
    section("[P] a reviewed finding is named only where its own reports support it")
    rec = acro(OLD)
    rows = [arow(1, ["DW003", "DW006"]), arow(2, ["DW003", "DW006"]), arow(3, ["DW003"])]
    body = "Three reports say that installing this version fails with installer Exit Code 7."
    good = reason("acrobat:x", body, rows)
    full_body = pd.public_body(pd.Decision(pd.TEST_FIRST, "R3", reasons=(INSTALL_REASON,)), rec, 3, superseded=False)
    expl = pd.explanation(rec, printed=printed("acrobat:x", full_body), reasons=[good], counted_rows=rows)
    what = texts(expl, "What breaks")
    pointer = ("A reviewed finding about this release, naming installer Exit Code 7, is stated with the verdict "
               "above; it cites the same 3 reports.")
    check("P1 the finding's identifier is named when the reader finds it in its cited reports, with the relation "
          "to the code line", pointer in what, what)
    check("P2 the remedy slot states that the verdict gives a precaution, not a remedy (still not established)",
          texts(expl, "What you can do") == [pd.EXPLAIN_PRECAUTION_ONLY]
          and pd.EXPLAIN_PRECAUTION_ONLY.startswith(NE), texts(expl, "What you can do"))
    check("P3 the checker accepts the named pointer and the precaution line", pd.explanation_problems(expl, rows) == [],
          pd.explanation_problems(expl, rows))
    one = reason("acrobat:z", body, rows[:1] + [arow(9, ["DW050"], product="Acrobat Reader")])
    sup_one = pd.reviewed_reader_support(rec, one, rows + [arow(9, ["DW050"], product="Acrobat Reader")])
    check("P4 a single supporting report does not name the identifier (two or more are needed)",
          "Exit Code 7" not in sup_one["named"], sup_one)
    bad = reason("acrobat:y", "Three reports say that installing this version fails with error 0x80070306.", rows)
    warn = pd.reviewed_reason_warnings(rec, bad, rows)
    expl_bad = pd.explanation(rec, printed=printed("acrobat:y", full_body), reasons=[bad], counted_rows=rows)
    check("P5 an identifier the reader does not find is a QA warning, and the pointer stays unnamed",
          any("0x80070306" in w for w in warn) and pd.EXPLAIN_REVIEWED_WHAT.split(" is stated")[0]
          in " ".join(texts(expl_bad, "What breaks")) and "naming" not in " ".join(texts(expl_bad, "What breaks")),
          (warn, texts(expl_bad, "What breaks")))
    reader_rows = [arow(i, ["DW003"], pid=READER, product="Acrobat Pro") for i in (1, 2, 3)]
    refused = pd.reviewed_reason_warnings(acro(OLD, READER), reason("acrobat:r", body, reader_rows, product=READER),
                                          reader_rows)
    check("P6 cited reports the reader refuses are a warning too", any("refuses 3 of its 3" in w for w in refused),
          refused)
    check("P7 a reason that is not an install finding gets no warning",
          pd.reviewed_reason_warnings(rec, dict(bad, reason_class="corroborated_crash"), rows) == [])
    record = dict(rec, update_report_count=3)
    # GitHub-typed: forum posts alone never raise a verdict, and this check is about the reader's support.
    proj, _ = vp.project([record], {vr.record_identity(record): [dict(r, source_type="github_issue") for r in rows]},
                         [bad], [])
    check("P8 the verdict still prints with the warned reason (decide never reads the reader's support)",
          (proj["pages"].get(vp.page_key(record)) or {}).get("verdict") == pd.TEST_FIRST, proj["pages"])
    tree = ast.parse(QA.read_text(encoding="utf-8"))
    targets = [c.args[0].id for c in ast.walk(tree) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "add"
               and len(c.args) > 2 and isinstance(c.args[2], ast.Constant)
               and c.args[2].value == "reviewed_reason_reader_disagrees" and isinstance(c.args[0], ast.Name)]
    check("P9 QA files the disagreement under warnings, never errors", targets == ["warnings"], targets)


# --------------------------------------------------------------------------- [L] Python / Liquid equality

def section_l() -> None:
    section("[L] the no-verdict tails are one sentence in Python and in the Liquid gate")
    src = GATE.read_text(encoding="utf-8")
    m = re.search(r"assign pvg_historical = site\.data\.evidence_overview_projection\.pages\[pvg_key\]\.currency\."
                  r"historical \| default: false -%\}\s*\{%-? if pvg_historical == true -%\}(.*?)\{%-? else -%\}(.*?)"
                  r"\{%-? endif", src, flags=re.S)
    tails = {}
    for flag, block in (("hist", m.group(1) if m else ""), ("cur", m.group(2) if m else "")):
        for name, value in re.findall(r"assign (pvg_tail_one|pvg_tail_many) = '([^']*)'", block):
            tails[(flag, name)] = value
    want = {("hist", "pvg_tail_one"): pd.INSUFFICIENT_TAIL_ONE_HISTORICAL,
            ("hist", "pvg_tail_many"): pd.INSUFFICIENT_TAIL_MANY_HISTORICAL,
            ("cur", "pvg_tail_one"): pd.INSUFFICIENT_TAIL_ONE, ("cur", "pvg_tail_many"): pd.INSUFFICIENT_TAIL_MANY}
    check("L1 the gate's four tails are byte-identical to lib/patch_decision's, switched on the projection's "
          "currency.historical", tails == want, tails)
    rec = {"update_identity_scope": "", "product_id": "blackmagic-davinci"}
    for count, var in ((1, "pvg_tail_one"), (5, "pvg_tail_many")):
        lead = (r"\{%-? elsif pvg_count == 1 -%\}" if count == 1 else r"\{%-? elsif pvg_count > 1 -%\}")
        body = re.search(lead + r".*?\{%-? capture gate_body -%\}(.*?)\{%-? endcapture", src, flags=re.S)
        liquid = body.group(1) if body else ""
        flat = re.sub(r"\{% if pvg_record\.update_identity_scope == 'release_line' %\}this release line"
                      r"\{% else %\}this exact update\{% endif %\}", "this exact update", liquid)
        flat = re.sub(r"\{% unless pvg_volume_products contains pvg_record\.product_id %\}(.*?)\{% endunless %\}",
                      lambda u: u.group(1), flat, flags=re.S).replace("{{ pvg_count }}", str(count))
        for flag, sup in (("hist", True), ("cur", False)):
            py = pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"), rec, count, superseded=sup)
            got = flat.replace("{{ " + var + " }}", tails.get((flag, var), "?"))
            check(f"L2 count={count} {flag}: the Liquid sentence equals public_body(superseded={sup})",
                  got == py and got, (got, py))
    check("L3 the historical tail never uses the present-tense 'relying on this update'",
          "relying on this update" not in pd.INSUFFICIENT_TAIL_MANY_HISTORICAL + pd.INSUFFICIENT_TAIL_ONE_HISTORICAL
          + pd.TEST_FIRST_INSTALL_HISTORICAL)


# --------------------------------------------------------------------------- [H] homepage tag check

def _home(tag: str) -> str:
    sup = (f'<span class="home-finding__superseded" data-finding-superseded>Superseded by {tag}</span>'
           if tag else "")
    return ('<div class="home-findings-group" data-home-findings-group="TEST FIRST"><ul>'
            '<li><a class="home-finding" href="/updates/x/" data-home-finding data-finding-verdict="TEST FIRST" '
            f'data-finding-scope=""><span class="home-finding__line" data-finding-line>Install it first.</span>'
            f'{sup}</a></li></ul></div>')


def _page(history: str) -> str:
    hist = f'<p class="update-decision-history" data-decision-history>{history}</p>' if history else ""
    return ('<span class="update-decision-eyebrow">AUXSAYS verdict</span> <strong>TEST FIRST</strong>'
            '<p class="update-decision-recommendation">Install it first. More.</p>' + hist)


def section_h() -> None:
    section("[H] the homepage's superseded tag agrees with the page's historical line")
    line = ("Historical release: a later release on its own track, Adobe Acrobat Pro 26.003.22210 (released Dec 8, "
            "2026), supersedes it.")
    cases = {}
    with tempfile.TemporaryDirectory() as td:
        page = Path(td) / "x.html"
        for name, tag, hist in (("tagged", "Adobe Acrobat Pro 26.003.22210", line), ("untagged", "", line),
                                ("wrong", "Adobe Acrobat Pro 26.001.20000", line), ("current", "", ""),
                                ("tag_no_line", "Adobe Acrobat Pro 26.003.22210", "")):
            page.write_text(_page(hist), encoding="utf-8")
            cases[name] = hygiene.finding_problems(_home(tag), {"/updates/x/": page})
    check("H1 a tagged row whose page states the same superseding release passes; a current row without a tag passes",
          cases["tagged"] == ([], 1) and cases["current"] == ([], 1), cases)
    check("H2 an untagged row on a superseded page, a wrong tag, and a tag on a current page each fail",
          all(cases[n][0] for n in ("untagged", "wrong", "tag_no_line")), cases)


# --------------------------------------------------------------------------- [E] the report-list limitation

def section_e() -> None:
    section("[E] beside install-code lines the report list says what is not established, not 'not grouped'")
    rows = [arow(1, ["DW003", "DW006"]), arow(2, ["DW003", "DW006"]), arow(3, ["DW003"]), arow(4, ["DW010"])]
    record = dict(acro(OLD), update_report_count=4)
    pages = eo.project([record], {vr.record_identity(record): rows}, {}, [],
                       {"schema_version": 1, "label_withheld_products": [], "assessments": []}, ())["pages"]
    lim = (pages.get(vp.page_key(record)) or {}).get("limitation")
    check("E1 a page whose explanation groups reports by install code says AUXSAYS has not established that they "
          "share one underlying problem (never that it has not grouped them)", lim == eo.LIMITATION_CODES, lim)
    plain = [arow(i, []) for i in (1, 2)]
    for r in plain:
        r["report_text_excerpt"] = r["report_text_excerpt"].replace("Exit Code: 7 with .", "the app crashes.")
    record2 = dict(acro(OLD), update_report_count=2)
    pages2 = eo.project([record2], {vr.record_identity(record2): plain}, {}, [],
                        {"schema_version": 1, "label_withheld_products": [], "assessments": []}, ())["pages"]
    check("E2 a page without code lines keeps the plain sentence (the variant is not vacuous)",
          (pages2.get(vp.page_key(record2)) or {}).get("limitation") == eo.LIMITATION, pages2)
    check("E3 the reasoned variant names what is not established too",
          eo.limitation_sentence(5, 3, True, codes=True).endswith(eo.NOT_ONE_PROBLEM)
          and "not grouped" not in eo.limitation_sentence(5, 3, True, codes=True))


# --------------------------------------------------------------------------- [R] the page's historical line

LAYOUT = _AUX / "_layouts" / "aux-update.html"
_RB = r"""
require 'liquid'
require 'json'
payload = JSON.parse(File.read(ARGV[0], encoding: 'utf-8'))
out = {}
payload['cases'].each do |name, c|
  out[name] = Liquid::Template.parse(payload['template']).render!('site' => c['site'], 'page' => c['page'])
end
File.write(ARGV[1], JSON.generate(out))
"""


def _hist_render(cases: dict) -> dict | None:
    import shutil
    ruby = shutil.which("ruby")
    if not ruby:
        return None
    src = LAYOUT.read_text(encoding="utf-8")
    start = src.find("{%- assign hist_version")
    end = src.find('<div id="verdict"')
    # the layout's own report_count assignment (made at its top, before the cut), so the render reads the count
    # exactly as the page does
    count_assign = re.search(r"\{%-?\s*assign report_count = [^%]*%\}", src)
    if start < 0 or end < start or not count_assign:
        return {"__error__": "historical block or report_count assignment not found"}
    template = ("{%- assign decision_body = page.decision_body -%}{%- assign decision_label = page.decision_label -%}"
                + count_assign.group(0) + src[start:end] + "[[{{ hist_line }}]]")
    with tempfile.TemporaryDirectory() as td:
        script, payload, out = Path(td) / "h.rb", Path(td) / "p.json", Path(td) / "o.json"
        script.write_text(_RB, encoding="utf-8")
        payload.write_text(json.dumps({"template": template, "cases": cases}), encoding="utf-8")
        proc = subprocess.run([ruby, str(script), str(payload), str(out)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        if proc.returncode != 0 or not out.exists():
            return {"__error__": (proc.stderr or "")[-400:]}
        return {k: (re.search(r"\[\[(.*)\]\]", v, re.S) or [None, None])[1] for k, v in
                json.loads(out.read_text(encoding="utf-8")).items()}


def section_r() -> None:
    section("[R] the shipped layout states a superseded page's history, and nothing on a current page")
    key = "adobe-acrobat-pro|15.010.20056|"
    cur = {"historical": True, "superseded_by": "Adobe Acrobat Pro 26.003.22210", "superseded_at": "2026-12-08",
           "later_releases": 170, "reports_dated": {"first": "2016-01-20", "last": "2018-03-06"},
           "finding_reported": {"first": "2016-01-20", "last": "2016-03-12"}, "finding_reviewed": "2026-11-06",
           "resolution": "not_established"}
    page = {"product_id": PRO, "update_version": "15.010.20056", "target_build": "",
            "decision_body": "Three reports say ...", "decision_label": "TEST FIRST"}
    nofinding = dict(cur, finding_reported={}, finding_reviewed="", resolution="not_established")
    undated = dict(nofinding, reports_dated={})
    line_key = "blackmagic-davinci|20|"
    line_page = {"product_id": "blackmagic-davinci", "update_version": "20", "target_build": "",
                 "update_identity_scope": "release_line", "decision_label": "INSUFFICIENT DATA",
                 "decision_body": "26 user reports are matched to this release line.", "update_report_count": 26}
    line_cur = dict(undated, superseded_by="DaVinci Resolve 21.2.1", superseded_at="2026-12-02")

    def site(k, c):
        return {"data": {"evidence_overview_projection": {"pages": {k: c}}}}
    cases = {"finding": {"site": site(key, {"currency": cur}), "page": page},
             "dated": {"site": site(key, {"currency": nofinding}),
                       "page": dict(page, decision_label="INSUFFICIENT DATA", update_report_count=5)},
             "zero": {"site": site(key, {"currency": undated}),
                      "page": dict(page, decision_label="INSUFFICIENT DATA", update_report_count=0,
                                   decision_body="Too few reports for a verdict yet.")},
             "line": {"site": site(line_key, {"currency": line_cur}), "page": line_page},
             "line_verdict": {"site": site(line_key, {"currency": line_cur}),
                              "page": dict(line_page, decision_label="TEST FIRST", decision_body="Install it first.")},
             "current": {"site": site(key, {}), "page": page}}
    got = _hist_render(cases)
    if got is None or "__error__" in (got or {}):
        check("R0 the layout's historical block renders (needs ruby + the liquid gem)", False, got)
        return
    want = ("Historical release: a later release on its own track, Adobe Acrobat Pro 26.003.22210 (released Dec 8, "
            "2026), supersedes it. The reviewed finding above was reported January 2016 to March 2016 and reviewed "
            "Nov 6, 2026. No later fix for this problem is established. This verdict describes installing this exact "
            "version; it is not a recommendation to install it today. Collection status is shown in the monitoring "
            "status on this page.")
    check("R1 a superseded page with a reviewed finding: what supersedes it, when the finding's reports were "
          "posted and reviewed, that no later fix is established, and that the verdict is not advice to install",
          got.get("finding") == want, got.get("finding"))
    check("R2 a superseded no-verdict page states its reports' dates instead",
          (got.get("dated") or "").startswith("Historical release: ") and "Its reports are dated January 2016 to "
          "March 2018." in (got.get("dated") or "") and "nothing here recommends installing it today"
          in (got.get("dated") or ""), got.get("dated"))
    check("R3 a current page prints no historical line", got.get("current") == "", got.get("current"))
    zero = got.get("zero") or ""
    check("R5 a superseded page with no reports never says 'these reports': it says the page describes this exact "
          "version", zero.startswith("Historical release: ") and "These reports" not in zero
          and "This page describes this exact version; nothing here recommends installing it today." in zero, zero)
    line, line_v = got.get("line") or "", got.get("line_verdict") or ""
    check("R6 a superseded release-line page is never called an exact version: its reports are matched to the release "
          "line, and a verdict describes installing a release of the line",
          "These reports are matched to this release line; nothing here recommends installing it today." in line
          and "This verdict describes installing a release of this line;" in line_v
          and "exact version" not in line + line_v, (line, line_v))
    acro_rows = [arow(1, ["DW003"], date="2016-03-12"), arow(2, ["DW003"], date="2016-01-20")]
    feed_row = dict(acro_rows[0], source_type="microsoft_learn_qna")
    check("R4 report dates are stated only from a family whose stored date is the report's own posting date, and any "
          "other row in the set states none (fails closed)",
          eo.report_dates(acro_rows, PRO) == {"first": "2016-01-20", "last": "2016-03-12"}
          and eo.report_dates(acro_rows + [feed_row], PRO) == {}
          and eo.report_dates([dict(r, product_id="microsoft-windows-11") for r in acro_rows],
                              "microsoft-windows-11") == {}, eo.report_dates(acro_rows, PRO))


# --------------------------------------------------------------------------- [W] present-tense words on the page

_RB_VARS = r"""
require 'liquid'
require 'json'
payload = JSON.parse(File.read(ARGV[0], encoding: 'utf-8'))
out = {}
payload['cases'].each do |name, c|
  out[name] = Liquid::Template.parse(c['template']).render!(c['vars'])
end
File.write(ARGV[1], JSON.generate(out))
"""


def _stmt(marker: str) -> str | None:
    """The one layout line holding `marker` (None unless exactly one line holds it)."""
    hits = [ln for ln in LAYOUT.read_text(encoding="utf-8").splitlines() if marker in ln]
    return hits[0] if len(hits) == 1 else None


def _render_vars(cases: dict) -> dict | None:
    import shutil
    ruby = shutil.which("ruby")
    if not ruby:
        return None
    with tempfile.TemporaryDirectory() as td:
        script, payload, out = Path(td) / "w.rb", Path(td) / "p.json", Path(td) / "o.json"
        script.write_text(_RB_VARS, encoding="utf-8")
        payload.write_text(json.dumps({"cases": cases}), encoding="utf-8")
        proc = subprocess.run([ruby, str(script), str(payload), str(out)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        if proc.returncode != 0 or not out.exists():
            return {"__error__": (proc.stderr or "")[-400:]}
        return {k: v.strip() for k, v in json.loads(out.read_text(encoding="utf-8")).items()}


def section_w() -> None:
    section("[W] a superseded page drops the present tense in its report wording and dates its reports")
    stmts = {"mention": _stmt("{{ issue_cluster_text }}.</p>"),
             "sources": _stmt("User report sources used for"),
             "captured": _stmt("Newest accepted report captured: {{ evidence_checked_label }}")}
    missing = [k for k, v in stmts.items() if v is None]
    if missing:
        check("W0 each statement is found exactly once in the layout", False, missing)
        return
    hist_cur = {"historical": True, "reports_dated": {"first": "2016-01-20", "last": "2018-03-06"}}
    base = {"issue_cluster_text": "install failures", "report_bearing_count": 3, "evidence_capture_date_known": True,
            "evidence_checked_label": "Dec 1, 2026", "hist_cur": hist_cur}
    cases = {f"{name}_{flag}": {"template": tpl, "vars": dict(base, hist_on=flag == "hist")}
             for name, tpl in stmts.items() for flag in ("hist", "cur")}
    got = _render_vars(cases)
    if got is None or "__error__" in (got or {}):
        check("W0 the layout statements render (needs ruby + the liquid gem)", False, got)
        return
    check("W1 'Reports mention' on a superseded page, 'Current reports mention' on a current page",
          got["mention_hist"] == "<p>Reports mention install failures.</p>"
          and got["mention_cur"] == "<p>Current reports mention install failures.</p>",
          (got["mention_hist"], got["mention_cur"]))
    check("W2 the report-sources intro says 'this page's evidence' on a superseded page, 'the current read' on a "
          "current page", "User report sources used for this page's evidence." in got["sources_hist"]
          and "User report sources used for the current read." in got["sources_cur"]
          and "current read" not in got["sources_hist"], (got["sources_hist"], got["sources_cur"]))
    check("W3 the capture date is followed by the reports' own dates on a superseded page, and only there",
          "Newest accepted report captured: Dec 1, 2026. The reports themselves are dated January 2016 to March "
          "2018.</p>" in got["captured_hist"]
          and "Newest accepted report captured: Dec 1, 2026</p>" in got["captured_cur"]
          and "reports themselves" not in got["captured_cur"], (got["captured_hist"], got["captured_cur"]))


def run() -> int:
    for fn in (section_v, section_k, section_n, section_e, section_s, section_p, section_l, section_r,
               section_w, section_h):
        try:
            fn()
        except Exception:  # noqa: BLE001 - a crashing section is a failure, never a skip
            check(f"{fn.__name__} ran without an exception", False, traceback.format_exc()[-900:])
    total = _PASS + _FAIL
    print(f"\nResults: {_PASS}/{total} passed, {_FAIL} failed")
    for e in _ERRORS:
        print(f"  - {e}")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(run())
