from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import time


ROOT = pathlib.Path(__file__).resolve().parents[1]
module_path = ROOT / "windows_bridge" / "bridge_server.py"
spec = importlib.util.spec_from_file_location("live_bridge_server", module_path)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

config = json.loads((ROOT / "windows_bridge" / "bridge_config.json").read_text(encoding="utf-8"))
bridge = module.Bridge(config)
job = bridge.create_job({
    "request_id": "live-test",
    "positive": "Japanese anime style, cinematic atmosphere, soft lighting, vibrant colors, clean line art, detailed background, a small blue teacup on a wooden table",
    "negative": "low quality, blurry, text, watermark",
    "width": 768,
    "height": 1024,
    "is_person": False,
    "turbo_weight": 0.30,
    "gdc_weight": 0.0,
})
deadline = time.monotonic() + 330
while time.monotonic() < deadline and job.status not in {"complete", "failed"}:
    print(json.dumps({"status": job.status, "phase": job.phase}, ensure_ascii=False), flush=True)
    time.sleep(5)
if job.status != "complete":
    raise SystemExit("live test failed: " + job.error)
output = ROOT / "tests" / "live_test_output.png"
output.write_bytes(job.image)
print(json.dumps({"status": job.status, "bytes": len(job.image), "output": str(output)}, ensure_ascii=False), flush=True)
