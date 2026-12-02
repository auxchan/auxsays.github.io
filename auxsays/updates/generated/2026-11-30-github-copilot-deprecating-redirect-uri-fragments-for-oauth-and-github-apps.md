---
layout: aux-update
title: GitHub / Copilot Deprecating redirect URI fragments for OAuth and GitHub Apps official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Deprecating redirect URI fragments for OAuth
  and GitHub Apps.
permalink: /updates/github/github/deprecating-redirect-uri-fragments-for-oauth-and-github-apps/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://github.blog/changelog/2026-11-30-deprecating-redirect-uri-fragments-for-oauth-and-github-apps
update_download_url: ''
update_version: Deprecating redirect URI fragments for OAuth and GitHub Apps
update_logo_text: GIT
update_published_at: '2026-11-30T23:04:03Z'
update_last_checked: '2026-12-01T05:43:43Z'
source_last_checked: '2026-12-02T05:46:27Z'
official_body_last_checked: '2026-12-02T05:46:27Z'
record_last_updated: '2026-12-02T05:46:27Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Deprecating redirect URI fragments for OAuth and GitHub Apps
update_detail_title: GitHub / Copilot Deprecating redirect URI fragments for OAuth and GitHub Apps
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Deprecating redirect URI fragments for OAuth and GitHub Apps has an official AUXSAYS record.
  Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Deprecating redirect URI fragments for OAuth and GitHub Apps.
release_summary: "Starting February 1, 2027, GitHub will reject OAuth authorization requests that use a redirect URI containing\
  \ a URL fragment. If your app’s callback URL includes a fragment, remove it now to avoid disruption.\n\n\n Redirect URIs\
  \ with fragments aren’t part of the OAuth 2.0 specification ( RFC 6749 section 3.1.2.3 compliance) and introduce a security\
  \ risk, since a fragment can be used to intercept an authorization code or token during a redirect. If your GitHub App or\
  \ OAuth app registers a callback URL containing a # fragment, you’re affected by these changes.\n\n\n After the enforcement\
  \ of the deprecation, developers will no longer be able to register or use a redirect URI that contains a URL fragment.\
  \ In the meantime, you’ll see a warning in your app’s settings, and users signing in through your app will see a caution\
  \ message.\n\n\n\n\n\n These changes apply to github.com across the Free, Team, and Enterprise Cloud plans and are not applicable\
  \ to GitHub Enterprise Server.\n\n\n Learn more about user authorization callback URLs in GitHub Apps and OAuth apps .\n\
  \n\n\n The post Deprecating redirect URI fragments for OAuth and GitHub Apps appeared first on The GitHub Blog ."
consensus_report: Confirmed patch-specific consensus collection is deferred. This page currently reflects official-source
  ingestion only.
evidence_state: official_only
evidence_state_label: Official source only
intelligence_stage: official_live
official_source_captured: true
confirmed_patch_specific_report_count: 0
evidence_last_checked: ''
known_issues_present: null
consensus_collection_status: deferred_official_only
consensus_match_policy: confirmed_patch_specific_reports_v1
consensus_match_policy_label: Confirmed patch-specific reports only
consensus_report_count_label: confirmed patch-specific reports
consensus_report_weighting: equal_per_confirmed_report
consensus_low_context_policy: excluded
complaint_themes: []
status_events:
- at: '2026-11-30T23:04:03Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-01T05:43:50Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://github.blog/changelog/2026-11-30-deprecating-redirect-uri-fragments-for-oauth-and-github-apps
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-01T05:43:43Z'
  url: https://github.blog/changelog/2026-11-30-deprecating-redirect-uri-fragments-for-oauth-and-github-apps
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-02T05:46:27Z'
  url: https://blog.github.com/changelog/2026-11-30-deprecating-redirect-uri-fragments-for-oauth-and-github-apps/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Starting February 1, 2027, GitHub will reject OAuth authorization requests that use a redirect\
  \ URI containing a URL fragment. If your app’s callback URL includes a fragment, remove it now to avoid disruption.\n\n\n\
  \ Redirect URIs with fragments aren’t part of the OAuth 2.0 specification ( RFC 6749 section 3.1.2.3 compliance) and introduce\
  \ a security risk, since a fragment can be used to intercept an authorization code or token during a redirect. If your GitHub\
  \ App or OAuth app registers a callback URL containing a # fragment, you’re affected by these changes.\n\n\n After the enforcement\
  \ of the deprecation, developers will no longer be able to register or use a redirect URI that contains a URL fragment.\
  \ In the meantime, you’ll see a warning in your app’s settings, and users signing in through your app will see a caution\
  \ message.\n\n\n\n\n\n These changes apply to github.com across the Free, Team, and Enterprise Cloud plans and are not applicable\
  \ to GitHub Enterprise Server.\n\n\n Learn more about user authorization callback URLs in GitHub Apps and OAuth apps .\n\
  \n\n The post Deprecating redirect URI fragments for OAuth and GitHub Apps appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
