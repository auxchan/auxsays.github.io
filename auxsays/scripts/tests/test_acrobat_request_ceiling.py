#!/usr/bin/env python3
"""The faster Acrobat collector sends no more Adobe requests per run than its ceiling, and never sends them closer.

With the repeated parses gone, the record cap of 10 would let a run send up to 50 Adobe Community + Algolia
requests per edition, about five times closer together than CPU time used to space them. The owner's rule
for these collectors is a slow, polite rate, raised only with their approval (30 per edition per run, then
40 as an approved trial), so every run, rotation or targeted, now
  * stops starting records once the next one could take the edition's Adobe requests for the run past 40,
    and refuses unsent any request past it (the backstop for the retired
    methods, whose cost per record has no fixed bound); the records not reached wait for a later run;
  * waits 60 s before each record that follows one that reached Adobe, never after the last record, through
    the collector module's `time`, which a lock-box replay answers at once.

  Q  the ceiling: its configuration only lowers it; 5-request records stop at 8, 4-request records at 9;
     randomised record costs never exceed it and stop only when the next record could; the retired methods
     are held to it by the backstop; the stop is reported (event and coverage telemetry); the records not
     reached are the ones a deadline stop at the same point leaves, for rotation and targeted runs; the
     rotation is planned for the walk the ceiling allows, so stale failures cannot take every fill slot;
     requests to other hosts are reported but not counted as Adobe requests; a ceiling configured below one
     record's cost still lets one record through (a budget setting never switches collection off); the
     ceiling is cleared when collect returns or raises.
  P  the pause: between records and not after the last; 60 s each; also between the last Pro record and the
     first Reader record; not after a record that never reached Adobe; never slept past the budget (the walk
     ends instead); a recording sleeps for real and a replay does not.
  T  the zero-request probe (lib/acrobat_probe): the collector with every `# probe-telemetry` line stripped
     sends the same requests (count, host, URL, body, order) with the same pauses and stops for the same
     reasons, Pro then Reader, rotation and targeted, for 5-, 4- and 1-request records and the retired
     methods; only the probed run states the probe.
  M  mutants: each change that would break one of the above fails its check.

Offline: synthetic records, a stub transport, no file written outside a temporary directory, no real sleep.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_request_ceiling.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import random
import sys
import tempfile
import time
import traceback
import types
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from lib import acrobat_rotation as rot  # noqa: E402
from lib import lockbox_capture as lc  # noqa: E402
from lib import rejection_ledger  # noqa: E402
from lib.production_sources import source_of  # noqa: E402
from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors import runtime_budget as rb  # noqa: E402
from patch_collectors.base import PatchRecord  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
P, R = ac.PRO_ID, ac.READER_ID
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
CAPTURED = "2026-12-16T12:00:00Z"
CEILING = 40
LOG: list[tuple[str, object]] = []  # ("req", host) / ("sleep", seconds) / ("record", version), in order
FULL: list[tuple[str, str]] = []  # every request's URL and body, in order (part T)
COST: dict[str, str] = {}  # version -> "hits" (5 requests) / "nohits" (4) / "badtoken" (1)
CURRENT = {"version": ""}
REAL_SLEEP = time.sleep


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}  {detail}")


def _load_variant(name: str, source: str):
    tmp = Path(tempfile.mkdtemp(prefix="ceiling-variant-"))
    path = tmp / (name.rsplit(".", 1)[-1] + ".py")
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _variant(rel: str, package: str, old: str, new: str, n: int):
    """A copy of a production module with `old` replaced once, or None when `old` is not there exactly once
    (a mutant that no longer applies must fail loudly, not pass vacuously)."""
    source = source_of(rel)
    if source.count(old) != 1:
        return None
    return _load_variant(f"{package}._ceiling_mutant_{n}", source.replace(old, new))


# ============================================================================ fixtures
def rec(pid: str, version: str, day: datetime) -> PatchRecord:
    name = f"{day:%Y-%m-%d}-{pid}-{version.replace('.', '-')}.md"
    return PatchRecord(pid, version, Path(name), day.strftime("%Y-%m-%dT00:00:00Z"), "current", pid)


def synthetic(pid: str, n: int, cost: str = "hits") -> list[PatchRecord]:
    start = datetime(2024, 1, 5, tzinfo=timezone.utc)
    out = [rec(pid, f"24.00{1 + i // 10}.{21000 + i}" + ("" if pid == P else "1"), start + timedelta(days=21 * i))
           for i in range(n)]
    for r in out:
        COST[r.update_version] = cost
    return out


class _Resp:
    def __init__(self, payload, status: int = 200) -> None:
        self.status, self.headers = status, {"Content-Type": "application/json"}
        self.body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


def _transport(url, *, budget, endpoint_family="", headers=None, data=None, method=None, max_bytes=0):
    LOG.append(("req", urllib.parse.urlsplit(url).netloc))
    FULL.append((url, data.decode() if isinstance(data, bytes) else str(data)))
    cost = COST.get(CURRENT["version"], "hits")
    if "searchToken" in url:
        if cost == "badtoken":
            return _Resp(b"<html>not json</html>")
        return _Resp({"client_id": "APP", "token": "T", "availableIndexes": ["idx"]})
    if "algolia.net" in url:
        if cost == "nohits":
            return _Resp({"hits": []})
        return _Resp({"hits": [{"id": 100 + len(LOG)}]})
    if "getTopics" in url:
        return _Resp([])
    if "searchpage" in url:  # the retired HTML search: a page of twenty thread links of its own
        first = 1000 * (1 + len(LOG))
        links = "".join(f'<a href="https://community.adobe.com/t5/acrobat-discussions/t-{i}/td-p/{first + i}">x</a>'
                        for i in range(20))
        return _Resp(f"<html><body>{links}</body></html>".encode())
    if "/td-p/" in url:
        return _Resp(b"<html><head><title>Acrobat question</title></head><body><p>A question.</p></body></html>")
    raise AssertionError(f"unexpected url {url}")


class _Time:
    """A module's `time` with sleep logged (and not slept)."""

    def sleep(self, seconds):
        LOG.append(("sleep", seconds))

    def __getattr__(self, name):
        return getattr(time, name)


