#!/usr/bin/env python3
"""One switch per forum source stops that source, and only that source, at the next run.

The owner can stop Microsoft Learn Q&A, Adobe Community or Microsoft Tech Community alone by setting
one repository variable to "true" (lib/source_off_switch.py; runbook in
docs/runbooks/forum-source-off-switch.md). Guarantees under test, per source:

  [P] only the exact value "true" (any case, trimmed) switches a source off; unset, empty, "false",
      "0", "1", "yes", "on" and near-misses leave it on, and then nothing is patched at all;
  [H] the host/path map: the forum hosts and their search API host are matched by equality or a
      dot-boundary suffix, never a substring; Learn's official documentation pages are not Q&A;
  [Z] off stops EVERY request to that source: a recording transport under the real collectors and
      the real runner records zero calls to it -- by the structural skip alone (no guard), by the
      transport guard alone (no structural skip), and by both together in the production runner;
  [C] a product whose every source is off is never imported or constructed;
  [R] each affected method gets a fresh `disabled` row (reason switched_off_by_owner, current
      last_run) -- in write mode, against a temporary copy of the health file;
  [S] stored data is unchanged: the evidence store and generated records are byte-identical and
      every health row not owned by a switched-off method is kept byte-identical;
  [O] other sources keep running: the other sources are still requested and their rows untouched;
  [U] unset or garbage values give byte-identical runner output and an unpatched transport;
  [W] the workflows pass each variable from vars.* at workflow level and no job or step overrides it;
  [L] logged out: no request to the three forums carries a Cookie, Authorization, token parameter
      or userinfo (recorded from a real dry run).

Offline: every request reaches only an in-process recording transport. Nothing writes the checkout.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_source_off_switch.py
"""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
import urllib.parse
import urllib.request
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
_TESTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from lib import source_off_switch as S  # noqa: E402

_PASS = 0
_FAIL = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))


_T0 = time.monotonic()


def section(title: str) -> None:
    print(f"\n{title}   (t+{time.monotonic() - _T0:.0f}s)", flush=True)


ALL_ENV = tuple(S.SWITCH_ENV.values())
LEARN_QNA_URL = "https://learn.microsoft.com/en-us/answers/questions/123/slug"
URLS = {
    S.LEARN_QNA: LEARN_QNA_URL,
    S.ADOBE_COMMUNITY: "https://community.adobe.com/questions-9/x-1",
    S.TECH_COMMUNITY: "https://techcommunity.microsoft.com/discussions/windows11/x/1",
}


# --------------------------------------------------------------------- recording transport
class _FakeSock:
    def __init__(self, conn, log: list) -> None:
        self.conn = conn
        self.log = log
        self.sent = b""

    def sendall(self, data: bytes) -> None:
        if not self.sent:
            self.log.append({"host": self.conn.host, "raw": ""})
        self.sent += bytes(data)
        self.log[-1]["raw"] = self.sent.decode("latin-1")

    def makefile(self, *_a, **_k):
        first = self.sent.split(b"\r\n", 1)[0].decode("latin-1")
        if "/search/searchToken" in first:
            body = json.dumps({"client_id": "TESTAPP", "token": "anonymous-search-key",
                               "availableIndexes": ["test-index"]}).encode()
            head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        else:
            body = b""
            head = b"HTTP/1.1 404 Not Found\r\n"
        return io.BytesIO(head + b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)

    def close(self) -> None:
        pass

    def settimeout(self, *_a) -> None:
        pass


