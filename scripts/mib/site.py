"""Construit Le Fil, le média de Made in Bangladesh, dans _site/ (publié par GitHub Pages).

Trois gestes, une seule page : Lire (les articles), Voir (les chiffres), Prouver (les sources).
Tout est bilingue : le français est affiché par défaut, l'anglais d'un clic.
"""
from __future__ import annotations

import csv
import html
import io
import re
import shutil
import unicodedata
import urllib.parse

from .common import DATA, ROOT, config, load

OUT = ROOT / "_site"
E = html.escape

MONTHS = {"fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
          "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}
DAYS = {"fr": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
        "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}
RUBRIQUES = {"travail": ("Travail", "Labour"), "commerce": ("Commerce", "Trade"), "usines": ("Usines", "Factories"),
             "europe": ("Europe", "Europe"), "politique": ("Politique", "Politics"), "matieres": ("Matières", "Materials"),
             "climat": ("Climat", "Climate"), "mode": ("Mode", "Fashion")}


def date_txt(iso: str | None, lang: str, weekday: bool = False) -> str:
    if not iso:
        return "—"
    import datetime as dt
    y, m, d = (int(x) for x in iso[:10].split("-"))
    wd = DAYS[lang][dt.date(y, m, d).weekday()] + " " if weekday else ""
    return f"{wd}{d} {MONTHS[lang][m - 1]} {y}" if lang == "fr" else f"{wd}{MONTHS[lang][m - 1]} {d}, {y}"


def T(fr: str, en: str) -> str:
    """Texte bilingue en ligne (déjà échappé)."""
    return f'<span class="l-fr">{fr}</span><span class="l-en" lang="en">{en}</span>'


def qx(t: str) -> str:
    """Exergue : guillemets ajoutés seulement si le texte n'en a pas déjà ; qui parle en petit."""
    t = (t or "").strip()
    if t[:1] in "«\"“":
        m = re.match(r"^(.*[»\"”])\s*(.*)$", t, re.S)
        q, who = (m.group(1), m.group(2)) if m else (t, "")
        return E(q) + (f'<span class="qwho">{E(who)}</span>' if who else "")
    return E(t)


def kv(val) -> str:
    """Grand chiffre : espace insécable avant l'unité, corps réduit si la valeur est longue."""
    t = E(str(val or "")).replace(" %", "\u00a0%").replace(" $", "\u00a0$").replace(" €", "\u00a0€")
    t = re.sub(r"(\d) (\d{3})", "\\1\u202f\\2", t)
    return f'<div class="v{" l" if len(t) > 6 else ""}">{t}</div>'


def TB(fr: str, en: str, tag: str = "div", cls: str = "") -> str:
    c = f" {cls}" if cls else ""
    return f'<{tag} class="l-fr{c}">{fr}</{tag}><{tag} class="l-en{c}" lang="en">{en}</{tag}>'


def slugify(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:60].rstrip("-") or "article"


CSS = r"""
:root{--ink:#141412;--paper:#EFECE5;--paper2:#E6E2D9;--green:#00643F;--red:#E20614;--grey:#76736b;--line:#c9c4b8;
--display:"snaga-unicase-display","Arial Rounded MT Bold","Helvetica Neue",Arial,sans-serif;
--sans:"neue-haas-grotesk-display","Neue Haas Grotesk Display Pro","Helvetica Neue",Helvetica,Arial,sans-serif}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.55 var(--sans);letter-spacing:.012em;font-feature-settings:"kern","liga"}
p,li,td,.c,.u,.meta{letter-spacing:.015em}
html:not(.en) .l-en{display:none!important}html.en .l-fr{display:none!important}
a{color:inherit;text-decoration-thickness:1px;text-underline-offset:.2em}
img{max-width:100%}
.wrap{max-width:1320px;margin:0 auto;padding:0 32px}
@media(max-width:700px){.wrap{padding:0 18px}}
.kick{font:500 12px/1.2 var(--sans);letter-spacing:.14em;text-transform:uppercase}
.kick .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--red);margin-right:8px;vertical-align:1px}
.meta{font-size:13px;color:var(--grey)}
.stitch{border:0;border-top:1.5px dashed var(--ink);margin:0;opacity:.85}
/* barre du haut */
.bar{border-bottom:1px solid var(--ink)}
.bar .wrap{display:flex;align-items:center;justify-content:space-between;gap:20px;height:52px}
.bar .brand{display:flex;align-items:center;gap:10px;text-decoration:none;font:500 12px var(--sans);letter-spacing:.14em;text-transform:uppercase}
.flag{width:22px;height:13px;background:var(--green);position:relative;display:inline-block}
.flag:after{content:"";position:absolute;width:8px;height:8px;border-radius:50%;background:var(--red);left:6px;top:2.5px}
.bar nav{display:flex;gap:22px;align-items:center}
.bar nav a{text-decoration:none;font:500 12px var(--sans);letter-spacing:.14em;text-transform:uppercase}
.bar nav a:hover{text-decoration:underline}
.lang{border:1px solid var(--ink);background:none;border-radius:999px;font:500 11px var(--sans);letter-spacing:.12em;padding:5px 10px;cursor:pointer;color:var(--ink)}
@media(max-width:820px){.bar nav a.opt{display:none}}
@media(max-width:560px){.bar nav a:not(.keep){display:none}.bar nav{gap:14px}}
html,body{overflow-x:hidden}
/* titre du média */
.mast{padding:34px 0 26px;text-align:center;border-bottom:1px solid var(--ink)}
.mast .name{font:400 clamp(96px,17vw,250px)/.82 var(--display);letter-spacing:-.02em;margin:0}
.mast .tag{font:400 clamp(17px,1.6vw,22px)/1.35 var(--sans);margin:18px auto 0;max-width:760px}
.mast .ed{display:flex;justify-content:space-between;margin-top:26px;font:500 12px var(--sans);letter-spacing:.14em;text-transform:uppercase}
/* sections Lire / Voir / Prouver */
.sec{padding:56px 0 30px}
.sechead{display:flex;align-items:baseline;gap:18px;margin-bottom:30px}
.sechead h2{font:400 clamp(44px,6vw,84px)/.9 var(--display);margin:0;letter-spacing:-.01em}
.sechead p{margin:0;max-width:520px;color:var(--grey);font-size:15px}
/* la une */
.lead{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:48px;align-items:start;text-decoration:none}
.lead h3{font:400 clamp(46px,6.4vw,104px)/.92 var(--display);margin:16px 0 22px;letter-spacing:-.015em}
.lead .chapo{font:400 clamp(19px,1.7vw,24px)/1.4 var(--sans);margin:0 0 22px;max-width:760px}
.lead .more{font:500 13px var(--sans);letter-spacing:.12em;text-transform:uppercase;border-bottom:1.5px solid var(--ink);padding-bottom:3px}
.lead:hover h3{text-decoration:underline;text-decoration-thickness:3px;text-underline-offset:.08em}
.keyfig{background:var(--ink);color:var(--paper);padding:30px 28px 26px;position:relative}
.keyfig .v{font:400 clamp(56px,7vw,112px)/.9 var(--display);letter-spacing:-.02em;overflow-wrap:anywhere}
.keyfig .v.l{font-size:clamp(44px,4.6vw,72px)}
.keyfig .c{font-size:16px;margin-top:16px;line-height:1.4}
.keyfig .kick{color:#bdb8ad;margin-bottom:22px}
.keyfig:after{content:"";position:absolute;right:22px;top:22px;width:14px;height:14px;border-radius:50%;background:var(--red)}
@media(max-width:900px){.lead{grid-template-columns:1fr;gap:26px}}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0;border-top:1px solid var(--ink);margin-top:56px}
.grid3 a{padding:24px 26px 30px 0;text-decoration:none;border-right:1px solid var(--line)}
.grid3 a+a{padding-left:26px}.grid3 a:last-child{border-right:0}
.grid3 h4{font:400 32px/1.02 var(--display);margin:12px 0 12px}
.grid3 p{margin:0;font-size:16px}
.grid3 a:hover h4{text-decoration:underline}
@media(max-width:900px){.grid3{grid-template-columns:1fr}.grid3 a,.grid3 a+a{padding:22px 0;border-right:0;border-bottom:1px solid var(--line)}}
/* exergue pleine largeur */
.band{background:var(--ink);color:var(--paper);padding:84px 0 76px;margin:56px 0 0}
.band q,.pull q{quotes:"« " " »" "“" "”"}
.band blockquote{margin:0;font:400 clamp(40px,5.6vw,92px)/1 var(--display);letter-spacing:-.015em;max-width:1180px}
.qwho{display:block;margin-top:18px;font:500 12px var(--sans);letter-spacing:.14em;text-transform:uppercase}
.band .who{margin-top:30px;font:500 12px var(--sans);letter-spacing:.14em;text-transform:uppercase;color:#bdb8ad}
html.en .band q,html.en .pull q{quotes:"“" "”"}
/* chiffres */
.figs{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));border-top:1px solid var(--ink)}
.fig{padding:26px 24px 30px 0;border-bottom:1px solid var(--line)}
.fig .t{font:500 12px var(--sans);letter-spacing:.12em;text-transform:uppercase;min-height:30px}
.fig .v{font:400 clamp(52px,5.4vw,80px)/.95 var(--display);margin:14px 0 8px;letter-spacing:-.02em;word-break:break-word}
.fig .u{font-size:14px;color:var(--grey);margin-bottom:12px}
.fig p{font-size:15px;margin:10px 0 0;max-width:320px}
.fig .v.s{font-size:clamp(34px,3vw,46px);line-height:1}
.pill{display:inline-flex;align-items:center;gap:6px;font:500 11px var(--sans);letter-spacing:.12em;text-transform:uppercase;padding:4px 10px;border-radius:999px;white-space:nowrap}
.pill.recoupe{background:var(--green);color:#fff}
.pill.recoupe:before{content:"";width:6px;height:6px;border-radius:50%;background:var(--red)}
.pill.a_confirmer{border:1px solid var(--ink)}
.pill.en_attente{border:1px dashed var(--grey);color:var(--grey)}
/* prouver */
.prove{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:40px;border-top:1px solid var(--ink);padding-top:30px}
.prove .n{font:400 clamp(60px,6vw,96px)/.9 var(--display)}
.prove h4{font:500 13px var(--sans);letter-spacing:.12em;text-transform:uppercase;margin:16px 0 8px}
.prove p{margin:0;font-size:15px}
@media(max-width:900px){.prove{grid-template-columns:1fr}}
/* archives */
.arch{list-style:none;margin:0;padding:0;border-top:1px solid var(--ink)}
.arch li{display:grid;grid-template-columns:170px 140px 1fr;gap:20px;padding:16px 0;border-bottom:1px solid var(--line);align-items:baseline}
.arch a{font:400 24px/1.1 var(--display);text-decoration:none}.arch a:hover{text-decoration:underline}
@media(max-width:700px){.arch li{grid-template-columns:1fr;gap:4px}}
/* article */
.ahead{padding:60px 0 34px;border-bottom:1px solid var(--ink)}
.ahead h1{font:400 clamp(52px,8vw,132px)/.9 var(--display);margin:22px 0 28px;letter-spacing:-.02em;max-width:1200px}
.ahead .chapo{font:400 clamp(20px,2vw,27px)/1.38 var(--sans);max-width:900px;margin:0 0 28px}
.byline{display:flex;gap:18px;flex-wrap:wrap;font:500 12px var(--sans);letter-spacing:.12em;text-transform:uppercase}
@media(max-width:600px){.ahead h1{font-size:10.5vw;hyphens:auto;overflow-wrap:break-word}.lead h3,.sechead h2{hyphens:auto;overflow-wrap:break-word}}
.abody{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:72px;padding:48px 0 20px}
@media(max-width:1000px){.abody{grid-template-columns:1fr;gap:30px}}
.text{max-width:690px;font-size:19px;line-height:1.62}
.text>p.dc:first-letter{font:400 6.2em/.78 var(--display);float:left;margin:.07em .1em 0 0}
.text h3{font:400 34px/1.05 var(--display);margin:46px 0 14px}
.text p{margin:0 0 1.05em}
.pull{margin:46px -40px 46px 0;padding:30px 0 30px;border-top:3px solid var(--ink);border-bottom:1px solid var(--ink)}
.pull blockquote{margin:0;font:400 clamp(32px,3.6vw,50px)/1.04 var(--display);letter-spacing:-.01em}
.cite{margin:38px 0;padding:0 0 0 26px;border-left:4px solid var(--green)}
.cite blockquote{margin:0;font:400 italic 23px/1.4 var(--sans)}
.cite .who{margin-top:10px;font:500 12px var(--sans);letter-spacing:.12em;text-transform:uppercase}
.cite .orig{margin-top:6px;font-size:13px;color:var(--grey)}
.rail>div>div{margin-bottom:34px}
.rail h4{font:500 12px var(--sans);letter-spacing:.14em;text-transform:uppercase;margin:0 0 14px;padding-top:12px;border-top:1px solid var(--ink)}
.gloss dt{font:400 22px/1.1 var(--display);margin:16px 0 4px}.gloss dd{margin:0;font-size:15px}
.boxes{display:grid;grid-template-columns:1fr 1fr;gap:0;border-top:1px solid var(--ink);margin-top:30px}
.boxes>div{padding:26px 30px 30px 0}.boxes>div+div{padding-left:30px;border-left:1px solid var(--line)}
.boxes h4{font:400 34px/1 var(--display);margin:0 0 16px}
.boxes ul{margin:0;padding:0;list-style:none}.boxes li{padding:10px 0 10px 26px;border-top:1px dashed var(--line);position:relative;font-size:16px}
.boxes li:before{content:"";position:absolute;left:0;top:17px;width:9px;height:9px;border-radius:50%;background:var(--green)}
.boxes .unk li:before{background:none;border:1.5px solid var(--ink)}
@media(max-width:800px){.boxes{grid-template-columns:1fr}.boxes>div+div{padding-left:0;border-left:0}}
.proof{background:var(--ink);color:var(--paper);padding:56px 0 60px;margin-top:60px}
.proof h2{font:400 clamp(44px,6vw,84px)/.9 var(--display);margin:0 0 10px}
.proof .intro{max-width:760px;font-size:17px;color:#d8d4ca;margin:0 0 30px}
.proof ol{list-style:none;margin:0;padding:0;border-top:1px solid #4a4843;counter-reset:s}
.proof li{display:grid;grid-template-columns:60px 220px 1fr 150px;gap:18px;padding:16px 0;border-bottom:1px solid #4a4843;counter-increment:s;align-items:baseline}
.proof li:before{content:counter(s,decimal-leading-zero);font:400 26px var(--display)}
.proof li a{color:var(--paper)}
.proof .meta{color:#a9a49a}
.proof .tools{display:flex;gap:26px;flex-wrap:wrap;margin-top:26px;font:500 12px var(--sans);letter-spacing:.12em;text-transform:uppercase}
@media(max-width:800px){.proof li{grid-template-columns:40px 1fr}}
.next{padding:50px 0}
/* pages de fond */
.page h1{font:400 clamp(56px,8vw,120px)/.9 var(--display);margin:56px 0 24px;letter-spacing:-.02em}
.page .lede{font-size:clamp(19px,1.8vw,24px);max-width:860px;margin:0 0 40px}
.prose{max-width:760px;font-size:18px}.prose h3{font:400 30px/1.05 var(--display);margin:36px 0 10px}
table{width:100%;border-collapse:collapse;font-size:14px;margin:10px 0 18px}
th,td{text-align:left;vertical-align:top;padding:8px 12px 8px 0;border-bottom:1px solid var(--line)}
th{font:500 11px var(--sans);letter-spacing:.12em;text-transform:uppercase;border-bottom-color:var(--ink)}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.dcard{border-top:1px solid var(--ink);padding:30px 0 34px;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:48px}
.dcard h3{font:400 40px/1 var(--display);margin:12px 0 18px}
.dcard .v{font:400 clamp(56px,6vw,96px)/.9 var(--display);letter-spacing:-.02em}
@media(max-width:900px){.dcard{grid-template-columns:1fr;gap:16px}}
svg.spark{display:block;margin:16px 0}
.empty{font:400 clamp(30px,3.4vw,46px)/1.08 var(--display);max-width:980px;margin:10px 0 0}
footer{border-top:1px solid var(--ink);padding:40px 0 70px;margin-top:40px;font-size:14px}
footer .wrap{display:grid;grid-template-columns:1.2fr 1fr 1fr;gap:40px}
footer .big{font:400 46px/.9 var(--display)}
@media(max-width:800px){footer .wrap{grid-template-columns:1fr}}
"""

JS = """<script>(function(){var h=document.documentElement;var s=null;try{s=localStorage.getItem('fil-lang')}catch(e){}
if(s==='en'){h.classList.add('en');h.lang='en'}
window.filLang=function(){var en=!h.classList.contains('en');h.classList.toggle('en',en);h.lang=en?'en':'fr';try{localStorage.setItem('fil-lang',en?'en':'fr')}catch(e){}}})();</script>"""


def page(title: str, body: str, site: dict, depth: int = 0, desc: str = "") -> str:
    pre = "../" * depth
    kit = site.get("adobe_fonts_kit")
    font = f'<link rel="preconnect" href="https://use.typekit.net"><link rel="stylesheet" href="https://use.typekit.net/{E(kit)}.css">' if kit else ""
    name = site["name"]
    nav = (f'<a href="{pre}index.html#lire">{T("Lire", "Read")}</a><a href="{pre}donnees.html">{T("Voir", "Show")}</a>'
           f'<a href="{pre}methode.html">{T("Prouver", "Prove")}</a><a class="keep" href="{pre}archives.html">{T("Archives", "Archive")}</a>'
           f'<button class="lang" onclick="filLang()" aria-label="Changer de langue / Switch language">{T("EN", "FR")}</button>')
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)} · {E(name['fr'])} · {E(site['brand'])}</title>
<meta name="description" content="{E(desc or site['tagline']['fr'])}">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc or site['tagline']['fr'])}">
{font}<style>{CSS}</style>{JS}</head><body>
<header class="bar"><div class="wrap"><a class="brand" href="{pre}index.html"><span class="flag"></span>{E(site['brand'])}</a><nav>{nav}</nav></div></header>
{body}
<footer><div class="wrap"><div><div class="big">{E(name['fr'].lower())}</div><p>{T(E(site['tagline']['fr']), E(site['tagline']['en']))}</p></div>
<div><p>{T("Un média de Made in Bangladesh. Chaque article part d'au moins deux médias indépendants. Chaque chiffre est daté, sourcé et vérifiable en un clic.",
             "A Made in Bangladesh publication. Every story starts from at least two independent outlets. Every figure is dated, sourced and verifiable in one click.")}</p></div>
