#!/usr/bin/env python3
"""Focused tests for qa_patch_records.scan_evidence_count_alignment.

Covers the credibility gate that a generated record's report count must equal its
counted structured-evidence rows, and that the mismatch is now a BLOCKING error
(not a warning). Uses temp fixtures only; never reads or writes real repo data
(consensus_evidence.yml, generated records, qa_status.json).
"""
from __future__ import annotations

import shutil
import socket
import sys
import tempfile
import traceback
import urllib.request
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

import qa_patch_records as qa

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []

CODE = "generated_report_count_mismatch"


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        msg = f"  FAIL  {label}"
        if detail:
            msg += f"\n        {detail}"
        print(msg)
        _ERRORS.append(label)


def record_md(product_id: str, version: str, report_count: int, evidence_state: str) -> str:
    return (
        "---\n"
        f"product_id: {product_id}\n"
        f"update_version: '{version}'\n"
        f"update_report_count: {report_count}\n"
        f"evidence_state: {evidence_state}\n"
        "---\n\n"
        "Body copy for the test fixture.\n"
    )


def evidence_yaml() -> str:
    # 3 truly counted rows + 1 counted:false + 1 patch_version_matched:false
    # => load_counted_evidence_counts must total 3 for (obs-studio, 32.1.2).
    counted = (
        "  - product_id: obs-studio\n"
        "    update_version: '32.1.2'\n"
        "    counted: true\n"
        "    patch_version_matched: true\n"
    )
    uncounted = (
        "  - product_id: obs-studio\n"
        "    update_version: '32.1.2'\n"
        "    counted: false\n"
        "    patch_version_matched: true\n"
    )
    unmatched = (
        "  - product_id: obs-studio\n"
        "    update_version: '32.1.2'\n"
        "    counted: true\n"
        "    patch_version_matched: false\n"
    )
    return "schema_version: 1\nevidence:\n" + counted * 3 + uncounted + unmatched


def codes(findings: list[dict[str, str]]) -> list[str]:
    return [f["code"] for f in findings]


