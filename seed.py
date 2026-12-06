"""Isi database dengan akun & data contoh. Jalankan: .venv/bin/python seed.py

Semua akun contoh memakai kata sandi: demo123
"""
from werkzeug.security import generate_password_hash

import app as A

PASSWORD = "demo123"

EMPLOYERS = [
    ("Ibu Sari Wulandari", "sari@demo.id", "081200000001", "Kota Bandung"),
    ("Bapak Hendra", "hendra@demo.id", "081200000002", "Kota Administrasi Jakarta Selatan"),
]
WORKERS = [
    ("Budi Santoso", "budi@demo.id", "081300000001", "Kota Bandung", "Tukang Ledeng", "pipa bocor, pasang wastafel, toren air", 8, 175000, "per hari"),
    ("Siti Aminah", "siti@demo.id", "081300000002", "Kota Bandung", "Asisten Rumah Tangga", "memasak, bersih-bersih, setrika", 5, 2500000, "per bulan"),
    ("Agus Pranoto", "agus@demo.id", "081300000003", "Kota Administrasi Jakarta Selatan", "Tukang Bangunan", "pasang keramik, plester, renovasi dapur", 12, 200000, "per hari"),
    ("Dewi Lestari", "dewi@demo.id", "081300000004", "Kota Administrasi Jakarta Selatan", "Baby Sitter", "merawat balita, P3K dasar", 3, 3000000, "per bulan"),
    ("Joko Susilo", "joko@demo.id", "081300000005", "Kota Bandung", "Tukang Listrik", "instalasi listrik rumah, MCB, stop kontak", 6, 180000, "per hari"),
]
JOBS = [
    (0, "Perbaikan pipa bocor kamar mandi", "Tukang Ledeng", "Kota Bandung", "Kec. Coblong", 250000, "per proyek",
     "Pipa di bawah wastafel kamar mandi bocor dan perlu diganti. Perkiraan 1 hari kerja."),
    (0, "ART pulang-pergi, Senin–Jumat", "Asisten Rumah Tangga", "Kota Bandung", "Dago", 2500000, "per bulan",
     "Membersihkan rumah, mencuci, dan menyetrika. Jam kerja 08.00–16.00. Dapat makan siang."),
    (1, "Renovasi dapur 3x4 m", "Tukang Bangunan", "Kota Administrasi Jakarta Selatan", "Jakarta Selatan", 200000, "per hari",
     "Bongkar keramik lama, pasang keramik baru, dan buat meja dapur cor. Estimasi 2 minggu."),
]


