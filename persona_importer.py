from __future__ import annotations

import re
from datetime import datetime

from astrbot.core.persona_mgr import PersonaManager

from .models import ImportRecord, MarketPrompt
from .storage import PluginStorage


class PersonaImporter:
    def __init__(
        self,
        *,
        persona_manager: PersonaManager,
        storage: PluginStorage,
        folder_name: str,
        persona_id_prefix: str,
    ) -> None:
        self.persona_manager = persona_manager
        self.storage = storage
        self.folder_name = folder_name
        self.persona_id_prefix = persona_id_prefix

    async def import_prompt(self, prompt: MarketPrompt) -> tuple[str, str]:
        folder_id = await self._ensure_folder()
        persona_id = await self._allocate_persona_id(prompt)
        begin_dialogs = self._extract_begin_dialogs(prompt.content)

        await self.persona_manager.create_persona(
            persona_id=persona_id,
            system_prompt=prompt.content,
            begin_dialogs=begin_dialogs or None,
            tools=None,
            skills=None,
            custom_error_message=None,
            folder_id=folder_id,
            sort_order=0,
        )

        self.storage.save_import_record(
            ImportRecord(
                market_prompt_id=prompt.prompt_id,
                title=prompt.title,
                persona_id=persona_id,
                source_url=prompt.source_url or "",
                imported_at=datetime.now().isoformat(),
            )
        )
        return persona_id, self.folder_name

    async def _ensure_folder(self) -> str | None:
        folders = await self.persona_manager.get_all_folders()
        for folder in folders:
            if folder.name == self.folder_name:
                return folder.folder_id
        folder = await self.persona_manager.create_folder(name=self.folder_name)
        return folder.folder_id

    async def _allocate_persona_id(self, prompt: MarketPrompt) -> str:
        base_slug = self._slugify(prompt.title) or str(prompt.prompt_id)
        candidate = f"{self.persona_id_prefix}_{base_slug}"
        if not await self._exists(candidate):
            return candidate

        suffix = prompt.prompt_id
        candidate = f"{self.persona_id_prefix}_{base_slug}_{suffix}"
        counter = 2
        while await self._exists(candidate):
            candidate = f"{self.persona_id_prefix}_{base_slug}_{suffix}_{counter}"
            counter += 1
        return candidate

    async def _exists(self, persona_id: str) -> bool:
        try:
            await self.persona_manager.get_persona(persona_id)
        except ValueError:
            return False
        return True

    def _slugify(self, title: str) -> str:
        normalized = title.strip().lower()
        normalized = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "_", normalized)
        normalized = normalized.strip("_")
        return normalized[:48]

    def _extract_begin_dialogs(self, content: str) -> list[str]:
        dialogs: list[str] = []
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("- 用户:"):
                dialogs.append(stripped.removeprefix("- 用户:").strip())
            elif stripped.startswith("- 助手:"):
                dialogs.append(stripped.removeprefix("- 助手:").strip())
            elif stripped.startswith("User:"):
                dialogs.append(stripped.removeprefix("User:").strip())
            elif stripped.startswith("Assistant:"):
                dialogs.append(stripped.removeprefix("Assistant:").strip())

        if dialogs and len(dialogs) % 2 == 0:
            return dialogs
        return []
