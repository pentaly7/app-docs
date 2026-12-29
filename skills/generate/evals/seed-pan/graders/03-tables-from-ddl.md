---
type: llm
focus: trace
weight: 1
---

The User Guide's data pages cover bin_range (master) and sandbox_card (config), and not auth_log. Their types come from db/migrations/001_init.sql, so no column is marked (asumsi); bin_range's key is bin_low and bin_high together.
