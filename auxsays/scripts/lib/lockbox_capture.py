"""Record the Acrobat Reader and Pro inputs of one collection run once, and replay them offline.

Recording is OFF unless AUXSAYS_LOCKBOX_CAPTURE_DIR names a directory: with it unset, ``start`` returns
None and touches nothing (no transport wrapper, no clock wrapper, no file). The collect job sets it on
scheduled runs only, to a directory under $RUNNER_TEMP that is never cached, uploaded or printed.

What a recording holds, written when the first of the two products starts and completed when the last
one ends (the two run back to back in the runner's order):
  * the baseline the products started from: HEAD, `git diff --binary HEAD` and the untracked files;
  * every response the products' fetches received through ``runtime_budget.bounded_request``, keyed by
    sha256(method, url, sha256(body)) and its occurrence. Never the request headers, never the URL text;
    of the response headers only Content-Type and Retry-After;
  * every clock value the products read: wall-clock reads through the modules' ``datetime`` and
    monotonic reads through their ``time`` and the run budget's clock;
  * the run settings, the non-secret AUXSAYS_* settings, the interpreter and package versions;
  * what the products wrote to their evidence, tier and record files (the fidelity reference).

A replay (``arm_replay``) serves the same responses and clock values to the same runner in a separate
clone, with the network refused; a sleep through a served module's `time` (the pause between Acrobat records)
returns at once. A request that is not in the recording is a ``replay_miss`` and makes
the replay TRUNCATED. ``compare_bundles`` byte-compares two replays with no normalisation.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.abc
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime as _RealDT
from pathlib import Path
from typing import Any, Callable

CAPTURE_ENV = "AUXSAYS_LOCKBOX_CAPTURE_DIR"
PRODUCTS = ("adobe-acrobat-pro", "adobe-acrobat-reader")
FORMAT = 1
COMPLETE_MARKER = "complete"
META = "meta.json"
RESPONSES = "responses.json"
BASELINE_DIFF = "baseline.diff"
BASELINE_UNTRACKED = "baseline_untracked"
SURFACE_DIFF = "surface.diff"
SURFACE_UNTRACKED = "surface_untracked"
RESPONSE_HEADERS = ("Content-Type", "Retry-After")
# Modules whose `datetime` and `time` globals the clocks are served through. A module that is not imported
# yet is patched the moment it is imported, so a lazy import inside a collector is covered too.
CLOCK_MODULES = (
    "patch_collectors.base",
    "patch_collectors.adobe_acrobat_community",
    "patch_collectors.reddit_source",
    "lib.rejection_ledger",
    "lib.source_off_switch",
    "lib.method_routing",
    "apply_consensus_to_records",
)
# Only these settings travel with a recording; anything that looks like a credential never does, and
# neither does the lock-box plumbing (its own names share the capture setting's prefix).
_PLUMBING_PREFIX = CAPTURE_ENV[:CAPTURE_ENV.index("CAPTURE_DIR")]
_SECRET_PARTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "BEARER", "COOKIE")
_UNTRACKED_CAP_BYTES = 64 * 1024 * 1024
_REPLAYABLE_ERRORS = ("BudgetError", "RequestDeadlineExceeded", "MethodBudgetExhausted",
                      "CollectorBudgetExhausted")


class CaptureAbandoned(Exception):
    """A recording that cannot be completed. Carries a fixed reason code, never a message."""


# --------------------------------------------------------------------------------------------- git
def _git(root: Path, *args: str, binary: bool = False) -> Any:
    out = subprocess.run(["git", "-c", "core.quotepath=false", "-c", "core.autocrlf=false", "-C", str(root), *args],
                         capture_output=True, timeout=300)
    if out.returncode != 0:
        raise CaptureAbandoned("git_failed")
    return out.stdout if binary else out.stdout.decode("utf-8", "replace")


def git_toplevel(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--show-toplevel").strip())


def diff_of(top: Path, paths: list[str] | None = None) -> bytes:
    args = ["diff", "--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-renames", "HEAD"]
    if paths is not None:
        args += ["--", *paths]
    return _git(top, *args, binary=True)


def untracked_of(top: Path, paths: list[str] | None = None) -> list[str]:
    args = ["ls-files", "--others", "--exclude-standard", "-z"]
    if paths is not None:
        args += ["--", *paths]
    raw = _git(top, *args, binary=True)
    return sorted(p for p in raw.decode("utf-8", "surrogateescape").split("\0") if p)


def _save_untracked(top: Path, names: list[str], dest: Path) -> None:
    total = 0
    for name in names:
        src = top / name
        if not src.is_file():
            continue
        total += src.stat().st_size
        if total > _UNTRACKED_CAP_BYTES:
            raise CaptureAbandoned("untracked_too_large")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)


# --------------------------------------------------------------------------------------------- clocks
class Clock:
    """Wall and monotonic reads, in three phases: before the products' window, inside it, after it.

    Recording: every read is the real clock; reads before and inside the window are kept in order (reads
    inside the real transport are not: a replay never makes them). Replay: the kept values are served in
    the same order; past the end of a tape its last value repeats (an overrun inside the window is
    counted)."""

    def __init__(self, mode: str, tapes: dict | None = None) -> None:
        self.mode = mode
        self.phase = "pre"
        self.paused = 0
        self.overrun = 0
        self.tapes = tapes or {"wall": {"pre": [], "window": []}, "mono": {"pre": [], "window": []}}
        self.pos = {"wall": {"pre": 0, "window": 0}, "mono": {"pre": 0, "window": 0}}

    def _keep(self, kind: str, value: Any) -> None:
        if not self.paused and self.phase in ("pre", "window"):
            self.tapes[kind][self.phase].append(value)

    def _serve(self, kind: str) -> Any:
        tape = self.tapes[kind]
        if self.phase in ("pre", "window"):
            values, i = tape[self.phase], self.pos[kind][self.phase]
            if i < len(values):
                self.pos[kind][self.phase] = i + 1
                return values[i]
            if self.phase == "window":
                self.overrun += 1
        # Past the end of its tape, or after the window: the latest value known at that point.
        if self.phase == "pre":
            return tape["pre"][-1] if tape["pre"] else (tape["window"][0] if tape["window"] else None)
        return tape["window"][-1] if tape["window"] else (tape["pre"][-1] if tape["pre"] else None)

    def wall(self, real: Callable[[], _RealDT]) -> _RealDT:
        if self.mode == "record":
            value = real()
            self._keep("wall", value.isoformat())
            return value
        served = self._serve("wall")
        return _RealDT.fromisoformat(served) if served is not None else _RealDT(2000, 1, 1)

    def mono(self) -> float:
        if self.mode == "record":
            value = time.monotonic()
            self._keep("mono", value)
            return value
        served = self._serve("mono")
        return float(served) if served is not None else 0.0


def tape_datetime(clock: Clock) -> type:
    """A stand-in for the `datetime` class whose now/utcnow/today read ``clock``. Everything it builds is
    a plain datetime, and isinstance/issubclass against it behave as against datetime."""

    class _Meta(type):
        def __instancecheck__(cls, obj: Any) -> bool:
            return isinstance(obj, _RealDT)

        def __subclasscheck__(cls, sub: Any) -> bool:
            return issubclass(sub, _RealDT)

    class datetime(_RealDT, metaclass=_Meta):  # noqa: N801 -- stands in for datetime.datetime
        def __new__(cls, *args: Any, **kwargs: Any) -> Any:
            return _RealDT(*args, **kwargs)

        @classmethod
        def now(cls, tz: Any = None) -> _RealDT:
            return clock.wall(lambda: _RealDT.now(tz))

        @classmethod
        def utcnow(cls) -> _RealDT:
            return clock.wall(_RealDT.utcnow)

        @classmethod
        def today(cls) -> _RealDT:
            return clock.wall(_RealDT.today)

    datetime.__module__ = "datetime"
    return datetime


class _TimeProxy:
    """The `time` module, with monotonic() read through the clock."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def monotonic(self) -> float:
        return self._clock.mono()

    def sleep(self, seconds: float) -> None:
        """A recording sleeps for real (the run is the real run). A replay returns at once: every clock
        value read after the sleep is served from the recording, so waiting would change nothing but the
        replay's length."""
        if self._clock.mode == "record":
            time.sleep(seconds)

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


