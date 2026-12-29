---
layout: aux-update
title: GitHub / Copilot Secret scanning adds Anthropic and Baseten detectors official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Secret scanning adds Anthropic and Baseten detectors.
permalink: /updates/github/github/secret-scanning-adds-anthropic-and-baseten-detectors/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
update_download_url: ''
update_version: Secret scanning adds Anthropic and Baseten detectors
update_logo_text: GIT
update_published_at: '2026-12-26T20:43:11Z'
update_last_checked: '2026-12-27T00:04:02Z'
source_last_checked: '2026-12-29T10:01:10Z'
official_body_last_checked: '2026-12-29T10:01:10Z'
record_last_updated: '2026-12-27T00:04:02Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Secret scanning adds Anthropic and Baseten detectors
update_detail_title: GitHub / Copilot Secret scanning adds Anthropic and Baseten detectors
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Secret scanning adds Anthropic and Baseten detectors has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Secret scanning adds Anthropic and Baseten detectors.
release_summary: "This update expands secret scanning's detection coverage:\n\n\n\n New detectors: Secret scanning now alerts\
  \ you when it detects Anthropic OAuth tokens and client secrets, Baseten API keys, LogicMonitor SCIM tokens, and Stone Pagamentos\
  \ Transactional PRD API keys in your repositories.\n Push protection by default: When push protection is enabled, it now\
  \ blocks Anthropic OAuth tokens and client secrets by default.\n\n Secret scanning partner\n When a Baseten API key is found\
  \ in a public repository, GitHub reports it to Baseten through the secret scanning partnership program so the key can be\
  \ revoked or rotated.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider Secret type Baseten baseten_api_key\n Detectors added\n\n\
  \n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider Secret type Anthropic anthropic_oauth_access_token\
  \ Anthropic anthropic_oauth_client_secret Anthropic anthropic_oauth_refresh_token Baseten baseten_api_key LogicMonitor logicmonitor_scim_token\
  \ STONE PAGAMENTOS S.A. transactional_prd_api_key\n Partner alerts notify the secret issuer when a secret is found in a\
  \ public repository through the secret scanning partnership program . User alerts notify you when a secret is found in your\
  \ repository.\n\n\n Push protection defaults expanded\n The following detectors are now included in push protection by default.\
  \ When push protection is enabled, commits that contain these secrets are blocked.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\
  \n\n\n\n\n Provider Secret type Anthropic anthropic_oauth_access_token Anthropic anthropic_oauth_client_secret Anthropic\
  \ anthropic_oauth_refresh_token\n These updates are free for public repositories and available for organization-owned private\
  \ and internal repositories with GitHub Secret Protection.\n\n\n Learn more\n Learn more about secret scanning and see the\
  \ full list of supported secrets .\n\n\n The post Secret scanning adds Anthropic and Baseten detectors appeared first on\
  \ The GitHub Blog ."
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
- at: '2026-12-26T20:43:11Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-27T00:04:19Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-28T09:27:37Z'
  url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-28T18:05:10Z'
  url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-28T22:50:52Z'
  url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-29T06:04:17Z'
  url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-29T10:01:10Z'
  url: https://blog.github.com/changelog/2026-12-26-secret-scanning-adds-anthropic-and-baseten-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "This update expands secret scanning's detection coverage:\n\n\n\n New detectors: Secret scanning\
  \ now alerts you when it detects Anthropic OAuth tokens and client secrets, Baseten API keys, LogicMonitor SCIM tokens,\
  \ and Stone Pagamentos Transactional PRD API keys in your repositories.\n Push protection by default: When push protection\
  \ is enabled, it now blocks Anthropic OAuth tokens and client secrets by default.\n\n Secret scanning partner\n When a Baseten\
  \ API key is found in a public repository, GitHub reports it to Baseten through the secret scanning partnership program\
  \ so the key can be revoked or rotated.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider Secret type Baseten baseten_api_key\n Detectors\
  \ added\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider Secret type Anthropic anthropic_oauth_access_token\
  \ Anthropic anthropic_oauth_client_secret Anthropic anthropic_oauth_refresh_token Baseten baseten_api_key LogicMonitor logicmonitor_scim_token\
  \ STONE PAGAMENTOS S.A. transactional_prd_api_key\n Partner alerts notify the secret issuer when a secret is found in a\
  \ public repository through the secret scanning partnership program . User alerts notify you when a secret is found in your\
  \ repository.\n\n\n Push protection defaults expanded\n The following detectors are now included in push protection by default.\
  \ When push protection is enabled, commits that contain these secrets are blocked.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\
  \n\n\n\n\n Provider Secret type Anthropic anthropic_oauth_access_token Anthropic anthropic_oauth_client_secret Anthropic\
  \ anthropic_oauth_refresh_token\n These updates are free for public repositories and available for organization-owned private\
  \ and internal repositories with GitHub Secret Protection.\n\n\n Learn more\n Learn more about secret scanning and see the\
  \ full list of supported secrets .\n\n\n The post Secret scanning adds Anthropic and Baseten detectors appeared first on\
  \ The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
