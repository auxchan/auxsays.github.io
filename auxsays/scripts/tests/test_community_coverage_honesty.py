#!/usr/bin/env python3
"""K8 honest community coverage + K7 "no verdict yet" wording.

K8. DaVinci's product page said "Community reports monitored" while the method behind 308 of its 318
counted reports (Reddit) and every other method but one were switched off: one method reporting fresh
successes was enough. The coverage projection now calls such a product `limited`, for one of two measured
reasons (latest-release coverage, source availability), and never because a method accepted nothing.

K7. A page with many counted reports and no verdict said no problem was "confirmed as reported
independently by two or more users", which is not the rule that decides. The Python line and the Liquid
gate now state the actual rule, identically, and say so when the product is outside the count rule.

Deterministic and offline. The Liquid renders use the liquid gem (CI pins 4.0.4); a missing renderer FAILS.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_AUX = _REPO / "auxsays"
_SCRIPTS = _AUX / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402

import assess_coverage as assess  # noqa: E402
import build_coverage_projection as cov  # noqa: E402
from lib import patch_decision as pd  # noqa: E402

RESULTS = {"passed": 0, "failed": 0}
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
FRESH = (NOW - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
STALE = (NOW - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
MAX_AGE = 14


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        RESULTS["passed"] += 1
        print(f"  PASS  {label}")
    else:
        RESULTS["failed"] += 1
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))


def mrow(method: str, status: str, version: str = "2.0", last_run: str = FRESH, **extra) -> dict:
    return {"product_id": "p", "method_id": method, "status": status, "update_version": version,
            "last_run": last_run, **extra}


def classify(rows: list[dict], *, latest: str | None = "2.0", counted: dict | None = None,
             published: datetime | None = None) -> tuple[str, str | None]:
    """(community state, limitation) exactly as build() derives them for one product."""
    state = cov.community_state(rows, now=NOW, max_age_days=MAX_AGE)
    if state != "operating":
        return state, None
    why = cov.community_limitation(rows, now=NOW, max_age_days=MAX_AGE, latest_version=latest,
                                   counted_by_source=counted or {}, latest_published=published)
    return ("limited", why) if why else ("operating", None)


# ------------------------------------------------------------------------------------------------
# [A] the community rule
# ------------------------------------------------------------------------------------------------

def section_a() -> None:
    print("\n[A] `limited` comes from source availability and latest-release coverage, never from zero accepted")
    davinci = [mrow("creative_cow_forum_search", "success", candidates_found=3, accepted_reports=0),
               mrow("reddit_search", "disabled", last_run=STALE), mrow("vendor_forum_search", "disabled"),
               mrow("known_watchlist", "disabled"), mrow("web_search", "disabled")]
    got = classify(davinci, counted={"reddit_community_report": 308, "creator_forum_report": 4,
                                     "blackmagic_forum": 6})
    check("A1 the DaVinci shape (one working method; most counted reports from switched-off sources) is limited, "
          "main_sources_not_collected", got == ("limited", "main_sources_not_collected"), str(got))

    quiet = [mrow("github_issues", "no_results", candidates_found=40, accepted_reports=0)]
    check("A2 zero accepted ALONE never limits: a working method that checked the newest release and accepted "
          "nothing, with no counted reports at all, stays operating",
          classify(quiet, counted={}) == ("operating", None), str(classify(quiet, counted={})))
    check("A3 nor with many candidates evaluated and none accepted, when the counted reports come from the "
          "working method's own source",
          classify(quiet, counted={"github_issue": 12}) == ("operating", None))

    old_only = [mrow("github_issues", "success", version="1.9")]
    check("A4 latest-release coverage: no working method has a row for the newest release -> limited, "
          "latest_release_not_checked",
          classify(old_only, latest="2.0", counted={"github_issue": 5}) == ("limited", "latest_release_not_checked"))
    check("A5 an unknown newest release never limits (unknown is not evidence)",
          classify(old_only, latest=None, counted={"github_issue": 5}) == ("operating", None))
    disabled_has_latest = [mrow("github_issues", "success", version="1.9"),
                           mrow("obs_forum", "disabled", version="2.0")]
    check("A6 a switched-off method's row for the newest release does not count as checking it",
          classify(disabled_has_latest, counted={"github_issue": 5})[1] == "latest_release_not_checked")

    half = [mrow("github_issues", "success"), mrow("reddit_search", "disabled")]
    check("A7 source availability needs a STRICT majority uncollected: exactly half stays operating",
          classify(half, counted={"github_issue": 5, "reddit_community_report": 5}) == ("operating", None))
    check("A8 one report more on the switched-off side is limited",
          classify(half, counted={"github_issue": 5, "reddit_community_report": 6})[1]
          == "main_sources_not_collected")
    stale_twin = [mrow("github_issues", "success"), mrow("obs_forum", "success", last_run=STALE)]
    check("A9 a stale method collects nothing: its source counts as uncollected",
          classify(stale_twin, counted={"github_issue": 1, "obs_forum_thread": 3})[1] == "main_sources_not_collected")
    unmapped = [mrow("brand_new_method", "success")]
    check("A10 a method with no declared source type discovers nothing for rule (b) (fails toward less "
          "affirmative)", classify(unmapped, counted={"github_issue": 2})[1] == "main_sources_not_collected")
    check("A11 an impaired or absent product is never relabelled limited",
          classify([mrow("github_issues", "broken")], counted={"reddit_community_report": 9}) == ("impaired", None)
          and classify([mrow("github_issues", "disabled")], counted={"reddit_community_report": 9})
          == ("absent", None))

    gh = [mrow("github_issues", "success"), mrow("reddit_search", "disabled")]
    check("A12 a counted report with no source type is unknown, never uncollected: it cannot make a product limited",
          classify(gh, counted={"github_issue": 2, cov.UNKNOWN_SOURCE: 9}) == ("operating", None))
    check("A13 ...and it is left out of the total too, so it cannot dilute a real majority of switched-off sources",
          classify(gh, counted={"github_issue": 2, "reddit_community_report": 3, cov.UNKNOWN_SOURCE: 5})[1]
          == "main_sources_not_collected")
    unversioned = [mrow("github_issues", "success", version="")]
    check("A14 a working method whose rows carry no version leaves latest-release coverage unknown: not limited",
          classify(unversioned, latest="2.0", counted={"github_issue": 3}) == ("operating", None))
    mixed_versions = [mrow("github_issues", "success", version="1.9"), mrow("obs_forum", "success", version="")]
    check("A15 ...even beside another working method that only has older versions",
          classify(mixed_versions, latest="2.0", counted={"github_issue": 3}) == ("operating", None))
    check("A16 a different spelling of the same version (case, a leading v) still counts as checked",
          classify([mrow("github_issues", "success", version="V2.0")], latest="2.0",
                   counted={"github_issue": 3}) == ("operating", None))
    grace = cov.LATEST_RELEASE_GRACE_DAYS
    check("A17 a newest release younger than the grace period is not yet 'not checked'",
          classify(old_only, latest="2.0", counted={"github_issue": 5},
                   published=NOW - timedelta(days=grace) + timedelta(hours=1)) == ("operating", None))
    check("A18 once the grace period has passed, the same product is limited, latest_release_not_checked",
          classify(old_only, latest="2.0", counted={"github_issue": 5},
                   published=NOW - timedelta(days=grace)) == ("limited", "latest_release_not_checked"))
    check("A19 the grace period is a stated, bounded number of days (one 6-hour cycle < grace < freshness window)",
          isinstance(grace, int) and 1 <= grace < MAX_AGE)


# ------------------------------------------------------------------------------------------------
# [B] the label and company wording
# ------------------------------------------------------------------------------------------------

def section_b() -> None:
    print("\n[B] `limited` collects (reports still count) but is never described as monitored")
    check("B1 the closed vocabulary carries limited with its own label and every limitation code",
          cov.COMMUNITY_LABELS.get("limited") == "Community report collection limited"
          and "limited" in cov.COMMUNITY_STATES
          and set(cov.COMMUNITY_LIMITATIONS) == {"latest_release_not_checked", "main_sources_not_collected"})
    check("B2 a limited community reads like an operating one for the OFFICIAL label (never more affirmative)",
          cov.derive_coverage("healthy", "limited", planned=False) == "full"
          and cov.derive_coverage("disabled", "limited", planned=True) == "impaired"
          and cov.derive_coverage("blocked", "limited", planned=False) == "impaired")
    mixed = [("full", "healthy", "operating"), ("full", "healthy", "limited"), ("official_only", "healthy", "absent")]
    state, label = cov.company_coverage(mixed)
    check("B3 a company never counts a limited product as community-monitored",
          state == "mixed" and "community reports monitored for 1 of 3 products" in label, label)
    check("B4 the daily assessment treats limited as operating (no missing-capability reason)",
          assess.community_reason("limited", [], readable=True) is None
          and assess.community_reason("operating", [], readable=True) is None)
    measured = cov.collection_measurement([mrow("a", "success", candidates_found=5, accepted_reports=1),
                                           mrow("a", "success", candidates_found="x", accepted_reports=None),
                                           mrow("b", "disabled")])
    check("B5 accepted vs attempted is recorded, never decides, and an unreadable count reads 0",
          measured == {"methods_configured": 2, "methods_active": 1, "candidates_evaluated": 5,
                       "reports_accepted": 1}, str(measured))


# ------------------------------------------------------------------------------------------------
# [C] the real build, over the repository's own data
# ------------------------------------------------------------------------------------------------

def section_c() -> None:
    print("\n[C] the real build: limited only ever replaces operating, and says why")
    inputs = cov.load_inputs(now=NOW)
    rows, _companies = cov.build(inputs, now=NOW)
    plain = cov.Inputs(inputs.products, inputs.companies, inputs.sources, inputs.official_rows,
                       inputs.method_rows, inputs.debt, inputs.max_age_days, None, None)
    base = {r["product_id"]: r for r in cov.build(plain, now=NOW)[0]}
    moved = {r["product_id"]: (base[r["product_id"]]["community"], r["community"]) for r in rows
             if r["community"] != base[r["product_id"]]["community"]}
    check("C1 with the K8 inputs absent, nothing is limited (unknown never limits)",
          all(r["community"] != "limited" for r in base.values()))
    check("C2 every product the K8 inputs move goes operating -> limited, and nothing else moves",
          all(v == ("operating", "limited") for v in moved.values())
          and all(r["state"] == base[r["product_id"]]["state"] for r in rows), str(moved))
    check("C3 every limited row names a closed limitation code; no other row carries one",
          all((r["community"] == "limited") == (r.get("community_limitation") in cov.COMMUNITY_LIMITATIONS)
              for r in rows))
    check("C4 the K8 inputs load from the repository (newest record versions, counted source types)",
          bool(inputs.latest_versions) and bool(inputs.counted_sources))


def section_f() -> None:
    print("\n[F] build() itself applies the rule (a constructed catalog, not live data)")
    pids = ("p-sources", "p-latest", "p-fine", "p-new")
    products = [{"id": pid, "company_id": "co"} for pid in pids]
    official = [{"product_id": pid, "state": "healthy"} for pid in pids]

    def r(pid, method, status, version="2.0"):
        return {**mrow(method, status, version=version), "product_id": pid}
    methods = [r("p-sources", "creative_cow_forum_search", "success"), r("p-sources", "reddit_search", "disabled"),
               r("p-latest", "github_issues", "success", version="1.9"),
               r("p-fine", "github_issues", "success"), r("p-new", "github_issues", "success", version="1.9")]
    k8 = cov.Inputs(products, [{"id": "co"}], [], official, methods, [], MAX_AGE,
                    {pid: "2.0" for pid in pids},
                    {"p-sources": {"reddit_community_report": 9, "creator_forum_report": 1},
                     "p-latest": {"github_issue": 4}, "p-fine": {"github_issue": 4}, "p-new": {"github_issue": 4}},
                    {**{pid: NOW - timedelta(days=30) for pid in pids}, "p-new": NOW - timedelta(hours=12)})
    got = {row["product_id"]: (row["community"], row.get("community_limitation"))
           for row in cov.build(k8, now=NOW)[0]}
    check("F1 build() labels each constructed product with its own state and limitation code",
          got == {"p-sources": ("limited", "main_sources_not_collected"),
                  "p-latest": ("limited", "latest_release_not_checked"), "p-fine": ("operating", None),
                  "p-new": ("operating", None)}, str(got))
    check("F3 build() passes the newest record's publication date: a release out for 12 hours (p-new, same rows "
          "as p-latest) is inside the grace period", got.get("p-new") == ("operating", None), str(got.get("p-new")))
    plain = cov.Inputs(products, [{"id": "co"}], [], official, methods, [], MAX_AGE, None, None, None)
    base = {row["product_id"]: row["community"] for row in cov.build(plain, now=NOW)[0]}
    moved = {pid for pid, (comm, _why) in got.items() if comm != base.get(pid)}
    check("F2 the K8 inputs move at least one product, and only operating -> limited (C2 is not vacuous)",
          moved == {"p-sources", "p-latest"} and all(base[pid] == "operating" for pid in moved), f"{moved} {base}")


# ------------------------------------------------------------------------------------------------
# [D] the shipped product layout, rendered
# ------------------------------------------------------------------------------------------------

_RENDER_RB = r"""
require 'liquid'
require 'json'
module JekyllShims
  def relative_url(i) = "/" + i.to_s.sub(%r{\A/}, "")
  def where(input, property, value)
    input = input.values if input.is_a?(Hash)
    return input unless input.respond_to?(:select)
    input.select { |item| item.is_a?(Hash) && item[property].to_s == value.to_s }
  end