@contextlib.contextmanager
def recording_transport():
    """Every http.client connection in the process reaches this recorder instead of the network.
    Installed BELOW the transport guard, so a request the guard refuses never appears here."""
    log: list[dict] = []
    saved = (http.client.HTTPConnection.connect, http.client.HTTPSConnection.connect, time.sleep,
             socket.create_connection, socket.socket.connect, socket.socket.connect_ex)

    def connect(conn):
        conn.sock = _FakeSock(conn, log)

    loopback = ("127.0.0.1", "::1", "localhost")

    def _remote(address) -> bool:
        return not (isinstance(address, tuple) and address and address[0] in loopback)

    def no_network(address, *a, **k):
        # Anything that bypasses http.client (curl is a separate process and is never used by these
        # collectors) would open a real socket: refuse it, so the suite can never reach a real host.
        if _remote(address):
            raise OSError("test_source_off_switch: real network refused")
        return saved[3](address, *a, **k)

    def no_network_sock(sock, address):
        if _remote(address):
            raise OSError("test_source_off_switch: real network refused")
        return saved[4](sock, address)

    def no_network_sock_ex(sock, address):
        if _remote(address):
            raise OSError("test_source_off_switch: real network refused")
        return saved[5](sock, address)

    http.client.HTTPConnection.connect = connect
    http.client.HTTPSConnection.connect = connect
    time.sleep = lambda *_a, **_k: None
    socket.create_connection = no_network
    socket.socket.connect = no_network_sock
    socket.socket.connect_ex = no_network_sock_ex
    try:
        yield log
    finally:
        (http.client.HTTPConnection.connect, http.client.HTTPSConnection.connect, time.sleep,
         socket.create_connection, socket.socket.connect, socket.socket.connect_ex) = saved


def install_recorder(path: str) -> None:
    """Subprocess entry: record every request of this interpreter to ``path`` at exit."""
    import atexit
    cm = recording_transport()
    log = cm.__enter__()
    # Keep the context manager referenced for the life of the process: a generator-based one that is
    # garbage-collected runs its `finally` and silently restores the real transport.
    _RECORDERS.append(cm)
    fake = http.client.HTTPSConnection.connect

    def dump() -> None:
        Path(path).write_text(json.dumps({"active": http.client.HTTPSConnection.connect is fake
                                          and socket.create_connection.__name__ == "no_network",
                                          "log": log}), encoding="utf-8")
    atexit.register(dump)


_RECORDERS: list = []


def _request_line(entry: dict) -> tuple[str, str]:
    first = entry["raw"].split("\r\n", 1)[0]
    parts = first.split(" ")
    target = parts[1] if len(parts) > 1 else ""
    if not target.startswith("http"):
        target = f"https://{entry['host']}{target}"
    return parts[0] if parts else "", target


def calls_to(log: list[dict], source: str) -> list[str]:
    return [_request_line(e)[1] for e in log if S.source_for_url(_request_line(e)[1]) == source]


@contextlib.contextmanager
def switches(**values: str):
    saved = {k: os.environ.get(k) for k in ALL_ENV}
    for k in ALL_ENV:
        os.environ.pop(k, None)
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def env_for(*sources: str) -> dict[str, str]:
    return {S.SWITCH_ENV[s]: "true" for s in sources}


def sha(path: Path) -> str:
    if path.is_dir():
        h = hashlib.sha256()
        for p in sorted(path.rglob("*")):
            if p.is_file():
                h.update(str(p.relative_to(path)).encode())
                h.update(p.read_bytes())
        return h.hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _sub(code: str, env_extra: dict[str, str], timeout: int = 600) -> tuple[int, str, list[dict]]:
    with tempfile.TemporaryDirectory() as tmp:
        rec = str(Path(tmp) / "calls.json")
        env = dict(os.environ)
        for name in (*ALL_ENV, "GITHUB_TOKEN"):
            env.pop(name, None)
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", **env_extra)
        env.pop("GITHUB_STEP_SUMMARY", None)
        env.pop("GITHUB_OUTPUT", None)
        prelude = (f"import sys; sys.path.insert(0, {str(_TESTS)!r}); sys.path.insert(0, {str(_SCRIPTS)!r}); "
                   f"import test_source_off_switch as T; T.install_recorder({rec!r}); ")
        proc = subprocess.run([sys.executable, "-c", prelude + code], cwd=str(_SCRIPTS), env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=timeout)
        dump = json.loads(Path(rec).read_text(encoding="utf-8")) if Path(rec).exists() else {}
        if not dump.get("active"):
            # A "zero calls" result means nothing unless the recorder was still in place at exit.
            raise AssertionError(f"the recording transport was not active in the subprocess: {dump!r:.200}")
        return proc.returncode, proc.stdout + proc.stderr, dump["log"]


def _first_version(product_id: str) -> str:
    from patch_collectors import base
    for row in base.load_method_health(base.METHOD_HEALTH_PATH):
        if row.get("product_id") == product_id and row.get("update_version"):
            return str(row["update_version"])
    return ""


