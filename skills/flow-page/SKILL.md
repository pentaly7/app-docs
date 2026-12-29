---
name: flow-page
description: Write the HTML guide pages of one flow of an app that app-docs already documented, one page for operators (Bahasa Indonesia) and one for developers (English), each with the full flow as an interactive archify diagram. Checked against the code by a fresh-context reviewer. Leaves the existing guides as they are.
argument-hint: "<app> <flow-id>"
disable-model-invocation: true
model: sonnet
---

# Write the pages of one flow

Arguments: `$ARGUMENTS`

`TOOL` = `python3 <this skill's base directory>/../../shared/scripts/docs_tool.py` (on Windows without `python3`, `py -3`). `SHARED` = the absolute path of `<this skill's base directory>/../../shared`. `REPO` = `git rev-parse --show-toplevel`. `STATE` = `docs/.docgen/apps/<app>.json`. End every shell command with `< /dev/null`.

The user asked for these pages, so don't ask for approval. Commit nothing.

## Steps

1. **Check.** Stop, and tell the user why, when:
   - `STATE` doesn't exist: `/app-docs:generate` must document the app first. Name the apps in `docs/.docgen/apps/`.
   - `docs/.docgen/.work/run.json` exists and has no `finished`: a generate or update run isn't complete, and step 2 would delete its briefs.
   - `python3 SHARED/scripts/setup_check.py archify` reports a problem: show what it says.
   - No flow id was given, or `STATE` has no such flow: show its flow ids with their labels.

2. **Brief.** `TOOL briefs --repo REPO --app-state STATE --flows <flow-id>`. `briefs` is empty: the flow is only a row of the flow index and gets no page. `short_only` is true: the flow belongs on the page "Other flows", which this version can't write yet. Stop in both cases.

3. **Write.** Launch one agent, `flow-page-writer` (or `app-docs:flow-page-writer`, as the list shows it):

   ```
   Repo root: REPO
   Shared folder: SHARED
   App: <app>
   Flow: <flow-id>
   Brief: <path from step 2>
   ```

4. **Check the build.** `TOOL pages --repo REPO --app <app> --only <flow-id>`. `open` must name two pages, user and dev. A page is missing, or `problems` isn't empty: give that back to a `flow-page-writer`, once. Still not right: show it and stop.

5. **Review.** Launch `goldfish-reviewer` with the same five lines, and these. Don't give it the writer's summary.

   ```
   Mode: page
   Drafts: docs/<app>/pages/user/<flow-id>.archify.md, docs/<app>/pages/dev/<flow-id>.archify.md, and those of its parts
   Write findings to: docs/.docgen/.work/review/<app>-<flow-id>-page.json
   ```

6. **Correct.** Findings: launch `flow-page-writer` with the lines of step 3 and `Findings: <that path>`. Then do step 4 again.

7. **Report.** The two paths in `open`, as absolute paths, to open in a browser. The number of findings by severity, and those that the writer rejected, with the reason. What the code didn't settle. Say that links to the other pages work only after those pages exist, and that nothing is committed.
