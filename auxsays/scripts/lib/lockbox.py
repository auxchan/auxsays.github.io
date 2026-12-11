"""Encrypted production modules: a signed, freshly randomised bundle and the import hook that reads it.

A module named in ``lib/lockbox_trust.json`` as locked has no plaintext file in this repository.
Its source lives in ``auxsays/scripts/lockbox_data/`` as one encrypted blob per module, listed in a
signed ``MANIFEST.json``. This module verifies and decrypts a blob in memory on first import.

Construction (one blob per module, holding source, never bytecode):
  * HPKE base mode (RFC 9180): DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, ChaCha20-Poly1305, from the
    pinned ``cryptography``. Every seal draws a fresh ephemeral key inside HPKE; nothing is derived
    from the source or a commit, so the same source never seals to the same bytes.
  * The HPKE ``info`` binds the domain, the decryption key id and the module path, so a blob cannot be
    moved to another module.
  * The plaintext is ``salt(32 random bytes) || source``. The manifest records a SALTED source digest,
    so a published digest cannot confirm a guessed source.
  * ``MANIFEST.json`` (canonical JSON) is signed with Ed25519 by a separate signing key that never
    reaches this repository. The public verification keys, the release floor, the supported formats
    and the module lists are in the trust file, not the manifest.

Load order, per module: signature over the raw manifest bytes -> strict schema -> format, release
floor and module set -> ciphertext sha256 -> key id -> decrypt -> salted source digest -> compile.
Unsigned bytes are never parsed.

Failure is one exception, ``LockboxError`` (a RuntimeError, never an ImportError, so no
``except ImportError`` fallback can swallow it), whose message is ``lockbox:<code>[:<module>]`` and
nothing else: no key, ciphertext, source or path. Under CI the runner sets
``AUXSAYS_LOCKBOX_CI_SENTINEL=1`` and names a per-suite file in ``AUXSAYS_LOCKBOX_SIDECAR``; every
LockboxError then appends ``<code> <module>`` to that file when it is created, whether or not
anything catches it, so a suite whose own code swallows the error still cannot pass silently.
Both are read once, when this module is imported, so a suite that later empties its environment
does not switch recording off.

With the trust file as shipped (no locked and no shadow modules, no blobs) ``install()`` adds no
import hook and nothing here changes how any module is found or read.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.abc
import importlib.machinery
import json
import os
import re
import sys
import warnings
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = SCRIPTS_DIR / "lockbox_data"
TRUST_FILE = SCRIPTS_DIR / "lib" / "lockbox_trust.json"

FORMAT_VERSION = 2
MAGIC = b"AUXLBX\x02\x00"
SIG_DOMAIN = b"auxsays-lockbox-manifest/v2\x00"
INFO_DOMAIN = b"auxsays-lockbox-blob/v2\x00"
SRC_DOMAIN = b"auxsays-lockbox-src/v2\x00"
KEYID_DOMAIN = b"auxsays-lockbox-keyid/v2\x00"
MANIFEST, SIGFILE = "MANIFEST.json", "MANIFEST.sig"

KEY_ENV = "AUXSAYS_LOCKBOX_KEY"
KEY_ENV_NEXT = "AUXSAYS_LOCKBOX_KEY_NEXT"
PLAINTEXT_ENV = "AUXSAYS_LOCKBOX_PLAINTEXT_DIR"
SHADOW_FORCE_ENV = "AUXSAYS_LOCKBOX_SHADOW_FORCE"
SENTINEL_ENV = "AUXSAYS_LOCKBOX_CI_SENTINEL"
SIDECAR_ENV = "AUXSAYS_LOCKBOX_SIDECAR"
KEY_ENVS = (KEY_ENV, KEY_ENV_NEXT)
# The CI record switch is read ONCE, when this module is first imported (lib/__init__ imports it
# before any suite code that imports lib runs). A suite that later clears, filters or rewrites its
# environment therefore cannot turn recording off for the rest of its run.
_CI_SIDECAR = (os.environ.get(SIDECAR_ENV) or None) if os.environ.get(SENTINEL_ENV) == "1" else None

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_KID = re.compile(r"[0-9a-f]{16}\Z")
_PATH = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_]*/)*[A-Za-z_][A-Za-z0-9_]*\.py\Z")
_TRUST_KEYS = {"verify_keys", "release_floor", "formats", "locked_modules", "shadow_modules"}
_PRODUCT_KEY = "product_modules"  # optional; see parse_trust
_BLOCKING_KEY = "disclosure_blocking"  # optional; see parse_trust
_OPTIONAL_KEYS = {_PRODUCT_KEY, _BLOCKING_KEY}
_MANIFEST_KEYS = {"format", "release", "key_id", "sig_key_id", "private_commit", "rollback_of", "modules"}
_ENTRY_KEYS = {"path", "is_package", "blob", "blob_sha256", "source_digest"}

CODES = frozenset({
    "key_missing", "key_invalid", "key_mismatch", "bad_signature", "unknown_sig_key",
    "manifest_malformed", "format_unsupported", "release_below_floor", "module_set_mismatch",
    "blob_missing", "blob_digest_mismatch", "decrypt_failed", "source_digest_mismatch",
    "compile_failed", "trust_malformed", "plaintext_mode_refused", "import_failed",
})


class LockboxError(RuntimeError):
    """A locked module could not be loaded. Sanitised: a code and a module name, nothing else."""

    def __init__(self, code: str, module: str | None = None):
        if code not in CODES:
            raise ValueError(f"unknown lockbox code {code!r}")
        self.code, self.module = code, module
        super().__init__(f"lockbox:{code}" + (f":{module}" if module else ""))
        _RAISED.append(code)
        _record(code, module)


# The code of every LockboxError this process has raised, in order, caught or not. The collection
# runner compares it before and after a product runs, so a collector that catches the error itself
# still fails that product instead of reporting a run its locked code never made.
_RAISED: list[str] = []


def raised_count() -> int:
    return len(_RAISED)


def raised_since(mark: int) -> str | None:
    """The first code raised after ``len(_RAISED) == mark``, or None."""
    return _RAISED[mark] if len(_RAISED) > mark else None


def _record(code: str, module: str | None) -> None:
    """Append ``<code> <module>`` to the CI sidecar. Best effort by design, and never raises.

    The runner creates the file before the suite starts, with a first line holding a random nonce,
    and remembers which file it was. A sidecar that is gone, replaced, truncated or missing that
    line afterwards reads as a ``sidecar_removed`` record, so deleting or emptying it does not erase
    what was written here. It is not a boundary against code that reads the file and rewrites it in
    place: that code runs in this process, and the protected validator is the backstop for it.

    The switch and the file name are the ones captured at import (``_CI_SIDECAR``), not the
    environment as it is now."""
    target = _CI_SIDECAR
    if not target:
        return
    try:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(f"{code} {module or '-'}\n")
    except OSError:
        pass


def _ci_switch_env() -> dict:
    """The CI record switch as captured at import, for a child process. A suite that wiped or rebuilt
    its environment after the import still hands its children the runner's sidecar, so a child's
    error is recorded too. Empty outside CI, so a child's environment is then exactly what it was."""
    return {SENTINEL_ENV: "1", SIDECAR_ENV: _CI_SIDECAR} if _CI_SIDECAR else {}


