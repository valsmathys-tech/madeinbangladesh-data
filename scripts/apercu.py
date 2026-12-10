"""Captures d'écran du site construit (servi sur localhost:8000), pour relecture."""
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path("_apercu")
OUT.mkdir(exist_ok=True)
arts = sorted(Path("_site/articles").glob("*.html"))
pages = [("accueil", "index.html"), ("donnees", "donnees.html")] + [(f"article-{i + 1}", f"articles/{a.name}") for i, a in enumerate(arts[:3])]
with sync_playwright() as p:
    b = p.chromium.launch()
    for width, tag in ((1440, "ordi"), (390, "mobile")):
        pg = b.new_page(viewport={"width": width, "height": 900}, device_scale_factor=1)
        for name, url in pages:
            if tag == "mobile" and name == "donnees":
                continue
            pg.goto(f"http://localhost:8000/{url}", wait_until="networkidle")
            pg.wait_for_timeout(1500)
            pg.screenshot(path=str(OUT / f"{name}-{tag}.png"), full_page=True)
            print("capture", name, tag)
        pg.close()
    b.close()