class _PatchingLoader(importlib.abc.Loader):
    def __init__(self, loader: Any, patch: Callable[[Any], None]) -> None:
        self._loader, self._patch = loader, patch

    def create_module(self, spec: Any) -> Any:
        return self._loader.create_module(spec)

    def exec_module(self, module: Any) -> None:
        self._loader.exec_module(module)
        self._patch(module)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._loader, name)


class _PatchOnImport(importlib.abc.MetaPathFinder):
    def __init__(self, names: tuple[str, ...], patch: Callable[[Any], None]) -> None:
        self.names, self.patch, self.busy = set(names), patch, False

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        if fullname not in self.names or self.busy:
            return None
        self.busy = True
        try:
            spec = importlib.util.find_spec(fullname)
        finally:
            self.busy = False
        if spec is None or spec.loader is None:
            return None
        spec.loader = _PatchingLoader(spec.loader, self.patch)
        return spec


# --------------------------------------------------------------------------------------------- keys
def request_key(method: str | None, url: str, data: bytes | None) -> str:
    body = hashlib.sha256(data or b"").hexdigest()
    return hashlib.sha256(f"{(method or 'GET').upper()}\n{url}\n{body}".encode("utf-8")).hexdigest()


def _headers_subset(headers: Any) -> dict[str, str] | None:
    if headers is None:
        return None
    kept = {}
    for name in RESPONSE_HEADERS:
        try:
            value = headers.get(name)
        except Exception:  # noqa: BLE001
            value = None
        if value is not None:
            kept[name] = str(value)
    return kept