# ------------------------------------------------------------------------------------- primitives
def _suite():
    from cryptography.hazmat.primitives import hpke
    return hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)


def _raw_public(private_key) -> bytes:
    from cryptography.hazmat.primitives import serialization as s
    return private_key.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)


def key_id(public_raw: bytes) -> str:
    return hashlib.sha256(KEYID_DOMAIN + public_raw).hexdigest()[:16]


def _info(kid: str, path: str) -> bytes:
    return INFO_DOMAIN + kid.encode("ascii") + b"\x00" + path.encode("utf-8")


def source_digest(salt: bytes, source: bytes) -> str:
    return hashlib.sha256(SRC_DOMAIN + salt + source).hexdigest()


def seal(recipient_public_raw: bytes, path: str, source: bytes) -> tuple[bytes, str]:
    """(blob, salted source digest). Fresh HPKE ephemeral key and fresh salt on every call."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    salt = os.urandom(32)
    ct = _suite().encrypt(salt + source, X25519PublicKey.from_public_bytes(recipient_public_raw),
                          info=_info(key_id(recipient_public_raw), path))
    return MAGIC + ct, source_digest(salt, source)


def unseal(private_raw: bytes, path: str, blob: bytes, module: str) -> tuple[bytes, bytes]:
    """(salt, source). Any failure is ``decrypt_failed``, raised outside the except block so no
    exception context points at the cryptography internals."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    out = None
    try:
        if blob[:len(MAGIC)] == MAGIC:
            private = X25519PrivateKey.from_private_bytes(private_raw)
            out = _suite().decrypt(blob[len(MAGIC):], private,
                                   info=_info(key_id(_raw_public(private)), path))
    except Exception:  # InvalidTag, ValueError (bad length or point)
        out = None
    if out is None or len(out) < 32:
        raise LockboxError("decrypt_failed", module)
    return out[:32], out[32:]


