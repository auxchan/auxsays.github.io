#!/usr/bin/env python3
"""The encrypted-module loader (lib/lockbox.py) loads only what it can verify, and says nothing else.

Every case builds its own throwaway bundle with freshly generated keys in a temporary directory: no
key, blob or protected source is read from or written to the repository.

Guarantees under test:
  [CR] the construction: every seal is freshly randomised; a blob decrypts only for its own module
      path and key; a decrypt failure carries no exception context;
  [L] load order and refusals: signature before parsing, strict schema, format, release floor and
      module set, ciphertext digest, key id, decrypt, salted source digest, compile -- each step
      refuses with its own code, and the message is the code and module name only;
  [B] import behaviour: a locked module imports from its blob with its public __file__, relative
      imports work, nothing is written to disk, the key leaves the environment, a malformed trust
      file refuses instead of falling through to ModuleNotFoundError, shadow modules are served
      only when forced, plaintext dev mode is refused under CI;
  [SC] the CI sidecar: under the sentinel every LockboxError is recorded, caught or not;
  [R] release rules: rollback re-signs under a higher release; the merge-time gate check;
  [I] inertness: the shipped trust file is empty, importing lib installs no hook, a partial copy of
      lib (no trust file, no loader) imports as before, and the source-scan reader is unchanged --
      but reads a served module through the loader when one is.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_lockbox_loader.py
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

# This suite raises LockboxError on purpose; those are its subject, not a locked module failing to
# load, so they must not reach the CI runner's sidecar for this suite.
for _name in ("AUXSAYS_LOCKBOX_CI_SENTINEL", "AUXSAYS_LOCKBOX_SIDECAR", "AUXSAYS_LOCKBOX_KEY",
              "AUXSAYS_LOCKBOX_KEY_NEXT", "AUXSAYS_LOCKBOX_PLAINTEXT_DIR", "AUXSAYS_LOCKBOX_SHADOW_FORCE"):
    os.environ.pop(_name, None)

from lib import lockbox as lb  # noqa: E402

_PASS = 0
_FAIL = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


def section(title: str) -> None:
    print("=" * 92)
    print(title)
    print("=" * 92)


HELPER_SRC = b"def base():\n    return 41\n"
SECRET_SRC = (b"from . import helper\n"
              b"MARKER = 'zq-private-marker'\n"
              b"def answer():\n    return helper.base() + 1\n")
SHADOW_DISK = b"def which():\n    return 'disk'\n"
SHADOW_BLOB = b"def which():\n    return 'blob'\n"
COMMIT = "a" * 40


class Bundle:
    """A fixture scripts tree with one locked module (lib.secretmod) and one shadow module."""

    def __init__(self, root: Path, locked=("lib/secretmod.py",), shadow=("lib/shadowmod.py",),
                 sources: dict | None = None, release: int = 1, floor: int = 1, formats=(2,)):
        self.root = root
        self.scripts = root / "scripts"
        (self.scripts / "lib").mkdir(parents=True)
        (self.scripts / "lib" / "__init__.py").write_text("", encoding="utf-8")
        (self.scripts / "lib" / "helper.py").write_bytes(HELPER_SRC)
        (self.scripts / "lib" / "shadowmod.py").write_bytes(SHADOW_DISK)
        self.data = self.scripts / "lockbox_data"
        self.priv, self.pub = lb.keygen_decrypt()
        self.sign_priv, self.sign_pub = lb.keygen_sign()
        self.sig_kid = lb.key_id(self.sign_pub)
        src = {"lib/secretmod.py": SECRET_SRC, "lib/shadowmod.py": SHADOW_BLOB}
        src.update(sources or {})
        chosen = {p: src[p] for p in (*locked, *shadow)}
        self.manifest = lb.build_release(chosen, self.pub, self.sign_priv, release, COMMIT, self.data)
        self.trust = {"verify_keys": {self.sig_kid: base64.b64encode(self.sign_pub).decode()},
                      "release_floor": floor, "formats": list(formats),
                      "locked_modules": [lb.module_name(p)[0] for p in locked],
                      "shadow_modules": [lb.module_name(p)[0] for p in shadow]}
        self.write_trust()

    @property
    def key(self) -> str:
        return base64.b64encode(self.priv).decode()

    def write_trust(self, raw: str | None = None) -> None:
        (self.scripts / "lib" / "lockbox_trust.json").write_text(
            raw if raw is not None else json.dumps(self.trust), encoding="utf-8")

    def resign(self, manifest: dict) -> None:
        body, sig = lb.sign_manifest(manifest, self.sign_priv)
        (self.data / lb.MANIFEST).write_bytes(body)
        (self.data / lb.SIGFILE).write_bytes(sig)

    def finder(self, key: str | None = "own", nxt: str | None = None) -> lb.LockboxFinder:
        os.environ.pop(lb.KEY_ENV, None)
        os.environ.pop(lb.KEY_ENV_NEXT, None)
        if key:
            os.environ[lb.KEY_ENV] = self.key if key == "own" else key
        if nxt:
            os.environ[lb.KEY_ENV_NEXT] = nxt
        return lb.LockboxFinder(self.scripts)


def code_of(fn) -> tuple[str | None, BaseException | None]:
    try:
        fn()
    except lb.LockboxError as exc:
        return exc.code, exc
    return None, None


def child(bundle: Bundle, body: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run ``body`` in a fresh interpreter with the finder for ``bundle`` installed first."""
    prelude = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('auxsays_lockbox', {str(_SCRIPTS / 'lib' / 'lockbox.py')!r})\n"
        "lb = importlib.util.module_from_spec(spec); spec.loader.exec_module(lb)\n"
        f"finder = lb.LockboxFinder({str(bundle.scripts)!r}); sys.meta_path.insert(0, finder)\n"
        f"sys.path.insert(0, {str(bundle.scripts)!r})\n")
    full = dict(os.environ)
    for name in ("AUXSAYS_LOCKBOX_KEY", "AUXSAYS_LOCKBOX_KEY_NEXT", "CI", "GITHUB_ACTIONS"):
        full.pop(name, None)
    full.update(env or {})
    return subprocess.run([sys.executable, "-B", "-c", prelude + body], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=full, timeout=120)


