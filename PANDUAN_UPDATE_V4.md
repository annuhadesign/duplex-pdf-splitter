# Litnus PrintLab V4 — Penyempurnaan operasional dan keuangan

Paket patch untuk V3 yang telah berhasil di staging. Tidak membawa data pelanggan, tarif, PIN asli, atau kredensial. Aplikasi tetap Streamlit, Google OAuth, PostgreSQL dan GitHub.

## 1. Pasang di branch testing (V3 → V4)

1. Backup/database snapshot dari penyedia PostgreSQL, terutama sebelum mencoba V4. Simpan versi commit V3 yang sudah berfungsi. V4 mengubah interpretasi pembayaran dengan ledger tambahan; **jangan jalankan V3 dan V4 terhadap DB operasional yang sama setelah terdapat refund/koreksi**. V3 tidak membaca ledger V4, sehingga saldo bisa salah. Untuk rollback setelah V4 menghasilkan transaksi, lakukan forward-fix atau pemulihan DB tervalidasi dengan rekonsiliasi transaksi; jangan hanya revert kode.
2. Gunakan branch `update-v2` yang sekarang memuat V3 dan deployment `litnusprintlab-v2.streamlit.app`, sesuai workflow yang telah berhasil. Alternatif yang lebih terisolasi: buat branch `update-v4` dari branch V3 yang benar dan deployment baru dengan database/testing OAuth terpisah. Jangan langsung upload ke main. Pastikan database staging terpisah dari produksi.
3. Ekstrak `litnus-printlab-v4-update.zip`. Di GitHub → branch testing → Add file → Upload files, unggah **isi folder hasil ekstraksi**, bukan folder pembungkus. `app.py`, `operations.py`, `operations_ui.py`, `operations_roles.py`, `operations_schema_v4.py`, `operations_v4.py`, `operations_v4_ui.py`, `operations_documents.py`, `operations_reports.py`, `generate_finance_pin.py`, `requirements.txt` berada langsung di root bersama file V2/V3 lain. File tests ada di folder `tests/`. `.gitignore` tersembunyi mungkin harus ditambahkan manual memakai GitHub, pastikan pola backup dan laporan privat ikut diabaikan.
4. Commit, biarkan Streamlit menginstal `openpyxl` tambahan (dipakai untuk XLSX), lalu reboot aplikasi testing bila perlu. Jangan menghapus `hpp_access.py`, `hpp_pin_core.py`, `official_quote.py`, `operations_core.py`, file kalkulator, aset dan komponen PDF V2–V3. Paket ini bukan full source V1.
5. Pertahankan Secrets V3 yang sudah berfungsi: root `admin_emails`, `[auth]`, `[database]`, `[hpp_access]`. Edit blok `[operations]` yang lama; jangan membuat tabel TOML ganda. Email berikut contoh, sesuaikan:

```toml
[operations]
staff_emails = []
marketing_emails = ["marketing@example.com"]
production_emails = ["produksi@example.com"]
finance_emails = ["keuangan@example.com"]
finance_pin_salt = "HASIL_GENERATOR"
finance_pin_hash = "HASIL_GENERATOR"
```

**staff_emails** lama tetap kompatibel (marketing + produksi). Untuk pemisahan ketat, pindahkan email dari list lama ke list perannya kemudian kosongkan `staff_emails`. Admin root otomatis memiliki semua peran, tetapi perlu PIN HPP untuk aksi sensitif. Viewer HPP V2 tidak otomatis menjadi staf/keuangan, dan sebaliknya. Jika satu email masuk beberapa peran, hak akses merupakan gabungan. Jangan beri hak staf kepada akun pelanggan.

Jika hanya admin yang mencatat pembayaran, `finance_emails` boleh kosong dan hash PIN keuangan boleh tidak diisi. Jika staf keuangan akan mencatat, jalankan di komputer lokal (root hasil ekstraksi atau repo yang sudah memiliki `hpp_pin_core.py`):

```bash
python generate_finance_pin.py
```

Gunakan PIN 6–12 digit, **berbeda** dari PIN HPP. Generator mencetak dua baris untuk `[operations]`. Salin salt/hash ke tabel tersebut, jangan mengganti `[hpp_access]`. PIN keuangan berlaku 10 menit, dikunci setelah lima kegagalan selama 15 menit, terpisah dari hak HPP. Jangan mengirim PIN asli/hash ke chat atau GitHub. Paket ini menyertakan `hpp_pin_core.py` yang sama dengan V3 agar generator dapat dijalankan langsung dari folder ekstraksi.

6. Login admin → Operasional; migrasi otomatis menambahkan kolom `payment_due`, empat tabel (`litnus_v4_adjustments`, `litnus_v4_stock`, `litnus_v4_stock_moves`, `litnus_v4_targets`), index, dan view `litnus_v4_ledger`. Tidak menghapus tabel atau pembayaran V3. DB role perlu izin ALTER TABLE milik app, CREATE TABLE/VIEW/INDEX, SELECT dan CRUD sesuai operasi. Gunakan PostgreSQL UTF-8. JSON tarif lama tidak perlu diimpor ulang jika tarif lengkap.

