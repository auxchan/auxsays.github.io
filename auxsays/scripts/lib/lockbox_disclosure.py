"""Disclosure checks: find readable copies of locked code before, or soon after, they are published.

Once a module is locked its plaintext must not reach the public repository in any form: whole,
reformatted, renamed, excerpted, with its constants moved into a data file, or base64 or hex encoded.
This module builds fingerprints of the locked modules IN MEMORY, from the decrypted source (or from
the plaintext file while a module is in shadow), and looks for them in text. Fingerprints are never
written, printed or pickled, and never turned into a hash that leaves the process: a published hash
of a line would confirm a guessed line.

Four detectors, each with its own fingerprints:
  shingle   every three consecutive normalised lines (whitespace collapsed, blank and comment-only
            lines dropped) that are not boilerplate;
  kgram     winnowed k-grams of the token stream with every identifier, string and number made
            canonical, so renaming, reformatting and comment changes do not hide a copy; a scanned
            unit counts only once it matches enough of one module's k-grams;
  constant  every string constant of 16 or more characters in the module's syntax tree (regular
            expressions included), compared with quotes and backslashes removed and whitespace
            collapsed, so a constant moved into YAML or JSON is still found. A label-shaped constant
            (one word of letters, digits, `_ . : -`, such as a reason code) is not fingerprinted: a
            module writes its own fixed labels into the records it produces, and those are output by
            design, not a copy of the code;
  encoded   base64 and hex runs of 64 or more characters, decoded and scanned again with the three
            above.
Anything already public when the module was locked (the baseline) is removed from every detector:
it is not a disclosure. The merge path and the detection scan take the baseline from the tree at the
lock watermark on main's own first-parent history (never from a candidate's history, which its author
controls); the collection runner takes it from the checked-out commit, which is public already (a
copy that is already on main is the detection scan's to find).

Known limits (each would need a detector of its own): an excerpt with every name changed and no
constant long enough to fingerprint; compressed text (gzip, then base64); hex split by spaces;
constants used as JSON object keys (YAML keys are read).

What is read: every file, except the encrypted bundle (`*.lbx` under lockbox_data/) and the own file of
a module in shadow (public by design until it is locked). The own file of a LOCKED module is read in
full, like any plaintext under lockbox_data/: the likeliest accident is the plaintext coming back where
it was (a revert, or a modify/delete conflict resolved by keeping the file).

A hit is reported as WHERE only: a path, a commit and fingerprint ids. An id is a detector name and
two ordinals (`constant-1-4`: the first module's fourth constant), never derived from content.

Data files (YAML, JSON, Markdown front matter) skip declared provenance fields: titles, excerpts and
URLs, which hold what users or sources wrote (users legitimately write the phrases the locked code looks
for). Nothing else is skipped: the spans a matcher accepted (`matched_text`, `update_link_evidence`)
are what the code derived, so they are read.

Report-only is the default. A locked module whose hits should hold output is listed in the trust
file's optional `disclosure_blocking`; with an empty trust file there are no fingerprints and every
check here does nothing. Before a module is ever listed there, two things must hold: every layer has
reported 0 hits for it through its 8 shadow cycles, and the monitoring card shows a product held back
by a disclosure hold with its own wording (today such a product renders with the "code could not be
loaded" wording, because the card may not read the raw `blocked_reason`).
"""
from __future__ import annotations

import ast
import base64
import binascii
import builtins
import json
import keyword
import re
import subprocess
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Iterable, Iterator, NamedTuple

DETECTORS = ("shingle", "kgram", "constant", "encoded")
SHINGLE_LINES = 3
SHINGLE_MIN_CHARS = 60      # the three lines together
SHINGLE_DISTINCT_CHARS = 28  # at least one of them, and not an import
KGRAM = 18
WINDOW = 6
KGRAM_MIN_MATCHES = 40      # distinct k-gram fingerprints of one module in one scanned unit
CONSTANT_MIN_CHARS = 16
CONSTANT_MIN_NORMALISED = 14
ENCODED_MIN_CHARS = 64
MAX_SCAN_BYTES = 64 * 1024 * 1024

