# Publikasi Andalan Kita di PythonAnywhere

Andalan Kita memakai database SQLite (file `trustme.db`), jadi butuh hosting dengan **penyimpanan permanen**.
PythonAnywhere (paket gratis) memenuhi itu. Alamat situs nanti: `https://<username>.pythonanywhere.com`.

## Pemasangan pertama (sekali saja, ±10 menit)

1. **Buat akun** di <https://www.pythonanywhere.com/registration/register/beginner/>.
   Username Anda menjadi alamat situs.
2. **Buat web app** — buka tab **Web** → **Add a new web app** → *Next* →
   pilih **Manual configuration** (bukan "Flask") → pilih **Python 3.10** → *Next*.
3. **Jalankan skrip pemasangan** — buka tab **Consoles** → **Bash**, lalu tempel:

   ```bash
   bash <(curl -fsSL https://raw.githubusercontent.com/tathitsa/trustme/main/deploy/pythonanywhere.sh)
   ```

   Skrip mengambil kode dari GitHub, memasang dependensi, membuat database & file WSGI,
   lalu meminta Anda **membuat akun admin** (nama, email, kata sandi).
   > Jika di langkah 2 Anda memilih Python selain 3.10, jalankan dengan
   > `TRUSTME_PYTHON=python3.11 bash <(curl ...)` (sesuaikan versinya).
4. **Lengkapi tab Web** (ganti `<username>` dengan username Anda):

   | Bagian | Isi |
   |---|---|
   | *Virtualenv* | `/home/<username>/trustme/.venv` |
   | *Static files* → URL `/static/` | Directory `/home/<username>/trustme/static` |
   | *Security* → **Force HTTPS** | Enabled (klik tombol gesernya sampai tertulis *Enabled*) |

   Klik tombol hijau **Reload**.
5. Buka `https://<username>.pythonanywhere.com`, masuk dengan akun admin tadi.

## Memperbarui situs setelah ada perubahan kode

Setelah perubahan di-push ke GitHub, buka **Consoles → Bash** dan jalankan:

```bash
bash ~/trustme/deploy/pythonanywhere.sh
```

Database tidak disentuh; tabel/kolom baru ditambahkan otomatis.

## Hal penting

- **Paket gratis harus diperpanjang setiap bulan**: login ke PythonAnywhere dan klik
  **"Run until 1 month from today"** di tab Web sebelum masa aktifnya habis, atau situs dinonaktifkan
  (PythonAnywhere mengirim email pengingat seminggu sebelumnya).
- **Cadangan data**: unduh `/home/<username>/trustme/trustme.db` secara berkala lewat tab **Files**.
  Jangan hapus file `.secret_key` di folder yang sama (kalau terhapus, semua pengguna harus login ulang).
- **Data pribadi**: situs menyimpan NIK, tanggal lahir, dan alamat pekerja. Pastikan *Force HTTPS* aktif,
  batasi siapa yang punya akun admin, dan perhatikan kewajiban pelindungan data pribadi (UU PDP).
- **Data contoh** (`seed.py`) **jangan** dijalankan di server produksi — akun contohnya memakai kata sandi `demo123`.
- Kalau situs menampilkan error, lihat **Error log** di tab Web.
