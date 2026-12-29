# Inquiry tagihan: bagaimana jalannya, dan apa yang diperiksa saat gagal? {#inquiry-user}

Inquiry berhasil jika caller menerima HTTP `200` **dan** `respCode` sukses. HTTP `200` saja belum cukup, karena kegagalan di sisi partner juga dibalas dengan HTTP `200`.

- `respCode` `89`: partner tidak bisa dihubungi.
- `respCode` `68`: partner tidak menjawab dengan benar, atau status dari partner belum dikenal.
- `respCode` `05`: request ke partner gagal dibuat.
- HTTP `400`, `401`, `422`, atau `500`: request berhenti di aplikasi. Penyebabnya ada di tabel response code.

@answer scope="Billing gateway · POST /inquiry · data contoh"

## Response code apa yang muncul, dan apa yang diperiksa? {#rc}

| Yang diterima caller | Penyebab | Periksa |
| --- | --- | --- |
| `respCode` `89` | Koneksi atau DNS ke partner gagal. Request belum sampai. | Koneksi server ke `PARTNER_INQUIRY_URL` |
| `respCode` `68` | Partner terlambat, menjawab selain 2xx, atau statusnya belum dikenal. | Lihat bagian [dua arti 68](block:rc68-steps) |
| `respCode` `05` | Request ke partner gagal dibuat. Penyebabnya tidak ada di log. | Penulisan `PARTNER_INQUIRY_URL` |
| `401` invalid api key | `api_key` caller berbeda dengan config. | `SERVER.API_KEY` |
| `422` | `Content-Type` bukan JSON. | Header request caller |
| `400` Bad request | JSON rusak atau tipe data salah. | Teks setelah `Bad request:` |
| `500` validation error | Field wajib tidak dikirim. | Nama field di teks response |
| `500` negative Repeat count | Nama lebih dari 30 byte atau referensi lebih dari 11 byte. | Response partner, lalu teruskan ke developer |

## respCode 68 punya dua arti. Yang mana? {#rc68}

@workflow id=rc68-flow title="Membedakan dua arti respCode 68"
| role backend | Pemeriksaan |
| role security | Penyebab |
| start | respCode 68 | backend |
| look | Ada log lookup rc? | backend |
| unknown | Status belum dikenal | security |
| silent | Partner tidak menjawab | security |
| start > look | |
| look > unknown | ya |
| look > silent | tidak |

@details diagram=rc68-flow
| start | Kode ini muncul saat partner tidak menjawab dengan benar, dan juga saat status partner belum dikenal. |