# Data-file fields that carry what a user or a source wrote (titles, excerpts, URLs), never what the
# collector derived.
PROVENANCE_FIELDS = frozenset({
    "title", "excerpt", "url", "link", "href", "permalink",
    "report_title", "report_excerpt", "report_text_excerpt", "parent_title", "listing_card_title",
    "source_url",
})
PROVENANCE_SUFFIXES = ("_title", "_url", "_excerpt")
DATA_SUFFIXES = (".yml", ".yaml", ".json", ".md", ".markdown")
TRUST_REL = "auxsays/scripts/lib/lockbox_trust.json"
_LABEL = re.compile(r"[A-Za-z0-9_.:-]+\Z")

_KEY_LINE = re.compile(r"^( *)(- +)?(['\"]?)([A-Za-z_][\w.-]*)\3 *:(?: |$)(.*)")
_TOKEN = re.compile(r"""(?P<s>[rRbBuUfF]{0,2}(?:'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"))"""
                    r"|(?P<c>\#[^\n]*)|(?P<i>[A-Za-z_]\w*)|(?P<n>\d[\w.]*)|(?P<p>[^\s\w])")
_ENCODED = re.compile(r"(?:[A-Za-z0-9+/_-]{20,}={0,2}[ \t]*\r?\n[ \t]*)*[A-Za-z0-9+/_-]{20,}={0,2}")
_HEX = re.compile(r"[0-9a-fA-F]+")
_IMPORT = re.compile(r"(?:from \S+ )?import ")
_KEPT_WORDS = frozenset(keyword.kwlist) | frozenset(n for n in dir(builtins) if not n.startswith("_"))


class Hit(NamedTuple):
    """Where fingerprints were found. Nothing here says what was found."""
    path: str
    commit: str
    found: Counter
    blocking: bool


def is_provenance(field: str) -> bool:
    f = field.lower()
    return f in PROVENANCE_FIELDS or f.endswith(PROVENANCE_SUFFIXES)


def is_label(constant: str) -> bool:
    """A normalised constant that is one word of letters, digits and `_ . : -`: a reason code or other
    fixed label, written into records by design."""
    return _LABEL.match(constant) is not None


# ------------------------------------------------------------------------------- what is scanned
def _yaml_lines(lines: list[str]) -> list[str]:
    """The lines of a YAML document without the values of provenance fields (continuation lines,
    folded and block scalars included). Line-based, so a huge data file costs one pass."""
    out: list[str] = []
    skip_at: int | None = None
    skip_list = False
    for line in lines:
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if skip_at is not None:
            if not stripped or indent > skip_at:
                continue
            if indent == skip_at and skip_list and stripped.startswith("- ") and not _KEY_LINE.match(line):
                continue
            skip_at = None
        m = _KEY_LINE.match(line)
        if m and is_provenance(m.group(4)):
            skip_at = len(m.group(1)) + len(m.group(2) or "")
            skip_list = not m.group(5).strip()
            continue
        out.append(line)
    return out


def _json_lines(doc, out: list[str]) -> None:
    if isinstance(doc, dict):
        for key, value in doc.items():
            if not is_provenance(str(key)):
                _json_lines(value, out)
    elif isinstance(doc, list):
        for value in doc:
            _json_lines(value, out)
    elif isinstance(doc, str):
        out.extend(doc.splitlines())


