#!/usr/bin/env python3
"""The Acrobat collection path parses each shared file once, and says exactly what it said before.

Two reads used to repeat inside one collector run, and together they were nearly all of its time:
  - every whole-product dry run (apply_consensus_to_records.run_dry_run) re-parsed the 2 MB method-health
    file once per evidence group (138 times for Acrobat Pro), and the collector runs such a dry run for
    every record that gains an accepted report;
  - every candidate that passed the edition and version gates re-read the tracked-build list, a front-matter
    parse of the whole generated corpus.
Both are now read once (MethodHealthTable per dry run, TrackedVersionsForRun per collector run). This suite
proves that nothing a reader sees changes and that the reads stay single.

  A  method health: run_dry_run's results JSON is byte-identical, at a frozen clock, to the per-group
     evaluation it replaced, for Acrobat Pro and Reader over real records and evidence with a fixture
     method-health file; the file is loaded once per dry run; a write between two dry runs is seen by the
     second; a caller outside a dry run still reads the file fresh; over the whole real store, every product
     included, the table returns exactly what the old per-group filter returned for every identity.
  T  tracked builds: evaluate_candidates gives identical rows with and without the shared list, across the
     accept, rollback, multi-build, edition and version outcomes; a collector run reads the list once, and
     the next run reads it again; a writeback cannot change anything the list depends on.
  M  mutants: restoring the per-group load, dropping the table at either hand-off, sharing one table across
     dry runs, filing rows without their build, and dropping, re-creating per record or sharing the tracked list across runs each fail
     the check that guards against it.

Offline and read-only: the records and evidence are READ from the checkout; every write goes to a
temporary directory; the transport is a stub.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_acrobat_parse_once.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import time
import traceback
import urllib.parse
from datetime import datetime as _RealDT, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "auxsays" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import apply_consensus_to_records as acr  # noqa: E402
from lib import davinci_release_line  # noqa: E402
from lib.production_sources import source_of  # noqa: E402
from patch_collectors import adobe_acrobat_community as ac  # noqa: E402
from patch_collectors import base  # noqa: E402
from patch_collectors import runtime_budget as rb  # noqa: E402
from patch_collectors.base import PatchRecord  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []
P, R = ac.PRO_ID, ac.READER_ID
GROUPS_PER_PRODUCT = 8
SENTENCE = "unavailable during the last check"
PRIMARY = "adobe_community_algolia_search"
FIXED = _RealDT(2026, 12, 16, 10, 30, 0, tzinfo=timezone.utc)


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}  {detail}")


class _Frozen(_RealDT):
    @classmethod
    def now(cls, tz=None):
        return FIXED if tz is not None else FIXED.replace(tzinfo=None)

    @classmethod
    def utcnow(cls):
        return FIXED.replace(tzinfo=None)


def _freeze_clock() -> None:
    # apply_consensus_to_records first and by name: a sweep alone once missed it and produced a false
    # "differs". Then every other loaded module that holds the real datetime class.
    acr.datetime = _Frozen
    for module in list(sys.modules.values()):
        attrs = getattr(module, "__dict__", None)
        if isinstance(attrs, dict):
            for name, value in list(attrs.items()):
                if value is _RealDT:
                    setattr(module, name, _Frozen)


def _load_variant(name: str, source: str, real_file: Path):
    """A module built from (mutated) source, importable beside the real one. Registered before it runs,
    as a module that reads sys.modules[__name__] at import needs."""
    tmp = Path(tempfile.mkdtemp(prefix="parse-once-variant-"))
    path = tmp / (name.rsplit(".", 1)[-1] + ".py")
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _mutate(source: str, old: str, new: str) -> str | None:
    """The source with `old` replaced once, or None when `old` is not there exactly once (a mutant that
    no longer applies must fail loudly, not pass vacuously)."""
    return source.replace(old, new) if source.count(old) == 1 else None


# ============================================================================ A. method health
class _HealthFixture:
    """Real records and evidence for GROUPS_PER_PRODUCT groups per edition; a fixture health file."""

    def __init__(self, tmp: Path) -> None:
        self.path = tmp / "evidence_method_health.yml"
        self.index = acr._index_generated_records()
        every = acr._load_yaml_list(base.EVIDENCE_PATH)
        grouped = acr._group_rows(every, is_candidate_mode=False)
        self.keys: dict[str, list[tuple[str, str, str]]] = {}
        for pid in (P, R):
            mine = sorted((k for k in grouped if k[0] == pid and k in self.index), reverse=True)
            self.keys[pid] = mine[:GROUPS_PER_PRODUCT]
        chosen = {k for keys in self.keys.values() for k in keys}
        self.rows = [row for key, rows in grouped.items() if key in chosen for row in rows]
        self.store = acr._load_method_health_rows()
        real = [row for row in self.store if acr.key_from(row) in chosen]
        self.planted: dict[str, dict[str, tuple[str, str, str]]] = {}
        planted_rows = []
        for pid in (P, R):
            first, second = self.keys[pid][0], self.keys[pid][1]
            # A source that failed: the sentence must appear. A runner not-collected row: it must not.
            planted_rows.append(self._row(first, PRIMARY + "_probe", "blocked"))
            planted_rows.append(self._row(second, "locked_code_load", "blocked"))
            self.planted[pid] = {"blocked": first, "runner_only": second}
        self.base_rows = real + planted_rows
        base.write_method_health_file(self.base_rows, self.path, probes=[], probe_step=None)

    @staticmethod
    def _row(key: tuple[str, str, str], method: str, status: str) -> dict:
        return base.method_health_row(product_id=key[0], update_version=key[1], method_id=method,
                                      source_type=ac.ADOBE_COMMUNITY_SOURCE_TYPE, status=status,
                                      candidates_found=0, accepted_reports=0, rejected_reports=0,
                                      blocked_reason=None, last_run="2026-12-15T00:00:00Z",
                                      notes="fixture")

    def degraded_keys(self) -> set:
        from lib import monitoring_health as mh  # noqa: PLC0415
        from lib.acquisition_methods import source_health_rows  # noqa: PLC0415
        rows = source_health_rows(base.load_method_health(self.path))
        return {acr.key_from(r) for r in rows if str(r.get("status") or "").lower() in mh.DEGRADED_STATUSES}


def _limitations(result: dict) -> list[str]:
    return list((result.get("proposed_fields_if_written") or {}).get("evidence_source_limitations") or [])


def _says_unavailable(result: dict) -> bool:
    return any(SENTENCE in line for line in _limitations(result))


class _CountingLoader:
    def __init__(self, module) -> None:
        self.module, self.real, self.calls = module, module._load_method_health_rows, 0

    def __enter__(self):
        def counted():
            self.calls += 1
            return self.real()
        self.module._load_method_health_rows = counted
        return self

    def __exit__(self, *exc):
        self.module._load_method_health_rows = self.real
        return False


def _dry_run(module, fx: _HealthFixture, pid: str) -> list[dict]:
    return module.run_dry_run(evidence_path=base.EVIDENCE_PATH, product_id_filter=pid, is_candidate_mode=False,
                              records_index=fx.index, write_requested=True, rows=list(fx.rows))


class _LegacyHealth:
    """The lookup as it was before the table existed, verbatim: every call reads the file and filters it
    with the old expression. Handed to the groups in place of a table, so the comparison is old code
    against new code, not the table against itself."""

    @staticmethod
    def rows_for(target: tuple[str, str, str]) -> list[dict]:
        return [row for row in acr.source_health_rows(acr._load_method_health_rows()) if acr.key_from(row) == target]


def _legacy_dry_run(fx: _HealthFixture, pid: str) -> list[dict]:
    """run_dry_run as it was: the same groups, the same order, each group reading the file itself."""
    groups = {k: v for k, v in acr._group_rows(fx.rows, is_candidate_mode=False).items() if k[0] == pid}
    overlaps = davinci_release_line.line_overlaps(fx.rows)
    return [acr._result_for_group(gp, ver, rows, is_candidate_mode=False, records_index=fx.index,
                                  write_requested=True, build=build, live_context=None, line_overlaps=overlaps,
                                  method_health=_LegacyHealth())
            for (gp, ver, build), rows in sorted(groups.items())]


def _keying_mismatches(module, store: list[dict]) -> tuple[list, int, int]:
    """(keys where the table and the old filter disagree, keys probed, probed keys with a build) over the
    whole real method-health store: every identity in it, each build key also with its build dropped,
    and the runner-only identities the source filter removes."""
    keyed = [(acr.key_from(row), row) for row in acr.source_health_rows(store)]
    probes = {acr.key_from(row) for row in store}
    probes |= {key[:2] + ("",) for key in probes if key[2]}
    saved = module._load_method_health_rows
    module._load_method_health_rows = lambda: list(store)
    try:
        table = module.MethodHealthTable()
        bad = [key for key in sorted(probes) if table.rows_for(key) != [row for k, row in keyed if k == key]]
    finally:
        module._load_method_health_rows = saved
    return bad, len(probes), sum(1 for key in probes if key[2])


def _loads_per_dry_run(module, fx: _HealthFixture, pid: str) -> tuple[int, int]:
    """(loads, writing groups) for one dry run of `module`."""
    with _CountingLoader(module) as counter:
        results = _dry_run(module, fx, pid)
    return counter.calls, sum(1 for r in results if r.get("would_write"))


def _sees_a_write(module, fx: _HealthFixture, pid: str, key: tuple[str, str, str]) -> tuple[bool, bool]:
    """(silent before, says it after): a source row for `key` turns `blocked` between two dry runs."""
    base.write_method_health_file(fx.base_rows, fx.path, probes=[], probe_step=None)

    def says(results: list[dict]) -> bool:
        return any(_says_unavailable(r) for r in results
                   if (r["product_id"], r["update_version"], r.get("target_build") or "") == key)
    before = says(_dry_run(module, fx, pid))
    base.upsert_method_health([fx._row(key, PRIMARY + "_late", "broken")], fx.path)
    after = says(_dry_run(module, fx, pid))
    base.write_method_health_file(fx.base_rows, fx.path, probes=[], probe_step=None)
    return (not before), after


def part_a(fx: _HealthFixture) -> None:
    print("\n-- A. method health: read once per dry run, same results --")
    for pid in (P, R):
        check(f"A0 {pid}: the fixture holds {GROUPS_PER_PRODUCT} real evidence groups with matching records",
              len(fx.keys[pid]) == GROUPS_PER_PRODUCT, str(fx.keys[pid]))
    for pid in (P, R):
        new = _dry_run(acr, fx, pid)
        old = _legacy_dry_run(fx, pid)
        new_json = json.dumps(new, sort_keys=True, default=str)
        old_json = json.dumps(old, sort_keys=True, default=str)
        check(f"A1 {pid}: results JSON is byte-identical to the per-group evaluation at a frozen clock",
              new_json == old_json and len(new) == GROUPS_PER_PRODUCT, f"{len(new_json)} vs {len(old_json)}")
        writing = sum(1 for r in new if r.get("would_write"))
        speaking = {(r["product_id"], r["update_version"], r.get("target_build") or "") for r in new
                    if _says_unavailable(r)}
        planted = fx.planted[pid]
        check(f"A2 {pid}: not vacuous -- every group writes, the failed source speaks, the runner row does not",
              writing == GROUPS_PER_PRODUCT and planted["blocked"] in speaking
              and planted["runner_only"] not in speaking and 0 < len(speaking) < len(new)
              and speaking == {k for k in fx.degraded_keys() if k[0] == pid},
              f"writing={writing} speaking={sorted(speaking)}")
        loads, groups = _loads_per_dry_run(acr, fx, pid)
        check(f"A3 {pid}: the method-health file is loaded exactly once for {groups} writing groups",
              loads == 1 and groups == GROUPS_PER_PRODUCT, f"loads={loads} groups={groups}")
        with _CountingLoader(acr) as counter:
            _legacy_dry_run(fx, pid)
        check(f"A4 {pid}: the counter sees the per-group reads the dry run no longer makes",
              counter.calls == groups, f"calls={counter.calls}")
    silent = [k for k in fx.keys[P] if k not in fx.degraded_keys()]
    key = silent[0] if silent else fx.keys[P][-1]
    quiet_before, says_after = _sees_a_write(acr, fx, P, key)
    check("A5 a method-health write between two dry runs is seen by the second",
          bool(silent) and quiet_before and says_after, f"{key} {quiet_before} {says_after}")
    table = acr.MethodHealthTable()
    first = table.rows_for(fx.planted[P]["blocked"])
    first.clear()
    check("A6 the table hands out copies: a caller emptying its list cannot change the next group's",
          len(table.rows_for(fx.planted[P]["blocked"])) >= 1)
    pid_, ver, build = key
    before = acr._public_source_limitations(pid_, ver, [], "Low", build=build)
    base.upsert_method_health([fx._row(key, PRIMARY + "_late", "broken")], fx.path)
    after = acr._public_source_limitations(pid_, ver, [], "Low", build=build)
    base.write_method_health_file(fx.base_rows, fx.path, probes=[], probe_step=None)
    check("A7 a caller outside a dry run (no table) still reads the file fresh on every call",
          not any(SENTENCE in s for s in before) and any(SENTENCE in s for s in after), f"{before} {after}")
    check("A8 the build stays a REQUIRED keyword on both writers' signatures",
          _required_kw(acr._public_source_limitations, "build") and _required_kw(acr._proposed_record_fields, "build"))
    bad, probed, with_build = _keying_mismatches(acr, fx.store)
    check("A9 over the whole real method-health store, every product, the table returns exactly the rows the "
          "old per-group filter returned, for every identity with and without its build",
          not bad and probed > 100 and with_build > 0, f"bad={bad[:5]} probed={probed} with_build={with_build}")


def _required_kw(fn, name: str) -> bool:
    import inspect  # noqa: PLC0415
    param = inspect.signature(fn).parameters.get(name)
    return param is not None and param.default is inspect.Parameter.empty


def part_ma(fx: _HealthFixture) -> None:
    print("\n-- M. method-health mutants each fail their guard --")
    source = source_of("apply_consensus_to_records.py")
    root_line = "ROOT = Path(__file__).resolve().parents[1]"
    pinned = _mutate(source, root_line, f"ROOT = Path({str(_REPO / 'auxsays')!r})")
    check("M0 the variant loader can pin the module's root", pinned is not None)
    if pinned is None:
        return
    mutants = {
        "the dry run hands no table to its groups (one load per group again)": (
            ", line_overlaps=overlaps, method_health=method_health)\n            for (pid, ver, build)",
            ", line_overlaps=overlaps)\n            for (pid, ver, build)", "loads"),
        "the record-fields writer drops the table on its way to the limitation sentence": (
            "build=build,\n                                                                  method_health=method_health),",
            "build=build),", "loads"),
        "one table shared by every dry run (a write between runs is never seen)": (
            "    method_health = MethodHealthTable()\n    return [",
            "    method_health = _ONE_TABLE\n    return [", "stale"),
    }
    for n, (label, (old, new, guard)) in enumerate(mutants.items(), 1):
        mutated = _mutate(pinned, old, new)
        if mutated is not None and guard == "stale":
            mutated += "\n_ONE_TABLE = MethodHealthTable()\n"
        if mutated is None:
            check(f"M{n} mutant applies: {label}", False, "mutation site not found exactly once")
            continue
        module = _load_variant(f"_parse_once_acr_mutant_{n}", mutated, _SCRIPTS / "apply_consensus_to_records.py")
        module.METHOD_HEALTH_PATH = fx.path
        if guard == "loads":
            loads, groups = _loads_per_dry_run(module, fx, P)
            check(f"M{n} {label}: caught by A3 (loads={loads} for {groups} groups)", loads != 1 and groups > 1)
        else:
            silent = [k for k in fx.keys[P] if k not in fx.degraded_keys()]
            quiet_before, says_after = _sees_a_write(module, fx, P, silent[0])
            check(f"M{n} {label}: caught by A5", quiet_before and not says_after,
                  f"{quiet_before} {says_after}")
    # The table files rows under the wrong identity: the build slot dropped. Acrobat has no build slot, so
    # no Acrobat dry run can see this; the whole-store keying check (A9) must.
    label = "the table files rows without their build (a build-aware product reads its sibling's rows)"
    mutated = _mutate(pinned, "                by_key[key_from(row)].append(row)",
                      "                by_key[key_from(row)[:2] + ('',)].append(row)")
    if mutated is None:
        check(f"M8 mutant applies: {label}", False, "mutation site not found exactly once")
    else:
        module = _load_variant("_parse_once_acr_mutant_8", mutated, _SCRIPTS / "apply_consensus_to_records.py")
        bad, _probed, _with_build = _keying_mismatches(module, fx.store)
        check(f"M8 {label}: caught by A9 ({len(bad)} identities differ)", bool(bad))


# ============================================================================ T. tracked builds
TRACKED = ["26.001.21651", "26.001.21745", "26.001.21771", "26.001.21789"]
TARGET = "26.001.21789"
THREAD = "https://community.adobe.com/t5/acrobat-discussions/x/td-p/{n}"


def _cand(n: int, title: str, body: str) -> dict:
    return {"source_type": ac.ADOBE_COMMUNITY_SOURCE_TYPE, "source_name": "Adobe Community",
            "source_url": THREAD.format(n=10000000 + n), "parent_title": title, "report_title": title,
            "report_text": body, "source_date": "2026-11-20"}


CANDIDATES = [
    _cand(1, "Acrobat Pro crashes after update", f"Adobe Acrobat Pro {TARGET} crashes on launch after the update."),
    _cand(2, "Rolled back", f"Acrobat Pro {TARGET} works fine, it is 26.001.21771 that crashes on launch."),
    _cand(3, "Which build", f"Acrobat Pro {TARGET} and 26.001.21745 and 26.001.21651 installed; can I get the "
                            f"installer for 26.001.21771 to revert in the meantime? Printing fails."),
    _cand(4, "Reader crash", f"Adobe Acrobat Reader {TARGET} crashes on launch after the update."),
    _cand(5, "Acrobat Pro crash", "Adobe Acrobat Pro crashes on launch after the latest update."),
]


class _Counting:
    def __init__(self, tracked=None) -> None:
        self.calls, self.tracked = 0, list(tracked or TRACKED)

    def __call__(self, product_id: str) -> list[str]:
        self.calls += 1
        return list(self.tracked)


def _record(version: str = TARGET, day: str = "2026-11-10") -> PatchRecord:
    return PatchRecord(P, version, Path(f"{day}-{P}-{version.replace('.', '-')}.md"), f"{day}T00:00:00Z",
                       "current", "Adobe Acrobat Pro")


class _Budget:
    def note_request(self):
        pass

    def collector_finalize_expired(self):
        return False

    def start_method(self, _method):
        pass

    def remaining_collector_finalize(self):
        return 10.0 ** 9


class _NoSleepTime:
    """The collector module's `time` with the pause between records skipped (not what this suite reads)."""

    @staticmethod
    def sleep(_seconds):
        pass

    def __getattr__(self, name):
        return getattr(time, name)


