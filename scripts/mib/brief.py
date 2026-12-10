"""Brief quotidien : lit la presse, ne garde que ce que deux médias indépendants rapportent, rédige en FR et EN."""
from __future__ import annotations

import email.utils
import hashlib
import html
import json
import re
import xml.etree.ElementTree as ET

from . import ai
from . import fulltext
from .common import DATA, FetchError, config, fetch, load, log_event, now, save, today

STOP = set("""a an the and or of to in on for at by with from as is are was were be been has have had it its this that
these those will would could should may might not no new says said say after over amid into about than more most up out
bangladesh bangladeshi dhaka govt government country year years per cent percent tk taka""".split())

# Variantes ramenées à un même mot, pour reconnaître le même sujet sous deux titres différents.
NORMALIZE = {"apparel": "garment", "apparels": "garment", "rmg": "garment", "garments": "garment", "clothing": "garment",
             "readymade": "garment", "exports": "export", "exporters": "export", "exported": "export", "imports": "import",
             "workers": "worker", "factories": "factory", "wages": "wage", "salaries": "wage", "salary": "wage",
             "pc": "percent", "u.s.": "us", "usa": "us", "europe": "eu", "european": "eu", "union": "eu"}


# ------------------------------------------------------------------ lecture des flux
def _text(el, *names):
    for n in names:
        found = el.find(n)
        if found is not None and (found.text or "").strip():
            return found.text.strip()
    return ""


def _clean(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def parse_feed(xml_bytes: bytes, outlet: str, aggregator: bool = False) -> list[dict]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        # Flux mal formés (esperluettes nues, entités HTML) : on les répare avant de relire.
        txt = xml_bytes.decode("utf-8", "replace")
        txt = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", txt)
        txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt)
        try:
            root = ET.fromstring(txt.encode("utf-8"))
        except ET.ParseError:
            return _parse_feed_loose(txt, outlet, aggregator)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    items = root.findall(".//item") or root.findall(".//atom:entry", ns)
    out = []
    for it in items:
        title = _clean(_text(it, "title", "{http://www.w3.org/2005/Atom}title"))
        link = _text(it, "link")
        if not link:
            l = it.find("{http://www.w3.org/2005/Atom}link")
            link = l.get("href") if l is not None else ""
        desc = _clean(_text(it, "description", "{http://www.w3.org/2005/Atom}summary", "{http://www.w3.org/2005/Atom}content"))
        pub = _text(it, "pubDate", "{http://www.w3.org/2005/Atom}published", "{http://www.w3.org/2005/Atom}updated")
        src_outlet = outlet
        if aggregator:
            s = it.find("source")
            if s is not None and (s.text or "").strip():
                src_outlet = s.text.strip()
            title = re.sub(r"\s+-\s+" + re.escape(src_outlet) + r"$", "", title)
        title = title.strip(" |–-")
        if not title:
            continue
        if aggregator or desc.lower().startswith(title.lower()[:40]):
            desc = ""  # le résumé des agrégateurs ne fait que répéter le titre
        out.append({"outlet": src_outlet, "title": title, "url": link, "summary": desc[:600],
                    "published": _parse_date(pub), "via": outlet if aggregator else None})
    return out


def _parse_feed_loose(txt: str, outlet: str, aggregator: bool) -> list[dict]:
    """Dernier recours pour un flux cassé : on lit chaque article séparément, on ignore ceux qui sont illisibles."""
    def tag(block, name):
        m = re.search(rf"<{name}\b[^>]*>(.*?)</{name}>", block, re.S)
        if not m:
            return ""
        v = re.sub(r"^\s*<!\[CDATA\[(.*)\]\]>\s*$", r"\1", m.group(1), flags=re.S)
        return html.unescape(re.sub(r"<[^>]+>", " ", v))
    out = []
    for block in re.findall(r"<item\b.*?</item>", txt, re.S):
        title = _clean(tag(block, "title")).strip(" |–-")
        if not title:
            continue
        desc = "" if aggregator else _clean(tag(block, "description"))[:600]
        out.append({"outlet": outlet, "title": title, "url": tag(block, "link").strip(), "summary": desc,
                    "published": _parse_date(tag(block, "pubDate").strip()), "via": None})
    return out