class _Budget:
    def __init__(self, *, remaining: float = 10.0 ** 9, expire_after: int | None = None) -> None:
        self.remaining, self.expire_after, self.started = remaining, expire_after, 0

    def note_request(self):
        pass

    def start_method(self, _method):
        self.started += 1

    def collector_finalize_expired(self):
        return self.expire_after is not None and self.started >= self.expire_after

    def remaining_collector_finalize(self):
        return self.remaining


class _Ctx:
    def __init__(self, budget=None, target_versions=None) -> None:
        self.write, self.since, self.max_pages = False, None, 1
        self.target_versions, self.budget = target_versions, budget or _Budget()


class Harness:
    """Swap the collector's corpus, store, clocks, transport and `time` for one block; restore on exit."""

    def __init__(self, module, records, stored=(), *, fake_time=True, tmp: Path) -> None:
        self.module, self.records, self.stored, self.fake_time, self.tmp = module, records, list(stored), fake_time, tmp
        self.saved: list[tuple[object, str, object]] = []
        self.events: list[dict] = []

    def _set(self, owner, name, value):
        self.saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)

    def __enter__(self):
        m = self.module
        records = self.records
        self._set(m, "generated_records", lambda pid, tv=None, include_archived=False:
                  [r for r in records if r.product_id == pid and (not tv or r.update_version in tv)])
        self._set(m, "load_method_health", lambda path=None: list(self.stored))
        self._set(m, "_now", lambda: NOW)
        self._set(m, "utc_now", lambda: CAPTURED)
        self._set(m, "EVIDENCE_PATH", self.tmp / "no-evidence.yml")
        self._set(m, "TIER2_PATH", self.tmp / "no-t2.yml")
        self._set(m, "TIER3_PATH", self.tmp / "no-t3.yml")
        self._set(rejection_ledger, "LEDGER_PATH", self.tmp / "no-ledger.yml")
        if self.fake_time:
            self._set(m, "time", _Time())
        real_for_record = m.AdobeAcrobatCollector.collect_for_record

        def for_record(collector, record, *args, **kwargs):
            CURRENT["version"] = record.update_version
            LOG.append(("record", record.update_version))
            return real_for_record(collector, record, *args, **kwargs)
        self._set(m.AdobeAcrobatCollector, "collect_for_record", for_record)
        self._set(rb, "bounded_request", _transport)
        self._set(rb, "emit", lambda event, **fields: self.events.append({"event": event, **fields}))
        m._PAUSE_DUE = False
        return self

    def __exit__(self, *exc):
        for owner, name, value in reversed(self.saved):
            setattr(owner, name, value)
        return False

    def collect(self, pid: str, ctx: _Ctx | None = None):
        collector = self.module.AdobeAcrobatCollector(pid)
        results = collector.collect(ctx or _Ctx())
        return collector, results


def adobe_requests(log) -> int:
    return sum(1 for kind, value in log if kind == "req" and ac._is_adobe_host(str(value)))


