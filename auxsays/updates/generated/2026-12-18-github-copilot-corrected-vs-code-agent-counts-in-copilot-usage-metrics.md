---
layout: aux-update
title: GitHub / Copilot Corrected VS Code agent counts in Copilot usage metrics official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Corrected VS Code agent counts in Copilot usage
  metrics.
permalink: /updates/github/github/corrected-vs-code-agent-counts-in-copilot-usage-metrics/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-17-corrected-vs-code-agent-counts-in-copilot-usage-metrics/
update_download_url: ''
update_version: Corrected VS Code agent counts in Copilot usage metrics
update_logo_text: GIT
update_published_at: '2026-12-18T00:58:37Z'
update_last_checked: '2026-12-18T04:53:39Z'
source_last_checked: '2026-12-18T15:28:55Z'
official_body_last_checked: '2026-12-18T15:28:55Z'
record_last_updated: '2026-12-18T04:53:39Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Corrected VS Code agent counts in Copilot usage metrics
update_detail_title: GitHub / Copilot Corrected VS Code agent counts in Copilot usage metrics
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Corrected VS Code agent counts in Copilot usage metrics has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Corrected VS Code agent counts in Copilot usage metrics.
release_summary: "We fixed a bug in Copilot usage metrics that counted Copilot agent activity in Visual Studio Code twice.\
  \ Your developers' actual Copilot usage hasn't changed. Only how it's counted has.\n\n\n What you'll see\n Before the fix,\
  \ each VS Code agent edit was counted twice: once under the agent_edit feature and again under chat_panel_agent_mode . Some\
  \ edits were also counted as prompts. Starting with reports for December 11, 2026, each edit counts once, under agent_edit\
  \ .\n\n\n For VS Code, you'll see these changes:\n\n\n\n Under chat_panel_agent_mode in feature breakdowns, such as totals_by_feature\
  \ :\n\n loc_added_sum and loc_deleted_sum will go down, because the duplicate lines are gone.\n user_initiated_interaction_count\
  \ will go down, because edits no longer count as prompts.\n\n\n Under agent_edit in feature breakdowns, loc_added_sum and\
  \ loc_deleted_sum will stay about the same.\n The overall totals for loc_added_sum , loc_deleted_sum , and user_initiated_interaction_count\
  \ will go down.\n\n Why it happened\n In mid-September 2026, Visual Studio Code moved agent mode to the Copilot SDK. After\
  \ that, VS Code reported each agent edit through both the SDK and its existing edit telemetry, and usage metrics counted\
  \ both. We now count VS Code agent edits from the SDK only, the same way we count JetBrains IDEs and Visual Studio.\n\n\n\
  \ Important notes\n\n The scope includes enterprise, organization, and user reports, for both 1-day and 28-day reports.\n\
  \ Earlier days aren't corrected. Reports from around mid-September 2026 through December 10, 2026 still include the double\
  \ count. Until those days age out, 28-day reports and weekly and monthly totals will mix earlier and corrected counts.\n\
  \ Billing isn't affected. This only changed how usage metrics are counted.\n Enterprise owners, enterprise billing managers,\
  \ organization owners, and anyone with a custom role that grants the View Enterprise Copilot Metrics or View Organization\
  \ Copilot Metrics permission can access these reports. The Copilot usage metrics policy must be enabled.\n\n For field definitions,\
  \ see the Copilot usage metrics API and export fields reference .\n\n\n The post Corrected VS Code agent counts in Copilot\
  \ usage metrics appeared first on The GitHub Blog ."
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
- at: '2026-12-18T00:58:37Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-18T04:53:55Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-17-corrected-vs-code-agent-counts-in-copilot-usage-metrics/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-18T04:53:39Z'
  url: https://blog.github.com/changelog/2026-12-17-corrected-vs-code-agent-counts-in-copilot-usage-metrics/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-18T11:11:22Z'
  url: https://blog.github.com/changelog/2026-12-17-corrected-vs-code-agent-counts-in-copilot-usage-metrics/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-18T15:28:55Z'
  url: https://blog.github.com/changelog/2026-12-17-corrected-vs-code-agent-counts-in-copilot-usage-metrics/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "We fixed a bug in Copilot usage metrics that counted Copilot agent activity in Visual Studio Code\
  \ twice. Your developers' actual Copilot usage hasn't changed. Only how it's counted has.\n\n\n What you'll see\n Before\
  \ the fix, each VS Code agent edit was counted twice: once under the agent_edit feature and again under chat_panel_agent_mode\
  \ . Some edits were also counted as prompts. Starting with reports for December 11, 2026, each edit counts once, under agent_edit\
  \ .\n\n\n For VS Code, you'll see these changes:\n\n\n\n Under chat_panel_agent_mode in feature breakdowns, such as totals_by_feature\
  \ :\n\n loc_added_sum and loc_deleted_sum will go down, because the duplicate lines are gone.\n user_initiated_interaction_count\
  \ will go down, because edits no longer count as prompts.\n\n\n Under agent_edit in feature breakdowns, loc_added_sum and\
  \ loc_deleted_sum will stay about the same.\n The overall totals for loc_added_sum , loc_deleted_sum , and user_initiated_interaction_count\
  \ will go down.\n\n Why it happened\n In mid-September 2026, Visual Studio Code moved agent mode to the Copilot SDK. After\
  \ that, VS Code reported each agent edit through both the SDK and its existing edit telemetry, and usage metrics counted\
  \ both. We now count VS Code agent edits from the SDK only, the same way we count JetBrains IDEs and Visual Studio.\n\n\n\
  \ Important notes\n\n The scope includes enterprise, organization, and user reports, for both 1-day and 28-day reports.\n\
  \ Earlier days aren't corrected. Reports from around mid-September 2026 through December 10, 2026 still include the double\
  \ count. Until those days age out, 28-day reports and weekly and monthly totals will mix earlier and corrected counts.\n\
  \ Billing isn't affected. This only changed how usage metrics are counted.\n Enterprise owners, enterprise billing managers,\
  \ organization owners, and anyone with a custom role that grants the View Enterprise Copilot Metrics or View Organization\
  \ Copilot Metrics permission can access these reports. The Copilot usage metrics policy must be enabled.\n\n For field definitions,\
  \ see the Copilot usage metrics API and export fields reference .\n\n\n The post Corrected VS Code agent counts in Copilot\
  \ usage metrics appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
