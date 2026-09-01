from __future__ import annotations

import argparse
import copy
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
    def __init__(self, config: dict[str, Any], config_dir: pathlib.Path | None = None) -> None:
        self.config = config
        self.config_dir = (config_dir or pathlib.Path.cwd()).resolve()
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

    def _workflow_template_path(self) -> pathlib.Path:
        raw = str(self.config.get("workflow_template", "") or "").strip()
        if not raw:
            raise RuntimeError("workflow_template is not configured")
        path = pathlib.Path(raw)
        return path.resolve() if path.is_absolute() else (self.config_dir / path).resolve()

    @staticmethod
    def _set_node_input(
        workflow: dict[str, Any], node_id: Any, input_name: Any, value: Any
    ) -> None:
        node_key = str(node_id)
        node = workflow.get(node_key)
        if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
            raise RuntimeError(f"workflow node {node_key!r} is missing or has no inputs")
        input_key = str(input_name)
        if input_key not in node["inputs"]:
            raise RuntimeError(
                f"workflow node {node_key!r} has no input {input_key!r}"
            )
        node["inputs"][input_key] = value

    def _load_workflow_template(self) -> dict[str, Any]:
        path = self._workflow_template_path()
        try:
            template = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            raise RuntimeError(f"workflow template does not exist: {path}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"workflow template is not valid JSON: {path}") from exc
        if not isinstance(template, dict):
            raise RuntimeError("workflow template must be a JSON object")
        if isinstance(template.get("nodes"), list):
            raise RuntimeError(
                "workflow_template must use ComfyUI API format; in ComfyUI choose "
                "Save (API Format), not the editable UI workflow format"
            )
        for node_id, node in template.items():
            if not isinstance(node, dict) or not isinstance(node.get("class_type"), str):
                raise RuntimeError(
                    f"workflow template node {node_id!r} is not in ComfyUI API format"
                )
        return template

    def workflow(self, request: dict[str, Any]) -> dict[str, Any]:
        workflow = copy.deepcopy(self._load_workflow_template())
        for override in self.config.get("workflow_static_inputs", []) or []:
            if not isinstance(override, dict):
                raise RuntimeError("workflow_static_inputs entries must be objects")
            self._set_node_input(
                workflow, override.get("node"), override.get("input"), override.get("value")
            )

        runtime_values = dict(request)
        runtime_values.setdefault("seed", secrets.randbelow(2**63 - 1))
        runtime_values.setdefault(
            "filename_prefix", f"LangBot/{request['request_id']}"
        )
        bindings = self.config.get("workflow_bindings", {}) or {}
        if not isinstance(bindings, dict):
            raise RuntimeError("workflow_bindings must be an object")
        for request_field, binding in bindings.items():
            if binding is None:
                continue
            if not isinstance(binding, dict):
                raise RuntimeError(
                    f"workflow binding for {request_field!r} must be an object"
                )
            if request_field not in runtime_values:
                if bool(binding.get("required", False)):
                    raise RuntimeError(
                        f"required workflow request field is missing: {request_field}"
                    )
                continue
            self._set_node_input(
                workflow,
                binding.get("node"),
                binding.get("input"),
                runtime_values[request_field],
            )
        return workflow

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
    config_path = pathlib.Path(args.config).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    QueueWorker(config, config_path.parent).serve()


if __name__ == "__main__":
    main()
