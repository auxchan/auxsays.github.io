---
layout: aux-update
title: GitHub / Copilot pull_request_target enforcement begins December 2 official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for pull_request_target enforcement begins December
  2.
permalink: /updates/github/github/pull-request-target-enforcement-begins-december-2/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-02-github-actions-will-block-pull-request-target-by-default-in-affected-public-repo/
update_download_url: ''
update_version: pull_request_target enforcement begins December 2
update_logo_text: GIT
update_published_at: '2026-12-02T13:44:10Z'
update_last_checked: '2026-12-02T21:55:19Z'
source_last_checked: '2026-12-02T21:55:19Z'
official_body_last_checked: '2026-12-02T21:55:19Z'
record_last_updated: '2026-12-02T21:55:19Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot pull_request_target enforcement begins December 2
update_detail_title: GitHub / Copilot pull_request_target enforcement begins December 2
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot pull_request_target enforcement begins December 2 has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot pull_request_target enforcement begins December 2.
release_summary: "Starting Wednesday, December 2, 2026, GitHub Actions will block pull_request_target workflows by default\
  \ in affected public repositories unless an applicable GitHub Actions event policy explicitly allows them.\n\n\n This is\
  \ a reminder of the change we announced on November 2 . The enforcement date hasn't changed.\n\n\n Workflows triggered by\
  \ pull_request_target run in the base repository's context and can access its secrets. Running untrusted code from a fork\
  \ in that context can expose secrets or compromise your build pipeline.\n\n\n Private and internal repositories aren't affected,\
  \ and an applicable event policy you've already configured still applies.\n\n\n If you maintain workflows that respond to\
  \ pull requests from forks, check Policy insights for blocked workflow runs. Update affected workflows to use a safer event,\
  \ such as pull_request , where appropriate. If a workflow requires pull_request_target , create or update an applicable\
  \ GitHub Actions event policy to explicitly allow it. You can scope the policy to specific workflow files. Only allow the\
  \ event after confirming your workflow won't execute untrusted pull request code with access to secrets or a privileged\
  \ token.\n\n\n This change will apply to affected public repositories on GitHub Free, GitHub Team, and GitHub Enterprise\
  \ Cloud.\n\n\n For details, see the default policy for pull_request_target and how to configure event policies and view\
  \ policy insights .\n\n\n The post pull_request_target enforcement begins December 2 appeared first on The GitHub Blog ."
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
- at: '2026-12-02T13:44:10Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-02T21:55:48Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-02-github-actions-will-block-pull-request-target-by-default-in-affected-public-repo/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-02T21:55:19Z'
  url: https://blog.github.com/changelog/2026-12-02-github-actions-will-block-pull-request-target-by-default-in-affected-public-repo/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Starting Wednesday, December 2, 2026, GitHub Actions will block pull_request_target workflows\
  \ by default in affected public repositories unless an applicable GitHub Actions event policy explicitly allows them.\n\n\
  \n This is a reminder of the change we announced on November 2 . The enforcement date hasn't changed.\n\n\n Workflows triggered\
  \ by pull_request_target run in the base repository's context and can access its secrets. Running untrusted code from a\
  \ fork in that context can expose secrets or compromise your build pipeline.\n\n\n Private and internal repositories aren't\
  \ affected, and an applicable event policy you've already configured still applies.\n\n\n If you maintain workflows that\
  \ respond to pull requests from forks, check Policy insights for blocked workflow runs. Update affected workflows to use\
  \ a safer event, such as pull_request , where appropriate. If a workflow requires pull_request_target , create or update\
  \ an applicable GitHub Actions event policy to explicitly allow it. You can scope the policy to specific workflow files.\
  \ Only allow the event after confirming your workflow won't execute untrusted pull request code with access to secrets or\
  \ a privileged token.\n\n\n This change will apply to affected public repositories on GitHub Free, GitHub Team, and GitHub\
  \ Enterprise Cloud.\n\n\n For details, see the default policy for pull_request_target and how to configure event policies\
  \ and view policy insights .\n\n\n The post pull_request_target enforcement begins December 2 appeared first on The GitHub\
  \ Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