def snapshot(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*")}


def construction() -> None:
    section("[CR] the construction")
    priv, pub = lb.keygen_decrypt()
    a, da = lb.seal(pub, "lib/x.py", SECRET_SRC)
    b, db = lb.seal(pub, "lib/x.py", SECRET_SRC)
    check("CR1 two seals of the same source differ (fresh ephemeral key, fresh salt)", a != b and a[8:40] != b[8:40],
          "identical blobs")
    check("CR2 ... and so do their salted source digests", da != db)
    salt, src = lb.unseal(priv, "lib/x.py", a, "lib.x")
    check("CR3 a blob decrypts to its source with its own key and path", src == SECRET_SRC
          and lb.source_digest(salt, src) == da)
    code, exc = code_of(lambda: lb.unseal(priv, "lib/y.py", a, "lib.y"))
    check("CR4 the same blob under another module path is refused (the path is bound)", code == "decrypt_failed",
          str(code))
    other, _ = lb.keygen_decrypt()
    code, exc = code_of(lambda: lb.unseal(other, "lib/x.py", a, "lib.x"))
    check("CR5 another key is refused", code == "decrypt_failed", str(code))
    check("CR6 ... with no exception context pointing into the cryptography internals",
          exc is not None and exc.__context__ is None and exc.__cause__ is None, repr(exc and exc.__context__))
    code, _ = code_of(lambda: lb.unseal(priv, "lib/x.py", b"XXXXXXXX" + a[8:], "lib.x"))
    code2, _ = code_of(lambda: lb.unseal(priv, "lib/x.py", a[:30], "lib.x"))
    check("CR7 a wrong magic or a truncated blob is refused", code == code2 == "decrypt_failed", f"{code} {code2}")
    check("CR8 the plaintext is not in the blob", SECRET_SRC not in a and b"zq-private-marker" not in a)


def load_order(tmp: Path) -> None:
    section("[L] load order: each step refuses with its own code")

    def fresh(name: str, **kw) -> Bundle:
        return Bundle(tmp / name, **kw)

    b = fresh("ok")
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L1 a valid bundle verifies, decrypts and compiles", code is None, str(code))
    check("L2 self_check is empty for a valid bundle", b.finder().self_check() == [])

    b = fresh("sig")
    body = (b.data / lb.MANIFEST).read_bytes()
    (b.data / lb.MANIFEST).write_bytes(body.replace(b'"release":1', b'"release":9'))
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L3 a manifest byte changed after signing -> bad_signature", code == "bad_signature", str(code))
    (b.data / lb.SIGFILE).unlink()
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L4 a missing signature -> bad_signature", code == "bad_signature", str(code))

    b = fresh("unknown")
    b.trust["verify_keys"] = {"0" * 16: b.trust["verify_keys"][b.sig_kid]}
    b.write_trust()
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L5 a signing key the trust file does not list -> unknown_sig_key", code == "unknown_sig_key", str(code))

    b = fresh("schema")
    b.resign(dict(b.manifest, extra=1))
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L6 a signed manifest with an extra field -> manifest_malformed", code == "manifest_malformed", str(code))
    m = json.loads(json.dumps(b.manifest))
    m["modules"]["lib.secretmod"]["path"] = "lib/../secretmod.py"
    b.resign(m)
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L7 a signed manifest naming a '..' path -> manifest_malformed", code == "manifest_malformed", str(code))

    b = fresh("format", formats=(9,))
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L8 a format the trust file does not accept -> format_unsupported", code == "format_unsupported",
          str(code))
    b = fresh("floor", floor=2)
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L9 a release below the floor -> release_below_floor", code == "release_below_floor", str(code))
    b = fresh("set")
    b.trust["locked_modules"].append("lib.other")
    b.write_trust()
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L10 the bundle's module set differs from locked + shadow -> module_set_mismatch",
          code == "module_set_mismatch", str(code))

    b = fresh("blobgone")
    (b.data / "lib.secretmod.lbx").unlink()
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L11 a missing blob -> blob_missing", code == "blob_missing", str(code))
    b = fresh("blobedit")
    blob = bytearray((b.data / "lib.secretmod.lbx").read_bytes())
    blob[-1] ^= 1
    (b.data / "lib.secretmod.lbx").write_bytes(bytes(blob))
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L12 a changed blob -> blob_digest_mismatch (before any decryption)", code == "blob_digest_mismatch",
          str(code))

    b = fresh("keys")
    code, _ = code_of(lambda: b.finder(key=None).code_for("lib.secretmod"))
    check("L13 no key -> key_missing", code == "key_missing", str(code))
    code, _ = code_of(lambda: b.finder(key="not base64!").code_for("lib.secretmod"))
    check("L14 a key that is not 32 base64 bytes -> key_invalid", code == "key_invalid", str(code))
    wrong = base64.b64encode(lb.keygen_decrypt()[0]).decode()
    code, _ = code_of(lambda: b.finder(key=wrong).code_for("lib.secretmod"))
    check("L15 another valid key -> key_mismatch", code == "key_mismatch", str(code))
    code, _ = code_of(lambda: b.finder(key=wrong, nxt=b.key).code_for("lib.secretmod"))
    check("L16 the rotation slot (_NEXT) is tried after the primary", code is None, str(code))

    b = fresh("srcdig")
    blob, _digest = lb.seal(b.pub, "lib/secretmod.py", SECRET_SRC + b"# changed\n")
    (b.data / "lib.secretmod.lbx").write_bytes(blob)
    m = json.loads(json.dumps(b.manifest))
    m["modules"]["lib.secretmod"]["blob_sha256"] = hashlib.sha256(blob).hexdigest()
    b.resign(m)
    code, _ = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L17 a blob that decrypts but is not the signed source -> source_digest_mismatch",
          code == "source_digest_mismatch", str(code))

    b = fresh("syntax", sources={"lib/secretmod.py": b"def broken(:\n    'zq-private-line'\n"})
    code, exc = code_of(lambda: b.finder().code_for("lib.secretmod"))
    check("L18 a source that does not compile -> compile_failed", code == "compile_failed", str(code))
    check("L19 ... and the error carries neither the line nor a SyntaxError context",
          exc is not None and "zq-private-line" not in str(exc) and exc.__context__ is None
          and exc.__cause__ is None, repr(exc))
    check("L20 every message is lockbox:<code>[:<module>] and nothing else",
          str(exc) == "lockbox:compile_failed:lib.secretmod", str(exc))


