---
layout: aux-update
title: GitHub / Copilot GitHub Apps now trust Actions workflows as credentials official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for GitHub Apps now trust Actions workflows as credentials.
permalink: /updates/github/github/github-apps-now-trust-actions-workflows-as-credentials/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
update_download_url: ''
update_version: GitHub Apps now trust Actions workflows as credentials
update_logo_text: GIT
update_published_at: '2026-12-18T19:13:01Z'
update_last_checked: '2026-12-18T23:09:12Z'
source_last_checked: '2026-12-20T07:59:35Z'
official_body_last_checked: '2026-12-20T07:59:35Z'
record_last_updated: '2026-12-18T23:09:12Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot GitHub Apps now trust Actions workflows as credentials
update_detail_title: GitHub / Copilot GitHub Apps now trust Actions workflows as credentials
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot GitHub Apps now trust Actions workflows as credentials has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot GitHub Apps now trust Actions workflows as credentials.
release_summary: "As part of our continued efforts to strengthen GitHub Actions security, GitHub Apps introduced workload\
  \ federation support for GitHub Actions workflows, now in public preview. A trusted workflow can use its OpenID Connect\
  \ (OIDC) token as a federated credential to authenticate as an app, reducing the need to store and rotate static GitHub\
  \ credentials in Actions secrets.\n\n\n Previously, if your workflows used a GitHub App to access organization resources\
  \ or other repositories, you had to store and rotate the app's private key. With federated credentials, a workflow's OpenID\
  \ Connect (OIDC) token is exchanged at runtime to obtain an installation access token without the overhead of secret management\
  \ around GitHub App private keys.\n\n\n Get started\n\n Ask an organization owner or app manager to create a workload federation\
  \ policy on your GitHub App that has access to the resources your workflow needs. Policy configuration needs to include\
  \ the repository, workflow file, branch, and event types of your trusted action workflow.\n Update your workflow to use\
  \ actions/create-github-app-token v3.5.0 or later. Provide the app’s client-id , omit the private-key input, and grant id-token:\
  \ write alongside any other permissions the job requires.\n When a workflow run matches the policy, the action exchanges\
  \ its OpenID Connect (OIDC) token for a short-lived installation access token. Use the action’s token output in subsequent\
  \ steps. The token’s access is limited to the permissions and repositories granted to the app installation.\n Define up\
  \ to 10 policies for each GitHub App. Each policy trusts just one workflow file in one repository, running on one branch.\
  \ To trust more workflows or branches, you'll need to create a policy for each one.\n After migrating every workflow that\
  \ uses the key, remove the static secret from Actions secrets.\n\n\n\n\n This preview supports private GitHub Apps installable\
  \ only on their owning organization, and workflows in that same organization. GitHub Actions is the first supported issuer,\
  \ with more flexible policy configurations and trusted issuers planned for upcoming releases.\n\n\n Learn more about configuring\
  \ workload federation for GitHub Apps and Security hardening your Actions workflows using workload federation support in\
  \ GitHub Apps .\n\n\n Share your feedback on the public preview in the GitHub Community discussion .\n\n\n The post GitHub\
  \ Apps now trust Actions workflows as credentials appeared first on The GitHub Blog ."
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
- at: '2026-12-18T19:13:01Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-18T23:09:45Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-19T05:35:04Z'
  url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-19T11:25:31Z'
  url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-19T17:27:36Z'
  url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-19T21:44:25Z'
  url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-20T07:59:35Z'
  url: https://blog.github.com/changelog/2026-12-18-github-apps-now-trust-actions-workflows-as-credentials/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "As part of our continued efforts to strengthen GitHub Actions security, GitHub Apps introduced\
  \ workload federation support for GitHub Actions workflows, now in public preview. A trusted workflow can use its OpenID\
  \ Connect (OIDC) token as a federated credential to authenticate as an app, reducing the need to store and rotate static\
  \ GitHub credentials in Actions secrets.\n\n\n Previously, if your workflows used a GitHub App to access organization resources\
  \ or other repositories, you had to store and rotate the app's private key. With federated credentials, a workflow's OpenID\
  \ Connect (OIDC) token is exchanged at runtime to obtain an installation access token without the overhead of secret management\
  \ around GitHub App private keys.\n\n\n Get started\n\n Ask an organization owner or app manager to create a workload federation\
  \ policy on your GitHub App that has access to the resources your workflow needs. Policy configuration needs to include\
  \ the repository, workflow file, branch, and event types of your trusted action workflow.\n Update your workflow to use\
  \ actions/create-github-app-token v3.5.0 or later. Provide the app’s client-id , omit the private-key input, and grant id-token:\
  \ write alongside any other permissions the job requires.\n When a workflow run matches the policy, the action exchanges\
  \ its OpenID Connect (OIDC) token for a short-lived installation access token. Use the action’s token output in subsequent\
  \ steps. The token’s access is limited to the permissions and repositories granted to the app installation.\n Define up\
  \ to 10 policies for each GitHub App. Each policy trusts just one workflow file in one repository, running on one branch.\
  \ To trust more workflows or branches, you'll need to create a policy for each one.\n After migrating every workflow that\
  \ uses the key, remove the static secret from Actions secrets.\n\n\n\n\n This preview supports private GitHub Apps installable\
  \ only on their owning organization, and workflows in that same organization. GitHub Actions is the first supported issuer,\
  \ with more flexible policy configurations and trusted issuers planned for upcoming releases.\n\n\n Learn more about configuring\
  \ workload federation for GitHub Apps and Security hardening your Actions workflows using workload federation support in\
  \ GitHub Apps .\n\n\n Share your feedback on the public preview in the GitHub Community discussion .\n\n\n The post GitHub\
  \ Apps now trust Actions workflows as credentials appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
