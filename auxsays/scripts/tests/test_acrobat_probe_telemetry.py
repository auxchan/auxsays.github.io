#!/usr/bin/env python3
"""The Acrobat zero-request probe: what a search returned and how much of it was already read, at no cost.

On the `acrobat_coverage` line each edition-run now states, from responses the collector already received:
each query's Algolia `nbHits`, the distinct topic ids per record, the ids fetched, how many fetched ids were
already read for that (product_id, version) -- a stored evidence row, counted or not, or a rejection-ledger
entry -- how many ids in the hits received are unseen, and how many fetched ids never reached a gate
(dropped as pre-release, or no usable topic). It sends nothing and changes nothing else.

  U  the pure helpers (lib/acrobat_probe): topic id from an inSided URL (never a /t5 or foreign URL);
     ids grouped by identity; one record's numbers; run fields are only the shapes the log keeps; a file
     is parsed once per state and again after it changes; a version probed twice keeps both entries.
  T  the collector, Pro and Reader: the logged line carries the probe with the exact numbers the stub's
     hits and the two seen stores imply; another product's or version's rows and /t5 URLs are not "seen";
     a response with no nbHits and a failed query are stated as such; a broken store sets `probe_error`
     and the run's results are unchanged; a fetched topic dropped as pre-release or with no usable topic
     is stated as such and is "known" (pre-release) or not, never "evaluated".
  Q  the probe adds no request: the collector with every `# probe-telemetry` line stripped sends the same
     requests (count, URL, body, order), pauses the same and returns the same results, Pro then Reader,
     rotation and targeted, dry and write.
  D  DELIVERED_RUNS_PER_DAY: its only non-test reader is the coverage line (source scan), and setting it
     to anything changes no request, order or result, only the stated days; at the delivered cadence a
     223-record edition at the 40-request ceiling no longer warns.
  M  mutants of the probe each fail their check.
  G  the checkout's _data is byte-identical after the suite.

Offline: synthetic records, a stub transport, temporary files only, no sleep. Sockets are refused.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_probe_telemetry.py
"""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import socket
import sys
import tempfile
import time
import traceback
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _refuse(*args, **kwargs):
    raise OSError("network refused by the test")


socket.socket.connect = _refuse  # type: ignore[assignment]
socket.create_connection = _refuse  # type: ignore[assignment]
socket.getaddrinfo = _refuse  # type: ignore[assignment]

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from lib import acrobat_probe as ap  # noqa: E402
from lib import acrobat_rotation as rot  # noqa: E402
from lib import rejection_ledger  # noqa: E402
from lib.production_sources import iter_production_sources, source_of  # noqa: E402
from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors import base  # noqa: E402
from patch_collectors import runtime_budget as rb  # noqa: E402
from patch_collectors.base import PatchRecord  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
P, R = ac.PRO_ID, ac.READER_ID
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
CAPTURED = "2026-12-23T12:00:00Z"
MARK = "# probe-telemetry"
HOOKS = 10
PROBE_KEYS = ("probe_records", "probe_nbhits_by_query", "seen_ids_in_fetched", "unseen_ids_available",
              "probe_unique_ids", "probe_fetched_ids", "seen_ids_in_fetched_total", "unseen_ids_available_total")


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}  {detail}")


# ============================================================================ variants
def strip_probe(source: str) -> tuple[str, int]:
    """The collector with every probe line replaced by `pass` at the same indent."""
    out, n = [], 0
    for line in source.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if body.rstrip().endswith(MARK):
            indent = body[: len(body) - len(body.lstrip())]
            out.append(f"{indent}pass\n")
            n += 1
        else:
            out.append(line)
    return "".join(out), n


def load_variant(name: str, source: str):
    tmp = Path(tempfile.mkdtemp(prefix="probe-variant-"))
    path = tmp / (name.rsplit(".", 1)[-1] + ".py")
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_N = [0]


def mutant(rel: str, package: str, old: str, new: str):
    """A copy of a production module with `old` replaced once, or None when `old` is not there exactly once."""
    source = source_of(rel)
    if source.count(old) != 1:
        return None
    _N[0] += 1
    return load_variant(f"{package}._probe_mutant_{_N[0]}", source.replace(old, new))


# ============================================================================ fixtures
PRO_VERSIONS = ["26.001.21300", "26.001.21400", "26.001.21500"]
READER_VERSIONS = ["26.001.21301", "26.001.21401"]
NBHITS = {P: (25, 9, 8), R: (40, 3, None)}  # None: the response states no nbHits


def rec(pid: str, version: str, day: datetime) -> PatchRecord:
    name = f"{day:%Y-%m-%d}-{pid}-{version.replace('.', '-')}.md"
    return PatchRecord(pid, version, Path(name), day.strftime("%Y-%m-%dT00:00:00Z"), "current", pid)


def corpus() -> list[PatchRecord]:
    start = datetime(2026, 1, 5, tzinfo=timezone.utc)
    return ([rec(P, v, start + timedelta(days=30 * i)) for i, v in enumerate(PRO_VERSIONS)]
            + [rec(R, v, start + timedelta(days=30 * i)) for i, v in enumerate(READER_VERSIONS)])


def base_id(version: str) -> int:
    return int(version.rsplit(".", 1)[-1]) * 1000


def query_ids(version: str, q: int) -> list[int]:
    """Query q (1..3) returns 8 hits: b+1..8, b+9..16, b+17..24 -> 24 distinct ids, 20 fetched."""
    b = base_id(version)
    return [b + 8 * (q - 1) + i for i in range(1, 9)]