end
Liquid::Template.register_filter(JekyllShims)
payload = JSON.parse(File.read(ARGV[0]))
print Liquid::Template.parse(payload['layout']).render!('site' => payload['site'], 'page' => payload['page'])
"""
LAYOUT = _AUX / "_layouts" / "aux-patch-product.html"


def render_product(coverage_row: dict) -> str | None:
    ruby = shutil.which("ruby")
    if not ruby:
        return None
    text = LAYOUT.read_text(encoding="utf-8").split("---", 2)[-1]
    text = re.sub(r"\{%-?\s*include\s.*?-?%\}", "", text, flags=re.S)
    data = {n: yaml.safe_load((_AUX / "_data" / f"{n}.yml").read_text(encoding="utf-8"))
            for n in ("patch_companies", "patch_products")}
    product = next(p for p in data["patch_products"] if p.get("id") == "blackmagic-davinci")
    data["coverage_state"] = {"products": [coverage_row], "companies": []}
    page = {"company_id": product.get("company_id"), "product_id": "blackmagic-davinci"}
    with tempfile.TemporaryDirectory() as td:
        script, payload = Path(td) / "r.rb", Path(td) / "p.json"
        script.write_text(_RENDER_RB, encoding="utf-8")
        payload.write_text(json.dumps({"layout": text, "page": page, "site": {"data": data, "pages": []}},
                                      default=str), encoding="utf-8")
        out = subprocess.run([ruby, str(script), str(payload)], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=180)
    if out.returncode != 0:
        if "cannot load such file -- liquid" in (out.stderr or ""):
            return None
        raise RuntimeError(out.stderr[-400:])
    return out.stdout


def section_d() -> None:
    print("\n[D] the shipped product page says limited, and why, where it used to say monitored")
    row = {"product_id": "blackmagic-davinci", "state": "full", "label": cov.COVERAGE_LABELS["full"],
           "official": "healthy", "community": "limited", "community_limitation": "main_sources_not_collected"}
    limited = render_product(row)
    operating = render_product({**row, "community": "operating", "community_limitation": None})
    if limited is None or operating is None:
        for n in ("D1", "D2", "D3"):
            check(f"{n} could not render: ruby/liquid unavailable", False, "install ruby + the liquid gem")
        return
    want = (f"{cov.COMMUNITY_LABELS['limited']}: "
            f"{cov.COMMUNITY_LIMITATIONS['main_sources_not_collected']}.")
    line = re.search(r"<strong>Coverage:</strong>(.*?)</div>", limited, flags=re.S)
    card = re.search(r"<h3>Consensus method</h3>(.*?)</ul>", limited, flags=re.S)
    check("D1 the limited page's Coverage line AND its consensus-method card each print the label and its measured "
          "reason, and the page never says 'Community reports monitored'",
          line is not None and want in line.group(1) and card is not None and want in card.group(1)
          and cov.COMMUNITY_LABELS["operating"] not in limited, want)
    check("D2 the operating page still prints 'Community reports monitored' (the render is not vacuous)",
          f"{cov.COMMUNITY_LABELS['operating']}." in operating and cov.COMMUNITY_LABELS["limited"] not in operating)
    late = render_product({**row, "community_limitation": "latest_release_not_checked"})
    check("D3 each limitation code renders its own sentence, byte-equal to the projection's vocabulary",
          f"{cov.COMMUNITY_LIMITATIONS['latest_release_not_checked']}." in late
          and "no community reports are counted" not in limited)


# ------------------------------------------------------------------------------------------------
# [E] K7: the "no verdict yet" line states the actual rule, identically in Python and Liquid
# ------------------------------------------------------------------------------------------------

GATE = _AUX / "_includes" / "patch-verdict-gate.html"
OLD_CLAIM = "independently by two or more users"


def _liquid_line(src: str, *, release_line: bool, in_scope: bool, count: int) -> str:
    """The gate's count > 1 sentence with its two Liquid conditions resolved by hand."""
    m = re.search(r"\{%-?\s*elsif pvg_count > 1\s*-?%\}.*?\{%-?\s*capture gate_body\s*-?%\}(.*?)\{%-?\s*endcapture",
                  src, flags=re.S)
    liquid = m.group(1) if m else ""
    scope = re.compile(r"\{% if pvg_record\.update_identity_scope == 'release_line' %\}this release line"
                       r"\{% else %\}this exact update\{% endif %\}")
    unless = re.compile(r"\{% unless pvg_volume_products contains pvg_record\.product_id %\}(.*?)\{% endunless %\}",
                        re.S)
    if not scope.search(liquid) or not unless.search(liquid):
        return ""
    flat = scope.sub("this release line" if release_line else "this exact update", liquid)
    flat = unless.sub(lambda u: "" if in_scope else u.group(1), flat)
    # The closing instruction: the gate's current-release tail (these pages are not superseded; the historical tail
    # is pinned by test_truthful_presentation).
    tail = re.search(r"\{%-? else -%\}\s*\{%-? assign pvg_tail_one = '[^']*' -%\}\s*"
                     r"\{%-? assign pvg_tail_many = '([^']*)' -%\}", src)
    if not tail:
        return ""
    return flat.replace("{{ pvg_count }}", str(count)).replace("{{ pvg_tail_many }}", tail.group(1))