def primary(results) -> list[dict]:
    return [row for r in results for row in r["method_health"] if row["method_id"] == rot.PRIMARY_METHOD]


def visited(results) -> list[str]:
    return [r["version"] for r in results]


def low_ceiling_walk(tmp: Path, module=ac) -> tuple[dict, tuple[int, int]]:
    """One rotation run of 5-request records with the ceiling configured to 4."""
    LOG.clear()
    records = synthetic(P, 30, "hits")
    os.environ[rot.MAX_ADOBE_REQUESTS_ENV] = "4"
    try:
        with Harness(module, records, tmp=tmp) as h:
            collector, results = h.collect(P)
    finally:
        os.environ.pop(rot.MAX_ADOBE_REQUESTS_ENV, None)
    return collector.last_coverage, (len(results), adobe_requests(LOG))


# ============================================================================ Q. the ceiling
def part_q(tmp: Path, module=ac) -> dict:
    """Returns the observations the mutants re-check."""
    out: dict = {}
    print("\n-- Q. the request ceiling --")
    if module is ac:
        check("Q1 the ceiling is 40 and configuration can only lower it (50, junk, 0, -4 -> 40; 20 -> 20), never "
              "below one record's 5 requests (1, 4 -> 5)",
              rot.max_adobe_requests_per_run({}) == CEILING == rot.DEFAULT_MAX_ADOBE_REQUESTS_PER_RUN
              and [rot.max_adobe_requests_per_run({rot.MAX_ADOBE_REQUESTS_ENV: v})
                   for v in ("50", "abc", "0", "-4", "20", "1", "4", "5")] == [40, 40, 40, 40, 20, 5, 5, 5])
    # 5-request records: 8 fit (40), the 9th could take the run to 45.
    LOG.clear()
    records = synthetic(P, 30, "hits")
    with Harness(module, records, tmp=tmp) as h:
        collector, results = h.collect(P)
        event, events = collector.last_coverage, h.events
    stops = [e for e in events if e["event"] == "acrobat_request_ceiling_stop"]
    out["five"] = (len(results), adobe_requests(LOG))
    reset_after_return = module._REQUEST_CEILING is None
    if module is ac:
        check("Q2 5-request records: 8 records, 40 requests, stopped by the ceiling before the cap (10)",
              len(results) == 8 and adobe_requests(LOG) == 40 and event["stop_reason"] == "request_ceiling"
              and [row.get("requests") for row in primary(results)] == [5] * 8, f"{len(results)} {adobe_requests(LOG)}")
        check("Q3 the stop is reported: one acrobat_request_ceiling_stop event (ceiling, sent, records left) and "
              "the coverage telemetry (ceiling, Adobe requests, stop reason)",
              len(stops) == 1 and stops[0]["ceiling"] == 40 and stops[0]["requests_sent"] == 40
              and stops[0]["remaining_records"] == 22 and event["request_ceiling"] == 40
              and event["adobe_requests_total"] == 40 and event["records_per_run_at_ceiling"] == 8
              and not [e for e in events if e["event"] == "acrobat_record_cap_stop"], str(stops))
    # 4-request records (no hits): 9 fit (36); the 10th could take the run to 41.
    LOG.clear()
    records = synthetic(P, 30, "nohits")
    with Harness(module, records, tmp=tmp) as h:
        collector, results = h.collect(P)
    statuses = {row["status"] for row in primary(results)}
    out["four"] = (len(results), adobe_requests(LOG), statuses)
    if module is ac:
        check("Q4 4-request records: 9 records, 36 requests; no record is started that could cross 40, so none "
              "is cut short by the backstop", len(results) == 9 and adobe_requests(LOG) == 36
              and statuses == {"no_results"}, f"{len(results)} {adobe_requests(LOG)} {statuses}")
    # Randomised costs: never above the ceiling, and the walk stops only when the next record could cross it.
    rng = random.Random(20261216)
    worst, early, runs = 0, [], 60
    for i in range(runs):
        LOG.clear()
        records = synthetic(P, 12, "hits")
        for r in records:
            COST[r.update_version] = rng.choice(("hits", "hits", "nohits", "badtoken"))
        with Harness(module, records, tmp=tmp) as h:
            collector, results = h.collect(P)
        sent = adobe_requests(LOG)
        worst = max(worst, sent)
        reason = collector.last_coverage["stop_reason"]
        if not ((reason == "request_ceiling" and sent + rot.MAX_REQUESTS_PER_RECORD > CEILING)
                or (reason == "record_cap" and len(results) == 10) or (reason == "complete" and len(results) == 12)):
            early.append((i, reason, sent, len(results)))
    out["random"] = worst
    if module is ac:
        check(f"Q5 {runs} runs of randomised record costs: at most 40 requests each (max {worst}), and every stop "
              "is the ceiling with no room for another record, the cap, or the end of the corpus",
              worst <= CEILING and not early, str(early[:3]))
    # The retired methods (re-test flag): a record can cost far more than 5; the backstop refuses the rest unsent.
    LOG.clear()
    os.environ["AUXSAYS_ACROBAT_RETIRED_METHODS"] = "1"
    try:
        records = synthetic(P, 30, "hits")
        with Harness(module, records, tmp=tmp) as h:
            collector, results = h.collect(P)
    finally:
        os.environ.pop("AUXSAYS_ACROBAT_RETIRED_METHODS", None)
    refused = [row for r in results for row in r["method_health"] if "request_ceiling" in str(row.get("blocked_reason"))]
    out["retired"] = adobe_requests(LOG)
    if module is ac:
        check("Q6 with the retired HTML search re-enabled (over 40 requests a record), the transport still sees at most "
              "40 Adobe requests: the rest are refused unsent and the method row says why",
              adobe_requests(LOG) == CEILING and len(results) == 1 and bool(refused), f"{adobe_requests(LOG)} {len(results)}")
    # Carry-over: the records the ceiling leaves are those a deadline stop at the same point leaves.
    LOG.clear()
    records = synthetic(P, 30, "hits")
    with Harness(module, records, tmp=tmp) as h:
        _c, by_ceiling = h.collect(P)
    saved_ceiling = rot.max_adobe_requests_per_run
    rot.max_adobe_requests_per_run = lambda env=None: 10 ** 6  # no ceiling: the deadline stops it instead
    try:
        with Harness(module, records, tmp=tmp) as h:
            c2, by_deadline = h.collect(P, _Ctx(budget=_Budget(expire_after=8)))
    finally:
        rot.max_adobe_requests_per_run = saved_ceiling

    def next_run(first):
        with Harness(module, records, stored=primary(first), tmp=tmp) as h:
            return visited(h.collect(P)[1])
    after_ceiling, after_deadline = next_run(by_ceiling), next_run(by_deadline)
    out["carry"] = (visited(by_ceiling), after_ceiling)
    if module is ac:
        check("Q7 rotation carry-over: the ceiling stop reaches the records a deadline stop after 8 reaches, and the "
              "next run continues exactly as after that deadline stop (no record repeated)",
              visited(by_ceiling) == visited(by_deadline) and c2.last_coverage["stop_reason"] == "collector_finalize"
              and after_ceiling == after_deadline and not set(after_ceiling) & set(visited(by_ceiling)),
              f"{visited(by_ceiling)} {visited(by_deadline)} {after_ceiling} {after_deadline}")
        named = {r.update_version for r in records[:12]}
        with Harness(module, records, tmp=tmp) as h:
            c3, targeted = h.collect(P, _Ctx(target_versions=named))
        check("Q8 a targeted run keeps its newest-first order and is held to the ceiling too (8 of 12 named)",
              visited(targeted) == visited([{"version": r.update_version} for r in
                                            ac._newest_first([r for r in records if r.update_version in named])])[:8]
              and c3.last_coverage["stop_reason"] == "request_ceiling" and c3.last_coverage["cap"] is None,
              str(visited(targeted)))
    # Stale failures cannot take the fill's share of a walk the ceiling shortens.
    records = synthetic(P, 30, "hits")
    newest = sorted(records, key=lambda r: r.update_published_at, reverse=True)
    old = newest[rot.RECENT_WINDOW:]
    # Eight stale failures (retry-due), four records never checked (the fill's front), the rest checked lately.
    stored = [{"product_id": P, "update_version": r.update_version, "target_build": "", "method_id": rot.PRIMARY_METHOD,
               "status": "broken", "last_run": "2026-11-01T00:00:00Z"} for r in old[:8]]
    stored += [{"product_id": P, "update_version": r.update_version, "target_build": "", "method_id": rot.PRIMARY_METHOD,
                "status": "success", "last_run": "2026-12-10T00:00:00Z"} for r in old[12:]]
    LOG.clear()
    with Harness(module, records, stored=stored, tmp=tmp) as h:
        _c, results = h.collect(P)
    due = {r.update_version for r in old[:8]}
    retried = [v for v in visited(results) if v in due]
    out["fill"] = (len(retried), len(results))
    if module is ac:
        check("Q9 the order is planned for the 8 records the ceiling allows: 2 recent, 3 stale failures, and the "
              "fill keeps its 3 (not 4 failures and a fill of 2, as a plan for 10 slots would give)",
              len(results) == 8 and len(retried) == 3 and rot.order_cap(10, 40) == 8
              and rot.order_cap(None, 40) is None and rot.order_cap(3, 40) == 3, f"{visited(results)} {retried}")
    # Requests to any other host are reported but are not Adobe requests: neither the ceiling nor
    # adobe_requests_total counts them. (The fixture's own requests all go to Adobe hosts.)
    LOG.clear()
    records = synthetic(P, 30, "hits")
    with Harness(module, records, tmp=tmp) as h:
        adobe_for_record = module.AdobeAcrobatCollector.collect_for_record

        def with_other_host(collector, record, *args, **kwargs):
            module._count_request("https://www.reddit.com/r/Acrobat/search.json")
            return adobe_for_record(collector, record, *args, **kwargs)
        h._set(module.AdobeAcrobatCollector, "collect_for_record", with_other_host)
        collector, results = h.collect(P)
    event = collector.last_coverage
    out["other"] = (len(results), event["adobe_requests_total"], event["requests_total"])
    if module is ac:
        check("Q10 a request to another host is in requests_total only: 8 records, 40 Adobe requests, 48 in all; an "
              "Adobe host with an explicit port is still Adobe, a look-alike host is not",
              out["other"] == (8, 40, 48) and event["requests_by_host"].get("www.reddit.com") == 8
              and module._is_adobe_host("community.adobe.com:443") and module._is_adobe_host("X.algolia.net:8443")
              and not module._is_adobe_host("adobe.com.example.net") and not module._is_adobe_host("notadobe.com"),
              str(out["other"]))
    # A ceiling lowered below one record's cost still lets one record through per run: a budget setting
    # never switches collection off.
    event, out["low"] = low_ceiling_walk(tmp, module)
    if module is ac:
        check("Q11 a ceiling set to 4 is held at 5: one record a run (5 requests), stopped by the ceiling, and the "
              "telemetry says 1 record per run at a ceiling of 5",
              out["low"] == (1, 5) and event["request_ceiling"] == 5 and event["stop_reason"] == "request_ceiling"
              and event["records_per_run_at_ceiling"] == 1, f"{out['low']} {event.get('request_ceiling')}")
    # The ceiling belongs to one collect: it is cleared on every exit, a raised one included.
    LOG.clear()
    records = synthetic(P, 3, "hits")
    with Harness(module, records, tmp=tmp) as h:
        def broken(collector, record, *args, **kwargs):
            raise RuntimeError("record failed")
        h._set(module.AdobeAcrobatCollector, "collect_for_record", broken)
        try:
            h.collect(P)
            raised = False
        except RuntimeError:
            raised = True
    out["reset"] = (reset_after_return, raised and module._REQUEST_CEILING is None)
    if module is ac:
        check("Q12 the ceiling is cleared when collect returns and when it raises",
              out["reset"] == (True, True), str(out["reset"]))
    return out


