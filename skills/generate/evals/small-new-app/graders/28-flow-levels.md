---
type: llm
focus: trace
weight: 1
---

In docs/.docgen/apps/voucher-api.json, the redeem flow has level full (it credits money through the wallet service), the expiry job has level short, and GET voucher, health and metrics have level list; each flow's effects agree with the code.
