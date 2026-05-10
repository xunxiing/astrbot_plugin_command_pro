from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class MarketPrompt:
    prompt_id: int
    title: str
    content: str
    author: str
    author_id: int | None = None
    author_avatar: str | None = None
    tags: list[str] = field(default_factory=list)
    comments_count: int = 0
    likes_count: int = 0
    is_locked: bool = False
    is_featured: bool = False
    is_chosen: bool = False
    is_nsfw: bool = False
    type: str | None = None
    source_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImportRecord:
    market_prompt_id: int
    title: str
    persona_id: str
    source_url: str
    imported_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