def url_for(tid: int, slug: str = "acrobat-crash") -> str:
    return f"https://community.adobe.com/questions-9/{slug}-{tid}"


class _Resp:
    def __init__(self, payload, status: int = 200) -> None:
        self.status, self.headers = status, {"Content-Type": "application/json"}
        self.body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


class Transport:
    """Logs every request (URL and body, in order) and answers like the inSided/Algolia endpoints."""

    def __init__(self, *, fail_query: tuple[str, int] | None = None, topics: bool = False,
                 prerelease: frozenset[int] = frozenset(), missing: frozenset[int] = frozenset(),
                 unusable: frozenset[int] = frozenset()) -> None:
        self.log: list[tuple[str, str]] = []
        self.fail_query, self.topics = fail_query, topics
        # getTopics: ids whose opening post predates every release, ids it does not answer for, ids it
        # answers with no URL.
        self.prerelease, self.missing, self.unusable = prerelease, missing, unusable

    def __call__(self, url, *, budget, endpoint_family="", headers=None, data=None, method=None, max_bytes=0):
        self.log.append((url, data.decode() if isinstance(data, bytes) else str(data)))
        if "searchToken" in url:
            return _Resp({"client_id": "APP", "token": "T", "availableIndexes": ["idx"]})
        if "algolia.net" in url:
            query = urllib.parse.parse_qs(json.loads(data.decode())["params"])["query"][0]
            q = 1 if "Acrobat" in query else (3 if query.startswith('"20') else 2)
            version = next(v for v in PRO_VERSIONS + READER_VERSIONS
                           if v in query or v.split(".", 1)[1] in query)
            pid = P if version in PRO_VERSIONS else R
            if self.fail_query == (version, q):
                return _Resp(b"<html>not json</html>")
            payload = {"hits": [{"id": i, "_highlightResult": {"first_post": {"matchLevel": "full"}}}
                                for i in query_ids(version, q)]}
            n = NBHITS[pid][q - 1]
            if n is not None:
                payload["nbHits"] = n
            return _Resp(payload)
        if "getTopics" in url:
            if not self.topics:
                return _Resp([])
            ids = [int(v) for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query) if k == "topicIds[]"]
            out = []
            for i in ids:
                if i in self.missing:
                    continue
                version = next(v for v in PRO_VERSIONS + READER_VERSIONS if base_id(v) < i <= base_id(v) + 24)
                edition = "Acrobat Pro" if version in PRO_VERSIONS else "Acrobat Reader"
                when = "2025-06-01T00:00:00Z" if i in self.prerelease else "2026-12-01T00:00:00Z"
                out.append({"id": i, "url": "" if i in self.unusable else url_for(i), "title": f"{edition} crash",
                            "firstPost": {"content": f"<p>Adobe {edition} {version} crashes on launch after the "
                                                     "update.</p>", "creationDate": when}})
            return _Resp(out)
        raise AssertionError(f"unexpected url {url}")


def evidence_fixture() -> list[dict]:
    v0, v1 = PRO_VERSIONS[0], PRO_VERSIONS[1]
    b0, b1 = base_id(v0), base_id(v1)
    rb0 = base_id(READER_VERSIONS[0])

    def row(pid, version, url, counted):
        return {"id": f"{pid}-{version}-{url[-12:]}", "product_id": pid, "update_version": version,
                "source_type": "adobe_community_bug_report", "source_name": "Adobe Community", "source_url": url,
                "counted": counted, "captured_at": "2026-12-01T00:00:00Z"}
    return [
        row(P, v0, url_for(b0 + 1), True),        # fetched, counted
        row(P, v0, url_for(b0 + 2), False),       # fetched, not counted: still read
        row(P, v0, url_for(b0 + 21), True),       # in the hits, past the fetch cut
        row(R, v0, url_for(b0 + 3), True),        # another product: not seen for Pro
        row(P, v1, url_for(b0 + 4), True),        # another version: not seen for v0
        row(P, v0, f"https://community.adobe.com/t5/acrobat-discussions/x/td-p/{b0 + 5}", True),  # retired /t5 URL
        row(P, v0, f"https://example.com/questions-9/x-{b0 + 7}", True),  # another host
        row(P, v1, url_for(b1 + 10) + "/", True),  # trailing slash still parses
        row(R, READER_VERSIONS[0], url_for(rb0 + 2), False),
    ]


def ledger_fixture() -> list[dict]:
    v0, v1 = PRO_VERSIONS[0], PRO_VERSIONS[1]
    b0, b1 = base_id(v0), base_id(v1)
    rb0 = base_id(READER_VERSIONS[0])

    def row(pid, version, tid):
        return {"product_id": pid, "update_version": version, "target_build": "",
                "method_id": rot.PRIMARY_METHOD, "source_type": "adobe_community_bug_report",
                "source_url": url_for(tid), "reason": "wrong_product", "run_id": "1-1",
                "first_seen": "2026-12-01", "last_seen": "2026-12-01"}
    return [row(P, v0, b0 + 2), row(P, v0, b0 + 6), row(P, v0, b0 + 22), row(P, v1, b1 + 11),
            row(R, READER_VERSIONS[0], rb0 + 2), row(R, READER_VERSIONS[0], rb0 + 3)]


