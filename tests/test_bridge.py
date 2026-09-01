from __future__ import annotations

import importlib.util
import pathlib
import sys
import tempfile
import unittest


PATH = pathlib.Path(__file__).resolve().parents[1] / "windows_bridge" / "bridge_worker.py"
SPEC = importlib.util.spec_from_file_location("bridge_server", PATH)
bridge_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bridge_module
SPEC.loader.exec_module(bridge_module)


class BridgeTests(unittest.TestCase):
    def test_api_workflow_template_bindings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            template = PATH.parent / "workflows" / "anima_text_to_image_api.json"
            bridge = bridge_module.QueueWorker(
                {
                    "shared_root": str(root / "queue"),
                    "comfy_url": "http://127.0.0.1:8188",
                    "gpu_lock_file": str(root / "gpu.lock"),
                    "tts_control_dir": str(root / "tts-control"),
                    "workflow_template": str(template),
                    "workflow_bindings": {
                        "positive": {"node": "7", "input": "text", "required": True},
                        "negative": {"node": "8", "input": "text"},
                        "width": {"node": "9", "input": "width"},
                        "height": {"node": "9", "input": "height"},
                        "base_lora_weight": {"node": "3", "input": "strength_model"},
                        "filename_prefix": {"node": "12", "input": "filename_prefix"},
                    },
                    "workflow_static_inputs": [
                        {"node": "2", "input": "unet_name", "value": "custom.safetensors"}
                    ],
                },
                PATH.parent,
            )
            try:
                flow = bridge.workflow(
                    {
                        "request_id": "test",
                        "positive": "STYLE, person",
                        "negative": "bad",
                        "width": 768,
                        "height": 1024,
                        "base_lora_weight": 0.25,
                        "style_lora_weight": 0.75,
                    }
                )
            finally:
                bridge.gpu_mutex.handle.close()
            self.assertEqual(flow["2"]["inputs"]["unet_name"], "custom.safetensors")
            self.assertEqual(flow["3"]["inputs"]["strength_model"], 0.25)
            self.assertEqual(flow["7"]["inputs"]["text"], "STYLE, person")
            self.assertEqual(flow["9"]["inputs"]["width"], 768)
            self.assertEqual(flow["12"]["inputs"]["filename_prefix"], "LangBot/test")
            self.assertNotIn("4", flow)

    def test_ui_example_contains_no_private_lora(self):
        path = PATH.parent / "workflows" / "anima_text_to_image_ui.json"
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("GDCqw", text)
        self.assertNotIn("chen-bin", text)


if __name__ == "__main__":
    unittest.main()
