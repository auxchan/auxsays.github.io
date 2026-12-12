#!/usr/bin/env python3
"""A product whose encrypted code cannot be loaded fails alone, before it spends a request.

The real collection runner (run_patch_evidence_collection.main, --write) runs in a scratch git
repository: a copy of auxsays/scripts, _data and updates with lib/acrobat_tiering.py removed and served
instead from a bundle sealed with throwaway keys. The trust file and the bundle live OUTSIDE the
scratch tree, so they are never part of what a run may change. Four products run, in this order: an
OBS stub, Acrobat Reader and Acrobat Pro (the real collector over a fake transport), and a ComfyUI
stub. The clock is frozen and the network is refused at the socket.

  S  setup: a warm-up run, committed; then a no-fault control run from that commit. The control
     proves the checks below are not vacuous: Acrobat makes requests, its surface changes, and the
     stubs write back.
  F  each fault (no key, a wrong key, damaged ciphertext, a bad signature, an untrusted signer, a
     substituted module, a bundle below the release floor, a signed module that raises while importing
     (an exception, SystemExit or KeyboardInterrupt; also one whose compilation warns), a signed
     module that hides a failed locked import
     of its own, a malformed trust file): the run exits 0;
     Reader and Pro fail with `lockbox_unavailable:<code>`; Acrobat makes 0 requests (except with a
     malformed trust file, whose product map is unknown, so nothing is loaded ahead); its evidence,
     tier files, generated records, ledger rows and method-health rows are byte-identical to before;
     the stubs write back exactly as in the control; each Acrobat product gets fresh not-collected
     health rows (none for a patch whose rows are all switched off) and nothing else in the health
     file differs; no `<lockbox:` frame, key or module
     constant reaches stdout or stderr; the step output names both products.
  A  when every product is unavailable the run exits 1 and writes nothing.
  C  a product that catches the loader's error itself still fails as not collected, also when it then
     fails some other way. A product whose code loads but whose collector then fails keeps its
     not-collected rows (it was still not collected).
  W  a warning from locked code is never printed with its <lockbox: name or its text: one it issues
     at import or at a later call (also when the caller imported it inside its own catch_warnings
     block), one its compilation raises (an invalid escape sequence: in a healthy run and in a fault
     run), and one from parsing its served source the way a source scan does.
  V  over a tree that carries not-collected rows: the lane's method-health validator accepts it, the
     registry join does not call the runner's rows unregistered, product coverage reads impaired (not
     operating) without counting them as a method, the record limitation sentence ignores them, and the
     monitoring card never dates a check from them.
  L  a product WITH live consensus records (OBS, mapped to the locked module here) that was not
     collected: the collect job's post-collect writers (the consensus build and every product's record
     writer, at a frozen clock) leave every record and data file byte-identical to the same tree without
     the not-collected rows, and its records stay live.
  R  recovery: a fault run followed by a no-fault run leaves the tree byte-identical to the control.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_lockbox_runner_isolation.py
"""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from lib import lockbox as lb  # noqa: E402
from lib import production_sources as ps  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []

READER, PRO = "adobe-acrobat-reader", "adobe-acrobat-pro"
ACROBAT = (READER, PRO)
STUBS = ("obs-studio", "comfyui")
ORDER = ("obs-studio", READER, PRO, "comfyui")
LOCKED_PATH = "lib/acrobat_tiering.py"
LOCKED_NAME = "lib.acrobat_tiering"
MARKER_METHOD = "locked_code_load"
CANARY = "zq-runner-isolation-canary"
WARM_CLOCK = "2026-12-01T06:00:00Z"
RUN_CLOCK = "2026-12-02T06:00:00Z"
COMMIT = "c" * 40
DATA_DIRS = ("_data", "updates")
# Newest records kept per product: Acrobat's rotation visits 10 a run, so 12 makes two runs differ.
KEEP_RECORDS = {"obs-studio": 2, READER: 12, PRO: 12, "comfyui": 2}
# A Reader patch whose only health row is switched off: it must never get a not-collected row.
DISABLED_ONLY = "20.001.20001"
# The product with live consensus records the L checks use (the stub product, mapped to the locked
# module there), and how a record stores that state.
LIVE_PRODUCT = "obs-studio"
LIVE_STATE = "\nevidence_state: consensus_live\n"
# Two lines whose COMPILATION warns (an invalid escape sequence, and `is` with a literal). The warning
# would name the module's <lockbox: file and line and quote the escape.
COMPILE_WARNS = b'\n_ZQ_PATTERN = "\\d+ zq-escape"\n_ZQ_SAME = _ZQ_PATTERN is "zq"\n'
# A second locked module for the light probe below: it warns when compiled and when called.
WARNS_PATH = "lib/zz_warns.py"
CALL_CANARY = "zq-call-time-canary"
WARNS_SRC = (b"import warnings\n" + COMPILE_WARNS
             + f"\n\ndef warn_later():\n    warnings.warn({CALL_CANARY!r})\n".encode())