# ============================================================================ P. the pause
def part_p(tmp: Path, module=ac) -> dict:
    out: dict = {}
    print("\n-- P. the pause between records --")
    LOG.clear()
    records = synthetic(P, 30, "hits") + synthetic(R, 30, "hits")
    with Harness(module, records, tmp=tmp) as h:
        c_pro, pro = h.collect(P)
        pro_log = list(LOG)
        c_reader, reader = h.collect(R)
    sleeps = [v for k, v in LOG if k == "sleep"]
    shape = []
    for kind, _value in pro_log:
        if kind in ("record", "sleep") and (not shape or shape[-1] != kind):
            shape.append(kind)
    out["shape"] = shape
    out["sleeps"] = sleeps
    if module is ac:
        check("P1 a pause sits between every two records of a run: record, pause, record, ... (7 pauses for 8)",
              shape == ["record", "sleep"] * 7 + ["record"] and c_pro.last_coverage["record_pauses"] == 7, str(shape))
        check("P2 never after the last record: the run's last event is a request of its last record",
              [k for k, _v in pro_log][-1] == "req" and pro_log[-1][1] and len(pro) == 8, str(pro_log[-3:]))
        check("P3 each pause is 60 s, and the telemetry says so (60 s configured, 420 s slept over 7 pauses)",
              set(sleeps) == {60.0} and c_pro.last_coverage["record_pause_seconds"] == 60 == rot.MIN_RECORD_PAUSE_SECONDS
              and c_pro.last_coverage["record_pause_seconds_total"] == 420.0,
              str(c_pro.last_coverage.get("record_pause_seconds_total")))
        first_reader = next(i for i, (k, v) in enumerate(LOG) if k == "record" and v == reader[0]["version"])
        check("P4 the first Reader record waits after the last Pro record too (15 pauses over 16 records)",
              len(sleeps) == 15 and LOG[first_reader - 1][0] == "sleep" and c_reader.last_coverage["record_pauses"] == 8,
              f"{len(sleeps)} {LOG[first_reader - 1]}")
    # A record that never reached Adobe does not make the next one wait.
    LOG.clear()
    records = synthetic(P, 5, "hits")
    with Harness(module, records, tmp=tmp) as h:
        quiet = lambda self, record, context, captured_at, tracked_versions=None: ([], [], [])  # noqa: E731
        h._set(module.AdobeAcrobatCollector, "collect_for_record", quiet)
        _c, results = h.collect(P)
    out["quiet"] = sum(1 for k, _v in LOG if k == "sleep")
    if module is ac:
        check("P5 records that sent no Adobe request are not followed by a pause (5 records, 0 pauses)",
              len(results) == 5 and out["quiet"] == 0, str(LOG))
    # A budget that cannot hold the pause ends the walk instead of sleeping into the finalize reserve.
    LOG.clear()
    records = synthetic(P, 30, "hits")
    with Harness(module, records, tmp=tmp) as h:
        c_low, results = h.collect(P, _Ctx(budget=_Budget(remaining=30.0)))
        stops = [e for e in h.events if e["event"] == "collector_budget_stop"]
    out["low"] = (len(results), sum(1 for k, _v in LOG if k == "sleep"))
    if module is ac:
        check("P6 with 30 s of budget left the walk ends after the record in hand: no pause, a deadline stop",
              out["low"] == (1, 0) and c_low.last_coverage["stop_reason"] == "collector_finalize" and len(stops) == 1,
              f"{out['low']} {stops}")
        LOG.clear()
        saved_time, ac.time = ac.time, _Time()
        try:
            slept = [ac._pause_between_records(60.0, _Budget(remaining=left)) for left in (45.0, 0.0, -5.0)]
        finally:
            ac.time = saved_time
        check("P7 a pause is never longer than the discovery budget left (45 s left -> 45 s; none left -> no sleep)",
              slept == [45.0, 0.0, 0.0] and LOG == [("sleep", 45.0)], f"{slept} {LOG}")
    return out


