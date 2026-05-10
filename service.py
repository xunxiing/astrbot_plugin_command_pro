from __future__ import annotations

import re
from typing import Any

from astrbot.api import logger

from .market_client import MarketClient
from .models import MarketPrompt
from .persona_importer import PersonaImporter
from .storage import PluginStorage


class PersonasService:
    def __init__(
        self,
        *,
        plugin_name: str,
        market_client: MarketClient,
        storage: PluginStorage,
        importer: PersonaImporter,
        refresh_minutes: int,
        search_result_limit: int,
        debug: bool = False,
    ) -> None:
        self.plugin_name = plugin_name
        self.market_client = market_client
        self.storage = storage
        self.importer = importer
        self.refresh_minutes = refresh_minutes
        self.search_result_limit = search_result_limit
        self.debug = debug

    async def ensure_index(self, force: bool = False) -> dict[str, Any]:
        if not force and not self.storage.is_index_stale(self.refresh_minutes):
            cached = self.storage.load_index()
            if cached:
                return cached
        if self.debug:
            logger.info("[%s] Refreshing market index", self.plugin_name)
        payload = await self.market_client.crawl_full_index()
        self.storage.save_index(payload)
        return payload

    async def search(self, session_id: str, keyword: str) -> list[dict[str, Any]]:
        return await self.search_market(session_id, keyword)

    async def search_market(
        self,
        session_id: str,
        keyword: str,
        limit: int | None = None,
        pending_selection: bool = False,
    ) -> list[dict[str, Any]]:
        payload = await self.ensure_index()
        keyword = keyword.strip()
        keyword_lower = keyword.lower()
        keyword_normalized = self._normalize_text(keyword)
        if not keyword_normalized:
            return []
        items = payload.get("items", [])
        matches: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
        for item in items:
            score = self._score_market_item(item, keyword_lower, keyword_normalized)
            if score[0] <= 0:
                continue
            matches.append((score, item))

        matches.sort(key=lambda pair: pair[0], reverse=True)
        results = [item for _, item in matches[: limit or self.search_result_limit]]
        self.storage.save_session_results(
            session_id,
            results,
            pending_selection=pending_selection,
        )
        return results

    async def preview(self, session_id: str, token: str) -> MarketPrompt:
        prompt = await self.resolve_prompt(session_id, token)
        self.storage.save_detail(prompt)
        return prompt

    async def import_prompt(
        self, session_id: str, token: str
    ) -> tuple[MarketPrompt, str]:
        prompt, persona_id, _imported_now = await self.ensure_persona_by_token(
            session_id, token
        )
        return prompt, persona_id

    async def ensure_persona_by_token(
        self, session_id: str, token: str
    ) -> tuple[MarketPrompt, str, bool]:
        prompt = await self.resolve_prompt(session_id, token)
        self.storage.save_detail(prompt)
        persona_id, imported_now = await self.ensure_persona_for_prompt(prompt)
        self.storage.clear_pending_selection(session_id)
        return prompt, persona_id, imported_now

    async def ensure_persona_for_prompt(
        self,
        prompt: MarketPrompt,
    ) -> tuple[str, bool]:
        existing_persona_id = await self.find_imported_persona_by_prompt_id(
            prompt.prompt_id
        )
        if existing_persona_id:
            return existing_persona_id, False
        persona_id, _folder = await self.importer.import_prompt(prompt)
        return persona_id, True

    async def find_imported_persona_by_prompt_id(self, prompt_id: int) -> str | None:
        for item in reversed(self.list_imported()):
            if int(item.get("market_prompt_id", -1)) != prompt_id:
                continue
            persona_id = str(item.get("persona_id", "")).strip()
            if persona_id and await self._persona_exists(persona_id):
                return persona_id
        return None

    async def find_local_persona(self, keyword: str) -> str | None:
        keyword = keyword.strip()
        if not keyword:
            return None
        normalized = self._normalize_text(keyword)

        for persona in getattr(self.importer.persona_manager, "personas", []):
            if persona.persona_id == keyword:
                return persona.persona_id
            if self._normalize_text(persona.persona_id) == normalized:
                return persona.persona_id

        for item in reversed(self.list_imported()):
            title = str(item.get("title", "")).strip()
            if title != keyword and self._normalize_text(title) != normalized:
                continue
            persona_id = str(item.get("persona_id", "")).strip()
            if persona_id and await self._persona_exists(persona_id):
                return persona_id
        return None

    def pick_auto_match(
        self,
        keyword: str,
        matches: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        if not matches:
            return None
        normalized = self._normalize_text(keyword)
        exact_matches = [
            item
            for item in matches
            if self._normalize_text(str(item.get("title", ""))) == normalized
        ]
        if len(exact_matches) == 1:
            return exact_matches[0]
        if len(matches) == 1:
            return matches[0]
        return None

    async def resolve_prompt(self, session_id: str, token: str) -> MarketPrompt:
        session_results = self.storage.get_session_results(session_id)
        if token.isdigit():
            index = int(token)
            if 1 <= index <= len(session_results):
                return self.prompt_from_dict(session_results[index - 1])
        prompt_id = self._parse_prompt_id(token)
        if prompt_id is not None:
            cached = self.storage.load_detail(prompt_id)
            if cached:
                return self.prompt_from_dict(cached)
            payload = await self.ensure_index()
            for item in payload.get("items", []):
                if int(item.get("prompt_id", -1)) == prompt_id:
                    return self.prompt_from_dict(item)
        raise ValueError("未找到对应人设，请先搜索或使用有效序号。")

    def list_imported(self) -> list[dict[str, Any]]:
        return self.storage.load_imports().get("records", [])

    def prompt_from_dict(self, payload: dict[str, Any]) -> MarketPrompt:
        return MarketPrompt(
            prompt_id=int(payload.get("prompt_id")),
            title=str(payload.get("title", "")),
            content=str(payload.get("content", "")),
            author=str(payload.get("author", "")),
            author_id=payload.get("author_id"),
            author_avatar=payload.get("author_avatar"),
            tags=list(payload.get("tags", []) or []),
            comments_count=int(payload.get("comments_count", 0) or 0),
            likes_count=int(payload.get("likes_count", 0) or 0),
            is_locked=bool(payload.get("is_locked", False)),
            is_featured=bool(payload.get("is_featured", False)),
            is_chosen=bool(payload.get("is_chosen", False)),
            is_nsfw=bool(payload.get("is_nsfw", False)),
            type=payload.get("type"),
            source_url=payload.get("source_url"),
        )

    async def _persona_exists(self, persona_id: str) -> bool:
        try:
            await self.importer.persona_manager.get_persona(persona_id)
        except ValueError:
            return False
        return True

    def _score_market_item(
        self,
        item: dict[str, Any],
        keyword_lower: str,
        keyword_normalized: str,
    ) -> tuple[int, int, int]:
        title = str(item.get("title", ""))
        author = str(item.get("author", ""))
        tags = [str(tag) for tag in item.get("tags", []) or []]
        content = str(item.get("content", ""))

        title_lower = title.lower()
        author_lower = author.lower()
        title_normalized = self._normalize_text(title)
        author_normalized = self._normalize_text(author)
        tags_normalized = [self._normalize_text(tag) for tag in tags]

        score = 0
        if title_normalized == keyword_normalized:
            score += 1000
        elif keyword_normalized and keyword_normalized in title_normalized:
            score += 600
        elif keyword_lower and keyword_lower in title_lower:
            score += 450

        if any(tag == keyword_normalized for tag in tags_normalized):
            score += 220
        elif any(
            keyword_normalized and keyword_normalized in tag for tag in tags_normalized
        ):
            score += 120

        if author_normalized == keyword_normalized:
            score += 160
        elif keyword_lower and keyword_lower in author_lower:
            score += 90

        content_normalized = self._normalize_text(content)
        if keyword_normalized and keyword_normalized in content_normalized:
            score += 40

        return (
            score,
            int(item.get("likes_count", 0) or 0),
            -int(item.get("prompt_id", 0) or 0),
        )

    def _normalize_text(self, value: str) -> str:
        normalized = value.casefold()
        normalized = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", normalized)
        return normalized

    def _parse_prompt_id(self, token: str) -> int | None:
        if token.startswith("id:") and token[3:].isdigit():
            return int(token[3:])
        if token.startswith("jp:") and token[3:].isdigit():
            return int(token[3:])
        return int(token) if token.isdigit() else None