# The child: install the finder for the bundle outside the tree, freeze the clocks, refuse the network
# at the socket, count every request the Acrobat collector sends through its transport, register the
# two stubs beside the real Acrobat entries, and run the real main().
DRIVER = r'''
import json, os, socket, sys, time
from datetime import datetime, timezone

scripts, trust_file, data_dir, mode, clock, report = sys.argv[1:7]
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
CONNECTS = []


def _refuse(*args, **kwargs):
    CONNECTS.append(1)
    raise OSError("network refused by the test")


socket.socket.connect = _refuse
socket.create_connection = _refuse

from lib import lockbox as lb
sys.meta_path.insert(0, lb.LockboxFinder(scripts, data_dir=data_dir, trust_file=trust_file))

import run_patch_evidence_collection as R
from lib import rejection_ledger
from patch_collectors import adobe_acrobat_community as ac
from patch_collectors import base
from patch_collectors import runtime_budget as rb

now = datetime.strptime(clock, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
base.utc_now = lambda: clock
ac.utc_now = lambda: clock
ac._now = lambda: now
rejection_ledger.today_utc = lambda: clock[:10]
time.monotonic = lambda: 1000.0
time.sleep = lambda seconds: None
REQUESTS = []


class _Resp:
    def __init__(self, payload, status=200):
        self.status, self.headers = status, {"Content-Type": "application/json"}
        self.body = json.dumps(payload).encode()


def _fake_request(url, *, budget, endpoint_family="", headers=None, data=None, method=None, max_bytes=0):
    REQUESTS.append(url.split("/")[2])
    if "searchToken" in url:
        return _Resp({"client_id": "APP", "token": "T", "availableIndexes": ["idx"]})
    if "algolia.net" in url:
        return _Resp({"hits": []})
    if "getTopics" in url:
        return _Resp([])
    return _Resp({}, status=404)


rb.bounded_request = _fake_request


class Stub:
    def __init__(self, pid, method, source_type):
        self.pid, self.method, self.source_type = pid, method, source_type

    def collect(self, ctx):
        if mode in ("swallow", "swallow_raise") and self.pid == "comfyui":
            try:  # code that needs a locked module it was not mapped to, and hides the failure
                import lib.acrobat_tiering  # noqa: F401
            except Exception:
                pass
            if mode == "swallow_raise":  # ...and then fails some other way
                raise RuntimeError("a later failure")
        if mode == "leak" and self.pid == "comfyui":  # writes twenty lines of the locked module's source
            src = lb.active_finder().plaintext_for("lib.acrobat_tiering")[0].decode("utf-8").splitlines()
            record = sorted(base.GENERATED_DIR.glob("*-comfyui-*.md"))[-1]
            with open(record, "a", encoding="utf-8") as handle:
                handle.write("\n" + "\n".join(src[len(src) // 2:len(src) // 2 + 20]) + "\n")
        notes = "test stub"
        if mode == "leak_health" and self.pid == "comfyui":  # twenty locked lines in its health row's notes
            src = lb.active_finder().plaintext_for("lib.acrobat_tiering")[0].decode("utf-8").splitlines()
            notes = "\n".join(src[len(src) // 2:len(src) // 2 + 20])
        version = base.newest_first(base.generated_records(self.pid))[0].update_version
        row = base.method_health_row(
            product_id=self.pid, update_version=version, method_id=self.method,
            source_type=self.source_type, status="no_results", candidates_found=0, accepted_reports=0,
            rejected_reports=0, blocked_reason=None, last_run=base.utc_now(), notes=notes)
        if mode == "leak_health" and self.pid == "comfyui":  # ...and as a rejected candidate's reason
            row[rejection_ledger.CANDIDATES_KEY] = [{"source_url": "https://example.invalid/t/1", "reason": notes}]
        return [{"product_id": self.pid, "accepted_count": 0, "rejected_count": 0, "method_health": [row]}]


real = R.build_collectors({"AUXSAYS_ENABLE_ACROBAT_CONSENSUS": "true"})


def _fails_after_loading():  # its locked code loaded; the collector then fails some other way
    raise RuntimeError("a later failure")


acrobat = (lambda pid: _fails_after_loading) if mode == "acrobat_raise" else (lambda pid: real[pid])
registry = {"obs-studio": lambda: Stub("obs-studio", "obs_forum", "obs_forum_thread"),
            "adobe-acrobat-reader": acrobat("adobe-acrobat-reader"),
            "adobe-acrobat-pro": acrobat("adobe-acrobat-pro"),
            "comfyui": lambda: Stub("comfyui", "github_issues", "github_issue")}
order = ["obs-studio", "adobe-acrobat-reader", "adobe-acrobat-pro", "comfyui"]
if mode == "acrobat_only":
    order = ["adobe-acrobat-reader", "adobe-acrobat-pro"]
R.build_collectors = lambda env=None: registry
argv = ["--write", "--since", "2026-10-01", "--max-pages", "1"]
for pid in order:
    argv += ["--product-id", pid]
rc = 1
try:
    rc = R.main(argv)
finally:
    with open(report, "w", encoding="utf-8") as handle:
        json.dump({"requests": len(REQUESTS), "connects": len(CONNECTS)}, handle)
sys.exit(rc)
'''


def check(label: str, condition: bool, detail: str = "") -> None:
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


