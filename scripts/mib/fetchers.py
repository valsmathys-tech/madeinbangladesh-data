"""Collecteurs : un par type de source. Chacun renvoie des valeurs par année, avec la trace de leur origine.

Format renvoyé :
{
  "publisher": "...", "publisher_en": "...",
  "url": page lisible par un humain (le lien « vérifier » du site),
  "api_url": adresse exacte interrogée par le robot,
  "values": {"2024": 9.7, ...},
  "retrieved_at": "2026-12-10T05:00:00+00:00",
  "note": "..."
}
"""
from __future__ import annotations

import os
import re
import urllib.parse

from .common import DATA, FetchError, fetch_json, load, now

COUNTRY_ISO3 = "BGD"


def _base(src: dict) -> dict:
    return {
        "type": src["type"],
        "publisher": src.get("publisher", ""),
        "publisher_en": src.get("publisher_en", src.get("publisher", "")),
        "retrieved_at": now().isoformat(timespec="seconds"),
        "values": {},
    }


# ---------------------------------------------------------------- Banque mondiale
def worldbank(src: dict) -> dict:
    ind = src["indicator"]
    out = _base(src)
    out["api_url"] = f"https://api.worldbank.org/v2/country/{COUNTRY_ISO3}/indicator/{ind}?format=json&per_page=80"
    out["url"] = f"https://data.worldbank.org/indicator/{ind}?locations=BD"
    payload = fetch_json(out["api_url"])
    out["values"] = parse_worldbank(payload)
    if payload and isinstance(payload, list) and payload[0].get("lastupdated"):
        out["source_updated"] = payload[0]["lastupdated"]
    return out


def parse_worldbank(payload) -> dict:
    if not isinstance(payload, list) or len(payload) < 2 or not payload[1]:
        return {}
    return {row["date"]: float(row["value"]) for row in payload[1] if row.get("value") is not None}


# ---------------------------------------------------------------- FMI (World Economic Outlook)
def imf(src: dict) -> dict:
    ind = src["indicator"]
    out = _base(src)
    out["api_url"] = f"https://www.imf.org/external/datamapper/api/v1/{ind}/{COUNTRY_ISO3}"
    out["url"] = f"https://www.imf.org/external/datamapper/{ind}@WEO/{COUNTRY_ISO3}"
    payload = fetch_json(out["api_url"])
    out["values"] = parse_imf(payload, ind)
    out["note"] = "Les années futures du FMI sont des prévisions : elles sont écartées."
    return out


def parse_imf(payload, ind: str, last_year: int | None = None) -> dict:
    last_year = last_year or now().year - 1
    try:
        series = payload["values"][ind][COUNTRY_ISO3]
    except (KeyError, TypeError):
        return {}
    return {y: float(v) for y, v in series.items() if v is not None and int(y) <= last_year}


# ---------------------------------------------------------------- Eurostat Comext (JSON-stat)
COMEXT = "https://ec.europa.eu/eurostat/api/comext/dissemination/statistics/1.0/data/DS-045409"


def eurostat_comext(src: dict) -> dict:
    out = _base(src)
    out["url"] = "https://ec.europa.eu/eurostat/databrowser/view/ds-045409/default/table"
    errors = []
    # Les codes exacts des dimensions varient selon les versions de l'API : on essaie les variantes connues.
    for reporter in ("EU", "EU27_2020"):
        params = [("format", "JSON"), ("lang", "en"), ("reporter", reporter), ("partner", "BD"),
                  ("flow", "1"), ("indicators", "VALUE_IN_EUROS")]
        params += [("product", p) for p in src["products"]]
        url = COMEXT + "?" + urllib.parse.urlencode(params)
        try:
            payload = fetch_json(url, timeout=90)
            values = parse_jsonstat_by_year(payload)
            if values:
                out["api_url"] = url
                out["values"] = values
                out["note"] = "Importations de l'UE depuis le Bangladesh, chapitres 61 et 62, en euros. Seules les années complètes sont gardées."
                return out
            errors.append(f"{reporter}: réponse vide")
        except FetchError as e:
            errors.append(str(e)[:160])
    raise FetchError("Comext: " + " | ".join(errors))


_MONTH = re.compile(r"^(\d{4})(?:[-M]?(\d{2}))?$")


