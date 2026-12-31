# Page guide

How to write the draft of a guide page. A script builds the HTML page from it, with archify.

**One page answers one question of one reader.** The reader opens it during an incident or before a change, and looks for one line. Put that line first. Write a fact once: when a table says it, the steps don't repeat it.

## 1. Files

`docs/<app>/pages/user/` holds the User Guide (Bahasa Indonesia, for operators) and `docs/<app>/pages/dev/` the Dev Guide (English, for developers). One draft per page: `<page>.archify.md`.

| Page | Name |
|---|---|
| Start page (§5) | `index` |
| A flow with the level `full` (§3) or `short` (§6) | the flow id, the same name in both guides |
| A part of a very large flow (§4) | `<flow-id>-<part>` |

**Pages without a draft.** `all-responses` holds the table of response codes when there are more than 10: the start page then links to it. The data pages of the User Guide have no draft either. The script makes them from the facts: `data` lists the tables, and `data-<table>` holds the SQL for one table, with the sections `columns`, `insert`, `modify`, `delete` and `deactivate`. The table `PARTNER_RC_MAP` has the page `data-partner-rc-map`. The ERD of the Dev Guide is made in the same way: `erd` holds every table with all its columns, or, with more than 12 tables, the groups of tables, and then each group has its page `erd-<group>`. The page `deployment` of both guides comes from what the developer answered.

Link to another page with `[text](<page>.html)` or `[text](<page>.html#<section>)`, to a section of the same page with `[text](block:<section>)`, and to the guide of another app with `[text](app:<app-id>)`.

## 2. The draft language

Copy the forms from the examples: `page-examples/user/inquiry.archify.md` and `page-examples/dev/inquiry.archify.md`. Use only what they use:

| Form | Rules |
|---|---|
| `# Title {#id}` | The question the page answers. Under it: a short answer, then at most 4 bullets, then `@answer scope="<App> · <entry>"` |
| `## Question {#id}` | A section. At least one per page |
| `@workflow id=… title="…"` | `role <type>` names a color, `lane <id>` a row. Box: `id`, `label`, `type`, `lane`. Arrow: `a > b`, `label` |
| `@sequence id=… title="…"` | `actor`, `phase`, and messages `from`, `to`, `label` (`return` for an answer) |
| `@architecture id=… title="…"` | `role <type>` names a color. Box: `id`, `label`, `type`. Arrow: `a > b`, `label` (§5) |
| `@groups diagram=…` | Only for an architecture: a frame around the boxes that run in the same place: its name, then the ids of its boxes with a comma between them |
| `@steps id=…` | One row per step: `id`, `title`, `text`, the diagram's id, the box it explains |
| `@details diagram=…` | One row per box that has no step: the box, `text` |
| `@from-facts <table>` | A table from the facts file (§7) |
| `@callout`, tables, lists, `- [ ]` lists, code blocks | As in the examples. No `###` headings, no `>` quotes, no nested lists |

- Every id is used once in the whole draft, the ids of step rows included.
- Every box has a text, from its step or from `@details`: the interactive view shows it when the reader clicks the box.
- A box id made only of letters turns the same word in the text into a link to the box. Keep that for the name of a thing (`wallet`, `partner`), and give the other ids a digit (`found1`).
- A `|` inside a cell is written `\|`.
- Box types: `frontend` start and end, `backend` step or decision, `external` another system, `security` stops with an error, `database` error code and the flow goes on.

## 3. A flow page

Sections in this order, with these ids. Other pages link to them.

**Every flow page, also of a small flow, has a sequence diagram (`calls`) and a flow diagram (`flow`) in both guides.** A flow that calls no other system still has a caller, the app and what it reads or writes. The run refuses a page without one of them.

**User Guide**