class _Ctx:
    def __init__(self) -> None:
        self.write, self.since, self.max_pages = False, None, 1
        self.target_versions, self.budget = None, _Budget()


class _Resp:
    def __init__(self, payload) -> None:
        self.status, self.headers = 200, {"Content-Type": "application/json"}
        self.body = json.dumps(payload).encode()


def _transport():
    """One report per search, naming the searched build: every record yields gate-3 candidates."""
    topic_of: dict[int, str] = {}

    def fake(url, *, budget, endpoint_family="", headers=None, data=None, method=None, max_bytes=0):
        if "searchToken" in url:
            return _Resp({"client_id": "APP", "token": "T", "availableIndexes": ["idx"]})
        if "algolia.net" in url:
            params = json.loads(data.decode())["params"]
            hid = 100000 + len(topic_of) * 10
            topic_of[hid] = urllib.parse.parse_qs(params).get("query", [""])[0]
            return _Resp({"hits": [{"id": hid}]})
        if "getTopics" in url:
            ids = [int(v) for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query) if k == "topicIds[]"]
            out = []
            for i in ids:
                query = topic_of.get(i, "")
                version = query.split('"')[1] if query.count('"') >= 2 else ""
                if version:
                    out.append({"id": i, "url": f"https://community.adobe.com/questions-9/report-{i}",
                                "title": "Acrobat Pro crash",
                                "firstPost": {"content": f"<p>Adobe Acrobat Pro {version} crashes on launch after "
                                                         f"the update.</p>", "creationDate": "2026-12-01T00:00:00Z"}})
            return _Resp(out)
        raise AssertionError(f"unexpected url {url}")
    return fake


