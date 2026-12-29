# Billing gateway: where do you start? {#start}

The billing gateway receives bill requests from a caller, asks the partner, and returns a `respCode`. **Read one flow page from start to end**, then use the table of response codes to find the code path.

- One Go service with a partner client, a database repository and a SAF queue.
- The response code map is in memory and loads from `PARTNER_RC_MAP`.
- `GET /reload-config` replaces the map without a restart.

@answer scope="Dev Guide · sample data · app-docs specs f85a7e6"

## Which flows exist? {#flows}

| Flow | Entry point | Purpose |
| --- | --- | --- |
| [Inquiry](inquiry.html) | `POST /inquiry` | Gets bill data from the partner |

## Which code returns each response code? {#rc}

| Response | Condition | Page |
| --- | --- | --- |
| `respCode` 89 | `ErrUnreachable` | [Inquiry branches](inquiry.html#flow) |
| `respCode` 68 | `ErrNoResponse`, or a status not in the map | [Inquiry branches](inquiry.html#flow) |
| `respCode` 05 | Any other client error | [Inquiry branches](inquiry.html#flow) |
| `400`, `401`, `422`, `500` | Validation, or a panic in `NewBillData` | [Inquiry branches](inquiry.html#flow) |

## How do the parts connect? {#architecture}

@architecture id=app-architecture title="Billing gateway architecture"
| caller | Caller | external |
| service | billing.Service | backend |
| rcstore | rcstore.Store | backend |
| repo | db.Repository | backend |
| partner | Partner billing API | external |
| db | Database | database |
| saf | SAF queue file | database |
| caller > service | request |
| service > partner | inquiry |
| service > rcstore | RC lookup |
| service > repo | log rows |
| repo > db | insert |
| repo > saf | on connection error |

@details diagram=app-architecture
| caller | Sends `POST /inquiry` with the header `api_key`. |
| service | Calls the partner, maps the status, and starts the log writes. |
| rcstore | Holds the RC map in memory. Loaded from `PARTNER_RC_MAP`, replaced by `GET /reload-config`. |
| repo | Queries, inserts and the SAF queue. |
| partner | Called with `POST PARTNER_INQUIRY_URL`. The limit is `CLIENT.PARTNER.TIMEOUT`. |
| db | Tables `PARTNER_RC_MAP`, `TXN_LOG` and `LEDGER_TRANS`. |
| saf | `logs/billing-gateway/SAF/SAF`. Rows wait here after a connection error. |

## Which data does each part read and write? {#dataflow}

@workflow id=data-diagram title="Billing gateway data flow"
| role backend | Code |
| role database | Table |
| role cloud | File |
| lane rc | Response code map |
| lane rows | Writes |
| lane replay | Replay |
| rcmap1 | PARTNER_RC_MAP | database | rc |
| store1 | rcstore.Store | backend | rc |
| repo1 | db.Repository | backend | rows |
| tables1 | TXN_LOG and LEDGER_TRANS | database | rows |
| saf1 | SAF queue file | cloud | replay |
| replay1 | StoreAndForward | backend | replay |
| rcmap1 > store1 | load, reload |
| repo1 > tables1 | insert |
| repo1 > saf1 | connection error |
| saf1 > replay1 | drain |
| replay1 > repo1 | replayed rows | dashed |

@details diagram=data-diagram
| rcmap1 | Partner status to `respCode`. |
| store1 | The RC map in memory. `GET /reload-config` loads it again. |
| repo1 | Writes both log rows. On a connection-type error it appends the row to the SAF file. |
| tables1 | One row in each table for each transaction. |
| saf1 | `logs/billing-gateway/SAF/SAF`, one `op|json` line for each row. |
| replay1 | Goroutine that drains the file and writes the rows again. |

## What do the terms mean? {#glossary}

| Term | Meaning |
| --- | --- |
| RC map | Partner status to `respCode`, held by `rcstore.Store` |
| SAF | Store and forward: keep the row, send it again later |
| `rrn` | Reference number of the transaction in the log |
| `transid` | `TXN_ID_PREFIX + rrn`, sent to the partner |