# ===================================================================================== [P]
def test_parse() -> None:
    section("[P] only the exact value true switches a source off")
    for src, name in S.SWITCH_ENV.items():
        for value in ("true", "TRUE", " True ", "true\n"):
            check(f"{name}={value!r} -> off", S.off_sources({name: value}) == frozenset({src}))
    for value in ("", "false", "0", "1", "yes", "on", "truee", "t", "y", "enabled", "off"):
        check(f"garbage {value!r} on every switch -> nothing off",
              S.off_sources({n: value for n in ALL_ENV}) == frozenset())
    check("absent -> nothing off", S.off_sources({}) == frozenset())
    check("one switch leaves the others on",
          S.off_sources(env_for(S.ADOBE_COMMUNITY)) == frozenset({S.ADOBE_COMMUNITY}))


# ===================================================================================== [H]
def test_hosts() -> None:
    section("[H] host and path map")
    cases = {
        LEARN_QNA_URL: S.LEARN_QNA,
        "https://learn.microsoft.com/answers/tags/1/powerpoint/": S.LEARN_QNA,
        "https://learn.microsoft.com/api/search/rss?search=x&locale=en-us": S.LEARN_QNA,
        "https://learn.microsoft.com/en-us/windows/release-health/": "",
        "https://learn.microsoft.com/en-us/officeupdates/current-channel": "",
        "https://community.adobe.com/search/searchToken": S.ADOBE_COMMUNITY,
        "https://abc123-dsn.algolia.net/1/indexes/x/query": S.ADOBE_COMMUNITY,
        "https://techcommunity.microsoft.com/sitemap.xml": S.TECH_COMMUNITY,
        "https://community.adobe.com.example.net/x": "",
        "https://evil-techcommunity.microsoft.com.example/x": "",
        "https://notcommunity.adobe.com/x": "",
        "https://learn.microsoft.com.example.net/en-us/answers/questions/1": "",
        "https://api.github.com/repos/x/y/issues": "",
        "https://helpx.adobe.com/premiere-pro/release-notes.html": "",
    }
    for url, want in cases.items():
        check(f"{url} -> {want or 'not a forum source'}", S.source_for_url(url) == want,
              f"got {S.source_for_url(url)!r}")


# ===================================================================================== [U]
def test_unset_is_unchanged() -> None:
    section("[U] unset or garbage: nothing patched, runner output byte-identical")
    before = (http.client.HTTPConnection.putrequest,)
    for env in ({}, {n: "false" for n in ALL_ENV}, {n: "1" for n in ALL_ENV}, {n: " yes " for n in ALL_ENV}):
        guard = S.install_transport_guard(S.off_sources(env))
        check(f"no guard installed for {sorted(set(env.values())) or 'unset'}",
              guard is None and http.client.HTTPConnection.putrequest is before[0])
    outputs = []
    for env in ({}, {n: "false" for n in ALL_ENV}, {n: "yes" for n in ALL_ENV}):
        with switches(**env):
            rc, payload, rows = _run_stub_runner(["--dry-run"])
        outputs.append(json.dumps(rows, sort_keys=True))
        check(f"stub run rc 0 under {sorted(set(env.values())) or 'unset'}", rc == 0)
    check("health rows byte-identical: unset vs 'false' vs 'yes'", len(set(outputs)) == 1)
    with switches():
        rows = [{"method_health": [_stub_row("p", "learn_qna_search_rss", "microsoft_learn_qna")]}]
        copy = json.dumps(rows, sort_keys=True)
        check("mark_switched_off_rows is a no-op with nothing off",
              S.mark_switched_off_rows(rows, S.off_sources()) == 0 and json.dumps(rows, sort_keys=True) == copy)


# ------------------------------------------------------------------ stub runner (in-process)
def _stub_row(pid: str, method: str, source_type: str, version: str = "1.0") -> dict:
    from patch_collectors import base
    return base.method_health_row(
        product_id=pid, update_version=version, method_id=method, source_type=source_type,
        status="success", candidates_found=2, accepted_reports=1, rejected_reports=1,
        blocked_reason="", last_run="2026-12-01T00:00:00Z", notes="stub")


CONSTRUCTED: list[str] = []


