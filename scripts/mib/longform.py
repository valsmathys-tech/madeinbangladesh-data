"""Article long, sur demande : écrit à partir des textes complets des sources, avec citations vérifiées
mot pour mot. Déclenché par un commentaire « article long N » dans la demande de relecture du brief."""
from __future__ import annotations

import json
import os
import re
import sys

from . import ai
from . import fulltext
from .common import DATA, config, load, log_event, save

LONG_MODEL = os.environ.get("MIB_AI_MODEL_LONG") or "claude-sonnet-5-5"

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


def write_long(group: list[dict], deja: list[dict] | None = None) -> dict | None:
    srcs = [{"media": g["outlet"], "titre": g["title"], "date": g["published"], "resume": g["summary"],
             "texte": g.get("text") or "(texte complet non disponible)"} for g in group]
    ctx = _context_pack()
    payload = json.dumps({"articles": srcs, **ctx, "deja_publie_aujourdhui": deja or []}, ensure_ascii=False)
    sources_text = " ".join(f"{g['title']} {g['summary']} {g.get('text') or ''}" for g in group)
    material = payload
    messages_extra = ""
    for attempt in range(2):
        try:
            res = ai.chat_json(_system(), payload + messages_extra, max_tokens=9000, model=LONG_MODEL, effort="medium")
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




def run(n: int) -> str:
    """Écrit l'article long de la brève n° n du brief le plus récent. Renvoie le texte du commentaire."""
    files = sorted((DATA / "briefs").glob("*.json"))
    if not files:
        return "Aucun brief trouvé."
    path = files[-1]
    brief = load(path)
    items = brief.get("items") or []
    if not 1 <= n <= len(items):
        return f"Il n'y a pas de brève n° {n} (le brief en compte {len(items)})."
    it = items[n - 1]
    group = []
    for s in it["sources"]:
        url, text = fulltext.article_text(s["url"])
        group.append({"outlet": s["outlet"], "title": s["title"], "url": url, "published": s.get("published"),
                      "summary": "", "text": text})
    res = write_long(group) if ai.provider() else None
    if not res or res.get("rejected"):
        reason = (res or {}).get("rejected") or "l'IA n'a pas répondu"
        return f"Article long non rédigé : {reason}."
    it["long"] = {"fr": res["fr"], "en": res["en"], "citations": res.get("citations") or [],
                  "rubrique": res.get("rubrique"), "full_text_read": sum(1 for g in group if g["text"]),
                  "model": LONG_MODEL}
    save(path, brief)
    return to_markdown(it, n)


def to_markdown(it: dict, n: int) -> str:
    lg, fr = it["long"], it["long"]["fr"]
    L = [f"## Article long (brève {n}) : {fr.get('titre', '')}", "", f"**{fr.get('chapo', '')}**", ""]
    for b in fr.get("corps") or []:
        if b.get("intertitre"):
            L += [f"### {b['intertitre']}", ""]
        L += [b.get("texte", ""), ""]
    if fr.get("exergue"):
        L += [f"> **Exergue :** {fr['exergue']}", ""]
    for c in lg["citations"]:
        L += [f"> « {c.get('fr', '')} » {c.get('qui', '')} (cité par {c.get('media', '')})",
              f"> Original : « {c.get('original', '')} »", ""]
    for title, key in (("Pour comprendre", "pour_comprendre"), ("Ce que ça change", "ce_que_ca_change"),
                       ("Ce qu'on ne sait pas encore", "inconnues")):
        vals = fr.get(key) or []
        if vals:
            L.append(f"**{title}**")
            L += [f"- {v['terme']} : {v['definition']}" if isinstance(v, dict) else f"- {v}" for v in vals]
            L.append("")
    if fr.get("chiffre"):
        L += [f"**Le chiffre :** {fr['chiffre'].get('valeur', '')} · {fr['chiffre'].get('legende', '')}", ""]
    L.append(f"<details><summary>Version anglaise : {lg['en'].get('titre', '')}</summary>\n")
    L += [lg["en"].get("chapo", ""), ""] + [b.get("texte", "") + "\n" for b in lg["en"].get("corps") or []]
    L.append("</details>\n")
    L.append(f"_Textes complets lus : {lg['full_text_read']} sur {len(it['sources'])}. "
             "Chaque nombre a été retrouvé dans les sources, chaque citation mot pour mot. "
             "Il est enregistré dans le brief : il sera publié avec lui si tu valides._")
    return "\n".join(L)