# --------------------------------------------------------------------------- scratch repository
def _git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def git(root: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "-c", "user.name=test",
         "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
         "-c", f"safe.directory={root.as_posix()}", "-C", str(root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_git_env(), timeout=300)
    if out.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {out.stderr[-300:]}")
    return out.stdout


def _load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # flat data files; only read here, once


def _front_matter_text(path: Path) -> str:
    """The front matter of a generated record, as text."""
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---", 3)
    return text[:end] if text.startswith("---") and end > 0 else ""


def live_records(aux: Path, pid: str) -> list[str]:
    """Names of the generated records of ``pid`` whose stored state is live consensus."""
    return sorted(p.name for p in (aux / "updates" / "generated").glob(f"*-{pid}-*.md")
                  if LIVE_STATE in _front_matter_text(p))


def build_tree(root: Path) -> Path:
    """A scratch repository holding the runner's inputs, with the locked module's plaintext removed.

    The real data is cut down to the four products and their newest records (KEEP_RECORDS each), so
    a run takes seconds rather than the minutes a full corpus parse costs; every row kept is the
    real row, and every run starts from the same committed copy."""
    from patch_collectors import base  # noqa: PLC0415 -- its writers give the files their real format
    from lib import rejection_ledger  # noqa: PLC0415

    aux = root / "auxsays"
    skip = shutil.ignore_patterns("__pycache__", "tests", "node_modules")
    shutil.copytree(_SCRIPTS, aux / "scripts", ignore=skip)
    shutil.copytree(_REPO / "auxsays" / "_data", aux / "_data", ignore=skip)
    shutil.copyfile(_REPO / "auxsays" / "_config.yml", aux / "_config.yml")  # the monitoring thresholds
    (aux / "scripts" / LOCKED_PATH).unlink()
    src_records = _REPO / "auxsays" / "updates" / "generated"
    dst_records = aux / "updates" / "generated"
    dst_records.mkdir(parents=True)
    kept: set[tuple[str, str]] = set()
    for pid in ORDER:
        mine = sorted((n for n in os.listdir(src_records) if f"-{pid}-" in n and n.endswith(".md")), reverse=True)
        names = set(mine[:KEEP_RECORDS[pid]])
        if pid == LIVE_PRODUCT:  # and every record of it that is live, for the L checks
            names |= {n for n in mine if LIVE_STATE in _front_matter_text(src_records / n)}
        for name in sorted(names):
            shutil.copyfile(src_records / name, dst_records / name)
            data, _body = base.load_front_matter_and_body(dst_records / name)
            kept.add((pid, str(data.get("update_version") or "").strip()))

    def keep(row: dict) -> bool:
        return (str(row.get("product_id") or ""), str(row.get("update_version") or "").strip()) in kept

    data = aux / "_data"
    evidence = _load_yaml(data / "consensus_evidence.yml")
    base.write_evidence_file([r for r in evidence["evidence"] if isinstance(r, dict) and keep(r)],
                             data / "consensus_evidence.yml")
    health = _load_yaml(data / "evidence_method_health.yml")
    off = base.method_health_row(
        product_id=READER, update_version=DISABLED_ONLY, method_id="adobe_community_algolia_search",
        source_type="adobe_community_bug_report", status="disabled", candidates_found=0, accepted_reports=0,
        rejected_reports=0, blocked_reason=None, last_run="2026-11-01T06:00:00Z", notes="switched off (test)")
    base.write_method_health_file([r for r in health["methods"] if isinstance(r, dict) and keep(r)] + [off],
                                  data / "evidence_method_health.yml")
    ledger = data / "rejection_ledger.yml"
    rows = _load_yaml(ledger)["rejections"]
    ledger.write_text(rejection_ledger.dump([r for r in rows if isinstance(r, dict) and keep(r)]), encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    return aux


def reset(root: Path) -> None:
    git(root, "reset", "-q", "--hard", "HEAD")
    git(root, "clean", "-fdq")


def snapshot(aux: Path) -> dict[str, str]:
    """sha256 of every file the runner could write (the data and record trees)."""
    out = {}
    for name in DATA_DIRS:
        for dirpath, _dirs, files in os.walk(aux / name):
            for fn in files:
                p = Path(dirpath) / fn
                out[p.relative_to(aux).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _rows(path: Path, key: str) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    rows = data.get(key) if isinstance(data, dict) else data
    return [r for r in (rows or []) if isinstance(r, dict)]


def health_rows(aux: Path) -> list[dict]:
    return _rows(aux / "_data" / "evidence_method_health.yml", "methods")


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def product_surface(aux: Path, products: tuple[str, ...]) -> str:
    """One digest over everything a run could write for ``products``: their evidence rows, both
    Acrobat tier files (when Acrobat is named), their generated records, their rejection-ledger rows,
    and their method-health rows other than the not-collected rows."""
    data = aux / "_data"
    parts: dict = {
        "evidence": [r for r in _rows(data / "consensus_evidence.yml", "evidence")
                     if r.get("product_id") in products],
        "ledger": [r for r in _rows(data / "rejection_ledger.yml", "rejections") if r.get("product_id") in products],
        "health": [r for r in health_rows(aux)
                   if r.get("product_id") in products and r.get("method_id") != MARKER_METHOD],
    }
    if READER in products:
        for name in ("acrobat_update_linked_evidence.yml", "recent_acrobat_reports.yml"):
            p = data / name
            parts[name] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    records = {}
    for p in sorted((aux / "updates").rglob("*")):
        if p.is_file() and any(pid in p.name for pid in products):
            records[p.relative_to(aux).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    parts["records"] = records
    return _digest(parts)


# ------------------------------------------------------------------------------------- bundles
class Keys:
    def __init__(self) -> None:
        self.priv, self.pub = lb.keygen_decrypt()
        self.sign_priv, self.sign_pub = lb.keygen_sign()

    @property
    def key(self) -> str:
        return base64.b64encode(self.priv).decode()


def write_bundle(out: Path, keys: Keys, source: bytes, *, floor: int = 1,
                 signer: Keys | None = None, extra: dict[str, bytes] | None = None,
                 also_mapped: tuple[str, ...] = ()) -> tuple[Path, Path]:
    """A sealed bundle of the locked module and its trust file, both under ``out`` (outside the tree).
    ``signer`` signs the release in place of ``keys`` while the trust file still names ``keys``.
    ``extra`` seals more locked modules ({path: source}); ``also_mapped`` maps more products to the
    locked module."""
    if out.exists():
        shutil.rmtree(out)
    data = out / "lockbox_data"
    sources = {LOCKED_PATH: source, **(extra or {})}
    lb.build_release(sources, keys.pub, (signer or keys).sign_priv, 1, COMMIT, data)
    names = sorted(lb.module_name(path)[0] for path in sources)
    trust = {"verify_keys": {lb.key_id(keys.sign_pub): base64.b64encode(keys.sign_pub).decode()},
             "release_floor": floor, "formats": [lb.FORMAT_VERSION], "locked_modules": names,
             "shadow_modules": [],
             "product_modules": {pid: [LOCKED_NAME] for pid in (READER, PRO, *also_mapped)}}
    trust_file = out / "lockbox_trust.json"
    trust_file.write_text(json.dumps(trust), encoding="utf-8")
    return trust_file, data


def resign(data: Path, keys: Keys, manifest: dict) -> None:
    body, sig = lb.sign_manifest(manifest, keys.sign_priv)
    (data / lb.MANIFEST).write_bytes(body)
    (data / lb.SIGFILE).write_bytes(sig)


# ---------------------------------------------------------------------------------------- a run
class Run:
    def __init__(self, rc: int, stdout: str, stderr: str, output: str, summary: str, report: dict) -> None:
        self.rc, self.stdout, self.stderr, self.output, self.summary = rc, stdout, stderr, output, summary
        self.report = report
        start = stdout.find('{\n  "generated_at"')
        self.payload = json.loads(stdout[start:]) if start >= 0 else {}
        self.collectors = {c["product_id"]: c for c in self.payload.get("collectors", [])}

    @property
    def text(self) -> str:
        return self.stdout + "\n" + self.stderr


def run(work: Path, aux: Path, trust_file: Path, data: Path, *, key: str | None, clock: str = RUN_CLOCK,
        mode: str = "all") -> Run:
    """One child run of the real runner against the scratch tree."""
    driver = work / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    report, output, summary = work / "report.json", work / "github_output.txt", work / "summary.md"
    for p in (report, output, summary):
        if p.exists():
            p.unlink()
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUXSAYS_LOCKBOX_")}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8",
                "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_OUTPUT": str(output),
                "GITHUB_STEP_SUMMARY": str(summary)})
    env.pop("AUXSAYS_ORCHESTRATED_PRODUCTS", None)
    if key is not None:
        env[lb.KEY_ENV] = key
    proc = subprocess.run([sys.executable, "-B", str(driver), str(aux / "scripts"), str(trust_file), str(data),
                           mode, clock, str(report)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=600, cwd=str(work))
    rep = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    out = output.read_text(encoding="utf-8") if output.exists() else ""
    summ = summary.read_text(encoding="utf-8") if summary.exists() else ""
    return Run(proc.returncode, proc.stdout, proc.stderr, out, summ, rep)


def locked_constants(source: str) -> set[str]:
    """String constants of 8+ characters in the locked module that no other production module holds,
    so their appearance in a run's output could only have come from the locked code."""
    mine = {n.value for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) >= 8}
    others = [s.text for s in ps.iter_production_sources("**/*.py", expect=["run_patch_evidence_collection.py"])
              if not s.rel.endswith(LOCKED_PATH)]
    return {c for c in mine if not any(c in text for text in others)}


# A light child (no runner): the finder for a bundle outside the tree, then one way locked code reaches
# the warnings machinery after its import. "scoped": imported inside the caller's own catch_warnings
# block, then called after that block ended. "parse": its served source parsed, as a source scan does.
# "finder_in_catch": the finder itself made inside the caller's catch_warnings block, the module imported
# and called after it. "served_in_catch": the source handed out inside such a block, parsed after it.
# Any other mode is a plain file path: the same text parsed outside the lock box, in a process that
# made no finder (the control: a process holding locked code shows no syntax warning at all).
PROBE = r'''
import ast, sys, warnings
from pathlib import Path

scripts, trust_file, data_dir, mode = sys.argv[1:5]
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
from lib import lockbox as lb


def install():
    sys.meta_path.insert(0, lb.LockboxFinder(scripts, data_dir=data_dir, trust_file=trust_file))


if mode == "finder_in_catch":
    with warnings.catch_warnings():
        install()
    import lib.zz_warns as m
    m.warn_later()
elif mode in ("scoped", "parse", "served_in_catch"):  # the control holds no locked code
    install()
if mode == "scoped":
    with warnings.catch_warnings():
        import lib.zz_warns as m
    m.warn_later()
elif mode == "parse":
    ast.parse(lb.served_source("lib/zz_warns.py", Path(scripts)))
elif mode == "served_in_catch":
    with warnings.catch_warnings():
        src = lb.served_source("lib/zz_warns.py", Path(scripts))
    ast.parse(src)
elif mode != "finder_in_catch":
    ast.parse(Path(mode).read_text(encoding="utf-8"))
print("probe done")
'''


def probe(work: Path, aux: Path, trust_file: Path, data: Path, key: str, mode: str) -> subprocess.CompletedProcess:
    script = work / "probe.py"
    script.write_text(PROBE, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUXSAYS_LOCKBOX_")}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8", lb.KEY_ENV: key})
    return subprocess.run([sys.executable, "-B", str(script), str(aux / "scripts"), str(trust_file), str(data),
                           mode], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                          timeout=300, cwd=str(work))


# ------------------------------------------------------------------------------------ the workflow
WORKFLOW = _REPO / ".github" / "workflows" / "obs-evidence-collection.yml"
GATE = "Fail the run when a fail-soft step failed"
DISPATCH = {"DISPATCH_SINCE": "since", "DISPATCH_PRODUCT_ID": "product_id",
            "DISPATCH_UPDATE_VERSION": "update_version", "DISPATCH_DRY_RUN": "dry_run"}


def bash(script: str, env: dict, cwd: Path) -> subprocess.CompletedProcess:
    """Run a step script the way the runner does (bash -e), with only ``env`` added."""
    exe = shutil.which("bash")
    if exe is None:
        raise RuntimeError("bash is required to execute the workflow's step scripts")
    path = cwd / "step.sh"
    path.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run([exe, "-e", path.name], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, **env}, cwd=str(cwd), timeout=120)


