# Billing gateway: mulai dari sini {#start}

Billing gateway menerima request tagihan dari caller, meneruskannya ke partner, lalu mengembalikan `respCode`. **Mulai dari `respCode` atau pesan log** yang diterima, lalu buka halaman flow yang sesuai.

- Ada response yang gagal: lihat tabel response code.
- Ingin memahami satu transaksi: buka halaman flow-nya.
- Ada status partner baru: buka halaman ubah data.

@answer scope="User Guide · data contoh · spec app-docs f85a7e6"

## Response code apa yang diterima? {#rc}

| Yang diterima | Arti | Buka |
| --- | --- | --- |
| `respCode` `89` | Partner tidak bisa dihubungi | [Inquiry](inquiry.html#rc) |
| `respCode` `68` | Partner tidak menjawab, atau statusnya belum dikenal | [Inquiry, dua arti 68](inquiry.html#rc68) |
| `respCode` `05` | Request ke partner gagal dibuat | [Inquiry](inquiry.html#rc) |
| HTTP `401` | `api_key` caller salah | [Inquiry](inquiry.html#rc) |
| HTTP `400` atau `422` | Isi atau header request salah | [Inquiry](inquiry.html#rc) |
| HTTP `500` | Field wajib kosong, atau data partner terlalu panjang | [Inquiry](inquiry.html#rc) |

## Pesan log apa yang muncul? {#logs}

| Pesan log | Arti | Buka |
| --- | --- | --- |
| `failed to look up rc` | Status partner belum ada di `PARTNER_RC_MAP` | [Ubah data](data.html#add) |
| `error insert ...` | Row log transaksi hilang | [Inquiry](inquiry.html#data) |

## Flow apa saja yang ada? {#flows}

| Flow | Dipanggil lewat | Fungsi |
| --- | --- | --- |
| [Inquiry tagihan](inquiry.html) | `POST /inquiry` | Mengambil data tagihan dari partner |
| [Ubah data manual](data.html) | SQL | Menambah atau mengubah mapping status partner |

## Bagaimana aplikasi terhubung? {#architecture}

@architecture id=app-architecture title="Arsitektur billing gateway"
| role external | Sistem luar |
| role backend | Aplikasi |
| role database | Penyimpanan |
| caller | Caller | external |
| gateway | Billing gateway | backend |
| partner | Partner billing API | external |
| db | Database | database |
| saf | File SAF | database |
| caller > gateway | request |
| gateway > partner | inquiry |
| gateway > db | row log |
| gateway > saf | database putus |

@details diagram=app-architecture
| caller | Sistem yang mengirim request ke billing gateway. |

@steps id=arch-steps
| a1 | Billing gateway | Memeriksa request, memanggil partner, dan mencatat hasilnya. | app-architecture | gateway |
| a2 | Partner billing API | Sumber data tagihan. Alamatnya ada di `PARTNER_INQUIRY_URL`. | app-architecture | partner |
| a3 | Database | Menyimpan log transaksi dan mapping status partner. | app-architecture | db |
| a4 | File SAF | Menampung row saat database tidak bisa dihubungi. | app-architecture | saf |

## Data apa mengalir ke mana? {#dataflow}

@workflow id=data-diagram title="Alur data billing gateway"
| role backend | Aplikasi |
| role database | Tabel |
| role cloud | File |
| lane read | Dibaca |
| lane app | Diproses |
| lane write | Ditulis |
| rcmap1 | PARTNER_RC_MAP | database | read |
| service1 | Service inquiry | backend | app |
| ledger1 | LEDGER_TRANS | database | write |
| txn1 | TXN_LOG | database | write |
| rcmap1 > service1 | mapping |
| service1 > txn1 | insert |
| service1 > ledger1 | insert |

@details diagram=data-diagram
| rcmap1 | Mapping status partner ke `respCode`. Dimuat ke memory aplikasi. |
| service1 | Membaca mapping dari memory, lalu menulis dua row untuk setiap transaksi. |
| txn1 | Satu row untuk setiap transaksi. |
| ledger1 | Satu row ledger untuk setiap transaksi. |

| Penyimpanan | Isi |
| --- | --- |
| `PARTNER_RC_MAP` | Mapping status partner ke `respCode`. Dimuat ke memory aplikasi. |
| `TXN_LOG` | Satu row untuk setiap transaksi |
| `LEDGER_TRANS` | Satu row ledger untuk setiap transaksi |
| File SAF | Antrean row yang belum masuk database |

## Apa arti istilahnya? {#glossary}

| Istilah | Arti |
| --- | --- |
| Caller | Sistem yang mengirim request ke billing gateway |
| Partner | Penyedia data tagihan |
| `respCode` | Kode hasil transaksi yang diterima caller |
| `rrn` | Nomor referensi untuk mencari satu transaksi di log |
| `transid` | Nomor transaksi yang dikirim ke partner |
| SAF | Store and forward: simpan dulu, kirim ulang nanti |