def run() -> int:
    print("=" * 60)
    print("qa_patch_records evidence-count-alignment blocking tests")
    print("=" * 60)

    original_root = qa.ROOT
    original_evidence_path = qa.EVIDENCE_PATH

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        evidence_path = tmp_path / "consensus_evidence.yml"
        evidence_path.write_text(evidence_yaml(), encoding="utf-8")

        mismatch_file = tmp_path / "mismatch.md"
        mismatch_file.write_text(record_md("obs-studio", "32.1.2", 5, "pilot_sample"), encoding="utf-8")

        matched_file = tmp_path / "matched.md"
        matched_file.write_text(record_md("obs-studio", "32.1.2", 3, "pilot_sample"), encoding="utf-8")

        official_file = tmp_path / "official.md"
        official_file.write_text(record_md("figma", "1.2.3", 0, "official_only"), encoding="utf-8")

        # Point the module at the temp fixtures. qa.ROOT lets add() resolve
        # relative_to() for temp record paths; qa.EVIDENCE_PATH feeds the counter.
        qa.ROOT = tmp_path
        qa.EVIDENCE_PATH = evidence_path
        try:
            # Counted-row filtering: only counted+patch-matched rows count (3 of 5 raw rows).
            counts = qa.load_counted_evidence_counts([])
            check(
                "only counted+patch-matched rows are counted (3 of 5 raw rows)",
                counts.get(("obs-studio", "32.1.2", "")) == 3,
                f"counts={counts}",
            )

            # 1. Mismatched record -> BLOCKING error, not a warning.
            errors, warnings = qa.scan_evidence_count_alignment([mismatch_file])
            check("mismatched record is reported as a blocking error", CODE in codes(errors), f"errors={errors}")
            check("mismatched record is NOT reported as a warning", CODE not in codes(warnings), f"warnings={warnings}")

            # 2. Matched record -> no finding at all.
            errors, warnings = qa.scan_evidence_count_alignment([matched_file])
            check("matched record produces no error", errors == [], f"errors={errors}")
            check("matched record produces no warning", warnings == [], f"warnings={warnings}")

            # 3. Zero-count official_only record (no evidence key) -> no false-fail.
            errors, warnings = qa.scan_evidence_count_alignment([official_file])
            check("zero-count official_only produces no error", errors == [], f"errors={errors}")
            check("zero-count official_only produces no warning", warnings == [], f"warnings={warnings}")

            # 4. Aggregate scan -> exactly one blocking error, no warnings for this code.
            errors, warnings = qa.scan_evidence_count_alignment([mismatch_file, matched_file, official_file])
            check(
                "aggregate scan yields exactly one blocking mismatch error",
                [c for c in codes(errors) if c == CODE] == [CODE],
                f"errors={errors}",
            )
            check(
                "aggregate scan yields no mismatch warning",
                CODE not in codes(warnings),
                f"warnings={warnings}",
            )
        finally:
            qa.ROOT = original_root
            qa.EVIDENCE_PATH = original_evidence_path


    # =====================================================================================
    # FIELD-AWARE PUBLIC INTERNAL-TERM GATE
    #
    # Production ingestion was blocked by a false positive: GitHub's own changelog entry
    # "Enterprise managed settings in GitHub Copilot for JetBrains" describes configuring
    # OpenTelemetry "including the collector endpoint, protocol, service name, ...". That
    # vendor prose lands verbatim in `release_summary` (rss_feed -> record["summary"] ->
    # write_update_record), and the gate flattened every public field into one blob before
    # substring-matching the bare term "collector", so a generic English word in a vendor
    # release note read as AUXSAYS implementation leakage and failed the whole run.
    #
    # The gate must stay: "collector" in AUXSAYS-AUTHORED public prose is still a defect.
    # Only the proven vendor-derived field may carry it.
    # =====================================================================================
    def findings_for(data):
        """All public_internal_term findings for a record-like dict."""
        return qa.internal_term_findings(data, "rec.md")

    VENDOR = "Improved garbage collector performance and reduced allocation churn."

    # A. the real-world false positive: vendor prose in release_summary must PASS
    check("A. vendor 'collector' prose in release_summary raises no internal-term error",
          findings_for({"release_summary": VENDOR}) == [],
          f"findings={findings_for({'release_summary': VENDOR})}")

    # B. AUXSAYS-authored quick_verdict must still FAIL
    check("B. 'collector' in AUXSAYS-authored quick_verdict is still an error",
          len(findings_for({"quick_verdict": "Collector execution failed for this update."})) == 1,
          str(findings_for({"quick_verdict": "Collector execution failed for this update."})))

    # C. another AUXSAYS-authored field must still FAIL
    for field in ("update_consensus_summary", "record_note", "update_decision_body",
                  "consensus_report", "community_summary", "practical_recommendations",
                  "evidence_source_limitations", "source_freshness_note", "description"):
        check(f"C. 'collector' in AUXSAYS-authored {field} is still an error",
              len(findings_for({field: "The collector produced these rows."})) == 1,
              f"{field}: {findings_for({field: 'The collector produced these rows.'})}")

    # D. a different banned term inside the exempt field must STILL fail -- the exemption is
    #    per-term, never a blanket pass for the field.
    check("D. 'writeback' inside release_summary is still an error",
          len(findings_for({"release_summary": "Vendor notes mention writeback behaviour."})) == 1,
          str(findings_for({"release_summary": "Vendor notes mention writeback behaviour."})))

    # E. other unambiguous internal terms inside the exempt field still fail
    for term in ("candidate rows", "source_weight", "consensus_evidence.yml",
                 "promoted evidence rows", "deterministically accepted"):
        check(f"E. '{term}' inside release_summary is still an error",
              len(findings_for({"release_summary": f"Upstream text mentioning {term} here."})) == 1,
              f"{term}: {findings_for({'release_summary': f'Upstream text mentioning {term} here.'})}")

    # F. diagnostics name BOTH the offending field and the term
    msg = " ".join(str(m) for m in findings_for({"quick_verdict": "collector failed"}))
    check("F. the finding identifies the offending field and the term",
          "quick_verdict" in msg and "collector" in msg, msg)

    # G. the exemption is scoped to ONE field: collector in official_summary still fails,
    #    because rss_feed does not populate it -- write_update_record substitutes
    #    AUXSAYS-authored fallback prose there.
    check("G. 'collector' in official_summary is still an error (AUXSAYS-authored fallback)",
          len(findings_for({"official_summary": "Collector run for this build."})) == 1,
          str(findings_for({"official_summary": "Collector run for this build."})))

    # H. the real production string, end to end, must pass
    REAL = ("Admins can now configure OpenTelemetry for Copilot in JetBrains IDEs, including "
            "the collector endpoint, protocol, service name, resource attributes and headers.")
    check("H. the exact production GitHub changelog string passes in release_summary",
          findings_for({"release_summary": REAL}) == [], str(findings_for({"release_summary": REAL})))
    check("H2. the same string in quick_verdict still fails",
          len(findings_for({"quick_verdict": REAL})) == 1, str(findings_for({"quick_verdict": REAL})))

    # ---- the deploy gate's TEMPLATE invariants, run at PR time ----------------------
    #
    # `qa_patch_records.py --publish-strict` runs in pages.yml BEFORE `jekyll build`, and is
    # deliberately absent from ci-integrity.yml: it writes the gitignored _data/qa_status.json,
    # and that workflow is read-only by construction. The comment there says its invariants are
    # "covered by test_qa_patch_records.py" -- and for the record-level predicates they were, but
    # NOT for the ones that read the shipped layout. So a template edit could pass every PR check
    # and then fail the deploy. That is not hypothetical: AUX-030 repaired the file-size pill guard
    # from the inert `!= blank` spelling to a real comparison, PR CI went green, and the Pages
    # build failed on `file_size_pill_value_guard_missing` with main already merged.
    #
    # `scan_update_layout_public_copy()` is the ONLY function in that gate which reads a template
    # (UPDATE_LAYOUT_PATH is its only layout path), and it is pure -- it reads and returns, it
    # writes nothing. Calling it here runs the real deploy predicate against the real shipped
    # layout, so the read-only guarantee stays intact and the claim in ci-integrity.yml becomes
    # true. This is the suite's existing idiom: assert THROUGH the shipped predicates, never a copy.
    layout_errors, layout_warnings = qa.scan_update_layout_public_copy()
    check("the shipped aux-update.html passes the deploy gate's layout scan",
          not layout_errors,
          "these exact codes will fail `qa_patch_records.py --publish-strict` in pages.yml, "
          "AFTER the pull request has merged: "
          + "; ".join(sorted({str(e.get("code", e)) for e in layout_errors})))

    # Non-vacuity. A scan that cannot fail proves nothing, so damage a copy of the real layout and
    # require the predicate to notice. The guard spelling is mutated to the inert `!= blank` form,
    # which is the exact regression this check exists to catch.
    _real_layout = qa.UPDATE_LAYOUT_PATH
    _src = _real_layout.read_text(encoding="utf-8")
    # Remove the guarded pill outright rather than respelling it. A respelling mutation silently
    # becomes a no-op when the layout ALREADY carries the broken spelling -- and then this check
    # fails for the wrong reason, on top of the real failure above, which is noise a maintainer has
    # to decode. Deleting the token always applies, so this check only ever reports its own subject.
    _mutant = _src.replace("file_size_pill_value", "file_size_pill_value_REMOVED")
    _tmp = Path(tempfile.mkdtemp(prefix="auxsays-qa-layout-")) / "aux-update.html"
    _tmp.write_text(_mutant, encoding="utf-8")
    try:
        qa.UPDATE_LAYOUT_PATH = _tmp
        mutant_errors, _ = qa.scan_update_layout_public_copy()
    finally:
        qa.UPDATE_LAYOUT_PATH = _real_layout
    _codes = {str(e.get("code", "")) for e in mutant_errors}
    check("that layout scan actually fails when the guarded pill is removed",
          _src != _mutant and "file_size_pill_value_guard_missing" in _codes,
          f"mutation applied={_src != _mutant}; codes={sorted(_codes)}")

    # GROWTH-1C moved the patch page's maturity rung and decision ladder into two includes the
    # layout renders. The scan reads them as the layout's text: without that, the rung's pinned
    # 'Verified reports' literal is no longer "in the layout" and the deploy gate fails on a correct
    # page; and a forbidden phrase written into an include would reach every patch page unscanned.
    _real_includes = qa.UPDATE_LAYOUT_INCLUDES
    # G82-A (AUX-123) added the evidence overview include, which the layout renders on every patch page.
    check("the layout scan reads the includes the patch page renders its verdict and evidence overview from",
          sorted(p.name for p in _real_includes) == ["patch-decision.html", "patch-evidence-overview.html",
                                                     "patch-evidence-state.html"]
          and all(p.exists() for p in _real_includes), str(_real_includes))
    _inc_tmp = Path(tempfile.mkdtemp(prefix="auxsays-qa-include-"))
    _inc_mutants = []
    for _inc in _real_includes:
        _copy = _inc_tmp / _inc.name
        _text = _inc.read_text(encoding="utf-8")
        if _inc.name == "patch-decision.html":
            _text = _text.replace("Too few reports for a verdict yet.", "Too few reports. Sample size: small.")
        _copy.write_text(_text, encoding="utf-8")
        _inc_mutants.append(_copy)
    try:
        qa.UPDATE_LAYOUT_INCLUDES = tuple(_inc_mutants)
        include_errors, _ = qa.scan_update_layout_public_copy()
        qa.UPDATE_LAYOUT_INCLUDES = ()
        bare_errors, _ = qa.scan_update_layout_public_copy()
    finally:
        qa.UPDATE_LAYOUT_INCLUDES = _real_includes
    include_codes = {str(e.get("code", "")) for e in include_errors}
    bare_codes = {str(e.get("code", "")) for e in bare_errors}
    check("...a forbidden phrase written into an include fails the scan, and so does reading the layout alone",
          "layout_public_copy_regression" in include_codes and "layout_pilot_sample_label_missing" in bare_codes,
          f"include={sorted(include_codes)} bare={sorted(bare_codes)}")

    # ---- official source type classification + zero-report recommendation language ----------
    def _scan(front: str):
        tmp_dir = Path(tempfile.mkdtemp(prefix="auxsays-qa-rec-"))
        rec = tmp_dir / "rec.md"
        rec.write_text("---\n" + front + "---\n\nBody.\n", encoding="utf-8")
        saved = qa.ROOT
        qa.ROOT = tmp_dir
        try:
            return qa.scan_record(rec)
        finally:
            qa.ROOT = saved
            shutil.rmtree(tmp_dir, ignore_errors=True)

    _base = ("product_id: netlify\nupdate_version: 'Connectors for agent runners'\n"
             "update_report_count: 0\nevidence_state: official_only\n")
    for _t in ("html-changelog", "html-changelog-snapshot"):
        _, _w = _scan(_base + f"official_patch_notes_source_type: {_t}\nofficial_source_type: {_t}\n")
        check(f"'{_t}' (html_changelog adapter type) is a classified official source type",
              "unknown_official_source_type" not in codes(_w), str(_w))
    _, _w = _scan(_base + "official_source_type: made-up-type\n")
    check("an unknown official source type still warns",
          "unknown_official_source_type" in codes(_w), str(_w))

    RECO = "official_only_zero_reports_recommendation_language"
    _subject = "Wait for pull request events with GitHub CLI"
    # Built by the writer's own function, so the fixture is the sentence the writer really stores.
    from lib.write_update_record import deferred_quick_verdict
    _deferred = deferred_quick_verdict("GitHub / Copilot", _subject)
    _gh = (f"product_id: github\nupdate_product: GitHub / Copilot\nupdate_version: '{_subject}'\n"
           "update_report_count: 0\nevidence_state: official_only\n")
    _, _w = _scan(_gh + f"quick_verdict: '{_deferred}'\n")
    check("a vendor title containing 'Wait' inside the writer's deferred verdict is not recommendation language",
          RECO not in codes(_w), str(_w))
    _, _w = _scan(_gh + f"quick_verdict: '{_deferred}'\nupdate_decision_label: WAIT\n")
    check("a stored WAIT label on a zero-report record still warns",
          RECO in codes(_w), str(_w))
    _, _w = _scan(_gh + f"quick_verdict: 'Wait before installing this update. {_deferred}'\n")
    check("'wait' written around the deferred sentence (not exactly the writer's sentence) still warns",
          RECO in codes(_w), str(_w))
    # The count-retraction path strips the product name before building the sentence.
    _, _w = _scan(_gh.replace("update_product: GitHub / Copilot", "update_product: 'GitHub / Copilot  '")
                  + f"quick_verdict: '{_deferred}'\n")
    check("the deferred sentence built from the stripped product name is still the writer's sentence",
          RECO not in codes(_w), str(_w))

    print()
    print("=" * 60)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for error in _ERRORS:
            print(f"  - {error}")
    print("=" * 60)
    return 0 if _FAIL == 0 else 1


def _refuse(*_a, **_k):
    raise AssertionError("network used by an offline test")


def main() -> int:
    real = (socket.socket.connect, socket.create_connection, urllib.request.urlopen)
    socket.socket.connect = socket.create_connection = urllib.request.urlopen = _refuse
    try:
        return run()
    finally:
        socket.socket.connect, socket.create_connection, urllib.request.urlopen = real


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
