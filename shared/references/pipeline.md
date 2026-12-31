# Pipeline (shared by `generate` and `update`)

You are the orchestrator. `pipeline.py` decides everything: which app needs what, every script step between agents, the checks on each agent's output, resume after an interruption, and the final report. You launch the agents it asks for, ask the user its questions, and print its report. That keeps your context and your turns small, and it means no step can be skipped by mistake.

## Contents
1. Running it
2. Actions
3. Rules
4. What the script does (for maintainers)
5. Jobs and steps
6. Checks between agents
7. Workspaces
8. The workspace file

---

## 1. Running it

`PIPE` = `python3 <this skill's base directory>/../../shared/scripts/pipeline.py`. Run it from the folder the user is in, with no `cd`. On Windows without `python3`, use `py -3`; the commands the script gives you afterwards already have the right Python.

```
PIPE start --command <generate|update> [--fsm] [--max-apps N] [--restart [app,app]] [--unattended]
```

- `--fsm`: the arguments contain `fsm`. It's remembered per app for later runs.
- `--max-apps N`: the arguments contain a number of apps (`max-apps 4`, `4 apps`). Without it, every app that needs work is started.
- `--restart`: the arguments contain `restart`, with app ids behind it when only those are meant (`restart billing,wallet` → `--restart billing,wallet`). These apps' docs are written again from zero.
- `--unattended`: nobody can answer (a scheduled run). Every question takes its safe default.

`start` resumes an unfinished run of the same command instead of starting a new one. Every command prints one JSON **action**.

## 2. Actions

| `action` | What you do |
|---|---|
| `ask` | AskUserQuestion with every question in `questions` (`header`, `question`, `options` with `label` and `description`), at most 4 per call, so as few calls as that allows. Then one `PIPE answer '<id>=<value>' …` with every answer: the chosen option's `value`, or, when the user typed their own answer, that text. An option with `"text": true` needs text: ask for it in chat and send the text as the value, never the option's own value. Quote each pair for the shell. |
| `classify` | For each repo, decide which `candidates` are apps, by `rules`. Then `PIPE apps --json '{"<repo>": [{"path": "…", "id": "…", "kind": "…"}]}'`. |
| `agents` | Launch every task in `launch` with the Agent tool, all in **one message**: `subagent_type` as given (if the list shows plugin agents as `app-docs:<name>`, use that form), `description` and `prompt` exactly as given, in the background. Launch nothing else. |
| `wait` | Agents in `running` are still working. Wait for their completion notices. |
| `stop` | Tell the user the `say` text, and stop. |
| `done` | Print `say` exactly as it is, and stop. |

When an agent's completion notice arrives: `PIPE done --task <id>` (list every task that finished: `--task a --task b`). If an agent ended in an error rather than a summary: `PIPE done --failed <id> --error "<one line>"`. The result is the next action.

Mid-run questions come from apps that need the dev (§5): which flows are full, chunks, the review after a chunk, the data tables, stored procedures, and the agents' own questions. Agents may still be running in the background meanwhile: ask, answer, and go on with the next action as usual.
- **Review questions:** tell the user which files to read, and wait for them; the run waits too. "Notes in file" means they wrote notes in the file the question names.
- **The deployment questions** come first, before any agent of an app starts. Operators run these commands in production: never write, correct or complete an answer yourself. A long answer, or one with quotes or `$`: write it unchanged to a file `docs/.docgen/.work/answers/<any name>.txt` and answer `'<id>=@<path of the file>'`. That works for every question.
- **A pasted procedure source:** write it to `docs/.docgen/.work/procedures/<app-id>/<procedure name>.sql` and answer with that path. It's read once and deleted after the data step.

## 3. Rules

- Don't read application code, and don't open the agents' output files. Agents read code in their own context; the script checks their output.
- Don't run `docs_tool.py` yourself, and don't edit `docs/`, `state.json` or the run file. The script does all of that, in order.
- Don't pass one agent's summary to another, above all not to a reviewer: its value is that it starts fresh. You don't need to read the summaries closely either.
- Wait for every agent. Never stop or cancel one, and never launch a task twice. Taking a long time is normal.
- Lost track (the conversation was compacted, a command failed halfway)? `PIPE next` prints the current action without changing anything.
- Don't commit, push or publish.

