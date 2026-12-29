# app-docs

A Claude Code plugin that writes and maintains two documents for every app in a repository, or in every repository of a workspace folder:

- **Dev Guide**: software-engineering English, with a GitLab permalink (`path:line`, pinned to the commit the text was written from) for every process. Sections: what the app is, structure, setup, startup, app flow, data flow, dev notes, glossary.
- **User Guide** (for operators): titled in English, written in semiformal Bahasa Indonesia (no slang, no "Anda"/"kamu", tech terms in English), humanized with humanizer-indonesia as the last step, no code references. Sections: setup, cara aplikasi bekerja, app flow, data flow, troubleshooting, log message index, alerts and monitoring, owners and escalation, a data guide (SQL to change master and config tables by hand), glossary.

Docs are written to `/docs`, with every table and list rendered by script from one facts file per app, reviewed against the code by fresh-context agents (the Elephant-Goldfish pattern), and checked by a non-LLM validator. The User Guide is synced one-way to Docmost for operators; developers read the Dev Guide in GitLab.

## Commands

| Command | What it does |
|---|---|
| `/app-docs:generate [drawio\|archify] [fsm] [max-apps N] [restart [app,app]]` | Main command. Fresh docs for new apps, drift update for documented ones, docs written again from zero when you ask for it (`restart`), resume after an interrupted run. Run it in a repo, or in a folder of repos (workspace). |
| `/app-docs:update [drawio\|archify] [fsm] [max-apps N]` | Drift report, then fixes only the affected sections of already-documented apps. |
| `/app-docs:sync [docmost-url]` | One-way sync of the User Guides to Docmost, by script: no browser, no page text through the model. In a workspace folder it syncs every repo in one run. The URL is saved after the first run. |
| `/app-docs:readme` | Rewrites each app's `README.md` (and a monorepo root index) by script, with no model, as a condensed copy of its Dev Guide: what it is, tech stack, quick start, configuration, structure diagram, flows, doc links, owners (CODEOWNERS, else recent committers), the commit of its oldest section. Asks first if the Dev Guide is behind `HEAD`; stops if an app has no Dev Guide yet. |
| `/app-docs:page <app> [<flow-id>\|index\|other-flows]` | Trial of the HTML guides: writes one page of the User Guide and of the Dev Guide, from the old guide and the code, and has it reviewed. Without a page, builds both guides from the pages that exist, with the tables and the data pages from the facts file, and says which flows have no page yet. Needs archify (see Requirements). Leaves the Markdown guides as they are. |

