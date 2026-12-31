---
name: publish
description: Publish the User Guides and Dev Guides in /docs to a self-hosted Open Agent Artifacts server, by script, with no model. Each business system has a page there, with the User Guides and the Dev Guides of its services below it; everyone who is signed in can read both. A workspace also gets a page above all services of each system. Publishes what is on the main branch; other text only when you agree, with a warning on each page. Run in a repo, or in a workspace folder for all its repos. The first run asks for the business system. Pass the server's address on that run.
argument-hint: "[server-url]"
disable-model-invocation: true
model: haiku
---

# Publish the guides

Arguments: `$ARGUMENTS`

`PUBLISH` = `python3 "<this skill's base directory>/../../shared/scripts/publish.py"`. On Windows without `python3`, use `py -3`.

Run `PUBLISH` from the folder the user is in, with `--server <url>` when the arguments hold a URL. It builds every guide, publishes the ones that changed, and prints one JSON action. Building many apps can take some minutes: give the command a timeout of 10 minutes. Don't read the guides or the scripts: the output has all you need. Never ask for a password or a token in this conversation.

## Actions

- **`ask_server`** → ask for the address of the Open Agent Artifacts server, then run again with `--server <url>`.
- **`ask_system`** → ask which business system the services in `repos` belong to, with AskUserQuestion. Offer the names in `systems` (they are on the server already) and let the user type another one; never make up a name. Several repos → ask first whether all belong to one system. Then run again with the options in `again_with` and `--system "<name>"` for all of them, or `--system "<repo>=<name>"` for each one.
- **`login`** → the token must not pass through this conversation. Ask the user to run `command` in their own terminal, to enter the token of their agent account there (an administrator of the server makes it), and to say when it's done. Then run again with the options in `again_with`.
- **`stop`** → show `say` and stop.
- **`done`** → handle the lists below, then report.

## Lists in `done`

- **`unmerged`**: the text of these apps isn't on the main branch, so they were not published. Ask with one AskUserQuestion whether to publish them now, with a visible warning on each page (it replaces the approved text for every reader), or after the merge. Now → run again with `--unmerged <app>` for each app they chose.
- **`behind`**: the main branch has newer text of these apps. Tell the user to pull, and to run it again.
- **`title_taken`**: a guide with this title exists, and it wasn't published from this repo (`from`: the repo it came from). The repo was moved or renamed → ask the user, then run again with `--take-over <app>`: its address, comments and versions stay. It's another app → that guide must get another title first. More than one URL → the user deletes the ones that are wrong on the server.
- **`failed`**: show the reasons. The published guide stays as it was. A problem on a page: correct the draft, or run `/app-docs:update`.
- **`overview_waits_for`**: for each system, the page above all its services is published when these are.
- **`overview_incomplete`**: the published page above all services of a system covers services that this folder doesn't have (`missing_here`), so it was left alone. Tell the user to clone them into the folder.

Pass `--unmerged` and `--take-over` only for apps the user agreed to in this conversation, and `--system "<repo>=<name>"` for a repo that has a system already only when the user says that it belongs to another one.

## Report

The guides in `published`, with their URLs, and which are new; how many are unchanged; what failed and what waits for a decision; `skipped` with the reasons. `commit` isn't empty → remind the user to commit these files, so that colleagues publish to the same server and system.