class _Stub:
    def __init__(self, pid: str) -> None:
        CONSTRUCTED.append(pid)
        self.pid = pid

    def collect(self, ctx):
        return [{"product_id": self.pid, "accepted_count": 1, "rejected_count": 1, "method_health": [
            _stub_row(self.pid, "learn_qna_search_rss", "microsoft_learn_qna"),
            _stub_row(self.pid, "techcommunity_windows_sitemap", "microsoft_tech_community"),
            _stub_row(self.pid, "github_issues", "github_issue"),
        ]}]


def _run_stub_runner(argv: list[str], registry: dict | None = None, upsert=None):
    import run_patch_evidence_collection as R

    class _Txn:
        def __init__(self, *a, **k): pass
        def begin(self): pass
        def undeclared_mutations(self): return []
        def commit(self): pass
        def rollback(self): pass

    seen: list[dict] = []
    saved = (R.build_collectors, R.CollectorTransaction, R._validate_ownership, R.upsert_method_health,
             R.rejection_ledger)
    R.build_collectors = lambda env=None: registry or {"zzz-mixed": lambda: _Stub("zzz-mixed")}
    R.CollectorTransaction = _Txn
    R._validate_ownership = lambda *a, **k: None

    def _upsert(rows):
        seen.extend(json.loads(json.dumps(rows)))
        return upsert(rows) if upsert else (0, len(rows), rows)

    R.upsert_method_health = _upsert
    R.rejection_ledger = types.SimpleNamespace(record_run=lambda rows: (0, 0))
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = R.main(argv)
    finally:
        (R.build_collectors, R.CollectorTransaction, R._validate_ownership, R.upsert_method_health,
         R.rejection_ledger) = saved
    out = buf.getvalue()
    payload = json.loads(out[out.index('{\n  "generated_at"'):]) if '{\n  "generated_at"' in out else {}
    rows = seen or [r for p in payload.get("products", []) for item in p.get("results", [])
                    for r in item.get("method_health") or []]
    for r in rows:
        r.pop("last_run", None)
    return rc, (payload, out), rows


# ===================================================================================== [Z]
def test_guard_alone() -> None:
    section("[Z] the transport guard alone refuses every request to a switched-off source")
    for src, url in URLS.items():
        guard = S.install_transport_guard({src})
        try:
            with recording_transport() as log:
                refused = False
                try:
                    urllib.request.urlopen(url, timeout=5)
                except OSError as exc:
                    refused = isinstance(getattr(exc, "reason", exc), S.SourceSwitchedOff) or isinstance(exc, S.SourceSwitchedOff)
                other = [u for s, u in URLS.items() if s != src][0]
                try:
                    urllib.request.urlopen(other, timeout=5)
                except OSError:
                    pass
        finally:
            S.uninstall_transport_guard(guard)
        check(f"{src}: urlopen refused before any connection", refused and not calls_to(log, src),
              f"calls={calls_to(log, src)}")
        check(f"{src}: another source still reaches the transport",
              len(log) == 1 and S.source_for_url(_request_line(log[0])[1]) not in ("", src))
    check("uninstall restores the unpatched transport",
          http.client.HTTPConnection.putrequest.__qualname__ == "HTTPConnection.putrequest")


def test_structural_windows_teams() -> None:
    section("[Z][O] Windows and Teams: the switched-off method is not called (no guard installed)")
    from patch_collectors import base
    from patch_collectors.microsoft_windows import WindowsLearnQnaCollector
    from patch_collectors.microsoft_teams import TeamsCommunityCollector
    for name, cls, pid in (("Windows", WindowsLearnQnaCollector, "microsoft-windows-11"),
                           ("Teams", TeamsCommunityCollector, "microsoft-teams")):
        version = _first_version(pid)
        for off, on in ((S.LEARN_QNA, S.TECH_COMMUNITY), (S.TECH_COMMUNITY, S.LEARN_QNA)):
            ctx = base.CollectorContext(write=False, since="2026-11-01", max_pages=1,
                                        target_versions={version})
            with switches(**env_for(off)), recording_transport() as log:
                results = cls().collect(ctx)
            check(f"{name}, {off} off: zero calls to it", not calls_to(log, off),
                  f"{calls_to(log, off)[:3]}")
            check(f"{name}, {off} off: {on} still requested", bool(calls_to(log, on)))
            rows = [r for item in results for r in item.get("method_health") or []]
            check(f"{name}, {off} off: the other source's rows are not disabled",
                  any(S.row_source(r) == on and r.get("status") != "disabled" for r in rows))


