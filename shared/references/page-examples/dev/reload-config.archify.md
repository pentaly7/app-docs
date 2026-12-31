# Reload config: how does a new response code map get into memory? {#reload-config-dev}

`GET /reload-config` reads all rows of `PARTNER_RC_MAP` and replaces the map in memory in one step. **Requests that run at that moment keep a complete map.** Back to the [start page](index.html).

- When the read fails, the old map stays.
- Only the server that gets the request loads the map again.

@answer scope="Billing gateway · GET /reload-config"

## What do a good request and response look like? {#messages}

@from-facts messages:reload-config

## Which calls happen, and in what order? {#calls}

@sequence id=reload-calls title="Reload config, successful path"
| actor admin | Admin | external |
| actor http | HTTP server | backend |
| actor store | rcstore.Store | backend |
| actor db | Database | database |
| admin | http | GET /reload-config |
| http | store | Reload(ctx) |
| store | db | SELECT PARTNER_RC_MAP |
| db | store | rows | return |
| store | http | ok | return |
| http | admin | 200 | return |

@details diagram=reload-calls
| admin | Sends the header `api_key`. |
| http | Checks the key, then calls the store. |
| store | Builds a new map and replaces the old one. |
| db | Returns every row of `PARTNER_RC_MAP`. |

## What does each step do, and where can it fail? {#flow}

@workflow id=reload-full title="Reload config, all steps and branches"
| role backend | Step or decision |
| role security | Stops with an error |
| role frontend | Start and end |
| lane l1 | Key |
| lane l2 | Read |
| lane l3 | Use |
| start1 | GET /reload-config | frontend | l1 |
| key1 | api_key valid? | backend | l1 |
| e401 | 401 | security | l1 |
| read1 | Rows read? | backend | l2 |
| e500 | 500, old map stays | security | l2 |
| swap1 | Replace the map | backend | l3 |
| end1 | 200 | frontend | l3 |
| start1 > key1 | |
| key1 > e401 | no |
| key1 > read1 | yes |
| read1 > e500 | no |
| read1 > swap1 | yes |
| swap1 > end1 | |

@details diagram=reload-full
| start1 | An admin or a deploy script calls it after a change of the table. |
| e401 | The body is `invalid api key`. |
| e500 | The map in memory doesn't change. |
| end1 | The new map is in use. |

@steps id=reload-steps
| r1 | api_key valid? | The middleware compares `api_key` with `SERVER.API_KEY` (`internal/server/auth.go:22-35`). | reload-full | key1 |
| r2 | Rows read? | `rcstore.Store` reads all rows into a new map (`internal/rcstore/store.go:40-58`). | reload-full | read1 |
| r3 | Replace the map | One pointer swap, so no request sees half a map (`internal/rcstore/store.go:59-61`). | reload-full | swap1 |

## What can go wrong, and what changes? {#errors}

@from-facts errors:reload-config

@from-facts side-effects:reload-config