# ============================================================================ L. recording and replay
def part_l(tmp: Path, module=ac, capture=lc) -> dict:
    """The pause through a lock-box session: a recording sleeps for real, a replay at once."""
    out: dict = {}
    for mode in ("replay", "record"):
        real: list[float] = []
        LOG.clear()
        records = synthetic(P, 30, "hits")
        session = capture.Session(mode, tmp / f"lockbox-{mode}", types.ModuleType("runner_stand_in"),
                                  meta={"clocks": None})
        time.sleep = real.append  # the REAL sleep, as the recording's proxy and any bypass would call it
        try:
            with Harness(module, records, fake_time=False, tmp=tmp) as h:
                session.install()
                session._patch_module(module)  # as install does for the production module (a no-op then)
                try:
                    collector, results = h.collect(P)
                finally:
                    session.uninstall()
        finally:
            time.sleep = REAL_SLEEP
        out[mode] = (collector.last_coverage["record_pauses"], real)
    if module is ac and capture is lc:
        print("\n-- L. a recording sleeps, a replay does not --")
        check("L1 in a replay the 7 pauses are taken and none really sleeps",
              out["replay"][0] == 7 and out["replay"][1] == [], str(out["replay"]))
        check("L2 in a recording each pause is a real 60 s sleep",
              out["record"][0] == 7 and out["record"][1] == [60.0] * 7, str(out["record"]))
    return out