def _parse_date(s: str):
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).isoformat()
    except (TypeError, ValueError):
        pass
    try:
        import datetime as dt
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return None


def read_feeds(conf: dict) -> tuple[list[dict], list[str]]:
    import datetime as dt
    items, errors = [], []
    limit = now() - dt.timedelta(hours=conf["max_age_hours"])
    for f in conf["feeds"]:
        try:
            got = parse_feed(fetch(f["url"], timeout=30, retries=2), f["outlet"], f.get("aggregator", False))
        except (FetchError, ET.ParseError) as e:
            errors.append(f"{f['outlet']} ({f['url'][:60]}) : {str(e)[:120]}")
            continue
        for it in got:
            if it["published"]:
                try:
                    if dt.datetime.fromisoformat(it["published"]) < limit:
                        continue
                except ValueError:
                    pass
            items.append(it)
    # dédoublonnage par lien et par titre
    seen, uniq = set(), []
    for it in items:
        k = (it["url"] or "").split("?")[0] or it["title"].lower()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(it)
    return uniq, errors


# ------------------------------------------------------------------ pertinence et regroupement
def tokens(s: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (s or "").lower())
    out = set()
    for w in words:
        w = NORMALIZE.get(w, w)
        if (len(w) > 2 or w.isdigit() or w in ("us", "eu")) and w not in STOP:
            out.add(w)
    return out


def relevant(it: dict, conf: dict) -> bool:
    toks = tokens(it["title"] + " " + it["summary"])
    return len(toks & set(conf["keywords"])) >= conf["min_keyword_hits"]


def similarity(a: dict, b: dict) -> float:
    ta, tb = tokens(a["title"]), tokens(b["title"])
    if not ta or not tb:
        return 0.0
    shared = len(ta & tb)
    j = len(ta & tb) / len(ta | tb)
    # Deux titres courts qui partagent l'essentiel de leurs mots parlent du même sujet.
    if shared >= 3 and shared / min(len(ta), len(tb)) >= 0.5:
        j = max(j, 0.3)
    # bonus si les résumés partagent des nombres (même montant, même date)
    na = set(re.findall(r"\d[\d,.]*", a["title"] + " " + a["summary"]))
    nb = set(re.findall(r"\d[\d,.]*", b["title"] + " " + b["summary"]))
    if na & nb - {"1", "2", "3"}:
        j += 0.1
    return j


def cluster(items: list[dict], threshold: float = 0.28) -> list[list[dict]]:
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if similarity(items[i], items[j]) >= threshold:
                parent[find(i)] = find(j)
    groups: dict[int, list] = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    return list(groups.values())


def outlets(group: list[dict]) -> set[str]:
    """Médias indépendants d'un groupe. Un même titre repris mot pour mot par plusieurs sites est une reprise
    (agence, syndication) : il ne compte que pour une source."""
    seen_titles, out = [], set()
    for g in sorted(group, key=lambda x: x["outlet"].lower()):
        t = tokens(g["title"])
        if any(t and len(t & s) / len(t | s) >= 0.85 for s in seen_titles):
            continue
        seen_titles.append(t)
        out.add(g["outlet"].strip().lower())
    return out


def independent(group: list[dict]) -> list[dict]:
    """Une entrée par média indépendant (les reprises mot pour mot sont écartées)."""
    keep = outlets(group)
    seen, out = set(), []
    for g in sorted(group, key=lambda x: x["outlet"].lower()):
        k = g["outlet"].strip().lower()
        if k in keep and k not in seen:
            seen.add(k)
            out.append(g)
    return out


# ------------------------------------------------------------------ rédaction
RUBRIQUES = {"travail": ("Travail", "Labour"), "commerce": ("Commerce", "Trade"), "usines": ("Usines", "Factories"),
             "europe": ("Europe", "Europe"), "politique": ("Politique", "Politics"), "matieres": ("Matières", "Materials"),
             "climat": ("Climat", "Climate"), "mode": ("Mode", "Fashion")}


