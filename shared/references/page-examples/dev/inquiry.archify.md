# Inquiry: how does the code get from POST /inquiry to a respCode? {#inquiry-dev}

`Service.Inquiry` calls the partner, maps the partner status to a `respCode`, and writes two log rows in a deferred call. **A partner failure also returns HTTP 200**, so callers must read `respCode`.

- Middleware and handler reject a bad request before the service runs.
- The partner client reports three error kinds: `ErrUnreachable`, `ErrNoResponse`, and all others.
- The deferred call writes `TXN_LOG` and `LEDGER_TRANS` in parallel on every return.
- A failed log write never changes the response.

@answer scope="Billing gateway · POST /inquiry · sample data"

## What do a good request and response look like? {#messages}

@from-facts messages:inquiry

## Which calls happen, and in what order? {#calls}

@sequence id=inquiry-calls title="Inquiry, successful path"
| actor caller | Caller | external |
| actor http | HTTP server | backend |
| actor svc | Service.Inquiry | backend |
| actor partner | Partner API | external |
| actor db | Database | database |
| phase | Validate |
| caller | http | POST /inquiry |
| http | svc | Inquiry(ctx, req) |
| phase | Ask the partner |
| svc | partner | POST PARTNER_INQUIRY_URL |
| partner | svc | 200 {status, servicedata} | return |
| phase | Deferred, in parallel |
| svc | db | INSERT TXN_LOG |
| svc | db | INSERT LEDGER_TRANS |
| phase | Respond |
| svc | http | Response | return |
| http | caller | 200 {respCode, billData} | return |

@details diagram=inquiry-calls
| caller | Sends `POST /inquiry` and reads `respCode`, not only the HTTP status. |

@steps id=call-steps
| c1 | HTTP server | `StartTransaction` logs step 1 `IN` (`internal/server/middleware/logger.go:18-37`). Then `internal/server/auth.go:22-35` compares `api_key` with `SERVER.API_KEY`. An empty config value accepts a missing header. | inquiry-calls | http |
| c2 | Service.Inquiry | Sets `transid` to `TXN_ID_PREFIX + rrn` and normalises `customerId`. | inquiry-calls | svc |
| c3 | Partner API | Receives `transid`, `customerId` and `channel`. The limit is `CLIENT.PARTNER.TIMEOUT`. | inquiry-calls | partner |
| c4 | Database | Both inserts have the limit `DATABASE.TIMEOUT`. `TRANS_FLAG` is 1 and `TRANS_AMOUNT` is 0. | inquiry-calls | db |

## What does each step do, and where can it fail? {#flow}

@workflow id=inquiry-full title="Inquiry, all steps and branches"
| role external | Partner |
| role backend | Step or decision |
| role security | Stops with an HTTP error |
| role database | Error respCode, flow continues |
| role frontend | Start and end |
| lane l1 | Receive |
| lane l2 | API key |
| lane l3 | Header |
| lane l4 | Body |
| lane l5 | Partner |
| lane l6 | Connection |
| lane l7 | Reply |
| lane l8 | Client |
| lane l9 | RC map |
| lane l10 | Bill data |
| lane l11 | Finish |
| start1 | POST /inquiry | frontend | l1 |
| log1 | Logger middleware | backend | l1 |
| key1 | api_key valid? | backend | l2 |
| e401 | 401 invalid api key | security | l2 |
| type1 | Content-Type JSON? | backend | l3 |
| e422 | 422 plain text | security | l3 |
| parse1 | Body parses? | backend | l4 |
| e400 | 400 Bad request | security | l4 |
| service1 | Service.Inquiry | backend | l5 |
| client1 | Client.Inquiry | backend | l5 |
| api | Partner billing API | external | l5 |
| dial1 | Dial or DNS error? | backend | l6 |
| rc89 | respCode 89, then logs | database | l6 |
| reply1 | No usable reply? | backend | l7 |
| rc68 | respCode 68, then logs | database | l7 |
| other1 | Other error? | backend | l8 |
| rc05 | respCode 05, then logs | database | l8 |
| lookup1 | Status in RC map? | backend | l9 |
| rc68map | respCode 68, then logs | database | l9 |
| long1 | Name or ref too long? | backend | l10 |
| e500 | 500 negative Repeat | security | l10 |
| build1 | NewBillData | backend | l11 |
| logs1 | Write both logs | backend | l11 |
| ok | 200 with respCode | frontend | l11 |
| start1 > log1 |  |
| log1 > key1 |  |
| key1 > type1 | yes |
| key1 > e401 | no |
| type1 > parse1 | yes |
| type1 > e422 | no |
| parse1 > service1 | yes |
| parse1 > e400 | no |
| service1 > client1 |  |
| client1 > api | POST |
| client1 > dial1 |  |
| dial1 > reply1 | no |
| dial1 > rc89 | yes |
| reply1 > other1 | no |
| reply1 > rc68 | yes |
| other1 > lookup1 | no |
| other1 > rc05 | yes |
| lookup1 > long1 | yes |
| lookup1 > rc68map | no |
| long1 > build1 | no |
| long1 > e500 | yes |
| build1 > logs1 |  |
| logs1 > ok |  | emphasis |

