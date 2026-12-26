# Validasi Litnus PrintLab v2

Source dasar: snapshot a0b0cca dari ZIP pengguna. Tidak ada perubahan eksternal ke GitHub, Streamlit Cloud, Google OAuth atau database produksi.

## Hasil

- 640 skenario regresi paket lama: HPP, floor harga, harga jual akhir, total dan DP identik dengan source awal menggunakan acuan legacy dari source pengguna. Kombinasi mencakup lima ukuran, dua kertas, dua mode, dua jilid, empat oplah, dan empat skenario warna/cakupan. Tidak membuktikan semua data DB produksi sama; lakukan uji pesanan riil sebelum deploy.
- 13 tes otomatis dengan data sintetis: pricing mode legacy/detail, tarif per ukuran, override hardcover, cakupan, diskon, ekspor, penolakan tarif kosong, migrasi preservatif, hash PIN, pembatasan percobaan, pemisahan histori, alur Streamlit tamu/PDF serta admin PIN dan simpan. Tes UI menggunakan SQL contract stub.
- 5 tes integrasi tambahan dijalankan terhadap PostgreSQL lokal 16.2 terisolasi (bukan DB pengguna): admin PIN + simpan/relock, lockout DB per akun, database baru dan konflik versi, alur tamu/PDF, histori per akun. Klaim Google dimock; bukan Google OAuth live.
- Aplikasi dikompilasi dengan Python 3.12 dan diuji dengan Streamlit 1.69.0.
- Cache PDF diberi scope session, TTL dan batas item. Formula cakupan tidak diganti.
- Browser Chromium lokal tidak tersedia (binary launcher tidak lengkap), jadi layout viewport fisik/ponsel dan PWA **belum** diverifikasi secara visual. CSS mobile harus diperiksa di staging.
- Tidak ada tarif aktif fallback dari nominal source asli. Data bootstrap PRIVATE terpisah dari paket GitHub, berasal dari source v1, bukan pembacaan database produksi.

## Tes ulang (dari root repo)

```bash
python -m pip install -r requirements.txt
python -m compileall -q .
python -m unittest discover -s tests -v
```

Tes fixture hanya menggunakan angka sintetis yang tidak dipakai aplikasi saat operasional. Jalankan uji staging terpisah dengan PostgreSQL dan login Google privat yang telah dikonfigurasi.
