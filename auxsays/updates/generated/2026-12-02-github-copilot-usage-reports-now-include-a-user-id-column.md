---
layout: aux-update
title: GitHub / Copilot Usage reports now include a user ID column official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Usage reports now include a user ID column.
permalink: /updates/github/github/usage-reports-now-include-a-user-id-column/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-02-usage-reports-now-include-a-user-id-column/
update_download_url: ''
update_version: Usage reports now include a user ID column
update_logo_text: GIT
update_published_at: '2026-12-02T16:07:21Z'
update_last_checked: '2026-12-02T18:34:14Z'
source_last_checked: '2026-12-02T21:55:19Z'
official_body_last_checked: '2026-12-02T21:55:19Z'
record_last_updated: '2026-12-02T18:34:14Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Usage reports now include a user ID column
update_detail_title: GitHub / Copilot Usage reports now include a user ID column
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Usage reports now include a user ID column has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Usage reports now include a user ID column.
release_summary: "Usage reports that include a username column now include a user_id column next to it. The column contains\
  \ the ID of the account that generated the usage, including bot accounts, and it's empty for usage that isn't tied to an\
  \ account. You can use it to:\n\n\n\n Identify usage from deleted accounts, which have an empty username .\n Follow a user's\
  \ usage after they change their username.\n Match report rows to events in your audit log.\n\n This change applies to the\
  \ detailed usage report, the AI usage report, and the premium request usage report, including exports you create with the\
  \ GitHub REST API. The summarized usage report hasn't changed.\n\n\n These changes apply to all GitHub Enterprise Cloud\
  \ account types and standalone organizations on GitHub Team.\n\n\n Every column after username has moved one position to\
  \ the right. If your scripts or tools read these reports by column position, update them to read columns by header name.\n\
  \n\n Usage from different deleted accounts now appears on separate rows instead of combined in one row with an empty username\
  \ . We calculate amounts the same way, but because we round each row separately, totals you add up from the report may differ\
  \ slightly in the last decimal places.\n\n\n To learn more, see Usage report fields .\n\n\n The post Usage reports now include\
  \ a user ID column appeared first on The GitHub Blog ."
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
- at: '2026-12-02T16:07:21Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-02T18:34:31Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-02-usage-reports-now-include-a-user-id-column/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-02T18:34:14Z'
  url: https://blog.github.com/changelog/2026-12-02-usage-reports-now-include-a-user-id-column/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-02T21:55:19Z'
  url: https://blog.github.com/changelog/2026-12-02-usage-reports-now-include-a-user-id-column/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Usage reports that include a username column now include a user_id column next to it. The column\
  \ contains the ID of the account that generated the usage, including bot accounts, and it's empty for usage that isn't tied\
  \ to an account. You can use it to:\n\n\n\n Identify usage from deleted accounts, which have an empty username .\n Follow\
  \ a user's usage after they change their username.\n Match report rows to events in your audit log.\n\n This change applies\
  \ to the detailed usage report, the AI usage report, and the premium request usage report, including exports you create\
  \ with the GitHub REST API. The summarized usage report hasn't changed.\n\n\n These changes apply to all GitHub Enterprise\
  \ Cloud account types and standalone organizations on GitHub Team.\n\n\n Every column after username has moved one position\
  \ to the right. If your scripts or tools read these reports by column position, update them to read columns by header name.\n\
  \n\n Usage from different deleted accounts now appears on separate rows instead of combined in one row with an empty username\
  \ . We calculate amounts the same way, but because we round each row separately, totals you add up from the report may differ\
  \ slightly in the last decimal places.\n\n\n To learn more, see Usage report fields .\n\n\n The post Usage reports now include\
  \ a user ID column appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
