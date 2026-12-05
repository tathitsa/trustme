"""Isi database dengan akun & data contoh. Jalankan: .venv/bin/python seed.py

Semua akun contoh memakai kata sandi: demo123
"""
from werkzeug.security import generate_password_hash

import app as A

PASSWORD = "demo123"

EMPLOYERS = [
    ("Ibu Sari Wulandari", "sari@demo.id", "081200000001", "Bandung"),
    ("Bapak Hendra", "hendra@demo.id", "081200000002", "Jakarta"),
]
WORKERS = [
    ("Budi Santoso", "budi@demo.id", "081300000001", "Bandung", "Tukang Ledeng", "pipa bocor, pasang wastafel, toren air", 8, 175000, "per hari"),
    ("Siti Aminah", "siti@demo.id", "081300000002", "Bandung", "Asisten Rumah Tangga", "memasak, bersih-bersih, setrika", 5, 2500000, "per bulan"),
    ("Agus Pranoto", "agus@demo.id", "081300000003", "Jakarta", "Tukang Bangunan", "pasang keramik, plester, renovasi dapur", 12, 200000, "per hari"),
    ("Dewi Lestari", "dewi@demo.id", "081300000004", "Jakarta", "Baby Sitter", "merawat balita, P3K dasar", 3, 3000000, "per bulan"),
    ("Joko Susilo", "joko@demo.id", "081300000005", "Bandung", "Tukang Listrik", "instalasi listrik rumah, MCB, stop kontak", 6, 180000, "per hari"),
]
JOBS = [
    (0, "Perbaikan pipa bocor kamar mandi", "Tukang Ledeng", "Bandung", "Kec. Coblong", 250000, "per proyek",
     "Pipa di bawah wastafel kamar mandi bocor dan perlu diganti. Perkiraan 1 hari kerja."),
    (0, "ART pulang-pergi, Senin–Jumat", "Asisten Rumah Tangga", "Bandung", "Dago", 2500000, "per bulan",
     "Membersihkan rumah, mencuci, dan menyetrika. Jam kerja 08.00–16.00. Dapat makan siang."),
    (1, "Renovasi dapur 3x4 m", "Tukang Bangunan", "Jakarta", "Jakarta Selatan", 200000, "per hari",
     "Bongkar keramik lama, pasang keramik baru, dan buat meja dapur cor. Estimasi 2 minggu."),
]


def main():
    A.init_db()
    with A.app.app_context():
        if not A.query("SELECT 1 FROM users WHERE email = ?", ("admin@demo.id",), one=True):
            A.execute(
                "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
                ("Admin TrustMe", "admin@demo.id", "-", "-", "admin",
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


if __name__ == "__main__":
    main()