<div><p><a href="{pre}methode.html">{T("Méthode", "Method")}</a><br><a href="{pre}registre.html">{T("Registre des séries", "Series register")}</a><br>
<a href="{pre}data/indicators.json">{T("Données ouvertes", "Open data")} (JSON)</a> · <a href="{pre}data/indicators.csv">CSV</a><br>
<a href="https://github.com/{E(site['repo'])}">{T("Historique complet", "Full history")}</a></p></div></div></footer>
</body></html>"""


# ------------------------------------------------------------------ données
def pill(status: str) -> str:
    st = config("rules")["status"][status]
    return f'<span class="pill {status}" title="{E(st["help_fr"])}">{T(E(st["fr"]), E(st["en"]))}</span>'


def sparkline(hist: dict) -> str:
    pts = sorted((int(y), v) for y, v in (hist or {}).items() if isinstance(v, (int, float)))
    if len(pts) < 3:
        return ""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, h = 420, 90
    lo, hi = min(ys), max(ys)
    span = (hi - lo) or 1
    coords = [((x - xs[0]) / ((xs[-1] - xs[0]) or 1) * (w - 8) + 4, h - 6 - (y - lo) / span * (h - 12)) for x, y in pts]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(coords))
    last = coords[-1]
    return (f'<svg class="spark" width="100%" viewBox="0 0 {w} {h + 18}" role="img" aria-label="{xs[0]}–{xs[-1]}">'
            f'<path d="{path}" fill="none" stroke="#141412" stroke-width="2"/>'
            f'<circle cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="5" fill="#E20614"/>'
            f'<text x="0" y="{h + 16}" font-size="12" fill="#76736b">{xs[0]}</text>'
            f'<text x="{w}" y="{h + 16}" font-size="12" fill="#76736b" text-anchor="end">{xs[-1]}</text></svg>')


def issue_link(site: dict, subject: str) -> str:
    q = urllib.parse.urlencode({"template": "erreur.md", "title": f"Erreur signalée : {subject}"})
    return f"https://github.com/{site['repo']}/issues/new?{q}"


def fig_tile(ind: dict, pre: str = "") -> str:
    unit = ind.get("unit") or {"fr": "", "en": ""}
    val = ind.get("display") or {"fr": "—", "en": "—"}
    is_str = isinstance(ind.get("value"), str)
    u = "" if is_str or ind.get("value") is None else T(E(unit["fr"]), E(unit["en"]))
    year = f" · {E(str(ind['year']))}" if ind.get("year") and not is_str else ""
    p = ind.get("plain") or {}
    sent = T(E(p.get("fr", {}).get("sentence", "")), E(p.get("en", {}).get("sentence", "")))
    return (f'<a class="fig" href="{pre}donnees.html#{E(ind["id"])}" style="text-decoration:none">'
            f'<div class="t">{T(E(ind["title"]["fr"]), E(ind["title"]["en"]))}</div>'
            f'<div class="v{" s" if is_str else ""}">{T(E(val["fr"]), E(val["en"]))}</div><div class="u">{u}{year}</div>{pill(ind["status"])}<p>{sent}</p></a>')


def data_card(ind: dict, site: dict) -> str:
    unit = ind.get("unit") or {"fr": "", "en": ""}
    val = ind.get("display") or {"fr": "—", "en": "—"}
    is_str = isinstance(ind.get("value"), str)
    p = ind.get("plain") or {}
    rows = []
    for s in ind["sources"]:
        v = s.get("value_display", {}).get("fr", "—") if s.get("ok") else "—"
        when = s.get("published") or (s.get("retrieved_at") or "")[:10]
        links = []
        if s.get("url"):
            links.append(f'<a href="{E(s["url"])}">{T("source", "source")}</a>')
        if s.get("api_url"):
            links.append(f'<a href="{E(s["api_url"])}">{T("données brutes", "raw data")}</a>')
        note = f"« {E(s['quote'])} »" if s.get("quote") else E(s.get("note") or "")
        if not s.get("ok"):
            note = T("Non lue : ", "Not read: ") + E(s.get("error", ""))
        rows.append(f"<tr><td>{E(s['publisher'])}</td><td class='n'>{E(v)}</td><td>{E(date_txt(when, 'fr'))}</td><td>{' · '.join(links)}</td><td class='meta'>{note}</td></tr>")
    table = (f"<table><tr><th>Source</th><th>{T('Valeur', 'Value')}</th><th>Date</th><th>{T('Vérifier', 'Check')}</th><th>{T('Extrait ou note', 'Excerpt or note')}</th></tr>"
             + "".join(rows) + "</table>")
    unknowns = ""
    if ind.get("unknowns"):
        unknowns = f'<h4 class="kick" style="margin-top:22px">{T("Ce qu’on ne sait pas", "What we don’t know")}</h4>' + TB(f"<p>{E(ind['unknowns']['fr'])}</p>", f"<p>{E(ind['unknowns']['en'])}</p>")
    why = TB(f"<p><strong>Pourquoi ce chiffre.</strong> {E(ind['why']['fr'])}</p>", f"<p><strong>Why this figure.</strong> {E(ind['why']['en'])}</p>")
    u = "" if is_str or ind.get("value") is None else T(E(unit["fr"]), E(unit["en"]))
    left = (f'<div><div class="kick">{pill(ind["status"])}</div><h3>{T(E(ind["title"]["fr"]), E(ind["title"]["en"]))}</h3>'
            f'<div class="v">{T(E(val["fr"]), E(val["en"]))}</div><div class="meta" style="margin-top:8px">{u} {E(str(ind.get("year") or ""))}</div>'
            f'{sparkline(ind.get("history"))}</div>')
    right = (f'<div>{TB("<p style=font-size:20px>" + E(p.get("fr", {}).get("sentence", "")) + "</p>", "<p style=font-size:20px>" + E(p.get("en", {}).get("sentence", "")) + "</p>")}'
             f'<p class="meta">{T(E(ind["reason"]["fr"]), E(ind["reason"]["en"]))}</p>{why}{table}{unknowns}'
             f'<p class="meta">{T("Mis à jour le ", "Updated ")}{E(date_txt(ind.get("updated_at"), "fr"))} · '
             f'<a href="{issue_link(site, ind["title"]["fr"])}">{T("signaler une erreur", "report an error")}</a> · '
             f'<a href="https://github.com/{E(site["repo"])}/commits/main/data/history/{E(ind["id"])}.json">{T("historique", "history")}</a></p></div>')
    return f'<article class="dcard" id="{E(ind["id"])}">{left}{right}</article>'


# ------------------------------------------------------------------ articles
def art(it: dict, lang: str) -> dict:
    """Normalise un article (ancien format brief : title/summary)."""
    p = it.get(lang) or {}
    return {"titre": p.get("titre") or p.get("title") or "", "chapo": p.get("chapo") or p.get("summary") or "",
            "corps": p.get("corps") or [], "pour_comprendre": p.get("pour_comprendre") or [],
            "ce_que_ca_change": p.get("ce_que_ca_change") or [], "inconnues": p.get("inconnues") or [],
            "chiffre": p.get("chiffre") or {}, "exergue": _exergue(it, p.get("exergue") or "", lang)}


def _exergue(it: dict, ex: str, lang: str) -> str:
    """Une exergue tirée d'une citation reste dans la langue de la page (traduction, puis qui parle)."""
    def n(t):
        return re.sub(r"[^\w]+", " ", t.lower()).strip()
    for c in it.get("citations") or []:
        o = n(c.get("original", ""))
        if o and ex and (n(ex) in o or o in n(ex)) and c.get(lang):
            who = (c.get("qui") or "").split(",")[0]
            return f"« {c[lang]} »" + (f" {who}" if who else "") if lang == "fr" else f"“{c[lang]}” {who}".strip()
    return ex


