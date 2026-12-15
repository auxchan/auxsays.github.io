#!/usr/bin/env python3
"""Readable copies of locked code are found, and reported as WHERE only.

A synthetic module (below; nothing like it exists in production) is sealed with a throwaway key and
read back through the lock-box loader, and lib/lockbox_disclosure.py builds its fingerprints in
memory. Then:

  D1  the fingerprints come from the decrypted source, never leave the process (no pickling, a repr
      of counts only) and are labelled by ordinals, never by content;
  D2  each planted copy is caught, and by the detector meant for it: a black-style reformat and
      identifier renames (token k-grams), a comment strip, a ten-line excerpt (three-line shingles),
      the constants moved into YAML (constants), and the module or an excerpt in base64 or hex
      (decoded and scanned again); a constant-free excerpt behind each per-line prefix a log (with
      or without terminal colours), a patch, a numbered listing, a search result, a logging
      prefix or a quote adds;
  D3  the whole real public repository, scanned against the same fingerprints, gives no hit;
  D4  data files skip their provenance fields (titles, excerpts, URLs) and only those; a fixed label
      the module writes into records is not a hit;
  D5  what was public when the module was locked is not a disclosure; a change counts only the
      lines it adds; only the bundle is never read; a shadow module's own file is left out only for
      that module's own fingerprints, even for a copy only shingles find; UTF-16/32 text is decoded,
      a binary file read through its printable runs, and a file mixing encodings read in both; a
      prefixed copy already public at lock time is in the baseline;
  D6  the blocking switch is an explicit trust-file setting; absent, everything is report-only;
  D7  merge path: the validator's `disclosure` step over base...head (plaintext brought back or kept
      at a locked module's own path, a new release's new code, a baseline read on main's own line, a
      new shadow module copying a locked one, a UTF-16 copy, a file that cannot be read), and the
      merge gate's requirement that the validator's disclosure job succeeded;
  D8  detection: the dispatch-only scan of main's tree, main's commits (shadow-era commits pass, a
      plaintext brought back fails), open pull requests (fetched without credentials) and every
      attempt's run logs (GitHub's format: a timestamp on every line) and artifacts; a skipped job
      has no log to miss; a log or member over the size limit is read in parts; whatever cannot be
      read (a tree file, the run listing, a pull request's head) is an error, never a pass;
  D9  in the collection runner (the real main(), --write, in a scratch repository): report-only
      warns and counts; blocking holds the product back with its records byte-identical, a
      not-collected row and a red final gate; lines already public in the checked-out commit are
      not reported again; a product's health rows and printed payload are read too; with nothing
      locked nothing is imported;
  D10 no output anywhere carries matched text, a content hash, a fingerprint id or a per-file count.

Offline apart from a local git; needs the lock-box pins (cryptography with HPKE).
"""
from __future__ import annotations

import ast
import base64
import contextlib
import importlib.util
import io
import json
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
import traceback
import warnings
import zipfile
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "auxsays" / "scripts"
TESTS = SCRIPTS / "tests"
for p in (SCRIPTS, TESTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

# This suite reads a sealed module without its key on purpose (the scan must then fail, never pass on
# nothing); those errors are its subject, not a locked module failing to load, so they must not reach
# the CI runner's sidecar for this suite.
for _name in ("AUXSAYS_LOCKBOX_CI_SENTINEL", "AUXSAYS_LOCKBOX_SIDECAR", "AUXSAYS_LOCKBOX_KEY",
              "AUXSAYS_LOCKBOX_KEY_NEXT", "AUXSAYS_LOCKBOX_PLAINTEXT_DIR", "AUXSAYS_LOCKBOX_SHADOW_FORCE"):
    os.environ.pop(_name, None)

from lib import lockbox as lb  # noqa: E402
from lib import lockbox_disclosure as D  # noqa: E402

THIS = "auxsays/scripts/tests/test_lockbox_disclosure_scan.py"  # holds the synthetic source by design
SYN_PATH = "lib/zq_ledger.py"
SYN_NAME = "lib.zq_ledger"
COMMIT = "c" * 40
# Anything shaped like a fingerprint id, or a "(+N more)" list: never in any public output.
ID_TOKEN_RE = r"(?:shingle|kgram|constant|encoded)-\d|\(\+\d+ more\)"
WHERE_RE = r"[^@]+?(?: @ [0-9a-f]{12})?"  # a path or run, optionally a shortened commit; nothing after it
LOG_STAMP = "2026-12-10T10:00:{s:02d}.{f:07d}Z "  # GitHub's per-line job-log timestamp

# The synthetic locked module. Its constants, lines and structure are what the detectors look for.
SOURCE = '''"""Synthetic module for the disclosure-scan suite: it reconciles a made-up warehouse ledger.
Nothing here exists in production."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Bin codes look like ZQ-0042/7, a pallet tag like PLT:zq:000123.
_ZQ_BIN_RE = re.compile(r"\\bZQ-(\\d{4})/(\\d{1,2})\\b")
_ZQ_PALLET_RE = re.compile(r"\\bPLT:zq:(\\d{6})(?::(?P<lot>[a-z]{3}))?\\b", re.I)
_ZQ_VOID_RE = re.compile(r"\\b(?:voided|written off|struck) (?:at|during) zq (?:count|audit)\\b", re.I)
_ZQ_WEIGHTS = {"bin": 2, "pallet": 3, "void": -5}
_ZQ_LABEL_MATCHED = "zq_ledger_reconciled_cleanly"
_ZQ_LABEL_DRIFTED = "zq_ledger_drift_needs_recount"


@dataclass(frozen=True)
class LedgerLine:
    label: str
    score: int
    pallet: str | None


def _zq_counts(text: str) -> dict[str, int]:
    """Count each marker once per line, so a repeated paste cannot inflate the score."""
    counts = {"bin": 0, "pallet": 0, "void": 0}
    for line in text.splitlines():
        if _ZQ_BIN_RE.search(line):
            counts["bin"] += 1
        if _ZQ_PALLET_RE.search(line):
            counts["pallet"] += 1
        if _ZQ_VOID_RE.search(line):
            counts["void"] += 1
    return counts


def zq_score(text: str) -> int:
    counts = _zq_counts(text)
    total = sum(_ZQ_WEIGHTS[kind] * min(n, 3) for kind, n in counts.items())
    return max(-10, min(15, total))


def zq_pallet(text: str) -> str | None:
    match = _ZQ_PALLET_RE.search(text)
    return match.group(1) if match else None


def reconcile_zq_line(header: str, body: str) -> LedgerLine:
    """Header and body are scored together; a void marker anywhere means a recount."""
    joined = f"{header}\\n{body}"
    score = zq_score(joined)
    pallet = zq_pallet(joined)
    if score >= 4 and not _ZQ_VOID_RE.search(joined):
        label = _ZQ_LABEL_MATCHED
    else:
        label = _ZQ_LABEL_DRIFTED
    return LedgerLine(label=label, score=score, pallet=pallet)


def zq_summary(lines: list[LedgerLine]) -> dict[str, int]:
    clean = sum(1 for ln in lines if ln.label == _ZQ_LABEL_MATCHED)
    tagged = sum(1 for ln in lines if ln.pallet)
    return {"lines": len(lines), "clean": clean, "recount": len(lines) - clean, "pallets": tagged}
'''

# What a later release of the synthetic module adds: new code main's version does not have.
RELEASE_EXTRA = '''

_ZQ_RETURN_RE = re.compile(r"\\breturned to zq dock (?:north|south) bay \\d{2}\\b", re.I)


def zq_returns(lines: list[str]) -> list[str]:
    """Dock-return lines, newest first, each listed once however often it was pasted."""
    seen: set[str] = set()
    out: list[str] = []
    for line in reversed(lines):
        if _ZQ_RETURN_RE.search(line) and line not in seen:
            seen.add(line)
            out.append(line)
    return out
'''

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
PRINTED: list[str] = []  # everything the code under test printed, for D10


def check(label: str, condition: bool, detail: str = "") -> None:
    """``detail`` carries counts, ids and paths only: never text a scan matched."""
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail[:600]}]" if detail else ""))


def section(title: str) -> None:
    print("=" * 92)
    print(title)
    print("=" * 92)


def load(alias: str, path: Path):
    spec = importlib.util.spec_from_file_location(alias, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


def captured(fn, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fn(*args, **kwargs)
    PRINTED.append(out.getvalue())
    return rc, out.getvalue()


def run_step(script: str, env: dict, cwd: Path) -> subprocess.CompletedProcess:
    """Run a workflow step's script as the runner does (bash -e), with ``env`` added."""
    exe = shutil.which("bash")
    if exe is None:
        raise RuntimeError("bash is required to execute the workflow's step scripts")
    path = cwd / "fetch_step.sh"
    path.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run([exe, "-e", path.name], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, **env}, cwd=str(cwd), timeout=120)


def detectors(found: Counter) -> set[str]:
    return {"encoded" if f.startswith("encoded-") else f.split("-")[0] for f in found}


def hit_paths(out: str) -> list[str]:
    """The paths the validator's disclosure step named, sorted."""
    return sorted(m.group(1) for m in re.finditer(r"readable locked code in (\S+) @ [0-9a-f]{12}$", out, re.M))


def unreadable_paths(out: str) -> list[str]:
    """The paths a scan reported as unreadable, sorted."""
    return sorted(m.group(1) for m in re.finditer(r"could not be read, so it was not checked: (.+?)(?: @ [0-9a-f]{12})?$",
                                                  out, re.M))


def stamped(lines: list[str]) -> str:
    """Lines as a GitHub job log carries them: a timestamp on every one."""
    return "\n".join(LOG_STAMP.format(s=i % 60, f=i) + ln for i, ln in enumerate(lines)) + "\n"


def constant_free(src: str) -> list[str]:
    """The module's three functions that hold no fingerprinted constant (eleven code lines): found by
    shingles and k-grams only, so a per-line prefix that breaks those leaves nothing to find."""
    lines = src.splitlines()
    out = []
    for n in ast.parse(src).body:
        if isinstance(n, ast.FunctionDef) and n.name in ("zq_score", "zq_pallet", "zq_summary"):
            out += lines[n.lineno - 1:n.end_lineno]
    return out


# ------------------------------------------------------------------------------------ transforms
def strip_comments(src: str) -> str:
    cut = {}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            cut[tok.start[0]] = tok.start[1]
    out = []
    for i, line in enumerate(src.splitlines(), 1):
        if i in cut:
            line = line[:cut[i]].rstrip()
            if not line:
                continue
        out.append(line)
    return "\n".join(out) + "\n"


def black_style(src: str) -> str:
    """Re-printed from the syntax tree (quotes, spacing and comments all change), long calls exploded
    one argument per line, as a formatter would."""
    lines = []
    for line in ast.unparse(ast.parse(src)).splitlines():
        m = re.match(r"^(\s*)(.*?\()(.*)(\)[^()]*)$", line)
        if m and len(line) > 60 and ", " in m.group(3):
            lines.append(m.group(1) + m.group(2))
            lines += [m.group(1) + "    " + part + "," for part in m.group(3).split(", ")]
            lines.append(m.group(1) + m.group(4))
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def renamed(src: str) -> str:
    """Every name the module defines (functions, classes, arguments, variables) renamed."""
    names = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            names.add(n.target.id)
    out = src
    for i, name in enumerate(sorted(names, key=len, reverse=True)):
        out = re.sub(rf"\b{re.escape(name)}\b", f"v{i}", out)
    return out


def constants_of(src: str) -> list[str]:
    return [n.value for n in ast.walk(ast.parse(src))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) >= 16]


