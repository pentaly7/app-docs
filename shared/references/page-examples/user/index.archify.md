# Billing gateway: mulai dari sini {#start}

Billing gateway menerima request tagihan dari caller, meneruskannya ke partner, lalu mengembalikan `respCode`. **Mulai dari response atau pesan log** yang diterima, lalu buka halaman flow yang sesuai.

- Ada yang gagal: lihat [response](block:rc), [pesan log](block:logs), atau [gejala](block:symptoms).
- Ingin memahami satu transaksi: pilih [flow](block:flows)-nya.
- Ada status partner baru: [ubah data](block:data-tables).
- Untuk menjalankan aplikasi: lihat [config](block:config) dan [start dan stop](block:run).

@answer scope="User Guide · billing gateway"

## Config apa yang dipakai? {#config}

@from-facts config

@from-facts config-effects

## Flow apa saja yang ada? {#flows}

@from-facts flow-index

## Data apa yang bisa diubah manual? {#data-tables}

@from-facts data-tables

## Response apa yang diterima caller? {#rc}

@from-facts response-codes

## Pesan log apa yang muncul? {#logs}

@from-facts log-index

## Gejala apa yang terlihat? {#symptoms}

@from-facts common-errors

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

@groups diagram=app-architecture
| Pemanggil | caller |
| Server aplikasi | gateway |
| Server database | db |
| File di server aplikasi | saf |
| Partner | partner |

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

@from-facts storage

## Bagaimana start dan stop? {#run}

Aplikasi siap menerima request setelah log berisi `server started`. Jika database tidak bisa dihubungi saat start, aplikasi langsung berhenti.

```bash title="Start dan stop"
systemctl start billing-gateway
systemctl stop billing-gateway
```

## Bagaimana deploy ke production? {#deployment}

@from-facts deployment

## Di mana log, dan apakah aplikasi sehat? {#health}

Log ada di `logs/billing-gateway`. Setiap baris berisi `rrn`.

```bash title="Cari satu transaksi, lalu periksa aplikasi"
grep '<rrn>' logs/billing-gateway/app.log
curl http://localhost:8080/health
```

## Alert apa yang bisa menyala? {#alerts}

@from-facts alerts

@from-facts metrics

## Siapa yang dihubungi? {#owners}

@from-facts owners

## Apa arti istilahnya? {#glossary}

@from-facts glossary
