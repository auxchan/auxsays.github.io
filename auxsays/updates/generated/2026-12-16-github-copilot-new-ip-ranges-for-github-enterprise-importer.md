---
layout: aux-update
title: GitHub / Copilot New IP ranges for GitHub Enterprise Importer official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for New IP ranges for GitHub Enterprise Importer.
permalink: /updates/github/github/new-ip-ranges-for-github-enterprise-importer/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-16-adding-new-github-enterprise-importer-gei-ip-ranges-to-support-gc-cus-02-traffic/
update_download_url: ''
update_version: New IP ranges for GitHub Enterprise Importer
update_logo_text: GIT
update_published_at: '2026-12-16T16:11:41Z'
update_last_checked: '2026-12-17T07:51:51Z'
source_last_checked: '2026-12-17T07:51:51Z'
official_body_last_checked: '2026-12-17T07:51:51Z'
record_last_updated: '2026-12-17T07:51:51Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot New IP ranges for GitHub Enterprise Importer
update_detail_title: GitHub / Copilot New IP ranges for GitHub Enterprise Importer
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot New IP ranges for GitHub Enterprise Importer has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot New IP ranges for GitHub Enterprise Importer.
release_summary: "If you've configured an allowlist for migrations to GitHub Enterprise Cloud, you'll need to add six new\
  \ outbound IP ranges as part of an infrastructure transition:\n\n\n\n 9.234.106.48/28\n 9.234.98.160/28\n 9.234.98.176/28\n\
  \ 9.234.105.0/28\n 172.170.1.32/28\n 40.78.161.32/28\n\n If you restrict access to a source or destination organization,\
  \ or to blob storage used for migrations, an outdated allowlist can block your migration. GitHub Enterprise Importer checks\
  \ allowlists when a migration starts, and these ranges will be required beginning January 15, 2027.\n\n\n Before your next\
  \ migration:\n\n\n\n Add the new ranges to the applicable allowlists. Find the comprehensive list of current ranges in the\
  \ github_enterprise_importer field of the Meta REST API response .\n Keep your existing migration ranges during the transition.\
  \ GitHub plans to retire the older ranges after January 15, 2027.\n\n For setup instructions, see configuring IP allowlists\
  \ for migrations .\n\n\n The post New IP ranges for GitHub Enterprise Importer appeared first on The GitHub Blog ."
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
- at: '2026-12-16T16:11:41Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-17T07:52:09Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-16-adding-new-github-enterprise-importer-gei-ip-ranges-to-support-gc-cus-02-traffic/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-17T07:51:51Z'
  url: https://blog.github.com/changelog/2026-12-16-adding-new-github-enterprise-importer-gei-ip-ranges-to-support-gc-cus-02-traffic/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "If you've configured an allowlist for migrations to GitHub Enterprise Cloud, you'll need to add\
  \ six new outbound IP ranges as part of an infrastructure transition:\n\n\n\n 9.234.106.48/28\n 9.234.98.160/28\n 9.234.98.176/28\n\
  \ 9.234.105.0/28\n 172.170.1.32/28\n 40.78.161.32/28\n\n If you restrict access to a source or destination organization,\
  \ or to blob storage used for migrations, an outdated allowlist can block your migration. GitHub Enterprise Importer checks\
  \ allowlists when a migration starts, and these ranges will be required beginning January 15, 2027.\n\n\n Before your next\
  \ migration:\n\n\n\n Add the new ranges to the applicable allowlists. Find the comprehensive list of current ranges in the\
  \ github_enterprise_importer field of the Meta REST API response .\n Keep your existing migration ranges during the transition.\
  \ GitHub plans to retire the older ranges after January 15, 2027.\n\n For setup instructions, see configuring IP allowlists\
  \ for migrations .\n\n\n The post New IP ranges for GitHub Enterprise Importer appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
