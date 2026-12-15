# How to stop one forum source

AUXSAYS reads three public forums. Each one has its own off switch, so you can stop one of them on
its own without changing any code. The other sources keep running.

| Source | Switch (repository variable) |
|---|---|
| Microsoft Learn Q&A (learn.microsoft.com/answers) | `AUXSAYS_SOURCE_OFF_MICROSOFT_LEARN_QNA` |
| Adobe Community (community.adobe.com) | `AUXSAYS_SOURCE_OFF_ADOBE_COMMUNITY` |
| Microsoft Tech Community (techcommunity.microsoft.com) | `AUXSAYS_SOURCE_OFF_TECH_COMMUNITY` |

A switch is **off** only when its value is `true`. Any other value, or no variable at all, means
the source runs as normal.

## What happens when a source is switched off

- From the next run on, AUXSAYS sends no request to that forum.
- Reports already collected from it are kept. Nothing is deleted or withdrawn, and the report
  counts do not change. Removing them is a separate decision.
- The source's checks are marked "disabled" with the reason `switched_off_by_owner`.
- The other sources keep running.
- **Some pages change what they say** (see the next section). The stored reports are kept, but the
  site no longer treats that source as being watched.

## What the public pages show while a source is off

The site only shows a consensus verdict as live when every forum behind it is still being checked.
A switched-off forum is not being checked, so:

- **Microsoft Learn Q&A or Microsoft Tech Community off:** every Windows 11 update that currently
  shows a live consensus verdict loses it at the next run. Its reports and counts are kept, but the
  verdict is shown as an early sample instead of a live consensus. (On 2026-12-15 that was 4 Windows
  11 updates; OBS Studio's live verdicts do not use these forums and stay live.)
- **Adobe Community off:** no live verdict changes today. But every Acrobat Reader, Acrobat Pro and
  Premiere Pro page shows its monitoring as **OFFICIAL SOURCE ONLY**, including pages that already
  have community reports. Premiere Pro's official release check also reads one page on
  community.adobe.com when Adobe's help site refuses it (which it currently does), so with Adobe
  Community off that check fails and its run shows as degraded.
- Pages for products that read only other sources do not change.

Everything returns to normal on the first run after the switch is turned back on and the forum
answers again.
- Microsoft's official release-notes pages on learn.microsoft.com are not part of the Learn Q&A
  switch. They keep running.
- The Adobe Community switch also stops the one Premiere release announcement that AUXSAYS reads
  from community.adobe.com.

## Turn a source off

**On the GitHub website:**

1. Open https://github.com/auxchan/auxsays.github.io
2. Go to **Settings > Secrets and variables > Actions**, then open the **Variables** tab.
3. Click **New repository variable**.
4. For **Name**, enter the switch name from the table above. For **Value**, enter `true`.
5. Click **Add variable**.

**Or with one command:**

```
gh variable set AUXSAYS_SOURCE_OFF_MICROSOFT_LEARN_QNA --body true -R auxchan/auxsays.github.io
gh variable set AUXSAYS_SOURCE_OFF_ADOBE_COMMUNITY --body true -R auxchan/auxsays.github.io
gh variable set AUXSAYS_SOURCE_OFF_TECH_COMMUNITY --body true -R auxchan/auxsays.github.io
```

Run only the line for the source you want to stop.

The switch takes effect at the next scheduled run, which is at most about 6 hours away. You
don't need to do anything else. A run that has already started finishes as it began.

## Turn a source back on

**On the GitHub website:** go to the same **Variables** tab, find the switch, and delete it (or
change its value to `false`).

**Or with one command:**

```
gh variable delete AUXSAYS_SOURCE_OFF_MICROSOFT_LEARN_QNA -R auxchan/auxsays.github.io
gh variable delete AUXSAYS_SOURCE_OFF_ADOBE_COMMUNITY -R auxchan/auxsays.github.io
gh variable delete AUXSAYS_SOURCE_OFF_TECH_COMMUNITY -R auxchan/auxsays.github.io
```

## Check that it worked

After the next run of **Patch Evidence Collection** (on the repository's **Actions** tab):

1. **The run log.** Open the run, then the **collect** job. Under **Collect patch evidence**, look
   for a line like:

   `Source switched off: Adobe Community is switched off by the owner (AUXSAYS_SOURCE_OFF_ADOBE_COMMUNITY); no request will be made to it this run.`

   The same line appears in the **powerpoint-orchestrated** job (for Learn Q&A and Tech Community)
   and in the **AUXSAYS Patch Ingestion** run (for Adobe Community). On the run's summary page it
   also shows as a notice.

2. **The health file.** In `auxsays/_data/evidence_method_health.yml`, the source's rows show
   `status: disabled`, `blocked_reason: switched_off_by_owner` and a `last_run` time from that run.
   The rows to look for:

   | Source | `method_id` in its rows |
   |---|---|
   | Learn Q&A | `learn_qna_search_rss`, `learn_qna_powerpoint_tags`, `learn_qna_segment_context`, `open_web_discovery` |
   | Adobe Community | `adobe_community_algolia_search` and `adobe_community_search` (Acrobat Reader, Acrobat Pro, Premiere Pro); `adobe_community_bug_tab_index`, `adobe_community_known_url_recheck` (Premiere Pro) |
   | Tech Community | `techcommunity_windows_sitemap`, `tech_community_discussions` |

If the line is missing, check that the variable name is spelled exactly as in the table and that its
value is `true`.

## For maintainers

The switch is read in `auxsays/scripts/lib/source_off_switch.py`. The collection workflows
(`obs-evidence-collection.yml`, `patch-ingest.yml`) pass the three variables from `vars.*` at
workflow level. The suite `auxsays/scripts/tests/test_source_off_switch.py` proves that a
switched-off source gets no requests, that its rows are refreshed as disabled, that stored data is
unchanged and that the other sources keep running.
