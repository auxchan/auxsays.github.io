#!/usr/bin/env python3
"""A vendor retitling a changelog entry refreshes its record instead of writing a second page.

For the rss-feed and html-changelog adapters the record identity is the vendor's headline
(`version` = entry title). When the vendor edited a headline, the same entry URL produced a second
record and a duplicate public page (two Netlify and two GitHub pairs existed). The writer now also
matches an existing record of the SAME product whose source URL is the incoming entry's own URL --
but only for those per-entry adapters and never for the product's listing URL, so records that
share one page (Microsoft 365 Apps / PowerPoint cite one release-notes page for every build) never
merge.

Offline: temp directories only, and every socket is refused while the checks run.
"""
from __future__ import annotations

import socket
import sys
import tempfile
import traceback
import urllib.request
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "auxsays" / "scripts"))

from lib import write_update_record as wur  # noqa: E402

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"\n        {detail}" if detail else ""))
        _ERRORS.append(label)


def _refuse(*_a, **_k):
    raise AssertionError("network used by an offline test")


LISTING_GH = "https://github.blog/changelog/"
ENTRY_GH = "https://github.blog/changelog/2026-10-15-copilot-in-slack-and-teams-adds-model-and-repository-updates"
LISTING_NF = "https://www.netlify.com/changelog/"
ENTRY_NF = "https://www.netlify.com/changelog/2026-12-08-netlify-server-pricing/"


def rss_record(title: str, link: str, product_id: str = "github", published: str = "2026-10-16T07:00:00Z") -> dict:
    """The shape adapters/rss_feed.py emits."""
    return {
        "record_id": f"rss:{product_id}:{link}", "company_id": product_id, "product_id": product_id,
        "company": "GitHub", "software": "GitHub / Copilot", "version": title, "title": title,
        "published_at": published, "source_url": link, "official_url": LISTING_GH,
        "body": f"{title}. The entry body as the feed gives it.", "summary": title,
        "source_type": "rss-feed", "capture_status": "captured-from-rss-feed",
    }


def html_record(title: str, link: str) -> dict:
    """The shape adapters/html_changelog.py emits for a Netlify entry."""
    return {
        "record_id": f"html:netlify:{abs(hash(title))}", "company_id": "netlify", "product_id": "netlify",
        "company": "Netlify", "software": "Netlify", "version": title, "title": title,
        "published_at": "2026-12-08T00:00:00Z", "source_url": link, "official_url": LISTING_NF,
        "body": f"{title}. Entry body text.", "summary": "",
        "source_type": "html-changelog", "capture_status": "captured-from-official-html",
    }


def files(out: Path) -> list[str]:
    return sorted(p.name for p in out.glob("*.md"))


def front_of(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1]) or {}


