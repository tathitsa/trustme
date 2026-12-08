"""Andalan Kita — mempertemukan pemberi kerja dengan pencari kerja informal (ART, tukang, sopir, dll)."""
import csv
import io
import json
import os
import secrets
import sqlite3
from datetime import date, timedelta
from functools import wraps

import click
from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.environ.get("TRUSTME_DB", os.path.join(BASE_DIR, "trustme.db"))

app = Flask(__name__)


def load_secret_key():
    """Kunci sesi disimpan di file agar login tetap berlaku setelah server di-restart."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(BASE_DIR, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as fh:
            fh.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    with open(path) as fh:
        return fh.read().strip()


app.config["SECRET_KEY"] = load_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Di server produksi (HTTPS) cookie login hanya dikirim lewat koneksi aman.
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("TRUSTME_SECURE_COOKIES") == "1"

# Jenis pekerjaan awal; setelah itu dikelola admin di menu "Jenis Pekerjaan" (tabel job_categories).
DEFAULT_CATEGORIES = [
    "Asisten Rumah Tangga",
    "Tukang Bangunan",
    "Tukang Ledeng",
    "Tukang Listrik",
    "Tukang Cat",
    "Tukang Kayu",
    "Tukang Las",
    "Tukang Kebun",
    "Baby Sitter",
    "Perawat Lansia",
    "Sopir",
    "Lainnya",
]

# Daftar 514 kabupaten/kota (38 provinsi) sesuai Kepmendagri No 300.2.2-2138 Tahun 2025.
# Sumber: github.com/cahyadsn/wilayah (lisensi MIT).
with open(os.path.join(BASE_DIR, "data", "kabupaten_kota.json"), encoding="utf-8") as _fh:
    KOTA = json.load(_fh)
KOTA_BY_LOWER = {k["nama"].lower(): k["nama"] for k in KOTA}
KOTA_PROVINSI = {k["nama"]: k["provinsi"] for k in KOTA}

RATE_UNITS = ["per hari", "per jam", "per bulan", "per proyek"]
ROLE_LABELS = {"employer": "Pemberi Kerja", "worker": "Pencari Kerja", "admin": "Administrator"}
PUBLIC_ROLES = ("employer", "worker")  # peran yang boleh dipilih saat daftar mandiri
APP_STATUS_LABELS = {"pending": "Menunggu", "accepted": "Diterima", "rejected": "Ditolak"}
JOB_STATUS_LABELS = {"open": "Dibuka", "closed": "Ditutup"}
BPJS_STATUS_LABELS = {"belum": "Belum terdaftar", "diajukan": "Sudah diajukan", "terdaftar": "Terdaftar"}
GENDERS = {"L": "Laki-laki", "P": "Perempuan"}

# Kolom tambahan (ditambahkan lewat ALTER TABLE agar database lama ikut diperbarui).
EXTRA_COLUMNS = [
    ("worker_profiles", "nik", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "birth_date", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "gender", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "address", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "bpjs_status", "TEXT NOT NULL DEFAULT 'belum'"),
    ("worker_profiles", "bpjs_kpj", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "bpjs_consent_at", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "bpjs_submitted_at", "TEXT NOT NULL DEFAULT ''"),
    ("worker_profiles", "bpjs_income", "INTEGER NOT NULL DEFAULT 1000000"),
    ("worker_profiles", "bpjs_jht", "INTEGER NOT NULL DEFAULT 0"),
    ("applications", "work_start", "TEXT NOT NULL DEFAULT ''"),
    ("applications", "work_end", "TEXT NOT NULL DEFAULT ''"),
]

USERS_DDL = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    city TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('employer', 'worker', 'admin')),
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SCHEMA = USERS_DDL.format(name="users") + """
CREATE TABLE IF NOT EXISTS worker_profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    skills TEXT NOT NULL DEFAULT '',
    experience_years INTEGER NOT NULL DEFAULT 0,
    rate INTEGER NOT NULL DEFAULT 0,
    rate_unit TEXT NOT NULL DEFAULT 'per hari',
    available INTEGER NOT NULL DEFAULT 1,
    bio TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    city TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    budget INTEGER NOT NULL DEFAULT 0,
    budget_unit TEXT NOT NULL DEFAULT 'per hari',
    start_date TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    worker_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (job_id, worker_id)
);
CREATE TABLE IF NOT EXISTS contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worker_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    period TEXT NOT NULL,                       -- bulan iuran, format YYYY-MM
    income INTEGER NOT NULL,                    -- penghasilan yang dilaporkan saat bayar
    jkk INTEGER NOT NULL,
    jkm INTEGER NOT NULL,
    jht INTEGER NOT NULL DEFAULT 0,
    amount INTEGER NOT NULL,
    payer_type TEXT NOT NULL CHECK (payer_type IN ('employer', 'worker', 'other')),
    payer_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    payer_name TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT '',
    reference TEXT NOT NULL DEFAULT '',
    paid_on TEXT NOT NULL,
    recorded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (worker_id, period)
);
CREATE TABLE IF NOT EXISTS job_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    try:
        db.executescript(SCHEMA)
        migrate_users_table(db)
        migrate_extra_columns(db)
        seed_categories(db)
        normalize_cities(db)
    finally:
        db.close()


def seed_categories(db):
    """Isi tabel jenis pekerjaan dari daftar awal, plus nama yang sudah terpakai di data lama."""
    if db.execute("SELECT COUNT(*) FROM job_categories").fetchone()[0] == 0:
        db.executemany("INSERT INTO job_categories (name, sort_order) VALUES (?, ?)",
                       [(n, i * 10) for i, n in enumerate(DEFAULT_CATEGORIES, 1)])
    used = db.execute("""SELECT category FROM worker_profiles UNION SELECT category FROM jobs""").fetchall()
    for (name,) in used:
        if name:
            db.execute("""INSERT OR IGNORE INTO job_categories (name, sort_order)
                          VALUES (?, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM job_categories))""", (name,))
    db.commit()


def match_city(value):
    """Nama kab/kota baku untuk input pengguna, atau None bila tidak ada di daftar."""
    return KOTA_BY_LOWER.get(" ".join((value or "").split()).lower())


def guess_city(value):
    """Tebakan untuk data lama berisi nama pendek, mis. 'Bandung' -> 'Kota Bandung'."""
    v = " ".join((value or "").split())
    return match_city(v) or match_city("Kota " + v) or match_city("Kabupaten " + v)


def normalize_cities(db):
    """Samakan isian kota lama dengan daftar baku bila bisa ditebak dengan aman."""
    for table in ("users", "jobs"):
        for (city,) in db.execute(f"SELECT DISTINCT city FROM {table}").fetchall():
            fixed = guess_city(city)
            if fixed and fixed != city:
                db.execute(f"UPDATE {table} SET city = ? WHERE city = ?", (fixed, city))
    db.commit()


def city_suggestions(value, limit=4):
    v = " ".join((value or "").split()).lower()
    if len(v) < 3:
        return []
    return [k["nama"] for k in KOTA if v in k["nama"].lower()][:limit]


def city_error(value):
    """Pesan kesalahan bila kota tidak ada di daftar kab/kota."""
    if match_city(value):
        return None
    sug = city_suggestions(value)
    hint = f" Mungkin maksud Anda: {', '.join(sug)}." if sug else ""
    return f"Kota/kabupaten \"{value}\" tidak ada di daftar. Pilih dari daftar kabupaten/kota se-Indonesia.{hint}"


def categories(active_only=True):
    """Nama jenis pekerjaan terurut (di-cache per request)."""
    key = "_cats_active" if active_only else "_cats_all"
    if key not in g:
        sql = "SELECT name FROM job_categories" + (" WHERE active = 1" if active_only else "") + \
              " ORDER BY sort_order, name"
        setattr(g, key, [r["name"] for r in query(sql)])
    return getattr(g, key)


def valid_category(value, current=None):
    """Kategori boleh dipilih bila aktif, atau bila memang nilai yang sedang dipakai."""
    return bool(value) and (value in categories() or value == current)


def migrate_extra_columns(db):
    for table, col, ddl in EXTRA_COLUMNS:
        cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    # Lamaran yang sudah diterima sebelum ada pencatatan periode kerja:
    # anggap mulai bekerja pada tanggal mulai lowongan, atau tanggal melamar.
    db.execute(
        """UPDATE applications SET work_start = COALESCE(
               NULLIF((SELECT start_date FROM jobs WHERE jobs.id = applications.job_id), ''),
               date(created_at))
           WHERE status = 'accepted' AND work_start = ''""")
    db.commit()


def migrate_users_table(db):
    """Database versi lama: tabel users belum mengenal role 'admin' & kolom 'active'."""
    ddl = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()[0]
    if "'admin'" in ddl:
        return
    db.execute("PRAGMA foreign_keys = OFF")
    db.executescript(
        "BEGIN;"
        + USERS_DDL.format(name="users_new")
        + """INSERT INTO users_new (id, name, email, phone, city, role, password_hash, created_at)
             SELECT id, name, email, phone, city, role, password_hash, created_at FROM users;
           DROP TABLE users;
           ALTER TABLE users_new RENAME TO users;
           COMMIT;"""
    )
    db.execute("PRAGMA foreign_keys = ON")


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


