from __future__ import annotations

import importlib.util
import pathlib
import sys
import unittest


PATH = pathlib.Path(__file__).resolve().parents[1] / "windows_bridge" / "bridge_worker.py"
SPEC = importlib.util.spec_from_file_location("bridge_server", PATH)
bridge_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bridge_module
SPEC.loader.exec_module(bridge_module)


class BridgeTests(unittest.TestCase):
    def test_workflow_uses_gdc_chain(self):
        bridge = bridge_module.QueueWorker({
            "shared_root": str(pathlib.Path(__file__).resolve().parent / "queue-test"),
            "comfy_url": "http://127.0.0.1:8188",
            "gpu_lock_file": str(pathlib.Path(__file__).resolve().parent / "queue-test" / "gpu.lock"),
            "tts_control_dir": str(pathlib.Path(__file__).resolve().parent / "queue-test" / "tts-control"),
            "models": {
                "unet": "anima_aestheticV11.safetensors",
                "clip": "qwen_3_06b_base.safetensors",
                "vae": "qwen_image_vae.safetensors",
                "turbo_lora": "anima-turbo-lora-v0.1.safetensors",
                "gdc_lora": "GDCqw.safetensors",
            },
        })
        flow = bridge.workflow({
            "request_id": "test", "positive": "GDCqw, STYLE, person", "negative": "bad",
            "width": 1024, "height": 1024, "turbo_weight": 0.15, "gdc_weight": 0.60,
        })
        self.assertEqual(flow["4"]["inputs"]["lora_name"], "GDCqw.safetensors")
        self.assertEqual(flow["4"]["inputs"]["strength_model"], 0.60)
        self.assertEqual(flow["10"]["inputs"]["model"], ["4", 0])


if __name__ == "__main__":
    unittest.main()
