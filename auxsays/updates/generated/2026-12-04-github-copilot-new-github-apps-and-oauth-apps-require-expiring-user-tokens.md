---
layout: aux-update
title: GitHub / Copilot New GitHub Apps and OAuth apps require expiring user tokens official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for New GitHub Apps and OAuth apps require expiring
  user tokens.
permalink: /updates/github/github/new-github-apps-and-oauth-apps-require-expiring-user-tokens/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
update_download_url: ''
update_version: New GitHub Apps and OAuth apps require expiring user tokens
update_logo_text: GIT
update_published_at: '2026-12-04T22:59:55Z'
update_last_checked: '2026-12-05T00:18:38Z'
source_last_checked: '2026-12-07T00:15:03Z'
official_body_last_checked: '2026-12-07T00:15:03Z'
record_last_updated: '2026-12-05T00:18:38Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot New GitHub Apps and OAuth apps require expiring user tokens
update_detail_title: GitHub / Copilot New GitHub Apps and OAuth apps require expiring user tokens
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot New GitHub Apps and OAuth apps require expiring user tokens has an official AUXSAYS record.
  Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot New GitHub Apps and OAuth apps require expiring user tokens.
release_summary: "Starting January 5, 2027, newly registered GitHub Apps and OAuth apps support only expiring user access\
  \ tokens. Tokens issued before then aren't affected.\n\n\n Expiring user tokens were already turned on by default for new\
  \ apps, but you could opt out during registration and issue user tokens that never expired. A non-expiring token stays valid\
  \ until it's revoked, so a leaked token can be used indefinitely. Requiring expiration limits that exposure for every new\
  \ app.\n\n\n\n When you register a new GitHub App or OAuth app starting January 5, 2027, the setting to opt out of user\
  \ token expiration will no longer be available.\n User access tokens for new apps expire after eight hours. Your app uses\
  \ the refresh token it receives to get a new access token without asking the user to sign in again.\n Tokens that were already\
  \ issued aren't affected by this change.\n\n If you're building a new app, make sure your app or authentication SDK supports\
  \ the refresh token flow before you register it. This change applies to GitHub.com and GHE.com starting January 5, 2027.\n\
  \n\n For implementation details, see Refreshing user access tokens and the \"Expiring access tokens\" section of Authorizing\
  \ OAuth apps .\n\n\n The post New GitHub Apps and OAuth apps require expiring user tokens appeared first on The GitHub Blog\
  \ ."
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
- at: '2026-12-04T22:59:55Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-05T00:19:08Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-06T00:16:04Z'
  url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-06T07:01:30Z'
  url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-06T10:21:45Z'
  url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-06T17:29:57Z'
  url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-07T00:15:03Z'
  url: https://blog.github.com/changelog/2026-12-04-require-expiring-user-tokens-for-new-github-apps-and-oauth-apps-ga-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Starting January 5, 2027, newly registered GitHub Apps and OAuth apps support only expiring user\
  \ access tokens. Tokens issued before then aren't affected.\n\n\n Expiring user tokens were already turned on by default\
  \ for new apps, but you could opt out during registration and issue user tokens that never expired. A non-expiring token\
  \ stays valid until it's revoked, so a leaked token can be used indefinitely. Requiring expiration limits that exposure\
  \ for every new app.\n\n\n\n When you register a new GitHub App or OAuth app starting January 5, 2027, the setting to opt\
  \ out of user token expiration will no longer be available.\n User access tokens for new apps expire after eight hours.\
  \ Your app uses the refresh token it receives to get a new access token without asking the user to sign in again.\n Tokens\
  \ that were already issued aren't affected by this change.\n\n If you're building a new app, make sure your app or authentication\
  \ SDK supports the refresh token flow before you register it. This change applies to GitHub.com and GHE.com starting January\
  \ 5, 2027.\n\n\n For implementation details, see Refreshing user access tokens and the \"Expiring access tokens\" section\
  \ of Authorizing OAuth apps .\n\n\n The post New GitHub Apps and OAuth apps require expiring user tokens appeared first\
  \ on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
