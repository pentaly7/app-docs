# Conventions (template version 5)

Every agent and script in this plugin follows this file. The validator (`docs_tool.py validate`) checks the parts marked **[checked]**, so breaking them shows up as a failure in the report.

## Contents
1. Two audiences, one truth
2. File layout
3. Section anchors and IDs
4. Section subtitle
5. Code references
6. Marks (dev doc only, with two exceptions)
7. Secrets
8. Unknown deployment facts
9. Flows and their levels
10. When to split a doc
11. Owners and escalation
12. Links to other apps
13. The data guide (User Guide only)
14. Questions for the dev

---

## 1. Two audiences, one truth

| | Dev doc | Operator guide |
|---|---|---|
| Reader | A developer who will maintain the app after you | An operator who investigates incidents without asking devs |
| Language | Software-engineering English | Semiformal Bahasa Indonesia: natural, no slang, no "Anda" and no "kamu", no em/en dashes. Tech terms stay English. Business/domain terms stay in their original form. Humanized as the last writing step with humanizer-indonesia (`humanizer.md`). |
| Code refs | `path:line` for every process **[checked]** | Never a file path or line number **[checked]**. Env var names, table/queue/topic names, URLs, log commands and CLI commands are allowed and encouraged. |
| Marks | Unverified, contradiction, security finding, removed, diagram-outdated | Only removed and diagram-outdated. Uncertain behavior is simply left out. |
| Diagrams | Structure, startup, flowchart + sequence per full flow, data-flow, all colored with a legend (`diagrams.md`) | The same files: structure and startup go in `how-it-works` |

Both docs describe the same code at the same commit. If they disagree, one of them is wrong. The validator compares the facts in each section that exists in both guides (numbers with units such as `30s` or `5 menit`, `ALL_CAPS` keys such as `PAYMENT_TIMEOUT_MS`, HTTP status codes) and warns on any fact the User Guide has and the Dev Guide doesn't **[checked, warning]**. It doesn't fix them: the final report lists each mismatch for a person to decide.

## 2. File layout

All paths are relative to the **repository root**. One `docs/` folder per repository.

```
docs/
├── .docgen/
│   ├── state.json            # global index (see state-schema.md)  — committed
│   ├── apps/<app-id>.json    # per-app section map               — committed
│   ├── facts/<app-id>.json   # every table and list, as data      — committed (facts-schema.md)
│   ├── specs/<app-id>/       # what each draw.io diagram is drawn from — committed
│   ├── .gitignore            # contains: .work/
│   └── .work/                # briefs, fragments, reviews         — not committed
└── <app-id>/
    ├── dev-guide.md          # single mode
    ├── operator-guide.md     # single mode
    ├── dev/                  # split mode (replaces dev-guide.md)
    ├── operator/             # split mode (replaces operator-guide.md)
    └── diagrams/              # draw.io mode; names in diagrams.md §3
        ├── <flow-id>.flow.drawio.svg
        ├── <flow-id>.seq.drawio.svg
        └── ...
```

`<app-id>`: kebab-case of the app folder name (`services/payment-api` → `payment-api`). On a name collision, use the full path (`services-payment-api`). A repo whose root is the app uses the repo name.

Split mode file names (number prefix keeps Docmost order):

```
dev/01-overview.md  02-structure.md  03-setup.md  04-startup.md
dev/05-app-flow/00-index.md  05-app-flow/<NN>-<flow-id>.md
dev/06-data-flow.md  07-dev-notes.md  08-glossary.md

operator/01-setup.md  02-how-it-works.md
operator/03-app-flow/00-index.md  03-app-flow/<NN>-<flow-id>.md
operator/04-data-flow.md  05-troubleshooting.md  05a-log-index.md  05b-alerts.md  05c-owners.md  05d-data-guide.md  06-glossary.md

dev/05b-state-machine/00-index.md  05b-state-machine/<NN>-<machine-id>.md        # only with fsm
operator/03b-state-machine/00-index.md  03b-state-machine/<NN>-<machine-id>.md   # only with fsm
```

## 3. Section anchors and IDs

Put an anchor comment on the line directly above every `##` and `###` heading the plugin owns:

