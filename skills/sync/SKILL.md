---
name: sync
description: One-way sync of the Markdown User Guides in /docs to Docmost (v0.70.0 or later), by script, without a browser. Only for apps that were not converted to HTML pages yet; the Docmost pages of a converted app stay as they are. Each app's page is its User Guide; split guides hang their pages under it. The Dev Guide stays in GitLab. Pages are created the first time and updated in place later, so URLs stay stable. Run in a repo, or in a workspace folder to sync every repo. Pass the Docmost space or parent-page URL on the first run; it's saved for later runs.
argument-hint: "[docmost-url]"
disable-model-invocation: true
model: haiku
---

# Sync User Guides to Docmost

Arguments: `$ARGUMENTS`

`SYNC` = `python3 "<this skill's base directory>/../../shared/scripts/sync.py"`. On Windows without `python3`, use `py -3`.

Run `SYNC` from the folder the user is in, with `--root-url <url>` when the arguments hold a URL. It publishes every new or changed page of every repo there, and prints one JSON action. Don't read the guides or the scripts: the output has all you need. Never ask for the Docmost password in this conversation.

## Actions

- **`ask_root_url`** → ask for the URL of the Docmost space or parent page (`http://host/s/<space>`), then run again with `--root-url`.
- **`login`** → the password must not pass through this conversation. Ask the user to run `command` in their own terminal and say when it's done, then run `SYNC` again.
- **`stop`** → show `say` and stop.
- **`done`** → handle the lists below, then report.

## Lists in `done`

- **`newer_in_docmost`**: the page was written from commits or services (`missing_here`) that this checkout doesn't have, so publishing would lose text. Tell the user to pull `main`, or to clone the missing services into the workspace folder. They still want this version → run again with `--overwrite <url>` for each page they name.
- **`title_taken`**: a page with this title is already under the same parent, and sync didn't write it. Tell the user to rename or move it. Only if they say that its content can go: `--overwrite <url>`.
- **`orphans`**: pages whose document no longer exists. Ask with one AskUserQuestion, showing each URL. `other_pages_below` isn't empty → say that those pages, which sync didn't write, go to the trash too. Yes → run again with `--trash <url>` for each page they chose. Docmost can restore a page from its trash.
- **`failed`**: show each reason. The next run tries these pages again.

Pass `--overwrite` and `--trash` only for URLs the user agreed to in this conversation.

## Report

Pages created and updated, with their URLs; how many are unchanged; what failed and what waits for a decision; `skipped` with the reasons; `links_pending` above 0 → those links are plain text until their target page is published.

- `commit` isn't empty → remind the user to commit these files. They hold the page addresses, so other computers update the same pages.
- First sync of a repo → say once that each sync replaces whole page bodies: edits and inline comments made in Docmost are lost. Notes belong in their own Docmost pages, or in a merge request on the markdown.
