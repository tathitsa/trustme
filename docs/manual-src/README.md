# Sumber user manual

`majikan.html`, `pekerja.html`, dan `admin.html` dicetak ke PDF A4 dengan Chrome (Playwright).
Screenshot di `img/` diambil otomatis dari server contoh (data dari `seed.py`).

```bash
# 1. server contoh dengan database terpisah (port 5070)
TRUSTME_DB=/tmp/manual.db .venv/bin/python seed.py
TRUSTME_DB=/tmp/manual.db PORT=5070 .venv/bin/python app.py
# 2. di terminal lain (butuh: pip install playwright pypdf; Google Chrome terpasang)
python docs/manual-src/shots.py docs/manual-src/img
python docs/manual-src/build.py docs
```