def _context_pack() -> dict:
    """Ce que la rédaction peut utiliser en plus des articles : faits de fond et chiffres du site."""
    ctx = config("contexte")["faits"]
    inds = load(DATA / "indicators.json", {"indicators": []})["indicators"]
    data = [{"id": i["id"], "titre": i["title"]["fr"], "valeur": i.get("display", {}).get("fr"), "annee": i.get("year"),
             "statut": i["status"], "phrase": (i.get("plain") or {}).get("fr", {}).get("sentence")} for i in inds]
    return {"faits_de_fond": ctx, "chiffres_du_site": data}


def _system() -> str:
    r = config("rules")
    avoid = ", ".join(r["avoid_names"])
    rub = ", ".join(RUBRIQUES)
    return f"""Tu es la rédaction du Fil, le média de Made in Bangladesh. Sa mission : rendre visible ce qui se cache derrière nos vêtements.
Tu écris un vrai article de magazine, pas une dépêche. Le lecteur est curieux, intelligent, il aime la mode, il ne connaît pas le Bangladesh.

LE TON
- Celui d'un chroniqueur de mode qui revient des coulisses et raconte ce qu'il a vu : précis, vivant, drôle à froid, jamais méchant.
- Phrases courtes. Du rythme. Des phrases nominales quand ça claque. Une question de temps en temps.
- Du concret et du visuel : un t-shirt, une étiquette, une machine à coudre, un conteneur, une fiche de paie. Fais voir.
- Relie toujours l'information à ce que le lecteur porte ou achète. « Votre jean » plutôt que « le secteur ».
- Explique chaque mot technique dès qu'il apparaît, sans en faire un cours.
- Une pointe d'ironie sur les absurdités du système, jamais sur les personnes. Jamais moralisateur, jamais alarmiste, jamais publicitaire.
- Le lecteur vit en France ou en Europe : parle de ce qu'il voit, lui (une boutique, une étiquette « Made in Bangladesh », un prix en euros si le matériel le donne), pas d'un acheteur américain.
- Varie les attaques : un détail, une scène, un chiffre, une phrase de quelqu'un. Jamais « Imaginez », « Retournez l'étiquette », « Et si ».
- N'empile pas les faits de fond : n'en garde que 1 ou 2, ceux qui éclairent CE sujet. Le reste est déjà sur le site.
- Ne recopie pas les phrases des « chiffres du site » : reformule.
- Interdits : « dans un monde où », « il est important de noter », « en conclusion », les superlatifs vides, les points d'exclamation.

LA CONSTRUCTION
1. Un titre qui donne envie (8 mots maximum), pas un résumé administratif. Il ne nomme que des vêtements, lieux ou personnes présents dans le matériel (pas de « jean » si les articles parlent de t-shirts).
2. Un chapô de 2 ou 3 phrases : le fait et pourquoi on devrait s'y intéresser.
3. Le corps, 350 à 550 mots, en 4 à 6 paragraphes, avec 1 ou 2 intertitres courts :
   l'accroche (une image, un détail), le fait, le contexte (d'où ça vient, pourquoi maintenant), les enjeux (pour les personnes qui fabriquent, pour les usines, pour les marques, pour nous), la suite.
4. Une exergue : la phrase la plus forte de l'article, ou une citation. Si une citation est disponible, préfère-la.
5. Les citations : seulement des phrases présentes MOT POUR MOT dans le texte des articles fournis, avec qui parle. Copie-les exactement dans leur langue d'origine. Zéro, une ou deux. Si aucune n'est disponible, n'en mets pas.
6. « Pour comprendre » : 2 à 4 mots ou sigles expliqués simplement.
7. « Ce que ça change » : 2 ou 3 points, du point de vue de quelqu'un qui achète des vêtements ou d'une marque.
8. « Ce qu'on ne sait pas encore » : 1 ou 2 points honnêtes.
9. Un chiffre clé, avec sa légende.

LES FAITS (règles absolues)
- Tu reçois plusieurs articles de médias différents. Ils doivent parler du même sujet. Sinon, réponds {{"same_subject": false}}.
- N'écris que ce que disent les articles, les « faits de fond » et les « chiffres du site » fournis. Rien d'autre. Pas d'invention, pas de supposition présentée comme un fait.
- Chaque nombre que tu écris doit figurer tel quel dans ce matériel (les années comprises). Écris les nombres en chiffres.
- Attribue ce qui est déclaré (« selon The Daily Star… »). Si deux médias divergent, dis-le.
- Ne cite jamais ces noms : {avoid}. Écris à la place « {r['avoid_names_hint_fr']} » / « {r['avoid_names_hint_en']} ».
- Mots interdits en français : {', '.join(r['forbidden_words_fr'])} ; en anglais : {', '.join(r['forbidden_words_en'])}.

LES AUTRES ARTICLES DU JOUR (« deja_publie_aujourdhui »)
- Si ce sujet est au fond le même qu'un article déjà publié aujourd'hui, réponds seulement {{"doublon": true}}.
- Sinon, ne répète ni leurs faits ni leurs chiffres : prends un autre angle.

LA VERSION ANGLAISE : le même article adapté en anglais, mêmes faits, même ton, pas une traduction mot à mot.

Réponds uniquement en JSON :
{{"same_subject": true, "rubrique": "une de : {rub}", "data_links": ["identifiants des chiffres du site liés au sujet"],
 "citations": [{{"original": "phrase exacte copiée de l'article", "fr": "traduction française", "en": "English version", "qui": "nom et fonction", "media": "nom du média"}}],
 "fr": {{"titre": "", "chapo": "", "corps": [{{"intertitre": "facultatif", "texte": "paragraphe"}}], "exergue": "",
        "pour_comprendre": [{{"terme": "", "definition": ""}}], "ce_que_ca_change": [""], "inconnues": [""],
        "chiffre": {{"valeur": "", "legende": ""}}}},
 "en": {{même structure, en anglais}}}}"""