def _collector_runs(module, runs: int, tmp: Path, changed_between: list[str] | None = None) -> tuple[int, list, list]:
    """`runs` full collector runs (dry, no writes) over three records; returns (tracked reads, results, lists seen)."""
    records = [_record("26.001.21789", "2026-11-10"), _record("26.001.21771", "2026-10-14"),
               _record("26.001.21745", "2026-09-09")]
    counter = _Counting()
    seen: list[list[str]] = []
    real_role = module._target_role

    def watching_role(text, product_id, target, tracked=None, title=""):
        seen.append(list(tracked or []))
        return real_role(text, product_id, target, tracked, title=title)
    saved = {name: getattr(module, name) for name in ("_tracked_versions", "generated_records", "load_method_health",
                                                       "_now", "utc_now", "EVIDENCE_PATH", "TIER2_PATH",
                                                       "TIER3_PATH", "_target_role", "time")}
    saved_request, saved_emit = rb.bounded_request, rb.emit
    all_results = []
    try:
        module._tracked_versions = counter
        module._target_role = watching_role
        module.time = _NoSleepTime()
        module.generated_records = lambda pid, tv=None, include_archived=False: list(records)
        module.load_method_health = lambda path=None: []
        module._now = lambda: FIXED
        module.utc_now = lambda: "2026-12-16T10:00:00Z"
        module.EVIDENCE_PATH = tmp / "no-evidence.yml"
        module.TIER2_PATH, module.TIER3_PATH = tmp / "no-t2.yml", tmp / "no-t3.yml"
        rb.bounded_request = _transport()
        rb.emit = lambda *a, **k: None  # the run's diagnostics are not what this suite reads
        for run in range(runs):
            if changed_between and run == 1:
                counter.tracked = list(changed_between)
            all_results.append(module.AdobeAcrobatCollector(P).collect(_Ctx()))
    finally:
        for name, value in saved.items():
            setattr(module, name, value)
        rb.bounded_request, rb.emit = saved_request, saved_emit
    return counter.calls, all_results, seen


