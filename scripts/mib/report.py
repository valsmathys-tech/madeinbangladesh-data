"""Rapport de relecture : le corps de la demande de validation envoyée chaque matin."""
from __future__ import annotations

from . import ai
from .common import ROOT, config, today


def write(rc: dict, rb: dict) -> str:
    b, rev = rb["brief"], rb["review"]
    site = config("site")
    L = [f"## Brief du {today()} : à relire avant publication", ""]
    L.append(f"**Pour publier :** clique sur *Merge pull request*, puis *Confirm*. Le site se met à jour en deux minutes.")
    L.append("**Pour corriger :** ouvre *Files changed*, clique sur les trois points du fichier `data/briefs/…json`, puis *Edit file*. "
             "Change le texte entre guillemets, enregistre, puis publie.")
    L.append("**Pour ne pas publier :** clique sur *Close pull request*. Sans réponse, la demande se ferme seule au bout de "
             f"{site['stale_pr_days']} jours.")
    L.append("")
    L.append(f"Rédaction : {ai.label()} · {b['stats']['articles_read']} articles lus · {b['stats']['relevant']} sur le textile · "
             f"{b['stats']['confirmed']} sujet(s) recoupé(s) par deux médias ou plus.")
    L.append("")
    if b["items"]:
        for i, it in enumerate(b["items"], 1):
            fr, en = it["fr"], it["en"]
            L.append(f"### {i}. {fr.get('titre') or fr.get('title')}")
            L.append(f"**{fr.get('chapo') or fr.get('summary', '')}**")
            if fr.get("exergue"):
                L.append(f"> {fr['exergue']}")
            body = "\n\n".join((f"**{p['intertitre']}**\n\n" if p.get("intertitre") else "") + p.get("texte", "") for p in fr.get("corps") or [])
            if body:
                L.append(f"<details><summary>Lire l'article complet en français</summary>\n\n{body}\n\n</details>")
            for c in it.get("citations") or []:
                L.append(f"- Citation vérifiée mot pour mot ({c.get('media')}) : « {c.get('original')} » — {c.get('qui')}")
            L.append(f"*EN : {en.get('titre') or en.get('title')}*")
            L.append("Sources : " + " · ".join(f"[{s['outlet']}]({s['url']})" for s in it["sources"])
                     + f" · texte complet lu pour {it.get('full_text_read', 0)} sur {len(it['sources'])}")
            if it.get("untranslated"):
                L.append("> Article en attente : l'IA n'a pas répondu.")
            L.append("")
    else:
        L.append("_Aucun sujet recoupé aujourd'hui : rien ne sera publié dans le brief._")
        L.append("")
    if rev["unconfirmed"]:
        L.append("<details><summary>Sujets écartés car rapportés par un seul média (" + str(len(rev["unconfirmed"])) + ")</summary>\n")
        for u in rev["unconfirmed"]:
            L.append(f"- {u['title']} ({u['outlet']}) {u['url']}")
        L.append("\n</details>\n")
    if rev["rejected"]:
        L.append("<details><summary>Textes refusés par les garde-fous (" + str(len(rev["rejected"])) + ")</summary>\n")
        for r in rev["rejected"]:
            L.append(f"- {r['reason']} : {' / '.join(r['titles'])}")
        L.append("\n</details>\n")
    L.append("## Chiffres")
    if rc["anomalies"]:
        L.append("**À vérifier, changement brusque :**")
        L += [f"- {a}" for a in rc["anomalies"]]
    if rc["changes"]:
        L.append("Mis à jour ce matin :")
        L += [f"- {c}" for c in rc["changes"]]
    else:
        L.append("Aucun chiffre n'a changé.")
    errors = rc["errors"] + rev["feed_errors"]
    if errors:
        L.append("")
        L.append("<details><summary>Sources non lues ce matin (" + str(len(errors)) + ")</summary>\n")
        L += [f"- {e}" for e in errors]
        L.append("\n</details>")
    text = "\n".join(L) + "\n"
    (ROOT / "_report.md").write_text(text, encoding="utf-8")
    return text
