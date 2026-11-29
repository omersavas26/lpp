"""Optional embeddings via any OpenAI-compatible /embeddings endpoint."""
from __future__ import annotations

import logging

from .llm import client

log = logging.getLogger(__name__)


async def embed(text: str, settings: dict, api_key: str) -> list[float] | None:
    cfg = settings.get("embeddings", {})
    if not cfg.get("enabled"):
        return None
    try:
        c = client(cfg["base_url"], api_key)
        resp = await c.embeddings.create(model=cfg["model"], input=text)
        return list(resp.data[0].embedding)
    except Exception:
        log.exception("embedding failed; falling back to full-text search")
        return None