def section_e() -> None:
    print("\n[E] K7: the no-verdict line states the actual rule, identically in both copies")
    body = pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"), {"update_identity_scope": ""}, 7)
    line = pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"),
                          {"update_identity_scope": "release_line", "product_id": "blackmagic-davinci"}, 65)
    member = sorted(pd.VOLUME_PRODUCTS)[0]
    scoped = pd.public_body(pd.Decision(pd.INSUFFICIENT_DATA, "R5"), {"product_id": member}, 40)
    tail = "; this product is not one of them."
    check("E1 the Python line names the actual rule (reviewed + confirmed, or the volume minimum) and no longer "
          "claims a two-user confirmation test",
          OLD_CLAIM not in body and "has been reviewed and confirmed for a verdict" in body
          and f"at {pd.VOLUME_MIN_INDEPENDENT} or more separate accepted reports" in body
          and body.startswith("No verdict yet: 7 user reports are matched to this exact update")
          and "this release line" in line, body)
    check("E5 a product outside the count rule is told so (a 65-report DaVinci page), a product inside it is not",
          tail in line and "blackmagic-davinci" not in pd.VOLUME_PRODUCTS and tail in body
          and tail not in scoped and f"at {pd.VOLUME_MIN_INDEPENDENT} or more separate accepted reports." in scoped,
          f"{line!r} / {scoped!r}")
    src = GATE.read_text(encoding="utf-8")
    pairs = [(_liquid_line(src, release_line=False, in_scope=False, count=7), body),
             (_liquid_line(src, release_line=True, in_scope=False, count=65), line),
             (_liquid_line(src, release_line=False, in_scope=True, count=40), scoped)]
    check("E2 the Liquid gate's sentence is byte-identical to the Python line (in and out of the count rule)",
          all(a == b and a for a, b in pairs), str([a for a, b in pairs if a != b])[:400])
    listed = re.search(r'assign pvg_volume_products = "([^"]*)" \| split: ","', src)
    check("E6 the gate's product list is exactly lib/patch_decision.VOLUME_PRODUCTS",
          listed is not None and set(listed.group(1).split(",")) == set(pd.VOLUME_PRODUCTS),
          listed.group(1) if listed else "no list")
    sec = pd.public_body(pd.Decision(pd.SECURITY_UPDATE, "R2", security=True), {}, 4)
    check("E3 the security line no longer claims the two-user test either",
          OLD_CLAIM not in sec and "has been reviewed and confirmed" in sec, sec)
    shipped = [p for p in list((_AUX / "_includes").glob("*.html")) + list((_AUX / "_layouts").glob("*.html"))
               + [_SCRIPTS / "lib" / "patch_decision.py"]
               if OLD_CLAIM in (re.sub(r"#.*", "", p.read_text(encoding="utf-8")) if p.suffix == ".py"
                                else p.read_text(encoding="utf-8"))]
    check("E4 no shipped template or the decision module still prints the old claim", not shipped, str(shipped))


def main() -> int:
    for section in (section_a, section_b, section_c, section_f, section_d, section_e):
        try:
            section()
        except Exception:  # noqa: BLE001 -- a crash is a failure, never a pass
            RESULTS["failed"] += 1
            traceback.print_exc()
    print(f"\nResults: {RESULTS['passed']}/{RESULTS['passed'] + RESULTS['failed']} passed, "
          f"{RESULTS['failed']} failed")
    return 1 if RESULTS["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
