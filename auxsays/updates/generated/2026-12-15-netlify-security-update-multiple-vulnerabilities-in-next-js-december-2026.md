---
layout: aux-update
title: 'Netlify Security Update: Multiple vulnerabilities in Next.js (December 2026) official update breakdown'
description: 'Official Netlify update record captured from Netlify for Security Update: Multiple vulnerabilities in Next.js
  (December 2026).'
permalink: /updates/netlify/netlify/security-update-multiple-vulnerabilities-in-next-js-december-2026/
update_entry: true
company_id: netlify
product_id: netlify
update_brand_id: netlify
update_product: Netlify
update_category: Dev / Web
update_type: official-source
update_source_name: Netlify
update_source_url: https://www.netlify.com/changelog/2026-12-15-nextjs-security-vulnerabilities/
update_download_url: ''
update_version: 'Security Update: Multiple vulnerabilities in Next.js (December 2026)'
update_logo_text: NET
update_published_at: '2026-12-15T00:00:00Z'
update_last_checked: '2026-12-16T02:59:40Z'
source_last_checked: '2026-12-16T19:53:35Z'
official_body_last_checked: '2026-12-16T19:53:35Z'
record_last_updated: '2026-12-16T02:59:40Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: 'Netlify Security Update: Multiple vulnerabilities in Next.js (December 2026)'
update_detail_title: 'Netlify Security Update: Multiple vulnerabilities in Next.js (December 2026)'
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: 'Netlify Security Update: Multiple vulnerabilities in Next.js (December 2026) has an official AUXSAYS record.
  Confirmed patch-specific consensus is deferred until the consensus refresh pipeline is active.'
official_summary: 'Netlify published Netlify Security Update: Multiple vulnerabilities in Next.js (December 2026).'
release_summary: '← All changelog entries December 15, 2026 Security Update: Multiple vulnerabilities in Next.js (December
  2026) security next.js The Next.js team has disclosed eight security vulnerabilities in Next.js, patched in 16.5.2 and 15.5.31
  . They include a way to skip Next.js Middleware, request headers being passed on to other sites, and build files becoming
  public in an unusual setup. Several don’t affect sites hosted on.'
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
- at: '2026-12-15T00:00:00Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-16T02:59:57Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: html-changelog
primary_official_source: https://www.netlify.com/changelog/
fallback_official_sources: []
official_patch_notes_capture_status: captured-from-official-html
official_patch_notes_source_url: https://www.netlify.com/changelog/2026-12-15-nextjs-security-vulnerabilities/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: html-changelog
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-16T02:59:40Z'
  url: https://www.netlify.com/changelog/2026-12-15-nextjs-security-vulnerabilities/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-16T07:24:33Z'
  url: https://www.netlify.com/changelog/2026-12-15-nextjs-security-vulnerabilities/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-16T14:15:55Z'
  url: https://www.netlify.com/changelog/2026-12-15-nextjs-security-vulnerabilities/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
