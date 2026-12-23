#!/usr/bin/env python3
"""Stack Exchange: one run stops asking once the keyless quota is gone, and says so honestly.

THE DEFECT. Three PowerPoint callers share one keyless Stack Exchange quota of about 300 calls a day:
the stack_exchange_search lane, the open-web Stack Exchange provider and open-web hydration. On the
2026-12-23 09:33Z run the quota ran out part-way through; every later record still sent its calls,
each one retried twice, and the API's throttle answer (HTTP 400, error_id 502 throttle_violation)
was recorded as `http_400_error`, which then became the open-web lane's blocked_reason.

WHAT THIS SUITE PINS (offline; every socket and DNS lookup is refused, urlopen is a stub):
  Q1  an HTTP 400 throttle_violation body is rate_limited and sets the run-wide stop; the next call
      sends nothing (also when the body is gzip-compressed)
  Q2  a genuine 400 (bad_parameter) stays http_400_error and stops nothing
  Q3  a single 503 does not stop the run: the existing retry recovers
  Q4  quota_remaining 0 stops the run; the answer that said so is still used; a low quota does not
  Q5  rate_limited after the whole retry ladder stops the run; later routes and records send nothing
  Q6  the API's `backoff` is honoured before the next request, but no single wait exceeds
      _MAX_BACKOFF_WAIT: a longer backoff stops the run instead of being slept through
  Q7  reset_symptom_cache (one run's lifetime) clears the stop
  Q8  the open-web Stack Exchange provider checks the stop BEFORE counting a request, so "Sent this
      record" stays truthful; Super User hits from the answer that set the stop are kept; a stopped
      hydration is not counted as a page fetch
  Q9  a blocked lane names its rate limit even when another error came first

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_stack_exchange_quota_stop.py
"""
from __future__ import annotations

import gzip
import io
import json
import socket
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

NET = [0]


class _NoNetSocket(socket.socket):
    def connect(self, *args, **kwargs):          # noqa: D102
        NET[0] += 1
        raise OSError("network refused by test_stack_exchange_quota_stop")


def _no_dns(*args, **kwargs):
    NET[0] += 1
    raise OSError("DNS refused by test_stack_exchange_quota_stop")


def _no_urlopen(*args, **kwargs):
    NET[0] += 1
    raise OSError("urlopen refused by test_stack_exchange_quota_stop")


socket.socket = _NoNetSocket                     # type: ignore[misc]
socket.getaddrinfo = _no_dns                     # type: ignore[assignment]
urllib.request.urlopen = _no_urlopen             # type: ignore[assignment]

from patch_collectors import microsoft_powerpoint as ppt                 # noqa: E402
from patch_collectors import open_web_source as ows                      # noqa: E402
from patch_collectors import stack_exchange_source as se                 # noqa: E402
from patch_collectors.base import CollectorContext, PatchRecord          # noqa: E402

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


class _Response:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode()
        self.status = 200

    def read(self, n: int = -1) -> bytes:
        return self._raw if n < 0 else self._raw[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://api.stackexchange.com/2.3/x", code, "err", {}, io.BytesIO(body))


THROTTLE = json.dumps({"error_id": 502, "error_name": "throttle_violation",
                       "error_message": "too many requests from this IP"}).encode()
BAD_PARAM = json.dumps({"error_id": 400, "error_name": "bad_parameter",
                        "error_message": "site is required"}).encode()


class Api:
    """A scripted urlopen: each call pops the next answer (a payload dict or an HTTPError)."""

    def __init__(self, answers: list) -> None:
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, request, timeout=None):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else {"items": [], "quota_remaining": 100}
        if isinstance(answer, Exception):
            raise answer
        return _Response(answer)


