#!/usr/bin/env python3
"""Pull-request CI cannot go green over an encrypted module it could not load.

Drives the real integrity runner and aggregator against throwaway git repositories shaped like this
one, each holding a real encrypted bundle (fresh test keys) for one locked module, lib.locked_x.

Guarantees under test:
  [KL] keyless mode: a suite in the locked-suite set whose sidecar holds only key_missing is deferred
      (LOCKBOX_UNAVAILABLE) whether the error was caught, raised, or raised under redirected stdout;
      a suite outside the set, any other code beside it, a deleted sidecar or a malformed record
      is a failure; a key in the environment refuses to start;
  [PM] protected mode: requires the key and a passing loader self-check, defers nothing, and prints
      only the runner's summary and strict check ids for EVERY failing suite, never a tail;
  [DV] the locked-suite set is derived from the static import closure, through intermediate modules,
      and includes every suite that reaches the source reader while anything is locked;
  [AG] the aggregator accepts a keyless deferral only as KEYLESS, only for a derived member, and only
      when every receipt states the mode it is judged in; protected accepts no deferral;
  [NL] with an empty trust file nothing changes.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_lockbox_ci_semantics.py
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
RUNNER = _SCRIPTS / "ci" / "run_integrity_tests.py"
AGGREGATOR = _SCRIPTS / "ci" / "aggregate_integrity_receipts.py"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
for _name in ("AUXSAYS_LOCKBOX_CI_SENTINEL", "AUXSAYS_LOCKBOX_SIDECAR", "AUXSAYS_LOCKBOX_KEY",
              "AUXSAYS_LOCKBOX_KEY_NEXT"):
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
        print(f"  FAIL  {label}" + (f"  [{detail[:600]}]" if detail else ""))


def section(title: str) -> None:
    print("=" * 92)
    print(title)
    print("=" * 92)


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DRIVER = r'''
import importlib.util, sys
from pathlib import Path
runner_path, repo, *argv = sys.argv[1:]
spec = importlib.util.spec_from_file_location("ci_runner_driven", runner_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.REPO = Path(repo)
mod.SCRIPTS = Path(repo) / "auxsays" / "scripts"
mod.TESTS = mod.SCRIPTS / "tests"
mod.MANIFEST = mod.SCRIPTS / "ci" / "integrity_suites.txt"
mod.HINTS = mod.SCRIPTS / "ci" / "suite_duration_hints.json"
raise SystemExit(mod.main(argv))
'''

PRELUDE = ("import contextlib, io, os, sys\n"
           "sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))\n")
LOCKED_SRC = b"SECRET = 'zq-locked-constant'\ndef value():\n    return 7\n"
MID_SRC = "def later():\n    from lib import locked_x\n    return locked_x.value()\n"

SUITES = {
    "plain": "print('Results: 2/2 passed, 0 failed')\n",
    # A broad except, as the collectors have: the error never reaches the suite's output.
    "caught": PRELUDE + "try:\n    import lib.locked_x\nexcept Exception:\n    pass\n"
                        "print('Results: 1/1 passed, 0 failed')\n",
    "redirected": PRELUDE + "with contextlib.redirect_stdout(io.StringIO()):\n"
                            "    try:\n        import lib.locked_x\n    except Exception:\n        pass\n"
                            "print('Results: 1/1 passed, 0 failed')\n",
    "uncaught": PRELUDE + "import lib.locked_x\nprint('Results: 1/1 passed, 0 failed')\n",
    # Reaches the module only through a name assembled at run time: outside the derived set.
    "stranger": PRELUDE + "import importlib\ntry:\n    importlib.import_module('lib.' + 'locked' + '_x')\n"
                          "except Exception:\n    pass\nprint('Results: 1/1 passed, 0 failed')\n",
    "via_mid": PRELUDE + "from lib import mid\ntry:\n    mid.later()\nexcept Exception:\n    pass\n"
                         "print('Results: 1/1 passed, 0 failed')\n",
    "other_code": PRELUDE + "from lib.lockbox import LockboxError\nimport lib.locked_x\n"
                            "try:\n    raise LockboxError('blob_missing', 'lib.locked_x')\nexcept LockboxError:\n"
                            "    pass\nprint('Results: 1/1 passed, 0 failed')\n",
    "leaky": PRELUDE + "import lib.locked_x as m\nprint('  FAIL  H.1 value was ' + m.SECRET)\n"
                       "print('Results: 0/1 passed, 1 failed')\nraise SystemExit(1)\n",
    "leaky_crash": PRELUDE + "import lib.locked_x as m\nprint('context ' + m.SECRET)\n"
                             "raise RuntimeError('boom ' + m.SECRET)\n",
    # Imports the module (with the key), then starts a child WITHOUT handing the key on: the child's
    # key_missing is a real failure of the suite, never a deferral, when the key was provided.
    "lost_key": PRELUDE + "import subprocess\nimport lib.locked_x\n"
                          "CHILD = 'import sys\\nsys.path.insert(0, sys.argv[1])\\ntry:\\n    import lib.locked_x\\n"
                          "except Exception:\\n    pass\\n'\n"
                          "subprocess.run([sys.executable, '-c', CHILD, sys.path[0]], check=True)\n"
                          "print('Results: 1/1 passed, 0 failed')\n",
    "open_fail": "print('  FAIL  N.1 visible detail')\nprint('Results: 0/1 passed, 1 failed')\n"
                 "raise SystemExit(1)\n",
    # key_missing AND another code in one sidecar: never a deferral.
    "mixed": PRELUDE + "from lib.lockbox import LockboxError\ntry:\n    import lib.locked_x\nexcept Exception:\n"
                       "    pass\ntry:\n    raise LockboxError('blob_missing', 'lib.locked_x')\nexcept LockboxError:\n"
                       "    pass\nprint('Results: 1/1 passed, 0 failed')\n",
    # Reaches the module only through the source reader, which builds the name at run time.
    "scanner": PRELUDE + "from lib import production_sources\ntry:\n    production_sources.scan()\n"
                         "except Exception:\n    pass\nprint('Results: 1/1 passed, 0 failed')\n",
    # Deletes the sidecar after the loader wrote to it.
    "eraser": PRELUDE + "try:\n    import lib.locked_x\nexcept Exception:\n    pass\n"
                        "os.remove(os.environ['AUXSAYS_LOCKBOX_SIDECAR'])\nprint('Results: 1/1 passed, 0 failed')\n",
    # Writes its own text into the sidecar.
    "forger": PRELUDE + "with open(os.environ['AUXSAYS_LOCKBOX_SIDECAR'], 'a') as fh:\n"
                        "    fh.write('key_missing lib.locked_x\\nkey_missing lib.locked_x extra words\\n')\n"
                        "import lib.locked_x\nprint('Results: 1/1 passed, 0 failed')\n",
    # Protected-mode leaks: a decrypted value in a check label, after `FAIL:`, and from a suite the
    # static derivation cannot see (a run-time name) failing and crashing.
    "label_leak": PRELUDE + "import lib.locked_x as m\nprint('  FAIL  ' + m.SECRET + ' mismatch')\n"
                            "print('Results: 0/1 passed, 1 failed')\nraise SystemExit(1)\n",
    "colon_leak": PRELUDE + "import lib.locked_x as m\nprint('FAIL: ' + m.SECRET)\n"
                            "print('Results: 0/1 passed, 1 failed')\nraise SystemExit(1)\n",
    "stranger_leak": PRELUDE + "import importlib\nm = importlib.import_module('lib.' + 'locked' + '_x')\n"
                               "print('  FAIL  X.1 value was ' + m.SECRET)\n"
                               "print('Results: 0/1 passed, 1 failed')\nraise SystemExit(1)\n",
    "stranger_crash": PRELUDE + "import importlib\nm = importlib.import_module('lib.' + 'locked' + '_x')\n"
                                "raise RuntimeError('boom ' + m.SECRET)\n",
}
# A stand-in for lib/production_sources.py: it reads modules by a name built at run time, as the real
# one reads files, so no static edge leads from it to the locked module.
SCANNER_SRC = "def scan():\n    import importlib\n    return importlib.import_module('lib.' + 'locked' + '_x')\n"
COUNTS = {"plain": 2}


def git(cwd: Path, *args: str) -> str:
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    proc = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout.strip()


class World:
    """A scratch repository with the real loader, one locked module and the named suites."""

    def __init__(self, suites: list[str], *, locked: bool = True, corrupt: bool = False):
        self.root = Path(tempfile.mkdtemp(prefix="auxsays-lockbox-ci-"))
        self.out = Path(tempfile.mkdtemp(prefix="auxsays-lockbox-ci-out-"))
        (self.out / "driver.py").write_text(DRIVER, encoding="utf-8")
        scripts = self.root / "auxsays" / "scripts"
        for sub in ("lib", "tests", "ci"):
            (scripts / sub).mkdir(parents=True)
        shutil.copyfile(_SCRIPTS / "lib" / "lockbox.py", scripts / "lib" / "lockbox.py")
        shutil.copyfile(_SCRIPTS / "lib" / "__init__.py", scripts / "lib" / "__init__.py")
        (scripts / "lib" / "mid.py").write_text(MID_SRC, encoding="utf-8")
        (scripts / "lib" / "production_sources.py").write_text(SCANNER_SRC, encoding="utf-8")
        self.priv, pub = lb.keygen_decrypt()
        sign_priv, sign_pub = lb.keygen_sign()
        trust = {"verify_keys": {}, "release_floor": 0, "formats": [lb.FORMAT_VERSION],
                 "locked_modules": [], "shadow_modules": []}
        if locked:
            lb.build_release({"lib/locked_x.py": LOCKED_SRC}, pub, sign_priv, 1, "b" * 40,
                             scripts / "lockbox_data")
            if corrupt:
                blob = scripts / "lockbox_data" / "lib.locked_x.lbx"
                data = blob.read_bytes()
                blob.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))  # always a real change
            trust.update(verify_keys={lb.key_id(sign_pub): base64.b64encode(sign_pub).decode()},
                         release_floor=1, locked_modules=["lib.locked_x"])
        (scripts / "lib" / "lockbox_trust.json").write_text(json.dumps(trust), encoding="utf-8")
        lines = ["[blocking]"]
        self.paths = {}
        for key in suites:
            rel = f"auxsays/scripts/tests/test_k_{key}.py"
            (self.root / rel).write_text(SUITES[key], encoding="utf-8")
            lines.append(f"{rel} = {COUNTS.get(key, 1)}")
            self.paths[key] = rel
        (scripts / "ci" / "integrity_suites.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (scripts / "ci" / "suite_duration_hints.json").write_text(
            json.dumps({"default_seconds": 5, "seconds": {}}), encoding="utf-8")
        (self.root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "scratch")
        self.head = git(self.root, "rev-parse", "HEAD")

    @property
    def key(self) -> str:
        return base64.b64encode(self.priv).decode()

    def run(self, *args: str, key: bool = False, name: str = "r") -> tuple[subprocess.CompletedProcess, dict | None]:
        art = self.out / name / "integrity-receipt-shard-1-of-1"
        art.mkdir(parents=True)
        receipt = art / "receipt.json"
        env = dict(os.environ, GITHUB_RUN_ID="777", GITHUB_RUN_ATTEMPT="1", PYTHONDONTWRITEBYTECODE="1")
        for k in ("CI", "GITHUB_ACTIONS", "AUXSAYS_LOCKBOX_KEY", "AUXSAYS_LOCKBOX_KEY_NEXT"):
            env.pop(k, None)
        if key:
            env["AUXSAYS_LOCKBOX_KEY"] = self.key
        proc = subprocess.run([sys.executable, str(self.out / "driver.py"), str(RUNNER), str(self.root),
                               "--suite", "all", "--shard", "1/1", "--receipt", str(receipt), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=env, timeout=600)
        data = json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else None
        return proc, data

    def runner(self):
        mod = load(RUNNER, f"runner_{id(self)}")
        mod.REPO = self.root
        mod.SCRIPTS = self.root / "auxsays" / "scripts"
        mod.TESTS = mod.SCRIPTS / "tests"
        mod.MANIFEST = mod.SCRIPTS / "ci" / "integrity_suites.txt"
        mod.HINTS = mod.SCRIPTS / "ci" / "suite_duration_hints.json"
        mod.EXPECTED_CHECKS.clear()
        return mod

    def aggregate(self, name: str, mode: str = "keyless") -> dict:
        agg = load(AGGREGATOR, f"agg_{id(self)}_{name}_{mode}")
        return agg.aggregate(self.out / name, shards=1, needs_result="success", own_commit=self.head,
                             expected_commit=self.head, run_id="777", runner=self.runner(), lockbox_mode=mode)

    def close(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.out, ignore_errors=True)


def verdicts(receipt: dict | None) -> dict[str, str]:
    return {Path(s["path"]).stem[len("test_k_"):]: s["verdict"] for s in (receipt or {}).get("suites", [])}


def keyless() -> None:
    section("[KL] keyless: defer only a member whose sidecar holds only key_missing")
    w = World(["plain", "caught", "redirected", "uncaught", "stranger", "via_mid"])
    try:
        proc, r = w.run()
        v = verdicts(r)
        check("KL1 a member whose own code CAUGHT the error is deferred, not passed",
              v.get("caught") == "lockbox_unavailable", str(v))
        check("KL2 ... also when the error was caught under redirected stdout",
              v.get("redirected") == "lockbox_unavailable", str(v))
        check("KL3 ... and when it was raised and the suite printed no Results line",
              v.get("uncaught") == "lockbox_unavailable", str(v))
        check("KL4 a member reaching the module through another production module is deferred",
              v.get("via_mid") == "lockbox_unavailable", str(v))
        check("KL5 a suite outside the derived set that hits the error is a FAILURE, Results line or not",
              v.get("stranger") == "fail" and "outside the locked-suite set" in proc.stdout, proc.stdout[-800:])
        check("KL6 an unaffected suite passes as before", v.get("plain") == "pass", str(v))
        check("KL7 the receipt states keyless, the shard exits 1 for the stranger alone",
              r is not None and r["lockbox_mode"] == "keyless" and r["suites_failed"] == 1
              and proc.returncode == 1, f"rc={proc.returncode} {r and r['suites_failed']}")
        check("KL8 the summary names the deferrals", "suites deferred: 4 LOCKBOX_UNAVAILABLE" in proc.stdout,
              proc.stdout[-600:])
        proc, _ = w.run(key=True, name="withkey")
        check("KL9 keyless mode refuses to start with a key in the environment (exit 6)",
              proc.returncode == 6 and "keyless mode runs without a key" in proc.stderr,
              f"rc={proc.returncode} {proc.stderr[-300:]}")
    finally:
        w.close()
    w = World(["other_code"], corrupt=True)
    try:
        proc, r = w.run()
        check("KL10 a member whose error is not key_missing (a corrupt blob) is a FAILURE",
              verdicts(r).get("other_code") == "fail" and "blob_digest_mismatch" in proc.stdout,
              proc.stdout[-600:])
    finally:
        w.close()
    w = World(["mixed", "scanner", "eraser", "forger"])
    try:
        proc, r = w.run(name="edges")
        v = verdicts(r)
        check("KL11 a member whose sidecar holds key_missing AND another code is a FAILURE, not deferred",
              v.get("mixed") == "fail" and "blob_missing, key_missing" in proc.stdout, str(v))
        check("KL12 a suite that reaches a locked module only through the source reader is a member "
              "and deferred", v.get("scanner") == "lockbox_unavailable", str(v))
        check("KL13 a suite that deletes its sidecar fails (sidecar_removed): deleting it erases nothing",
              v.get("eraser") == "fail" and "sidecar_removed" in proc.stdout, str(v))
        check("KL14 a sidecar line that is not exactly `<code> <module>` never defers",
              v.get("forger") == "fail" and "extra words" not in proc.stdout, str(v))
    finally:
        w.close()


def protected() -> None:
    section("[PM] protected: the key is required, nothing defers, failing suites print ids only")
    w = World(["plain", "caught", "uncaught", "other_code", "leaky", "leaky_crash", "open_fail", "lost_key",
               "label_leak", "colon_leak", "stranger_leak", "stranger_crash"])
    try:
        proc, _ = w.run("--lockbox", "protected", name="nokey")
        check("PM1 protected mode refuses to start without the key (exit 6)",
              proc.returncode == 6 and "AUXSAYS_LOCKBOX_KEY is not set" in proc.stderr, proc.stderr[-300:])
        proc, r = w.run("--lockbox", "protected", key=True, name="pk")
        v = verdicts(r)
        check("PM2 with the key, members that load the module pass", v.get("caught") == "pass"
              and v.get("uncaught") == "pass" and v.get("plain") == "pass", str(v))
        check("PM3 any sidecar record fails in protected mode, even one the suite caught",
              v.get("other_code") == "fail" and "protected mode defers nothing" in proc.stdout, str(v))
        check("PM4 a failing member prints its check id ...", "FAIL H.1" in proc.stdout, proc.stdout[-900:])
        check("PM5 ... but never its failure detail or output tail",
              "zq-locked-constant" not in proc.stdout + proc.stderr, "decrypted text reached the log")
        check("PM6 a failing suite that reaches no encrypted module is held to the same rule: id, no detail",
              "FAIL N.1" in proc.stdout and "visible detail" not in proc.stdout, proc.stdout[-600:])
        check("PM10 a FAIL line whose next token is not exactly a check id (a value in the label, "
              "`FAIL: value`) prints as FAIL #<n>",
              v.get("label_leak") == "fail" and v.get("colon_leak") == "fail"
              and proc.stdout.count("FAIL #1") >= 2, proc.stdout[-900:])
        check("PM11 a suite the derivation cannot see (a run-time import) prints only its id when it "
              "fails and no output tail when it crashes",
              v.get("stranger_leak") == "fail" and v.get("stranger_crash") == "fail"
              and "FAIL X.1" in proc.stdout and "RuntimeError" not in proc.stdout + proc.stderr,
              proc.stdout[-900:])
        check("PM7 the receipt states protected and defers nothing",
              r is not None and r["lockbox_mode"] == "protected"
              and "lockbox_unavailable" not in v.values(), str(v))
        check("PM9 a member whose child process lost the key fails: key_missing never defers with a key",
              v.get("lost_key") == "fail", str(v))
    finally:
        w.close()
    # The verdict rule itself, not only the caller that happens never to pass membership in protected
    # mode: even a suite claimed as a member, with key_missing alone, is never deferred under the key.
    rule = load(RUNNER, "runner_rule")
    facts: dict = {}
    got = rule._lockbox_verdict((True, "1/1", 1, 0, 0, 0.1), ["key_missing lib.locked_x"], "",
                                mode="protected", member=True, facts=facts)
    check("PM12 the verdict rule defers nothing in protected mode, even for a member with key_missing alone",
          got[0] is False and not facts.get("deferred") and "protected mode defers nothing" in got[1],
          f"{got[:2]} {facts}")
    w = World(["plain"], corrupt=True)
    try:
        proc, _ = w.run("--lockbox", "protected", key=True, name="bad")
        check("PM8 a bundle that fails the loader self-check refuses protected mode, naming only the code",
              proc.returncode == 6 and "blob_digest_mismatch lib.locked_x" in proc.stderr
              and "zq-locked-constant" not in proc.stderr, proc.stderr[-300:])
    finally:
        w.close()


def derivation() -> None:
    section("[DV] the locked-suite set is derived from the static import closure")
    w = World(["plain", "caught", "stranger", "via_mid"])
    try:
        mod = w.runner()
        names = list(w.paths.values())
        got = {Path(n).stem[len("test_k_"):] for n in mod.lockbox_suites(names, {"lib.locked_x"})}
        check("DV1 direct and transitive importers are members; the rest are not",
              got == {"caught", "via_mid"}, str(sorted(got)))
        check("DV2 no locked module: no members, and nothing is read", mod.lockbox_suites(names, set()) == set())
        scan = [w.paths["caught"].replace("caught", "scanner")]
        (w.root / scan[0]).write_text(SUITES["scanner"], encoding="utf-8")
        check("DV3 a suite reaching the source reader is a member whenever anything is locked, and "
              "not otherwise", mod.lockbox_suites(scan, {"lib.locked_x"}) == set(scan)
              and mod.lockbox_suites(scan, set()) == set(), str(mod.lockbox_suites(scan, {"lib.locked_x"})))
    finally:
        w.close()


def aggregate() -> None:
    section("[AG] the aggregator: keyless deferral is KEYLESS, derived, and mode-consistent")
    w = World(["plain", "caught"])
    try:
        proc, r = w.run(name="ok")
        res = w.aggregate("ok")
        codes = {c for c, _ in res["reasons"]}
        check("AG1 a keyless run with a derived member deferred is accepted ...",
              proc.returncode == 0 and res["accepted"], f"rc={proc.returncode} {res['reasons']}")
        agg = load(AGGREGATOR, "agg_render")
        text = "\n".join(agg.render(res, 1))
        check("AG2 ... and labelled KEYLESS with the deferred suites and checks",
              "AGGREGATE ACCEPTED (KEYLESS) -- 1 suites / 1 checks LOCKBOX_UNAVAILABLE" in text, text[-400:])
        res = w.aggregate("ok", mode="protected")
        codes = {c for c, _ in res["reasons"]}
        check("AG3 the same receipts judged protected are rejected (mode mismatch and a deferral)",
              not res["accepted"] and "LOCKBOX_UNAVAILABLE" in codes, str(codes))
        receipt = w.out / "ok" / "integrity-receipt-shard-1-of-1" / "receipt.json"
        original = receipt.read_text(encoding="utf-8")
        data = json.loads(original)
        data["suites"] = [dict(s, verdict="lockbox_unavailable") for s in data["suites"]]
        receipt.write_text(json.dumps(data), encoding="utf-8")
        res = w.aggregate("ok")
        codes = {c for c, _ in res["reasons"]}
        check("AG4 a deferral claimed for a suite that reaches no locked module -> LOCKBOX_SET_MISMATCH",
              not res["accepted"] and "LOCKBOX_SET_MISMATCH" in codes, str(codes))
        data["lockbox_mode"] = "sideways"
        receipt.write_text(json.dumps(data), encoding="utf-8")
        res = w.aggregate("ok")
        check("AG5 a receipt with an unknown lock-box mode is malformed",
              not res["accepted"] and "MALFORMED_RECEIPT" in {c for c, _ in res["reasons"]}, str(res["reasons"]))
        data = json.loads(original)
        data["lockbox_mode"] = "protected"
        receipt.write_text(json.dumps(data), encoding="utf-8")
        res = w.aggregate("ok", mode="protected")
        codes = {c for c, _ in res["reasons"]}
        check("AG7 a receipt that claims protected mode yet carries a deferral is refused for the deferral",
              not res["accepted"] and "LOCKBOX_UNAVAILABLE" in codes, str(res["reasons"]))
    finally:
        w.close()
    proc = subprocess.run([sys.executable, str(AGGREGATOR), "--receipts", ".", "--shards", "1",
                           "--needs-result", "success", "--lockbox-mode", "sideways"],
                          capture_output=True, text=True)
    check("AG6 the CLI refuses an unknown --lockbox-mode", proc.returncode not in (0, 1), f"rc={proc.returncode}")


def nothing_locked() -> None:
    section("[NL] with an empty trust file nothing changes")
    w = World(["plain", "open_fail"], locked=False)
    try:
        proc, r = w.run()
        v = verdicts(r)
        check("NL1 verdicts are the plain ones, nothing deferred, keyless stated",
              v == {"plain": "pass", "open_fail": "fail"} and r["lockbox_mode"] == "keyless"
              and "deferred" not in proc.stdout, f"{v} {proc.stdout[-300:]}")
        proc, r = w.run("--lockbox", "protected", key=True, name="p")
        check("NL2 protected mode with nothing locked runs the same suites to the same verdicts",
              verdicts(r) == {"plain": "pass", "open_fail": "fail"} and "FAIL N.1" in proc.stdout,
              proc.stdout[-300:] + proc.stderr[-300:])
    finally:
        w.close()


def main() -> int:
    for part in (keyless, protected, derivation, aggregate, nothing_locked):
        part()
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