def data_view(path: str, text: str) -> list[str]:
    """The lines of ``text`` a disclosure scan reads: all of them, except the values of provenance
    fields in YAML, JSON and Markdown front matter."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".json":
        out: list[str] = []
        try:
            _json_lines(json.loads(text), out)
        except (ValueError, RecursionError):  # not JSON, or nested too deeply to walk: read every line
            return text.splitlines()
        return out
    lines = text.splitlines()
    if suffix in (".yml", ".yaml"):
        return _yaml_lines(lines)
    if suffix in (".md", ".markdown", ".html") and lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), None)
        if end is not None:
            return lines[:1] + _yaml_lines(lines[1:end]) + lines[end:]
    return lines


def added_view(path: str, before: str | None, after: str) -> list[str]:
    """The scanned lines of ``after`` that ``before`` does not have (as a multiset), in order: what a
    change adds. A line moved or kept is not new; a line written twice where it was once is."""
    seen = Counter(data_view(path, before)) if before else Counter()
    out = []
    for line in data_view(path, after):
        if seen[line] > 0:
            seen[line] -= 1
        else:
            out.append(line)
    return out


# ------------------------------------------------------------------------------- normalisation
def _norm_line(line: str) -> str:
    s = " ".join(line.split())
    return "" if s.startswith("#") else s


def _norm_lines(lines: Iterable[str]) -> list[str]:
    return [n for n in map(_norm_line, lines) if n]


def _norm_constant(value: str) -> str:
    return " ".join(value.replace("\\", "").replace('"', "").replace("'", "").split())


_CANON: dict[str, str] = {}


def _canon_word(word: str) -> str:
    """One character per token kind: identifiers become `I`; keywords and builtins keep their own."""
    if word not in _KEPT_WORDS:
        return "I"
    ch = _CANON.get(word)
    if ch is None:
        ch = _CANON[word] = chr(0xE000 + len(_CANON))
    return ch


def _canonical(text: str) -> str:
    out = []
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        if kind == "s":
            out.append("S")
        elif kind == "i":
            out.append(_canon_word(m.group()))
        elif kind == "n":
            out.append("N")
        elif kind == "p":
            out.append(m.group())
    return "".join(out)


def _shingle_worthy(lines: list[str]) -> bool:
    if sum(map(len, lines)) < SHINGLE_MIN_CHARS:
        return False
    return any(len(ln) >= SHINGLE_DISTINCT_CHARS and not _IMPORT.match(ln) for ln in lines)


def _module_constants(source: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            value = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
            if len(value) >= CONSTANT_MIN_CHARS:
                found.append((getattr(node, "lineno", 0), getattr(node, "col_offset", 0), value))
    return [v for _l, _c, v in sorted(found, key=lambda t: (t[0], t[1]))]


# --------------------------------------------------------------------------------- fingerprints
class Fingerprints:
    """In-memory fingerprints of the locked modules. Never serialised: no pickling, and its repr says
    only how many there are.

    ``modules`` is ``[(module name, scripts-relative path, source text)]``; one name may come more than
    once, one entry per version (main's and a release's new one). ``baseline`` is ``[(path, text)]``
    already public when the modules were locked: whatever it matches is removed. ``blocking`` names the
    modules whose hits hold output; every other hit is report-only. ``shadow`` names the modules in
    shadow and locked nowhere: only their own files are public by design and never read."""

    def __init__(self, modules: Iterable[tuple[str, str, str]], baseline: Iterable[tuple[str, str]] = (),
                 blocking: Iterable[str] = (), shadow: Iterable[str] = ()):
        mods = sorted(modules, key=lambda m: m[1])
        self.names = tuple(dict.fromkeys(m[0] for m in mods))
        self.path_of = {m[0]: "auxsays/scripts/" + m[1] for m in mods}
        self.paths = frozenset("auxsays/scripts/" + m[1] for m in mods)
        shadow = set(shadow)
        self.open_paths = frozenset("auxsays/scripts/" + m[1] for m in mods if m[0] in shadow)
        blocking = set(blocking)
        self.blocking = frozenset(i + 1 for i, m in enumerate(mods) if m[0] in blocking)
        self._shingles: dict[int, str] = {}
        self._kgrams: dict[int, list[str]] = {}
        self._kgram_module: dict[str, int] = {}
        self._constants: list[tuple[str, str]] = []
        for ordinal, (_name, _path, source) in enumerate(mods, start=1):
            self._add_module(ordinal, source)
        removed = set()
        for path, text in baseline:
            removed.update(self._raw(data_view(path, text)))
        self._drop(removed)

    # never let the fingerprints leave the process
    def __repr__(self) -> str:
        return f"<Fingerprints of {len(self.names)} module(s): {len(self)} fingerprint(s)>"

    def __reduce__(self):
        raise TypeError("disclosure fingerprints are never serialised")

    def __len__(self) -> int:
        return len(self._shingles) + len(self._kgram_module) + len(self._constants)

    def __bool__(self) -> bool:
        return len(self) > 0

    def _add_module(self, m: int, source: str) -> None:
        lines = _norm_lines(source.splitlines())
        n = 0
        for i in range(len(lines) - SHINGLE_LINES + 1):
            tri = lines[i:i + SHINGLE_LINES]
            key = hash(tuple(tri))
            if _shingle_worthy(tri) and key not in self._shingles:
                n += 1
                self._shingles[key] = f"shingle-{m}-{n}"
        canon = _canonical(source)
        hashes = [hash(canon[i:i + KGRAM]) for i in range(len(canon) - KGRAM + 1)]
        n = 0
        picked: set[int] = set()
        for i in range(max(0, len(hashes) - WINDOW + 1)):
            window = hashes[i:i + WINDOW]
            low = min(window)
            j = i + max(k for k, h in enumerate(window) if h == low)
            if j in picked:
                continue
            picked.add(j)
            n += 1
            fid = f"kgram-{m}-{n}"
            self._kgrams.setdefault(hashes[j], []).append(fid)
            self._kgram_module[fid] = m
        n = 0
        seen: set[str] = set()
        for value in _module_constants(source):
            norm = _norm_constant(value)
            if is_label(norm):  # a fixed output label the module writes into records by design
                continue
            if len(norm) >= CONSTANT_MIN_NORMALISED and norm not in seen:
                seen.add(norm)
                n += 1
                self._constants.append((f"constant-{m}-{n}", norm))

    def _drop(self, ids: set[str]) -> None:
        if not ids:
            return
        self._shingles = {k: v for k, v in self._shingles.items() if v not in ids}
        self._kgrams = {k: kept for k, v in self._kgrams.items() if (kept := [f for f in v if f not in ids])}
        self._kgram_module = {f: m for f, m in self._kgram_module.items() if f not in ids}
        self._constants = [(f, c) for f, c in self._constants if f not in ids]

    def _raw(self, lines: list[str], depth: int = 0) -> Counter:
        """Every fingerprint occurrence in ``lines``, before the k-gram threshold."""
        found: Counter = Counter()
        if not self:
            return found
        norm = _norm_lines(lines)
        if self._shingles:
            for i in range(len(norm) - SHINGLE_LINES + 1):
                fid = self._shingles.get(hash(tuple(norm[i:i + SHINGLE_LINES])))
                if fid:
                    found[fid] += 1
        text = "\n".join(lines)
        if self._kgrams:
            canon = _canonical(text)
            for i in range(len(canon) - KGRAM + 1):
                fids = self._kgrams.get(hash(canon[i:i + KGRAM]))
                if fids:
                    for fid in fids:
                        found[fid] += 1
        if self._constants:
            hay = _norm_constant(text)
            for fid, const in self._constants:
                count = hay.count(const)
                if count:
                    found[fid] += count
        if depth == 0:
            for decoded in _decoded_runs(text):
                for fid, count in self._raw(decoded.splitlines(), depth + 1).items():
                    found["encoded-" + fid] += count
        return found

    def _threshold(self, found: Counter) -> Counter:
        per_module: Counter = Counter()
        for fid in found:
            base = fid[len("encoded-"):] if fid.startswith("encoded-") else fid
            if base.startswith("kgram-"):
                per_module[(fid.startswith("encoded-"), self._kgram_module.get(base))] += 1
        out: Counter = Counter()
        for fid, count in found.items():
            base = fid[len("encoded-"):] if fid.startswith("encoded-") else fid
            if base.startswith("kgram-") and \
                    per_module[(fid.startswith("encoded-"), self._kgram_module.get(base))] < KGRAM_MIN_MATCHES:
                continue
            out[fid] = count
        return out

    def scan_lines(self, lines: list[str]) -> Counter:
        """Fingerprint id -> occurrences in these lines. Empty when nothing matches."""
        if not self or not lines:
            return Counter()
        return self._threshold(self._raw(lines))

    def scan(self, path: str, text: str) -> Counter:
        return self.scan_lines(data_view(path, text))

    def scan_change(self, path: str, before: str | None, after: str) -> Counter:
        return self.scan_lines(added_view(path, before, after))

    def blocks(self, found: Counter) -> bool:
        """True when any hit belongs to a module whose hits hold output."""
        return any(int(fid.rsplit("-", 2)[-2]) in self.blocking for fid in found)

    def excluded(self, path: str, open_paths: frozenset | None = None) -> bool:
        """True for a path never read: the bundle, and the own file of a module in shadow (or of
        ``open_paths`` when given: the modules in shadow at one commit)."""
        return excluded_path(self.open_paths if open_paths is None else open_paths, path)

    def scan_file_change(self, path: str, before: str | None, after: str) -> Counter:
        """What a change to ``path`` adds; the own file of a module that is not in shadow is read whole,
        since any plaintext there is a copy, whether it was added now or kept."""
        if path.replace("\\", "/") in self.paths:
            return self.scan(path, after)
        return self.scan_change(path, before, after)

    def hit(self, path: str, commit: str, found: Counter) -> Hit:
        return Hit(path, commit, found, self.blocks(found))


def _decoded_runs(text: str) -> Iterator[str]:
    for m in _ENCODED.finditer(text):
        run = "".join(m.group().split())
        if len(run) < ENCODED_MIN_CHARS:
            continue
        blobs = []
        if _HEX.fullmatch(run) and len(run) % 2 == 0:
            blobs.append(bytes.fromhex(run))
        body = run.rstrip("=").replace("-", "+").replace("_", "/")
        try:
            blobs.append(base64.b64decode(body + "=" * (-len(body) % 4), validate=True))
        except (binascii.Error, ValueError):
            pass
        for blob in blobs:
            if b"\0" in blob[:4096]:
                continue
            decoded = blob.decode("utf-8", "ignore")
            if len(decoded.strip()) >= CONSTANT_MIN_CHARS:
                yield decoded


# ------------------------------------------------------------------------------------- reporting
def describe(found: Counter, limit: int = 6) -> str:
    """The ids of a scan result, for a log line: ordinals only, never text or a hash."""
    ids = sorted(found, key=lambda f: (f.split("-")[0], [int(x) for x in re.findall(r"\d+", f)]))
    shown = ", ".join(ids[:limit])
    return shown + (f" (+{len(ids) - limit} more)" if len(ids) > limit else "")


def report_line(hit: Hit) -> str:
    """One hit as a log line: where, and which fingerprint ids. Never what matched."""
    where = f" @ {hit.commit[:12]}" if hit.commit else ""
    return f"{hit.path}{where}: {describe(hit.found)}"


def is_bundle(path: str) -> bool:
    """An encrypted blob of the bundle: `*.lbx` under lockbox_data/. Nothing else there is skipped."""
    p = "/" + path.replace("\\", "/")
    return p.endswith(".lbx") and "/lockbox_data/" in p


def excluded_path(open_paths: Iterable[str], path: str) -> bool:
    """Paths a scan never reads: the bundle and ``open_paths``, the own files of modules in shadow
    (public by design until locked). A locked module's own file is read: plaintext there is a copy."""
    return is_bundle(path) or path.replace("\\", "/") in open_paths


