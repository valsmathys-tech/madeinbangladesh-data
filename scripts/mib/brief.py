"""Derrière l'étiquette : sélection hebdomadaire.

Chaque jour, le robot lit la presse et met de côté les articles sur le textile (data/pool/). Le jour de la
sélection, il regroupe les articles de la semaine par fait (par l'IA), classe les sujets, puis rédige en FR et EN :
d'abord les sujets recoupés par au moins deux médias indépendants (« recoupé »), puis quelques sujets importants
rapportés par un seul média, publiés « à confirmer » avec leur source.
Règles éditoriales : au plus 2 sujets par histoire de fond (« fil »), au moins un sujet ouvert (industrie, environnement,
Europe) quand la réserve en a, relais peu fiables écartés, relecture croisée des contradictions dans la PR.
"""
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


# Thèmes d'un sujet. La sélection garde au moins un sujet d'un thème « ouvert » (ce qui se construit, l'industrie,
# l'Europe) quand la réserve en contient : la rubrique montre la réalité entière, pas seulement les conflits.
THEMES = ["travail", "commerce", "industrie", "environnement", "europe"]
OPEN_THEMES = {"industrie", "environnement", "europe"}


def excluded(it: dict, site: dict) -> bool:
    """Médias écartés à la main (config/site.json, excluded_outlets) : relais peu fiables."""
    bad = {o.strip().lower() for o in site.get("excluded_outlets", [])}
    return (it.get("outlet") or "").strip().lower() in bad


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
                if src_outlet.startswith("http"):  # certains médias n'ont que leur adresse comme nom
                    src_outlet = re.sub(r"^https?://(www\.)?|/.*$", "", src_outlet)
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


# ------------------------------------------------------------------ réserve de la semaine
POOL = DATA / "pool"


def pool_add(items: list[dict], keep_days: int = 9) -> list[dict]:
    """Ajoute les articles du jour à la réserve et oublie ceux de plus de keep_days jours."""
    import datetime as dt
    path = POOL / "reserve.json"
    old = load(path, {"items": []})["items"]
    limit = (now() - dt.timedelta(days=keep_days)).date().isoformat()
    seen, out = set(), []
    for it in items + old:
        k = (it.get("url") or "").split("?")[0] or it["title"].lower()
        if k in seen:
            continue
        seen.add(k)
        it = dict(it)
        it.setdefault("seen", today())
        if (it.get("published") or it["seen"])[:10] < limit:
            continue
        it.pop("text", None)
        out.append(it)
    out.sort(key=lambda x: x.get("published") or x["seen"], reverse=True)
    save(path, {"updated": now().isoformat(timespec="seconds"), "items": out})
    return out


# ------------------------------------------------------------------ regroupement par l'IA
def _cluster_system() -> str:
    return (
        "Tu prépares la sélection hebdomadaire de Made in Bangladesh, un média sur l'origine des vêtements fabriqués au "
        "Bangladesh, lu par des marques, des agences et des lecteurs européens.\n"
        "Tu reçois une liste numérotée d'articles de presse (média, titre, résumé). Regroupe ceux qui rapportent LE MÊME "
        "FAIT (même événement, même annonce, même chiffre), même si les titres sont formulés différemment. Un article qui "
        "ne parle pas du textile ou de la confection au Bangladesh (autre pays, sport, politique sans lien) est hors sujet.\n"
        "Pour chaque groupe, donne une importance de 1 à 5 pour un lecteur européen qui veut comprendre d'où viennent ses "
        "vêtements (5 = salaires, conditions de travail, accidents, grèves, accords commerciaux UE, droits de douane, "
        "décisions de grandes marques ; 1 = annonce mineure d'une entreprise). À sujet égal, un fait qui touche l'Europe "
        "(UE, marques européennes, accords commerciaux avec l'UE) passe avant un fait qui touche seulement les États-Unis. "
        "Un fait qui montre les personnes (ouvriers, ouvrières, syndicats) compte autant qu'un chiffre d'export.\n"
        "Pour chaque groupe, donne aussi :\n"
        "- « fil » : 2 à 4 mots qui nomment l'histoire de fond dont ce fait fait partie (par exemple « hausse des salaires "
        "2026 »). Deux faits différents de la même histoire (grèves, licenciements, commandes déplacées après la même hausse "
        "de salaire) reçoivent EXACTEMENT le même fil.\n"
        f"- « theme » : un seul mot parmi {', '.join(THEMES)}.\n"
        "Liste à part, dans « relais », les articles publiés par un site qui ne fait que reprendre l'information d'un autre "
        "média (blog, agrégateur, site grand public sans journaliste sur place) : ils ne comptent pas comme source.\n"
        'Réponds en JSON : {"groups": [{"ids": [3, 7], "importance": 4, "fil": "hausse des salaires 2026", '
        '"theme": "travail"}], "hors_sujet": [1, 5], "relais": [2]}. '
        "Chaque numéro apparaît une seule fois."
    )