def write_fixtures(tmp: Path, tag: str, *, evidence: list[dict] | None = None,
                   ledger: list[dict] | None = None, ledger_text: str | None = None) -> tuple[Path, Path]:
    ev = tmp / f"evidence-{tag}.yml"
    base.write_evidence_file(evidence_fixture() if evidence is None else evidence, ev)
    lg = tmp / f"ledger-{tag}.yml"
    if ledger_text is not None:
        lg.write_text(ledger_text, encoding="utf-8")
    else:
        lg.write_text(rejection_ledger.dump(ledger_fixture() if ledger is None else ledger), encoding="utf-8")
    return ev, lg


def expected(pid: str, version: str) -> dict:
    """The probe numbers implied by the stub's hits and the fixtures, computed independently."""
    found = [t for q in (1, 2, 3) for t in query_ids(version, q)]
    fetched = found[:ac.MAX_TOPICS_PER_RECORD]
    ev = {base.normalize_evidence_row(r)["source_url"] for r in evidence_fixture()
          if r["product_id"] == pid and r["update_version"] == version}
    lg = {r["source_url"] for r in ledger_fixture() if r["product_id"] == pid and r["update_version"] == version}
    ev_ids = {int(u.rstrip("/").rsplit("-", 1)[1]) for u in ev
              if u.startswith("https://community.adobe.com/questions-")}
    lg_ids = {int(u.rsplit("-", 1)[1]) for u in lg}
    seen = ev_ids | lg_ids
    # The T1 stub's getTopics answers nothing: every fetched id reached no gate.
    return {"unique_ids": len(found), "fetched_ids": len(fetched),
            "fetched_ids_without_topic": len(fetched), "known_ids_in_fetched": sum(t in seen for t in fetched),
            "seen_ids_in_fetched": sum(t in seen for t in fetched),
            "seen_ids_in_fetched_evidence": sum(t in ev_ids for t in fetched),
            "seen_ids_in_fetched_ledger_only": sum(t in lg_ids and t not in ev_ids for t in fetched),
            "unseen_ids_available": sum(t not in seen for t in found),
            "unseen_ids_fetched": sum(t not in seen for t in fetched)}


class _Budget:
    """A budget that never runs out: requests go through the bounded transport, never urllib."""

    def note_request(self):
        pass

    def start_method(self, _method):
        pass

    def collector_finalize_expired(self):
        return False

    def remaining_collector_finalize(self):
        return 10.0 ** 9


class _Ctx:
    def __init__(self, write: bool = False, target_versions=None) -> None:
        self.write, self.since, self.max_pages = write, None, 1
        self.target_versions, self.budget = target_versions, _Budget()


class _NoSleep:
    def __init__(self, log: list) -> None:
        self.log = log

    def sleep(self, seconds):
        self.log.append(("sleep", seconds))

    def __getattr__(self, name):
        return getattr(time, name)


class Harness:
    """Swap the collector's corpus, stores, clocks, transport and `time` for one block; restore on exit."""

    def __init__(self, module, tmp: Path, evidence: Path, ledger: Path, transport: Transport, *,
                 records: list[PatchRecord] | None = None, stored=()) -> None:
        self.module, self.tmp, self.evidence, self.ledger, self.transport = module, tmp, evidence, ledger, transport
        self.records = corpus() if records is None else records
        self.stored = list(stored)
        self.saved: list[tuple[object, str, object]] = []
        self.sleeps: list = transport.log  # pauses interleave with requests in one log

    def _set(self, owner, name, value):
        self.saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)

    def __enter__(self):
        m, records = self.module, self.records
        self._set(m, "generated_records", lambda pid, tv=None, include_archived=False:
                  [r for r in records if r.product_id == pid and (not tv or r.update_version in tv)])
        self._set(m, "load_method_health", lambda path=None: list(self.stored))
        self._set(m, "_now", lambda: NOW)
        self._set(m, "utc_now", lambda: CAPTURED)
        self._set(m, "EVIDENCE_PATH", self.evidence)
        self._set(m, "TIER2_PATH", self.tmp / f"t2-{id(self)}.yml")
        self._set(m, "TIER3_PATH", self.tmp / f"t3-{id(self)}.yml")
        self._set(m, "time", _NoSleep(self.transport.log))
        self._set(m, "apply_consensus_writeback", lambda pid, version: False)
        # Write mode appends to the fixture, never to the checkout's evidence file.
        self._set(m, "append_evidence_rows", lambda rows, path=None, **kw: base.append_evidence_rows(
            rows, self.evidence, **kw))
        self._set(rejection_ledger, "LEDGER_PATH", self.ledger)
        self._set(rb, "bounded_request", self.transport)
        m._PAUSE_DUE = False
        return self

    def __exit__(self, *exc):
        for owner, name, value in reversed(self.saved):
            setattr(owner, name, value)
        return False

    def collect(self, pid: str, ctx: _Ctx | None = None):
        collector = self.module.AdobeAcrobatCollector(pid)
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            results = collector.collect(ctx or _Ctx())
        lines = [json.loads(line.split("[auxsays:runtime] ", 1)[1]) for line in log.getvalue().splitlines()
                 if '"event": "acrobat_coverage"' in line]
        return collector, results, lines


