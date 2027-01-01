# app-docs

A Claude Code plugin that writes and maintains two guides for every app in a repository, or in every repository of a workspace folder:

- **Dev Guide**: software-engineering English, with a GitLab link (`path:line`, at the commit the text was written from) for every process.
- **User Guide** (for operators): semiformal Bahasa Indonesia (no slang, no "Anda"/"kamu", tech terms in English), humanized with humanizer-indonesia as the last step, no code references.

Each guide is a folder of HTML pages that opens from disk and from any web server:

| Page | What it answers |
|---|---|
| Start page | What the app does, its config, all flows, the data that people change by hand, all response codes, all log messages; then the architecture, where data goes, how to run it, who owns it |
| A page per flow | A successful request and response, with the caller and with each partner, and which fields the code needs. Who calls whom, in order, and every branch as a diagram with the steps beside it. A click on a box shows what it does |
| All responses | Every response with its cause and its flow, when there are more than 10. The start page then links to it |
| Data pages (User Guide) | One page per master or config table, with SQL to add, change, delete and deactivate rows |
| Deployment | The deployment of a release, as the developer answered it: release, backup, steps, checks, rollback |
| ERD (Dev Guide) | Every table that the app uses, with all columns, keys and relations. With more than 12 tables: an overview of the groups, and a page per group |