def baseline_skip(module_paths: Iterable[str], path: str) -> bool:
    """What a baseline never takes in: every module's own file (public while in shadow, and the
    whole module) and everything under lockbox_data/."""
    p = path.replace("\\", "/")
    return p in module_paths or "/lockbox_data/" in "/" + p


def trust_state(repo: Path, rev: str) -> tuple[set[str], set[str]]:
    """(locked, shadow) names in the trust file at ``rev``; both empty when it is absent or unreadable
    (so nothing is open there)."""
    text = blob_text(repo, rev, TRUST_REL)
    try:
        t = json.loads(text) if text is not None else {}
        return set(t.get("locked_modules") or []), set(t.get("shadow_modules") or [])
    except (ValueError, AttributeError, TypeError):
        return set(), set()


def open_paths_at(fp: "Fingerprints", repo: Path, *revs: str) -> frozenset:
    """The own files of the modules in shadow, and locked nowhere, in the trust file at every one of
    ``revs``: what a commit made while a module was in shadow may carry without being a disclosure.
    A commit that brings plaintext back after the lock (its parent has the module locked) is read."""
    names = None
    for rev in revs:
        locked, shadow = trust_state(repo, rev)
        names = (shadow - locked) if names is None else names & (shadow - locked)
    return frozenset(fp.path_of[n] for n in names or () if n in fp.path_of)


