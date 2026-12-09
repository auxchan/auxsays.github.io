---
layout: aux-update
title: GitHub / Copilot Manage custom pattern dry runs via REST API official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Manage custom pattern dry runs via REST API.
permalink: /updates/github/github/manage-custom-pattern-dry-runs-via-rest-api/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-08-manage-custom-pattern-dry-runs-via-rest-api/
update_download_url: ''
update_version: Manage custom pattern dry runs via REST API
update_logo_text: GIT
update_published_at: '2026-12-08T21:56:25Z'
update_last_checked: '2026-12-09T06:31:14Z'
source_last_checked: '2026-12-09T06:31:14Z'
official_body_last_checked: '2026-12-09T06:31:14Z'
record_last_updated: '2026-12-09T06:31:14Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Manage custom pattern dry runs via REST API
update_detail_title: GitHub / Copilot Manage custom pattern dry runs via REST API
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Manage custom pattern dry runs via REST API has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Manage custom pattern dry runs via REST API.
release_summary: "You can now start, monitor, and request cancellation of secret scanning custom pattern dry runs with the\
  \ REST API.\n\n\n What's new\n A single request dry runs up to 100 unpublished custom patterns. If any pattern fails validation,\
  \ the batch doesn't start.\n\n\n Organization dry runs scan all eligible repositories or up to 10 that you select. Enterprise\
  \ dry runs require 1 to 10 selected eligible repositories. Repositories must have secret scanning enabled.\n\n\n Per-pattern\
  \ results include status, match counts, and an indication when the result limit is reached.\n\n\n The following endpoints\
  \ are generally available:\n\n\n\n POST .../secret-scanning/custom-patterns/dry-runs starts a dry run.\n GET .../secret-scanning/custom-patterns/dry-runs/{dry_run_id}\
  \ gets the run status and per-pattern match counts.\n DELETE .../secret-scanning/custom-patterns/dry-runs/{dry_run_id} requests\
  \ cancellation of an active dry run.\n\n The custom pattern list endpoints include each pattern's latest dry-run metadata\
  \ when available and support the dry_run_status filter.\n\n\n Completion emails summarize the run for the user who started\
  \ it. To receive completion notifications, subscribe to the secret_scanning_custom_pattern webhook event and handle the\
  \ bulk_dry_run_completed action.\n\n\n Access and availability\n Repository administrators, organization owners, and organization\
  \ security managers can manage dry runs at their respective scopes. Enterprise endpoints are available to enterprise owners\
  \ or enterprise security managers who also have permission to manage secret scanning in the organizations that own the selected\
  \ repositories.\n\n\n Custom patterns are available for organization-owned repositories on GitHub Team or GitHub Enterprise\
  \ with GitHub Secret Protection enabled. Enterprise-level endpoints require a personal access token (classic) with the admin:enterprise\
  \ scope and don't support fine-grained tokens or GitHub Apps. Publishing a custom pattern is still completed in the UI.\n\
  \n\n Learn more\n Learn more in the REST API documentation for secret scanning custom patterns and about defining custom\
  \ patterns .\n\n\n The post Manage custom pattern dry runs via REST API appeared first on The GitHub Blog ."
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
- at: '2026-12-08T21:56:25Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-09T06:31:25Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-08-manage-custom-pattern-dry-runs-via-rest-api/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-09T06:31:14Z'
  url: https://blog.github.com/changelog/2026-12-08-manage-custom-pattern-dry-runs-via-rest-api/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "You can now start, monitor, and request cancellation of secret scanning custom pattern dry runs\
  \ with the REST API.\n\n\n What's new\n A single request dry runs up to 100 unpublished custom patterns. If any pattern\
  \ fails validation, the batch doesn't start.\n\n\n Organization dry runs scan all eligible repositories or up to 10 that\
  \ you select. Enterprise dry runs require 1 to 10 selected eligible repositories. Repositories must have secret scanning\
  \ enabled.\n\n\n Per-pattern results include status, match counts, and an indication when the result limit is reached.\n\
  \n\n The following endpoints are generally available:\n\n\n\n POST .../secret-scanning/custom-patterns/dry-runs starts a\
  \ dry run.\n GET .../secret-scanning/custom-patterns/dry-runs/{dry_run_id} gets the run status and per-pattern match counts.\n\
  \ DELETE .../secret-scanning/custom-patterns/dry-runs/{dry_run_id} requests cancellation of an active dry run.\n\n The custom\
  \ pattern list endpoints include each pattern's latest dry-run metadata when available and support the dry_run_status filter.\n\
  \n\n Completion emails summarize the run for the user who started it. To receive completion notifications, subscribe to\
  \ the secret_scanning_custom_pattern webhook event and handle the bulk_dry_run_completed action.\n\n\n Access and availability\n\
  \ Repository administrators, organization owners, and organization security managers can manage dry runs at their respective\
  \ scopes. Enterprise endpoints are available to enterprise owners or enterprise security managers who also have permission\
  \ to manage secret scanning in the organizations that own the selected repositories.\n\n\n Custom patterns are available\
  \ for organization-owned repositories on GitHub Team or GitHub Enterprise with GitHub Secret Protection enabled. Enterprise-level\
  \ endpoints require a personal access token (classic) with the admin:enterprise scope and don't support fine-grained tokens\
  \ or GitHub Apps. Publishing a custom pattern is still completed in the UI.\n\n\n Learn more\n Learn more in the REST API\
  \ documentation for secret scanning custom patterns and about defining custom patterns .\n\n\n The post Manage custom pattern\
  \ dry runs via REST API appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