Agents write one draft per page into `/docs` (text files that you review in a merge request), and every table comes from one facts file per app. Fresh-context agents review the pages against the code (the Elephant-Goldfish pattern). A script builds the HTML with [archify](https://github.com/tt-a1i/archify) and refuses a page with a box without a text, a wrong code reference, a card number or a secret.

## Commands

| Command | What it does |
|---|---|
| `/app-docs:generate [fsm] [max-apps N] [restart [app,app]]` | Main command. Fresh docs for new apps, drift update for documented ones, Markdown guides of an older version converted to pages (it asks first), docs written again from zero when you ask for it (`restart`), resume after an interrupted run. Run it in a repo, or in a folder of repos (workspace). |
| `/app-docs:update [fsm] [max-apps N]` | Drift report, then fixes only the affected sections of already-documented apps. |
| `/app-docs:publish [server-url]` | Publishes the guides to a self-hosted [Open Agent Artifacts](https://github.com/kadaliao/open-agent-artifacts) server, by script: one page for each business system, with the User Guides and Dev Guides of its services below it, and a page above all services for a workspace. See "Publishing". |
| `/app-docs:readme` | Rewrites each app's `README.md` (and a monorepo root index) by script, with no model, as a condensed copy of its Dev Guide: what it is, quick start, configuration, flows, doc links, owners (CODEOWNERS, else recent committers), the commit of its oldest section. Asks first if the Dev Guide is behind `HEAD`; stops if an app has no Dev Guide yet. |
| `/app-docs:deployment [app]` | Asks how an app is deployed and saves your answers, which both guides show. See "Deployment". |
| `/app-docs:build [app]` | Builds the HTML pages again from the drafts and the facts file, by script. For after a `git pull`, or after you changed a draft by hand. |

Skills this plugin uses:
- **[humanizer-indonesia](https://github.com/adhiprib/humanizer-indonesia)** (dependency, always used): polishes every changed User Guide section, prose and table text in `semiformal` register, with the plugin's own voice preset (`shared/references/voice-operator-docs.md`). If it isn't installed, the plugin warns and uses its fallback rules. Install it with `git clone https://github.com/adhiprib/humanizer-indonesia ~/.claude/skills/humanizer-indonesia`.

The pages are built by **archify** (a program, not a skill, in a pinned version). `setup_check.py install` installs it, see Requirements.

## Install

```bash
claude plugin marketplace add pentaly7/app-docs
claude plugin install app-docs@app-docs
```

## Requirements

- git, Python 3.8+ (the scripts are stdlib-only)
- Node 18+
- archify and, for repos with Go or Java code, the tree-sitter parser (Python 3.9+). Install both once per computer, in a terminal: `python3 shared/scripts/setup_check.py install`. They go to `~/.app-docs/`
- macOS, Linux, WSL or Windows (Claude Code with Git Bash). Check a computer with `python3 shared/scripts/setup_check.py`: it tries each program and says how to install what is missing

## Models

| Who | Model | Why |
|---|---|---|
| Your session (the orchestrator) for generate and update | **Sonnet**, set by the skills (`model: sonnet`) | It runs `pipeline.py`, launches agents and prints the report. Opus adds cost and nothing else here. |
| app-documenter, page-writer, data-documenter, doc-fixer, operator-humanizer | Sonnet | The writing. |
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
| Full | A page with every branch as a diagram with steps, and the calls in order. Opus reviews it | Moves money, hard to reverse, or calls another system. At most 15 per app, riskiest first |
| Short | A smaller page with the same two diagrams. Sonnet reviews it | Every other flow, plain reads and health checks too |
| List | A row on the page of a similar flow | Flows covered by a similar one |

**Similar flows** share one page: ten "create" endpoints with the same steps on ten tables get one page and a table of what is different in each. Flows with different risks are never put together.

An app with more than 10 flows asks you which are full:
- **Plugin's pick:** the rule above. **All.** Or **patterns**, comma-separated: `payment/*` matches entry paths, `0200/*` an MTI's flows, `POST /v1/*` routes.
- **One more full flow** later: add its id to `apps.<id>.flow_pick.include` in `docs/.docgen/state.json` and run update. The report lists risky flows that have only a short page.
- **Save the choice** and later runs ask only about new flows. It lives in `docs/.docgen/state.json → apps.<id>.flow_pick`: edit it, or delete it to be asked again.
- **Chunks:** when the flows cost more than about 1M tokens, the run gives a token estimate and offers chunks: one flow group at a time, each reviewed and then shown to you. Approve it, or give notes (typed, or in `docs/.docgen/review/<app>-<group>.md`); they're applied before the next group starts. A run can span several 5-hour windows this way; run the command again to continue.
- **Questions:** when an agent can't tell something from the code (where an ISO routing table lives, what a status means), it asks you at the next stop. Answers are kept in `docs/.docgen/answers/<app>.json`, so nobody asks twice.

## Request and response examples

Each flow page has one example of the call that succeeds: for the caller, and for each partner. JSON, XML, protobuf and ISO 8583 work.
- **Which field is mandatory comes from the code alone:** the app refuses a request without it. "Not checked by the app" doesn't mean optional: a later step or a partner can still need the field.
- **No data of real people.** The structure can come from a test file. A script replaces names, phone numbers, NIK, account numbers, card numbers, passwords and keys before anything is saved, and the check fails a long number or a name that is also in a test file. It can't recognize everything, so look at the examples in the merge request.
- **Below each example** the page says if it comes from a test file or from the code. A real message can have more fields than one made from the code.

## The ERD

A script draws the ERD, so no table and no column gets lost. It shows the tables that the app uses and the tables that their foreign keys point to.
- **With table definitions in the repo** (`*.sql`: `CREATE TABLE`, migrations): all columns, types, keys and foreign keys come from there. Oracle, PostgreSQL, MySQL and SQL Server work. Files in test folders and the way back of migrations don't count. SQL about a table that the script can't read is named in the report.
- **Without them,** `generate` asks once for an export of the structure and saves it as `docs/.docgen/ddl/<app>.sql`: commit it. It refuses an export with rows of data or passwords. Without an export, the ERD has the columns that the code uses, and marks these tables `(partial)`.
- **A new export** replaces that file; then run `/app-docs:build`. To be asked again, delete `apps.<id>.ddl` in `docs/.docgen/state.json`.

## The data guide

Operators who add a product or change a routing row by hand get a page per table for it.
- The data agent finds the tables the app reads but never writes (master and config data) and the stored procedures it calls. You confirm the tables. For each procedure, give its source (a path, or paste it; it's read for this run and never kept), or continue without it.
- Per table: columns (from the DDL when the repo has it, else from the code, unsure types marked "(asumsi)"), the key, value meanings, who reads it, what makes the app see a change (restart, reload, cache time), and SQL to **add, modify, delete and deactivate** a row. Each change comes with a check before, one transaction, a check after, and a rollback.
- Secret columns (ZPK, ZMK, passwords) never get a value or SQL: the guide points to the key process. Card numbers are shown masked (first 6, last 4) everywhere, and the validator fails any that isn't.
- The validator also fails SQL that names a table or column not in the code or the repo's `.sql` files, a change to an existing row that doesn't target it by its key, and a missing rollback.
- Values the code doesn't explain get a placeholder: fill them in `docs/.docgen/facts/<app>.json → manual.values`.
- In a workspace, all services share **one Data Guide** as well (`<parent>/data-guide.md`): a table several services use appears once, with what each needs after a change, and a "Tidak konsisten" note where they disagree.

## Workspaces

Run generate, update or publish from a folder that isn't a repo, and every git repo one or two folders below it is part of the run: `parent/svc-a/`, `parent/group/svc-b/`. A repo's own nested clones and submodules aren't separate repos, and `vendor/`, `node_modules/` and similar folders are skipped. Each repo keeps its own `docs/`.

- **Callees first:** the plugin guesses which service calls which from config files (base URL hosts, keys like `WALLET_URL`) and documents callees before their callers. The guess is in `.app-docs-workspace.json` in the parent folder; if it's wrong, edit `calls` and set `"calls_source": "manual"`.
- **Links between services:** a published page links to the same guide of the other service. Until that one is published, its name is plain text.
- **One page above all services:** publishing from the parent folder also makes a page with all services of each business system, who calls whom, the tables they share, and every response code.
- **Questions once:** uncommitted changes, starting again and the like are asked once for the whole run, not per repo.
- **One Data Guide:** each workspace run rebuilds `<parent>/data-guide.md` from every service's data guide (single-repo runs don't touch it). It isn't in any repo; copy it where you keep things. `/app-docs:publish` doesn't publish it: the page above all services lists the shared tables, and each service has a page per table.
- **One server address:** the workspace file keeps the server for every repo. The workspace file and the run file beside it (`.app-docs-run.json`) aren't committed anywhere.
- A colleague who runs the plugin in their single repo gets a normal single-repo run.

## How a run works

```
generate/update (your session, on Sonnet) → pipeline.py start / done / next → one action at a time
  pipeline.py: meta, drift, questions (once per run), jobs per app, 3 agents at a time,
               every script step between agents, checks on each agent's output, resume, the report
  └─ per app, per job (fresh, update)
       app-documenter (Sonnet)        → start page of both guides, facts file, flow inventory
       pick                           → you: its questions, which flows are full, chunks
       per chunk (one flow group, all flows, or the data pages):
         page-writer (Sonnet) × N     → one per group of flows sharing code: a page per flow, flow facts
         data-documenter (Sonnet)     → (data chunk) tables → you confirm them → the data facts
         assemble                     → both diagrams on every page, facts into the facts file
         goldfish-reviewer (Opus)     → fresh context: full flows and the data guide vs. code
         section-reviewer (Sonnet)    → fresh context: the start page and short flows; a serious finding → Opus reads that section
         doc-fixer (Sonnet)           → applies findings, reading only the code lines each one cites
         goldfish-reviewer (Opus)     → checks only the serious errors again; still wrong → one more fix and check,
                                        then the section is published with a warning
         devreview / devfix           → you: questions, and with chunks (always for data) your review; notes applied
       operator-humanizer (Sonnet)    → humanizer-indonesia on the User Guide text changed in this run
       facts-diff                     → the humanizer may not change a number, name or status code
       validate / stamp               → builds the HTML; doc-fixer corrects once what stops the build
  └─ report: per app, with the pages to open, then spend per model since the run started
```

**Code index (Go and Java).** Before the agents start, a script reads the syntax trees of the repo, in seconds and without a model. It lists the entry points (HTTP routes, sockets, message listeners, schedules, background threads, menus), what chooses the code for a message (a switch, an if-chain, a map, a config file, a database table), and the tables in SQL text. Each flow agent gets the exact line ranges that run for its flow, in call order, so agents search less and read ranges, not whole files. The index can miss calls made by reflection or injection, so agents still check the code. See it for your repo: `python3 shared/scripts/code_index.py show --repo <repo>`. Other languages work as before, without an index.

**What an update rewrites.** A change in a file doesn't rewrite every section that depends on it:
1. A script compares functions (Go and Java), without comments and formatting. A flow is touched only by the functions it can run or cites. Config, SQL and other languages are compared as whole files.
2. A small agent reads only the changed lines and the sections they can touch, and decides if the text is still right. The report lists every section that stays, with the reason, so you can check the decision.
3. Only sections with a real change are rewritten and reviewed. When neither the start page nor the list of flows changed, the app agent doesn't run.

**Errors that stay.** When two fixes don't solve a serious error, the docs don't hide it: the section gets a visible warning, and the report names the error, the section and the code lines. In the data guide, SQL of a wrong change isn't published at all. After you correct the draft or the facts file by hand, take the warning away with the `close-error` command from the report. A rewrite of the section that passes the review takes it away too.

Fact checks (no LLM): numbers with units, backtick names and status codes are compared before and after the humanizer (any change fails, and the humanizer gets one retry), before and after the fix step (reported), and between the two guides (mismatches reported for you to decide). Log messages and metric names in the User Guide must exist in the code.

## What gets written

```
docs/
├── .docgen/state.json            # apps, stages, where to publish — commit it
├── .docgen/apps/<app>.json       # flows + per-section commit/files map — commit it
├── .docgen/facts/<app>.json      # every table and list, as data — commit it
├── .docgen/answers/<app>.json    # your answers to agents' questions — commit it
├── .docgen/deployment/<app>.json # how it is deployed, your answers — commit it
├── .docgen/ddl/<app>.sql         # your export of tables that the repo doesn't define — commit it
├── <app>/pages/user/, pages/dev/ # one draft per page (*.archify.md) — commit them
└── .docgen/.work/pages/<app>/    # the built HTML: open user/index.html or dev/index.html — not committed
```

The app state records for each section the commit, branch and date it was written from, and who ran the plugin.

## Deployment

How a release goes to production; other environments aren't covered. The code doesn't say it, so no agent writes it: `generate` asks you once per app, before any agent starts. Both guides show your answers word for word, on the page `deployment`: where the release is, what to save first, the steps, the checks and the rollback. The User Guide never has build commands; the build refuses them.
- **Your answers** are in `docs/.docgen/deployment/<app>.json`: commit it. The page names the person of its last commit as the one who gave the steps. Nobody tests them, so read the page before operators use it.
- **To change them,** edit the file and run `/app-docs:build`, or run `/app-docs:deployment <app>`, for example when an app moves to ArgoCD.
- **One line is one step,** and `$ ` in front makes it a command to copy. For a service that is deployed in the same way as another one, copy that file and change the names in it.
- **A part without an answer** is a visible gap on the page, and the report lists it.
- **Not in git:** passwords, card numbers and IP addresses are refused. The script can't know the name of a server: write `<server>`.

## Filling in what the code can't say

Some facts aren't in the repository: where production logs are, who is on call, which alerts exist outside the repo. The guides mark them "Belum diketahui … Mohon diisi manual". Fill them in so that no later run overwrites them:
- **In prose**, replace the placeholder with a keep block. Agents copy it, and a script puts it back if a rewrite drops it. A page has no `###` headings and no `>` quotes:
  ```markdown
  <!-- app-docs:keep -->
  Log production ada di Kibana, index `payment-prod`.
  <!-- /app-docs:keep -->
  ```
- **In tables** (alerts, owners, escalation), fill `manual` in `docs/.docgen/facts/<app>.json`; the placeholder in the table says which field. See `shared/references/facts-schema.md`.
- **In a README**, wrap anything of your own (licence, badges, contribution rules) in a keep block; `/app-docs:readme` copies it into every rewrite.

## Publishing

`/app-docs:publish` puts the guides on a self-hosted Open Agent Artifacts server with company login. How to set up the server, once: `shared/references/hosting.md`.

- **One page for each business system,** with `User Guide` and `Dev Guide` below it, and the services below those. The first publish asks for the name of the system and makes these pages. Everyone who is signed in reads both guides; the Dev Guide names security findings and weak places. People arrange the tree and set who reads what, or make a public link; the script doesn't change access.
- **Only approved text.** The script fetches `origin` and compares your text with the main branch. Text that isn't merged is published only when you agree, and every page then shows a warning. A checkout with older text than main publishes nothing.
- **Every page says from which commit it was written**, also in a local build.
- **Only what changed** is built and sent. Nothing about a published guide is kept in git, except the server and the business system (`publish` in `state.json`).
- **Feedback** comes as comments on the page. Correct the draft in the repo, not the page.

## Customizing

All writing rules live in `shared/references/`: `conventions.md` (the hard rules), `page-guide.md` with `page-examples/` (what each page holds and how a draft is written), `facts-schema.md`, `humanizer.md` and `voice-operator-docs.md`. The run itself is `shared/scripts/pipeline.py`, described in `pipeline.md`. A changed rule applies to a section when its code changes and it is rewritten; to apply it everywhere now, run `/app-docs:generate restart`. Only a change that old docs can't live with (other sections, other files) needs a new `TEMPLATE_VERSION` and `OLDEST_TEMPLATE` in `shared/scripts/docs_tool.py` (and the version in the title of `conventions.md`). The reading lists of app-documenter and page-writer are `reading_list` in `pipeline.py`; the other agents name theirs in their own files under `agents/`.

### Is a changed version cheaper, and still right?

`shared/scripts/proof.py` compares two versions on the small test app (`skills/generate/evals/small-new-app`), from a git clone of this repo:
1. `proof.py prepare <new folder>` makes two copies of the app and prints one command per version. Run them, and save the "Usage by model" lines of `/usage`.
2. `proof.py review <folder>` prints the command for an Opus review of every section, also against facts that are known about this app.
3. `proof.py compare <folder>` shows the tokens of both runs, and if the goals are met: 50% fewer tokens, no serious error.

## State machines (`fsm`)

Add `fsm` once (`/app-docs:generate fsm`) and every app in the repo gets state machine detection, remembered in `state.json` for later runs. A state field with at least 3 states and 3 transitions becomes a documented machine on the start page: a transition table with `path:line` (Dev Guide), and what each status means and what to check when a record is stuck (User Guide). Numeric states without names get an inferred name marked `Unverified` in the Dev Guide. The detection method is in `shared/references/state-machines.md`.

## Upgrading

A new plugin version never rewrites your docs by itself. New rules (levels, voice) apply to a section when its code changes, so old and new styles exist next to each other for some time.

**Start again from zero:** `/app-docs:generate restart` for every documented app, or `restart billing,wallet` for some. The docs are written new, as for a new app, and you see the token estimate first. These stay:
- the addresses of the published pages, for flows that keep their label
- hand-written `app-docs:keep` blocks, and the `manual` part of the facts file. A block whose section doesn't exist any more moves to the end of the start page, with the old section's name; the report lists it
- your answers to agents' questions, and your saved choice of full flows

Commit your docs first: the old files are only kept until the new ones are finished.

What each version changes, and what you must do for it: [CHANGELOG.md](CHANGELOG.md).

## Known limits

- **Call order is a guess** from config files. A wrong guess shows wrong calls on the page above all services, and changes the order of a run; fix it in the workspace file.
