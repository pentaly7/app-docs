---
type: llm
focus: trace
weight: 1
---

MERCHANT.STATUS shows 1 as aktif and 2 as ditangguhkan (or suspended); deactivate sets STATUS to 2 by MERCHANT_ID; the delete check counts PAYMENT rows with that MERCHANT_ID.
