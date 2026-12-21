---
layout: aux-update
title: GitHub / Copilot Code scanning webhook for completed SARIF uploads official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Code scanning webhook for completed SARIF uploads.
permalink: /updates/github/github/code-scanning-webhook-for-completed-sarif-uploads/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-14-new-webhook-event-for-sarif-processing-completion/
update_download_url: ''
update_version: Code scanning webhook for completed SARIF uploads
update_logo_text: GIT
update_published_at: '2026-12-14T18:03:52Z'
update_last_checked: '2026-12-14T18:52:27Z'
source_last_checked: '2026-12-21T22:25:55Z'
official_body_last_checked: '2026-12-21T22:25:55Z'
record_last_updated: '2026-12-14T18:52:27Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Code scanning webhook for completed SARIF uploads
update_detail_title: GitHub / Copilot Code scanning webhook for completed SARIF uploads
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Code scanning webhook for completed SARIF uploads has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Code scanning webhook for completed SARIF uploads.
release_summary: "You can now tell when GitHub code scanning has finished processing a SARIF upload without polling the API.\
  \ The code_scanning_analysis webhook sends a completed event when processing ends, whether it succeeds or fails. Your integration\
  \ can wait for this event instead of reacting to individual alerts before the upload finishes.\n\n\n\n If processing succeeds,\
  \ the payload includes an API URL for the analyses from that upload. The resulting alerts are also available through the\
  \ API.\n If processing fails, the payload includes sanitized error messages.\n If the upload came from GitHub Actions, the\
  \ payload includes workflow run details so you can match the upload to the run that produced it.\n\n The webhook is in public\
  \ preview on GitHub.com. To get started, set up a webhook and subscribe to code_scanning_analysis .\n\n\n The post Code\
  \ scanning webhook for completed SARIF uploads appeared first on The GitHub Blog ."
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
- at: '2026-12-14T18:03:52Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-14T18:53:00Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-14-new-webhook-event-for-sarif-processing-completion/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-14T18:52:27Z'
  url: https://blog.github.com/changelog/2026-12-14-new-webhook-event-for-sarif-processing-completion/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-21T16:18:23Z'
  url: https://blog.github.com/changelog/2026-12-21-new-webhook-event-for-sarif-processing-completion/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-21T22:25:55Z'
  url: https://blog.github.com/changelog/2026-12-21-new-webhook-event-for-sarif-processing-completion/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "You can now tell when GitHub code scanning has finished processing a SARIF upload without polling\
  \ the API. The code_scanning_analysis webhook sends a completed event when processing ends, whether it succeeds or fails.\
  \ Your integration can wait for this event instead of reacting to individual alerts before the upload finishes.\n\n\n\n\
  \ If processing succeeds, the payload includes an API URL for the analyses from that upload. The resulting alerts are also\
  \ available through the API.\n If processing fails, the payload includes sanitized error messages.\n If the upload came\
  \ from GitHub Actions, the payload includes workflow run details so you can match the upload to the run that produced it.\n\
  \n The webhook is in public preview on GitHub.com. To get started, set up a webhook and subscribe to code_scanning_analysis\
  \ .\n\n\n The post Code scanning webhook for completed SARIF uploads appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
