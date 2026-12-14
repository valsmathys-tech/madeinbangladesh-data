"""Rapport de relecture : le corps de la demande de validation de la sélection de la semaine."""
from __future__ import annotations

from . import ai
from .common import ROOT, config, today


def write(rc: dict, rb: dict) -> str:
    b, rev = rb["brief"], rb["review"]
    site = config("site")
    L = [f"## Derrière l'étiquette, sélection du {today()} : à relire avant publication", ""]
    L.append(f"**Pour publier :** clique sur *Merge pull request*, puis *Confirm*. Le site se met à jour en deux minutes.")
    L.append("**Pour corriger :** ouvre *Files changed*, clique sur les trois points du fichier `data/briefs/…json`, puis *Edit file*. "
             "Change le texte entre guillemets, enregistre, puis publie.")
    L.append("**Pour ne pas publier :** clique sur *Close pull request*. Sans réponse, la demande se ferme seule au bout de "
             f"{site['stale_pr_days']} jours.")
    L.append("")
    st = b["stats"]
    L.append(f"Rédaction : {ai.label()} · {st['relevant']} articles sur le textile mis de côté cette semaine · "
             f"{st['topics']} sujets · {st['confirmed']} recoupé(s) par deux médias ou plus · "
             f"{st['single_source']} à confirmer (un seul média, attribué dans le texte).")
    L.append("**Pour un article long :** écris en commentaire `article long 1` (le numéro du sujet). "
             "L'article complet arrive ici en commentaire en quelques minutes, à relire avant de publier.")
    L.append("")
    if b["items"]:
        for i, it in enumerate(b["items"], 1):
            tag = "Recoupé" if it.get("status", "recoupe") == "recoupe" else "À confirmer"
            L.append(f"### {i}. {it['fr']['title']} ({tag})")
            L.append(it["fr"]["summary"])
            if it["fr"].get("why"):
                L.append(f"**Pourquoi ça compte :** {it['fr']['why']}")
            L.append(f"*EN : {it['en']['title']} — {it['en']['summary']}*")
            L.append("Sources : " + " · ".join(f"[{s['outlet']}]({s['url']})" for s in it["sources"]))
            if it.get("untranslated"):
                L.append("> Traduction en attente : l'IA n'a pas répondu. Le texte anglais est celui de la source.")
            L.append("")
    else:
        L.append("_Aucun sujet retenu cette semaine : rien ne sera publié._")
        L.append("")
    if rev.get("coherence"):
        L.append("**À vérifier avant de fusionner (relecture croisée des sujets) :**")
        L += [f"- {c}" for c in rev["coherence"]]
        L.append("")
    if rev["unconfirmed"]:
        L.append("<details><summary>Sujets laissés de côté cette semaine (" + str(len(rev["unconfirmed"])) + ")</summary>\n")
        L.append("Classés par importance (1 à 5, estimée par l'IA).\n")
        for u in rev["unconfirmed"]:
            L.append(f"- [{u.get('importance', '?')}/5, {u.get('sources', 1)} média(s)] {u['title']} ({u['outlet']}) {u['url']}")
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
