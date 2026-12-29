# Page guide

How to write the draft of a guide page. A script builds the HTML page from it, with archify.

**One page answers one question of one reader.** The reader opens it during an incident or before a change, and looks for one line. Put that line first. Write a fact once: when a table says it, the steps don't repeat it.

## 1. Files

`docs/<app>/pages/user/` holds the User Guide (Bahasa Indonesia, for operators) and `docs/<app>/pages/dev/` the Dev Guide (English, for developers). One draft per page: `<page>.archify.md`.

| Page | Name |
|---|---|
| Start page | `index` |
| Data input page, User Guide only | `data` |
| A flow | the flow id, the same name in both guides |
| A part of a very large flow (§4) | `<flow-id>-<part>` |

Link to another page with `[text](<page>.html)` or `[text](<page>.html#<section>)`, and to a section of the same page with `[text](block:<id>)`.

## 2. The draft language

Copy the forms from the examples: `page-examples/user/inquiry.archify.md` and `page-examples/dev/inquiry.archify.md`. Use only what they use:

| Form | Rules |
|---|---|
| `# Title {#id}` | The question the page answers. Under it: a short answer, then at most 4 bullets, then `@answer scope="<App> · <entry>"` |
| `## Question {#id}` | A section. At least one per page |
| `@workflow id=… title="…"` | `role <type>` names a color, `lane <id>` a row. Box: `id`, `label`, `type`, `lane`. Arrow: `a > b`, `label` |
| `@sequence id=… title="…"` | `actor`, `phase`, and messages `from`, `to`, `label` (`return` for an answer) |
| `@steps id=…` | One row per step: `id`, `title`, `text`, the diagram's id, the box it explains |
| `@details diagram=…` | One row per box that has no step: the box, `text` |
| `@callout`, tables, `- [ ]` lists | As in the examples |

- Every id is used once in the whole draft, the ids of step rows included.
- Every box has a text, from its step or from `@details`: the interactive view shows it when the reader clicks the box.
- A box id made only of letters turns the same word in the text into a link to the box. Keep that for the name of a thing (`wallet`, `partner`), and give the other ids a digit (`found1`).
- A `|` inside a cell is written `\|`.
- Box types: `frontend` start and end, `backend` step or decision, `external` another system, `security` stops with an error, `database` error code and the flow goes on.

## 3. A flow page

Sections in this order, with these ids. Other pages link to them.

**User Guide**

| Id | Holds |
|---|---|
| `rc` | What the caller gets, the cause, and what to check. One row per error the caller can see |
| `<code>`, for example `rc68` | Only when one code has two causes that need different actions: a small decision diagram that separates them |
| `flow` | The full flow and its steps |
| `data` | What is stored per result. Leave it out when the flow stores nothing |
| `checklist` | What to do when somebody reports a failure, and the link back to `index.html` |

**Dev Guide**

| Id | Holds |
|---|---|
| `calls` | Sequence diagram of the successful path. Only when the flow calls another system |
| `flow` | The full flow and its steps |
| `writes` | What happens when a write fails. Leave it out when the flow stores nothing |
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

## 5. The text

- One idea per sentence. At most 28 words, and mostly fewer than 20.
- A step says what the reader can't see in the box: the config key, the limit, the exact log text, what is stored, what the caller gets.
- Names come from the code and are written as they are there: `respCode`, `PARTNER_RC_MAP`.
- No secret values: the key only. Card numbers show the first 6 and last 4 digits, account numbers too.

**User Guide:** semiformal Indonesian. No `Anda`, no `kamu`, no slang, no em or en dash. Technical terms stay English (request, retry, log). No file paths and no function names. Every error says what to check, and "hubungi developer" is never the only answer. Leave out what you couldn't verify, unless an operator would act wrongly without it. Then write it as unknown.

**Dev Guide:** cite the code as `` `path/from/repo/root.go:12-30` `` in the step that describes it. Every step that does something in the app's own code has one. Mark what the code doesn't settle with `Unverified:` and the reason.

## 6. Check

`docs_tool.py pages --repo <repo> --app <app> --only <page>` builds the page in both guides and names each problem with its line. It finds broken layout, boxes without a text, wrong code references, card numbers, secrets and the wrong voice. It doesn't know if the text is true.
