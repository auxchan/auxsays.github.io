---
layout: aux-update
title: GitHub / Copilot GitHub Copilot in VS Code, November 2026 releases official update breakdown
description: Official GitHub / Copilot update record captured from GitHub for GitHub Copilot in VS Code, November 2026 releases.
permalink: /updates/github/github/github-copilot-in-vs-code-november-2026-releases/
update_entry: true
company_id: github
product_id: github
update_brand_id: github
update_product: GitHub / Copilot
update_category: Dev / Web
update_type: official-source
update_source_name: GitHub
update_source_url: https://blog.github.com/changelog/2026-12-04-github-copilot-in-visual-studio-code-november-2026-releases/
update_download_url: ''
update_version: GitHub Copilot in VS Code, November 2026 releases
update_logo_text: GIT
update_published_at: '2026-12-04T20:53:47Z'
update_last_checked: '2026-12-05T04:27:24Z'
source_last_checked: '2026-12-05T04:27:24Z'
official_body_last_checked: '2026-12-05T04:27:24Z'
record_last_updated: '2026-12-05T04:27:24Z'
patch_file_size: ''
patch_file_size_note: ''
patch_file_size_status: pending_adapter_support
update_status: current
update_feed_title: GitHub / Copilot GitHub Copilot in VS Code, November 2026 releases
update_detail_title: GitHub / Copilot GitHub Copilot in VS Code, November 2026 releases
update_consensus_label: Insufficient data
update_report_count: 0
update_consensus_confidence: Low
quick_verdict: GitHub / Copilot GitHub Copilot in VS Code, November 2026 releases has an official AUXSAYS record. Confirmed
  patch-specific consensus is deferred until the consensus refresh pipeline is active.
official_summary: GitHub published GitHub / Copilot GitHub Copilot in VS Code, November 2026 releases.
release_summary: "This changelog highlights key updates from VS Code v1.145 , v1.146 , v1.147 , and v1.148 , shipped throughout\
  \ November 2026.\n\n\n These releases expand how agents work with browsers and remote environments, while Inbox mode and\
  \ chat windows make it easier to manage parallel tasks. Improvements to sandbox permissions and shell authentication help\
  \ keep agent work moving while maintaining control over access and execution.\n\n\n Let agents use your browser and preview\
  \ remote HTML\n The integrated browser in VS Code makes it possible to preview and test applications without leaving the\
  \ development environment. It now supports HTML files from remote workspaces, while Browser Use lets agents interact with\
  \ external browsers.\n\n\n Browser Use, now in preview, lets Copilot interact directly with the default Chrome or Edge browser,\
  \ including existing signed-in sessions. For example, ask an agent to check an application's navigation or capture a screenshot.\n\
  \n\n To get started, install the GitHub Copilot browser extension , make sure Node.js 22 or later is on PATH , enable chat.agentHost.browserUse.enabled\
  \ , and restart VS Code. In a local Copilot harness session, enter /plugin enable browser-use . Approve site access when\
  \ prompted and complete sign-in and sensitive steps manually.\n\n\n\n\n\n For remote development, the integrated browser\
  \ can now preview applications running on remote agent hosts and open HTML files from remote workspaces, including SSH,\
  \ WSL, and Dev Containers, without copying files locally.\n\n\n To try these preview capabilities, enable workbench.browser.enableRemoteProxy\
  \ . Right-click a remote HTML file in the Explorer and select Open in Integrated Browser . The page and its resources load\
  \ directly from trusted remote folders.\n\n\n Prioritize agent sessions with Inbox mode\n The Agents window brings agent\
  \ sessions across projects and environments into a single workspace. When multiple tasks run in parallel, keeping track\
  \ of which sessions need input, are still running, or are ready to wrap up becomes increasingly important.\n\n\n Inbox mode\
  \ organizes agent sessions much like an email inbox, bringing those that need attention to the top. Workspace and environment\
  \ filters make it easier to focus on specific projects.\n\n\n Use Acknowledge to set aside sessions that no longer need\
  \ attention, or Put on Hold and Snooze to follow up later. New activity or a new notification clears the acknowledgement.\
  \ Acknowledging a session doesn't stop its agent or archive it.\n\n\n To try this experimental experience, enable sessions.list.inboxEnabled\
  \ in Settings to expose the Inbox toggle, then turn it on in the sessions list.\n\n\n\n\n\n Give chats their own windows\n\
  \ Running multiple agent sessions in the Agents window makes it possible to work on several tasks in parallel. With chat\
  \ windows, now in preview, chats can open in separate windows, making it easier to follow their progress and review changes\
  \ alongside the relevant editors and terminals.\n\n\n Each window can contain multiple chats from one or more sessions,\
  \ with a customizable layout that fits the task. Windows restore with their chats and editors after restarting VS Code.\n\
  \n\n To get started in Stable, enable sessions.chatWindows.enabled , then right-click a chat or session and select Open\
  \ in > New Window . Drag chats, editors, and terminals to rearrange the layout, or use Move to Main Window to bring a chat\
  \ back to the Agents window.\n\n\n\n\n\n Manage remote environments and create Dev Containers\n Agent sessions in VS Code\
  \ can run locally or in connected environments, such as SSH hosts, WSL distributions, and Dev Containers. The redesigned\
  \ Remote Environments editor in the Agents window makes it easier to manage these environments, with connection status,\
  \ last activity, and operating system visible at a glance.\n\n\n Open Manage Remote Environments from the Environment picker\
  \ in chat. If a connection fails, select Troubleshoot to identify the issue, retry the connection, or collect a diagnostic\
  \ report.\n\n\n To continue agent work across devices, select Share as GitHub Environment on a connected SSH host, WSL distribution,\
  \ or Dev Tunnel. This makes its agent sessions accessible from another device or supported Copilot client.\n\n\n\n\n\n For\
  \ tasks that benefit from an isolated development environment, such as testing a new runtime or dependency, experimental\
  \ support for creating Dev Containers for agent sessions makes it possible to run agents in separate Linux workspaces without\
  \ writing a container configuration.\n\n\n Enable chat.agentHost.devContainer.environments.enabled , then select More Actions\
  \ > Create Dev Container on a connected host with Docker. The new container becomes available in the Environment picker\
  \ for agent sessions.\n\n\n\n\n\n Grant sandbox access and answer password prompts in chat\n Agent sandboxing limits what\
  \ terminal commands can access, including files and network resources. Improvements to sandbox permissions and shell authentication\
  \ help agents continue their work when additional access or user input is required.\n\n\n When a command is blocked by file\
  \ or folder restrictions, Copilot can now retry it inside the sandbox with updated permissions. With sandbox bypass enabled,\
  \ use the approval dropdown to grant access for the session, workspace, or user without allowing the command to run outside\
  \ the sandbox.\n\n\n Commands that require interactive authentication, which previously could fail in Copilot harness sessions,\
  \ can now prompt for input directly in chat. When sudo -A , ssh , or git requests a password, passphrase, or confirmation,\
  \ the response goes only to the requesting program, not to the model, when the connection can send it privately. In some\
  \ relayed sessions, VS Code can't send an answer, so you can only cancel the prompt.\n\n\n\n\n\n There's more in November,\
  \ including inline HTML previews, model comparison updates, MCP skills, and Markdown editor enhancements. Browse the full\
  \ release notes for VS Code v1.145 , v1.146 , v1.147 , and v1.148 to explore everything that's new.\n\n\n Download the latest\
  \ version of VS Code and, as always, happy coding!\n\n\n The post GitHub Copilot in VS Code, November 2026 releases appeared\
  \ first on The GitHub Blog ."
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
- at: '2026-12-04T20:53:47Z'
  label: Published
  note: Official source entry detected.
