#!/bin/bash
# Pasang / perbarui Andalan Kita di PythonAnywhere.
#
# Jalankan di "Bash console" PythonAnywhere:
#   bash <(curl -fsSL https://raw.githubusercontent.com/tathitsa/trustme/main/deploy/pythonanywhere.sh)
# atau, bila kode sudah ada:
#   bash ~/trustme/deploy/pythonanywhere.sh
#
# Aman dijalankan berulang kali: yang kedua dan seterusnya hanya mengambil kode terbaru,
# memasang dependensi, lalu me-reload web app. Database (trustme.db) tidak disentuh.
set -euo pipefail

REPO="${TRUSTME_REPO:-https://github.com/tathitsa/trustme.git}"
APP_DIR="${TRUSTME_DIR:-$HOME/trustme}"
PYTHON="${TRUSTME_PYTHON:-python3.10}"

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

say "Mengambil kode ke $APP_DIR"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" pull --ff-only
else
  git clone "$REPO" "$APP_DIR"
fi
cd "$APP_DIR"

say "Menyiapkan virtualenv (.venv) dengan $PYTHON"
if [ ! -x .venv/bin/python ]; then
  "$PYTHON" -m venv .venv
fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

say "Menyiapkan database (tabel baru/migrasi bila ada)"
.venv/bin/python -c "import app; print('Database:', app.DATABASE)"

# File WSGI dibuat PythonAnywhere saat web app dibuat di tab "Web" (Manual configuration).
WSGI_GLOB="${TRUSTME_WSGI_GLOB:-/var/www/*_pythonanywhere_com_wsgi.py}"
WSGI_FILE="$(ls $WSGI_GLOB 2>/dev/null | head -n 1 || true)"
if [ -n "$WSGI_FILE" ]; then
  if ! grep -qE "TrustMe|Andalan Kita" "$WSGI_FILE"; then
    cp "$WSGI_FILE" "$WSGI_FILE.bak"
    say "Menulis $WSGI_FILE (cadangan: $WSGI_FILE.bak)"
    cat > "$WSGI_FILE" <<EOF
# Andalan Kita — dibuat oleh deploy/pythonanywhere.sh
import os
import sys

APP_DIR = "$APP_DIR"
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

os.environ.setdefault("TRUSTME_SECURE_COOKIES", "1")  # situs diakses lewat HTTPS

from app import app as application  # noqa: E402
EOF
  fi
  say "Me-reload web app"
  touch "$WSGI_FILE"
else
  say "File WSGI belum ada — buat web app dulu di tab Web (Manual configuration), lalu jalankan skrip ini lagi."
fi

ADMINS="$(.venv/bin/python - <<'PY'
import sqlite3, app
con = sqlite3.connect(app.DATABASE)
print(con.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0])
PY
)"
if [ "$ADMINS" = "0" ]; then
  say "Belum ada akun admin — buat sekarang"
  .venv/bin/flask --app app create-admin
fi

say "Selesai."
echo "Pengaturan tab Web yang diperlukan (sekali saja):"
echo "  Source code : $APP_DIR"
echo "  Virtualenv  : $APP_DIR/.venv"
echo "  Static files: URL /static/  ->  $APP_DIR/static"
echo "  Force HTTPS : Enabled"