## 2. Hak akses

| Peran | Akses |
|---|---|
| Akun biasa/tamu | Kalkulator dan riwayat pribadi V2; bukan CRM bersama |
| Marketing | CRM bersama, penawaran/diskon ajukan, buat pesanan, lihat spesifikasi dan ringkasan bayar, tetapkan ongkir yang belum diketahui, performa milik akun sendiri, pengingat |
| Produksi | Pesanan, spesifikasi, alamat untuk pengiriman, update status, stok fisik, pengingat produksi/stok. Harga, HPP, saldo pembayaran dan rincian koreksi tidak dikirim dari query pesanan untuk pengguna produksi saja. Status kesiapan pembayaran terlihat tanpa nominal. |
| Keuangan + PIN keuangan | Pencatatan pembayaran/refund/koreksi, update ongkir/jatuh tempo, invoice & bukti PDF; ringkasan pesanan. Tanpa izin tambahan tidak melihat HPP, dashboard laba, CRM penuh atau persetujuan diskon. |
| Admin + PIN HPP | Semua peran, persetujuan diskon, pengaturan tarif, pembatalan/membuka kembali pesanan, dashboard, target marketing, Excel dan backup privat. |

Marketing masih berbagi CRM, penawaran dan daftar pesanan bersama (belum isolasi per pelanggan/marketing). Performa nonadmin hanya milik akun tersebut. Pengguna finance/marketing melihat ringkasan pembayaran pesanan, tetapi pencatatan dan dokumen keuangan memerlukan PIN. Admin tanpa PIN bisa mengelola operasional biasa, bukan data HPP dan tindakan finance.

## 3. Ledger transaksi, koreksi dan refund

Operasional → Pesanan → Pembayaran, koreksi & dokumen (PIN).

- Penerimaan asli tetap disimpan di `litnus_v3_payments`. Setiap **Koreksi** (membalik catatan input yang salah, tidak otomatis ada uang keluar) atau **Refund** (uang sudah benar-benar dikembalikan di luar aplikasi) membuat entri negatif baru yang menyebut pembayaran asal, nominal, alasan, referensi, aktor dan waktu. Data asli tidak dihapus. Pembayaran neto = penerimaan − refund − koreksi. Tidak boleh membalik lebih dari penerimaan yang belum dibalik. Pencatatan baru dibatasi tagihan diketahui; saldo tidak boleh negatif/berlebih. Klik ganda dengan nonce yang sama tidak membuat entri kedua, sedangkan entri dengan ID berbeda tetap harus dicek staf.
- Koreksi/refund tidak melakukan transfer bank. Finance memasukkan bukti/catatan yang sudah diverifikasi. Bila salah input, balik bagian/nominal yang salah lalu catat penerimaan yang benar bila diperlukan. Koreksi dan refund ditampilkan terpisah di laporan, dibukukan pada tanggal pencatatan WIB, bukan mengubah bulan historis transaksi asal. Tidak ada ledger bank, penjadwalan refund atau kas otomatis.
- Jika koreksi menurunkan DP di bawah syarat, tahap lanjut produksi tertahan. Admin dapat membatalkan pesanan aktif hanya jika saldo pembayaran neto sudah nol. Pesanan selesai perlu dibuka kembali oleh admin ke Siap dikirim dengan alasan sebelum dikoreksi, lalu diselesaikan lagi saat lunas. Ini mengubah tanggal selesai terkini (riwayat lama tetap tercatat); dashboard selesai historis adalah kondisi terkini, bukan penutupan buku yang dibekukan. Pembatalan setelah proses produksi dapat menimbulkan biaya yang sudah terjadi; biaya tersebut belum masuk dashboard laba nonbatal, rekonsiliasi di pembukuan terpisah. Jangan gunakan dashboard ini sebagai laba bersih.
- Keuangan dapat mengoreksi ongkir dengan alasan apabila total baru tidak kurang dari saldo neto. Biaya cetak frozen, margin dan HPP snapshot tidak diedit retroaktif. Jika spesifikasi/kuantitas berubah, buat penawaran baru; tidak ada credit note parsial atas harga cetak.
- Konfirmasi ongkir dan lunas sebelum Selesai. Jatuh tempo pelunasan bisa diisi ketika membuat pesanan, atau diperbarui keuangan dengan alasan. Ini bukan jatuh tempo DP terpisah.

## 4. Invoice dan bukti PDF

Di panel yang sama, unduh invoice PLI berdasarkan ID pesanan; jika ongkir belum diketahui, judul **Tagihan sementara**. Jika dibatalkan, invoice aktif tidak diterbitkan. Bukti penerimaan PLR dan bukti koreksi/refund PLA memakai ID asli. Bukti penerimaan mencantumkan nilai yang sudah dibalik dan yang masih berlaku saat dicetak ulang. Semua PDF memakai logo dan hanya harga jual, tanpa HPP/margin. Bukti ini bukan faktur pajak, transfer bank, tanda tangan digital, atau realisasi dana yang diverifikasi aplikasi. Invoice dicetak ulang dari saldo saat ini, tidak ada arsip versi dokumen immutable; simpan PDF yang dikirim ke pelanggan bila diperlukan. Font Latin; karakter lain mungkin diganti. Pengiriman dilakukan manual oleh staf.

