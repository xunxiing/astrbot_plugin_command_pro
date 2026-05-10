from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

from .models import ImportRecord, MarketPrompt


class PluginStorage:
    pending_selection_minutes = 10

    def __init__(self, plugin_name: str) -> None:
        self.root = Path(get_astrbot_plugin_data_path()) / plugin_name / "personas"
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "market_index.json"
        self.detail_dir = self.root / "details"
        self.detail_dir.mkdir(parents=True, exist_ok=True)
        self.imports_path = self.root / "imports.json"
        self.session_path = self.root / "sessions.json"

    def load_index(self) -> dict[str, Any] | None:
        return self._load_json(self.index_path)

    def save_index(self, payload: dict[str, Any]) -> None:
        self._write_json(self.index_path, payload)

    def is_index_stale(self, minutes: int) -> bool:
        payload = self.load_index()
        if not payload:
            return True
        fetched_at = payload.get("fetched_at")
        if not fetched_at:
            return True
        try:
            fetched_dt = datetime.fromisoformat(fetched_at)
        except ValueError:
            return True
        return datetime.now() - fetched_dt >= timedelta(minutes=minutes)

    def load_detail(self, prompt_id: int) -> dict[str, Any] | None:
        return self._load_json(self.detail_dir / f"{prompt_id}.json")

    def save_detail(self, prompt: MarketPrompt) -> None:
        self._write_json(self.detail_dir / f"{prompt.prompt_id}.json", prompt.to_dict())

    def load_imports(self) -> dict[str, Any]:
        return self._load_json(self.imports_path) or {"records": []}

    def save_import_record(self, record: ImportRecord) -> None:
        payload = self.load_imports()
        payload.setdefault("records", []).append(record.to_dict())
        self._write_json(self.imports_path, payload)

    def load_sessions(self) -> dict[str, Any]:
        return self._load_json(self.session_path) or {}

    def save_session_results(
        self,
        session_id: str,
        results: list[dict[str, Any]],
        *,
        pending_selection: bool = False,
    ) -> None:
        payload = self.load_sessions()
        payload[session_id] = {
            "saved_at": datetime.now().isoformat(),
            "results": results,
            "pending_selection": pending_selection,
        }
        self._write_json(self.session_path, payload)

    def get_session_results(self, session_id: str) -> list[dict[str, Any]]:
        payload = self.load_sessions()
        return payload.get(session_id, {}).get("results", [])

    def set_pending_selection(self, session_id: str, pending: bool) -> None:
        payload = self.load_sessions()
        session_payload = payload.get(session_id)
        if not session_payload:
            return
        session_payload["pending_selection"] = pending
        session_payload["saved_at"] = datetime.now().isoformat()
        self._write_json(self.session_path, payload)

    def has_pending_selection(self, session_id: str) -> bool:
        payload = self.load_sessions().get(session_id, {})
        if not payload.get("pending_selection"):
            return False
        saved_at = payload.get("saved_at")
        if not saved_at:
            return False
        try:
            saved_dt = datetime.fromisoformat(saved_at)
        except ValueError:
            return False
        return datetime.now() - saved_dt < timedelta(
            minutes=self.pending_selection_minutes
        )

    def clear_pending_selection(self, session_id: str) -> None:
        self.set_pending_selection(session_id, False)

    def _load_json(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _write_json(self, path: Path, payload: dict[str, Any]) -> None:
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