def import_behaviour(tmp: Path) -> None:
    section("[B] import behaviour")
    b = Bundle(tmp / "imp")
    before = snapshot(b.root)
    proc = child(b, "import os\nimport lib.secretmod as m\n"
                    "print(m.answer(), m.__file__.endswith('secretmod.py'), os.path.exists(m.__file__))\n"
                    "print('KEY' if 'AUXSAYS_LOCKBOX_KEY' in os.environ else 'NOKEY')\n"
                    "print('CHILD' if finder.child_env().get('AUXSAYS_LOCKBOX_KEY') else 'NOCHILD')\n"
                    "print(type(sys.meta_path[0]).__name__)\n",
                 env={"AUXSAYS_LOCKBOX_KEY": b.key})
    out = proc.stdout.split()
    check("B1 a locked module imports from its blob, with a relative import, and its public __file__ "
          "(which does not exist on disk)", out[:3] == ["42", "True", "False"], proc.stdout + proc.stderr[-300:])
    check("B2 the key left the process environment at install, and child_env hands it on",
          out[3:5] == ["NOKEY", "CHILD"], str(out))
    check("B3 the finder is first on sys.meta_path", out[5:6] == ["LockboxFinder"], str(out))
    check("B4 nothing was written: no plaintext, no .pyc, no cache directory", snapshot(b.root) == before,
          str(snapshot(b.root) ^ before))
    proc = child(b, "import inspect, lib.secretmod as m\n"
                    "ok = not hasattr(m.__loader__, 'get_source') and not hasattr(m.__loader__, 'get_code')\n"
                    "try:\n    inspect.getsource(m); ok = False\nexcept (OSError, TypeError):\n    pass\n"
                    "print(ok)\n", env={"AUXSAYS_LOCKBOX_KEY": b.key})
    check("B5 the loader exposes no source: no get_source, no get_code, inspect.getsource fails",
          proc.stdout.strip() == "True", proc.stdout + proc.stderr[-300:])
    proc = child(b, "try:\n    import lib.secretmod\nexcept ImportError:\n    print('SWALLOWED')\n")
    check("B6 a refusal is not an ImportError: an `except ImportError` cannot swallow it",
          "SWALLOWED" not in proc.stdout and proc.returncode != 0 and "lockbox:key_missing:lib.secretmod"
          in proc.stderr, proc.stdout + proc.stderr[-300:])
    check("B7 ... and the traceback holds no key or source", "zq-private-marker" not in proc.stderr
          and b.key not in proc.stderr)

    b.write_trust("{not json")
    proc = child(b, "import lib.secretmod\n", env={"AUXSAYS_LOCKBOX_KEY": b.key})
    check("B8 a malformed trust file refuses every name with a blob (trust_malformed), never "
          "ModuleNotFoundError", "lockbox:trust_malformed:lib.secretmod" in proc.stderr
          and "ModuleNotFoundError" not in proc.stderr, proc.stderr[-300:])
    b.write_trust()

    proc = child(b, "import lib.shadowmod as s\nprint(s.which())\n", env={"AUXSAYS_LOCKBOX_KEY": b.key})
    check("B9 a shadow module is read from disk unless forced", proc.stdout.strip() == "disk",
          proc.stdout + proc.stderr[-200:])
    proc = child(b, "import lib.shadowmod as s\nprint(s.which())\n",
                 env={"AUXSAYS_LOCKBOX_KEY": b.key, "AUXSAYS_LOCKBOX_SHADOW_FORCE": "1"})
    check("B10 ... and from its verified blob when AUXSAYS_LOCKBOX_SHADOW_FORCE=1", proc.stdout.strip() == "blob",
          proc.stdout + proc.stderr[-200:])

    dev = tmp / "plain"
    (dev / "lib").mkdir(parents=True)
    (dev / "lib" / "secretmod.py").write_bytes(SECRET_SRC.replace(b"+ 1", b"+ 2"))
    proc = child(b, "import lib.secretmod as m\nprint(m.answer())\n",
                 env={"AUXSAYS_LOCKBOX_PLAINTEXT_DIR": str(dev)})
    check("B11 plaintext dev mode serves the owner's private copy outside CI", proc.stdout.strip() == "43",
          proc.stdout + proc.stderr[-200:])
    proc = child(b, "import lib.secretmod as m\nprint(m.answer())\n",
                 env={"AUXSAYS_LOCKBOX_PLAINTEXT_DIR": str(dev), "CI": "true"})
    check("B12 ... and is refused under CI (plaintext_mode_refused)",
          "lockbox:plaintext_mode_refused:lib.secretmod" in proc.stderr, proc.stderr[-200:])
    proc = child(b, "import os\nimport lib.secretmod as m\nenv = finder.child_env({})\n"
                    "print(m.answer(), sorted(env), env.get('AUXSAYS_LOCKBOX_KEY_NEXT') == os.environ.get('X_K'))\n",
                 # Recording off in this child: under CI, child_env would also hand on the runner's switch.
                 env={"AUXSAYS_LOCKBOX_KEY_NEXT": b.key, "X_K": b.key, "AUXSAYS_LOCKBOX_CI_SENTINEL": ""})
    check("B13 child_env hands each key on under the name it arrived in (a rotation-slot key stays "
          "in the rotation slot)", proc.stdout.split() == ["42", "['AUXSAYS_LOCKBOX_KEY_NEXT']", "True"],
          proc.stdout + proc.stderr[-300:])


