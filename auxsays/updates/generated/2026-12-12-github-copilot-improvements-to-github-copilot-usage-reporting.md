---
layout: aux-update
title: GitHub / Copilot Improvements to GitHub Copilot usage reporting official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Improvements to GitHub Copilot usage reporting.
permalink: /updates/github/github/improvements-to-github-copilot-usage-reporting/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-11-two-fixes-to-copilot-usage-reporting-ga/
update_download_url: ''
update_version: Improvements to GitHub Copilot usage reporting
update_logo_text: GIT
update_published_at: '2026-12-12T00:11:13Z'
update_last_checked: '2026-12-12T00:44:18Z'
source_last_checked: '2026-12-13T00:32:11Z'
official_body_last_checked: '2026-12-13T00:32:11Z'
record_last_updated: '2026-12-12T00:44:18Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Improvements to GitHub Copilot usage reporting
update_detail_title: GitHub / Copilot Improvements to GitHub Copilot usage reporting
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Improvements to GitHub Copilot usage reporting has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Improvements to GitHub Copilot usage reporting.
release_summary: "We fixed a bug that counted Copilot code review as Copilot cloud agent activity. We also changed how code\
  \ review sessions are counted, so each review now counts once. You may see lower cloud agent counts and code review session\
  \ counts starting with reports for December 10, 2026. Your team's actual Copilot usage hasn't changed, only how it's counted\
  \ has.\n\n\n What's new\n\n Code review no longer counts as cloud agent activity. Copilot code review moved onto the same\
  \ platform as Copilot cloud agent earlier this year, so its activity was also counted as cloud agent usage. Cloud agent\
  \ active-user counts, used_copilot_cloud_agent , and its alias used_copilot_coding_agent now include only Copilot cloud\
  \ agent use.\n Each code review counts as one session. A single review can run several sessions behind the scenes, and each\
  \ one was counted. Now each review counts once in session_count for the code_review client.\n\n Why this matters\n Cloud\
  \ agent and code review counts now reflect how your developers actually use each feature, so you can compare them with confidence.\n\
  \n\n Important notes\n\n Billing isn't affected. Request counts, token totals, and ai_credits_used don't change.\n Previously\
  \ reported days stay as is. Corrected counts apply from December 10, 2026, onward. For a while, 28-day reports and weekly\
  \ and monthly totals will mix earlier and corrected counts, until the earlier days age out. For the clearest trend comparisons,\
  \ allow a full 28 days.\n AI adoption phases may adjust during the transition. As earlier cloud agent activity ages out\
  \ of the 28-day window, some users' phases will update to match their actual cloud agent use. This reflects more accurate\
  \ attribution, not a drop in adoption. Phase definitions haven't changed.\n Session counts now require a usable session\
  \ ID. Requests where the client didn't send a usable session ID no longer count toward session_count for any client. These\
  \ requests are still fully included in request and token totals.\n Access: Enterprise owners, enterprise billing managers,\
  \ organization owners, and anyone with a custom organization or enterprise role that grants the View Copilot Metrics permission\
  \ can access these reports. The Copilot usage metrics policy must be enabled.\n\n Coming in January\n In January, we're\
  \ updating AI adoption phases in Copilot usage metrics to better reflect how developers work with agents:\n\n\n\n Phase\
  \ 1 (Code first): Unchanged.\n Phase 2 (Agent use): Using Copilot cloud agent, Copilot code review, or Copilot CLI.\n Phase\
  \ 3 (Agent first): Using the Copilot app or the VS Code Agents window. Phase 3 is based on which agent tools a developer\
  \ uses, not how many Phase 2 tools they use.\n\n Reports calculated with the updated phases set ai_adoption_phase.version\
  \ to v2 , so you can easily tell them apart. Earlier days keep v1 and aren't recalculated, so phase counts can shift when\
  \ you compare across the change.\n\n\n For field definitions, see the Copilot usage metrics API and export fields reference\
  \ .\n\n\n The post Improvements to GitHub Copilot usage reporting appeared first on The GitHub Blog ."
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
- at: '2026-12-12T00:11:13Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-12T00:44:34Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-11-two-fixes-to-copilot-usage-reporting-ga/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-12T00:44:18Z'
  url: https://blog.github.com/changelog/2026-12-11-two-fixes-to-copilot-usage-reporting-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-12T09:00:45Z'
  url: https://blog.github.com/changelog/2026-12-11-two-fixes-to-copilot-usage-reporting-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-12T14:47:59Z'
  url: https://blog.github.com/changelog/2026-12-11-two-fixes-to-copilot-usage-reporting-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-13T00:32:11Z'
  url: https://blog.github.com/changelog/2026-12-11-two-fixes-to-copilot-usage-reporting-ga/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "We fixed a bug that counted Copilot code review as Copilot cloud agent activity. We also changed\
  \ how code review sessions are counted, so each review now counts once. You may see lower cloud agent counts and code review\
  \ session counts starting with reports for December 10, 2026. Your team's actual Copilot usage hasn't changed, only how\
  \ it's counted has.\n\n\n What's new\n\n Code review no longer counts as cloud agent activity. Copilot code review moved\
  \ onto the same platform as Copilot cloud agent earlier this year, so its activity was also counted as cloud agent usage.\
  \ Cloud agent active-user counts, used_copilot_cloud_agent , and its alias used_copilot_coding_agent now include only Copilot\
  \ cloud agent use.\n Each code review counts as one session. A single review can run several sessions behind the scenes,\
  \ and each one was counted. Now each review counts once in session_count for the code_review client.\n\n Why this matters\n\
  \ Cloud agent and code review counts now reflect how your developers actually use each feature, so you can compare them\
  \ with confidence.\n\n\n Important notes\n\n Billing isn't affected. Request counts, token totals, and ai_credits_used don't\
  \ change.\n Previously reported days stay as is. Corrected counts apply from December 10, 2026, onward. For a while, 28-day\
  \ reports and weekly and monthly totals will mix earlier and corrected counts, until the earlier days age out. For the clearest\
  \ trend comparisons, allow a full 28 days.\n AI adoption phases may adjust during the transition. As earlier cloud agent\
  \ activity ages out of the 28-day window, some users' phases will update to match their actual cloud agent use. This reflects\
  \ more accurate attribution, not a drop in adoption. Phase definitions haven't changed.\n Session counts now require a usable\
  \ session ID. Requests where the client didn't send a usable session ID no longer count toward session_count for any client.\
  \ These requests are still fully included in request and token totals.\n Access: Enterprise owners, enterprise billing managers,\
  \ organization owners, and anyone with a custom organization or enterprise role that grants the View Copilot Metrics permission\
  \ can access these reports. The Copilot usage metrics policy must be enabled.\n\n Coming in January\n In January, we're\
  \ updating AI adoption phases in Copilot usage metrics to better reflect how developers work with agents:\n\n\n\n Phase\
  \ 1 (Code first): Unchanged.\n Phase 2 (Agent use): Using Copilot cloud agent, Copilot code review, or Copilot CLI.\n Phase\
  \ 3 (Agent first): Using the Copilot app or the VS Code Agents window. Phase 3 is based on which agent tools a developer\
  \ uses, not how many Phase 2 tools they use.\n\n Reports calculated with the updated phases set ai_adoption_phase.version\
  \ to v2 , so you can easily tell them apart. Earlier days keep v1 and aren't recalculated, so phase counts can shift when\
  \ you compare across the change.\n\n\n For field definitions, see the Copilot usage metrics API and export fields reference\
  \ .\n\n\n The post Improvements to GitHub Copilot usage reporting appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