def keygen_decrypt() -> tuple[bytes, bytes]:
    """(private raw, public raw) X25519. For tests and the private release side; never run here."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    k = X25519PrivateKey.generate()
    return k.private_bytes(s.Encoding.Raw, s.PrivateFormat.Raw, s.NoEncryption()), _raw_public(k)


def keygen_sign() -> tuple[bytes, bytes]:
    """(private raw, public raw) Ed25519."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k = Ed25519PrivateKey.generate()
    return (k.private_bytes(s.Encoding.Raw, s.PrivateFormat.Raw, s.NoEncryption()),
            k.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw))


# ----------------------------------------------------------------------------- release (producer)
def module_name(path: str) -> tuple[str, bool]:
    parts = path[:-3].split("/")
    return (".".join(parts[:-1]), True) if parts[-1] == "__init__" else (".".join(parts), False)


def canonical(manifest: dict) -> bytes:
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"


def sign_manifest(manifest: dict, signing_private_raw: bytes) -> tuple[bytes, bytes]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    body = canonical(manifest)
    sig = Ed25519PrivateKey.from_private_bytes(signing_private_raw).sign(SIG_DOMAIN + body)
    doc = {"sig_key_id": manifest["sig_key_id"], "sig": base64.b64encode(sig).decode("ascii")}
    return body, (json.dumps(doc, sort_keys=True) + "\n").encode("ascii")


def write_bundle(out: Path, manifest: dict, blobs: dict[str, bytes], signing_private_raw: bytes) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.lbx"):
        old.unlink()
    for fn, data in blobs.items():
        (out / fn).write_bytes(data)
    body, sig = sign_manifest(manifest, signing_private_raw)
    (out / MANIFEST).write_bytes(body)
    (out / SIGFILE).write_bytes(sig)
    return manifest