# ------------------------------------------------------------ auth helpers
@app.before_request
def load_user():
    uid = session.get("user_id")
    g.user = query("SELECT * FROM users WHERE id = ?", (uid,), one=True) if uid else None
    if uid and (g.user is None or not g.user["active"]):
        g.user = None
        session.clear()


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        if not token or token != request.form.get("csrf_token"):
            abort(400, "Token formulir tidak valid. Muat ulang halaman lalu coba lagi.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


@app.context_processor
def inject_globals():
    return {
        "csrf_token": csrf_token,
        "current_user": g.get("user"),
        "ROLE_LABELS": ROLE_LABELS,
        "CATEGORIES": categories() if request else [],
        "ALL_CATEGORIES": categories(False) if request else [],
        "KOTA": KOTA,
        "RATE_UNITS": RATE_UNITS,
        "APP_STATUS_LABELS": APP_STATUS_LABELS,
        "JOB_STATUS_LABELS": JOB_STATUS_LABELS,
        "BPJS_STATUS_LABELS": BPJS_STATUS_LABELS,
        "GENDERS": GENDERS,
        "today": date.today().isoformat(),
        "PAY_METHODS": PAY_METHODS,
        "PAYER_TYPES": PAYER_TYPES,
    }


@app.template_filter("rupiah")
def rupiah(value):
    try:
        return "Rp" + f"{int(value):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "-"


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Silakan login terlebih dahulu.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def parse_date(value):
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


@app.template_filter("tgl")
def tgl(value):
    """'2026-12-05' -> '5 Des 2026'."""
    d = parse_date(value) if isinstance(value, str) else value
    return f"{d.day} {MONTH_NAMES[d.month]} {d.year}" if d else "—"


@app.template_filter("mask_nik")
def mask_nik(nik):
    return f"{nik[:4]}{'•' * 8}{nik[-4:]}" if nik and len(nik) == 16 else (nik or "—")


def bpjs_missing(p):
    """Daftar data yang masih kurang agar pekerja bisa diajukan ke BPJS."""
    missing = []
    if not p["nik"]:
        missing.append("NIK")
    if not p["birth_date"]:
        missing.append("tanggal lahir")
    if not p["address"]:
        missing.append("alamat")
    if not p["bpjs_consent_at"]:
        missing.append("persetujuan pekerja")
    return missing


def bpjs_form_data(f):
    """Validasi field identitas/BPJS dari form. Kembalikan (data, errors)."""
    nik = "".join(ch for ch in f.get("nik", "") if ch.isdigit())
    birth = f.get("birth_date", "").strip()
    data = {
        "nik": nik,
        "birth_date": birth,
        "gender": f.get("gender") if f.get("gender") in GENDERS else "",
        "address": f.get("address", "").strip()[:300],
        "bpjs_kpj": "".join(ch for ch in f.get("bpjs_kpj", "") if ch.isalnum())[:20],
        "bpjs_jht": 1 if f.get("bpjs_jht") else 0,
    }
    errors = []
    min_income = iuran_settings()["penghasilan_min"]
    data["bpjs_income"] = to_int(f.get("bpjs_income")) or min_income
    if data["bpjs_income"] < min_income:
        errors.append(f"Penghasilan yang dilaporkan ke BPJS minimal {rupiah(min_income)} per bulan.")
    if nik and len(nik) != 16:
        errors.append("NIK harus 16 digit sesuai KTP.")
    if birth:
        d = parse_date(birth)
        if d is None or d >= date.today() or d.year < 1900:
            errors.append("Tanggal lahir tidak valid.")
    if nik and query("SELECT 1 FROM worker_profiles WHERE nik = ? AND user_id != ?",
                     (nik, to_int(f.get("_uid"))), one=True):
        errors.append("NIK ini sudah dipakai pekerja lain.")
    return data, errors


def to_int(value, default=0):
    try:
        return max(0, int(str(value).replace(".", "").replace(",", "").strip() or default))
    except ValueError:
        return default


# ------------------------------------------------------------------ public
@app.route("/")
def index():
    if g.user:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("dashboard"))
    form = request.form
    if request.method == "POST":
        name = form.get("name", "").strip()
        email = form.get("email", "").strip().lower()
        phone = form.get("phone", "").strip()
        city = form.get("city", "").strip()
        role = form.get("role", "")
        password = form.get("password", "")
        password2 = form.get("password2", "")
        category = form.get("category", "")

        errors = []
        if not all([name, email, phone, city]):
            errors.append("Nama, email, nomor HP, dan kota wajib diisi.")
        if "@" not in email:
            errors.append("Format email tidak valid.")
        if role not in PUBLIC_ROLES:
            errors.append("Pilih peran: Pemberi Kerja atau Pencari Kerja.")
        if city and city_error(city):
            errors.append(city_error(city))
        city = match_city(city) or city
        if role == "worker" and not valid_category(category):
            errors.append("Pilih bidang keahlian Anda.")
        if len(password) < 6:
            errors.append("Kata sandi minimal 6 karakter.")
        if password != password2:
            errors.append("Konfirmasi kata sandi tidak sama.")
        if not errors and query("SELECT 1 FROM users WHERE email = ?", (email,), one=True):
            errors.append("Email sudah terdaftar. Silakan login.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("register.html", form=form), 400

        uid = execute(
            "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
            (name, email, phone, city, role, generate_password_hash(password, method="pbkdf2:sha256")),
        )
        if role == "worker":
            execute("INSERT INTO worker_profiles (user_id, category) VALUES (?, ?)", (uid, category))
        flash("Pendaftaran berhasil! Silakan login dengan akun Anda.", "success")
        return redirect(url_for("login", email=email))
    return render_template("register.html", form={"role": request.args.get("role", "")})


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = query("SELECT * FROM users WHERE email = ?", (email,), one=True)
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Email atau kata sandi salah.", "error")
            return render_template("login.html", email=email), 401
        if not user["active"]:
            flash("Akun Anda sedang dinonaktifkan. Hubungi administrator.", "error")
            return render_template("login.html", email=email), 403
        session.clear()
        session["user_id"] = user["id"]
        flash(f"Selamat datang, {user['name']}!", "success")
        nxt = request.args.get("next", "")
        if nxt.startswith("/") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("dashboard"))
    return render_template("login.html", email=request.args.get("email", ""))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Anda telah keluar.", "success")
    return redirect(url_for("index"))


# --------------------------------------------------------------- dashboard
@app.route("/dashboard")
@login_required
def dashboard():
    uid = g.user["id"]
    if g.user["role"] == "admin":
        return redirect(url_for("admin_report"))
    if g.user["role"] == "employer":
        jobs = query(
            """SELECT j.*,
                      (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS n_apps,
                      (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id AND a.status='pending') AS n_pending
               FROM jobs j WHERE j.employer_id = ? ORDER BY j.created_at DESC, j.id DESC""",
            (uid,),
        )
        stats = {
            "open": sum(1 for j in jobs if j["status"] == "open"),
            "apps": sum(j["n_apps"] for j in jobs),
            "pending": sum(j["n_pending"] for j in jobs),
        }
        current = query(
            """SELECT DISTINCT u.id, u.name, p.* FROM applications a JOIN jobs j ON j.id = a.job_id
               JOIN users u ON u.id = a.worker_id JOIN worker_profiles p ON p.user_id = u.id
               WHERE j.employer_id = ? AND a.status = 'accepted'
                 AND (a.work_end = '' OR a.work_end >= date('now'))""", (uid,))
        bpjs_alerts = [{"w": w, "st": iuran_status(w)} for w in current]
        return render_template("employer_dashboard.html", jobs=jobs, stats=stats, bpjs_alerts=bpjs_alerts)

    profile = query("SELECT * FROM worker_profiles WHERE user_id = ?", (uid,), one=True)
    apps = query(
        """SELECT a.*, j.title, j.city, j.status AS job_status FROM applications a
           JOIN jobs j ON j.id = a.job_id WHERE a.worker_id = ?
           ORDER BY a.created_at DESC, a.id DESC LIMIT 5""",
        (uid,),
    )
    recommended = query(
        """SELECT j.*, u.name AS employer_name FROM jobs j JOIN users u ON u.id = j.employer_id
           WHERE j.status = 'open' AND u.active = 1 AND j.category = ?
             AND j.id NOT IN (SELECT job_id FROM applications WHERE worker_id = ?)
           ORDER BY (j.city = ?) DESC, j.created_at DESC, j.id DESC LIMIT 6""",
        (profile["category"] if profile else "", uid, g.user["city"]),
    )
    return render_template("worker_dashboard.html", profile=profile, apps=apps, recommended=recommended,
                           st=iuran_status(profile) if profile else None)


# -------------------------------------------------------------------- jobs
@app.route("/jobs")
@login_required
def jobs():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "")
    city = request.args.get("city", "").strip()
    sql = """SELECT j.*, u.name AS employer_name,
                    (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS n_apps
             FROM jobs j JOIN users u ON u.id = j.employer_id
             WHERE j.status = 'open' AND u.active = 1"""
    args = []
    if q:
        sql += " AND (j.title LIKE ? OR j.description LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if category in categories(False):
        sql += " AND j.category = ?"
        args.append(category)
    if city:
        sql += " AND j.city LIKE ?"
        args.append(f"%{city}%")
    sql += " ORDER BY j.created_at DESC, j.id DESC"
    applied = set()
    if g.user["role"] == "worker":
        applied = {r["job_id"] for r in query(
            "SELECT job_id FROM applications WHERE worker_id = ?", (g.user["id"],))}
    return render_template("jobs.html", jobs=query(sql, args), applied=applied,
                           q=q, category=category, city=city)


def job_form_data(form, current_category=None, current_city=None):
    data = {
        "title": form.get("title", "").strip(),
        "category": form.get("category", ""),
        "city": form.get("city", "").strip(),
        "address": form.get("address", "").strip(),
        "budget": to_int(form.get("budget")),
        "budget_unit": form.get("budget_unit", "per hari"),
        "start_date": form.get("start_date", "").strip(),
        "description": form.get("description", "").strip(),
    }
    errors = []
    if not data["title"] or not data["city"] or not data["description"]:
        errors.append("Judul, kota, dan deskripsi pekerjaan wajib diisi.")
    if data["city"] and data["city"] != current_city and city_error(data["city"]):
        errors.append(city_error(data["city"]))
    data["city"] = match_city(data["city"]) or data["city"]
    if not valid_category(data["category"], current_category):
        errors.append("Pilih kategori pekerjaan.")
    if data["budget_unit"] not in RATE_UNITS:
        data["budget_unit"] = "per hari"
    return data, errors