# ===================================================================================== [C][Z]
RUNNER_CODE = ("import run_patch_evidence_collection as R, sys; "
               "rc = R.main(sys.argv[1:]); print('MODULES', sorted(m for m in sys.modules "
               "if m.startswith('patch_collectors.'))); sys.exit(rc)")


def test_runner_products() -> None:
    section("[C][Z] production runner, real registry: a fully-off product is never built or asked")
    for pid in ("adobe-acrobat-reader", "adobe-premiere-pro"):
        version = _first_version(pid)
        argv = ["--dry-run", "--product-id", pid, "--update-version", version]
        code = "sys_argv = " + repr(argv) + "; import sys; sys.argv[1:] = sys_argv; " + RUNNER_CODE
        rc, out, log = _sub(code, {"AUXSAYS_ENABLE_ACROBAT_CONSENSUS": "true",
                                   **env_for(S.ADOBE_COMMUNITY)})
        mods = out.split("MODULES", 1)[1] if "MODULES" in out else ""
        check(f"{pid}, Adobe off: run rc 0", rc == 0, out[-800:])
        check(f"{pid}, Adobe off: zero calls to Adobe Community", not calls_to(log, S.ADOBE_COMMUNITY))
        check(f"{pid}, Adobe off: collector module never imported",
              "adobe_acrobat_community" not in mods and "adobe_premiere" not in mods, mods[:300])
        check(f"{pid}, Adobe off: the owner notice is in the log",
              "::notice title=Source switched off::Adobe Community" in out)
    pid = "microsoft-windows-11"
    argv = ["--dry-run", "--product-id", pid, "--update-version", _first_version(pid)]
    code = "sys_argv = " + repr(argv) + "; import sys; sys.argv[1:] = sys_argv; " + RUNNER_CODE
    rc, out, log = _sub(code, {"AUXSAYS_ENABLE_WINDOWS_LEARN_QNA_WRITEBACK": "true",
                               **env_for(S.LEARN_QNA, S.TECH_COMMUNITY)})
    check("Windows, both its sources off: zero calls to either",
          rc == 0 and not calls_to(log, S.LEARN_QNA) and not calls_to(log, S.TECH_COMMUNITY), out[-500:])
    check("Windows, both off: collector never imported",
          "microsoft_windows" not in out.split("MODULES", 1)[-1])


def test_orchestrator() -> None:
    section("[Z][R] PowerPoint graph: a switched-off method is replaced before it is called")
    import ast
    import orchestrate_evidence_run as O
    stub = O._switched_off_method(S.LEARN_QNA, "microsoft-powerpoint", "learn_qna_search_rss")
    accepted, rejected, row = stub(None, {"update_version": "16.0", "target_build": "1.2"}, None, None, None,
                                   "2026-12-15T00:00:00Z")
    check("stub returns no candidates and a disabled owner row",
          accepted == [] and rejected == [] and row["status"] == "disabled" and row["blocked_reason"] == S.OFF_REASON
          and row["target_build"] == "1.2")
    from lib.production_sources import source_of
    tree = ast.parse(source_of("orchestrate_evidence_run.py"))
    run = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_methods")
    swap = [n.lineno for n in ast.walk(run) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
            and getattr(n.value.func, "id", "") == "_switched_off_method"]
    calls = [n.lineno for n in ast.walk(run) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "fn"]
    check("the swap happens before the method is called", bool(swap) and bool(calls) and max(swap) < min(calls),
          f"swap={swap} calls={calls}")
    main = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "main")
    src = ast.unparse(main)
    check("context resolution is unbound when Learn Q&A is off", "args.no_context_resolution or learn_off" in src)
    check("the transport guard wraps the graph run",
          src.index("install_transport_guard") < src.index("pipeline.run(") < src.index("uninstall_transport_guard"))
    pipe = types.SimpleNamespace(patch_targets=[{"product_id": "microsoft-powerpoint", "update_version": "16.0",
                                                 "target_build": "1.2"}])
    with switches(**env_for(S.LEARN_QNA)):
        rows = O.Pipeline._switched_off_context_rows(None, pipe, [])
    with switches():
        none = O.Pipeline._switched_off_context_rows(None, pipe, [])
    check("Learn off: each target gets a disabled segment-context row",
          len(rows) == 1 and rows[0]["method_id"] == "learn_qna_segment_context" and rows[0]["status"] == "disabled")
    check("Learn on: no extra row", none == [])