def text_of(data: bytes) -> str | None:
    """The text of a file, or None for one a scan does not read (binary or too large)."""
    if len(data) > MAX_SCAN_BYTES or b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")


# ------------------------------------------------------------------------------- building them
def module_path(name: str, scripts_dir: Path) -> str:
    """The scripts-relative file of a module name: a package's __init__.py when that exists."""
    rel = name.replace(".", "/")
    return f"{rel}/__init__.py" if (Path(scripts_dir) / rel / "__init__.py").exists() else f"{rel}.py"


def finder_modules(finder, scripts_dir: Path) -> tuple[list[tuple[str, str, str]], list[str]]:
    """(modules, names that could not be read) for a lock-box finder: a locked module (or a shadow
    module the finder serves) from its verified, decrypted source; a shadow module that is not served
    from its plaintext file. Nothing is printed and nothing is written."""
    modules, unreadable = [], []
    for name in sorted(finder.locked | finder.shadow):
        try:
            if finder.serves(name):
                src, _real = finder.plaintext_for(name)
                path = finder._verified_manifest(name)["modules"][name]["path"]
            else:
                path = module_path(name, scripts_dir)
                src = (Path(scripts_dir) / path).read_bytes()
        except Exception:  # noqa: BLE001 -- a LockboxError or an unreadable file; the name is enough
            unreadable.append(name)
            continue
        modules.append((name, path, src.decode("utf-8", "replace")))
    return modules, unreadable


