from __future__ import annotations

import logging
import re

from langbot_plugin.api.definition.components.common.event_listener import EventListener
from langbot_plugin.api.entities import context, events
from langbot_plugin.api.entities.builtin.platform.message import Face, Image, MessageChain, Plain


LOGGER = logging.getLogger("langbot.plugin.local_media_orchestrator.listener")


class MediaEventListener(EventListener):
    async def initialize(self) -> None:
        await super().initialize()

        def chain_text(chain) -> str:
            parts = [component.text for component in chain or [] if isinstance(component, Plain) and component.text]
            return "\n".join(parts).strip()

        def meaningful_user_text(text: str) -> str:
            cleaned = re.sub(r"\[表情\](?:\[[^\]]*\])?|\[图片\]", "", text).strip()
            return cleaned

        async def receive(event_context: context.EventContext) -> None:
            event = event_context.event
            key = self.plugin.conversation_key(event.launcher_type, event.launcher_id, event.sender_id)
            text = chain_text(event.message_chain)
            component_types = [type(component).__name__ for component in event.message_chain or []]
            if any(isinstance(component, Face) for component in event.message_chain or []) and not any(
                isinstance(component, Image) for component in event.message_chain or []
            ):
                LOGGER.info("Vision skipped for QQ Face without image bytes components=%s", component_types)
            if self.plugin.busy_state(key):
                event_context.prevent_default()
                event_context.prevent_postorder()
                message = str(self.plugin.cfg("busy_message", "正在画图，请稍等。") or "").strip()
                if message:
                    await event_context.reply(MessageChain([Plain(text=message)]))
                return
            await event_context.set_query_var("_local_media_key", key)
            launcher_type = getattr(event.launcher_type, "value", event.launcher_type)
            bot_uuid = ""
            try:
                bot_uuid = str(await event_context.get_bot_uuid())
                self.plugin.remember_delivery_context(
                    bot_uuid=bot_uuid,
                    target_type="group" if str(launcher_type) == "group" else "person",
                    target_id=str(event.launcher_id),
                    conversation_key=key,
                )
            except Exception as exc:
                LOGGER.warning("Delivery context capture failed: %s", exc)

            if re.match(r"^\s*!localdraw(?:\s|$)", text, flags=re.I):
                event_context.prevent_default()
                event_context.prevent_postorder()
                if not self.plugin.enabled("draw"):
                    await event_context.reply(MessageChain([Plain(text="本地绘图插件尚未启用。")]))
                    return
                parsed = self.plugin.parse_stu_arguments(text)
                prompt = str(parsed.get("prompt", "") or "").strip()
                if not prompt:
                    await event_context.reply(MessageChain([Plain(text="用法：!localdraw (提示词) (角色 LoRA 权重) (1024x1024)，普通图追加 --normal")]))
                    return
                if not bot_uuid:
                    bot_uuid = str(await event_context.get_bot_uuid())
                negative = str(self.plugin.cfg("explicit_negative_prompt", "") or "")[:8000]
                if bool(self.plugin.cfg("explicit_compile_cjk", True)) and re.search(r"[\u3400-\u9fff]", prompt):
                    try:
                        compiled = await self.plugin.compile_draw_request(prompt)
                    except Exception as exc:
                        LOGGER.warning("Explicit CJK prompt compilation failed: %s", exc)
                        await event_context.reply(MessageChain([Plain(text="中文绘图提示词整理失败，本次没有提交绘图任务。请稍后重试，或直接使用英文提示词。")]))
                        return
                    prompt = str(compiled["positive"])
                    negative = str(compiled.get("negative", "") or negative)
                target = self.plugin.make_target(
                    bot_uuid=bot_uuid,
                    target_type="group" if str(launcher_type) == "group" else "person",
                    target_id=str(event.launcher_id),
                    conversation_key=key,
                    positive=prompt[:12000],
                    negative=negative,
                    size=parsed["size"],
                    is_person=bool(parsed["is_person"]),
                    style_lora_weight=parsed["style_lora_weight"],
                    caption="",
                )
                if not self.plugin.queue_draw(target):
                    await event_context.reply(MessageChain([Plain(text=str(self.plugin.cfg("busy_message", "已有绘图任务正在运行。")))]))
                    return
                await event_context.reply(MessageChain([Plain(text=str(self.plugin.cfg("draw_started_message", "已经开始画了。")))]))
                return

            self.plugin.remember_image(
                event.launcher_type,
                event.launcher_id,
                event.sender_id,
                event.message_chain,
                meaningful_user_text(text),
            )

        @self.handler(events.PersonMessageReceived)
        async def private_receive(event_context: context.EventContext) -> None:
            await receive(event_context)

        @self.handler(events.GroupMessageReceived)
        async def group_receive(event_context: context.EventContext) -> None:
            await receive(event_context)

        @self.handler(events.PromptPreProcessing)
        async def prompt_preprocess(event_context: context.EventContext) -> None:
            event = event_context.event
            try:
                key = str(await event_context.get_query_var("_local_media_key"))
            except Exception:
                return
            pending = self.plugin.consume_image(key)
            if not pending:
                return
            try:
                description = await self.plugin.analyze_image(pending.payload, pending.user_text)
                event.default_prompt.append(self.plugin.vision_context(description, bool(pending.user_text.strip())))
                LOGGER.info("Vision context injected for session=%s mode=%s", event.session_name, "image_with_text" if pending.user_text.strip() else "image_only")
            except Exception as exc:
                LOGGER.warning("Vision request degraded: %s", exc)
                event.default_prompt.append(self.plugin.vision_failure_context(bool(pending.user_text.strip())))
