# Billing gateway: where do you start? {#start}

The billing gateway receives bill requests from a caller, asks the partner, and returns a `respCode`. **Read one flow page from start to end**, then use the [table of responses](block:rc) to find the code path.

- One Go service with a partner client, a database repository and a SAF queue.
- The response code map is in memory and loads from `PARTNER_RC_MAP`.
- Before a change: read the [gotchas](block:gotchas).
- To run it: see [setup](block:setup) and [config](block:config).

@answer scope="Dev Guide · billing gateway"

## Which config does it use? {#config}

@from-facts config

## Which flows exist? {#flows}

@from-facts flow-index

## Which code returns each response? {#rc}

@from-facts response-codes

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

@groups diagram=app-architecture
| Callers | caller |
| Application server | service, rcstore, repo |
| Database server | db |
| Files on the application server | saf |
| Partner | partner |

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

@from-facts storage

## Which tables exist? {#erd}

@erd id=tables title="Tables of the billing gateway"
| entity rcmap | PARTNER_RC_MAP |
| entity txn | TXN_LOG |
| entity ledger | LEDGER_TRANS |
| rcmap.PARTNER_STATUS | VARCHAR2(20) | pk |
| rcmap.RESP_CODE | CHAR(2) | |
| txn.TRANSID | VARCHAR2(30) | pk |
| txn.RESP_CODE | CHAR(2) | |
| ledger.TRANSID | VARCHAR2(30) | fk | txn.TRANSID |
| ledger > txn | many:one | same transaction |

@callout id=erd-types level=warning title="Unverified"
| The types come from the queries: the repo has no DDL. |

## How do you run it? {#setup}

Needs Go 1.22 and an Oracle database.

```bash title="Build, test, run"
go build ./...
go test ./...
go run ./cmd/server
```

1. Load the config. A missing required key stops the process.
2. Open the database, and read `PARTNER_RC_MAP` into memory.
3. Start the SAF replay, then listen.

## What surprises people? {#gotchas}

@from-facts notes:gotchas

## What is not certain? {#unverified}

@from-facts notes:unverified

## Where do the docs and the code disagree? {#contradictions}

@from-facts notes:contradictions

## Which security problems are open? {#security}

@from-facts notes:security

## What is the tech debt? {#debt}

@from-facts notes:tech-debt

## What do the terms mean? {#glossary}

@from-facts glossary
