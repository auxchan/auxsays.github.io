---
layout: aux-update
title: Netlify Team login protection for individual routes official update breakdown
description: Official Netlify update record captured from Netlify for Team login protection for individual routes.
permalink: /updates/netlify/netlify/team-login-protection-for-individual-routes/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
update_download_url: ''
update_version: Team login protection for individual routes
update_logo_text: NET
update_published_at: '2026-12-21T00:00:00Z'
update_last_checked: '2026-12-22T03:21:10Z'
source_last_checked: '2026-12-28T09:27:37Z'
official_body_last_checked: '2026-12-28T09:27:37Z'
record_last_updated: '2026-12-28T09:27:37Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: Netlify Team login protection for individual routes
update_detail_title: Netlify Team login protection for individual routes
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: Netlify Team login protection for individual routes has an official AUXSAYS record. Confirmed patch-specific
  consensus is deferred until the consensus refresh pipeline is active.
official_summary: Netlify published Netlify Team login protection for individual routes.
release_summary: ← All changelog entries December 21, 2026 Team login protection for individual routes security functions
  edge functions cli announcement Team login protection no longer has to cover your whole site. Your Netlify Functions, Edge
  Functions, and Netlify Server code can now require team login on just the routes you choose, such as an admin area or an
  internal dashboard, while the rest of your site stays public. Check.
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
- at: '2026-12-22T03:21:23Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-27T09:11:41Z'
  url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-27T15:06:15Z'
  url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-27T22:11:27Z'
  url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-28T05:44:02Z'
  url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-28T09:27:37Z'
  url: https://www.netlify.com/changelog/2026-12-21-team-login-protection-for-individual-routes/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 21, 2026 Team login protection for individual routes security\
  \ functions edge functions cli announcement Team login protection no longer has to cover your whole site. Your Netlify Functions,\
  \ Edge Functions, and Netlify Server code can now require team login on just the routes you choose, such as an admin area\
  \ or an internal dashboard, while the rest of your site stays public.\n\n\n Check context.user , and if no one has signed\
  \ in, return redirectToSignIn() from the new @netlify/access module:\n\n\n netlify/functions/dashboard.ts import { redirectToSignIn\
  \ } from ' @netlify/access ' import type { Config , Context } from ' @netlify/functions '\n export default async ( req :\
  \ Request , context : Context ) => { if ( ! context . user) { return redirectToSignIn () }\n return new Response ( ` Hello,\
  \ ${ context . user . email }` ) }\n export const config : Config = { path : ' /dashboard ' } {\x7F if (!context.user) {\x7F\
  \ return redirectToSignIn()\x7F }\x7F\x7F return new Response(`Hello, ${context.user.email}`)\x7F}\x7F\x7Fexport const config:\
  \ Config = { path: '/dashboard' }\">\n Visitors sign in with their Netlify account and come back to the same page. Only\
  \ members of your team can sign in.\n\n\n A word of caution about caching: when Netlify serves a page from its cache, your\
  \ code doesn’t run, so there’s no context.user check, and everyone gets the same copy. For anything that depends on who’s\
  \ signed in, including pages only your team should see, send Cache-Control: private . That keeps it out of Netlify’s cache,\
  \ so your check runs on every request.\n\n\n To try it locally, run netlify dev with Netlify CLI 27.33.0 or later. It shows\
  \ a local sign-in page where you choose who context.user is.\n\n\n Learn more in the Netlify documentation:\n\n\n\n Team\
  \ login for routes\n context.user in Netlify Functions\n context.user in Edge Functions\n user in Netlify Server\n\n Previous:\
  \ December 21, 2026 Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners Next: December 28,\
  \ 2026 Send prompts while Agent Runners is still working Follow the changelog Email\n\n The Netlify newsletter: a recap\
  \ of the latest releases, AI updates, and community projects.\n\n Email UTM Campaign UTM Content UTM Medium UTM Source UTM\
  \ Term"
official_checksums_body: ''
official_checksums_capture_status: not-present
---