def main():
    A.init_db()
    with A.app.app_context():
        if not A.query("SELECT 1 FROM users WHERE email = ?", ("admin@demo.id",), one=True):
            A.execute(
                "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
                ("Admin Andalan Kita", "admin@demo.id", "-", "-", "admin",
                 generate_password_hash(PASSWORD, method="pbkdf2:sha256")))
            print(f"Akun admin contoh dibuat: admin@demo.id / {PASSWORD}")
        if A.query("SELECT 1 FROM users WHERE email = ?", ("sari@demo.id",), one=True):
            print("Data contoh sudah ada.")
            return
        pw = generate_password_hash(PASSWORD, method="pbkdf2:sha256")
        employer_ids = []
        for name, email, phone, city in EMPLOYERS:
            employer_ids.append(A.execute(
                "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
                (name, email, phone, city, "employer", pw)))
        for name, email, phone, city, cat, skills, exp, rate, unit in WORKERS:
            uid = A.execute(
                "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
                (name, email, phone, city, "worker", pw))
            A.execute(
                """INSERT INTO worker_profiles (user_id, category, skills, experience_years, rate, rate_unit, bio)
                   VALUES (?,?,?,?,?,?,?)""",
                (uid, cat, skills, exp, rate, unit, f"Berpengalaman {exp} tahun sebagai {cat.lower()}."))
        for idx, title, cat, city, addr, budget, unit, desc in JOBS:
            A.execute(
                """INSERT INTO jobs (employer_id, title, category, city, address, budget, budget_unit, description)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (employer_ids[idx], title, cat, city, addr, budget, unit, desc))
    print(f"Data contoh dibuat. Kata sandi semua akun: {PASSWORD}")


# Data BPJS & riwayat kerja contoh. NIK fiktif (awalan 9999) — bukan NIK sungguhan.
BPJS_DEMO = {
    # email: (nik, tgl lahir, JK, alamat, status, kpj, setuju?)
    "budi@demo.id": ("9999010101850001", "1985-03-12", "L", "Jl. Cisitu Lama No. 5, Coblong, Bandung", "belum", "", True),
    "siti@demo.id": ("9999010101900002", "1990-07-21", "P", "Jl. Dago Barat No. 18, Coblong, Bandung", "belum", "", True),
    "agus@demo.id": ("9999010101800003", "1980-11-02", "L", "Jl. Tebet Raya No. 7, Jakarta Selatan", "belum", "", True),
    "dewi@demo.id": ("9999010101950004", "1995-01-30", "P", "", "belum", "", False),
    "joko@demo.id": ("9999010101880005", "1988-05-17", "L", "Jl. Sekeloa No. 3, Bandung", "terdaftar", "26012345678", True),
}
# (email pekerja, judul lowongan, mulai, selesai) — tanggal relatif terhadap hari ini
WORK_DEMO = [
    ("budi@demo.id", "Perbaikan pipa bocor kamar mandi", -20, -19),
    ("siti@demo.id", "ART pulang-pergi, Senin–Jumat", -40, None),
    ("agus@demo.id", "Renovasi dapur 3x4 m", -10, None),
    ("dewi@demo.id", "ART pulang-pergi, Senin–Jumat", -15, -5),
    ("joko@demo.id", "Perbaikan pipa bocor kamar mandi", -30, -28),
]


def seed_bpjs():
    from datetime import date, timedelta
    today = date.today()
    with A.app.app_context():
        for email, (nik, birth, gender, address, status, kpj, consent) in BPJS_DEMO.items():
            u = A.query("SELECT id FROM users WHERE email = ?", (email,), one=True)
            if u is None or A.query("SELECT nik FROM worker_profiles WHERE user_id = ?", (u["id"],), one=True)["nik"]:
                continue
            A.execute("""UPDATE worker_profiles SET nik=?, birth_date=?, gender=?, address=?, bpjs_status=?,
                         bpjs_kpj=?, bpjs_consent_at=? WHERE user_id=?""",
                      (nik, birth, gender, address, status, kpj, today.isoformat() if consent else "", u["id"]))
        added = 0
        for email, title, start, end in WORK_DEMO:
            u = A.query("SELECT id FROM users WHERE email = ?", (email,), one=True)
            j = A.query("SELECT id FROM jobs WHERE title = ?", (title,), one=True)
            if not u or not j or A.query("SELECT 1 FROM applications WHERE job_id=? AND worker_id=?",
                                         (j["id"], u["id"]), one=True):
                continue
            A.execute("""INSERT INTO applications (job_id, worker_id, message, status, work_start, work_end)
                         VALUES (?,?,?,?,?,?)""",
                      (j["id"], u["id"], "Lamaran contoh", "accepted",
                       (today + timedelta(days=start)).isoformat(),
                       (today + timedelta(days=end)).isoformat() if end is not None else ""))
            added += 1
        if added:
            print(f"{added} riwayat kerja contoh ditambahkan (untuk laporan BPJS).")
        # Iuran contoh: Joko (sudah terdaftar) dibayari Ibu Sari untuk bulan lalu saja,
        # sehingga bulan ini statusnya "tidak aktif" sampai iuran dibayar.
        joko = A.query("SELECT id FROM users WHERE email = 'joko@demo.id'", one=True)
        sari = A.query("SELECT id, name FROM users WHERE email = 'sari@demo.id'", one=True)
        if joko and sari and not A.query("SELECT 1 FROM contributions WHERE worker_id = ?", (joko["id"],), one=True):
            calc = A.hitung_iuran(1000000, False)
            last_month = A.ym_add(A.ym(today), -1)
            A.execute(
                """INSERT INTO contributions (worker_id, period, income, jkk, jkm, jht, amount, payer_type, payer_id,
                                             payer_name, method, reference, paid_on, recorded_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (joko["id"], last_month, calc["income"], calc["jkk"], calc["jkm"], calc["jht"], calc["total"],
                 "employer", sari["id"], sari["name"], "Aplikasi JMO", "CONTOH-001",
                 (today.replace(day=1) - timedelta(days=20)).isoformat(), sari["id"]))
            print("1 iuran contoh ditambahkan.")


if __name__ == "__main__":
    main()
    seed_bpjs()