# ============================================================================ U. pure helpers
def part_u(tmp: Path) -> None:
    print("\n-- U. lib/acrobat_probe --")
    cases = {
        "https://community.adobe.com/questions-9/e-sign-acrobat-pro-crashes-1561796": 1561796,
        "https://community.adobe.com/questions-12/x-1507132/": 1507132,
        "https://COMMUNITY.adobe.com/bug-reports-3/y-1500001?utm=1#a": 1500001,
        "https://community.adobe.com/t5/acrobat-discussions/x/td-p/15012345": None,
        "https://community.adobe.com/t5/acrobat-discussions/acrobat-crash-13012345": None,
        "https://example.com/questions-9/x-1561796": None,
        "https://community.adobe.com/questions-9/no-trailing-id": None,
        "": None, None: None, "not a url": None, "http://[::1": None,
    }
    got = {k: ap.topic_id_from_url(k) for k in cases}
    check("U1 a topic id is the trailing number of an inSided topic URL on community.adobe.com, and nothing "
          "else (a /t5 page, another host, no id, junk)", got == cases, str({k: v for k, v in got.items()
                                                                              if v != cases[k]}))
    rows = evidence_fixture()
    idx = ap.ids_by_identity(rows, [P])
    v0, v1 = PRO_VERSIONS[0], PRO_VERSIONS[1]
    b0, b1 = base_id(v0), base_id(v1)
    check("U2 ids are grouped by (product_id, version), counted or not, for the named products only",
          idx == {(P, v0): frozenset({b0 + 1, b0 + 2, b0 + 21}), (P, v1): frozenset({b0 + 4, b1 + 10})}, str(idx))
    one = ap.record_probe(v0, [25, None, 8], list(range(1, 11)) + [3], list(range(1, 7)), {1, 2}, {2, 3, 9},
                          evaluated=[1, 2, 3, 4], prerelease=[5])
    check("U3 one record: fetched 1-6 with evidence {1,2} and ledger {2,3,9} -> seen 3 (evidence 2, ledger only 1), "
          "unseen 6 of the 10 distinct ids received, 3 of the fetched; 1-4 evaluated, 5 pre-release, 6 no topic "
          "-> 1 unseen evaluated, 4 known",
          one == {"version": v0, "nbhits": [25, None, 8], "unique_ids": 10, "fetched_ids": 6,
                  "seen_ids_in_fetched": 3, "seen_ids_in_fetched_evidence": 2, "seen_ids_in_fetched_ledger_only": 1,
                  "unseen_ids_available": 6, "unseen_ids_fetched": 3, "fetched_ids_dropped_prerelease": 1,
                  "fetched_ids_without_topic": 1, "unseen_ids_fetched_evaluated": 1, "known_ids_in_fetched": 4},
          str(one))
    two = ap.record_probe(v1, [3, 2, 1], [7], [7], set(), set())
    fields = ap.run_fields([one, two], 8)
    shapes_ok = all(isinstance(v, (str, int, float, bool)) or v is None
                    or (isinstance(v, dict) and all(isinstance(k, str) and type(n) is int for k, n in v.items()))
                    for v in fields.values())
    sink = io.StringIO()
    with contextlib.redirect_stderr(sink):
        rb.emit("acrobat_coverage", **fields)
    logged = json.loads(sink.getvalue().split("[auxsays:runtime] ", 1)[1])
    logged.pop("event")
    check("U4 run fields: per-query nbHits keyed version#query, the median over stated queries, records with a "
          "query past the page, per-record maps and totals -- and every one survives the log unchanged",
          shapes_ok and logged == fields and fields["probe_nbhits_by_query"] == {
              f"{v0}#1": 25, f"{v0}#3": 8, f"{v1}#1": 3, f"{v1}#2": 2, f"{v1}#3": 1}
          and fields["probe_queries_without_nbhits"] == 1 and fields["probe_nbhits_median"] == 3
          and fields["probe_records_nbhits_over_hits_per_page"] == 1 and fields["probe_records"] == 2
          and fields["seen_ids_in_fetched"] == {v0: 3, v1: 0} and fields["unseen_ids_available"] == {v0: 6, v1: 1}
          and fields["seen_ids_in_fetched_total"] == 3 and fields["unseen_ids_fetched_total"] == 4
          and fields["probe_fetched_ids_total"] == 7 and fields["probe_unique_ids_total"] == 11
          and fields["seen_ids_in_fetched_ledger_only_total"] == 1
          and fields["fetched_ids_dropped_prerelease"] == {v0: 1, v1: 0}
          and fields["fetched_ids_without_topic"] == {v0: 1, v1: 1} and fields["known_ids_in_fetched"] == {v0: 4, v1: 0}
          and fields["fetched_ids_dropped_prerelease_total"] == 1 and fields["fetched_ids_without_topic_total"] == 2
          and fields["unseen_ids_fetched_evaluated_total"] == 1 and fields["known_ids_in_fetched_total"] == 4,
          json.dumps(fields)[:600])
    twice = ap.run_fields([one, ap.record_probe(v0, [9, 9, 9], [1, 2], [1, 2], set(), set())], 8)
    check("U6 a version probed twice in one edition-run keeps both entries (the second as <version>~2)",
          twice["probe_fetched_ids"] == {v0: 6, f"{v0}~2": 2}
          and twice["probe_nbhits_by_query"].get(f"{v0}~2#1") == 9 and twice["probe_nbhits_by_query"].get(f"{v0}#1") == 25
          and twice["probe_records"] == 2 and twice["probe_fetched_ids_total"] == 8, json.dumps(twice)[:400])
    calls = []

    def loader(path):
        calls.append(path)
        return base.load_evidence(path)
    path = tmp / "u5-evidence.yml"
    base.write_evidence_file(rows, path)
    first = ap.ids_from_file(path, ac.ACROBAT_PRODUCT_IDS, loader)
    again = ap.ids_from_file(path, ac.ACROBAT_PRODUCT_IDS, loader)
    base.write_evidence_file(rows[:1], path)
    after = ap.ids_from_file(path, ac.ACROBAT_PRODUCT_IDS, loader)
    missing = ap.ids_from_file(tmp / "u5-absent.yml", ac.ACROBAT_PRODUCT_IDS, loader)
    check("U5 a store is parsed once per file state, again after it is rewritten; a missing file has no rows",
          len(calls) == 2 and first == again and first != after and after == {(P, v0): frozenset({b0 + 1})}
          and missing == {}, f"{len(calls)} {after}")


