---
layout: aux-update
title: GitHub / Copilot Secret scanning for GitHub Actions workflow logs is generally available official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Secret scanning for GitHub Actions workflow
  logs is generally available.
permalink: /updates/github/github/secret-scanning-for-github-actions-workflow-logs-is-generally-available/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-08-secret-scanning-alerts-for-github-actions-workflow-logs/
update_download_url: ''
update_version: Secret scanning for GitHub Actions workflow logs is generally available
update_logo_text: GIT
update_published_at: '2026-12-08T21:48:06Z'
update_last_checked: '2026-12-09T06:31:14Z'
source_last_checked: '2026-12-09T06:31:14Z'
official_body_last_checked: '2026-12-09T06:31:14Z'
record_last_updated: '2026-12-09T06:31:14Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Secret scanning for GitHub Actions workflow logs is generally available
update_detail_title: GitHub / Copilot Secret scanning for GitHub Actions workflow logs is generally available
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Secret scanning for GitHub Actions workflow logs is generally available has an official AUXSAYS
  record. Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Secret scanning for GitHub Actions workflow logs is generally available.
release_summary: "Secret scanning alerts for GitHub Actions workflow logs are now generally available. They flag supported\
  \ secrets exposed in workflow logs, in addition to the masking that Actions already applies.\n\n\n Alerts\n When a workflow\
  \ run completes, secret scanning checks its logs for supported provider patterns and creates alerts in your repository.\
  \ Filter your repository's secret scanning alerts by location:actions-logs to find them. Alerts don't remove credentials\
  \ from logs, so rotate the credential and check other runs of the same workflow for additional exposures.\n\n\n Only workflow\
  \ runs that complete after you enable the feature are scanned. Previously existing logs aren't scanned. Generic patterns,\
  \ custom patterns, and AI-detected secrets aren't included.\n\n\n In private and internal repositories, secret scanning\
  \ opens up to 10 alerts per secret type in each workflow. Closed alerts count toward the limit. This limit doesn't apply\
  \ to public repositories.\n\n\n Existing Actions masking\n Actions masking isn't new and applies to everyone, with or without\
  \ GitHub Secret Protection or GitHub Advanced Security. Before storing logs, Actions masks secrets passed to the job, GITHUB_TOKEN\
  \ , add-mask values, and recognized credential formats, including:\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\
  \n Provider Already masked by Actions (examples) GitHub 40-character classic personal access tokens; 93-character fine-grained\
  \ personal access tokens Azure Identifiable Storage and Cosmos DB keys npm npm_ tokens with a 36-character suffix NuGet\
  \ oy2 API keys\n Masked values don't create alerts; supported provider secrets that stay visible can.\n\n\n Enablement\n\
  \ Secret scanning alerts for GitHub Actions workflow logs are now generally available to GitHub Enterprise Cloud customers\
  \ with GitHub Secret Protection or GitHub Advanced Security. Enterprise owners can enable \"Secret scanning for Actions\
  \ workflow logs\" in enterprise settings under Policies > Advanced Security , by setting \"All repositories\" to Enabled\
  \ . The policy is off by default and applies only to repositories with secret scanning enabled. Free secret scanning for\
  \ public repositories doesn't include workflow log scanning.\n\n\n Learn more\n Learn more in Secrets detected in GitHub\
  \ Actions workflow logs .\n\n\n The post Secret scanning for GitHub Actions workflow logs is generally available appeared\
  \ first on The GitHub Blog ."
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
- at: '2026-12-08T21:48:06Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-09T06:31:36Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-08-secret-scanning-alerts-for-github-actions-workflow-logs/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-09T06:31:14Z'
  url: https://blog.github.com/changelog/2026-12-08-secret-scanning-alerts-for-github-actions-workflow-logs/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Secret scanning alerts for GitHub Actions workflow logs are now generally available. They flag\
  \ supported secrets exposed in workflow logs, in addition to the masking that Actions already applies.\n\n\n Alerts\n When\
  \ a workflow run completes, secret scanning checks its logs for supported provider patterns and creates alerts in your repository.\
  \ Filter your repository's secret scanning alerts by location:actions-logs to find them. Alerts don't remove credentials\
  \ from logs, so rotate the credential and check other runs of the same workflow for additional exposures.\n\n\n Only workflow\
  \ runs that complete after you enable the feature are scanned. Previously existing logs aren't scanned. Generic patterns,\
  \ custom patterns, and AI-detected secrets aren't included.\n\n\n In private and internal repositories, secret scanning\
  \ opens up to 10 alerts per secret type in each workflow. Closed alerts count toward the limit. This limit doesn't apply\
  \ to public repositories.\n\n\n Existing Actions masking\n Actions masking isn't new and applies to everyone, with or without\
  \ GitHub Secret Protection or GitHub Advanced Security. Before storing logs, Actions masks secrets passed to the job, GITHUB_TOKEN\
  \ , add-mask values, and recognized credential formats, including:\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\
  \n Provider Already masked by Actions (examples) GitHub 40-character classic personal access tokens; 93-character fine-grained\
  \ personal access tokens Azure Identifiable Storage and Cosmos DB keys npm npm_ tokens with a 36-character suffix NuGet\
  \ oy2 API keys\n Masked values don't create alerts; supported provider secrets that stay visible can.\n\n\n Enablement\n\
  \ Secret scanning alerts for GitHub Actions workflow logs are now generally available to GitHub Enterprise Cloud customers\
  \ with GitHub Secret Protection or GitHub Advanced Security. Enterprise owners can enable \"Secret scanning for Actions\
  \ workflow logs\" in enterprise settings under Policies > Advanced Security , by setting \"All repositories\" to Enabled\
  \ . The policy is off by default and applies only to repositories with secret scanning enabled. Free secret scanning for\
  \ public repositories doesn't include workflow log scanning.\n\n\n Learn more\n Learn more in Secrets detected in GitHub\
  \ Actions workflow logs .\n\n\n The post Secret scanning for GitHub Actions workflow logs is generally available appeared\
  \ first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