def build_release(sources: dict[str, bytes], recipient_public_raw: bytes, signing_private_raw: bytes,
                  release: int, private_commit: str, out: Path) -> dict:
    """Seal ``{scripts-relative path: source bytes}`` into a signed bundle at ``out``."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sig_pub = _raw_public(Ed25519PrivateKey.from_private_bytes(signing_private_raw))
    modules, blobs = {}, {}
    for path in sorted(sources):
        name, is_pkg = module_name(path)
        blob, digest = seal(recipient_public_raw, path, sources[path].replace(b"\r\n", b"\n"))
        blobs[name + ".lbx"] = blob
        modules[name] = {"path": path, "is_package": is_pkg, "blob": name + ".lbx",
                         "blob_sha256": hashlib.sha256(blob).hexdigest(), "source_digest": digest}
    manifest = {"format": FORMAT_VERSION, "release": release, "key_id": key_id(recipient_public_raw),
                "sig_key_id": key_id(sig_pub), "private_commit": private_commit, "rollback_of": None,
                "modules": modules}
    return write_bundle(out, manifest, blobs, signing_private_raw)


def rollback_release(previous: Path, new_release: int, signing_private_raw: bytes, out: Path) -> dict:
    """Re-sign a previous bundle's ciphertext and digests unchanged under a NEW, higher release."""
    old = json.loads((previous / MANIFEST).read_bytes())
    if old["format"] != FORMAT_VERSION:
        raise ValueError("rollback target format is not readable by this loader")
    if new_release <= old["release"]:
        raise ValueError("a rollback takes a new, higher release number")
    manifest = dict(old, release=new_release, rollback_of=old["release"])
    blobs = {e["blob"]: (previous / e["blob"]).read_bytes() for e in old["modules"].values()}
    return write_bundle(out, manifest, blobs, signing_private_raw)


def gate_check(main_trust: dict, candidate_trust: dict, candidate_manifest: dict | None) -> list[str]:
    """Merge-time rule: the floor never decreases, the candidate bundle is exactly at its floor, and
    this loader reads its format. ``candidate_manifest`` None means the candidate ships no bundle."""
    errors = []
    if candidate_trust["release_floor"] < main_trust["release_floor"]:
        errors.append("floor_decreased")
    if candidate_manifest is None:
        if candidate_trust["locked_modules"] or candidate_trust["shadow_modules"]:
            errors.append("bundle_missing")
        return errors
    if candidate_manifest.get("release") != candidate_trust["release_floor"]:
        errors.append("release_not_at_floor")
    if candidate_manifest.get("format") not in candidate_trust["formats"]:
        errors.append("loader_cannot_read_bundle_format")
    return errors