def parse_jsonstat_by_year(payload) -> dict:
    """Additionne toutes les cellules (produits 61 + 62) par année. Une année mensuelle n'est gardée que complète."""
    if not payload or "value" not in payload:
        return {}
    dims = payload["id"]
    sizes = payload["size"]
    tdim = next((d for d in dims if d.lower() in ("time", "time_period", "period")), dims[-1])
    tindex = payload["dimension"][tdim]["category"]["index"]
    if isinstance(tindex, list):
        tindex = {k: i for i, k in enumerate(tindex)}
    inv = {i: k for k, i in tindex.items()}
    tpos = dims.index(tdim)
    stride = 1
    for s in sizes[tpos + 1:]:
        stride *= s
    raw = payload["value"]
    items = raw.items() if isinstance(raw, dict) else enumerate(raw)
    per_period: dict[str, float] = {}
    for k, v in items:
        if v is None:
            continue
        t = (int(k) // stride) % sizes[tpos]
        label = inv[t]
        per_period[label] = per_period.get(label, 0.0) + float(v)
    annual: dict[str, float] = {}
    monthly: dict[str, float] = {}
    months: dict[str, set] = {}
    for label, v in per_period.items():
        m = _MONTH.match(label.replace(" ", ""))
        if not m:
            continue
        y, mo = m.group(1), m.group(2)
        if mo:
            monthly[y] = monthly.get(y, 0.0) + v
            months.setdefault(y, set()).add(mo)
        else:
            annual[y] = annual.get(y, 0.0) + v
    # Une année publiée en total annuel ET en mois ne doit pas être comptée deux fois : le total annuel prime.
    out = {y: v for y, v in monthly.items() if len(months[y]) == 12}
    out.update(annual)
    return out


# ---------------------------------------------------------------- Open Supply Hub
def oshub(src: dict) -> dict:
    out = _base(src)
    token = os.environ.get(src.get("secret", "OSHUB_API_TOKEN"), "")
    out["url"] = "https://opensupplyhub.org/facilities?countries=BD"
    out["api_url"] = "https://opensupplyhub.org/api/facilities/?countries=BD&pageSize=1"
    if not token:
        raise FetchError("Clé Open Supply Hub absente (secret OSHUB_API_TOKEN) : accès à demander.")
    payload = fetch_json(out["api_url"], headers={"Authorization": f"Token {token}"})
    out["values"] = {str(now().year): float(payload.get("count", 0))}
    return out


# ---------------------------------------------------------------- Relevés manuels
def manual(src: dict) -> dict:
    out = _base(src)
    rows = (load(DATA / "manual.json", {}) or {}).get(src["key"], [])
    out["api_url"] = None
    out["url"] = rows[-1]["url"] if rows else None
    vals = {}
    for r in rows:
        if r.get("currency") == "USD":
            # Relevé en dollars : converti en euros au cours moyen BCE de la période (calculé à chaque passage).
            r["eur_per_usd"], r["ecb_url"] = ecb_usd_rate(r["period"])
            r["value"] = round(float(r["value_usd"]) / r["eur_per_usd"])
        vals[str(r["year"])] = float(r["value"])
    out["values"] = vals
    out["entries"] = rows
    if not rows:
        raise FetchError("Aucun relevé manuel saisi pour l'instant (data/manual.json).")
    out["retrieved_at"] = rows[-1].get("published") or out["retrieved_at"]
    return out


def ecb_usd_rate(period: str) -> tuple[float, str]:
    """Cours moyen USD pour 1 EUR (Banque centrale européenne) sur une période « AAAA-MM/AAAA-MM »."""
    start, end = period.split("/")
    url = (f"https://data-api.ecb.europa.eu/service/data/EXR/M.USD.EUR.SP00.A?startPeriod={start}&endPeriod={end}"
           "&format=jsondata")
    payload = fetch_json(url, headers={"Accept": "application/json"})
    obs = payload["dataSets"][0]["series"]["0:0:0:0:0"]["observations"]
    rates = [v[0] for v in obs.values() if v and v[0]]
    if not rates:
        raise FetchError("Cours BCE introuvables pour " + period)
    return round(sum(rates) / len(rates), 4), url


FETCHERS = {
    "worldbank": worldbank,
    "imf": imf,
    "eurostat_comext": eurostat_comext,
    "oshub": oshub,
    "manual": manual,
}
