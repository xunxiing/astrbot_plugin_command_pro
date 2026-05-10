from __future__ import annotations

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.core.config.astrbot_config import AstrBotConfig
from astrbot.core.star.filter.command import GreedyStr

from .market_client import MarketClient
from .persona_importer import PersonaImporter
from .service import PersonasService
from .storage import PluginStorage

PLUGIN_ID = "astrbot_plugin_command-pro"


@register(
    PLUGIN_ID,
    "Codex",
    "Search Jiupamiao market prompts and import them as AstrBot personas.",
    "0.1.0",
    "https://github.com/example/astrbot_plugin_command-pro",
)
class JiupamiaoPersonasPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config
        self.storage = PluginStorage(PLUGIN_ID)
        self.market_client = MarketClient(
            base_url=str(config.get("base_url", "https://jiupamiao.asia")),
            market_path=str(config.get("market_path", "/market")),
            timeout_seconds=int(config.get("request_timeout_seconds", 20)),
            per_page=int(config.get("default_per_page", 24)),
            hide_nsfw=bool(config.get("hide_nsfw", True)),
        )
        self.importer = PersonaImporter(
            persona_manager=self.context.persona_manager,
            storage=self.storage,
            folder_name=str(config.get("persona_folder_name", "personas")),
            persona_id_prefix=str(config.get("persona_id_prefix", "jp")),
        )
        self.service = PersonasService(
            plugin_name=PLUGIN_ID,
            market_client=self.market_client,
            storage=self.storage,
            importer=self.importer,
            refresh_minutes=int(config.get("index_refresh_minutes", 20)),
            search_result_limit=int(config.get("search_result_limit", 8)),
            debug=bool(config.get("enable_debug_logging", False)),
        )

    @filter.command("personas")
    async def personas_entry(self, event: AstrMessageEvent, query: GreedyStr = ""):
        query = query.strip()
        if not query:
            yield event.plain_result(self._help_text())
            return

        lowered = query.casefold()
        if lowered == "imported":
            yield event.plain_result(self._render_imported())
            return
        if lowered == "refresh":
            async for result in self._handle_refresh(event):
                yield result
            return
        if lowered in {"search", "preview", "import"}:
            yield event.plain_result(f"用法：/personas {lowered} <内容>")
            return
        if lowered.startswith("search "):
            async for result in self._handle_search(event, query[7:].strip()):
                yield result
            return
        if lowered.startswith("preview "):
            async for result in self._handle_preview(event, query[8:].strip()):
                yield result
            return
        if lowered.startswith("import "):
            async for result in self._handle_import(event, query[7:].strip()):
                yield result
            return

        async for result in self._handle_activate(event, query):
            yield result

    @filter.regex(r"^\d+$", priority=1)
    async def personas_numeric_reply(self, event: AstrMessageEvent):
        if event.is_at_or_wake_command:
            return
        session_id = event.unified_msg_origin
        if not self.storage.has_pending_selection(session_id):
            return
        token = event.get_message_str().strip()
        async for result in self._confirm_selection(event, token):
            yield result

    async def _handle_search(self, event: AstrMessageEvent, keyword: str):
        keyword = keyword.strip()
        if not keyword:
            yield event.plain_result("用法：/personas search <关键词>")
            return
        try:
            results = await self.service.search_market(
                event.unified_msg_origin,
                keyword,
                pending_selection=True,
            )
        except Exception as exc:
            logger.error("[%s] search failed: %s", PLUGIN_ID, exc)
            yield event.plain_result(f"搜索失败：{exc}")
            return
        if not results:
            yield event.plain_result("没找到相关人设。")
            return
        yield event.plain_result(
            self._format_search_results(keyword, results, require_confirmation=True)
        )

    async def _handle_preview(self, event: AstrMessageEvent, token: str):
        token = token.strip()
        if not token:
            yield event.plain_result("用法：/personas preview <序号或ID>")
            return
        try:
            prompt = await self.service.preview(event.unified_msg_origin, token)
        except Exception as exc:
            logger.error("[%s] preview failed: %s", PLUGIN_ID, exc)
            yield event.plain_result(f"预览失败：{exc}")
            return
        tags = ", ".join(prompt.tags) or "无标签"
        preview = prompt.content[:1000]
        lines = [
            f"标题：{prompt.title}",
            f"作者：{prompt.author}",
            f"标签：{tags}",
            f"ID：{prompt.prompt_id}",
            "",
            preview,
        ]
        yield event.plain_result("\n".join(lines))

    async def _handle_import(self, event: AstrMessageEvent, token: str):
        token = token.strip()
        if not token:
            yield event.plain_result("用法：/personas import <序号或ID>")
            return
        try:
            (
                prompt,
                persona_id,
                imported_now,
            ) = await self.service.ensure_persona_by_token(
                event.unified_msg_origin, token
            )
        except Exception as exc:
            logger.error("[%s] import failed: %s", PLUGIN_ID, exc)
            yield event.plain_result(f"导入失败：{exc}")
            return
        if imported_now:
            yield event.plain_result(f"已导入「{prompt.title}」为人设 {persona_id}。")
            return
        yield event.plain_result(
            f"人设 {persona_id}（{prompt.title}）已存在，无需重复导入。"
        )

    async def _handle_refresh(self, event: AstrMessageEvent):
        try:
            payload = await self.service.ensure_index(force=True)
        except Exception as exc:
            logger.error("[%s] refresh failed: %s", PLUGIN_ID, exc)
            yield event.plain_result(f"刷新失败：{exc}")
            return
        total = payload.get("total", len(payload.get("items", [])))
        yield event.plain_result(f"刷新完成，共缓存 {total} 个人设。")

    async def _handle_activate(self, event: AstrMessageEvent, query: str):
        query = query.strip()
        try:
            local_persona_id = await self.service.find_local_persona(query)
            if local_persona_id:
                message = await self._switch_persona(event, local_persona_id)
                yield event.plain_result(message)
                return

            if query.isdigit():
                async for result in self._confirm_selection(event, query):
                    yield result
                return

            results = await self.service.search_market(
                event.unified_msg_origin,
                query,
                pending_selection=True,
            )
            auto_match = self.service.pick_auto_match(query, results)
            if auto_match:
                results = [auto_match]
                self.storage.save_session_results(
                    event.unified_msg_origin,
                    results,
                    pending_selection=True,
                )

            if not results:
                yield event.plain_result("本地和市场上都没找到匹配的人设。")
                return

            yield event.plain_result(
                self._format_search_results(query, results, require_confirmation=True)
            )
        except Exception as exc:
            logger.error("[%s] activate failed: %s", PLUGIN_ID, exc)
            yield event.plain_result(f"操作失败：{exc}")

    async def _confirm_selection(self, event: AstrMessageEvent, token: str):
        token = token.strip()
        if not token.isdigit():
            yield event.plain_result("请回复对应的数字序号。")
            return
        try:
            (
                prompt,
                persona_id,
                imported_now,
            ) = await self.service.ensure_persona_by_token(
                event.unified_msg_origin, token
            )
            message = await self._switch_persona(event, persona_id)
            if imported_now:
                message = f"已导入「{prompt.title}」并切换为当前人设。\n{message}"
            else:
                message = f"已切换为「{prompt.title}」（{persona_id}）。\n{message}"
            yield event.plain_result(message)
        except Exception as exc:
            logger.error("[%s] selection confirm failed: %s", PLUGIN_ID, exc)
            yield event.plain_result(f"选择失败：{exc}")

    async def _switch_persona(self, event: AstrMessageEvent, persona_id: str) -> str:
        current_conversation_id = (
            await self.context.conversation_manager.get_curr_conversation_id(
                event.unified_msg_origin
            )
        )
        if not current_conversation_id:
            await self.context.conversation_manager.new_conversation(
                event.unified_msg_origin,
            )
        await self.context.conversation_manager.update_conversation_persona_id(
            event.unified_msg_origin,
            persona_id,
        )
        return f"当前会话人设已切换为 {persona_id}。如需清除旧上下文，请使用 /reset。"

    def _render_imported(self) -> str:
        records = self.service.list_imported()
        if not records:
            return "还没有导入过任何人设。"
        lines = ["已导入的人设："]
        for item in records[-10:]:
            lines.append(
                f"- {item['persona_id']} <= {item['title']}（id:{item['market_prompt_id']}）"
            )
        return "\n".join(lines)

    def _format_search_results(
        self,
        keyword: str,
        results: list[dict[str, object]],
        *,
        require_confirmation: bool = False,
    ) -> str:
        lines = [f"「{keyword}」的搜索结果："]
        for idx, item in enumerate(results, start=1):
            tags = ", ".join((item.get("tags") or [])[:4]) or "无标签"
            title = item.get("title", "未命名")
            author = item.get("author", "未知")
            lines.append(
                f"{idx}. {title} | {author} | {tags} | id:{item.get('prompt_id')}"
            )
        if require_confirmation:
            indices = " ".join(str(i) for i in range(1, len(results) + 1))
            lines.append(f"请输入 {indices} 来导入并切换对应人设。")
        else:
            lines.append("使用 /personas <序号> 可直接导入并切换。")
        lines.append("使用 /personas preview <序号> 可查看详情。")
        return "\n".join(lines)

    def _help_text(self) -> str:
        return "\n".join(
            [
                "用法：",
                "/personas <本地人设名>               切换到已有本地人设",
                "/personas <关键词>                   搜索市场并等待确认",
                "/personas <序号>                     导入上次搜索结果并切换",
                "/personas search <关键词>            搜索缓存的市场索引",
                "/personas preview <序号或ID>         预览人设详情",
                "/personas import <序号或ID>          仅导入人设",
                "/personas imported                   显示最近导入记录",
                "/personas refresh                    刷新市场索引缓存",
            ]
        )
