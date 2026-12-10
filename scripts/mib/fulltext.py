"""Lit le texte des articles sources : la matière du contexte et des citations.

Le texte complet ne sert qu'à la rédaction et à la vérification. Il n'est jamais republié :
seules de courtes citations, attribuées, apparaissent sur le site.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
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


def _gn_id(url: str) -> str | None:
    m = re.search(r"news\.google\.com/(?:rss/)?(?:articles|read)/([^?/#]+)", url)
    return m.group(1) if m else None


def resolve_google_news(url: str) -> str | None:
    """Les liens Google News sont chiffrés : on demande l'adresse d'origine à Google News
    (signature + horodatage lus dans la page, puis appel « garturlreq »)."""
    gid = _gn_id(url)
    if not gid:
        return None
    try:
        page = fetch(f"https://news.google.com/rss/articles/{gid}", timeout=20, retries=1, log=False,
                     headers={"Accept-Language": "en-US,en;q=0.8"}).decode("utf-8", "replace")
    except FetchError:
        page = ""
    m = re.search(r'data-n-au="(https?://[^"]+)"', page)
    if m:
        return html.unescape(m.group(1))
    sg = re.search(r'data-n-a-sg="([^"]+)"', page)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page)
    if sg and ts:
        inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None,
                            None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                            gid, int(ts.group(1)), sg.group(1)], separators=(",", ":"))
        freq = json.dumps([[["Fbv4je", inner, None, "generic"]]], separators=(",", ":"))
        try:
            body = fetch("https://news.google.com/_/DotsSplashUi/data/batchexecute", timeout=20, retries=1,
                         log=False, data=urllib.parse.urlencode({"f.req": freq}).encode(),
                         headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}
                         ).decode("utf-8", "replace")
            for line in body.splitlines():
                if "garturlres" in line:
                    outer = json.loads(line)
                    return json.loads(outer[0][2])[1]
        except (FetchError, ValueError, IndexError, TypeError):
            pass
    m = re.search(r'URL=(https?://[^"\'>]+)', page)
    return html.unescape(m.group(1)) if m else None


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
