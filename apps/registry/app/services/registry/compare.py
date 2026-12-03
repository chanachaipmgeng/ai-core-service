"""Offline A/B: score a candidate and a baseline version on the same data, gate promote on it.

The evaluator follows ``TRAIN_BACKEND``:

- ``stub`` (CI): the score is the version's stored metric (``mAP50-95`` / ``mAP50``), or a stable
  hash of the version when none is stored. Results say ``synthetic: true``.
- ``ultralytics``: ``YOLO(artifact).val(data=datasetUri)`` on ``TRAIN_DEVICE``; the score is
  ``box.map`` (mAP50-95) or ``box.map50``.

``REGISTRY_PROMOTE_GATE=compare`` makes activating a non-current version need a passing
comparison against the current production version (``promote_block``). ADR-024.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas.registry import ModelComparison, ModelCompareRequest

MAX_ITEMS = 500
GATES = ("off", "compare")

# Keys a stored metrics dict may use for each metric (registry register, train, Ultralytics csv).
_METRIC_KEYS: dict[str, tuple[str, ...]] = {
    "mAP50-95": ("mAP50-95", "map", "mAP50-95(B)", "metrics/mAP50-95(B)"),
    "mAP50": ("mAP50", "map50", "mAP50(B)", "metrics/mAP50(B)"),
}
_BOX_ATTR = {"mAP50-95": "map", "mAP50": "map50"}


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def promote_gate(settings: Any) -> str:
    gate = (getattr(settings, "registry_promote_gate", "off") or "off").strip().lower()
    if gate not in GATES:
        raise ValueError(f"REGISTRY_PROMOTE_GATE must be one of {', '.join(GATES)}, got {gate!r}")
    return gate


# --- evaluators --------------------------------------------------------------


class StubEvaluator:
    name = "stub"
    synthetic = True

    def score(
        self,
        *,
        artifact: bytes | None,
        version: str,
        metrics: dict[str, Any] | None,
        model_key: str,
        dataset_uri: str | None,
        metric: str,
        imgsz: int,
        work_dir: Path,
    ) -> float:
        for key in _METRIC_KEYS[metric]:
            value = (metrics or {}).get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        digest = hashlib.sha256(f"{model_key}@{version}@{metric}".encode()).hexdigest()
        return round(0.3 + (int(digest[:8], 16) % 1000) / 1000 * 0.5, 4)


class UltralyticsEvaluator:
    name = "ultralytics"
    synthetic = False

    def __init__(self, *, device: str = "cpu") -> None:
        self.device = device or "cpu"

    def score(
        self,
        *,
        artifact: bytes | None,
        version: str,
        metrics: dict[str, Any] | None,
        model_key: str,
        dataset_uri: str | None,
        metric: str,
        imgsz: int,
        work_dir: Path,
    ) -> float:
        if not dataset_uri:
            raise ValueError("datasetUri is required to compare with the ultralytics evaluator")
        if not artifact:
            raise ValueError(f"{model_key}@{version} has no artifact bytes in the registry")
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("ultralytics is not installed") from exc
        from app.services.registry.train_runner import UltralyticsTrainRunner

        work_dir.mkdir(parents=True, exist_ok=True)
        data_yaml = UltralyticsTrainRunner(device=self.device)._resolve_dataset(dataset_uri, work_dir)
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in version)
        weights = work_dir / f"{safe}.pt"
        weights.write_bytes(artifact)
        result = YOLO(str(weights)).val(
            data=str(data_yaml),
            imgsz=int(imgsz),
            device=self.device,
            plots=False,
            verbose=False,
            project=str(work_dir / "val"),
            name=safe,
            exist_ok=True,
        )
        return float(getattr(result.box, _BOX_ATTR[metric]))


def get_evaluator(backend: str, *, device: str = "cpu") -> StubEvaluator | UltralyticsEvaluator:
    if (backend or "stub").strip().lower() == "ultralytics":
        return UltralyticsEvaluator(device=device)
    return StubEvaluator()


# --- store -------------------------------------------------------------------


class CompareStore:
    def __init__(self, *, path: Path | None, backend: str, device: str, work_dir: Path) -> None:
        self._lock = threading.Lock()
        self._path = path
        self._backend = (backend or "stub").strip().lower()
        self._device = device or "cpu"
        self._work_dir = work_dir
        self._items: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        self._items = {k: v for k, v in raw.items() if isinstance(v, dict)}
        # A comparison that was running when the process stopped will not finish. Rerun it.
        changed = False
        for row in self._items.values():
            if row.get("status") in ("queued", "running"):
                row["status"] = "failed"
                row["error"] = "interrupted: registry stopped during the comparison; run it again"
                row["updatedAt"] = _utcnow()
                changed = True
        if changed:
            self._flush()

    def _flush(self) -> None:
        if self._path is None:
            return
        with self._lock:
            payload = dict(self._items)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    def create(self, model_key: str, baseline: str, body: ModelCompareRequest) -> ModelComparison:
        evaluator = get_evaluator(self._backend, device=self._device)
        now = _utcnow()
        row: dict[str, Any] = {
            "compareId": uuid.uuid4().hex[:16],
            "modelKey": model_key,
            "candidateVersion": body.candidate,
            "baselineVersion": baseline,
            "metric": body.metric,
            "tolerance": body.tolerance,
            "datasetUri": body.datasetUri,
            "imgsz": body.imgsz,
            "status": "queued",
            "engine": evaluator.name,
            "synthetic": evaluator.synthetic,
            "createdAt": now,
            "updatedAt": now,
            "_seq": self._next_seq(),
        }
        with self._lock:
            self._items[row["compareId"]] = row
            self._trim()
        self._flush()
        task = asyncio.create_task(self._run(row["compareId"]))
        with self._lock:
            self._tasks[row["compareId"]] = task
        return _public(row)

    def _next_seq(self) -> int:
        with self._lock:
            return 1 + max((int(r.get("_seq") or 0) for r in self._items.values()), default=0)

    def _trim(self) -> None:
        if len(self._items) <= MAX_ITEMS:
            return
        oldest = sorted(self._items.values(), key=lambda r: int(r.get("_seq") or 0))
        for row in oldest[: len(self._items) - MAX_ITEMS]:
            self._items.pop(row["compareId"], None)

    def get(self, model_key: str, compare_id: str) -> ModelComparison | None:
        with self._lock:
            row = self._items.get(compare_id)
            if row is None or row.get("modelKey") != model_key:
                return None
            return _public(row)

    def list(self, model_key: str) -> list[ModelComparison]:
        with self._lock:
            rows = [r for r in self._items.values() if r.get("modelKey") == model_key]
        rows.sort(key=lambda r: int(r.get("_seq") or 0), reverse=True)
        return [_public(r) for r in rows]

    def latest(self, model_key: str, candidate: str, baseline: str) -> ModelComparison | None:
        """Newest finished comparison of ``candidate`` against ``baseline``."""
        with self._lock:
            rows = [
                r
                for r in self._items.values()
                if r.get("modelKey") == model_key
                and r.get("candidateVersion") == candidate
                and r.get("baselineVersion") == baseline
                and r.get("status") == "completed"
            ]
        if not rows:
            return None
        return _public(max(rows, key=lambda r: int(r.get("_seq") or 0)))

    async def _run(self, compare_id: str) -> None:
        with self._lock:
            row = self._items.get(compare_id)
            if row is None:
                return
            row["status"] = "running"
            row["updatedAt"] = _utcnow()
            job = dict(row)
        self._flush()
        try:
            cand, base = await asyncio.to_thread(self._score_both, job)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                row = self._items.get(compare_id)
                if row is not None:
                    row["status"] = "failed"
                    row["error"] = str(exc)
                    row["updatedAt"] = _utcnow()
            self._flush()
            return
        with self._lock:
            row = self._items.get(compare_id)
            if row is None:
                return
            row["candidateScore"] = round(cand, 6)
            row["baselineScore"] = round(base, 6)
            row["delta"] = round(cand - base, 6)
            row["passed"] = cand >= base - float(row.get("tolerance") or 0.0) - 1e-9
            row["status"] = "completed"
            row["updatedAt"] = _utcnow()
        self._flush()

    def _score_both(self, job: dict[str, Any]) -> tuple[float, float]:
        from app.services.registry.store import get_store

        store = get_store()
        detail = store.get_model(job["modelKey"])
        if detail is None:
            raise ValueError(f"Unknown modelKey: {job['modelKey']}")
        by_version = {v.version: v for v in detail.versions}
        evaluator = get_evaluator(self._backend, device=self._device)
        work = self._work_dir / "compare" / job["compareId"]
        scores: list[float] = []
        for version in (job["candidateVersion"], job["baselineVersion"]):
            entry = by_version.get(version)
            if entry is None:
                raise ValueError(f"Unknown version: {job['modelKey']}@{version}")
            artifact = None if evaluator.synthetic else store.get_artifact(job["modelKey"], version)
            scores.append(
                evaluator.score(
                    artifact=artifact,
                    version=version,
                    metrics=entry.metrics,
                    model_key=job["modelKey"],
                    dataset_uri=job.get("datasetUri"),
                    metric=job["metric"],
                    imgsz=int(job.get("imgsz") or 640),
                    work_dir=work,
                )
            )
        return scores[0], scores[1]

    def reset(self) -> None:
        with self._lock:
            tasks = list(self._tasks.values())
            self._items.clear()
            self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()


def _public(row: dict[str, Any]) -> ModelComparison:
    return ModelComparison(**{k: v for k, v in row.items() if not k.startswith("_")})


_store: CompareStore | None = None


def get_compare_store() -> CompareStore:
    global _store
    if _store is None:
        from app.core.settings import get_settings

        settings = get_settings()
        backend = (settings.registry_backend or "mock").strip().lower()
        train = (settings.train_backend or "stub").strip().lower()
        path: Path | None = None
        if (backend in ("fs", "s3") or train != "stub") and settings.registry_data_dir:
            path = Path(settings.registry_data_dir) / "compare.json"
        _store = CompareStore(
            path=path,
            backend=train,
            device=settings.train_device,
            work_dir=Path(settings.train_work_dir),
        )
    return _store


def reset_compare_store() -> None:
    global _store
    if _store is not None:
        _store.reset()
    _store = None


def promote_block(model_key: str, version: str) -> str | None:
    """Why activating ``version`` is refused under REGISTRY_PROMOTE_GATE=compare, or None."""
    from app.core.settings import get_settings
    from app.services.registry.store import get_store

    if promote_gate(get_settings()) != "compare":
        return None
    detail = get_store().get_model(model_key)
    if detail is None:
        return None
    current = (detail.currentVersion or "").strip()
    if not current or current == version:
        return None
    row = get_compare_store().latest(model_key, version, current)
    if row is None:
        return (
            f"REGISTRY_PROMOTE_GATE=compare: no finished comparison of {model_key}@{version} against "
            f"production {current}. POST /v1/models/{model_key}/compare with candidate={version} first."
        )
    if not row.passed:
        return (
            f"REGISTRY_PROMOTE_GATE=compare: comparison {row.compareId} failed: {row.metric} "
            f"{row.candidateScore} vs production {current} {row.baselineScore} "
            f"(tolerance {row.tolerance})."
        )
    return None
