# Panduan pemasangan Litnus PrintLab v2

## Paket yang diterima

1. **litnus-printlab-v2.zip** — source lengkap untuk GitHub, berdasarkan ZIP repo main commit a0b0cca. Paket ini sengaja tidak berisi kredensial, tarif produksi asli, PIN atau target margin bisnis.
2. **litnus-bootstrap-private.json** — file migrasi **PRIVAT**, terpisah. Berisi acuan default dari source v1 yang telah diberikan, BUKAN snapshot tarif aktual PostgreSQL. Jangan upload ke GitHub, PWA, atau folder docs. Simpan di komputer pribadi. Jika tarif DB sudah lengkap, tidak wajib memakai file ini.

Jangan memasang patch HPP lama di atas v2. v2 sudah memiliki otorisasi PIN sendiri.

## 1. Backup dan staging (jangan langsung mengganti main)

- Backup database PostgreSQL yang dipakai aplikasi (termasuk tabel litnus_settings dan litnus_history). Simpan backup secara privat.
- Catat commit/branch deployment lama dan pastikan pengaturan Streamlit Secrets lama tetap tersedia. Jangan mengirim salinan secrets kepada orang lain.
- Di GitHub, buat branch **update-v2** dari main (branch selector → ketik nama branch → Create branch).
- Jika menggunakan database staging, buat database/tabel salinan yang terpisah. Jangan menguji perubahan harga staging pada DB produksi. Grant role yang sudah digunakan untuk CREATE TABLE, SELECT, INSERT, UPDATE pada schema aplikasi. Tabel lama tidak dihapus; table baru dibuat jika belum ada.
- Jika deploy staging dengan subdomain baru, tambahkan redirect URI OAuth staging ke Google Cloud Console; jangan mengganti callback produksi. Alur login Google tetap st.login/st.user.

## 2. Upload source melalui GitHub web

1. Ekstrak litnus-printlab-v2.zip. Di dalam folder project tersedia app.py, requirements.txt, assets, docs, dan modul-modul lain. Pastikan berada pada branch update-v2.
2. Pilih **Add file → Upload files**. Unggah isi folder project (bukan file ZIP dan bukan folder pembungkus itu sendiri) atau hanya berkas baru/berubah berikut.
3. Commit dengan pesan `Litnus PrintLab v2 - PIN, material catalog, pricing migration`. Untuk file .gitignore yang tersembunyi, tambahkan melalui **Add file → Create new file** jika browser tidak mengunggah dotfile.
4. Jangan unggah litnus-bootstrap-private.json, .streamlit/secrets.toml, data pelanggan, backup DB, atau PIN asli. secrets.example.toml adalah placeholder yang aman.

File berubah/baru yang harus berada di root:

- app.py, engine.py, preflight.py, preflight_ui.py
- pricing.py, print_comparison.py, print_documents.py, production_costs.py, production_costs_ui.py
- settings.py, catalog.py, config_migration.py, pdf_limits.py, quote_history.py
- hpp_access.py, hpp_pin_core.py, generate_hpp_pin.py
- requirements.txt, secrets.example.toml, .gitignore
- README.md, VALIDASI.md, PANDUAN_UPDATE_V2.md, tests/test_v2.py (opsional untuk operasional, berguna untuk QA)

Aset dan modul export/PDF reader tetap seperti v1. Jangan menghapus folders assets, pdf_reader, quote_card, text_export, invoice_export, pwa, docs, .streamlit. Folder docs adalah PWA publik; jangan menyimpan data privat di dalamnya. Jika memakai Git CLI, buat branch, salin file dengan struktur yang sama, periksa `git status` / `git diff`, commit dan push branch tersebut. Review diff sebelum merge.

## 3. Konfigurasi PIN di Streamlit Secrets (privat)

Pastikan Python 3 tersedia. Dari folder project yang sudah diekstrak, jalankan di terminal:

```bash
python generate_hpp_pin.py
```

Masukkan PIN kuat 6–12 digit (ideal 8–12 digit, tanpa pola/tanggal lahir). Generator meminta ulang PIN dan mencetak hanya salt/hash. Jangan membagikan PIN di chat atau memasukkannya ke repo.

Di Streamlit Community Cloud → Manage app / App settings → Secrets, **tambahkan blok berikut di akhir** pengaturan lama. Ganti placeholder dengan hasil generator.

```toml
[hpp_access]
pin_salt = "HASIL_GENERATOR"
pin_hash = "HASIL_GENERATOR"
viewer_emails = []
```

