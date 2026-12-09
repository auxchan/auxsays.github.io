#!/usr/bin/env python3
"""Product-level issue signals, the Elgato Help Center pilot (docs/PRODUCT_LEVEL_SIGNALS_CONTRACT.md).

Offline and deterministic. The fixture (fixtures/product_signals_elgato/page01-02.json) is twenty REAL
article objects from Elgato's Help Center listing of 2026-12-09, unedited except that bodies (never
read) and staff/segment ids are dropped. Every write goes to a temporary directory.

What is pinned:
  * which articles are vendor issue notices, and which are not (other products, standing
    troubleshooting pages, release notes, titles naming no app);
  * the contract: never counted, never a verdict input, vendor-confirmed but not a regression, a version
    only when the title names the app's own version, source-native timestamps, one signal per article;
  * the lifecycle: resolved by title, retitled, withdrawn only on a COMPLETE listing, expired past the
    freshness window, pruned after the retention window;
  * honest health: blocked / broken / partial are never success, and keep what they cannot see; a
    listing whose rows lost the fields a notice needs is broken and closes nothing; an old success is
    not current;
  * the wiring: the workflow step is fail-soft and committed by the writeback, a file failing its check
    is restored before the writeback (records still ship, the run turns red), a repeated result is not
    rewritten until it grows stale, the registry entry, the coverage assessment, the product-page include.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parents[1]
REPO = SCRIPTS.parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import collect_product_signals as cps  # noqa: E402
from lib import acquisition_methods as am  # noqa: E402
from lib import method_routing  # noqa: E402
from lib import product_signals as ps  # noqa: E402

FIXTURE = SCRIPTS / "tests" / "fixtures" / "product_signals_elgato"
NOW = datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc)
FOURK = "elgato-help-center:42179718413585"

RESULTS = {"pass": 0, "fail": 0}


def check(label: str, condition: bool, detail: object = "") -> None:
    if condition:
        RESULTS["pass"] += 1
        print(f"  PASS  {label}")
    else:
        RESULTS["fail"] += 1
        print(f"  FAIL  {label}  -- {detail}")


def articles() -> list[dict]:
    rows: list[dict] = []
    for page in sorted(FIXTURE.glob("page*.json")):
        rows.extend(json.loads(page.read_text(encoding="utf-8"))["articles"])
    return rows


def pages_from(payloads):
    for payload in payloads:
        if isinstance(payload, str):
            yield None, payload
            return
        yield payload, ""


def fixture_payloads() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURE.glob("page*.json"))]


def run_collect(payloads, previous=None, now=NOW, max_pages=ps.MAX_PAGES):
    return cps.collect(pages_from(payloads), now, previous or ps.empty_document(), max_pages)


def by_title(rows: list[dict], fragment: str) -> dict:
    return next(a for a in rows if fragment in a["title"])


def _with_health(doc: dict, **fields) -> dict:
    out = copy.deepcopy(doc)
    out["sources"][0]["health"].update(fields)
    return out


def _assess():
    import assess_coverage  # noqa: PLC0415
    return assess_coverage


def run() -> int:
    print("=" * 74)
    print("Product-level issue signals: Elgato Help Center pilot")
    print("=" * 74)
    arts = articles()
    check("P0 the fixture holds the 20 real articles (this suite is not vacuous)", len(arts) == 20, len(arts))

    # ---- classification ---------------------------------------------------------------------
    classified = {a["title"]: ps.classify_article(a) for a in arts}
    notices = {t: c for t, c in classified.items() if c}
    check("P1 exactly two vendor issue notices among the 20 articles",
          sorted(c["product_id"] for c in notices.values()) == ["elgato-4k-capture-utility", "elgato-wave-link"],
          sorted(notices))
    fourk = classified["Recording Issue with 4K Capture Utility and NVIDIA Drivers Version 591.44 and Newer"] or {}
    wave = classified["Wave Link 3.0 — Discord Screensharing Audio Echo Issues"] or {}
    check("P2 NVIDIA's 591.44 is not carried as the app's version: the 4K Capture Utility notice stays product-scoped",
          fourk.get("version_scope") == "product" and fourk.get("named_version") == "", fourk)
    check("P3 a version written right after the app's name is carried (Wave Link 3.0)",
          wave.get("version_scope") == "named_version" and wave.get("named_version") == "3.0", wave)
    vetoed = ["Network Dock for Stream Deck", "Stream Deck Mobile", "Plugin Not Working", "Slack Plugin"]
    check("P4 another product whose name contains a tracked phrase is never attributed to the app",
          all(classified[by_title(arts, v)["title"]] is None for v in vetoed),
          [v for v in vetoed if classified[by_title(arts, v)["title"]]])
    standing = ["Disable Audio Enhancements", "Frame Rate or Resolution Not Supported", "USB communication issue",
                "Elgato Software Issues (Crashing/Freezing)"]
    check("P5 a standing troubleshooting page (no version, no update in its title) is not a notice",
          all(classified[by_title(arts, s)["title"]] is None for s in standing))
    nonnotice = ["8.0 Release Notes", "3.5 (Windows) Release Notes", "Camera Hub 2.3 Release Notes",
                 "8.0 Beta Changelog", "Initial Setup", "How to fix Waiting for OBS"]
    check("P6 release notes, changelogs, set-up and how-to pages are never notices",
          all(classified[by_title(arts, s)["title"]] is None for s in nonnotice))
    check("P7 a change-tied problem whose title names no tracked app is not attributed (the Camera Hub limit)",
          classified[by_title(arts, "macOS 27 Golden Gate")["title"]] is None
          and classified[by_title(arts, "Nintendo Switch 2")["title"]] is None)
    check("P8 every notice is vendor-confirmed, not a regression, never counted, never a verdict input",
          all(c["confirmation"] == "vendor_confirmed" and c["regression"] == "not_established"
              and c["counted"] is False and c["affects_verdict"] is False for c in notices.values()))
    raw = by_title(arts, "Recording Issue with 4K")
    check("P9 timestamps are the source's own: published = created_at, fresh_until = edited_at + 365 days",
          fourk.get("source_published_at") == raw["created_at"]
          and fourk.get("source_edited_at") == raw["edited_at"]
          and fourk.get("fresh_until") == ps.iso(ps._parse_ts(raw["edited_at"]) + timedelta(days=365)), fourk)
    check("P10 the signal links the vendor's own article and is keyed by its article id",
          fourk.get("source_url") == raw["html_url"] and fourk.get("signal_id") == f"elgato-help-center:{raw['id']}")
    drafted = dict(raw, draft=True)
    check("P11 a draft article is never a notice", ps.classify_article(drafted) is None)

    # ---- a full run over the fixture -----------------------------------------------------------
    doc, summary = run_collect(fixture_payloads())
    check("P12 a complete two-page listing is `success` with 2 requests, 20 articles and 2 active signals",
          summary == {"status": "success", "requests": 2, "pages": 2, "articles": 20, "usable": 20,
                      "complete": True, "signals": 2, "active": 2, "error": ""}, summary)
    check("P13 the run's document satisfies every contract rule", ps.validate_document(doc) == [],
          ps.validate_document(doc))
    again, _ = run_collect(fixture_payloads(), previous=doc, now=NOW + timedelta(days=1))
    first = {r["signal_id"]: r["first_seen_at"] for r in doc["signals"]}
    check("P14 a second run keeps one signal per article and its first-seen time",
          len(again["signals"]) == 2 and all(r["first_seen_at"] == first[r["signal_id"]] for r in again["signals"]),
          again["signals"])
    doubled = fixture_payloads()
    doubled[1]["articles"].append(copy.deepcopy(raw))
    dup_doc, _ = run_collect(doubled)
    check("P15 the same article listed twice is one signal", len(dup_doc["signals"]) == 2, len(dup_doc["signals"]))

    # ---- lifecycle -----------------------------------------------------------------------------
    gone = fixture_payloads()
    for page in gone:
        page["articles"] = [a for a in page["articles"] if a["id"] != raw["id"]]
    withdrawn, _ = run_collect(gone, previous=doc, now=NOW + timedelta(days=2))
    row = next(r for r in withdrawn["signals"] if r["signal_id"] == FOURK)
    check("P16 a notice missing from a COMPLETE listing is resolved as withdrawn by the vendor",
          row["state"] == "resolved" and row["state_reason"] == "withdrawn_by_vendor", row)
    partial_pages = [gone[0], "HTTPError: 503"]
    kept, ksum = run_collect(partial_pages, previous=doc, now=NOW + timedelta(days=2))
    row = next(r for r in kept["signals"] if r["signal_id"] == FOURK)
    check("P17 an INCOMPLETE listing withdraws nothing: the run is `partial` and the notice stays active",
          ksum["status"] == "partial" and not ksum["complete"] and row["state"] == "active", (ksum, row))
    resolved = fixture_payloads()
    for page in resolved:
        for a in page["articles"]:
            if a["id"] == raw["id"]:
                a["title"] = a["title"] + " (Resolved)"
    res_doc, _ = run_collect(resolved, previous=doc, now=NOW + timedelta(days=3))
    row = next(r for r in res_doc["signals"] if r["signal_id"] == FOURK)
    check("P18 a notice the vendor retitles as resolved is closed as vendor_marked_resolved",
          row["state"] == "resolved" and row["state_reason"] == "vendor_marked_resolved", row)
    retitled = fixture_payloads()
    for page in retitled:
        for a in page["articles"]:
            if a["id"] == raw["id"]:
                a["title"] = "4K Capture Utility recording guide"
    ret_doc, _ = run_collect(retitled, previous=doc, now=NOW + timedelta(days=3))
    row = next(r for r in ret_doc["signals"] if r["signal_id"] == FOURK)
    check("P19 a notice still listed but no longer reading as one is closed as vendor_retitled",
          row["state"] == "resolved" and row["state_reason"] == "vendor_retitled", row)
    drafts = fixture_payloads()
    for page in drafts:
        for a in page["articles"]:
            if a["id"] == raw["id"]:
                a["draft"] = True
    dr_doc, _ = run_collect(drafts[:1] + ["HTTPError: 503"], previous=doc, now=NOW + timedelta(days=3))
    row = next(r for r in dr_doc["signals"] if r["signal_id"] == FOURK)
    check("P20 a notice turned back into a draft is withdrawn even when the listing is incomplete",
          row["state"] == "resolved" and row["state_reason"] == "withdrawn_by_vendor", row)
    late = ps._parse_ts(fourk["fresh_until"]) + timedelta(days=1)
    exp_doc, _ = run_collect(fixture_payloads(), previous=doc, now=late)
    row = next(r for r in exp_doc["signals"] if r["signal_id"] == FOURK)
    check("P21 a notice quiet past its freshness window expires by rule",
          row["state"] == "expired" and row["state_reason"] == "quiet_past_freshness_window", row)
    pruned, _ = run_collect(gone, previous=withdrawn, now=NOW + timedelta(days=2 + ps.RETAIN_CLOSED_DAYS + 1))
    check("P22 a closed signal is dropped after the retention window, never before",
          FOURK in {r["signal_id"] for r in run_collect(gone, previous=withdrawn,
                                                         now=NOW + timedelta(days=30))[0]["signals"]}
          and FOURK not in {r["signal_id"] for r in pruned["signals"]})
    check("P23 every lifecycle document still satisfies the contract",
          all(ps.validate_document(d) == [] for d in (withdrawn, kept, res_doc, ret_doc, dr_doc, exp_doc, pruned)))

    # ---- honest health -----------------------------------------------------------------------
    blocked, bsum = run_collect(["HTTPError: 403 Forbidden"], previous=doc)
    check("P24 a refused first page is `blocked`, records the error, and leaves the signals untouched",
          bsum["status"] == "blocked" and "403" in blocked["sources"][0]["health"]["error"]
          and blocked["signals"] == doc["signals"]
          and blocked["sources"][0]["health"]["last_success_at"] == doc["sources"][0]["health"]["last_success_at"],
          bsum)
    empty, esum = run_collect([{"articles": [], "next_page": None}], previous=doc)
    check("P25 a listing with no articles is `broken`, never `success`",
          esum["status"] == "broken" and empty["signals"] == doc["signals"], esum)
    junk, jsum = run_collect([{"not_articles": 1}], previous=doc)
    check("P26 a page with no article list is `broken`", jsum["status"] == "broken", jsum)
    capped, csum = run_collect(fixture_payloads(), max_pages=1)
    check("P27 the page cap reached with a next page listed is `partial`, never a complete listing",
          csum["status"] == "partial" and not csum["complete"] and csum["pages"] == 1, csum)
    check("P28 the health vocabulary is the canonical method-health vocabulary",
          set(ps.HEALTH_STATES) <= method_routing.HEALTH_STATUSES)

    # A listing whose rows no longer carry the fields a notice needs (format drift) is not a listing of
    # zero notices: it is `broken`, keeps every signal, and never closes one as retitled.
    def drifted(mutate, only_id=None):
        payloads = fixture_payloads()
        for page in payloads:
            for a in page["articles"]:
                if only_id is None or a["id"] == only_id:
                    mutate(a)
        return payloads

    def moved_host(a):
        a["html_url"] = a["html_url"].replace("https://help.elgato.com/", "https://elgato.zendesk.com/")

    def renamed_title(a):
        a["name"] = a.pop("title")

    for n, (label, mutate) in enumerate((("every link on another host", moved_host),
                                         ("the title field renamed", renamed_title)), start=40):
        ddoc, dsum = run_collect(drifted(mutate), previous=doc, now=NOW + timedelta(days=1))
        dhealth = ddoc["sources"][0]["health"]
        check(f"P{n} format drift ({label}) is `broken`, keeps both notices active and validates",
              dsum["status"] == "broken" and dsum["usable"] == 0 and dhealth["articles_usable"] == 0
              and "format" in dhealth["error"] and ddoc["signals"] == doc["signals"]
              and sum(r["state"] == "active" for r in ddoc["signals"]) == 2
              and ps.validate_document(ddoc) == [], (dsum, [(r["state"], r.get("state_reason")) for r in ddoc["signals"]]))
    one, osum = run_collect(drifted(moved_host, only_id=raw["id"]), previous=doc, now=NOW + timedelta(days=1))
    row = next(r for r in one["signals"] if r["signal_id"] == FOURK)
    check("P42 a notice whose article is still listed but unusable stays active (never closed as retitled)",
          osum["status"] == "success" and osum["usable"] == 19 and row["state"] == "active"
          and row["state_reason"] == "", (osum, row))
    check("P43 the validator refuses success with zero usable articles",
          bool(ps.validate_document(_with_health(doc, articles_usable=0))))

    # The other-product veto: Stream Deck hardware models are vetoed, including "+" with or without a space.
    veto_cases = {
        "Stream Deck + Dials Not Working After Updating to 6.8": "",
        "Stream Deck+ Dials Not Working After Updating to 6.8": "",
        "Stream Deck XL Not Working After Updating to 6.8": "",
        "USB Hub for Stream Deck + Not Detected After Updating": "",
        "Stream Deck 6.8 Crashes After Updating macOS": "elgato-stream-deck",
    }
    got = {t: ps.product_for_title(t) for t in veto_cases}
    check("P44 Stream Deck hardware-model titles (+, XL, ...) are vetoed; an app title is still attributed",
          got == veto_cases, {t: g for t, g in got.items() if g != veto_cases[t]})

    # Freshness: an old success is not a current check.
    old = _with_health(doc, checked_at=ps.iso(NOW - timedelta(hours=ps.STALE_AFTER_HOURS + 1)))
    check("P45 a success older than STALE_AFTER_HOURS is not current: the assessment reports signals_impaired",
          ps.health_is_current(doc["sources"][0]["health"], NOW)
          and not ps.health_is_current(old["sources"][0]["health"], NOW)
          and _assess().issue_reason("elgato-wave-link", old, now=NOW) == "signals_impaired")

    # ---- the validator refuses what the contract forbids ---------------------------------------
    def broken_copy(mutate):
        bad = copy.deepcopy(doc)
        mutate(bad)
        return ps.validate_document(bad)

    refusals = {
        "counted": broken_copy(lambda d: d["signals"][0].__setitem__("counted", True)),
        "verdict": broken_copy(lambda d: d["signals"][0].__setitem__("affects_verdict", True)),
        "product": broken_copy(lambda d: d["signals"][0].__setitem__("product_id", "nvidia-studio-driver")),
        "dup": broken_copy(lambda d: d["signals"].append(copy.deepcopy(d["signals"][0]))),
        "incomplete": broken_copy(lambda d: d["sources"][0]["health"].__setitem__("listing_complete", False)),
        "zero": broken_copy(lambda d: d["sources"][0]["health"].__setitem__("articles_seen", 0)),
        "vocab": broken_copy(lambda d: d["sources"][0]["health"].__setitem__("status", "healthy")),
        "open_closed": broken_copy(lambda d: d["signals"][0].__setitem__("state_reason", "vendor_retitled")),
        "no_link": broken_copy(lambda d: d["signals"][0].__setitem__("source_url", "")),
        "no_time": broken_copy(lambda d: d["signals"][0].__setitem__("source_published_at", "")),
        "regression": broken_copy(lambda d: d["signals"][0].__setitem__("regression", "confirmed")),
    }
    check("P29 the validator refuses each contract breach (counted, verdict input, uncovered product, duplicate, "
          "success on an incomplete or empty listing, private vocabulary, open-but-closed, no link, no time, "
          "unknown regression state)", all(refusals.values()), [k for k, v in refusals.items() if not v])

    # ---- the command, as the workflow runs it (a bare script, in a subprocess) -----------------
    env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    script = SCRIPTS / "collect_product_signals.py"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "product_signals.yml"
        res = subprocess.run([sys.executable, str(script), "--fixture-dir", str(FIXTURE), "--now", ps.iso(NOW),
                              "--output", str(out), "--write"], capture_output=True, text=True, env=env, timeout=120)
        written = yaml.safe_load(out.read_text(encoding="utf-8")) if out.exists() else {}
        chk = subprocess.run([sys.executable, str(script), "--check", "--output", str(out)],
                             capture_output=True, text=True, env=env, timeout=120)
        check("P30 the bare-script command writes a file with the two notices, and --check accepts it",
              res.returncode == 0 and chk.returncode == 0
              and sorted(r["product_id"] for r in written.get("signals") or [])
              == ["elgato-4k-capture-utility", "elgato-wave-link"]
              and out.read_text(encoding="utf-8").startswith("# Product-level issue signals"),
              (res.returncode, res.stdout[-400:], res.stderr[-400:], chk.stdout[-200:]))
        bad = Path(tmp) / "bad.yml"
        broken = copy.deepcopy(written)
        broken["signals"][0]["counted"] = True
        bad.write_text(yaml.safe_dump(broken), encoding="utf-8")
        chk_bad = subprocess.run([sys.executable, str(script), "--check", "--output", str(bad)],
                                 capture_output=True, text=True, env=env, timeout=120)
        check("P31 --check (the writeback's validator) fails a file that breaks the contract",
              chk_bad.returncode == 1 and "counted" in chk_bad.stdout, chk_bad.stdout[-300:])
        fresh = copy.deepcopy(written)
        fresh["sources"][0]["health"]["checked_at"] = ps.iso(datetime.now(timezone.utc) - timedelta(hours=2))
        recent = Path(tmp) / "recent.yml"
        recent.write_text(yaml.safe_dump(fresh), encoding="utf-8")
        before = recent.read_text(encoding="utf-8")
        # Run in a scratch tree whose acquisition-holds switch lifts this method's hold: the skip rule
        # is what is under test here, and a held method stops before it (test_acquisition_holds.py).
        unheld = Path(tmp) / "unheld"
        shutil.copytree(SCRIPTS / "lib", unheld / "auxsays" / "scripts" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(script, unheld / "auxsays" / "scripts" / script.name)
        (unheld / "auxsays" / "_data").mkdir()
        (unheld / "auxsays" / "_data" / "acquisition_holds.yml").write_text(
            yaml.safe_dump({"holds": {ps.METHOD_ID: {"held": False}}}), encoding="utf-8")
        skip = subprocess.run([sys.executable, str(unheld / "auxsays" / "scripts" / script.name), "--write",
                               "--output", str(recent)],
                              capture_output=True, text=True, env=env, timeout=120)
        check("P32 a complete check under 20 hours old is not repeated (no request, file untouched)",
              skip.returncode == 0 and "skipped" in skip.stdout and recent.read_text(encoding="utf-8") == before,
              skip.stdout[-300:])

    # ---- the committed data file ---------------------------------------------------------------
    committed = REPO / ps.SIGNALS_PATH
    data = yaml.safe_load(committed.read_text(encoding="utf-8")) if committed.exists() else None
    check("P33 the committed signals file exists, satisfies the contract and covers the four Elgato apps",
          data is not None and ps.validate_document(data) == []
          and data["sources"][0]["products"] == list(ps.PRODUCTS), ps.validate_document(data) if data else "missing")

    # ---- workflow wiring (parsed, comment-free run lines; never a grep over the file) ----------
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "patch-ingest.yml").read_text(encoding="utf-8"))
    steps = next(iter(wf["jobs"].values()))["steps"]

    def run_lines(step: dict) -> list[str]:
        return [ln.split("#", 1)[0].strip() for ln in str(step.get("run") or "").splitlines()]

    sig = [s for s in steps if any("collect_product_signals.py --write" in ln for ln in run_lines(s))]
    names = [s.get("name") for s in steps]
    commit = next((s for s in steps if s.get("id") == "commit"), {})
    commit_run = " ".join(run_lines(commit))
    # Fail-soft INSIDE the step, executed as written: this job carries no continue-on-error (the NVIDIA
    # suite pins that), so a crashing collector must still leave the step green with status=failed.
    sig_rc, sig_out = None, ""
    if len(sig) == 1 and shutil.which("bash"):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "auxsays" / "scripts").mkdir(parents=True)
            (Path(tmp) / "auxsays" / "scripts" / "collect_product_signals.py").write_text(
                "raise SystemExit(3)\n", encoding="utf-8")
            (Path(tmp) / "step.sh").write_text(str(sig[0].get("run")), encoding="utf-8", newline="\n")
            out = Path(tmp) / "out"
            out.write_text("", encoding="utf-8")
            genv = dict(env, PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""),
                        GITHUB_OUTPUT=str(out))
            res = subprocess.run([shutil.which("bash"), "--noprofile", "--norc", "-e", str(Path(tmp) / "step.sh")],
                                 cwd=tmp, capture_output=True, text=True, env=genv, timeout=60)
            sig_rc, sig_out = res.returncode, out.read_text(encoding="utf-8").strip()
    check("P34 one workflow step runs the collector, fail-soft (a crash, executed: step exits 0 with "
          "status=failed), outside dry runs, before the writeback",
          len(sig) == 1 and sig[0].get("continue-on-error") is None and sig[0].get("id") == "product_signals"
          and sig_rc == 0 and sig_out == "status=failed"
          and "dry_run != 'true'" in str(sig[0].get("if")) and names.index(sig[0]["name"]) < names.index(commit.get("name")),
          ([s.get("name") for s in sig], sig_rc, sig_out))
    check("P35 the writeback commits the file, deploys on it and re-validates it with --check",
          "--allow auxsays/_data/product_signals.yml" in commit_run
          and "--site-path auxsays/_data/product_signals.yml" in commit_run
          and "collect_product_signals.py --check" in commit_run, commit_run[:200])
    fail_step = [s for s in steps if "steps.product_signals.outputs.status == 'failed'" in str(s.get("if"))]
    check("P36 a failed signal step turns the run red AFTER the writeback (it never discards the records)",
          len(fail_step) == 1 and "always()" in str(fail_step[0].get("if"))
          and names.index(fail_step[0]["name"]) > names.index(commit.get("name"))
          and any(ln == "exit 1" for ln in run_lines(fail_step[0])))

    # The pre-commit check step, EXECUTED as written (bash -e, like the runner) in a scratch git repo
    # holding the real collector: a file that fails --check is restored to HEAD and the step says so.
    check_step = next((s for s in steps if s.get("id") == "product_signals_check"), {})
    bash = shutil.which("bash")
    outcomes = {}
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        (repo / "auxsays" / "scripts" / "lib").mkdir(parents=True)
        (repo / "auxsays" / "_data").mkdir(parents=True)
        for rel in ("collect_product_signals.py", "lib/__init__.py", "lib/acquisition_holds.py",
                    "lib/product_signals.py"):
            shutil.copyfile(SCRIPTS / rel, repo / "auxsays" / "scripts" / rel)
        target = repo / ps.SIGNALS_PATH
        target.write_text(cps.dump_document(doc), encoding="utf-8", newline="\n")
        genv = dict(env, PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""))

        def git(*args):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                                  cwd=repo, capture_output=True, text=True, env=genv, timeout=60)
        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        committed_text = target.read_text(encoding="utf-8")
        script = Path(tmp) / "step.sh"
        script.write_text(str(check_step.get("run") or "exit 99"), encoding="utf-8", newline="\n")
        for label, content in (("bad", yaml.safe_dump(dict(doc, signals=[dict(doc["signals"][0], counted=True)]))),
                               ("good", cps.dump_document(blocked))):
            target.write_text(content, encoding="utf-8", newline="\n")
            gh_out = Path(tmp) / f"{label}.out"
            gh_out.write_text("", encoding="utf-8")
            res = subprocess.run([bash or "bash", "--noprofile", "--norc", "-e", str(script)], cwd=repo,
                                 capture_output=True, text=True, env=dict(genv, GITHUB_OUTPUT=str(gh_out)),
                                 timeout=120) if bash else None
            outcomes[label] = (res.returncode if res else None, gh_out.read_text(encoding="utf-8").strip(),
                               target.read_text(encoding="utf-8") if target.exists() else None)
    bad_rc, bad_out, bad_text = outcomes.get("bad", (None, "", None))
    good_rc, good_out, good_text = outcomes.get("good", (None, "", None))
    fail_if = str(fail_step[0].get("if")) if fail_step else ""
    check("P47 the pre-commit check step, executed: a file failing --check is restored to HEAD (records still "
          "ship), the step exits 0 with status=failed and the last step turns that red; a sound file is kept",
          bash is not None and bad_rc == 0 and bad_out == "status=failed" and bad_text == committed_text
          and good_rc == 0 and good_out == "status=ok" and good_text == cps.dump_document(blocked)
          and "steps.product_signals_check.outputs.status == 'failed'" in fail_if
          and names.index(sig[0]["name"]) < names.index(check_step.get("name"))
          < names.index(commit.get("name")) and check_step.get("continue-on-error") is None,
          (bash, outcomes.get("bad", ())[:2], outcomes.get("good", ())[:2], fail_if))

    # A repeat of the same result is not rewritten (the file is a site path: each write commits and
    # deploys) until the stored check time is older than the display's staleness bound.
    later = NOW + timedelta(hours=6)
    rep, _ = run_collect(["HTTPError: 403 Forbidden"], previous=blocked, now=later)
    part1, _ = run_collect(partial_pages, previous=doc, now=NOW + timedelta(days=1))
    part2, _ = run_collect(partial_pages, previous=part1, now=NOW + timedelta(days=1, hours=6))
    stale_now = NOW + timedelta(hours=ps.STALE_AFTER_HOURS + 1)
    stale, _ = run_collect(["HTTPError: 403 Forbidden"], previous=blocked, now=stale_now)
    # A repeated success must still refresh its stored time after MIN_INTERVAL_HOURS: that time is what
    # spaces full listings a day apart, so leaving it would re-fetch the whole listing every cycle.
    day_now = NOW + timedelta(hours=ps.MIN_INTERVAL_HOURS)
    ok_day, _ = run_collect(fixture_payloads(), previous=doc, now=day_now)
    ok_soon, _ = run_collect(fixture_payloads(), previous=doc, now=later)
    decisions = {
        "blocked_repeat": cps.needs_write(blocked, rep, later)[0],
        "partial_repeat": cps.needs_write(part1, part2, NOW + timedelta(days=1, hours=6))[0],
        "stale_repeat": cps.needs_write(blocked, stale, stale_now)[0],
        "changed": cps.needs_write(doc, blocked, NOW)[0],
        "no_file": cps.needs_write(None, blocked, NOW)[0],
        "success_repeat_soon": cps.needs_write(doc, ok_soon, later)[0],
        "success_repeat_daily": cps.needs_write(doc, ok_day, day_now)[0],
    }
    check("P48 a repeated blocked or partial result is not rewritten; a change, a missing file, or a stored "
          "check time older than STALE_AFTER_HOURS is; a repeated success is refreshed once a day",
          decisions == {"blocked_repeat": False, "partial_repeat": False, "stale_repeat": True,
                        "changed": True, "no_file": True, "success_repeat_soon": False,
                        "success_repeat_daily": True}, decisions)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "product_signals.yml"
        none_dir = Path(tmp) / "no_pages"
        none_dir.mkdir()
        texts = []
        for when in (NOW, NOW + timedelta(hours=6), NOW + timedelta(hours=ps.STALE_AFTER_HOURS + 1)):
            r = subprocess.run([sys.executable, str(SCRIPTS / "collect_product_signals.py"), "--write",
                                "--fixture-dir", str(none_dir), "--now", ps.iso(when), "--output", str(out)],
                               capture_output=True, text=True, env=env, timeout=120)
            texts.append((r.returncode, out.read_text(encoding="utf-8") if out.exists() else ""))
    stamps = [(yaml.safe_load(t) or {}).get("sources", [{}])[0].get("health", {}).get("checked_at") for _, t in texts]
    check("P49 the bare-script command, run three times on a failing source: written, then left byte-identical "
          "6 hours later, then rewritten once the stored check is older than the bound",
          all(rc == 0 for rc, _ in texts) and texts[0][1] and texts[1][1] == texts[0][1]
          and stamps[2] == ps.iso(NOW + timedelta(hours=ps.STALE_AFTER_HOURS + 1)), stamps)

    # ---- registry, coverage assessment, page ---------------------------------------------------
    entry = am.by_id(ps.METHOD_ID) or {}
    check("P37 the registry lists the method as a product_signal source only, reporting into its own file",
          entry.get("purpose") == ["product_signal"] and "product_signal" in am.PURPOSES
          and am.telemetry_store(ps.METHOD_ID) == "product_signals"
          and set(entry.get("health_statuses") or []) == set(ps.HEALTH_STATES), entry.get("purpose"))
    assess = _assess()
    ok_doc = doc
    bad_doc = blocked
    check("P38 the coverage assessment: covered and checked -> nothing missing; covered but failing -> "
          "signals_impaired; anything else -> not_built",
          assess.issue_reason("elgato-wave-link", ok_doc, now=NOW) is None
          and assess.issue_reason("elgato-wave-link", bad_doc, now=NOW) == "signals_impaired"
          and assess.issue_reason("microsoft-windows-11", ok_doc, now=NOW) == "not_built"
          and {"signals_impaired", "not_built"} <= set(assess.REASON_CODES))
    layout = (REPO / "auxsays" / "_layouts" / "aux-patch-product.html").read_text(encoding="utf-8")
    include = (REPO / "auxsays" / "_includes" / "aux-product-signals.html").read_text(encoding="utf-8")
    code = re.sub(r"\{%-?\s*comment\s*-?%\}.*?\{%-?\s*endcomment\s*-?%\}", "", include, flags=re.S)
    check("P39 the product page includes the notices card and keeps 'not monitored' for uncovered products",
          "{% include aux-product-signals.html product_id=page.product_id %}" in layout
          and "Product-level issue signals are not monitored." in layout
          and "Not counted as community reports" in code and "blank" not in code
          and "may be out of date" in code and "This does not mean the app has no problems" in code)
    stale_s = str(ps.STALE_AFTER_HOURS * 3600)
    check("P46 an old success reads as out of date on the card (bound = STALE_AFTER_HOURS), and before the "
          "first check the coverage sentence says 'not checked yet', not 'not complete'",
          f"psi_age <= {stale_s}" in code and "is more than three days old" in code
          and "{% elsif psi_current %}No active issue notices" in code
          and "{% if psi_cov.health.status == 'never_run' %}, and they have not been checked yet" in layout)

    total = RESULTS["pass"] + RESULTS["fail"]
    print("=" * 74)
    print(f"Results: {RESULTS['pass']}/{total} passed, {RESULTS['fail']} failed")
    print("=" * 74)
    return 0 if RESULTS["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(run())
