"""Minimal httpx client stub for ai-core-service (gateway + face + vision + registry)."""

from __future__ import annotations

from typing import Any, Literal

import httpx


class AiCoreClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 60.0,
        face_base_url: str | None = None,
        vision_base_url: str | None = None,
        registry_base_url: str | None = None,
        mgmt_base_url: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.face_base_url = (face_base_url or base_url).rstrip("/")
        self.vision_base_url = (vision_base_url or base_url).rstrip("/")
        self.registry_base_url = (registry_base_url or base_url).rstrip("/")
        self.mgmt_base_url = (mgmt_base_url or base_url).rstrip("/")
        self.api_key = api_key
        self._client = httpx.Client(timeout=timeout, headers={"X-API-Key": api_key})

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> AiCoreClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def health(self) -> dict[str, Any]:
        return self._client.get(f"{self.base_url}/health").raise_for_status().json()

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        mode: Literal["answer", "light"] = "answer",
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
        model: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "messages": messages,
            "mode": mode,
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if system:
            body["system"] = system
        if model:
            body["model"] = model
        return self._client.post(f"{self.base_url}/v1/llm/generate", json=body).raise_for_status().json()

    def generate_image(
        self,
        prompt: str,
        *,
        aspect_ratio: str | None = None,
        image_size: str = "1K",
        background: str = "auto",
        thinking_level: str = "medium",
        store: bool = True,
        label: str = "",
        filename: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "prompt": prompt,
            "imageSize": image_size,
            "background": background,
            "thinkingLevel": thinking_level,
            "store": store,
            "label": label,
        }
        if aspect_ratio:
            body["aspectRatio"] = aspect_ratio
        if filename:
            body["filename"] = filename
        return (
            self._client.post(f"{self.mgmt_base_url}/v1/core/images/generate", json=body).raise_for_status().json()
        )

    def embed(
        self,
        texts: list[str],
        *,
        task_type: Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"] = "RETRIEVAL_DOCUMENT",
    ) -> dict[str, Any]:
        return (
            self._client.post(
                f"{self.base_url}/v1/embeddings",
                json={"texts": texts, "taskType": task_type},
            )
            .raise_for_status()
            .json()
        )

    def tts(
        self,
        text: str,
        *,
        locale: str = "en",
        provider: str | None = None,
        voice_id: str | None = None,
    ) -> tuple[bytes, str]:
        body: dict[str, Any] = {"text": text, "locale": locale}
        if provider:
            body["provider"] = provider
        if voice_id:
            body["voiceId"] = voice_id
        resp = self._client.post(f"{self.base_url}/v1/tts", json=body)
        resp.raise_for_status()
        return resp.content, resp.headers.get("X-TTS-Provider", "")

    def stt(
        self,
        audio: bytes,
        *,
        filename: str = "audio.webm",
        content_type: str = "audio/webm",
        language: str | None = None,
        provider: str = "auto",
    ) -> dict[str, Any]:
        data: dict[str, str] = {"provider": provider}
        if language:
            data["language"] = language
        files = {"file": (filename, audio, content_type)}
        return (
            self._client.post(f"{self.base_url}/v1/stt", data=data, files=files)
            .raise_for_status()
            .json()
        )

    def face_detect(
        self, image: bytes, *, filename: str = "frame.jpg", content_type: str = "image/jpeg"
    ) -> dict[str, Any]:
        files = {"file": (filename, image, content_type)}
        return (
            self._client.post(f"{self.face_base_url}/v1/vision/face/detect", files=files)
            .raise_for_status()
            .json()
        )

    def face_embed(
        self,
        image: bytes,
        *,
        filename: str = "frame.jpg",
        content_type: str = "image/jpeg",
        max_faces: int = 1,
        pre_cropped: bool = False,
    ) -> dict[str, Any]:
        files = {"file": (filename, image, content_type)}
        data = {"maxFaces": str(max_faces), "preCropped": "true" if pre_cropped else "false"}
        return (
            self._client.post(f"{self.face_base_url}/v1/vision/face/embed", data=data, files=files)
            .raise_for_status()
            .json()
        )

    def face_quality(
        self,
        image: bytes,
        *,
        filename: str = "frame.jpg",
        content_type: str = "image/jpeg",
        angle: str | None = None,
    ) -> dict[str, Any]:
        files = {"file": (filename, image, content_type)}
        data = {"angle": angle} if angle else None
        return (
            self._client.post(f"{self.face_base_url}/v1/vision/face/quality", data=data, files=files)
            .raise_for_status()
            .json()
        )

    def face_liveness(
        self,
        frames: list[bytes],
        *,
        content_type: str = "image/jpeg",
    ) -> dict[str, Any]:
        files = [("files", (f"f{i}.jpg", frame, content_type)) for i, frame in enumerate(frames)]
        return (
            self._client.post(f"{self.face_base_url}/v1/vision/face/liveness", files=files)
            .raise_for_status()
            .json()
        )

    def face_compare(
        self,
        embedding_a: list[float],
        embedding_b: list[float],
        *,
        threshold: float = 0.4,
    ) -> dict[str, Any]:
        return (
            self._client.post(
                f"{self.face_base_url}/v1/vision/face/compare",
                json={"embeddingA": embedding_a, "embeddingB": embedding_b, "threshold": threshold},
            )
            .raise_for_status()
            .json()
        )

    def vision_models(self) -> dict[str, Any]:
        return self._client.get(f"{self.vision_base_url}/v1/vision/models").raise_for_status().json()

    def vision_detect(
        self,
        image: bytes,
        *,
        filename: str = "frame.jpg",
        content_type: str = "image/jpeg",
        model_id: str | None = None,
        confidence: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
        classes: str | None = None,
    ) -> dict[str, Any]:
        files = {"file": (filename, image, content_type)}
        data: dict[str, str] = {}
        if model_id:
            data["modelId"] = model_id
        if confidence is not None:
            data["confidence"] = str(confidence)
        if iou is not None:
            data["iou"] = str(iou)
        if imgsz is not None:
            data["imgsz"] = str(imgsz)
        if classes:
            data["classes"] = classes
        return (
            self._client.post(
                f"{self.vision_base_url}/v1/vision/detect",
                data=data or None,
                files=files,
            )
            .raise_for_status()
            .json()
        )

    def vision_detect_batch(
        self,
        images: list[bytes],
        *,
        content_type: str = "image/jpeg",
        model_id: str | None = None,
        confidence: float | None = None,
    ) -> dict[str, Any]:
        files = [("files", (f"f{i}.jpg", frame, content_type)) for i, frame in enumerate(images)]
        data: dict[str, str] = {}
        if model_id:
            data["modelId"] = model_id
        if confidence is not None:
            data["confidence"] = str(confidence)
        return (
            self._client.post(
                f"{self.vision_base_url}/v1/vision/detect/batch",
                data=data or None,
                files=files,
            )
            .raise_for_status()
            .json()
        )

    def list_models(self) -> dict[str, Any]:
        return self._client.get(f"{self.registry_base_url}/v1/models").raise_for_status().json()

    def get_model(self, model_key: str) -> dict[str, Any]:
        return (
            self._client.get(f"{self.registry_base_url}/v1/models/{model_key}")
            .raise_for_status()
            .json()
        )

    def register_model(self, body: dict[str, Any]) -> dict[str, Any]:
        return (
            self._client.post(f"{self.registry_base_url}/v1/models/register", json=body)
            .raise_for_status()
            .json()
        )

    def activate_model_version(self, model_key: str, version: str) -> dict[str, Any]:
        return (
            self._client.post(
                f"{self.registry_base_url}/v1/models/{model_key}/versions/{version}/activate"
            )
            .raise_for_status()
            .json()
        )

    def download_model_artifact(self, model_key: str, version: str) -> bytes:
        return (
            self._client.get(
                f"{self.registry_base_url}/v1/models/{model_key}/versions/{version}/artifact"
            )
            .raise_for_status()
            .content
        )

    def create_train_job(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return (
            self._client.post(f"{self.registry_base_url}/v1/train/jobs", json=body or {})
            .raise_for_status()
            .json()
        )

    def list_train_jobs(self) -> dict[str, Any]:
        return self._client.get(f"{self.registry_base_url}/v1/train/jobs").raise_for_status().json()

    def get_train_job(self, job_id: str) -> dict[str, Any]:
        return (
            self._client.get(f"{self.registry_base_url}/v1/train/jobs/{job_id}")
            .raise_for_status()
            .json()
        )

    def cancel_train_job(self, job_id: str) -> dict[str, Any]:
        return (
            self._client.post(f"{self.registry_base_url}/v1/train/jobs/{job_id}/cancel")
            .raise_for_status()
            .json()
        )

    def resume_train_job(self, job_id: str) -> dict[str, Any]:
        """Re-queue a failed or cancelled job; it continues from its last.pt when one exists."""
        return (
            self._client.post(f"{self.registry_base_url}/v1/train/jobs/{job_id}/resume")
            .raise_for_status()
            .json()
        )

    def compare_model(
        self,
        model_key: str,
        candidate: str,
        *,
        baseline: str | None = None,
        dataset_uri: str | None = None,
        metric: str = "mAP50-95",
        tolerance: float = 0.0,
        imgsz: int = 640,
    ) -> dict[str, Any]:
        """Queue an offline comparison of candidate vs production (ADR-024). Poll get_model_comparison."""
        body: dict[str, Any] = {"candidate": candidate, "metric": metric, "tolerance": tolerance, "imgsz": imgsz}
        if baseline:
            body["baseline"] = baseline
        if dataset_uri:
            body["datasetUri"] = dataset_uri
        return (
            self._client.post(f"{self.registry_base_url}/v1/models/{model_key}/compare", json=body)
            .raise_for_status()
            .json()
        )

    def get_model_comparison(self, model_key: str, compare_id: str) -> dict[str, Any]:
        return (
            self._client.get(f"{self.registry_base_url}/v1/models/{model_key}/compare/{compare_id}")
            .raise_for_status()
            .json()
        )

    def list_model_comparisons(self, model_key: str) -> dict[str, Any]:
        return (
            self._client.get(f"{self.registry_base_url}/v1/models/{model_key}/compare")
            .raise_for_status()
            .json()
        )

    def rollback_model(self, model_key: str, version: str | None = None) -> dict[str, Any]:
        body = {"version": version} if version else None
        return (
            self._client.post(f"{self.registry_base_url}/v1/models/{model_key}/rollback", json=body)
            .raise_for_status()
            .json()
        )

    def list_train_workers(self) -> dict[str, Any]:
        return self._client.get(f"{self.registry_base_url}/v1/train/workers").raise_for_status().json()

    def report_train_worker(self, body: dict[str, Any]) -> dict[str, Any]:
        return (
            self._client.post(f"{self.registry_base_url}/v1/train/workers/report", json=body)
            .raise_for_status()
            .json()
        )

    def list_playground_history(self, *, lab: str | None = None, limit: int = 50) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if lab:
            params["lab"] = lab
        return (
            self._client.get(f"{self.registry_base_url}/v1/ops/history", params=params)
            .raise_for_status()
            .json()
        )

    def record_playground_event(self, body: dict[str, Any]) -> dict[str, Any]:
        return (
            self._client.post(f"{self.registry_base_url}/v1/ops/history", json=body)
            .raise_for_status()
            .json()
        )

    def list_ops_projects(self) -> dict[str, Any]:
        return self._client.get(f"{self.mgmt_base_url}/v1/mgmt/projects").raise_for_status().json()

    def create_ops_project(self, body: dict[str, Any]) -> dict[str, Any]:
        return (
            self._client.post(f"{self.mgmt_base_url}/v1/mgmt/projects", json=body).raise_for_status().json()
        )

    def issue_ops_key(self, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return (
            self._client.post(f"{self.mgmt_base_url}/v1/mgmt/projects/{project_id}/keys", json=body)
            .raise_for_status()
            .json()
        )

    def revoke_ops_key(self, project_id: str, key_id: str) -> dict[str, Any]:
        return (
            self._client.post(f"{self.mgmt_base_url}/v1/mgmt/projects/{project_id}/keys/{key_id}/revoke")
            .raise_for_status()
            .json()
        )

    def ops_usage(self, project_id: str | None = None) -> dict[str, Any]:
        params = {"project_id": project_id} if project_id else None
        return self._client.get(f"{self.mgmt_base_url}/v1/mgmt/usage", params=params).raise_for_status().json()

    def ops_audit(self, project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if project_id:
            params["project_id"] = project_id
        return self._client.get(f"{self.mgmt_base_url}/v1/mgmt/audit", params=params).raise_for_status().json()

    def ops_gpu(self) -> dict[str, Any]:
        return self._client.get(f"{self.mgmt_base_url}/v1/mgmt/gpu").raise_for_status().json()

    def report_ops_gpu(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._client.post(f"{self.mgmt_base_url}/v1/mgmt/gpu/report", json=body).raise_for_status().json()

    def list_ops_media(self, project_id: str, kind: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"project_id": project_id}
        if kind:
            params["kind"] = kind
        return self._client.get(f"{self.mgmt_base_url}/v1/mgmt/media", params=params).raise_for_status().json()

    def upload_ops_media(
        self,
        project_id: str,
        kind: str,
        filename: str,
        data: bytes,
        *,
        content_type: str = "image/jpeg",
        label: str = "",
    ) -> dict[str, Any]:
        return (
            self._client.post(
                f"{self.mgmt_base_url}/v1/mgmt/media",
                data={"projectId": project_id, "kind": kind, "label": label},
                files={"file": (filename, data, content_type)},
            )
            .raise_for_status()
            .json()
        )

    # --- BFF async jobs (/v1/core/jobs on mgmt_base_url) -----------------------------------

    def create_core_job(
        self,
        job_type: str,
        payload: dict[str, Any] | None = None,
        *,
        webhook_url: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Queue train / video / ocr / stream / rag work. Returns the job (202), or the original
        job (200) when ``idempotency_key`` was already used with the same body; 409 if the body differs.
        Pass the same key when you resend after a timeout so the work is not queued twice."""
        resp = self._client.post(
            f"{self.mgmt_base_url}/v1/core/jobs",
            json=_job_body(job_type, payload, webhook_url),
            headers=_idempotency(idempotency_key),
        )
        return resp.raise_for_status().json()

    def get_core_job(self, job_id: str) -> dict[str, Any]:
        return self._client.get(f"{self.mgmt_base_url}/v1/core/jobs/{job_id}").raise_for_status().json()

    def wait_core_job(self, job_id: str, *, timeout: float = 120.0, interval: float = 0.5) -> dict[str, Any]:
        """Poll until succeeded / failed / cancelled. Raises TimeoutError with the last state."""
        import time

        deadline = time.monotonic() + timeout
        while True:
            job = self.get_core_job(job_id)
            if job.get("status") in _TERMINAL:
                return job
            if time.monotonic() >= deadline:
                raise TimeoutError(f"job {job_id} still {job.get('status')} after {timeout}s")
            time.sleep(interval)

    def retry_core_job(self, job_id: str) -> dict[str, Any]:
        """Re-queue a failed job (dead-lettered or not) with a fresh attempt budget."""
        return (
            self._client.post(f"{self.mgmt_base_url}/v1/core/jobs/{job_id}/retry").raise_for_status().json()
        )

    def list_dead_letter_jobs(self, project_id: str | None = None, *, limit: int = 50) -> dict[str, Any]:
        """Jobs that failed after every retry. Needs a service key (CORE_API_KEYS)."""
        params: dict[str, Any] = {"limit": limit}
        if project_id:
            params["project_id"] = project_id
        return (
            self._client.get(f"{self.mgmt_base_url}/v1/mgmt/jobs/dead-letter", params=params)
            .raise_for_status()
            .json()
        )


class AsyncAiCoreClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 60.0,
        face_base_url: str | None = None,
        vision_base_url: str | None = None,
        registry_base_url: str | None = None,
        mgmt_base_url: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.face_base_url = (face_base_url or base_url).rstrip("/")
        self.vision_base_url = (vision_base_url or base_url).rstrip("/")
        self.registry_base_url = (registry_base_url or base_url).rstrip("/")
        self.mgmt_base_url = (mgmt_base_url or base_url).rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout, headers={"X-API-Key": api_key})

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> AsyncAiCoreClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def generate(self, messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]:
        body: dict[str, Any] = {"messages": messages, **kwargs}
        if "max_output_tokens" in body:
            body["maxOutputTokens"] = body.pop("max_output_tokens")
        resp = await self._client.post(f"{self.base_url}/v1/llm/generate", json=body)
        resp.raise_for_status()
        return resp.json()

    async def embed(self, texts: list[str], *, task_type: str = "RETRIEVAL_DOCUMENT") -> dict[str, Any]:
        resp = await self._client.post(
            f"{self.base_url}/v1/embeddings",
            json={"texts": texts, "taskType": task_type},
        )
        resp.raise_for_status()
        return resp.json()

    async def face_embed(self, image: bytes, **kwargs: Any) -> dict[str, Any]:
        max_faces = int(kwargs.get("max_faces", 1))
        pre_cropped = bool(kwargs.get("pre_cropped", False))
        filename = str(kwargs.get("filename", "frame.jpg"))
        content_type = str(kwargs.get("content_type", "image/jpeg"))
        files = {"file": (filename, image, content_type)}
        data = {"maxFaces": str(max_faces), "preCropped": "true" if pre_cropped else "false"}
        resp = await self._client.post(f"{self.face_base_url}/v1/vision/face/embed", data=data, files=files)
        resp.raise_for_status()
        return resp.json()

    async def face_compare(
        self,
        embedding_a: list[float],
        embedding_b: list[float],
        *,
        threshold: float = 0.4,
    ) -> dict[str, Any]:
        resp = await self._client.post(
            f"{self.face_base_url}/v1/vision/face/compare",
            json={"embeddingA": embedding_a, "embeddingB": embedding_b, "threshold": threshold},
        )
        resp.raise_for_status()
        return resp.json()

    async def vision_detect(self, image: bytes, **kwargs: Any) -> dict[str, Any]:
        filename = str(kwargs.get("filename", "frame.jpg"))
        content_type = str(kwargs.get("content_type", "image/jpeg"))
        files = {"file": (filename, image, content_type)}
        data: dict[str, str] = {}
        if kwargs.get("model_id"):
            data["modelId"] = str(kwargs["model_id"])
        if kwargs.get("confidence") is not None:
            data["confidence"] = str(kwargs["confidence"])
        resp = await self._client.post(
            f"{self.vision_base_url}/v1/vision/detect",
            data=data or None,
            files=files,
        )
        resp.raise_for_status()
        return resp.json()

    async def list_models(self) -> dict[str, Any]:
        resp = await self._client.get(f"{self.registry_base_url}/v1/models")
        resp.raise_for_status()
        return resp.json()

    async def register_model(self, body: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post(f"{self.registry_base_url}/v1/models/register", json=body)
        resp.raise_for_status()
        return resp.json()

    async def create_train_job(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self._client.post(f"{self.registry_base_url}/v1/train/jobs", json=body or {})
        resp.raise_for_status()
        return resp.json()

    async def get_train_job(self, job_id: str) -> dict[str, Any]:
        resp = await self._client.get(f"{self.registry_base_url}/v1/train/jobs/{job_id}")
        resp.raise_for_status()
        return resp.json()

    async def rollback_model(self, model_key: str, version: str | None = None) -> dict[str, Any]:
        body = {"version": version} if version else None
        resp = await self._client.post(f"{self.registry_base_url}/v1/models/{model_key}/rollback", json=body)
        resp.raise_for_status()
        return resp.json()

    async def list_train_workers(self) -> dict[str, Any]:
        resp = await self._client.get(f"{self.registry_base_url}/v1/train/workers")
        resp.raise_for_status()
        return resp.json()

    async def list_playground_history(self, *, lab: str | None = None, limit: int = 50) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if lab:
            params["lab"] = lab
        resp = await self._client.get(f"{self.registry_base_url}/v1/ops/history", params=params)
        resp.raise_for_status()
        return resp.json()

    async def list_ops_projects(self) -> dict[str, Any]:
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/mgmt/projects")
        resp.raise_for_status()
        return resp.json()

    async def create_ops_project(self, body: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post(f"{self.mgmt_base_url}/v1/mgmt/projects", json=body)
        resp.raise_for_status()
        return resp.json()

    async def issue_ops_key(self, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post(f"{self.mgmt_base_url}/v1/mgmt/projects/{project_id}/keys", json=body)
        resp.raise_for_status()
        return resp.json()

    async def revoke_ops_key(self, project_id: str, key_id: str) -> dict[str, Any]:
        resp = await self._client.post(
            f"{self.mgmt_base_url}/v1/mgmt/projects/{project_id}/keys/{key_id}/revoke"
        )
        resp.raise_for_status()
        return resp.json()

    async def ops_usage(self, project_id: str | None = None) -> dict[str, Any]:
        params = {"project_id": project_id} if project_id else None
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/mgmt/usage", params=params)
        resp.raise_for_status()
        return resp.json()

    async def ops_audit(self, project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if project_id:
            params["project_id"] = project_id
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/mgmt/audit", params=params)
        resp.raise_for_status()
        return resp.json()

    async def ops_gpu(self) -> dict[str, Any]:
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/mgmt/gpu")
        resp.raise_for_status()
        return resp.json()

    async def report_ops_gpu(self, body: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post(f"{self.mgmt_base_url}/v1/mgmt/gpu/report", json=body)
        resp.raise_for_status()
        return resp.json()

    async def list_ops_media(self, project_id: str, kind: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"project_id": project_id}
        if kind:
            params["kind"] = kind
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/mgmt/media", params=params)
        resp.raise_for_status()
        return resp.json()

    async def upload_ops_media(
        self,
        project_id: str,
        kind: str,
        filename: str,
        data: bytes,
        *,
        content_type: str = "image/jpeg",
        label: str = "",
    ) -> dict[str, Any]:
        resp = await self._client.post(
            f"{self.mgmt_base_url}/v1/mgmt/media",
            data={"projectId": project_id, "kind": kind, "label": label},
            files={"file": (filename, data, content_type)},
        )
        resp.raise_for_status()
        return resp.json()


    # --- BFF async jobs (/v1/core/jobs on mgmt_base_url) -----------------------------------

    async def create_core_job(
        self,
        job_type: str,
        payload: dict[str, Any] | None = None,
        *,
        webhook_url: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        resp = await self._client.post(
            f"{self.mgmt_base_url}/v1/core/jobs",
            json=_job_body(job_type, payload, webhook_url),
            headers=_idempotency(idempotency_key),
        )
        resp.raise_for_status()
        return resp.json()

    async def get_core_job(self, job_id: str) -> dict[str, Any]:
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/core/jobs/{job_id}")
        resp.raise_for_status()
        return resp.json()

    async def wait_core_job(self, job_id: str, *, timeout: float = 120.0, interval: float = 0.5) -> dict[str, Any]:
        import asyncio
        import time

        deadline = time.monotonic() + timeout
        while True:
            job = await self.get_core_job(job_id)
            if job.get("status") in _TERMINAL:
                return job
            if time.monotonic() >= deadline:
                raise TimeoutError(f"job {job_id} still {job.get('status')} after {timeout}s")
            await asyncio.sleep(interval)

    async def retry_core_job(self, job_id: str) -> dict[str, Any]:
        resp = await self._client.post(f"{self.mgmt_base_url}/v1/core/jobs/{job_id}/retry")
        resp.raise_for_status()
        return resp.json()

    async def list_dead_letter_jobs(self, project_id: str | None = None, *, limit: int = 50) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if project_id:
            params["project_id"] = project_id
        resp = await self._client.get(f"{self.mgmt_base_url}/v1/mgmt/jobs/dead-letter", params=params)
        resp.raise_for_status()
        return resp.json()


_TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


def _job_body(job_type: str, payload: dict[str, Any] | None, webhook_url: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {"type": job_type, "payload": payload or {}}
    if webhook_url:
        body["webhook_url"] = webhook_url
    return body


def _idempotency(key: str | None) -> dict[str, str]:
    return {"Idempotency-Key": key} if key else {}
