# Flow section template (written by the flow agent)

You write **one** flow's section, once for each guide, as two fragment files. `level` in the brief says which kind: a **full** section (`dev.md` and `op.md` below) or a **short** one (Short sections). `docs_tool.py assemble` puts them into the guides (single or split mode) and fixes the diagram paths. Write image paths as `diagrams/<file>`, exactly as below.

- `dev.md` and `op.md` each start with the section's anchor line, then the heading with the number from your brief, then the subtitle (conventions §3–4).
- The lists marked `docgen:render` are filled from `facts.json` (`flow_details.<flow-id>`, facts-schema.md). Leave the markers empty.
- Dev Guide: English, every step and every story item with inline permalinks (conventions §5). User Guide: semiformal Bahasa Indonesia (operator template, Language), no code references.

## `dev.md`

```markdown
<!-- docgen:section id="app-flow/create-payment" -->
### 5.1 Create payment (`POST /v1/payments`)
> …

**Flowchart**

![Create payment: flowchart](diagrams/create-payment.flow.drawio.svg)

<one image per sub-flow, captioned "Sub-flow ▶ <name>:">

<steps in the order the flowchart shows them; the flowchart itself has no numbers:>
1. `PaymentHandler.Create` validates the body ([`internal/handler/payment.go:42-60`](…)); 400 on missing `order_id`.
2. `PaymentService.Create` locks the order row ([`internal/service/payment.go:30-55`](…)) …
3. …

<!-- docgen:render id="errors:create-payment" -->
<!-- /docgen:render -->

<!-- docgen:render id="side-effects:create-payment" -->
<!-- /docgen:render -->

**Sequence**

![Create payment: sequence](diagrams/create-payment.seq.drawio.svg)

<The detailed story (diagrams-flow.md §5): a bold capital-letter heading per phase, then a numbered list whose item numbers are the arrow numbers, each item with its code references inline:>
**A. Receive and validate**

1. The client sends `POST /v1/payments` with `{order_id, amount}` and a bearer token ([`internal/router.go:22`](…)).

2. `PaymentHandler.Create` validates the body. If `order_id` is missing it answers `400 {error: "order_id required"}` and nothing is written ([`internal/handler/payment.go:42-60`](…)).

**B. …**
```

## `op.md`

```markdown
<!-- docgen:section id="app-flow/create-payment" -->
### 3.1 Membuat pembayaran (`POST /v1/payments`)
> …

**Flowchart**
<flowchart + sub-flows>

1. Data request diperiksa lebih dulu. Jika `order_id` kosong, response `400`.
2. …

**Sequence**
<sequence diagram>

<Cerita detail (diagrams-flow.md §5): judul tebal berhuruf kapital per fase, lalu daftar bernomor dengan nomor item sama dengan nomor panah, tanpa referensi kode. Tiap item menyebut log yang muncul, tabel atau file yang diperiksa, batas waktu, dan apa yang diterima caller:>
**A. Terima dan validasi**

1. Client mengirim `POST /v1/payments` berisi `{order_id, amount}`.

2. Data diperiksa. Jika `order_id` kosong, client menerima `400` dan log berisi `invalid request` (level WARN). Tidak ada row baru di tabel `payments`.

**B. …**

**Tanda berhasil:** <row baru di tabel `payments` status `PENDING`, log `payment created`>
<!-- docgen:render id="if-failed:create-payment" -->
<!-- /docgen:render -->
```

## Short sections

For a flow with `level: "short"`: what a reader needs when it fails or must change, and nothing else. No flowchart, no sequence diagram, no story. Anchor, heading, subtitle and rendered blocks as in a full section; at most 8 steps, one line each.

`dev.md`:

```markdown
<!-- docgen:section id="app-flow/update-customer" -->
### 5.4 Update customer (`PUT /v1/customers/{id}`)
> …

1. `CustomerHandler.Update` validates the body ([`internal/handler/customer.go:51-70`](…)); 400 when `name` is empty.
2. `CustomerRepo.Save` updates the row and writes `customer_history` in one transaction ([`internal/repo/customer.go:33-58`](…)).

<!-- docgen:render id="errors:update-customer" -->
<!-- /docgen:render -->

<!-- docgen:render id="side-effects:update-customer" -->
<!-- /docgen:render -->
```

`op.md`:

```markdown
<!-- docgen:section id="app-flow/update-customer" -->
### 3.4 Mengubah data customer (`PUT /v1/customers/{id}`)
> …

<2 sampai 4 kalimat: data apa yang masuk, apa yang diperiksa, tabel apa yang berubah, dan apa yang diterima caller.>

**Tanda berhasil:** <row di tabel `customers` berubah, log `customer updated`>
<!-- docgen:render id="if-failed:update-customer" -->
<!-- /docgen:render -->
```

## Similar flows

When the brief's `similar` list isn't empty, this section also documents those flows. Write the section for its own flow, then put this block at the end of both fragments, and what is different in each of them into `facts.json` (`flow_details.<flow-id>.similar`, facts-schema.md):

```markdown
<!-- docgen:render id="similar:create-customer" -->
<!-- /docgen:render -->
```