# ===================================================================================== [R][S][O]
def test_write_mode_rows() -> None:
    section("[R][S][O] write mode against a temp copy: fresh disabled rows, stored data unchanged")
    import run_patch_evidence_collection as R
    from patch_collectors import base
    evidence_before = sha(base.EVIDENCE_PATH)
    generated_before = sha(base.GENERATED_DIR)
    health_before = sha(base.METHOD_HEALTH_PATH)
    with tempfile.TemporaryDirectory() as tmp:
        temp_health = Path(tmp) / "evidence_method_health.yml"
        shutil.copyfile(base.METHOD_HEALTH_PATH, temp_health)
        stored = base.load_method_health(temp_health)
        registry = R.build_collectors({"AUXSAYS_ENABLE_ACROBAT_CONSENSUS": "true"})
        registry = {"adobe-acrobat-reader": registry["adobe-acrobat-reader"],
                    "zzz-mixed": lambda: _Stub("zzz-mixed")}
        CONSTRUCTED.clear()
        started = S.utc_now()
        with switches(**env_for(S.ADOBE_COMMUNITY, S.LEARN_QNA)), recording_transport() as log:
            rc, _p, _rows = _run_stub_runner(
                ["--write"], registry, upsert=lambda rows: base.upsert_method_health(rows, temp_health))
        after = base.load_method_health(temp_health)
    check("write run rc 0", rc == 0)
    check("no request reached the transport", not log, str(log[:2]))
    check("the Acrobat collector was never constructed", "adobe-acrobat-reader" not in CONSTRUCTED)
    algolia_before = [r for r in stored if r.get("product_id") == "adobe-acrobat-reader"
                      and r.get("method_id") == "adobe_community_algolia_search"]
    algolia_after = [r for r in after if r.get("product_id") == "adobe-acrobat-reader"
                     and r.get("method_id") == "adobe_community_algolia_search"]
    check("every stored Acrobat Reader Algolia patch still has a row", len(algolia_after) == len(algolia_before) > 0,
          f"{len(algolia_before)} -> {len(algolia_after)}")
    check("each is a FRESH disabled row with the owner reason",
          all(r["status"] == "disabled" and r["blocked_reason"] == S.OFF_REASON and r["last_run"] >= started
              and "switched off by the site owner" in r["notes"] for r in algolia_after))
    mixed = {r["method_id"]: r for r in after if r.get("product_id") == "zzz-mixed"}
    check("mixed product: Learn row disabled", mixed.get("learn_qna_search_rss", {}).get("status") == "disabled")
    check("mixed product: Tech Community row untouched (still success)",
          mixed.get("techcommunity_windows_sitemap", {}).get("status") == "success")
    check("mixed product: GitHub row untouched", mixed.get("github_issues", {}).get("status") == "success")

    def key(r):
        return (r.get("product_id"), r.get("update_version"), r.get("target_build") or "", r.get("method_id"))
    owned = {key(r) for r in after if r.get("product_id") in ("adobe-acrobat-reader", "zzz-mixed")
             and S.row_source(r) in (S.ADOBE_COMMUNITY, S.LEARN_QNA)} | {key(r) for r in after if r.get("product_id") == "zzz-mixed"}
    untouched_before = {key(r): r for r in stored if key(r) not in owned}
    untouched_after = {key(r): r for r in after if key(r) not in owned}
    check("every other stored health row is kept byte-identical",
          untouched_before == untouched_after,
          f"{len(untouched_before)} vs {len(untouched_after)}")
    check("evidence store unchanged", sha(base.EVIDENCE_PATH) == evidence_before)
    check("generated records unchanged", sha(base.GENERATED_DIR) == generated_before)
    check("the live health file was not written", sha(base.METHOD_HEALTH_PATH) == health_before)


