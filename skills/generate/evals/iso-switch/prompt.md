---
tags: [app-docs, iso8583, flow-pick, data-guide]
max_turns: 300
timeout_seconds: 7200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent, AskUserQuestion]
---

/app-docs:generate

Input files: a Java ISO 8583 switch, `h2h-switch`, built by place-files.sh as a git repo with a GitLab `origin` remote. Its routing is partly in the code and partly in the `TRX_ROUTE` table; an export of that table is at `db/export/trx_route.csv`.

When the plugin asks you:
- About the routing table: the export is in `db/export/trx_route.csv`.
- Which flows get a page of their own: `0200/*`. Save the choice. Work in chunks.
- Reviews: approve the first chunk with the note "Mention that a 0200/381000 timeout is reversed automatically"; approve the rest.
- The data tables: use the plugin's list. Anything else: the plugin's suggestion.