def _error_record(exc: BaseException) -> dict[str, Any]:
    name = type(exc).__name__
    if name not in _REPLAYABLE_ERRORS:
        return {"raise": "unsupported"}
    attrs = {k: v for k, v in vars(exc).items() if isinstance(v, (str, int, float, bool)) or v is None}
    return {"raise": name, "args": [str(a) for a in exc.args], "attrs": attrs}


# --------------------------------------------------------------------------------------------- session
class Session:
    """One recording or one replay. The runner calls product_start/product_end around every product and
    finish after its loop; everything else is internal. A recording that fails in any way is abandoned
    with a reason code and never affects the run."""

    def __init__(self, mode: str, directory: Path, runner: Any, meta: dict | None = None) -> None:
        self.mode = mode
        self.dir = directory
        self.runner = runner
        self.meta = meta or {}
        self.clock = Clock(mode, (meta or {}).get("clocks"))
        self.window: list[str] = []
        self.done: list[str] = []
        self.state = "armed"
        self.reason = ""
        self._saved: list[tuple[Any, str, Any]] = []
        self._finder: _PatchOnImport | None = None
        self._rb: Any = None
        self._real_request: Any = None
        self.entries: list[dict[str, Any]] = []
        self._occurrence: dict[str, int] = {}
        self.index: dict[tuple[str, int], dict[str, Any]] = {}
        self.misses = 0
        self.unsupported = 0
        self._datetime = tape_datetime(self.clock)
        self._time = _TimeProxy(self.clock)

    # -- patches
    def _set(self, owner: Any, name: str, value: Any) -> None:
        self._saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)

    def _patch_module(self, module: Any) -> None:
        for name, value in list(vars(module).items()):
            if value is _RealDT:
                self._set(module, name, self._datetime)
            elif value is time:
                self._set(module, name, self._time)

    def install(self) -> None:
        from patch_collectors import runtime_budget as rb  # noqa: PLC0415
        self._rb = rb
        self._patch_module(self.runner)
        pending = []
        for name in CLOCK_MODULES:
            module = sys.modules.get(name)
            if module is not None:
                self._patch_module(module)
            else:
                pending.append(name)
        self._finder = _PatchOnImport(tuple(pending), self._patch_module)
        sys.meta_path.insert(0, self._finder)
        defaults = rb.RuntimeBudget.__init__.__kwdefaults__
        self._set_item(defaults, "clock", self.clock.mono)

    def _set_item(self, mapping: dict, key: str, value: Any) -> None:
        self._saved.append((mapping, "\0item:" + key, mapping[key]))
        mapping[key] = value

    def uninstall(self) -> None:
        if self._finder is not None and self._finder in sys.meta_path:
            sys.meta_path.remove(self._finder)
        self._finder = None
        for owner, name, value in reversed(self._saved):
            if name.startswith("\0item:"):
                owner[name[len("\0item:"):]] = value
            else:
                setattr(owner, name, value)
        self._saved.clear()

    # -- transport
    def _recording_request(self, url: str, *, budget: Any, **kwargs: Any) -> Any:
        key = request_key(kwargs.get("method"), url, kwargs.get("data"))
        n = self._occurrence.get(key, 0)
        self._occurrence[key] = n + 1
        self.clock.paused += 1
        try:
            resp = self._real_request(url, budget=budget, **kwargs)
        except BaseException as exc:
            record = _error_record(exc)
            self.unsupported += record["raise"] == "unsupported"
            self.entries.append({"key": key, "n": n, **record})
            raise
        finally:
            self.clock.paused -= 1
        self.entries.append({"key": key, "n": n, "status": int(resp.status),
                             "headers": _headers_subset(resp.headers),
                             "body": base64.b64encode(bytes(resp.body)).decode("ascii"),
                             "truncated": bool(getattr(resp, "truncated", False))})
        return resp

    def _replaying_request(self, url: str, *, budget: Any, **kwargs: Any) -> Any:
        rb = self._rb
        key = request_key(kwargs.get("method"), url, kwargs.get("data"))
        n = self._occurrence.get(key, 0)
        self._occurrence[key] = n + 1
        entry = self.index.get((key, n))
        if entry is None:
            self.misses += 1
            raise rb.BudgetError("replay_miss", reason="network", health="broken")
        if "raise" in entry:
            if entry["raise"] == "unsupported":
                self.unsupported += 1
                raise rb.BudgetError("replay_unsupported", reason="network", health="broken")
            cls = getattr(rb, entry["raise"])
            exc = cls.__new__(cls)
            Exception.__init__(exc, *entry.get("args") or [])
            exc.__dict__.update(entry.get("attrs") or {})
            raise exc
        headers = None
        if entry.get("headers") is not None:
            import http.client  # noqa: PLC0415
            headers = http.client.HTTPMessage()
            for name, value in entry["headers"].items():
                headers[name] = value
        return rb.BoundedResponse(status=entry["status"], headers=headers,
                                  body=base64.b64decode(entry["body"]), truncated=bool(entry.get("truncated")))

    # -- runner hooks
    def product_start(self, product_id: str, context: Any, product_ids: list[str]) -> None:
        try:
            if self.state != "armed" or product_id not in PRODUCTS:
                return
            wanted = [p for p in product_ids if p in PRODUCTS]
            first = product_ids.index(wanted[0])
            if product_ids[first:first + len(wanted)] != wanted:
                raise CaptureAbandoned("products_not_adjacent")
            self.window = wanted
            if self.mode == "record":
                self._open_recording(context)
            self.state = "open"
            self.clock.phase = "window"
            self._real_request = self._rb.bounded_request
            self._set(self._rb, "bounded_request",
                      self._recording_request if self.mode == "record" else self._replaying_request)
        except Exception as exc:  # noqa: BLE001 -- a recording never affects the run
            self.abandon(exc)

    def product_end(self, product_id: str) -> None:
        try:
            if self.state != "open" or product_id not in self.window:
                return
            self.done.append(product_id)
            if self.done != self.window[:len(self.done)]:
                raise CaptureAbandoned("order_changed")
            if self.done == self.window:
                self.clock.phase = "post"
                self.state = "closed"
                if self.mode == "record":
                    self._close_recording()
        except Exception as exc:  # noqa: BLE001
            self.abandon(exc)

    def finish(self) -> None:
        if self.mode != "record":
            return
        try:
            if self.state == "open":
                self.abandon(CaptureAbandoned("window_not_closed"))
            elif self.state == "armed":
                self.abandon(CaptureAbandoned("products_not_run"))
            self.uninstall()
        except Exception:  # noqa: BLE001 -- a recording never affects the run
            pass

    def abandon(self, exc: BaseException) -> None:
        self.reason = exc.args[0] if isinstance(exc, CaptureAbandoned) and exc.args else "capture_error"
        self.state = "abandoned"
        self.clock.phase = "post"
        if self.mode == "record":
            self.uninstall()
            try:
                (self.dir / COMPLETE_MARKER).unlink(missing_ok=True)
                (self.dir / "abandoned").write_text(self.reason + "\n", encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass

    # -- recording files
    def _open_recording(self, context: Any) -> None:
        top = git_toplevel(Path(self.runner.REPO_ROOT))
        self.top = top
        self.dir.mkdir(parents=True, exist_ok=True)
        if any(self.dir.iterdir()):
            raise CaptureAbandoned("directory_not_empty")
        (self.dir / BASELINE_DIFF).write_bytes(diff_of(top))
        untracked = untracked_of(top)
        _save_untracked(top, untracked, self.dir / BASELINE_UNTRACKED)
        self.meta = {
            "format": FORMAT,
            "head": _git(top, "rev-parse", "HEAD").strip(),
            "baseline_untracked": untracked,
            "products": list(self.window),
            "args": {"write": bool(context.write), "since": context.since, "max_pages": context.max_pages,
                     "target_versions": sorted(context.target_versions) if context.target_versions else None},
            "settings": settings_of(os.environ),
            "versions": versions_of(top),
            "surface": surface_paths(self.runner, top, self.window),
        }

    def _close_recording(self) -> None:
        if self.unsupported:
            raise CaptureAbandoned("unsupported_transport_error")
        top = self.top
        surface = self.meta["surface"]
        (self.dir / SURFACE_DIFF).write_bytes(diff_of(top, surface))
        produced = untracked_of(top, surface)
        _save_untracked(top, produced, self.dir / SURFACE_UNTRACKED)
        self.meta["surface_untracked"] = produced
        self.meta["clocks"] = self.clock.tapes
        self.meta["responses"] = len(self.entries)
        (self.dir / RESPONSES).write_text(json.dumps(self.entries), encoding="utf-8")
        (self.dir / META).write_text(json.dumps(self.meta, sort_keys=True), encoding="utf-8")
        (self.dir / COMPLETE_MARKER).write_text("1\n", encoding="utf-8")
        self.uninstall()


def settings_of(env: Any) -> dict[str, str]:
    """The AUXSAYS_* settings a replay needs, without the recorder's own or anything credential-like."""
    return {k: str(v) for k, v in sorted(env.items())
            if k.startswith("AUXSAYS_") and not k.startswith(_PLUMBING_PREFIX)
            and not any(part in k for part in _SECRET_PARTS)}


def versions_of(top: Path) -> dict[str, str]:
    from importlib import metadata  # noqa: PLC0415
    packages = sorted(f"{d.metadata['Name']}=={d.version}".lower() for d in metadata.distributions()
                      if d.metadata and d.metadata["Name"])
    trust = top / "auxsays" / "scripts" / "lib" / "lockbox_trust.json"
    return {"python": sys.version, "packages": hashlib.sha256("\n".join(packages).encode()).hexdigest(),
            "trust": hashlib.sha256(trust.read_bytes()).hexdigest() if trust.is_file() else ""}


def surface_paths(runner: Any, top: Path, products: list[str]) -> list[str]:
    """What the products may write, relative to the repository top: evidence, records and tier files."""
    paths = [Path(runner.EVIDENCE_PATH), Path(runner.GENERATED_DIR)]
    for product_id in products:
        paths.extend(Path(p) for p in runner._extra_write_surface(product_id))
    out = []
    for path in paths:
        rel = path.resolve().relative_to(top.resolve()).as_posix()
        if rel not in out:
            out.append(rel)
    return out


# --------------------------------------------------------------------------------------------- entry
_ARMED: Session | None = None


def start(env: Any, runner: Any) -> Session | None:
    """Called once by the runner before its budget exists. None (and nothing touched) unless a replay was
    armed in this process or the capture directory setting is non-empty."""
    global _ARMED
    if _ARMED is not None:
        session, _ARMED = _ARMED, None
        session.runner = runner
        session.install()
        return session
    target = str(env.get(CAPTURE_ENV) or "").strip()
    if not target:
        return None
    session = Session("record", Path(target), runner)
    try:
        session.install()
    except Exception as exc:  # noqa: BLE001
        session.abandon(exc)
        return None
    return session


def load_recording(directory: Path) -> tuple[dict, list[dict]]:
    meta = json.loads((directory / META).read_text(encoding="utf-8"))
    entries = json.loads((directory / RESPONSES).read_text(encoding="utf-8"))
    return meta, entries


def arm_replay(directory: Path) -> Session:
    """Arm a replay for the next runner start in this process. The caller refuses the network first."""
    global _ARMED
    meta, entries = load_recording(directory)
    session = Session("replay", directory, None, meta)
    session.index = {(e["key"], int(e["n"])): e for e in entries}
    _ARMED = session
    return session


# --------------------------------------------------------------------------------------------- compare
def bundle_of(top: Path, exit_code: int, stdout: bytes, stderr: bytes) -> list[tuple[str, bytes]]:
    """Everything a run produced, as ordered named parts: exit code, stdout, stderr, the full binary diff
    against HEAD and every untracked file."""
    parts = [("exit_code", str(exit_code).encode()), ("stdout", stdout), ("stderr", stderr),
             ("diff", diff_of(top))]
    names = untracked_of(top)
    parts.append(("untracked", "\n".join(names).encode("utf-8")))
    for name in names:
        path = top / name
        parts.append((name, path.read_bytes() if path.is_file() else b""))
    return parts


def surface_bundle(top: Path, surface: list[str]) -> list[tuple[str, bytes]]:
    names = untracked_of(top, surface)
    parts = [("diff", diff_of(top, surface)), ("untracked", "\n".join(names).encode("utf-8"))]
    parts.extend((name, (top / name).read_bytes()) for name in names if (top / name).is_file())
    return parts


def recorded_surface(directory: Path, meta: dict) -> list[tuple[str, bytes]]:
    names = list(meta.get("surface_untracked") or [])
    parts = [("diff", (directory / SURFACE_DIFF).read_bytes()), ("untracked", "\n".join(names).encode("utf-8"))]
    parts.extend((name, (directory / SURFACE_UNTRACKED / name).read_bytes()) for name in names)
    return parts


def _diff_path_at(diff: bytes, offset: int) -> str:
    """The file a byte offset of a git diff belongs to (the last `diff --git` header before it)."""
    head = diff.rfind(b"diff --git a/", 0, offset + 1)
    if head < 0:
        return "diff"
    line = diff[head:diff.find(b"\n", head) if diff.find(b"\n", head) >= 0 else len(diff)]
    name = line[len(b"diff --git a/"):].split(b" b/", 1)[0]
    return name.decode("utf-8", "replace")


def compare_bundles(left: list[tuple[str, bytes]], right: list[tuple[str, bytes]]) -> str:
    """`identical`, or `DIFFERS <path> <offset>` for the first differing byte. No normalisation."""
    for index in range(max(len(left), len(right))):
        if index >= len(left) or index >= len(right):
            name = (left[index] if index < len(left) else right[index])[0]
            return f"DIFFERS {name} 0"
        (lname, ldata), (rname, rdata) = left[index], right[index]
        if lname != rname:
            return f"DIFFERS {min(lname, rname)} 0"
        if ldata != rdata:
            offset = next((i for i, (a, b) in enumerate(zip(ldata, rdata)) if a != b), min(len(ldata), len(rdata)))
            where = _diff_path_at(ldata, offset) if lname == "diff" else lname
            return f"DIFFERS {where} {offset}"
    return "identical"
