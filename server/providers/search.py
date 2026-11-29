"""Live lookup for the voice partner: Google News RSS (headlines) + Wikipedia (facts). No key, no extra service.

(A SearXNG container was tried first: its engines need browser-TLS impersonation / QUIC, which this network drops.)"""
from __future__ import annotations

import asyncio
import logging
import xml.etree.ElementTree as ET

import httpx

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "LPP/1.0 (language practice partner)"}
NEWS_LOCALE = {"en": ("en-US", "US", "US:en"), "tr": ("tr", "TR", "TR:tr"), "ar": ("ar", "SA", "SA:ar")}


async def _news(c: httpx.AsyncClient, query: str, lang: str, limit: int) -> list[dict]:
    hl, gl, ceid = NEWS_LOCALE.get(lang, NEWS_LOCALE["en"])
    r = await c.get("https://news.google.com/rss/search", params={"q": query, "hl": hl, "gl": gl, "ceid": ceid})
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.text).findall(".//item")[:limit]:
        out.append({"title": (it.findtext("title") or "").strip(), "content": (it.findtext("pubDate") or "").strip()})
    return out


async def _wiki(c: httpx.AsyncClient, query: str, lang: str, limit: int) -> list[dict]:
    r = await c.get(f"https://{lang if lang in NEWS_LOCALE else 'en'}.wikipedia.org/w/api.php", params={
        "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": limit, "prop": "extracts",
        "exintro": 1, "explaintext": 1, "exsentences": 3, "exlimit": limit, "format": "json"})
    r.raise_for_status()
    pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    return [{"title": p["title"], "content": (p.get("extract") or "")[:400]} for p in pages if p.get("extract")]


async def web_search(query: str, language: str = "en", limit: int = 5) -> list[dict]:
    """[{title, content}] : fresh headlines first, then encyclopedia facts. [] if everything failed."""
    async with httpx.AsyncClient(timeout=8, headers=HEADERS, follow_redirects=True) as c:
        res = await asyncio.gather(_news(c, query, language, limit), _wiki(c, query, language, 2), return_exceptions=True)
    out: list[dict] = []
    for r in res:
        if isinstance(r, Exception):
            log.warning("search source failed: %s", r)
        else:
            out += r
    return out
