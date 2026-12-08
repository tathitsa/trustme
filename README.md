# Andalan Kita

*Pekerja terpercaya, kerja terlindungi.*

> Sebelumnya bernama **TrustMe**. Nama teknis lama sengaja dipertahankan agar instalasi yang sudah berjalan
> tidak terputus: file database `trustme.db`, variabel lingkungan `TRUSTME_*`, folder/repo `trustme`.

Aplikasi web yang mempertemukan **pemberi kerja** (majikan) dengan **pencari kerja** informal
(asisten rumah tangga, tukang bangunan, tukang ledeng, tukang listrik, sopir, dll).

## Fitur

- **Daftar & login** untuk dua peran: *Pemberi Kerja* dan *Pencari Kerja*. Semua halaman
  aplikasi hanya bisa diakses setelah login.
- **Pemberi Kerja**: pasang/ubah/tutup lowongan, lihat & cari daftar pekerja, tinjau pelamar,
  terima atau tolak lamaran.
- **Pekerja**: lengkapi profil (bidang, keahlian, pengalaman, tarif, status tersedia), cari
  lowongan (kata kunci, bidang, kota), lihat rekomendasi lowongan sesuai bidang, melamar dan
  membatalkan lamaran.
- **Administrator**: laporan ringkasan (jumlah pengguna, lowongan, lamaran, tingkat penerimaan,
  tren 6 bulan, penawaran vs permintaan per bidang, kota teratas), cetak/PDF, ekspor CSV;
  kelola pengguna (tambah, ubah, nonaktifkan, atur ulang kata sandi, hapus) termasuk resume
  pekerja; kelola lowongan (ubah, buka/tutup, hapus) dan lamaran (ubah status, hapus).
- **Laporan BPJS Ketenagakerjaan (BPU)**: jumlah tenaga kerja informal yang bekerja pada periode
  tertentu (lamaran diterima + tanggal mulai/selesai kerja), rekap per jenis pekerjaan, kota, dan
  jenis kelamin, hari kerja, serta kelengkapan data. Ekspor **Excel** (lembar Rekap, Siap Diajukan,
  Semua Pekerja) untuk diserahkan ke BPJS Ketenagakerjaan agar pekerja didaftarkan sebagai peserta
  **Bukan Penerima Upah**, lalu tandai pekerja sebagai "Sudah diajukan".
  - Pekerja mengisi NIK, tanggal lahir, jenis kelamin, alamat KTP, dan **memberi persetujuan**
    berbagi data di profilnya; hanya pekerja yang setuju yang masuk lembar *Siap Diajukan*.
    Data ini tidak terlihat oleh pemberi kerja.
  - Pemberi kerja mengisi tanggal mulai saat menerima pelamar dan tanggal selesai saat pekerjaan berakhir.
- **Iuran BPJS (BPU) per bulan**: iuran dibayar setiap bulan oleh **majikan**, **pekerja sendiri**, atau
  **orang lain** (dicatat admin). Bulan yang belum dibayar = BPJS **tidak aktif**. Besaran dihitung otomatis
  dari penghasilan yang dilaporkan pekerja: JKK 1% + JKM Rp6.800 (+ JHT 2% bila dipilih), minimum penghasilan
  Rp1.000.000 — nilai ini bisa diubah admin di *Iuran BPJS → Pengaturan tarif* bila ketentuan BPJS berubah.
  Bisa membayar beberapa bulan sekaligus. Dasbor pekerja & majikan menampilkan peringatan saat BPJS tidak
  aktif; admin melihat rekap per bulan (aktif/tidak aktif, total iuran, pembayar) dan ekspor Excel.
  Andalan Kita **hanya mencatat** pembayaran yang dilakukan lewat kanal resmi BPJS (JMO, bank, mitra) beserta
  nomor referensinya — aplikasi tidak menerima atau menyalurkan uang.
- **Jenis pekerjaan dikelola admin** (menu *Jenis Pekerjaan*): tambah, ganti nama (otomatis memperbarui
  pekerja & lowongan yang memakainya), atur urutan, sembunyikan dari pilihan, dan hapus bila belum dipakai.
- **Kota = daftar 514 kabupaten/kota se-Indonesia** (38 provinsi, Kepmendagri 2025; lihat `data/SUMBER.md`).
  Isian kota memakai pilihan otomatis saat mengetik dan divalidasi di server. Data lama seperti "Bandung"
  otomatis dibakukan menjadi "Kota Bandung" bila bisa ditebak; sisanya bisa dicari admin lewat filter
  *Pengguna → Kota belum sesuai daftar*.
- **Privasi kontak**: nomor HP & email kedua pihak baru terlihat setelah lamaran **diterima**.
- Kata sandi di-hash (Werkzeug), proteksi CSRF pada semua formulir, data di SQLite.

## Menjalankan

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Buka http://127.0.0.1:5050. Database `trustme.db` dibuat otomatis.
Port bisa diganti lewat variabel `PORT`, lokasi database lewat `TRUSTME_DB`.

## Tes

```bash
.venv/bin/python tests/test_app.py
```

Memakai database sementara (data contoh), database asli tidak disentuh.

## Publikasi

Panduan memasang di PythonAnywhere (gratis, penyimpanan permanen untuk SQLite): lihat [DEPLOY.md](DEPLOY.md).

## Membuat akun admin

Akun admin tidak bisa dibuat lewat halaman daftar. Buat lewat terminal:

```bash
.venv/bin/flask --app app create-admin
```

Admin yang sudah login juga bisa membuat admin lain dari menu **Pengguna → Tambah pengguna**.

## Data contoh (opsional)

```bash
.venv/bin/python seed.py
```

Membuat akun contoh dengan kata sandi `demo123`:
admin `admin@demo.id`; pemberi kerja `sari@demo.id`, `hendra@demo.id`; pencari kerja `budi@demo.id`, `siti@demo.id`,
`agus@demo.id`, `dewi@demo.id`, `joko@demo.id`. Pekerja contoh juga diberi data BPJS
(NIK fiktif berawalan `9999`) dan riwayat kerja agar laporan BPJS langsung berisi.
