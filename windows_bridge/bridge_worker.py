from __future__ import annotations

import argparse
import json
import msvcrt
import os
import pathlib
import secrets
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Any


class FileMutex:
    def __init__(self, path: pathlib.Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = path.open("a+b")
        if path.stat().st_size == 0:
            self.handle.write(b"0")
            self.handle.flush()

    def acquire(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                time.sleep(0.25)
        return False

    def release(self) -> None:
        self.handle.seek(0)
        msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)


class QueueWorker:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.root = pathlib.Path(str(config["shared_root"]))
        self.requests = self.root / "requests"
        self.processing = self.root / "processing"
        self.status = self.root / "status"
        self.images = self.root / "images"
        for directory in (self.requests, self.processing, self.status, self.images):
            directory.mkdir(parents=True, exist_ok=True)
        shared_root = pathlib.Path(str(config["shared_root"]))
        self.gpu_mutex = FileMutex(
            pathlib.Path(str(config.get("gpu_lock_file", shared_root.parent / "gpu.lock")))
        )
        self.tts_control = pathlib.Path(
            str(config.get("tts_control_dir", shared_root.parent / "tts_control"))
        )
        self.tts_control.mkdir(parents=True, exist_ok=True)

    def acquire_gpu_for_comfy(self) -> None:
        unload_request = self.tts_control / "unload.request"
        runtime_state = self.tts_control / "runtime.json"
        unload_request.write_text(str(time.time()), encoding="ascii")
        deadline = time.monotonic() + int(self.config.get("tts_unload_timeout_seconds", 90))
        while time.monotonic() < deadline:
            loaded = False
            if runtime_state.is_file():
                try:
                    state = json.loads(runtime_state.read_text(encoding="utf-8-sig"))
                    fresh = time.time() - float(state.get("updated_at", 0)) < 180
                    loaded = bool(state.get("loaded", False)) and fresh
                except (OSError, ValueError, json.JSONDecodeError):
                    loaded = False
            if not loaded and self.gpu_mutex.acquire(1.0):
                unload_request.unlink(missing_ok=True)
                return
            time.sleep(0.5)
        unload_request.unlink(missing_ok=True)
        raise RuntimeError("timed out waiting for Irodori to release GPU memory")

    def write_status(self, job_id: str, status: str, phase: str, **extra: Any) -> None:
        payload = {"job_id": job_id, "status": status, "phase": phase, "updated_at": time.time(), **extra}
        destination = self.status / f"{job_id}.json"
        temporary = self.status / f".{job_id}.tmp"
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, destination)

    def api(self, path: str, method: str = "GET", body: dict[str, Any] | None = None, timeout: int = 10) -> bytes:
        url = str(self.config["comfy_url"]).rstrip("/") + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()

    def comfy_ready(self) -> bool:
        try:
            self.api("/object_info", timeout=3)
            return True
        except Exception:
            return False

    def ensure_comfy(self) -> None:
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
            cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=creationflags, close_fds=True,
        )
        deadline = time.monotonic() + int(self.config.get("comfy_start_timeout_seconds", 120))
        while time.monotonic() < deadline:
            if self.comfy_ready():
                return
            time.sleep(2)
        raise RuntimeError("ComfyUI did not become ready before startup timeout")

    def workflow(self, request: dict[str, Any]) -> dict[str, Any]:
        models = self.config["models"]
        return {
            "2": {"class_type": "UNETLoader", "inputs": {"unet_name": models["unet"], "weight_dtype": "default"}},
            "3": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["2", 0], "lora_name": models["turbo_lora"], "strength_model": float(request["turbo_weight"])}},
            "4": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["3", 0], "lora_name": models["gdc_lora"], "strength_model": float(request["gdc_weight"])}},
            "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": models["clip"], "type": "stable_diffusion", "device": "default"}},
            "6": {"class_type": "VAELoader", "inputs": {"vae_name": models["vae"]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": str(request["positive"]), "clip": ["5", 0]}},
            "8": {"class_type": "CLIPTextEncode", "inputs": {"text": str(request.get("negative", "")), "clip": ["5", 0]}},
            "9": {"class_type": "EmptyLatentImage", "inputs": {"width": int(request["width"]), "height": int(request["height"]), "batch_size": 1}},
            "10": {"class_type": "KSampler", "inputs": {"seed": secrets.randbelow(2**63 - 1), "steps": 30, "cfg": 4.0, "sampler_name": "er_sde", "scheduler": "simple", "denoise": 1.0, "model": ["4", 0], "positive": ["7", 0], "negative": ["8", 0], "latent_image": ["9", 0]}},
            "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["6", 0]}},
            "12": {"class_type": "SaveImage", "inputs": {"filename_prefix": f"LangBot/{request['request_id']}", "images": ["11", 0]}},
        }

    def run_request(self, request_file: pathlib.Path) -> None:
        job_id = request_file.stem
        claimed = self.processing / request_file.name
        try:
            os.replace(request_file, claimed)
        except FileNotFoundError:
            return
        gpu_acquired = False
        try:
            request = json.loads(claimed.read_text(encoding="utf-8-sig"))
            if str(request.get("request_id", "")) != job_id:
                raise RuntimeError("request id does not match filename")
            self.write_status(job_id, "running", "waiting_for_gpu")
            self.acquire_gpu_for_comfy()
            gpu_acquired = True
            self.write_status(job_id, "running", "starting_comfy")
            self.ensure_comfy()
            self.write_status(job_id, "running", "submitting")
            raw = self.api("/prompt", method="POST", body={"prompt": self.workflow(request), "client_id": job_id}, timeout=20)
            result = json.loads(raw.decode("utf-8"))
            prompt_id = str(result.get("prompt_id", ""))
            if not prompt_id:
                raise RuntimeError("ComfyUI rejected workflow: " + json.dumps(result, ensure_ascii=False)[:1000])
            self.write_status(job_id, "running", "generating", prompt_id=prompt_id)
            deadline = time.monotonic() + int(self.config.get("comfy_job_timeout_seconds", 300))
            while time.monotonic() < deadline:
                history = json.loads(self.api("/history/" + urllib.parse.quote(prompt_id), timeout=10).decode("utf-8"))
                record = history.get(prompt_id)
                if record:
                    comfy_status = record.get("status", {})
                    if comfy_status.get("status_str") == "error":
                        raise RuntimeError("ComfyUI execution error: " + json.dumps(comfy_status, ensure_ascii=False)[:1200])
                    image_infos: list[dict[str, Any]] = []
                    for output in record.get("outputs", {}).values():
                        if isinstance(output, dict) and isinstance(output.get("images"), list):
                            image_infos.extend(output["images"])
                    if image_infos:
                        info = image_infos[0]
                        query = urllib.parse.urlencode({"filename": info["filename"], "subfolder": info.get("subfolder", ""), "type": info.get("type", "output")})
                        image = self.api("/view?" + query, timeout=60)
                        suffix = pathlib.Path(str(info["filename"])).suffix.lower()
                        if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
                            suffix = ".png"
                        filename = job_id + suffix
                        destination = self.images / filename
                        temporary = self.images / ("." + filename + ".tmp")
                        temporary.write_bytes(image)
                        os.replace(temporary, destination)
                        self.write_status(job_id, "complete", "complete", prompt_id=prompt_id, image_file=filename, image_bytes=len(image))
                        return
                time.sleep(1.5)
            raise RuntimeError("ComfyUI job timed out")
        except Exception as exc:
            self.write_status(job_id, "failed", "failed", error=str(exc))
        finally:
            if gpu_acquired:
                self.gpu_mutex.release()
            claimed.unlink(missing_ok=True)

    def cleanup(self) -> None:
        cutoff = time.time() - 86400
        for directory in (self.status, self.images):
            for path in directory.iterdir():
                try:
                    if path.is_file() and path.stat().st_mtime < cutoff:
                        path.unlink()
                except OSError:
                    pass

    def serve(self) -> None:
        while True:
            handled = False
            for request_file in sorted(self.requests.glob("*.json"), key=lambda path: path.stat().st_mtime):
                handled = True
                self.run_request(request_file)
            if not handled:
                self.cleanup()
                time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    config = json.loads(pathlib.Path(args.config).resolve().read_text(encoding="utf-8-sig"))
    QueueWorker(config).serve()


if __name__ == "__main__":
    main()