| Id | Holds |
|---|---|
| `rc` | What the caller gets, the cause, and what to check. One row per error the caller can see |
| `<code>`, for example `rc68` | Only when one code has two causes that need different actions: a small decision diagram that separates them |
| `messages` | `@from-facts messages:<flow-id>`, nothing else: a successful request and response with the caller and each partner. Leave it out when the flow has no `messages` in its facts |
| `calls` | Sequence diagram of the successful path: the caller, the app as one actor, and each system or database it uses |
| `flow` | The full flow and its steps |
| `data` | What is stored per result. Leave it out when the flow stores nothing |
| `similar` | `@from-facts similar:<flow-id>`. Only when the brief names similar flows |
| `checklist` | What to do when somebody reports a failure, and the link back to `index.html` |

**Dev Guide**

| Id | Holds |
|---|---|
| `messages` | As in the User Guide |
| `calls` | Sequence diagram of the successful path, with the main parts of the app as actors |
| `flow` | The full flow and its steps |
| `writes` | What happens when a write fails. Leave it out when the flow stores nothing |
| `similar` | `@from-facts similar:<flow-id>`. Only when the brief names similar flows |
| `change` | What to check before a change, and the link back to `index.html` |

The two full flows show the same boxes and arrows. The labels differ in language, and in what the reader knows: `Service.Inquiry` for a developer, `Siapkan data` for an operator.

## 4. The full flow

**Every branch that changes the outcome has its box:** each validation error, status code, timeout, retry, fallback, flag, early return and rollback, with what follows it. Never write "other errors". Never leave a branch out because the drawing gets long.

- **The main path goes down.** The first box of each lane is on it.
- **One lane per decision.** Its error is beside it, in the same lane. At most 3 boxes per lane: with more, the steps don't fit beside the diagram.
- **A lane name is one short word,** at most half as long as the label of the lane's first box. The arrow from above crosses a longer one.
- **Label both arrows of a decision** (`yes`, `no`). Write the label as a question of at most 5 words. The full condition goes into the step.
- **An error that doesn't stop the flow** says what follows, in its label: `respCode 89, then logs`. Don't draw a long arrow back to the main path.
- **Work after an error with branches of its own** (a rollback that can fail too) gets a lane at the end, with no arrow to it. The errors name it: `422, then Release` points at the lane `Release`.
- **A retry** goes back only to the lane directly above, with the count on the arrow.
- **A shared part** of several flows is drawn on the page of the flow that owns it. The others show one box, and its step links to that page.
- **More than 25 lanes:** give a part of its own (for example the whole callback) a page `<flow-id>-<part>`. The box in the main flow stays, and its step links to that page.

## 5. The start page

The page begins with the config, the flows, the data that people change by hand (User Guide), the errors, and the log messages (User Guide): the sections `config`, `flows`, `data-tables`, `rc` and `logs`. The build puts them in this order. The answer links to the main sections. Copy the examples `page-examples/user/index.archify.md` and `page-examples/dev/index.archify.md`, with their sections, ids and order. Write only what the facts file doesn't hold:

| Section | Guide | You write |
|---|---|---|
| Answer | both | What the app does, for whom, and links to the main sections |
| `architecture` | both | The app and what it talks to, with one step or `@details` row per box. Dev Guide: its main parts too. At most 10 boxes: more don't fit the page |
| `dataflow` | both | Where data comes from and where it goes. The table `storage` below it holds the detail |
| `erd` | Dev | `@from-facts erd`, nothing else. A script draws the ERD from the table definitions, on pages of its own |
| `run` | User | Exact commands to start and stop the app that is installed, and what makes the start fail. Nothing about building, and no `git pull` **[checked]**: operators get a release |
| `setup` | Dev | Exact commands to build, test and run on a developer's computer; what happens at startup; what makes the start fail |
| `deployment` | both | `@from-facts deployment`, nothing else. The developer says how the app gets to production, and a script makes the page `deployment` from it. Never write such steps yourself, also when a Dockerfile, a Makefile or a pipeline shows some |
| `health` | User | Where the logs are, how to find one transaction, how to check that the app is healthy |
| `states` | both | Only with `FSM: on` and a state machine in the app state. One table per state machine (state-machines.md §6) |