def ai_cluster(items: list[dict]) -> list[dict] | None:
    """Groupes [{"items": [...], "importance": n}] proposés par l'IA, ou None si l'IA ne répond pas."""
    if not ai.provider() or not items:
        return None
    lines = [{"n": i, "media": it["outlet"], "titre": it["title"], "resume": (it.get("summary") or "")[:200],
              "date": (it.get("published") or "")[:10]} for i, it in enumerate(items)]
    try:
        res = ai.chat_json(_cluster_system(), json.dumps(lines, ensure_ascii=False), max_tokens=12000)
    except ai.AIError as e:
        log_event("ai_fallback", where="cluster", error=str(e)[:200])
        return None
    used, out = set(), []
    off = {int(x) for x in res.get("hors_sujet", []) if str(x).isdigit()}
    relais = {int(x) for x in res.get("relais", []) if str(x).isdigit()}
    off |= relais
    for g in res.get("groups", []):
        ids = [int(x) for x in g.get("ids", []) if str(x).isdigit() and 0 <= int(x) < len(items)]
        ids = [i for i in ids if i not in used and i not in off]
        if not ids:
            continue
        used.update(ids)
        try:
            imp = max(1, min(5, int(g.get("importance", 2))))
        except (TypeError, ValueError):
            imp = 2
        theme = str(g.get("theme") or "").strip().lower()
        out.append({"items": [items[i] for i in ids], "importance": imp,
                    "fil": str(g.get("fil") or "").strip().lower()[:60], "theme": theme if theme in THEMES else ""})
    # Un article oublié par l'IA reste un sujet à part entière (jamais perdu en silence).
    for i, it in enumerate(items):
        if i not in used and i not in off:
            out.append({"items": [it], "importance": 2})
    log_event("cluster", groups=len(out), off_topic=len(off), relays=len(relais))
    return out


def select(groups: list[dict], max_items: int, max_single: int) -> tuple[list[dict], list[dict]]:
    """Candidats dans l'ordre de passage : importance d'abord, puis recoupé avant source unique, puis fraîcheur. Les sujets à une
    seule source ne sont candidats que s'ils sont importants (3 et plus). La rédaction s'arrête dès que max_items
    sujets sont écrits (un sujet refusé laisse sa place au suivant) ; max_single limite les sujets à une source."""
    def key(g):
        return (g["importance"], len(outlets(g["items"])) >= 2, max((x.get("published") or "") for x in g["items"]))
    ranked = sorted(groups, key=key, reverse=True)
    cands, left = [], []
    for g in ranked:
        multi = len(outlets(g["items"])) >= 2
        (cands if multi or g["importance"] >= 3 else left).append(g)
    return cands, left


