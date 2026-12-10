"""Relève les indicateurs, croise les sources, écrit data/indicators.json et l'historique."""
from __future__ import annotations

import hashlib
import json

from . import ai
from .common import DATA, FetchError, config, fmt_number, load, log_event, now, save, today
from .crosscheck import crosscheck_fact, crosscheck_series, is_anomaly
from .fetchers import FETCHERS

STATUS = None


def _display(ind: dict, value, lang: str) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):  # date
        y, m, d = value.split("-")
        months = {"fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
                  "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}
        mo = months[lang][int(m) - 1]
        return f"{int(d)} {mo} {y}" if lang == "fr" else f"{int(d)} {mo} {y}"
    v = value * ind.get("scale", 1)
    return fmt_number(v, ind.get("decimals", 0), lang)


def _template_plain(ind: dict, rec: dict) -> dict:
    """Texte type, sans IA : toujours disponible, toujours exact."""
    st = config("rules")["status"][rec["status"]]
    out = {}
    for lang in ("fr", "en"):
        if rec["value"] is None:
            out[lang] = {"keywords": [st[lang]], "sentence": {"fr": "Donnée en cours de collecte.", "en": "Data being collected."}[lang]}
            continue
        if rec.get("fact"):
            out[lang] = {"keywords": rec["fact"]["keywords"][lang], "sentence": rec["fact"]["claim"][lang]}
            continue
        unit = ind["unit"][lang]
        val = rec["display"][lang]
        pubs = [s["publisher"] if lang == "fr" else s.get("publisher_en", s["publisher"]) for s in rec["sources"] if s.get("ok")]
        src = (" et " if lang == "fr" else " and ").join(pubs)
        if lang == "fr":
            sentence = f"{ind['title']['fr']} : {val} {unit} en {rec['year']}, selon {src}."
        else:
            sentence = f"{ind['title']['en']}: {val} {unit} in {rec['year']}, according to {src}."
        out[lang] = {"keywords": [f"{val} {unit}", str(rec["year"]), st[lang]], "sentence": sentence}
    return out


def _ai_plain(ind: dict, rec: dict, template: dict) -> dict | None:
    rules = config("rules")
    facts = {
        "indicateur": ind["title"], "pourquoi": ind["why"], "annee": rec["year"],
        "valeur_affichee": rec["display"], "unite": ind.get("unit") or (rec.get("fact") or {}).get("unit"),
        "statut": rules["status"][rec["status"]], "raison_du_statut": rec["reason"],
        "texte_type": template, "ce_qu_on_ne_sait_pas": rec.get("unknowns"),
        "sources": [{"editeur": s["publisher"], "valeur": s.get("value_display")} for s in rec["sources"] if s.get("ok")],
    }
    system = (
        "Tu rédiges pour Made in Bangladesh, une marque qui rend visible ce qu'il y a derrière l'étiquette d'un vêtement.\n"
        f"Style français : {rules['style_fr']}\nStyle anglais : {rules['style_en']}\n"
        "Tu ne fais que reformuler les faits fournis, pour qu'un lecteur non spécialiste comprenne en dix secondes. "
        "N'ajoute aucun fait, aucun nombre, aucune cause, aucun jugement. Garde exactement les nombres et les dates fournis, "
        "écrits comme dans valeur_affichee. Si le statut est « à confirmer », dis-le clairement.\n"
        f"Mots interdits en français : {', '.join(rules['forbidden_words_fr'])}. En anglais : {', '.join(rules['forbidden_words_en'])}.\n"
        'Réponds en JSON : {"fr": {"keywords": [3 à 4 mots-clés courts], "sentence": "une ou deux phrases"}, "en": {...}}'
    )
    try:
        res = ai.chat_json(system, json.dumps(facts, ensure_ascii=False), max_tokens=700)
    except ai.AIError as e:
        log_event("ai_fallback", indicator=ind["id"], error=str(e)[:200])
        return None
    allowed = json.dumps(facts, ensure_ascii=False) + " " + str(rec.get("year"))
    for lang in ("fr", "en"):
        part = res.get(lang) or {}
        txt = (part.get("sentence") or "") + " " + " ".join(part.get("keywords") or [])
        problems = ai.check_text(txt, allowed, lang)
        if problems or not part.get("sentence"):
            log_event("ai_rejected", indicator=ind["id"], lang=lang, problems=problems)
            return None
    return {"fr": res["fr"], "en": res["en"]}


def run() -> dict:
    rules = config("rules")
    indicators = config("indicators")
    facts = {f["id"]: f for f in (load(DATA / "facts.json", {}) or {}).get("facts", [])}
    previous = {i["id"]: i for i in (load(DATA / "indicators.json", {}) or {}).get("indicators", [])}
    report = {"anomalies": [], "errors": [], "changes": []}
    out = []

    for ind in indicators:
        rec = {"id": ind["id"], "kind": ind["kind"], "title": ind["title"], "why": ind["why"],
               "unit": ind.get("unit"), "sources": []}
        if ind["kind"] == "fact":
            fact = facts[ind["fact"]]
            cc = crosscheck_fact(fact, rules["min_independent_sources"])
            rec["fact"] = fact
            rec["unit"] = fact["unit"]
            rec["unknowns"] = fact.get("unknowns")
            for s in fact["sources"]:
                rec["sources"].append({**s, "ok": True, "value_display": {
                    "fr": _display(ind, s.get("value"), "fr"), "en": _display(ind, s.get("value"), "en")}})
            rec["checked_on"] = fact.get("checked_on")
        else:
            rec["unknowns"] = ind.get("unknowns")
            results = []
            for src in ind["sources"]:
                entry = {"type": src["type"], "publisher": src["publisher"], "publisher_en": src.get("publisher_en")}
                try:
                    r = FETCHERS[src["type"]](src)
                    results.append(r)
                    entry.update({k: r.get(k) for k in ("url", "api_url", "retrieved_at", "note", "source_updated", "entries")})
                    entry["values"] = dict(sorted(r["values"].items())[-15:])
                    entry["ok"] = bool(r["values"])
                except FetchError as e:
                    entry.update({"ok": False, "error": str(e)[:300]})
                    report["errors"].append(f"{ind['id']} / {src['publisher']} : {str(e)[:200]}")
                except Exception as e:  # un collecteur cassé ne doit pas bloquer les autres
                    entry.update({"ok": False, "error": f"{type(e).__name__}: {e}"[:300]})
                    report["errors"].append(f"{ind['id']} / {src['publisher']} : {type(e).__name__}: {e}"[:300])
                rec["sources"].append(entry)
            cc = crosscheck_series(ind, results, rules["min_independent_sources"])
            for s in rec["sources"]:
                v = (s.get("values") or {}).get(cc.get("year")) if cc.get("year") else None
                s["value"] = v
                s["value_display"] = {"fr": _display(ind, v, "fr"), "en": _display(ind, v, "en")}
            primary = next((s for s in rec["sources"] if s.get("ok")), None)
            rec["history"] = primary.get("values") if primary else {}

        rec.update({k: cc.get(k) for k in ("status", "year", "value", "reason", "divergence", "values_by_source")})
        rec["display"] = {"fr": _display(ind, rec["value"], "fr"), "en": _display(ind, rec["value"], "en")}

        # Reformulation : on ne rappelle l'IA que si les faits ont changé.
        fingerprint = hashlib.sha256(json.dumps(
            [rec["status"], rec["year"], rec["value"], rec.get("reason"), rec.get("unknowns")],
            ensure_ascii=False, default=str).encode()).hexdigest()[:16]
        old = previous.get(ind["id"])
        template = _template_plain(ind, rec)
        if old and old.get("fingerprint") == fingerprint and old.get("plain"):
            rec["plain"], rec["plain_by"] = old["plain"], old.get("plain_by", "modèle")
        else:
            gen = _ai_plain(ind, rec, template) if ai.provider() else None
            rec["plain"], rec["plain_by"] = (gen, ai.label()) if gen else (template, "modèle")
        rec["fingerprint"] = fingerprint

        if is_anomaly(old, rec, rules["anomaly_relative_change"]):
            rec["anomaly"] = True
            report["anomalies"].append(f"{ind['title']['fr']} : {fmt_number(old.get('value'))} → {fmt_number(rec['value'])} pour {rec['year']} (valeurs brutes de la source)")
        if not old or (old.get("value"), old.get("year"), old.get("status")) != (rec["value"], rec["year"], rec["status"]):
            unit_fr = (rec.get("unit") or {}).get("fr", "") if ind["kind"] == "series" else ""
            report["changes"].append(f"{ind['title']['fr']} : {rec['display']['fr']} {unit_fr} ({rec['year'] or 'pas encore de valeur'}), {rules['status'][rec['status']]['fr'].lower()}".replace("  ", " "))
            hist_path = DATA / "history" / f"{ind['id']}.json"
            hist = load(hist_path, [])
            hist.append({"date": today(), "year": rec["year"], "value": rec["value"], "status": rec["status"]})
            save(hist_path, hist)
        rec["updated_at"] = now().isoformat(timespec="seconds") if (not old or old.get("fingerprint") != fingerprint) else old.get("updated_at")
        out.append(rec)

    save(DATA / "indicators.json", {"generated_at": now().isoformat(timespec="seconds"), "ai": ai.label(), "indicators": out})
    return report