# ===================================================================================== [W]
def test_workflow_wiring() -> None:
    section("[W] workflows pass vars.* at workflow level; nothing overrides them")
    import yaml
    for name in ("obs-evidence-collection.yml", "patch-ingest.yml"):
        doc = yaml.safe_load((_REPO / ".github" / "workflows" / name).read_text(encoding="utf-8"))
        env = doc.get("env") or {}
        for var in ALL_ENV:
            check(f"{name}: env.{var} = vars.{var}", str(env.get(var)).strip() == "${{ vars.%s }}" % var,
                  repr(env.get(var)))
        overrides = []
        for job_id, job in (doc.get("jobs") or {}).items():
            scopes = [job.get("env") or {}] + [(s or {}).get("env") or {} for s in job.get("steps") or []]
            overrides += [f"{job_id}:{k}" for sc in scopes for k in sc if k in ALL_ENV]
        check(f"{name}: no job or step overrides a switch", not overrides, str(overrides))


# ===================================================================================== [L]
def test_logged_out() -> None:
    section("[L] logged out: recorded requests to the three forums carry no credential")
    entries: list[dict] = []
    for pid, enable in (("adobe-acrobat-reader", "AUXSAYS_ENABLE_ACROBAT_CONSENSUS"),
                        ("adobe-premiere-pro", ""),
                        ("microsoft-windows-11", "AUXSAYS_ENABLE_WINDOWS_LEARN_QNA_WRITEBACK"),
                        ("microsoft-teams", "AUXSAYS_ENABLE_TEAMS_CONSENSUS")):
        argv = ["--dry-run", "--product-id", pid, "--update-version", _first_version(pid)]
        code = "import sys; sys.argv[1:] = " + repr(argv) + "; " + RUNNER_CODE
        rc, out, log = _sub(code, {enable: "true"} if enable else {}, timeout=900)
        check(f"{pid}: dry run rc 0", rc == 0, out[-600:])
        entries += log
    forum = [e for e in entries if S.source_for_url(_request_line(e)[1])]
    by_source = {s: [e for e in forum if S.source_for_url(_request_line(e)[1]) == s] for s in S.SOURCES}
    for src, rows in by_source.items():
        check(f"{src}: the dry run reached it (n={len(rows)})", bool(rows))
    bad = []
    for e in forum:
        method, target = _request_line(e)
        headers = [h.split(":", 1)[0].strip().lower() for h in e["raw"].split("\r\n\r\n", 1)[0].split("\r\n")[1:]]
        parts = urllib.parse.urlsplit(target)
        query = {k.lower() for k in urllib.parse.parse_qs(parts.query)}
        if {"cookie", "authorization", "proxy-authorization"} & set(headers) or parts.username \
                or query & {"token", "access_token", "auth", "password", "session"}:
            bad.append(target)
    check("no Cookie, Authorization, userinfo or token parameter on any forum request", not bad, str(bad[:3]))
    algolia = [e for e in by_source[S.ADOBE_COMMUNITY] if "algolia" in e["host"]]
    check(f"the Algolia requests (n={len(algolia)}) carry only the anonymous key the token endpoint served",
          bool(algolia) and all("anonymous-search-key" in e["raw"] and "cookie" not in e["raw"].lower()
                                for e in algolia))
    hosts: dict[str, int] = {}
    for e in forum:
        hosts[e["host"]] = hosts.get(e["host"], 0) + 1
    print("requests per forum host:", json.dumps(dict(sorted(hosts.items()))))
    print(json.dumps({s: sorted({_request_line(e)[0] + " " + urllib.parse.urlsplit(_request_line(e)[1]).hostname
                                 + urllib.parse.urlsplit(_request_line(e)[1]).path.split("?")[0][:40]
                                 for e in rows})[:6] for s, rows in by_source.items()}, indent=1))


TESTS = (test_parse, test_hosts, test_unset_is_unchanged, test_guard_alone, test_structural_windows_teams,
         test_runner_products, test_orchestrator, test_write_mode_rows, test_workflow_wiring, test_logged_out)


def main(argv: list[str] | None = None) -> int:
    # `--only name[,name]` runs a subset (the mutation harness uses it); CI runs everything.
    args = list(sys.argv[1:] if argv is None else argv)
    only = set(args[args.index("--only") + 1].split(",")) if "--only" in args else None
    for test in TESTS:
        if only is None or test.__name__ in only:
            test()
    print(f"\nResults: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
