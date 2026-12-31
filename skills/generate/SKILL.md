---
name: generate
description: Generate or refresh the Dev Guide (English) and User Guide (Bahasa Indonesia), as HTML pages with interactive diagrams, for every app in the current git repository, or in every repository of a workspace folder (repos one or two folders below), writing to each repo's /docs. Fresh docs for undocumented apps, a drift update for documented ones, Markdown guides of an older version converted to pages, docs written again from zero with "restart", and resume after an interrupted run. The User Guide is humanized with the humanizer-indonesia skill. Add "fsm" to detect and document state machines (remembered for later runs), "max-apps N" to start at most N apps in this run, and "restart" (with app ids for only some) to write documented apps again from zero.
argument-hint: "[fsm] [max-apps N] [restart [app,app]]"
disable-model-invocation: true
model: sonnet
---

# Generate app docs

Arguments: `$ARGUMENTS`

This is the main command. It works out what each app needs, so running it again is always safe:

| Situation | What happens |
|---|---|
| No `docs/.docgen/state.json` | Detect apps (you confirm which candidates are apps) → fresh docs for all |
| App left unfinished by an earlier run | Resume at the step it stopped |
| App `done`, but its code changed since its sections' commits | Update the stale sections |
| New app found in the repo | Fresh docs for it |
| An app whose guides are Markdown files (written by version 4 or older) | Ask first, with a token estimate. Yes → its pages are written from the old text and the code; pages that exist already are kept, and the report says which old files you can delete. No → its guides stay as they are and aren't updated |
| `restart` in the arguments, or docs too old to update (before 2.10) | Ask first, with a token estimate. Yes → written again from zero; hand-written text, answers and flow choices are kept. No → they stay as they are |
| An app with more than 10 flows | You pick which flows get a full page that Opus reviews (the plugin's rule, all, or patterns such as `0200/*`), and can save the choice. The others get a smaller page with the same two diagrams. With many pages to write, you can work in chunks: one flow group at a time, each reviewed by an agent and then by you |
| Every app | A data guide in the User Guide: the master and config tables you confirm, one page per table, with SQL to add, change, delete and deactivate rows |
| An app that nobody answered the deployment questions for | Asks how it gets to production, before its agents start. Both guides show the answers |
| An agent can't tell something from the code | It asks you at the next stop; your answers are kept in `docs/.docgen/answers/` |
| Run from a folder of repos (a workspace) | All of the above for every repo, callees first, in one run, plus one Data Guide page for all services in the folder |
| Everything up to date | Say so and stop |

## Steps

1. Read `<this skill's base directory>/../../shared/references/pipeline.md` §1–3, and nothing else from references.
2. Run `PIPE start --command generate` with the flags the arguments call for (pipeline §1).
3. Act on each action as pipeline §2 says, until `done` or `stop`.

The user already asked for the run, so don't ask for approval before starting. The run itself asks questions on the way (pipeline §2): answer them through the user, never on their behalf.