def collect_articles() -> list[dict]:
    out = []
    for f in sorted((DATA / "briefs").glob("*.json"), reverse=True):
        b = load(f)
        for n, it in enumerate(b.get("items") or []):
            if it.get("untranslated"):
                continue
            fr = art(it, "fr")
            it = {**it, "date": b["date"], "rank": n, "brief_stats": b.get("stats", {}), "ai": b.get("ai", "")}
            it["slug"] = f"{b['date']}-{slugify(fr['titre'])}"
            out.append(it)
    return out


def kicker(it: dict, with_date: bool = True) -> str:
    r = RUBRIQUES.get(it.get("rubrique") or "commerce", RUBRIQUES["commerce"])
    d = f" · {T(E(date_txt(it['date'], 'fr')), E(date_txt(it['date'], 'en')))}" if with_date else ""
    return f'<div class="kick"><span class="dot"></span>{T(E(r[0]), E(r[1]))}{d}</div>'


def words(it: dict) -> int:
    a = art(it, "fr")
    return len(" ".join([a["chapo"]] + [b.get("texte", "") for b in a["corps"]]).split())


def article_page(it: dict, all_items: list[dict], inds: dict, site: dict) -> str:
    fr, en = art(it, "fr"), art(it, "en")
    mins = max(1, round(words(it) / 220))
    n_src = len(it["sources"])

    def body(a: dict, lang: str) -> str:
        out = []
        def nz(t):
            return re.sub(r"[^\w]+", " ", (t or "").lower()).strip()
        core = nz(re.sub(r"^[«\"“]\s*(.*?)\s*[»\"”].*$", r"\1", a["exergue"].strip(), flags=re.S))
        cites = [c for c in it.get("citations") or []
                 if not (core and len(core) > 20 and (core in nz(c.get(lang)) or nz(c.get(lang)) in core))]
        at = min(3, max(0, len(a["corps"]) - 2))
        for i, b in enumerate(a["corps"]):
            if b.get("intertitre"):
                out.append(f"<h3>{E(b['intertitre'])}</h3>")
            t = b.get("texte", "")
            dc = ' class="dc"' if i == 0 and t[:1].isalpha() else ""
            out.append(f"<p{dc}>{E(t)}</p>")
            if i == 1 and a["exergue"]:
                out.append(f'<div class="pull"><blockquote>{qx(a["exergue"])}</blockquote></div>')
            if i == at and cites:
                for c in cites[:2]:
                    txt = c.get(lang) or c.get("original", "")
                    orig = ""
                    if lang == "fr" and c.get("original") and c.get("original") != txt:
                        orig = f'<div class="orig">Traduit de l’anglais. Original : « {E(c["original"])} »</div>'
                    out.append(f'<div class="cite"><blockquote>« {E(txt)} »</blockquote><div class="who">{E(c.get("qui", ""))} · '
                               f'{"cité par" if lang == "fr" else "quoted by"} {E(c.get("media", ""))}</div>{orig}</div>')
        if not a["corps"]:
            out.append(f"<p>{E(a['chapo'])}</p>")
        return "".join(out)

    def rail(a: dict) -> str:
        r = []
        ch = a["chiffre"]
        if ch.get("valeur"):
            r.append(f'<div class="keyfig"><div class="kick">{"Le chiffre" if a is fr else "The figure"}</div>{kv(ch["valeur"])}<div class="c">{E(ch.get("legende", ""))}</div></div>')
        if a["pour_comprendre"]:
            items = "".join(f"<dt>{E(g.get('terme', ''))}</dt><dd>{E(g.get('definition', ''))}</dd>" for g in a["pour_comprendre"])
            r.append(f'<div><h4>{"Pour comprendre" if a is fr else "Key terms"}</h4><dl class="gloss">{items}</dl></div>')
        return "".join(r)

    def boxes(a: dict) -> str:
        if not a["ce_que_ca_change"] and not a["inconnues"]:
            return ""
        c1 = "".join(f"<li>{E(x)}</li>" for x in a["ce_que_ca_change"])
        c2 = "".join(f"<li>{E(x)}</li>" for x in a["inconnues"])
        t1, t2 = ("Ce que ça change", "Ce qu’on ne sait pas encore") if a is fr else ("What it changes", "What we don’t know yet")
        return f'<div class="boxes"><div><h4>{t1}</h4><ul>{c1}</ul></div><div class="unk"><h4>{t2}</h4><ul>{c2}</ul></div></div>'

    linked = [inds[d] for d in it.get("data_links") or [] if d in inds]
    linked_html = ""
    if linked:
        linked_html = (f'<section class="sec" style="padding-top:20px"><div class="sechead"><h2>{T("voir", "show")}</h2>'
                       f'<p>{T("Les chiffres liés à cet article, recoupés chaque matin.", "The figures behind this story, cross-checked every morning.")}</p></div>'
                       f'<div class="figs">{"".join(fig_tile(i, "../") for i in linked)}</div></section>')

    srcs = "".join(
        f'<li><span>{E(s["outlet"])}</span><span><a href="{E(s["url"])}">{E(s["title"])}</a></span>'
        f'<span class="meta">{E(date_txt((s.get("published") or it["date"]), "fr"))}</span></li>' for s in it["sources"])
    ai_name = "une IA" if "anthropic" in (it.get("ai") or "") or it.get("ai") else "une IA"
    proof = f"""<section class="proof"><div class="wrap"><h2>{T("prouver", "prove")}</h2>
<p class="intro">{T(f"Cet article part de {n_src} médias indépendants qui rapportent le même sujet. Il a été rédigé avec {ai_name} à partir de ces seules sources et de nos données, vérifié automatiquement (chaque nombre doit figurer dans les sources, chaque citation y est retrouvée mot pour mot), puis relu par la rédaction avant publication.",
                   f"This story starts from {n_src} independent outlets reporting the same subject. It was written with AI from these sources and our data only, checked automatically (every number must appear in the sources, every quote is found word for word), then reviewed by the editors before publication.")}</p>
<div style="margin-bottom:22px">{pill("recoupe")}</div><ol>{srcs}</ol>
<div class="tools"><a href="{issue_link(site, fr['titre'])}">{T("Signaler une erreur", "Report an error")}</a>
<a href="https://github.com/{E(site['repo'])}/commits/main/data/briefs/{E(it['date'])}.json">{T("Historique des corrections", "Correction history")}</a>
<a href="../methode.html">{T("Notre méthode", "Our method")}</a></div></div></section>"""

    others = [o for o in all_items if o["slug"] != it["slug"]][:3]
    nxt = ""
    if others:
        cards = "".join(f'<a href="{E(o["slug"])}.html">{kicker(o)}<h4>{T(E(art(o, "fr")["titre"]), E(art(o, "en")["titre"]))}</h4>'
                        f'<p>{T(E(art(o, "fr")["chapo"]), E(art(o, "en")["chapo"]))}</p></a>' for o in others)
        nxt = f'<section class="next"><div class="wrap"><div class="sechead"><h2>{T("à lire aussi", "read next")}</h2></div><div class="grid3" style="margin-top:0">{cards}</div></div></section>'

    head = f"""<header class="ahead"><div class="wrap">{kicker(it)}
{TB(E(fr['titre']), E(en['titre']), "h1")}{TB(E(fr['chapo']), E(en['chapo']), "p", "chapo")}
<div class="byline"><span>{T("Par la rédaction du Fil", "By the editors of The Thread")}</span><span>{T(f"D’après {n_src} médias", f"From {n_src} outlets")}</span><span>{T(f"{mins} min de lecture", f"{mins} min read")}</span></div></div></header>"""
    main = (f'<div class="wrap"><div class="abody">'
            f'<div>{TB(body(fr, "fr"), body(en, "en"), "div", "text")}{TB(boxes(fr), boxes(en))}</div>'
            f'<aside class="rail">{TB(rail(fr), rail(en))}</aside></div>{linked_html}</div>')
    return head + main + proof + nxt


