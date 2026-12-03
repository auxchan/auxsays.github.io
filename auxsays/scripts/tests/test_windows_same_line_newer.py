"""Windows 11 newer-release guidance stays on the reader's own servicing line (K5).

WHY. A superseded Windows 11 patch page never named a newer release: Windows was listed in
lib/evidence_overview.NEWER_NOTE_EXCLUDED_PRODUCTS while general "newer update available" links waited for
exact KB/build applicability checks. The approved rule is narrower than a general link: name a newer
release ONLY on the reader's own servicing line, and never present a different Windows train as though it
were a direct upgrade. Windows ships parallel lines on the same day -- 24H2 (26100.x), 25H2 (26200.x) and
26H2 (26300.x) take ONE KB as enablement-package lines of one branch, beside 23H2 (22631.x) and 26H1
(28000.x) -- so "the newest record" or "the newest record with this KB" is the wrong target on most pages.

WHAT IS PINNED.
  [L] one fixture shaped like November 2026: each line's reader gets that line's newest build (23H2 -> the
      23H2 out-of-band build, 24H2 -> 24H2, 25H2 -> 25H2 and never the same-KB, same-day 26H2 build, 26H2 ->
      26H2, 26H1 -> 26H1); the 24H2 reader whose KB moved on only on 25H2/26H2 gets NO target; across every
      reader no target is on another line.
  [B] the build-branch guard (SERVICING_LINE_PRODUCTS): a record labelled 25H2 whose build is on the 26300
      branch is never named for a 25H2 reader, and a reader with no build is named nothing (fail closed).
  [J] the shipped installedState (assets/js/auxsays.js, My Installed Versions), executed in node, gives the
      same targets on the well-formed fixture, so the page note and My Patch Stack cannot part.
  [P] the projection: a superseded Windows page's row carries the note (identity on its own line, the
      "Newer is not necessarily safer" caution first), the newest page of a line carries none, and a WAIT
      page's way forward is the newer-release note rather than the old "excluded product" lines.
  [C] the corpus: Windows pages carry the note, and every Windows target in this tree is on the reader's
      own line (one check per corpus property, so corpus growth cannot drift the governed count).

Needs node for [J] (CI has it); without it that check FAILS rather than skips.
Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_windows_same_line_newer.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
sys.path.insert(0, str(_AUX / "scripts"))

from lib import evidence_overview as eo  # noqa: E402
from lib import verdict_projection  # noqa: E402

JS = _AUX / "assets" / "js" / "auxsays.js"
WIN = "microsoft-windows-11"

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: object = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        _ERRORS.append(label)
        print(f"  FAIL  {label}" + (f"\n        {str(detail)[:600]}" if detail != "" else ""))


# --------------------------------------------------------------------------- fixtures

# (version, build, date, KB, update type): November 2026 as Microsoft shipped it. KB5132061 is one KB on
# three lines the same day; KB5132057 moved 25H2 and 26H2 on 11-19 but not 24H2.
NOVEMBER = [
    ("23H2", "22631.7654", "2026-10-26", "KB5134130", "2026-10 OOB"),
    ("23H2", "22631.7711", "2026-11-10", "KB5131087", "2026-11 B"),
    ("23H2", "22631.7714", "2026-11-13", "KB5136483", "2026-11 OOB"),
    ("24H2", "26100.9725", "2026-10-26", "KB5134133", "2026-10 OOB"),
    ("24H2", "26100.9974", "2026-11-10", "KB5132061", "2026-11 B"),
    ("25H2", "26200.9974", "2026-11-10", "KB5132061", "2026-11 B"),
    ("25H2", "26200.10075", "2026-11-19", "KB5132057", "2026-11 D"),
    ("26H2", "26300.9974", "2026-11-10", "KB5132061", "2026-11 B"),
    ("26H2", "26300.10075", "2026-11-19", "KB5132057", "2026-11 D"),
    ("26H1", "28000.3501", "2026-11-10", "KB5132059", "2026-11 B"),
    ("26H1", "28000.3620", "2026-11-19", "KB5132265", "2026-11 D"),
]


def record(version: str, build: str, date: str, kb: str = "", utype: str = "") -> dict:
    return {"update_entry": True, "product_id": WIN, "update_product": "Windows 11", "update_version": version,
            "target_build": build, "target_os_build": build, "target_kb": kb, "update_type": utype,
            "update_published_at": f"{date}T00:00:00Z", "update_status": "current",
            "update_source_name": "Microsoft",
            "update_source_url": "https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information",
            "permalink": f"/updates/microsoft/{WIN}/{version.lower()}/{build}/"}


def records(rows: list[tuple]) -> list[dict]:
    return [record(*r) for r in rows]


def py_targets(recs: list[dict]) -> dict[str, str | None]:
    """{build: the Python port's target build, or None} for a reader on every record."""
    pay = eo.product_payload(recs)
    out = {}
    for r in pay:
        t = eo.update_available(r, pay, split=False)
        out[eo._build(r)] = eo._build(t) if t else None
    return out


def payload_tuple(r: dict) -> list:
    """My Patch Stack's 14-slot record tuple, built from a record as updates/my-stack.md builds it."""
    return [eo._ver(r), eo._build(r), eo._date(r), str(r.get("permalink") or ""), 1 if eo._beta(r) else 0,
            "", 0, 0, "", 0, 0, eo._platform(r), "", eo._track(r)]


def js_targets(recs: list[dict]) -> dict[str, str | None] | None:
    """{build: the shipped installedState's UPDATE AVAILABLE target build, or None}; None without node."""
    node = shutil.which("node")
    if not node:
        return None
    pay = eo.product_payload(recs)
    product = {"id": WIN, "recs": [payload_tuple(r) for r in pay], "split": False}
    cases = [{"product": product, "entry": {"v": t[0], "b": t[1], "d": t[2], "u": t[3]}} for t in product["recs"]]
    src = JS.read_text(encoding="utf-8")
    start, end = src.index("const PATH_LIMIT"), src.index("const paintInstalledControls")
    probe = (src[start:end] + "\nconst CASES = " + json.dumps(cases) + ";\n"
             + "console.log(JSON.stringify(CASES.map((c) => {\n"
             + "  const info = installedState(c.entry, c.product);\n"
             + "  return info.state === 'UPDATE AVAILABLE' && info.latest ? info.latest[1] : null;\n"
             + "})));\n")
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "probe.js"
        path.write_text(probe, encoding="utf-8")
        proc = subprocess.run([node, str(path)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
    if proc.returncode != 0:
        raise AssertionError("node probe failed: " + (proc.stderr or "")[-400:])
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    return {c["entry"]["b"]: r for c, r in zip(cases, res)}


def off_line(recs: list[dict]) -> list[tuple]:
    """Every (reader, target) pair in which the target is on another line than the reader."""
    pay = eo.product_payload(recs)
    bad = []
    for r in pay:
        t = eo.update_available(r, pay, split=False)
        if t is not None and (eo._ver(t) != eo._ver(r)
                              or eo._build(t).split(".")[0] != eo._build(r).split(".")[0]):
            bad.append((eo._ver(r), eo._build(r), eo._ver(t), eo._build(t)))
    return bad


# --------------------------------------------------------------------------- run

def run() -> int:
    nov = records(NOVEMBER)
    py = py_targets(nov)

    print("[L] each line's reader gets its own line's newest build")
    check("L1 23H2: the November security build names the 23H2 out-of-band build, and that build names none",
          py.get("22631.7711") == "22631.7714" and py.get("22631.7714") is None, py)
    check("L2 24H2: the October out-of-band build names the 24H2 November build",
          py.get("26100.9725") == "26100.9974", py.get("26100.9725"))
    check("L3 SHARED KB: 24H2 26100.9974 gets NO target, although the KB it shares moved on to 26200.10075 and "
          "26300.10075 on the 25H2 and 26H2 lines",
          "26100.9974" in py and py["26100.9974"] is None, py.get("26100.9974"))
    check("L4 25H2: 26200.9974 names 26200.10075, never the same-day, same-KB 26300.10075",
          py.get("26200.9974") == "26200.10075", py.get("26200.9974"))
    check("L5 26H2: 26300.9974 names 26300.10075",
          py.get("26300.9974") == "26300.10075", py.get("26300.9974"))
    check("L6 26H1: 28000.3501 names 28000.3620", py.get("28000.3501") == "28000.3620", py.get("28000.3501"))
    check("L7 no reader in the fixture is pointed at another servicing line", not off_line(nov), off_line(nov))

    print("[B] the build-branch guard")
    mislabeled = nov + [record("25H2", "26300.10100", "2026-11-25", "KB0000001", "2026-11 OOB")]
    pay = eo.product_payload(mislabeled)
    t = eo.update_available(record("25H2", "26200.10075", "2026-11-19"), pay, split=False)
    check("B1 a record labelled 25H2 whose build is on the 26300 branch is never named for a 25H2 reader",
          "microsoft-windows-11" in eo.SERVICING_LINE_PRODUCTS and t is None, t and eo._build(t))
    check("B2 the guard is the servicing line, not the date: same version and branch is one line, another "
          "version or another branch is not, and a record with no build is on no line",
          eo.same_servicing_line(record("25H2", "26200.1", "2026-01-01"), record("25H2", "26200.2", "2026-02-01"))
          and not eo.same_servicing_line(record("25H2", "26200.1", "2026-01-01"),
                                         record("24H2", "26200.2", "2026-02-01"))
          and not eo.same_servicing_line(record("25H2", "26200.1", "2026-01-01"),
                                         record("25H2", "26300.2", "2026-02-01"))
          and not eo.same_servicing_line(record("25H2", "", "2026-01-01"), record("25H2", "", "2026-02-01")))

    print("[J] the shipped installedState agrees")
    js = js_targets(nov)
    check("J1 node runs the shipped installedState over the fixture and names the same target for every reader",
          js is not None and js == py, {"py": py, "js": js})

    print("[P] the projection")
    proj = eo.project(nov, {}, {}, [], {"schema_version": 1, "label_withheld_products": [], "assessments": []},
                      set())["pages"]
    sup = proj.get(verdict_projection.page_key(record("23H2", "22631.7711", "2026-11-10")), {})
    newest = proj.get(verdict_projection.page_key(record("23H2", "22631.7714", "2026-11-13")), {})
    lone = proj.get(verdict_projection.page_key(record("24H2", "26100.9974", "2026-11-10")), {})
    newer = sup.get("newer") or {}
    check("P1 the superseded 23H2 page carries a newer-release note naming the 23H2 build, caution first, and "
          "linking that build's own page",
          "Windows 11 23H2 (Build 22631.7714)" == newer.get("identity")
          and newer.get("caution") == eo.NEWER_NOT_SAFER
          and newer.get("url") == f"/updates/microsoft/{WIN}/23h2/22631.7714/"
          and eo.newer_printable(newer), newer)
    check("P2 the newest page of a line, and the 24H2 page whose KB moved on only elsewhere, carry no note",
          "newer" not in newest and "newer" not in lone, (newest.get("newer"), lone.get("newer")))
    wait_rec = record("23H2", "22631.7711", "2026-11-10")
    kind = eo.release_kind(wait_rec, sup, eo.product_payload(nov))
    check("P3 a WAIT page's way forward is the newer-release note, not the old excluded-product lines",
          kind == eo.NEXT_NEWER and WIN not in eo.NEWER_NOTE_EXCLUDED_PRODUCTS, kind)

    print("[C] the corpus")
    real_records, real_groups = verdict_projection.load_inputs(_AUX)
    win_recs = [r for r in real_records if str(r.get("product_id") or "").strip() == WIN]
    real_bad = off_line(win_recs)
    real_pay = eo.product_payload(win_recs)
    with_target = [r for r in real_pay if eo.update_available(r, real_pay, split=False) is not None]
    check(f"C1 over this tree no Windows target is on another servicing line ({len(real_pay)} dated records)",
          len(real_pay) > 50 and not real_bad, real_bad[:5])
    real_proj = eo.project(real_records, real_groups, {}, [], eo.load_reviewed(_AUX / "_data" / "evidence_presentation.yml"),
                           set(eo.split_products_from(_AUX)))["pages"]
    noted = [k for k, rw in real_proj.items() if k.startswith(WIN + "|") and "newer" in rw]
    check("C2 superseded Windows pages in this tree carry the note (one per record with a same-line target)",
          len(noted) > 10 and len(noted) == len(with_target), (len(noted), len(with_target)))

    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:  # noqa: BLE001 - an exception is a failure, never a skip
        traceback.print_exc()
        print(f"Results: {_PASS}/{_PASS + _FAIL + 1} passed, {_FAIL + 1} failed")
        sys.exit(1)
