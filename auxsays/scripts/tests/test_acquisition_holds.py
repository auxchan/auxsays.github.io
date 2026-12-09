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

    print("F  the public pages while held")
    include = (REPO / "auxsays" / "_includes" / "aux-product-signals.html").read_text(encoding="utf-8")
    code = re.sub(r"\{%-?\s*comment\s*-?%\}.*?\{%-?\s*endcomment\s*-?%\}", "", include, flags=re.S)
    held_branch = code[code.find("{%- if psi_hold -%}"):code.find("{%- else -%}", code.find("{%- if psi_hold -%}"))]
    check("F1 the notices card reads the hold before it reads any signal",
          0 <= code.find("site.data.acquisition_holds.holds[psi_mid]") < code.find("site.data.product_signals.signals"))
    check("F2 the held card lists no notice and says monitoring is paused pending permission",
          held_branch != "" and "psi_active" not in held_branch and "site.data.product_signals" not in held_branch
          and "notice monitoring paused" in held_branch and "psi_hold.public_status" in held_branch
          and "not shown" in held_branch and "This does not mean the app has no problems" in held_branch,
          held_branch[:300])
    check("F3 a hold whose `held` is anything but false counts as held in the template",
          "psi_hold_entry.held != false" in code and "blank" not in code)
    layout = (REPO / "auxsays" / "_layouts" / "aux-patch-product.html").read_text(encoding="utf-8")
    check("F4 the coverage sentence says notice monitoring is paused pending permission, not 'not checked yet'",
          "notice monitoring is paused pending permission" in layout
          and layout.find("{% if psi_cov_hold %}") < layout.find("they have not been checked yet"))
    vki = (REPO / "auxsays" / "_includes" / "aux-vendor-known-issues.html").read_text(encoding="utf-8")
    check("F5 the product-scope Vendor Known Issues card names what it covers (update-level lists), so it "
          "cannot contradict a product-level notice card",
          "official known-issues list for this product's tracked updates" in vki
          and "{% elsif vki_scope == 'product' %}No vendor known-issues list captured" in vki)
    mon = (REPO / "auxsays" / "_includes" / "monitoring-status.html").read_text(encoding="utf-8")
    check("F6 switched-off methods are one statement, each family once, with no 'last checked' date",
          "{%- if m_status2 == 'disabled' -%}" in mon and "unless mon_off_families contains m_family_key" in mon
          and mon.count('<span class="update-monitoring-method__id">Switched off</span>') == 1)

    total = RESULTS["pass"] + RESULTS["fail"]
    print("=" * 74)
    print(f"Results: {RESULTS['pass']}/{total} passed, {RESULTS['fail']} failed")
    print("=" * 74)
    return 0 if RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(run())
