# README template

A README is the front door: someone lands on the repo or app folder in GitLab and needs to know what this is, how to run it, and where the full docs are. It's a **condensed copy of the Dev Guide**, **rendered by `docs_tool.py readme`** (no model) and rewritten in full on every `/app-docs:readme` run. This file describes what the script produces; change the script to change the README.

Where each part comes from, all on the Dev Guide's start page or in the facts: the title and the summary (the answer of `index`), Quick start (the first code block of the section `setup`), Configuration (facts `config`), Flows (facts `flows`), Owners (CODEOWNERS or git), footer (the oldest section). Old README claims are dropped, because nothing is copied from the old README; the ones the Dev Guide marked as contradictions are listed in the run's report.

## What the script guarantees

- Only what the Dev Guide and facts say; English; no code references and no marks; secrets as keys and placeholders, exactly as in the facts.
- Links relative to the README's folder.

## Per-app README (`<app root>/README.md`, or the repo root for a single-app repo)

~~~markdown
# <App name>

<the answer of the start page: what it does, for whom>

## Quick start
```bash
cp .env.example .env    # fill in the keys below
make run
make test
```

## Configuration
| Key | Required | Meaning | Example / default |
|---|---|---|---|
<every key from the facts, same placeholders>

## Flows
| Flow | Purpose |
|---|---|
<every flow, without code refs>

## Documentation
- [Dev Guide](<dev_guide>): how it works, with code references (English)
- [User Guide](<user_guide>): running and troubleshooting, for operators (Bahasa Indonesia)

## Owners
<from the plan's owners: CODEOWNERS entries as written, or "Most active in the last 6 months: Name <email>, …">

---
<sub>Docs generated from `<short verified_sha>` on `<verified_branch>`, <verified_date> (the oldest section of the Dev Guide).</sub>
~~~

## Root README in a monorepo (`README.md`)

~~~markdown
# <Repository name>

<how many apps this repository holds>

## Apps
| App | Path | What it does |
|---|---|---|
| [payment-api](services/payment-api/README.md) | `services/payment-api` | Creates and confirms payments |

## Running everything
<one line that points to each app's Quick start>

## Documentation
<one line per app: Dev Guide · User Guide>

## Owners
<root owners from the plan>

---
<sub>Docs generated from: <app>: `<short sha>` (<date>), …</sub>
~~~
