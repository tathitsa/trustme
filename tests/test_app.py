"""Tes alur utama Andalan Kita.

Jalankan dari folder proyek:  .venv/bin/python tests/test_app.py
Memakai database sementara; database asli (trustme.db) tidak disentuh.
"""
import io
import os
import re
import sqlite3
import sys
import tempfile
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp()
os.environ["TRUSTME_DB"] = os.path.join(TMP, "test.db")

import app as A  # noqa: E402
import seed  # noqa: E402

seed.main()
seed.seed_bpjs()
T = date.today()
con = sqlite3.connect(os.environ["TRUSTME_DB"])
con.row_factory = sqlite3.Row
uid = lambda email: con.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0]  # noqa: E731


def tok(c, url="/profile"):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(url).get_data(as_text=True)).group(1)


def login(email, pw="demo123"):
    c = A.app.test_client()
    r = c.post("/login", data=dict(csrf_token=tok(c, "/login"), email=email, password=pw))
    assert r.status_code == 302, (email, r.status_code)
    return c


def html(c, url):
    r = c.get(url)
    assert r.status_code == 200, (url, r.status_code)
    return r.get_data(as_text=True)


def check(name, cond):
    assert cond, name
    print("  ✓", name)


anon = A.app.test_client()
print("Istilah & halaman publik")
reg = html(anon, "/register")
check("pilihan peran jelas bedanya", "Butuh Pekerja" in reg and "Cari Pekerjaan" in reg and "Mencari" not in reg)
home = html(anon, "/")
check("halaman depan: Saya Butuh Pekerja", "Saya Butuh Pekerja" in home and "Pemberi Kerja atau Pencari Kerja" in home)
for c_url in ("/", "/register", "/login"):
    page = html(anon, c_url)
    check(f"tanpa istilah lama di {c_url}", "Pencari Tukang" not in page and "Pekerja / Tukang" not in page and "TrustMe" not in page)
check("halaman wajib login", anon.get("/dashboard").status_code == 302 and anon.get("/admin").status_code == 302)

print("Pendaftaran & validasi")
base = dict(name="Rina", phone="0812", password="rahasia", password2="rahasia")
r = anon.post("/register", data=dict(base, csrf_token=tok(anon, "/register"), email="rina@x.id", role="worker",
                                     category="Sopir", city="Bandung"))
check("kota harus dari daftar (dengan saran)", r.status_code == 400 and "Kota Bandung" in r.get_data(as_text=True))
r = anon.post("/register", data=dict(base, csrf_token=tok(anon, "/register"), email="rina@x.id", role="admin", city="Kota Medan"))
check("tidak bisa daftar sebagai admin", r.status_code == 400 and "Pemberi Kerja atau Pencari Kerja" in r.get_data(as_text=True))
r = anon.post("/register", data=dict(base, csrf_token=tok(anon, "/register"), email="rina@x.id", role="worker",
                                     category="Sopir", city="kota medan"))
check("daftar pencari kerja berhasil, kota dibakukan",
      r.status_code == 302 and con.execute("SELECT city FROM users WHERE email='rina@x.id'").fetchone()[0] == "Kota Medan")

print("Pemberi kerja & pencari kerja")
sari, budi, ad = login("sari@demo.id"), login("budi@demo.id"), login("admin@demo.id")
dash = html(sari, "/dashboard")
check("menu pemberi kerja: Cari Pekerja", "Cari Pekerja" in dash and "Pemberi Kerja" in dash and "Cari Tukang" not in dash)
check("halaman cari pekerja", "Cari pekerja" in html(sari, "/workers") and "Pencari Kerja" in html(budi, "/dashboard"))
check("pembatasan peran", budi.get("/jobs/new").status_code == 403 and sari.get("/my-applications").status_code == 403
      and sari.get("/admin").status_code == 403)
r = sari.post("/jobs/new", data=dict(csrf_token=tok(sari), title="Masak & bersih rumah", category="Asisten Rumah Tangga",
                                     city="Kota Bandung", budget="100.000", budget_unit="per hari", description="Harian"))
jid = int(r.location.rsplit("/", 1)[1])
budi.post(f"/jobs/{jid}/apply", data=dict(csrf_token=tok(budi), message="Siap"))
aid = con.execute("SELECT id FROM applications WHERE job_id = ?", (jid,)).fetchone()[0]
check("kontak tersembunyi sebelum diterima", "081300000001" not in html(sari, f"/jobs/{jid}"))
sari.post(f"/applications/{aid}/accept", data=dict(csrf_token=tok(sari), work_start=(T - timedelta(days=2)).isoformat()))
row = con.execute("SELECT status, work_start FROM applications WHERE id = ?", (aid,)).fetchone()
check("terima pelamar + tanggal mulai", tuple(row) == ("accepted", (T - timedelta(days=2)).isoformat()))
check("kontak terbuka setelah diterima", "081300000001" in html(sari, f"/jobs/{jid}") and "081200000001" in html(budi, "/my-applications"))

print("Laporan BPJS & iuran")
with A.app.test_request_context():
    workers, s = A.bpjs_report(T - timedelta(days=60), T)
check("jumlah tenaga kerja dalam periode", s["workers"] == 5 and s["ready"] == 3 and s["incomplete"] == 1)
check("halaman laporan BPJS", "Laporan tenaga kerja untuk BPJS" in html(ad, "/admin/bpjs"))
from openpyxl import load_workbook  # noqa: E402
wb = load_workbook(io.BytesIO(ad.get(f"/admin/bpjs/export.xlsx?from={T - timedelta(days=60)}&to={T}").data))
check("Excel BPJS punya 3 lembar", wb.sheetnames == ["Rekap", "Siap Diajukan", "Semua Pekerja"])
joko = uid("joko@demo.id")
r = sari.post(f"/iuran/bayar/{joko}", data=dict(csrf_token=tok(sari), start=A.ym(T), count="2", method="Aplikasi JMO",
                                                 reference="REF-1", paid_on=T.isoformat()))
with A.app.app_context():
    st = A.iuran_status(A.worker_with_profile(joko))
check("majikan bayar iuran → BPJS aktif", r.status_code == 302 and st["code"] == "active")
check("rekap iuran admin", "Joko Susilo" in html(ad, "/admin/iuran"))

print("Admin")
for url in ("/admin", "/admin/users", "/admin/users?role=worker", "/admin/jobs", "/admin/applications", "/admin/kategori",
            "/admin/iuran/pengaturan", f"/admin/users/{uid('dewi@demo.id')}"):
    html(ad, url)
check("semua halaman admin terbuka", True)
users = html(ad, "/admin/users")
check("tab pengguna memakai istilah baru", "Pemberi Kerja" in users and "Pencari Kerja" in users and "Pencari Tukang" not in users)
ad.post("/admin/kategori", data=dict(csrf_token=tok(ad), name="Satpam"))
check("tambah jenis pekerjaan", "Satpam" in html(anon, "/register"))
print("\nSEMUA TES LULUS")
