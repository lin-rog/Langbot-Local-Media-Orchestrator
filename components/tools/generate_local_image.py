from __future__ import annotations

from typing import Any

from langbot_plugin.api.definition.components.tool.tool import Tool
import logging


LOGGER = logging.getLogger("langbot.plugin.local_media_orchestrator.tool")


class GenerateLocalImage(Tool):
    async def call(self, params: dict[str, Any]) -> str:
        drawing_request = str(params.get("drawing_request", "") or "").strip()
        if not drawing_request:
            return "Drawing was not started because drawing_request is empty."
        if not self.plugin.enabled("draw"):
            return "Local drawing is disabled."
        delivery = self.plugin.latest_delivery_context()
        if delivery is None:
            return "Drawing was not started because the current delivery context expired. Ask the user to send the request again."
        LOGGER.info("Autonomous drawing requested target=%s request=%s", delivery.target_id, drawing_request[:300])
        try:
            compiled = await self.plugin.compile_draw_request(drawing_request)
        except Exception as exc:
            return f"Drawing was not started because the isolated prompt compiler failed: {exc}"
        target = self.plugin.make_target(
            bot_uuid=delivery.bot_uuid,
            target_type=delivery.target_type,
            target_id=delivery.target_id,
            conversation_key=delivery.conversation_key,
            positive=compiled["positive"],
            negative=compiled["negative"],
            size=self.plugin.normalize_size(str(params.get("size", "") or self.plugin.cfg("draw_default_size", "1024x1024"))),
            is_person=bool(compiled["is_person"]),
            style_lora_weight=None,
            caption=str(params.get("caption", "") or "")[:300],
        )
        if not self.plugin.queue_draw(target):
            return "A drawing job is already active for this conversation, or local drawing is disabled. Do not call the tool again."
        return str(self.plugin.cfg("draw_started_message", "Drawing has started. The image will be sent when ready."))
