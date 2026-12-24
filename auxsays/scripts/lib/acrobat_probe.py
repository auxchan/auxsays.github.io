"""Zero-request probe for the Acrobat community collector: how much of what a search returns is new.

WHY
---
Each Acrobat record costs a fixed 5 requests (1 searchToken, 3 Algolia queries of 8 hits, 1 getTopics of
at most 20 ids). Whether a wider page (more hits in the SAME 3 queries) or an unseen-first order could
add reports depends on two numbers nobody has measured: how many hits each query has in total (Algolia's
own `nbHits`), and how many of the ids a visit fetches were already read on an earlier visit. A record
revisited after its first visit re-reads the same posts, so its fetch can be all repeats.

WHAT
----
Everything here is computed from responses the collector ALREADY received and from files it can read;
it sends nothing, changes no order, no cap and no gate. Per record:

  nbhits             Algolia's `nbHits` for each query, in query order (None: failed or not stated)
  unique_ids         distinct topic ids in the hits received, all queries together
  fetched_ids        the ids sent to getTopics (the per-record cut of the above)
  seen_ids_in_fetched     fetched ids already read for this (product_id, version): a stored evidence row
                          (counted or not) or a rejection_ledger.yml entry for the same identity
  unseen_ids_available    ids in the hits received that are in neither store
  unseen_ids_fetched      fetched ids that are in neither store
  fetched_ids_dropped_prerelease  fetched ids whose opening post predates the release: dropped before any
                          gate, so never an evidence row or a ledger entry, and re-fetched on every visit
  fetched_ids_without_topic       fetched ids that reached no gate otherwise: getTopics returned nothing for
                          them (or failed), the topic had no URL or text, or its URL repeated another's
  unseen_ids_fetched_evaluated    unseen fetched ids that were handed to the gates: the new reports a visit
                          actually reads
  known_ids_in_fetched    fetched ids already seen OR dropped as pre-release (an opening-post date never
                          moves, so such an id can never be a report for this record)

READING IT (the B2 GO/STOP test). "Fetched ids already read" is `known_ids_in_fetched_total` over
`probe_fetched_ids_total`, not `seen_ids_in_fetched_total`: a reply-only match on an old thread is fetched
on every visit, dropped before the gates and stored nowhere, so `unseen_ids_fetched` counts it as new every
time. The unseen ids a visit really reads are `unseen_ids_fetched_evaluated`. `unseen_ids_available` covers
ids past the fetch cut too, whose topics were never fetched, so it cannot leave out their pre-release drops:
read it as an upper bound.

A topic id is the trailing number of the inSided topic URL (community.adobe.com/questions-9/<slug>-1561796),
the same id the search returns as `id` and getTopics answers with as `id` + `url`.

The seen sets are read once per identity, before that record's own evidence is written, so a record's
own new rows never count as "seen" for its own visit. Pure module: callers pass rows and paths.
"""
from __future__ import annotations

import os
import re
import statistics
import urllib.parse
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ADOBE_COMMUNITY_HOST = "community.adobe.com"
_TRAILING_ID = re.compile(r"-(\d+)$")

# Seen-id indexes parsed once per file state (path, mtime, size): both editions run in one process. The
# rejection ledger is written only after the collectors finish (run_patch_evidence_collection); the
# evidence file changes when a write-mode record appends, which is a new state and a new parse.
_FILE_CACHE: dict[tuple[str, int, int], dict[tuple[str, str], frozenset[int]]] = {}


def topic_id_from_url(url: Any) -> int | None:
    """The inSided topic id at the end of an Adobe Community topic URL; None for anything else (another
    host, the retired /t5 thread pages, a URL with no trailing id)."""
    text = str(url or "").strip()
    if not text:
        return None
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return None
    if (parts.hostname or "").lower() != ADOBE_COMMUNITY_HOST:
        return None
    path = parts.path.rstrip("/")
    if path.startswith("/t5/"):
        return None
    match = _TRAILING_ID.search(path.rsplit("/", 1)[-1])
    return int(match.group(1)) if match else None


