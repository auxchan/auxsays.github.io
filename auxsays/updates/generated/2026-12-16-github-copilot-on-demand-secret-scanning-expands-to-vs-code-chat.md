---
layout: aux-update
title: GitHub / Copilot On-demand secret scanning expands to VS Code Chat official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for On-demand secret scanning expands to VS Code
  Chat.
permalink: /updates/github/github/on-demand-secret-scanning-expands-to-vs-code-chat/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-15-on-demand-secret-scanning-expands-to-vs-code-chat/
update_download_url: ''
update_version: On-demand secret scanning expands to VS Code Chat
update_logo_text: GIT
update_published_at: '2026-12-16T02:12:13Z'
update_last_checked: '2026-12-16T02:59:08Z'
source_last_checked: '2026-12-16T14:15:39Z'
official_body_last_checked: '2026-12-16T14:15:39Z'
record_last_updated: '2026-12-16T02:59:08Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot On-demand secret scanning expands to VS Code Chat
update_detail_title: GitHub / Copilot On-demand secret scanning expands to VS Code Chat
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot On-demand secret scanning expands to VS Code Chat has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot On-demand secret scanning expands to VS Code Chat.
release_summary: "On-demand secret scanning now extends to VS Code Chat’s Copilot harness sessions, alongside existing support\
  \ in Copilot CLI, the Copilot app, and supported Copilot SDK integrations. It remains opt-in until January 29, 2027, when\
  \ it will run by default during on-demand security reviews across these surfaces.\n\n\n Secret scanning in VS Code Chat\n\
  \ In the VS Code 1.149 public preview , /security-review can use GitHub’s purpose-built secret detection model to find credentials\
  \ without a recognizable format, such as passwords.\n\n\n To try it, enable chat.copilot.securityReview.secretDetection.enabled\
  \ in VS Code settings, then run /security-review in a Copilot harness session. The setting applies to new and resumed sessions.\
  \ Your organization must allow preview features.\n\n\n Secret scanning by default in Copilot\n Starting January 29, 2027\
  \ , secret scanning in security-review becomes generally available and runs by default when you request a security-review\
  \ in Copilot CLI, the Copilot app, VS Code Chat’s Copilot harness sessions, and supported Copilot SDK integrations authenticated\
  \ with GitHub.\n\n\n SDK integrations must meet the authentication requirements described in the on-demand secret scanning\
  \ announcement . Secret scanning scans the changes under review—not repository history—and doesn’t run on unrelated chat\
  \ requests. For current setup instructions, see the on-demand secret scanning announcement.\n\n\n Estimated secret detection\
  \ consumption\n Secret scans use Secret Protection AI Credits . The following table shows the estimated AI Credit consumption\
  \ of the secret detection component of a review.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Where secret scanning runs\
  \ Typical range per scan On-demand security-review agent for VS Code Chat, Copilot CLI, Copilot app, and the Copilot SDK\
  \ 2 to 10 AI Credits ($0.02 USD to $0.10 USD) Copilot code review at the Balanced or Max review effort level 2 to 10 AI\
  \ Credits ($0.02 USD to $0.10 USD) Copilot code review at the Lite review effort level None. Secret scanning does not run.\n\
  \ These figures are estimates only and cover the secret scanning component of a review. They are not a range for the total\
  \ consumption of the review. The estimates assume one scan of one to five different files, each submitted once with up to\
  \ 1 MiB of scanned content.\n\n\n Consumption depends on the amount of content and the number of files scanned, not on the\
  \ number of secrets found. Actual consumption can fall outside these ranges and can change.\n\n\n Lite reviews do not run\
  \ secret scanning, so they do not consume Secret Protection AI Credits. The other charges for the Copilot code review still\
  \ apply.\n\n\n The post On-demand secret scanning expands to VS Code Chat appeared first on The GitHub Blog ."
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
- at: '2026-12-16T02:12:13Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-16T02:59:40Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-15-on-demand-secret-scanning-expands-to-vs-code-chat/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-16T02:59:08Z'
  url: https://blog.github.com/changelog/2026-12-15-on-demand-secret-scanning-expands-to-vs-code-chat/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-16T07:24:10Z'
  url: https://blog.github.com/changelog/2026-12-15-on-demand-secret-scanning-expands-to-vs-code-chat/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-16T14:15:39Z'
  url: https://blog.github.com/changelog/2026-12-15-on-demand-secret-scanning-expands-to-vs-code-chat/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "On-demand secret scanning now extends to VS Code Chat’s Copilot harness sessions, alongside existing\
  \ support in Copilot CLI, the Copilot app, and supported Copilot SDK integrations. It remains opt-in until January 29, 2027,\
  \ when it will run by default during on-demand security reviews across these surfaces.\n\n\n Secret scanning in VS Code\
  \ Chat\n In the VS Code 1.149 public preview , /security-review can use GitHub’s purpose-built secret detection model to\
  \ find credentials without a recognizable format, such as passwords.\n\n\n To try it, enable chat.copilot.securityReview.secretDetection.enabled\
  \ in VS Code settings, then run /security-review in a Copilot harness session. The setting applies to new and resumed sessions.\
  \ Your organization must allow preview features.\n\n\n Secret scanning by default in Copilot\n Starting January 29, 2027\
  \ , secret scanning in security-review becomes generally available and runs by default when you request a security-review\
  \ in Copilot CLI, the Copilot app, VS Code Chat’s Copilot harness sessions, and supported Copilot SDK integrations authenticated\
  \ with GitHub.\n\n\n SDK integrations must meet the authentication requirements described in the on-demand secret scanning\
  \ announcement . Secret scanning scans the changes under review—not repository history—and doesn’t run on unrelated chat\
  \ requests. For current setup instructions, see the on-demand secret scanning announcement.\n\n\n Estimated secret detection\
  \ consumption\n Secret scans use Secret Protection AI Credits . The following table shows the estimated AI Credit consumption\
  \ of the secret detection component of a review.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Where secret scanning runs\
  \ Typical range per scan On-demand security-review agent for VS Code Chat, Copilot CLI, Copilot app, and the Copilot SDK\
  \ 2 to 10 AI Credits ($0.02 USD to $0.10 USD) Copilot code review at the Balanced or Max review effort level 2 to 10 AI\
  \ Credits ($0.02 USD to $0.10 USD) Copilot code review at the Lite review effort level None. Secret scanning does not run.\n\
  \ These figures are estimates only and cover the secret scanning component of a review. They are not a range for the total\
  \ consumption of the review. The estimates assume one scan of one to five different files, each submitted once with up to\
  \ 1 MiB of scanned content.\n\n\n Consumption depends on the amount of content and the number of files scanned, not on the\
  \ number of secrets found. Actual consumption can fall outside these ranges and can change.\n\n\n Lite reviews do not run\
  \ secret scanning, so they do not consume Secret Protection AI Credits. The other charges for the Copilot code review still\
  \ apply.\n\n\n The post On-demand secret scanning expands to VS Code Chat appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
