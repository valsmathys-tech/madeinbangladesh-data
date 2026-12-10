"""Outils partagés : chemins, lecture/écriture JSON, requêtes HTTP tracées."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
DATA = ROOT / "data"
LOGS = DATA / "logs"

USER_AGENT = "MadeInBangladesh-Data/1.0 (+https://github.com/valsmathys-tech/madeinbangladesh-data)"


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def today() -> str:
    return os.environ.get("MIB_TODAY") or now().strftime("%Y-%m-%d")


def load(path: Path, default=None):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write("\n")
    tmp.replace(path)


def config(name: str):
    return load(CONFIG / f"{name}.json")


def log_event(kind: str, **fields) -> None:
    """Journal append-only : chaque requête et chaque appel d'IA y laisse une trace."""
    LOGS.mkdir(parents=True, exist_ok=True)
    rec = {"at": now().isoformat(timespec="seconds"), "kind": kind, **fields}
    with (LOGS / f"{now():%Y-%m}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class FetchError(Exception):
    pass


def fetch(url: str, *, headers: dict | None = None, data: bytes | None = None,
          timeout: int = 40, retries: int = 3, log: bool = True) -> bytes:
    """GET (ou POST si data) avec reprises. Chaque réponse est tracée (URL, statut, empreinte)."""
    h = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    h.update(headers or {})
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                if log:
                    log_event("fetch", url=_redact(url), status=r.status,
                              sha256=hashlib.sha256(body).hexdigest()[:16], bytes=len(body))
                return body
        except urllib.error.HTTPError as e:
            last = e
            if log:
                log_event("fetch", url=_redact(url), status=e.code, error=str(e.reason)[:120])
            if e.code in (400, 401, 403, 404):
                break
        except Exception as e:  # réseau, délai, TLS
            last = e
            if log:
                log_event("fetch", url=_redact(url), status=None, error=str(e)[:120])
        time.sleep(2 * (attempt + 1))
    raise FetchError(f"{url}: {last}")


def fetch_json(url: str, **kw):
    return json.loads(fetch(url, **kw).decode("utf-8"))


def _redact(url: str) -> str:
    return url.split("?key=")[0]


def fmt_number(value: float, decimals: int, lang: str) -> str:
    s = f"{value:,.{decimals}f}"
    if lang == "fr":
        s = s.replace(",", " ").replace(".", ",")
    return s