# ============================================================================ T. the collector
def part_t(tmp: Path) -> None:
    print("\n-- T. the logged coverage line, Pro and Reader --")
    ev, lg = write_fixtures(tmp, "t")
    events = {}
    for pid in (P, R):
        with Harness(ac, tmp, ev, lg, Transport()) as h:
            collector, results, lines = h.collect(pid)
        events[pid] = (collector, results, lines)
    for pid, versions in ((P, PRO_VERSIONS), (R, READER_VERSIONS)):
        collector, results, lines = events[pid]
        line = lines[0] if len(lines) == 1 else {}
        want = {v: expected(pid, v) for v in versions}
        stated = [n for n in NBHITS[pid] if n is not None]
        ok = (line.get("probe_records") == len(versions) == len(results)
              and all(line.get(k) == {v: want[v][k] for v in versions}
                      for k in ("seen_ids_in_fetched", "unseen_ids_available", "unseen_ids_fetched",
                                "fetched_ids_without_topic", "known_ids_in_fetched"))
              and line.get("fetched_ids_dropped_prerelease") == {v: 0 for v in versions}
              and line.get("unseen_ids_fetched_evaluated_total") == 0
              and line.get("probe_unique_ids") == {v: 24 for v in versions}
              and line.get("probe_fetched_ids") == {v: 20 for v in versions}
              and line.get("probe_nbhits_by_query") == {f"{v}#{q}": n for v in versions
                                                        for q, n in enumerate(NBHITS[pid], start=1) if n is not None}
              and line.get("probe_queries_without_nbhits") == len(versions) * (3 - len(stated))
              and line.get("probe_records_nbhits_over_hits_per_page") == len(versions)
              and line.get("seen_ids_in_fetched_total") == sum(w["seen_ids_in_fetched"] for w in want.values())
              and line.get("seen_ids_in_fetched_evidence_total")
              == sum(w["seen_ids_in_fetched_evidence"] for w in want.values())
              and line.get("seen_ids_in_fetched_ledger_only_total")
              == sum(w["seen_ids_in_fetched_ledger_only"] for w in want.values())
              and "probe_error" not in line and line == json.loads(json.dumps(line)))
        label = "Pro" if pid == P else "Reader"
        check(f"T1 {label}: the logged acrobat_coverage line carries the probe with the numbers the hits and the two "
              f"stores imply (per record, per query, totals)", ok, json.dumps({k: line.get(k) for k in PROBE_KEYS})[:700])
    line = events[P][2][0] if events[P][2] else {}
    v0, v1, v2 = PRO_VERSIONS
    check("T2 Pro v0: fetched ids seen = evidence (counted and not) + ledger-only, and nothing from another "
          "product, another version, a /t5 page or another host (3 seen; 19 of 24 unseen)",
          line.get("seen_ids_in_fetched", {}).get(v0) == 3 and line.get("unseen_ids_available", {}).get(v0) == 19
          and line.get("seen_ids_in_fetched", {}).get(v2) == 0 and line.get("unseen_ids_available", {}).get(v2) == 24
          and line.get("seen_ids_in_fetched", {}).get(v1) == 2, str(line.get("seen_ids_in_fetched")))
    rline = events[R][2][0] if events[R][2] else {}
    check("T3 Reader: a response that states no nbHits is counted as such (one per record), never as 0, and the "
          "median is over the stated ones only", rline.get("probe_queries_without_nbhits") == len(READER_VERSIONS)
          and rline.get("probe_nbhits_median") == 21.5, str({k: rline.get(k) for k in
                                                              ("probe_queries_without_nbhits", "probe_nbhits_median")}))
    # A failed query (not JSON): None for that query, the others still stated, the record still probed.
    with Harness(ac, tmp, ev, lg, Transport(fail_query=(PRO_VERSIONS[2], 2))) as h:
        _c, results_f, lines_f = h.collect(P)
    lf = lines_f[0] if lines_f else {}
    check("T4 a failed Algolia query is a missing nbHits, not a number; the record is still probed",
          lf.get("probe_records") == 3 and f"{PRO_VERSIONS[2]}#2" not in lf.get("probe_nbhits_by_query", {})
          and lf.get("probe_nbhits_by_query", {}).get(f"{PRO_VERSIONS[2]}#1") == 25
          and lf.get("probe_queries_without_nbhits") == 1 and lf.get("probe_unique_ids", {}).get(PRO_VERSIONS[2]) == 16,
          str(lf.get("probe_nbhits_by_query")))
    # A broken store: the probe says so; the run's results do not change.
    ev_bad, lg_bad = write_fixtures(tmp, "bad", ledger_text="rejections: [unclosed\n")
    with Harness(ac, tmp, ev_bad, lg_bad, Transport()) as h:
        _c, results_b, lines_b = h.collect(P)
    lb = lines_b[0] if lines_b else {}
    check("T5 an unreadable rejection ledger sets probe_error and leaves the results unchanged (telemetry never "
          "fails the collection)", bool(lb.get("probe_error")) and _no_wallclock(results_b) == _no_wallclock(events[P][1])
          and lb.get("records_attempted") == 3, str({k: lb.get(k) for k in ("probe_error", "records_attempted")}))
    # Write mode: the seen sets are read before the record's own rows are written.
    ev_w, lg_w = write_fixtures(tmp, "w")
    with Harness(ac, tmp, ev_w, lg_w, Transport(topics=True)) as h:
        _c, results_w, lines_w = h.collect(P, _Ctx(write=True))
    lw = lines_w[0] if lines_w else {}
    added = sum(int(r.get("evidence_rows_added") or 0) for r in results_w)
    check("T6 write mode: records that add evidence rows still report the seen counts from before their own rows "
          "(the same numbers as the dry run)", added > 0
          and lw.get("seen_ids_in_fetched") == line.get("seen_ids_in_fetched")
          and lw.get("unseen_ids_available") == line.get("unseen_ids_available"),
          f"added={added} {lw.get('seen_ids_in_fetched')} {line.get('seen_ids_in_fetched')}")
    t7 = _t7(tmp, ac)
    check("T7 fetched ids dropped before any gate are stated, never read as new: Pro v0 fetches 20 -- 2 pre-release "
          "(known), 1 not answered + 1 with no URL (no topic), 16 evaluated, of them 13 unseen; 5 known; the other "
          "records are all evaluated", t7 == T7_WANT, json.dumps(t7))


