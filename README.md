# TrustMe

Aplikasi web yang mempertemukan **pencari tukang** (pemberi kerja) dengan **pekerja informal**
(asisten rumah tangga, tukang bangunan, tukang ledeng, tukang listrik, sopir, dll).

## Fitur

- **Daftar & login** untuk dua peran: *Pencari Tukang* dan *Pekerja / Tukang*. Semua halaman
  aplikasi hanya bisa diakses setelah login.
- **Pencari Tukang**: pasang/ubah/tutup lowongan, lihat & cari daftar tukang, tinjau pelamar,
  terima atau tolak lamaran.
- **Pekerja**: lengkapi profil (bidang, keahlian, pengalaman, tarif, status tersedia), cari
  lowongan (kata kunci, bidang, kota), lihat rekomendasi lowongan sesuai bidang, melamar dan
  membatalkan lamaran.
- **Administrator**: laporan ringkasan (jumlah pengguna, lowongan, lamaran, tingkat penerimaan,
  tren 6 bulan, penawaran vs permintaan per bidang, kota teratas), cetak/PDF, ekspor CSV;
  kelola pengguna (tambah, ubah, nonaktifkan, atur ulang kata sandi, hapus) termasuk resume
  pekerja; kelola lowongan (ubah, buka/tutup, hapus) dan lamaran (ubah status, hapus).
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
admin `admin@demo.id`; pencari tukang `sari@demo.id`, `hendra@demo.id`; pekerja `budi@demo.id`, `siti@demo.id`,
`agus@demo.id`, `dewi@demo.id`, `joko@demo.id`.
