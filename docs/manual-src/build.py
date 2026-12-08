"""Cetak manual HTML ke PDF A4 dengan Chrome (Playwright)."""
import os
import sys
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

SRC = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
DOCS = [
    ("majikan.html", "Panduan-Majikan-AndalanKita.pdf", "Panduan Majikan"),
    ("pekerja.html", "Panduan-PencariKerja-AndalanKita.pdf", "Panduan Pencari Kerja"),
    ("admin.html", "Panduan-Admin-AndalanKita.pdf", "Panduan Admin"),
]
FOOTER = ('<div style="width:100%;font-size:8px;color:#888;padding:0 15mm;display:flex;justify-content:space-between;'
          'font-family:Helvetica,Arial,sans-serif"><span>Andalan Kita · {title}</span>'
          '<span>Halaman <span class="pageNumber"></span> dari <span class="totalPages"></span></span></div>')

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page()
    for html, pdf, title in DOCS:
        page.goto("file://" + os.path.join(SRC, html))
        page.wait_for_load_state("networkidle")
        out = os.path.join(OUT, pdf)
        page.pdf(path=out, format="A4", print_background=True, prefer_css_page_size=True,
                 display_header_footer=True, header_template="<div></div>",
                 footer_template=FOOTER.format(title=title),
                 margin={"top": "16mm", "bottom": "18mm", "left": "15mm", "right": "15mm"})
        print(pdf, len(PdfReader(out).pages), "halaman", round(os.path.getsize(out) / 1024), "KB")
    browser.close()