# ------------------------------------------------------------------ rédaction
def _system() -> str:
    r = config("rules")
    avoid = ", ".join(r["avoid_names"])
    return (
        "Tu rédiges la sélection hebdomadaire « Derrière l'étiquette » de Made in Bangladesh : l'actualité du textile et "
        "de la confection au Bangladesh, pour des marques, des agences et des lecteurs européens.\n"
        f"Style français : {r['style_fr']}\nStyle anglais : {r['style_en']}\n"
        "Règles absolues :\n"
        "1. Si tu reçois plusieurs articles, vérifie d'abord qu'ils rapportent bien le même fait. "
        "Si ce n'est pas le cas, réponds {\"same_event\": false}.\n"
        "2. N'écris que ce que disent les articles. Aucun fait, aucun nombre, aucune cause ou opinion ajoutés. "
        "Les nombres doivent apparaître tels quels dans les articles.\n"
        "3. Attribue les déclarations (« selon le ministère… »). Pas d'adjectifs de jugement. Si tu ne reçois qu'un seul "
        "article, attribue le fait au média dans le résumé (« selon The Daily Star… ») : il n'est pas encore recoupé.\n"
        f"4. Ne cite jamais ces noms : {avoid}. Écris à la place « {r['avoid_names_hint_fr']} » / « {r['avoid_names_hint_en']} ».\n"
        f"5. Mots interdits en français : {', '.join(r['forbidden_words_fr'])} ; en anglais : {', '.join(r['forbidden_words_en'])}.\n"
        "6. Format d'un sujet : un titre qui donne envie de lire et reste exact. Varie la forme d'un sujet à l'autre pour "
        "donner du rythme : un constat, un chiffre fort, un enjeu (« Hausse des salaires : qui paiera ? ») ou une question. "
        "Regarde les « sujets déjà écrits » : pas deux titres de même forme à la suite, une question au plus par sélection, "
        "et pas toujours « Bangladesh : » en tête. Puis 2 ou 3 phrases qui donnent LE FAIT (qui, quoi, combien, quand) ; "
        "puis une seule phrase « pourquoi ça compte » pour une marque ou quelqu'un qui achète des vêtements, sans rien inventer.\n"
        "8. Lisibilité pour un lecteur européen : écris les montants en clair (« 6 950 crores de takas », jamais « Tk6,950cr »), "
        "explique en quelques mots tout sigle (USTR = représentant américain au commerce). Pas plus de 3 nombres par résumé.\n"
        "9. Quand un chiffre vient d'une partie intéressée (organisation patronale, entreprise, syndicat, gouvernement), "
        "attribue-le et décris le fait en mots neutres, sans reprendre son vocabulaire (pas « coûts improductifs » ni "
        "« payés sans production » : « salaires versés pendant l'arrêt des usines »).\n"
        "7. Réponds {\"doublon\": true} seulement si les articles rapportent EXACTEMENT le même fait qu'un des « sujets "
        "déjà écrits » (même événement, mêmes chiffres). Un autre fait sur le même thème (par exemple des licenciements "
        "après une hausse de salaire déjà traitée) n'est PAS un doublon.\n"
        'Réponds en JSON : {"same_event": true, "fr": {"title": "titre de 10 mots maximum", "summary": "2 ou 3 phrases", '
        '"why": "1 phrase", "keywords": ["3 mots-clés"]}, "en": {"title": "...", "summary": "...", "why": "...", "keywords": ["..."]}}'
    )


def write_item(group: list[dict], deja: list[str] | None = None) -> dict | None:
    srcs = [{"outlet": g["outlet"], "title": g["title"], "summary": g["summary"], "published": g["published"],
             "text": (g.get("text") or "")[:3000]} for g in group]
    payload = json.dumps(srcs, ensure_ascii=False)
    if deja:
        payload += "\n\nSujets déjà écrits : " + json.dumps(deja, ensure_ascii=False)
    try:
        res = ai.chat_json(_system(), payload, max_tokens=800)
    except ai.AIError as e:
        log_event("ai_fallback", where="brief", error=str(e)[:200])
        return None
    if res.get("doublon"):
        return {"rejected": "Même sujet qu'un autre sujet déjà écrit."}
    if len(group) > 1 and not res.get("same_event"):
        return {"rejected": "Les articles ne rapportent pas le même fait (vérification par l'IA)."}
    for lang in ("fr", "en"):
        part = res.get(lang) or {}
        txt = " ".join([part.get("title", ""), part.get("summary", ""), part.get("why", ""), " ".join(part.get("keywords") or [])])
        problems = ai.check_text(txt, payload, lang)
        if problems or not part.get("summary"):
            log_event("ai_rejected", where="brief", lang=lang, problems=problems)
            return {"rejected": "Texte refusé par les garde-fous : " + "; ".join(problems or ["résumé vide"])}
    return {"fr": res["fr"], "en": res["en"]}