def _flatten(part: dict) -> str:
    bits = [part.get("titre", ""), part.get("chapo", ""), part.get("exergue", "")]
    bits += [f"{b.get('intertitre', '')} {b.get('texte', '')}" for b in part.get("corps") or []]
    bits += [f"{x.get('terme', '')} {x.get('definition', '')}" for x in part.get("pour_comprendre") or []]
    bits += list(part.get("ce_que_ca_change") or []) + list(part.get("inconnues") or [])
    ch = part.get("chiffre") or {}
    bits += [str(ch.get("valeur", "")), ch.get("legende", "")]
    return " ".join(bits)


def _norm_quote(s: str) -> str:
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip().strip('"\'').lower()


def _check_article(res: dict, material: str, sources_text: str) -> list[str]:
    problems = []
    for lang in ("fr", "en"):
        part = res.get(lang) or {}
        if not part.get("titre") or not part.get("corps"):
            problems.append(f"article {lang} incomplet")
            continue
        # les citations traduites sont vérifiées via leur original
        problems += [f"{lang} : {p}" for p in ai.check_text(_flatten(part), material, lang)]
    src = _norm_quote(sources_text)
    keep = []
    for c in res.get("citations") or []:
        o = _norm_quote(c.get("original", ""))
        if len(o) >= 20 and o in src:
            keep.append(c)
        else:
            log_event("ai_quote_dropped", quote=c.get("original", "")[:160])
    res["citations"] = keep
    return problems