def _git(repo: Path, *args: str, data: bytes | None = None) -> bytes:
    proc = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(repo), *args], input=data,
                          capture_output=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed ({proc.returncode})")
    return proc.stdout


def lock_watermark(repo: Path, names: Iterable[str], rev: str = "HEAD",
                   trust_rel: str = TRUST_REL) -> str | None:
    """The oldest commit on ``rev``'s first-parent history (main's own line) whose trust file lists any
    of ``names`` (locked or shadow): the moment they stopped being ordinary public code. Only that line
    is walked, so a commit carried in by a pull request (of any date, through any merge) can never be
    taken as the watermark. None in a shallow clone (the true first commit may be missing) or when no
    commit lists them."""
    names = set(names)
    try:
        if _git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
            return None
        shas = _git(repo, "log", "--first-parent", "--reverse", "--format=%H", rev, "--", trust_rel).decode().split()
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None
    for sha in shas:
        try:
            t = json.loads(_git(repo, "show", f"{sha}:{trust_rel}"))
            listed = set(t.get("locked_modules") or []) | set(t.get("shadow_modules") or [])
        except (RuntimeError, ValueError, AttributeError, TypeError):
            continue
        if listed & names:
            return sha
    return None


def tree_texts(repo: Path, rev: str, skip=lambda _p: False) -> Iterator[tuple[str, str]]:
    """(path, text) of every readable text blob in the tree of ``rev``."""
    listing = _git(repo, "ls-tree", "-r", "-z", "--full-tree", rev).split(b"\0")
    entries = []
    for item in listing:
        if not item:
            continue
        meta, _tab, path = item.partition(b"\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == b"blob":
            p = path.decode("utf-8", "replace")
            if not skip(p):
                entries.append((p, parts[2]))
    if not entries:
        return
    out = _git(repo, "cat-file", "--batch", data=b"".join(sha + b"\n" for _p, sha in entries))
    pos = 0
    for p, _sha in entries:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        size = int(header[2]) if len(header) == 3 else 0
        data = out[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
        text = text_of(data)
        if text is not None:
            yield p, text


def blob_text(repo: Path, rev: str, path: str) -> str | None:
    """The text of ``path`` at ``rev``; None when it is absent there, binary or too large."""
    try:
        return text_of(_git(repo, "show", f"{rev}:{path}"))
    except RuntimeError:
        return None


def changed_paths(repo: Path, base: str, head: str) -> list[str]:
    """Every path ``head`` changes against ``base``. Rename detection is off, so a file moved and
    edited is read as a new file, never as a rename whose content goes unread."""
    out = _git(repo, "diff", "--no-renames", "--name-only", "-z", base, head, "--")
    return [p.decode("utf-8", "replace") for p in out.split(b"\0") if p]


def scan_range(fp: Fingerprints, repo: Path, base: str, head: str, *, open_paths: frozenset | None = None,
               module_files: bool = False) -> tuple[list[Hit], int]:
    """(hits, files read) for what ``head`` adds against ``base``: each changed file's new lines, and a
    module's own file (unless open: in shadow) whole. ``open_paths`` replaces the modules in shadow
    for this range (see open_paths_at). With ``module_files`` a module's own file present at ``head``
    is read even when the range does not change it (the merge path: a lock that keeps the plaintext)."""
    hits, read = [], 0
    paths = changed_paths(repo, base, head)
    if module_files:
        paths += [p for p in sorted(fp.paths) if p not in paths]
    for path in paths:
        if fp.excluded(path, open_paths):
            continue
        after = blob_text(repo, head, path)
        if after is None:  # deleted, absent, binary or too large
            continue
        read += 1
        found = fp.scan_file_change(path, blob_text(repo, base, path), after)
        if found:
            hits.append(fp.hit(path, head, found))
    return hits, read


def scan_tree(fp: Fingerprints, repo: Path, rev: str) -> tuple[list[Hit], int]:
    """(hits, files read) for every readable file in the tree of ``rev``."""
    hits, read = [], 0
    for path, text in tree_texts(repo, rev, fp.excluded):
        read += 1
        found = fp.scan(path, text)
        if found:
            hits.append(fp.hit(path, rev, found))
    return hits, read


def baseline_texts(repo: Path, names: Iterable[str], skip=lambda _p: False,
                   rev: str = "HEAD") -> list[tuple[str, str]]:
    """What was public when the modules were locked: the tree at the lock watermark on ``rev``'s
    first-parent history, without ``skip`` (the modules' own files). Empty when the watermark cannot
    be read (a shallow clone), so a scan then reports more, never less."""
    watermark = lock_watermark(repo, names, rev)
    if watermark is None:
        return []
    return list(tree_texts(repo, watermark, skip))


def checkout_baseline(repo: Path, module_paths: Iterable[str]) -> list[tuple[str, str]]:
    """The collection runner's baseline: the tree of the checked-out commit, which is public already,
    without the modules' own files and lockbox_data/. Empty when it cannot be read (reports more,
    never less)."""
    paths = frozenset(module_paths)
    try:
        return list(tree_texts(repo, "HEAD", lambda p: baseline_skip(paths, p)))
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return []