def run() -> int:
    print("=" * 74)
    print("Entry-URL identity: a retitled changelog entry is one record")
    print("=" * 74)

    # 1. rss-feed: the GitHub pair, the second title arriving after the first was written.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        p1, a1 = wur.write_record(out, rss_record(
            "Multi-repo support and other improvements for GitHub Copilot in Slack and Microsoft Teams", ENTRY_GH))
        p2, a2 = wur.write_record(out, rss_record(
            "Multi-repo support and other improvements for GitHub in Slack and Teams", ENTRY_GH + "/"))
        check("E1 rss-feed: the same entry URL under a new title refreshes the existing record, no second file",
              a1 == "created" and a2 != "created" and p2 == p1 and files(out) == [p1.name],
              f"{a1} {a2} {files(out)}")

    # 2. html-changelog: the Netlify pair.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        p1, a1 = wur.write_record(out, html_record("Netlify Server: announcing GA date and pricing", ENTRY_NF))
        p2, a2 = wur.write_record(out, html_record("Netlify Server: announcing the GA date and pricing", ENTRY_NF))
        check("E2 html-changelog: the same entry URL under a new title refreshes the existing record",
              a1 == "created" and a2 != "created" and p2 == p1 and len(files(out)) == 1,
              f"{a1} {a2} {files(out)}")

    # 3. an rss item with no link falls back to the listing URL: that is NOT an entry identity.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        wur.write_record(out, rss_record("First entry", LISTING_GH))
        _, a2 = wur.write_record(out, rss_record("Second, different entry", LISTING_GH))
        check("E3 two entries citing only the product's listing URL stay two records",
              a2 == "created" and len(files(out)) == 2, f"{a2} {files(out)}")

    # 4. a shared release-notes page (PowerPoint / Microsoft 365 Apps shape) never matches by URL.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        shared = "https://learn.microsoft.com/en-us/officeupdates/current-channel"

        def ppt(version: str, build: str, date: str) -> dict:
            return {"company_id": "microsoft", "product_id": "microsoft-powerpoint", "software": "Microsoft PowerPoint",
                    "version": version, "update_version": version, "target_build": build, "published_at": date,
                    "title": f"Microsoft PowerPoint {version} (Build {build})", "source_url": shared + "#v" + version,
                    "official_url": shared, "body": f"Notes for {version}.", "official_source_type": "release_notes"}
        wur.write_record(out, ppt("2607", "19929.20090", "2026-07-23T00:00:00Z"))
        # Same day as the existing record, so only the source-type gate can refuse the match.
        incoming = ppt("2608", "20026.20112", "2026-07-23T00:00:00Z")
        incoming["source_url"] = shared + "#v2607"  # even an identical URL: release_notes is not a per-entry type
        matched = wur._matching_existing_path(out, incoming)
        _, a2 = wur.write_record(out, incoming)
        check("E4 a release_notes record sharing another version's URL is never matched by URL",
              matched is None and a2 == "created" and len(files(out)) == 2,
              f"matched={matched} {a2} {files(out)}")

    # 5. the URL match is product-scoped.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        wur.write_record(out, rss_record("Shared post", ENTRY_GH, product_id="github"))
        _, a2 = wur.write_record(out, rss_record("Shared post, other product", ENTRY_GH, product_id="figma"))
        check("E5 another product's record with the same entry URL is never refreshed",
              a2 == "created" and len(files(out)) == 2
              and {front_of(p).get("product_id") for p in out.glob("*.md")} == {"github", "figma"},
              f"{a2} {files(out)}")

    # 6. a stable alias URL (/releases/latest) shared by entries of DIFFERENT days is not one entry:
    #    a retitle keeps its publication day, a new release behind the alias does not.
    alias = "https://github.blog/changelog/releases/latest"
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        p1, _ = wur.write_record(out, rss_record("Release 1.0", alias, published="2026-10-16T07:00:00Z"))
        p2, a2 = wur.write_record(out, rss_record("Release 1.1", alias, published="2026-10-23T07:00:00Z"))
        check("E6 the same entry URL on a DIFFERENT publication day is a new record, the old one untouched",
              a2 == "created" and p2 != p1 and len(files(out)) == 2
              and front_of(p1).get("update_version") == "Release 1.0",
              f"{a2} {files(out)}")

    # 7. once two records of the product hold a URL, it no longer identifies one entry: a same-day
    #    entry with a new title behind it is created, never merged into whichever holder sorts first.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        p1, _ = wur.write_record(out, rss_record("Release 1.0", alias, published="2026-10-16T07:00:00Z"))
        wur.write_record(out, rss_record("Release 1.1", alias, published="2026-10-23T07:00:00Z"))
        incoming = rss_record("Release 1.0.1 hotfix", alias, published="2026-10-16T19:00:00Z")
        matched = wur._matching_existing_path(out, incoming)
        _, a3 = wur.write_record(out, incoming)
        check("E7 a URL held by two records of the product is not an entry identity: the entry is created",
              matched is None and a3 == "created" and len(files(out)) == 3
              and front_of(p1).get("update_version") == "Release 1.0",
              f"matched={matched} {a3} {files(out)}")

    print()
    print("=" * 74)
    total = _PASS + _FAIL
    print(f"Results: {_PASS}/{total} passed, {_FAIL} failed")
    if _ERRORS:
        print("Failed tests:")
        for error in _ERRORS:
            print(f"  - {error}")
    print("=" * 74)
    return 0 if _FAIL == 0 else 1


def main() -> int:
    real_connect, real_create, real_urlopen = socket.socket.connect, socket.create_connection, urllib.request.urlopen
    socket.socket.connect = _refuse
    socket.create_connection = _refuse
    urllib.request.urlopen = _refuse
    try:
        return run()
    finally:
        socket.socket.connect, socket.create_connection, urllib.request.urlopen = real_connect, real_create, real_urlopen


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
