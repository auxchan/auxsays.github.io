---
layout: aux-update
title: GitHub / Copilot Decision models in GitHub Copilot official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Decision models in GitHub Copilot.
permalink: /updates/github/github/decision-models-in-github-copilot/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
update_download_url: ''
update_version: Decision models in GitHub Copilot
update_logo_text: GIT
update_published_at: '2026-12-12T20:14:56Z'
update_last_checked: '2026-12-13T00:32:11Z'
source_last_checked: '2026-12-14T18:52:27Z'
official_body_last_checked: '2026-12-14T18:52:27Z'
record_last_updated: '2026-12-13T00:32:11Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Decision models in GitHub Copilot
update_detail_title: GitHub / Copilot Decision models in GitHub Copilot
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Decision models in GitHub Copilot has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Decision models in GitHub Copilot.
release_summary: "You can now programmatically use decision models in public preview across the Copilot SDK and all clients.\n\
  \n\n Agents and automation workflows often need fast classification or routing calls (e.g., checking whether an issue needs\
  \ escalation, picking a tool or workflow, scoring an output) without spending a full chat turn. Decision models answer structured\
  \ yes-no, multiple-choice, and scoring questions with probabilities for each answer in a single pass.\n\n\n How to use decision\
  \ models\n\n Copilot SDK: Use the decisions.ask RPC across any Copilot SDK to ask up to 32 structured questions over shared\
  \ context in one request, and discover available decision models (including gpt-6-luna-decisions and microsoft-decision-1-1\
  \ ) with models.list .\n Any Copilot client or workflow: Invoke decision models headlessly through copilot -p using the\
  \ --decision option (boolean or multiple-choice) with piped standard input as shared context, returning concise text or\
  \ JSONL output for scripts, skills, and workflows.\n\n Availability\n Decision models are available in public preview across\
  \ all GitHub Copilot plans for programmatic and headless use. They do not appear in interactive model pickers.\n\n\n Get\
  \ started with the Copilot SDK documentation .\n\n\n The post Decision models in GitHub Copilot appeared first on The GitHub\
  \ Blog ."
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
- at: '2026-12-12T20:14:56Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-13T00:32:20Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-13T06:59:47Z'
  url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-13T17:00:27Z'
  url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-13T23:56:47Z'
  url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-14T11:24:14Z'
  url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-14T18:52:27Z'
  url: https://blog.github.com/changelog/2026-12-12-decision-models-in-github-copilot-cli-and-sdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "You can now programmatically use decision models in public preview across the Copilot SDK and\
  \ all clients.\n\n\n Agents and automation workflows often need fast classification or routing calls (e.g., checking whether\
  \ an issue needs escalation, picking a tool or workflow, scoring an output) without spending a full chat turn. Decision\
  \ models answer structured yes-no, multiple-choice, and scoring questions with probabilities for each answer in a single\
  \ pass.\n\n\n How to use decision models\n\n Copilot SDK: Use the decisions.ask RPC across any Copilot SDK to ask up to\
  \ 32 structured questions over shared context in one request, and discover available decision models (including gpt-6-luna-decisions\
  \ and microsoft-decision-1-1 ) with models.list .\n Any Copilot client or workflow: Invoke decision models headlessly through\
  \ copilot -p using the --decision option (boolean or multiple-choice) with piped standard input as shared context, returning\
  \ concise text or JSONL output for scripts, skills, and workflows.\n\n Availability\n Decision models are available in public\
  \ preview across all GitHub Copilot plans for programmatic and headless use. They do not appear in interactive model pickers.\n\
  \n\n Get started with the Copilot SDK documentation .\n\n\n The post Decision models in GitHub Copilot appeared first on\
  \ The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
