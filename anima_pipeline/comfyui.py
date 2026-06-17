"""Small ComfyUI HTTP API client used by the CLI.

ComfyUI expects a workflow exported in API format. This module loads that
workflow, writes the generated positive/negative prompt text into configured
node IDs, submits it, waits for completion, then downloads output images.
Both local ComfyUI server routes and Comfy Cloud routes are supported.
"""
from __future__ import annotations

from dataclasses import dataclass
import copy
import json
from pathlib import Path
import time
from typing import Any, Callable

import requests


CLOUD_PROVIDERS = {"cloud", "comfy_cloud", "comfycloud", "comfy_org_cloud"}
LOCAL_PROVIDERS = {"local", "server", "comfyui", "self_hosted", "self-hosted"}
CLOUD_SUCCESS_STATUSES = {"completed", "complete", "success", "succeeded"}
CLOUD_FAILURE_STATUSES = {"failed", "failure", "error", "cancelled", "canceled"}


class ComfyUIError(RuntimeError):
    """Raised when ComfyUI configuration, validation, or execution fails."""


@dataclass(frozen=True)
class SavedImage:
    node_id: str
    filename: str
    subfolder: str
    folder_type: str
    path: Path


@dataclass(frozen=True)
class ComfyRunResult:
    prompt_id: str
    images: list[SavedImage]


def is_cloud_provider(provider: str) -> bool:
    return provider.strip().lower() in CLOUD_PROVIDERS


def default_url_for_provider(provider: str) -> str:
    return "https://cloud.comfy.org" if is_cloud_provider(provider) else "http://127.0.0.1:8188"