def sidecar(tmp: Path) -> None:
    section("[SC] the CI sidecar records every error, caught or not")
    b = Bundle(tmp / "side")
    path = tmp / "side.sidecar"
    body = ("import contextlib, io\n"
            "with contextlib.redirect_stdout(io.StringIO()):\n"
            "    try:\n        import lib.secretmod\n    except Exception:\n        pass\n"
            "print('Results: 1/1 passed, 0 failed')\n")
    proc = child(b, body, env={"AUXSAYS_LOCKBOX_CI_SENTINEL": "1", "AUXSAYS_LOCKBOX_SIDECAR": str(path)})
    lines = path.read_text(encoding="utf-8").split("\n") if path.exists() else []
    check("SC1 a caught error under redirected stdout is still recorded as `<code> <module>`",
          proc.returncode == 0 and "key_missing lib.secretmod" in lines, f"{lines} {proc.stderr[-200:]}")
    path.unlink(missing_ok=True)
    proc = child(b, body, env={"AUXSAYS_LOCKBOX_SIDECAR": str(path)})
    check("SC2 without the sentinel nothing is recorded", not path.exists(), "sidecar written")
    proc = child(b, body, env={"AUXSAYS_LOCKBOX_CI_SENTINEL": "1",
                               "AUXSAYS_LOCKBOX_SIDECAR": str(tmp / "no" / "such" / "dir" / "f")})
    check("SC3 an unwritable sidecar never breaks the suite (the runner creates the file it reads)",
          proc.returncode == 0, proc.stderr[-200:])