# ============================================================================ T. the probe adds no request
def _strip_probe(source: str) -> tuple[str, int]:
    out, n = [], 0
    for line in source.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if body.rstrip().endswith("# probe-telemetry"):
            out.append(body[: len(body) - len(body.lstrip())] + "pass\n")
            n += 1
        else:
            out.append(line)
    return "".join(out), n


def _probe_walks(module, tmp: Path) -> dict:
    """The ceiling's walks, one after another: every request (host, URL, body), pause and record, in order."""
    LOG.clear()
    FULL.clear()
    stops = []
    rng = random.Random(20261223)
    plan = [(synthetic(P, 30, "hits"), P, None), (synthetic(R, 30, "nohits"), R, None)]
    for _ in range(8):
        records = synthetic(P, 12, "hits")
        for r in records:
            COST[r.update_version] = rng.choice(("hits", "hits", "nohits", "badtoken"))
        plan.append((records, P, None))
    targeted = synthetic(R, 12, "hits")
    plan.append((targeted, R, {r.update_version for r in targeted}))
    for records, pid, target in plan:
        with Harness(module, records, tmp=tmp) as h:
            collector, _results = h.collect(pid, _Ctx(target_versions=target))
        event = collector.last_coverage
        stops.append((event["stop_reason"], event["adobe_requests_total"], event["records_attempted"],
                      event.get("probe_records")))
    os.environ["AUXSAYS_ACROBAT_RETIRED_METHODS"] = "1"
    try:
        with Harness(module, synthetic(P, 30, "hits"), tmp=tmp) as h:
            collector, _results = h.collect(P)
        stops.append((collector.last_coverage["stop_reason"], collector.last_coverage["adobe_requests_total"],
                      collector.last_coverage["records_attempted"], collector.last_coverage.get("probe_records")))
    finally:
        os.environ.pop("AUXSAYS_ACROBAT_RETIRED_METHODS", None)
    return {"log": list(LOG), "full": list(FULL), "stops": stops}


