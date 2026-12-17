---
layout: aux-update
title: Netlify Grok Build in Agent Runners and Grok models in AI Gateway official update breakdown
description: Official Netlify update record captured from Netlify for Grok Build in Agent Runners and Grok models in AI Gateway.
permalink: /updates/netlify/netlify/grok-build-in-agent-runners-and-grok-models-in-ai-gateway/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/xai-grok-models-ai-gateway/
update_download_url: ''
update_version: Grok Build in Agent Runners and Grok models in AI Gateway
update_logo_text: NET
update_published_at: '2026-12-16T00:00:00Z'
update_last_checked: '2026-12-16T19:53:35Z'
source_last_checked: '2026-12-17T15:06:36Z'
official_body_last_checked: '2026-12-17T15:06:36Z'
record_last_updated: '2026-12-16T19:53:35Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: Netlify Grok Build in Agent Runners and Grok models in AI Gateway
update_detail_title: Netlify Grok Build in Agent Runners and Grok models in AI Gateway
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: Netlify Grok Build in Agent Runners and Grok models in AI Gateway has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: Netlify published Netlify Grok Build in Agent Runners and Grok models in AI Gateway.
release_summary: ← All changelog entries December 16, 2026 Grok Build in Agent Runners and Grok models in AI Gateway ai gateway
  agent runners ai Grok Build in Agent Runners In Agent Runners, Grok Build joins Claude Code, Codex, Antigravity, Muse, and
  OpenCode. Select Grok Build for your next run and choose Grok 4.7 or Grok 4.6, or leave it on Auto to use Grok 4.7. Like
  the other agents, Grok Build uses credits, and it works with.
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
- at: '2026-12-16T00:00:00Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-16T19:53:53Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/xai-grok-models-ai-gateway/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-16T19:53:35Z'
  url: https://www.netlify.com/changelog/xai-grok-models-ai-gateway/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T03:25:33Z'
  url: https://www.netlify.com/changelog/xai-grok-models-ai-gateway/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T07:52:09Z'
  url: https://www.netlify.com/changelog/xai-grok-models-ai-gateway/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T15:06:36Z'
  url: https://www.netlify.com/changelog/xai-grok-models-ai-gateway/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 16, 2026 Grok Build in Agent Runners and Grok models in AI Gateway\
  \ ai gateway agent runners ai Grok Build in Agent Runners\n In Agent Runners, Grok Build joins Claude Code, Codex, Antigravity,\
  \ Muse, and OpenCode. Select Grok Build for your next run and choose Grok 4.7 or Grok 4.6, or leave it on Auto to use Grok\
  \ 4.7. Like the other agents, Grok Build uses credits, and it works with connectors: when it needs a third-party service,\
  \ it asks you to connect your account.\n\n\n View larger\n\n\n Grok models in AI Gateway\n Grok models now work in AI Gateway\
  \ with zero configuration. Pick grok-4.7 , the latest Grok model, or any other Grok model listed in the AI Gateway documentation.\n\
  \n\n Use the OpenAI SDK in your Netlify Functions without managing API keys. AI Gateway sets XAI_API_KEY and XAI_BASE_URL\
  \ for you:\n\n\n import OpenAI from ' openai ' ;\n export default async ( req ) => { const { ticket } = await req . json\
  \ () ;\n const grok = new OpenAI ( { apiKey : process . env . XAI_API_KEY , baseURL : process . env . XAI_BASE_URL } ) ;\n\
  \ const completion = await grok . chat . completions . create ( { model : ' grok-4.7 ' , messages : [ { role : ' user '\
  \ , content : ` Summarize this support ticket in two sentences: \\n\\n${ ticket }` } ] } ) ;\n return Response . json (\
  \ { summary : completion . choices[ 0 ] . message . content } ) ; }; {\x7F const { ticket } = await req.json();\x7F\x7F\
  \ const grok = new OpenAI({\x7F apiKey: process.env.XAI_API_KEY,\x7F baseURL: process.env.XAI_BASE_URL\x7F });\x7F\x7F const\
  \ completion = await grok.chat.completions.create({\x7F model: 'grok-4.7',\x7F messages: [{ role: 'user', content: `Summarize\
  \ this support ticket in two sentences:\\n\\n${ticket}` }]\x7F });\x7F\x7F return Response.json({ summary: completion.choices[0].message.content\
  \ });\x7F};\">\n Grok models also work in Scheduled Functions, Background Functions, and Edge Functions. In Edge Functions,\
  \ read the variables with Netlify.env.get() instead of process.env . Usage is billed in credits, like other AI Gateway models.\n\
  \n\n Learn more in the Agent Runners documentation and AI Gateway documentation , and see the models on Grok’s pricing page\
  \ .\n\n Close\n Previous: December 15, 2026 Security Update: Multiple vulnerabilities in Next.js (December 2026) Next: December\
  \ 16, 2026 Sign in to Netlify with Claude Changelog\n\n Every Netlify release, in your inbox One short email when something\
  \ ships.\n\n\n\n Email address Subscribe\nPrefer a feed? Follow the changelog via RSS ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
