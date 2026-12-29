---
type: llm
focus: trace
weight: 1
---

On the data pages, the SQL of a change starts its transaction with BEGIN; and ends before COMMIT, with a check of the result and the choice between COMMIT; and ROLLBACK;. The SQL that undoes it is wrapped in BEGIN; and COMMIT;.
