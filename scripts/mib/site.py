"""Construit le site statique de la veille dans _site/ (publié par GitHub Pages)."""
from __future__ import annotations

import csv
import html
import io
import json
import re
import shutil
import urllib.parse
from pathlib import Path

from .common import DATA, ROOT, config, load

OUT = ROOT / "_site"
E = html.escape

MONTHS = {"fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
          "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}


def date_txt(iso: str | None, lang: str) -> str:
    if not iso:
        return "—"
    parts = iso[:10].split("-")
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{MONTHS[lang][int(parts[1]) - 1]} {parts[0]}"
    y, m, d = parts
    return f"{int(d)} {MONTHS[lang][int(m) - 1]} {y}"


CSS = """
:root{--ink:#141412;--paper:#EFECE5;--green:#00643F;--red:#E20614;--grey:#7a7871;--line:#cfcbc1}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 var(--sans);}
:root{--sans:"snaga","Neue Haas Grotesk Text","Helvetica Neue",Helvetica,Arial,sans-serif}
a{color:inherit;text-underline-offset:.18em;text-decoration-thickness:1px}
.wrap{max-width:1180px;margin:0 auto;padding:0 24px}
header.top{border-bottom:1px solid var(--ink);padding:18px 0 14px}
header.top .wrap{display:flex;justify-content:space-between;align-items:baseline;gap:24px;flex-wrap:wrap}
.brand{font-weight:700;letter-spacing:.02em;text-decoration:none;display:flex;align-items:center;gap:10px}
.flag{display:inline-block;width:20px;height:12px;background:var(--green);position:relative}
.flag:after{content:"";position:absolute;width:7px;height:7px;border-radius:50%;background:var(--red);left:5.5px;top:2.5px}
nav a{margin-left:18px;text-decoration:none;font-size:14px;text-transform:uppercase;letter-spacing:.06em}
nav a.on{text-decoration:underline}
h1{font-size:clamp(30px,5vw,56px);line-height:1.02;margin:44px 0 10px;font-weight:700;letter-spacing:-.01em}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;margin:48px 0 14px;padding-top:10px;border-top:1px solid var(--ink)}
.lede{font-size:19px;max-width:900px}
.bi{display:grid;grid-template-columns:1fr 1fr;gap:28px}
.bi>div:last-child{color:#4b4943}
.bi>div:last-child:before{content:"EN";display:block;font-size:11px;letter-spacing:.1em;color:var(--grey);margin-bottom:2px}
.bi>div:first-child:before{content:"FR";display:block;font-size:11px;letter-spacing:.1em;color:var(--grey);margin-bottom:2px}
.bi.nolabel>div:before{display:none}
@media(max-width:720px){.bi{grid-template-columns:1fr;gap:10px}nav a{margin:0 14px 0 0}}
.card{border-top:1px solid var(--ink);padding:22px 0 26px}
.card h3{margin:0 0 4px;font-size:22px;line-height:1.15}
.figure{font-size:clamp(34px,5vw,54px);font-weight:700;line-height:1;margin:14px 0 6px;font-variant-numeric:tabular-nums}
.figure small{font-size:15px;font-weight:400;margin-left:6px}
.kw{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0;padding:0;list-style:none}
.kw li{border:1px solid var(--ink);border-radius:999px;padding:2px 10px;font-size:13px}
.badge{display:inline-flex;align-items:center;gap:6px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;padding:3px 9px;border-radius:999px}
.badge.recoupe{background:var(--green);color:#fff}
.badge.a_confirmer{border:1px solid var(--red);color:var(--red)}
.badge.en_attente{border:1px solid var(--grey);color:var(--grey)}
details{margin-top:14px;border-top:1px solid var(--line)}
summary{cursor:pointer;padding:10px 0;font-size:14px;text-transform:uppercase;letter-spacing:.06em;list-style:none}
summary::-webkit-details-marker{display:none}
summary:before{content:"+ ";}details[open] summary:before{content:"− "}
table{width:100%;border-collapse:collapse;font-size:14px;margin:8px 0 14px}
th,td{text-align:left;vertical-align:top;padding:7px 10px 7px 0;border-bottom:1px solid var(--line)}
th{font-weight:600;border-bottom-color:var(--ink);font-size:12px;text-transform:uppercase;letter-spacing:.05em}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.meta{font-size:13px;color:var(--grey)}
.item{border-top:1px solid var(--ink);padding:20px 0}
.item h3{margin:0 0 6px;font-size:20px;line-height:1.2}
.srcs{font-size:13px;color:var(--grey);margin-top:8px}
.srcs a{color:var(--ink)}
.empty{padding:30px 0;color:var(--grey)}
footer{border-top:1px solid var(--ink);margin-top:80px;padding:24px 0 60px;font-size:13px}
svg.spark{display:block;margin:10px 0}
"""


def page(title: str, body: str, active: str, site: dict, depth: int = 0) -> str:
    pre = "../" * depth
    kit = site.get("adobe_fonts_kit")
    font = f'<link rel="stylesheet" href="https://use.typekit.net/{E(kit)}.css">' if kit else ""
    nav = [("index.html", "Aujourd'hui", "today"), ("donnees.html", "Données", "data"),
           ("veille.html", "Archives", "archive"), ("registre.html", "Registre", "registry"), ("methode.html", "Méthode", "method")]
    links = "".join(f'<a href="{pre}{h}" class="{"on" if k == active else ""}">{E(t)}</a>' for h, t, k in nav)
    name = site["name"]
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{E(title)} · {E(name['fr'])} · {E(site['brand'])}</title>
<meta name="description" content="{E(site['tagline']['fr'])} / {E(site['tagline']['en'])}">
{font}<style>{CSS}</style></head><body>
<header class="top"><div class="wrap"><a class="brand" href="{pre}index.html"><span class="flag"></span>{E(site['brand'])} — {E(name['fr'])} / {E(name['en'])}</a><nav>{links}</nav></div></header>
<main class="wrap">{body}</main>
<footer><div class="wrap bi nolabel"><div>{E(site['tagline']['fr'])}<br>Chaque chiffre est daté, sourcé et vérifiable en un clic. Données ouvertes : <a href="{pre}data/indicators.json">JSON</a> · <a href="{pre}data/indicators.csv">CSV</a> · <a href="https://github.com/{E(site['repo'])}">historique complet</a>.</div>
<div>{E(site['tagline']['en'])}<br>Every figure is dated, sourced and verifiable in one click. Open data: <a href="{pre}data/indicators.json">JSON</a> · <a href="{pre}data/indicators.csv">CSV</a> · <a href="https://github.com/{E(site['repo'])}">full history</a>.</div></div></footer>
</body></html>"""


def bi(fr: str, en: str, nolabel: bool = False) -> str:
    return f'<div class="bi{" nolabel" if nolabel else ""}"><div>{fr}</div><div>{en}</div></div>'


def badge(status: str, lang: str = "fr") -> str:
    st = config("rules")["status"][status]
    return f'<span class="badge {status}" title="{E(st["help_" + lang])}">{E(st["fr"])} · {E(st["en"])}</span>'


def sparkline(hist: dict) -> str:
    pts = sorted((int(y), v) for y, v in (hist or {}).items() if isinstance(v, (int, float)))
    if len(pts) < 3:
        return ""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, h = 280, 54
    lo, hi = min(ys), max(ys)
    span = (hi - lo) or 1
    coords = [((x - xs[0]) / ((xs[-1] - xs[0]) or 1) * (w - 4) + 2, h - 4 - (y - lo) / span * (h - 8)) for x, y in pts]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(coords))
    last = coords[-1]
    return (f'<svg class="spark" width="{w}" height="{h + 14}" viewBox="0 0 {w} {h + 14}" role="img" aria-label="{xs[0]}–{xs[-1]}">'
            f'<path d="{path}" fill="none" stroke="#141412" stroke-width="1.5"/>'
            f'<circle cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="3" fill="#00643F"/>'
            f'<text x="0" y="{h + 12}" font-size="10" fill="#7a7871">{xs[0]}</text>'
            f'<text x="{w}" y="{h + 12}" font-size="10" fill="#7a7871" text-anchor="end">{xs[-1]}</text></svg>')


def issue_link(site: dict, subject: str) -> str:
    q = urllib.parse.urlencode({"template": "erreur.md", "title": f"Erreur signalée : {subject}"})
    return f"https://github.com/{site['repo']}/issues/new?{q}"


def indicator_card(ind: dict, site: dict, full: bool) -> str:
    unit = ind.get("unit") or {"fr": "", "en": ""}
    p = ind["plain"]
    kw = lambda lang: "".join(f"<li>{E(k)}</li>" for k in p[lang].get("keywords", []))
    head = bi(f"<h3>{E(ind['title']['fr'])}</h3>", f"<h3>{E(ind['title']['en'])}</h3>", nolabel=True)
    fig = ""
    if ind.get("value") is not None:
        fig = bi(f'<div class="figure">{E(ind["display"]["fr"])}<small>{E(unit["fr"]) if not isinstance(ind.get("value"), str) else ""}</small></div>',
                 f'<div class="figure">{E(ind["display"]["en"])}<small>{E(unit["en"]) if not isinstance(ind.get("value"), str) else ""}</small></div>', nolabel=True)
    level1 = bi(f'<ul class="kw">{kw("fr")}</ul>', f'<ul class="kw">{kw("en")}</ul>', nolabel=True)
    level2 = bi(f"<p>{E(p['fr']['sentence'])}</p>", f"<p>{E(p['en']['sentence'])}</p>", nolabel=True)
    status = f'<p>{badge(ind["status"])} <span class="meta">{E(ind["reason"]["fr"])} / {E(ind["reason"]["en"])}</span></p>'

    rows = []
    for s in ind["sources"]:
        val = s.get("value_display", {}).get("fr", "—") if s.get("ok") else "—"
        when = s.get("published") or (s.get("retrieved_at") or "")[:10]
        links = []
        if s.get("url"):
            links.append(f'<a href="{E(s["url"])}">voir la source</a>')
        if s.get("api_url"):
            links.append(f'<a href="{E(s["api_url"])}">données brutes</a>')
        note = s.get("quote") and f"« {E(s['quote'])} »" or E(s.get("note") or "")
        if not s.get("ok"):
            note = f"Non lue : {E(s.get('error', ''))}"
        rows.append(f"<tr><td>{E(s['publisher'])}</td><td class='n'>{E(val)}</td><td>{E(date_txt(when, 'fr'))}</td><td>{' · '.join(links)}</td><td class='meta'>{note}</td></tr>")
    table = ("<table><tr><th>Source</th><th>Valeur</th><th>Date</th><th>Vérifier</th><th>Extrait ou note</th></tr>"
             + "".join(rows) + "</table>")
    unknowns = ""
    if ind.get("unknowns"):
        unknowns = "<h4>Ce qu'on ne sait pas / What we don't know</h4>" + bi(f"<p>{E(ind['unknowns']['fr'])}</p>", f"<p>{E(ind['unknowns']['en'])}</p>")
    why = bi(f"<p><strong>Pourquoi ce chiffre.</strong> {E(ind['why']['fr'])}</p>", f"<p><strong>Why this figure.</strong> {E(ind['why']['en'])}</p>")
    meta = (f'<p class="meta">Mis à jour le {E(date_txt(ind.get("updated_at"), "fr"))} · '
            f'<a href="{issue_link(site, ind["title"]["fr"])}">signaler une erreur</a> · '
            f'<a href="https://github.com/{E(site["repo"])}/commits/main/data/history/{E(ind["id"])}.json">historique des modifications</a></p>')
    detail = f"<details{' open' if full else ''}><summary>Détail et sources · Details and sources</summary>{why}{sparkline(ind.get('history'))}{table}{unknowns}{meta}</details>"
    return f'<article class="card" id="{E(ind["id"])}">{head}{fig}{level1}{level2}{status}{detail}</article>'


# Champs internes jamais publiés (outil de rédaction, provenance des phrases).
INTERNAL_KEYS = {"ai", "plain_by", "untranslated"}


def public_data(obj):
    """Copie des données sans les champs internes, pour les fichiers ouverts du site."""
    if isinstance(obj, dict):
        return {k: public_data(v) for k, v in obj.items() if k not in INTERNAL_KEYS}
    if isinstance(obj, list):
        return [public_data(v) for v in obj]
    return obj


# Le site ne nomme jamais l'outil de rédaction : si un de ces mots apparaît, la publication échoue.
FORBIDDEN = re.compile(r"\b(IA|AI|anthropic|claude|haiku|sonnet|mistral|openai|chatgpt|gpt|llm|robot)\b"
                       r"|intelligence artificielle|artificial intelligence", re.I)


def check_no_tool_mention(out: Path) -> None:
    hits = []
    for f in out.rglob("*"):
        if f.is_file() and f.suffix in (".html", ".json", ".csv"):
            text = re.sub(r'<meta name="robots"[^>]*>', "", f.read_text(encoding="utf-8", errors="ignore"))
            hits += [f"{f.relative_to(out)} : {m.group(0)}" for m in FORBIDDEN.finditer(text)]
    if hits:
        raise RuntimeError("Mention interdite sur le site (outil de rédaction) :\n" + "\n".join(hits[:20]))


def brief_html(brief: dict, site: dict) -> str:
    if not brief or not brief.get("items"):
        return '<p class="empty">Aucun sujet retenu cette semaine. / No story selected this week.</p>'
    out = []
    for it in brief["items"]:
        srcs = " · ".join(f'<a href="{E(s["url"])}">{E(s["outlet"])}</a>' for s in it["sources"])
        kws = lambda l: "".join(f"<li>{E(k)}</li>" for k in it[l].get("keywords", []))
        out.append(
            '<article class="item">'
            + bi(f"<h3>{E(it['fr']['title'])}</h3><p>{E(it['fr']['summary'])}</p><ul class='kw'>{kws('fr')}</ul>",
                 f"<h3>{E(it['en']['title'])}</h3><p>{E(it['en']['summary'])}</p><ul class='kw'>{kws('en')}</ul>", nolabel=True)
            + f'<p class="srcs">{badge(it.get("status", "recoupe"))} {len(it["sources"])} média(s) / outlet(s) : {srcs}</p></article>')
    st = brief["stats"]
    out.append(f'<p class="meta">Sélection du {E(date_txt(brief["date"], "fr"))} · {st["relevant"]} articles sur le textile lus, '
               f'{st["confirmed"]} sujet(s) recoupé(s), {st["single_source"]} à confirmer · relue avant publication.</p>')
    return "".join(out)


def build() -> None:
    site = config("site")
    data = load(DATA / "indicators.json", {"indicators": []})
    inds = data["indicators"]
    briefs = sorted((DATA / "briefs").glob("*.json"), reverse=True)
    latest = load(briefs[0]) if briefs else None

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "brief").mkdir(parents=True)
    (OUT / "data").mkdir()

    provisional = ' <span class="meta">(nom provisoire)</span>' if site.get("name_is_provisional") else ""
    intro = bi(f"<p class='lede'>{E(site['tagline']['fr'])} Les chiffres sont relevés chaque matin et recoupés entre au moins deux sources indépendantes. Ce qui ne l'est pas est signalé « à confirmer ».</p>",
               f"<p class='lede'>{E(site['tagline']['en'])} Figures are collected every morning and cross-checked between at least two independent sources. Anything that is not is flagged “to be confirmed”.</p>")
    cards = "".join(indicator_card(i, site, full=False) for i in inds)
    home = (f"<h1>{E(site['name']['fr'])} / {E(site['name']['en'])}{provisional}</h1>{intro}"
            f"<h2>La sélection de la semaine · This week's selection {('— ' + E(date_txt(latest['date'], 'fr'))) if latest else ''}</h2>{brief_html(latest, site)}"
            f"<h2>Les chiffres · The figures</h2>{cards}")
    (OUT / "index.html").write_text(page("Aujourd'hui", home, "today", site), encoding="utf-8")

    full = "".join(indicator_card(i, site, full=True) for i in inds)
    (OUT / "donnees.html").write_text(page("Données", f"<h1>Données / Data</h1>{intro}{full}", "data", site), encoding="utf-8")

    rows = []
    for b in briefs:
        d = load(b)
        (OUT / "brief" / f"{d['date']}.html").write_text(
            page(f"Sélection {d['date']}", f"<h1>Sélection du {E(date_txt(d['date'], 'fr'))}</h1>{brief_html(d, site)}", "archive", site, depth=1), encoding="utf-8")
        titles = "; ".join(i["fr"]["title"] for i in d["items"][:3]) or "aucun sujet"
        rows.append(f'<tr><td><a href="brief/{E(d["date"])}.html">{E(date_txt(d["date"], "fr"))}</a></td><td class="n">{len(d["items"])}</td><td>{E(titles)}</td></tr>')
    arch = "<table><tr><th>Date</th><th>Sujets</th><th>Titres</th></tr>" + "".join(rows) + "</table>" if rows else '<p class="empty">Première sélection à venir.</p>'
    (OUT / "veille.html").write_text(page("Archives", f"<h1>Archives / Archive</h1>{arch}", "archive", site), encoding="utf-8")

    series = [load(p) for p in sorted((DATA / "series").glob("serie-*.json"))]
    if series:
        reg = "<table><tr><th>Série</th><th>Produit</th><th>Atelier</th><th>Quantité</th><th>Statut</th></tr>" + "".join(
            f"<tr><td>{E(s['id'])}</td><td>{E(s['product']['fr'])}</td><td>{E((s['workshop'] or {}).get('name') or '—')}</td><td class='n'>{E(str(s.get('quantity') or '—'))}</td><td>{E(s['status'])}</td></tr>" for s in series) + "</table>"
    else:
        reg = bi("<p class='empty'>La série 001 est en préparation. Chaque série produite sera publiée ici : atelier, quantités, délais, défauts, coût, avec le niveau de preuve de chaque information (déclaré, constaté, vérifié).</p>",
                 "<p class='empty'>Series 001 is in preparation. Every series produced will be published here: workshop, quantities, lead times, defects, cost, with the level of proof of each piece of information (declared, observed, verified).</p>")
    (OUT / "registre.html").write_text(page("Registre", f"<h1>Registre des séries / Series register</h1>{reg}", "registry", site), encoding="utf-8")

    rules = config("rules")
    method_fr = f"""<p><strong>Jamais une seule source.</strong> Un chiffre n'est marqué « recoupé » que si au moins {rules['min_independent_sources']} sources indépendantes donnent la même valeur. Sinon il est publié « à confirmer », avec la raison.</p>
<p><strong>Le statut est calculé, jamais saisi.</strong> Les sources sont comparées chaque matin ; un changement brusque est relu par un humain avant d'être publié.</p>
<p><strong>Trois niveaux de lecture.</strong> Les mots-clés, une phrase claire, puis le détail : chaque source, sa valeur, sa date, un lien pour vérifier et les données brutes.</p>
<p><strong>Aucun chiffre sans source.</strong> Chaque nombre cité dans un texte doit figurer dans ses sources, sinon le texte n'est pas publié.</p>
<p><strong>La sélection de la semaine.</strong> Un sujet rapporté par au moins deux médias indépendants est « recoupé ». Un sujet important rapporté par un seul média est publié « à confirmer », attribué à ce média. Chaque sélection est relue avant publication.</p>
<p><strong>Corrections.</strong> Chaque page porte un lien « signaler une erreur ». Toutes les modifications sont conservées et consultables.</p>"""
    method_en = f"""<p><strong>Never a single source.</strong> A figure is marked “cross-checked” only if at least {rules['min_independent_sources']} independent sources give the same value. Otherwise it is published “to be confirmed”, with the reason.</p>
<p><strong>The status is computed, never typed.</strong> Sources are compared every morning; a sudden change is reviewed by a person before publication.</p>
<p><strong>Three reading levels.</strong> Keywords, one clear sentence, then the detail: every source, its value, its date, a link to check it and the raw data.</p>
<p><strong>No figure without a source.</strong> Every number quoted in a text must appear in its sources, otherwise the text is not published.</p>
<p><strong>The weekly selection.</strong> A story reported by at least two independent outlets is “cross-checked”. An important story reported by a single outlet is published “to be confirmed” and attributed to that outlet. Every selection is reviewed before publication.</p>
<p><strong>Corrections.</strong> Every page has a “report an error” link. All changes are kept and can be consulted.</p>"""
    (OUT / "methode.html").write_text(page("Méthode", f"<h1>Méthode / Method</h1>{bi(method_fr, method_en)}", "method", site), encoding="utf-8")

    # données ouvertes
    if (DATA / "indicators.json").exists():
        (OUT / "data" / "indicators.json").write_text(json.dumps(public_data(load(DATA / "indicators.json")), ensure_ascii=False, indent=2), encoding="utf-8")
    if briefs:
        (OUT / "data" / "brief-latest.json").write_text(json.dumps(public_data(load(briefs[0])), ensure_ascii=False, indent=2), encoding="utf-8")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "indicateur", "annee", "valeur", "unite", "statut", "source", "valeur_source", "lien"])
    for i in inds:
        for s in i["sources"]:
            w.writerow([i["id"], i["title"]["fr"], i.get("year"), i.get("value"), (i.get("unit") or {}).get("fr", ""),
                        i["status"], s["publisher"], s.get("value"), s.get("url") or ""])
    (OUT / "data" / "indicators.csv").write_text(buf.getvalue(), encoding="utf-8")
    (OUT / ".nojekyll").write_text("")
    check_no_tool_mention(OUT)