## 4. What the script does (for maintainers)

`start`, for every repo of the run (one repo, or a workspace: §7):
1. `docs_tool.py meta`; warnings for a missing `origin` remote, an unpushed HEAD, a repo on a Windows drive under WSL.
2. `docs/.docgen/.gitignore` with `.work/`.
3. The skill humanizer-indonesia (the plugin's fallback rules when it's missing; `skill-pin` reports a changed one), and archify, which builds the pages (`setup_check.py` tries it: missing → the run stops before any agent, also when unattended).
4. The code parser (tree-sitter), when a repo has Go or Java code: missing → stop with the install command, or continue without an index when unattended.
5. Planning (§5): new apps to classify, `drift`, apps to start again, and the jobs of each app.
6. Questions, asked once for the whole run: uncommitted changes, starting apps again from zero and converting Markdown guides (both with the token estimate), and apps left mid-run by 2.x. Unattended defaults: continue, not now (yes when `--restart` was given), not now, stop.

Then `next` advances every app as far as script steps go, queues agent tasks, and launches up to **3 at a time** across all repos, in run order. More at once doesn't use fewer tokens; it only reaches a usage limit sooner, with more work cut off when it does.

Recovery: a task still `running` when `start` runs again (the session ended, a usage limit hit) is checked on disk. A flow agent whose fragment `state.json` exists finished; flows still missing get a new brief with only those flows. A reviewer whose result file is complete finished. Other agents are launched again and pick up their own partial work. A failed app resumes at the step that failed.

## 5. Jobs and steps

Each app gets a queue of jobs, stored in `state.json → apps.<id>` (`job`, `step`, `jobs`, `flows_todo`, `flows_done`, `job_started`), so a cut-off run resumes at the same step. `stage` is `pending`, `working`, `failed` or `done`.

| Job | When | Steps |
|---|---|---|
| `fresh` | new app; with `restart`: a documented app that starts again | app (`app`) → pick → per chunk: flows (`flow`) or data → assemble → review → fix → recheck → devreview → devfix → humanize → finish |
| `update` | drift, a page that is missing, FSM newly enabled, or Markdown guides to convert | check → app (`update`, only when the start page or the list of flows is stale) → pick → per chunk: flows (stale or new ones, and ones whose level changed) or data (when its section is stale) → … as fresh |

There are no upgrade jobs: a newer plugin rule (pages, voice, levels) applies to a section when its code changes and it is rewritten.

**Converting** (`convert.py`). An app of template 4 or 5 has Markdown guides. When the dev agrees, its `update` job starts with `to_pages`: the app keeps its flows, facts, answers and flow choices; its guides become `markdown` in the app state; pages that exist already (from `/app-docs:page` of version 4) count as written now; every other page is `missing`, so it is written like a stale one, by an agent that also gets the place of the old text. Hand-written blocks of the Markdown guides go to the pages. The Markdown files stay: when every page is written, the report gives the `git rm` command (`old_files`), and it names the old Docmost pages once (`old_docmost_pages`). An app that isn't converted isn't updated, and the report says so.

