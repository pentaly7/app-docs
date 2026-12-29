# Bagaimana menambah status partner baru ke PARTNER_RC_MAP? {#data-guide}

Tambahkan satu row ke `PARTNER_RC_MAP`, periksa hasilnya, lalu panggil `GET /reload-config`. **Tanpa reload, aplikasi tetap memakai daftar lama.** Kembali ke [halaman awal](index.html).

- Jalankan perubahan di luar jam sibuk.
- Simpan nilai lama sebelum mengubah atau menghapus row.
- Jalankan `COMMIT` hanya jika hasil pemeriksaan sesuai.

@answer scope="PARTNER_RC_MAP · data contoh · nama kolom adalah asumsi"

## Apa saja langkahnya? {#order}

@workflow id=data-steps-flow title="Urutan perubahan data"
| role backend | Langkah |
| role security | Pembatalan |
| check1 | Periksa data lama | backend |
| change1 | Ubah data | backend |
| verify1 | Hasil sesuai? | backend |
| reload1 | COMMIT dan reload | backend |
| undo1 | ROLLBACK | security |
| check1 > change1 | |
| change1 > verify1 | |
| verify1 > reload1 | ya |
| verify1 > undo1 | tidak |

@details diagram=data-steps-flow
| undo1 | Perubahan dibatalkan dan data kembali seperti semula. Periksa lagi nilainya sebelum mencoba ulang. |

@steps id=data-steps
| d1 | Periksa data lama | Pastikan status tersebut belum ada. | data-steps-flow | check1 |
| d2 | Ubah data | Jalankan satu perubahan saja dalam satu transaksi. | data-steps-flow | change1 |
| d3 | Hasil sesuai? | Baca ulang row sebelum `COMMIT`. | data-steps-flow | verify1 |
| d4 | COMMIT dan reload | Panggil `GET /reload-config` supaya aplikasi memuat daftar baru. | data-steps-flow | reload1 |

## Kolom apa yang diisi? {#columns}

| Kolom | Isi |
| --- | --- |
| `PARTNER_STATUS` (asumsi) | Status dari partner, persis seperti di response partner. Kolom ini menjadi key. |
| `RESP_CODE` (asumsi) | `respCode` dua digit yang dikirim ke caller |

## Menambah status baru {#add}

```sql title="Tambah"
-- 1. Periksa: hasilnya harus kosong
SELECT * FROM PARTNER_RC_MAP WHERE PARTNER_STATUS = '<status partner>';

-- 2. Tambah
BEGIN;
INSERT INTO PARTNER_RC_MAP (PARTNER_STATUS, RESP_CODE)
VALUES ('<status partner>', '<respCode>');

-- 3. Hasilnya harus satu row
SELECT * FROM PARTNER_RC_MAP WHERE PARTNER_STATUS = '<status partner>';
-- 4. Sesuai: jalankan COMMIT;   Tidak sesuai: jalankan ROLLBACK;
```

```sql title="Batalkan setelah COMMIT"
BEGIN;
DELETE FROM PARTNER_RC_MAP WHERE PARTNER_STATUS = '<status partner>';
COMMIT;
```

## Mengubah respCode {#modify}

```sql title="Ubah"
-- 1. Periksa: catat RESP_CODE yang lama
SELECT * FROM PARTNER_RC_MAP WHERE PARTNER_STATUS = '<status partner>';

-- 2. Ubah
BEGIN;
UPDATE PARTNER_RC_MAP SET RESP_CODE = '<respCode baru>'
WHERE PARTNER_STATUS = '<status partner>';

-- 3. Hasilnya harus satu row dengan nilai baru
SELECT * FROM PARTNER_RC_MAP WHERE PARTNER_STATUS = '<status partner>';
-- 4. Sesuai: jalankan COMMIT;   Tidak sesuai: jalankan ROLLBACK;
```

```sql title="Batalkan setelah COMMIT"
BEGIN;
UPDATE PARTNER_RC_MAP SET RESP_CODE = '<respCode lama>'
WHERE PARTNER_STATUS = '<status partner>';
COMMIT;
```

## Sudah selesai? {#done}

- [ ] Row yang berubah hanya satu.
- [ ] `GET /reload-config` sudah dipanggil di setiap server aplikasi.
- [ ] Inquiry dengan status tersebut mengembalikan `respCode` yang benar.