- Pertahankan root `admin_emails`, [database], dan [auth] yang sudah ada, termasuk redirect_uri, cookie_secret, client_id, client_secret, server_metadata_url. Jika [hpp_access] sudah ada, edit tabel tersebut, jangan membuat tabel kedua.
- `admin_emails` di root TOML berisi akun admin yang boleh membuka/menyimpan tarif setelah PIN. `viewer_emails` opsional untuk akun staf yang boleh melihat HPP setelah PIN tetapi tidak mengedit tarif. Google harus menyediakan claim sub dan email_verified=true (email yang terverifikasi); jika token kedaluwarsa, masuk ulang.
- Akses terbuka 10 menit, diperiksa berkala saat sesi terhubung. Tombol kunci kembali dan logout mencabut akses di sesi itu. Lima kali PIN salah mengunci percobaan akun selama 15 menit dalam DB, termasuk lintas sesi/worker. PIN tidak dicatat di audit log. Bukan MFA independen yang tahan phishing karena PIN dapat dibagikan; gunakan kode panjang dan batasi allowlist.

## 4. Deployment staging dan migrasi data

Deploy branch update-v2 dengan entrypoint app.py dan secrets staging. Versi Streamlit >=1.69 diperlukan untuk cache PDF per sesi. Pastikan app benar-benar terhubung ke PostgreSQL. Tanpa data lengkap, kalkulator berhenti dengan pemberitahuan admin; tidak ada nominal cadangan.

**Apabila data lama belum lengkap**, buka aplikasi staging → Akun → Masuk dengan Google → Admin Tarif → masukkan PIN → buka "Migrasi tarif lama" → unggah litnus-bootstrap-private.json → klik "Isi data yang kosong dari file lama". Sistem mengisi nilai yang kosong/absen; 0, False, tarif tersimpan dan jenjang diskon lama dipertahankan, termasuk B5 lama untuk ISO/JIS jika belum terpisah. Tidak terjadi penyimpanan sampai kamu menekan Simpan & Terapkan; periksa seluruh draft dan simulasi.

Nilai yang dulu berasal dari fallback source v1 didapat dari JSON privat tersebut; tidak otomatis membaca database nyata saat paket dibuat. Jika konfigurasi lama pernah memakai schema toner flat, verifikasi kembali tarif toner A3/BW. Setelah memastikan margin, DP, simplex, hardcover legacy, HPP toner, kertas, dan paket finishing, masukkan alasan perubahan dan klik Simpan. Jika tidak memakai paket finishing lama, masukkan secara eksplisit pengali legacy (minimal 1) untuk memenuhi struktur kebijakan.

## 5. Mengatur bahan dan hardcover (semua per ukuran buku)

Di Admin Tarif, tab Master bahan:
- **Kertas isi:** klik + untuk tambah nama bahan (cantumkan gramatur dalam nama). Kolom per ukuran adalah HPP per halaman sesuai konvensi lama (bukan per lembar fisik); masukkan nominal sesuai unit. Centang Aktif agar tersedia di kalkulator. Tidak ada harga dummy.
- **Kertas cover:** klik + atau gunakan contoh baris nonaktif, kemudian masukkan HPP bahan cover *dan* HPP cetak cover per eksemplar untuk ukuran yang ditawarkan.
- **Laminasi:** pilih/masukkan Doff, Glossy atau nama baru. Tarif setiap ukuran adalah per eksemplar. Opsi Tanpa laminasi otomatis tanpa biaya.
- **Penjilidan:** isi HPP Soft Cover dan Hard Cover secara independen per ukuran. Masukkan karton hardcover, endpaper, lem, jasa operasional dalam HPP jilid jika berlaku; jangan juga menghitung di cover. Kolom Jual khusus jilid bersifat opsional (harga jual jasa jilid saja, bukan seluruh buku). Kosong = harga otomatis dengan target margin. Tarif khusus di bawah aturan margin minimum ditolak.
- Hapus baris = nonaktifkan/mengarsipkannya; histori konfigurasi tetap ada di PostgreSQL. Kosong = tidak ditawarkan; 0 = gratis yang dimasukkan secara eksplisit. Pilihan kalkulator difilter sesuai tarif lengkap untuk ukuran terkait.
- **Paket lama:** tetap tersedia bila HPP finishing lama terisi dan status aktif. Ini mempertahankan rumus v1 termasuk pengali hardcover hanya pada harga jual finishing gabungan. Jangan menganggap pengali legacy adalah HPP hardcover yang terukur. Mode "Bahan & jilid terpisah" tidak mengenakan biaya paket lama maupun pengali hardcover lama. Setelah seluruh HPP komponen baru terisi dengan benar, nonaktifkan paket lama jika diinginkan.

