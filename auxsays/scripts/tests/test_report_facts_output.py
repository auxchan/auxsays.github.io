"""Stored report observations: the public contract (lib/report_facts_output), the "What breaks" lines it feeds
(lib/patch_decision report_observation basis) and its import lane.

Every fixture is synthetic and opaque: rows carry made-up words ("zqab...") and the groups carry made-up labels
("label one"). Nothing here says which text describes what; the tests pin only what this repository decides:

  [S] schema: exact key sets, the closed set of kinds, bounded phrases and identifiers (no forbidden or verdict word,
      nothing the overview may not print), 2..MAX_ROWS rows per group keyed by the (product, version, id) triple, a
      per-row fingerprint pinned by literal vectors, no group twice (an identifier in any case is one identifier).
  [B] canonical bytes: render is order-independent and the import refuses anything that is not its own render.
  [U] the one reader, row by row: counted on THIS page now, by its triple; fingerprint equal to the row as stored now
      (an edit to a cited row's text drops that row only); an identifier verbatim in the row's stored title or
      excerpt; separate reports only; at least two of them.
  [E] the explanation lines: the fixed templates, links only from the cited rows, an identifier an install-code line
      states is not repeated, at most three lines, after the reviewed pointer; the limitation sentence beside them.
  [G] the guard (explanation_problems) recounts every line from its own citation and refuses any tampering.
  [F] fallbacks: no file, an invalid file and an empty file give the same projection; nothing on the verdict path
      reads the file; permuting stored texts (fingerprints recomputed) changes no description line.
  [I] the importer and the lane: refusals by reason code, exit codes through the script itself, the workflow and the
      single-writer and publish-gate wiring, the QA warning for a broken installed file.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_report_facts_output.py
"""
from __future__ import annotations

import copy
import inspect
import re
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
sys.path.insert(0, str(_SCRIPTS))
sys.path.insert(0, str(_SCRIPTS / "lib"))

import import_assessment_output as imp  # noqa: E402
from ci import verify_published_payload as vpp  # noqa: E402
from lib import assessment_output as ao  # noqa: E402
from lib import evidence_facts as ef  # noqa: E402
from lib import evidence_overview as eo  # noqa: E402
from lib import patch_decision as pd  # noqa: E402
from lib import report_facts_output as rfo  # noqa: E402
from lib import verdict_reasons as vr  # noqa: E402
from automation_writeback import SINGLE_WRITER_PATHS  # noqa: E402  (a bare script in production)

WORKFLOW = _REPO / ".github" / "workflows" / "assessment-import.yml"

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


# --------------------------------------------------------------------------- fixtures (opaque)

PID = "zq-product"
VER = "1.0"
VOCAB = {"label_one": "label one", "label_two": "label two", "label_three": "label three",
         "label_four": "label four"}
TOKEN = "ZQ-0001"