# ----------------------------------------------------------------------------------- trust file
def parse_trust(raw: bytes) -> dict:
    """The trust file, strictly. Raises ValueError on anything but the exact shape.

    ``product_modules`` is the one optional key: ``{product id: [module names]}``, the locked or shadow
    modules each collected product needs. The collection runner loads them before that product
    fetches anything, so a product whose code cannot be loaded fails before it spends a request. Every
    name must be locked or shadow. Absent means no product needs one; it is returned as ``{}``.

    ``disclosure_blocking`` is the other optional key: the locked modules whose disclosure hits hold
    output (lib/lockbox_disclosure.py) instead of only being reported. Every name must be locked.
    Absent means every disclosure check is report-only; it is returned as ``[]``."""
    t = json.loads(raw.decode("utf-8"))
    if not isinstance(t, dict) or set(t) - _OPTIONAL_KEYS != _TRUST_KEYS:
        raise ValueError("trust file keys")
    if not isinstance(t["verify_keys"], dict) or not all(
            isinstance(k, str) and _KID.match(k) and isinstance(v, str) for k, v in t["verify_keys"].items()):
        raise ValueError("verify_keys")
    if type(t["release_floor"]) is not int or t["release_floor"] < 0:
        raise ValueError("release_floor")
    if not isinstance(t["formats"], list) or not all(type(f) is int for f in t["formats"]):
        raise ValueError("formats")
    for field in ("locked_modules", "shadow_modules"):
        names = t[field]
        if not isinstance(names, list) or not all(
                isinstance(n, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*", n)
                for n in names) or len(set(names)) != len(names):
            raise ValueError(field)
    if set(t["locked_modules"]) & set(t["shadow_modules"]):
        raise ValueError("a module is both locked and shadow")
    products = t.setdefault(_PRODUCT_KEY, {})
    served = set(t["locked_modules"]) | set(t["shadow_modules"])
    if not isinstance(products, dict) or not all(
            isinstance(p, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", p) and isinstance(names, list)
            and all(isinstance(n, str) and n in served for n in names) and len(set(names)) == len(names)
            for p, names in products.items()):
        raise ValueError(_PRODUCT_KEY)
    blocking = t.setdefault(_BLOCKING_KEY, [])
    if not isinstance(blocking, list) or not all(
            isinstance(n, str) and n in t["locked_modules"] for n in blocking) or len(set(blocking)) != len(blocking):
        raise ValueError(_BLOCKING_KEY)
    return t


def read_trust(path: Path = TRUST_FILE) -> dict | None:
    """The trust file, or None when it is unreadable or malformed (which callers treat as active)."""
    try:
        return parse_trust(Path(path).read_bytes())
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def protected_names(trust: dict | None) -> set[str] | None:
    """locked ∪ shadow; None for a malformed trust file (the caller must fail closed)."""
    if trust is None:
        return None
    return set(trust["locked_modules"]) | set(trust["shadow_modules"])


def lockbox_active(trust_file: Path = TRUST_FILE, data_dir: Path = DATA_DIR) -> bool:
    """True when anything is locked or shadowed, the trust file is malformed, or a blob exists."""
    names = protected_names(read_trust(trust_file))
    if names is None or names:
        return True
    try:
        return any(Path(data_dir).glob("*.lbx"))
    except OSError:
        return True


# --------------------------------------------------------------------------------------- loader
def _strict_manifest(m) -> bool:
    if not isinstance(m, dict) or set(m) != _MANIFEST_KEYS:
        return False
    if type(m["format"]) is not int or type(m["release"]) is not int or m["release"] < 1:
        return False
    if not (isinstance(m["key_id"], str) and _KID.match(m["key_id"])
            and isinstance(m["sig_key_id"], str) and _KID.match(m["sig_key_id"])
            and isinstance(m["private_commit"], str) and _HEX40.match(m["private_commit"])):
        return False
    if m["rollback_of"] is not None and (type(m["rollback_of"]) is not int
                                         or m["rollback_of"] >= m["release"]):
        return False
    if not isinstance(m["modules"], dict) or not m["modules"]:
        return False
    for name, e in m["modules"].items():
        if not isinstance(e, dict) or set(e) != _ENTRY_KEYS:
            return False
        if not (isinstance(e["path"], str) and _PATH.match(e["path"]) and type(e["is_package"]) is bool
                and module_name(e["path"]) == (name, e["is_package"]) and e["blob"] == name + ".lbx"
                and isinstance(e["blob_sha256"], str) and _HEX64.match(e["blob_sha256"])
                and isinstance(e["source_digest"], str) and _HEX64.match(e["source_digest"])):
            return False
    return True


def _drop_warnings(names) -> None:
    """Never show a warning issued by one of ``names``, at import or at any later call: its location
    line would print the module's <lockbox:...> name and its text could quote the module.

    Filtered by module name (what `warnings` matches a running frame against), so no other module's
    warnings change. Installed when the finder is made, before anything imports these modules: a
    filter added during an import made inside a caller's own ``warnings.catch_warnings()`` block would
    be discarded when that block ends, and every later call would warn again. The loader adds them
    again when it runs a module, for a finder that was itself made inside such a block (adding a
    filter that exists only moves it to the front)."""
    for name in sorted(names):
        warnings.filterwarnings("ignore", module=re.escape(name) + r"\Z")


def _drop_syntax_warnings() -> None:
    """Parsing locked source warns the way compiling it does, quoting the source and naming its line,
    and the parse happens in the caller (a source scan), outside anything the loader can wrap. So a
    process that holds locked code shows no syntax warning at all: added when the finder is made (so
    a caller's own catch_warnings block cannot discard it) and again when source is handed out.

    Scoped to what such a parse or compile is named: `<unknown>` (the name ast.parse and compile give
    text with no file) and `<lockbox:...>` (the loader's own compile). A syntax warning from any real
    file still shows."""
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=r"<unknown>\Z")
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=r"<lockbox:")


