---
layout: aux-update
title: GitHub / Copilot Email notification fixes on github.com official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Email notification fixes on github.com.
permalink: /updates/github/github/email-notification-fixes-on-github-com/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-21-email-notification-fixes-on-github-com/
update_download_url: ''
update_version: Email notification fixes on github.com
update_logo_text: GIT
update_published_at: '2026-12-21T22:29:48Z'
update_last_checked: '2026-12-22T03:21:00Z'
source_last_checked: '2026-12-23T00:10:36Z'
official_body_last_checked: '2026-12-23T00:10:36Z'
record_last_updated: '2026-12-22T03:21:00Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Email notification fixes on github.com
update_detail_title: GitHub / Copilot Email notification fixes on github.com
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Email notification fixes on github.com has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Email notification fixes on github.com.
release_summary: "We’ve fixed several issues affecting notification emails on github.com, including updating email headers\
  \ and the \"Pull Request pushes\" email setting.\n\n\n\n Restored recipient email headers: When you participate in a thread,\
  \ your email address is again included in Cc: with your profile name when available. Notification emails also include the\
  \ X-GitHub-Recipient-Address header again.\n Fixed the \"Pull Request pushes\" email setting: Your \"Pull Request pushes\"\
  \ email setting is honored when someone pushes commits to a pull request.\n Reduced bounced emails: Some mail servers rejected\
  \ issue and pull request notifications when a label, milestone, or issue type contained characters such as emoji or accented\
  \ letters. These values are now encoded in email headers so affected mail servers can accept the emails.\n Reduced emails\
  \ for issue label changes: Manually subscribing to an issue no longer sends an email for every label added or removed.\n\
  \ Corrected email addresses for repositories like .github : We now quote addresses in the To: header when repository names\
  \ start or end with a dot or contain consecutive dots. For example, octo-org/.github now appears as \"octo-org/.github\"\
  \ <\".github\"@noreply.github.com> . Email filters that match the old address exactly may need updating.\n\n The post Email\
  \ notification fixes on github.com appeared first on The GitHub Blog ."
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
- at: '2026-12-21T22:29:48Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-22T03:21:10Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-21-email-notification-fixes-on-github-com/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-22T03:21:00Z'
  url: https://blog.github.com/changelog/2026-12-21-email-notification-fixes-on-github-com/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-22T09:46:58Z'
  url: https://blog.github.com/changelog/2026-12-21-email-notification-fixes-on-github-com/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-22T17:11:56Z'
  url: https://blog.github.com/changelog/2026-12-21-email-notification-fixes-on-github-com/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-23T00:10:36Z'
  url: https://blog.github.com/changelog/2026-12-21-email-notification-fixes-on-github-com/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "We’ve fixed several issues affecting notification emails on github.com, including updating email\
  \ headers and the \"Pull Request pushes\" email setting.\n\n\n\n Restored recipient email headers: When you participate\
  \ in a thread, your email address is again included in Cc: with your profile name when available. Notification emails also\
  \ include the X-GitHub-Recipient-Address header again.\n Fixed the \"Pull Request pushes\" email setting: Your \"Pull Request\
  \ pushes\" email setting is honored when someone pushes commits to a pull request.\n Reduced bounced emails: Some mail servers\
  \ rejected issue and pull request notifications when a label, milestone, or issue type contained characters such as emoji\
  \ or accented letters. These values are now encoded in email headers so affected mail servers can accept the emails.\n Reduced\
  \ emails for issue label changes: Manually subscribing to an issue no longer sends an email for every label added or removed.\n\
  \ Corrected email addresses for repositories like .github : We now quote addresses in the To: header when repository names\
  \ start or end with a dot or contain consecutive dots. For example, octo-org/.github now appears as \"octo-org/.github\"\
  \ <\".github\"@noreply.github.com> . Email filters that match the old address exactly may need updating.\n\n The post Email\
  \ notification fixes on github.com appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