**The architecture shows where each thing runs.** `@groups` puts every box in exactly one frame, and the frame has the name of a place: `Application server`, `Database server`, `Files on the application server`, `Partner network`. Take the place from the deploy files and the config. When they don't say it, use the kind of system (`Application`, `Database`, `Files`, `Other systems`), and don't guess a server name. Choose no direction: the build finds the layout.

Every table of §7 marked "start page" is on it. The build names the ones that are missing.

## 6. The page of a short flow

The same form, with less text. Copy the examples `reload-config.archify.md`. Sections in this order:

- **User Guide:** `rc` with `@from-facts if-failed:<flow-id>`, then `messages` as in §3, `calls`, `flow` and, when the brief names similar flows, `similar`.
- **Dev Guide:** `messages`, `calls`, `flow`, `similar` as above, then `errors` with `@from-facts errors:<flow-id>` and `@from-facts side-effects:<flow-id>`.

The rules of §4 hold: every branch has its box. A flow with one step and no error has three boxes, and that is enough: don't add boxes to make it look bigger. The answer links back to `index.html`.

## 7. Tables from the facts

`@from-facts <table>` on a line of its own. The script puts the table there at each build. Never copy such a table into a draft: a fact that is wrong is corrected in `docs/.docgen/facts/<app>.json`.

| Table | Guide | Where |
|---|---|---|
| `response-codes`: every error of every flow, with a link to its page. With more than 10 rows, the table is on the page `all-responses`, and the build puts a link and the codes here | both | start page |
| `flow-index`, `storage`, `config`, `glossary` | both | start page |
| `log-index`, `common-errors`, `config-effects`, `metrics`, `alerts`, `owners`, `data-tables` | User | start page |
| `deployment`: a link to the steps to production, and what nobody answered yet | both | start page |
| `erd`: a link to the ERD and to every table in it | Dev | start page |
| `notes:gotchas`, `notes:tech-debt` | Dev | start page |
| `notes:unverified`, `notes:contradictions`, `notes:security`: the marks of all pages | Dev | start page |
| `if-failed:<flow-id>` | User | the page of a short flow |
| `errors:<flow-id>`, `side-effects:<flow-id>` | Dev | the page of a short flow |
| `messages:<flow-id>`: the examples, with a table of all fields | both | the flow's page |
| `similar:<flow-id>` | both | the flow's page |

## 8. The text

- One idea per sentence. At most 28 words, and mostly fewer than 20.
- A step says what the reader can't see in the box: the config key, the limit, the exact log text, what is stored, what the caller gets.
- Names come from the code and are written as they are there: `respCode`, `PARTNER_RC_MAP`.
- No secret values: the key only. Card numbers show the first 6 and last 4 digits, account numbers too.

**User Guide:** semiformal Indonesian. No `Anda`, no `kamu`, no slang, no em or en dash. Technical terms stay English (request, retry, log). No file paths and no function names. Every error says what to check, and "hubungi developer" is never the only answer. Leave out what you couldn't verify, unless an operator would act wrongly without it. Then write it as unknown.

**Dev Guide:** cite the code as `` `path/from/repo/root.go:12-30` `` in the step that describes it. Every step that does something in the app's own code has one. What the code doesn't settle, what an old document says wrong, and security problems get a **mark** (conventions §6), a callout in the section it is about:

```
@callout id=retry-count level=warning title="Unverified"
| The number of retries comes from a library that isn't in the repo. |
```

**Hand-written text:** copy a `<!-- app-docs:keep -->` … `<!-- /app-docs:keep -->` block unchanged, with both marker lines, to the section it belongs to. A page can't hold `###` headings or `>` quotes: when the block has them, write them as bold text. A script puts back a block that you leave out, at the end of the page.

## 9. Check

`docs_tool.py pages --repo <repo> --app <app> --only <page>` builds the page in both guides and names each problem with its line. It finds a broken layout, boxes without a text, wrong code references, card numbers, secrets and the wrong voice. It doesn't know if the text is true.
