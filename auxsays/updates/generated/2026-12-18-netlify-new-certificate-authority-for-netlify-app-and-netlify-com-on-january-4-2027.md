---
layout: aux-update
title: Netlify New certificate authority for netlify.app and netlify.com on January 4, 2027 official update breakdown
description: Official Netlify update record captured from Netlify for New certificate authority for netlify.app and netlify.com
  on January 4, 2027.
permalink: /updates/netlify/netlify/new-certificate-authority-for-netlify-app-and-netlify-com-on-january-4-2027/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
update_download_url: ''
update_version: New certificate authority for netlify.app and netlify.com on January 4, 2027
update_logo_text: NET
update_published_at: '2026-12-18T00:00:00Z'
update_last_checked: '2026-12-18T23:09:45Z'
source_last_checked: '2026-12-21T22:26:20Z'
official_body_last_checked: '2026-12-21T22:26:20Z'
record_last_updated: '2026-12-21T22:26:20Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: Netlify New certificate authority for netlify.app and netlify.com on January 4, 2027
update_detail_title: Netlify New certificate authority for netlify.app and netlify.com on January 4, 2027
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: Netlify New certificate authority for netlify.app and netlify.com on January 4, 2027 has an official AUXSAYS
  record. Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: Netlify published Netlify New certificate authority for netlify.app and netlify.com on January 4, 2027.
release_summary: ← All changelog entries December 18, 2026 New certificate authority for netlify.app and netlify.com on January
  4, 2027 https security Most sites and visitors don’t need to do anything for this change. On January 4, 2027, Netlify will
  replace the DigiCert certificate for netlify.app addresses, such as your-site.netlify.app , with a certificate from Amazon
  Trust Services. Custom domains don’t change. Browsers and most.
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
- at: '2026-12-18T00:00:00Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-18T23:10:02Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-20T19:35:01Z'
  url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-20T23:48:44Z'
  url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-21T08:35:21Z'
  url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-21T16:18:48Z'
  url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-21T22:26:20Z'
  url: https://www.netlify.com/changelog/netlify-app-certificate-authority-change/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 18, 2026 New certificate authority for netlify.app and netlify.com\
  \ on January 4, 2027 https security Most sites and visitors don’t need to do anything for this change.\n\n\n On January\
  \ 4, 2027, Netlify will replace the DigiCert certificate for netlify.app addresses, such as your-site.netlify.app , with\
  \ a certificate from Amazon Trust Services. Custom domains don’t change. Browsers and most apps use their operating system’s\
  \ certificate store, which already trusts the new roots.\n\n\n If you use a device or script that keeps its own fixed list\
  \ of trusted roots, add the Amazon Trust Services roots to that list before January 4, 2027.\n\n\n The new certificate chains\
  \ to Amazon roots\n The new certificate covers the hostnames that Netlify’s CDN serves on netlify.app , netlify.com , and\
  \ netlifyglobalcdn.com . It has an ECDSA P-384 key. A client accepts it if the client trusts either of these root certificates:\n\
  \n\n\n Amazon Root CA 4\n Starfield Services Root Certificate Authority - G2\n\n You can download both root certificates\
  \ from the Amazon Trust Services repository .\n\n\n Who needs to act\n You need to act only if a client checks the certificate\
  \ against its own list of root certificates, and that list has neither Amazon Root CA 4 nor Starfield Services Root Certificate\
  \ Authority - G2.\n\n\n Update your trusted roots\n Update each of these clients before January 4, 2027, so that it trusts\
  \ both the current root and the new roots. A client that trusts both keeps working before and after the switch.\n\n\n\n\
  \ For firmware, use the full CA bundle that your platform provides. If you keep your own list, add Amazon Root CA 1, 2,\
  \ 3, and 4 and Starfield Services Root Certificate Authority - G2 next to the DigiCert root that you use now. setCACert()\
  \ accepts several PEM certificates in one string. Then flash the update to your devices.\n For curl and other scripts, remove\
  \ --cacert so that curl uses the system certificate store, or add the new roots to the file that you pass.\n\n If you have\
  \ questions, contact Netlify Support .\n\n\n Previous: December 17, 2026 Agent Runners can configure, troubleshoot, and\
  \ manage more Next: December 21, 2026 Claude Sonnet 5.6 and Claude Opus 5.6 now available in AI Gateway and Agent Runners\
  \ Follow the changelog Email\n\n The Netlify newsletter: a recap of the latest releases, AI updates, and community projects.\n\
  \n Email UTM Campaign UTM Content UTM Medium UTM Source UTM Term"
official_checksums_body: ''
official_checksums_capture_status: not-present
---
