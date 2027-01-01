---
layout: aux-update
title: Netlify Kimi K3.2 Flash now available in AI Gateway and Agent Runners official update breakdown
description: Official Netlify update record captured from Netlify for Kimi K3.2 Flash now available in AI Gateway and Agent
  Runners.
permalink: /updates/netlify/netlify/kimi-k3-2-flash-now-available-in-ai-gateway-and-agent-runners/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
update_download_url: ''
update_version: Kimi K3.2 Flash now available in AI Gateway and Agent Runners
update_logo_text: NET
update_published_at: '2026-12-30T00:00:00Z'
update_last_checked: '2026-12-30T16:12:35Z'
source_last_checked: '2027-01-01T06:05:26Z'
official_body_last_checked: '2027-01-01T06:05:26Z'
record_last_updated: '2026-12-30T16:12:35Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: Netlify Kimi K3.2 Flash now available in AI Gateway and Agent Runners
update_detail_title: Netlify Kimi K3.2 Flash now available in AI Gateway and Agent Runners
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: Netlify Kimi K3.2 Flash now available in AI Gateway and Agent Runners has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: Netlify published Netlify Kimi K3.2 Flash now available in AI Gateway and Agent Runners.
release_summary: ← All changelog entries December 30, 2026 Kimi K3.2 Flash now available in AI Gateway and Agent Runners ai
  gateway agent runners Kimi K3.2 Flash is now available through Netlify’s AI Gateway and Agent Runners with zero configuration
  required. It’s a fast, low-cost model from Moonshot AI for everyday coding and agentic tasks, with a 1M-token context window
  and support for image input and tool calling. Use the.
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
- at: '2026-12-30T00:00:00Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-30T16:12:48Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-31T04:20:56Z'
  url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-31T12:06:40Z'
  url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-31T16:58:06Z'
  url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2027-01-01T01:55:57Z'
  url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2027-01-01T06:05:26Z'
  url: https://www.netlify.com/changelog/2026-12-30-kimi-k3-2-flash-agent-runners/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 30, 2026 Kimi K3.2 Flash now available in AI Gateway and Agent\
  \ Runners ai gateway agent runners Kimi K3.2 Flash is now available through Netlify’s AI Gateway and Agent Runners with\
  \ zero configuration required. It’s a fast, low-cost model from Moonshot AI for everyday coding and agentic tasks, with\
  \ a 1M-token context window and support for image input and tool calling.\n\n\n Use the OpenRouter SDK directly in your\
  \ Netlify Functions without managing API keys or authentication. AI Gateway handles everything automatically. Here’s an\
  \ example using Kimi K3.2 Flash:\n\n\n import { OpenRouter } from ' @openrouter/sdk ' ;\n export default async () => { const\
  \ client = new OpenRouter () ;\n const response = await client . chat . send ( { chatRequest : { model : ' moonshotai/kimi-k3.2-flash\
  \ ' , messages : [ { role : ' user ' , content : ' How can AI improve my coding? ' } ] , maxTokens : 400 , }, } ) ;\n return\
  \ Response . json (response) ; }; {\x7F const client = new OpenRouter();\x7F\x7F const response = await client.chat.send({\x7F\
  \ chatRequest: {\x7F model: 'moonshotai/kimi-k3.2-flash',\x7F messages: [{ role: 'user', content: 'How can AI improve my\
  \ coding?' }],\x7F maxTokens: 400,\x7F },\x7F });\x7F\x7F return Response.json(response);\x7F};\">\n Kimi K3.2 Flash is\
  \ available in Netlify Functions, including Scheduled and Background Functions, and in Edge Functions. You get automatic\
  \ access to Netlify’s rate limiting and authentication infrastructure.\n\n\n To use it in Agent Runners, choose OpenCode\
  \ as your agent and select Kimi K3.2 Flash from the model picker.\n\n\n Learn more in the AI Gateway documentation and Agent\
  \ Runners documentation .\n\n\n Previous: December 28, 2026 Send prompts while Agent Runners is still working Follow the\
  \ changelog Email\n\n The Netlify newsletter: a recap of the latest releases, AI updates, and community projects.\n\n Email\
  \ UTM Campaign UTM Content UTM Medium UTM Source UTM Term"
official_checksums_body: ''
official_checksums_capture_status: not-present
---
