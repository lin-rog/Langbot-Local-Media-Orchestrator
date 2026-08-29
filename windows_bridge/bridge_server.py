from __future__ import annotations

import argparse
import json
import mimetypes
import os
import pathlib
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass
class Job:
    job_id: str
    request: dict[str, Any]
    status: str = "queued"
    phase: str = "queued"
    error: str = ""
    prompt_id: str = ""
    image: bytes = b""
    mime: str = "image/png"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class Bridge:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.jobs: dict[str, Job] = {}
        self.lock = threading.RLock()
        self.comfy_start_lock = threading.Lock()

    def api(self, path: str, method: str = "GET", body: dict[str, Any] | None = None, timeout: int = 10) -> tuple[bytes, str]:
        url = str(self.config["comfy_url"]).rstrip("/") + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), response.headers.get_content_type()

    def comfy_ready(self) -> bool:
        try:
            self.api("/object_info", timeout=3)
            return True
        except Exception:
            return False

    def ensure_comfy(self) -> None:
        if self.comfy_ready():
            return
        with self.comfy_start_lock:
            if self.comfy_ready():
                return
            root = pathlib.Path(str(self.config["comfy_root"]))
            python = pathlib.Path(str(self.config["comfy_python"]))
            main = root / "main.py"
            if not python.is_file() or not main.is_file():
                raise RuntimeError("ComfyUI python or main.py path is invalid")
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(
                [str(python), "-s", str(main), "--listen", "127.0.0.1", "--port", "8188"],
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                close_fds=True,
            )
            deadline = time.monotonic() + int(self.config.get("comfy_start_timeout_seconds", 120))
            while time.monotonic() < deadline:
                if self.comfy_ready():
                    return
                time.sleep(2)
            raise RuntimeError("ComfyUI did not become ready before startup timeout")

    def workflow(self, request: dict[str, Any]) -> dict[str, Any]:
        models = self.config["models"]
        seed = secrets.randbelow(2**63 - 1)
        return {
            "2": {"class_type": "UNETLoader", "inputs": {"unet_name": models["unet"], "weight_dtype": "default"}},
            "3": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["2", 0], "lora_name": models["turbo_lora"], "strength_model": float(request["turbo_weight"])}},
            "4": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["3", 0], "lora_name": models["gdc_lora"], "strength_model": float(request["gdc_weight"])}},
            "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": models["clip"], "type": "stable_diffusion", "device": "default"}},
            "6": {"class_type": "VAELoader", "inputs": {"vae_name": models["vae"]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": str(request["positive"]), "clip": ["5", 0]}},
            "8": {"class_type": "CLIPTextEncode", "inputs": {"text": str(request.get("negative", "")), "clip": ["5", 0]}},
            "9": {"class_type": "EmptyLatentImage", "inputs": {"width": int(request["width"]), "height": int(request["height"]), "batch_size": 1}},
            "10": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": 30, "cfg": 4.0, "sampler_name": "er_sde", "scheduler": "simple", "denoise": 1.0, "model": ["4", 0], "positive": ["7", 0], "negative": ["8", 0], "latent_image": ["9", 0]}},
            "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["6", 0]}},
            "12": {"class_type": "SaveImage", "inputs": {"filename_prefix": f"LangBot/{request['request_id']}", "images": ["11", 0]}},
        }

    def create_job(self, request: dict[str, Any]) -> Job:
        required = ("positive", "negative", "width", "height", "turbo_weight", "gdc_weight", "request_id")
        missing = [name for name in required if name not in request]
        if missing:
            raise ValueError("missing fields: " + ", ".join(missing))
        width, height = int(request["width"]), int(request["height"])
        if (width, height) not in {(1024, 1024), (1024, 1536), (1536, 1024), (768, 1024), (1024, 768)}:
            raise ValueError("unsupported image dimensions")
        job = Job(job_id=str(uuid.uuid4()), request=request)
        with self.lock:
            self.jobs[job.job_id] = job
        threading.Thread(target=self.run_job, args=(job,), name=f"comfy-{job.job_id}", daemon=True).start()
        return job

    def update(self, job: Job, status: str, phase: str = "", error: str = "") -> None:
        with self.lock:
            job.status = status
            job.phase = phase or status
            job.error = error
            job.updated_at = time.time()

    def run_job(self, job: Job) -> None:
        try:
            self.update(job, "running", "starting_comfy")
            self.ensure_comfy()
            self.update(job, "running", "submitting")
            raw, _ = self.api("/prompt", method="POST", body={"prompt": self.workflow(job.request), "client_id": job.job_id}, timeout=20)
            result = json.loads(raw.decode("utf-8"))
            job.prompt_id = str(result.get("prompt_id", ""))
            if not job.prompt_id:
                raise RuntimeError("ComfyUI rejected workflow: " + json.dumps(result, ensure_ascii=False)[:1000])
            self.update(job, "running", "generating")
            deadline = time.monotonic() + int(self.config.get("comfy_job_timeout_seconds", 300))
            while time.monotonic() < deadline:
                raw, _ = self.api("/history/" + urllib.parse.quote(job.prompt_id), timeout=10)
                history = json.loads(raw.decode("utf-8"))
                record = history.get(job.prompt_id)
                if record:
                    status = record.get("status", {})
                    if status.get("status_str") == "error":
                        raise RuntimeError("ComfyUI execution error: " + json.dumps(status, ensure_ascii=False)[:1200])
                    outputs = record.get("outputs", {})
                    images: list[dict[str, Any]] = []
                    for output in outputs.values():
                        if isinstance(output, dict) and isinstance(output.get("images"), list):
                            images.extend(output["images"])
                    if images:
                        info = images[0]
                        query = urllib.parse.urlencode({"filename": info["filename"], "subfolder": info.get("subfolder", ""), "type": info.get("type", "output")})
                        image, mime = self.api("/view?" + query, timeout=60)
                        with self.lock:
                            job.image = image
                            job.mime = mime if mime.startswith("image/") else (mimetypes.guess_type(str(info["filename"]))[0] or "image/png")
                        self.update(job, "complete", "complete")
                        return
                time.sleep(1.5)
            raise RuntimeError("ComfyUI job timed out")
        except Exception as exc:
            self.update(job, "failed", "failed", str(exc))

    def cleanup(self) -> None:
        cutoff = time.time() - 3600
        with self.lock:
            for job_id, job in list(self.jobs.items()):
                if job.updated_at < cutoff:
                    self.jobs.pop(job_id, None)


class Handler(BaseHTTPRequestHandler):
    bridge: Bridge
    server_version = "LangBotComfyBridge/0.2"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), fmt % args, flush=True)

    def authorized(self) -> bool:
        expected = str(self.bridge.config.get("token", ""))
        return bool(expected) and secrets.compare_digest(self.headers.get("X-Bridge-Token", ""), expected)

    def json_response(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self.authorized():
            self.json_response(401, {"error": "unauthorized"})
            return
        self.bridge.cleanup()
        path = urllib.parse.urlsplit(self.path).path
        if path == "/health":
            self.json_response(200, {"status": "ok", "comfy_ready": self.bridge.comfy_ready(), "jobs": len(self.bridge.jobs)})
            return
        match = __import__("re").fullmatch(r"/jobs/([^/]+)(/image)?", path)
        if not match:
            self.json_response(404, {"error": "not found"})
            return
        with self.bridge.lock:
            job = self.bridge.jobs.get(match.group(1))
        if not job:
            self.json_response(404, {"error": "job not found"})
            return
        if match.group(2):
            if job.status != "complete" or not job.image:
                self.json_response(409, {"error": "image is not ready", "status": job.status})
                return
            self.send_response(200)
            self.send_header("Content-Type", job.mime)
            self.send_header("Content-Length", str(len(job.image)))
            self.end_headers()
            self.wfile.write(job.image)
            return
        self.json_response(200, {"job_id": job.job_id, "status": job.status, "phase": job.phase, "error": job.error, "prompt_id": job.prompt_id})

    def do_POST(self) -> None:
        if not self.authorized():
            self.json_response(401, {"error": "unauthorized"})
            return
        if urllib.parse.urlsplit(self.path).path != "/jobs":
            self.json_response(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 100_000:
                raise ValueError("invalid request size")
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(request, dict):
                raise ValueError("JSON body must be an object")
            job = self.bridge.create_job(request)
            self.json_response(202, {"job_id": job.job_id, "status": job.status})
        except (ValueError, json.JSONDecodeError) as exc:
            self.json_response(400, {"error": str(exc)})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    config_path = pathlib.Path(args.config).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if not str(config.get("token", "")) or config.get("token") == "replace-with-a-long-random-token":
        raise SystemExit("Set a non-default token in bridge_config.json")
    bridge = Bridge(config)
    Handler.bridge = bridge
    server = ThreadingHTTPServer((str(config.get("listen_host", "0.0.0.0")), int(config.get("listen_port", 8190))), Handler)
    print(f"Bridge listening on {server.server_address[0]}:{server.server_address[1]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()

