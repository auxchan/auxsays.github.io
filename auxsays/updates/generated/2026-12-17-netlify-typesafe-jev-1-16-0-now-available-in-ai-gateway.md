---
layout: aux-update
title: Netlify TypeSafe Jev 1.16.0 Now Available in AI Gateway official update breakdown
description: Official Netlify update record captured from Netlify for TypeSafe Jev 1.16.0 Now Available in AI Gateway.
permalink: /updates/netlify/netlify/typesafe-jev-1-16-0-now-available-in-ai-gateway/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/typesafe-jev-1-16-0-ai-gateway/
update_download_url: ''
update_version: TypeSafe Jev 1.16.0 Now Available in AI Gateway
update_logo_text: NET
update_published_at: '2026-12-17T00:00:00Z'
update_last_checked: '2026-12-17T15:06:36Z'
source_last_checked: '2026-12-17T22:00:40Z'
official_body_last_checked: '2026-12-17T22:00:40Z'
record_last_updated: '2026-12-17T22:00:40Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: Netlify TypeSafe Jev 1.16.0 Now Available in AI Gateway
update_detail_title: Netlify TypeSafe Jev 1.16.0 Now Available in AI Gateway
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: Netlify TypeSafe Jev 1.16.0 Now Available in AI Gateway has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: Netlify published Netlify TypeSafe Jev 1.16.0 Now Available in AI Gateway.
release_summary: '← All changelog entries December 17, 2026 TypeSafe Jev 1.16.0 Now Available in AI Gateway ai gateway ai
  TypeSafe’s Jev 1.16.0 model is now available through Netlify’s AI Gateway with zero configuration required. It’s TypeSafe’s
  first long-term support (LTSafe) model: TypeSafe supports it through at least December 16, 2028, and gives at least 12 months’
  notice before retiring it. Install @typesafe-ai/sdk and use it.'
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
- at: '2026-12-17T00:00:00Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-17T15:06:56Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/typesafe-jev-1-16-0-ai-gateway/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-17T15:06:36Z'
  url: https://www.netlify.com/changelog/typesafe-jev-1-16-0-ai-gateway/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-17T22:00:40Z'
  url: https://www.netlify.com/changelog/typesafe-jev-1-16-0-ai-gateway/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 17, 2026 TypeSafe Jev 1.16.0 Now Available in AI Gateway ai gateway\
  \ ai TypeSafe’s Jev 1.16.0 model is now available through Netlify’s AI Gateway with zero configuration required. It’s TypeSafe’s\
  \ first long-term support (LTSafe) model: TypeSafe supports it through at least December 16, 2028, and gives at least 12\
  \ months’ notice before retiring it.\n\n\n Install @typesafe-ai/sdk and use it directly in your Netlify Functions without\
  \ managing API keys or authentication. AI Gateway handles credentials automatically, and usage is billed to your Netlify\
  \ credits. Through December 31, 2026 (UTC), Jev 1.16.0 input tokens cost half the standard price, and output tokens are\
  \ free.\n\n\n Jev answers typed questions about your application state. Here’s an example using jev-1.16.0 to categorize\
  \ a support ticket as a bug, feature request, or question:\n\n\n import { choice , TypeSafeClient } from ' @typesafe-ai/sdk\
  \ ' ;\n export default async () => { const typesafe = new TypeSafeClient () ;\n const response = await typesafe . systemOne\
  \ ( { model : ' jev-1.16.0 ' , state : { issue : ' App crashes when I click Save. ' }, questions : { label : choice ( '\
  \ Categorize this ticket ' , { bug : null , feature : null , question : null , } ) , }, } ) ;\n return Response . json (response)\
  \ ; }; {\x7F const typesafe = new TypeSafeClient();\x7F\x7F const response = await typesafe.systemOne({\x7F model: 'jev-1.16.0',\x7F\
  \ state: { issue: 'App crashes when I click Save.' },\x7F questions: {\x7F label: choice('Categorize this ticket', {\x7F\
  \ bug: null,\x7F feature: null,\x7F question: null,\x7F }),\x7F },\x7F });\x7F\x7F return Response.json(response);\x7F};\"\
  >\n Jev 1.16.0 is also available across Scheduled Functions, Background Functions, and Edge Functions. You get automatic\
  \ access to Netlify’s caching, rate limiting, and authentication infrastructure.\n\n\n Learn more in the AI Gateway documentation\
  \ and the TypeSafe documentation .\n\n\n Previous: December 17, 2026 Updates to our Self-Serve Subscription Agreement and\
  \ Privacy Statement Next: December 17, 2026 Meta’s Muse Image 2 Now Available in AI Gateway Follow the changelog Email\n\
  \n The Netlify newsletter: a recap of the latest releases, AI updates, and community projects.\n\n Email UTM Campaign UTM\
  \ Content UTM Medium UTM Source UTM Term"
official_checksums_body: ''
official_checksums_capture_status: not-present
---