def fallback_item(group: list[dict]) -> dict:
    """Sans IA : le titre du premier article, sans traduction, signalé comme tel."""
    first = group[0]
    return {
        "fr": {"title": first["title"], "summary": "Résumé et traduction en attente : l'IA n'a pas répondu (voir le journal du jour).", "keywords": []},
        "en": {"title": first["title"], "summary": first["summary"][:280], "keywords": []},
        "untranslated": True,
    }


def already_published(n_briefs: int = 3) -> tuple[set[str], list[str]]:
    """Liens et titres des dernières sélections, pour ne pas reprendre un sujet déjà traité."""
    urls, titles = set(), []
    for f in sorted((DATA / "briefs").glob("*.json"), reverse=True)[:n_briefs]:
        for it in (load(f, {}) or {}).get("items", []):
            titles.append(it["fr"]["title"])
            urls.update((s.get("url") or "").split("?")[0] for s in it.get("sources", []))
    return urls, titles


def is_brief_day() -> bool:
    import os
    if os.environ.get("MIB_FORCE_BRIEF") in ("1", "true"):
        return True
    return now().weekday() == int(config("site").get("brief_weekday", 0))


def gather() -> dict:
    """Tous les jours : lit les flux et met les articles sur le textile de côté."""
    conf = config("feeds")
    items, errors = read_feeds(conf)
    rel = [it for it in items if relevant(it, conf)]
    pool = pool_add(rel)
    return {"articles_read": len(items), "relevant": len(rel), "pool": len(pool), "feed_errors": errors}


MIN_TEXT = 600  # caractères de texte d'article lus au minimum pour qu'un sujet soit rédigé


def coherence(items: list[dict]) -> list[str]:
    """Relecture croisée : les sujets de la semaine se contredisent-ils (dates, montants, statut d'une décision) ?"""
    lines = [{"n": n + 1, "titre": i["fr"]["title"], "resume": i["fr"]["summary"]} for n, i in enumerate(items)]
    system = ("Tu relis les sujets d'une même sélection avant publication. Signale seulement les contradictions réelles "
              "entre deux sujets (une date, un montant, une décision dite adoptée dans l'un et en projet dans l'autre). "
              'Réponds en JSON : {"contradictions": ["Sujets 2 et 4 : ..."]}, liste vide si rien ne se contredit.')
    try:
        res = ai.chat_json(system, json.dumps(lines, ensure_ascii=False), max_tokens=600)
    except Exception as e:  # la relecture croisée aide, elle ne bloque jamais la sélection
        log_event("ai_fallback", where="coherence", error=str(e)[:200])
        return []
    return [str(x)[:400] for x in res.get("contradictions", []) if x][:5]