T7_WANT = {"fetched_ids_dropped_prerelease": {PRO_VERSIONS[0]: 2, PRO_VERSIONS[1]: 0, PRO_VERSIONS[2]: 0},
           "fetched_ids_without_topic": {PRO_VERSIONS[0]: 2, PRO_VERSIONS[1]: 0, PRO_VERSIONS[2]: 0},
           "known_ids_in_fetched": {PRO_VERSIONS[0]: 5, PRO_VERSIONS[1]: 2, PRO_VERSIONS[2]: 0},
           "unseen_ids_fetched": {PRO_VERSIONS[0]: 17, PRO_VERSIONS[1]: 18, PRO_VERSIONS[2]: 20},
           "unseen_ids_fetched_evaluated_total": 13 + 18 + 20, "known_ids_in_fetched_total": 7,
           "fetched_ids_dropped_prerelease_total": 2, "fetched_ids_without_topic_total": 2}


def _t7(tmp: Path, module) -> dict:
    """Pro, dry: v0's getTopics drops b0+3 and b0+8 as pre-release, leaves out b0+9 and has no URL for b0+10."""
    b0 = base_id(PRO_VERSIONS[0])
    ev, lg = write_fixtures(tmp, f"t7-{id(module)}")
    transport = Transport(topics=True, prerelease=frozenset({b0 + 3, b0 + 8}), missing=frozenset({b0 + 9}),
                          unusable=frozenset({b0 + 10}))
    with Harness(module, tmp, ev, lg, transport) as h:
        _c, _r, lines = h.collect(P)
    line = lines[0] if lines else {}
    return {k: line.get(k) for k in T7_WANT}


# ============================================================================ Q. no request added
def _scenario(module, tmp: Path, tag: str) -> dict:
    """Pro then Reader, rotation (dry) and targeted (write): every request, pause, result and coverage line."""
    ev, lg = write_fixtures(tmp, f"q-{tag}")
    transport = Transport(topics=True)
    out: dict = {"results": [], "coverage": []}
    with Harness(module, tmp, ev, lg, transport) as h:
        for pid in (P, R):
            collector, results, _lines = h.collect(pid)
            out["results"].append(results)
            out["coverage"].append(collector.last_coverage)
        for pid, versions in ((P, PRO_VERSIONS[:2]), (R, READER_VERSIONS[:1])):
            collector, results, _lines = h.collect(pid, _Ctx(write=True, target_versions=set(versions)))
            out["results"].append(results)
            out["coverage"].append(collector.last_coverage)
    out["log"] = list(transport.log)
    out["evidence_after"] = ev.read_bytes()
    out["results"] = [_no_wallclock(results) for results in out["results"]]
    return out


def _no_wallclock(results: list) -> list:
    """The results without method_health duration_ms: wall-clock milliseconds are the one field two
    identical runs never share, so a comparison that keeps it fails whenever the clock ticks over."""
    results = copy.deepcopy(results)
    for result in results:
        for row in result.get("method_health") or ():
            row.pop("duration_ms", None)
    return results


def _without_probe(event: dict) -> dict:
    probe = set(ap.run_fields([], 8)) | {"probe_error"}
    return {k: v for k, v in event.items() if k not in probe}