**Starting again** (`restart.py`). For the apps named with `restart`, for docs with a template below 4 (asked; until then they aren't updated) and for apps left mid-run by 2.x. The old guides, facts and app state are set aside in `.work/restart/<app>/`, and a `fresh` job writes new ones without reading them. Kept: the dev's answers (their file isn't touched), `app-docs:keep` blocks, the facts file's `manual` part, `flow_pick`, and flow ids (same label, same id). A block whose section doesn't exist any more moves to the end of the start page; this also holds for a normal update.

**What scripts record.** Agents write text, flows and `files`. After them the script writes the rest (`record_sections`): commit, branch, date, author and dependent files of each section that was written or checked. The build links every plain `path:line` in the Dev Guide to the section's commit. Before an agent rewrites a section, `move_references` moves its line numbers to where that code is now.

**Pick.** After the app agent: its questions for the dev (a real answer sends it back once, with the answers, to fix the inventory), then, for an app with more than 10 flows, which flows are full (`fresh` jobs; with a saved `flow_pick`, only new flows are asked about), whether to save the choice, and, when the flows cost more than about 1M tokens in more than one group, whether to work in chunks. Unattended: the rule's list, not saved, no chunks. `docs_tool.py flow-pick` makes the guides match.

**Levels.** `flow_levels.py` gives every flow its level from the `effects` that the app agent stated (conventions §9): full (at most 15 by the rule), short, or list (on the page of a similar flow). On an update, flows keep their level and only new flows get one. The scripts own `level`: what an agent writes there is undone. Every flow of the first two levels has a page with a sequence diagram and a flow diagram in each guide. Docs from before 7.1 don't have all of them: such a flow counts as a missing section, so the next update writes what is missing (`missing_diagrams` in the brief). The report names risky flows that have a short page.

**Chunks.** A job's flows are one chunk, or with chunks one per flow group; the data section is always its own last chunk. Each chunk runs flows (or data) → assemble → review (scoped to that chunk) → fix → recheck → devreview → devfix, then the next chunk starts. Humanize and finish run once, after the last chunk. Publish only takes `done` apps, so a guide that is part-way through its chunks is never published.

**Devreview.** After a chunk: the agents' questions, and with chunks (and always for the data chunk) the dev's review: approve, notes typed, or notes in `docs/.docgen/review/<app>-<chunk>.md`. Answers are saved to `docs/.docgen/answers/<app>.json`; notes and answers go to the doc-fixer (devfix) before the next chunk; the notes file is deleted after. Unattended: approved, questions left for later, both in the report.

**Data.** The data agent lists the tables the app uses and the stored procedures it calls (`.work/data-<app>-tables.json`); the dev confirms the master and config tables and gives procedure sources or continues without; the agent writes `.work/data/<app>/`; `data-assemble` masks card numbers, merges `data` into the facts, and a script makes a page per table. No tables → no writer, and the page says so.

**Scope.** Before each job the script hashes every section's text. Review and humanizer scope is the sections whose text the job changed (the whole guide for `fresh`). An empty scope skips review, fix and humanizer.

**What an update rewrites.** Three filters, the cheapest first:
1. `drift` (`code_change.py`, no model). A file in a section's `files` changed: for Go and Java it compares functions, without comments, formatting and imports, against the version the section was written for (git blobs). A flow is touched by a change in a function that it can reach (`CodeIndex.reached`) or that its section cites, by code outside functions, and by a deleted function. The start page is touched by any function of its files. Other files are compared as a whole. Changed code that no flow reaches goes to `app-flow`, the list of flows. New entry points in added files, and flows whose entry is gone, make `app-flow` stale without a check, so the app agent runs.
2. The `check` step: change-checker (Sonnet) reads only the diffs and those sections, and says which are still right, with a reason (in the report). For these the script records `checked` (the file versions they are right for), so the same change isn't checked again. No answer, or more than 400 changed lines, means a rewrite.
3. Only the rest is rewritten and reviewed.

**Review.** `review_rules.py` gives each section to a reviewer: full flows and the data guide to goldfish-reviewer (Opus), the rest to section-reviewer (Sonnet), at most 20 sections each. The two guides' pages of a flow go to the same reviewer. Each reviewer gets a plan (`.work/review/<app>/`) with the lines of its sections and the code behind each flow. Sections where Sonnet has a `high` finding go to Opus once more, and its findings replace Sonnet's high ones.

**Recheck.** After the fix, Opus checks only the `high` findings. Still wrong → one more fix and check of those. Still wrong after that → `open_errors` in the app state: a warning at the top of the section on the page, a line in the report, and in the data guide the SQL of the wrong change is left out. `docs_tool.py close-error` takes a warning away after a correction by hand; a later review of the rewritten section does it too.

**Code index.** `code_index.py` reads the Go and Java syntax trees (seconds, no model). The app agent and the data agent get the overview (`.work/index/<app>.md`: entry points, selections, tables); each flow in a brief gets `code`, the line ranges behind its entry in call order. By hand: `code_index.py show --repo <repo>`, `code_index.py trace --repo <repo> <file>:<line>`. A new way to register entry points goes into `code_java.py` or `code_go.py` (syntax), or `entries()` in `code_index.py` (meaning), with an example in `tests/fixtures/`.

**Reading lists.** The script puts each writing agent's reading list in its prompt (`reading_list` in pipeline.py).

## 6. Checks between agents

- **Keep blocks:** `keep-snapshot` before the first agent touches an app in a run; `keep-restore` after every agent that writes the guides, and after assemble. Restored blocks are reported: an agent that drops them needs its prompt checked.
- **Agent output:** app-documenter must leave a readable app state with flows, and the start page of both guides. A flow is done only when its fragment `state.json` exists. A reviewer must leave a findings (or results) file. Anything missing fails the app at that step, or, for flows, is reported: a flow without a page stays `missing`, so the next update writes it.
- **Assemble:** checks that each flow has its pages with both diagrams, takes its old section off the page `other-flows` of older docs, and puts the facts and corrections into the facts file and the app state; `--refresh-owners` once per run (the owners snapshot), then a facts snapshot (`draft`).
- **Fix:** `facts-diff` against the draft. Fixes may change facts, so this is reported, not blocked ("Fix changed facts").
- **Humanizer:** `humanize-plan` (nothing to polish → no agent), a facts snapshot, the agent, then `facts-diff --only op --strict`. Any change gets one more humanizer pass with the `changes` list ("put back exactly these facts"); still changed → `humanizer-fact-changed` in the report. Never a loop.
- **Finish:** `validate` builds the HTML pages into `.work/` and checks the facts. What stops the build goes to the doc-fixer once. Then `stamp`. What is left doesn't block: it goes in the report with the review counts, open errors, fact changes, guide mismatches and restored keep blocks, and a guide with a problem keeps its last good build.
- **Report:** one block per app, failures first, then `usage-spend` since the run started: cache reads, cache writes and other input per model, and the main session's model. Transcripts don't hold output tokens, so the report points at `/usage` for those.

## 7. Workspaces

Run from a folder that isn't inside a git repo, and every git repo one or two folders below it is part of the run (`parent/svc-a/`, `parent/group/svc-b/`). Inside a repo the search stops, so its nested clones and submodules aren't separate repos. Dependency folders (`vendor/`, `node_modules/`, …) and hidden folders are skipped. Run from inside a repo, it's a single-repo run, even when that repo is part of a workspace.

Repos run **callees first**: a service another one calls is documented before it, so the caller's agent can read about it. The calls are guessed from config files (other repos' names in base URLs, env keys like `WALLET_SVC_URL`, compose service names). Agents get the names of all other apps (conventions §12).

`--max-apps N` starts at most N apps that need work, in run order; apps already in progress count first. The rest are listed as not started.

**The Data Guide.** At the end of a workspace run, `docs_tool.py data-guide` writes `<parent>/data-guide.md` from every service's `data` facts: one entry per table, every service that reads it, "Tidak konsisten" where they disagree. It's rebuilt by every workspace run, never by a single-repo run, and it isn't in any repo: the report says where it is. `/app-docs:publish` doesn't publish it: the page above all services lists the shared tables, and each service has a page per table.

## 8. The workspace file

`<parent>/.app-docs-workspace.json`, not committed anywhere (the parent folder isn't a repo):

```json
{
  "repos": [{"path": "db-service"}, {"path": "group/wallet"}, {"path": "shop"}],
  "calls": {"shop": ["wallet"], "wallet": ["db-service"], "db-service": []},
  "calls_source": "guessed"
}
```

- `repos`: in run order, rewritten on every run.
- `calls`: guessed again on every run. To fix a wrong guess, edit it and set `"calls_source": "manual"`; the script then keeps it.
- `publish`: `{"server"}`, where `/app-docs:publish` puts the guides of all repos (state-schema.md).
- The run in progress is kept beside it in `.app-docs-run.json`; for a single repo, in `docs/.docgen/.work/run.json`.