def part_t(tmp: Path) -> None:
    print("\n-- T. tracked builds: read once per collector run, same rows --")
    rec = _record()
    saved = ac._tracked_versions
    try:
        plain = _Counting()
        ac._tracked_versions = plain
        acc0, rej0 = ac.evaluate_candidates(P, rec, [dict(c) for c in CANDIDATES], "2026-12-16T10:00:00Z")
        shared_reads = _Counting()
        ac._tracked_versions = shared_reads
        provider = ac.TrackedVersionsForRun()
        acc1, rej1 = ac.evaluate_candidates(P, rec, [dict(c) for c in CANDIDATES], "2026-12-16T10:00:00Z",
                                            tracked_versions=provider)
        acc2, rej2 = ac.evaluate_candidates(P, _record("26.001.21771", "2026-10-14"), [dict(c) for c in CANDIDATES],
                                            "2026-12-16T10:00:00Z", tracked_versions=provider)
    finally:
        ac._tracked_versions = saved
    same = json.dumps([acc0, rej0], sort_keys=True, default=str) == json.dumps([acc1, rej1], sort_keys=True, default=str)
    reasons = {r.get("exclusion_reason") for r in rej0} | ({None} if acc0 else set())
    check("T1 evaluate_candidates gives byte-identical rows with the shared list and without it", same)
    check("T2 not vacuous: accept, rollback veto, multi-build veto and edition/version rejections all occur",
          len(acc0) == 1 and len(reasons) >= 4 and any(str(r).startswith("version_named_but_") for r in reasons)
          and "multiple_builds_named_target_not_blamed" in reasons, str(sorted(map(str, reasons))))
    check("T3 without the shared list each gate-3 candidate reads the corpus (the cost this removes)",
          plain.calls >= 3, f"calls={plain.calls}")
    check("T4 with it, two records' candidates read the corpus once in all",
          shared_reads.calls == 1 and (acc2 or rej2), f"calls={shared_reads.calls}")
    handed = provider(P)
    handed.append("99.999.99999")
    check("T5 the shared list is handed out as a copy: a caller appending to it changes nothing", "99.999.99999" not in provider(P))

    calls, results, seen = _collector_runs(ac, 1, tmp)
    visited = len(results[0]) if results else 0
    check(f"T6 one collector run over {visited} records reads the tracked list once",
          calls == 1 and visited == 3 and len(seen) >= 3, f"calls={calls} gate3={len(seen)}")
    changed = TRACKED + ["26.001.21900"]
    calls2, _results2, seen2 = _collector_runs(ac, 2, tmp, changed_between=changed)
    check("T7 the next run reads it again and sees what changed in between",
          calls2 == 2 and seen2 and seen2[-1] == changed and seen2[0] == TRACKED, f"calls={calls2}")
    identity = {"update_entry": True, "product_id": P, "update_status": "archived", "update_version": "1.2.3"}
    owned = acr.collector_owned_fields({**identity, "evidence_last_checked": "x"})
    check("T8 a collector writeback can never change what the list depends on "
          "(update_entry, product_id, update_status, update_version)",
          owned == {"evidence_last_checked": "x"} and not (set(identity) & acr.COLLECTOR_WRITABLE_FIELDS), str(owned))