def release_rules(tmp: Path) -> None:
    section("[R] release rules")
    b = Bundle(tmp / "rel", release=3, floor=3)
    out = tmp / "rel_rollback"
    m = lb.rollback_release(b.data, 4, b.sign_priv, out)
    check("R1 a rollback keeps the ciphertext and digests and takes a higher release",
          m["release"] == 4 and m["rollback_of"] == 3 and m["modules"] == b.manifest["modules"])
    try:
        lb.rollback_release(b.data, 3, b.sign_priv, tmp / "rel_bad")
        refused = False
    except ValueError:
        refused = True
    check("R2 a rollback to the same or a lower release number is refused", refused)
    g = lb.gate_check
    t = {"release_floor": 3, "formats": [2], "locked_modules": ["lib.x"], "shadow_modules": []}
    check("R3 gate: a lowered floor is refused", "floor_decreased" in g({"release_floor": 4}, t, {"release": 3,
          "format": 2}))
    check("R4 gate: a bundle not at the candidate floor is refused",
          g({"release_floor": 3}, t, {"release": 2, "format": 2}) == ["release_not_at_floor"])
    check("R5 gate: a format the loader cannot read is refused",
          g({"release_floor": 3}, t, {"release": 3, "format": 7}) == ["loader_cannot_read_bundle_format"])
    check("R6 gate: locked modules with no bundle are refused; an empty trust file with none passes",
          g({"release_floor": 0}, t, None) == ["bundle_missing"]
          and g({"release_floor": 0}, dict(t, locked_modules=[], release_floor=0), None) == [])
    check("R7 gate: a valid candidate passes", g({"release_floor": 3}, t, {"release": 3, "format": 2}) == [])
    for raw, label in (('{"verify_keys":{},"release_floor":0,"formats":[2],"locked_modules":["a"],'
                        '"shadow_modules":["a"]}', "a module both locked and shadow"),
                       ('{"verify_keys":{"xyz":"k"},"release_floor":0,"formats":[2],"locked_modules":[],'
                        '"shadow_modules":[]}', "a malformed key id"),
                       ('{"verify_keys":{},"release_floor":"1","formats":[2],"locked_modules":[],'
                        '"shadow_modules":[]}', "a string floor")):
        try:
            lb.parse_trust(raw.encode())
            ok = False
        except ValueError:
            ok = True
        check(f"R8 the trust parser refuses {label}", ok)


