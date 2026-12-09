"""STORED REPORT OBSERVATIONS: the one reader of `_data/report_observations_output.yml`.

WHAT THE FILE IS. Groups of a page's counted reports that say the same thing: they describe the same kind of
failure, or they name the same error identifier. Which reports say what is decided OUTSIDE this repository by a
scheduled step that reads this public tree and publishes ONE file, groups only. This module never reads what a
report means. It checks only that a supplied group is admissible against the CURRENT tree:
  * the file's shape (`file_errors`, `entry_errors`): closed key sets, a closed set of kinds, bounded plain-text
    wording, 2 to MAX_ROWS cited rows per group, each cited row named by its (product_id, update_version, id)
    triple with a per-row fingerprint;
  * at read time (`observations_for`), each cited row separately: it must be counted on THIS page now, its
    fingerprint must equal `row_fingerprint` of the row as stored now (a row whose identity or stored text has
    changed since is dropped on its own), and for an identifier the identifier must appear verbatim, as a whole
    token, in the row's stored title or excerpt;
  * the rows left must stand as separate reports by the public definition (`separate_reports`: one report link,
    one stored excerpt fact, no copy) and number at least patch_decision.EXPLAIN_MIN_ROWS.
So a stale, missing or invalid file makes a page say LESS, never more: without the file every page is exactly as
before. The file never reaches a verdict, a count or any input of lib.patch_decision.decide: only the "What breaks"
slot of the explanation block reads it (patch_decision.explanation), through lib/evidence_overview.

THE WORDING travels in the file (`vocabulary`: label id -> noun phrase), so no list of categories lives here. A
phrase is printed inside a fixed template ("{k} of the {n} counted reports describe {phrase}." /
"... name error {token}."); `phrase_problems` refuses a phrase outside LABEL_RE, one that uses a word the
explanation contract forbids, a verdict word, or a phrase the evidence overview may not print.

ONE WRITER. Like the stored provisional assessments (lib/assessment_output): the scheduled step publishes the file
in the output-only repository; this repository's import lane reads it with no credential, checks it
(import_assessment_output.py --observations) and commits it through lib/automation_writeback.py, which stages it
only for a lane that names it exactly (SINGLE_WRITER_PATHS there). A stale row is never a refusal: the reader drops
it (an import refuses only a file whose shape is wrong).

Deliberately NOT one of assessment_output.CODE_MODULES: the weighing does not read it, and listing it there would
make every stored weighing stale.

Pure: standard library and PyYAML. No network, no clock.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import evidence_facts, patch_decision
from .source_segments import report_url_key

OUTPUT_NAME = "report_observations_output.yml"
OUTPUT_RELPATH = "auxsays/_data/" + OUTPUT_NAME
ROOT = Path(__file__).resolve().parents[2]
OUTPUT_PATH = ROOT / "_data" / OUTPUT_NAME
SCHEMA_VERSION = 1
FINGERPRINT_RULE = "report-row-inputs-1"
# A closed set. Adding a kind needs a schema_version bump (and its own template in patch_decision).
KINDS = ("identifier", "symptom")
HEADER_KEYS = ("schema_version", "rule_version", "fingerprint_rule", "generated_at", "source_commit", "vocabulary",
               "observations")
ENTRY_KEYS = ("page", "kind", "label", "rows")
ROW_KEYS = ("product_id", "update_version", "id", "fp")
# The row fields a fingerprint covers: the row's identity and its stored text, exactly as stored.
FP_FIELDS = ("product_id", "update_version", "target_build", "id", "source_url", "source_type", "report_title",
             "parent_title", "report_text_excerpt")
# The stored text an identifier must appear in, verbatim.
TOKEN_FIELDS = ("report_title", "report_text_excerpt")
MIN_ROWS = patch_decision.EXPLAIN_MIN_ROWS
MAX_ROWS = 50
MAX_OBSERVATIONS = 5000
MAX_VOCABULARY = 500
LABEL_RE = re.compile(r"^[a-z][a-z0-9 ,'()/.-]{2,59}$", re.ASCII)
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{2,40}$", re.ASCII)
LABEL_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$", re.ASCII)
VERDICT_WORDS_RE = re.compile(r"\b(?:safe|wait|avoid|test first|insufficient data|security update)\b", re.I)
# A vocabulary phrase is held to the verdict words AND their inflected forms (unsafe, safely, waiting, avoided,
# tested first, ...); an identifier (an error name the reports show) only to the words themselves.
VERDICT_STEMS_RE = re.compile(r"\b(?:\w*safe\w*|wait\w*|avoid\w*|test\w* first|insufficient\w* data|"
                              r"security updat\w*)\b", re.I)
_PHRASE_SPLIT_RE = re.compile(r"[^a-z0-9]+")
_FP_RE = re.compile(r"^sha256:[0-9a-f]{64}$", re.ASCII)
_RULE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}$", re.ASCII)
_STAMP_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", re.ASCII)
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$", re.ASCII)
_ID_RE = re.compile(r"^[^\x00-\x1f\x7f<>|]{1,200}$")
_PAGE_RE = re.compile(r"^[^\x00-\x1f\x7f<>|]{1,120}\|[^\x00-\x1f\x7f<>|]{1,120}\|[^\x00-\x1f\x7f<>|]{0,120}$")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


# ------------------------------------------------------------------------------------------- the fingerprint
def row_fingerprint(row: Mapping[str, Any]) -> str:
    """sha256 of the canonical JSON of the row's FP_FIELDS (as stored, None as "") plus the fingerprint rule. The
    step outside this repository computes the same value from the same tree."""
    doc = {k: str(row.get(k) if row.get(k) is not None else "") for k in FP_FIELDS}
    doc["fingerprint_rule"] = FINGERPRINT_RULE
    blob = json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def row_triple(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return _text(row.get("product_id")), _text(row.get("update_version")), _text(row.get("id"))


# -------------------------------------------------------------------------------------------- validation
def phrase_problems(phrase: Any) -> list[str]:
    """Why a vocabulary phrase may not be printed inside the fixed template ([] when it may)."""
    if not isinstance(phrase, str) or not LABEL_RE.match(phrase):
        return ["a phrase outside the allowed form"]
    if "  " in phrase:
        return ["a phrase outside the allowed form"]
    # Every word check also reads the phrase with each run of punctuation, hyphens or spaces as one space, so
    # 'test-first' or 'at  least' is read as the words it shows on the page.
    norm = " ".join(_PHRASE_SPLIT_RE.split(phrase.lower())).strip()
    problems = []
    if any(patch_decision.EXPLAIN_FORBIDDEN_RE.search(p) for p in (phrase, norm)):
        problems.append("a phrase with a word the explanation may not use")
    if any(VERDICT_STEMS_RE.search(p) for p in (phrase, norm)):
        problems.append("a phrase with a verdict word")
    from . import evidence_overview  # noqa: PLC0415 - it imports this module
    if any(word in p for p in (phrase, norm) for word in evidence_overview.FORBIDDEN_WORDING):
        problems.append("a phrase the evidence overview may not print")
    return problems


def token_problems(token: Any) -> list[str]:
    if not isinstance(token, str) or not TOKEN_RE.match(token):
        return ["an identifier outside the allowed form"]
    if patch_decision.EXPLAIN_FORBIDDEN_RE.search(token) or VERDICT_WORDS_RE.search(token):
        return ["an identifier with a word the explanation may not use"]
    return []


def entry_errors(entry: Any, vocabulary: Mapping[str, Any] | None = None) -> list[str]:
    """Why one observation may not be used ([] when it may). `vocabulary`: the file's; a symptom's label must be
    one of its keys (None: the label's form only)."""
    if not isinstance(entry, Mapping):
        return ["observation is not a mapping"]
    if set(entry) != set(ENTRY_KEYS):
        return [f"keys {sorted(map(str, entry))} are not {sorted(ENTRY_KEYS)}"]
    errors = []
    page = entry["page"]
    if not isinstance(page, str) or not _PAGE_RE.match(page) or page != page.strip():
        errors.append("page is not product|version|build")
    kind, label = entry["kind"], entry["label"]
    if kind not in KINDS:
        errors.append(f"kind {kind!r} is not one of {list(KINDS)}")
    elif kind == "identifier":
        errors += token_problems(label)
    elif not isinstance(label, str) or not LABEL_ID_RE.match(label):
        errors.append("label is not a vocabulary id")
    elif vocabulary is not None and label not in vocabulary:
        errors.append("label is not in the vocabulary")
    rows = entry["rows"]
    if not isinstance(rows, list) or not MIN_ROWS <= len(rows) <= MAX_ROWS:
        errors.append(f"rows is not a list of {MIN_ROWS} to {MAX_ROWS} cited rows")
        return errors
    triples = []
    product, version = (page.split("|")[:2] if isinstance(page, str) and page.count("|") == 2 else ("", ""))
    for row in rows:
        if not isinstance(row, Mapping) or set(row) != set(ROW_KEYS):
            errors.append(f"a cited row whose keys are not {sorted(ROW_KEYS)}")
            break
        if not all(isinstance(row[k], str) and _ID_RE.match(row[k]) and row[k] == row[k].strip()
                   for k in ("product_id", "update_version", "id")):
            errors.append("a cited row whose identity is not plain text")
            break
        if (row["product_id"], row["update_version"]) != (product, version):
            errors.append("a cited row of another page")
            break
        if not isinstance(row["fp"], str) or not _FP_RE.match(row["fp"]):
            errors.append("a cited row whose fp is not sha256:<64 hex>")
            break
        triples.append((row["product_id"], row["update_version"], row["id"]))
    if len(triples) == len(rows) and len(set(triples)) != len(triples):
        errors.append("a row cited twice")
    return errors


def file_errors(doc: Any) -> list[str]:
    """Why the file may not be read at all ([] when its header and vocabulary are sound; observations are checked
    one by one)."""
    if not isinstance(doc, Mapping):
        return ["the file is not a mapping"]
    if doc.get("schema_version") != SCHEMA_VERSION:
        return [f"schema_version {doc.get('schema_version')!r} is not {SCHEMA_VERSION}"]
    errors = []
    if set(doc) != set(HEADER_KEYS):
        return [f"top-level keys {sorted(map(str, doc))} are not {sorted(HEADER_KEYS)}"]
    if doc.get("fingerprint_rule") != FINGERPRINT_RULE:
        errors.append(f"fingerprint_rule {doc.get('fingerprint_rule')!r} is not {FINGERPRINT_RULE}")
    if not isinstance(doc.get("rule_version"), str) or not _RULE_RE.match(doc.get("rule_version") or ""):
        errors.append("rule_version is not a rule name")
    if not isinstance(doc.get("generated_at"), str) or not _STAMP_RE.match(doc.get("generated_at") or ""):
        errors.append("generated_at is not a UTC timestamp")
    if not isinstance(doc.get("source_commit"), str) or not _COMMIT_RE.match(doc.get("source_commit") or ""):
        errors.append("source_commit is not a commit id")
    vocabulary = doc.get("vocabulary")
    if not isinstance(vocabulary, Mapping) or len(vocabulary) > MAX_VOCABULARY:
        errors.append(f"vocabulary is not a mapping of at most {MAX_VOCABULARY} entries")
    else:
        for key, phrase in vocabulary.items():
            if not isinstance(key, str) or not LABEL_ID_RE.match(key) or phrase_problems(phrase):
                errors.append("vocabulary carries an id or a phrase this file may not hold")
                break
        if len({str(p) for p in vocabulary.values()}) != len(vocabulary):
            errors.append("vocabulary gives two ids one phrase")
    observations = doc.get("observations")
    if not isinstance(observations, list) or len(observations) > MAX_OBSERVATIONS:
        errors.append(f"observations is not a list of at most {MAX_OBSERVATIONS}")
    return errors


def observation_key(entry: Mapping[str, Any]) -> tuple[str, str, str]:
    """The canonical sort key (render): page, kind and label as written."""
    return str(entry.get("page")), str(entry.get("kind")), str(entry.get("label"))


def observation_identity(entry: Mapping[str, Any]) -> tuple[str, str, str]:
    """Which observation an entry is, for 'listed twice': an identifier's label in any case is the same identifier
    (token_present ignores case), so it is compared lowered."""
    page, kind, label = observation_key(entry)
    return page, kind, (label.lower() if kind == "identifier" else label)


def all_errors(doc: Any) -> list[str]:
    """Every reason the whole document may not be installed: file_errors, then any observation that fails
    entry_errors, then an observation listed twice (the import refuses the file on any of them)."""
    errors = file_errors(doc)
    if errors:
        return errors
    seen: set[tuple[str, str, str]] = set()
    for entry in doc["observations"]:
        problems = entry_errors(entry, doc["vocabulary"])
        if problems:
            return [f"an observation fails its checks: {problems[0]}"]
        key = observation_identity(entry)
        if key in seen:
            return ["an observation listed twice"]
        seen.add(key)
    return []


# ------------------------------------------------------------------------------------------------ reading
def index(doc: Any) -> dict[str, Any] | None:
    """The usable part of a parsed file: {'vocabulary', 'pages': {page key: [observation]}, 'bad': {key: problems}},
    or None when the file may not be read at all. An observation that fails its checks, or is listed twice, is
    dropped on its own (named in 'bad'); the rest stay usable."""
    if file_errors(doc):
        return None
    vocabulary = {str(k): str(v) for k, v in doc["vocabulary"].items()}
    pages: dict[str, list[dict[str, Any]]] = {}
    seen: dict[tuple[str, str, str], int] = {}
    bad: dict[str, list[str]] = {}
    for entry in doc["observations"]:
        problems = entry_errors(entry, vocabulary)
        key = observation_identity(entry) if isinstance(entry, Mapping) else ("", "", "")
        if not problems and key in seen:
            problems = ["an observation listed twice"]
        seen[key] = seen.get(key, 0) + 1
        if problems:
            bad["|".join(key)] = problems
            continue
        pages.setdefault(entry["page"], []).append(dict(entry))
    for page, entries in pages.items():
        pages[page] = [e for e in entries if seen[observation_identity(e)] == 1]
    return {"vocabulary": vocabulary, "pages": {p: e for p, e in pages.items() if e}, "bad": bad,
            "rule_version": str(doc["rule_version"])}


def load(path: Path | str | None = None) -> dict[str, Any]:
    """{'status': missing|invalid|ok, 'problem': str, 'index': index or None}. Never raises: ANY read or parse
    failure is an invalid file, which no page uses."""
    path = Path(path) if path is not None else OUTPUT_PATH
    if not path.is_file():
        return {"status": "missing", "problem": "", "index": None}
    import yaml  # noqa: PLC0415
    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)
    except Exception as exc:  # noqa: BLE001 - any parser failure (or a too-deep document) is invalid, never a crash
        return {"status": "invalid", "problem": f"the file does not parse ({type(exc).__name__})", "index": None}
    try:
        found = index(doc)
    except Exception as exc:  # noqa: BLE001 - a shape the contract did not foresee is invalid, never a crash
        return {"status": "invalid", "problem": f"the file cannot be read ({type(exc).__name__})", "index": None}
    if found is None:
        return {"status": "invalid", "problem": "; ".join(file_errors(doc)[:3]), "index": None}
    return {"status": "ok", "problem": "", "index": found}


