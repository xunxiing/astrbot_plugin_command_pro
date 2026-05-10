from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from .models import MarketPrompt

TEXTAREA_ID_RE = re.compile(r"^data-(\d+)$")
TOTAL_PROMPTS_RE = re.compile(r"(\d+)\s*[^0-9a-zA-Z]{0,8}prompt", re.IGNORECASE)


class MarketClient:
    def __init__(
        self,
        *,
        base_url: str,
        market_path: str,
        timeout_seconds: int,
        per_page: int,
        hide_nsfw: bool,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.market_path = market_path
        self.timeout_seconds = timeout_seconds
        self.per_page = per_page
        self.hide_nsfw = hide_nsfw

    async def fetch_market_page(self, **params: Any) -> str:
        query = {
            "per_page": params.get("per_page", self.per_page),
            "hide_nsfw": 1 if params.get("hide_nsfw", self.hide_nsfw) else 0,
        }
        for key in ("q", "sort", "tag", "page"):
            value = params.get(key)
            if value not in (None, ""):
                query[key] = value

        url = f"{self.base_url}{self.market_path}"
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            follow_redirects=True,
        ) as client:
            response = await client.get(url, params=query)
            response.raise_for_status()
            return response.text

    async def crawl_full_index(self) -> dict[str, Any]:
        prompts: dict[int, MarketPrompt] = {}
        total: int | None = None
        page = 1

        while True:
            html = await self.fetch_market_page(page=page)
            page_prompts, page_total = self.parse_prompts_from_html(html)
            if total is None:
                total = page_total
            if not page_prompts:
                break

            for prompt in page_prompts:
                prompts[prompt.prompt_id] = prompt

            if total is not None and len(prompts) >= total:
                break
            if len(page_prompts) < self.per_page:
                break
            page += 1

        return {
            "fetched_at": datetime.now().isoformat(),
            "total": total or len(prompts),
            "items": [
                prompt.to_dict()
                for prompt in sorted(prompts.values(), key=lambda item: item.prompt_id)
            ],
        }

    def parse_prompts_from_html(
        self, html: str
    ) -> tuple[list[MarketPrompt], int | None]:
        soup = BeautifulSoup(html, "html.parser")
        prompts: list[MarketPrompt] = []

        for textarea in soup.select("textarea.hidden[id^='data-']"):
            raw_id = textarea.get("id", "")
            match = TEXTAREA_ID_RE.match(raw_id)
            if not match:
                continue

            raw = textarea.get_text(strip=True)
            if not raw:
                continue

            prompt_id = int(match.group(1))
            payload = json.loads(raw)
            prompts.append(self._build_prompt(prompt_id, payload))

        text = soup.get_text(" ", strip=True)
        total_match = TOTAL_PROMPTS_RE.search(text)
        total = int(total_match.group(1)) if total_match else None
        return prompts, total

    async def search(
        self,
        keyword: str,
        *,
        sort: str = "default",
        page: int = 1,
    ) -> list[MarketPrompt]:
        html = await self.fetch_market_page(q=keyword, sort=sort, page=page)
        prompts, _ = self.parse_prompts_from_html(html)
        return prompts

    def _build_prompt(self, prompt_id: int, payload: dict[str, Any]) -> MarketPrompt:
        tags = [
            str(item).strip() for item in payload.get("tags", []) if str(item).strip()
        ]
        prompt_type = payload.get("type")

        return MarketPrompt(
            prompt_id=prompt_id,
            title=str(payload.get("title", "")).strip(),
            content=str(payload.get("content", "")).strip(),
            author=str(payload.get("author", "")).strip(),
            author_id=payload.get("author_id"),
            author_avatar=self._absolute_url(payload.get("author_avatar")),
            tags=tags,
            comments_count=int(payload.get("comments_count", 0) or 0),
            likes_count=int(payload.get("likes_count", 0) or 0),
            is_locked=bool(payload.get("is_locked", False)),
            is_featured=bool(payload.get("is_featured", False)),
            is_chosen=bool(payload.get("is_chosen", False)),
            is_nsfw=bool(payload.get("is_nsfw", False)),
            type=str(prompt_type).strip() if prompt_type is not None else None,
            source_url=f"{self.base_url}{self.market_path}?prompt_id={prompt_id}",
        )

    def _absolute_url(self, path: Any) -> str | None:
        if not path:
            return None

        text = str(path).strip()
        if text.startswith(("http://", "https://")):
            return text
        if text.startswith("/"):
            return f"{self.base_url}{text}"
        return f"{self.base_url}/{text}"
