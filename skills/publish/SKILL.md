---
name: publish
description: Publish the User Guides and Dev Guides in /docs to a self-hosted artifact-site server, by script, with no model. Each app gets two sites - the User Guide for everyone who is signed in, the Dev Guide only for the developers' team - and a workspace also gets a page above all services. Publishes what is on the main branch; other text only when you agree, with a warning on each page. Run in a repo, or in a workspace folder for all its repos. Pass the server's address on the first run.
argument-hint: "[server-url]"
disable-model-invocation: true
model: haiku
---

# Publish the guides

Arguments: `$ARGUMENTS`

`PUBLISH` = `python3 "<this skill's base directory>/../../shared/scripts/publish.py"`. On Windows without `python3`, use `py -3`.

Run `PUBLISH` from the folder the user is in, with `--server <url>` when the arguments hold a URL. It builds every guide, publishes the ones that changed, and prints one JSON action. Building many apps can take some minutes: give the command a timeout of 10 minutes. Don't read the guides or the scripts: the output has all you need. Never ask for a password or a token in this conversation.

## Actions

- **`ask_server`** → ask for the address of the artifact-site server, then run again with `--server <url>`.
- **`login`** → ask the user to run `command` in their own terminal, to allow this computer in the browser, and to say when it's done. Then run again with the options in `again_with`.
- **`ask_team`** → ask with AskUserQuestion which of `teams` is the developers' team. Its members can read the Dev Guides and publish. Then run again with the options in `again_with` and `--team <name>`.
- **`stop`** → show `say` and stop.
- **`done`** → handle the lists below, then report.

## Lists in `done`

- **`unmerged`**: the text of these apps isn't on the main branch, so they were not published. Ask with one AskUserQuestion whether to publish them now, with a visible warning on each page (it replaces the approved text for every reader), or after the merge. Now → run again with `--unmerged <app>` for each app they chose.
- **`behind`**: the main branch has newer text of these apps. Tell the user to pull, and to run it again.
- **`title_taken`**: a site with this title exists, and it wasn't published from this repo (`from`: the repo it came from). The repo was moved or renamed → ask the user, then run again with `--take-over <app>`: its address, comments and versions stay. It's another app → its site must get another title first. More than one URL → the user deletes the ones that are wrong on the server.
- **`failed`**: show the reasons. The published guide stays as it was. A problem on a page: correct the draft, or run `/app-docs:update`.
- **`workspace_waits_for`**: the page above all services is published when these are.
- **`workspace_incomplete`**: the published page above all services covers services that this folder doesn't have (`missing_here`), so it was left alone. Tell the user to clone them into the folder.

Pass `--unmerged` and `--take-over` only for apps the user agreed to in this conversation.

## Report

The guides in `published`, with their URLs, and which are new; how many are unchanged; what failed and what waits for a decision; `skipped` with the reasons. `commit` isn't empty → remind the user to commit these files, so that colleagues publish to the same server and team.