def excerpt(src: str) -> str:
    return "\n".join(src.splitlines()[22:32])


# ------------------------------------------------------------------------------------- bundles
class Keys:
    def __init__(self) -> None:
        self.priv, self.pub = lb.keygen_decrypt()
        self.sign_priv, self.sign_pub = lb.keygen_sign()
        self.key = base64.b64encode(self.priv).decode()


def seal(scripts: Path, keys: Keys, source: str = SOURCE, blocking: bool = False) -> None:
    """A signed bundle of the synthetic module and a trust file naming it, in ``scripts``."""
    data = scripts / "lockbox_data"
    if data.exists():
        shutil.rmtree(data)
    lb.build_release({SYN_PATH: source.encode()}, keys.pub, keys.sign_priv, 1, COMMIT, data)
    write_trust(scripts, keys, blocking)


def write_trust(scripts: Path, keys: Keys, blocking: bool = False, locked=(SYN_NAME,)) -> None:
    trust = {"verify_keys": {lb.key_id(keys.sign_pub): base64.b64encode(keys.sign_pub).decode()},
             "release_floor": 1, "formats": [lb.FORMAT_VERSION], "locked_modules": list(locked),
             "shadow_modules": []}
    if blocking:
        trust["disclosure_blocking"] = [SYN_NAME]
    (scripts / "lib").mkdir(parents=True, exist_ok=True)
    (scripts / "lib" / "lockbox_trust.json").write_text(json.dumps(trust), encoding="utf-8")


def finder_for(scripts: Path, key: str | None):
    if key:
        os.environ[lb.KEY_ENV] = key
    return lb.LockboxFinder(scripts, trust_file=scripts / "lib" / "lockbox_trust.json")


def git(root: Path, *args: str, dated: str | None = None) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    if dated:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = dated
    out = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "user.name=test",
                          "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                          "-c", "safe.directory=*", "-C", str(root), *args],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300)
    if out.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed")
    return out.stdout


def commit_all(root: Path, message: str) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, "--allow-empty")
    return git(root, "rev-parse", "HEAD").strip()


# ----------------------------------------------------------------------------- the real repository
def repo_texts() -> list[tuple[str, str]]:
    """(path, text) of every tracked, readable file of this checkout, this suite excepted."""
    out = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "ls-files", "-z"],
                         capture_output=True, check=True).stdout.decode("utf-8", "replace")
    texts = []
    for rel in filter(None, out.split("\0")):
        path = ROOT / rel
        if rel == THIS or not path.is_file():
            continue
        text = D.text_of(path.read_bytes())
        if text is not None:
            texts.append((rel, text))
    return texts


def scan_all(fp, texts) -> list[str]:
    """``path: number of fingerprints`` for every text with a hit (a test detail, never printed by the
    code under test)."""
    return [f"{p}: {len(found)}" for p, t in texts if not fp.excluded(p) and (found := fp.scan(p, t))]


# --------------------------------------------------------------------------------- the suite
def run_suite() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="auxsays-disclosure-"))
    keys = Keys()
    saved_env = {k: os.environ.pop(k, None) for k in lb.KEY_ENVS}
    try:
        return _run(tmp, keys)
    finally:
        for k, v in saved_env.items():
            if v is not None:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
        shutil.rmtree(tmp, ignore_errors=True)