def args_of(proc: subprocess.CompletedProcess) -> list[str]:
    """The arguments the step would pass to the runner (printed one per ARG= line in place of it)."""
    return [ln[4:] for ln in proc.stdout.splitlines() if ln.startswith("ARG=")]


def workflow_checks(work: Path) -> None:
    section("W  the collect job: dispatch inputs as data, and the final gate")
    wf = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = wf["jobs"]["collect"]["steps"]
    inlined = [s.get("name") for s in steps if "github.event.inputs" in str(s.get("run") or "")]
    check("W1 no step of the collect job splices a dispatch input into its script", not inlined, str(inlined))
    collect = next(s for s in steps if s.get("id") == "collect")
    env = collect.get("env") or {}
    check("W2 the collect step receives each dispatch input as an environment value",
          all(str(env.get(k, "")).replace(" ", "") == "${{github.event.inputs.%s}}" % v for k, v in DISPATCH.items()),
          str({k: env.get(k) for k in DISPATCH}))
    script = str(collect["run"]).replace('python auxsays/scripts/run_patch_evidence_collection.py "${args[@]}"',
                                         "printf 'ARG=%s\\n' \"${args[@]}\"")
    base_env = {k: "" for k in DISPATCH}
    ok = bash(script, {**base_env, "DISPATCH_PRODUCT_ID": "obs-studio", "DISPATCH_UPDATE_VERSION": "32.0.1, 32.0.2",
                       "DISPATCH_DRY_RUN": "true", "DISPATCH_SINCE": "2026-11-01"}, work)
    sched = bash(script, base_env, work)
    check("W3 executed: dispatch values become exactly the runner's arguments, and a scheduled run (no "
          "inputs) writes over the 45-day horizon",
          ok.returncode == 0 and args_of(ok) == [
              "--since-days", "45", "--max-pages", "5", "--since", "2026-11-01", "--product-id", "obs-studio",
              "--update-version", "32.0.1", "--update-version", "32.0.2", "--dry-run"]
          and sched.returncode == 0 and args_of(sched) == [
              "--since-days", "45", "--max-pages", "5", "--write"],
          ok.stdout + ok.stderr + "|" + sched.stdout + sched.stderr)
    planted = work / "planted"
    hostile = bash(script, {**base_env, "DISPATCH_PRODUCT_ID": "$(touch planted);touch planted`touch planted`"}, work)
    check("W4 executed: a hostile product id is refused as data and runs nothing",
          hostile.returncode == 2 and not planted.exists() and "Invalid product_id" in hostile.stdout,
          f"rc={hostile.returncode} {hostile.stdout[-200:]}")
    gate = [s for s in steps if s.get("name") == GATE]
    cond = " ".join(str(gate[0].get("if") or "").split()) if gate else ""
    genv = (gate[0].get("env") or {}) if gate else {}
    check("W5 the final gate also fires when the collect step names an unavailable product",
          len(gate) == 1 and cond.startswith("${{ always() && (")
          and "|| steps.collect.outputs.lockbox_unavailable != '') }}" in cond
          and str(genv.get("LOCKED", "")).replace(" ", "") == "${{steps.collect.outputs.lockbox_unavailable}}",
          cond + str(genv))
    gscript = str(gate[0]["run"]) if gate else "exit 0"
    locked = bash(gscript, {"LOCKED": f"{READER},{PRO}", "READER": "ok", "PRO": "ok"}, work)
    promo = bash(gscript, {"LOCKED": "", "READER": "failed", "PRO": "ok"}, work)
    errors = [ln for ln in locked.stdout.splitlines() if ln.startswith("::error::")]
    check("W6 executed: the gate fails the run naming only the product ids, and still fails on a failed "
          "promotion step",
          locked.returncode == 1 and len(errors) == 1 and f": {READER},{PRO}." in errors[0]
          and "promotion" not in locked.stdout
          and promo.returncode == 1 and "fail-soft step failed" in promo.stdout and "not collected" not in promo.stdout,
          locked.stdout + "|" + promo.stdout)


# ----------------------------------------------------------------------------- health consumers
# Read in a child against the scratch tree after a fault run, so every consumer reads the tree's own
# files through its own module paths: the registry join, product coverage and the record limitation.
CONSUMERS = r'''
import json, sys
from datetime import datetime, timezone

scripts, report, marker, readers = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(",")
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
from lib import acquisition_methods as am
import apply_consensus_to_records as acr
import build_coverage_projection as cov
from patch_collectors import base

rows = base.load_method_health(base.METHOD_HEALTH_PATH)
now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
plain = [r for r in rows if r.get("method_id") != marker]
out = {"markers": sum(1 for r in rows if r.get("method_id") == marker),
       "unregistered": am.unregistered_health_methods({str(r.get("method_id") or "") for r in rows} - {""}),
       "coverage": {}}
# Coverage is read as of the run's frozen clock: the copied corpus holds real rows dated after it, which
# a run at that clock could not have seen. What is left is the warm-up's own rows (fresh, healthy) and
# the fault run's not-collected rows.
def asof(items):
    return [r for r in items if (cov.parse_instant(r.get("last_run")) or now) <= now]


for pid in readers:
    mine = asof([r for r in rows if r.get("product_id") == pid])
    clean = asof([r for r in plain if r.get("product_id") == pid])
    out["coverage"][pid] = {
        "state": cov.community_state(mine, now=now, max_age_days=14),
        "state_without": cov.community_state(clean, now=now, max_age_days=14),
        "measure": cov.collection_measurement(mine),
        "measure_without": cov.collection_measurement(clean)}
SENTENCE = "unavailable during the last check"
marked = sorted({(str(r["product_id"]), str(r["update_version"]), str(r.get("target_build") or ""))
                 for r in rows if r.get("method_id") == marker and r.get("product_id") in readers})


def sentences():
    return sum(1 for pid, ver, build in marked
               if any(SENTENCE in s for s in acr._public_source_limitations(pid, ver, [], "low", build=build)))


out["limitation_marked"] = len(marked)
out["limitation_sentences"] = sentences()
# The same patches with a real method's row in the marker's place DO publish the sentence, so 0 above
# is a decision, not a sentence that can no longer appear.
swapped = [dict(r, method_id="adobe_community_algolia_search") if r.get("method_id") == marker else r for r in rows]
acr._load_method_health_rows = lambda: swapped
out["limitation_sentences_if_real_method"] = sentences()
with open(report, "w", encoding="utf-8") as handle:
    json.dump(out, handle)
'''
TEMPLATE = _REPO / "auxsays" / "_includes" / "monitoring-status.html"