def part_mt(tmp: Path) -> None:
    print("\n-- M. tracked-build mutants each fail their guard --")
    source = source_of("patch_collectors/adobe_acrobat_community.py")
    mutants = {
        "the run does not hand its list to the record": (
            "                record, context, captured_at, tracked_versions=tracked_versions)",
            "                record, context, captured_at)", 1),
        "evaluate_candidates does not forward the list to the candidate": (
            "captured_at,\n                                 tracked_versions=tracked_versions)",
            "captured_at)", 1),
        "a new list per record instead of per run": (
            "        tracked_versions = TrackedVersionsForRun()\n        for record in records:\n",
            "        for record in records:\n            tracked_versions = TrackedVersionsForRun()\n", 1),
        "one list shared by every run (a change between runs is never seen)": (
            "        tracked_versions = TrackedVersionsForRun()\n        for record in records:\n",
            "        tracked_versions = _ONE_LIST\n        for record in records:\n", 2),
    }
    for n, (label, (old, new, runs)) in enumerate(mutants.items(), 4):
        mutated = _mutate(source, old, new)
        if mutated is None:
            check(f"M{n} mutant applies: {label}", False, "mutation site not found exactly once")
            continue
        if runs == 2:
            mutated += "\n_ONE_LIST = TrackedVersionsForRun()\n"
        module = _load_variant(f"patch_collectors._parse_once_acrobat_mutant_{n}", mutated,
                               _SCRIPTS / "patch_collectors" / "adobe_acrobat_community.py")
        if runs == 1:
            calls, _results, _seen = _collector_runs(module, 1, tmp)
            check(f"M{n} {label}: caught by T6 (reads={calls})", calls != 1)
        else:
            calls, _results, seen = _collector_runs(module, 2, tmp, changed_between=TRACKED + ["26.001.21900"])
            check(f"M{n} {label}: caught by T7 (reads={calls})", calls != 2 or not seen or seen[-1] == TRACKED)


def run() -> int:
    started = time.monotonic()
    _freeze_clock()
    with tempfile.TemporaryDirectory(prefix="parse-once-") as td:
        tmp = Path(td)
        real_path = acr.METHOD_HEALTH_PATH
        try:
            fx = _HealthFixture(tmp)
            acr.METHOD_HEALTH_PATH = fx.path
            for part in (part_a, part_ma):
                try:
                    part(fx)
                except Exception:
                    traceback.print_exc()
                    check(f"{part.__name__} ran to completion", False)
        finally:
            acr.METHOD_HEALTH_PATH = real_path
        for part in (part_t, part_mt):
            try:
                part(tmp)
            except Exception:
                traceback.print_exc()
                check(f"{part.__name__} ran to completion", False)
    print()
    print("=" * 60)
    total = _PASS + _FAIL
    print(f"({time.monotonic() - started:.1f} s)")
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for error in _ERRORS:
            print(f"  - {error}")
    print("=" * 60)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
