"""Appel à un modèle d'IA, payé à l'usage, avec garde-fous.

Fournisseur choisi par le secret présent : MISTRAL_API_KEY (par défaut), OPENAI_API_KEY ou ANTHROPIC_API_KEY.
Sans clé, le robot fonctionne quand même : il utilise des textes types et le signale.
L'IA ne fait que reformuler et traduire ce qu'on lui donne. Tout ce qu'elle rend est vérifié :
chaque nombre doit exister dans les sources, et les mots interdits par la charte sont refusés.
"""
from __future__ import annotations

import json
import os
import re

from .common import FetchError, config, fetch, log_event

PROVIDERS = {
    "anthropic": {"env": "ANTHROPIC_API_KEY", "url": "https://api.anthropic.com/v1/messages",
                  "model": (os.environ.get("MIB_AI_MODEL") or "claude-haiku-5-5")},
    "openai": {"env": "OPENAI_API_KEY", "url": "https://api.openai.com/v1/chat/completions",
               "model": (os.environ.get("MIB_AI_MODEL") or "gpt-5.4-nano")},
    "mistral": {"env": "MISTRAL_API_KEY", "url": "https://api.mistral.ai/v1/chat/completions",
                "model": (os.environ.get("MIB_AI_MODEL") or "mistral-small-latest")},
}


def provider() -> str | None:
    for name, p in PROVIDERS.items():
        if os.environ.get(p["env"]):
            return name
    return None


def label() -> str:
    p = provider()
    return f"{p}:{PROVIDERS[p]['model']}" if p else "sans IA"


class AIError(Exception):
    pass


def chat_json(system: str, user: str, *, max_tokens: int = 1500, model: str | None = None, effort: str = "low") -> dict:
    p = provider()
    if not p:
        raise AIError("Aucune clé d'IA configurée.")
    conf = PROVIDERS[p]
    key = os.environ[conf["env"]]
    if p == "anthropic":
        body = {"model": model or conf["model"], "max_tokens": max_tokens + 4000,
                "output_config": {"effort": effort},
                "system": system + "\nRéponds uniquement par un objet JSON valide.",
                "messages": [{"role": "user", "content": user}]}
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    elif p == "openai":
        body = {"model": conf["model"], "max_completion_tokens": max_tokens + 4000,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    else:
        body = {"model": conf["model"], "max_tokens": max_tokens, "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        raw = fetch(conf["url"], headers=headers, data=json.dumps(body).encode(), timeout=120, retries=2, log=False)
    except FetchError as e:
        log_event("ai", provider=p, ok=False, error=str(e)[:200])
        raise AIError(str(e)) from e
    resp = json.loads(raw)
    if p == "anthropic":
        text = "".join(b.get("text", "") for b in resp.get("content", []))
        usage = resp.get("usage", {})
    else:
        text = resp["choices"][0]["message"]["content"]
        usage = resp.get("usage", {})
    log_event("ai", provider=p, model=(model if p == "anthropic" and model else conf["model"]), ok=True, usage=usage)
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        stop = resp.get("stop_reason") or (resp.get("choices") or [{}])[0].get("finish_reason")
        raise AIError(f"Réponse non JSON (arrêt : {stop}) : {text[:200]}") from e


# ------------------------------------------------------------------ garde-fous
_NUM = re.compile(r"\d[\d\s .,]*\d|\d")


def numbers_in(text: str) -> set[str]:
    """Extrait les nombres d'un texte, normalisés (sans séparateurs de milliers, virgule → point)."""
    out = set()
    for m in _NUM.findall(text or ""):
        s = m.replace(" ", "").replace(" ", "")
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):  # séparateurs de milliers
            s = re.sub(r"[.,]", "", s)
        s = s.replace(",", ".").rstrip(".")
        try:
            f = float(s)
        except ValueError:
            continue
        out.add(f"{f:g}")
    return out


def check_text(text: str, allowed_text: str, lang: str) -> list[str]:
    """Renvoie la liste des problèmes. Vide = texte accepté."""
    rules = config("rules")
    problems = []
    allowed = numbers_in(allowed_text)
    for n in numbers_in(text):
        # Les années et les nombres présents dans les sources sont permis ; rien d'autre.
        if n not in allowed:
            problems.append(f"nombre absent des sources : {n}")
    low = (text or "").lower()
    for w in rules[f"forbidden_words_{lang}"]:
        if re.search(r"(?<!\w)" + re.escape(w.lower()) + r"(?!\w)", low):
            problems.append(f"mot interdit par la charte : {w}")
    for name in rules["avoid_names"]:
        if name.lower() in low:
            problems.append(f"nom à ne pas citer : {name}")
    return problems