def write_item(group: list[dict], deja: list[dict] | None = None) -> dict | None:
    srcs = [{"media": g["outlet"], "titre": g["title"], "date": g["published"], "resume": g["summary"],
             "texte": g.get("text") or "(texte complet non disponible)"} for g in group]
    ctx = _context_pack()
    payload = json.dumps({"articles": srcs, **ctx, "deja_publie_aujourdhui": deja or []}, ensure_ascii=False)
    sources_text = " ".join(f"{g['title']} {g['summary']} {g.get('text') or ''}" for g in group)
    material = payload
    messages_extra = ""
    for attempt in range(2):
        try:
            res = ai.chat_json(_system(), payload + messages_extra, max_tokens=9000)
        except ai.AIError as e:
            log_event("ai_fallback", where="brief", error=str(e)[:200])
            return None
        if res.get("doublon"):
            return {"rejected": "Sujet déjà traité dans un autre article du jour."}
        if not res.get("same_subject"):
            return {"rejected": "Les articles ne parlent pas du même sujet (vérification par l'IA)."}
        problems = _check_article(res, material, sources_text)
        if not problems:
            rub = res.get("rubrique") if res.get("rubrique") in RUBRIQUES else "commerce"
            return {"fr": res["fr"], "en": res["en"], "citations": res.get("citations") or [], "rubrique": rub,
                    "data_links": [d for d in res.get("data_links") or [] if isinstance(d, str)]}
        log_event("ai_rejected", where="brief", attempt=attempt, problems=problems[:10])
        messages_extra = ("\n\nTA VERSION PRÉCÉDENTE A ÉTÉ REFUSÉE PAR LA VÉRIFICATION AUTOMATIQUE pour ces raisons : "
                          + "; ".join(problems[:15]) + ". Réécris l'article entier en corrigeant ces points : retire ou remplace "
                          "chaque nombre absent du matériel, chaque mot interdit et chaque nom à ne pas citer.")
    return {"rejected": "Texte refusé par les garde-fous : " + "; ".join(problems[:6])}


def fallback_item(group: list[dict]) -> dict:
    """Sans IA : le titre du premier article, sans traduction, signalé comme tel."""
    first = group[0]
    return {
        "fr": {"titre": first["title"], "chapo": "Article en attente : l'IA n'a pas répondu (voir le journal du jour).", "corps": []},
        "en": {"titre": first["title"], "chapo": first["summary"][:280], "corps": []},
        "untranslated": True, "citations": [], "rubrique": "commerce", "data_links": [],
    }


def run() -> dict:
    conf = config("feeds")
    site = config("site")
    min_src = config("rules")["min_independent_sources"]
    items, errors = read_feeds(conf)
    rel = [it for it in items if relevant(it, conf)]
    groups = cluster(rel)
    groups.sort(key=lambda g: (len(outlets(g)), max((x["published"] or "") for x in g)), reverse=True)
    confirmed, unconfirmed, rejected = [], [], []
    for g in groups:
        if len(outlets(g)) < min_src:
            unconfirmed.append({"outlet": g[0]["outlet"], "title": g[0]["title"], "url": g[0]["url"]})
            continue
        if len(confirmed) >= site["max_brief_items"]:
            break
        # une source par média, deux à quatre sources par sujet
        group = independent(g)[:4]
        for x in group:
            x["url"], x["text"] = fulltext.article_text(x["url"])
        deja = [{"titre": c["fr"].get("titre"), "chapo": c["fr"].get("chapo")} for c in confirmed]
        text = write_item(group, deja) if ai.provider() else fallback_item(group)
        if text is None:
            text = fallback_item(group)
        if text.get("rejected"):
            rejected.append({"titles": [x["title"] for x in group], "reason": text["rejected"]})
            continue
        item_id = hashlib.sha256("|".join(sorted(x["url"] for x in group)).encode()).hexdigest()[:10]
        confirmed.append({
            "id": item_id, **{k: text[k] for k in ("fr", "en")}, "untranslated": text.get("untranslated", False),
            "rubrique": text.get("rubrique", "commerce"), "citations": text.get("citations", []),
            "data_links": text.get("data_links", []), "full_text_read": sum(1 for x in group if x.get("text")),
            "status": "recoupe",
            "sources": [{"outlet": x["outlet"], "title": x["title"], "url": x["url"], "published": x["published"]} for x in group],
        })
    brief = {
        "date": today(), "generated_at": now().isoformat(timespec="seconds"), "ai": ai.label(),
        "stats": {"articles_read": len(items), "relevant": len(rel), "topics": len(groups),
                  "confirmed": len(confirmed), "single_source": len(unconfirmed), "rejected": len(rejected)},
        "items": confirmed,
    }
    review = {"unconfirmed": unconfirmed[:20], "rejected": rejected, "feed_errors": errors}
    save(DATA / "briefs" / f"{brief['date']}.json", brief)
    return {"brief": brief, "review": review}
