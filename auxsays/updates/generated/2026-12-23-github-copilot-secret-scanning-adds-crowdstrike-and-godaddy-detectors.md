---
layout: aux-update
title: GitHub / Copilot Secret scanning adds CrowdStrike and GoDaddy detectors official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for Secret scanning adds CrowdStrike and GoDaddy
  detectors.
permalink: /updates/github/github/secret-scanning-adds-crowdstrike-and-godaddy-detectors/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
update_download_url: ''
update_version: Secret scanning adds CrowdStrike and GoDaddy detectors
update_logo_text: GIT
update_published_at: '2026-12-23T18:35:45Z'
update_last_checked: '2026-12-24T02:40:32Z'
source_last_checked: '2026-12-25T08:53:21Z'
official_body_last_checked: '2026-12-25T08:53:21Z'
record_last_updated: '2026-12-24T02:40:32Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot Secret scanning adds CrowdStrike and GoDaddy detectors
update_detail_title: GitHub / Copilot Secret scanning adds CrowdStrike and GoDaddy detectors
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot Secret scanning adds CrowdStrike and GoDaddy detectors has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot Secret scanning adds CrowdStrike and GoDaddy detectors.
release_summary: "This update expands secret scanning's detection coverage:\n\n\n\n New detectors: Secret scanning now alerts\
  \ you when it detects CrowdStrike CIDs, CrowdStrike Falcon tokens, and GoDaddy personal access tokens in your repositories.\n\
  \ Push protection by default: When push protection is enabled, it now blocks Buildkite, Cloudflare, Docker, Firebase, Flickr,\
  \ GitLab, and Siemens secrets by default.\n\n Detectors added\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider Secret\
  \ type CrowdStrike crowdstrike_cid CrowdStrike crowdstrike_falcon GoDaddy godaddy_personal_access_token\n Partner alerts\
  \ notify the secret issuer when a secret is found in a public repository through the secret scanning partnership program\
  \ . User alerts notify you when a secret is found in your repository.\n\n\n Push protection defaults expanded\n The following\
  \ detectors are now included in push protection by default. When push protection is enabled, commits that contain these\
  \ secrets are blocked.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider Secret type\
  \ Buildkite buildkite_user_access_token Cloudflare cloudflare_access_service_token Docker docker_swarm_unlock_key Firebase\
  \ firebase_cloud_messaging_server_key Flickr flickr_api_key GitLab gitlab_pipeline_trigger_token Siemens siemens_code_token\n\
  \ These updates are free for public repositories and available for organization-owned private and internal repositories\
  \ with GitHub Secret Protection.\n\n\n Learn more\n Learn more about secret scanning and see the full list of supported\
  \ secrets .\n\n\n The post Secret scanning adds CrowdStrike and GoDaddy detectors appeared first on The GitHub Blog ."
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
- at: '2026-12-23T18:35:45Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-24T02:40:45Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-24T07:41:07Z'
  url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-24T11:46:19Z'
  url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-24T17:17:12Z'
  url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-25T02:21:37Z'
  url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-25T08:53:21Z'
  url: https://blog.github.com/changelog/2026-12-23-secret-scanning-adds-crowdstrike-and-godaddy-detectors/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "This update expands secret scanning's detection coverage:\n\n\n\n New detectors: Secret scanning\
  \ now alerts you when it detects CrowdStrike CIDs, CrowdStrike Falcon tokens, and GoDaddy personal access tokens in your\
  \ repositories.\n Push protection by default: When push protection is enabled, it now blocks Buildkite, Cloudflare, Docker,\
  \ Firebase, Flickr, GitLab, and Siemens secrets by default.\n\n Detectors added\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\
  \n Provider Secret type CrowdStrike crowdstrike_cid CrowdStrike crowdstrike_falcon GoDaddy godaddy_personal_access_token\n\
  \ Partner alerts notify the secret issuer when a secret is found in a public repository through the secret scanning partnership\
  \ program . User alerts notify you when a secret is found in your repository.\n\n\n Push protection defaults expanded\n\
  \ The following detectors are now included in push protection by default. When push protection is enabled, commits that\
  \ contain these secrets are blocked.\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n\n Provider\
  \ Secret type Buildkite buildkite_user_access_token Cloudflare cloudflare_access_service_token Docker docker_swarm_unlock_key\
  \ Firebase firebase_cloud_messaging_server_key Flickr flickr_api_key GitLab gitlab_pipeline_trigger_token Siemens siemens_code_token\n\
  \ These updates are free for public repositories and available for organization-owned private and internal repositories\
  \ with GitHub Secret Protection.\n\n\n Learn more\n Learn more about secret scanning and see the full list of supported\
  \ secrets .\n\n\n The post Secret scanning adds CrowdStrike and GoDaddy detectors appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