def part_q(tmp: Path) -> None:
    print("\n-- Q. the probe sends nothing and changes nothing else --")
    stripped, n = strip_probe(source_of("patch_collectors/adobe_acrobat_community.py"))
    check(f"Q0 the control is the collector with exactly its {HOOKS} probe lines stripped", n == HOOKS
          and "_probe_record(record)" not in stripped.replace("def _probe_record", ""), str(n))
    control = load_variant("patch_collectors._probe_control", stripped)
    with_probe = _scenario(ac, tmp, "on")
    without = _scenario(control, tmp, "off")
    reqs_on = [e for e in with_probe["log"] if e[0] != "sleep"]
    hosts = sorted({urllib.parse.urlsplit(u).netloc for u, _d in reqs_on})
    check("Q1 the same requests in the same order with the same bodies, and the same pauses between them "
          f"({len(reqs_on)} requests to {hosts}), Pro then Reader, rotation and targeted",
          with_probe["log"] == without["log"] and len(reqs_on) == 5 * (len(PRO_VERSIONS) + len(READER_VERSIONS) + 3),
          f"{len(with_probe['log'])} vs {len(without['log'])}")
    check("Q2 the same results (but for wall-clock duration_ms) and the same evidence file written; the coverage line differs only by the probe "
          "fields, which only the probed collector states",
          with_probe["results"] == without["results"] and with_probe["evidence_after"] == without["evidence_after"]
          and [_without_probe(e) for e in with_probe["coverage"]] == without["coverage"]
          and all(e.get("probe_records") for e in with_probe["coverage"])
          and not any("probe_records" in e for e in without["coverage"]))


# ============================================================================ D. the delivered cadence
def part_d(tmp: Path) -> None:
    print("\n-- D. DELIVERED_RUNS_PER_DAY is reporting only --")
    readers = []
    scanned = iter_production_sources(
        "**/*.py", expect=["lib/acrobat_rotation.py", "patch_collectors/adobe_acrobat_community.py"])
    for source in scanned:
        for line in source.text.splitlines():
            if "DELIVERED_RUNS_PER_DAY" in line and not line.lstrip().startswith("#"):
                readers.append((source.rel.split("auxsays/scripts/", 1)[-1], line.strip()))
    workflows = [p.name for p in (_REPO / ".github" / "workflows").glob("*.y*ml")
                 if "DELIVERED_RUNS_PER_DAY" in p.read_text(encoding="utf-8")]
    check("D1 outside the tests the constant is defined once and read once, by the coverage line's stated days",
          readers == [("lib/acrobat_rotation.py", f"DELIVERED_RUNS_PER_DAY = {rot.DELIVERED_RUNS_PER_DAY}"),
                      ("patch_collectors/adobe_acrobat_community.py",
                       'days = rot.revisit_bound_days(event["revisit_bound_runs"], rot.DELIVERED_RUNS_PER_DAY)')]
          and not workflows and len(scanned) > 100, f"{readers + workflows} scanned={len(scanned)}")
    start = datetime(2020, 1, 5, tzinfo=timezone.utc)
    big = [rec(P, f"2{i // 100}.00{1 + (i // 10) % 9}.{20000 + i}", start + timedelta(days=7 * i)) for i in range(223)]
    ev, lg = write_fixtures(tmp, "d", evidence=[], ledger=[])
    runs = {}
    saved = rot.DELIVERED_RUNS_PER_DAY
    try:
        for cadence in (2.0, saved, 50.0):
            rot.DELIVERED_RUNS_PER_DAY = cadence
            transport = Transport()
            with Harness(ac, tmp, ev, lg, transport, records=big) as h:
                collector, results, _lines = h.collect(P)
            runs[cadence] = (transport.log, _no_wallclock(results), collector.last_coverage)
    finally:
        rot.DELIVERED_RUNS_PER_DAY = saved
    fields = ("revisit_bound_days_at_delivered_cadence", "warning")
    same = all(runs[c][0] == runs[saved][0] and runs[c][1] == runs[saved][1]
               and {k: v for k, v in runs[c][2].items() if k not in fields}
               == {k: v for k, v in runs[saved][2].items() if k not in fields} for c in runs)
    check("D2 any cadence gives the same requests, order, results and coverage line except the stated days and "
          "the warning", same and runs[2.0][2].get("revisit_bound_days_at_delivered_cadence")
          != runs[saved][2].get("revisit_bound_days_at_delivered_cadence"))
    event = runs[saved][2]
    check(f"D3 at the delivered cadence ({saved}/day, measured 2026-12-23) a 223-record edition at the 40-request "
          "ceiling (37 runs) states 10.3 days and does not warn; at the old 2.0 it said 18.5 and warned",
          event.get("revisit_bound_runs") == 37 and event.get("revisit_bound_days_at_delivered_cadence") == 10.3
          and "warning" not in event and runs[2.0][2].get("warning") == "revisit_bound_exceeds_freshness_window"
          and runs[2.0][2].get("revisit_bound_days_at_delivered_cadence") == 18.5,
          str({k: event.get(k) for k in ("revisit_bound_runs", "revisit_bound_days_at_delivered_cadence", "warning")}))


