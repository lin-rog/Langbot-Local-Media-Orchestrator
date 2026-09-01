from __future__ import annotations

import importlib.util
import asyncio
import pathlib
import sys
import types
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_main():
    class BasePlugin:
        def __init__(self):
            self.config = {}

    class Dummy:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.__dict__.update(kwargs)

    names = [
        "langbot_plugin", "langbot_plugin.api", "langbot_plugin.api.definition",
        "langbot_plugin.api.definition.plugin", "langbot_plugin.api.entities",
        "langbot_plugin.api.entities.builtin", "langbot_plugin.api.entities.builtin.platform",
        "langbot_plugin.api.entities.builtin.platform.message",
        "langbot_plugin.api.entities.builtin.provider",
        "langbot_plugin.api.entities.builtin.provider.message",
    ]
    modules = {name: types.ModuleType(name) for name in names}
    modules["langbot_plugin.api.definition.plugin"].BasePlugin = BasePlugin
    platform = modules["langbot_plugin.api.entities.builtin.platform.message"]
    platform.Image = platform.MessageChain = platform.Plain = platform.Voice = Dummy
    modules["langbot_plugin.api.entities.builtin.provider.message"].Message = Dummy
    old = {name: sys.modules.get(name) for name in names}
    sys.modules.update(modules)
    try:
        spec = importlib.util.spec_from_file_location("local_media_main", ROOT / "main.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        for name, value in old.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


m = load_main()


class CoreTests(unittest.TestCase):
    def test_parse_parenthesized_stu(self):
        got = m.parse_stu_arguments("!localdraw (blue-haired girl by a window) (0.72) (1024x1536)", "1024x1024", True)
        self.assertEqual(got["prompt"], "blue-haired girl by a window")
        self.assertEqual(got["style_lora_weight"], 0.72)
        self.assertEqual(got["size"], "1024x1536")
        self.assertTrue(got["is_person"])

    def test_normal_bypasses_person_defaults(self):
        got = m.parse_stu_arguments("!localdraw (a bowl of ramen) () (1024x1024) --normal", "1024x1536", True)
        self.assertFalse(got["is_person"])
        self.assertIsNone(got["style_lora_weight"])

    def test_positive_prefixes(self):
        plugin = m.LocalMediaOrchestrator()
        plugin.config = {"style_prefix": "STYLE"}
        person = plugin.prepare_positive("subject", True)
        self.assertTrue(person.startswith("STYLE, "))
        self.assertIn("coherent single-scene composition", person)
        self.assertIn("one main character", person)
        self.assertTrue(person.endswith("subject"))
        normal = plugin.prepare_positive("subject", False)
        self.assertTrue(normal.startswith("STYLE, "))
        self.assertIn("one coherent scene", normal)
        self.assertNotIn("GDCqw", person)
        self.assertNotIn("GDCqw", normal)
        self.assertTrue(normal.endswith("subject"))

    def test_busy_lock(self):
        plugin = m.LocalMediaOrchestrator()
        self.assertTrue(plugin.set_busy("person:1:1", "x"))
        self.assertFalse(plugin.set_busy("person:1:1", "y"))
        plugin.clear_busy("person:1:1")
        self.assertIsNone(plugin.busy_state("person:1:1"))

    def test_delivery_context_is_captured(self):
        plugin = m.LocalMediaOrchestrator()
        plugin.remember_delivery_context("bot-1", "person", "42", "person:42:42")
        delivery = plugin.latest_delivery_context()
        self.assertIsNotNone(delivery)
        self.assertEqual(delivery.bot_uuid, "bot-1")
        self.assertEqual(delivery.target_id, "42")

    def test_stateless_compiler_parses_json_after_think(self):
        plugin = m.LocalMediaOrchestrator()
        plugin.config = {"prompt_model": "deepseek-uuid", "prompt_compiler_instruction": "JSON only"}

        async def invoke(*args, **kwargs):
            return types.SimpleNamespace(content='<think>hidden</think>```json\n{"positive_prompt":"a girl","negative_prompt":"bad hands","is_person":true}\n```')

        plugin.invoke_llm = invoke
        got = asyncio.run(plugin.compile_draw_request("draw her"))
        self.assertEqual(got, {"positive": "a girl", "negative": "bad hands", "is_person": True})

if __name__ == "__main__":
    unittest.main()
