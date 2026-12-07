"""Ambil screenshot Andalan Kita (server contoh di port 5060) untuk user manual."""
import os
import sys
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5070"
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
VW = 1000


def shot(page, name, selector=None, top=0, height=None, pad=8):
    path = os.path.join(OUT, name + ".png")
    if selector:
        box = page.locator(selector).first.bounding_box()
        y0 = box["y"] - pad
        h = height or box["height"] + 2 * pad
        page.screenshot(path=path, clip={"x": 0, "y": max(0, y0), "width": VW, "height": h}, full_page=True)
    else:
        page.screenshot(path=path, clip={"x": 0, "y": top, "width": VW, "height": height}, full_page=True)
    print("ok", name)


def region(page, first_sel, last_sel, pad=10):
    """Potongan halaman dari elemen pertama sampai elemen terakhir."""
    a = page.locator(first_sel).first.bounding_box()
    b = page.locator(last_sel).first.bounding_box()
    return a["y"] - pad, (b["y"] + b["height"]) - a["y"] + 2 * pad


def login(ctx, email):
    p = ctx.new_page()
    p.goto(BASE + "/login")
    p.fill("input[name=email]", email)
    p.fill("input[name=password]", "demo123")
    p.click("button:has-text('Masuk')")
    p.wait_for_url(lambda u: "/login" not in u)
    return p


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)
    new = lambda: browser.new_context(viewport={"width": VW, "height": 900}, device_scale_factor=2, locale="id-ID")

    # --- tamu: daftar & login
    anon = new().new_page()
    anon.goto(BASE + "/register?role=employer")
    shot(anon, "daftar_majikan", ".auth-card")
    anon.goto(BASE + "/register?role=worker")
    anon.fill("input[name=name]", "Rudi Hartono")
    anon.fill("input[name=email]", "rudi@contoh.id")
    anon.fill("input[name=phone]", "081234567890")
    anon.fill("input[name=city]", "Kota Bandung")
    anon.select_option("select[name=category]", "Tukang Bangunan")
    shot(anon, "daftar_pekerja", ".auth-card")
    anon.goto(BASE + "/login")
    anon.fill("input[name=email]", "sari@demo.id")
    shot(anon, "login", ".auth-card")

    # --- majikan: dasbor & pasang lowongan
    sari = login(new(), "sari@demo.id")
    shot(sari, "m_dasbor", top=0, height=560)
    sari.goto(BASE + "/jobs/new")
    sari.fill("input[name=title]", "Pasang keramik teras depan")
    sari.select_option("select[name=category]", "Tukang Bangunan")
    sari.fill("input[name=start_date]", "2026-12-14")
    sari.fill("input[name=city]", "Kota Bandung")
    sari.fill("input[name=address]", "Kec. Coblong")
    sari.fill("input[name=budget]", "200000")
    sari.select_option("select[name=budget_unit]", "per hari")
    sari.fill("textarea[name=description]",
              "Pasang keramik 30x30 di teras ukuran 3x4 m. Bahan sudah tersedia. Perkiraan 3 hari kerja, jam 08.00–16.00.")
    shot(sari, "m_pasang_lowongan", ".panel")
    sari.click("button:has-text('Publikasikan')")
    sari.wait_for_url("**/jobs/*")
    job_url = sari.url

    sari.goto(BASE + "/workers?city=bandung")
    y, h = region(sari, ".page-head", ".cards")
    shot(sari, "m_cari_tukang", top=y, height=min(h, 520))

    # --- pekerja (Budi): dasbor, profil, cari & lamar
    budi = login(new(), "budi@demo.id")
    shot(budi, "p_dasbor", top=0, height=620)
    budi.goto(BASE + "/profile")
    y, h = region(budi, "h1", "label.check")
    shot(budi, "p_profil", top=y, height=h)
    y, h = region(budi, "#bpjs", "label.consent")
    shot(budi, "p_bpjs", top=y, height=h)
    budi.goto(BASE + "/jobs?category=Tukang+Bangunan&city=bandung")
    y, h = region(budi, ".page-head", ".cards")
    shot(budi, "p_cari_kerja", top=y, height=min(h, 480))
    budi.goto(job_url)
    budi.fill("textarea[name=message]", "Saya berpengalaman 8 tahun memasang keramik dan bisa mulai tanggal 14.")
    shot(budi, "p_lamar", ".detail")
    budi.click("button:has-text('Kirim lamaran')")
    budi.wait_for_load_state()

    # --- majikan: tinjau & terima pelamar
    sari.goto(job_url)
    shot(sari, "m_pelamar", ".applicant")
    sari.click(".applicant button:has-text('Terima')")
    sari.wait_for_load_state()
    y, h = region(sari, ".flashes", ".applicant")
    shot(sari, "m_diterima", top=y, height=h)

    # --- pekerja: lamaran saya (sudah diterima)
    budi.goto(BASE + "/my-applications")
    y, h = region(budi, ".page-head", ".table-wrap")
    shot(budi, "p_lamaran_saya", top=y, height=h)

    # --- iuran BPJS: majikan
    sari.goto(BASE + "/iuran")
    y, h = region(sari, ".page-head", ".table-wrap")
    shot(sari, "m_iuran", top=y, height=h)
    joko_pay = sari.locator("a:has-text('Bayar iuran')").first.get_attribute("href")
    sari.goto(BASE + joko_pay)
    sari.select_option("select[name=method]", "Aplikasi JMO")
    sari.fill("input[name=reference]", "JMO-20261207-001")
    sari.select_option("select[name=count]", "3")
    shot(sari, "m_bayar_iuran", ".detail")

    # --- iuran BPJS: pekerja (Joko, sudah terdaftar)
    joko = login(new(), "joko@demo.id")
    joko.goto(BASE + "/iuran")
    y, h = region(joko, ".page-head", ".detail")
    shot(joko, "p_iuran", top=y, height=h)
    # --- admin
    from datetime import date
    t = date.today()
    q_from = date(t.year, 3 * ((t.month - 1) // 3) + 1, 1).isoformat()
    adm = login(new(), "admin@demo.id")
    adm.goto(BASE + "/admin")
    y, h = region(adm, ".page-head", ".kpis")
    shot(adm, "a_laporan", top=0, height=y + h)
    adm.goto(BASE + f"/admin/bpjs?from={q_from}&to={t.isoformat()}")
    y, h = region(adm, ".page-head", ".kpis")
    shot(adm, "a_bpjs_atas", top=y, height=h)
    shot(adm, "a_bpjs_tabel", "section.panel:has(h2:has-text('Daftar tenaga kerja'))")
    dewi = adm.locator("a:has-text('Dewi Lestari')").first.get_attribute("href")
    adm.goto(BASE + dewi)
    a = adm.locator("h3:has-text('Data BPJS Ketenagakerjaan')").first.bounding_box()
    b = adm.locator("h3:has-text('Iuran BPJS')").first.bounding_box()
    shot(adm, "a_user_bpjs", top=a["y"] - 10, height=b["y"] - a["y"] + 4)
    y, h = region(adm, "h4:has-text('Data BPJS')", "small:has-text('Persetujuan berbagi data')")
    a2 = adm.locator("h4:has-text('Data BPJS')").first.bounding_box()
    path = os.path.join(OUT, "a_user_edit.png")
    adm.screenshot(path=path, full_page=True, clip={"x": a2["x"] - 26, "y": y, "width": 330, "height": h})
    print("ok a_user_edit")
    adm.goto(BASE + "/admin/users")
    y, h = region(adm, ".page-head", ".table-wrap")
    shot(adm, "a_pengguna", top=y, height=min(h, 470))
    adm.goto(BASE + "/admin/kategori")
    y, h = region(adm, ".page-head", ".table-wrap")
    shot(adm, "a_kategori", top=y, height=min(h, 520))
    adm.goto(BASE + "/admin/iuran")
    y, h = region(adm, ".page-head", ".report-grid")
    shot(adm, "a_iuran", top=y, height=min(h, 640))
    adm.goto(BASE + "/admin/iuran/pengaturan")
    shot(adm, "a_tarif", ".panel")
    browser.close()