def word(i: int, j: int) -> str:
    """An opaque word, distinct for every (row, position)."""
    return "zq" + chr(97 + i % 26) + chr(97 + (i // 26) % 26) + chr(97 + j % 26) + "ul"


def rec(pid: str = PID, ver: str = VER) -> dict:
    return {"update_entry": True, "product_id": pid, "update_product": "Zq Product", "update_version": ver,
            "update_published_at": "2026-10-01T00:00:00Z", "update_status": "current",
            "update_source_name": "Zq Vendor", "permalink": f"/updates/zq/{pid}/{ver}/"}


def row(i: int, *, pid: str = PID, ver: str = VER, title: str | None = None, excerpt: str | None = None,
        url: str | None = None, token: str = "", parent: str = "") -> dict:
    t = title if title is not None else " ".join(word(i, j) for j in range(3))
    e = excerpt if excerpt is not None else " ".join(word(i, j) for j in range(3, 11))
    if token:
        t = f"{t} {token}"
    r = {"id": f"{pid}-{ver}-{i}", "product_id": pid, "update_version": ver, "source_type": "zq_source",
         "source_url": url or f"https://reports.test/zq/{pid}/{i}", "report_title": t, "report_text_excerpt": e,
         "counted": True, "patch_version_matched": True}
    if parent:
        r["parent_title"] = parent
    return ef.with_facts(r)


def key(record: dict) -> str:
    return "|".join(vr.record_identity(record))


def cite(r: dict) -> dict:
    return {"product_id": r["product_id"], "update_version": r["update_version"], "id": r["id"],
            "fp": rfo.row_fingerprint(r)}


def obs(record: dict, kind: str, label: str, rows: list) -> dict:
    return {"page": key(record), "kind": kind, "label": label, "rows": [cite(r) for r in rows]}


def doc(observations: list, vocabulary: dict | None = None, **head) -> dict:
    out = {"schema_version": 1, "rule_version": "zq-rule-1", "fingerprint_rule": rfo.FINGERPRINT_RULE,
           "generated_at": "2026-12-01T00:00:00Z", "source_commit": "a" * 40,
           "vocabulary": dict(VOCAB) if vocabulary is None else vocabulary, "observations": observations}
    out.update(head)
    return out


def found(observations: list, vocabulary: dict | None = None) -> dict:
    idx = rfo.index(doc(observations, vocabulary))
    assert idx is not None
    return idx


def project(records: list, groups: dict, observations=None) -> dict:
    return eo.project(records, groups, {}, (), {"schema_version": 1, "label_withheld_products": [],
                                                "assessments": []}, (), observations=observations)["pages"]


def obs_lines(expl: dict) -> list:
    return [ln for s in expl["slots"] for ln in s["lines"] if ln.get("basis") == pd.BASIS_REPORT_OBSERVATION]


def render_doc(d: dict) -> str:
    return rfo.render(d["observations"], vocabulary=d["vocabulary"], rule_version=d["rule_version"],
                      generated_at=d["generated_at"], source_commit=d["source_commit"])


PAGE = rec()
ROWS = [row(i) for i in range(1, 6)]
GROUPS = {vr.record_identity(PAGE): ROWS}


# --------------------------------------------------------------------------- [S]
def check_schema() -> None:
    section("[S] schema")
    good = doc([obs(PAGE, "symptom", "label_one", ROWS[:3]), obs(PAGE, "identifier", TOKEN, ROWS[:2])])
    check("S1 a well-formed file passes every check and is fully usable",
          rfo.all_errors(good) == [] and len(rfo.index(good)["pages"][key(PAGE)]) == 2, rfo.all_errors(good))
    bad_heads = {
        "schema_version": doc([], schema_version=2),
        "extra key": dict(doc([]), extra=1),
        "fingerprint_rule": doc([], fingerprint_rule="other-rule"),
        "generated_at": doc([], generated_at="2026-12-01 00:00:00"),
        "source_commit": doc([], source_commit="abc"),
        "vocabulary": doc([], vocabulary=["label one"]),
        "observations": dict(doc([]), observations={}),
    }
    refused = {k: bool(rfo.file_errors(v)) and rfo.index(v) is None for k, v in bad_heads.items()}
    check("S2 every header deviation makes the whole file unreadable", all(refused.values()), refused)
    wf = obs(PAGE, "symptom", "label_one", ROWS[:2])
    wf["kind"] = "workflow"
    check("S3 the kinds are a closed set: any other kind is refused",
          rfo.entry_errors(wf, VOCAB) != [] and rfo.KINDS == ("identifier", "symptom"), rfo.entry_errors(wf, VOCAB))
    phrases = {"Label One": True, "x" * 61: True, "label <b>": True, "label for users": True, "label safe": True,
               "label test first": True, "label at least": True, "label wait": True, "label one": False,
               "label (two) / three": False}
    got = {p: bool(rfo.phrase_problems(p)) for p in phrases}
    vocab_refused = rfo.file_errors(doc([], vocabulary={"label_one": "label for users"})) != []
    check("S4 a phrase outside the form, with a forbidden, verdict or overview-forbidden word, is refused (and a file "
          "whose vocabulary carries one is unreadable)", got == phrases and vocab_refused, got)
    tokens = {"ZQ 0001": True, "Z": True, "Z" * 41: True, "ZQ<1>": True, TOKEN: False, "zq_1.2:3": False}
    got = {t: bool(rfo.token_problems(t)) for t in tokens}
    check("S5 an identifier outside the token form is refused", got == tokens, got)
    one = obs(PAGE, "symptom", "label_one", ROWS[:1])
    many = obs(PAGE, "symptom", "label_one", [row(i) for i in range(1, 52)])
    fifty = obs(PAGE, "symptom", "label_one", [row(i) for i in range(1, 51)])
    twice = obs(PAGE, "symptom", "label_one", [ROWS[0], ROWS[0]])
    other = obs(PAGE, "symptom", "label_one", [ROWS[0], row(9, pid="zq-other")])
    badfp = obs(PAGE, "symptom", "label_one", ROWS[:2])
    badfp["rows"][1]["fp"] = "sha256:xyz"
    extra = obs(PAGE, "symptom", "label_one", ROWS[:2])
    extra["rows"][0]["url"] = "https://elsewhere.test/"
    res = {"1 row": bool(rfo.entry_errors(one, VOCAB)), "51 rows": bool(rfo.entry_errors(many, VOCAB)),
           "50 rows ok": not rfo.entry_errors(fifty, VOCAB), "cited twice": bool(rfo.entry_errors(twice, VOCAB)),
           "another page's row": bool(rfo.entry_errors(other, VOCAB)), "bad fp": bool(rfo.entry_errors(badfp, VOCAB)),
           "extra row key": bool(rfo.entry_errors(extra, VOCAB))}
    check("S6 rows: 2 to 50 cited rows, each once, of the observation's own page, with a sha256 fp and no other key",
          all(res.values()), res)
    unknown = obs(PAGE, "symptom", "label_nine", ROWS[:2])
    check("S7 a symptom's label must be a vocabulary id", rfo.entry_errors(unknown, VOCAB) != []
          and rfo.entry_errors(obs(PAGE, "symptom", "label_one", ROWS[:2]), VOCAB) == [])
    dup = doc([obs(PAGE, "symptom", "label_one", ROWS[:2]), obs(PAGE, "symptom", "label_one", ROWS[2:4])])
    idx = rfo.index(dup)
    check("S8 a group listed twice refuses the file at import and is used for no page by the reader",
          rfo.all_errors(dup) == ["an observation listed twice"] and key(PAGE) not in idx["pages"], rfo.all_errors(dup))
    shown = {"label  one": True, "test-first": True, "test/first": True, "at-least once": True,
             "two-or-more": True, "insufficient-data": True, "label for-users": True, "waiting": True,
             "avoided x": True, "unsafe zqword": True, "label one-two": False, "label (two) / three": False}
    got = {p: bool(rfo.phrase_problems(p)) for p in shown}
    check("S9 a phrase is read as the words the page shows: a doubled space is refused, punctuation, hyphens or "
          "spaces between words hide no verdict, threshold or forbidden word, and an inflected verdict word is one "
          "(an identifier is held to the verdict words themselves)",
          got == shown and rfo.token_problems("WAIT_TIMEOUT") == [] and rfo.token_problems("WAIT") != [], got)
    variants = [row(i, token=TOKEN) for i in (1, 2, 3)]
    cased = doc([obs(PAGE, "identifier", TOKEN, variants), obs(PAGE, "identifier", TOKEN.lower(), variants),
                 obs(PAGE, "identifier", TOKEN.title(), variants), obs(PAGE, "symptom", "label_one", ROWS[:2])])
    idx = rfo.index(cased)
    check("S10 an identifier in another letter case is the same identifier: the file is refused as listing it twice, "
          "and the reader uses none of the case variants (the rest of the page stays usable)",
          rfo.all_errors(cased) == ["an observation listed twice"]
          and [(e["kind"], e["label"]) for e in idx["pages"][key(PAGE)]] == [("symptom", "label_one")],
          str((rfo.all_errors(cased), idx["pages"])))
    vector = {k: "zq " + k for k in rfo.FP_FIELDS}
    vector["target_build"] = None
    vector_text = dict(vector, report_text_excerpt="zq café “zq”", counted=True)
    check("S11 the fingerprint formula is pinned by literal vectors (computed by the producer outside this "
          "repository from the same rows): fields, None as empty, separators, non-ASCII text and the rule name",
          rfo.row_fingerprint(vector)
          == "sha256:330c3d04ae936e37e0272f5f26592fbb4a25a25232b32dae011070cff59e5e9e"
          and rfo.row_fingerprint(vector_text)
          == "sha256:237b2e790529c59b5a5e769540723904e937cbc3fe4c5a59247bdc9bd6d86a55"
          and rfo.FP_FIELDS == ("product_id", "update_version", "target_build", "id", "source_url", "source_type",
                                "report_title", "parent_title", "report_text_excerpt")
          and rfo.FINGERPRINT_RULE == "report-row-inputs-1",
          str((rfo.row_fingerprint(vector), rfo.row_fingerprint(vector_text))))


# --------------------------------------------------------------------------- [B]
def check_canonical(tmp: Path) -> None:
    section("[B] canonical bytes and the import")
    a = doc([obs(PAGE, "symptom", "label_two", ROWS[:3]), obs(PAGE, "identifier", TOKEN, ROWS[:2]),
             obs(rec(ver="2.0"), "symptom", "label_one", [row(7, ver="2.0"), row(8, ver="2.0")])])
    b = copy.deepcopy(a)
    b["observations"].reverse()
    for o in b["observations"]:
        o["rows"].reverse()
    b["vocabulary"] = dict(reversed(list(b["vocabulary"].items())))
    text = render_doc(a)
    again = yaml.load(text, Loader=yaml.SafeLoader)
    check("B1 render is one layout whatever the input order, and parses back to a valid file that renders the same",
          text == render_doc(b) and rfo.all_errors(again) == [] and render_doc(again) == text)
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    ok = imp.observation_candidate_errors(text.encode("utf-8"), now=now)
    commented = imp.observation_candidate_errors(("# note\n" + text).encode("utf-8"), now=now)
    future = imp.observation_candidate_errors(render_doc(doc([], generated_at="2027-01-01T00:00:00Z")).encode(),
                                              now=now)
    priv = imp.observation_candidate_errors(render_doc(doc([obs(PAGE, "identifier", "private_assessment",
                                                                ROWS[:2])])).encode(), now=now)
    twice = doc([obs(PAGE, "symptom", "label_one", ROWS[:2]), obs(PAGE, "symptom", "label_one", ROWS[2:4])])
    twice_text = rfo.yaml.safe_dump(twice) if hasattr(rfo, "yaml") else yaml.safe_dump(twice)
    bad_entry = doc([obs(PAGE, "symptom", "label_nine", ROWS[:2])])
    deep = ("a: " + "[" * 20000 + "]" * 20000 + "\n").encode()
    res = {"canonical": ok == [], "comment": commented == ["not_canonical"],
           "future": future == ["generated_in_future"], "private name": "names_private_component" in priv,
           "twice": imp.observation_candidate_errors(twice_text.encode(), now=now) == ["observation_listed_twice"],
           "entry": imp.observation_candidate_errors(yaml.safe_dump(bad_entry).encode(), now=now) == ["entry_invalid"],
           "header": imp.observation_candidate_errors(yaml.safe_dump(doc([], schema_version=3)).encode(),
                                                      now=now) == ["header_invalid"],
           "parse": imp.observation_candidate_errors(b"a: [", now=now) == ["does_not_parse"],
           "deep": imp.observation_candidate_errors(deep, now=now) != [],
           "size": imp.observation_candidate_errors(b"x" * (imp.MAX_BYTES + 1), now=now) == ["too_large"],
           "empty": imp.observation_candidate_errors(b"", now=now) == ["empty"],
           "utf8": imp.observation_candidate_errors(b"\xff\xfe", now=now) == ["not_utf8"]}
    check("B2 the import accepts exactly its own render and refuses by reason code (comment, future stamp, private "
          "name, group twice, bad group, bad header, unparsable, too deep, too large, empty, not UTF-8)",
          all(res.values()), res)
    target = tmp / "installed.yml"
    newer = tmp / "newer.yml"
    older = tmp / "older.yml"
    newer.write_bytes(render_doc(doc([], generated_at="2026-12-01T10:00:00Z")).encode("utf-8"))
    older.write_bytes(render_doc(doc([], generated_at="2026-12-01T09:00:00Z")).encode("utf-8"))
    first = imp.install(newer, target, now=now, checker=imp.observation_candidate_errors)
    back = imp.install(older, target, now=now, checker=imp.observation_candidate_errors)
    same = imp.install(newer, target, now=now, checker=imp.observation_candidate_errors)
    check("B3 install writes a valid newer file, refuses an older one and leaves the installed bytes untouched",
          first == (imp.INSTALLED, []) and back == (imp.REFUSED, ["older_than_installed"])
          and same == (imp.UNCHANGED, []) and target.read_bytes() == newer.read_bytes(), str((first, back, same)))
    script = _SCRIPTS / "import_assessment_output.py"
    bad = tmp / "bad.yml"
    bad.write_text("# x\n" + newer.read_text(encoding="utf-8"), encoding="utf-8")
    runs = [subprocess.run([sys.executable, str(script), "--observations", "--check-only", "--candidate", str(p)],
                           capture_output=True, text=True, cwd=str(_REPO)) for p in (newer, bad)]
    check("B4 the script itself (run as a bare script) checks an observations file: exit 0 valid, 1 refused, fixed "
          "status lines only",
          [r.returncode for r in runs] == [0, 1]
          and runs[0].stdout.strip() == "OBSERVATIONS_IMPORT_STATUS: valid"
          and runs[1].stdout.strip() == "OBSERVATIONS_IMPORT_STATUS: refused reasons=not_canonical",
          str([(r.returncode, r.stdout, r.stderr[-300:]) for r in runs]))
    # The lane passes no --target: with --observations the default must be the observations file, never the
    # assessments file beside it.
    obs_default, ao_default = tmp / "default_obs" / rfo.OUTPUT_NAME, tmp / "default_ao" / "assessments.yml"
    saved = (rfo.OUTPUT_PATH, ao.OUTPUT_PATH)
    try:
        rfo.OUTPUT_PATH, ao.OUTPUT_PATH = obs_default, ao_default
        rc = imp.main(["--observations", "--candidate", str(newer)])
    finally:
        rfo.OUTPUT_PATH, ao.OUTPUT_PATH = saved
    check("B5 with --observations and no --target the import installs the observations file and leaves the "
          "assessments file alone (the lane relies on this default)",
          rc == 0 and obs_default.is_file() and obs_default.read_bytes() == newer.read_bytes()
          and not ao_default.exists(), str((rc, obs_default.exists(), ao_default.exists())))


# --------------------------------------------------------------------------- [U]
def labels_of(found_obs: list) -> list:
    return [(o["kind"], o["label"], [r["id"] for r in o["rows"]]) for o in found_obs]


def check_reader() -> None:
    section("[U] the one reader")
    base = found([obs(PAGE, "symptom", "label_one", ROWS[:3])])
    full = rfo.observations_for(PAGE, ROWS, base)
    check("U0 a group whose rows are all counted, unchanged and separate is read whole",
          labels_of(full) == [("symptom", "label_one", [r["id"] for r in ROWS[:3]])], labels_of(full))
    uncounted = rfo.observations_for(PAGE, [ROWS[0], ROWS[1], ROWS[3], ROWS[4]], base)
    gone = rfo.observations_for(PAGE, [ROWS[0], ROWS[3], ROWS[4]], base)
    check("U1 counted-only: a cited row no longer counted on the page is dropped (3 -> 2), and below two separate "
          "reports the group is gone",
          labels_of(uncounted) == [("symptom", "label_one", [ROWS[0]["id"], ROWS[1]["id"]])] and gone == [],
          str((labels_of(uncounted), labels_of(gone))))
    other_page = rec(ver="2.0")
    there = rfo.observations_for(other_page, ROWS, base)
    check("U2 a group belongs to its own page: the same counted rows on another page's key give nothing", there == [])
    reader, pro = "zq-reader", "zq-pro"
    reader_rows = [row(i, pid=reader) for i in (1, 2)]
    pro_rows = [dict(r, product_id=pro) for r in reader_rows]  # the same ids under the other product
    idx = found([obs(rec(pid=reader), "symptom", "label_one", reader_rows)])
    on_reader = rfo.observations_for(rec(pid=reader), reader_rows, idx)
    with_pro_rows = rfo.observations_for(rec(pid=reader), pro_rows, idx)
    beside = rfo.observations_for(rec(pid=reader), pro_rows + reader_rows, idx)
    check("U3 rows are keyed by the (product, version, id) triple: the same ids under another product are not these "
          "rows, and stored beside them they do not hide them",
          len(on_reader) == 1 and with_pro_rows == [] and labels_of(beside) == labels_of(on_reader),
          str((labels_of(on_reader), labels_of(with_pro_rows), labels_of(beside))))
    edited = [dict(r) for r in ROWS]
    edited[1] = ef.with_facts(dict(edited[1], report_text_excerpt=edited[1]["report_text_excerpt"] + " zqedit"))
    elsewhere = [dict(r) for r in ROWS]
    elsewhere[4] = ef.with_facts(dict(elsewhere[4], report_text_excerpt="zqother zqedit zqwords here"))
    outside = [dict(r, severity="high") for r in ROWS]
    res = (labels_of(rfo.observations_for(PAGE, edited, base)),
           labels_of(rfo.observations_for(PAGE, elsewhere, base)), labels_of(rfo.observations_for(PAGE, outside, base)))
    check("U4 per-row staleness: an edit to a cited row's stored text drops that row only; an edit to an uncited row "
          "or to a field outside the fingerprint changes nothing",
          res[0] == [("symptom", "label_one", [ROWS[0]["id"], ROWS[2]["id"]])] and res[1] == labels_of(full)
          and res[2] == labels_of(full), res)
    per_field = {}
    # A literal list, not rfo.FP_FIELDS: a field dropped from the formula must still be tried here.
    for field in ("product_id", "update_version", "target_build", "id", "source_url", "source_type", "report_title",
                  "parent_title", "report_text_excerpt"):
        changed = [dict(r) for r in ROWS]
        changed[1] = ef.with_facts(dict(changed[1], **{field: f"zqchanged {field}"}))
        per_field[field] = labels_of(rfo.observations_for(PAGE, changed, base))
    check("U4b every fingerprinted field counts: a change to any one of them in a cited row drops that row only",
          all(v == [("symptom", "label_one", [ROWS[0]["id"], ROWS[2]["id"]])] for v in per_field.values()),
          per_field)
    same_text = [row(1), row(2, excerpt=ROWS[0]["report_text_excerpt"], title=ROWS[0]["report_title"])]
    same_url = [row(1), row(2, url=ROWS[0]["source_url"])]
    dd = [rfo.observations_for(PAGE, rs, found([obs(PAGE, "symptom", "label_one", rs)])) for rs in (same_text, same_url)]
    three = [row(1), row(2, url=ROWS[0]["source_url"]), row(3)]
    kept = rfo.observations_for(PAGE, three, found([obs(PAGE, "symptom", "label_one", three)]))
    check("U5 dedup: two rows with the same stored excerpt fact, or the same report link, are one report (k=1): no "
          "group; beside a third report the copy is dropped and the other two stand",
          dd == [[], []] and labels_of(kept) == [("symptom", "label_one", [three[0]["id"], three[2]["id"]])],
          str(([labels_of(x) for x in dd], labels_of(kept))))
    small = [row(1)]
    single = rfo.observations_for(rec(ver="3.0"), [row(1, ver="3.0")],
                                  found([obs(rec(ver="3.0"), "symptom", "label_one",
                                             [row(1, ver="3.0"), row(2, ver="3.0")])]))
    stale_pair = [ROWS[0], ef.with_facts(dict(ROWS[1], report_title="zqchanged title"))]
    pair = rfo.observations_for(PAGE, stale_pair, found([obs(PAGE, "symptom", "label_one", ROWS[:2])]))
    check("U6 the k >= 2 negative control: a page with one counted row, or a pair with one stale row, gains nothing",
          single == [] and pair == [] and small and rfo.MIN_ROWS == pd.EXPLAIN_MIN_ROWS == 2)
    tok_rows = [row(1, token=TOKEN), row(2, token=TOKEN.lower()), row(3), row(4, token=TOKEN + "X"),
                row(5, parent=f"zqparent {TOKEN}")]
    idx = found([obs(PAGE, "identifier", TOKEN, tok_rows)])
    got = rfo.observations_for(PAGE, tok_rows, idx)
    check("U7 an identifier is kept only in rows whose stored title or excerpt shows it verbatim as a whole token "
          "(any case): absent, part of a longer token, or only in another field, the row is dropped",
          labels_of(got) == [("identifier", TOKEN, [tok_rows[0]["id"], tok_rows[1]["id"]])], labels_of(got))
    id_rows = [row(1, token=TOKEN), row(2, token=TOKEN), row(3, token=TOKEN)]
    id_idx = found([obs(PAGE, "identifier", TOKEN, id_rows)])
    id_edit = [dict(r) for r in id_rows]
    id_edit[1] = ef.with_facts(dict(id_edit[1], report_text_excerpt=id_edit[1]["report_text_excerpt"] + " zqedit"))
    stale_id = labels_of(rfo.observations_for(PAGE, id_edit, id_idx))
    check("U7b per-row staleness holds for identifiers too: an edit to a cited row's stored text that keeps the "
          "identifier still drops that row",
          rfo.token_present(id_edit[1], TOKEN)
          and stale_id == [("identifier", TOKEN, [id_rows[0]["id"], id_rows[2]["id"]])], stale_id)
    build = [row(i, title=f"zqbuild {word(i, 0)} 26100.4061 and 15.010.20056") for i in (1, 2, 3)]
    ends = [row(i, title=f"{word(i, 0)} fails with ZQ01.", excerpt=f"{word(i, 1)} (ZQ02), {word(i, 2)} zq")
            for i in (4, 5)]
    frag = {t: rfo.observations_for(PAGE, build, found([obs(PAGE, "identifier", t, build)]))
            for t in ("4061", "26100", "010", "20056")}
    whole = [labels_of(rfo.observations_for(PAGE, rs, found([obs(PAGE, "identifier", t, rs)])))
             for t, rs in (("26100.4061", build), ("ZQ01", ends), ("ZQ02", ends))]
    check("U9 a fragment of a dotted, colon or hyphen token is not a whole token (a part of a build or version "
          "string names no error), while the whole token and one before a sentence-final period or a bracket match",
          all(v == [] for v in frag.values()) and all(len(w) == 1 and len(w[0][2]) in (2, 3) for w in whole),
          str((frag, whole)))
    rows8 = [row(1, token=TOKEN), row(2, token=TOKEN)] + [row(i) for i in range(3, 9)]
    idx = found([obs(PAGE, "symptom", "label_one", rows8[:2]), obs(PAGE, "symptom", "label_two", rows8[:5]),
                 obs(PAGE, "symptom", "label_three", rows8[:3]), obs(PAGE, "symptom", "label_four", rows8[:4]),
                 obs(PAGE, "identifier", TOKEN, rows8[:2])])
    order = [(o["label"], len(o["rows"])) for o in rfo.observations_for(PAGE, rows8, idx)]
    check("U8 the reader orders groups by most reports, then kind, then label",
          order == [("label_two", 5), ("label_four", 4), ("label_three", 3), (TOKEN, 2), ("label_one", 2)], order)


# --------------------------------------------------------------------------- [E]
def check_explanation() -> None:
    section("[E] the explanation lines")
    idx = found([obs(PAGE, "symptom", "label_one", ROWS[:3]), obs(PAGE, "identifier", TOKEN, [])
                 if False else obs(PAGE, "symptom", "label_two", ROWS[3:5])])
    pages = project([PAGE], GROUPS, idx)
    expl = pages[key(PAGE)]["explanation"]
    lines = obs_lines(expl)
    check("E1 the fixed templates, with the file's own phrase, k and the page's counted total",
          [ln["text"] for ln in lines] == ["3 of the 5 counted reports describe label one.",
                                           "2 of the 5 counted reports describe label two."]
          and pd.observation_text("identifier", 2, 4, TOKEN) == f"2 of the 4 counted reports name error {TOKEN}.",
          [ln["text"] for ln in lines])
    check("E2 links come only from the cited rows' own report links, in order (the file carries none)",
          [ln["text"] for ln in lines[0]["links"]] == ["1", "2", "3"]
          and [ln["url"] for ln in lines[0]["links"]] == [r["source_url"] for r in ROWS[:3]]
          and "url" not in rfo.ROW_KEYS and "url" not in rfo.ENTRY_KEYS)
    tok_obs = [{"kind": "identifier", "label": "ZQ01", "phrase": "ZQ01", "rows": ROWS[:2]},
               {"kind": "identifier", "label": "zq02", "phrase": "zq02", "rows": ROWS[:2]},
               {"kind": "identifier", "label": "ZQ03", "phrase": "ZQ03", "rows": ROWS[:2]}]
    code_lines = [{"code": "ZQ01", "rows": ROWS[:3], "nested": [{"code": "ZQ02", "rows": ROWS[:2]}]}]
    kept = [ln["cites"]["label"] for ln in pd.observation_lines(tok_obs, code_lines, 5)]
    check("E3 an identifier an install-code line already states (its own code or a nested one, any case) is stated "
          "once, by that line", kept == ["ZQ03"], kept)
    cased = [{"kind": "identifier", "label": label, "phrase": label, "rows": rs}
             for label, rs in (("ZQ04", ROWS[:3]), ("zq04", ROWS[3:5]), ("Zq04", ROWS[:2]))]
    once = [ln["cites"]["label"] for ln in pd.observation_lines(cased, [], 5)]
    check("E3b an identifier is stated once among the observation lines too: a case variant after it is left out",
          once == ["ZQ04"], once)
    many = [{"kind": "symptom", "label": f"label_{n}", "phrase": f"label {n}", "rows": ROWS[:2]}
            for n in ("one", "two", "three", "four")]
    capped = pd.observation_lines(many, [], 5)
    check("E4 at most three report-observation lines, in the reader's order",
          [ln["cites"]["label"] for ln in capped] == ["label_one", "label_two", "label_three"]
          and pd.EXPLAIN_MAX_OBSERVATIONS == 3)
    printed = {"verdict": "", "reasons": ["zq-reason"], "body": ""}
    reason = {"id": "zq-reason", "reason": "zq reviewed text", "evidence": [{"id": ROWS[0]["id"]}]}
    expl2 = pd.explanation(PAGE, printed=printed, reasons=[reason], counted_rows=ROWS,
                           observations=[{"kind": "symptom", "label": "label_one", "phrase": "label one",
                                          "rows": ROWS[:2]}])
    bases = [ln.get("basis") for ln in expl2["slots"][0]["lines"]]
    check("E5 the lines follow the reviewed-finding pointer (never between it and the code line it refers to)",
          bases == [pd.BASIS_REVIEWED_FINDING, pd.BASIS_REPORT_OBSERVATION], bases)
    without = project([PAGE], GROUPS, None)[key(PAGE)]
    check("E6 the page's limitation sentence says that the grouped reports are not established as one underlying "
          "problem, on every page with such a line (and the plain sentence without one)",
          pages[key(PAGE)]["limitation"] == eo.LIMITATION_CODES and eo.NOT_ONE_PROBLEM in eo.LIMITATION_CODES
          and without["limitation"] == eo.LIMITATION, str((pages[key(PAGE)]["limitation"], without["limitation"])))
    three = ROWS[:3]
    verdicts = {key(PAGE): {"verdict": "TEST FIRST", "scope": "zq scope", "body": "zq body", "reasons": ["zq-r"]}}
    limits = {}
    for n_cited in (3, 2):
        why = [{"id": "zq-r", "reason": "zq reviewed text", "evidence": [{"id": r["id"]} for r in three[:n_cited]]}]
        page = eo.project([PAGE], {vr.record_identity(PAGE): three}, verdicts, why,
                          {"schema_version": 1, "label_withheld_products": [], "assessments": []}, (),
                          observations=found([obs(PAGE, "symptom", "label_one", three)]))["pages"][key(PAGE)]
        limits[n_cited] = (page["limitation"], len(obs_lines(page["explanation"])))
    check("E6b the sentence is there also when a printed reviewed reason cites every counted report (and when it "
          "cites some of them)",
          all(lim.endswith(eo.NOT_ONE_PROBLEM) and n_lines == 1 for lim, n_lines in limits.values())
          and limits[3][0].startswith("The reason above cites every one of them.")
          and eo.limitation_sentence(3, 3, True) == "The reason above cites every one of them.", limits)
    who = [ln.get("basis") for s in expl["slots"][1:] for ln in s["lines"]]
    check("E7 the observations fill 'What breaks' only", pd.BASIS_REPORT_OBSERVATION not in who, who)
    leak_vocab = dict(VOCAB, label_one=" ".join(ROWS[0]["report_text_excerpt"].split()[:6]))
    leak = found([obs(PAGE, "symptom", "label_one", ROWS[:3])], leak_vocab) if not rfo.phrase_problems(
        leak_vocab["label_one"]) else None
    leaked = obs_lines(project([PAGE], GROUPS, leak)[key(PAGE)]["explanation"]) if leak else ["no index"]
    check("E8 a line that would reproduce a counted report's stored text is not printed (the page says less, the "
          "deploy is not blocked)", leaked == [], leaked)


# --------------------------------------------------------------------------- [G]
def check_guard() -> None:
    section("[G] the guard")
    idx = found([obs(PAGE, "symptom", "label_one", ROWS[:3]),
                 obs(PAGE, "identifier", TOKEN, [row(4, token=TOKEN), row(5, token=TOKEN)])])
    rows = ROWS[:3] + [row(4, token=TOKEN), row(5, token=TOKEN)]
    expl = project([PAGE], {vr.record_identity(PAGE): rows}, idx)[key(PAGE)]["explanation"]
    check("G1 a projected block with both kinds passes the guard (with the installed vocabulary)",
          len(obs_lines(expl)) == 2 and pd.explanation_problems(expl, rows, VOCAB) == [],
          pd.explanation_problems(expl, rows, VOCAB))

    def tamper(fn) -> list:
        e = copy.deepcopy(expl)
        fn(e)
        return pd.explanation_problems(e, rows, VOCAB)

    sym = lambda e: obs_lines(e)[0]  # noqa: E731
    ident = lambda e: obs_lines(e)[1]  # noqa: E731
    cases = {
        "count": lambda e: sym(e)["cites"].update(count=2),
        "total": lambda e: sym(e)["cites"].update(of=9),
        "text": lambda e: sym(e).update(text=sym(e)["text"].replace("describe", "show")),
        "phrase not the vocabulary's": lambda e: (sym(e)["cites"].update(phrase="label two"),
                                                  sym(e).update(text=pd.observation_text("symptom", 3, 5,
                                                                                         "label two"))),
        "uncounted row": lambda e: sym(e)["cites"]["rows"].__setitem__(0, "zq-not-counted"),
        "one row": lambda e: (sym(e)["cites"].update(rows=sym(e)["cites"]["rows"][:1], count=1),
                              sym(e).update(text=pd.observation_text("symptom", 1, 5, "label one"),
                                            links=sym(e)["links"][:1])),
        "links": lambda e: sym(e)["links"].reverse(),
        "identifier absent": lambda e: (ident(e)["cites"].update(rows=[rows[0]["id"], rows[1]["id"]]),
                                        ident(e).update(links=[{"url": rows[0]["source_url"], "text": "1"},
                                                               {"url": rows[1]["source_url"], "text": "2"}])),
        "kind": lambda e: sym(e)["cites"].update(kind="workflow"),
        "outside What breaks": lambda e: e["slots"][1]["lines"].__setitem__(
            0, e["slots"][0]["lines"].pop(e["slots"][0]["lines"].index(sym(e)))),
        "stated twice": lambda e: e["slots"][0]["lines"].append(copy.deepcopy(sym(e))),
        "forbidden phrase": lambda e: (sym(e)["cites"].update(phrase="label users"),
                                       sym(e).update(text=pd.observation_text("symptom", 3, 5, "label users"))),
    }
    got = {name: bool(tamper(fn)) for name, fn in cases.items()}
    check("G2 the guard recounts every line from its own citation: count, total, text, phrase, rows, links, "
          "identifier presence, kind, slot and repetition are each refused", all(got.values()), got)
    four = copy.deepcopy(expl)
    for label in ("label_two", "label_three"):
        extra = copy.deepcopy(obs_lines(four)[0])
        extra["cites"]["label"] = label
        extra["cites"]["phrase"] = VOCAB[label]
        extra["text"] = pd.observation_text("symptom", 3, 5, VOCAB[label])
        four["slots"][0]["lines"].append(extra)
    check("G3 more than three report-observation lines are refused",
          any("more than 3" in p for p in pd.explanation_problems(four, rows, VOCAB)),
          pd.explanation_problems(four, rows, VOCAB))
    copies = [row(1), row(2, excerpt=ROWS[0]["report_text_excerpt"], title=ROWS[0]["report_title"]), row(3)]
    fake = {"kind": "symptom", "label": "label_one", "phrase": "label one", "rows": copies[:2]}
    e2 = pd.explanation(PAGE, counted_rows=copies, observations=[fake])
    check("G4 cited rows that are not each a separate report are refused (k counts reports, not rows)",
          any("separate report" in p for p in pd.explanation_problems(e2, copies, VOCAB)),
          pd.explanation_problems(e2, copies, VOCAB))
    code_line = {"text": "x", "basis": pd.BASIS_INSTALL_CODE, "links": [], "cites": {"code": TOKEN, "rows": []}}
    e3 = copy.deepcopy(expl)
    e3["slots"][0]["lines"].insert(0, code_line)
    check("G5 an identifier an install-code line states is refused when an observation repeats it",
          any("repeating an install-code" in p for p in pd.explanation_problems(e3, rows, VOCAB)),
          pd.explanation_problems(e3, rows, VOCAB))
    e4 = copy.deepcopy(expl)
    variant = copy.deepcopy(obs_lines(e4)[1])
    variant["cites"]["label"] = variant["cites"]["phrase"] = TOKEN.lower()
    variant["text"] = pd.observation_text("identifier", variant["cites"]["count"], variant["cites"]["of"],
                                          TOKEN.lower())
    e4["slots"][0]["lines"].append(variant)
    check("G6 the same identifier in another letter case is refused as a report observation stated twice",
          "What breaks: a report observation stated twice" in pd.explanation_problems(e4, rows, VOCAB),
          pd.explanation_problems(e4, rows, VOCAB))


# --------------------------------------------------------------------------- [F]
def check_fallbacks(tmp: Path) -> None:
    section("[F] fallbacks and invariance")
    none = eo.render({"pages": project([PAGE], GROUPS, None)})
    absent = eo.render({"pages": eo.project([PAGE], GROUPS, {}, (), {"schema_version": 1,
                                                                     "label_withheld_products": [],
                                                                     "assessments": []}, ())["pages"]})
    empty = eo.render({"pages": project([PAGE], GROUPS, found([]))})
    broken = tmp / "broken.yml"
    broken.write_text("schema_version: 1\nobservations: [\n", encoding="utf-8")
    wrong = tmp / "wrong.yml"
    wrong.write_text(yaml.safe_dump(doc([obs(PAGE, "symptom", "label_one", ROWS[:3])], fingerprint_rule="x")),
                     encoding="utf-8")
    loads = [rfo.load(p) for p in (broken, wrong, tmp / "missing.yml")]
    invalid = eo.render({"pages": project([PAGE], GROUPS, loads[0]["index"])})
    check("F1 no argument, no file, an empty file, an unparsable file and a file with a bad header give byte-identical "
          "projections",
          none == absent == empty == invalid and [x["status"] for x in loads] == ["invalid", "invalid", "missing"]
          and all(x["index"] is None for x in loads))
    aux = tmp / "aux"
    (aux / "_data").mkdir(parents=True)
    (aux / "_data" / rfo.OUTPUT_NAME).write_text("observations: [\n", encoding="utf-8")
    check("F2 the deploy's reader of a tree's installed file gives None for a broken file and for none",
          rfo.installed(aux) is None and rfo.installed(tmp / "nowhere") is None)
    vp_src = (_SCRIPTS / "lib" / "verdict_projection.py").read_text(encoding="utf-8")
    rc_src = (_SCRIPTS / "lib" / "report_counts.py").read_text(encoding="utf-8")
    decide_src = inspect.getsource(pd.decide)
    check("F3 nothing on the verdict path reads the observations: decide, the verdict projection and the report "
          "counts never name them",
          "report_facts_output" not in vp_src and "report_facts_output" not in rc_src
          and "observation" not in decide_src and "observations" not in inspect.signature(pd.decide).parameters)
    rows = [row(1, token=TOKEN), row(2, token=TOKEN), row(3), row(4)]
    texts = [(r["report_title"], r["report_text_excerpt"]) for r in rows]
    permuted = [ef.with_facts(dict(r, report_title=texts[(i + 1) % 4][0], report_text_excerpt=texts[(i + 1) % 4][1]))
                for i, r in enumerate(rows)]

    def lines_for(rs):
        idx = found([obs(PAGE, "symptom", "label_one", rs[:3]), obs(PAGE, "identifier", TOKEN, rs[:2])])
        e = project([PAGE], {vr.record_identity(PAGE): rs}, idx)[key(PAGE)]["explanation"]
        return [(ln["cites"]["kind"], ln["text"], ln["cites"]["rows"]) for ln in obs_lines(e)]

    before, after = lines_for(rows), lines_for(permuted)
    check("F4 permuting the stored texts among the rows (fingerprints recomputed) changes no description line: the "
          "public side does not interpret text (only the verbatim identifier check reads it)",
          [x for x in before if x[0] == "symptom"] == [x for x in after if x[0] == "symptom"]
          and [x for x in before if x[0] == "identifier"] != [x for x in after if x[0] == "identifier"],
          str((before, after)))
    check("F5 the module is not one of the weighing's code modules (no stored weighing goes stale)",
          "report_facts_output.py" not in ao.CODE_MODULES)


# --------------------------------------------------------------------------- [I]
def _runs(wf: dict) -> list:
    out = []
    for job in wf["jobs"].values():
        for step in job.get("steps", []):
            out.append(step)
    return out


def check_lane(tmp: Path) -> None:
    section("[I] the import lane")
    check("I1 the shared writeback names the file as single-writer, and it is the reader's own path",
          rfo.OUTPUT_RELPATH in SINGLE_WRITER_PATHS
          and str(rfo.OUTPUT_PATH).replace("\\", "/").endswith(rfo.OUTPUT_RELPATH))
    flagged = sorted(r for r, _ in vpp.private_component_findings(
        ["lib/report_observations.py", "tests/test_report_observations.cpython-312.pyc",
         "_data/report_observations_output.yml", "lib/report_facts_output.py"]))
    check("I2 the publish gate refuses the private step's file names and not the public output or contract",
          flagged == ["lib/report_observations.py", "tests/test_report_observations.cpython-312.pyc"], flagged)
    wf = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)
    steps = _runs(wf)
    env = wf["jobs"]["import"]["env"]
    fetch = [s for s in steps if "fetch" in str(s.get("run", "")) and "OUTPUT_REPO" in str(s.get("run", ""))]
    obs_steps = [s for s in steps if "--observations" in str(s.get("run", ""))]
    wb = [s for s in steps if "automation_writeback.py" in str(s.get("run", ""))]
    fail = [s for s in steps if str(s.get("if", "")).replace(" ", "") == "steps.observations.outcome=='failure'"]
    res = {"env": env.get("OBSERVATIONS_FILE") == rfo.OUTPUT_NAME,
           "one anonymous fetch reads both": len(fetch) == 1
           and 'show "FETCH_HEAD:${OBSERVATIONS_FILE}"' in fetch[0]["run"]
           and 'cat-file -e "FETCH_HEAD:${OBSERVATIONS_FILE}"' in fetch[0]["run"],
           "checked in its own step that cannot stop the assessments": len(obs_steps) == 1
           and obs_steps[0].get("continue-on-error") is True and obs_steps[0].get("id") == "observations"
           and "set -euo pipefail" in obs_steps[0]["run"],
           "writeback names both paths exactly": len(wb) == 1 and "--allow auxsays/_data/report_observations_output.yml"
           in wb[0]["run"] and "--allow auxsays/_data/provisional_assessments.yml" in wb[0]["run"],
           "a refusal fails the run after the commit": len(fail) == 1 and steps.index(fail[0]) == len(steps) - 1}
    check("I3 the lane reads the second file in the same anonymous fetch, checks it in its own step, commits it with "
          "the same single-path writeback, and a refusal fails the run only after the assessments are committed",
          all(res.values()), res)
    recovery = re.findall(r"--recovery-site-path\s+'?([^\s'\\]+)", wb[0]["run"]) if len(wb) == 1 else []
    check("I6 the no-change deploy recovery covers a commit that changes only the observations file (every path the "
          "writeback may commit is a recovery path)",
          sorted(recovery) == sorted(["auxsays/_data/provisional_assessments.yml", rfo.OUTPUT_RELPATH])
          and "--deploy-recovery" in wb[0]["run"], recovery)
    import qa_patch_records as qa  # noqa: PLC0415
    broken = tmp / "installed_broken.yml"
    broken.write_text("schema_version: 1\nobservations: [\n", encoding="utf-8")
    saved = rfo.OUTPUT_PATH
    try:
        rfo.OUTPUT_PATH = broken
        errors, warnings = qa.scan_verdict_policy([])
    finally:
        rfo.OUTPUT_PATH = saved
    codes_w = [w.get("code") for w in warnings]
    codes_e = [e.get("code") for e in errors]
    check("I4 QA names a broken installed file as a warning, never an error (no page uses it)",
          "report_observations_invalid" in codes_w and "report_observations_invalid" not in codes_e,
          str((codes_w[:10], codes_e[:10])))
    reason = {"id": "zq-r", "reason": "fails with error 0x0000abcd and DW001"}
    res = (pd.reviewed_observation_warnings(reason, ["0x0000ABCD"]), pd.reviewed_observation_warnings(reason, ["ZQ9"]),
           pd.reviewed_observation_warnings({"id": "zq-n", "reason": "zq no identifier"}, ["ZQ9"]))
    check("I5 the QA cross-check warns when a printed reviewed reason names identifiers and an observation on its page "
          "names another (any case is the same identifier); a reason naming none is not compared",
          res[0] == [] and len(res[1]) == 1 and "ZQ9" in res[1][0] and res[2] == [], res)


def run() -> int:
    try:
        check_schema()
        with tempfile.TemporaryDirectory(prefix="aux-facts-") as td:
            check_canonical(Path(td))
            check_reader()
            check_explanation()
            check_guard()
            check_fallbacks(Path(td))
            check_lane(Path(td))
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("the suite ran to the end", False)
    print("\n" + "=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    for f in _ERRORS:
        print(f"  failed: {f}")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run())