@app.route("/jobs/new", methods=["GET", "POST"])
@role_required("employer")
def job_new():
    if request.method == "POST":
        data, errors = job_form_data(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("job_form.html", job=data, editing=False), 400
        jid = execute(
            """INSERT INTO jobs (employer_id, title, category, city, address, budget, budget_unit,
                                 start_date, description) VALUES (?,?,?,?,?,?,?,?,?)""",
            (g.user["id"], data["title"], data["category"], data["city"], data["address"],
             data["budget"], data["budget_unit"], data["start_date"], data["description"]),
        )
        flash("Lowongan berhasil dipublikasikan.", "success")
        return redirect(url_for("job_detail", job_id=jid))
    return render_template("job_form.html", job={"city": g.user["city"]}, editing=False)


def get_own_job(job_id):
    job = query("SELECT * FROM jobs WHERE id = ?", (job_id,), one=True)
    if job is None:
        abort(404)
    if job["employer_id"] != g.user["id"]:
        abort(403)
    return job


@app.route("/jobs/<int:job_id>/edit", methods=["GET", "POST"])
@role_required("employer")
def job_edit(job_id):
    job = get_own_job(job_id)
    if request.method == "POST":
        data, errors = job_form_data(request.form, job["category"], job["city"])
        if errors:
            for e in errors:
                flash(e, "error")
            data["id"] = job_id
            return render_template("job_form.html", job=data, editing=True), 400
        execute(
            """UPDATE jobs SET title=?, category=?, city=?, address=?, budget=?, budget_unit=?,
                               start_date=?, description=? WHERE id=?""",
            (data["title"], data["category"], data["city"], data["address"], data["budget"],
             data["budget_unit"], data["start_date"], data["description"], job_id),
        )
        flash("Lowongan diperbarui.", "success")
        return redirect(url_for("job_detail", job_id=job_id))
    return render_template("job_form.html", job=job, editing=True)


@app.route("/jobs/<int:job_id>/status", methods=["POST"])
@role_required("employer")
def job_status(job_id):
    job = get_own_job(job_id)
    new = "closed" if job["status"] == "open" else "open"
    execute("UPDATE jobs SET status = ? WHERE id = ?", (new, job_id))
    flash("Lowongan ditutup." if new == "closed" else "Lowongan dibuka kembali.", "success")
    return redirect(url_for("job_detail", job_id=job_id))


@app.route("/jobs/<int:job_id>")
@login_required
def job_detail(job_id):
    job = query(
        """SELECT j.*, u.name AS employer_name, u.phone AS employer_phone, u.email AS employer_email
           FROM jobs j JOIN users u ON u.id = j.employer_id WHERE j.id = ?""",
        (job_id,), one=True,
    )
    if job is None:
        abort(404)
    if g.user["role"] == "admin":
        return redirect(url_for("admin_job", job_id=job_id))
    is_owner = g.user["id"] == job["employer_id"]
    if g.user["role"] == "employer" and not is_owner:
        abort(403)

    applicants, my_app = [], None
    if is_owner:
        applicants = query(
            """SELECT a.*, u.name, u.phone, u.email, u.city, p.category, p.experience_years,
                      p.rate, p.rate_unit, p.skills
               FROM applications a JOIN users u ON u.id = a.worker_id
               LEFT JOIN worker_profiles p ON p.user_id = u.id
               WHERE a.job_id = ? ORDER BY a.status = 'pending' DESC, a.created_at DESC""",
            (job_id,),
        )
    else:
        my_app = query("SELECT * FROM applications WHERE job_id = ? AND worker_id = ?",
                       (job_id, g.user["id"]), one=True)
        if job["status"] == "closed" and my_app is None:
            abort(404)
    return render_template("job_detail.html", job=job, is_owner=is_owner,
                           applicants=applicants, my_app=my_app)


@app.route("/jobs/<int:job_id>/apply", methods=["POST"])
@role_required("worker")
def job_apply(job_id):
    job = query("SELECT * FROM jobs WHERE id = ?", (job_id,), one=True)
    if job is None or job["status"] != "open":
        flash("Lowongan ini sudah tidak tersedia.", "error")
        return redirect(url_for("jobs"))
    try:
        execute("INSERT INTO applications (job_id, worker_id, message) VALUES (?,?,?)",
                (job_id, g.user["id"], request.form.get("message", "").strip()[:1000]))
        flash("Lamaran terkirim! Pemberi kerja akan meninjau profil Anda.", "success")
    except sqlite3.IntegrityError:
        flash("Anda sudah melamar pekerjaan ini.", "warning")
    return redirect(url_for("job_detail", job_id=job_id))


@app.route("/applications/<int:app_id>/withdraw", methods=["POST"])
@role_required("worker")
def application_withdraw(app_id):
    row = query("SELECT * FROM applications WHERE id = ? AND worker_id = ?",
                (app_id, g.user["id"]), one=True)
    if row is None:
        abort(404)
    if row["status"] != "pending":
        flash("Lamaran yang sudah diproses tidak bisa dibatalkan.", "warning")
    else:
        execute("DELETE FROM applications WHERE id = ?", (app_id,))
        flash("Lamaran dibatalkan.", "success")
    return redirect(url_for("my_applications"))


@app.route("/applications/<int:app_id>/<decision>", methods=["POST"])
@role_required("employer")
def application_decide(app_id, decision):
    if decision not in ("accept", "reject"):
        abort(404)
    row = query(
        """SELECT a.*, j.employer_id FROM applications a JOIN jobs j ON j.id = a.job_id
           WHERE a.id = ?""", (app_id,), one=True)
    if row is None:
        abort(404)
    if row["employer_id"] != g.user["id"]:
        abort(403)
    status = "accepted" if decision == "accept" else "rejected"
    execute("UPDATE applications SET status = ? WHERE id = ?", (status, app_id))
    if status == "accepted":
        start = parse_date(request.form.get("work_start")) or default_work_start(row["job_id"])
        execute("UPDATE applications SET work_start = ?, work_end = '' WHERE id = ?",
                (start.isoformat(), app_id))
    flash("Pelamar diterima. Kontak pekerja kini terlihat — silakan hubungi."
          if status == "accepted" else "Pelamar ditolak.", "success")
    return redirect(url_for("job_detail", job_id=row["job_id"]))


def default_work_start(job_id):
    job = query("SELECT start_date FROM jobs WHERE id = ?", (job_id,), one=True)
    return (parse_date(job["start_date"]) if job else None) or date.today()


@app.route("/applications/<int:app_id>/period", methods=["POST"])
@login_required
def application_period(app_id):
    """Pemberi kerja (pemilik lowongan) atau admin mencatat periode kerja pekerja."""
    row = query("""SELECT a.*, j.employer_id FROM applications a JOIN jobs j ON j.id = a.job_id
                   WHERE a.id = ?""", (app_id,), one=True)
    if row is None:
        abort(404)
    if not (g.user["role"] == "admin" or g.user["id"] == row["employer_id"]):
        abort(403)
    if row["status"] != "accepted":
        flash("Periode kerja hanya untuk pelamar yang diterima.", "warning")
        return back_to("job_detail", job_id=row["job_id"])
    start = parse_date(request.form.get("work_start"))
    end_raw = request.form.get("work_end", "").strip()
    end = parse_date(end_raw)
    if start is None:
        flash("Tanggal mulai bekerja wajib diisi.", "error")
    elif end_raw and end is None:
        flash("Tanggal selesai tidak valid.", "error")
    elif end and end < start:
        flash("Tanggal selesai tidak boleh sebelum tanggal mulai.", "error")
    else:
        execute("UPDATE applications SET work_start = ?, work_end = ? WHERE id = ?",
                (start.isoformat(), end.isoformat() if end else "", app_id))
        flash("Periode kerja disimpan.", "success")
    return back_to("job_detail", job_id=row["job_id"])


@app.route("/my-applications")
@role_required("worker")
def my_applications():
    apps = query(
        """SELECT a.*, j.title, j.city, j.category, j.budget, j.budget_unit, j.status AS job_status,
                  u.name AS employer_name, u.phone AS employer_phone, u.email AS employer_email
           FROM applications a JOIN jobs j ON j.id = a.job_id JOIN users u ON u.id = j.employer_id
           WHERE a.worker_id = ? ORDER BY a.created_at DESC, a.id DESC""",
        (g.user["id"],),
    )
    return render_template("my_applications.html", apps=apps)


# ----------------------------------------------------------------- workers
@app.route("/workers")
@role_required("employer")
def workers():
    category = request.args.get("category", "")
    city = request.args.get("city", "").strip()
    q = request.args.get("q", "").strip()
    sql = """SELECT u.id, u.name, u.city, p.* FROM users u
             JOIN worker_profiles p ON p.user_id = u.id
             WHERE u.role = 'worker' AND u.active = 1"""
    args = []
    if category in categories(False):
        sql += " AND p.category = ?"
        args.append(category)
    if city:
        sql += " AND u.city LIKE ?"
        args.append(f"%{city}%")
    if q:
        sql += " AND (u.name LIKE ? OR p.skills LIKE ? OR p.bio LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY p.available DESC, p.experience_years DESC, u.id DESC"
    return render_template("workers.html", workers=query(sql, args),
                           category=category, city=city, q=q)


@app.route("/workers/<int:worker_id>")
@login_required
def worker_detail(worker_id):
    if g.user["role"] == "admin":
        return redirect(url_for("admin_user", user_id=worker_id))
    if g.user["role"] == "worker" and g.user["id"] != worker_id:
        abort(403)
    w = query(
        """SELECT u.id, u.name, u.city, u.phone, u.email, u.created_at, p.* FROM users u
           JOIN worker_profiles p ON p.user_id = u.id WHERE u.id = ?""",
        (worker_id,), one=True,
    )
    if w is None:
        abort(404)
    # Kontak hanya terlihat jika pekerja ini sudah diterima di salah satu lowongan milik pengguna.
    can_contact = g.user["id"] == worker_id or query(
        """SELECT 1 FROM applications a JOIN jobs j ON j.id = a.job_id
           WHERE a.worker_id = ? AND j.employer_id = ? AND a.status = 'accepted'""",
        (worker_id, g.user["id"]), one=True) is not None
    done = query(
        "SELECT COUNT(*) AS n FROM applications WHERE worker_id = ? AND status = 'accepted'",
        (worker_id,), one=True)["n"]
    return render_template("worker_detail.html", w=w, can_contact=can_contact, done=done)


# ----------------------------------------------------------------- profile
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    uid = g.user["id"]
    is_worker = g.user["role"] == "worker"
    if request.method == "POST":
        f = request.form
        name, phone, city = f.get("name", "").strip(), f.get("phone", "").strip(), f.get("city", "").strip()
        if not all([name, phone, city]):
            flash("Nama, nomor HP, dan kota wajib diisi.", "error")
            return redirect(url_for("profile"))
        if city != g.user["city"] and city_error(city):  # kota lama yang belum baku tetap boleh disimpan
            flash(city_error(city) + " Profil tidak disimpan.", "error")
            return redirect(url_for("profile"))
        city = match_city(city) or city
        execute("UPDATE users SET name=?, phone=?, city=? WHERE id=?", (name, phone, city, uid))
        if is_worker:
            cur_cat = query("SELECT category FROM worker_profiles WHERE user_id = ?", (uid,), one=True)
            cur_cat = cur_cat["category"] if cur_cat else None
            category = f.get("category") if valid_category(f.get("category"), cur_cat) else (cur_cat or categories()[0])
            unit = f.get("rate_unit") if f.get("rate_unit") in RATE_UNITS else "per hari"
            execute(
                """INSERT INTO worker_profiles (user_id, category, skills, experience_years, rate,
                                                rate_unit, available, bio)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET category=excluded.category,
                     skills=excluded.skills, experience_years=excluded.experience_years,
                     rate=excluded.rate, rate_unit=excluded.rate_unit,
                     available=excluded.available, bio=excluded.bio""",
                (uid, category, f.get("skills", "").strip(), min(to_int(f.get("experience_years")), 60),
                 to_int(f.get("rate")), unit, 1 if f.get("available") else 0, f.get("bio", "").strip()),
            )
        if is_worker:
            form = dict(f.items(), _uid=uid)
            data, errors = bpjs_form_data(form)
            status = f.get("bpjs_status") if f.get("bpjs_status") in ("belum", "terdaftar") else None
            if status == "terdaftar" and not data["bpjs_kpj"]:
                errors.append("Isi nomor KPJ jika Anda sudah terdaftar BPJS Ketenagakerjaan.")
            if errors:
                for e in errors:
                    flash(e + " Data BPJS tidak disimpan.", "error")
            else:
                cur = query("SELECT * FROM worker_profiles WHERE user_id = ?", (uid,), one=True)
                consent = f.get("bpjs_consent")
                consent_at = (cur["bpjs_consent_at"] or date.today().isoformat()) if consent else ""
                # status 'diajukan' diatur admin; pekerja hanya bisa memilih belum/terdaftar
                if status is None or (cur["bpjs_status"] == "diajukan" and status == "belum"):
                    status = cur["bpjs_status"]
                execute(
                    """UPDATE worker_profiles SET nik=?, birth_date=?, gender=?, address=?, bpjs_kpj=?,
                              bpjs_status=?, bpjs_consent_at=?, bpjs_income=?, bpjs_jht=? WHERE user_id=?""",
                    (data["nik"], data["birth_date"], data["gender"], data["address"], data["bpjs_kpj"],
                     status, consent_at, data["bpjs_income"], data["bpjs_jht"], uid))
        new_pw = f.get("new_password", "")
        if new_pw:
            if len(new_pw) < 6:
                flash("Kata sandi baru minimal 6 karakter — kata sandi tidak diubah.", "warning")
            elif not check_password_hash(g.user["password_hash"], f.get("current_password", "")):
                flash("Kata sandi lama salah — kata sandi tidak diubah.", "warning")
            else:
                execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_pw, method="pbkdf2:sha256"), uid))
                flash("Kata sandi diperbarui.", "success")
        flash("Profil disimpan.", "success")
        return redirect(url_for("profile"))
    wp = query("SELECT * FROM worker_profiles WHERE user_id = ?", (uid,), one=True) if is_worker else None
    return render_template("profile.html", wp=wp)


# ------------------------------------------------------------------- admin
admin_required = role_required("admin")
MONTH_NAMES = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
PER_PAGE = 25


