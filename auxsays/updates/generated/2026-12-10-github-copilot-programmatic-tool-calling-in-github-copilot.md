---
layout: aux-update
title: GitHub / Copilot Programmatic tool calling in GitHub Copilot official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Programmatic tool calling in GitHub Copilot.
permalink: /updates/github/github/programmatic-tool-calling-in-github-copilot/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-10-programmatic-tool-calling-in-github-copilot/
update_download_url: ''
update_version: Programmatic tool calling in GitHub Copilot
update_logo_text: GIT
update_published_at: '2026-12-10T19:34:24Z'
update_last_checked: '2026-12-10T22:35:00Z'
source_last_checked: '2026-12-12T00:44:18Z'
official_body_last_checked: '2026-12-12T00:44:18Z'
record_last_updated: '2026-12-11T08:43:19Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Programmatic tool calling in GitHub Copilot
update_detail_title: GitHub / Copilot Programmatic tool calling in GitHub Copilot
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Programmatic tool calling in GitHub Copilot has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Programmatic tool calling in GitHub Copilot.
release_summary: "You can now opt in to programmatic tool calling in GitHub Copilot CLI, the GitHub Copilot app, and the Copilot\
  \ SDK, available in public preview.\n\n\n Instead of returning to the model after every individual tool call, the model\
  \ can write a short JavaScript program that Copilot runs through the run_program tool to chain dependent calls, loop over\
  \ items, filter large outputs, and return only the final result. Fewer model round trips mean faster multi-step tasks, less\
  \ noise in your context window, and lower token spend on predictable workflows.\n\n\n\n\n\n How it works\n Programs run\
  \ locally in a restricted JavaScript environment built into the Copilot runtime, with no direct access to your filesystem,\
  \ network, or shell outside Copilot's existing tools. Every program and every tool call it invokes still goes through your\
  \ normal permission prompts, hooks, and sandbox settings.\n\n\n Opt in\n Programmatic tool calling is off by default during\
  \ public preview:\n\n\n\n GitHub Copilot CLI (v1.0.123+): Run /settings programmaticToolCalling on (or toggle programmaticToolCalling\
  \ under Behavior in /settings ), then restart Copilot CLI.\n GitHub Copilot app (v1.7.0+): Enable Programmatic tool calling\
  \ under Settings → Experimental (applies to new sessions).\n Copilot SDK (v2.0.11+): Set tools.programmaticToolCalling.enabled\
  \ to true in your session options.\n\n Availability\n Programmatic tool calling is available in public preview for all GitHub\
  \ Copilot plans, off by default. On Copilot Business and Copilot Enterprise, access follows your organization's existing\
  \ Copilot policies.\n\n\n Get started in the Copilot SDK documentation .\n\n\n The post Programmatic tool calling in GitHub\
  \ Copilot appeared first on The GitHub Blog ."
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
- at: '2026-12-10T19:34:24Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-10T22:35:16Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-10-programmatic-tool-calling-in-github-copilot/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-10T22:35:00Z'
  url: https://blog.github.com/changelog/2026-12-10-programmatic-tool-calling-in-github-copilot/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-11T08:43:19Z'
  url: https://blog.github.com/changelog/2026-12-10-programmatic-tool-calling-in-github-copilot/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-11T12:21:50Z'
  url: https://blog.github.com/changelog/2026-12-10-programmatic-tool-calling-in-github-copilot/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-12T00:44:18Z'
  url: https://blog.github.com/changelog/2026-12-10-programmatic-tool-calling-in-github-copilot/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "You can now opt in to programmatic tool calling in GitHub Copilot CLI, the GitHub Copilot app,\
  \ Visual Studio Code, and the Copilot SDK, available in public preview.\n\n\n Instead of returning to the model after every\
  \ individual tool call, the model can write a short JavaScript program that Copilot runs through the run_program tool to\
  \ chain dependent calls, loop over items, filter large outputs, and return only the final result. Fewer model round trips\
  \ mean faster multi-step tasks, less noise in your context window, and lower token spend on predictable workflows.\n\n\n\
  \n\n\n How it works\n Programs run locally in a restricted JavaScript environment built into the Copilot runtime, with no\
  \ direct access to your filesystem, network, or shell outside Copilot's existing tools. Every program and every tool call\
  \ it invokes still goes through your normal permission prompts, hooks, and sandbox settings.\n\n\n Opt in\n Programmatic\
  \ tool calling is off by default during public preview:\n\n\n\n GitHub Copilot CLI (v1.0.123+): Run /settings programmaticToolCalling\
  \ on (or toggle programmaticToolCalling under Behavior in /settings ), then restart Copilot CLI.\n GitHub Copilot app (v1.7.0+):\
  \ Enable Programmatic tool calling under Settings → Experimental (applies to new sessions).\n Visual Studio Code (v1.150.0+):\
  \ Enable chat.copilot.programmaticToolCalling.enabled in Settings (applies to new and resumed sessions).\n Copilot SDK (v2.0.11+):\
  \ Set tools.programmaticToolCalling.enabled to true in your session options.\n\n Availability\n Programmatic tool calling\
  \ is available in public preview for all GitHub Copilot plans, off by default. On Copilot Business and Copilot Enterprise,\
  \ access follows your organization's existing Copilot policies.\n\n\n Get started in the Copilot SDK documentation .\n\n\
  \n The post Programmatic tool calling in GitHub Copilot appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