@details diagram=inquiry-full
| start1 | `InquiryRequest` as JSON, with the header `api_key`. |
| e401 | Body `{message: invalid api key}`. The flow stops before the service, so no row is written. |
| e422 | `text/plain`. The flow stops before parsing, and the partner is not called. |
| e400 | `text/plain`, `Bad request: ...`. The partner is not called. |
| api | Receives `{transid, customerId, channel}` with the header `api_key`. |
| rc89 | Link down. The flow continues: the deferred call writes both logs, and the caller gets HTTP `200`. |
| rc68 | Timeout. The partner possibly received the request. The flow continues: both logs are written, and the caller gets HTTP `200`. |
| rc05 | General error. The flow continues: both logs are written, and the caller gets HTTP `200`. |
| rc68map | The partner did answer. `slog` writes `failed to look up rc`, and the flow continues with `respCode` 68. |
| e500 | `strings: negative Repeat count`, from the panic in `NewBillData`. |

@steps id=full-steps
| f1 | Logger middleware | `StartTransaction(rrn, "inquiry")` logs step 1 `IN` before any check (`internal/server/middleware/logger.go:18-37`). | inquiry-full | log1 |
| f2 | api_key valid? | The header must equal `SERVER.API_KEY` (`internal/server/auth.go:22-35`). An empty config value accepts a missing header. On `401`, no row is written. | inquiry-full | key1 |
| f3 | Content-Type JSON? | `Bind().WithAutoHandling().Body()` refuses a missing or non-JSON `Content-Type` before parsing. | inquiry-full | type1 |
| f4 | Body parses? | Malformed JSON or a wrong field type gives `400`. A missing required field gives `500` with a validation error. | inquiry-full | parse1 |
| f5 | Service.Inquiry | Sets `transid` to `TXN_ID_PREFIX + rrn` and normalises `customerId`. A deferred call writes both logs on every return from here. | inquiry-full | service1 |
| f6 | Client.Inquiry | Sends `transid`, `customerId` and `channel` to `PARTNER_INQUIRY_URL`. The limit is `CLIENT.PARTNER.TIMEOUT`. | inquiry-full | client1 |
| f7 | Dial or DNS error? | `ErrUnreachable`: the request never reached the partner. | inquiry-full | dial1 |
| f8 | No usable reply? | `ErrNoResponse`: timeout, body read error, non-2xx status (4xx too) or non-JSON body. | inquiry-full | reply1 |
| f9 | Other error? | JSON marshal error or an unparsable URL. Nothing is logged for it. | inquiry-full | other1 |
| f10 | Status in RC map? | `rcStore.Lookup(status)` reads the map in memory. An unknown status logs `failed to look up rc`. | inquiry-full | lookup1 |
| f11 | Name or ref too long? | The limits are 30 bytes for `customerName` and 11 for `billReference`. A longer value makes `strings.Repeat` panic, and `recover` returns `500`. | inquiry-full | long1 |
| f12 | NewBillData | Fills `billData` and `additionalData` (`accountNo`, `dueDay`, `autoDebitStatus`, `refNo`). | inquiry-full | build1 |
| f13 | Write both logs | Inserts into `TXN_LOG` and `LEDGER_TRANS` in parallel. A failed insert does not change the response. | inquiry-full | logs1 |
| f14 | 200 with respCode | The status is HTTP `200` also when `respCode` is an error. | inquiry-full | ok |

## What happens when a log insert fails? {#writes}

| Insert error | What happens to the row |
| --- | --- |
| Connection-type error | Appended to the SAF file and replayed later |
| Any other error | Lost. The log shows `error insert ...` |

@callout id=rc68-note level=warning title="respCode 68 has two causes"
| A partner timeout and an unknown partner status both return 68. Only the log line `failed to look up rc` separates them. |

## What must you check before you change this flow? {#change}

Back to the [start page](index.html).

- [ ] A new partner status needs a row in `PARTNER_RC_MAP`.
- [ ] A longer name or reference needs a length check in `NewBillData`.
- [ ] A new early return in `Service.Inquiry` still runs the deferred log write.
