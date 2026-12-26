# Litnus PrintLab V4.1 — Penyempurnaan UI Operasional

Patch ini untuk branch yang sudah menggunakan V4, bukan V2/V3. Tidak mengubah tarif/hitungan HPP, Google OAuth, PIN, ledger, atau struktur database. Menambahkan dua query stok baca-saja (ringkasan dan filter) dan memperbarui halaman operasional. Perubahan tampilan hanya aktif saat membuka Operasional; kalkulator dan Admin Tarif mempertahankan desain sebelumnya.

## Cara pemasangan

1. Pertahankan commit V4 yang sudah berjalan dan gunakan branch testing `update-v2` (atau buat `update-v4-ui` dari branch tersebut untuk pengujian terisolasi).
2. Backup database sesuai prosedur normal. Gunakan database staging terpisah dari produksi. Tidak perlu menjalankan migrasi database tambahan.
3. Ekstrak ZIP dan unggah isi file langsung ke **root** repository, bukan folder pembungkus:
   - `app.py`
   - `operations_ui.py`
   - `operations_v4_ui.py`
   - `operations_v4.py`
   - `operations_theme.css` (file baru yang wajib berada di samping app.py)
   - `PANDUAN_UI_V4_1.md`
   - tiga file pengujian di folder `tests/` (opsional untuk deployment, disarankan untuk pengembangan).
4. Commit ke branch testing, tunggu Streamlit redeploy. Pastikan semua file di atas berada pada commit yang sama. Jika perubahan CSS belum muncul, muat ulang browser.
5. Tidak perlu mengubah Secrets, mengimpor JSON tarif, atau menambah library. Pandas yang digunakan untuk status tabel sudah merupakan dependensi Streamlit.

## Perubahan pengalaman pengguna

- Tema khusus Operasional: latar netral terang, kartu putih, teal untuk tindakan utama, sidebar yang lebih ringkas, tanpa kutipan motivasi, header sederhana, dan ruang isi lebih luas.
- Menghapus radio button untuk navigasi halaman. Tombol menu yang aktif ditandai; menu tetap mengikuti peran pengguna. Radio tetap digunakan hanya untuk pilihan nilai (mis. mutasi Masuk/Keluar).
- Stok: ringkasan jumlah bahan aktif, saldo menipis (lebih dari 0 dan paling banyak minimum), serta saldo nol. Ringkasan merupakan hitungan seluruh bahan aktif, bukan hasil filter yang dibatasi 500 baris.
- Stok: pencarian nama/satuan, filter kategori dan kondisi, tampilan arsip, indikator kondisi berwarna dan tekstual, tabel, dan pilihan detail. Tambah bahan hanya dibuka dengan tombol Tambah bahan. Setelah menyimpan, bahan otomatis terpilih dan pengguna dapat mencatat saldo awal lewat mutasi Masuk.
- Edit bahan, riwayat mutasi dan arsip berada di panel tersendiri. Arsip mensyaratkan konfirmasi serta saldo 0 (aturan backend tidak berubah). Bahan dapat memiliki satuan standar atau satuan yang diketik sendiri.
- Pelanggan: daftar terlebih dahulu, tambah pelanggan sebagai tindakan eksplisit, detail/edit/riwayat/arsip terpisah.
- Penawaran dan Pesanan: daftar yang dapat dipindai, filter, lalu pilihan detail. Peran produksi tetap tidak menerima nominal harga/HPP.
- Dashboard dan laporan memakai tema yang sama. Tabel pengingat memakai label kolom bahasa Indonesia.
- Mobile: navigasi operasional dibagi menjadi grid yang menyesuaikan lebar layar, indikator stok dipadatkan, tombol tindakan berukuran target sentuh minimum 44 piksel, form menjadi satu kolom. Tabel yang lebar tetap dapat digeser secara horizontal dalam komponen tabel.

## Pengujian

- Buka Stok dengan data kosong: tombol Tambah bahan terlihat, tidak ada form otomatis. Klik Tambah bahan, isi lalu simpan; detail bahan harus tampil. Catat saldo awal, mutasi masuk/keluar, cek kondisi, filter, riwayat dan arsip.
- Coba pencarian dengan hasil kosong; tidak boleh otomatis membuka form tambah atau memilih bahan lain.
- Pastikan klik menu lain hanya merender halaman yang dipilih. Uji login marketing, produksi, keuangan dan admin; pengujian PIN serta fungsi transaksi tetap sama dengan V4.
- Uji navigasi desktop, tablet dan HP (360/390 px), keyboard Tab/Enter, label tombol, scroll halaman, tabel, klik dropdown, dan bottom navigation. CSS dibuat responsif tetapi rendering browser/HP belum dapat diverifikasi di lingkungan pengembangan ini.
- Regresi lokal: 28 pengujian lulus di Streamlit 1.69 dan PostgreSQL 16.2, termasuk alur stok baru. Untuk pengujian ulang jalankan `python -m unittest discover -s tests -v`. Variabel `LITNUS_V3_TEST_DB` hanya menunjuk database PostgreSQL kosong untuk pengujian, **bukan** database aktif. Pengujian memakai klaim login sintetis dan data uji; tidak mengakses deployment asli.
- Setelah lulus uji perangkat langsung, baru merge ke main. Jika ingin mengembalikan UI, revert commit patch ini ke V4 (bukan V3), karena V4 tetap diperlukan untuk membaca ledger koreksi/refund.