def run(gathered: dict | None = None) -> dict:
    """Le jour de la sélection : regroupe la réserve de la semaine, choisit, rédige."""
    site = config("site")
    g = gathered or gather()
    done_urls, done_titles = already_published()
    pool = [it for it in load(POOL / "reserve.json", {"items": []})["items"]
            if (it.get("url") or "").split("?")[0] not in done_urls and not excluded(it, site)]
    groups = ai_cluster(pool)
    if groups is None:
        groups = [{"items": grp, "importance": 2} for grp in cluster(pool)]
    cands, left = select(groups, site["max_brief_items"], site.get("max_single_source_items", 3))
    max_items, max_single = site["max_brief_items"], site.get("max_single_source_items", 3)
    max_fil = site.get("max_items_per_story", 2)
    items, rejected = [], []
    queue = list(cands)
    while queue:
        if len(items) >= max_items:
            left.extend(queue)
            break
        if len(items) == max_items - 1 and not any(i.get("theme") in OPEN_THEMES for i in items):
            # Dernière place : un sujet ouvert (industrie, environnement, Europe) s'il y en a un dans la réserve.
            pick = next((g for g in queue if g.get("theme") in OPEN_THEMES), None) or \
                next((g for g in sorted(left, key=lambda x: x["importance"], reverse=True)
                      if g.get("theme") in OPEN_THEMES and g["importance"] >= 2), None)
            if pick is not None:
                (queue if pick in queue else left).remove(pick)
                queue.insert(0, pick)
        grp = queue.pop(0)
        fil = grp.get("fil")
        if fil and sum(1 for i in items if i.get("fil") == fil) >= max_fil:
            # Une même histoire ne remplit pas la semaine : au plus max_fil sujets par fil.
            left.append(grp)
            continue
        group = independent(grp["items"])[:4]
        if len(group) < 2 and sum(1 for i in items if i["status"] == "a_confirmer") >= max_single:
            left.append(grp)
            continue
        for x in group:
            x["url"], x["text"] = fulltext.article_text(x["url"])
        if ai.provider() and not any(len(x.get("text") or "") >= MIN_TEXT for x in group):
            # Pas de texte, pas de sujet : un titre seul ne permet ni de vérifier ni de raconter.
            rejected.append({"titles": [x["title"] for x in group], "reason": "Texte de l'article introuvable (titre seul)"})
            continue
        deja = done_titles + [c["fr"]["title"] for c in items]
        text = write_item(group, deja) if ai.provider() else fallback_item(group)
        if text and text.get("rejected", "").startswith("Les articles ne rapportent pas") and \
                sum(1 for i in items if i["status"] == "a_confirmer") < max_single:
            # Regroupement trop large : on garde l'article le plus complet, seul, « à confirmer ».
            best = max(group, key=lambda x: len(x.get("text") or ""))
            text2 = write_item([best], deja)
            if text2 and not text2.get("rejected"):
                group, text = [best], text2
        if text is None:
            text = fallback_item(group)
        if text.get("rejected"):
            rejected.append({"titles": [x["title"] for x in group], "reason": text["rejected"]})
            continue
        multi = len(group) >= 2
        item_id = hashlib.sha256("|".join(sorted(x["url"] for x in group)).encode()).hexdigest()[:10]
        items.append({
            "id": item_id, **{k: text[k] for k in ("fr", "en")}, "untranslated": text.get("untranslated", False),
            "status": "recoupe" if multi else "a_confirmer", "importance": grp["importance"],
            "fil": grp.get("fil", ""), "theme": grp.get("theme", ""),
            "full_text_read": sum(1 for x in group if x.get("text")),
            "sources": [{"outlet": x["outlet"], "title": x["title"], "url": x["url"], "published": x["published"]} for x in group],
        })
    multi_left = [x for x in left if len(outlets(x["items"])) >= 2]
    brief = {
        "date": today(), "period": "semaine", "generated_at": now().isoformat(timespec="seconds"), "ai": ai.label(),
        "stats": {"articles_read": g["articles_read"], "relevant": len(pool), "topics": len(groups),
                  "confirmed": sum(1 for i in items if i["status"] == "recoupe"),
                  "single_source": sum(1 for i in items if i["status"] == "a_confirmer"),
                  "left_aside": len(left), "rejected": len(rejected)},
        "items": items,
    }
    aside = [{"outlet": x["items"][0]["outlet"], "title": x["items"][0]["title"], "url": x["items"][0]["url"],
              "sources": len(outlets(x["items"])), "importance": x["importance"]}
             for x in sorted(left, key=lambda x: (x["importance"], len(outlets(x["items"]))), reverse=True)]
    review = {"unconfirmed": aside[:25], "multi_left": len(multi_left), "rejected": rejected, "feed_errors": g["feed_errors"],
              "coherence": coherence(items) if ai.provider() and len(items) > 1 else []}
    save(DATA / "briefs" / f"{brief['date']}.json", brief)
    return {"brief": brief, "review": review}
