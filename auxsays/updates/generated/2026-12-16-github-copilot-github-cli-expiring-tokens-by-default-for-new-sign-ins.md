---
layout: aux-update
title: 'GitHub / Copilot GitHub CLI: Expiring tokens by default for new sign-ins official update breakdown'
description: 'Official GitHub / Copilot update record captured from GitHub for GitHub CLI: Expiring tokens by default for
  new sign-ins.'
permalink: /updates/github/github/github-cli-expiring-tokens-by-default-for-new-sign-ins/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-16-github-cli-expiring-tokens-by-default-for-new-logins-ga/
update_download_url: ''
update_version: 'GitHub CLI: Expiring tokens by default for new sign-ins'
update_logo_text: GIT
update_published_at: '2026-12-16T21:58:26Z'
update_last_checked: '2026-12-17T03:25:10Z'
source_last_checked: '2026-12-17T22:00:08Z'
official_body_last_checked: '2026-12-17T22:00:08Z'
record_last_updated: '2026-12-17T03:25:10Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: 'GitHub / Copilot GitHub CLI: Expiring tokens by default for new sign-ins'
update_detail_title: 'GitHub / Copilot GitHub CLI: Expiring tokens by default for new sign-ins'
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: 'GitHub / Copilot GitHub CLI: Expiring tokens by default for new sign-ins has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.'
official_summary: 'GitHub published GitHub / Copilot GitHub CLI: Expiring tokens by default for new sign-ins.'
release_summary: "Starting with GitHub CLI 2.108, when you sign in with gh auth login through the OAuth device flow in your\
  \ browser, GitHub CLI will request short-lived OAuth access tokens by default. Since October, you've been able to opt in\
  \ to expiring tokens . GitHub CLI automatically refreshes them when needed, so you can stay signed in while limiting how\
  \ long a leaked access token can be used.\n\n\n Sign in again to switch\n Your existing credentials won't automatically\
  \ change. We strongly recommend that you sign out with gh auth logout , then sign in again with gh auth login to switch\
  \ to expiring tokens. You no longer need the --expiring flag.\n\n\n Using expiring tokens with Git\n If you use Git over\
  \ HTTPS, use gh auth setup-git to configure GitHub CLI as your credential helper so it can refresh tokens for Git. We recommend\
  \ Git 2.46 or later so GitHub CLI can tell credential caching helpers not to store expiring tokens. See using expiring tokens\
  \ with Git for details.\n\n\n Things to watch out for\n If a script or extension needs your CLI access token, retrieve it\
  \ with gh auth token when needed instead of caching it. GitHub CLI refreshes the token it manages, but it can't update a\
  \ copy your script has already saved.\n\n\n Who can use it\n Expiring tokens are available on github.com, ghe.com, and GitHub\
  \ Enterprise Server 3.23 and later. On earlier versions of GitHub Enterprise Server, GitHub CLI falls back to a non-expiring\
  \ token.\n\n\n The new default applies to new OAuth sign-ins. Tokens you supply yourself aren't affected.\n\n\n Opting out\n\
  \ If you need a non-expiring token, use gh auth login --no-expiring , or set expiring_credentials to disabled in your GitHub\
  \ CLI configuration. The --expiring flag of gh auth login is now deprecated.\n\n\n For troubleshooting or to share feedback,\
  \ see the pinned expiring tokens issue in the cli/cli repository .\n\n\n The post GitHub CLI: Expiring tokens by default\
  \ for new sign-ins appeared first on The GitHub Blog ."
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
- at: '2026-12-16T21:58:26Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-17T03:25:33Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-16-github-cli-expiring-tokens-by-default-for-new-logins-ga/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-17T03:25:10Z'
  url: https://blog.github.com/changelog/2026-12-16-github-cli-expiring-tokens-by-default-for-new-logins-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T07:51:51Z'
  url: https://blog.github.com/changelog/2026-12-16-github-cli-expiring-tokens-by-default-for-new-logins-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T15:06:27Z'
  url: https://blog.github.com/changelog/2026-12-16-github-cli-expiring-tokens-by-default-for-new-logins-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T22:00:08Z'
  url: https://blog.github.com/changelog/2026-12-16-github-cli-expiring-tokens-by-default-for-new-logins-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Starting with GitHub CLI 2.108, when you sign in with gh auth login through the OAuth device flow\
  \ in your browser, GitHub CLI will request short-lived OAuth access tokens by default. Since October, you've been able to\
  \ opt in to expiring tokens . GitHub CLI automatically refreshes them when needed, so you can stay signed in while limiting\
  \ how long a leaked access token can be used.\n\n\n Sign in again to switch\n Your existing credentials won't automatically\
  \ change. We strongly recommend that you sign out with gh auth logout , then sign in again with gh auth login to switch\
  \ to expiring tokens. You no longer need the --expiring flag.\n\n\n Using expiring tokens with Git\n If you use Git over\
  \ HTTPS, use gh auth setup-git to configure GitHub CLI as your credential helper so it can refresh tokens for Git. We recommend\
  \ Git 2.46 or later so GitHub CLI can tell credential caching helpers not to store expiring tokens. See using expiring tokens\
  \ with Git for details.\n\n\n Things to watch out for\n If a script or extension needs your CLI access token, retrieve it\
  \ with gh auth token when needed instead of caching it. GitHub CLI refreshes the token it manages, but it can't update a\
  \ copy your script has already saved.\n\n\n Who can use it\n Expiring tokens are available on github.com, ghe.com, and GitHub\
  \ Enterprise Server 3.23 and later. On earlier versions of GitHub Enterprise Server, GitHub CLI falls back to a non-expiring\
  \ token.\n\n\n The new default applies to new OAuth sign-ins. Tokens you supply yourself aren't affected.\n\n\n Opting out\n\
  \ If you need a non-expiring token, use gh auth login --no-expiring , or set expiring_credentials to disabled in your GitHub\
  \ CLI configuration. The --expiring flag of gh auth login is now deprecated.\n\n\n For troubleshooting or to share feedback,\
  \ see the pinned expiring tokens issue in the cli/cli repository .\n\n\n The post GitHub CLI: Expiring tokens by default\
  \ for new sign-ins appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
