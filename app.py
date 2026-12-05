"""TrustMe — mempertemukan pencari tukang/pekerja informal dengan pekerja yang butuh kerja."""
import csv
import io
import os
import secrets
import sqlite3
from datetime import date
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

CATEGORIES = [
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
RATE_UNITS = ["per hari", "per jam", "per bulan", "per proyek"]
ROLE_LABELS = {"employer": "Pencari Tukang", "worker": "Pekerja / Tukang", "admin": "Administrator"}
PUBLIC_ROLES = ("employer", "worker")  # peran yang boleh dipilih saat daftar mandiri
APP_STATUS_LABELS = {"pending": "Menunggu", "accepted": "Diterima", "rejected": "Ditolak"}
JOB_STATUS_LABELS = {"open": "Dibuka", "closed": "Ditutup"}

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
    finally:
        db.close()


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
        "CATEGORIES": CATEGORIES,
        "RATE_UNITS": RATE_UNITS,
        "APP_STATUS_LABELS": APP_STATUS_LABELS,
        "JOB_STATUS_LABELS": JOB_STATUS_LABELS,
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
            errors.append("Pilih peran: Pencari Tukang atau Pekerja.")
        if role == "worker" and category not in CATEGORIES:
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
        return render_template("employer_dashboard.html", jobs=jobs, stats=stats)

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
    return render_template("worker_dashboard.html", profile=profile, apps=apps, recommended=recommended)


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
    if category in CATEGORIES:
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


def job_form_data(form):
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
    if data["category"] not in CATEGORIES:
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
        data, errors = job_form_data(request.form)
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
    flash("Pelamar diterima. Kontak pekerja kini terlihat — silakan hubungi."
          if status == "accepted" else "Pelamar ditolak.", "success")
    return redirect(url_for("job_detail", job_id=row["job_id"]))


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
    if category in CATEGORIES:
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
        execute("UPDATE users SET name=?, phone=?, city=? WHERE id=?", (name, phone, city, uid))
        if is_worker:
            category = f.get("category") if f.get("category") in CATEGORIES else "Lainnya"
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
           for c in CATEGORIES}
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
    categories = sorted(cat.values(), key=lambda c: (-(c["workers"] + c["jobs"]), c["category"]))
    cat_max = max([max(c["workers"], c["jobs"]) for c in categories] + [1])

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
        "admin/report.html", s=summary, categories=categories, cat_max=cat_max, cities=cities,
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
    if q:
        sql += " AND (u.name LIKE ? OR u.email LIKE ? OR u.phone LIKE ? OR u.city LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY u.created_at DESC, u.id DESC"
    rows, pg = paginate(sql, args)
    return render_template("admin/users.html", users=rows, pg=pg, role=role, status=status, q=q)


def user_form_errors(f, user_id=None):
    errors = []
    if not all(f.get(k, "").strip() for k in ("name", "email", "phone", "city")):
        errors.append("Nama, email, nomor HP, dan kota wajib diisi.")
    email = f.get("email", "").strip().lower()
    if "@" not in email:
        errors.append("Format email tidak valid.")
    elif query("SELECT 1 FROM users WHERE email = ? AND id != ?", (email, user_id or 0), one=True):
        errors.append("Email sudah dipakai akun lain.")
    return errors


def save_worker_profile(uid, f):
    category = f.get("category") if f.get("category") in CATEGORIES else "Lainnya"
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
        errors = user_form_errors(f)
        role = f.get("role", "")
        if role not in ROLE_LABELS:
            errors.append("Pilih peran pengguna.")
        if len(f.get("password", "")) < 6:
            errors.append("Kata sandi minimal 6 karakter.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/user_new.html", form=f), 400
        uid = execute(
            "INSERT INTO users (name, email, phone, city, role, password_hash) VALUES (?,?,?,?,?,?)",
            (f["name"].strip(), f["email"].strip().lower(), f["phone"].strip(), f["city"].strip(), role,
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
        errors = user_form_errors(f, user_id)
        if errors:
            for e in errors:
                flash(e, "error")
            return redirect(url_for("admin_user", user_id=user_id))
        execute("UPDATE users SET name=?, email=?, phone=?, city=? WHERE id=?",
                (f["name"].strip(), f["email"].strip().lower(), f["phone"].strip(), f["city"].strip(), user_id))
        if user["role"] == "worker":
            save_worker_profile(user_id, f)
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
    return render_template("admin/user_detail.html", user=user, profile=profile, jobs=jobs, apps=apps)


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
    if category in CATEGORIES:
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
        data, errors = job_form_data(request.form)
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
    filename = f"trustme-{kind}-{date.today().isoformat()}.csv"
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
