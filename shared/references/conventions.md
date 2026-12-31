# Conventions (template version 6)

Every agent and script in this plugin follows this file. The build (`docs_tool.py validate`) checks the parts marked **[checked]**, so breaking them shows up as a failure in the report.

## Contents
1. Two audiences, one truth
2. File layout
3. Sections
4. (not used)
5. Code references
6. Marks (Dev Guide only)
7. Secrets
8. Unknown production facts
9. Flows and their levels
10. (not used)
11. Owners and escalation
12. Other apps
13. The data guide (User Guide only)
14. Questions for the dev

---

## 1. Two audiences, one truth

| | Dev Guide | User Guide |
|---|---|---|
| Reader | A developer who will maintain the app after you | An operator who investigates incidents without asking devs |
| Language | Software-engineering English | Semiformal Bahasa Indonesia: natural, no slang, no "Anda" and no "kamu", no em/en dashes. Tech terms stay English. Business/domain terms stay in their original form. Humanized as the last writing step with humanizer-indonesia (`humanizer.md`). |
| Code refs | `path:line` for every process **[checked]** | Never a file path or line number **[checked]**. Env var names, table/queue/topic names, URLs, log commands and CLI commands are allowed and encouraged. |
| Marks | Unverified, contradiction, security finding (§6) | None **[checked]**. Uncertain behavior is simply left out. |
| Diagrams | Architecture, data flow, ERD, the full flow, the calls | Architecture, data flow, the full flow. The same boxes and arrows, with labels in Indonesian |

Both docs describe the same code at the same commit. If they disagree, one of them is wrong. The build compares the numbers and names of the two guides (numbers with units such as `30s` or `5 menit`, `ALL_CAPS` keys such as `PAYMENT_TIMEOUT_MS`, HTTP status codes) and warns on any fact the User Guide has and the Dev Guide doesn't **[checked, warning]**. It doesn't fix them: the final report lists each mismatch for a person to decide.

## 2. File layout

All paths are relative to the **repository root**. One `docs/` folder per repository.

```
docs/
├── .docgen/
│   ├── state.json            # global index (see state-schema.md)  — committed
│   ├── apps/<app-id>.json    # flows and sections of an app       — committed
│   ├── facts/<app-id>.json   # every table and list, as data      — committed (facts-schema.md)
│   ├── answers/<app-id>.json # the dev's answers                  — committed
│   ├── deployment/<app-id>.json # how it gets to production    — committed (the dev's answers)
│   ├── ddl/<app-id>.sql      # tables that the repo doesn't define — committed (the dev's export)
│   ├── .gitignore            # contains: .work/
│   └── .work/                # briefs, fragments, reviews, the built HTML pages — not committed
└── <app-id>/
    └── pages/                # page drafts (page-guide.md §1)     — committed
        ├── user/             # User Guide: index, <flow-id>
        └── dev/              # Dev Guide: the same names
```

`<app-id>`: kebab-case of the app folder name (`services/payment-api` → `payment-api`). On a name collision, use the full path (`services-payment-api`). A repo whose root is the app uses the repo name.

An app that was documented by version 4 of the plugin or older also has Markdown guides in `docs/<app-id>/` (`markdown` in its app state). They aren't updated any more. Read them for what the code doesn't say; never change them.

## 3. Sections

A **section** is what drift, reviews and fixes work on:

| Section | Where |
|---|---|
| `index` | The start page of a guide |
| `app-flow/<flow-id>` | The flow's page and its parts. Docs from before 7.1 have a section on the page `other-flows` for a short flow, until an update writes its page |
| `data-guide` | The User Guide's data pages, made from the facts (§13) |
| `app-flow` | The list of flows: no text, only the files where entry points are registered |

`<flow-id>` is kebab-case and stable: `create-payment`, `consume-order-created`, `page-checkout`, `cron-daily-settlement`. Never derive it from a heading, which can be reworded.

## 5. Code references

Dev Guide only. Write every reference as a plain span with the lines as they are in the code now **[checked]**:

```markdown
`services/payment/internal/handler/payment.go:42-88`
`app/Http/Controllers/OrderController.php:120`
```

- **A script turns it into a GitLab link** when it builds the page, pinned to the commit the text was written from, so it opens the right lines after the code moves on. Never write such a link yourself. Before you get a page to rewrite, a script has moved its references to where that code is now.
- The build checks that the file exists and that the lines are within it.
- No code snippets. Name the function or class in prose next to the reference: "`CreatePayment` handler (`internal/handler/payment.go:42-88`) validates the amount, then …".
- Reference where the process **runs**, not only where it's declared.

## 6. Marks (Dev Guide only)

Three marks, each a callout in the section it is about, with this exact title. The start page lists them all:

```
@callout id=retry-count level=warning title="Unverified"
| The number of retries comes from a library that isn't in the repo. Original author: Jane Doe (`a1b2c3d`, 2026-11-15). |
```

- `Unverified`: the code doesn't settle it. Get the original author with `docs_tool.py author <file> <start> <end>`. Write whatever it returns, even an "initial import" commit or a bot account.
- `Contradiction`: a README, an old document or a comment says one thing and the code does another. The code is the truth: describe what the code does, and say in the mark what disagrees.
- `Security finding`: for example a hardcoded database password, with its `path:line` and without the value.

A review finding that two corrections didn't solve is shown by a script as a warning in its section (`open_errors` in the app state). Never write or remove such a warning.

## 7. Secrets

- Config sections list **keys only**, with a placeholder that shows the expected shape: `DB_PASSWORD=<database password>`, `PAYMENT_GATEWAY_URL=<https://gateway.example.com>`, `JWT_TTL=<seconds, e.g. 3600>`.
- Never copy a real value from `.env*`, config files, CI variables or source code, in either doc **[checked]**. Non-secret defaults (ports, timeouts, feature flags) may be shown as "default: 8080".
- Hardcoded secrets found in source → security-finding mark plus a dev-notes entry, value redacted.
- **Card numbers (PAN)** from seed files, fixtures, tests or logs: only masked, first 6 and last 4 digits (`411111******1111`), in the pages and the facts file **[checked]**. The build fails any 13 to 19 digit number that passes the Luhn check (`docs_tool.py pan-check <files>` checks files before you finish). Mask account numbers the same way.

## 8. Unknown production facts

**How the app gets to production** isn't yours to find out. The pipeline asks the dev, saves the answers in `docs/.docgen/deployment/<app-id>.json`, and a script shows them in both guides. Never write deployment steps, and never edit that file.