def installed(aux_root: Path | str | None = None) -> dict[str, Any] | None:
    """The usable index of the file installed in a site tree (`<aux_root>/_data/<OUTPUT_NAME>`), or None when there
    is none or it may not be read."""
    path = (Path(aux_root) / "_data" / OUTPUT_NAME) if aux_root is not None else OUTPUT_PATH
    return load(path)["index"]


def token_present(row: Mapping[str, Any], token: str) -> bool:
    """Whether `token` appears verbatim, ignoring case, as a whole token in the row's stored title or excerpt. A
    token may hold '.', ':' and '-' (TOKEN_RE), so those join a token when a token character sits beyond them: a
    fragment of '26100.4061' or 'ZQ-0001' is not a whole token, while a sentence-final period still ends one."""
    pattern = re.compile(r"(?<![A-Za-z0-9_])(?<![A-Za-z0-9_][.:-])" + re.escape(token)
                         + r"(?![A-Za-z0-9_])(?![.:-][A-Za-z0-9_])", re.I)
    return any(pattern.search(str(row.get(f) or "")) for f in TOKEN_FIELDS)


def separate_reports(rows: Iterable[Mapping[str, Any]], product_id: str) -> list[dict[str, Any]]:
    """The rows as separate reports, or [] when that cannot be shown (fails closed). In id order, a row is dropped
    beside a kept row with the same report link or the same stored excerpt fact, or that the public copy detector
    (patch_decision.same_report_copy) finds to be a copy; the kept rows must then each stand as a separate report
    by patch_decision.independent_reports, with no row whose excerpt fact cannot be read."""
    kept: list[dict[str, Any]] = []
    urls: set[str] = set()
    keys: set[str] = set()
    for row in sorted((dict(r) for r in rows if isinstance(r, Mapping)), key=lambda r: _text(r.get("id"))):
        url = report_url_key(str(row.get("source_url") or ""))
        try:
            key = evidence_facts.duplicate_group_key(row)
        except evidence_facts.FactUnavailable:
            return []
        if (url and url in urls) or (key is not None and key in keys):
            continue
        if any(patch_decision.same_report_copy(k, row, product_id) for k in kept):
            continue
        kept.append(row)
        urls.add(url)
        if key is not None:
            keys.add(key)
    separate, unavailable = patch_decision.independent_reports(kept)
    if unavailable or separate != len(kept):
        return []
    return kept


