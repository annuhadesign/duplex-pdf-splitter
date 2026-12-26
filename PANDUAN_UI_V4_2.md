# Litnus PrintLab V4.2

Paket ini memperbarui aplikasi yang sudah menggunakan V4.1. Latar gradasi, bingkai transparan, logo, sidebar, kartu kutipan desktop, sapaan, dan profil mengikuti tampilan utama. CSS khusus hanya menata komponen di dalam Operasional. Submenu berikon mengikuti izin pengguna. Tombol tambah mengikuti panjang teks. Saat daftar pelanggan kosong, pencarian disembunyikan sampai ada data. Jika hanya ada pelanggan arsip, kontrol untuk menampilkan arsip tetap tersedia.

## Pemasangan di branch uji

1. Pastikan branch `update-v2` masih memakai V4.1. Jika kamu sudah mengedit keempat file aplikasi sesudah V4.1, bandingkan perubahan sebelum menimpa file.
2. Ekstrak ZIP. Di GitHub buka branch uji dan pilih Add file → Upload files.
3. Unggah `app.py`, `operations_ui.py`, `operations_v4_ui.py`, dan `operations_theme.css` sejajar di root dalam satu commit. Pastikan CSS lama ikut tertimpa. Panduan dan folder tests boleh disertakan. Pertahankan file V4.1 lainnya.
4. Setelah Streamlit selesai memperbarui aplikasi, muat ulang halaman. Tidak ada pengaturan Secrets, dependensi, tarif, atau migrasi database tambahan.

## Pemeriksaan sebelum merge

- Di desktop, pindah dari Hitung Harga Cetak ke Operasional, kemudian ke Estimasi Tanpa PDF. Logo, area kerja, latar, dan posisi sidebar harus konsisten. Pastikan sidebar dan area utama dapat digulir ketika tinggi layar terbatas.
- Di Operasional, cek ikon submenu dan penanda menu aktif. Akun produksi hanya melihat menu sesuai perannya. Cek bahwa HPP tetap meminta PIN.
- Di Pelanggan, klik Tambah pelanggan dan Batal. Saat hanya ada arsip, centang Sertakan pelanggan diarsipkan. Di Stok, periksa filter, tiga ringkasan, dan form tambah bahan.
- Di HP ukuran 360 dan 390 piksel, cek label panjang, navigasi bawah, dan tombol simpan. Tabel lebar dapat digeser di area tabel. Sidebar desktop dan kartu kutipan tetap disembunyikan di HP sesuai perilaku kalkulator.
- Bila ada masalah tampilan, kembalikan commit patch ini ke V4.1.

Pengujian lokal dilakukan dengan Streamlit AppTest, PostgreSQL uji dan data sintetis. 28 pengujian regresi dan 3 pengujian tambahan lulus. Tampilan browser desktop dan HP fisik belum diverifikasi. Pengujian lokal tidak mengubah aplikasi yang telah di-deploy.
