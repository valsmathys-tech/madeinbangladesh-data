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
from .common import DATA, FetchError, config, fetch, log_event, now, save, today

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


# ------------------------------------------------------------------ rédaction
def _system() -> str:
    r = config("rules")
    avoid = ", ".join(r["avoid_names"])
    return (
        "Tu rédiges le brief quotidien de Made in Bangladesh : l'actualité du textile et de la confection au Bangladesh, "
        "pour des marques, des agences et des lecteurs européens.\n"
        f"Style français : {r['style_fr']}\nStyle anglais : {r['style_en']}\n"
        "Règles absolues :\n"
        "1. Tu reçois plusieurs articles de médias différents. Vérifie d'abord qu'ils rapportent bien le même fait. "
        "Si ce n'est pas le cas, réponds {\"same_event\": false}.\n"
        "2. N'écris que ce que disent les articles. Aucun fait, aucun nombre, aucune cause ou opinion ajoutés. "
        "Les nombres doivent apparaître tels quels dans les articles.\n"
        "3. Attribue les déclarations (« selon le ministère… »). Pas d'adjectifs de jugement.\n"
        f"4. Ne cite jamais ces noms : {avoid}. Écris à la place « {r['avoid_names_hint_fr']} » / « {r['avoid_names_hint_en']} ».\n"
        f"5. Mots interdits en français : {', '.join(r['forbidden_words_fr'])} ; en anglais : {', '.join(r['forbidden_words_en'])}.\n"
        "7. Si le sujet est au fond le même qu'une des « brèves déjà écrites aujourd'hui » (même marché, mêmes chiffres), "
        "réponds seulement {\"doublon\": true}.\n"
        "6. Format d'une brève : un titre informatif ; 2 ou 3 phrases qui donnent LE FAIT (qui, quoi, combien, quand), "
        "pas de phrase sur les sources elles-mêmes (le niveau de preuve est affiché à part) ; puis une seule phrase "
        "« pourquoi ça compte » pour une marque ou quelqu'un qui achète des vêtements, sans rien inventer.\n"
        'Réponds en JSON : {"same_event": true, "fr": {"title": "titre de 10 mots maximum", "summary": "2 ou 3 phrases", '
        '"why": "1 phrase", "keywords": ["3 mots-clés"]}, "en": {"title": "...", "summary": "...", "why": "...", "keywords": ["..."]}}'
    )


def write_item(group: list[dict], deja: list[str] | None = None) -> dict | None:
    srcs = [{"outlet": g["outlet"], "title": g["title"], "summary": g["summary"], "published": g["published"],
             "text": (g.get("text") or "")[:3000]} for g in group]
    payload = json.dumps(srcs, ensure_ascii=False)
    if deja:
        payload += "\n\nBrèves déjà écrites aujourd'hui : " + json.dumps(deja, ensure_ascii=False)
    try:
        res = ai.chat_json(_system(), payload, max_tokens=800)
    except ai.AIError as e:
        log_event("ai_fallback", where="brief", error=str(e)[:200])
        return None
    if res.get("doublon"):
        return {"rejected": "Même sujet qu'une autre brève du jour."}
    if not res.get("same_event"):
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
        text = write_item(group, [c["fr"]["title"] for c in confirmed]) if ai.provider() else fallback_item(group)
        if text is None:
            text = fallback_item(group)
        if text.get("rejected"):
            rejected.append({"titles": [x["title"] for x in group], "reason": text["rejected"]})
            continue
        item_id = hashlib.sha256("|".join(sorted(x["url"] for x in group)).encode()).hexdigest()[:10]
        confirmed.append({
            "id": item_id, **{k: text[k] for k in ("fr", "en")}, "untranslated": text.get("untranslated", False),
            "status": "recoupe", "full_text_read": sum(1 for x in group if x.get("text")),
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