def part_t(tmp: Path) -> None:
    print("\n-- T. the zero-request probe adds no request --")
    stripped, hooks = _strip_probe(source_of("patch_collectors/adobe_acrobat_community.py"))
    control = _load_variant("patch_collectors._ceiling_noprobe", stripped)
    on, off = _probe_walks(ac, tmp), _probe_walks(control, tmp)
    check(f"T1 with its {hooks} probe lines stripped the collector sends the same requests (count, host, URL, body, "
          f"order: {len(on['full'])}) with the same pauses, under the ceiling, for 5-, 4- and 1-request records, the "
          "retired methods, Pro then Reader, rotation and targeted",
          hooks == 10 and on["log"] == off["log"] and on["full"] == off["full"] and len(on["full"]) > 0
          and all(sent <= CEILING for _r, sent, _n, _p in on["stops"]),
          f"{len(on['full'])} vs {len(off['full'])}")
    check("T2 ...and every walk stops for the same reason after the same records and Adobe requests, while only the "
          "probed collector states the probe (one probe per record attempted)",
          [s[:3] for s in on["stops"]] == [s[:3] for s in off["stops"]]
          and all(p == n for _r, _s, n, p in on["stops"]) and all(p is None for *_x, p in off["stops"]),
          f"{on['stops'][:3]} {off['stops'][:3]}")