# ============================================================================ M. mutants
def part_m(tmp: Path) -> None:
    print("\n-- M. mutants of the probe each fail their check --")
    ev, lg = write_fixtures(tmp, "m")

    def pro_line(module) -> dict:
        with Harness(module, tmp, ev, lg, Transport()) as h:
            _c, _r, lines = h.collect(P)
        return lines[0] if lines else {}
    v0 = PRO_VERSIONS[0]
    good = pro_line(ac)
    m1 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                "return self._probe_evidence_index.get(key, frozenset()), ledger.get(key, frozenset())",
                "return self._probe_evidence_index.get(key, frozenset()), frozenset()")
    line = pro_line(m1) if m1 else good
    check("M1 the ledger left out of the seen set: caught by T2 (v0 seen 3 -> 2)", m1 is not None
          and line.get("seen_ids_in_fetched", {}).get(v0) == 2 != good["seen_ids_in_fetched"][v0])
    m2 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                "return self._probe_evidence_index.get(key, frozenset()), ledger.get(key, frozenset())",
                "return frozenset(), ledger.get(key, frozenset())")
    line = pro_line(m2) if m2 else good
    check("M2 the stored evidence left out of the seen set: caught by T2 (v0 seen 3 -> 2, v1 2 -> 1)", m2 is not None
          and line.get("seen_ids_in_fetched", {}).get(v0) == 2 and line.get("seen_ids_in_fetched", {}).get(PRO_VERSIONS[1]) == 1)
    m3 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                "    _probe_query(data)  # probe-telemetry\n", "")
    line = pro_line(m3) if m3 else good
    check("M3 nbHits not read from the responses: caught by T1 (no per-query nbHits)", m3 is not None
          and line.get("probe_nbhits_by_query") == {} and good["probe_nbhits_by_query"] != {})
    m4 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                "    _probe_ids(opening + other, topic_ids)  # probe-telemetry",
                "    _probe_ids(topic_ids, topic_ids)  # probe-telemetry")
    line = pro_line(m4) if m4 else good
    check("M4 the ids received taken as only the ids fetched: caught by T1/T2 (24 distinct -> 20; unseen 19 -> 17)",
          m4 is not None and line.get("probe_unique_ids", {}).get(v0) == 20
          and line.get("unseen_ids_available", {}).get(v0) == 17)
    m5 = mutant("lib/acrobat_probe.py", "lib", '    if path.startswith("/t5/"):\n        return None\n', "")
    if m5 is not None:
        got = m5.topic_id_from_url("https://community.adobe.com/t5/acrobat-discussions/acrobat-crash-13012345")
    check("M5 a retired /t5 page read as a topic id: caught by U1", m5 is not None and got == 13012345)
    m6 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                "            self._probe_record(record)  # probe-telemetry\n            result: dict[str, Any] = {",
                "            result: dict[str, Any] = {")
    if m6 is not None:  # the probe taken after the record's own rows are written
        src = source_of("patch_collectors/adobe_acrobat_community.py").replace(
            "            self._probe_record(record)  # probe-telemetry\n            result: dict[str, Any] = {",
            "            result: dict[str, Any] = {").replace(
            "            results.append(result)\n            # Levels 2 and 3",
            "            self._probe_record(record)  # probe-telemetry\n            results.append(result)\n"
            "            # Levels 2 and 3")
        m6 = load_variant("patch_collectors._probe_mutant_late", src) if src.count("self._probe_record(record)") == 1 else None
    ok6 = False
    if m6 is not None:
        ev_w, lg_w = write_fixtures(tmp, "m6")
        with Harness(m6, tmp, ev_w, lg_w, Transport(topics=True)) as h:
            _c, _r, lines = h.collect(P, _Ctx(write=True))
        ok6 = bool(lines) and lines[0].get("seen_ids_in_fetched") != good.get("seen_ids_in_fetched")
    check("M6 the probe read after the record's own rows are written: caught by T6 (its own new rows read as seen)",
          ok6)
    m7 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                '            _probe_topic(topic, "prerelease")  # probe-telemetry\n', "")
    t7 = _t7(tmp, m7) if m7 else T7_WANT
    check("M7 pre-release drops not recorded: caught by T7 (v0 pre-release 2 -> 0, no topic 2 -> 4, known 5 -> 3)",
          m7 is not None and t7["fetched_ids_dropped_prerelease"][PRO_VERSIONS[0]] == 0
          and t7["fetched_ids_without_topic"][PRO_VERSIONS[0]] == 4 and t7["known_ids_in_fetched"][PRO_VERSIONS[0]] == 3)
    m8 = mutant("patch_collectors/adobe_acrobat_community.py", "patch_collectors",
                '        _probe_topic(topic, "evaluated")  # probe-telemetry\n', "")
    t7 = _t7(tmp, m8) if m8 else T7_WANT
    check("M8 evaluated topics not recorded: caught by T7 (every non-pre-release fetched id reads as no topic, "
          "0 unseen evaluated)", m8 is not None and t7["unseen_ids_fetched_evaluated_total"] == 0
          and t7["fetched_ids_without_topic"][PRO_VERSIONS[1]] == 20)
    m9 = mutant("lib/acrobat_probe.py", "lib", '            version = f"{version}~{visits[version]}"\n', "            pass\n")
    twice = (m9.run_fields([m9.record_probe("1", [], [1], [1], set(), set()),
                            m9.record_probe("1", [], [2, 3], [2, 3], set(), set())], 8) if m9 else {})
    check("M9 a version probed twice overwrites its own entry: caught by U6", m9 is not None
          and twice.get("probe_fetched_ids") == {"1": 2})


def _data_state() -> dict[str, str]:
    import hashlib  # noqa: PLC0415
    data = _REPO / "auxsays" / "_data"
    return {p.relative_to(data).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(data.rglob("*")) if p.is_file()}


def run() -> int:
    started = time.monotonic()
    before = _data_state()
    with tempfile.TemporaryDirectory(prefix="acr-probe-") as td:
        tmp = Path(td)
        part_u(tmp)
        part_t(tmp)
        part_q(tmp)
        part_d(tmp)
        part_m(tmp)
    after = _data_state()
    check("G1 nothing in the checkout's _data was written (every run used temporary stores)", before == after,
          str(sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k)))[:300])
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