def _run(tmp: Path, keys: Keys) -> int:
    section("D1  fingerprints come from the decrypted module and never leave the process")
    scripts = tmp / "sealed" / "auxsays" / "scripts"
    seal(scripts, keys)
    modules, unreadable = D.finder_modules(finder_for(scripts, keys.key), scripts)
    check("D1.1 the sealed module is read back through the loader, with the key",
          [m[:2] for m in modules] == [(SYN_NAME, SYN_PATH)] and modules[0][2] == SOURCE and not unreadable,
          str([m[:2] for m in modules]) + str(unreadable))
    nokey_modules, nokey_unreadable = D.finder_modules(finder_for(scripts, None), scripts)
    check("D1.2 without the key nothing is fingerprinted and the module is named unreadable",
          nokey_modules == [] and nokey_unreadable == [SYN_NAME], str(nokey_unreadable))
    fp = D.Fingerprints(modules)
    counts = {"shingle": len(fp._shingles), "kgram": len(fp._kgram_module), "constant": len(fp._constants)}
    check("D1.3 every detector has fingerprints of the module", all(counts.values()), str(counts))
    check("D1.4 the repr says only how many there are",
          repr(fp) == f"<Fingerprints of 1 module(s): {len(fp)} fingerprint(s)>", repr(fp))
    try:
        pickle.dumps(fp)
        pickled = True
    except TypeError:
        pickled = False
    check("D1.5 the fingerprints refuse to be pickled", not pickled)
    ids = {"shingle": sorted((f for v in fp._shingles.values() for f in v), key=lambda f: int(f.rsplit("-", 1)[1])),
           "constant": [f for f, _c in fp._constants]}
    check("D1.6 ids are a detector name and two ordinals, numbered 1..n, never derived from content",
          all(v == [f"{k}-1-{i}" for i in range(1, len(v) + 1)] for k, v in ids.items())
          and all(re.fullmatch(r"kgram-1-\d+", f) for f in fp._kgram_module), str({k: len(v) for k, v in ids.items()}))
    syntax_filters = [(f[0], f[3].pattern if f[3] is not None else None) for f in warnings.filters
                      if f[2] is SyntaxWarning]
    with warnings.catch_warnings(record=True) as seen:
        compile("zq = '\\d'\n", "zq_real_file.py", "exec", dont_inherit=True)
        ast.parse("zq = '\\d'\n")
    check("D1.7 a process holding locked code hides syntax warnings only from text parsed without a file name "
          "and from the loader's own compile; a real file's syntax warning still shows",
          ("ignore", r"<unknown>\Z") in syntax_filters and ("ignore", "<lockbox:") in syntax_filters
          and all(m is not None for a, m in syntax_filters if a == "ignore")
          and [w.filename for w in seen if w.category is SyntaxWarning] == ["zq_real_file.py"],
          f"{syntax_filters} {[w.filename for w in seen]}")

    section("D2  each planted copy is caught, by its own detector")
    consts = constants_of(SOURCE)
    b64 = base64.b64encode(SOURCE.encode()).decode()
    cases = [
        ("a black-style reformat", "kgram", "lib/elsewhere.py", black_style(SOURCE)),
        ("identifier renames", "kgram", "lib/elsewhere.py", renamed(SOURCE)),
        ("a comment strip", "shingle", "lib/elsewhere.py", strip_comments(SOURCE)),
        ("a ten-line excerpt in a document", "shingle", "docs/notes.md",
         "# Notes\n\n```python\n" + excerpt(SOURCE) + "\n```\n"),
        ("the constants moved into YAML", "constant", "auxsays/_data/ledger.yml",
         yaml.safe_dump({"markers": consts[2:5], "labels": consts[5:]}, sort_keys=False)),
        ("the module in base64, wrapped at 76", "encoded", "auxsays/_data/blob.txt",
         "\n".join(re.findall(".{1,76}", b64))),
        ("an excerpt in hex inside JSON", "encoded", "auxsays/_data/blob.json",
         json.dumps({"payload": excerpt(SOURCE).encode().hex()})),
    ]
    for label, detector, path, text in cases:
        found = fp.scan(path, text)
        print(f"        matrix: {label:38s} -> {', '.join(sorted(detectors(found))) or 'none'}")
        check(f"D2 {label} is caught by the {detector} detector", detector in detectors(found),
              str(sorted(detectors(found))))
    renamed_only = fp.scan("lib/elsewhere.py", renamed(SOURCE))
    check("D2.r a renamed copy matches enough k-grams of the module to pass the threshold, while the "
          "threshold stays above what unrelated code reaches",
          len([f for f in renamed_only if f.startswith("kgram-")]) >= D.KGRAM_MIN_MATCHES > 7,
          str(len(renamed_only)))
    # A constant-free excerpt behind each per-line prefix: only the prefix-stripped view can find it.
    plain_free = constant_free(SOURCE)
    check("D2.p0 the constant-free excerpt is found as it is, and holds no constant",
          bool(fp.scan_lines(plain_free)) and "constant" not in detectors(fp.scan_lines(plain_free)),
          str(sorted(detectors(fp.scan_lines(plain_free)))))
    prefixed = [
        ("p1", "in a GitHub job log (a timestamp on every line)", stamped(plain_free).splitlines()),
        ("p2", "behind a log marker on every line", ["##[debug]" + ln for ln in plain_free]),
        ("p3", "as the added lines of a unified diff", ["+" + ln for ln in plain_free]),
        ("p4", "as a numbered listing (cat -n)", [f"{i:6d}\t{ln}" for i, ln in enumerate(plain_free, 1)]),
        ("p5", "quoted in Markdown", ["> " + ln for ln in plain_free]),
        ("p6", "as grep -n / git grep -n output (path:line:)",
         [f"auxsays/scripts/lib/zq_ledger.py:{i}:{ln}" for i, ln in enumerate(plain_free, 40)]),
        ("p7", "as grep context lines (path-line-)", [f"docs/notes.md-{i}-{ln}" for i, ln in enumerate(plain_free, 40)]),
        ("p8", "as Select-String output (a drive-letter path)",
         [f"C:\\Users\\dev\\zq_ledger.py:{i}:{ln}" for i, ln in enumerate(plain_free, 40)]),
        ("p9", "in a job log with terminal colours (git diff --color)",
         stamped([f"\x1b[32m+{ln}\x1b[m" for ln in plain_free]).splitlines()),
        ("p10", "behind a Python logging time stamp and level",
         [f"2026-12-10 10:00:00,{i:03d} " + ("INFO " if i % 2 else "- zq - WARNING - ") + ln
          for i, ln in enumerate(plain_free)]),
        ("p11", "behind logging's default level and logger name", ["INFO:root:" + ln for ln in plain_free]),
    ]
    for tag, label, lines_ in prefixed:
        found = fp.scan_lines(lines_)
        print(f"        prefix: {label:48s} -> {', '.join(sorted(detectors(found))) or 'none'}")
        check(f"D2.{tag} a constant-free excerpt {label} is found", bool(found), str(sorted(detectors(found))))

    section("D3  the whole real repository gives no hit")
    texts = repo_texts()
    nbytes = sum(len(t) for _p, t in texts)
    hits = scan_all(fp, texts)
    planted = scan_all(fp, texts[:50] + [("docs/planted.md", excerpt(SOURCE))])
    check("D3.1 the scan is not vacuous: over 1,000 files and 10 MB read, and the same scan finds a copy "
          "planted among them", len(texts) > 1000 and nbytes > 10_000_000 and len(planted) == 1
          and planted[0].startswith("docs/planted.md: "), f"{len(texts)} files {nbytes} bytes {planted}")
    check("D3.2 scanning every tracked file against the synthetic fingerprints finds nothing", not hits,
          "; ".join(hits[:8]))

    section("D4  data files skip provenance fields, and only those")
    block = excerpt(SOURCE)
    indented = "\n".join("      " + ln for ln in block.splitlines())
    yaml_prov = f"evidence:\n  - id: e1\n    report_text_excerpt: |\n{indented}\n    report_title: x\n"
    yaml_other = f"evidence:\n  - id: e1\n    update_link_evidence: |\n{indented}\n    report_title: x\n"
    check("D4.1 a YAML excerpt field holding the module's lines is skipped",
          not fp.scan("auxsays/_data/consensus_evidence.yml", yaml_prov))
    check("D4.2 the same lines under a field that is not provenance are found",
          bool(fp.scan("auxsays/_data/consensus_evidence.yml", yaml_other)))
    jdoc = {"rows": [{"title": block, "url": "https://example.invalid/" + consts[-1]}]}
    check("D4.3 JSON title and URL fields are skipped, the same text elsewhere is found",
          not fp.scan("x/data.json", json.dumps(jdoc))
          and bool(fp.scan("x/data.json", json.dumps({"rows": [{"notes": block}]}))))
    md = f"---\ntitle: >-\n  {consts[-1]}\nlayout: x\n---\n"
    check("D4.4 Markdown front matter skips its title; the body is read",
          not fp.scan("updates/r.md", md) and bool(fp.scan("updates/r.md", md + "\n" + block + "\n")))
    check("D4.5 a Python file is never treated as data", bool(fp.scan("lib/x.py", f"title = {consts[-1]!r}\n")))
    label = next(c for c in consts if D.is_label(D._norm_constant(c)))
    regex = next(c for c in consts if "ZQ-" in c)
    check("D4.6 a fixed label the module writes into its records is not a hit; a copied regular expression is",
          not fp.scan("auxsays/_data/ledger.yml", f"rows:\n  - id: r1\n    reason: {label}\n")
          and not fp.scan("lib/x.py", f"REASON = {label!r}\n")
          and bool(fp.scan("auxsays/_data/ledger.yml", yaml.safe_dump({"pattern": regex}))))
    provenance = {"title", "excerpt", "url", "link", "href", "permalink", "report_title", "report_excerpt",
                  "report_text_excerpt", "parent_title", "listing_card_title", "source_url"}

    def under(field: str) -> str:
        return f"rows:\n  - {field}: |\n{indented}\n    id: r1\n"

    skipped_each = [f for f in sorted(D.PROVENANCE_FIELDS) if fp.scan("auxsays/_data/rows.yml", under(f))]
    read_each = [f for f in ("matched_text", "matched_context", "description", "source_name", "update_link_evidence")
                 if not fp.scan("auxsays/_data/rows.yml", under(f))]
    check("D4.7 the provenance fields are exactly titles, excerpts and URLs, each one skipped; a matcher's "
          "accepted span and every other field are read",
          D.PROVENANCE_FIELDS == provenance and D.PROVENANCE_SUFFIXES == ("_title", "_url", "_excerpt")
          and not skipped_each and not read_each, f"{skipped_each} {read_each}")
    deep = "[" * 200_000 + json.dumps(block) + "]" * 200_000
    try:
        deep_found, deep_error = fp.scan("x/deep.json", deep), ""
    except RecursionError as exc:
        deep_found, deep_error = Counter(), type(exc).__name__
    check("D4.8 a JSON file nested too deeply to walk is read line by line instead of crashing the scan",
          not deep_error and bool(deep_found), deep_error)

    section("D5  what was public at lock time is not a disclosure; a change counts what it adds")
    public = f"LABEL = {consts[-1]!r}\n" + "\n".join(SOURCE.splitlines()[22:26]) + "\n"
    based = D.Fingerprints(modules, baseline=[("lib/public.py", public)])
    check("D5.1 a constant and lines already public when the module was locked are not reported",
          not based.scan("lib/other.py", public) and bool(fp.scan("lib/other.py", public)))
    check("D5.2 the rest of the module is still found", bool(based.scan("docs/n.md", excerpt(SOURCE))))
    before = "# notes\n" + block + "\n"
    check("D5.3 a change that only keeps or moves the lines adds nothing",
          not fp.scan_change("docs/n.md", before, block + "\n# notes\n"))
    check("D5.4 a change that adds them is found", bool(fp.scan_change("docs/n.md", "# notes\n", before)))
    own = "auxsays/scripts/" + SYN_PATH
    shadow_fp = D.Fingerprints(modules, shadow=[SYN_NAME])
    lbx = "auxsays/scripts/lockbox_data/lib.zq_ledger.lbx"
    check("D5.5 the bundle is never read, but any other file under lockbox_data/ is, and a plaintext file "
          "under a bundle name cannot pass as the bundle",
          fp.excluded(lbx) and D.read_file(lbx, D.BUNDLE_HEADER + b"\x02\x00sealed") == (True, None)
          and D.read_file(lbx, SOURCE.encode()) == (False, None)
          and not fp.excluded("auxsays/scripts/lockbox_data/zq_ledger.py")
          and not fp.excluded("auxsays/scripts/lockbox_data/MANIFEST.json")
          and not fp.excluded("auxsays/scripts/lib/other.py"))
    draft = ("lib.zq_draft", "lib/zq_draft.py", SOURCE)  # sorts before the locked module's own file
    both = D.Fingerprints([(SYN_NAME, SYN_PATH, SOURCE), draft], blocking=[SYN_NAME], shadow=["lib.zq_draft"])
    draft_own = "auxsays/scripts/" + draft[1]
    from_draft = both.scan_file_change(draft_own, None, "\n".join(constant_free(SOURCE)))
    check("D5.6 a module's own file is read whole once locked (plaintext kept there unchanged is still a copy); "
          "while in shadow it is left out only for its own fingerprints: a shadow module holding a locked "
          "module's lines is a blocking hit, even where only shingles find them",
          not shadow_fp.excluded(own) and not shadow_fp.scan_file_change(own, None, SOURCE)
          and bool(fp.scan_file_change(own, SOURCE, SOURCE)) and not fp.scan_change(own, SOURCE, SOURCE)
          and bool(from_draft) and both.blocks(from_draft)
          and not both.scan_file_change(draft_own, None, "x = 1\n"), str(len(from_draft)))
    wide = {enc: D.text_of(SOURCE.encode(enc)) for enc in ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le")}
    check("D5.7 UTF-16 and UTF-32 copies (with a byte-order mark or without one) are decoded and found",
          all(t is not None and bool(fp.scan("docs/dump.txt", t)) for t in wide.values()),
          str({k: (v is not None) for k, v in wide.items()}))
    blob = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256)) * 4 + excerpt(SOURCE).encode() + b"\x00" * 64
    blob_text = D.text_of(blob)
    check("D5.8 a binary file is read through its printable runs: a copy embedded in it is found",
          blob_text is not None and bool(fp.scan("assets/img/x.png", blob_text)), str(blob_text is not None))
    free_text = "\n".join(constant_free(SOURCE)) + "\n"
    ascii_head = ("# " + "x" * 70 + "\n") * 150  # 10.8 KB: past the 8 KB an encoding is told by
    appended = {"whole": ascii_head.encode() + SOURCE.encode("utf-16-le"),
                "constant-free": ascii_head.encode() + free_text.encode("utf-16-le")}
    found_appended = {k: sorted(detectors(fp.scan("docs/session.log", D.text_of(v) or ""))) for k, v in appended.items()}
    check("D5.9 a UTF-16 copy appended after more than 8 KB of plain text (PowerShell 5.1's `>>` onto a UTF-8 "
          "file) is found, whole or without a constant",
          all(found_appended.values()), str(found_appended))
    utf16_head = "notes\r\n".encode("utf-16")
    added_plain = {"whole": utf16_head + SOURCE.encode(), "constant-free": utf16_head + free_text.encode()}
    found_plain = {k: sorted(detectors(fp.scan("docs/notes.txt", D.text_of(v) or ""))) for k, v in added_plain.items()}
    check("D5.10 a plain-text copy appended to a UTF-16 file (PowerShell 5.1's `>`, then Add-Content) is found, "
          "whole or without a constant",
          all(found_plain.values()), str(found_plain))
    short = "\n".join(constant_free(SOURCE)[:4]) + "\n"  # one small function: too few k-grams to count
    short_found = both.scan_file_change(draft_own, None, short)
    short_kgrams = max(Counter(D._module_of(f) for f in both._raw(short.splitlines())
                               if f.startswith("kgram-")).values(), default=0)  # the most of one module
    check("D5.11 a few constant-free lines of a locked module, too short for the k-gram threshold, copied into "
          "a shadow module whose file sorts before it, are a blocking hit on the locked module (shingles)",
          both.names[0] == "lib.zq_draft" and short_kgrams < D.KGRAM_MIN_MATCHES
          and detectors(short_found) == {"shingle"} and both.blocks(short_found),
          f"{sorted(detectors(short_found))} {short_kgrams}")
    old_log = stamped(constant_free(SOURCE))
    logged = D.Fingerprints(modules, baseline=[("docs/old-run.log", old_log)])
    check("D5.12 lines already public at lock time behind a per-line prefix (a timestamped log) are in the "
          "baseline: the same log, or the lines without the prefix, are not reported again",
          not logged.scan("docs/new-run.log", old_log) and not logged.scan_lines(constant_free(SOURCE))
          and bool(fp.scan("docs/new-run.log", old_log)))

    section("D6  blocking is an explicit trust-file setting; absent, everything is report-only")
    base_trust = json.loads((scripts / "lib" / "lockbox_trust.json").read_text(encoding="utf-8"))
    parsed = lb.parse_trust(json.dumps(base_trust).encode())
    check("D6.1 a trust file without the setting parses to report-only",
          parsed["disclosure_blocking"] == [] and not fp.blocking and not fp.blocks(fp.scan("d.md", block)))
    refused = []
    for label, value in (("a module that is not locked", ["lib.other"]), ("a duplicate", [SYN_NAME, SYN_NAME]),
                         ("not a list", SYN_NAME)):
        try:
            lb.parse_trust(json.dumps({**base_trust, "disclosure_blocking": value}).encode())
        except ValueError:
            refused.append(label)
    check("D6.2 the setting names only locked modules, once each, as a list", len(refused) == 3, str(refused))
    write_trust(scripts, keys, blocking=True)
    blocking_finder = finder_for(scripts, keys.key)
    bmods, _ = D.finder_modules(blocking_finder, scripts)
    bfp = D.Fingerprints(bmods, (), blocking_finder.disclosure_blocking())
    check("D6.3 with the module listed, its hits block",
          blocking_finder.disclosure_blocking() == {SYN_NAME} and bfp.blocks(bfp.scan("d.md", block)))
    write_trust(scripts, keys)

    section("D7  merge path: the validator's disclosure step and the merge gate")
    lv = load("auxsays_disclosure_validation", SCRIPTS / "ci" / "lockbox_validation.py")
    cand = tmp / "cand"
    cand_scripts = cand / "auxsays" / "scripts"
    seal(cand_scripts, keys)
    (cand / "docs").mkdir(parents=True)
    (cand / "docs" / "readme.md").write_text("# Ledger notes\n\nNothing here.\n", encoding="utf-8")
    git(cand, "init", "-q")
    lock_commit = commit_all(cand, "lock the module")
    git(cand, "update-ref", "refs/remotes/origin/main", lock_commit)
    main_tree = tmp / "main"
    shutil.copytree(cand_scripts, main_tree / "auxsays" / "scripts")
    (cand / "docs" / "notes.md").write_text("# Notes\n\n```python\n" + block + "\n```\n", encoding="utf-8")
    leak_commit = commit_all(cand, "add notes")
    env = {lb.KEY_ENV: keys.key}
    rc, out = captured(lv.disclosure, main_tree, cand, env)
    lines = [ln for ln in out.splitlines() if ln.startswith("::")]
    check("D7.1 report-only: a copy the candidate adds is a warning naming only the path and the commit "
          "(no fingerprint id, no count of what matched), and the step passes",
          rc == lv.PASS and len(lines) == 1 and re.fullmatch(
              rf"::warning::disclosure \(report-only\): readable locked code in docs/notes\.md @ "
              rf"{leak_commit[:12]}", lines[0]) is not None
          and "1 with readable locked code, 0 blocking, 0 unreadable" in out, out[-400:])
    write_trust(main_tree / "auxsays" / "scripts", keys, blocking=True)
    rc_block, out_block = captured(lv.disclosure, main_tree, cand, env)
    check("D7.2 with main's trust file listing the module, the same copy fails the step as an error",
          rc_block == lv.REFUSED and "::error::disclosure (blocking): readable locked code in docs/notes.md"
          in out_block, out_block[-300:])
    write_trust(main_tree / "auxsays" / "scripts", keys, blocking=False)
    write_trust(cand_scripts, keys, blocking=True)
    commit_all(cand, "the candidate asks for blocking")
    rc_cand, out_cand = captured(lv.disclosure, main_tree, cand, env)
    git(cand, "update-ref", "refs/remotes/origin/main", leak_commit)
    rc_later, out_later = captured(lv.disclosure, main_tree, cand, env)
    check("D7.3 only main's trust file decides blocking (a candidate listing the module stays report-only), "
          "and only what the candidate adds over its merge base is read (a copy already on main is "
          "detection's job)",
          rc_cand == lv.PASS and out_cand.count("::warning::disclosure (report-only)") == 1
          and "::error::" not in out_cand and rc_later == lv.PASS and "::" not in out_later
          and "1 changed file(s) read, 0 with readable locked code" in out_later, out_cand[-200:] + out_later[-200:])
    git(cand, "update-ref", "refs/remotes/origin/main", lock_commit)
    rc_nokey, out_nokey = captured(lv.disclosure, main_tree, cand, {})
    check("D7.4 without the key the step cannot fingerprint the module and fails; it never passes "
          "on nothing", rc_nokey == lv.ERROR and "could not be read" in out_nokey, out_nokey[-200:])
    empty = tmp / "empty"
    (empty / "auxsays" / "scripts" / "lib").mkdir(parents=True)
    shutil.copyfile(SCRIPTS / "lib" / "lockbox_trust.json", empty / "auxsays/scripts/lib/lockbox_trust.json")
    rc_empty, out_empty = captured(lv.disclosure, empty, empty, env)
    check("D7.5 with the shipped trust file nothing is locked and the step does nothing",
          rc_empty == lv.PASS and "nothing is locked" in out_empty, out_empty)

    gm = load("auxsays_disclosure_gate", SCRIPTS / "ci" / "guarded_merge.py")
    run = {"id": 9, "path": gm.LOCKBOX_WORKFLOW_PATH, "event": gm.LOCKBOX_EVENT, "head_branch": gm.LOCKBOX_BRANCH,
           "status": "completed", "conclusion": "success", "head_sha": "m" * 40,
           "display_title": gm.lockbox_title(7, "h" * 40), "created_at": "2026-12-02T10:00:00Z",
           "triggering_actor": {"login": gm.LOCKBOX_DISPATCHER}, "actor": {"login": gm.LOCKBOX_DISPATCHER}}

    def view(jobs):
        return gm.LockboxView(required=True, why="locked at main", runs=(run,), created_at="2026-12-01T00:00:00Z",
                              bundle_now=("t",), bundle_at={"m" * 40: ("t",)}, jobs_of={9: jobs})

    green = gm.lockbox_refusal(view({"disclosure": "success", "verdict": "success"}), 7, "h" * 40)
    missing = gm.lockbox_refusal(view({"verdict": "success"}), 7, "h" * 40)
    skipped = gm.lockbox_refusal(view({"disclosure": "skipped", "verdict": "success"}), 7, "h" * 40)
    failed = gm.lockbox_refusal(view({"disclosure": "failure", "verdict": "success"}), 7, "h" * 40)
    check("D7.6 the merge gate clears a head only when its fresh green validator run has a successful "
          "disclosure job; a run without one, or with it skipped or failed, is refused",
          green is None and all((r or ("",))[0] == "lockbox_disclosure_not_success" for r in (missing, skipped, failed)),
          f"{green} {missing} {skipped} {failed}")

    class Client:
        def __init__(self):
            self.job_reads = []

        def file_at(self, path, ref):
            return json.dumps({"verify_keys": {}, "release_floor": 1, "formats": [2],
                               "locked_modules": ["lib.x"], "shadow_modules": []}).encode()

        def dir_at(self, path, ref):
            return ("t",)

        def lockbox_runs(self, created_since):
            return [run, {**run, "id": 10, "conclusion": "failure"}]

        def run_jobs(self, run_id):
            self.job_reads.append(run_id)
            return [{"name": "disclosure", "conclusion": "success"}]

    c = Client()
    v = gm.lockbox_view(c, {"created_at": "2026-12-01T00:00:00Z", "base": {"sha": "b" * 40}}, "h" * 40, 7)
    check("D7.7 the gate reads the jobs of each successful validator run for this head, and only those",
          c.job_reads == [9] and v.jobs_of == {9: {"disclosure": "success"}}, str(c.job_reads))

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "lockbox-validation.yml").read_text(encoding="utf-8"))
    jobs = wf.get("jobs") or {}
    dj = jobs.get("disclosure") or {}
    dsteps = dj.get("steps") or []
    key_at = next((i for i, s in enumerate(dsteps) if "AUXSAYS_LOCKBOX_KEY" in json.dumps(s.get("env") or {})), -1)
    key_step = dsteps[key_at] if key_at >= 0 else {}
    cand_checkout = next((s for s in dsteps if (s.get("with") or {}).get("path") == "candidate"), {})
    check("D7.8 the validator's disclosure job waits for admit, runs only when keyed, holds only contents:read "
          "and checks the candidate out with its history and no credentials",
          dj.get("needs") == "admit" and dj.get("if") == "needs.admit.outputs.keyed == 'true'"
          and dj.get("environment") == "lockbox" and dj.get("permissions") == {"contents": "read"}
          and (cand_checkout.get("with") or {}).get("fetch-depth") == 0
          and all((s.get("with") or {}).get("persist-credentials") is False
                  for s in dsteps if str(s.get("uses", "")).startswith("actions/checkout@")))
    check("D7.9 its key step holds the key under the loader's name, runs main's scanner on the candidate, and "
          "nothing is installed in or after it; every install before it is hash-pinned wheels",
          (key_step.get("env") or {}) == {"AUXSAYS_LOCKBOX_KEY": "${{ secrets.AUXSAYS_LOCKBOX_KEY }}"}
          and str(key_step.get("run", "")).strip()
          == "python main/auxsays/scripts/ci/lockbox_validation.py disclosure --main-tree main --candidate-tree candidate"
          and not any(re.search(r"\b(pip|gem|npm|apt-get)\b.*\binstall\b", str(s.get("run") or ""))
                      for s in dsteps[key_at:])
          and all("--require-hashes" in ln and "--only-binary=:all:" in ln
                  for s in dsteps[:key_at] for ln in str(s.get("run") or "").splitlines() if "pip install" in ln)
          and any("rev-parse HEAD" in str(s.get("run")) for s in dsteps[:key_at]))
    verdict_last = ((jobs.get("verdict") or {}).get("steps") or [{}])[-1]
    check("D7.10 the log scan reads the disclosure job's log, and the verdict needs the disclosure job's success",
          "disclosure" in (jobs.get("log-scan") or {}).get("needs", [])
          and "disclosure" in (jobs.get("verdict") or {}).get("needs", [])
          and (verdict_last.get("env") or {}).get("DISCLOSURE_RESULT") == "${{ needs.disclosure.result }}"
          and '[ "$DISCLOSURE_RESULT" = "success" ]' in str(verdict_last.get("run")))

    pre = git(cand, "rev-parse", "HEAD").strip()
    (cand_scripts / SYN_PATH).write_text(SOURCE, encoding="utf-8")
    (cand_scripts / "lockbox_data" / "zq_ledger.py").write_text(SOURCE, encoding="utf-8")
    commit_all(cand, "the plaintext comes back")
    rc_own, out_own = captured(lv.disclosure, main_tree, cand, env)
    git(cand, "reset", "-q", "--hard", pre)
    own_hits = hit_paths(out_own)
    check("D7.11 a locked module's plaintext brought back at its own path, or dropped under lockbox_data/, is "
          "reported; the bundle itself is not read",
          rc_own == lv.PASS and {own, "auxsays/scripts/lockbox_data/zq_ledger.py"} <= set(own_hits)
          and not any(p.endswith(".lbx") for p in own_hits), str(own_hits))

    lk = tmp / "lk"
    lk_scripts = lk / "auxsays" / "scripts"
    (lk_scripts / "lib").mkdir(parents=True)
    shadow_trust = {"verify_keys": {lb.key_id(keys.sign_pub): base64.b64encode(keys.sign_pub).decode()},
                    "release_floor": 1, "formats": [lb.FORMAT_VERSION], "locked_modules": [],
                    "shadow_modules": [SYN_NAME]}
    (lk_scripts / "lib" / "lockbox_trust.json").write_text(json.dumps(shadow_trust), encoding="utf-8")
    (lk_scripts / SYN_PATH).write_text(SOURCE, encoding="utf-8")
    git(lk, "init", "-q")
    git(lk, "update-ref", "refs/remotes/origin/main", commit_all(lk, "the module in shadow"))
    lk_main = tmp / "lk_main"
    shutil.copytree(lk_scripts, lk_main / "auxsays" / "scripts")
    (lk_scripts / SYN_PATH).write_text(SOURCE + "\n# edited while in shadow\n", encoding="utf-8")
    edited = commit_all(lk, "an edit while in shadow")
    rc_edit, out_edit = captured(lv.disclosure, lk_main, lk, env)
    git(lk, "update-ref", "refs/remotes/origin/main", edited)  # merged: the lock below leaves the file as it is
    seal(lk_scripts, keys)  # locks the module; its plaintext file stays
    commit_all(lk, "lock it, keeping the plaintext")
    rc_keep, out_keep = captured(lv.disclosure, lk_main, lk, env)
    check("D7.12 while a module is in shadow its own file is not matched against its own fingerprints; a "
          "change that locks it but keeps the plaintext file is reported, the file read whole",
          rc_edit == lv.PASS and "::" not in out_edit and rc_keep == lv.PASS and hit_paths(out_keep) == [own],
          out_edit[-200:] + out_keep[-300:])

    rel = tmp / "rel"
    rel_scripts = rel / "auxsays" / "scripts"
    seal(rel_scripts, keys)
    git(rel, "init", "-q")
    git(rel, "update-ref", "refs/remotes/origin/main", commit_all(rel, "release one"))
    seal(rel_scripts, keys, SOURCE + RELEASE_EXTRA)
    (rel / "docs").mkdir()
    (rel / "docs" / "returns.md").write_text("# Returns\n\n```python\n" + RELEASE_EXTRA.strip() + "\n```\n",
                                             encoding="utf-8")
    commit_all(rel, "release two, and its new code copied into a document")
    rc_rel, out_rel = captured(lv.disclosure, main_tree, rel, env)
    check("D7.13 every version is fingerprinted: a copy of only what a new release adds, absent from main's "
          "version, is reported",
          rc_rel == lv.PASS and hit_paths(out_rel) == ["docs/returns.md"], out_rel[-300:])

    pre = git(cand, "rev-parse", "HEAD").strip()
    branch = git(cand, "symbolic-ref", "--short", "HEAD").strip()
    git(cand, "checkout", "-q", "--orphan", "planted")
    git(cand, "rm", "-r", "-f", "-q", ".")
    (cand / "docs").mkdir(exist_ok=True)
    (cand / "docs" / "old.md").write_text(SOURCE, encoding="utf-8")
    (cand_scripts / "lib").mkdir(parents=True, exist_ok=True)
    (cand_scripts / "lib" / "lockbox_trust.json").write_text(
        json.dumps({"locked_modules": [SYN_NAME], "shadow_modules": []}), encoding="utf-8")
    git(cand, "add", "-A")
    git(cand, "commit", "-qm", "an old commit listing the module beside a copy", dated="2001-01-01 00:00:00 +0000")
    planted = git(cand, "rev-parse", "HEAD").strip()
    git(cand, "checkout", "-q", "-f", branch)
    merged = git(cand, "commit-tree", f"{pre}^{{tree}}", "-p", planted, "-p", pre, "-m", "merge an old history").strip()
    git(cand, "reset", "-q", "--hard", merged)
    rc_s4, out_s4 = captured(lv.disclosure, main_tree, cand, env)
    git(cand, "reset", "-q", "--hard", pre)
    # ...and the same history merged into main earlier, as a second parent: off main's first-parent line.
    # The merge rewrites the trust file (same content), so a plain log would follow both parents.
    git(cand, "checkout", "-q", "--detach", lock_commit)
    trust_at = cand_scripts / "lib" / "lockbox_trust.json"
    trust_at.write_text(json.dumps(json.loads(trust_at.read_text(encoding="utf-8")), indent=2), encoding="utf-8")
    git(cand, "add", "-A")
    merge_tree = git(cand, "write-tree").strip()
    git(cand, "checkout", "-q", "-f", branch)
    main_merge = git(cand, "commit-tree", merge_tree, "-p", lock_commit, "-p", planted,
                     "-m", "main merged an old history").strip()
    git(cand, "update-ref", "refs/remotes/origin/main", main_merge)
    rc_s4m, out_s4m = captured(lv.disclosure, main_tree, cand, env)
    git(cand, "update-ref", "refs/remotes/origin/main", lock_commit)
    git(cand, "branch", "-q", "-D", "planted")
    check("D7.14 the baseline's watermark is read on main's own first-parent line: an old-dated commit "
          "listing the module beside a copy, merged in by the candidate or merged into main as a second "
          "parent, cannot become the baseline that hides the candidate's copy",
          rc_s4 == lv.PASS and "docs/notes.md" in hit_paths(out_s4)
          and rc_s4m == lv.PASS and "docs/notes.md" in hit_paths(out_s4m), out_s4[-200:] + out_s4m[-200:])

    # A new shadow module started from the locked module's plaintext (the usual way to begin a v2).
    no_runs = lambda p, raw=False: {"workflow_runs": []}  # noqa: E731
    scan_env = {lb.KEY_ENV: keys.key, "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "77"}

    def trust_with_shadow(scripts: Path, blocking: bool) -> None:
        # The bundle carries every locked and shadow module (a shadow one is served only when forced).
        data = scripts / "lockbox_data"
        if data.exists():
            shutil.rmtree(data)
        lb.build_release({SYN_PATH: SOURCE.encode(), "lib/zq_draft.py": SOURCE.encode()},
                         keys.pub, keys.sign_priv, 1, COMMIT, data)
        write_trust(scripts, keys, blocking)
        t = json.loads((scripts / "lib" / "lockbox_trust.json").read_text(encoding="utf-8"))
        t["shadow_modules"] = ["lib.zq_draft"]
        (scripts / "lib" / "lockbox_trust.json").write_text(json.dumps(t), encoding="utf-8")

    pre = git(cand, "rev-parse", "HEAD").strip()
    write_trust(main_tree / "auxsays" / "scripts", keys, blocking=True)
    (cand_scripts / "lib" / "zq_draft.py").write_text(SOURCE, encoding="utf-8")
    trust_with_shadow(cand_scripts, blocking=True)
    commit_all(cand, "start a new version in shadow from the locked plaintext")
    git(cand, "update-ref", "refs/remotes/origin/main", pre)  # only this commit is new to the merge path
    rc_draft, out_draft = captured(lv.disclosure, main_tree, cand, env)
    git(cand, "update-ref", "refs/remotes/origin/main", lock_commit)
    git(cand, "reset", "-q", "--hard", pre)
    write_trust(main_tree / "auxsays" / "scripts", keys, blocking=False)
    det = tmp / "det"
    det_scripts = det / "auxsays" / "scripts"
    seal(det_scripts, keys, blocking=True)
    git(det, "init", "-q")
    commit_all(det, "lock the module")
    (det_scripts / "lib" / "zq_draft.py").write_text(SOURCE, encoding="utf-8")
    trust_with_shadow(det_scripts, blocking=True)
    git(det, "add", "-A")
    git(det, "commit", "-qm", "the shadow copy, long ago", dated="2001-01-01 00:00:00 +0000")
    rc_det, out_det = captured(lv.disclosure_scan, det, scan_env, 26, api=no_runs, prs=[])
    check("D7.15 a new shadow module that copies a locked module is read against the locked module's "
          "fingerprints: the merge path refuses it (blocking on), and detection finds it in main's tree "
          "even with its commit outside the window",
          rc_draft == lv.REFUSED and hit_paths(out_draft) == ["auxsays/scripts/lib/zq_draft.py"]
          and "::error::disclosure (blocking)" in out_draft
          and rc_det == lv.REFUSED and "auxsays/scripts/lib/zq_draft.py" in hit_paths(out_det),
          out_draft[-300:] + out_det[-300:])

    max_bytes = D.MAX_SCAN_BYTES
    (cand / "docs" / "dump.txt").write_bytes(SOURCE.encode("utf-16"))  # what PowerShell 5.1's `>` writes
    (cand / "docs" / "big.txt").write_text("x\n" * 150_000, encoding="utf-8")
    (cand_scripts / "lockbox_data" / "extra.lbx").write_text(SOURCE, encoding="utf-8")
    odd_commit = commit_all(cand, "a utf-16 copy, an oversized file and a plaintext under a bundle name")
    git(cand, "update-ref", "refs/remotes/origin/main", pre)  # only this commit is new to the merge path
    try:
        D.MAX_SCAN_BYTES = 200_000
        rc_odd, out_odd = captured(lv.disclosure, main_tree, cand, env, disc=D)
        zbig = io.BytesIO()
        with zipfile.ZipFile(zbig, "w") as zf:
            zf.writestr("big.txt", "y\n" * 150_000)

        def api_big(path, raw=False):
            if "/actions/runs?" in path:
                return {"workflow_runs": [{"id": 5, "run_attempt": 1}]}
            if "/runs/5/artifacts" in path:
                return {"artifacts": [{"id": 9, "name": "a", "expired": False},
                                      {"id": 10, "name": "b", "expired": False}]}
            if path.endswith("/artifacts/9/zip"):
                return zbig.getvalue()
            if path.endswith("/artifacts/10/zip"):
                return b"not a zip archive"
            return {}

        rc_odd3, out_odd3 = captured(lv.disclosure_scan, cand, scan_env, 26, api=api_big, prs=[], disc=D)
    finally:
        D.MAX_SCAN_BYTES = max_bytes
        git(cand, "reset", "-q", "--hard", pre)
        git(cand, "update-ref", "refs/remotes/origin/main", lock_commit)
    bad = ["auxsays/scripts/lockbox_data/extra.lbx", "docs/big.txt"]
    check("D7.16 the merge path decodes a UTF-16 copy and reports it; a changed file it cannot read (too "
          "large, or a plaintext file under a bundle name) fails the step, named by where only",
          rc_odd == lv.ERROR and hit_paths(out_odd) == ["docs/dump.txt"] and unreadable_paths(out_odd) == bad
          and f" @ {odd_commit[:12]}" in out_odd and "1 with readable locked code, 0 blocking, 2 unreadable" in out_odd,
          out_odd[-400:])
    check("D8.12 detection reports what it cannot read in main's tree, in a commit and in an artifact (one "
          "that is not a zip), never passing over it; an artifact member too large to read at once is read "
          "in parts, not reported",
          rc_odd3 == lv.REFUSED and set(unreadable_paths(out_odd3)) == set(bad) | {"run 5 artifact b"}
          and "docs/dump.txt" in hit_paths(out_odd3), out_odd3[-400:])

    section("D8  detection: main's tree and commits, open pull requests, run logs and artifacts")
    pr_head = tmp / "pr_blob.md"
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("report/summary.md", "# summary\n" + block + "\n")
        zf.writestr("report/clean.txt", "all good\n")
    # Job logs as GitHub serves them: a timestamp on every line. One prints the constant-free part of
    # the module inside a log group, the other the module in base64 wrapped at 76 columns.
    log_text = stamped(["##[group]Run the collector"] + constant_free(SOURCE) + ["##[endgroup]"]).encode()
    b64_log = stamped(re.findall(".{1,76}", b64)).encode()
    api_paths = []

    def api(path, raw=False):
        api_paths.append(path.split("?")[0])
        if "/actions/runs?" in path:
            return {"workflow_runs": [{"id": 5, "run_attempt": 1}, {"id": 77, "run_attempt": 1}]}
        if path.startswith("repos/o/r/actions/runs/5/attempts/1/jobs"):
            return {"jobs": [{"id": 7, "name": "build", "status": "completed"},
                             {"id": 8, "name": "test", "status": "completed"}], "total_count": 2}
        if path.startswith("repos/o/r/actions/runs/5/artifacts"):
            return {"artifacts": [{"id": 9, "name": "report", "expired": False},
                                  {"id": 10, "name": "old", "expired": True}]}
        if path == "repos/o/r/actions/jobs/7/logs":
            return log_text
        if path == "repos/o/r/actions/jobs/8/logs":
            return b64_log
        if path == "repos/o/r/actions/artifacts/9/zip":
            return zbuf.getvalue()
        return {}  # anything else (this run's own jobs and artifacts) reads as empty; the check names it

    git(cand, "checkout", "-q", "-b", "side", lock_commit)
    (cand / "docs" / "pr.md").write_text("# PR\n" + strip_comments(SOURCE), encoding="utf-8")
    pr_commit = commit_all(cand, "a pull request")
    git(cand, "update-ref", "refs/remotes/pull/12", pr_commit)
    git(cand, "checkout", "-q", "--detach", leak_commit)
    scan_env = {lb.KEY_ENV: keys.key, "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "77"}
    rc_scan, out_scan = captured(lv.disclosure_scan, cand, scan_env, 26, api=api, prs=["12"])
    errors = [ln for ln in out_scan.splitlines() if ln.startswith("::error::")]
    wheres = sorted(re.sub(r"^::error::disclosure-scan: readable locked code in (.*?)(?: @ [0-9a-f]{12})?$",
                           r"\1", ln) for ln in errors)
    check("D8.1 a hit anywhere fails the run, each named only by where: main's tree, the commit that added "
          "it, an open pull request's head, a job log in GitHub's format (a timestamp on every line, the "
          "module's constant-free lines in one, its base64 in another) and an artifact file (an expired "
          "artifact and this run itself are skipped)",
          rc_scan == lv.REFUSED and wheres == sorted(["docs/notes.md", "docs/notes.md", "pull request 12: docs/pr.md",
                                                      "run 5 job build log", "run 5 job test log",
                                                      "run 5 artifact report file report/summary.md"])
          and all(re.fullmatch(rf"::error::disclosure-scan: readable locked code in {WHERE_RE}", ln) for ln in errors)
          and "repos/o/r/actions/runs/77/artifacts" not in api_paths
          and "repos/o/r/actions/artifacts/10/zip" not in api_paths, str(wheres) + out_scan[-300:])
    clean = tmp / "clean"
    shutil.copytree(cand_scripts, clean / "auxsays" / "scripts")
    git(clean, "init", "-q")
    commit_all(clean, "lock the module")
    rc_clean, out_clean = captured(lv.disclosure_scan, clean, scan_env, 26,
                                   api=lambda p, raw=False: {"workflow_runs": []}, prs=[])
    check("D8.2 a clean repository and no recent runs pass", rc_clean == lv.PASS, out_clean[-200:])
    shallow = tmp / "shallow"
    git(tmp, "clone", "-q", "--depth", "1", "--no-local", cand.as_uri(), str(shallow))
    rc_shallow, out_shallow = captured(lv.disclosure_scan, shallow, scan_env, 26,
                                       api=lambda p, raw=False: {"workflow_runs": []}, prs=[])
    check("D8.3 a shallow clone cannot place the lock watermark, so the scan fails rather than read less",
          rc_shallow == lv.ERROR and "watermark" in out_shallow, out_shallow[-200:])

    def admit_env(**over):
        e = {"GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
             "GITHUB_ACTOR": lv.OWNER, "GITHUB_TRIGGERING_ACTOR": lv.OWNER, "GITHUB_REPOSITORY": "o/r"}
        e.update(over)
        return e

    def no_env(path, raw=False):
        raise lv.NotFound("absent")

    results = {
        "nothing locked": lv.admit_scan(admit_env(), api=no_env, main_tree=empty),
        "locked, no environment": lv.admit_scan(admit_env(), api=no_env, main_tree=main_tree),
        "a branch": lv.admit_scan(admit_env(GITHUB_REF="refs/heads/x"), api=no_env, main_tree=main_tree),
        "a schedule": lv.admit_scan(admit_env(GITHUB_EVENT_NAME="schedule"), api=no_env, main_tree=main_tree),
        "another account": lv.admit_scan(admit_env(GITHUB_TRIGGERING_ACTOR="x"), api=no_env, main_tree=main_tree),
    }
    check("D8.4 admission keys the scan only for the owner's dispatch on main with something locked and a "
          "main-only environment; with nothing locked it is keyed=false without a refusal",
          results["nothing locked"] == (False, []) and all(not k and r for k, r in
                                                            (results[x] for x in results if x != "nothing locked")),
          str({k: (v[0], len(v[1])) for k, v in results.items()}))
    lint = load("auxsays_disclosure_lint", TESTS / "test_lockbox_workflow_lint.py")
    sdoc = yaml.safe_load((ROOT / ".github" / "workflows" / "lockbox-disclosure-scan.yml").read_text(encoding="utf-8"))
    sjobs = sdoc.get("jobs") or {}
    ssteps = (sjobs.get("scan") or {}).get("steps") or []
    skey_at = next((i for i, s in enumerate(ssteps) if "AUXSAYS_LOCKBOX_KEY" in json.dumps(s.get("env") or {})), -1)
    uses = [str(s.get("uses")) for j in sjobs.values() for s in j.get("steps") or [] if s.get("uses")]
    check("D8.5 the scan workflow starts only by dispatch, its keyed job waits for admit and runs only when keyed",
          lint.lint_reachability(sdoc, True) == [] and lint.triggers(sdoc) == {"workflow_dispatch"},
          str(lint.lint_reachability(sdoc, True)))
    check("D8.6 least privilege: no top-level permissions, the scan job reads contents, actions and pull "
          "requests only, and admit holds no environment",
          sdoc.get("permissions") == {} and (sjobs.get("scan") or {}).get("permissions")
          == {"actions": "read", "contents": "read", "pull-requests": "read"}
          and not (sjobs.get("admit") or {}).get("environment"))
    check("D8.7 every action is pinned by a full commit SHA and no checkout keeps credentials",
          uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses)
          and all((s.get("with") or {}).get("persist-credentials") is False
                  for j in sjobs.values() for s in j.get("steps") or []
                  if str(s.get("uses", "")).startswith("actions/checkout@")))
    secrets_at = [f"{jn}:{s.get('name')}" for jn, j in sjobs.items() for s in j.get("steps") or []
                  if "secrets." in json.dumps(s)]
    check("D8.8 the key is in the scan step's environment and nowhere else, nothing is installed in or after "
          "that step, installs before it are hash-pinned, and no run block interpolates an expression",
          secrets_at == ["scan:Scan for readable locked code"] and skey_at >= 0
          and (ssteps[skey_at].get("env") or {}).get("AUXSAYS_LOCKBOX_KEY") == "${{ secrets.AUXSAYS_LOCKBOX_KEY }}"
          and "lockbox_validation.py disclosure-scan" in str(ssteps[skey_at].get("run"))
          and not any(re.search(r"\b(pip|gem|npm|apt-get)\b.*\binstall\b", str(s.get("run") or ""))
                      for s in ssteps[skey_at:])
          and all("--require-hashes" in ln and "--only-binary=:all:" in ln for s in ssteps[:skey_at]
                  for ln in str(s.get("run") or "").splitlines() if "pip install" in ln)
          and not any("${{" in str(s.get("run") or "") for j in sjobs.values() for s in j.get("steps") or []),
          str(secrets_at))

    hist = tmp / "hist"
    h_scripts = hist / "auxsays" / "scripts"
    (h_scripts / "lib").mkdir(parents=True)
    (h_scripts / "lib" / "lockbox_trust.json").write_text(json.dumps(shadow_trust), encoding="utf-8")
    (h_scripts / SYN_PATH).write_text(SOURCE, encoding="utf-8")
    git(hist, "init", "-q")
    commit_all(hist, "the module in shadow")
    (h_scripts / SYN_PATH).write_text(SOURCE + "\n# edited while in shadow\n", encoding="utf-8")
    commit_all(hist, "an edit while in shadow")
    (h_scripts / SYN_PATH).unlink()
    seal(h_scripts, keys)
    commit_all(hist, "lock it")
    no_runs = lambda p, raw=False: {"workflow_runs": []}  # noqa: E731
    rc_hist, out_hist = captured(lv.disclosure_scan, hist, scan_env, 26, api=no_runs, prs=[])
    (h_scripts / SYN_PATH).write_text(SOURCE, encoding="utf-8")
    commit_all(hist, "the plaintext comes back")
    rc_back, out_back = captured(lv.disclosure_scan, hist, scan_env, 26, api=no_runs, prs=[])
    back_where = sorted(re.sub(r"^::error::disclosure-scan: readable locked code in (\S+)(?: @ [0-9a-f]{12})?$",
                               r"\1", ln) for ln in out_back.splitlines() if ln.startswith("::error::"))
    check("D8.9 detection reads a locked module's own file: a commit made while it was in shadow passes, and "
          "plaintext brought back after the lock fails the run, named in main's tree and in that commit",
          rc_hist == lv.PASS and "::error::" not in out_hist and rc_back == lv.REFUSED
          and back_where == [own, own], f"{out_hist[-200:]} {back_where}")

    def api_attempts(path, raw=False):
        if "/actions/runs?" in path:
            return {"workflow_runs": [{"id": 5, "run_attempt": 2}]}
        for attempt, job in (("1", 6), ("2", 7)):
            if f"/runs/5/attempts/{attempt}/jobs" in path:
                return {"jobs": [{"id": job, "name": "build", "status": "completed"}], "total_count": 1}
        if path.endswith(("/jobs/6/logs", "/jobs/7/logs")):
            return b"a log line\n"
        if "/runs/5/artifacts" in path:
            raise RuntimeError("the artifact list could not be read")
        return {}

    try:  # an error escaping the listing is this check failing, not the suite crashing
        got = [(where, text is not None) for where, text in
               lv.published_texts({"GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1"}, 26, api=api_attempts, disc=D)]
    except Exception as exc:  # noqa: BLE001
        got = [("raised", type(exc).__name__)]
    check("D8.10 every attempt's job logs are read (an earlier attempt's stay public), and an artifact list "
          "that cannot be read is counted unreadable rather than ending the scan",
          got == [("run 5 job build log", True), ("run 5 attempt 2 job build log", True),
                  ("run 5 artifact list", False)], str(got))

    # The pull-request heads are fetched without credentials: executed with stand-ins for gh and git
    # that record what they were given.
    fetch_step = next((s for s in ssteps if s.get("name") == "Fetch the open pull-request heads"), {})
    fake = tmp / "fakebin"
    fake.mkdir()
    record = tmp / "fetch_record.txt"
    for name, body in (("gh", 'printf "gh %s\\n" "$*" >> "$FAKE_RECORD"\nprintf "12\\n34\\n"\n'),
                       ("git", 'printf "git %s|%s|%s\\n" "$*" "${GIT_CONFIG_COUNT:-}" "${GIT_ASKPASS:-}" >> "$FAKE_RECORD"\n')):
        (fake / name).write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
        os.chmod(fake / name, 0o755)
    fetched = run_step(str(fetch_step.get("run") or "exit 3"),
                     {"PATH": str(fake) + os.pathsep + os.environ.get("PATH", ""), "FAKE_RECORD": str(record),
                      "GH_TOKEN": "fake-token-value", "GITHUB_REPOSITORY": "o/r", "RUNNER_TEMP": str(tmp),
                      "GIT_CONFIG_COUNT": "", "GIT_ASKPASS": ""}, tmp)
    calls = record.read_text(encoding="utf-8").splitlines() if record.exists() else []
    git_calls = [c for c in calls if c.startswith("git ")]
    check("D8.11 executed: the token reaches only the API call that lists the open pull requests; each head "
          "is fetched by a plain git fetch with no header, no credential configuration and no token",
          fetched.returncode == 0 and len(calls) == 3 and calls[0].startswith("gh api ")
          and git_calls == [f"git -C repo fetch --no-tags --quiet origin +refs/pull/{n}/head:refs/remotes/pull/{n}||"
                            for n in (12, 34)]
          and not any("fake-token-value" in c or "extraheader" in c.lower() for c in git_calls),
          f"rc={fetched.returncode} {calls} {fetched.stderr[-200:]}")

    def safely(fn, *args, **kwargs):
        try:  # an error escaping the scan is the check failing, not the suite crashing
            return captured(fn, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            return "raised", type(exc).__name__

    def api_jobs(logs: dict):
        """One run whose jobs are a started one, a skipped one and one cancelled before its first step;
        ``logs`` maps a job id to its log, or to None when GitHub answers 404."""
        def api_(path, raw=False):
            if "/actions/runs?" in path:
                return {"workflow_runs": [{"id": 5, "run_attempt": 1}]}
            if "/runs/5/attempts/1/jobs" in path:
                return {"jobs": [
                    {"id": 7, "name": "collect", "status": "completed", "conclusion": "success",
                     "steps": [{"name": "Run the collector"}]},
                    {"id": 8, "name": "chain-ingest", "status": "completed", "conclusion": "skipped", "steps": []},
                    {"id": 9, "name": "keyed", "status": "completed", "conclusion": "cancelled", "steps": []},
                ], "total_count": 3}
            for job, log in logs.items():
                if path.endswith(f"/jobs/{job}/logs"):
                    if log is None:
                        raise lv.NotFound("absent")
                    return log
            if "/runs/5/artifacts" in path:
                return {"artifacts": []}
            return {}
        return api_

    clean_log = stamped(["all good"] * 5).encode()
    rc_skip, out_skip = safely(lv.disclosure_scan, clean, scan_env, 26, api=api_jobs({7: clean_log, 8: None, 9: None}),
                               prs=[])
    rc_gone, out_gone = safely(lv.disclosure_scan, clean, scan_env, 26, api=api_jobs({7: None, 8: None, 9: None}),
                               prs=[])
    rc_kept, out_kept = safely(lv.disclosure_scan, clean, scan_env, 26, api=api_jobs({7: clean_log, 8: log_text, 9: None}),
                               prs=[])
    check("D8.13 a job that was skipped or never started has no log (GitHub answers 404): that is not an "
          "unreadable log, so a clean window passes; a started job's missing log is still unreadable, and a "
          "log a skipped job does have is still read",
          rc_skip == lv.PASS and "::" not in out_skip
          and rc_gone == lv.ERROR and unreadable_paths(out_gone) == ["run 5 job collect log"]
          and rc_kept == lv.REFUSED and "run 5 job chain-ingest log" in out_kept,
          f"{rc_skip} {rc_gone} {rc_kept} {str(out_skip)[-200:]} {str(out_gone)[-200:]}")

    filler = ("y" * 70 + "\n") * 5000  # 355 KB: over the lowered limit below
    zlarge = io.BytesIO()
    with zipfile.ZipFile(zlarge, "w") as zf:
        zf.writestr("site/clean.tar", filler)
        zf.writestr("site/copy.tar", filler + block + "\n" + filler)  # the copy lies in the third part
    straddle = 199_800 // 72  # the log's copy crosses the first part's end, inside the second part
    big_log = stamped(["y" * 42] * straddle + constant_free(SOURCE) + ["y" * 42] * 3000).encode()

    def api_large(path, raw=False):
        if "/actions/runs?" in path:
            return {"workflow_runs": [{"id": 5, "run_attempt": 1}]}
        if "/runs/5/attempts/1/jobs" in path:
            return {"jobs": [{"id": 7, "name": "collect", "status": "completed", "steps": [{"name": "s"}]}],
                    "total_count": 1}
        if path.endswith("/jobs/7/logs"):
            return big_log
        if "/runs/5/artifacts" in path:
            return {"artifacts": [{"id": 9, "name": "github-pages", "expired": False}]}
        if path.endswith("/artifacts/9/zip"):
            return zlarge.getvalue()
        return {}

    try:
        D.MAX_SCAN_BYTES = 200_000
        rc_large, out_large = safely(lv.disclosure_scan, clean, scan_env, 26, api=api_large, prs=[], disc=D)
    finally:
        D.MAX_SCAN_BYTES = max_bytes
    large_hits = sorted(re.sub(r"^::error::disclosure-scan: readable locked code in ", "", ln)
                        for ln in str(out_large).splitlines() if "readable locked code in" in ln)
    check("D8.14 a run log or artifact member larger than a file may be is read in overlapping parts: one "
          "holding nothing passes, a copy past the first part (or across a part's end) is found once",
          rc_large == lv.REFUSED and not unreadable_paths(str(out_large)) and len(big_log) > 2 * 200_000
          and large_hits == ["run 5 artifact github-pages file site/copy.tar", "run 5 job collect log"],
          f"{rc_large} {large_hits} {str(out_large)[-300:]}")

    lone = tmp / "lone"
    shutil.copytree(cand_scripts, lone / "auxsays" / "scripts")
    (lone / "auxsays" / "scripts" / "lockbox_data" / "stray.lbx").write_text("not a bundle\n", encoding="utf-8")
    git(lone, "init", "-q")
    git(lone, "add", "-A")
    git(lone, "commit", "-qm", "lock the module beside a stray file, long ago", dated="2001-01-01 00:00:00 +0000")
    rc_lone, out_lone = safely(lv.disclosure_scan, lone, scan_env, 26, api=no_runs, prs=[])
    check("D8.15 a clean tree holding one file that cannot be read, and no commit in the window, is an error "
          "naming that file, never a pass",
          rc_lone == lv.ERROR and unreadable_paths(str(out_lone)) == ["auxsays/scripts/lockbox_data/stray.lbx"]
          and "0 with readable locked code, 1 unreadable" in str(out_lone), str(out_lone)[-300:])

    def api_list_fails(path, raw=False):
        raise RuntimeError("the run listing failed")

    rc_list, out_list = safely(lv.disclosure_scan, clean, scan_env, 26, api=api_list_fails, prs=[])
    rc_nopr, out_nopr = safely(lv.disclosure_scan, clean, scan_env, 26, api=no_runs, prs=["99"])
    check("D8.16 a run listing that fails, or an open pull request whose head was not fetched, is an error "
          "line naming what could not be read, never an uncaught failure",
          rc_list == lv.ERROR and unreadable_paths(str(out_list)) == ["the list of recent runs"]
          and rc_nopr == lv.ERROR and unreadable_paths(str(out_nopr)) == ["pull request 99 (its head could not be read)"],
          f"{rc_list} {rc_nopr} {str(out_list)[-200:]} {str(out_nopr)[-200:]}")

    section("D9  in the collection runner")
    runner_checks(tmp, keys)

    section("D10 no output carries matched text or a content hash")
    printed = "\n".join(PRINTED)
    needles = [ln.strip() for ln in SOURCE.splitlines() if len(ln.strip()) >= 24] + consts
    leaked = sum(1 for n in needles if n in printed or D._norm_constant(n) in D._norm_constant(printed))
    check("D10.1 no line or constant of the module appears in anything the scanners printed",
          leaked == 0 and len(printed) > 500, f"{leaked} of {len(needles)}")
    check("D10.2 nor any hex or base64 run long enough to be a content hash (commit ids are shortened to 12)",
          not re.search(r"[0-9a-f]{16,}", printed) and not re.search(r"[A-Za-z0-9+/]{40,}={0,2}", printed),
          str(len(printed)))
    hit_lines = [ln for ln in printed.splitlines() if "readable locked code in" in ln]
    check("D10.3 every hit line names a path or run and optionally a commit, nothing else; no output carries "
          "a fingerprint id or a count of further fingerprints",
          len(hit_lines) >= 5 and not re.search(ID_TOKEN_RE, printed)
          and all(re.fullmatch(rf".*readable locked code in {WHERE_RE}", ln) for ln in hit_lines),
          str(len(hit_lines)))

    print("=" * 92)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed: " + ", ".join(_ERRORS))
    print("=" * 92)
    return 1 if _FAIL else 0


def runner_checks(tmp: Path, keys: Keys) -> None:
    """The real runner, --write, in the scratch repository the runner-isolation suite builds, with its
    locked module sealed and a stub product that writes twenty of its lines into a record."""
    T = load("auxsays_disclosure_isolation", TESTS / "test_lockbox_runner_isolation.py")
    child_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    for name in lb.KEY_ENVS:  # no key: the shipped trust file must make the runner inert on its own
        child_env.pop(name, None)
    inert = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); import run_patch_evidence_collection as R; "
         "print(R._disclosure_fingerprints() is None, 'lib.lockbox_disclosure' in sys.modules)", str(SCRIPTS)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, env=child_env)
    check("D9.1 with the shipped trust file the runner has no fingerprints and never imports the scanner",
          inert.returncode == 0 and inert.stdout.split() == ["True", "False"], inert.stdout + inert.stderr[-300:])
    R = load("auxsays_disclosure_runner", SCRIPTS / "run_patch_evidence_collection.py")
    out = tmp / "gh_output.txt"
    os.environ["GITHUB_OUTPUT"] = str(out)
    try:
        R._write_github_outputs("success", True, [])
        quiet = out.read_text(encoding="utf-8")
        out.unlink()
        R._write_github_outputs("partial", True, [], ["comfyui"])
        held = out.read_text(encoding="utf-8")
    finally:
        os.environ.pop("GITHUB_OUTPUT", None)
    check("D9.2 the step output gains a disclosure_hold line only when a product was held back",
          quiet == "outcome=success\nwriteback_eligible=true\nlockbox_unavailable=\n"
          and held.endswith("lockbox_unavailable=\ndisclosure_hold=comfyui\n"), quiet + "|" + held)

    root = tmp / "runner" / "repo"
    work = tmp / "runner" / "work"
    work.mkdir(parents=True)
    aux = T.build_tree(root)
    source = (SCRIPTS / T.LOCKED_PATH).read_bytes()
    trust_file, data = T.write_bundle(work / "bundle", keys_for(T, keys), source)
    leaked_lines = [ln.strip() for ln in source.decode().splitlines()[len(source.decode().splitlines()) // 2:][:20]
                    if len(ln.strip()) >= 24]
    warm = T.run(work, aux, trust_file, data, key=keys.key, clock=T.WARM_CLOCK)
    T.git(root, "add", "-A")
    T.git(root, "commit", "-qm", "warm-up", "--allow-empty")
    report = T.run(work, aux, trust_file, data, key=keys.key, mode="leak")
    warnings_ = [ln for ln in report.stdout.splitlines() if ln.startswith("::warning title=Readable locked code")]
    PRINTED.append("\n".join(warnings_) + "\n" + report.summary)
    check("D9.3 report-only: the product that wrote locked lines is still collected, one warning names its "
          "record and nothing else, the summary counts it, and the step output has no hold",
          warm.rc == 0 and report.rc == 0 and all(report.collectors.get(p, {}).get("ok") for p in T.ORDER)
          and len(warnings_) == 1 and re.fullmatch(
              rf"::warning title=Readable locked code in collected output \(report-only\)::comfyui: "
              r"auxsays/updates/generated/[\w.-]+-comfyui-[\w.-]+\.md", warnings_[0]) is not None
          and report.payload.get("disclosure_hits") == 1 and report.payload.get("disclosure_hold") == []
          and "Readable locked code found in collected output: **1**" in report.summary
          and "disclosure_hold=" not in report.output,
          f"rc={report.rc} {warnings_} {report.payload.get('disclosure_hits')} {report.stderr[-300:]}")
    T.reset(root)
    before = T.product_surface(aux, ("comfyui",))
    others_before = T.product_surface(aux, ("obs-studio",))
    trust = json.loads(trust_file.read_text(encoding="utf-8"))
    trust["disclosure_blocking"] = [T.LOCKED_NAME]
    trust_file.write_text(json.dumps(trust), encoding="utf-8")
    held_run = T.run(work, aux, trust_file, data, key=keys.key, mode="leak")
    markers = [r for r in T.health_rows(aux) if r.get("product_id") == "comfyui" and r.get("method_id") == T.MARKER_METHOD]
    PRINTED.append("\n".join(ln for ln in held_run.stdout.splitlines() if "locked code" in ln.lower()))
    check("D9.4 blocking: that product is rolled back as disclosure_hold, its records and evidence "
          "byte-identical, while the others are written",
          held_run.rc == 0 and held_run.collectors.get("comfyui", {}).get("failure_reason") == "disclosure_hold"
          and all(held_run.collectors.get(p, {}).get("ok") for p in T.ORDER if p != "comfyui")
          and T.product_surface(aux, ("comfyui",)) == before
          and T.product_surface(aux, ("obs-studio",)) != others_before,
          f"rc={held_run.rc} {held_run.collectors.get('comfyui')} {held_run.stderr[-300:]}")
    check("D9.5 it gets a not-collected health row per patch saying its output was held back, and the step "
          "output names it for the final gate",
          markers and all(r.get("blocked_reason") == "disclosure_hold" and r.get("notes") == R.DISCLOSURE_NOTE
                          and r.get("status") == "broken" for r in markers)
          and "disclosure_hold=comfyui\n" in held_run.output
          and "::error title=Product output held back (not collected; evidence unchanged)::comfyui: disclosure_hold"
          in held_run.stdout, f"{len(markers)} {held_run.output}")
    text = held_run.text + report.text + report.summary + held_run.summary
    check("D9.6 no line of the locked module reaches stdout, stderr or the summary in either mode",
          leaked_lines and not any(ln in text for ln in leaked_lines), str(len(leaked_lines)))
    T.reset(root)
    clean_run = T.run(work, aux, trust_file, data, key=keys.key)
    check("D9.7 blocking with nothing written from locked code: no hit, no hold, everything collected",
          clean_run.rc == 0 and all(clean_run.collectors.get(p, {}).get("ok") for p in T.ORDER)
          and clean_run.payload.get("disclosure_hits") == 0 and "disclosure_hold=" not in clean_run.output,
          f"rc={clean_run.rc} {clean_run.payload.get('disclosure_hits')}")
    T.reset(root)
    wf = yaml.safe_load(T.WORKFLOW.read_text(encoding="utf-8"))
    gate = next((s for s in wf["jobs"]["collect"]["steps"] if s.get("name") == T.GATE), {})
    cond = " ".join(str(gate.get("if") or "").split())
    ran = T.bash(str(gate.get("run") or "exit 0"), {"HELD": "comfyui", "LOCKED": "", "READER": "ok", "PRO": "ok"}, work)
    errs = [ln for ln in ran.stdout.splitlines() if ln.startswith("::error::")]
    check("D9.8 executed: the final gate fires on a held product and fails the run naming only its id",
          "steps.collect.outputs.disclosure_hold != ''" in cond
          and str((gate.get("env") or {}).get("HELD", "")).replace(" ", "") == "${{steps.collect.outputs.disclosure_hold}}"
          and ran.returncode == 1 and len(errs) == 1 and ": comfyui." in errs[0], ran.stdout[-300:])
    src_lines = source.decode().splitlines()
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "already-public.md").write_text(
        "\n".join(src_lines[len(src_lines) // 2:len(src_lines) // 2 + 20]) + "\n", encoding="utf-8")
    T.git(root, "add", "-A")
    T.git(root, "commit", "-qm", "the same lines, already public")
    public_run = T.run(work, aux, trust_file, data, key=keys.key, mode="leak")
    T.git(root, "reset", "-q", "--hard", "HEAD~1")
    T.reset(root)
    check("D9.9 the runner's baseline is the checked-out commit: lines already public there are not reported "
          "again (blocking on: no hit, no hold, everything collected)",
          public_run.rc == 0 and all(public_run.collectors.get(p, {}).get("ok") for p in T.ORDER)
          and public_run.payload.get("disclosure_hits") == 0 and "disclosure_hold=" not in public_run.output,
          f"rc={public_run.rc} {public_run.payload.get('disclosure_hits')} {public_run.stderr[-300:]}")

    # Locked lines in what a product RETURNS (a health row's notes) rather than in a file it writes.
    trust.pop("disclosure_blocking", None)
    trust_file.write_text(json.dumps(trust), encoding="utf-8")
    health_report = T.run(work, aux, trust_file, data, key=keys.key, mode="leak_health")
    T.reset(root)
    trust["disclosure_blocking"] = [T.LOCKED_NAME]
    trust_file.write_text(json.dumps(trust), encoding="utf-8")
    health_held = T.run(work, aux, trust_file, data, key=keys.key, mode="leak_health")
    T.reset(root)
    h_warn = [ln for ln in health_report.stdout.splitlines() if ln.startswith("::warning title=Readable locked code")]
    PRINTED.append("\n".join(h_warn))
    check("D9.10 locked lines in a returned health row (its notes, a rejected candidate's reason) are found "
          "in the health file, the rejection ledger and the run log: report-only warns and still collects; "
          "blocking holds that product back",
          health_report.rc == 0 and all(health_report.collectors.get(p, {}).get("ok") for p in T.ORDER)
          and any(w.endswith("::comfyui: auxsays/_data/evidence_method_health.yml") for w in h_warn)
          and any(w.endswith("::comfyui: auxsays/_data/rejection_ledger.yml") for w in h_warn)
          and any(w.endswith("::comfyui: run log") for w in h_warn)
          and all("::comfyui: " in w for w in h_warn)
          and health_held.rc == 0
          and health_held.collectors.get("comfyui", {}).get("failure_reason") == "disclosure_hold"
          and all(health_held.collectors.get(p, {}).get("ok") for p in T.ORDER if p != "comfyui"),
          f"rc={health_report.rc}/{health_held.rc} {h_warn} {health_held.collectors.get('comfyui')} "
          f"{health_report.stderr[-300:]}")


def keys_for(T, keys: Keys):
    """The isolation suite's Keys shape, carrying this suite's throwaway keys."""
    k = T.Keys.__new__(T.Keys)
    k.priv, k.pub, k.sign_priv, k.sign_pub = keys.priv, keys.pub, keys.sign_priv, keys.sign_pub
    return k


if __name__ == "__main__":
    try:
        raise SystemExit(run_suite())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001 -- a crash is a failure, never a pass
        traceback.print_exc()
        print("CRASHED: no Results line")
        raise SystemExit(2)