Operators need other production facts too (where logs go, health check URL, per-environment config) that often live outside the repo. Look in Dockerfile, docker-compose, Helm/k8s manifests, `.gitlab-ci.yml`, Procfile, systemd units and Makefile first. When nothing in the repo says, write the placeholder (it isn't a mark, so it appears in both guides):

- Dev Guide: `Unknown: not in this repository. Fill in manually.`
- User Guide: `Belum diketahui: tidak ada di repository ini. Mohon diisi manual.`

**Filling them in.** A person replaces a prose placeholder with a **keep block**, which no rewrite removes:

```markdown
<!-- app-docs:keep -->
Log production ada di Kibana, index `payment-prod`.
<!-- /app-docs:keep -->
```

Agents copy keep blocks with their two marker lines (a page has no `###` headings and no `>` quotes: write those as bold text); a script puts back any that a rewrite dropped, at the end of the same page. The page doesn't show the marker lines. Tables from the facts (alerts, owners and escalation) can't hold a keep block; their placeholder names the field to fill in the facts file instead (`manual.alerts`, `manual.owners`, `manual.escalation`, facts-schema.md).

Don't guess a team or a channel for alerts or escalation: the tables from the facts print their own placeholder until someone fills `manual` in the facts file.

## 9. Flows and their levels

A **flow** is one entry point into the app: HTTP endpoint, gRPC method, queue/topic consumer, scheduled job, CLI command, (frontend) a page/route, or an **ISO 8583 message**.

- **ISO 8583:** one flow per MTI and processing code that the app routes on its own path, labelled `<MTI>/<processing code>` (`0200/011000`, kind `iso8583`), with the request MTI (the response MTI is part of the flow). Reversals (`0400`/`0420`), advices (`0220`) and network messages (`0800` sign-on, echo) are flows too when the app handles them. Look for the switch or map on MTI and DE 3 (`case "0200"`, a handler map, a `processingCode` lookup).
- **Routing in a table:** when the link from MTI and processing code to a handler is in a database table (a `TRX_TYPE` row naming a class), the code alone can't list the flows. List the handlers you find, say in your summary that the list may be incomplete, and ask the dev for an export of that table (§14). Don't guess rows.

- Every detected flow is in `apps/<app-id>.json`, and so in the flow table of both guides.
- Every flow has one of three **levels**. A script gives the level (`flow_levels.py`); you never write it:

  | Level | In the guides | Which flows |
  |---|---|---|
  | `full` | A page with two diagrams: every step and branch, and the calls in order. Opus reviews it **[checked: the page and both diagrams exist]** | Flows with a risk: they move money, make a change that a person can't easily reverse, or call another system. At most 15 per app, riskiest first; the dev can change the list |
  | `short` | A smaller page with the same two diagrams. Sonnet reviews it **[checked: the page and both diagrams exist]** | Every other flow, plain reads and health checks too |
  | `list` | A row of the flow table that links to the page of the similar flow, and a row in the table of that page | Flows documented on the page of a similar flow |

- **Effects.** The level follows from each flow's `effects`, which the app agent takes from the code alone:
  - `money`: moves money, changes a balance or a limit, or decides on a payment
  - `irreversible`: a change that a person can't easily reverse: a message or email to a customer, a file or message to a partner, a delete, a settlement or closed period
  - `external`: calls another system: anything outside this app's own process and database, such as another service or app (also one in this repo), a third-party API, a message broker, a mainframe. Its own database, cache or files don't count
  - `write`: any other change to stored data
  - `logic`: changes nothing, but decides or computes something a reader must understand (login, a price, a permission check)
  - none (`[]`): only reads and returns
- **Similar flows.** Flows that run the same steps on other data (create, update or delete of ten master tables) are documented once: the clearest one is the lead, and each of the others gets `same_as: "<lead's id>"`. The lead's page has a table that says what is different in each (`similar:<flow-id>`). Same steps means the same validations, order and error exits, not only the same HTTP verb. Flows with different risks are never similar: a script separates them again.
- **The dev's pick.** An app with more than 10 flows: the pipeline asks the dev which flows are full: the rule's list, all of them, or patterns (`payment/*` on entry paths, `0200/*` on labels). The dev can save the choice (`state.json → apps.<id>.flow_pick`); later runs then ask only about new flows. `docs_tool.py flow-pick` makes the guides match.
- Grouping in the index follows the code's own modules/domains.
- **Groups for every flow.** Give **every** flow a `group`, so a flow that gets a section later lands with the code it shares. A group holds at most 8 flows: split a larger shared core by module. A group is also a chunk: in chunk mode, one group is written, reviewed and shown to the dev at a time.

## 11. Owners and escalation

The User Guide's table `owners` tells an operator who to contact. Take it from `docs_tool.py owners --root <app root>`, never from memory or from names seen in commit messages:

- **CODEOWNERS covers the app:** its owners are both the owners and the escalation target. The script reads the first file GitLab would use (`CODEOWNERS`, then `docs/CODEOWNERS`, then `.gitlab/CODEOWNERS`) and applies GitLab's rules: last match wins inside a `[section]`, sections add up.
- **No rule covers it:** owners are the top 3 committers to the app's folder over the last 6 months, and escalation is the unknown placeholder (§8). Committers know the code; that doesn't make them on call.
- **Manual override:** `manual.owners` and `manual.escalation` in the facts file win over both. Use them when the escalation target isn't in CODEOWNERS.
- The table is rendered from a snapshot taken once per run, so it doesn't change between runs just because time passed.
- Write names and GitLab handles exactly as returned. Say where they came from ("dari CODEOWNERS", "dari riwayat commit 6 bulan terakhir"), so a reader knows how much to trust it.

## 12. Other apps

When a flow calls another app, write it as `[wallet](app:wallet)`, with the app id that your prompt's "Other apps" gives, and say what is sent and what comes back. On published pages this is a link to the same guide of that app; until then it's plain text.

## 13. The data guide (User Guide only)

Operators sometimes add or change **master and config data** by hand in the database: products, packages, routing, fees, BINs. The User Guide's data pages tell them how, one page per table. The data agent writes them as facts (`facts-schema.md`, `data`); a script makes the pages. Nothing else in the guides writes SQL.

- **Which tables:** master and config tables only: the app reads them and doesn't write them (people or another app do), or they hold settings. Never transaction, log or queue tables. The agent proposes the list; the dev confirms it before anything is written.
- **Schema:** from the repo's DDL (`*.sql`, migrations, or the export of a developer in `docs/.docgen/ddl/`) when it exists, else from the code (SQL strings, ORM mappings, sqlc queries). A type the code doesn't make clear is written with `type_assumed: true`; the guide shows it as "(asumsi)". The same for how a new row gets its key (`new_id`: sequence, identity, `MAX+1`, a business code).
- **Every table gets four changes:** add, modify, delete, and deactivate (or `no_deactivate` with the reason, when there's no status column). Each has a check before, the change, a verify after and a rollback. A change to an existing row targets it by its key, so it hits one row **[checked]**. Write bare statements: the renderer adds the transaction for the database (`dialect`) **[checked]**.
- **Delete and deactivate:** show both. When other tables point at the row (`referenced_by`), the delete check counts them, and the guide says to prefer deactivating.
- **After a change:** say what makes the app see it: a restart, a reload endpoint or command, a cache TTL (`refresh`). Look for the reload mechanism in the code before you write "restart".
- **Values:** what each code means (`A` = aktif), from the code's constants and enums. When the code doesn't say, `values_unknown: true`: the guide prints a placeholder that points at `manual.values` in the facts file.
- **Secrets:** a column holding keys (ZPK, ZMK, TMK, BDK), passwords or tokens is `secret: true`. It never has a sample value **[checked]**, and its SQL never sets a literal for it: the guide tells the operator to use the official key process (key ceremony) instead.
- **Samples** from seed files and fixtures may be shown, with card and account numbers masked (§7) **[checked]**.
- **Stored procedures:** the code only shows `CALL proc_x`. The dev is asked for the source each run; it's read for that run and never kept. Without it, the table says the procedure's effect is unknown. When an earlier run had the source and this one hasn't, keep what the earlier run wrote; if the code that calls the procedure changed since, add `may_be_old` with what changed.
- **SQL is allowed here only:** these are the only pages of the User Guide with SQL and with the "(asumsi)" mark. The other User Guide rules (no file paths, semiformal voice) still hold.
- **Every table and column the SQL names exists** in the code or the repo's `.sql` files **[checked]**: a made-up name fails.
- **Workspace:** a workspace run also writes one **Data Guide** for all services (`<workspace>/data-guide.md`, by `docs_tool.py data-guide` from every service's facts). A table several services use appears once, with what each service needs after a change; where services disagree (a column's type, a value's meaning, the SQL), both versions are shown with a "Tidak konsisten" note.

## 14. Questions for the dev

When the code can't answer something the reader needs (where a routing table lives, what a status code means, which of two configs production uses), ask the dev instead of guessing:

- Write the question to the file your prompt names under "Questions for the dev": `{"questions": [{"question": "…", "context": "what you found, where"}]}`. One question per unknown; short and answerable.
- First read "Dev answers" from your prompt: never ask what is already answered, and use the answers as facts (an answer of `unknown` means: keep it marked as unknown).
- Data types and keys are not questions: mark them assumed (§13). Ask when a wrong guess would mislead the reader.
- The pipeline asks the dev at the next stop (the flow pick, or the review after a chunk) and the fixer applies the answers. Keep working meanwhile: write what you know and mark the rest.
