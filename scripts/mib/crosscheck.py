"""Croisement des sources : le statut de chaque chiffre est calculé, jamais saisi.

Règle de Made in Bangladesh : jamais une seule source. Un chiffre est « recoupé » seulement si
au moins deux sources indépendantes (éditeurs différents) donnent la même valeur, à la tolérance près.
Sinon il est « à confirmer », et on dit pourquoi.
"""
from __future__ import annotations


def _agree(a: float, b: float, tol_abs: float | None, tol_rel: float | None) -> bool:
    if tol_abs is not None and abs(a - b) <= tol_abs:
        return True
    if tol_rel is not None and max(abs(a), abs(b)) > 0 and abs(a - b) / max(abs(a), abs(b)) <= tol_rel:
        return True
    return a == b


def _publisher_key(s: dict) -> str:
    return (s.get("publisher") or s.get("url") or "").strip().lower()


def crosscheck_series(ind: dict, results: list[dict], min_sources: int = 2) -> dict:
    """results = sorties des collecteurs réussis (dans l'ordre de config : la première est la source principale)."""
    tol_abs, tol_rel = ind.get("tolerance_abs"), ind.get("tolerance_rel")
    ok = [r for r in results if r.get("values")]
    if not ok:
        return {"status": "en_attente", "year": None, "value": None,
                "reason": {"fr": "Aucune source n'a encore pu être lue.", "en": "No source could be read yet."}}

    fiscal = {(s.get("publisher") or "").lower() for s in ind.get("sources", []) if s.get("period") == "fiscal_jul_jun"}
    if fiscal and len(ok) >= 2:
        res = _crosscheck_fiscal(ind, ok, fiscal, tol_abs, tol_rel)
        if res:
            return res

    publishers = {_publisher_key(r) for r in ok}
    years = sorted({y for r in ok for y in r["values"]}, reverse=True)
    for y in years:
        having = [r for r in ok if y in r["values"]]
        indep = {_publisher_key(r) for r in having}
        if len(indep) < min_sources:
            continue
        ref = having[0]["values"][y]
        agreeing = [r for r in having if _agree(ref, r["values"][y], tol_abs, tol_rel)]
        if len({_publisher_key(r) for r in agreeing}) >= min_sources:
            return {"status": "recoupe", "year": y, "value": ref,
                    "values_by_source": {r["publisher"]: r["values"][y] for r in having},
                    "reason": {"fr": f"{len(agreeing)} sources indépendantes concordent pour {y}.",
                               "en": f"{len(agreeing)} independent sources agree for {y}."}}
        return {"status": "a_confirmer", "year": y, "value": ref, "divergence": True,
                "values_by_source": {r["publisher"]: r["values"][y] for r in having},
                "reason": {"fr": f"Les sources ne concordent pas pour {y} : l'écart dépasse la tolérance.",
                           "en": f"Sources disagree for {y}: the gap exceeds the tolerance."}}

    # Aucune année couverte par deux sources : on montre la plus récente, en « à confirmer ».
    best = max(ok, key=lambda r: max(r["values"]))
    y = max(best["values"])
    if len(publishers) < min_sources:
        reason = {"fr": "Une seule source disponible pour l'instant.", "en": "Only one source available so far."}
    else:
        reason = {"fr": f"Seule une source couvre {y}.", "en": f"Only one source covers {y}."}
    return {"status": "a_confirmer", "year": y, "value": best["values"][y],
            "values_by_source": {best["publisher"]: best["values"][y]}, "reason": reason}


def _fr(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _crosscheck_fiscal(ind: dict, ok: list[dict], fiscal: set, tol_abs, tol_rel) -> dict | None:
    """Source principale en année civile, autre source en année budgétaire du Bangladesh (juillet à juin).
    L'année budgétaire Y couvre juillet Y-1 à juin Y : on la compare à la moyenne des années civiles Y-1 et Y
    de la source principale. Le chiffre affiché reste celui de la source principale (année civile)."""
    sc = ind.get("scale") or 1
    uf, ue = (ind.get("unit") or {}).get("fr", ""), (ind.get("unit") or {}).get("en", "")
    main = ok[0]
    others = [r for r in ok[1:] if _publisher_key(r) in fiscal]
    if _publisher_key(main) in fiscal or not others:
        return None
    mv = main["values"]
    y = max(mv)
    py = type(y)(int(y) - 1)
    for o in others:
        ov = o["values"]
        if y in ov and py in mv:
            equiv = (mv[py] + mv[y]) / 2
            same = _agree(equiv, ov[y], tol_abs, tol_rel)
            vals = {main["publisher"]: mv[y], o["publisher"]: ov[y]}
            if same:
                return {"status": "recoupe", "year": y, "value": mv[y], "values_by_source": vals,
                        "reason": {"fr": f"Les deux sources concordent une fois ramenées à la même période : "
                                         f"moyenne {py}-{y} en année civile {_fr(equiv * sc)} {uf}, année budgétaire {py}-{y} "
                                         f"{_fr(ov[y] * sc)} {uf}. Le chiffre affiché est celui de l'année civile {y}.",
                                   "en": f"The two sources agree once put on the same period: {py}-{y} calendar-year average "
                                         f"{equiv * sc:.1f} {ue}, fiscal year {py}-{y} {ov[y] * sc:.1f} {ue}. The figure shown is calendar year {y}."}}
            return {"status": "a_confirmer", "year": y, "value": mv[y], "divergence": True, "values_by_source": vals,
                    "reason": {"fr": f"Même ramenées à la même période, les sources divergent ({_fr(equiv * sc)} contre {_fr(ov[y] * sc)} {uf}).",
                               "en": f"Even on the same period, the sources disagree ({equiv * sc:.1f} vs {ov[y] * sc:.1f} {ue})."}}
    return None


def crosscheck_fact(fact: dict, min_sources: int = 2) -> dict:
    agree, differ = [], []
    for s in fact.get("sources", []):
        (agree if s.get("value") == fact["value"] else differ).append(s)
    n = len({_publisher_key(s) for s in agree})
    res = {"value": fact["value"], "year": (fact.get("valid_from") or "")[:4] or None,
           "values_by_source": {s["publisher"]: s.get("value") for s in fact.get("sources", [])}}
    if n >= min_sources:
        res["status"] = "recoupe"
        res["reason"] = {"fr": f"{n} sources indépendantes donnent cette valeur.",
                         "en": f"{n} independent sources give this value."}
    else:
        res["status"] = "a_confirmer"
        res["reason"] = {"fr": "Moins de deux sources indépendantes donnent cette valeur.",
                         "en": "Fewer than two independent sources give this value."}
    if differ:
        res["divergence"] = True
        res["reason"]["fr"] += f" {len(differ)} source(s) donne(nt) une autre valeur : voir le détail."
        res["reason"]["en"] += f" {len(differ)} source(s) give another value: see details."
    return res


def is_anomaly(old: dict | None, new: dict, threshold: float) -> bool:
    """Un changement brusque d'une même année doit être relu par un humain."""
    if not old or old.get("year") != new.get("year"):
        return False
    a, b = old.get("value"), new.get("value")
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or a == 0:
        return False
    return abs(b - a) / abs(a) > threshold