class _Loader(importlib.abc.Loader):
    """Deliberately not an InspectLoader: no get_source and no get_code."""

    def __init__(self, finder: "LockboxFinder", name: str):
        self._finder, self._name = finder, name

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        code, real = self._finder.code_for(self._name)
        module.__file__ = real
        # Its warnings were switched off when the finder was made (see _drop_warnings); switched off
        # again here in case that finder was made inside a caller's catch_warnings block.
        _drop_warnings({self._name})
        # A locked module that raises while it runs its own top level fails as `import_failed`, never as
        # the exception it raised: an ImportError would fall into an `except ImportError` fallback, and
        # any traceback would name the module's <lockbox:...> frames. That holds for every exception,
        # SystemExit and KeyboardInterrupt included, which would otherwise end the whole run and print
        # themselves. A locked import it makes keeps its own code. A module whose top level caught a
        # LockboxError (from a locked import it made) also fails, so it is never cached half-loaded for
        # the next product to find in sys.modules. Raised outside the except block, so nothing chains
        # to the original.
        mark = raised_count()
        failed = False
        try:
            exec(code, module.__dict__)
        except LockboxError:
            raise
        except BaseException:  # noqa: BLE001 -- replaced by a sanitised code below
            failed = True
        if failed or raised_count() != mark:
            raise LockboxError("import_failed", self._name)