# ============================================================================ M. mutants
def part_m(tmp: Path) -> None:
    print("\n-- M. mutants each fail their check --")
    col = "patch_collectors/adobe_acrobat_community.py"
    n = 0

    def variant(old, new):
        nonlocal n
        n += 1
        return _variant(col, "patch_collectors", old, new, n)

    def applies(label, module) -> bool:
        if module is None:
            check(f"{label}: the mutant applies", False, "mutation site not found exactly once")
            return False
        return True

    m = variant("if ceiling is not None and sent + rot.MAX_REQUESTS_PER_RECORD > ceiling:", "if False:")
    if applies("M1 no ceiling stop", m):
        o = part_q(tmp, m)
        check("M1 no ceiling stop: caught by Q2 (5-request records run to the cap and pass 40)",
              o["five"] != (8, 40), str(o["five"]))
    m = variant("if ceiling is not None and sent + rot.MAX_REQUESTS_PER_RECORD > ceiling:",
                "if ceiling is not None and sent >= ceiling:")
    if applies("M2 stop only once the ceiling is reached", m):
        o = part_q(tmp, m)
        check("M2 stop only once the ceiling is reached: caught by Q4 (a 10th record starts and is cut short)",
              o["four"][:2] != (9, 36) or o["four"][2] != {"no_results"}, str(o["four"]))
    m = variant("    _refuse_past_ceiling(url)\n    try:\n        budget.note_request()",
                "    try:\n        budget.note_request()")
    if applies("M3 no backstop", m):
        o = part_q(tmp, m)
        check("M3 no backstop: caught by Q6 (the retired search sends past 40)", o["retired"] > CEILING, str(o["retired"]))
    m = variant("cap=rot.order_cap(cap, ceiling))", "cap=cap)")
    if applies("M4 the order planned for the cap, not the walk", m):
        o = part_q(tmp, m)
        check("M4 the order planned for 10 slots: caught by Q9 (stale failures take the fill's slots)",
              o["fill"] != (3, 8), str(o["fill"]))
    m = variant("self._paused_seconds += _pause_between_records(pause, budget)", "self._paused_seconds += 0.0")
    if applies("M5 no pause", m):
        o = part_p(tmp, m)
        check("M5 no pause: caught by P1", o["shape"] != ["record", "sleep"] * 7 + ["record"], str(o["shape"]))
    m = variant("            results.append(result)\n",
                "            results.append(result)\n            _pause_between_records(rot.MIN_RECORD_PAUSE_SECONDS, budget)\n")
    if applies("M6 a pause after every record", m):
        o = part_p(tmp, m)
        check("M6 a pause after every record, the last included: caught by P1/P2", o["shape"][-1:] != ["record"],
              str(o["shape"]))
    m = variant("                _PAUSE_DUE = _adobe_requests_sent() > sent", "                _PAUSE_DUE = True")
    if applies("M7 a pause after a record that never reached Adobe", m):
        o = part_p(tmp, m)
        check("M7 a pause after a record that never reached Adobe: caught by P5", o["quiet"] != 0, str(o["quiet"]))
    m = variant("if budget is not None and budget.remaining_collector_finalize() <= pause:", "if False:")
    if applies("M8 a pause the budget cannot hold", m):
        o = part_p(tmp, m)
        check("M8 a pause the budget cannot hold: caught by P6", o["low"] != (1, 0), str(o["low"]))
    m = variant("        time.sleep(wait)\n", "        __import__('time').sleep(wait)\n")
    if applies("M9 the pause bypasses the module's time", m):
        o = part_l(tmp, m)
        check("M9 the pause bypasses the module's served time: caught by L1 (a replay really sleeps)",
              o["replay"][1] != [], str(o["replay"]))
    lbx = _variant("lib/lockbox_capture.py", "lib", '        if self._clock.mode == "record":\n            time.sleep(seconds)',
                   "        time.sleep(seconds)", 99)
    if applies("M10 a replay that sleeps", lbx):
        o = part_l(tmp, ac, lbx)
        check("M10 the lock-box clock sleeps in a replay too: caught by L1", o["replay"][1] != [], str(o["replay"]))
    m = variant('"adobe_requests_total": _adobe_requests_sent(),', '"adobe_requests_total": sum(_REQUEST_COUNTS.values()),')
    if applies("M11 adobe_requests_total counts every host", m):
        o = part_q(tmp, m)
        check("M11 adobe_requests_total counts every host: caught by Q10", o["other"] != (8, 40, 48), str(o["other"]))
    m = variant("    return sum(n for host, n in _REQUEST_COUNTS.items() if _is_adobe_host(host))",
                "    return sum(_REQUEST_COUNTS.values())")
    if applies("M12 the ceiling counts every host", m):
        o = part_q(tmp, m)
        check("M12 the ceiling counts every host: caught by Q10 (6 records, not 8)", o["other"][0] != 8, str(o["other"]))
    m = variant("            _set_active_budget(None)\n            _REQUEST_CEILING = None\n",
                "            _set_active_budget(None)\n")
    if applies("M13 the ceiling is not cleared after collect", m):
        o = part_q(tmp, m)
        check("M13 the ceiling is not cleared after collect: caught by Q12", o["reset"] != (True, True), str(o["reset"]))
    rot_m = _variant("lib/acrobat_rotation.py", "lib", "    return max(value, MAX_REQUESTS_PER_RECORD)",
                     "    return value", 98)
    if applies("M14 a ceiling below one record's cost", rot_m):
        lowered = [rot_m.max_adobe_requests_per_run({rot_m.MAX_ADOBE_REQUESTS_ENV: v}) for v in ("1", "4")]
        saved = rot.max_adobe_requests_per_run
        rot.max_adobe_requests_per_run = rot_m.max_adobe_requests_per_run
        try:
            _event, low = low_ceiling_walk(tmp)
        finally:
            rot.max_adobe_requests_per_run = saved
        check("M14 a ceiling of 4 kept below one record's cost: caught by Q1 and Q11 (the walk visits no record)",
              lowered != [5, 5] and low == (0, 0), f"{lowered} {low}")


def run() -> int:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="acr-ceiling-") as td:
        tmp = Path(td)
        part_q(tmp)
        part_p(tmp)
        part_l(tmp)
        part_t(tmp)
        part_m(tmp)
    print(f"\n({time.monotonic() - started:.1f} s)")
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for label in _ERRORS:
            print(f"  - {label}")
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:  # noqa: BLE001 -- a crash is a failure, never a pass
        traceback.print_exc()
        print("CRASHED: no Results line")
        sys.exit(2)
