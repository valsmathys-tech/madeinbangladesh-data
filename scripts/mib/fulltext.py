"""Lit le texte des articles sources : la matière du contexte et des citations.

Le texte complet ne sert qu'à la rédaction et à la vérification. Il n'est jamais republié :
seules de courtes citations, attribuées, apparaissent sur le site.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from .common import FetchError, fetch, log_event

SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "figure", "figcaption"}
BOILER = re.compile(r"(cookie|subscribe|newsletter|all rights reserved|copyright|follow us|read more|sign up|advertis)", re.I)


class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.in_p = False
        self.buf: list[str] = []
        self.paras: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag == "p" and not self.skip:
            self.in_p, self.buf = True, []

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip:
            self.skip -= 1
        elif tag == "p" and self.in_p:
            self.in_p = False
            t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
            if len(t) >= 70 and not BOILER.search(t):
                self.paras.append(t)

    def handle_data(self, data):
        if self.in_p and not self.skip:
            self.buf.append(data)


def extract(page: str) -> str:
    p = _P()
    try:
        p.feed(page)
    except Exception:  # pragma: no cover - HTML trop cassé
        return ""
    seen, out = set(), []
    for para in p.paras:
        if para not in seen:
            seen.add(para)
            out.append(para)
    return "\n".join(out)[:7000]


def resolve_google_news(url: str) -> str | None:
    """Les liens Google News renvoient vers l'article d'origine : on cherche cette adresse dans la page."""
    try:
        page = fetch(url, timeout=20, retries=1, log=False).decode("utf-8", "replace")
    except FetchError:
        return None
    for pat in (r'data-n-au="(https?://[^"]+)"', r'<a[^>]+href="(https?://(?!news\.google|www\.google|policies\.google|support\.google)[^"]+)"',
                r'URL=(https?://[^"\'>]+)'):
        m = re.search(pat, page)
        if m:
            return html.unescape(m.group(1))
    return None


def article_text(url: str) -> tuple[str, str]:
    """Renvoie (adresse finale, texte). Texte vide si la page n'est pas lisible (paywall, script…)."""
    final = url
    if "news.google.com" in url:
        real = resolve_google_news(url)
        if not real:
            log_event("fulltext", url=url, ok=False, reason="lien Google News non résolu")
            return url, ""
        final = real
    try:
        page = fetch(final, timeout=25, retries=1, log=False).decode("utf-8", "replace")
    except FetchError as e:
        log_event("fulltext", url=final, ok=False, reason=str(e)[:120])
        return final, ""
    txt = extract(page)
    log_event("fulltext", url=final, ok=bool(txt), chars=len(txt))
    return final, txt
