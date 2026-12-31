# Facts file (template version 6)

Every table and list from facts in both guides comes from one JSON file per app, `docs/.docgen/facts/<app-id>.json` (committed). You write each fact once, as data, in both languages; a script puts the tables on the pages where a draft says `@from-facts <table>` (page-guide.md §7). So both guides agree, and an update changes only the entries that changed.

## Rules

- **Bilingual fields** are objects: `{"en": "…", "id": "…"}`. `en` is software-engineering English, `id` is semiformal Bahasa Indonesia (voice-operator-docs.md: no slang, no Anda/kamu, no dashes). Fields marked *id only* are for the User Guide alone.
- **Code references** are plain `"path:start-end"` strings. The build turns them into GitLab links. Never write URLs here.
- **Names** (keys, tables, log messages, metrics) are written exactly as in the code, without backticks; the renderer adds them.
- **On update, change only entries whose facts changed.** An unchanged entry keeps its `id` text, so nothing is translated twice.
- The `id` text is polished by the humanizer at the end of the run, through `docs_tool.py facts-set`, like the User Guide's prose. Write it plainly; don't try to sound polished.
- Empty list = "none found". The page says "None." / "Tidak ada.", or the unknown placeholder where conventions §8 asks for one (alerts).

## Shape

```json
{
  "config": [
    {"key": "PAYMENT_TIMEOUT_MS", "required": false, "default": "5000", "example": null,
     "meaning": {"en": "Timeout for the gateway call", "id": "Batas waktu memanggil payment gateway"},
     "if_changed": {"id": "Request ke gateway diputus lebih cepat atau lebih lambat"},
     "if_wrong": {"id": "Banyak response 502 dan log `gateway timeout`"}}
  ],
  "config_loaded_at": "internal/config/config.go:20-61",
  "flows": {
    "create-payment": {"purpose": {"en": "Create a payment", "id": "Membuat pembayaran"},
                       "check": {"id": "log `payment create failed`, tabel `payments`"}}
  },
  "storage": [
    {"name": "payments", "kind": "database", "where": "PostgreSQL, schema public", "flows": ["create-payment"],
     "data": {"en": "One row per payment: id, order_id, amount, status", "id": "Satu row per pembayaran: id, order_id, amount, status"},
     "retention": {"en": "Kept forever", "id": "Disimpan selamanya"}}
  ],
  "logs": [
    {"message": "gateway timeout after <ms>ms", "level": "ERROR", "ref": "internal/gateway/client.go:77",
     "when": {"id": "Payment gateway tidak menjawab dalam `PAYMENT_TIMEOUT_MS`"},
     "meaning": {"id": "Periksa status gateway. Pembayaran tetap `PENDING`."}}
  ],
  "metrics": [{"name": "payment_requests_total", "type": "counter", "meaning": {"id": "Jumlah request pembayaran, label `status`"}}],
  "alerts": [{"name": "PaymentGatewayDown", "severity": "page", "source": "deploy/prometheus/payment.rules.yml",
              "when": {"id": "Lebih dari 10% request gagal selama 5 menit"}, "first_step": {"id": "Periksa status gateway"}}],
  "common_errors": [{"symptom": "gateway timeout", "meaning": {"id": "Gateway lambat"}, "check": {"id": "Status gateway, `PAYMENT_TIMEOUT_MS`"}}],
  "glossary": [{"term": "Settlement", "en": "Daily batch that marks captured payments as paid out", "id": "Proses harian yang menandai pembayaran sudah dibayarkan ke merchant"}],
  "notes": {
    "gotchas": [{"text": {"en": "A retry with the same order_id returns the existing payment"}, "ref": "internal/service/payment.go:30-55"}],
    "tech_debt": [{"text": {"en": "TODO cluster in the refund client"}, "ref": "internal/refund/client.go:12-40"}]
  },
  "flow_details": {
    "create-payment": {
      "errors": [
        {"when": {"en": "order_id missing", "id": "`order_id` kosong"}, "caller_gets": "`400 {error: \"order_id required\"}`",
         "ref": "internal/handler/payment.go:42-60",
         "cause": {"id": "Caller mengirim body tanpa `order_id`."}, "check": {"id": "Periksa payload dari caller."}}
      ],
      "side_effects": [{"text": {"en": "INSERT into `payments` with status `PENDING`"}, "ref": "internal/repo/payment.go:18-30"}],
      "similar": [{"flow": "create-topup", "difference": {"en": "Writes `topups`; no `order_id` check", "id": "Menulis ke tabel `topups`; `order_id` tidak diperiksa"}}]
    }
  }
}
```

- An error that the review couldn't get corrected isn't in this file: it's in the app state (`open_errors`), and the SQL it touches is left out of the data pages.
- `flow_details[].similar`: one entry per flow in the brief's `similar` list (`flow`: its id) with everything that differs from this flow: tables, fields, checks, response. The renderer adds label and code link.
- `storage[].kind`: `database` | `file` | `object` | `cache` | `queue` | `other` .
- `common_errors[].symptom`: a log text or a symptom. Plain text that isn't a log message goes in as a bilingual object instead.
- `logs`: every WARN-or-higher message on the documented flows, plus the INFO lines that mark success. `message` is the fixed text in the code; the changing parts are written `<name>`. The validator searches the code for it.
- `metrics`, `alerts`: only what the code registers and the repo's rule files hold.
- Owners aren't written by agents: the renderer takes them from CODEOWNERS or git once per run and stores the result as `owners_snapshot`.
- `manual` is **written by people, never by agents**: values the repo can't provide. The renderer adds `manual.alerts` to the alerts table, and `manual.owners` / `manual.escalation` override the computed ones. Rendered placeholders point here.

```json
"manual": {
  "escalation": ["@oncall-payments"],
  "alerts": [{"name": "PaymentErrorsHigh", "severity": "page", "when": {"id": "Error rate di atas 5% selama 10 menit"}, "first_step": {"id": "Periksa dashboard Payments"}}]
}
```

- `manual.values`: what a code means, filled by people where the code doesn't say (`values_unknown` in `data`): `{"PRODUCT.STATUS": [{"value": "S", "meaning": {"id": "Ditangguhkan"}}]}`.
- Entries that flow agents add to the shared lists (`logs`, `glossary`, `metrics`, `config`, `storage`) carry `_by`: the flows that mention them. The assembler drops an entry when no flow claims it anymore, so a log message removed from the code leaves the log index. Don't write `_by` or `_app` yourself.
- The Dev Guide's lists of `Unverified`, `Contradiction` and `Security finding` marks are collected from its pages, so they aren't in the facts.

## `flow_details.<flow>.messages` (request and response examples)

One example of the call that succeeds, for each party: the caller, and each partner outside the company that the flow calls. Leave out calls between the company's own services: each has its own page. A flow without a request or a partner, such as a job that only reads its database, has no `messages`. Never write an example of an error.

```json
"messages": [
  {"with": "caller", "format": "json", "source": "internal/http/testdata/inquiry.json",
   "request": {"line": "POST /inquiry", "headers": {"api_key": "<api_key>", "Content-Type": "application/json"},
     "body": {"customerNo": "1234567", "amount": 150000},
     "fields": [
       {"name": "api_key", "in": "header", "type": "string", "rule": "always", "ref": "internal/server/auth.go:22-35", "meaning": {"en": "Key of the caller", "id": "Kunci caller"}},
       {"name": "customerNo", "type": "string", "rule": "always", "ref": "internal/http/request.go:12-14", "personal": "account", "meaning": {"en": "Customer number at the partner", "id": "Nomor pelanggan di partner"}},
       {"name": "amount", "type": "integer", "rule": "unchecked", "meaning": {"en": "Amount in rupiah", "id": "Nominal dalam rupiah"}}]},
   "response": {"line": "200 OK", "body": {"respCode": "00"},
     "fields": [{"name": "respCode", "type": "string", "rule": "always", "meaning": {"en": "Result", "id": "Hasil"}}]}},
  {"with": "Partner billing API", "format": "iso8583", "source": null,
   "request": {"mti": "0200", "fields": [{"name": "DE 3", "label": "Processing code", "value": "380000", "rule": "always", "meaning": {"en": "Inquiry", "id": "Inquiry"}}]},
   "response": {"mti": "0210", "fields": [{"name": "DE 39", "label": "Response code", "value": "00", "meaning": {"en": "`00` is success", "id": "`00` berarti sukses"}}]}}
]
```

- `with`: `caller`, or the name of the partner. The caller comes first. `response` is left out when there is none (a queue).
- `format`: `json`, `xml` (also SOAP), `protobuf` or `iso8583`. `line`: method and path, or the service and method of gRPC; for a response the status.
- `body`: JSON as an object, protobuf as an object with the names of the `.proto` file, XML as text with line breaks. ISO 8583 has no `body`: each data element is a row of `fields` with its `value`.
- `source`: the test file that the structure comes from. Look for one first. `null`: made from the code.
- **`fields`: every field of the example** **[checked]**, in its order. Names are paths: `data.items[].id`, in XML `Document/Dbtr/Nm`. A row for an object covers everything in it. `in`: `header`, `query` or `path`, left out for the body. `number`: the field number of protobuf.
- **`rule`: only the code decides.** An optional-looking field isn't optional: say what the code does.

  | `rule` | Request from the caller | Response to the caller | Request to a partner | Response from a partner |
  |---|---|---|---|---|
  | `always` | the app refuses the request without it; `ref`: the check **[checked]** | always there | always sent | leave `rule` out, and give only the fields that the app reads |
  | `when` + `when: {en, id}` | needed in some cases; `ref`: the check | there in some cases | sent in some cases | |
  | `unchecked` | no check in the code: a later step or a partner can still need it | | | |

  protobuf: `proto3` has no required fields. Only a check in the handler makes a field `always`.
- **No data of a real person.** A test file can hold a captured message. Mark a field with `"personal"`: `name`, `phone`, `nik`, `account`, `card`, `email`, `address` or `birth`, and a script puts an invented value there. It finds the usual names by itself (`customerName`, `msisdn`, `accountNo`), secrets too. Mark what it can't know: a bare `name`, `Id` in XML, `DE 48`. Invent every other value, for example references and amounts **[checked: no such value is in a test file]**.

## `erd` (the tables of the app)

A script draws the ERD of the Dev Guide from the SQL files of the repo. It takes the columns, types, keys and foreign keys from there. Your prompt's "Table definitions" lists what they define. Write only what those files can't tell:

```json
"erd": {
  "tables": [
    {"name": "TXN_LOG", "group": "Transaction"},
    {"name": "PARTNER_RC_MAP", "group": "Master",
     "columns": [{"name": "PARTNER_STATUS", "type": "VARCHAR2(20)", "key": "pk"}, {"name": "RESP_CODE"}]}
  ],
  "joins": [{"from": "TXN_LOG.PARTNER_STATUS", "to": "PARTNER_RC_MAP.PARTNER_STATUS"}]
}
```

- `tables`: every table that the app reads or writes. Tables that a foreign key points to are added by the script.
- `group`: what the table is for, in one or two English words: `Transaction`, `Master`, `Config`, `Audit`. Use at most 8 groups, and put tables that point to each other in the same group.
- `columns`: only for a table that isn't in "Table definitions". Every column that the code names, with the `type` when the code shows it, and `"key": "pk"` on the columns that identify one row **[checked: the names are in the code]**. Never write `columns` for a defined table: the script doesn't read them.
- `joins`: a column that holds the key of another table, seen in a join or in the code, when no foreign key says so **[checked: both columns exist]**.

## `data` (the data guide, conventions §13)

Written only by the data agent, through `docs_tool.py data-assemble` (which masks card numbers first). Indonesian text only: these pages are in the User Guide only.

```json
"data": {
  "dialect": "oracle",
  "tables": [{
    "name": "PRODUCT",
    "role": "master",
    "purpose": {"id": "Daftar produk yang bisa dibeli lewat channel H2H."},
    "schema_from": "db/ddl/product.sql",
    "columns": [
      {"name": "PRODUCT_CODE", "type": "VARCHAR2(10)", "key": true, "required": true, "meaning": {"id": "Kode produk dari biller"}},
      {"name": "STATUS", "type": "CHAR(1)", "type_assumed": true, "required": true, "meaning": {"id": "Status produk"},
       "values": [{"value": "A", "meaning": {"id": "aktif"}}, {"value": "I", "meaning": {"id": "nonaktif"}}]},
      {"name": "FEE_TYPE", "type": "NUMBER(1)", "values_unknown": true, "meaning": {"id": "Jenis biaya"}},
      {"name": "ZPK", "type": "VARCHAR2(48)", "secret": true, "meaning": {"id": "Kunci PIN dengan biller"}}
    ],
    "new_id": {"how": {"id": "Kode ditentukan biller, bukan dari sequence"}, "assumed": false},
    "refresh": {"id": "Aplikasi membaca tabel ini saat start: restart `payment-svc` setelah diubah."},
    "read_by": ["inquiry", "payment"],
    "referenced_by": ["TRX_LOG.PRODUCT_CODE"],
    "procedures": [{"name": "PKG_PRODUCT.SYNC_PRICE", "given": false}],
    "may_be_old": null,
    "samples": [{"PRODUCT_CODE": "PLN20", "STATUS": "A", "ZPK": "<rahasia>"}],
    "ops": {
      "insert": {"check": "SELECT COUNT(*) FROM PRODUCT WHERE PRODUCT_CODE = '<kode produk>';",
                 "change": "INSERT INTO PRODUCT (PRODUCT_CODE, STATUS) VALUES ('<kode produk>', 'A');",
                 "verify": "SELECT * FROM PRODUCT WHERE PRODUCT_CODE = '<kode produk>';",
                 "rollback": "DELETE FROM PRODUCT WHERE PRODUCT_CODE = '<kode produk>';"},
      "modify": {"check": "…", "change": "UPDATE PRODUCT SET STATUS = '<status>' WHERE PRODUCT_CODE = '<kode produk>';", "verify": "…", "rollback": "…"},
      "delete": {"check": "SELECT COUNT(*) FROM TRX_LOG WHERE PRODUCT_CODE = '<kode produk>';", "change": "…", "verify": "…", "rollback": "…"},
      "deactivate": {"check": "…", "change": "UPDATE PRODUCT SET STATUS = 'I' WHERE PRODUCT_CODE = '<kode produk>';", "verify": "…", "rollback": "…"}
    },
    "no_deactivate": null
  }]
}
```

- `dialect`: `oracle` | `postgres` | `mysql` | `sqlserver`. It decides the transaction the renderer wraps around `change` and `rollback` (Oracle: statements then `COMMIT;`, Postgres: `BEGIN;` … `COMMIT;`). Never write `BEGIN`, `COMMIT` or `ROLLBACK` yourself **[checked]**.
- `role`: `master` | `config`. `schema_from`: the DDL file, or `code`.
- `key: true` on the columns that identify one row (primary key or unique key). Every change but insert targets the row by them **[checked]**.
- `type_assumed`, `new_id.assumed`: true when the code doesn't make it certain (no DDL, an untyped query). The guide shows "(asumsi)".
- `values`: every value the code gives a meaning (constants, enums, `switch` cases). `values_unknown: true` when the column is a code the code never explains; people fill `manual.values`.
- `secret: true`: keys, passwords, tokens. No sample value (`"<rahasia>"` or leave it out), and no literal in the SQL **[checked]**.
- `read_by`: flow ids. `referenced_by`: `TABLE.COLUMN` of rows that point at this table.
- `procedures`: the stored procedures the app calls around this table; `given`: whether the dev gave the source for this run.
- `may_be_old`: why a kept part may be out of date (a procedure without source this run, while the code that calls it changed).
- `samples`: a few rows from seed files or fixtures, card and account numbers masked (the assembler masks card numbers again anyway).
- `ops`: four changes, each with `check`, `change`, `verify`, `rollback`. `deactivate` is `null` only with `no_deactivate` (why not, in Indonesian).
