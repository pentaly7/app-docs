---
name: page
description: Write one page of the HTML guides of an app that app-docs already documented, for operators (Bahasa Indonesia) and for developers (English). The page is a flow, the start page (index), or the page with the short flows (other-flows). Without a page, build both guides from the pages that exist and say what is missing. Leaves the Markdown guides as they are.
argument-hint: "<app> [<flow-id>|index|other-flows]"
disable-model-invocation: true
model: sonnet
---

# Write a page of the HTML guides

Arguments: `$ARGUMENTS`

`TOOL` = `python3 <this skill's base directory>/../../shared/scripts/docs_tool.py` (on Windows without `python3`, `py -3`). `SHARED` = the absolute path of `<this skill's base directory>/../../shared`. `REPO` = `git rev-parse --show-toplevel`. `STATE` = `docs/.docgen/apps/<app>.json`. End every shell command with `< /dev/null`.

The user asked for the page, so don't ask for approval. Commit nothing.

## Steps

1. **Check.** Stop, and tell the user why, when:
   - `STATE` doesn't exist: `/app-docs:generate` must document the app first. Name the apps in `docs/.docgen/apps/`.
   - `docs/.docgen/.work/run.json` exists and has no `finished`: a generate or update run isn't complete, and step 2 would delete its briefs.
   - `python3 SHARED/scripts/setup_check.py archify` reports a problem: show what it says.
   - The page is not `index`, not `other-flows`, and not a flow in `STATE`: show the flow ids with their labels.

   No page was given: go to "Build the guides".

2. **Brief.** Not for `index`. `TOOL briefs --repo REPO --app-state STATE`, with `--flows <flow-id>` for a flow. For a flow, `briefs` is empty: it is only a row of the flow index and gets no page. `short_only` is true: it belongs on `other-flows`. Stop in both cases, and say so.

3. **Write.** Launch one agent, `page-writer` (or `app-docs:page-writer`, as the list shows it):

   ```
   Repo root: REPO
   Shared folder: SHARED
   App: <app>
   Page: <page>
   Briefs: <paths from step 2, or none>
   ```

4. **Check the build.** `TOOL pages --repo REPO --app <app> --only <page>`. `open` must name two pages, user and dev. A page is missing, or `problems` isn't empty: give that back to a `page-writer`, once. Still not right: show it and stop.

5. **Review.** Launch `goldfish-reviewer` with the same five lines, and these. For `index` and `other-flows`, launch it with the model `sonnet`: only a full flow needs Opus. Don't give it the writer's summary.

   ```
   Mode: page
   Drafts: docs/<app>/pages/user/<page>.archify.md, docs/<app>/pages/dev/<page>.archify.md, and those of its parts
   Write findings to: docs/.docgen/.work/review/<app>-<page>-page.json
   ```

6. **Correct.** Findings: launch `page-writer` with the lines of step 3 and `Findings: <that path>`. Then do step 4 again.

7. **Report.** The two paths in `open`, as absolute paths, to open in a browser. The number of findings by severity, and those that the writer rejected, with the reason. Facts to correct, and what the code didn't settle. Then build the guides.

## Build the guides

Needs the start page: without `docs/<app>/pages/user/index.archify.md`, say that `/app-docs:page <app> index` writes it, and stop.

`TOOL pages --repo REPO --app <app>`. It builds every page, adds the tables and the data pages from the facts, and checks every link.
- `problems`: a link to a page that doesn't exist yet is normal while pages are missing. Name the page to write. Show the other problems as they are.
- `flows_without_page`: name them, with the command that writes each one.
- `open`: the two start pages. Say that nothing is committed.
