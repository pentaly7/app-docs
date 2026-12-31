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
| Deployment | How a release gets to production, as the developer answered it: release, backup, steps, checks, rollback |
| ERD (Dev Guide) | Every table that the app uses, with all columns, keys and relations. With more than 12 tables: an overview of the groups, and a page per group |

Agents write one draft per page into `/docs` (text files that you review in a merge request), and every table comes from one facts file per app. Fresh-context agents review the pages against the code (the Elephant-Goldfish pattern). A script builds the HTML with [archify](https://github.com/tt-a1i/archify) and refuses a page with a box without a text, a wrong code reference, a card number or a secret.

## Commands

| Command | What it does |
|---|---|
| `/app-docs:generate [fsm] [max-apps N] [restart [app,app]]` | Main command. Fresh docs for new apps, drift update for documented ones, Markdown guides of an older version converted to pages (it asks first), docs written again from zero when you ask for it (`restart`), resume after an interrupted run. Run it in a repo, or in a folder of repos (workspace). |
| `/app-docs:update [fsm] [max-apps N]` | Drift report, then fixes only the affected sections of already-documented apps. |
| `/app-docs:publish [server-url]` | Publishes the guides to a self-hosted [Open Agent Artifacts](https://github.com/kadaliao/open-agent-artifacts) server, by script: one page for each business system, with the User Guides and Dev Guides of its services below it, and a page above all services for a workspace. See "Publishing". |
| `/app-docs:readme` | Rewrites each app's `README.md` (and a monorepo root index) by script, with no model, as a condensed copy of its Dev Guide: what it is, quick start, configuration, flows, doc links, owners (CODEOWNERS, else recent committers), the commit of its oldest section. Asks first if the Dev Guide is behind `HEAD`; stops if an app has no Dev Guide yet. |
| `/app-docs:deployment [app]` | Asks how an app gets to production and saves your answers, which both guides show. See "How an app gets to production". |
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
├── .docgen/deployment/<app>.json # how it gets to production, your answers — commit it
├── .docgen/ddl/<app>.sql         # your export of tables that the repo doesn't define — commit it
├── <app>/pages/user/, pages/dev/ # one draft per page (*.archify.md) — commit them
└── .docgen/.work/pages/<app>/    # the built HTML: open user/index.html or dev/index.html — not committed
```

The app state records for each section the commit, branch and date it was written from, and who ran the plugin.

## How an app gets to production

The code doesn't say it, so no agent writes it: `generate` asks you once per app, before any agent starts. Both guides show your answers word for word, on the page `deployment`: where the release is, what to save first, the steps, the checks and the rollback. The User Guide never has build commands; the build refuses them.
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

### From 7.1.0 (to 8.0.0)

To get all the new parts, write the docs again: `/app-docs:generate restart`.

- **New place on the server.** Delete the pages `User Guides` and `Dev Guides` of version 7 with everything below them, then run `/app-docs:publish`. It asks for the business system and makes the new pages. Comments and public links on the old pages are gone. While a guide is still below an old page, the script doesn't publish it.
- **Everyone who is signed in can read the Dev Guides now.** To keep one closed, see `shared/references/hosting.md`.
- **Deployment questions.** The next run asks once for the deployment steps of each app, because the code can't show them. The answers are in `docs/.docgen/deployment/<app>.json`: change them by hand or with `/app-docs:deployment`. A missing answer is a visible gap in the guide.
- **A page with the ERD** in the Dev Guide: all tables the app uses, with all columns, and the tables they refer to. When the code has no table definitions, the run asks for a DDL export once.
- **A request and a response for each flow** of your own API and of partners, with a table that says which fields are mandatory.
- **Hover in a diagram is smooth.** You see it at the next build.

### From 7.0.0 (to 7.1.0)

- **Every flow has a page with a sequence diagram and a flow diagram,** in both guides. The page "Other flows" is gone. The next `/app-docs:generate` or `/app-docs:update` writes the pages and diagrams that your docs don't have, and keeps the text that is there. That costs tokens for every small flow: limit a run with `max-apps N`. Until then you can still publish the old pages.
- **The architecture has a frame around each server, database, file store or other system,** and isn't one column any more when a system calls back. You see it at the next build. A new draft names the frames (`@groups`); an old one gets a frame per kind of box.
- **More than 10 response codes** get a page of their own, linked from the start page. You see it at the next build.
- **An app with more than about 90 pages** needs a higher `OAA_ARTIFACT_MAX_MB` on the server (`shared/references/hosting.md`).

### From 6.0.0 (to 7.0.0)

**`/app-docs:publish` uses Open Agent Artifacts, and artifact-site isn't supported any more.** Nothing in your docs is redone.

1. Set up the new server: `shared/references/hosting.md`.
2. Run `/app-docs:publish <address>`. It asks each developer once for a token, in a terminal. It publishes every guide as new; comments and access rights of artifact-site don't come along.
3. Commit `state.json`, and stop the old server. On each computer that published there, delete `~/.config/artifact-site/`: it holds a login.

`--team` is gone, and so is the patch for GitLab links: this server doesn't need it.

### From 5.1.0 (to 6.0.0)

**`/app-docs:sync` is gone, and with it everything about Docmost.** `/app-docs:publish` puts the guides online. Nothing is redone.

1. **Convert the apps that still have Markdown guides.** `/app-docs:generate` lists them and asks, with a token estimate. In a big workspace, take a few at a time: `/app-docs:generate max-apps 3`, and run it again for the next ones. To convert one service only, run it in that repo. Until an app is converted, its docs can't be updated or published.
2. **Read the new pages, merge them, then publish.** Full flows are reviewed by Opus against the code, but the old text can hold things that only a person knew.
3. **Delete the old files.** While they exist, the report ends each repo with one `git rm` command for its Markdown guides, diagrams and diagram specs. It leaves out an app with a page that isn't written yet.
4. **Take care of the old Docmost pages.** The first run after an app is converted names their addresses, once, and takes them out of `state.json`. Put a link to the new guide on them or delete them, so nobody follows old steps.
5. **On every computer that ran sync:** delete `~/.app-docs/docmost-sessions.json`. It holds a Docmost login that can stay valid for 90 days.

`docs_tool.py migrate` is gone too.

### From 5.0.0 (to 5.1.0)

Nothing is redone. New: `/app-docs:publish`, and each page shows the commit it was written from. Agents write links to other services as `[wallet](app:wallet)`; pages that name a service without such a link get it when they are rewritten.

### From 4.x (to 5.0.0)

**The guides are HTML pages now, and this version doesn't write or update Markdown guides any more.** Stay on 4.1.1 for as long as you must update them.

1. Install once per computer: `python3 shared/scripts/setup_check.py install`. Nothing starts without archify. draw.io, Graphviz and Chrome aren't needed any more, and the words `drawio` and `archify` do nothing in a command.
2. Commit your docs, then run `/app-docs:generate`. It asks if it may convert the documented apps, with a token estimate. Not now: their docs stay as they are, and they aren't updated.
3. Convert: agents write each page from the old text and the code, and the review checks it. Kept: the pages that you wrote with `/app-docs:page`, the facts file, your answers, your choice of full flows, and `app-docs:keep` blocks.
4. The old files `dev-guide.md`, `operator-guide.md` and `diagrams/` stay, but nothing updates them. See "From 5.1.0" for when to delete them.

`/app-docs:page` is gone: `generate` and `update` write pages. `/app-docs:build` builds them.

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

### From 3.0.1 (to 3.1.0)

Template 5. Nothing is redone, and nothing is asked: the next `generate` or `update` adds the data guide to every documented app (template 4) as a `data` job, and asks you only to confirm each app's tables. Apps still at template 3 get it with the upgrade, when you accept that.
- **Finish 3.0 runs first** if you can. A 3.0 job cut off mid-way resumes without the new steps (no pick, no chunks, no data chunk); its app gets the data guide in the next run.
- **Flow pick and chunks** start with the next fresh or regenerate of an app with more than 10 flows. Agents now put every flow in a group (at most 8), so older docs get groups when an app is next updated.
- **Validator:** new failures `pan-unmasked` (card numbers in guides, facts or diagrams), and `data-*` for the data guide. Run `python3 shared/scripts/docs_tool.py pan-check docs/` to check existing docs for card numbers now.

### From 2.10.3 (to 3.0.0)

Nothing in your docs is redone. What changes:
- **Finish 2.x runs first.** 3.0 doesn't continue 2.x stages: an app left mid-run (stage `app-done`, `drafted`, …) makes the next run ask whether to start it fresh or stop so you can finish it with 2.10.3.
- **The orchestrator runs on Sonnet** and only follows `pipeline.py`. The script does every non-model step, so none can be skipped.
- **Workspaces**, `max-apps N`, 3 agents at a time, questions once per run.
- **Removed:** `usage-record` and `usage-report` (the local token log). The report shows the input tokens from `usage-spend`.

### From 2.x and 1.x

Docs written by 2.10 keep working, see the notes above. Docs written by an older version can't be updated: the next run asks to start them again (see "Upgrading"). 2.10.0 left a GitLab CI check in `docs/.docgen/`; you can delete it.

## Known limits

- **Call order is a guess** from config files. A wrong guess shows wrong calls on the page above all services, and changes the order of a run; fix it in the workspace file.