class Stubbed:
    """Installs a scripted urlopen and a no-op sleep (recorded), and starts from a clean stop."""

    def __init__(self, answers: list) -> None:
        self.api = Api(answers)
        self.sleeps: list[float] = []

    def __enter__(self):
        self.saved = (urllib.request.urlopen, time.sleep, se._MIN_REQUEST_INTERVAL)
        urllib.request.urlopen = self.api              # type: ignore[assignment]
        time.sleep = self.sleeps.append                # type: ignore[assignment]
        se._MIN_REQUEST_INTERVAL = 0.0
        se.reset_stop()
        return self

    def __exit__(self, *exc):
        urllib.request.urlopen, time.sleep, se._MIN_REQUEST_INTERVAL = self.saved
        se.reset_stop()
        return False


def _call(url: str = "https://api.stackexchange.com/2.3/search/advanced?site=superuser"):
    try:
        return se.request_json(url), None
    except se.StackExchangeError as exc:
        return None, exc


def collect(errors: list, queries=("19328.20000",)) -> list:
    return se.collect_stack_exchange_candidates(
        sites=["superuser", "stackoverflow"], queries=list(queries), tags_by_site=None,
        errors=errors, max_requests=8)


def run() -> int:
    net0 = NET[0]

    print("Q1  a throttle answer stops the run")
    with Stubbed([_http_error(400, THROTTLE)]) as s:
        _p, exc = _call()
        check("Q1.1 HTTP 400 throttle_violation is reported as rate_limited",
              exc is not None and exc.reason == "rate_limited", repr(exc and exc.reason))
        check("Q1.2 and it sets the run-wide stop", (se.stop_state() or {}).get("reason") == "rate_limited",
              repr(se.stop_state()))
        _p, exc2 = _call()
        check("Q1.3 the next call sends nothing and says why",
              s.api.calls == 1 and exc2 is not None and exc2.reason == "rate_limited" and exc2.stopped,
              f"calls={s.api.calls} exc={exc2!r}")
    with Stubbed([_http_error(400, gzip.compress(THROTTLE))]):
        _p, exc = _call()
        check("Q1.4 a gzip-compressed throttle body is read the same way",
              exc is not None and exc.reason == "rate_limited" and se.stop_state() is not None)

    print("Q2  a genuine bad request stops nothing")
    with Stubbed([_http_error(400, BAD_PARAM), {"items": [], "quota_remaining": 90}]) as s:
        _p, exc = _call()
        check("Q2.1 a bad_parameter 400 stays http_400_error", exc is not None and exc.reason == "http_400_error",
              repr(exc and exc.reason))
        payload, exc2 = _call()
        check("Q2.2 it does not stop the run: the next call is sent and answered",
              se.stop_state() is None and s.api.calls == 2 and payload is not None and exc2 is None)

    print("Q3  a single 503 is transient")
    with Stubbed([_http_error(503, b"")]):
        _p, exc = _call()
        check("Q3.1 one 503 is rate_limited but does not stop the run",
              exc is not None and exc.reason == "rate_limited" and se.stop_state() is None)
    with Stubbed([_http_error(503, b""), {"items": [{"question_id": 7, "title": "PowerPoint crash"}],
                                         "quota_remaining": 80}]) as s:
        errors: list = []
        found = se.collect_stack_exchange_candidates(
            sites=["superuser"], queries=["19328.20000"], tags_by_site=None, errors=errors, max_requests=4)
        check("Q3.2 the retry ladder recovers from one 503 with no error and no stop",
              len(found) == 1 and errors == [] and se.stop_state() is None and s.api.calls == 2,
              f"found={len(found)} errors={errors} calls={s.api.calls}")

    print("Q4  quota_remaining")
    with Stubbed([{"items": [{"question_id": 9, "title": "PowerPoint freeze"}], "quota_remaining": 0}]) as s:
        payload, exc = _call()
        check("Q4.1 the answer that reports quota 0 is still used", exc is None and len(payload["items"]) == 1)
        check("Q4.2 quota_remaining 0 stops the run", se.stop_state() is not None)
        _p, exc2 = _call()
        check("Q4.3 and the next call sends nothing", s.api.calls == 1 and exc2 is not None and exc2.stopped)
    with Stubbed([{"items": [], "quota_remaining": 5}]):
        _call()
        check("Q4.4 a low but positive quota does not stop the run", se.stop_state() is None)
    with Stubbed([{"items": [{"question_id": 11, "title": "PowerPoint hang"}], "quota_remaining": 0}]) as s:
        errors = []
        found = collect(errors, queries=("19328.20000", "PowerPoint 2611"))
        check("Q4.5 a lane stopped by quota 0 keeps what it read and still reports quota_low_0",
              s.api.calls == 1 and len(found) == 1
              and [e["reason"] for e in errors] == ["rate_limited", "quota_low_0"],
              f"calls={s.api.calls} found={len(found)} errors={errors}")

    print("Q5  rate_limited after the whole retry ladder")
    with Stubbed([_http_error(429, b""), _http_error(429, b""), _http_error(429, b"")]) as s:
        errors = []
        collect(errors, queries=("19328.20000", "PowerPoint 2611"))
        check("Q5.1 three refusals on one route, then the lane stops (no further route is asked)",
              s.api.calls == 3 and [e["reason"] for e in errors] == ["rate_limited"],
              f"calls={s.api.calls} errors={errors}")
        check("Q5.2 the run-wide stop is set", (se.stop_state() or {}).get("trigger") == "retry_ladder_exhausted",
              repr(se.stop_state()))
        later: list = []
        collect(later)
        check("Q5.3 a later record sends nothing, sleeps nothing, and records the refusal",
              s.api.calls == 3 and s.sleeps.count(3) + s.sleeps.count(6) == 2
              and [e["reason"] for e in later] == ["rate_limited"],
              f"calls={s.api.calls} sleeps={s.sleeps} errors={later}")

    print("Q6  the API's backoff is honoured")
    saved_monotonic = time.monotonic
    clock = [1000.0]
    try:
        time.monotonic = lambda: clock[0]        # type: ignore[assignment]
        with Stubbed([{"items": [], "quota_remaining": 50, "backoff": 10}, {"items": [], "quota_remaining": 49}]) as s:
            _call()
            _call()
            check("Q6.1 the next request waits out the backoff the API asked for",
                  any(abs(x - 10.0) < 1e-6 for x in s.sleeps) and s.api.calls == 2, str(s.sleeps))
        with Stubbed([{"items": [{"question_id": 13, "title": "PowerPoint slow"}], "quota_remaining": 50,
                       "backoff": 300}]) as s:
            payload, exc = _call()
            _p, exc2 = _call()
            check("Q6.2 a backoff longer than the cap stops the run instead of being slept through; "
                  "the answer that asked for it is still used",
                  exc is None and len(payload["items"]) == 1
                  and (se.stop_state() or {}).get("trigger") == "backoff_too_long"
                  and exc2 is not None and exc2.stopped and s.api.calls == 1
                  and not any(x > se._MAX_BACKOFF_WAIT for x in s.sleeps),
                  f"calls={s.api.calls} stop={se.stop_state()} sleeps={s.sleeps}")
        with Stubbed([{"items": [], "quota_remaining": 50}]) as s:
            se._backoff_until = clock[0] + 10_000.0
            _call()
            check("Q6.3 no single wait is longer than the cap, whatever the stored backoff says",
                  s.api.calls == 1 and s.sleeps and max(s.sleeps) <= se._MAX_BACKOFF_WAIT,
                  f"calls={s.api.calls} sleeps={s.sleeps}")
    finally:
        time.monotonic = saved_monotonic             # type: ignore[assignment]

    print("Q7  the stop lasts one run")
    with Stubbed([_http_error(400, THROTTLE), {"items": [], "quota_remaining": 300}]) as s:
        _call()
        stopped = se.stop_state() is not None
        ppt.reset_symptom_cache()
        payload, exc = _call()
        check("Q7.1 reset_symptom_cache clears the stop and the next run asks again",
              stopped and se.stop_state() is None and exc is None and s.api.calls == 2)

    print("Q8  'Sent this record' stays truthful while stopped")
    with Stubbed([]) as s:
        se._set_stop("rate_limited", status=400, trigger="throttle_violation")
        sent_before = ows._network_calls
        try:
            ows.search_stack_exchange('PowerPoint after update')
            raised = None
        except se.StackExchangeError as exc:
            raised = exc
        check("Q8.1 the open-web Stack Exchange provider is refused before it counts or sends a request",
              raised is not None and raised.reason == "rate_limited" and ows._network_calls == sent_before
              and s.api.calls == 0, f"raised={raised!r} counted={ows._network_calls - sent_before}")

    with Stubbed([{"items": [{"question_id": 77, "title": "PowerPoint crash"}], "quota_remaining": 0}]) as s:
        saved_interval = ows._MIN_REQUEST_INTERVAL
        ows._MIN_REQUEST_INTERVAL = 0.0
        try:
            urls = ows.search_stack_exchange('PowerPoint after update')
            raised = None
        except se.StackExchangeError as exc:
            urls, raised = [], exc
        finally:
            ows._MIN_REQUEST_INTERVAL = saved_interval
        check("Q8.3 when Super User's answer is the one that reports quota 0, its hits are kept and "
              "Stack Overflow is not asked",
              raised is None and urls == ["https://superuser.com/questions/77"] and s.api.calls == 1
              and se.stop_state() is not None,
              f"raised={raised!r} urls={urls} calls={s.api.calls}")

    with Stubbed([]) as s:
        se._set_stop("rate_limited", status=400, trigger="throttle_violation")
        saved = (ows.PROVIDERS, ows._MIN_REQUEST_INTERVAL)
        ows.PROVIDERS = (("learn_qna_search", lambda q: []),
                         ("stack_exchange_search", lambda q: ["https://superuser.com/questions/4242"]))
        ows._MIN_REQUEST_INTERVAL = 0.0
        ppt._OPEN_WEB_QUERY_CACHE.clear()
        ppt._OPEN_WEB_PAGE_CACHE.clear()
        try:
            record = PatchRecord(product_id="microsoft-powerpoint", update_version="2611", path=Path("x.md"),
                                 update_published_at="2026-12-01T00:00:00Z", update_status="current",
                                 update_product="PowerPoint", target_build="20625.20254")
            ctx = CollectorContext(write=False, since="2026-09-01", max_pages=1, target_versions=None)
            _a, _r, row = ppt.run_open_web_method(record, {"update_version": "2611", "target_build": "20625.20254"},
                                                  ctx, set(), {}, "2026-12-23T09:33:52Z")
        finally:
            ows.PROVIDERS, ows._MIN_REQUEST_INTERVAL = saved
            ppt._OPEN_WEB_QUERY_CACHE.clear()
            ppt._OPEN_WEB_PAGE_CACHE.clear()
        check("Q8.2 a hydration the stop refused is not counted as a page fetch, and the row says why",
              "searches and 0 page fetches" in row.get("notes", "") and s.api.calls == 0
              and row.get("status") == "blocked" and row.get("blocked_reason") == "rate_limited",
              f"status={row.get('status')} reason={row.get('blocked_reason')} notes={row.get('notes', '')[:260]}")

    print("Q9  blocked_reason names the rate limit")
    check("Q9.1 [http_400_error, rate_limited] on a blocked lane reports rate_limited",
          ppt.qna_lane_blocked_reason("blocked", [{"reason": "http_400_error"}, {"reason": "rate_limited"}])
          == "rate_limited")
    check("Q9.2 with no rate limit among the errors, the first error is still reported",
          ppt.qna_lane_blocked_reason("blocked", [{"reason": "http_500_error"}, {"reason": "network_unreachable"}])
          == "http_500_error")

    check("NET no socket, DNS lookup or real urlopen was attempted", NET[0] == net0, str(NET[0] - net0))
    print(f"\nResults: {PASS}/{PASS + FAIL} passed, {FAIL} failed")
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES))
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