class ComfyUIClient:
    def __init__(
        self,
        base_url: str,
        timeout: float,
        poll_interval: float,
        provider: str = "local",
        api_key: str = "",
        request_timeout: float = 30.0,
        log: Callable[[str], None] | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.request_timeout = request_timeout
        self.log = log or (lambda _message: None)
        self.provider = provider.strip().lower()
        self.api_key = api_key.strip()
        if self.provider in CLOUD_PROVIDERS:
            self.is_cloud = True
        elif self.provider in LOCAL_PROVIDERS:
            self.is_cloud = False
        else:
            raise ComfyUIError(
                "Unknown ComfyUI provider. Use 'local' or 'cloud': "
                f"{provider}"
            )
        if self.is_cloud and not self.api_key:
            raise ComfyUIError(
                "Comfy Cloud API key is required. Set COMFY_CLOUD_API_KEY "
                "or ANIMA_COMFY_API_KEY_ENV."
            )

    def load_workflow(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            raise ComfyUIError(f"ComfyUI workflow file not found: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ComfyUIError(f"ComfyUI workflow is not valid JSON: {path}") from e
        if not isinstance(data, dict):
            raise ComfyUIError("ComfyUI workflow must be a JSON object.")
        if "nodes" in data and isinstance(data.get("nodes"), list):
            raise ComfyUIError(
                "ComfyUI workflow looks like the UI save format. Export it with "
                "File -> Export Workflow (API), then use that JSON file."
            )
        return data

    def prepare_workflow(
        self,
        workflow: dict[str, Any],
        positive_prompt: str,
        negative_prompt: str,
        positive_node_id: str,
        negative_node_id: str | None = None,
    ) -> dict[str, Any]:
        prepared = copy.deepcopy(workflow)
        self._set_node_input_text(prepared, positive_node_id, positive_prompt)
        if negative_node_id:
            self._set_node_input_text(prepared, negative_node_id, negative_prompt)
        return prepared

    def generate(self, workflow: dict[str, Any], output_dir: Path) -> ComfyRunResult:
        self.log(f"submitting workflow to {self.base_url} ({'cloud' if self.is_cloud else 'local'})")
        prompt_id = self.queue_prompt(workflow)
        self.log(f"queued prompt_id: {prompt_id}")
        outputs = self.wait_for_outputs(prompt_id)
        image_refs = self._image_refs(outputs)
        self.log(f"found {len(image_refs)} output image reference(s)")
        images = self.download_images(image_refs, output_dir)
        return ComfyRunResult(prompt_id=prompt_id, images=images)

    def queue_prompt(self, workflow: dict[str, Any]) -> str:
        response = requests.post(
            self._url("prompt"),
            headers=self._headers(json_body=True),
            json={"prompt": workflow},
            timeout=self.request_timeout,
        )
        if response.status_code >= 400:
            raise ComfyUIError(_http_error("ComfyUI rejected the workflow", response))
        data = response.json()
        prompt_id = data.get("prompt_id")
        if not isinstance(prompt_id, str) or not prompt_id:
            raise ComfyUIError(f"ComfyUI did not return prompt_id: {data}")
        return prompt_id

    def wait_for_outputs(self, prompt_id: str) -> dict[str, Any]:
        if self.is_cloud:
            return self.wait_for_cloud_outputs(prompt_id)

        history_item = self.wait_for_history(prompt_id)
        outputs = history_item.get("outputs", {})
        return outputs if isinstance(outputs, dict) else {}

    def wait_for_history(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        last_error = ""
        last_log = 0.0
        while time.monotonic() < deadline:
            response = requests.get(
                self._url(f"history/{prompt_id}"),
                headers=self._headers(),
                timeout=self.request_timeout,
            )
            if response.status_code >= 400:
                last_error = _http_error("ComfyUI history request failed", response)
            else:
                data = response.json()
                item = data.get(prompt_id)
                if isinstance(item, dict):
                    self.log("local ComfyUI job completed")
                    error = _history_error(item)
                    if error:
                        raise ComfyUIError(error)
                    return item
            now = time.monotonic()
            if now - last_log >= max(self.poll_interval, 5.0):
                detail = f" ({last_error})" if last_error else ""
                self.log(f"waiting for local ComfyUI history{detail}")
                last_log = now
            time.sleep(self.poll_interval)
        detail = f" Last error: {last_error}" if last_error else ""
        raise ComfyUIError(
            f"Timed out waiting for ComfyUI prompt {prompt_id}.{detail}"
        )

    def wait_for_cloud_outputs(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        last_status = ""
        last_logged_status = ""
        while time.monotonic() < deadline:
            response = requests.get(
                self._url(f"job/{prompt_id}/status"),
                headers=self._headers(),
                timeout=self.request_timeout,
            )
            if response.status_code >= 400:
                raise ComfyUIError(
                    _http_error("Comfy Cloud status request failed", response)
                )

            data = response.json()
            status = str(data.get("status") or "").strip().lower()
            last_status = status or str(data)
            if last_status != last_logged_status:
                self.log(f"Comfy Cloud status: {last_status}")
                last_logged_status = last_status
            if status in CLOUD_SUCCESS_STATUSES:
                self.log("fetching Comfy Cloud job outputs")
                return self.fetch_cloud_job_outputs(prompt_id)
            if status in CLOUD_FAILURE_STATUSES:
                detail = data.get("error") or data.get("message") or data
                raise ComfyUIError(f"Comfy Cloud job {status}: {detail}")
            time.sleep(self.poll_interval)

        raise ComfyUIError(
            f"Timed out waiting for Comfy Cloud prompt {prompt_id}. "
            f"Last status: {last_status or 'unknown'}"
        )

    def fetch_cloud_job_outputs(self, prompt_id: str) -> dict[str, Any]:
        response = requests.get(
            self._url(f"jobs/{prompt_id}"),
            headers=self._headers(),
            timeout=self.request_timeout,
        )
        if response.status_code >= 400:
            raise ComfyUIError(
                _http_error("Comfy Cloud job detail request failed", response)
            )
        data = response.json()
        outputs = data.get("outputs")
        if not isinstance(outputs, dict):
            job = data.get("job")
            outputs = job.get("outputs") if isinstance(job, dict) else {}
        return outputs if isinstance(outputs, dict) else {}

    def download_images(
        self,
        image_refs: list[tuple[str, dict[str, Any]]],
        output_dir: Path,
    ) -> list[SavedImage]:
        output_dir.mkdir(parents=True, exist_ok=True)
        saved: list[SavedImage] = []
        for node_id, image in image_refs:
            filename = str(image.get("filename") or "").strip()
            if not filename:
                continue
            subfolder = str(image.get("subfolder") or "")
            folder_type = str(image.get("type") or "output")
            response = requests.get(
                self._url("view"),
                headers=self._headers(),
                params={
                    "filename": filename,
                    "subfolder": subfolder,
                    "type": folder_type,
                },
                allow_redirects=not self.is_cloud,
                timeout=self.request_timeout,
            )
            if self.is_cloud and response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise ComfyUIError("Comfy Cloud image redirect had no Location header")
                response = requests.get(location, timeout=self.request_timeout)
            if response.status_code >= 400:
                raise ComfyUIError(_http_error("ComfyUI image download failed", response))
            path = _unique_path(output_dir / Path(filename).name)
            path.write_bytes(response.content)
            saved.append(
                SavedImage(
                    node_id=node_id,
                    filename=filename,
                    subfolder=subfolder,
                    folder_type=folder_type,
                    path=path,
                )
            )
        return saved

    def _set_node_input_text(
        self,
        workflow: dict[str, Any],
        node_id: str,
        text: str,
    ) -> None:
        node_key = str(node_id)
        node = workflow.get(node_key)
        if not isinstance(node, dict):
            raise ComfyUIError(f"ComfyUI node ID not found in workflow: {node_key}")
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            raise ComfyUIError(f"ComfyUI node has no inputs object: {node_key}")
        inputs["text"] = text

    def _image_refs(self, outputs: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        refs: list[tuple[str, dict[str, Any]]] = []
        for node_id, output in outputs.items():
            if not isinstance(output, dict):
                continue
            images = output.get("images", [])
            if not isinstance(images, list):
                continue
            for image in images:
                if isinstance(image, dict):
                    refs.append((str(node_id), image))
        return refs

    def _url(self, path: str) -> str:
        path = path.lstrip("/")
        prefix = "api/" if self.is_cloud else ""
        return f"{self.base_url}/{prefix}{path}"

    def _headers(self, json_body: bool = False) -> dict[str, str]:
        headers: dict[str, str] = {}
        if json_body:
            headers["Content-Type"] = "application/json"
        if self.is_cloud:
            headers["X-API-Key"] = self.api_key
        return headers


def _history_error(history_item: dict[str, Any]) -> str:
    status = history_item.get("status")
    if not isinstance(status, dict):
        return ""
    status_str = str(status.get("status_str") or "").lower()
    completed = status.get("completed")
    if status_str not in {"error", "failed"} and completed is not False:
        return ""

    messages = status.get("messages", [])
    details: list[str] = []
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, (list, tuple)) and len(message) >= 2:
                payload = message[1]
                if isinstance(payload, dict):
                    exception = payload.get("exception_message")
                    node_id = payload.get("node_id")
                    node_type = payload.get("node_type")
                    if exception:
                        prefix = f"node {node_id} ({node_type})" if node_id else "node"
                        details.append(f"{prefix}: {exception}")
    suffix = f": {'; '.join(details)}" if details else ""
    return f"ComfyUI execution failed{suffix}"


def _http_error(prefix: str, response: requests.Response) -> str:
    text = response.text.strip()
    if len(text) > 1000:
        text = text[:1000] + "..."
    return f"{prefix} ({response.status_code})" + (f": {text}" if text else "")


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    i = 1
    while True:
        candidate = parent / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1