## 5. Stok

Operasional → Stok. Tambah nama, kategori, satuan (rim, lembar, gram, botol, dsb), ambang minimum. Catat saldo awal sebagai mutasi masuk, kemudian mutasi masuk/keluar dengan alasan serta opsional nomor pesanan. Tidak bisa keluar melampaui saldo, mengubah satuan setelah mutasi, atau mengarsipkan stok yang masih ada. Mutasi relatif terhadap satuan yang sama (maksimal 3 desimal); koreksi fisik dilakukan sebagai mutasi berlawanan dengan alasan, **bukan** menghapus transaksi. Stok fisik tidak diukur dari halaman PDF otomatis dan tidak mengubah HPP. Belum ada pembelian pemasok, konversi satuan, reserved stock, FIFO/valuasi persediaan, atau costing aktual.

## 6. Marketing, pengingat, dashboard dan laporan

- Operasional → Marketing: admin dan PIN menetapkan target omzet cetak per bulan untuk email yang terdaftar. Marketing melihat performa pribadi; omzet terkait pembuat penawaran dan pesanan nonbatal yang dibuat pada bulan tersebut. Penawaran dihitung saat dibuat, tidak mengandung HPP. Target 0/kosong belum ditetapkan. Tidak termasuk kas masuk, komisi atau laba.
- Operasional → Pengingat: daftar pesanan melewati tanggal target, tagihan yang sudah jatuh tempo dengan sisa/ongkir belum final, dan saldo stok menyentuh batas (sesuai peran). Angka maksimal 200 item per kategori; refresh halaman untuk data terbaru. Notifikasi **dalam aplikasi saja**, tidak ada email/WhatsApp/push otomatis atau scheduler.
- Operasional → Dashboard: HPP snapshot dan estimasi laba kotor cetak tetap tertutup PIN; penerimaan, refund, koreksi dan neto ledger dipisahkan. Pembatalan dikeluarkan dari omzet cetak pesanan, namun pembayaran/refund tetap ada di ledger. Biaya bahan nyata, jasa lain, ongkir, pajak, biaya retur/overhead bukan laba cetak yang dihitung.
- Operasional → Laporan: admin + PIN, pilih bulan, siapkan dan unduh `.xlsx` dengan lembar Ringkasan, Pesanan, Ledger, Stok, Marketing. Data stok dan saldo adalah saat ekspor, bukan akhir bulan historis. Marketing diekspor sebagai bacaan terpisah; bukan laporan tutup buku audit. Batas 10.000 baris per bagian. Teks user dibuat sebagai teks, bukan formula Excel.
- Backup logis: admin + PIN, checklist penyimpanan privat, siapkan JSON konsisten dari tabel app (maks. 100.000 baris / 50 MB). Backup menyertakan data pelanggan, tarif, HPP dan audit, bukan Secrets, PIN hash atau file PDF upload. **Jangan unggah ke GitHub.** Backup JSON bukan dump PostgreSQL lengkap, tidak ada restore otomatis di aplikasi; gunakan snapshot/pg_dump provider serta uji restore DBA untuk disaster recovery. Nama file backup/Excel ditambahkan ke `.gitignore`.

## 7. QA dan merge

- Uji role marketing-only, produksi-only, finance-only serta admin, termasuk logout dan PIN expiry. Pastikan finance tidak bisa HPP dan produksi tidak menerima nominal harga dari menu pesanan. Uji konfigurasi role ganda dan penghapusan hak staf.
- Uji pesanan mulai sebelum/ sesudah DP, koreksi, refund parsial/penuh, batas nominal, pencatatan ulang yang benar, pembatalan, buka kembali pesanan selesai dan pelunasan. Periksa saldo neto dan invoice/receipt. Jangan lakukan uji refund dengan uang nyata.
- Uji stok awal, mutasi keluar/masuk, stok negatif ditolak, alert minimum. Uji target, laporan Excel dan backup privat di database staging. Periksa unduhan PDF pada desktop/HP. Uji 360/390px sebelum rilis; CSS mobile diperbarui tetapi belum diuji di ponsel fisik.
- Database asli tidak diakses oleh pembuat patch. 28 pengujian regresi, transaksi dan UI lulus. Tes dilakukan pada PostgreSQL 16.2 lokal UTF-8, Streamlit 1.69.0, PyMuPDF, openpyxl; OAuth claim dimock. Untuk tes ulang: `python -m unittest discover -s tests -v`. Set `LITNUS_V3_TEST_DB` hanya ke DB kosong terisolasi untuk tes DB. Jangan pernah menunjuk DB operasional; tes menulis data sintetis dan mengubah konfigurasi tarif uji.
- Setelah lulus staging, backup produksi, persiapkan Secrets, merge branch dan verifikasi log. V4 harus menjadi satu-satunya versi yang mengubah database produksi. Jika membutuhkan rollback setelah entri koreksi, jangan kembali ke V3 tanpa rekonsiliasi. Tidak ada perubahan langsung pada GitHub/Streamlit pengguna dari paket ini.