def observations_for(record: Mapping[str, Any] | None, counted_rows: Any,
                     found: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """THE reader: the page's admissible observations, [{kind, label, phrase, rows}], most reports first (then kind,
    then label). `found` is an `index` (None: no file, no observation). A cited row is kept only when it is counted
    on this page now (by its triple), its fingerprint matches the row as stored now, and, for an identifier, the
    identifier appears verbatim in the row's stored title or excerpt; an observation is kept only when at least
    MIN_ROWS of its kept rows stand as separate reports. `rows` are the page's own counted row mappings."""
    if not found:
        return []
    from . import verdict_reasons  # noqa: PLC0415
    rec = record or {}
    key = "|".join(verdict_reasons.record_identity(rec))
    entries = (found.get("pages") or {}).get(key) or []
    if not entries:
        return []
    counted = {row_triple(r): r for r in counted_rows or () if isinstance(r, Mapping)}
    vocabulary = found.get("vocabulary") or {}
    pid = _text(rec.get("product_id"))
    out = []
    for entry in entries:
        kind, label = entry["kind"], entry["label"]
        phrase = label if kind == "identifier" else vocabulary.get(label, "")
        if not phrase:
            continue
        kept = []
        for cite in entry["rows"]:
            row = counted.get((cite["product_id"], cite["update_version"], cite["id"]))
            if row is None or row_fingerprint(row) != cite["fp"]:
                continue
            if kind == "identifier" and not token_present(row, label):
                continue
            kept.append(row)
        separate = separate_reports(kept, pid)
        if len(separate) >= MIN_ROWS:
            out.append({"kind": kind, "label": label, "phrase": phrase, "rows": separate})
    out.sort(key=lambda o: (-len(o["rows"]), o["kind"], o["label"]))
    return out


# ------------------------------------------------------------------------------------------------ writing
def render(observations: Iterable[Mapping[str, Any]], *, vocabulary: Mapping[str, str], rule_version: str,
           generated_at: str, source_commit: str) -> str:
    """The file text: one stable layout. Observations sorted by page, kind and label; each one's rows by their
    triple; the vocabulary by id."""
    import yaml  # noqa: PLC0415
    obs = []
    for entry in sorted((dict(e) for e in observations), key=lambda e: observation_key(e)):
        rows = sorted(({k: r[k] for k in ROW_KEYS} for r in entry["rows"]),
                      key=lambda r: (r["product_id"], r["update_version"], r["id"]))
        obs.append({"page": entry["page"], "kind": entry["kind"], "label": entry["label"], "rows": rows})
    doc = {"schema_version": SCHEMA_VERSION, "rule_version": rule_version, "fingerprint_rule": FINGERPRINT_RULE,
           "generated_at": generated_at, "source_commit": source_commit,
           "vocabulary": {k: vocabulary[k] for k in sorted(vocabulary)}, "observations": obs}
    head = ("# GENERATED by the scheduled report-observation step (lib/report_facts_output.py documents it).\n"
            "# Its ONE writer pushes this file through lib/automation_writeback.py; never edited by hand, never\n"
            "# written by a public lane. A cited row is used only while it is counted and its fingerprint matches.\n")
    return head + yaml.safe_dump(doc, sort_keys=False, allow_unicode=False, width=100000)
