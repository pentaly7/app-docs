# Reload config: bagaimana mapping status partner dimuat ulang? {#reload-config-user}

`GET /reload-config` membaca semua row `PARTNER_RC_MAP` dan mengganti mapping di memory sekaligus. **Request yang sedang berjalan tidak terganggu.** Kembali ke [halaman awal](index.html).

- Jika gagal, mapping lama tetap dipakai.
- Setiap server aplikasi harus dipanggil sendiri.

@answer scope="Billing gateway · GET /reload-config"

## Apa yang diterima, dan apa yang diperiksa? {#rc}

@from-facts if-failed:reload-config

## Seperti apa request dan response yang berhasil? {#messages}

@from-facts messages:reload-config

## Siapa memanggil siapa? {#calls}

@sequence id=reload-calls title="Reload config yang berhasil"
| actor admin | Admin | external |
| actor app | Billing gateway | backend |
| actor db | Database | database |
| admin | app | GET /reload-config |
| app | db | baca PARTNER_RC_MAP |
| db | app | semua row | return |
| app | admin | 200 | return |

@details diagram=reload-calls
| admin | Mengirim header `api_key`. |
| app | Memeriksa key, membaca tabel, lalu mengganti mapping di memory. |
| db | Mengirim semua row `PARTNER_RC_MAP`. |

## Bagaimana alurnya, dan di mana bisa gagal? {#flow}

@workflow id=reload-full title="Reload config, semua langkah dan cabang"
| role backend | Langkah atau pemeriksaan |
| role security | Berhenti dengan error |
| role frontend | Awal dan akhir |
| lane l1 | Key |
| lane l2 | Baca |
| lane l3 | Pakai |
| start1 | GET /reload-config | frontend | l1 |
| key1 | api_key benar? | backend | l1 |
| e401 | 401 | security | l1 |
| read1 | Row terbaca? | backend | l2 |
| e500 | 500, mapping lama tetap | security | l2 |
| swap1 | Ganti mapping | backend | l3 |
| end1 | 200 | frontend | l3 |
| start1 > key1 | |
| key1 > e401 | tidak |
| key1 > read1 | ya |
| read1 > e500 | tidak |
| read1 > swap1 | ya |
| swap1 > end1 | |

@details diagram=reload-full
| start1 | Dipanggil setelah isi tabel diubah. |
| e401 | Periksa nilai `api_key` di request. |
| e500 | Periksa koneksi database, lalu panggil lagi. |
| end1 | Mapping baru sudah dipakai. |

@steps id=reload-steps
| r1 | api_key benar? | `api_key` di header dibandingkan dengan config `SERVER.API_KEY`. | reload-full | key1 |
| r2 | Row terbaca? | Semua row `PARTNER_RC_MAP` dibaca dari database. | reload-full | read1 |
| r3 | Ganti mapping | Mapping di memory diganti sekaligus. | reload-full | swap1 |
