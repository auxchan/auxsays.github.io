---
layout: aux-update
title: GitHub / Copilot Copilot usage metrics API adds user pull request activity official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Copilot usage metrics API adds user pull request
  activity.
permalink: /updates/github/github/copilot-usage-metrics-api-adds-user-pull-request-activity/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-04-copilot-usage-metrics-api-adds-pull-request-activity-to-user-reports/
update_download_url: ''
update_version: Copilot usage metrics API adds user pull request activity
update_logo_text: GIT
update_published_at: '2026-12-04T22:38:42Z'
update_last_checked: '2026-12-05T04:27:24Z'
source_last_checked: '2026-12-05T04:27:24Z'
official_body_last_checked: '2026-12-05T04:27:24Z'
record_last_updated: '2026-12-05T04:27:24Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Copilot usage metrics API adds user pull request activity
update_detail_title: GitHub / Copilot Copilot usage metrics API adds user pull request activity
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Copilot usage metrics API adds user pull request activity has an official AUXSAYS record.
  Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Copilot usage metrics API adds user pull request activity.
release_summary: "The user-level 1-day and 28-day reports in the Copilot usage metrics API now include pull request activity\
  \ for enterprises and organizations. Each user row includes a pull_requests object showing how many pull requests that user\
  \ created, reviewed, and merged, and how much of that work involved Copilot cloud agent and Copilot code review.\n\n\n What's\
  \ new\n\n total_created : Pull requests the user created on the day. Pull requests created by Copilot cloud agent count\
  \ for the user who started the agent.\n total_created_by_copilot : The subset of total_created that Copilot cloud agent\
  \ created for the user.\n total_reviewed : Pull requests the user reviewed on the day, not counting their own.\n total_reviewed_by_copilot\
  \ : The user's pull requests that were reviewed by Copilot code review on the day.\n total_merged : The user's pull requests\
  \ merged on the day.\n total_merged_created_by_copilot : The subset of total_merged that Copilot cloud agent created.\n\
  \ total_merged_reviewed_by_copilot : The subset of total_merged that was reviewed by Copilot code review.\n\n Why this matters\n\
  \ Pull request metrics were only available in aggregate enterprise, organization, and repository reports. Per-user counts\
  \ let you compare pull request throughput and Copilot-assisted work across users and teams without combining data from separate\
  \ API calls.\n\n\n Important notes\n\n Scope: User-level 1-day and 28-day reports for enterprises and organizations. Field\
  \ names match the existing pull_requests section in the aggregate reports.\n Access: Available to enterprise owners and\
  \ billing managers, organization owners, and anyone with a custom role that grants the \"View Organization Copilot Metrics\"\
  \ or \"View Enterprise Copilot Metrics\" permission. The Copilot usage metrics policy must be enabled.\n Copilot-active\
  \ users only: Users appear in these reports only on days they used Copilot. Pull requests from bot accounts other than Copilot\
  \ cloud agent aren't attributed to a user, while Copilot cloud agent pull requests are attributed to the user who started\
  \ the agent. User totals can be lower than the enterprise or organization totals.\n Reviews: A pull request with two reviewers\
  \ counts once for each, so the sum of total_reviewed across users can exceed the aggregate.\n No activity: Users with no\
  \ pull request activity on a given day show zeros.\n Not included: Median time to merge is available only in enterprise,\
  \ organization, and repository reports.\n\n To get started, see REST API endpoints for Copilot usage metrics .\n\n\n The\
  \ post Copilot usage metrics API adds user pull request activity appeared first on The GitHub Blog ."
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
- at: '2026-12-04T22:38:42Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-05T04:27:39Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-04-copilot-usage-metrics-api-adds-pull-request-activity-to-user-reports/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-05T04:27:24Z'
  url: https://blog.github.com/changelog/2026-12-04-copilot-usage-metrics-api-adds-pull-request-activity-to-user-reports/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "The user-level 1-day and 28-day reports in the Copilot usage metrics API now include pull request\
  \ activity for enterprises and organizations. Each user row includes a pull_requests object showing how many pull requests\
  \ that user created, reviewed, and merged, and how much of that work involved Copilot cloud agent and Copilot code review.\n\
  \n\n What's new\n\n total_created : Pull requests the user created on the day. Pull requests created by Copilot cloud agent\
  \ count for the user who started the agent.\n total_created_by_copilot : The subset of total_created that Copilot cloud\
  \ agent created for the user.\n total_reviewed : Pull requests the user reviewed on the day, not counting their own.\n total_reviewed_by_copilot\
  \ : The user's pull requests that were reviewed by Copilot code review on the day.\n total_merged : The user's pull requests\
  \ merged on the day.\n total_merged_created_by_copilot : The subset of total_merged that Copilot cloud agent created.\n\
  \ total_merged_reviewed_by_copilot : The subset of total_merged that was reviewed by Copilot code review.\n\n Why this matters\n\
  \ Pull request metrics were only available in aggregate enterprise, organization, and repository reports. Per-user counts\
  \ let you compare pull request throughput and Copilot-assisted work across users and teams without combining data from separate\
  \ API calls.\n\n\n Important notes\n\n Scope: User-level 1-day and 28-day reports for enterprises and organizations. Field\
  \ names match the existing pull_requests section in the aggregate reports.\n Access: Available to enterprise owners and\
  \ billing managers, organization owners, and anyone with a custom role that grants the \"View Organization Copilot Metrics\"\
  \ or \"View Enterprise Copilot Metrics\" permission. The Copilot usage metrics policy must be enabled.\n Copilot-active\
  \ users only: Users appear in these reports only on days they used Copilot. Pull requests from bot accounts other than Copilot\
  \ cloud agent aren't attributed to a user, while Copilot cloud agent pull requests are attributed to the user who started\
  \ the agent. User totals can be lower than the enterprise or organization totals.\n Reviews: A pull request with two reviewers\
  \ counts once for each, so the sum of total_reviewed across users can exceed the aggregate.\n No activity: Users with no\
  \ pull request activity on a given day show zeros.\n Not included: Median time to merge is available only in enterprise,\
  \ organization, and repository reports.\n\n To get started, see REST API endpoints for Copilot usage metrics .\n\n\n The\
  \ post Copilot usage metrics API adds user pull request activity appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