class LockboxFinder(importlib.abc.MetaPathFinder):
    def __init__(self, scripts_dir: Path = SCRIPTS_DIR, data_dir: Path | None = None,
                 trust_file: Path | None = None):
        self.scripts_dir = Path(scripts_dir)
        self.data_dir = Path(data_dir) if data_dir else self.scripts_dir / "lockbox_data"
        trust_file = Path(trust_file) if trust_file else self.scripts_dir / "lib" / "lockbox_trust.json"
        # The key leaves the process environment here, so no child process inherits it by accident.
        popped = {k: os.environ.pop(k, None) for k in KEY_ENVS}
        self._key_env = {k: v for k, v in popped.items() if v}
        self._keys = list(self._key_env.values())  # primary first, then the rotation slot
        self._manifest: dict | None = None
        self._manifest_err: str | None = None
        self._trust = read_trust(trust_file)
        if self._trust is None:
            # Fail closed: claim every name that has a blob, only ever to refuse it, so a broken trust
            # file never turns a locked name into a ModuleNotFoundError an `except ImportError` hides.
            self._manifest_err = "trust_malformed"
            try:
                self.locked = {p.name[:-4] for p in self.data_dir.glob("*.lbx")}
            except OSError:
                self.locked = set()
            self.shadow: set[str] = set()
        else:
            self.locked = set(self._trust["locked_modules"])
            self.shadow = set(self._trust["shadow_modules"])
        _drop_warnings(self.locked | self.shadow)
        if self.locked or self.shadow:
            _drop_syntax_warnings()

    def child_env(self, base: dict | None = None) -> dict:
        """The one sanctioned way to hand the key to a child process."""
        env = dict(os.environ if base is None else base)
        env.update(_ci_switch_env())
        env.update(self._key_env)  # each value under the name it arrived in
        return env

    def product_modules(self, product_id: str) -> list[str]:
        """The modules ``product_id`` needs, from the trust file. With a malformed trust file the map is
        unknown, so nothing is listed: a product that never touches locked code still runs, and one that
        does fails when it imports it (the runner also fails a product whose own code caught that error),
        at the cost of the requests it made before the import."""
        if self._trust is None:
            return []
        return list(self._trust[_PRODUCT_KEY].get(product_id, ()))

    def disclosure_blocking(self) -> frozenset[str]:
        """Locked modules whose disclosure hits hold output; empty (report-only) on a malformed trust."""
        return frozenset(self._trust[_BLOCKING_KEY]) if self._trust is not None else frozenset()

    def serves(self, fullname: str) -> bool:
        if fullname in self.locked:
            return True
        return fullname in self.shadow and os.environ.get(SHADOW_FORCE_ENV) == "1"

    def find_spec(self, fullname, path=None, target=None):
        if not self.serves(fullname):
            return None
        e = self._verified_manifest(fullname)["modules"][fullname]
        spec = importlib.machinery.ModuleSpec(fullname, _Loader(self, fullname),
                                              origin=f"<lockbox:{e['path']}>", is_package=e["is_package"])
        if e["is_package"]:
            spec.submodule_search_locations = [str(self.scripts_dir / Path(e["path"]).parent)]
        spec.has_location = False
        return spec

    def _verified_manifest(self, who: str) -> dict:
        if self._manifest is not None:
            return self._manifest
        if self._manifest_err is None:
            try:
                self._manifest = self._verify_manifest()
                return self._manifest
            except LockboxError as exc:
                self._manifest_err = exc.code
        raise LockboxError(self._manifest_err, who) from None

    def _verify_manifest(self) -> dict:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        t = self._trust
        try:
            body = (self.data_dir / MANIFEST).read_bytes()
            sig = json.loads((self.data_dir / SIGFILE).read_bytes())
            kid, raw_sig = sig["sig_key_id"], base64.b64decode(sig["sig"], validate=True)
        except Exception:
            kid = None
        if kid is None:
            raise LockboxError("bad_signature")
        if kid not in t["verify_keys"]:
            raise LockboxError("unknown_sig_key")
        ok = True
        try:  # 1. the signature over the raw bytes, before anything parses them
            Ed25519PublicKey.from_public_bytes(base64.b64decode(t["verify_keys"][kid])).verify(
                raw_sig, SIG_DOMAIN + body)
        except Exception:
            ok = False
        if not ok:
            raise LockboxError("bad_signature")
        try:  # 2. only signed bytes are parsed
            m = json.loads(body)
        except Exception:
            m = None
        if not _strict_manifest(m) or m["sig_key_id"] != kid:
            raise LockboxError("manifest_malformed")
        if m["format"] not in t["formats"]:
            raise LockboxError("format_unsupported")
        if m["release"] < t["release_floor"]:
            raise LockboxError("release_below_floor")
        if set(m["modules"]) != self.locked | self.shadow:  # a dropped module never shrinks coverage
            raise LockboxError("module_set_mismatch")
        return m

    def _key_for(self, kid: str, module: str) -> bytes:
        if not self._keys:
            raise LockboxError("key_missing", module)
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        for value in self._keys:
            raw = None
            try:
                raw = base64.b64decode(value, validate=True)
                public = _raw_public(X25519PrivateKey.from_private_bytes(raw))
            except Exception:
                raw = None
            if raw is None:
                raise LockboxError("key_invalid", module)
            if key_id(public) == kid:
                return raw
        raise LockboxError("key_mismatch", module)

    def plaintext_for(self, name: str) -> tuple[bytes, str]:
        """(verified source bytes, the module's public path). Never cached."""
        m = self._verified_manifest(name)
        e = m["modules"][name]
        real = str(self.scripts_dir / e["path"])
        dev = os.environ.get(PLAINTEXT_ENV)
        if dev:  # the owner's local edit loop only
            if os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI"):
                raise LockboxError("plaintext_mode_refused", name)
            return (Path(dev) / e["path"]).read_bytes(), real
        try:  # 3. ciphertext digest
            blob = (self.data_dir / e["blob"]).read_bytes()
        except OSError:
            blob = None
        if blob is None:
            raise LockboxError("blob_missing", name)
        if hashlib.sha256(blob).hexdigest() != e["blob_sha256"]:
            raise LockboxError("blob_digest_mismatch", name)
        salt, src = unseal(self._key_for(m["key_id"], name), e["path"], blob, name)  # 4-5
        if source_digest(salt, src) != e["source_digest"]:  # 6. salted source digest
            raise LockboxError("source_digest_mismatch", name)
        return src, real

    def code_for(self, name: str):
        src, real = self.plaintext_for(name)
        path = self._verified_manifest(name)["modules"][name]["path"]
        code = None
        try:  # 7. a SyntaxError carries the offending line in .text: it never leaves this frame
            # Compiling can itself warn (an invalid escape sequence, `is` with a literal). That warning
            # names the <lockbox:...> file and line and quotes the source, and no per-module filter can
            # match it (it is attributed to the file name, not the module), so none is shown here.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                code = compile(src, f"<lockbox:{path}>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            code = None
        del src
        if code is None:
            raise LockboxError("compile_failed", name)
        return code, real

    def self_check(self) -> list[str]:
        """Codes of every served module that fails to verify, decrypt or compile; [] when all load.
        Prints nothing."""
        codes = []
        for name in sorted(self.locked | self.shadow):
            try:
                self.code_for(name)
            except LockboxError as exc:
                codes.append(f"{exc.code} {name}")
        return codes