@steps id=rc68-steps
| r1 | Ada log lookup rc? | Cari teks `failed to look up rc` pada log dengan `rrn` transaksi tersebut. | rc68-flow | look |
| r2 | Status belum dikenal | Partner sudah menjawab. Tambahkan statusnya lewat halaman [ubah data](data.html#add). | rc68-flow | unknown |
| r3 | Partner tidak menjawab | Request mungkin sudah sampai. Tanyakan `transid` ke partner. | rc68-flow | silent |

## Bagaimana alur lengkapnya? {#flow}

@workflow id=inquiry-full title="Alur lengkap inquiry"
| role external | Partner |
| role backend | Langkah atau pemeriksaan |
| role security | Berhenti dengan error HTTP |
| role database | Error respCode, alur berlanjut |
| role frontend | Awal dan akhir |
| lane l1 | Terima |
| lane l2 | API key |
| lane l3 | Header |
| lane l4 | Isi request |
| lane l5 | Tanya partner |
| lane l6 | Koneksi |
| lane l7 | Jawaban |
| lane l8 | Request keluar |
| lane l9 | Mapping |
| lane l10 | Data tagihan |
| lane l11 | Selesai |
| start | Request masuk | frontend | l1 |
| log | Catat di log | backend | l1 |
| key | api_key cocok? | backend | l2 |
| e401 | 401 invalid api key | security | l2 |
| type | Header JSON? | backend | l3 |
| e422 | 422 | security | l3 |
| parse | Isi JSON valid? | backend | l4 |
| e400 | 400 Bad request | security | l4 |
| service | Siapkan data | backend | l5 |
| client | Panggil partner | backend | l5 |
| api | Partner billing API | external | l5 |
| dial | Koneksi gagal? | backend | l6 |
| rc89 | respCode 89, lalu log | database | l6 |
| reply | Partner tidak menjawab? | backend | l7 |
| rc68 | respCode 68, lalu log | database | l7 |
| other | Request gagal dibuat? | backend | l8 |
| rc05 | respCode 05, lalu log | database | l8 |
| lookup | Status dikenal? | backend | l9 |
| rc68map | respCode 68, lalu log | database | l9 |
| long | Data terlalu panjang? | backend | l10 |
| e500 | 500 negative Repeat | security | l10 |
| build | Susun data tagihan | backend | l11 |
| logs | Tulis log transaksi | backend | l11 |
| ok | 200 dan respCode | frontend | l11 |
| start > log |  |
| log > key |  |
| key > type | ya |
| key > e401 | tidak |
| type > parse | ya |
| type > e422 | tidak |
| parse > service | ya |
| parse > e400 | tidak |
| service > client |  |
| client > api | POST |
| client > dial |  |
| dial > reply | tidak |
| dial > rc89 | ya |
| reply > other | tidak |
| reply > rc68 | ya |
| other > lookup | tidak |
| other > rc05 | ya |
| lookup > long | ya |
| lookup > rc68map | tidak |
| long > build | tidak |
| long > e500 | ya |
| build > logs |  |
| logs > ok |  | emphasis |

@details diagram=inquiry-full
| start | Caller mengirim `POST /inquiry` dengan header `api_key`. |
| e401 | Request berhenti. Tidak ada row di `TXN_LOG` maupun `LEDGER_TRANS`. Periksa: cocokkan `api_key` caller dengan `SERVER.API_KEY`. |
| e422 | Request berhenti dan partner tidak dipanggil. Periksa: header `Content-Type` dari caller harus JSON. |
| e400 | Request berhenti dan partner tidak dipanggil. Periksa: teks setelah `Bad request:` menunjukkan bagian yang salah. |
| api | Sumber data tagihan. Alamatnya ada di `PARTNER_INQUIRY_URL`. |
| rc89 | Link ke partner putus. HTTP tetap `200` dan row log tetap ditulis. Periksa: koneksi, DNS, dan `PARTNER_INQUIRY_URL`. |
| rc68 | Partner tidak menjawab dengan benar. HTTP tetap `200` dan row log tetap ditulis. Periksa: tanyakan `transid` ke partner. |
| rc05 | Request ke partner gagal dibuat. HTTP tetap `200` dan row log tetap ditulis. Periksa: penulisan `PARTNER_INQUIRY_URL`. |
| rc68map | Partner sudah menjawab, tetapi statusnya belum ada di `PARTNER_RC_MAP`. Log berisi `failed to look up rc`. Periksa: tambahkan statusnya lewat halaman ubah data. |
| e500 | Nama lebih dari 30 byte atau referensi lebih dari 11 byte. Caller menerima HTTP `500`. Periksa: response partner, lalu teruskan ke developer. |

@steps id=full-steps
| f1 | Catat di log | Log mencatat Step 1 `IN` sebelum pemeriksaan apa pun. | inquiry-full | log |
| f2 | api_key cocok? | Dibandingkan dengan `SERVER.API_KEY`. Jika berbeda, tidak ada row log transaksi. | inquiry-full | key |
| f3 | Header JSON? | `Content-Type` harus JSON. | inquiry-full | type |
| f4 | Isi JSON valid? | Format JSON dan tipe data diperiksa. Field wajib yang kosong menghasilkan `500` validation error. | inquiry-full | parse |
| f5 | Siapkan data | `transid` dibuat dari `TXN_ID_PREFIX` dan `rrn`. | inquiry-full | service |
| f6 | Panggil partner | Aplikasi menunggu paling lama `CLIENT.PARTNER.TIMEOUT`. | inquiry-full | client |
| f7 | Koneksi gagal? | Request belum sampai ke partner. Periksa koneksi, DNS, dan `PARTNER_INQUIRY_URL`. | inquiry-full | dial |
| f8 | Partner tidak menjawab? | Timeout, status selain 2xx, atau isi bukan JSON. Request mungkin sudah sampai ke partner. | inquiry-full | reply |
| f9 | Request gagal dibuat? | Biasanya karena penulisan `PARTNER_INQUIRY_URL` salah. Tidak ada pesan di log. | inquiry-full | other |
| f10 | Status dikenal? | Status partner dicari di `PARTNER_RC_MAP`. Jika tidak ada, log berisi `failed to look up rc`. | inquiry-full | lookup |
| f11 | Data terlalu panjang? | Batas nama 30 byte dan referensi 11 byte. | inquiry-full | long |
| f12 | Susun data tagihan | Data dari partner disusun menjadi `billData`. | inquiry-full | build |
| f13 | Tulis log transaksi | Row ditulis ke `TXN_LOG` dan `LEDGER_TRANS`. Kegagalan menulis tidak mengubah response. | inquiry-full | logs |
| f14 | 200 dan respCode | Log mencatat Step 1 `OUT`. Status HTTP tetap `200` walaupun `respCode` berisi error. | inquiry-full | ok |

## Data apa yang tersimpan? {#data}

| Kejadian | `TXN_LOG` dan `LEDGER_TRANS` |
| --- | --- |
| Ditolak dengan `401` | Tidak ada row |
| Partner gagal (`89`, `68`, `05`) | Row tetap ditulis |
| Database tidak bisa dihubungi | Row masuk file SAF, lalu ditulis ulang nanti |
| Log berisi `error insert ...` | Row hilang dan tidak masuk SAF |

## Apa yang dilakukan saat ada laporan gagal? {#checklist}

Kembali ke [halaman awal](index.html).

- [ ] Minta `rrn` dan response lengkap dari caller.
- [ ] Cocokkan `respCode` atau status HTTP dengan tabel di halaman ini.
- [ ] Cari `rrn` di log aplikasi. Pastikan Step 1 `IN` dan `OUT` ada.
- [ ] Untuk `68` atau `89`, siapkan `transid` sebelum menghubungi partner.