- at: '2026-12-05T04:27:54Z'
  label: Insufficient data
  note: AUXSAYS official-ingestion record initialized.
official_patch_notes_source_type: rss-feed
primary_official_source: https://github.blog/changelog/
fallback_official_sources:
- https://github.blog/changelog/label/copilot/
official_patch_notes_capture_status: captured-from-rss-feed
official_patch_notes_source_url: https://blog.github.com/changelog/2026-12-04-github-copilot-in-visual-studio-code-november-2026-releases/
official_note_status: official_source_captured
official_note_label: Official source summary
official_source_type: rss-feed
official_source_classification_note: Official vendor sources are classified before display so feature summaries, release notes,
  fixed issues, and vendor announcements are not mislabeled.
official_sources: []
official_source_attempts:
- at: '2026-12-05T04:27:24Z'
  url: https://blog.github.com/changelog/2026-12-04-github-copilot-in-visual-studio-code-november-2026-releases/
  status: captured-from-rss-feed
  body_captured: true
  checksums_captured: false
official_patch_notes_body: "This changelog highlights key updates from VS Code v1.145 , v1.146 , v1.147 , and v1.148 , shipped\
  \ throughout November 2026.\n\n\n These releases expand how agents work with browsers and remote environments, while Inbox\
  \ mode and chat windows make it easier to manage parallel tasks. Improvements to sandbox permissions and shell authentication\
  \ help keep agent work moving while maintaining control over access and execution.\n\n\n Let agents use your browser and\
  \ preview remote HTML\n The integrated browser in VS Code makes it possible to preview and test applications without leaving\
  \ the development environment. It now supports HTML files from remote workspaces, while Browser Use lets agents interact\
  \ with external browsers.\n\n\n Browser Use, now in preview, lets Copilot interact directly with the default Chrome or Edge\
  \ browser, including existing signed-in sessions. For example, ask an agent to check an application's navigation or capture\
  \ a screenshot.\n\n\n To get started, install the GitHub Copilot browser extension , make sure Node.js 22 or later is on\
  \ PATH , enable chat.agentHost.browserUse.enabled , and restart VS Code. In a local Copilot harness session, enter /plugin\
  \ enable browser-use . Approve site access when prompted and complete sign-in and sensitive steps manually.\n\n\n\n\n\n\
  \ For remote development, the integrated browser can now preview applications running on remote agent hosts and open HTML\
  \ files from remote workspaces, including SSH, WSL, and Dev Containers, without copying files locally.\n\n\n To try these\
  \ preview capabilities, enable workbench.browser.enableRemoteProxy . Right-click a remote HTML file in the Explorer and\
  \ select Open in Integrated Browser . The page and its resources load directly from trusted remote folders.\n\n\n Prioritize\
  \ agent sessions with Inbox mode\n The Agents window brings agent sessions across projects and environments into a single\
  \ workspace. When multiple tasks run in parallel, keeping track of which sessions need input, are still running, or are\
  \ ready to wrap up becomes increasingly important.\n\n\n Inbox mode organizes agent sessions much like an email inbox, bringing\
  \ those that need attention to the top. Workspace and environment filters make it easier to focus on specific projects.\n\
  \n\n Use Acknowledge to set aside sessions that no longer need attention, or Put on Hold and Snooze to follow up later.\
  \ New activity or a new notification clears the acknowledgement. Acknowledging a session doesn't stop its agent or archive\
  \ it.\n\n\n To try this experimental experience, enable sessions.list.inboxEnabled in Settings to expose the Inbox toggle,\
  \ then turn it on in the sessions list.\n\n\n\n\n\n Give chats their own windows\n Running multiple agent sessions in the\
  \ Agents window makes it possible to work on several tasks in parallel. With chat windows, now in preview, chats can open\
  \ in separate windows, making it easier to follow their progress and review changes alongside the relevant editors and terminals.\n\
  \n\n Each window can contain multiple chats from one or more sessions, with a customizable layout that fits the task. Windows\
  \ restore with their chats and editors after restarting VS Code.\n\n\n To get started in Stable, enable sessions.chatWindows.enabled\
  \ , then right-click a chat or session and select Open in > New Window . Drag chats, editors, and terminals to rearrange\
  \ the layout, or use Move to Main Window to bring a chat back to the Agents window.\n\n\n\n\n\n Manage remote environments\
  \ and create Dev Containers\n Agent sessions in VS Code can run locally or in connected environments, such as SSH hosts,\
  \ WSL distributions, and Dev Containers. The redesigned Remote Environments editor in the Agents window makes it easier\
  \ to manage these environments, with connection status, last activity, and operating system visible at a glance.\n\n\n Open\
  \ Manage Remote Environments from the Environment picker in chat. If a connection fails, select Troubleshoot to identify\
  \ the issue, retry the connection, or collect a diagnostic report.\n\n\n To continue agent work across devices, select Share\
  \ as GitHub Environment on a connected SSH host, WSL distribution, or Dev Tunnel. This makes its agent sessions accessible\
  \ from another device or supported Copilot client.\n\n\n\n\n\n For tasks that benefit from an isolated development environment,\
  \ such as testing a new runtime or dependency, experimental support for creating Dev Containers for agent sessions makes\
  \ it possible to run agents in separate Linux workspaces without writing a container configuration.\n\n\n Enable chat.agentHost.devContainer.environments.enabled\
  \ , then select More Actions > Create Dev Container on a connected host with Docker. The new container becomes available\
  \ in the Environment picker for agent sessions.\n\n\n\n\n\n Grant sandbox access and answer password prompts in chat\n Agent\
  \ sandboxing limits what terminal commands can access, including files and network resources. Improvements to sandbox permissions\
  \ and shell authentication help agents continue their work when additional access or user input is required.\n\n\n When\
  \ a command is blocked by file or folder restrictions, Copilot can now retry it inside the sandbox with updated permissions.\
  \ With sandbox bypass enabled, use the approval dropdown to grant access for the session, workspace, or user without allowing\
  \ the command to run outside the sandbox.\n\n\n Commands that require interactive authentication, which previously could\
  \ fail in Copilot harness sessions, can now prompt for input directly in chat. When sudo -A , ssh , or git requests a password,\
  \ passphrase, or confirmation, the response goes only to the requesting program, not to the model, when the connection can\
  \ send it privately. In some relayed sessions, VS Code can't send an answer, so you can only cancel the prompt.\n\n\n\n\n\
  \n There's more in November, including inline HTML previews, model comparison updates, MCP skills, and Markdown editor enhancements.\
  \ Browse the full release notes for VS Code v1.145 , v1.146 , v1.147 , and v1.148 to explore everything that's new.\n\n\n\
  \ Download the latest version of VS Code and, as always, happy coding!\n\n\n The post GitHub Copilot in VS Code, November\
  \ 2026 releases appeared first on The GitHub Blog ."
official_checksums_body: ''
official_checksums_capture_status: not-present
---