```markdown
<!-- docgen:section id="app-flow/create-payment" -->
### Create payment (`POST /v1/payments`)
```

- IDs are stable. Never derive them from the heading text, which can be translated or reworded. Use the flow ID for flows.
- Top-level IDs **[checked]**:
  - dev: `overview`, `structure`, `setup`, `startup`, `app-flow`, `data-flow`, `dev-notes`, `glossary`
  - operator: `setup`, `how-it-works`, `app-flow`, `data-flow`, `troubleshooting`, `log-index`, `alerts`, `owners`, `data-guide`, `glossary` (`data-guide` is written by the data agent, §13)
  - both, only when the app has `fsm` on and a state machine was found: `state-machine` plus `state-machine/<machine-id>` per machine (`state-machines.md`)
- A flow has the ID `app-flow/<flow-id>` in **both** docs.
- `<flow-id>` is kebab-case and stable: `create-payment`, `consume-order-created`, `page-checkout`, `cron-daily-settlement`.

## 4. Section subtitle

The line directly under every anchored heading **[checked]**:

```markdown
> generated at `a1b2c3d` on `main`, 2026-11-15, run by Jane Doe
```

- Short SHA (7 characters), branch, date (YYYY-MM-DD), `git config user.name` of whoever ran the plugin. All four values come from `docs_tool.py meta`.
- It says **generated**, not verified: it records which commit the text was written from and who ran the plugin. Nobody signed off on it.
- Write the subtitle **without** a dirty mark. `docs_tool.py stamp` adds ` + uncommitted changes` afterwards, only to sections whose own files have uncommitted changes (and removes it once they're committed):
  ```markdown
  > generated at `a1b2c3d` + uncommitted changes on `feature/x`, 2026-11-15, run by Jane Doe
  ```
- Same format in the User Guide. It isn't a mark, it's provenance.
- Only update the subtitle of a section you actually re-checked.
- Docs from template version 2 (`· verified by`) are converted by `docs_tool.py migrate`; don't rewrite them by hand.

## 5. Code references

Dev Guide only. Every reference is a GitLab permalink pinned to the **section's** commit, so it opens the exact lines the text was written from, even after the code moves on **[checked]**:

```markdown
[`services/payment/internal/handler/payment.go:42-88`](https://gitlab.example.com/team/shop/-/blob/a1b2c3d4e5f6/services/payment/internal/handler/payment.go#L42-88)
[`app/Http/Controllers/OrderController.php:120`](https://gitlab.example.com/team/shop/-/blob/a1b2c3d4e5f6/app/Http/Controllers/OrderController.php#L120)
```

- The link base is `meta.web_url`; the commit is the full SHA from `meta.sha` for the section you're writing. Link text stays the plain `path:line` span, so the doc still reads well as plain text.
- Marks (§6) use the same linked form.
- `meta.web_url` is null (no `origin` remote): write the plain span without a link. The validator only asks for links when a remote exists.
- `meta.head_pushed` is false: write the links anyway. They 404 until the commit is pushed; the final report says so.
- The validator checks that the file exists at the section's commit, that the lines are within the file, that the link points at the section's commit, and warns when none of the functions named in the same sentence appear in the cited lines.
- No code snippets. Name the function or class in prose next to the reference: "`CreatePayment` handler ([`.../payment.go:42-88`](…)) validates the amount, then …".
- Reference where the process **runs**, not only where it's declared.

## 6. Marks

Each mark is a blockquote line that starts with the marker exactly as shown, so it can be found by grep.

Dev doc only:

```markdown
> ⚠️ **Unverified:** <what is unclear, one sentence>. Original author: <name> (`<short-sha>`, <YYYY-MM-DD>).
> ⚠️ **Contradiction:** <source, e.g. README.md> says <X>; code does <Y> (`path:line`).
> 🔒 **Security finding:** <what, e.g. hardcoded DB password> at `path:line` (value redacted).
```

- Get the original author with `docs_tool.py author <file> <start> <end>`. Write whatever it returns, even an "initial import" commit or a bot account. Don't look for a better name.
- Every security finding also goes into the **Security findings** list in `dev-notes`.
- Contradictions come from READMEs, old docs, wiki exports or code comments that disagree with the code. The code is the truth. Describe what the code does, and mark the contradiction.

Both docs:

```markdown
> 🗑️ **Removed in `<short-sha>`** (<YYYY-MM-DD>): <one line on what replaced it, or "no replacement">.
> 🖼️ **Diagram possibly outdated:** code changed in `<short-sha>`; rerun with draw.io to redraw.
```

Written by a script, never by an agent, when two corrections didn't solve a serious review finding (app state `open_errors`):

```markdown
> ⚠️ **Known error:** <what is wrong>. …                 (Dev Guide)
> ⚠️ **Bagian ini belum benar:** <apa yang salah>. …     (User Guide)
```

- Removed sections stay in the doc, marked. Never delete them.
- "Diagram possibly outdated" appears only when a section has a `.drawio.svg` diagram, its code changed, and the current run has no draw.io. Leave the old diagram in place.

## 7. Secrets

- Config sections list **keys only**, with a placeholder that shows the expected shape: `DB_PASSWORD=<database password>`, `PAYMENT_GATEWAY_URL=<https://gateway.example.com>`, `JWT_TTL=<seconds, e.g. 3600>`.
- Never copy a real value from `.env*`, config files, CI variables or source code, in either doc **[checked]**. Non-secret defaults (ports, timeouts, feature flags) may be shown as "default: 8080".
- Hardcoded secrets found in source → security-finding mark plus a dev-notes entry, value redacted.
- **Card numbers (PAN)** from seed files, fixtures, tests or logs: only masked, first 6 and last 4 digits (`411111******1111`), in both docs, the facts file and diagram labels **[checked]**. The validator fails any 13 to 19 digit number that passes the Luhn check (`docs_tool.py pan-check <files>` checks files before you finish). Mask account numbers the same way.

## 8. Unknown deployment facts

Operators need production facts (where logs go, health check URL, per-environment config, how it's deployed) that often live outside the repo. Look in Dockerfile, docker-compose, Helm/k8s manifests, `.gitlab-ci.yml`, Procfile, systemd units and Makefile first. When nothing in the repo says, write the placeholder (it isn't an uncertainty mark, so it appears in both docs):

- Dev: `_Unknown — not in this repository. Fill in manually._`
- Operator: `_Belum diketahui: tidak ada di repository ini. Mohon diisi manual._`

**Filling them in.** A person replaces a prose placeholder with a **keep block**, which no rewrite removes:

```markdown
<!-- app-docs:keep -->
Deploy lewat ArgoCD, app `payment-prod`, namespace `payments`.
<!-- /app-docs:keep -->
```

Agents copy keep blocks unchanged; a script puts back any that a rewrite dropped, at the end of the same section. Rendered tables (alerts, owners and escalation) can't hold a keep block; their placeholder names the field to fill in the facts file instead (`manual.alerts`, `manual.owners`, `manual.escalation`, facts-schema.md).

Don't guess a team or a channel for alerts or escalation: the rendered tables print their own placeholder until someone fills `manual` in the facts file.

## 9. Flows and their levels

A **flow** is one entry point into the app: HTTP endpoint, gRPC method, queue/topic consumer, scheduled job, CLI command, (frontend) a page/route, or an **ISO 8583 message**.

- **ISO 8583:** one flow per MTI and processing code that the app routes on its own path, labelled `<MTI>/<processing code>` (`0200/011000`, kind `iso8583`), with the request MTI (the response MTI is part of the flow). Reversals (`0400`/`0420`), advices (`0220`) and network messages (`0800` sign-on, echo) are flows too when the app handles them. Look for the switch or map on MTI and DE 3 (`case "0200"`, a handler map, a `processingCode` lookup).
- **Routing in a table:** when the link from MTI and processing code to a handler is in a database table (a `TRX_TYPE` row naming a class), the code alone can't list the flows. List the handlers you find, say in your summary that the list may be incomplete, and ask the dev for an export of that table (§14). Don't guess rows.

- Every detected flow appears in **both** docs and in `apps/<app-id>.json` **[checked]**.
- Every flow has one of three **levels**. A script gives the level (`flow_levels.py`); you never write it:

  | Level | In the guides | Which flows |
  |---|---|---|
  | `full` | A section with steps, a flowchart, and a sequence diagram with its story when it calls another system **[checked]** | Flows with a risk: they move money, make a change that a person can't easily reverse, or call another system. At most 15 per app, riskiest first; the dev can change the list |
  | `short` | A section with steps and errors, no diagram (`flow-template.md`, Short sections) **[checked]** | Every other flow that has an effect |
  | `list` | A row of the flow index (dev: flow, purpose, `path:line`; operator: flow, purpose, what to check when it fails) | Plain reads, health checks, metrics, static pages, and flows documented in a similar flow's section |

- **Effects.** The level follows from each flow's `effects`, which the app agent takes from the code alone:
  - `money`: moves money, changes a balance or a limit, or decides on a payment
  - `irreversible`: a change that a person can't easily reverse: a message or email to a customer, a file or message to a partner, a delete, a settlement or closed period
  - `external`: calls another system (diagrams §1). Its own database, cache or files don't count
  - `write`: any other change to stored data
  - `logic`: changes nothing, but decides or computes something a reader must understand (login, a price, a permission check)
  - none (`[]`): only reads and returns
- **Similar flows.** Flows that run the same steps on other data (create, update or delete of ten master tables) are documented once: the clearest one is the lead, and each of the others gets `same_as: "<lead's id>"`. The lead's section has a table that says what is different in each (`similar:<flow-id>`). Same steps means the same validations, order and error exits, not only the same HTTP verb. Flows with different risks are never similar: a script separates them again.
- **The dev's pick.** An app with more than 10 flows: the pipeline asks the dev which flows are full: the rule's list, all of them, or patterns (`payment/*` on entry paths, `0200/*` on labels). The dev can save the choice (`state.json → apps.<id>.flow_pick`); later runs then ask only about new flows. `docs_tool.py flow-pick` makes the guides match: placeholders for flows with a section, sections of flows that lost theirs removed.
- Grouping in the index follows the code's own modules/domains.
- **Groups for every flow.** Give **every** flow a `group`, so a flow that gets a section later lands with the code it shares. A group holds at most 8 flows: split a larger shared core by module. A group is also a chunk: in chunk mode, one group is written, reviewed and shown to the dev at a time.

## 10. When to split a doc

Split mode (one file per section, one Docmost page per file) when **any** is true:
- The repo has more than 10 apps. Then **all** apps in it split.
- A backend app has more than 50 HTTP/gRPC endpoints.
- A frontend app has more than 10 pages/routes.

Workers, consumers, CLIs, cron apps and libraries otherwise always use single mode.

## 11. Owners and escalation

The User Guide's `owners` section tells an operator who to contact. Take it from `docs_tool.py owners --root <app root>`, never from memory or from names seen in commit messages **[checked: section exists]**:

- **CODEOWNERS covers the app:** its owners are both the owners and the escalation target. The script reads the first file GitLab would use (`CODEOWNERS`, then `docs/CODEOWNERS`, then `.gitlab/CODEOWNERS`) and applies GitLab's rules: last match wins inside a `[section]`, sections add up.
- **No rule covers it:** owners are the top 3 committers to the app's folder over the last 6 months, and escalation is the unknown placeholder (§8). Committers know the code; that doesn't make them on call.
- **Manual override:** `manual.owners` and `manual.escalation` in the facts file win over both. Use them when the escalation target isn't in CODEOWNERS.
- The table is rendered from a snapshot taken once per run, so it doesn't change between runs just because time passed.
- Write names and GitLab handles exactly as returned. Say where they came from ("dari CODEOWNERS", "dari riwayat commit 6 bulan terakhir"), so a reader knows how much to trust it.

## 12. Links to other apps

When a flow calls another app, link to that app's guide of the same kind: Dev Guide to Dev Guide, User Guide to User Guide. Take the targets from the prompt's "Other apps" list; never guess a path.

- **Same repo:** a relative link from this file to the other app's guide file (`../order-worker/operator-guide.md`), so it works in GitLab and in a local checkout.
- **Another repo in the workspace:** the GitLab link the prompt gives (`https://gitlab…/team/wallet/-/blob/main/docs/wallet/operator-guide.md`). Never a relative path that leaves the repo: it breaks in GitLab.
- **Not documented yet:** the app's name in backticks, no link.

Write the link in the markdown and nothing else. Sync turns a User Guide link into the target's Docmost page, or into plain text until that page exists; the markdown keeps its GitLab link.

## 13. The data guide (User Guide only)

Operators sometimes add or change **master and config data** by hand in the database: products, packages, routing, fees, BINs. The User Guide's `data-guide` section tells them how, table by table. The data agent writes it as facts (`facts-schema.md`, `data`); `docs_tool.py render` writes the section. Nothing else in the guides writes SQL.

- **Which tables:** master and config tables only: the app reads them and doesn't write them (people or another app do), or they hold settings. Never transaction, log or queue tables. The agent proposes the list; the dev confirms it before anything is written.
- **Schema:** from the repo's DDL (`*.sql`, migrations) when it exists, else from the code (SQL strings, ORM mappings, sqlc queries). A type the code doesn't make clear is written with `type_assumed: true`; the guide shows it as "(asumsi)". The same for how a new row gets its key (`new_id`: sequence, identity, `MAX+1`, a business code).
- **Every table gets four changes:** add, modify, delete, and deactivate (or `no_deactivate` with the reason, when there's no status column). Each has a check before, the change, a verify after and a rollback. A change to an existing row targets it by its key, so it hits one row **[checked]**. Write bare statements: the renderer adds the transaction for the database (`dialect`) **[checked]**.
- **Delete and deactivate:** show both. When other tables point at the row (`referenced_by`), the delete check counts them, and the guide says to prefer deactivating.
- **After a change:** say what makes the app see it: a restart, a reload endpoint or command, a cache TTL (`refresh`). Look for the reload mechanism in the code before you write "restart".
- **Values:** what each code means (`A` = aktif), from the code's constants and enums. When the code doesn't say, `values_unknown: true`: the guide prints a placeholder that points at `manual.values` in the facts file.
- **Secrets:** a column holding keys (ZPK, ZMK, TMK, BDK), passwords or tokens is `secret: true`. It never has a sample value **[checked]**, and its SQL never sets a literal for it: the guide tells the operator to use the official key process (key ceremony) instead.
- **Samples** from seed files and fixtures may be shown, with card and account numbers masked (§7) **[checked]**.
- **Stored procedures:** the code only shows `CALL proc_x`. The dev is asked for the source each run; it's read for that run and never kept. Without it, the table says the procedure's effect is unknown. When an earlier run had the source and this one hasn't, keep what the earlier run wrote; if the code that calls the procedure changed since, add `may_be_old` with what changed.
- **SQL is allowed here only:** it's the one User Guide section with SQL and with the "(asumsi)" mark. The other User Guide rules (no file paths, semiformal voice) still hold.
- **Every table and column the SQL names exists** in the code or the repo's `.sql` files **[checked]**: a made-up name fails.
- **Workspace:** in a workspace run, each service's section only points at the workspace's one **Data Guide** page (`<workspace>/data-guide.md`, written by `docs_tool.py data-guide` from every service's facts). A table several services use appears once, with what each service needs after a change; where services disagree (a column's type, a value's meaning, the SQL), both versions are shown with a "Tidak konsisten" note.

## 14. Questions for the dev

When the code can't answer something the reader needs (where a routing table lives, what a status code means, which of two configs production uses), ask the dev instead of guessing:

- Write the question to the file your prompt names under "Questions for the dev": `{"questions": [{"question": "…", "context": "what you found, where"}]}`. One question per unknown; short and answerable.
- First read "Dev answers" from your prompt: never ask what is already answered, and use the answers as facts (an answer of `unknown` means: keep it marked as unknown).
- Data types and keys are not questions: mark them assumed (§13). Ask when a wrong guess would mislead the reader.
- The pipeline asks the dev at the next stop (the flow pick, or the review after a chunk) and the fixer applies the answers. Keep working meanwhile: write what you know and mark the rest.