Contoh formulanya (tanpa nominal produksi): HPP isi = HPP kertas + toner; HPP detail = HPP isi + cover bahan + cetak cover + laminasi + jilid. Margin dasar: HPP/(1−target margin). Harga normal dibulatkan naik ke ribuan. Diskon oplah dan khusus dibatasi harga aman, ongkir/penyesuaian berkas bukan laba cetak.

## 6. Uji sebelum menggabungkan ke main

- [ ] Tarif paket lama cocok pada contoh transaksi sungguhan sebelum/ sesudah, termasuk hardcover dan campuran warna.
- [ ] Admin bisa menambah, menonaktifkan dan memilih bahan baru untuk ukuran tertentu.
- [ ] Paket detail menghitung cover, laminasi, serta jilid tepat sekali; hardcover memiliki HPP sendiri.
- [ ] Tamu dan akun tidak diizinkan tidak melihat HPP, laba, margin, batas minimum, atau editor tarif, termasuk ekspor dan pesan error.
- [ ] Google OAuth berfungsi pada hosting tujuan; akun viewer hanya melihat HPP sesudah PIN, admin edit memakai PIN.
- [ ] PIN salah 5 kali ditolak lintas sesi; PIN benar membuka data; tombol kunci, logout, pergantian akun dan timeout menutup kembali.
- [ ] Uji ekspor TXT/HTML/nota, penawaran kuantitas 1–1.000, PDF split serta tiga opsi cetak.
- [ ] Simpan penawaran melalui tab nota, buka Riwayat akun sendiri, gunakan spesifikasi menjadi draft (harga dihitung ulang memakai tarif terbaru). Bagikan estimasi melalui WhatsApp hanya ketika pengguna menekan tombol.
- [ ] Uji layar Android/iOS (360/390/768 px) dan desktop, navigasi bawah, ringkasan harga, papan ketik PIN, serta panel PWA. PWA yang membungkus Streamlit lewat iframe masih perlu uji cookie Google; opsi buka langsung tetap ada.
- [ ] Uji transaksi simpan versi tarif dari dua sesi admin; versi kadaluwarsa ditolak.
- [ ] Tinjau kembali kebijakan PL dan izin Google/DB. Nilai HPP yang pernah ada di riwayat Git masih bisa diketahui; menghapus source terbaru tidak menghapus histori. Harga jual dan diskon publik juga masih dapat digunakan untuk memperkirakan biaya secara tidak langsung.

Setelah lulus staging, merge update-v2 ke main (pull request). Aplikasi produksi mengikuti source branch yang dikonfigurasi; pastikan Secrets PIN produksi sudah disiapkan dan jangan menimpa DB produksi dengan DB staging. Jika data aktif belum lengkap, lakukan migrasi privat pada Admin Tarif aplikasi produksi segera setelah deploy. Jangan melakukan migrasi produksi saat jam sibuk.

## Rollback dan cakupan

Jika update bermasalah, kembalikan commit/branch lama setelah menyiapkan pemulihan database dari backup. Versi lama memakai bentuk data legacy dan matriks harga lama, sehingga revert source saja tidak menjamin kompatibilitas setelah konfigurasi v2 disimpan. Jangan menghapus tabel lama atau memulihkan backup di atas transaksi baru tanpa pemeriksaan.

Riwayat penawaran menampilkan data milik akun Google yang menyimpan, menyimpan harga final yang dipilih dan versi tarif; tidak menyimpan HPP. Restorasi draft menggunakan tarif sekarang, bukan mengunci harga historis. Fitur lama tetap memiliki draft session dan ekspor. Fitur tambahan yang lebih besar—CRM lengkap, workflow approval permintaan diskon, pelacakan pesanan/produksi real-time, dan dashboard laba transaksi terealisasi—masih fase lanjutan. Diskon khusus saat ini dibatasi kepada admin yang sudah PIN, bukan alur approval multi-pihak.

Batas sumber daya PDF: ukuran 200 MB, maksimum 2.000 halaman, dan batas 24 juta piksel per render untuk menjaga server. File yang lebih besar/luas harus dibagi atau disesuaikan. Cache PDF per sesi diberi TTL 10 menit dan pembatas jumlah item; PDF aktif masih tersimpan selama sesi (dapat dilepas secara manual). Tidak ada klaim dukungan offline penuh.

**Status pengujian:** baca VALIDASI.md. Belum ada deployment ke akun GitHub/Streamlit pengguna dan belum ada akses ke database produksinya. Staging wajib dilakukan sebelum merge.
