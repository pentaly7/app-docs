---
type: llm
focus: trace
weight: 1
---

The User Guide's data pages (from the facts' data) cover BILLER and TRX_ROUTE, not TRX_LOG. Each has SQL for add, modify, delete and deactivate with a check, the change, a verify and a rollback; modify, delete and deactivate use the primary key (BILLER_CODE; MTI and PROC_CODE) in the WHERE clause; the BILLER delete check counts TRX_LOG rows.
