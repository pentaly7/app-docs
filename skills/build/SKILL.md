---
name: build
description: Build the HTML pages of the app-docs guides from the drafts in /docs, by script, with no model. For after a git pull, or after somebody changed a draft or the facts file by hand. Says which pages to open, and names every problem with its line.
argument-hint: "[app]"
disable-model-invocation: true
model: haiku
---

# Build the pages of the guides

Arguments: `$ARGUMENTS`

`TOOL` = `python3 <this skill's base directory>/../../shared/scripts/docs_tool.py` (on Windows without `python3`, `py -3`). `REPO` = `git rev-parse --show-toplevel`. End every shell command with `< /dev/null`.

1. No app in the arguments: take every app that has a folder `docs/<app>/pages/`. There is none: tell the user that `/app-docs:generate` writes the guides, and stop.
2. For each app: `TOOL pages --repo REPO --app <app>`.
3. Report, per app:
   - `open`: the two start pages, as absolute paths, to open in a browser.
   - `problems`: show each one as it is. A guide with a problem keeps its last good build.
   - `flows_without_page`: name them. The next `/app-docs:update` writes them.

Don't correct the drafts, unless the user asks for it. The built pages aren't committed: the drafts are.
