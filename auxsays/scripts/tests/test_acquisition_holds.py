#!/usr/bin/env python3
"""Acquisition holds: a held method makes NO request on any route that can run it.

The hold is data (auxsays/_data/acquisition_holds.yml) read by lib/acquisition_holds.py. These checks
EXECUTE the real workflow step (its `run:` script, extracted from patch-ingest.yml and run by bash) and
the real collector as a bare script, in a scratch copy of the tree, under a socket guard that records
and refuses every connection attempt. A control run with the hold lifted must hit the guard, so a
guard that saw nothing is not mistaken for a hold that worked.

    python auxsays/scripts/tests/test_acquisition_holds.py
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parents[1]
REPO = SCRIPTS.parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from lib import acquisition_holds as ah  # noqa: E402
from lib import acquisition_methods as am  # noqa: E402
from lib import product_signals as ps  # noqa: E402

WORKFLOWS = REPO / ".github" / "workflows"
PATCH_INGEST = WORKFLOWS / "patch-ingest.yml"
COLLECTOR = "collect_product_signals.py"
FIXTURE = SCRIPTS / "tests" / "fixtures" / "product_signals_elgato"

RESULTS = {"pass": 0, "fail": 0}

GUARD = '''
import os, socket
_LOG = os.environ.get("AUX_NET_LOG", "")
def _refuse(*args, **kwargs):
    if _LOG:
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(repr(args[:2]) + "\\n")
    raise OSError("network refused by the acquisition-hold test guard")
socket.socket.connect = _refuse
socket.socket.connect_ex = _refuse
socket.create_connection = _refuse
socket.getaddrinfo = _refuse
'''


def check(label: str, condition: bool, detail: object = "") -> None:
    if condition:
        RESULTS["pass"] += 1
        print(f"  PASS  {label}")
    else:
        RESULTS["fail"] += 1
        print(f"  FAIL  {label}  -- {detail}")


def _bash() -> str:
    """bash that runs this host's python (on Windows, Git's bash, never the WSL launcher)."""
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            for cand in (Path(git).resolve().parents[1] / "bin" / "bash.exe",
                         Path(git).resolve().parents[1] / "usr" / "bin" / "bash.exe"):
                if cand.exists():
                    return str(cand)
    return shutil.which("bash") or ""


def workflow_steps() -> list[tuple[str, dict]]:
    out = []
    for wf in sorted(WORKFLOWS.glob("*.y*ml")):
        doc = yaml.safe_load(wf.read_text(encoding="utf-8")) or {}
        for job in (doc.get("jobs") or {}).values():
            for step in (job or {}).get("steps") or []:
                if isinstance(step, dict):
                    out.append((wf.name, step))
    return out


def step_by_id(step_id: str) -> dict:
    return next(s for name, s in workflow_steps() if name == PATCH_INGEST.name and s.get("id") == step_id)


class Tree:
    """A scratch copy of what the collector needs: scripts/collect_product_signals.py, scripts/lib,
    _data/product_signals.yml and _data/acquisition_holds.yml, plus the socket guard."""

    def __init__(self, holds_text: str | None):
        self.root = Path(tempfile.mkdtemp(prefix="aux_holds_"))
        aux = self.root / "auxsays"
        (aux / "scripts").mkdir(parents=True)
        shutil.copy2(SCRIPTS / COLLECTOR, aux / "scripts" / COLLECTOR)
        shutil.copytree(SCRIPTS / "lib", aux / "scripts" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (aux / "_data").mkdir()
        # The stored check is AGED, so the collector's own "checked recently, skip" rule cannot stand
        # in for the hold: in this tree the hold is the only thing between the step and the network.
        stored = (REPO / ps.SIGNALS_PATH).read_text(encoding="utf-8")
        aged = re.sub(r"(?m)^(\s+checked_at:\s*)'[^']*'", r"\1'2020-01-01T00:00:00Z'", stored)
        assert aged != stored, "the stored signals file carries no checked_at to age"
        (aux / "_data" / "product_signals.yml").write_text(aged, encoding="utf-8", newline="\n")
        if holds_text is not None:
            (aux / "_data" / "acquisition_holds.yml").write_text(holds_text, encoding="utf-8")
        (self.root / "guard").mkdir()
        (self.root / "guard" / "sitecustomize.py").write_text(GUARD, encoding="utf-8")
        self.net_log = self.root / "net.log"
        self.gh_output = self.root / "gh_output.txt"
        self.signals = aux / "_data" / "product_signals.yml"
        self.before = self.signals.read_bytes()

    def env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        env.update(PYTHONPATH=str(self.root / "guard"), AUX_NET_LOG=str(self.net_log),
                   GITHUB_OUTPUT=str(self.gh_output), PYTHONDONTWRITEBYTECODE="1")
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        return env

    def run_step(self, script: str) -> subprocess.CompletedProcess:
        return subprocess.run([_bash(), "-c", script], cwd=self.root, env=self.env(),
                              capture_output=True, text=True, timeout=300)

    def run_script(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.root / "auxsays" / "scripts" / COLLECTOR), *argv],
                              cwd=self.root, env=self.env(), capture_output=True, text=True, timeout=300)

    def attempts(self) -> int:
        return len(self.net_log.read_text(encoding="utf-8").splitlines()) if self.net_log.exists() else 0

    def output(self) -> str:
        return self.gh_output.read_text(encoding="utf-8") if self.gh_output.exists() else ""

    def unchanged(self) -> bool:
        return self.signals.read_bytes() == self.before

    def close(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


AUX = REPO / "auxsays"
HELD_MID = "elgato_help_center_issue_notice_listing"
NOTICE_TITLE = "Fixture notice: capture stutters after a driver update"
NOTICE_URL = "https://help.example.test/fixture-notice-4k"
SIGNALS_FIXTURE = {
    "sources": [{"source_id": "elgato-help-center", "vendor": "Elgato", "source_name": "Elgato Help Center",
                 "kind": "vendor_issue_notice", "products": ["elgato-4k-capture-utility"],
                 "health": {"method_id": HELD_MID, "status": "success", "checked_at": "2026-12-09T06:00:00Z"}}],
    "signals": [{"signal_id": "fixture:1", "product_id": "elgato-4k-capture-utility", "state": "active",
                 "kind": "vendor_issue_notice", "version_scope": "product", "named_version": "",
                 "title": NOTICE_TITLE, "source_url": NOTICE_URL, "source_published_at": "2025-12-22T21:42:45Z",
                 "source_edited_at": "2025-12-22T21:42:45Z"}],
}
HOLD_STATES = {
    "held": {"holds": {HELD_MID: {"held": True, "public_status": "Elgato notice monitoring is paused pending permission."}}},
    "lifted": {"holds": {HELD_MID: {"held": False, "public_status": "Elgato notice monitoring is paused pending permission."}}},
    # an entry that names the method but has no `held` key at all must still hold
    "no_held_key": {"holds": {HELD_MID: {"since": "2026-12-09", "reason": "permission_pending"}}},
}


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _renderer():
    """The ruby + liquid harness the known-issue suite already uses (CI pins liquid 4.0.4)."""
    tests_dir = str(SCRIPTS / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    import test_official_notes_known_issue as harness  # noqa: E402
    return harness.render_many


def _monitoring_row(method_id: str, status: str) -> dict:
    return {"product_id": "fixture-product", "update_version": "1.0", "target_build": "", "method_id": method_id,
            "source_type": method_id, "status": status, "last_run": "2026-12-08T00:00:00Z"}


def render_public_pages() -> None:
    """F: RENDER the shipped templates with the liquid gem. A string search of the template source
    cannot see a deleted assignment or an inverted condition; the rendered page can. No ruby or no
    liquid is a FAIL, never a skip: these are the only guarantees that the held pages say what they say."""
    print("F  the public pages while held (rendered with the liquid gem)")
    includes = str(AUX / "_includes")
    layout = (AUX / "_layouts" / "aux-patch-product.html").read_text(encoding="utf-8")
    # the shipped Coverage element itself, rendered whole (other elements also carry the attribute)
    cov_line = next((ln for ln in layout.splitlines()
                     if "data-coverage-prose><strong>Coverage:</strong>" in ln), "")
    sig_call = "{% include aux-product-signals.html product_id=page.product_id %}"
    mon_call = ("{% include monitoring-status.html mode='full' product_id=page.product_id version=page.version "
                "target_build=page.target_build published_at=page.published_at report_count=page.report_count %}")
    mon_page = {"product_id": "fixture-product", "version": "1.0", "target_build": "",
                "published_at": "2026-12-01T00:00:00Z", "report_count": 0}
    mon_sets = {
        # three routes of one switched-off family beside one family that ran
        "one_family_off": [_monitoring_row("adobe_community_algolia_search", "success"),
                           _monitoring_row("reddit_search", "disabled"),
                           _monitoring_row("reddit_listing", "disabled"),
                           _monitoring_row("reddit_recheck", "disabled")],
        # a family with a route that ran AND a retired route, beside a wholly switched-off family
        "ran_and_retired": [_monitoring_row("adobe_community_algolia_search", "success"),
                            _monitoring_row("adobe_community_search", "disabled"),
                            _monitoring_row("creativecow_search", "disabled")],
        # every switched-off route belongs to a family that ran
        "none_off_only": [_monitoring_row("adobe_community_algolia_search", "success"),
                          _monitoring_row("adobe_community_search", "disabled")],
    }
    order: list[tuple[str, str]] = []
    cases: list[dict] = []
    for state, holds in HOLD_STATES.items():
        site = {"time": "2026-12-09T12:00:00Z", "data": {"product_signals": SIGNALS_FIXTURE, "acquisition_holds": holds}}
        for kind, template in (("signals", sig_call), ("coverage", cov_line)):
            order.append((kind, state))
            cases.append({"template": template, "page": {"product_id": "elgato-4k-capture-utility"},
                          "site": site, "includes": includes})
    for name, rows in mon_sets.items():
        order.append(("monitoring", name))
        cases.append({"template": mon_call, "page": mon_page, "includes": includes,
                      "site": {"time": "2026-12-09T12:00:00Z", "data": {"evidence_method_health": {"methods": rows}}}})
    try:
        out = _renderer()(cases) if cov_line else None
    except Exception as exc:  # noqa: BLE001 -- an unusable harness is a failure, reported as one
        out, err = None, repr(exc)
    else:
        err = "ruby/liquid unavailable" if out is None else ""
    if not cov_line:
        err = "no data-coverage-prose line in _layouts/aux-patch-product.html"
    r = dict(zip(order, out or []))
    bad = [k for k, v in r.items() if v.startswith("RENDER-ERROR")]
    if out is None or bad:
        why = err or f"render errors: {[(k, r[k][:200]) for k in bad]}"
        for n in range(1, 10):
            check(f"F{n} could not render the public pages: {why}", False,
                  "install ruby and the liquid gem (CI pins liquid 4.0.4)")
        return

    def notices_hidden(html: str) -> bool:
        t = _text(html)
        return (NOTICE_TITLE not in html and NOTICE_URL not in html and "active notice" not in t
                and "paused pending permission" in t and "not shown" in t
                and "This does not mean the app has no problems" in t)

    sig_held, sig_lifted, sig_nokey = (r[("signals", s)] for s in HOLD_STATES)
    check("F1 a held Elgato page lists no captured notice and says monitoring is paused pending permission",
          notices_hidden(sig_held), _text(sig_held)[:300])
    check("F2 control: with the hold lifted the same data lists the notice (the render is not vacuous)",
          NOTICE_TITLE in sig_lifted and "1 active notice from Elgato" in _text(sig_lifted)
          and "paused" not in _text(sig_lifted), _text(sig_lifted)[:300])
    check("F3 a hold entry with no `held` key holds: no notice, paused pending permission",
          notices_hidden(sig_nokey), _text(sig_nokey)[:300])

    held_says = "Elgato notice monitoring is paused pending permission"
    unheld_says = "only Elgato's own issue notices are checked"
    cov_held, cov_lifted, cov_nokey = (_text(r[("coverage", s)]) for s in HOLD_STATES)
    check("F4 the held coverage line says notice monitoring is paused, never that notices are checked",
          held_says in cov_held and unheld_says not in cov_held, cov_held[-300:])
    check("F5 control: with the hold lifted the coverage line says the notices are checked",
          unheld_says in cov_lifted and "paused" not in cov_lifted, cov_lifted[-300:])
    check("F6 a hold entry with no `held` key holds on the coverage line too",
          held_says in cov_nokey and unheld_says not in cov_nokey, cov_nokey[-300:])

    def off_items(html: str) -> list[str]:
        return [_text(li) for li in re.findall(r"<li class=\"[^\"]*\">.*?</li>", html, flags=re.S)
                if "Switched off" in _text(li)]

    one = r[("monitoring", "one_family_off")]
    one_off = off_items(one)
    check("F7 three switched-off routes of one family are ONE statement naming the family once, undated",
          len(one_off) == 1 and one_off[0] == "Switched off Methods not run for: Reddit"
          and _text(one).count("Reddit") == 1 and "Method disabled" not in one
          and "Adobe Support Community Completed" in _text(one), (one_off, _text(one)[-400:]))
    both = r[("monitoring", "ran_and_retired")]
    both_off = off_items(both)
    check("F8 a family with a route that ran is never also listed as not run; a wholly switched-off family is",
          len(both_off) == 1 and both_off[0] == "Switched off Methods not run for: Creative COW forum"
          and _text(both).count("Adobe Support Community") == 1, (both_off, _text(both)[-400:]))
    none = r[("monitoring", "none_off_only")]
    check("F9 when every switched-off route's family ran, no 'Switched off' line is printed",
          off_items(none) == [] and "Switched off" not in none and "Adobe Support Community Completed" in _text(none),
          _text(none)[-400:])


def run() -> int:
    holds_text = ah.HOLDS_PATH.read_text(encoding="utf-8")
    lifted_text = re.sub(r"(?m)^(\s+held:\s*)true\s*$", r"\1false", holds_text)

    print("A  the switch")
    check("A1 the committed holds file is sound", ah.validate() == [], ah.validate())
    hold = ah.hold_for(ps.METHOD_ID)
    check("A2 the Help Center notice listing is held, pending permission",
          bool(hold) and hold.get("reason") == "permission_pending", hold)
    check("A3 the hold carries the public sentence the product pages print",
          "paused pending permission" in str((hold or {}).get("public_status")), hold)
    entry = am.by_id(ps.METHOD_ID) or {}
    check("A4 the registry records the method as switched off, rights unresolved, never re-probed",
          entry.get("status") == "disabled" and entry.get("rights_status") == "unresolved"
          and bool(am.reprobe_refusal(ps.METHOD_ID)), entry.get("status"))

    print("B  fail closed")
    tmp = Path(tempfile.mkdtemp(prefix="aux_holds_unit_"))
    try:
        missing = tmp / "missing.yml"
        bad = tmp / "bad.yml"
        bad.write_text("holds: [unclosed\n", encoding="utf-8")
        not_map = tmp / "notmap.yml"
        not_map.write_text("holds: []\n", encoding="utf-8")
        stringy = tmp / "stringy.yml"
        stringy.write_text(f"holds:\n  {ps.METHOD_ID}:\n    held: 'no'\n", encoding="utf-8")
        other = tmp / "other.yml"
        other.write_text("holds:\n  some_other_method:\n    held: true\n", encoding="utf-8")
        lifted = tmp / "lifted.yml"
        lifted.write_text(lifted_text, encoding="utf-8")
        check("B1 a missing holds file is a hold", bool(ah.hold_for(ps.METHOD_ID, missing)))
        check("B2 an unparseable holds file is a hold", bool(ah.hold_for(ps.METHOD_ID, bad)))
        check("B3 a holds file without a `holds` mapping is a hold", bool(ah.hold_for(ps.METHOD_ID, not_map)))
        check("B4 `held: 'no'` (not literally false) is a hold", bool(ah.hold_for(ps.METHOD_ID, stringy)))
        check("B5 a method with no entry in a sound file is not held",
              ah.hold_for(ps.METHOD_ID, other) is None)
        check("B6 only `held: false` lifts the hold", ah.hold_for(ps.METHOD_ID, lifted) is None
              and lifted_text != holds_text)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("C  every route into the collector")
    invocations = []
    for name, step in workflow_steps():
        script = str(step.get("run") or "")
        for line in script.splitlines():
            if COLLECTOR in line.split("#", 1)[0]:
                invocations.append((name, step.get("id") or step.get("name"), line.strip()))
    live = sorted({(n, sid) for n, sid, line in invocations if "--check" not in line})
    check("C1 one workflow step runs the collector's live path: patch-ingest `product_signals`",
          live == [(PATCH_INGEST.name, "product_signals")], live)
    check("C2 every other invocation is the offline file check",
          all("--check" in line for n, sid, line in invocations if (n, sid) not in live) and len(invocations) >= 2,
          invocations)
    live_step = step_by_id("product_signals")
    check("C3 the live step reads no dispatch input, so the routine, manual and recovery routes run the "
          "same script and meet the same hold", "inputs" not in str(live_step.get("run")), live_step.get("run"))
    allowed = [line for _, step in workflow_steps() for line in str(step.get("run") or "").splitlines()
               if "acquisition_holds" in line]
    check("C4 no workflow step names the holds file, so no run can write or commit it", not allowed, allowed)

    print("D  the real step, executed, while held")
    bash = _bash()
    check("D0 bash is available to execute the workflow step", bool(bash))
    if bash:
        tree = Tree(holds_text)
        try:
            proc = tree.run_step(str(live_step["run"]))
            check("D1 the held step exits 0 and reports status=ok (the run stays green, records still ship)",
                  proc.returncode == 0 and "status=ok" in tree.output(),
                  (proc.returncode, tree.output(), proc.stderr[-400:]))
            check("D2 the held step made ZERO connection attempts", tree.attempts() == 0, tree.attempts())
            check("D3 the held step left the signals file byte-identical", tree.unchanged())
            check("D4 the step log says the method is on hold", "is on hold" in proc.stdout, proc.stdout[-400:])
            check_proc = tree.run_step(str(step_by_id("product_signals_check")["run"]))
            check("D5 the pre-commit file check still passes on the kept file, offline",
                  check_proc.returncode == 0 and tree.output().count("status=ok") == 2 and tree.attempts() == 0,
                  (check_proc.returncode, tree.output(), check_proc.stdout[-300:]))
        finally:
            tree.close()

        tree = Tree(lifted_text)
        try:
            proc = tree.run_step(str(live_step["run"]))
            check("D6 CONTROL: the same step with the hold lifted reaches the network (the guard sees it)",
                  tree.attempts() > 0, (tree.attempts(), proc.stdout[-300:]))
        finally:
            tree.close()

        tree = Tree(None)
        try:
            proc = tree.run_step(str(live_step["run"]))
            check("D7 with the holds file missing the step still fetches nothing (fail closed)",
                  proc.returncode == 0 and tree.attempts() == 0 and tree.unchanged(),
                  (proc.returncode, tree.attempts()))
        finally:
            tree.close()

    print("E  the collector as a bare script, every live argument shape, while held")
    tree = Tree(holds_text)
    try:
        for argv in ([], ["--write"], ["--write", "--min-interval-hours", "0"], ["--max-pages", "1"],
                     ["--write", "--now", "2027-06-01T00:00:00Z"]):
            proc = tree.run_script(*argv)
            check(f"E {' '.join(argv) or '(no args)'}: exit 0, zero connections, file unchanged",
                  proc.returncode == 0 and tree.attempts() == 0 and tree.unchanged(),
                  (proc.returncode, tree.attempts(), proc.stderr[-300:]))
        if FIXTURE.is_dir():
            out = tree.root / "fixture_out.yml"
            proc = tree.run_script("--fixture-dir", str(FIXTURE), "--now", "2026-12-09T00:00:00Z",
                                   "--write", "--output", str(out))
            check("E6 offline fixture proofs still run while held (no network, separate output)",
                  proc.returncode == 0 and out.exists() and tree.attempts() == 0 and tree.unchanged(),
                  (proc.returncode, proc.stdout[-300:], proc.stderr[-300:]))
    finally:
        tree.close()

    render_public_pages()
    vki = (REPO / "auxsays" / "_includes" / "aux-vendor-known-issues.html").read_text(encoding="utf-8")
    check("F10 the product-scope Vendor Known Issues card names what it covers (update-level lists), so it "
          "cannot contradict a product-level notice card",
          "official known-issues list for this product's tracked updates" in vki
          and "{% elsif vki_scope == 'product' %}No vendor known-issues list captured" in vki)

    total = RESULTS["pass"] + RESULTS["fail"]
    print("=" * 74)
    print(f"Results: {RESULTS['pass']}/{total} passed, {RESULTS['fail']} failed")
    print("=" * 74)
    return 0 if RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(run())