- at: '2026-12-16T19:53:35Z'
  url: https://www.netlify.com/changelog/2026-12-15-nextjs-security-vulnerabilities/
  status: captured-from-official-html
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "← All changelog entries December 15, 2026 Security Update: Multiple vulnerabilities in Next.js\
  \ (December 2026) security next.js The Next.js team has disclosed eight security vulnerabilities in Next.js, patched in\
  \ 16.5.2 and 15.5.31 . They include a way to skip Next.js Middleware, request headers being passed on to other sites, and\
  \ build files becoming public in an unusual setup. Several don’t affect sites hosted on Netlify, but one needs an update\
  \ to the Netlify Next.js adapter as well. If your site uses Next.js, you should update it. If your site doesn’t use Next.js,\
  \ you don’t need to do anything.\n\n\n Am I affected?\n Your site may be affected if it uses Next.js 13 or later. There\
  \ are no patched versions for 13.x and 14.x, so upgrade to Next.js 15 or 16.\n\n\n Sites that don’t use Next.js aren’t affected.\n\
  \n\n To check:\n\n\n\n In your site’s folder, install your dependencies, then list the installed Next.js packages, using\
  \ the commands for your package manager in the table below. In a monorepo, run them in the folder of the site you deploy,\
  \ not the repository root. This lists every installed copy and its version. It only sees installed packages, so install\
  \ first.\n This checks the code in your project folder, not what’s deployed. Older deploys keep running the code they were\
  \ built with, as explained under “What should I do?”.\n You can also open your project’s package.json file and look for\
  \ next .\n If an AI tool built your site and you’re not sure, ask it: “Does this project use Next.js? If so, which version?”\n\
  \ If you have a Credit plan with Agent Runners, you can ask the same question in Ask mode .\n\n\n\n\n Step\n npm\n pnpm\n\
  \ Yarn\n\n\n\n\n Install dependencies\n npm install\n pnpm install\n yarn install\n\n\n List installed versions\n npm ls\
  \ next @netlify/plugin-nextjs\n pnpm why next @netlify/plugin-nextjs\n yarn why next , then repeat for @netlify/plugin-nextjs\n\
  \n\n Update within your version range\n npm update next\n pnpm update next\n Install the patched version for your major\
  \ version directly (next row)\n\n\n Install a patched version directly\n npm install next@^16.5.2 (16.x) or npm install\
  \ next@^15.5.31 (15.x)\n pnpm add next@^16.5.2 (16.x) or pnpm add next@^15.5.31 (15.x)\n yarn add next@^16.5.2 (16.x) or\
  \ yarn add next@^15.5.31 (15.x)\n\n\n\n What should I do?\n If your site uses Next.js, update it to a patched version and\
  \ deploy again:\n\n\n\n Check that your package.json lists next with a ^ or ~ version range, such as ^16.4.0 . A range such\
  \ as * lets the update move you to a new major version, which can include breaking changes.\n In the same folder, run the\
  \ update command for your package manager from the table above. With npm and pnpm, it only installs versions that your package.json\
  \ allows, so it keeps you on your current major version. With Yarn, install the patched version for your current major version.\n\
  \ List the installed versions again and compare them with the patched versions below. If next is still on an affected version,\
  \ install a patched version directly, then list the installed versions again to confirm.\n Commit every file the update\
  \ changed, including package.json and your lockfile, such as package-lock.json , pnpm-lock.yaml , or yarn.lock , then deploy.\n\
  \n If an AI tool built your site, you can ask it to “update Next.js to the latest patched version”.\n\n\n The patched versions\
  \ are:\n\n\n\n next 16.5.2 or later (for Next.js 16.x)\n next 15.5.31 or later (for Next.js 15.x)\n @netlify/plugin-nextjs\
  \ 5.16.12 or later (the Netlify Next.js adapter)\n\n Next.js 13.x and 14.x have no patched version. The update command keeps\
  \ you on your current major version, so it can’t fix them: install next@^15.5.31 or next@^16.5.2 directly instead.\n\n\n\
  \ The Netlify adapter needs an update too. One of these issues, GHSA-v3w4-h9c5-whmh , needs a fix in the adapter. Upgrading\
  \ Next.js alone doesn’t fix it on Netlify. The adapter is installed automatically by default, so deploying again picks up\
  \ the fix. If you’ve added @netlify/plugin-nextjs to your package.json yourself, update it to the version above as well.\
  \ We recommend not pinning the adapter version , so future fixes reach your site automatically.\n\n\n If you’ve set distDir\
  \ in your Next.js config to a folder inside public , see GHSA-rq6j-fh97-5944 below. You may need to rotate keys and secrets.\n\
  \n\n Note that older deploys keep running the code they were built with. Publicly available deploy previews and older production\
  \ deploys may remain vulnerable until they are automatically deleted , and Netlify never automatically deletes the most\
  \ recent successful deploy of each branch, so branch deploys can stay vulnerable indefinitely. If you’ve locked auto publishing,\
  \ Netlify builds your patched deploy but doesn’t publish it, so publish it manually. You can’t delete a deploy while it’s\
  \ published. Check your deploys and delete vulnerable ones manually .\n\n\n Vulnerabilities\n\n\n\n Vulnerability\n Affected\
  \ versions\n Severity\n Netlify\n\n\n\n\n GHSA-4f2j-f7g9-g3gf - Platform credential disclosure via Server Action redirect\
  \ chains in Next.js App Router\n 13.0.0–15.5.29, 16.0.0–16.5.1\n High\n Affected, no credentials exposed\n\n\n GHSA-rq6j-fh97-5944\
  \ - Unsafe distDir exposes private build artifacts and Server Action encryption keys\n 15.0.0–15.5.29, 16.0.0–16.5.1\n High\n\
  \ Affected in rare setups\n\n\n GHSA-88fg-wmqf-r2vf - Unauthenticated denial of service in Next.js automatic HEAD handling\
  \ of streaming Route Handlers\n 15.5.0–15.5.29, 16.0.0–16.5.1\n High\n Not affected\n\n\n GHSA-v7pf-f7p7-pj9g - Cross-site\
  \ scripting via cross-origin link prefetch in Next.js App Router\n 15.2.1–15.5.29, 16.0.0–16.5.1\n Medium\n Affected\n\n\
  \n GHSA-8887-pcm3-cj28 - Denial of service in Next.js Image Optimization via crafted TIFF image\n 15.5.0–15.5.29, 16.0.0–16.5.1\n\
  \ High\n Not affected\n\n\n GHSA-7v27-pfr2-q832 - Denial of service in self-hosted Next.js image optimization\n 15.5.0–15.5.29,\
  \ 16.0.0–16.5.1\n High\n Not affected\n\n\n GHSA-v3w4-h9c5-whmh - Authorization bypass in Next.js middleware (proxy) via\
  \ duplicate query parameters\n 15.5.0–15.5.29, 16.0.0–16.5.1\n Med"
official_checksums_body: ''
official_checksums_capture_status: not-present
---
