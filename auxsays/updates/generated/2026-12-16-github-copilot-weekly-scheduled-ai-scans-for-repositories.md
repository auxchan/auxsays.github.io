---
layout: aux-update
title: GitHub / Copilot Weekly scheduled AI scans for repositories official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Weekly scheduled AI scans for repositories.
permalink: /updates/github/github/weekly-scheduled-ai-scans-for-repositories/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-16-code-scanning-automatic-triggers-for-full-repo-ai-scans-public-preview/
update_download_url: ''
update_version: Weekly scheduled AI scans for repositories
update_logo_text: GIT
update_published_at: '2026-12-16T11:50:25Z'
update_last_checked: '2026-12-16T14:15:39Z'
source_last_checked: '2026-12-16T19:53:18Z'
official_body_last_checked: '2026-12-16T19:53:18Z'
record_last_updated: '2026-12-16T14:15:39Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Weekly scheduled AI scans for repositories
update_detail_title: GitHub / Copilot Weekly scheduled AI scans for repositories
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Weekly scheduled AI scans for repositories has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Weekly scheduled AI scans for repositories.
release_summary: "You can now schedule AI Scan for repositories to run weekly on the default branch, so you can keep scans\
  \ running without manually starting each one. Weekly scans can be enabled in repository settings or through the REST API.\n\
  \n\n Schedule weekly scans\n After AI Scan for repositories is enabled, repository administrators and security managers\
  \ can turn on a weekly schedule in repository settings.\n\n\n\n\n\n Weekly scans are spread across the week, so your first\
  \ scan may not run immediately. After the first scheduled scan is completed, the repository is scanned at the same day and\
  \ time each week. If you want results sooner, you can manually start a scan for a single repository from its code scanning\
  \ alerts list page, or select up to 20 repositories from the organization-level code scanning alert list. Starting an on-demand\
  \ scan does not change the weekly schedule. If an on-demand scan is already running when a weekly scan is due, the weekly\
  \ scan is skipped.\n\n\n The code scanning page shows when the last scan ran, whether it was part of the weekly schedule\
  \ or triggered on demand. You can also see when the next weekly scan is scheduled.\n\n\n To manage the weekly schedule through\
  \ the repository-level AI Scan REST API, set scheduled_repository_scan to enabled or disabled when updating AI Scan enablement\
  \ for a repository.\n\n\n Who can use it\n Weekly scheduled AI Scan for repositories is in public preview for GitHub Team\
  \ and GitHub Enterprise Cloud. It is not available on GitHub Enterprise Server.\n\n\n Each scan, whether scheduled or started\
  \ on demand, consumes Code Security AI credits and GitHub Actions minutes on GitHub-hosted runners.\n\n\n Learn more\n Read\
  \ the AI Scan for repositories documentation and the REST API reference for AI Scan enablement .\n\n\n The post Weekly scheduled\
  \ AI scans for repositories appeared first on The GitHub Blog ."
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
- at: '2026-12-16T11:50:25Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-16T14:15:47Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-16-code-scanning-automatic-triggers-for-full-repo-ai-scans-public-preview/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-16T14:15:39Z'
  url: https://blog.github.com/changelog/2026-12-16-code-scanning-automatic-triggers-for-full-repo-ai-scans-public-preview/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-16T19:53:18Z'
  url: https://blog.github.com/changelog/2026-12-16-code-scanning-automatic-triggers-for-full-repo-ai-scans-public-preview/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "You can now schedule AI Scan for repositories to run weekly on the default branch, so you can\
  \ keep scans running without manually starting each one. Weekly scans can be enabled in repository settings or through the\
  \ REST API.\n\n\n Schedule weekly scans\n After AI Scan for repositories is enabled, repository administrators and security\
  \ managers can turn on a weekly schedule in repository settings.\n\n\n\n\n\n Weekly scans are spread across the week, so\
  \ your first scan may not run immediately. After the first scheduled scan is completed, the repository is scanned at the\
  \ same day and time each week. If you want results sooner, you can manually start a scan for a single repository from its\
  \ code scanning alerts list page, or select up to 20 repositories from the organization-level code scanning alert list.\
  \ Starting an on-demand scan does not change the weekly schedule. If an on-demand scan is already running when a weekly\
  \ scan is due, the weekly scan is skipped.\n\n\n The code scanning page shows when the last scan ran, whether it was part\
  \ of the weekly schedule or triggered on demand. You can also see when the next weekly scan is scheduled.\n\n\n To manage\
  \ the weekly schedule through the repository-level AI Scan REST API, set scheduled_repository_scan to enabled or disabled\
  \ when updating AI Scan enablement for a repository.\n\n\n Who can use it\n Weekly scheduled AI Scan for repositories is\
  \ in public preview for GitHub Team and GitHub Enterprise Cloud. It is not available on GitHub Enterprise Server.\n\n\n\
  \ Each scan, whether scheduled or started on demand, consumes Code Security AI credits and GitHub Actions minutes on GitHub-hosted\
  \ runners.\n\n\n Learn more\n Read the AI Scan for repositories documentation and the REST API reference for AI Scan enablement\
  \ .\n\n\n The post Weekly scheduled AI scans for repositories appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
