# Flow lain: apa yang dilakukan, dan apa yang diperiksa? {#other-flows}

Halaman ini berisi flow pendek. Setiap bagian menjelaskan satu flow. Kembali ke [halaman awal](index.html).

@answer scope="User Guide · billing gateway"

## GET /reload-config: memuat ulang mapping status partner {#reload-config}

1. `api_key` diperiksa.
2. Semua row `PARTNER_RC_MAP` dibaca.
3. Mapping di memory diganti sekaligus. Request yang sedang berjalan tidak terganggu.

@from-facts if-failed:reload-config
