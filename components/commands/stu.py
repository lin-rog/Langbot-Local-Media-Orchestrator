from __future__ import annotations

from typing import AsyncGenerator

from langbot_plugin.api.definition.components.command.command import Command
from langbot_plugin.api.entities.builtin.command.context import CommandReturn, ExecuteContext
from langbot_plugin.api.proxies.query_based_api import QueryBasedAPIProxy


class StuCommand(Command):
    async def initialize(self) -> None:
        await super().initialize()

        @self.subcommand(name="*", help="Direct drawing", usage="localdraw (prompt) (character LoRA weight) (size) [--normal]")
        async def draw(context: ExecuteContext) -> AsyncGenerator[CommandReturn, None]:
            parsed = self.plugin.parse_stu_arguments(context.command_text) if hasattr(self.plugin, "parse_stu_arguments") else {}
            prompt = str(parsed.get("prompt", "") or "").strip()
            if not prompt:
                yield CommandReturn(text="用法：!localdraw (提示词) (角色 LoRA 权重) (1024x1024)，普通图追加 --normal")
                return
            api = QueryBasedAPIProxy(query_id=context.query_id, plugin_runtime_handler=self.plugin.plugin_runtime_handler)
            bot_uuid = str(await api.get_bot_uuid())
            session = context.session
            launcher_type = getattr(session.launcher_type, "value", session.launcher_type)
            target_type = "group" if str(launcher_type) == "group" else "person"
            sender_id = getattr(session, "sender_id", session.launcher_id)
            key = self.plugin.conversation_key(launcher_type, session.launcher_id, sender_id)
            target = self.plugin.make_target(
                bot_uuid=bot_uuid,
                target_type=target_type,
                target_id=str(session.launcher_id),
                conversation_key=key,
                positive=prompt[:12000],
                negative=str(self.plugin.cfg("explicit_negative_prompt", "") or "")[:8000],
                size=parsed["size"],
                is_person=bool(parsed["is_person"]),
                style_lora_weight=parsed["style_lora_weight"],
                caption="",
            )
            if not self.plugin.queue_draw(target):
                yield CommandReturn(text=str(self.plugin.cfg("busy_message", "已有绘图任务正在运行。")))
                return
            yield CommandReturn(text=str(self.plugin.cfg("draw_started_message", "已经开始画了。")))