def paginate(sql, args, count_sql=None):
    """Jalankan query dengan LIMIT/OFFSET berdasarkan ?page=, kembalikan (rows, pager)."""
    page = max(1, to_int(request.args.get("page"), 1))
    total = query(count_sql or f"SELECT COUNT(*) AS n FROM ({sql})", args, one=True)["n"]
    pages = max(1, -(-total // PER_PAGE))
    page = min(page, pages)
    rows = query(f"{sql} LIMIT ? OFFSET ?", list(args) + [PER_PAGE, (page - 1) * PER_PAGE])
    return rows, {"page": page, "pages": pages, "total": total}


@app.template_global()
def page_url(page):
    args = request.args.to_dict()
    args["page"] = page
    return url_for(request.endpoint, **dict(request.view_args or {}, **args))


def back_to(default_endpoint, **kwargs):
    """Kembali ke halaman asal (dari field 'next' di form) bila aman."""
    nxt = request.form.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(url_for(default_endpoint, **kwargs))


@app.route("/admin")
@admin_required
def admin_report():
    one = lambda sql, args=(): query(sql, args, one=True)[0]  # noqa: E731
    users = {r["role"]: r["n"] for r in query("SELECT role, COUNT(*) AS n FROM users GROUP BY role")}
    jobs_by = {r["status"]: r["n"] for r in query("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")}
    apps_by = {r["status"]: r["n"] for r in query("SELECT status, COUNT(*) AS n FROM applications GROUP BY status")}
    decided = apps_by.get("accepted", 0) + apps_by.get("rejected", 0)
    summary = {
        "users": sum(users.values()),
        "employers": users.get("employer", 0),
        "workers": users.get("worker", 0),
        "admins": users.get("admin", 0),
        "workers_available": one(
            """SELECT COUNT(*) FROM worker_profiles p JOIN users u ON u.id = p.user_id
               WHERE p.available = 1 AND u.active = 1"""),
        "inactive": one("SELECT COUNT(*) FROM users WHERE active = 0"),
        "jobs_open": jobs_by.get("open", 0),
        "jobs_closed": jobs_by.get("closed", 0),
        "apps": sum(apps_by.values()),
        "apps_pending": apps_by.get("pending", 0),
        "apps_accepted": apps_by.get("accepted", 0),
        "apps_rejected": apps_by.get("rejected", 0),
        "accept_rate": round(100 * apps_by.get("accepted", 0) / decided) if decided else None,
        "jobs_no_applicant": one(
            """SELECT COUNT(*) FROM jobs j WHERE j.status = 'open'
               AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id = j.id)"""),
        "new_users_30d": one("SELECT COUNT(*) FROM users WHERE created_at >= datetime('now', '-30 days')"),
        "new_jobs_30d": one("SELECT COUNT(*) FROM jobs WHERE created_at >= datetime('now', '-30 days')"),
        "new_apps_30d": one("SELECT COUNT(*) FROM applications WHERE created_at >= datetime('now', '-30 days')"),
    }

    # Penawaran vs permintaan per bidang
    cat = {c: {"category": c, "workers": 0, "available": 0, "jobs_open": 0, "jobs": 0, "apps": 0, "accepted": 0}
           for c in categories(False)}
    for r in query("""SELECT p.category, COUNT(*) AS n, SUM(p.available) AS avail FROM worker_profiles p
                      JOIN users u ON u.id = p.user_id WHERE u.active = 1 GROUP BY p.category"""):
        if r["category"] in cat:
            cat[r["category"]].update(workers=r["n"], available=r["avail"] or 0)
    for r in query("""SELECT category, COUNT(*) AS n, SUM(status = 'open') AS n_open
                      FROM jobs GROUP BY category"""):
        if r["category"] in cat:
            cat[r["category"]].update(jobs=r["n"], jobs_open=r["n_open"] or 0)
    for r in query("""SELECT j.category, COUNT(*) AS n, SUM(a.status = 'accepted') AS acc
                      FROM applications a JOIN jobs j ON j.id = a.job_id GROUP BY j.category"""):
        if r["category"] in cat:
            cat[r["category"]].update(apps=r["n"], accepted=r["acc"] or 0)
    cat_rows = sorted(cat.values(), key=lambda c: (-(c["workers"] + c["jobs"]), c["category"]))
    cat_max = max([max(c["workers"], c["jobs"]) for c in cat_rows] + [1])

    cities = query(
        """SELECT city,
                  SUM(role = 'worker') AS workers, SUM(role = 'employer') AS employers,
                  (SELECT COUNT(*) FROM jobs j WHERE j.city = u.city AND j.status = 'open') AS jobs_open
           FROM users u WHERE role != 'admin' GROUP BY city
           ORDER BY workers + employers DESC, city LIMIT 10""")

    # Tren 6 bulan terakhir
    months = query(
        """WITH RECURSIVE m(i, ym) AS (
               SELECT 0, strftime('%Y-%m', 'now')
               UNION ALL
               SELECT i + 1, strftime('%Y-%m', 'now', 'start of month', '-' || (i + 1) || ' months')
               FROM m WHERE i < 5)
           SELECT ym,
             (SELECT COUNT(*) FROM users WHERE role = 'worker' AND strftime('%Y-%m', created_at) = ym) AS workers,
             (SELECT COUNT(*) FROM users WHERE role = 'employer' AND strftime('%Y-%m', created_at) = ym) AS employers,
             (SELECT COUNT(*) FROM jobs WHERE strftime('%Y-%m', created_at) = ym) AS jobs,
             (SELECT COUNT(*) FROM applications WHERE strftime('%Y-%m', created_at) = ym) AS apps,
             (SELECT COUNT(*) FROM applications WHERE status = 'accepted'
                AND strftime('%Y-%m', created_at) = ym) AS accepted
           FROM m ORDER BY ym""")
    month_max = max([max(m["workers"] + m["employers"], m["jobs"], m["apps"]) for m in months] + [1])

    recent_users = query("SELECT * FROM users ORDER BY created_at DESC, id DESC LIMIT 6")
    recent_apps = query(
        """SELECT a.*, u.name AS worker_name, j.title FROM applications a
           JOIN users u ON u.id = a.worker_id JOIN jobs j ON j.id = a.job_id
           ORDER BY a.created_at DESC, a.id DESC LIMIT 6""")
    return render_template(
        "admin/report.html", s=summary, categories=cat_rows, cat_max=cat_max, cities=cities,
        months=months, month_max=month_max, recent_users=recent_users, recent_apps=recent_apps,
        month_names=MONTH_NAMES, now_label=f"{date.today().day} {MONTH_NAMES[date.today().month]} {date.today().year}")


# --- pengguna
@app.route("/admin/users")
@admin_required
def admin_users():
    role = request.args.get("role", "")
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()
    sql = """SELECT u.*, p.category,
                    (SELECT COUNT(*) FROM jobs j WHERE j.employer_id = u.id) AS n_jobs,
                    (SELECT COUNT(*) FROM applications a WHERE a.worker_id = u.id) AS n_apps
             FROM users u LEFT JOIN worker_profiles p ON p.user_id = u.id WHERE 1 = 1"""
    args = []
    if role in ROLE_LABELS:
        sql += " AND u.role = ?"
        args.append(role)
    if status in ("active", "inactive"):
        sql += " AND u.active = ?"
        args.append(1 if status == "active" else 0)
    elif status == "kota":  # isian kota lama yang belum sesuai daftar kab/kota
        sql += f" AND u.role != 'admin' AND u.city NOT IN ({','.join('?' * len(KOTA))})"
        args += [k["nama"] for k in KOTA]
    if q:
        sql += " AND (u.name LIKE ? OR u.email LIKE ? OR u.phone LIKE ? OR u.city LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY u.created_at DESC, u.id DESC"
    rows, pg = paginate(sql, args)
    return render_template("admin/users.html", users=rows, pg=pg, role=role, status=status, q=q)


def user_form_errors(f, user_id=None, role=None, current_city=None):
    errors = []
    if not all(f.get(k, "").strip() for k in ("name", "email", "phone", "city")):
        errors.append("Nama, email, nomor HP, dan kota wajib diisi.")
    city = f.get("city", "").strip()
    # akun admin boleh tanpa kota ("-"); kota lama yang belum baku tetap boleh dipertahankan
    if city and not (role == "admin" and city == "-") and city != current_city and city_error(city):
        errors.append(city_error(city))
    email = f.get("email", "").strip().lower()
    if "@" not in email:
        errors.append("Format email tidak valid.")
    elif query("SELECT 1 FROM users WHERE email = ? AND id != ?", (email, user_id or 0), one=True):
        errors.append("Email sudah dipakai akun lain.")
    return errors


def save_worker_profile(uid, f):
    cur = query("SELECT category FROM worker_profiles WHERE user_id = ?", (uid,), one=True)
    cur = cur["category"] if cur else None
    category = f.get("category") if valid_category(f.get("category"), cur) else (cur or categories()[0])
    unit = f.get("rate_unit") if f.get("rate_unit") in RATE_UNITS else "per hari"
    execute(
        """INSERT INTO worker_profiles (user_id, category, skills, experience_years, rate, rate_unit, available, bio)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET category=excluded.category, skills=excluded.skills,
             experience_years=excluded.experience_years, rate=excluded.rate,
             rate_unit=excluded.rate_unit, available=excluded.available, bio=excluded.bio""",
        (uid, category, f.get("skills", "").strip(), min(to_int(f.get("experience_years")), 60),
         to_int(f.get("rate")), unit, 1 if f.get("available") else 0, f.get("bio", "").strip()))


@app.route("/admin/users/new", methods=["GET", "POST"])
@admin_required
def admin_user_new():
    f = request.form
    if request.method == "POST":
        role = f.get("role", "")
        errors = user_form_errors(f, role=role)
        if role not in ROLE_LABELS:
            errors.append("Pilih peran pengguna.")
        if role == "worker" and not valid_category(f.get("category")):
            errors.append("Pilih bidang keahlian pekerja.")
        if len(f.get("password", "")) < 6:
            errors.append("Kata sandi minimal 6 karakter.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/user_new.html", form=f), 400
        uid = execute(
            "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
            (f["name"].strip(), f["email"].strip().lower(), f["phone"].strip(),
             match_city(f["city"]) or f["city"].strip(), role,
             generate_password_hash(f["password"], method="pbkdf2:sha256")))
        if role == "worker":
            save_worker_profile(uid, {"category": f.get("category"), "available": "1"})
        flash("Pengguna baru dibuat.", "success")
        return redirect(url_for("admin_user", user_id=uid))
    return render_template("admin/user_new.html", form={})


@app.route("/admin/users/<int:user_id>", methods=["GET", "POST"])
@admin_required
def admin_user(user_id):
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if user is None:
        abort(404)
    if request.method == "POST":
        f = request.form
        errors = user_form_errors(f, user_id, user["role"], user["city"])
        if errors:
            for e in errors:
                flash(e, "error")
            return redirect(url_for("admin_user", user_id=user_id))
        execute("UPDATE users SET name=?, email=?, phone=?, city=? WHERE id=?",
                (f["name"].strip(), f["email"].strip().lower(), f["phone"].strip(),
                 match_city(f["city"]) or f["city"].strip(), user_id))
        if user["role"] == "worker":
            save_worker_profile(user_id, f)
            data, bpjs_errors = bpjs_form_data(dict(f.items(), _uid=user_id))
            status = f.get("bpjs_status") if f.get("bpjs_status") in BPJS_STATUS_LABELS else "belum"
            if bpjs_errors:
                for e in bpjs_errors:
                    flash(e + " Data BPJS tidak disimpan.", "error")
            else:
                execute(
                    """UPDATE worker_profiles SET nik=?, birth_date=?, gender=?, address=?, bpjs_kpj=?,
                              bpjs_status=?, bpjs_income=?, bpjs_jht=? WHERE user_id=?""",
                    (data["nik"], data["birth_date"], data["gender"], data["address"], data["bpjs_kpj"],
                     status, data["bpjs_income"], data["bpjs_jht"], user_id))
        flash("Data pengguna disimpan.", "success")
        return redirect(url_for("admin_user", user_id=user_id))

    profile = query("SELECT * FROM worker_profiles WHERE user_id = ?", (user_id,), one=True)
    jobs = query(
        """SELECT j.*, (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS n_apps
           FROM jobs j WHERE j.employer_id = ? ORDER BY j.created_at DESC, j.id DESC""", (user_id,))
    apps = query(
        """SELECT a.*, j.title, j.category, j.city, u.name AS employer_name, u.id AS employer_id
           FROM applications a JOIN jobs j ON j.id = a.job_id JOIN users u ON u.id = j.employer_id
           WHERE a.worker_id = ? ORDER BY a.created_at DESC, a.id DESC""", (user_id,))
    contributions = query("SELECT * FROM contributions WHERE worker_id = ? ORDER BY period DESC", (user_id,))
    return render_template("admin/user_detail.html", user=user, profile=profile, jobs=jobs, apps=apps,
                           contributions=contributions, st=iuran_status(profile) if profile else None)


@app.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
@admin_required
def admin_user_toggle(user_id):
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if user is None:
        abort(404)
    if user_id == g.user["id"]:
        flash("Anda tidak bisa menonaktifkan akun Anda sendiri.", "warning")
    else:
        execute("UPDATE users SET active = ? WHERE id = ?", (0 if user["active"] else 1, user_id))
        flash(f"Akun {user['name']} " + ("dinonaktifkan." if user["active"] else "diaktifkan kembali."), "success")
    return back_to("admin_user", user_id=user_id)


@app.route("/admin/users/<int:user_id>/password", methods=["POST"])
@admin_required
def admin_user_password(user_id):
    if query("SELECT 1 FROM users WHERE id = ?", (user_id,), one=True) is None:
        abort(404)
    pw = request.form.get("new_password", "")
    if len(pw) < 6:
        flash("Kata sandi baru minimal 6 karakter.", "error")
    else:
        execute("UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(pw, method="pbkdf2:sha256"), user_id))
        flash("Kata sandi pengguna diatur ulang.", "success")
    return redirect(url_for("admin_user", user_id=user_id))


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@admin_required
def admin_user_delete(user_id):
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if user is None:
        abort(404)
    if user_id == g.user["id"]:
        flash("Anda tidak bisa menghapus akun Anda sendiri.", "warning")
        return redirect(url_for("admin_user", user_id=user_id))
    execute("DELETE FROM users WHERE id = ?", (user_id,))  # lowongan, profil & lamaran ikut terhapus (CASCADE)
    flash(f"Akun {user['name']} beserta datanya telah dihapus.", "success")
    return redirect(url_for("admin_users"))


# --- lowongan
@app.route("/admin/jobs")
@admin_required
def admin_jobs():
    status = request.args.get("status", "")
    category = request.args.get("category", "")
    q = request.args.get("q", "").strip()
    sql = """SELECT j.*, u.name AS employer_name,
                    (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS n_apps,
                    (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id AND a.status = 'accepted') AS n_acc
             FROM jobs j JOIN users u ON u.id = j.employer_id WHERE 1 = 1"""
    args = []
    if status in JOB_STATUS_LABELS:
        sql += " AND j.status = ?"
        args.append(status)
    if category in categories(False):
        sql += " AND j.category = ?"
        args.append(category)
    if q:
        sql += " AND (j.title LIKE ? OR j.city LIKE ? OR u.name LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY j.created_at DESC, j.id DESC"
    rows, pg = paginate(sql, args)
    return render_template("admin/jobs.html", jobs=rows, pg=pg, status=status, category=category, q=q)


@app.route("/admin/jobs/<int:job_id>", methods=["GET", "POST"])
@admin_required
def admin_job(job_id):
    job = query(
        """SELECT j.*, u.name AS employer_name, u.email AS employer_email, u.phone AS employer_phone
           FROM jobs j JOIN users u ON u.id = j.employer_id WHERE j.id = ?""", (job_id,), one=True)
    if job is None:
        abort(404)
    if request.method == "POST":
        data, errors = job_form_data(request.form, job["category"], job["city"])
        if errors:
            for e in errors:
                flash(e, "error")
            return redirect(url_for("admin_job", job_id=job_id))
        execute(
            """UPDATE jobs SET title=?, category=?, city=?, address=?, budget=?, budget_unit=?,
                               start_date=?, description=? WHERE id=?""",
            (data["title"], data["category"], data["city"], data["address"], data["budget"],
             data["budget_unit"], data["start_date"], data["description"], job_id))
        flash("Lowongan diperbarui.", "success")
        return redirect(url_for("admin_job", job_id=job_id))
    applicants = query(
        """SELECT a.*, u.name, u.phone, u.city, p.category FROM applications a
           JOIN users u ON u.id = a.worker_id LEFT JOIN worker_profiles p ON p.user_id = u.id
           WHERE a.job_id = ? ORDER BY a.created_at DESC""", (job_id,))
    return render_template("admin/job_detail.html", job=job, applicants=applicants)


@app.route("/admin/jobs/<int:job_id>/toggle", methods=["POST"])
@admin_required
def admin_job_toggle(job_id):
    job = query("SELECT * FROM jobs WHERE id = ?", (job_id,), one=True)
    if job is None:
        abort(404)
    execute("UPDATE jobs SET status = ? WHERE id = ?", ("closed" if job["status"] == "open" else "open", job_id))
    flash("Status lowongan diubah.", "success")
    return back_to("admin_job", job_id=job_id)


@app.route("/admin/jobs/<int:job_id>/delete", methods=["POST"])
@admin_required
def admin_job_delete(job_id):
    if query("SELECT 1 FROM jobs WHERE id = ?", (job_id,), one=True) is None:
        abort(404)
    execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    flash("Lowongan beserta lamarannya telah dihapus.", "success")
    if request.form.get("next", "").startswith(url_for("admin_job", job_id=job_id)):
        return redirect(url_for("admin_jobs"))  # halaman asal sudah tidak ada
    return back_to("admin_jobs")


# --- lamaran
@app.route("/admin/applications")
@admin_required
def admin_applications():
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()
    sql = """SELECT a.*, w.name AS worker_name, j.title, j.category, j.city,
                    e.name AS employer_name, e.id AS employer_id
             FROM applications a JOIN users w ON w.id = a.worker_id
             JOIN jobs j ON j.id = a.job_id JOIN users e ON e.id = j.employer_id WHERE 1 = 1"""
    args = []
    if status in APP_STATUS_LABELS:
        sql += " AND a.status = ?"
        args.append(status)
    if q:
        sql += " AND (w.name LIKE ? OR e.name LIKE ? OR j.title LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY a.created_at DESC, a.id DESC"
    rows, pg = paginate(sql, args)
    return render_template("admin/applications.html", apps=rows, pg=pg, status=status, q=q)


@app.route("/admin/applications/<int:app_id>/status", methods=["POST"])
@admin_required
def admin_application_status(app_id):
    new = request.form.get("status", "")
    if new not in APP_STATUS_LABELS:
        abort(400)
    if query("SELECT 1 FROM applications WHERE id = ?", (app_id,), one=True) is None:
        abort(404)
    execute("UPDATE applications SET status = ? WHERE id = ?", (new, app_id))
    if new == "accepted":
        row = query("SELECT * FROM applications WHERE id = ?", (app_id,), one=True)
        if not row["work_start"]:
            execute("UPDATE applications SET work_start = ? WHERE id = ?",
                    (default_work_start(row["job_id"]).isoformat(), app_id))
    flash(f"Status lamaran diubah menjadi {APP_STATUS_LABELS[new]}.", "success")
    return back_to("admin_applications")


@app.route("/admin/applications/<int:app_id>/delete", methods=["POST"])
@admin_required
def admin_application_delete(app_id):
    if query("SELECT 1 FROM applications WHERE id = ?", (app_id,), one=True) is None:
        abort(404)
    execute("DELETE FROM applications WHERE id = ?", (app_id,))
    flash("Lamaran dihapus.", "success")
    return back_to("admin_applications")


# --- ekspor CSV
EXPORTS = {
    "pengguna": (
        ["ID", "Nama", "Email", "No HP", "Kota", "Peran", "Status", "Bidang", "Pengalaman (th)",
         "Tarif", "Satuan", "Tersedia", "Terdaftar"],
        """SELECT u.id, u.name, u.email, u.phone, u.city, u.role, u.active, p.category, p.experience_years,
                  p.rate, p.rate_unit, p.available, u.created_at
           FROM users u LEFT JOIN worker_profiles p ON p.user_id = u.id ORDER BY u.id""",
    ),
    "lowongan": (
        ["ID", "Judul", "Bidang", "Kota", "Alamat", "Upah", "Satuan", "Mulai", "Status", "Pemberi Kerja",
         "Jumlah Pelamar", "Diterima", "Dibuat"],
        """SELECT j.id, j.title, j.category, j.city, j.address, j.budget, j.budget_unit, j.start_date, j.status,
                  u.name, (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id),
                  (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id AND a.status = 'accepted'),
                  j.created_at
           FROM jobs j JOIN users u ON u.id = j.employer_id ORDER BY j.id""",
    ),
    "lamaran": (
        ["ID", "Pekerja", "Lowongan", "Bidang", "Kota", "Pemberi Kerja", "Status", "Pesan", "Tanggal"],
        """SELECT a.id, w.name, j.title, j.category, j.city, e.name, a.status, a.message, a.created_at
           FROM applications a JOIN users w ON w.id = a.worker_id JOIN jobs j ON j.id = a.job_id
           JOIN users e ON e.id = j.employer_id ORDER BY a.id""",
    ),
}


@app.route("/admin/export/<kind>.csv")
@admin_required
def admin_export(kind):
    if kind not in EXPORTS:
        abort(404)
    header, sql = EXPORTS[kind]
    labels = dict(ROLE_LABELS, **APP_STATUS_LABELS, **JOB_STATUS_LABELS)

    def clean(v):
        if isinstance(v, str):
            v = labels.get(v, v)
            if v[:1] in ("=", "+", "-", "@"):  # cegah formula injection di Excel
                v = "'" + v
        return "" if v is None else v

    buf = io.StringIO()
    buf.write("﻿")  # BOM agar Excel membaca UTF-8
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in query(sql):
        row = list(row)
        if kind == "pengguna":
            row[6] = "Aktif" if row[6] else "Nonaktif"
            row[11] = "" if row[11] is None else ("Ya" if row[11] else "Tidak")
        writer.writerow([clean(v) for v in row])
    filename = f"andalankita-{kind}-{date.today().isoformat()}.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.cli.command("create-admin")
@click.option("--name", prompt="Nama")
@click.option("--email", prompt="Email")
@click.option("--phone", prompt="No HP", default="-")
@click.option("--city", prompt="Kota", default="-")
@click.password_option("--password", prompt="Kata sandi")
def create_admin(name, email, phone, city, password):
    """Buat akun administrator baru."""
    if len(password) < 6:
        raise click.ClickException("Kata sandi minimal 6 karakter.")
    email = email.strip().lower()
    init_db()
    if query("SELECT 1 FROM users WHERE email = ?", (email,), one=True):
        raise click.ClickException("Email sudah terdaftar.")
    execute("INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
            (name, email, phone, city, "admin", generate_password_hash(password, method="pbkdf2:sha256")))
    click.echo(f"Admin {email} berhasil dibuat.")


# ------------------------------------------------------- laporan BPJS (BPU)
def period_from_args(args):
    """Periode laporan dari ?from=&to= (default: bulan berjalan)."""
    today = date.today()
    start = parse_date(args.get("from")) or today.replace(day=1)
    end = parse_date(args.get("to"))
    if end is None:
        end = month_end(start)
    if end < start:
        start, end = end, start
    return start, end


def month_end(d):
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def period_presets():
    today = date.today()
    first = today.replace(day=1)
    last_month_end = first - timedelta(days=1)
    q_start = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    q_end = month_end(date(q_start.year, q_start.month + 2, 1))
    return [
        ("Bulan ini", first, month_end(today)),
        ("Bulan lalu", last_month_end.replace(day=1), last_month_end),
        ("Kuartal ini", q_start, q_end),
        ("Tahun ini", date(today.year, 1, 1), date(today.year, 12, 31)),
    ]


def age_on(birth, on):
    b = parse_date(birth)
    if not b:
        return None
    return on.year - b.year - ((on.month, on.day) < (b.month, b.day))


def wage_text(budget, unit):
    return f"{rupiah(budget)} {unit}" if budget else "Nego"


def bpjs_report(start, end, category="", city="", bpjs=""):
    """Pekerja yang tercatat bekerja (lamaran diterima) pada periode [start, end].

    Hari kerja = jumlah hari kalender yang tertutup periode kerja, dipotong ke periode laporan
    dan ke hari ini (pekerjaan yang belum dimulai tidak dihitung). Periode yang tumpang-tindih
    dari beberapa pemberi kerja hanya dihitung sekali.
    """
    today = date.today()
    rows = query(
        """SELECT a.id AS app_id, a.worker_id, a.work_start, a.work_end, j.id AS job_id, j.title,
                  j.category AS job_category, j.budget, j.budget_unit, e.name AS employer_name, e.id AS employer_id
           FROM applications a JOIN jobs j ON j.id = a.job_id JOIN users e ON e.id = j.employer_id
           WHERE a.status = 'accepted' AND a.work_start != '' AND a.work_start <= ?
             AND (a.work_end = '' OR a.work_end >= ?)
           ORDER BY a.work_start""",
        (end.isoformat(), start.isoformat()))
    by_worker = {}
    for r in rows:
        ws = max(parse_date(r["work_start"]), start)
        we = min(parse_date(r["work_end"]) or today, end, today)
        if we < ws:
            continue  # belum mulai bekerja pada periode ini
        by_worker.setdefault(r["worker_id"], []).append((ws, we, r))
    if not by_worker:
        return [], summarize([], start, end)

    ids = list(by_worker)
    profiles = {p["user_id"]: p for p in query(
        f"""SELECT u.id AS user_id, u.name, u.email, u.phone, u.city, u.active, p.category, p.nik, p.birth_date,
                   p.gender, p.address, p.bpjs_status, p.bpjs_kpj, p.bpjs_consent_at, p.bpjs_submitted_at
            FROM users u JOIN worker_profiles p ON p.user_id = u.id
            WHERE u.id IN ({','.join('?' * len(ids))})""", ids)}
    workers = []
    for wid, spans in by_worker.items():
        p = profiles.get(wid)
        if p is None:
            continue
        if category and p["category"] != category:
            continue
        if city and city.lower() not in p["city"].lower():
            continue
        if bpjs and p["bpjs_status"] != bpjs:
            continue
        merged = []
        for ws, we, _ in sorted(spans, key=lambda x: x[0]):
            if merged and ws <= merged[-1][1] + timedelta(days=1):
                merged[-1][1] = max(merged[-1][1], we)
            else:
                merged.append([ws, we])
        days = sum((b - a).days + 1 for a, b in merged)
        missing = bpjs_missing(p)
        engagements = [{
            "title": r["title"], "job_id": r["job_id"], "employer": r["employer_name"],
            "employer_id": r["employer_id"], "start": r["work_start"], "end": r["work_end"],
            "wage": wage_text(r["budget"], r["budget_unit"]),
        } for _, _, r in spans]
        workers.append({
            **dict(p), "id": wid, "days": days, "missing": missing,
            "complete": not missing, "ready": not missing and p["bpjs_status"] == "belum",
            "age": age_on(p["birth_date"], end), "engagements": engagements,
            "employers": len({e["employer_id"] for e in engagements}),
            "first_day": merged[0][0], "last_day": merged[-1][1],
        })
    workers.sort(key=lambda w: (not w["ready"], w["name"].lower()))
    return workers, summarize(workers, start, end)


def summarize(workers, start, end):
    def group(key):
        out = {}
        for w in workers:
            g_ = out.setdefault(w[key] or "—", {"name": w[key] or "—", "workers": 0, "days": 0, "ready": 0})
            g_["workers"] += 1
            g_["days"] += w["days"]
            g_["ready"] += w["ready"]
        return sorted(out.values(), key=lambda x: (-x["workers"], x["name"]))
    by_gender = {"L": 0, "P": 0, "": 0}
    for w in workers:
        by_gender[w["gender"] if w["gender"] in GENDERS else ""] += 1
    employer_ids = {e["employer_id"] for w in workers for e in w["engagements"]}
    return {
        "start": start, "end": end, "period_days": (end - start).days + 1,
        "workers": len(workers),
        "days": sum(w["days"] for w in workers),
        "ready": sum(w["ready"] for w in workers),
        "incomplete": sum(not w["complete"] for w in workers),
        "no_consent": sum("persetujuan pekerja" in w["missing"] for w in workers),
        "submitted": sum(w["bpjs_status"] == "diajukan" for w in workers),
        "registered": sum(w["bpjs_status"] == "terdaftar" for w in workers),
        "employers": len(employer_ids),
        "by_category": group("category"),
        "by_city": group("city"),
        "by_gender": by_gender,
    }


def bpjs_filters():
    start, end = period_from_args(request.args if request.method == "GET" else request.form)
    src = request.args if request.method == "GET" else request.form
    category = src.get("category", "") if src.get("category", "") in categories(False) else ""
    bpjs = src.get("bpjs", "") if src.get("bpjs", "") in BPJS_STATUS_LABELS else ""
    return start, end, category, src.get("city", "").strip(), bpjs


@app.route("/admin/bpjs")
@admin_required
def admin_bpjs():
    start, end, category, city, bpjs = bpjs_filters()
    workers, s = bpjs_report(start, end, category, city, bpjs)
    return render_template("admin/bpjs.html", workers=workers, s=s, category=category, city=city,
                           bpjs=bpjs, presets=period_presets())


@app.route("/admin/bpjs/mark-submitted", methods=["POST"])
@admin_required
def admin_bpjs_mark():
    start, end, category, city, bpjs = bpjs_filters()
    workers, _ = bpjs_report(start, end, category, city, bpjs)
    ready = [w["id"] for w in workers if w["ready"]]
    for wid in ready:
        execute("""UPDATE worker_profiles SET bpjs_status = 'diajukan', bpjs_submitted_at = ?
                   WHERE user_id = ? AND bpjs_status = 'belum'""", (date.today().isoformat(), wid))
    flash(f"{len(ready)} pekerja ditandai 'Sudah diajukan' ke BPJS Ketenagakerjaan.", "success")
    return redirect(url_for("admin_bpjs", **{"from": start.isoformat(), "to": end.isoformat(),
                                             "category": category, "city": city}))


@app.route("/admin/bpjs/export.xlsx")
@admin_required
def admin_bpjs_export():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    start, end, category, city, bpjs = bpjs_filters()
    workers, s = bpjs_report(start, end, category, city, bpjs)
    period = f"{tgl(start)} s.d. {tgl(end)}"
    bold, head_fill = Font(bold=True), PatternFill("solid", fgColor="E4F3EE")

    def xl(v):  # teks berawalan '=' akan dianggap formula oleh Excel
        return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v

    def sheet(ws, title, header, rows, text_cols=()):
        ws.append([title]); ws["A1"].font = Font(bold=True, size=13)
        ws.append([f"Periode kerja: {period}"])
        ws.append([])
        ws.append(header)
        for c in ws[4]:
            c.font, c.fill = bold, head_fill
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for row in rows:
            ws.append([xl(v) for v in row])
        for idx in text_cols:  # NIK/KPJ/HP disimpan sebagai teks agar digit tidak berubah
            for cell in ws.iter_rows(min_row=5, min_col=idx, max_col=idx):
                cell[0].number_format = "@"
        for i, h in enumerate(header, 1):
            width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, width + 2), 50)
        ws.freeze_panes = "A5"

    def worker_row(n, w):
        return [
            n, w["nik"], w["name"], tgl(w["birth_date"]) if w["birth_date"] else "", GENDERS.get(w["gender"], ""),
            w["phone"], w["email"], w["address"], w["city"], w["category"],
            "; ".join(sorted({e["employer"] for e in w["engagements"]})),
            "; ".join(f"{tgl(e['start'])} – {tgl(e['end']) if e['end'] else 'sekarang'}" for e in w["engagements"]),
            w["days"], "; ".join(e["wage"] for e in w["engagements"]),
        ]
    base_header = ["No", "NIK", "Nama Lengkap", "Tanggal Lahir", "Jenis Kelamin", "No HP", "Email", "Alamat",
                   "Kota", "Jenis Pekerjaan", "Pemberi Kerja", "Periode Kerja", "Hari Kerja dalam Periode",
                   "Upah Disepakati"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Rekap"
    ws.append(["Laporan Tenaga Kerja Informal untuk Pendaftaran BPJS Ketenagakerjaan (Bukan Penerima Upah)"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Periode kerja: {period}"])
    ws.append([f"Dibuat: {tgl(date.today())} oleh {g.user['name']} (Andalan Kita)"])
    filters = ", ".join(x for x in [category and f"bidang {category}", city and f"kota {city}",
                                    bpjs and f"status {BPJS_STATUS_LABELS[bpjs]}"] if x)
    if filters:
        ws.append([xl(f"Filter: {filters}")])
    ws.append([])
    for label, val in [
        ("Jumlah tenaga kerja yang bekerja dalam periode", s["workers"]),
        ("Total hari kerja", s["days"]),
        ("Jumlah pemberi kerja", s["employers"]),
        ("Siap diajukan (data lengkap, sudah setuju, belum terdaftar)", s["ready"]),
        ("Data belum lengkap / belum ada persetujuan", s["incomplete"]),
        ("Sudah diajukan sebelumnya", s["submitted"]),
        ("Sudah terdaftar (punya KPJ)", s["registered"]),
        ("Laki-laki", s["by_gender"]["L"]), ("Perempuan", s["by_gender"]["P"]),
        ("Jenis kelamin belum diisi", s["by_gender"][""]),
    ]:
        ws.append([label, val])
    for title, rows in [("Per jenis pekerjaan", s["by_category"]), ("Per kota", s["by_city"])]:
        ws.append([])
        ws.append([title, "Pekerja", "Hari kerja", "Siap diajukan"])
        for c in ws[ws.max_row]:
            c.font, c.fill = bold, head_fill
        for r in rows:
            ws.append([xl(r["name"]), r["workers"], r["days"], r["ready"]])
    ws.column_dimensions["A"].width = 62
    for col in "BCD":
        ws.column_dimensions[col].width = 14

    ready = [w for w in workers if w["ready"]]
    sheet(wb.create_sheet("Siap Diajukan"),
          "Daftar tenaga kerja siap didaftarkan sebagai peserta BPU", base_header + ["Tanggal Persetujuan"],
          [worker_row(i, w) + [tgl(w["bpjs_consent_at"])] for i, w in enumerate(ready, 1)], text_cols=(2, 6))
    sheet(wb.create_sheet("Semua Pekerja"),
          "Semua tenaga kerja yang bekerja dalam periode",
          base_header + ["Status BPJS", "No KPJ", "Kekurangan Data"],
          [worker_row(i, w) + [BPJS_STATUS_LABELS.get(w["bpjs_status"], ""), w["bpjs_kpj"],
                               ", ".join(w["missing"])] for i, w in enumerate(workers, 1)],
          text_cols=(2, 6, 16))

    buf = io.BytesIO()
    wb.save(buf)
    name = f"andalankita-bpjs-bpu-{start.isoformat()}_{end.isoformat()}.xlsx"
    return Response(buf.getvalue(),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


# ------------------------------------------------------- iuran BPJS (BPU)
# Nilai bawaan mengikuti ketentuan iuran peserta Bukan Penerima Upah yang umum berlaku:
# JKK 1% dari penghasilan yang dilaporkan, JKM Rp6.800/bulan, JHT 2% (opsional),
# penghasilan minimum Rp1.000.000. Admin dapat mengubahnya di menu Iuran BPJS → Pengaturan
# bila BPJS Ketenagakerjaan menetapkan nilai lain.
IURAN_DEFAULTS = {
    "jkk_persen": "1",
    "jkm_nominal": "6800",
    "jht_persen": "2",
    "penghasilan_min": "1000000",
    "jatuh_tempo": "15",
}
PAY_METHODS = ["Aplikasi JMO", "Bank / ATM / m-banking", "Mitra (Indomaret, Alfamart, Kantor Pos)",
               "Kantor cabang BPJS Ketenagakerjaan", "Lainnya"]
PAYER_TYPES = {"employer": "Majikan / pemberi kerja", "worker": "Pekerja sendiri", "other": "Orang lain"}


def iuran_settings():
    cfg = dict(IURAN_DEFAULTS)
    for r in query("SELECT key, value FROM settings WHERE key IN ({})".format(
            ",".join("?" * len(IURAN_DEFAULTS))), list(IURAN_DEFAULTS)):
        cfg[r["key"]] = r["value"]
    return {
        "jkk_persen": float(cfg["jkk_persen"]),
        "jkm_nominal": int(cfg["jkm_nominal"]),
        "jht_persen": float(cfg["jht_persen"]),
        "penghasilan_min": int(cfg["penghasilan_min"]),
        "jatuh_tempo": int(cfg["jatuh_tempo"]),
    }


def hitung_iuran(income, with_jht, cfg=None):
    cfg = cfg or iuran_settings()
    income = max(int(income or 0), cfg["penghasilan_min"])
    jkk = int(round(income * cfg["jkk_persen"] / 100))
    jkm = cfg["jkm_nominal"]
    jht = int(round(income * cfg["jht_persen"] / 100)) if with_jht else 0
    return {"income": income, "jkk": jkk, "jkm": jkm, "jht": jht, "total": jkk + jkm + jht}


def ym(d):
    return f"{d.year:04d}-{d.month:02d}"


def ym_add(period, n):
    y, m = int(period[:4]), int(period[5:7])
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}"


def valid_ym(period):
    return isinstance(period, str) and len(period) == 7 and period[4] == "-" and \
        period[:4].isdigit() and period[5:].isdigit() and 1 <= int(period[5:]) <= 12


@app.template_filter("persen")
def persen(x):
    return f"{x:g}".replace(".", ",")


@app.template_filter("bulan")
def bulan(period):
    """'2026-12' -> 'Des 2026'."""
    return f"{MONTH_NAMES[int(period[5:7])]} {period[:4]}" if valid_ym(period or "") else "—"


def iuran_status(profile, paid=None):
    """Status kepesertaan pekerja untuk bulan berjalan.

    Iuran dibayar per bulan; bulan yang belum dibayar = BPJS tidak aktif pada bulan itu.
    """
    this = ym(date.today())
    cfg = iuran_settings()
    due = date.today().replace(day=min(cfg["jatuh_tempo"], 28))
    if profile is None or profile["bpjs_status"] != "terdaftar":
        return {"code": "unregistered", "label": "Belum terdaftar BPJS", "active": False,
                "this_month": this, "due": due, "next_unpaid": this}
    if paid is None:
        paid = {r["period"] for r in query("SELECT period FROM contributions WHERE worker_id = ?",
                                           (profile["user_id"],))}
    active = this in paid
    until = this
    while ym_add(until, 1) in paid:
        until = ym_add(until, 1)
    next_unpaid = ym_add(until, 1) if active else this
    if active:
        return {"code": "active", "label": f"Aktif s.d. {bulan(until)}", "active": True, "until": until,
                "this_month": this, "due": due, "next_unpaid": next_unpaid}
    return {"code": "inactive", "label": f"Tidak aktif — iuran {bulan(this)} belum dibayar", "active": False,
            "this_month": this, "due": due, "next_unpaid": next_unpaid,
            "last_paid": max(paid) if paid else None}


def can_pay_for(worker_id):
    """Majikan boleh membayar untuk pekerja yang pernah ia terima; pekerja untuk dirinya; admin untuk siapa saja."""
    if g.user["role"] == "admin":
        return True
    if g.user["role"] == "worker":
        return g.user["id"] == worker_id
    return query("""SELECT 1 FROM applications a JOIN jobs j ON j.id = a.job_id
                    WHERE a.worker_id = ? AND j.employer_id = ? AND a.status = 'accepted'""",
                 (worker_id, g.user["id"]), one=True) is not None


def worker_with_profile(worker_id):
    return query("""SELECT u.id, u.name, u.phone, u.city, p.* FROM users u
                    JOIN worker_profiles p ON p.user_id = u.id WHERE u.id = ?""", (worker_id,), one=True)


@app.route("/iuran")
@login_required
def iuran():
    if g.user["role"] == "admin":
        return redirect(url_for("admin_iuran"))
    cfg = iuran_settings()
    if g.user["role"] == "worker":
        p = worker_with_profile(g.user["id"])
        history = query("""SELECT * FROM contributions WHERE worker_id = ? ORDER BY period DESC""", (g.user["id"],))
        return render_template("iuran_worker.html", p=p, st=iuran_status(p), history=history,
                               calc=hitung_iuran(p["bpjs_income"], p["bpjs_jht"], cfg), cfg=cfg)
    # majikan: pekerja yang pernah diterima di lowongannya
    workers = query(
        """SELECT u.id, u.name, u.phone, u.city, p.*, MAX(a.work_start) AS last_start,
                  SUM(a.work_end = '' OR a.work_end >= date('now')) AS ongoing
           FROM applications a JOIN jobs j ON j.id = a.job_id JOIN users u ON u.id = a.worker_id
           JOIN worker_profiles p ON p.user_id = u.id
           WHERE j.employer_id = ? AND a.status = 'accepted'
           GROUP BY u.id ORDER BY ongoing DESC, last_start DESC""", (g.user["id"],))
    rows = [{"w": w, "st": iuran_status(w), "calc": hitung_iuran(w["bpjs_income"], w["bpjs_jht"], cfg)}
            for w in workers]
    paid_by_me = query(
        """SELECT c.*, u.name AS worker_name FROM contributions c JOIN users u ON u.id = c.worker_id
           WHERE c.payer_id = ? ORDER BY c.period DESC, c.id DESC LIMIT 24""", (g.user["id"],))
    return render_template("iuran_employer.html", rows=rows, paid_by_me=paid_by_me, cfg=cfg)


@app.route("/iuran/bayar/<int:worker_id>", methods=["GET", "POST"])
@login_required
def iuran_bayar(worker_id):
    p = worker_with_profile(worker_id)
    if p is None:
        abort(404)
    if not can_pay_for(worker_id):
        abort(403)
    is_admin = g.user["role"] == "admin"
    back = url_for("admin_iuran") if is_admin else url_for("iuran")
    if p["bpjs_status"] != "terdaftar" or not p["bpjs_kpj"]:
        flash(f"{p['name']} belum terdaftar sebagai peserta BPJS Ketenagakerjaan (belum punya nomor KPJ). "
              "Iuran baru bisa dibayar setelah terdaftar.", "warning")
        return redirect(back)
    cfg = iuran_settings()
    calc = hitung_iuran(p["bpjs_income"], p["bpjs_jht"], cfg)
    paid = {r["period"] for r in query("SELECT period FROM contributions WHERE worker_id = ?", (worker_id,))}
    st = iuran_status(p, paid)
    this = ym(date.today())
    # pilihan bulan mulai: bulan ini s.d. 11 bulan ke depan; admin juga boleh mencatat 12 bulan ke belakang
    months = [ym_add(this, i) for i in range(-12 if is_admin else 0, 12)]

    if request.method == "POST":
        f = request.form
        start = f.get("start", "")
        count = min(max(to_int(f.get("count"), 1), 1), 12)
        method = f.get("method", "")
        reference = f.get("reference", "").strip()[:60]
        paid_on = parse_date(f.get("paid_on"))
        errors = []
        if start not in months:
            errors.append("Bulan mulai tidak valid.")
        if method not in PAY_METHODS:
            errors.append("Pilih cara pembayaran.")
        if not reference:
            errors.append("Isi nomor referensi / kode bayar dari bukti pembayaran.")
        if paid_on is None or paid_on > date.today():
            errors.append("Tanggal bayar tidak valid.")
        if is_admin:
            payer_type = f.get("payer_type", "")
            payer_name = f.get("payer_name", "").strip()[:100]
            if payer_type not in PAYER_TYPES:
                errors.append("Pilih siapa yang membayar.")
            if payer_type == "worker":
                payer_name = p["name"]
            if not payer_name:
                errors.append("Isi nama pembayar.")
            payer_id = worker_id if payer_type == "worker" else None
        else:
            payer_type = "worker" if g.user["role"] == "worker" else "employer"
            payer_name, payer_id = g.user["name"], g.user["id"]
        periods = [ym_add(start, i) for i in range(count)] if start in months else []
        dup = [x for x in periods if x in paid]
        if dup:
            errors.append("Iuran bulan " + ", ".join(bulan(x) for x in dup) + " sudah tercatat dibayar.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("iuran_bayar.html", p=p, calc=calc, cfg=cfg, months=months, st=st,
                                   form=f, is_admin=is_admin), 400
        for period in periods:
            execute(
                """INSERT INTO contributions (worker_id, period, income, jkk, jkm, jht, amount, payer_type, payer_id,
                                             payer_name, method, reference, paid_on, recorded_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (worker_id, period, calc["income"], calc["jkk"], calc["jkm"], calc["jht"], calc["total"],
                 payer_type, payer_id, payer_name, method, reference, paid_on.isoformat(), g.user["id"]))
        flash(f"Pembayaran iuran {p['name']} untuk {count} bulan ({bulan(periods[0])}"
              f"{' – ' + bulan(periods[-1]) if count > 1 else ''}) tercatat, total {rupiah(calc['total'] * count)}.",
              "success")
        return redirect(request.form.get("next") if is_admin and request.form.get("next", "").startswith("/admin/")
                        else back)
    default_start = st["next_unpaid"] if st["next_unpaid"] in months else this
    return render_template("iuran_bayar.html", p=p, calc=calc, cfg=cfg, months=months, st=st, is_admin=is_admin,
                           form={"start": request.args.get("start", default_start), "count": "1",
                                 "paid_on": date.today().isoformat(), "payer_type": request.args.get("payer_type", "")})


@app.route("/admin/iuran")
@admin_required
def admin_iuran():
    this = ym(date.today())
    period = request.args.get("bulan", this)
    if not valid_ym(period):
        period = this
    cfg = iuran_settings()
    workers = query(
        """SELECT u.id, u.name, u.phone, u.city, u.active, p.* FROM users u
           JOIN worker_profiles p ON p.user_id = u.id
           WHERE p.bpjs_status = 'terdaftar' ORDER BY u.name""")
    pays = {r["worker_id"]: r for r in query("SELECT * FROM contributions WHERE period = ?", (period,))}
    rows = [{"w": w, "pay": pays.get(w["id"]),
             "calc": hitung_iuran(w["bpjs_income"], w["bpjs_jht"], cfg)} for w in workers]
    # pembayaran untuk pekerja yang sekarang tidak berstatus 'terdaftar' tetap ikut dihitung
    total = sum(r["amount"] for r in pays.values())
    by_payer = {k: {"label": v, "n": 0, "total": 0} for k, v in PAYER_TYPES.items()}
    for r in pays.values():
        by_payer[r["payer_type"]]["n"] += 1
        by_payer[r["payer_type"]]["total"] += r["amount"]
    show = request.args.get("tampil", "")
    if show == "belum":
        rows = [r for r in rows if not r["pay"]]
    elif show == "sudah":
        rows = [r for r in rows if r["pay"]]
    summary = {
        "registered": len(workers),
        "active": sum(1 for w in workers if w["id"] in pays),
        "total": total,
        "by_payer": list(by_payer.values()),
    }
    summary["inactive"] = summary["registered"] - summary["active"]
    trend = []
    for i in range(-5, 1):
        m = ym_add(period, i)
        r = query("SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total FROM contributions WHERE period = ?",
                  (m,), one=True)
        trend.append({"period": m, "n": r["n"], "total": r["total"]})
    trend_max = max([t["total"] for t in trend] + [1])
    return render_template("admin/iuran.html", rows=rows, s=summary, period=period, show=show, cfg=cfg,
                           prev=ym_add(period, -1), next=ym_add(period, 1), trend=trend, trend_max=trend_max,
                           this=this)


@app.route("/admin/iuran/export.xlsx")
@admin_required
def admin_iuran_export():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    period = request.args.get("bulan", ym(date.today()))
    if not valid_ym(period):
        abort(400)
    cfg = iuran_settings()
    workers = query("""SELECT u.id, u.name, u.phone, u.city, p.* FROM users u JOIN worker_profiles p
                       ON p.user_id = u.id WHERE p.bpjs_status = 'terdaftar' ORDER BY u.name""")
    pays = {r["worker_id"]: r for r in query("SELECT * FROM contributions WHERE period = ?", (period,))}
    wb = Workbook()
    ws = wb.active
    ws.title = "Iuran " + period
    ws.append([f"Rekap iuran BPJS Ketenagakerjaan (BPU) — {bulan(period)}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Dibuat {tgl(date.today())} · aktif {sum(w['id'] in pays for w in workers)} dari {len(workers)} peserta"])
    ws.append([])
    header = ["No", "Nama", "NIK", "No KPJ", "No HP", "Kota", "Penghasilan dilaporkan", "Program", "JKK", "JKM",
              "JHT", "Total iuran", "Status bulan ini", "Dibayar oleh", "Jenis pembayar", "Cara bayar",
              "No referensi", "Tanggal bayar"]
    ws.append(header)
    for c in ws[4]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E4F3EE")
    for i, w in enumerate(workers, 1):
        pay = pays.get(w["id"])
        calc = hitung_iuran(w["bpjs_income"], w["bpjs_jht"], cfg)
        src = pay or calc
        vals = [i, w["name"], w["nik"], w["bpjs_kpj"], w["phone"], w["city"], src["income"],
                "JKK + JKM + JHT" if (pay["jht"] if pay else w["bpjs_jht"]) else "JKK + JKM",
                src["jkk"], src["jkm"], src["jht"], pay["amount"] if pay else calc["total"],
                "Aktif (lunas)" if pay else "Tidak aktif (belum bayar)",
                pay["payer_name"] if pay else "", PAYER_TYPES[pay["payer_type"]] if pay else "",
                pay["method"] if pay else "", pay["reference"] if pay else "", tgl(pay["paid_on"]) if pay else ""]
        ws.append(["'" + v if isinstance(v, str) and v[:1] in "=+-@" else v for v in vals])
        for col in (3, 4, 5, 17):
            ws.cell(row=ws.max_row, column=col).number_format = "@"
        for col in (7, 9, 10, 11, 12):
            ws.cell(row=ws.max_row, column=col).number_format = '#,##0'
    for col, width in zip("ABCDEFGHIJKLMNOPQR", [5, 24, 19, 15, 15, 12, 14, 16, 10, 10, 10, 12, 24, 22, 22, 26, 18, 14]):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "C5"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=andalankita-iuran-bpjs-{period}.xlsx"})


@app.route("/admin/iuran/<int:cid>/hapus", methods=["POST"])
@admin_required
def admin_iuran_delete(cid):
    row = query("SELECT c.*, u.name FROM contributions c JOIN users u ON u.id = c.worker_id WHERE c.id = ?",
                (cid,), one=True)
    if row is None:
        abort(404)
    execute("DELETE FROM contributions WHERE id = ?", (cid,))
    flash(f"Catatan iuran {row['name']} bulan {bulan(row['period'])} dihapus.", "success")
    return back_to("admin_iuran", bulan=row["period"])


@app.route("/admin/iuran/pengaturan", methods=["GET", "POST"])
@admin_required
def admin_iuran_settings():
    if request.method == "POST":
        f = request.form
        errors, vals = [], {}
        try:
            vals["jkk_persen"] = float(f.get("jkk_persen", "").replace(",", "."))
            vals["jht_persen"] = float(f.get("jht_persen", "").replace(",", "."))
            if not (0 <= vals["jkk_persen"] <= 10 and 0 <= vals["jht_persen"] <= 10):
                raise ValueError
        except ValueError:
            errors.append("Persentase JKK/JHT harus angka antara 0 dan 10.")
        vals["jkm_nominal"] = to_int(f.get("jkm_nominal"), -1)
        vals["penghasilan_min"] = to_int(f.get("penghasilan_min"), -1)
        vals["jatuh_tempo"] = to_int(f.get("jatuh_tempo"), -1)
        if vals["jkm_nominal"] < 0 or vals["penghasilan_min"] <= 0:
            errors.append("Nominal JKM dan penghasilan minimum harus diisi.")
        if not 1 <= vals["jatuh_tempo"] <= 28:
            errors.append("Tanggal jatuh tempo antara 1 dan 28.")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            for k, v in vals.items():
                execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (k, str(v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)))
            flash("Pengaturan iuran disimpan. Berlaku untuk pembayaran berikutnya; catatan lama tidak berubah.", "success")
        return redirect(url_for("admin_iuran_settings"))
    cfg = iuran_settings()
    return render_template("admin/iuran_settings.html", cfg=cfg, defaults=IURAN_DEFAULTS,
                           example=hitung_iuran(cfg["penghasilan_min"], False, cfg),
                           example_jht=hitung_iuran(cfg["penghasilan_min"], True, cfg))


# ------------------------------------------------------ jenis pekerjaan
def category_usage():
    """Jumlah pekerja & lowongan per nama jenis pekerjaan."""
    usage = {}
    for r in query("SELECT category, COUNT(*) AS n FROM worker_profiles GROUP BY category"):
        usage.setdefault(r["category"], {"workers": 0, "jobs": 0, "jobs_open": 0})["workers"] = r["n"]
    for r in query("SELECT category, COUNT(*) AS n, SUM(status = 'open') AS n_open FROM jobs GROUP BY category"):
        u = usage.setdefault(r["category"], {"workers": 0, "jobs": 0, "jobs_open": 0})
        u["jobs"], u["jobs_open"] = r["n"], r["n_open"] or 0
    return usage


def clean_category_name(value):
    return " ".join((value or "").split())[:60]


@app.route("/admin/kategori", methods=["GET", "POST"])
@admin_required
def admin_categories():
    if request.method == "POST":  # tambah baru
        name = clean_category_name(request.form.get("name"))
        desc = request.form.get("description", "").strip()[:200]
        if len(name) < 3:
            flash("Nama jenis pekerjaan minimal 3 huruf.", "error")
        elif query("SELECT 1 FROM job_categories WHERE name = ?", (name,), one=True):
            flash(f"Jenis pekerjaan \"{name}\" sudah ada.", "error")
        else:
            execute("""INSERT INTO job_categories (name, description, sort_order)
                       VALUES (?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 10 FROM job_categories))""",
                    (name, desc))
            flash(f"Jenis pekerjaan \"{name}\" ditambahkan.", "success")
        return redirect(url_for("admin_categories"))
    usage = category_usage()
    rows = [dict(r, **usage.get(r["name"], {"workers": 0, "jobs": 0, "jobs_open": 0}))
            for r in query("SELECT * FROM job_categories ORDER BY sort_order, name")]
    return render_template("admin/categories.html", rows=rows)


def get_category(cat_id):
    row = query("SELECT * FROM job_categories WHERE id = ?", (cat_id,), one=True)
    if row is None:
        abort(404)
    return row


@app.route("/admin/kategori/<int:cat_id>", methods=["POST"])
@admin_required
def admin_category_update(cat_id):
    cat = get_category(cat_id)
    name = clean_category_name(request.form.get("name"))
    desc = request.form.get("description", "").strip()[:200]
    if len(name) < 3:
        flash("Nama jenis pekerjaan minimal 3 huruf.", "error")
        return redirect(url_for("admin_categories"))
    if query("SELECT 1 FROM job_categories WHERE name = ? AND id != ?", (name, cat_id), one=True):
        flash(f"Jenis pekerjaan \"{name}\" sudah ada.", "error")
        return redirect(url_for("admin_categories"))
    db = get_db()
    with db:  # satu transaksi: ganti nama + perbarui semua data yang memakainya
        db.execute("UPDATE job_categories SET name = ?, description = ? WHERE id = ?", (name, desc, cat_id))
        if name != cat["name"]:
            n_w = db.execute("UPDATE worker_profiles SET category = ? WHERE category = ?", (name, cat["name"])).rowcount
            n_j = db.execute("UPDATE jobs SET category = ? WHERE category = ?", (name, cat["name"])).rowcount
    if name != cat["name"]:
        flash(f"\"{cat['name']}\" diganti menjadi \"{name}\" — {n_w} pekerja dan {n_j} lowongan ikut diperbarui.", "success")
    else:
        flash("Jenis pekerjaan disimpan.", "success")
    return redirect(url_for("admin_categories"))


@app.route("/admin/kategori/<int:cat_id>/toggle", methods=["POST"])
@admin_required
def admin_category_toggle(cat_id):
    cat = get_category(cat_id)
    if cat["active"] and query("SELECT COUNT(*) AS n FROM job_categories WHERE active = 1", one=True)["n"] <= 1:
        flash("Minimal harus ada satu jenis pekerjaan yang aktif.", "warning")
    else:
        execute("UPDATE job_categories SET active = ? WHERE id = ?", (0 if cat["active"] else 1, cat_id))
        flash(f"\"{cat['name']}\" " + ("disembunyikan dari pilihan. Data lama tetap memakai jenis ini."
                                       if cat["active"] else "ditampilkan kembali."), "success")
    return redirect(url_for("admin_categories"))


@app.route("/admin/kategori/<int:cat_id>/pindah/<direction>", methods=["POST"])
@admin_required
def admin_category_move(cat_id, direction):
    if direction not in ("atas", "bawah"):
        abort(404)
    get_category(cat_id)
    ids = [r["id"] for r in query("SELECT id FROM job_categories ORDER BY sort_order, name")]
    i = ids.index(cat_id)
    j = i - 1 if direction == "atas" else i + 1
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
        db = get_db()
        with db:
            for pos, cid in enumerate(ids, 1):
                db.execute("UPDATE job_categories SET sort_order = ? WHERE id = ?", (pos * 10, cid))
    return redirect(url_for("admin_categories") + f"#kat-{cat_id}")


@app.route("/admin/kategori/<int:cat_id>/hapus", methods=["POST"])
@admin_required
def admin_category_delete(cat_id):
    cat = get_category(cat_id)
    u = category_usage().get(cat["name"])
    if u and (u["workers"] or u["jobs"]):
        flash(f"\"{cat['name']}\" masih dipakai {u['workers']} pekerja dan {u['jobs']} lowongan, jadi tidak bisa dihapus. "
              "Sembunyikan saja, atau ganti namanya.", "warning")
    elif cat["active"] and query("SELECT COUNT(*) AS n FROM job_categories WHERE active = 1", one=True)["n"] <= 1:
        flash("Minimal harus ada satu jenis pekerjaan yang aktif.", "warning")
    else:
        execute("DELETE FROM job_categories WHERE id = ?", (cat_id,))
        flash(f"Jenis pekerjaan \"{cat['name']}\" dihapus.", "success")
    return redirect(url_for("admin_categories"))


# ------------------------------------------------------------------ errors
@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def http_error(err):
    messages = {
        400: "Permintaan tidak valid.",
        403: "Anda tidak punya akses ke halaman ini.",
        404: "Halaman tidak ditemukan.",
    }
    desc = err.description if err.code == 400 and isinstance(err.description, str) else messages[err.code]
    return render_template("error.html", code=err.code, message=desc), err.code


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    app.run(host="127.0.0.1", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