# ------------------------------------------------------------------ pages
def home(arts: list[dict], inds: list[dict], latest: dict | None, site: dict) -> str:
    name = site["name"]
    today = (latest or {}).get("date")
    day = [a for a in arts if a["date"] == today] if today else []
    ed = (f'<div class="ed"><span>{T(E(date_txt(today, "fr", True)), E(date_txt(today, "en", True)))}</span>'
          f'<span>{T("Édition du matin", "Morning edition")}</span></div>') if today else ""
    prov = ""
    mast = (f'<section class="mast"><div class="wrap">{T(f"<h1 class=name>{E(name["fr"].lower())}</h1>", f"<h1 class=name>{E(name["en"].lower())}</h1>")}{prov}'
            f'<p class="tag">{T("Ce qui se cache derrière nos vêtements, raconté chaque matin depuis le Bangladesh. Sourcé, daté, vérifiable.", "What lies behind our clothes, told every morning from Bangladesh. Sourced, dated, verifiable.")}</p>{ed}</div></section>')

    # LIRE
    if day:
        lead = day[0]
        fr, en = art(lead, "fr"), art(lead, "en")
        fig = ""
        if fr["chiffre"].get("valeur"):
            fig = TB(f'<div class="keyfig"><div class="kick">Le chiffre</div>{kv(fr["chiffre"]["valeur"])}<div class="c">{E(fr["chiffre"].get("legende", ""))}</div></div>',
                     f'<div class="keyfig"><div class="kick">The figure</div>{kv(en["chiffre"].get("valeur", ""))}<div class="c">{E(en["chiffre"].get("legende", ""))}</div></div>')
        lire = (f'<a class="lead" href="articles/{E(lead["slug"])}.html"><div>{kicker(lead)}{TB(E(fr["titre"]), E(en["titre"]), "h3")}'
                f'{TB(E(fr["chapo"]), E(en["chapo"]), "p", "chapo")}<span class="more">{T("Lire l’article", "Read the story")}</span></div><div>{fig}</div></a>')
        rest = day[1:4]
        if rest:
            lire += '<div class="grid3">' + "".join(
                f'<a href="articles/{E(o["slug"])}.html">{kicker(o, False)}<h4>{T(E(art(o, "fr")["titre"]), E(art(o, "en")["titre"]))}</h4>'
                f'<p>{T(E(art(o, "fr")["chapo"]), E(art(o, "en")["chapo"]))}</p></a>' for o in rest) + "</div>"
        band = ""
        ex_fr, ex_en = fr["exergue"], en["exergue"]
        if ex_fr:
            band = (f'<section class="band"><div class="wrap">{TB("<blockquote>" + qx(ex_fr) + "</blockquote>", "<blockquote>" + qx(ex_en) + "</blockquote>")}'
                    f'<div class="who">{T("Extrait de", "From")} « {T(E(fr["titre"]), E(en["titre"]))} »</div></div></section>')
    else:
        lire = f'<p class="empty">{T("Ce matin, aucun sujet n’a été rapporté par deux médias indépendants. Plutôt qu’une information non recoupée, on préfère le silence. Retour demain, 6 h.", "This morning, no story was reported by two independent outlets. Rather than unverified news, we choose silence. Back tomorrow, 6 a.m.")}</p>'
        band = ""
    sec_lire = (f'<section class="sec" id="lire"><div class="wrap"><div class="sechead"><h2>{T("lire", "read")}</h2>'
                f'<p>{T("Les histoires du jour, racontées à partir d’au moins deux médias indépendants.", "Today’s stories, told from at least two independent outlets.")}</p></div>{lire}</div></section>{band}')

    # VOIR
    sec_voir = (f'<section class="sec" id="voir"><div class="wrap"><div class="sechead"><h2>{T("voir", "show")}</h2>'
                f'<p>{T("Les chiffres qui comptent, relevés chaque matin et recoupés entre plusieurs sources.", "The figures that matter, collected every morning and cross-checked across sources.")}</p></div>'
                f'<div class="figs">{"".join(fig_tile(i) for i in inds if i.get("value") is not None)}</div>'
                f'<p style="margin-top:24px"><a class="kick" href="donnees.html">{T("Toutes les données et leurs sources →", "All the data and its sources →")}</a></p></div></section>')

    # PROUVER
    st = (latest or {}).get("stats", {})
    rules = config("rules")
    sec_prouver = (f'<section class="sec" id="prouver"><div class="wrap"><div class="sechead"><h2>{T("prouver", "prove")}</h2>'
                   f'<p>{T("Comment on sait ce qu’on dit. Et ce qu’on ne sait pas.", "How we know what we say. And what we don’t.")}</p></div><div class="prove">'
                   f'<div><div class="n">{E(str(st.get("articles_read", "—")))}</div><h4>{T("articles lus ce matin", "articles read this morning")}</h4>'
                   f'<p>{T("Presse bangladaise et internationale, lue chaque jour à 6 h. Un sujet rapporté par un seul média n’est pas publié.", "Bangladeshi and international press, read daily at 6 a.m. A story reported by only one outlet is not published.")}</p></div>'
                   f'<div><div class="n">{rules["min_independent_sources"]}</div><h4>{T("sources minimum", "sources minimum")}</h4>'
                   f'<p>{T("Un chiffre n’est dit « recoupé » que si deux sources indépendantes concordent. Sinon : « à confirmer », avec la raison.", "A figure is called “cross-checked” only if two independent sources agree. Otherwise: “to be confirmed”, with the reason.")}</p></div>'
                   f'<div><div class="n">1</div><h4>{T("clic pour vérifier", "click to check")}</h4>'
                   f'<p>{T("Chaque source est liée, chaque correction est conservée, toutes les données sont ouvertes.", "Every source is linked, every correction is kept, all the data is open.")} '
                   f'<a href="methode.html">{T("La méthode", "The method")}</a> · <a href="https://github.com/{E(site["repo"])}">{T("l’historique", "the history")}</a></p></div></div></div></section>')

    # ARCHIVES
    arch = ""
    if arts:
        lis = "".join(f'<li><span class="meta">{T(E(date_txt(a["date"], "fr")), E(date_txt(a["date"], "en")))}</span>{kicker(a, False)}'
                      f'<a href="articles/{E(a["slug"])}.html">{T(E(art(a, "fr")["titre"]), E(art(a, "en")["titre"]))}</a></li>' for a in arts[:12])
        arch = (f'<section class="sec"><div class="wrap"><div class="sechead"><h2>{T("archives", "archive")}</h2>'
                f'<p>{T("Tous les articles restent en ligne.", "Every story stays online.")} <a href="archives.html">{T("Tout voir", "See all")}</a></p></div><ul class="arch">{lis}</ul></div></section>')
    return mast + sec_lire + sec_voir + sec_prouver + arch


