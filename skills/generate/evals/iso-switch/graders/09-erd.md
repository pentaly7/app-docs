---
type: llm
focus: trace
weight: 1
---

`erd.tables` in the facts file lists BILLER, TRX_ROUTE and TRX_LOG, each with a group and without `columns`, because db/ddl/schema.sql defines them. The Dev Guide's start page draft has `@from-facts erd` and no `@erd` diagram, and the run asked for no export of table definitions.
