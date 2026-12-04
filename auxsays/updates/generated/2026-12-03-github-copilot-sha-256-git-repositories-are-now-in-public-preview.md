---
layout: aux-update
title: GitHub / Copilot SHA-256 Git repositories are now in public preview official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for SHA-256 Git repositories are now in public preview.
permalink: /updates/github/github/sha-256-git-repositories-are-now-in-public-preview/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-03-sha-256-git-repositories-are-now-in-public-preview/
update_download_url: ''
update_version: SHA-256 Git repositories are now in public preview
update_logo_text: GIT
update_published_at: '2026-12-03T17:11:20Z'
update_last_checked: '2026-12-04T20:22:35Z'
source_last_checked: '2026-12-04T20:22:35Z'
official_body_last_checked: '2026-12-04T20:22:35Z'
record_last_updated: '2026-12-04T20:22:35Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot SHA-256 Git repositories are now in public preview
update_detail_title: GitHub / Copilot SHA-256 Git repositories are now in public preview
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot SHA-256 Git repositories are now in public preview has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot SHA-256 Git repositories are now in public preview.
release_summary: "Support for Git repositories that use SHA-256 is now available in public preview on github.com and GitHub\
  \ Enterprise Cloud with data residency, giving you a more secure alternative to SHA-1 for new repositories.\n\n\n Git has\
  \ traditionally used the SHA-1 hash algorithm to identify objects. Cryptographic advances and attacks, including the SHAttered\
  \ attack , have exposed weaknesses in SHA-1, so Git introduced SHA-256 repositories to improve security. They've been available\
  \ since Git 2.30, which shipped in December 2020, and they'll become the default for new repositories in Git 3.0.\n\n\n\
  \ Choose a hash algorithm for new repositories\n When you create a repository, you can now choose either SHA-1 or SHA-256\
  \ as its hash algorithm in the web interface or with the GitHub API. When you clone a repository, Git automatically uses\
  \ the same hash algorithm as the repository on GitHub, so you don't need to check it beforehand.\n\n\n Note: You can't change\
  \ a repository's hash algorithm after you create it. Existing repositories on GitHub continue to use SHA-1.\n\n\n Compatibility\
  \ considerations\n Object IDs in SHA-256 repositories are 64 hexadecimal characters long, compared with 40 in SHA-1 repositories.\
  \ Before you create a SHA-256 repository, make sure your environment is ready:\n\n\n\n Use Git 2.30 or later, and confirm\
  \ that any other Git implementations you use, such as libgit2, support SHA-256 repositories.\n Update any tooling that reads\
  \ object IDs from API responses, webhooks, or other sources so it handles both 40- and 64-character IDs.\n Check which hash\
  \ algorithm a repository uses by calling the REST API endpoint to get the hash algorithm for a repository .\n\n If your\
  \ environment isn't ready for SHA-256, you can keep creating SHA-1 repositories.\n\n\n Try creating a SHA-256 repository,\
  \ then share your feedback or report issues in the SHA-256 repositories community discussion .\n\n\n The post SHA-256 Git\
  \ repositories are now in public preview appeared first on The GitHub Blog ."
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
- at: '2026-12-03T17:11:20Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-04T20:22:59Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-03-sha-256-git-repositories-are-now-in-public-preview/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-04T20:22:35Z'
  url: https://blog.github.com/changelog/2026-12-03-sha-256-git-repositories-are-now-in-public-preview/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "Support for Git repositories that use SHA-256 is now available in public preview on github.com\
  \ and GitHub Enterprise Cloud with data residency, giving you a more secure alternative to SHA-1 for new repositories.\n\
  \n\n Git has traditionally used the SHA-1 hash algorithm to identify objects. Cryptographic advances and attacks, including\
  \ the SHAttered attack , have exposed weaknesses in SHA-1, so Git introduced SHA-256 repositories to improve security. They've\
  \ been available since Git 2.30, which shipped in December 2020, and they'll become the default for new repositories in\
  \ Git 3.0.\n\n\n Choose a hash algorithm for new repositories\n When you create a repository, you can now choose either\
  \ SHA-1 or SHA-256 as its hash algorithm in the web interface or with the GitHub API. When you clone a repository, Git automatically\
  \ uses the same hash algorithm as the repository on GitHub, so you don't need to check it beforehand.\n\n\n Note: You can't\
  \ change a repository's hash algorithm after you create it. Existing repositories on GitHub continue to use SHA-1.\n\n\n\
  \ Compatibility considerations\n Object IDs in SHA-256 repositories are 64 hexadecimal characters long, compared with 40\
  \ in SHA-1 repositories. Before you create a SHA-256 repository, make sure your environment is ready:\n\n\n\n Use Git 2.30\
  \ or later, and confirm that any other Git implementations you use, such as libgit2, support SHA-256 repositories.\n Update\
  \ any tooling that reads object IDs from API responses, webhooks, or other sources so it handles both 40- and 64-character\
  \ IDs.\n Check which hash algorithm a repository uses by calling the REST API endpoint to get the hash algorithm for a repository\
  \ .\n\n If your environment isn't ready for SHA-256, you can keep creating SHA-1 repositories.\n\n\n Try creating a SHA-256\
  \ repository, then share your feedback or report issues in the SHA-256 repositories community discussion .\n\n\n The post\
  \ SHA-256 Git repositories are now in public preview appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
