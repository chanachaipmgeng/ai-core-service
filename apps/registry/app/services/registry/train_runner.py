"""Training runners: stub (CI) and ultralytics (optional)."""

from __future__ import annotations

import shutil
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class TrainRunner(ABC):
    @abstractmethod
    def run(self, job: dict[str, Any], *, work_dir: Path) -> dict[str, Any]:
        """Execute training; return metrics. May raise on failure.

        Optional side effect keys in return: ``weightsPath`` (str).
        """


class StubTrainRunner(TrainRunner):
    def run(self, job: dict[str, Any], *, work_dir: Path) -> dict[str, Any]:
        return {
            "mAP50": 0.55,
            "epochs": job.get("epochs") or 1,
            "stub": True,
        }


class UltralyticsTrainRunner(TrainRunner):
    """Run YOLO train via Ultralytics when installed."""

    def run(self, job: dict[str, Any], *, work_dir: Path) -> dict[str, Any]:
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("ultralytics is not installed") from exc

        work_dir.mkdir(parents=True, exist_ok=True)
        dataset = job.get("datasetUri") or ""
        data_yaml = self._resolve_dataset(dataset, work_dir)
        epochs = int(job.get("epochs") or 1)
        imgsz = int(job.get("imgsz") or 640)
        base = job.get("baseVersion") or "yolov8n.pt"

        model = YOLO(base)
        results = model.train(
            data=str(data_yaml),
            epochs=epochs,
            imgsz=imgsz,
            project=str(work_dir / "runs"),
            name=str(job.get("jobId") or "job"),
            exist_ok=True,
            verbose=False,
        )
        # Best weights path from trainer
        weights: Path | None = None
        save_dir = getattr(getattr(results, "save_dir", None), "__str__", lambda: None)()
        if save_dir:
            candidate = Path(str(results.save_dir)) / "weights" / "best.pt"
            if candidate.exists():
                weights = candidate
        metrics: dict[str, Any] = {
            "epochs": epochs,
            "imgsz": imgsz,
            "stub": False,
            "backend": "ultralytics",
        }
        if weights is not None:
            metrics["weightsPath"] = str(weights)
        return metrics

    def _resolve_dataset(self, dataset_uri: str, work_dir: Path) -> Path:
        if not dataset_uri:
            raise ValueError("datasetUri is required for ultralytics training")
        if dataset_uri.startswith("file://"):
            path = Path(dataset_uri[7:])
        elif dataset_uri.startswith("s3://"):
            raise ValueError("s3:// dataset pull not implemented in this runner; use file://")
        else:
            path = Path(dataset_uri)
        if not path.exists():
            raise FileNotFoundError(f"dataset not found: {path}")
        if path.is_file() and path.suffix in {".yaml", ".yml"}:
            return path
        # If a directory, look for data.yaml
        if path.is_dir():
            for name in ("data.yaml", "dataset.yaml"):
                cand = path / name
                if cand.exists():
                    return cand
        raise ValueError(f"Cannot resolve YOLO data yaml from {dataset_uri}")


def get_runner(backend: str) -> TrainRunner:
    name = (backend or "stub").strip().lower()
    if name == "ultralytics":
        return UltralyticsTrainRunner()
    return StubTrainRunner()


def copy_weights_aside(weights_path: str, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    src = Path(weights_path)
    dest = dest_dir / src.name
    shutil.copy2(src, dest)
    return dest


def make_temp_work(parent: Path) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="train-", dir=str(parent)))
