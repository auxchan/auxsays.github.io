---
layout: aux-update
title: GitHub / Copilot CodeQL 2.27.5/6 improves precision and updates bundled JDK official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for CodeQL 2.27.5/6 improves precision and updates
  bundled JDK.
permalink: /updates/github/github/codeql-2-27-5-6-improves-precision-and-updates-bundled-jdk/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-04-codeql-2-27-5-6-improves-precision-and-updates-bundled-jdk/
update_download_url: ''
update_version: CodeQL 2.27.5/6 improves precision and updates bundled JDK
update_logo_text: GIT
update_published_at: '2026-12-04T09:57:29Z'
update_last_checked: '2026-12-04T10:11:04Z'
source_last_checked: '2026-12-05T00:18:38Z'
official_body_last_checked: '2026-12-05T00:18:38Z'
record_last_updated: '2026-12-04T10:11:04Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot CodeQL 2.27.5/6 improves precision and updates bundled JDK
update_detail_title: GitHub / Copilot CodeQL 2.27.5/6 improves precision and updates bundled JDK
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot CodeQL 2.27.5/6 improves precision and updates bundled JDK has an official AUXSAYS record.
  Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot CodeQL 2.27.5/6 improves precision and updates bundled JDK.
release_summary: "CodeQL is the static analysis engine behind GitHub code scanning , which finds and remediates security issues\
  \ in your code. We've recently released CodeQL 2.27.5 and 2.27.6. CodeQL 2.27.5 brings detection for unsafe deserialization\
  \ in Rust and tracks input to Model Context Protocol (MCP) servers in JavaScript, TypeScript, and Python. CodeQL 2.27.6\
  \ updates the bundled JDK to Temurin jdk-25.0.5.1+2 to mitigate Java4Shell ( CVE-2026-114938 ). The Java extractor also\
  \ disables HotSpot Base64 intrinsics when it uses the bundled JDK.\n\n\n Language and framework support\n\n JavaScript/TypeScript\
  \ and Python: If you enable the ai threat model, CodeQL now tracks model-generated arguments to tool, resource, and prompt\
  \ handlers in the official MCP SDKs and fastmcp . The remote threat model tracks request headers and bearer tokens separately.\n\
  \ JavaScript/TypeScript: CodeQL now follows data from the input of Zod's parse , safeParse , and their asynchronous variants\
  \ to the parsed result.\n Java/Kotlin: CodeQL now tracks untrusted data through Reactor's Mono<T> .\n C#: CodeQL now follows\
  \ data through property patterns in is expressions and switch cases.\n Go: CodeQL now tracks values through maps functions\
  \ that don't use iter .\n\n Query changes\n\n Rust: The new rust/unsafe-deserialization query detects code that deserializes\
  \ user-controlled data. The rust/access-after-lifetime-ended query also detects more invalid accesses through pointers to\
  \ struct fields.\n JavaScript/TypeScript: Command injection queries now flag untrusted arguments passed to spawn or execFile\
  \ when the call enables a shell.\n Java/Kotlin: Weak cryptography queries now recognize algorithm names and modes regardless\
  \ of capitalization. The server-side request forgery and URL redirection queries also recognize checks against a fixed collection\
  \ of allowed hosts, even when code converts the hostname to upper or lower case.\n Python: py/tarslip now flags untrusted\
  \ archive members passed by keyword to TarFile.extract . It no longer flags TarFile.extractall(path, members) when the caller\
  \ has sanitized members .\n C/C++: cpp/cleartext-transmission and cpp/cleartext-storage-file now track sensitive data through\
  \ character types, so they can detect more cases of cleartext transmission and storage.\n\n For full details, see the CodeQL\
  \ 2.27.5 changelog and the CodeQL 2.27.6 changelog . GitHub automatically deploys every new CodeQL version to users of GitHub\
  \ code scanning on github.com. A future GitHub Enterprise Server (GHES) 3.24 release will also include this functionality.\
  \ If you use an older version of GHES, you can manually upgrade your CodeQL version .\n\n\n The post CodeQL 2.27.5/6 improves\
  \ precision and updates bundled JDK appeared first on The GitHub Blog ."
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
- at: '2026-12-04T09:57:29Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-04T10:11:19Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-04-codeql-2-27-5-6-improves-precision-and-updates-bundled-jdk/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-04T10:11:04Z'
  url: https://blog.github.com/changelog/2026-12-04-codeql-2-27-5-6-improves-precision-and-updates-bundled-jdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-04T20:22:35Z'
  url: https://blog.github.com/changelog/2026-12-04-codeql-2-27-5-6-improves-precision-and-updates-bundled-jdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
- at: '2026-12-05T00:18:38Z'
  url: https://blog.github.com/changelog/2026-12-04-codeql-2-27-5-6-improves-precision-and-updates-bundled-jdk/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "CodeQL is the static analysis engine behind GitHub code scanning , which finds and remediates\
  \ security issues in your code. We've recently released CodeQL 2.27.5 and 2.27.6. CodeQL 2.27.5 brings detection for unsafe\
  \ deserialization in Rust and tracks input to Model Context Protocol (MCP) servers in JavaScript, TypeScript, and Python.\
  \ CodeQL 2.27.6 updates the bundled JDK to Temurin jdk-25.0.5.1+2 to mitigate Java4Shell ( CVE-2026-114938 ). The Java extractor\
  \ also disables HotSpot Base64 intrinsics when it uses the bundled JDK.\n\n\n Language and framework support\n\n JavaScript/TypeScript\
  \ and Python: If you enable the ai threat model, CodeQL now tracks model-generated arguments to tool, resource, and prompt\
  \ handlers in the official MCP SDKs and fastmcp . The remote threat model tracks request headers and bearer tokens separately.\n\
  \ JavaScript/TypeScript: CodeQL now follows data from the input of Zod's parse , safeParse , and their asynchronous variants\
  \ to the parsed result.\n Java/Kotlin: CodeQL now tracks untrusted data through Reactor's Mono<T> .\n C#: CodeQL now follows\
  \ data through property patterns in is expressions and switch cases.\n Go: CodeQL now tracks values through maps functions\
  \ that don't use iter .\n\n Query changes\n\n Rust: The new rust/unsafe-deserialization query detects code that deserializes\
  \ user-controlled data. The rust/access-after-lifetime-ended query also detects more invalid accesses through pointers to\
  \ struct fields.\n JavaScript/TypeScript: Command injection queries now flag untrusted arguments passed to spawn or execFile\
  \ when the call enables a shell.\n Java/Kotlin: Weak cryptography queries now recognize algorithm names and modes regardless\
  \ of capitalization. The server-side request forgery and URL redirection queries also recognize checks against a fixed collection\
  \ of allowed hosts, even when code converts the hostname to upper or lower case.\n Python: py/tarslip now flags untrusted\
  \ archive members passed by keyword to TarFile.extract . It no longer flags TarFile.extractall(path, members) when the caller\
  \ has sanitized members .\n C/C++: cpp/cleartext-transmission and cpp/cleartext-storage-file now track sensitive data through\
  \ character types, so they can detect more cases of cleartext transmission and storage.\n\n For full details, see the CodeQL\
  \ 2.27.5 changelog and the CodeQL 2.27.6 changelog . GitHub automatically deploys every new CodeQL version to users of GitHub\
  \ code scanning on github.com. A future GitHub Enterprise Server (GHES) 3.24 release will also include this functionality.\
  \ If you use an older version of GHES, you can manually upgrade your CodeQL version .\n\n\n The post CodeQL 2.27.5/6 improves\
  \ precision and updates bundled JDK appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
