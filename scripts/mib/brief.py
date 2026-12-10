"""Brief quotidien : lit la presse, ne garde que ce que deux médias indépendants rapportent, rédige en FR et EN."""
from __future__ import annotations

import email.utils
import hashlib
import html
import json
import re
import xml.etree.ElementTree as ET

from . import ai
from .common import DATA, FetchError, config, fetch, log_event, now, save, today

STOP = set("""a an the and or of to in on for at by with from as is are was were be been has have had it its this that
these those will would could should may might not no new says said say after over amid into about than more most up out
bangladesh bangladeshi dhaka govt government country year years per cent percent tk taka us""".split())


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
    root = ET.fromstring(xml_bytes)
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
        out.append({"outlet": src_outlet, "title": title, "url": link, "summary": desc[:600],
                    "published": _parse_date(pub), "via": outlet if aggregator else None})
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
    return {w for w in words if (len(w) > 2 or w.isdigit()) and w not in STOP}


def relevant(it: dict, conf: dict) -> bool:
    toks = tokens(it["title"] + " " + it["summary"])
    return len(toks & set(conf["keywords"])) >= conf["min_keyword_hits"]


def similarity(a: dict, b: dict) -> float:
    ta, tb = tokens(a["title"]), tokens(b["title"])
    if not ta or not tb:
        return 0.0
    j = len(ta & tb) / len(ta | tb)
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
    return {g["outlet"].strip().lower() for g in group}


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
        "2. N'écris que ce que les articles disent tous les deux. Aucun fait, aucun nombre, aucune cause ou opinion ajoutés. "
        "Les nombres doivent apparaître tels quels dans les articles.\n"
        "3. Attribue les déclarations (« selon le ministère… »). Pas d'adjectifs de jugement.\n"
        f"4. Ne cite jamais ces noms : {avoid}. Écris à la place « {r['avoid_names_hint_fr']} » / « {r['avoid_names_hint_en']} ».\n"
        f"5. Mots interdits en français : {', '.join(r['forbidden_words_fr'])} ; en anglais : {', '.join(r['forbidden_words_en'])}.\n"
        'Réponds en JSON : {"same_event": true, "fr": {"title": "titre de 10 mots maximum", "summary": "2 phrases maximum", '
        '"keywords": ["3 mots-clés"]}, "en": {"title": "...", "summary": "...", "keywords": ["..."]}}'
    )


def write_item(group: list[dict]) -> dict | None:
    srcs = [{"outlet": g["outlet"], "title": g["title"], "summary": g["summary"], "published": g["published"]} for g in group]
    payload = json.dumps(srcs, ensure_ascii=False)
    try:
        res = ai.chat_json(_system(), payload, max_tokens=800)
    except ai.AIError as e:
        log_event("ai_fallback", where="brief", error=str(e)[:200])
        return None
    if not res.get("same_event"):
        return {"rejected": "Les articles ne rapportent pas le même fait (vérification par l'IA)."}
    for lang in ("fr", "en"):
        part = res.get(lang) or {}
        txt = " ".join([part.get("title", ""), part.get("summary", ""), " ".join(part.get("keywords") or [])])
        problems = ai.check_text(txt, payload, lang)
        if problems or not part.get("summary"):
            log_event("ai_rejected", where="brief", lang=lang, problems=problems)
            return {"rejected": "Texte refusé par les garde-fous : " + "; ".join(problems or ["résumé vide"])}
    return {"fr": res["fr"], "en": res["en"]}


def fallback_item(group: list[dict]) -> dict:
    """Sans IA : le titre du premier article, sans traduction, signalé comme tel."""
    first = group[0]
    return {
        "fr": {"title": first["title"], "summary": "Résumé et traduction en attente : la clé d'IA n'est pas configurée.", "keywords": []},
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
        per_outlet = {}
        for x in g:
            per_outlet.setdefault(x["outlet"].lower(), x)
        group = list(per_outlet.values())[:4]
        text = write_item(group) if ai.provider() else fallback_item(group)
        if text is None:
            text = fallback_item(group)
        if text.get("rejected"):
            rejected.append({"titles": [x["title"] for x in group], "reason": text["rejected"]})
            continue
        item_id = hashlib.sha256("|".join(sorted(x["url"] for x in group)).encode()).hexdigest()[:10]
        confirmed.append({
            "id": item_id, **{k: text[k] for k in ("fr", "en")}, "untranslated": text.get("untranslated", False),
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