def ids_by_identity(rows: Iterable[Mapping[str, Any]], product_ids: Iterable[str]) -> dict[tuple[str, str], frozenset[int]]:
    """{(product_id, update_version): topic ids} over `rows` for the named products only."""
    wanted = {str(p) for p in product_ids}
    out: dict[tuple[str, str], set[int]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        pid = str(row.get("product_id") or "").strip()
        if pid not in wanted:
            continue
        tid = topic_id_from_url(row.get("source_url"))
        if tid is None:
            continue
        out.setdefault((pid, str(row.get("update_version") or "").strip()), set()).add(tid)
    return {key: frozenset(ids) for key, ids in out.items()}


def ids_from_file(path: Path, product_ids: Iterable[str], loader: Any) -> dict[tuple[str, str], frozenset[int]]:
    """`ids_by_identity` over the rows `loader(path)` returns (the evidence file, the rejection ledger),
    parsed at most once per file state (path, mtime, size), so Pro and Reader share one parse of a file
    neither has written. A missing file has no rows."""
    path = Path(path)
    try:
        st = os.stat(path)
    except OSError:
        return {}
    products = tuple(sorted(str(p) for p in product_ids))
    key = (f"{path.resolve()}|{','.join(products)}", st.st_mtime_ns, st.st_size)
    if key not in _FILE_CACHE:
        if len(_FILE_CACHE) >= 4:  # a rewritten file replaces its old state; keep the cache small
            _FILE_CACHE.clear()
        _FILE_CACHE[key] = ids_by_identity(loader(path), products)
    return _FILE_CACHE[key]


def topic_id_of(topic: Any) -> int | None:
    """The id of one getTopics record: its `id` (int or digit string), else the id in its `url`."""
    if not isinstance(topic, Mapping):
        return None
    raw = topic.get("id")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return topic_id_from_url(topic.get("url"))


def nbhits_of(data: Any) -> int | None:
    """Algolia's `nbHits` from one query response, or None when it is absent or not a count."""
    if not isinstance(data, Mapping):
        return None
    value = data.get("nbHits")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def record_probe(version: str, nbhits: Sequence[int | None], found: Sequence[int], fetched: Sequence[int],
                 evidence_seen: frozenset[int] | set[int], ledger_seen: frozenset[int] | set[int], *,
                 evaluated: Iterable[int] = (), prerelease: Iterable[int] = ()) -> dict[str, Any]:
    """One record's probe, from what its search returned, what became of each fetched topic (handed to the
    gates, or dropped as pre-release) and the two seen sets for its identity."""
    found_u = list(dict.fromkeys(found))
    fetched_u = list(dict.fromkeys(fetched))
    seen = set(evidence_seen) | set(ledger_seen)
    evaluated_s, prerelease_s = set(evaluated), set(prerelease) - set(evaluated)
    return {
        "version": str(version),
        "nbhits": [n if isinstance(n, int) and not isinstance(n, bool) else None for n in nbhits],
        "unique_ids": len(found_u),
        "fetched_ids": len(fetched_u),
        "seen_ids_in_fetched": sum(1 for t in fetched_u if t in seen),
        "seen_ids_in_fetched_evidence": sum(1 for t in fetched_u if t in evidence_seen),
        "seen_ids_in_fetched_ledger_only": sum(1 for t in fetched_u if t in ledger_seen and t not in evidence_seen),
        "unseen_ids_available": sum(1 for t in found_u if t not in seen),
        "unseen_ids_fetched": sum(1 for t in fetched_u if t not in seen),
        "fetched_ids_dropped_prerelease": sum(1 for t in fetched_u if t in prerelease_s),
        "fetched_ids_without_topic": sum(1 for t in fetched_u if t not in evaluated_s and t not in prerelease_s),
        "unseen_ids_fetched_evaluated": sum(1 for t in fetched_u if t not in seen and t in evaluated_s),
        "known_ids_in_fetched": sum(1 for t in fetched_u if t in seen or t in prerelease_s),
    }


def run_fields(probes: Sequence[Mapping[str, Any]], hits_per_page: int) -> dict[str, Any]:
    """The run-level fields for the `acrobat_coverage` line. Every value is a scalar or a flat
    {str: int} map, the only shapes runtime_budget.emit logs. Per-record maps are keyed by version; a
    version probed twice in one edition-run keeps both entries (the second as `<version>~2`)."""
    by_query: dict[str, int] = {}
    per_record: dict[str, dict[str, int]] = {name: {} for name in (
        "probe_unique_ids", "probe_fetched_ids", "seen_ids_in_fetched", "unseen_ids_available",
        "unseen_ids_fetched", "fetched_ids_dropped_prerelease", "fetched_ids_without_topic",
        "known_ids_in_fetched")}
    visits: dict[str, int] = {}
    stated: list[int] = []
    missing = 0
    over_page = 0
    for probe in probes:
        version = str(probe.get("version") or "")
        visits[version] = visits.get(version, 0) + 1
        if visits[version] > 1:
            version = f"{version}~{visits[version]}"
        values = list(probe.get("nbhits") or ())
        for i, n in enumerate(values, start=1):
            if n is None:
                missing += 1
                continue
            by_query[f"{version}#{i}"] = int(n)
            stated.append(int(n))
        if any(n is not None and n > hits_per_page for n in values):
            over_page += 1
        per_record["probe_unique_ids"][version] = int(probe.get("unique_ids") or 0)
        per_record["probe_fetched_ids"][version] = int(probe.get("fetched_ids") or 0)
        for name in ("seen_ids_in_fetched", "unseen_ids_available", "unseen_ids_fetched",
                     "fetched_ids_dropped_prerelease", "fetched_ids_without_topic", "known_ids_in_fetched"):
            per_record[name][version] = int(probe.get(name) or 0)
    fields: dict[str, Any] = {
        "probe_records": len(probes),
        "probe_hits_per_page": int(hits_per_page),
        "probe_nbhits_by_query": by_query,
        "probe_queries_without_nbhits": missing,
        "probe_nbhits_median": statistics.median(stated) if stated else None,
        "probe_records_nbhits_over_hits_per_page": over_page,
        **per_record,
    }
    for name in ("unique_ids", "fetched_ids", "seen_ids_in_fetched", "seen_ids_in_fetched_evidence",
                 "seen_ids_in_fetched_ledger_only", "unseen_ids_available", "unseen_ids_fetched",
                 "fetched_ids_dropped_prerelease", "fetched_ids_without_topic", "unseen_ids_fetched_evaluated",
                 "known_ids_in_fetched"):
        total = sum(int(p.get(name) or 0) for p in probes)
        fields[f"probe_{name}_total" if name in ("unique_ids", "fetched_ids") else f"{name}_total"] = total
    return fields