def _installed() -> LockboxFinder | None:
    for f in sys.meta_path:
        if isinstance(f, LockboxFinder):
            return f
    return None


def install(scripts_dir: Path = SCRIPTS_DIR) -> LockboxFinder | None:
    """Put the finder first on sys.meta_path, once, when anything is locked, shadowed or malformed.
    With nothing to serve it installs nothing and returns None."""
    found = _installed()
    if found is not None:
        return found
    scripts_dir = Path(scripts_dir)
    if not lockbox_active(scripts_dir / "lib" / "lockbox_trust.json", scripts_dir / "lockbox_data"):
        return None
    finder = LockboxFinder(scripts_dir)
    sys.meta_path.insert(0, finder)
    return finder


def active_finder() -> LockboxFinder | None:
    """The installed finder, or None when nothing is locked: never installs one."""
    return _installed()


def load_product(product_id: str) -> None:
    """Load every module ``product_id`` needs from the lock box, before its collector runs.

    The collection runner calls this first inside the product's own isolation boundary, so a product
    whose locked code cannot be loaded (no key, a wrong key, a damaged or outdated bundle, code that
    fails at import) fails there with a LockboxError, before it makes a single request, and alone. A
    module already loaded is not loaded again. With nothing locked no finder is installed and this
    does nothing."""
    finder = _installed()
    if finder is None:
        return
    for name in finder.product_modules(product_id):
        if finder.serves(name):
            importlib.import_module(name)


def child_env(base: dict | None = None) -> dict:
    f = _installed()
    if f:
        return f.child_env(base)
    env = dict(os.environ if base is None else base)
    env.update(_ci_switch_env())
    return env


def served_source(script_rel: str, scripts_dir: Path = SCRIPTS_DIR) -> str | None:
    """The verified source of a module the lock box serves, for the source-scanning tests; None when
    the lock box does not serve that path (the caller then reads the file on disk)."""
    name, _ = module_name(script_rel)
    finder = _installed() or install(scripts_dir)
    if finder is None or not finder.serves(name):
        return None
    src, _real = finder.plaintext_for(name)
    # A scan parses this text, and parsing warns the way compiling does, quoting the source and its
    # line. A process that has been handed locked source therefore shows no syntax warning.
    _drop_syntax_warnings()
    return src.decode("utf-8")


def served_paths(scripts_dir: Path = SCRIPTS_DIR) -> list[str]:
    """Scripts-relative paths of every module the lock box serves right now (locked, plus shadow when
    forced). Raises LockboxError when the bundle cannot be verified, so a scan never shrinks."""
    finder = _installed() or install(scripts_dir)
    if finder is None:
        return []
    names = sorted(n for n in finder.locked | finder.shadow if finder.serves(n))
    if not names:
        return []
    modules = finder._verified_manifest(names[0])["modules"]
    return sorted(modules[n]["path"] for n in names)