Skills this plugin uses:
- **[humanizer-indonesia](https://github.com/adhiprib/humanizer-indonesia)** (dependency, always used): polishes every changed User Guide section, prose and table text in `semiformal` register, with the plugin's own voice preset (`shared/references/voice-operator-docs.md`). If it isn't installed, the plugin warns and uses its fallback rules. Install it with `git clone https://github.com/adhiprib/humanizer-indonesia ~/.claude/skills/humanizer-indonesia`.
- **[draw.io skill](https://github.com/Agents365-ai/drawio-skill)** (optional): add `drawio` to the command, or run the skill first in the same session, to get editable `.drawio.svg` diagrams. Shapes are never placed by hand: agents write a small spec per diagram and the plugin's `shared/scripts/diagram_layout.py` lays it out with **Graphviz**: a straight happy path, side exits for errors, one shared channel for errors that continue, notes on the left, zones for data-flow, numbered circles in sequence diagrams. If the skill, draw.io or Graphviz doesn't work on your computer, the run stops before it starts any agent and tells you how to install what is missing. Without `drawio` in the command, diagrams are colored Mermaid blocks. It uses `disable-model-invocation`, so when you ask for it the plugin reads its `SKILL.md` directly, because subagents can't inherit skills loaded in your session.
- **[archify](https://github.com/tt-a1i/archify)** (optional, a program and not a skill): add `archify` to the command to draw the same specs with archify instead of draw.io. A flow with more than 8 steps on its happy path becomes several linked diagrams. Each diagram gets an `.archify.svg` for the guides, which GitLab and Docmost show like any image, and an interactive HTML page in `docs/.docgen/.work/archify/<app>/`. The pages aren't committed (about 0.9 MB each): draw them again on any computer with `python3 shared/scripts/docs_tool.py diagrams --repo <repo> --mode archify --app <app>`. If something is missing, the run stops first, as with `drawio`. You can't edit an archify drawing by hand: change its spec.

## Diagrams

| Diagram | Where |
|---|---|
| Structure | dev `structure`, operator `how-it-works` |
| Startup flowchart | dev `startup`, operator `how-it-works` |
| Flowchart (every branch, sub-flow files instead of size limits) + sequence diagram | every full flow, both docs (the sequence diagram only when the flow calls another system) |
| Data-flow diagram, with one group per storage type (database, file storage, object storage, cache) | `data-flow`, both docs |
| State diagram per state machine, plus an overview (with `fsm`) | `state-machine`, both docs |

Colored by component kind and outcome, with a legend. Long decision conditions go into a Note beside a short diamond label. Every `.drawio.svg` carries a light and a dark palette and follows the viewer's dark mode, in GitLab and in Docmost. The validator checks that each one exists, is editable, is a single page, is colored and has a legend. An `.archify.svg` has both palettes too; archify checks each drawing in a browser when it is made, and the validator checks that every part of a split flow is in the guide. Full rules: `shared/references/diagrams.md`.

## Install

```bash
claude plugin marketplace add pentaly7/app-docs
claude plugin install app-docs@app-docs
```

## Requirements

- git, Python 3.8+ (the scripts are stdlib-only)
- repos with Go or Java code: Python 3.9+ and the tree-sitter parser. Install it once per computer, in a terminal: `python3 shared/scripts/setup_check.py install`. It goes to `~/.app-docs/`, not into your Python
- draw.io mode: the draw.io skill, the draw.io desktop app and Graphviz
- archify mode: Node 18+, Chrome, Chromium or Edge, and once per computer `python3 shared/scripts/setup_check.py install archify` (a pinned version, in `~/.app-docs/`)
- macOS, Linux, WSL or Windows (Claude Code with Git Bash). Check a computer with `python3 shared/scripts/setup_check.py`, or `setup_check.py drawio` or `setup_check.py archify` for these modes: it tries each program and says how to install what is missing
- sync: Docmost v0.70.0 or later, and a Docmost account with an email and a password (no SSO or MFA). Each developer logs in once per computer, in a terminal: `python3 shared/scripts/sync.py login <docmost-url>`

## Models

| Who | Model | Why |
|---|---|---|
| Your session (the orchestrator) for generate and update | **Sonnet**, set by the skills (`model: sonnet`) | It runs `pipeline.py`, launches agents and prints the report. Opus adds cost and nothing else here. |
| app-documenter, flow-documenter, page-writer, data-documenter, doc-fixer, operator-humanizer | Sonnet | The writing. |
| goldfish-reviewer | **Opus** | The quality check where an error costs money or data: full flows, the data guide, and every serious error once more after its fix. Keep it on Opus. |
| change-checker | Sonnet | On an update: reads only the changed lines and says which sections are still right. |
| section-reviewer | Sonnet | The same check for the other sections. A serious finding sends the section to Opus. |

The skill setting switches the model for the run's turn. If the final report's "Main session model" line says Opus anyway, run `/model sonnet` before the next run.

## Running on Claude Pro

Pro has a usage limit per 5-hour window, and a big run (16 services in one workspace) can reach it.
- Runs use **3 agents at a time**. More at once wouldn't use fewer tokens; it would only reach the limit sooner, with more half-done work cut off when it does.
- `max-apps N` starts at most N apps in a run (`/app-docs:generate max-apps 4`). The rest are listed as not started; the next run continues with them. The default is every app.
- Hitting the limit mid-run is safe. Run the same command again (in a new conversation is fine): finished agents' work is found on disk, and the run resumes at the step each app was at.
- Check where tokens went: type `/usage` in the session for all tokens and the cost per model, agents included. The report shows only the input tokens, because session transcripts don't hold the output.

## Which flows, chunks, and your review

Not every flow (HTTP and gRPC endpoint, consumer, job, ISO 8583 MTI and processing code) needs the same detail. The agent states what each flow does, and a script gives it a level:

| Level | What you get | Which flows |
|---|---|---|
| Full | Steps, flowchart, and a sequence diagram with its story when it calls another system | Moves money, hard to reverse, or calls another system. At most 15 per app, riskiest first |
| Short | Steps, errors, side effects, what to check when it fails. No diagram | Every other flow that changes or decides something |
| List | One row of the flow index | Plain reads, health checks, and flows covered by a similar one |

**Similar flows** share one section: ten "create" endpoints with the same steps on ten tables get one section and a table of what is different in each. Flows with different risks are never put together.

An app with more than 10 flows asks you which are full:
- **Plugin's pick:** the rule above. **All.** Or **patterns**, comma-separated: `payment/*` matches entry paths, `0200/*` an MTI's flows, `POST /v1/*` routes.
- **One more full flow** later: add its id to `apps.<id>.flow_pick.include` in `docs/.docgen/state.json` and run update. The report lists risky flows that have only a short section.
- **Save the choice** and later runs ask only about new flows. It lives in `docs/.docgen/state.json → apps.<id>.flow_pick`: edit it, or delete it to be asked again.
- **Chunks:** when the flow sections cost more than about 1M tokens, the run gives a token estimate and offers chunks: one flow group at a time, each reviewed and then shown to you. Approve it, or give notes (typed, or in `docs/.docgen/review/<app>-<group>.md`); they're applied before the next group starts. A run can span several 5-hour windows this way; run the command again to continue.
- **Questions:** when an agent can't tell something from the code (where an ISO routing table lives, what a status means), it asks you at the next stop. Answers are kept in `docs/.docgen/answers/<app>.json`, so nobody asks twice.

## The data guide

Operators who add a product or change a routing row by hand get a section for it: **Panduan Ubah Data Manual**.
- The data agent finds the tables the app reads but never writes (master and config data) and the stored procedures it calls. You confirm the tables. For each procedure, give its source (a path, or paste it; it's read for this run and never kept), or continue without it.
- Per table: columns (from the DDL when the repo has it, else from the code, unsure types marked "(asumsi)"), the key, value meanings, who reads it, what makes the app see a change (restart, reload, cache time), and SQL to **add, modify, delete and deactivate** a row. Each change comes with a check before, one transaction, a check after, and a rollback.
- Secret columns (ZPK, ZMK, passwords) never get a value or SQL: the guide points to the key process. Card numbers are shown masked (first 6, last 4) everywhere, and the validator fails any that isn't.
- The validator also fails SQL that names a table or column not in the code or the repo's `.sql` files, a change to an existing row that doesn't target it by its key, and a missing rollback.
- Values the code doesn't explain get a placeholder: fill them in `docs/.docgen/facts/<app>.json → manual.values`.
- In a workspace, all services share **one Data Guide** page (`<parent>/data-guide.md`, synced first): a table several services use appears once, with what each needs after a change, and a "Tidak konsisten" note where they disagree.

## Workspaces

Run generate, update or sync from a folder that isn't a repo, and every git repo one or two folders below it is part of the run: `parent/svc-a/`, `parent/group/svc-b/`. A repo's own nested clones and submodules aren't separate repos, and `vendor/`, `node_modules/` and similar folders are skipped. Each repo keeps its own `docs/`.

- **Callees first:** the plugin guesses which service calls which from config files (base URL hosts, keys like `WALLET_URL`) and documents and syncs callees before their callers, so cross-service links work on the first pass. The guess is in `.app-docs-workspace.json` in the parent folder; if it's wrong, edit `calls` and set `"calls_source": "manual"`.
- **Links between services:** in the markdown, a GitLab link to the other repo's guide (it works in GitLab). Sync turns a User Guide link into the other service's Docmost page once that page exists, and plain text until then.
- **Questions once:** uncommitted changes, starting again and the like are asked once for the whole run, not per repo.
- **One sync for all repos:** run `/app-docs:sync` from the parent folder. Links between services, in both directions, are real links after that one run.
- **One Data Guide:** each workspace run rebuilds `<parent>/data-guide.md` from every service's data guide (single-repo runs don't touch it). It isn't in any repo; copy it where you keep things. Sync puts it on one page directly under the root URL.
- **One Docmost address:** the workspace file keeps the root URL for every repo. The workspace file and the run file beside it (`.app-docs-run.json`) aren't committed anywhere.
- A colleague who runs the plugin in their single repo gets a normal single-repo run; links already written stay as they are.

## How a run works

```
generate/update (your session, on Sonnet) → pipeline.py start / done / next → one action at a time
  pipeline.py: meta, migrate, drift, questions (once per run), jobs per app, 3 agents at a time,
               every script step between agents, checks on each agent's output, resume, the report
  └─ per app, per job (fresh, update, data)
       app-documenter (Sonnet)        → app-level sections, facts file, flow inventory, app diagrams
       pick                           → you: its questions, which flows get a full section, chunks
       per chunk (one flow group, all flows, or the data guide):
         flow-documenter (Sonnet) × N → one per group of flows sharing code: sections, diagrams, story, flow facts
         data-documenter (Sonnet)     → (data chunk) tables → you confirm them → the data facts
         assemble / render            → fragments into the guides; every table and list rendered from the facts
         goldfish-reviewer (Opus)     → fresh context: full flows and the data guide vs. code
         section-reviewer (Sonnet)    → fresh context: the other sections; a serious finding → Opus reads that section
         doc-fixer (Sonnet)           → applies findings, reading only the code lines each one cites
         goldfish-reviewer (Opus)     → checks only the serious errors again; still wrong → one more fix and check,
                                        then the section is published with a warning
         devreview / devfix           → you: questions, and with chunks (always for data) your review; notes applied
       operator-humanizer (Sonnet)    → humanizer-indonesia on the User Guide sections changed in this run
       facts-diff                     → the humanizer may not change a number, name or status code
       stamp / validate               → per-section provenance; non-LLM checks, reported not blocking
  └─ report: per app, then spend per model since the run started
  └─ "run /app-docs:sync"
```

**Code index (Go and Java).** Before the agents start, a script reads the syntax trees of the repo, in seconds and without a model. It lists the entry points (HTTP routes, sockets, message listeners, schedules, background threads, menus), what chooses the code for a message (a switch, an if-chain, a map, a config file, a database table), and the tables in SQL text. Each flow agent gets the exact line ranges that run for its flow, in call order, so agents search less and read ranges, not whole files. The index can miss calls made by reflection or injection, so agents still check the code. See it for your repo: `python3 shared/scripts/code_index.py show --repo <repo>`. Other languages work as before, without an index.

**What an update rewrites.** A change in a file doesn't rewrite every section that depends on it:
1. A script compares functions (Go and Java), without comments and formatting. A flow is touched only by the functions it can run or cites. Config, SQL and other languages are compared as whole files.
2. A small agent reads only the changed lines and the sections they can touch, and decides if the text is still right. The report lists every section that stays, with the reason, so you can check the decision.
3. Only sections with a real change are rewritten and reviewed. When no app-level section changed, the app agent doesn't run.

**Errors that stay.** When two fixes don't solve a serious error, the docs don't hide it: the section gets a visible warning (in Docmost too), and the report names the error, the section and the code lines. In the data guide, SQL of a wrong change isn't published at all. After you correct the guide or the facts file by hand, take the warning away with the `close-error` command from the report. A rewrite of the section that passes the review takes it away too.

Each agent gets a reading list made for its work (Mermaid runs skip the diagram spec rules). Diagrams are laid out and exported in one script call per agent (`docs_tool.py diagrams`); agents look only at the diagrams it flags.

Fact checks (no LLM): numbers with units, backtick names and status codes are compared before and after the humanizer (any change fails, and the humanizer gets one retry), before and after the fix step (reported), and between the two guides (mismatches reported for you to decide). Log messages and metric names in the User Guide must exist in the code.

## What gets written

```
docs/
├── .docgen/state.json            # apps, stages, Docmost page map — commit it
├── .docgen/apps/<app>.json       # flows + per-section commit/files map — commit it
├── .docgen/facts/<app>.json      # every table and list, as data — commit it
├── .docgen/answers/<app>.json    # your answers to agents' questions — commit it
├── <app>/pages/user/, pages/dev/ # drafts of the HTML guides, one per page — commit them
└── <app>/dev-guide.md, operator-guide.md, diagrams/
    (or dev/ and operator/ folders when split: >50 endpoints, >10 FE pages, or >10 apps in the repo)
```

Every section carries `` > generated at `sha` on `branch`, date, run by <name> ``, and gets `+ uncommitted changes` when generated from a dirty tree. "Generated", not "verified": it records which commit the text came from and who ran the plugin, not that anyone checked it.

## Filling in what the code can't say

Some facts aren't in the repository: how production is deployed, who is on call, which alerts exist outside the repo. The guides mark them "Belum diketahui … Mohon diisi manual". Fill them in so that no later run overwrites them:
- **In prose**, replace the placeholder with a keep block. Agents copy it unchanged, and a script puts it back if a rewrite drops it:
  ```markdown
  <!-- app-docs:keep -->
  Deploy lewat ArgoCD, app `payment-prod`.
  <!-- /app-docs:keep -->
  ```
- **In tables** (alerts, owners, escalation), fill `manual` in `docs/.docgen/facts/<app>.json`; the placeholder in the table says which field. See `shared/references/facts-schema.md`.
- **In a README**, wrap anything of your own (licence, badges, contribution rules) in a keep block; `/app-docs:readme` copies it into every rewrite.

## Customizing

All writing rules live in `shared/references/`: `conventions.md` (the hard rules), the two guide templates and `flow-template.md`, `facts-schema.md`, `diagrams*.md` (split by who reads them), `humanizer.md` and `voice-operator-docs.md`. The run itself is `shared/scripts/pipeline.py`, described in `pipeline.md`. A changed rule applies to a section when its code changes and it is rewritten; to apply it everywhere now, run `/app-docs:generate restart`. Only a change that old docs can't live with (other sections, other files) needs a new `TEMPLATE_VERSION` and `OLDEST_TEMPLATE` in `shared/scripts/docs_tool.py` (and the version in the title of `conventions.md`). The dark palette lives in `DARK_FILL` / `DARK_STROKE` / `DARK_TEXT` in `docs_tool.py`; keep it in step with diagrams-style.md §8. Each agent's reading list per mode is `reading_list` in `pipeline.py` (app-documenter and flow-documenter); the other agents name theirs in their own files under `agents/`.

### Is a changed version cheaper, and still right?

`shared/scripts/proof.py` compares two versions on the small test app (`skills/generate/evals/small-new-app`), from a git clone of this repo:
1. `proof.py prepare <new folder>` makes two copies of the app and prints one command per version. Run them, and save the "Usage by model" lines of `/usage`.
2. `proof.py review <folder>` prints the command for an Opus review of every section, also against facts that are known about this app.
3. `proof.py compare <folder>` shows the tokens of both runs, and if the goals are met: 50% fewer tokens, no serious error.

## State machines (`fsm`)

Add `fsm` once (`/app-docs:generate fsm`) and every app in the repo gets state machine detection, remembered in `state.json` for later runs. A state field with at least 3 states and 3 transitions becomes a documented machine: transition table with `path:line` (dev), a state diagram (both), what each status means and what to check when a record is stuck (operator). Numeric states without names get an inferred name marked Unverified in the dev guide. The detection method is in `shared/references/state-machines.md`.

## Upgrading

A new plugin version never rewrites your docs by itself. New rules (levels, diagrams, stories, voice) apply to a section when its code changes, so old and new styles exist next to each other for some time.

**Start again from zero:** `/app-docs:generate restart` for every documented app, or `restart billing,wallet` for some. The docs are written new, as for a new app, and you see the token estimate first. These stay:
- the addresses of the Docmost pages (the next sync updates the same pages)
- hand-written `app-docs:keep` blocks, and the `manual` part of the facts file. A block whose section doesn't exist any more moves to the section around it or to the notes, with the old section's name; the report lists it
- your answers to agents' questions, and your saved choice of full flows

Commit your docs first: the old files are only kept until the new ones are finished.

### From 4.1.0 (to 4.1.1)

**archify 3.5.0** instead of 3.4.0. Install it once per computer: `python3 shared/scripts/setup_check.py install archify`. Until then, an `archify` run stops before it starts and says so. Committed diagrams stay as they are; to draw an app's diagrams again, use `python3 shared/scripts/docs_tool.py diagrams --repo <repo> --mode archify --app <app>`. You can delete `~/.app-docs/archify-3.4.0`.

### From 4.0.2 (to 4.1.0)

Nothing is redone, and `drawio` and Mermaid work as before.
- **archify diagrams:** `/app-docs:generate archify`, see "Commands". Install it once per computer: `python3 shared/scripts/setup_check.py install archify`.
- **Switch documented apps now, without a model:** `python3 shared/scripts/docs_tool.py redraw --repo <repo>` in a terminal (`--app <app>` for one app). It draws every draw.io diagram of the guides again from its spec and shows the new files in the guides and the app's README. No other text changes. Commit your docs first.
  - A diagram without a spec, or one that archify can't draw well, keeps its draw.io file. The output lists it under `kept_drawio` with the reason; correct the spec and run it again.
  - Changes you made by hand in draw.io aren't in the spec, so they aren't in the new drawing.
  - Replaced files are deleted when git has them. To go back, use git.
  - Mermaid diagrams have no spec and stay. They change with their section, or with `/app-docs:generate archify restart`.

### From 4.0.1 (to 4.0.2)

**Synced pages have no stray line breaks.** Docmost shows every line break inside a paragraph, and adds an empty line above a diagram and at the end of a code block. Sync now sends text in a form that avoids this; the docs in git don't change. The next `/app-docs:sync` publishes every page once more.

### From 4.0.0 (to 4.0.1)

Nothing is redone.
- **The report shows only input tokens.** It also showed output tokens, but session transcripts hold only the first count of each response, so the number was much too low. `/usage` shows the real one.
- `proof.py` compares two versions of the plugin, see "Customizing".

### From 3.7.0 (to 4.0.0)

Nothing is redone. Docs written by 2.10 or later keep working and are updated as before.
- **No upgrade jobs and no upgrade question** any more, see above. Docs from before 2.10 (template 3 and older) can't be updated: the next run asks to start them again, and leaves them alone when you say no.
- **Scripts write the mechanical parts:** commit, branch, date and author of each section, its subtitle, and all links from the Dev Guide to GitLab. Agents wrote each link in full before. When code moves, a checked section's links move with it.
- **Hand-written blocks** no longer disappear when their section does.
- Token estimates come from a real run now; they were less than half of the real cost.

### From 3.6.0 (to 3.7.0)

Nothing is redone, and existing docs need no new run.
- **Smaller updates:** see "What an update rewrites". Go and Java repos need the code parser for the first step (`setup_check.py install`); without it, whole files are compared, and the second step still works.
- **Moved code:** a flow's entry is found again when lines above it were added or removed.
- **New entry points** in new files are found, also when no documented file changed (Go and Java).

### From 3.5.0 (to 3.6.0)

Nothing is redone.
- **Cheaper review:** Opus reads only full flows and the data guide; Sonnet reads the rest. Reviewers get the exact lines of each section and of its code, and read the small diagram specs, not the drawings.
- **A second check:** Opus checks every serious error again after its fix. An error that stays is published with a warning, and wrong SQL isn't published (see "How a run works").
- **Diagram specs are committed** now, in `docs/.docgen/specs/<app>/`, so any developer's computer can change one box of a diagram. The next run moves the ones on your computer there. Commit them.

### From 3.4.0 (to 3.5.0)

Nothing is redone. Documented flows keep their full section or their row in the index.
- **Levels:** new apps get full sections only for risky flows, at most 15; other flows get a short section or a row of the index (see "Which flows, chunks, and your review"). A new flow in a documented app gets its level by the same rule.
- **Similar flows** get one section with a table of differences.
- **The code index** now shows which entries write tables or call another system, and which look alike.
- In `docs/.docgen/apps/<app>.json`, `level` and `effects` replace `important` and `external`. The scripts read both.

### From 3.3.0 (to 3.4.0)

Nothing is redone.
- **Install the code parser once per computer** if you have Go or Java repos: `python3 shared/scripts/setup_check.py install`. Without it, `generate` and `update` stop and show this command; an unattended run continues without the index.
- **Code index:** the app, flow and data agents start from a script's map of the code instead of searching for it (see "How a run works").
- **Java apps built with Ant** (`build.xml`) are found now. Before, `generate` didn't see them.

### From 3.2.0 (to 3.3.0)

Nothing is redone.
- **Setup check:** `generate` and `update` try each program they need before they start an agent. With `drawio`, a missing or failing draw.io, Graphviz or draw.io skill now stops the run; before, it continued with Mermaid. An unattended run still continues with Mermaid. `shared/scripts/setup_check.py` runs the same check by hand.
- **Windows without WSL:** scripts read and write UTF-8 with LF line endings whatever the system's code page is, find draw.io and Graphviz where their installers put them, and give commands that Git Bash can run.
- What differs between computers is in one file, `shared/scripts/host.py`.

### From 3.1.0 (to 3.2.0)

Sync is a script now (`shared/scripts/sync.py`). It uses the HTTP endpoints of Docmost's own web app, so Chrome, the extension, the clipboard and the calibration are gone.
- **Log in once** per computer, in a terminal: `python3 shared/scripts/sync.py login <docmost-url>`. The password isn't saved. The session is, in `~/.app-docs/docmost-sessions.json`, readable by you only; Docmost ends it after 90 days by default. Delete the file to log out.
- **The first sync updates every page once**, in place, because diagrams are uploaded and recorded in a new way. URLs don't change. `migrate` removes the old sync settings from `state.json`.
- **New checks:** sync doesn't replace a page that was written from newer code than your checkout, a Data Guide that covers services you don't have, or a page that a person made with the same title. It asks first.
- `pipeline.py targets`, `docs_tool.py sync-plan`, `sync-record` and `clip` are removed. `sync.py --dry-run` lists what a sync would publish.

### From 3.0.1 (to 3.1.0)

Template 5. Nothing is redone, and nothing is asked: the next `generate` or `update` adds the data guide to every documented app (template 4) as a `data` job, and asks you only to confirm each app's tables. Apps still at template 3 get it with the upgrade, when you accept that.
- **Finish 3.0 runs first** if you can. A 3.0 job cut off mid-way resumes without the new steps (no pick, no chunks, no data chunk); its app gets the data guide in the next run.
- **Flow pick and chunks** start with the next fresh or regenerate of an app with more than 10 flows. Agents now put every flow in a group (at most 8), so older docs get groups when an app is next updated.
- **Validator:** new failures `pan-unmasked` (card numbers in guides, facts or diagrams), and `data-*` for the data guide. Run `python3 shared/scripts/docs_tool.py pan-check docs/` to check existing docs for card numbers now.
- **Sync:** in a workspace, the first conversation syncs the new Data Guide page.

### From 2.10.3 (to 3.0.0)

Nothing in your docs is redone. What changes:
- **Finish 2.x runs first.** 3.0 doesn't continue 2.x stages: an app left mid-run (stage `app-done`, `drafted`, …) makes the next run ask whether to start it fresh or stop so you can finish it with 2.10.3.
- **The orchestrator runs on Sonnet** and only follows `pipeline.py`. The script does every non-model step, so none can be skipped.
- **Docmost gets the User Guide only**, as the app's own page (no "User Guide" sub-page, no "Dev Guide" page). `migrate` drops Dev Guide page keys from `state.json` without touching Docmost. If you had synced 2.x pages, the old User Guide sub-page shows up as an orphan on the next sync, to archive or delete.
- **Diagrams in `docs/` stay adaptive** (light and dark), because GitLab shows them. When Docmost's theme toggle doesn't reach images, sync uploads light copies instead of changing your files.
- **Workspaces**, `max-apps N`, 3 agents at a time, questions once per run. Sync covers one repo per conversation: from the parent folder it picks the next repo, callees first, and tells you when to start a new conversation for the one after.
- **Removed:** `usage-record` and `usage-report` (the local token log). The report shows the input tokens from `usage-spend`.

### From 2.x and 1.x

Docs written by 2.10 keep working, see the notes above. Docs written by an older version can't be updated: the next run asks to start them again (see "Upgrading"). 2.10.0 left a GitLab CI check in `docs/.docgen/`; you can delete it.

## Known limits

- **Docmost page titles:** each app's page is titled with the app's name; split sub-pages drop it. The markdown files in GitLab keep their full H1.
- **Docmost sync uses the web app's own endpoints.** They aren't a documented API, so a Docmost upgrade can change them. All of them are in one file, `shared/scripts/docmost.py`. Tested with v0.70.0 and v0.95.0.
- **Docmost inline comments don't survive a sync.** Each sync replaces the page body, so comments attached to text in it are lost or detached. URLs, page history and the page tree are kept. Keep notes in separate pages, or propose changes as a merge request on the markdown.
- **Call order is a guess** from config files. A wrong guess only delays some cross-service links to the next sync; fix it in the workspace file.