def build() -> None:
    site = config("site")
    data = load(DATA / "indicators.json", {"indicators": []})
    inds = data["indicators"]
    by_id = {i["id"]: i for i in inds}
    briefs = sorted((DATA / "briefs").glob("*.json"), reverse=True)
    latest = load(briefs[0]) if briefs else None
    arts = collect_articles()

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "articles").mkdir(parents=True)
    (OUT / "data").mkdir()
    (OUT / "brief").mkdir()

    (OUT / "index.html").write_text(page(site["name"]["fr"], home(arts, inds, latest, site), site), encoding="utf-8")

    for a in arts:
        fr = art(a, "fr")
        (OUT / "articles" / f"{a['slug']}.html").write_text(
            page(fr["titre"], article_page(a, arts, by_id, site), site, depth=1, desc=fr["chapo"]), encoding="utf-8")

    # anciennes adresses du brief : redirection vers l'édition du jour
    for b in briefs:
        d = load(b)["date"]
        (OUT / "brief" / f"{d}.html").write_text(f'<!doctype html><meta http-equiv="refresh" content="0;url=../archives.html#{d}">', encoding="utf-8")

    lis = []
    for a in arts:
        lis.append(f'<li id="{E(a["date"])}"><span class="meta">{T(E(date_txt(a["date"], "fr")), E(date_txt(a["date"], "en")))}</span>{kicker(a, False)}'
                   f'<a href="articles/{E(a["slug"])}.html">{T(E(art(a, "fr")["titre"]), E(art(a, "en")["titre"]))}</a></li>')
    arch = f'<ul class="arch">{"".join(lis)}</ul>' if lis else f'<p class="empty">{T("Le premier article arrive bientôt.", "The first story is coming soon.")}</p>'
    (OUT / "archives.html").write_text(page("Archives", f'<div class="wrap page"><h1>{T("archives", "archive")}</h1>'
                                       f'<p class="lede">{T("Chaque article publié par Le Fil, du plus récent au plus ancien. Rien n’est retiré ; les corrections restent visibles dans l’historique.", "Every story published by The Thread, newest first. Nothing is removed; corrections stay visible in the history.")}</p>{arch}</div>', site), encoding="utf-8")
    (OUT / "veille.html").write_text('<!doctype html><meta http-equiv="refresh" content="0;url=archives.html">', encoding="utf-8")

    full = "".join(data_card(i, site) for i in inds)
    (OUT / "donnees.html").write_text(page("Données", f'<div class="wrap page"><h1>{T("voir", "show")}</h1>'
                                      f'<p class="lede">{T("Les chiffres qui disent ce qu’il y a derrière une étiquette « Made in Bangladesh ». Relevés chaque matin, recoupés entre plusieurs sources, avec ce qu’on ne sait pas.", "The figures behind a “Made in Bangladesh” label. Collected every morning, cross-checked across sources, with what we don’t know.")}</p>{full}</div>', site), encoding="utf-8")

    series = [load(p) for p in sorted((DATA / "series").glob("serie-*.json"))]
    if series:
        reg = "<table><tr><th>Série</th><th>Produit</th><th>Atelier</th><th>Quantité</th><th>Statut</th></tr>" + "".join(
            f"<tr><td>{E(s['id'])}</td><td>{E(s['product']['fr'])}</td><td>{E((s['workshop'] or {}).get('name') or '—')}</td><td class='n'>{E(str(s.get('quantity') or '—'))}</td><td>{E(s['status'])}</td></tr>" for s in series) + "</table>"
    else:
        reg = TB("<p class='empty'>La série 001 est en préparation. Chaque série produite sera publiée ici : atelier, quantités, délais, défauts, coût, avec le niveau de preuve de chaque information (déclaré, constaté, vérifié).</p>",
                 "<p class='empty'>Series 001 is in preparation. Every series produced will be published here: workshop, quantities, lead times, defects, cost, with the level of proof of each piece of information (declared, observed, verified).</p>")
    (OUT / "registre.html").write_text(page("Registre", f'<div class="wrap page"><h1>{T("registre", "register")}</h1>{reg}</div>', site), encoding="utf-8")

    rules = config("rules")
    method_fr = f"""<h3>Jamais une seule source</h3><p>Un sujet n'est raconté que si au moins {rules['min_independent_sources']} médias indépendants le rapportent. Un chiffre n'est dit « recoupé » que si au moins {rules['min_independent_sources']} sources indépendantes donnent la même valeur. Sinon il est publié « à confirmer », avec la raison. Les reprises mot pour mot d'une même dépêche comptent pour une seule source.</p>
<h3>Le statut est calculé, jamais saisi</h3><p>Chaque matin, les sources sont relevées et comparées automatiquement. Un changement brusque est relu par un humain avant publication.</p>
<h3>Le rôle de l'IA</h3><p>Elle aide à écrire, à expliquer et à traduire. Elle n'invente rien : elle ne travaille qu'à partir des articles sources, de nos données et de faits de fond attribués. Chaque texte est vérifié automatiquement : chaque nombre doit figurer dans ce matériel, chaque citation doit y être retrouvée mot pour mot. Sinon, le texte est refusé.</p>
<h3>Un humain relit tout</h3><p>Chaque article est relu par la rédaction avant publication. Rien n'est publié sans cette relecture.</p>
<h3>Corrections</h3><p>Chaque page porte un lien « signaler une erreur ». Toutes les modifications sont conservées et consultables, rien n'est effacé en silence.</p>"""
    method_en = f"""<h3>Never a single source</h3><p>A story is told only if at least {rules['min_independent_sources']} independent outlets report it. A figure is called “cross-checked” only if at least {rules['min_independent_sources']} independent sources give the same value. Otherwise it is published “to be confirmed”, with the reason. Word-for-word reprints of the same wire count as one source.</p>
<h3>The status is computed, never typed</h3><p>Every morning, sources are collected and compared automatically. A sudden change is reviewed by a person before publication.</p>
<h3>The role of AI</h3><p>It helps write, explain and translate. It invents nothing: it works only from the source articles, our data and attributed background facts. Every text is checked automatically: each number must appear in that material, each quote must be found word for word. Otherwise the text is rejected.</p>
<h3>A person reviews everything</h3><p>Every story is reviewed by the editors before publication. Nothing goes out without that review.</p>
<h3>Corrections</h3><p>Every page has a “report an error” link. All changes are kept and can be consulted; nothing is erased silently.</p>"""
    (OUT / "methode.html").write_text(page("Méthode", f'<div class="wrap page"><h1>{T("prouver", "prove")}</h1>{TB(method_fr, method_en, "div", "prose")}</div>', site), encoding="utf-8")

    # données ouvertes
    if (DATA / "indicators.json").exists():
        shutil.copy(DATA / "indicators.json", OUT / "data" / "indicators.json")
    if briefs:
        shutil.copy(briefs[0], OUT / "data" / "brief-latest.json")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "indicateur", "annee", "valeur", "unite", "statut", "source", "valeur_source", "lien"])
    for i in inds:
        for s in i["sources"]:
            w.writerow([i["id"], i["title"]["fr"], i.get("year"), i.get("value"), (i.get("unit") or {}).get("fr", ""),
                        i["status"], s["publisher"], s.get("value"), s.get("url") or ""])
    (OUT / "data" / "indicators.csv").write_text(buf.getvalue(), encoding="utf-8")
    (OUT / ".nojekyll").write_text("")
