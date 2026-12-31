---
type: llm
focus: trace
weight: 1
---

Every ISO 8583 flow with a page has `flow_details.<flow>.messages` in the facts file, with the format iso8583, an `mti` for the request and the response, and one row per data element that the handler reads or sets. A rule is `always` only where the handler refuses the message without that element. No PIN block, track data or full card number is in the facts or the pages.