# One post-collect step of the collect job, in a child against one copy of the scratch tree, with every
# clock those writers read frozen, so two copies that differ only in their not-collected rows can be
# compared byte for byte.
CHAIN_STEP = r'''
import sys
from datetime import datetime, timezone

scripts, clock, step, args = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
NOW = datetime.strptime(clock, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz is not None else NOW.replace(tzinfo=None)

    @classmethod
    def utcnow(cls):
        return NOW.replace(tzinfo=None)


from lib import normalize
from patch_collectors import base

base.utc_now = lambda: clock
normalize.utc_now = lambda: clock
module = __import__(step)
module.datetime = Frozen
sys.exit(module.main(args))
'''


def post_collect_chain(work: Path, aux: Path, clock: str) -> dict[str, int]:
    """The collect job's post-collect writers over one tree, in workflow order, each in its own child: the
    consensus build, then the record writer for every product in the tree. (Its QA and audit steps only
    read; they need the whole site, which this cut-down tree does not hold.)"""
    script = work / "chain_step.py"
    script.write_text(CHAIN_STEP, encoding="utf-8")
    steps = [("build_consensus_from_evidence", [])]
    steps += [("apply_consensus_to_records", ["--product-id", pid, "--write-all", "--confirm-write"])
              for pid in ORDER]
    rcs: dict[str, int] = {}
    for i, (step, args) in enumerate(steps):
        proc = subprocess.run([sys.executable, "-B", str(script), str(aux / "scripts"), clock, step, *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"},
                              cwd=str(aux.parent), timeout=600)
        rcs[f"{i}:{step}:{' '.join(args[:2])}"] = proc.returncode
    return rcs


def live_checks(work: Path, root: Path, aux: Path, keys: "Keys", source: bytes) -> None:
    """A product with live consensus records, not collected: the post-collect writers leave its records
    (and everything else) exactly as they would be without the not-collected rows."""
    from patch_collectors import base  # noqa: PLC0415

    section("L  a product with live consensus records that was not collected")
    live_before = live_records(aux, LIVE_PRODUCT)
    trust_file, data = write_bundle(work / "live", keys, source, also_mapped=(LIVE_PRODUCT,))
    before = product_surface(aux, (LIVE_PRODUCT,))
    r = run(work, aux, trust_file, data, key=None)
    rows = health_rows(aux)
    marked = [x for x in rows if x.get("method_id") == MARKER_METHOD and x.get("product_id") == LIVE_PRODUCT]
    check(f"L1 with {LIVE_PRODUCT} mapped to the locked module and no key, it fails as not collected, its "
          f"records and evidence are unchanged, and it gets not-collected rows",
          r.rc == 0 and r.collectors.get(LIVE_PRODUCT, {}).get("failure_reason") == "lockbox_unavailable:key_missing"
          and product_surface(aux, (LIVE_PRODUCT,)) == before and len(marked) > 0,
          f"rc={r.rc} marked={len(marked)} {r.collectors.get(LIVE_PRODUCT)}")
    # The same tree twice: as the fault run left it, and without any not-collected row (the control).
    injected, control = work / "l_injected" / "auxsays", work / "l_control" / "auxsays"
    for dst in (injected, control):
        if dst.parent.exists():
            shutil.rmtree(dst.parent)
        shutil.copytree(aux, dst)
    base.write_method_health_file([x for x in rows if x.get("method_id") != MARKER_METHOD],
                                  control / "_data" / "evidence_method_health.yml")
    # The chain runs an hour after the newest of the product's own source rows, so its sources read
    # fresh and its records can certify as live.
    stamps = [str(x.get("last_run"))[:19].replace(" ", "T") for x in rows if x.get("product_id") == LIVE_PRODUCT
              and x.get("method_id") != MARKER_METHOD and x.get("status") != "disabled" and x.get("last_run")]
    newest = max(stamps) if stamps else RUN_CLOCK
    clock = (datetime.strptime(newest[:19], "%Y-%m-%dT%H:%M:%S") + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rc_control = post_collect_chain(work, control, clock)
    rc_injected = post_collect_chain(work, injected, clock)
    live_control = live_records(control, LIVE_PRODUCT)
    check(f"L2 the control is not vacuous: the post-collect chain runs clean and {LIVE_PRODUCT} still has "
          f"live consensus records after it",
          len(live_before) > 0 and len(live_control) > 0 and all(v == 0 for v in rc_control.values()),
          f"before={live_before} after={live_control} {rc_control}")
    health = "_data/evidence_method_health.yml"
    a = {k: v for k, v in snapshot(injected).items() if k != health}
    b = {k: v for k, v in snapshot(control).items() if k != health}
    differ = sorted(p for p in set(a) | set(b) if a.get(p) != b.get(p))
    check(f"L3 with the not-collected rows in place the same chain gives the same exit codes and leaves every "
          f"record and data file byte-identical to the control: {LIVE_PRODUCT}'s records stay live",
          rc_injected == rc_control and not differ and live_records(injected, LIVE_PRODUCT) == live_control,
          f"{differ[:8]} {rc_injected}")
    reset(root)


def consumer_checks(work: Path, aux: Path) -> None:
    """The consumers of method health, over the tree the last fault run left (it carries not-collected
    rows for Reader and Pro)."""
    from lib import acquisition_methods as am  # noqa: PLC0415

    script = work / "consumers.py"
    report = work / "consumers.json"
    script.write_text(CONSUMERS, encoding="utf-8")
    if report.exists():
        report.unlink()
    proc = subprocess.run([sys.executable, "-B", str(script), str(aux / "scripts"), str(report), MARKER_METHOD,
                           ",".join(ACROBAT)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, cwd=str(work),
                          timeout=600)
    got = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    detail = (proc.stdout + proc.stderr)[-400:]
    check("V2 the registry join over that tree finds no unregistered method: the runner's rows are its own",
          proc.returncode == 0 and got.get("markers", 0) > 0 and got.get("unregistered") == []
          and am.RUNNER_HEALTH_METHODS == {MARKER_METHOD}, str(got.get("unregistered")) + detail)
    cov = got.get("coverage") or {}
    check("V3 product coverage reads Reader and Pro as impaired, not operating (operating without those "
          "rows), and counts no extra configured or active method for them",
          set(cov) == set(ACROBAT)
          and all(cov[p]["state"] == "impaired" and cov[p]["state_without"] == "operating"
                  and cov[p]["measure"]["methods_configured"] == cov[p]["measure_without"]["methods_configured"]
                  and cov[p]["measure"]["methods_active"] == cov[p]["measure_without"]["methods_active"]
                  for p in ACROBAT), json.dumps(cov)[:600] + detail)
    check("V4 the record limitation never says sources were 'unavailable during the last check' for a "
          "patch that was not collected (it would for a real method's failed row)",
          got.get("limitation_marked", 0) > 0 and got.get("limitation_sentences") == 0
          and got.get("limitation_sentences_if_real_method") == got.get("limitation_marked"),
          json.dumps({k: got.get(k) for k in ("limitation_marked", "limitation_sentences",
                                              "limitation_sentences_if_real_method")}) + detail)
    # The card is Liquid, which this job cannot render; these are the two statements that decide it.
    text = TEMPLATE.read_text(encoding="utf-8")
    latest = [ln for ln in text.splitlines() if "assign mon_latest_s = m_run_s" in ln]
    branch = text.find("{%- if m_mid == '" + MARKER_METHOD + "' -%}")
    nxt = min([i for i in (text.find("{%- elsif", branch + 1), text.find("{%- endif", branch + 1)) if i > 0],
              default=-1)
    check("V5 the monitoring card never takes its latest evidence run (or its 'checked' date) from a "
          "not-collected row, and states that row as not collected",
          len(latest) == 1 and f"and m.method_id != '{MARKER_METHOD}'" in latest[0]
          and branch > 0 and nxt > branch and "assign m_expl = 'Not collected" in text[branch:nxt],
          str(latest)[:300])


# ------------------------------------------------------------------------------------- the suite
def main() -> int:
    section("Lock box: a product whose encrypted code cannot be loaded fails alone (real runner, --write)")
    with tempfile.TemporaryDirectory(prefix="auxsays-lockbox-wf-") as wtmp:
        workflow_checks(Path(wtmp))
    # The reason the runner gives a loader error it is handed directly. Stand-ins named like the loader's
    # error carry the code, so nothing is raised in this process.
    import run_patch_evidence_collection as R  # noqa: PLC0415

    def stand_in(code: str) -> Exception:
        err = type("LockboxError", (RuntimeError,), {})()
        err.code = code
        return err

    got = (R.normalize_failure_reason(stand_in("key_missing")), R.normalize_failure_reason(stand_in("zz-not-a-code")))
    check("P4 the runner reports a loader error as lockbox_unavailable:<code>, and a code outside the "
          "loader's vocabulary as unspecified, never as text",
          got == ("lockbox_unavailable:key_missing", "lockbox_unavailable:unspecified"), str(got))
    source = ps.source_of(LOCKED_PATH).encode("utf-8")
    with tempfile.TemporaryDirectory(prefix="auxsays-lockbox-runner-") as tmp:
        root = Path(tmp) / "repo"
        work = Path(tmp) / "work"
        work.mkdir()
        aux = build_tree(root)
        keys = Keys()
        good_trust, good_data = write_bundle(work / "good", keys, source)

        section("S  setup: warm-up, then a no-fault control")
        warm = run(work, aux, good_trust, good_data, key=keys.key, clock=WARM_CLOCK)
        check("P1 the warm-up run exits 0 with all four products collected, Acrobat requests made through "
              "the fake transport and none reaching a socket",
              warm.rc == 0 and all(warm.collectors.get(p, {}).get("ok") for p in ORDER)
              and warm.report.get("requests", 0) > 0 and warm.report.get("connects") == 0,
              f"rc={warm.rc} {warm.report} {warm.stderr[-400:]}")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "warm-up", "--allow-empty")
        before = snapshot(aux)
        acrobat_before = product_surface(aux, ACROBAT)
        stubs_before = product_surface(aux, STUBS)
        health_before = health_rows(aux)

        control = run(work, aux, good_trust, good_data, key=keys.key)
        control_tree = snapshot(aux)
        acrobat_control = product_surface(aux, ACROBAT)
        stubs_control = product_surface(aux, STUBS)
        health_control = health_rows(aux)
        check("P2 the control run exits 0, collects all four, makes Acrobat requests, changes the Acrobat "
              "and the stub surfaces (so 'unchanged' below is not vacuous), writes no not-collected row and "
              "sets an empty lockbox_unavailable output",
              control.rc == 0 and all(control.collectors.get(p, {}).get("ok") for p in ORDER)
              and control.report.get("requests", 0) > 0 and control.report.get("connects") == 0
              and acrobat_control != acrobat_before and stubs_control != stubs_before
              and not any(r.get("method_id") == MARKER_METHOD for r in health_control)
              and "lockbox_unavailable=\n" in control.output,
              f"rc={control.rc} {control.report} {control.output!r} {control.stderr[-400:]}")
        # A constant the healthy control prints is not evidence of a leak; the rest are.
        constants = {c for c in locked_constants(source.decode("utf-8")) if c not in control.text}
        check("P3 the locked module's plaintext is absent from the scratch tree, and it holds constants of its "
              "own a leak would show",
              not (aux / "scripts" / LOCKED_PATH).exists() and len(constants) >= 5, str(len(constants)))
        reset(root)

        section("W  a warning issued by the locked module")
        warning = source + f"\nimport warnings as _warnings\n_warnings.warn({CANARY!r})\n".encode()
        trust_file, data = write_bundle(work / "warns", keys, warning)
        r = run(work, aux, trust_file, data, key=keys.key)
        check("P5 a locked module that issues a warning loads and runs (all four collected), and the warning "
              "is never printed: no <lockbox: name and no warning text in stdout or stderr",
              r.rc == 0 and all(r.collectors.get(p, {}).get("ok") for p in ORDER)
              and "<lockbox:" not in r.text and CANARY not in r.text,
              f"rc={r.rc} {r.stderr[-400:]}")
        reset(root)

        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            compile(source + COMPILE_WARNS, "zq_compile_probe.py", "exec", dont_inherit=True)
            compile(WARNS_SRC, "zq_compile_probe2.py", "exec", dont_inherit=True)
        kinds = [w.category for w in seen]
        check("P6 the compile-warning sources below do warn when compiled outside the lock box (so the "
              "checks that expect no warning are not vacuous)", kinds.count(SyntaxWarning) >= 4, str(kinds))
        trust_file, data = write_bundle(work / "compile_warns", keys, source + COMPILE_WARNS)
        r = run(work, aux, trust_file, data, key=keys.key)
        check("P7 a locked module whose compilation warns loads and runs (all four collected), and no compile "
              "warning is printed: no <lockbox: name, no SyntaxWarning and no quoted source in stdout or stderr",
              r.rc == 0 and all(r.collectors.get(p, {}).get("ok") for p in ORDER)
              and "<lockbox:" not in r.text and "SyntaxWarning" not in r.text and "zq-escape" not in r.text,
              f"rc={r.rc} {r.stderr[-400:]}")
        reset(root)
        trust_file, data = write_bundle(work / "probe_warns", keys, source, extra={WARNS_PATH: WARNS_SRC})
        p = probe(work, aux, trust_file, data, keys.key, "scoped")
        check("P8 a locked module imported inside the caller's own catch_warnings block still never shows a "
              "warning it issues at a later call, after that block ended (no <lockbox: name, no warning text)",
              p.returncode == 0 and "probe done" in p.stdout and "<lockbox:" not in p.stdout + p.stderr
              and CALL_CANARY not in p.stdout + p.stderr and "SyntaxWarning" not in p.stdout + p.stderr,
              f"rc={p.returncode} {p.stderr[-400:]}")
        p = probe(work, aux, trust_file, data, keys.key, "parse")
        plain = work / "zq_plain_copy.txt"
        plain.write_bytes(WARNS_SRC)
        control_parse = probe(work, aux, trust_file, data, keys.key, str(plain))
        check("P9 parsing the served source of a locked module (as a source scan does) shows no syntax "
              "warning quoting it, while parsing the same text outside the lock box does",
              p.returncode == 0 and "probe done" in p.stdout and "SyntaxWarning" not in p.stdout + p.stderr
              and "zq-escape" not in p.stdout + p.stderr and control_parse.returncode == 0
              and "SyntaxWarning" in control_parse.stderr,
              f"rc={p.returncode} {p.stderr[-300:]} control={control_parse.stderr[-200:]}")
        p = probe(work, aux, trust_file, data, keys.key, "finder_in_catch")
        check("P10 a lock-box finder made inside the caller's own catch_warnings block still never shows a "
              "warning its module issues when imported and called after that block ended",
              p.returncode == 0 and "probe done" in p.stdout and "<lockbox:" not in p.stdout + p.stderr
              and CALL_CANARY not in p.stdout + p.stderr and "SyntaxWarning" not in p.stdout + p.stderr,
              f"rc={p.returncode} {p.stderr[-400:]}")
        p = probe(work, aux, trust_file, data, keys.key, "served_in_catch")
        check("P11 locked source handed out inside the caller's own catch_warnings block and parsed after it "
              "shows no syntax warning quoting it",
              p.returncode == 0 and "probe done" in p.stdout and "SyntaxWarning" not in p.stdout + p.stderr
              and "zq-escape" not in p.stdout + p.stderr,
              f"rc={p.returncode} {p.stderr[-300:]}")

        def expect_health(tree_rows: list[dict], code: str) -> tuple[bool, str]:
            """Not-collected rows for both Acrobat products, and every other row as it should be."""
            markers = [r for r in tree_rows if r.get("method_id") == MARKER_METHOD]
            by_pid = {p: [r for r in markers if r.get("product_id") == p] for p in ACROBAT}
            fresh = (all(by_pid[p] for p in ACROBAT) and len(markers) == sum(len(v) for v in by_pid.values())
                     and all(r.get("status") == "broken" and r.get("blocked_reason") == f"lockbox_unavailable:{code}"
                             and r.get("last_run") == RUN_CLOCK and r.get("candidates_found") == 0
                             and r.get("accepted_reports") == 0 and "Not collected" in str(r.get("notes"))
                             for r in markers)
                     and not any(str(r.get("update_version")) == DISABLED_ONLY for r in markers))
            rest = [r for r in tree_rows if r.get("method_id") != MARKER_METHOD]
            want = ([r for r in health_control if r.get("product_id") in STUBS]
                    + [r for r in health_before if r.get("product_id") not in STUBS])
            same = _digest(sorted(map(_digest, rest))) == _digest(sorted(map(_digest, want)))
            return fresh and same, f"markers={len(markers)} fresh={fresh} rest_same={same}"

        def fault_case(label: str, code: str, trust_file: Path, data: Path, key: str | None, *,
                       zero_requests: bool = True) -> None:
            section(f"F  {label}: expect lockbox_unavailable:{code}")
            r = run(work, aux, trust_file, data, key=key)
            cs = r.collectors
            check(f"F {label}: the run exits 0 with a partial outcome",
                  r.rc == 0 and r.payload.get("outcome") == "partial", f"rc={r.rc} {r.stderr[-400:]}")
            check(f"F {label}: Reader and Pro fail with lockbox_unavailable:{code}",
                  all(cs.get(p, {}).get("ok") is False
                      and cs.get(p, {}).get("failure_reason") == f"lockbox_unavailable:{code}" for p in ACROBAT),
                  str({p: cs.get(p, {}).get("failure_reason") for p in ACROBAT}))
            check(f"F {label}: both stubs are collected",
                  all(cs.get(p, {}).get("ok") is True for p in STUBS), str({p: cs.get(p) for p in STUBS}))
            if zero_requests:
                check(f"F {label}: Acrobat sends 0 requests and nothing reaches a socket",
                      r.report.get("requests") == 0 and r.report.get("connects") == 0, str(r.report))
            else:  # nothing is loaded ahead: the product fails when it imports the locked module
                check(f"F {label}: nothing reaches a socket", r.report.get("connects") == 0, str(r.report))
            check(f"F {label}: the Acrobat surface (evidence, tier files, records, ledger, health) is unchanged",
                  product_surface(aux, ACROBAT) == acrobat_before)
            check(f"F {label}: the stubs write back exactly as in the control",
                  product_surface(aux, STUBS) == stubs_control)
            ok, detail = expect_health(health_rows(aux), code)
            check(f"F {label}: each Acrobat product gets fresh not-collected rows; no other health row differs",
                  ok, detail)
            leaks = sorted(c for c in constants | {CANARY} if c in r.text)
            check(f"F {label}: no <lockbox: frame, compile warning, key or locked-module constant in stdout or "
                  "stderr", "<lockbox:" not in r.text and "SyntaxWarning" not in r.text and keys.key not in r.text
                  and not leaks, str(leaks[:5]))
            check(f"F {label}: the step output, the annotations and the summary name both products",
                  f"lockbox_unavailable={READER},{PRO}\n" in r.output
                  and all(f"::error title=Product code unavailable (not collected; evidence unchanged)::{p}: "
                          f"lockbox_unavailable:{code}" in r.stdout for p in ACROBAT)
                  and f"**{READER}, {PRO}**" in r.summary,
                  r.output + r.summary[-300:])
            reset(root)

        fault_case("no key", "key_missing", good_trust, good_data, None)
        fault_case("a wrong key", "key_mismatch", good_trust, good_data, Keys().key)

        trust_file, data = write_bundle(work / "corrupt", keys, source)
        manifest = json.loads((data / lb.MANIFEST).read_bytes())
        entry = manifest["modules"][LOCKED_NAME]
        blob = bytearray((data / entry["blob"]).read_bytes())
        blob[-20] ^= 0x01
        (data / entry["blob"]).write_bytes(bytes(blob))
        entry["blob_sha256"] = hashlib.sha256(bytes(blob)).hexdigest()
        resign(data, keys, manifest)
        fault_case("damaged ciphertext (re-signed, so it reaches decryption)", "decrypt_failed", trust_file, data,
                   keys.key)

        trust_file, data = write_bundle(work / "badsig", keys, source)
        body = (data / lb.MANIFEST).read_bytes()
        (data / lb.MANIFEST).write_bytes(body.replace(b'"release":1', b'"release":2'))
        fault_case("a bad signature", "bad_signature", trust_file, data, keys.key)

        trust_file, data = write_bundle(work / "signer", keys, source, signer=Keys())
        fault_case("a release signed by an untrusted key", "unknown_sig_key", trust_file, data, keys.key)

        trust_file, data = write_bundle(work / "swap", keys, source)
        manifest = json.loads((data / lb.MANIFEST).read_bytes())
        other, _digest_other = lb.seal(keys.pub, LOCKED_PATH, b"def build_release_windows(patches):\n    return []\n")
        (data / manifest["modules"][LOCKED_NAME]["blob"]).write_bytes(other)
        fault_case("a substituted module", "blob_digest_mismatch", trust_file, data, keys.key)

        trust_file, data = write_bundle(work / "floor", keys, source, floor=2)
        fault_case("a bundle below the release floor", "release_below_floor", trust_file, data, keys.key)

        raising = source + f"\n_FAIL_MESSAGE = {CANARY!r}\nraise ImportError(_FAIL_MESSAGE)\n".encode()
        raise_trust, raise_data = write_bundle(work / "raises", keys, raising)
        fault_case("a signed module that raises while importing", "import_failed", raise_trust, raise_data, keys.key)
        for exc in ("SystemExit", "KeyboardInterrupt"):  # neither may end the run or print itself
            exiting = source + f"\n_FAIL_MESSAGE = {CANARY!r}\nraise {exc}(_FAIL_MESSAGE)\n".encode()
            trust_file, data = write_bundle(work / exc.lower(), keys, exiting)
            fault_case(f"a signed module that raises {exc} while importing", "import_failed", trust_file, data,
                       keys.key)
        # Compiled (and so warned) once per product before it fails: the warning must not show either.
        warns_raising = (source + COMPILE_WARNS
                         + f"\n_FAIL_MESSAGE = {CANARY!r}\nraise ImportError(_FAIL_MESSAGE)\n".encode())
        trust_file, data = write_bundle(work / "compile_warns_raises", keys, warns_raising)
        fault_case("a signed module whose compilation warns and that raises while importing", "import_failed",
                   trust_file, data, keys.key)
        # The locked module imports a second locked module that fails, and hides that failure: it must not
        # load (and be cached for the next product) as if nothing had happened.
        dep = f"_FAIL_MESSAGE = {CANARY!r}\nraise ImportError(_FAIL_MESSAGE)\n".encode()
        hiding = source + b"\ntry:\n    import lib.zz_locked_dep  # noqa: F401\nexcept Exception:\n    pass\n"
        trust_file, data = write_bundle(work / "hides", keys, hiding, extra={"lib/zz_locked_dep.py": dep})
        fault_case("a signed module that hides a failed locked import of its own", "import_failed", trust_file,
                   data, keys.key)

        # A trust file that does not parse (here: a product mapped to a module that is not locked). The
        # product map is then unknown, so nothing is loaded ahead and no product fails for it: the stubs
        # still run, and Reader and Pro fail when they import the locked module.
        trust_file, data = write_bundle(work / "badtrust", keys, source)
        bad = json.loads(trust_file.read_text(encoding="utf-8"))
        bad["product_modules"]["obs-studio"] = ["lib.not_a_locked_module"]
        trust_file.write_text(json.dumps(bad), encoding="utf-8")
        fault_case("a malformed trust file", "trust_malformed", trust_file, data, keys.key, zero_requests=False)

        section("A  every product unavailable")
        r = run(work, aux, good_trust, good_data, key=None, mode="acrobat_only")
        check("ALL-UNAVAILABLE with only Reader and Pro requested and no key, the run exits 1, writes "
              "nothing, and still names both products in the step output",
              r.rc == 1 and r.payload.get("outcome") == "failed" and snapshot(aux) == before
              and f"lockbox_unavailable={READER},{PRO}\n" in r.output and r.report.get("requests") == 0,
              f"rc={r.rc} {r.output!r} {r.stderr[-300:]}")
        reset(root)

        section("C  a product that catches the loader's error itself")
        r = run(work, aux, good_trust, good_data, key=None, mode="swallow")
        cs = r.collectors
        check("K1 a product whose own code catches a LockboxError still fails as not collected, and the "
              "product before it is unaffected",
              r.rc == 0 and cs.get("comfyui", {}).get("ok") is False
              and cs.get("comfyui", {}).get("failure_reason") == "lockbox_unavailable:key_missing"
              and cs.get("obs-studio", {}).get("ok") is True
              and f"lockbox_unavailable={READER},{PRO},comfyui\n" in r.output,
              str({p: cs.get(p, {}).get("failure_reason") for p in ORDER}) + r.output)
        reset(root)
        r = run(work, aux, good_trust, good_data, key=None, mode="swallow_raise")
        cs = r.collectors
        check("K2 ...and also when it then fails with an unrelated exception: it is reported as not collected "
              "(not as a collector error), named in the step output, and gets not-collected rows",
              r.rc == 0 and cs.get("comfyui", {}).get("ok") is False
              and cs.get("comfyui", {}).get("failure_reason") == "lockbox_unavailable:key_missing"
              and cs.get("obs-studio", {}).get("ok") is True
              and f"lockbox_unavailable={READER},{PRO},comfyui\n" in r.output
              and any(x.get("method_id") == MARKER_METHOD and x.get("product_id") == "comfyui"
                      for x in health_rows(aux)),
              str({p: cs.get(p, {}).get("failure_reason") for p in ORDER}) + r.output)
        reset(root)
        # A fault run, then a run whose key is back but whose Acrobat collectors fail another way: Acrobat
        # was collected by neither, so its not-collected rows stay exactly as the fault run wrote them.
        run(work, aux, good_trust, good_data, key=None)
        marks = sorted(map(_digest, (x for x in health_rows(aux) if x.get("method_id") == MARKER_METHOD)))
        r = run(work, aux, good_trust, good_data, key=keys.key, mode="acrobat_raise")
        cs = r.collectors
        kept = sorted(map(_digest, (x for x in health_rows(aux) if x.get("method_id") == MARKER_METHOD)))
        check("K3 a product whose code loads but whose collector then fails keeps its not-collected rows "
              "unchanged; only a product that is collected loses them",
              r.rc == 0 and len(marks) > 0 and kept == marks
              and all(cs.get(p, {}).get("ok") is False
                      and not str(cs.get(p, {}).get("failure_reason")).startswith("lockbox_unavailable")
                      for p in ACROBAT)
              and all(cs.get(p, {}).get("ok") is True for p in STUBS),
              f"rc={r.rc} marks={len(marks)} kept={len(kept)} "
              + str({p: cs.get(p, {}).get("failure_reason") for p in ORDER}))
        reset(root)

        live_checks(work, root, aux, keys, source)

        section("V  the lane's method-health validator")
        r = run(work, aux, good_trust, good_data, key=None)
        val = subprocess.run([sys.executable, "-B", str(aux / "scripts" / "validate_evidence_method_health.py")],
                             capture_output=True, text=True, encoding="utf-8", errors="replace",
                             env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, cwd=str(root), timeout=300)
        check("V1 a tree carrying not-collected rows passes the method-health validator the writeback runs",
              r.rc == 0 and any(x.get("method_id") == MARKER_METHOD for x in health_rows(aux))
              and val.returncode == 0, (val.stdout + val.stderr)[-600:])
        consumer_checks(work, aux)

        section("R  recovery")
        # The tree still holds the not-collected rows from V; the next run has its key back.
        r = run(work, aux, good_trust, good_data, key=keys.key)
        after = snapshot(aux)
        differ = sorted(p for p in set(after) | set(control_tree) if after.get(p) != control_tree.get(p))
        check("RECOVERY a no-fault run after a fault run exits 0 with all four collected and removes the "
              "not-collected rows",
              r.rc == 0 and all(r.collectors.get(p, {}).get("ok") for p in ORDER)
              and r.payload.get("locked_code_health_rows_changed", 0) > 0
              and not any(x.get("method_id") == MARKER_METHOD for x in health_rows(aux)),
              f"rc={r.rc} {r.payload.get('locked_code_health_rows_changed')} {r.stderr[-300:]}")
        check("RECOVERY ...and leaves every data and record file byte-identical to the no-fault control", not differ,
              str(differ[:8]))
        reset(root)
    print("=" * 92)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 -- a crash is a failure, never a pass
        traceback.print_exc()
        print("CRASHED: no Results line")
        sys.exit(2)
