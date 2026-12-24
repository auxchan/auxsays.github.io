---
layout: aux-update
title: Netlify Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners official update breakdown
description: Official Netlify update record captured from Netlify for Claude Sonnet 5.6 and Claude Opus 5.6 now available
  in AI Gateway and Agent Runners.
permalink: /updates/netlify/netlify/claude-sonnet-5-6-and-claude-opus-5-6-now-available-in-ai-gateway-and-agent-runners/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
update_download_url: ''
update_version: Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners
update_logo_text: NET
update_published_at: '2026-12-21T00:00:00Z'
update_last_checked: '2026-12-21T22:26:20Z'
source_last_checked: '2026-12-24T07:41:07Z'
official_body_last_checked: '2026-12-24T07:41:07Z'
record_last_updated: '2026-12-22T03:21:10Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: Netlify Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners
update_detail_title: Netlify Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: Netlify Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners has an official
  AUXSAYS record. Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: Netlify published Netlify Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners.
release_summary: ← All changelog entries December 21, 2026 Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway
  and Agent Runners ai gateway agent runners Anthropic’s Claude Sonnet 5.6 and Claude Opus 5.6 models are now available through
  Netlify’s AI Gateway and Agent Runners with zero configuration required. Use the Anthropic SDK directly in your Netlify
  Functions without managing API keys or authentication. AI Gateway.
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
- at: '2026-12-21T00:00:00Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-21T22:26:30Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-23T04:31:01Z'
  url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-23T10:12:45Z'
  url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-23T16:59:33Z'
  url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-24T02:40:45Z'
  url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-24T07:41:07Z'
  url: https://www.netlify.com/changelog/claude-sonnet-5-6-opus-5-6-ai-gateway-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 21, 2026 Claude Sonnet 5.6 and Claude Opus 5.6 now available\
  \ in AI Gateway and Agent Runners ai gateway agent runners Anthropic’s Claude Sonnet 5.6 and Claude Opus 5.6 models are\
  \ now available through Netlify’s AI Gateway and Agent Runners with zero configuration required.\n\n\n Use the Anthropic\
  \ SDK directly in your Netlify Functions without managing API keys or authentication. AI Gateway handles everything automatically.\
  \ Here’s an example using Claude Sonnet 5.6 with the Messages API:\n\n\n import Anthropic from ' @anthropic-ai/sdk ' ;\n\
  \ export default async () => { const anthropic = new Anthropic () ;\n const response = await anthropic . messages . create\
  \ ( { model : ' claude-sonnet-5-6 ' , max_tokens : 1024 , messages : [ { role : ' user ' , content : ' Give a concise explanation\
  \ of how AI works. ' } ] , } ) ;\n return Response . json (response) ; }; {\x7F const anthropic = new Anthropic();\x7F\x7F\
  \ const response = await anthropic.messages.create({\x7F model: 'claude-sonnet-5-6',\x7F max_tokens: 1024,\x7F messages:\
  \ [\x7F { role: 'user', content: 'Give a concise explanation of how AI works.' }\x7F ],\x7F });\x7F\x7F return Response.json(response);\x7F\
  };\">\n To use Claude Opus 5.6, set model to claude-opus-5-6 .\n\n\n Claude Sonnet 5.6 and Claude Opus 5.6 are also available\
  \ across Scheduled Functions, Background Functions, and Edge Functions. You get automatic access to Netlify’s caching, rate\
  \ limiting, and authentication infrastructure.\n\n\n Learn more in the AI Gateway documentation and Agent Runners documentation\
  \ .\n\n\n Previous: December 18, 2026 New certificate authority for netlify.app and netlify.com on January 4, 2027 Next:\
  \ December 21, 2026 Team login protection for individual routes Follow the changelog Email\n\n The Netlify newsletter: a\
  \ recap of the latest releases, AI updates, and community projects.\n\n Email UTM Campaign UTM Content UTM Medium UTM Source\
  \ UTM Term"
official_checksums_body: ''
official_checksums_capture_status: not-present
---
