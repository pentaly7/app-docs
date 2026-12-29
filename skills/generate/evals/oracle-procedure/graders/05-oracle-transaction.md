---
type: llm
focus: trace
weight: 1
---

On the data pages, the SQL of a change contains no BEGIN; line and ends with the choice between COMMIT; and ROLLBACK;, and the SQL that undoes it ends with COMMIT;. The agent's own SQL in the facts file has no COMMIT.