def inertness(tmp: Path) -> None:
    section("[I] inert as shipped; the source reader goes through the loader when something is served")
    shipped = lb.read_trust()
    check("I1 the shipped trust file parses and locks and shadows nothing (keep it empty until the "
          "merge-gate view and the protected validator land: this check is their only stand-in)",
          shipped is not None and shipped["locked_modules"] == [] and shipped["shadow_modules"] == [],
          str(shipped))
    check("I2 the lock box is inactive in this tree (no blob, nothing listed)", not lb.lockbox_active())
    proc = subprocess.run([sys.executable, "-B", "-c",
                           f"import sys; sys.path.insert(0, {str(_SCRIPTS)!r}); n = len(sys.meta_path); "
                           "import lib, lib.http; print(n == len(sys.meta_path), "
                           "any(type(f).__name__ == 'LockboxFinder' for f in sys.meta_path))"],
                          capture_output=True, text=True, timeout=120)
    check("I3 importing lib installs no import hook", proc.stdout.split() == ["True", "False"],
          proc.stdout + proc.stderr[-300:])
    from lib import production_sources as ps
    check("I4 the source reader serves nothing extra as shipped",
          lb.served_paths() == [] and lb.served_source("lib/http.py") is None)
    b = Bundle(tmp / "ps", shadow=())
    probe = (f"import sys; sys.path.insert(0, {str(_SCRIPTS)!r})\n"
             "from lib import lockbox as lb, production_sources as ps\n"
             f"f = lb.LockboxFinder({str(b.scripts)!r}); sys.meta_path.insert(0, f)\n"
             "src = ps.source_of('lib/secretmod.py')\n"
             "names = [s.script_rel for s in ps.iter_production_sources('lib/*.py', "
             "expect=('lib/secretmod.py', 'lib/http.py'))]\n"
             "print('zq-private-marker' in src, 'lib/secretmod.py' in names, 'lib/http.py' in names)\n")
    proc = subprocess.run([sys.executable, "-B", "-c", probe], capture_output=True, text=True, timeout=300,
                          env={**os.environ, "AUXSAYS_LOCKBOX_KEY": b.key})
    check("I5 a served module is read through the loader: source_of decrypts it and a scan covering it "
          "sees it beside the plain files", proc.stdout.split() == ["True", "True", "True"],
          proc.stdout + proc.stderr[-300:])
    proc = subprocess.run([sys.executable, "-B", "-c", probe], capture_output=True, text=True, timeout=300)
    check("I6 ... and without the key the scan raises lockbox:key_missing rather than shrinking",
          proc.returncode != 0 and "lockbox:key_missing" in proc.stderr and "True" not in proc.stdout,
          proc.stdout + proc.stderr[-300:])
    check("I7 the shipped reader still refuses an absent module (unchanged behaviour)",
          _refuses(lambda: ps.source_of("lib/no_such_module_zz.py")))

    # A partial copy of the package -- a test's scratch tree with lib/__init__.py and a few modules,
    # no trust file, no lockbox.py -- must import exactly as it did before the lock box existed.
    bare = tmp / "bare"
    (bare / "lib").mkdir(parents=True)
    shutil.copyfile(_SCRIPTS / "lib" / "__init__.py", bare / "lib" / "__init__.py")
    (bare / "lib" / "plainmod.py").write_text("VALUE = 5\n", encoding="utf-8")
    snippet = (f"import sys; sys.path.insert(0, {str(bare)!r}); n = len(sys.meta_path)\n"
               "import lib, lib.plainmod\n"
               "print(lib.plainmod.VALUE, n == len(sys.meta_path), 'lib.lockbox' in sys.modules)\n")
    proc = subprocess.run([sys.executable, "-B", "-c", snippet], capture_output=True, text=True, timeout=120)
    check("I8 a scratch tree holding only lib/__init__.py (and a plain module) imports cleanly, "
          "installs no hook and never imports the lock box", proc.returncode == 0
          and proc.stdout.split() == ["5", "True", "False"], proc.stdout + proc.stderr[-300:])
    (bare / "lib" / "lockbox_trust.json").write_text("{}", encoding="utf-8")
    proc = subprocess.run([sys.executable, "-B", "-c", snippet], capture_output=True, text=True, timeout=120)
    check("I9 ... but a tree that HAS a trust file and no loader refuses to import lib (never reads as "
          "nothing locked)", proc.returncode != 0 and "lockbox" in proc.stderr and "5" not in proc.stdout,
          proc.stdout + proc.stderr[-300:])
    (bare / "lib" / "lockbox_trust.json").unlink()
    (bare / "lockbox_data").mkdir()
    proc = subprocess.run([sys.executable, "-B", "-c", snippet], capture_output=True, text=True, timeout=120)
    check("I10 ... and so does one with a lockbox_data directory and no loader",
          proc.returncode != 0 and "lockbox" in proc.stderr and "5" not in proc.stdout,
          proc.stdout + proc.stderr[-300:])


def _refuses(fn) -> bool:
    from lib.production_sources import ProductionSourceError
    try:
        fn()
    except ProductionSourceError:
        return True
    return False


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for part in (construction, lambda: load_order(tmp), lambda: import_behaviour(tmp),
                     lambda: sidecar(tmp), lambda: release_rules(tmp), lambda: inertness(tmp)):
            part()
    os.environ.pop(lb.KEY_ENV, None)
    os.environ.pop(lb.KEY_ENV_NEXT, None)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
