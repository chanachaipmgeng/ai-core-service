"""Training runners: stub (CI) and ultralytics (optional)."""

from __future__ import annotations

import logging
import shutil
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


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

    def __init__(self, *, device: str = "cpu") -> None:
        self.device = device or "cpu"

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
        device = str(job.get("device") or self.device or "cpu")

        model = YOLO(base)
        results = model.train(
            data=str(data_yaml),
            epochs=epochs,
            imgsz=imgsz,
            device=device,
            project=str(work_dir / "runs"),
            name=str(job.get("jobId") or "job"),
            exist_ok=True,
            verbose=False,
        )
        # Best weights path from trainer
        weights: Path | None = None
        if getattr(results, "save_dir", None):
            candidate = Path(str(results.save_dir)) / "weights" / "best.pt"
            if candidate.exists():
                weights = candidate
        metrics: dict[str, Any] = {
            "epochs": epochs,
            "imgsz": imgsz,
            "device": device,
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
            path = self._pull_s3_dataset(dataset_uri, work_dir)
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

    def _pull_s3_dataset(self, dataset_uri: str, work_dir: Path) -> Path:
        """Download s3://bucket/prefix (file or tree) using registry S3 credentials."""
        try:
            import boto3
            from botocore.client import Config
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("boto3 is required to pull s3:// datasets") from exc

        from app.core.settings import get_settings

        settings = get_settings()
        # s3://bucket/key...
        without = dataset_uri[5:]
        bucket, _, key = without.partition("/")
        if not bucket or not key:
            raise ValueError(f"invalid s3 dataset URI: {dataset_uri}")

        kwargs: dict[str, Any] = {
            "service_name": "s3",
            "aws_access_key_id": settings.registry_s3_access_key,
            "aws_secret_access_key": settings.registry_s3_secret_key,
            "region_name": settings.registry_s3_region,
            "config": Config(signature_version="s3v4"),
        }
        if settings.registry_s3_endpoint:
            kwargs["endpoint_url"] = settings.registry_s3_endpoint
        client = boto3.client(**kwargs)

        dest_root = work_dir / "dataset"
        dest_root.mkdir(parents=True, exist_ok=True)

        # Single object ending in .yaml/.yml → download that file
        if key.endswith((".yaml", ".yml")):
            dest = dest_root / Path(key).name
            client.download_file(bucket, key, str(dest))
            return dest

        # Prefix download (dataset directory)
        prefix = key if key.endswith("/") else f"{key}/"
        listed = client.list_objects_v2(Bucket=bucket, Prefix=prefix)
        contents = listed.get("Contents") or []
        if not contents:
            # Maybe a single object without trailing slash
            dest = dest_root / Path(key).name
            client.download_file(bucket, key, str(dest))
            return dest

        for obj in contents:
            obj_key = obj["Key"]
            if obj_key.endswith("/"):
                continue
            rel = obj_key[len(prefix) :] if obj_key.startswith(prefix) else Path(obj_key).name
            dest = dest_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            client.download_file(bucket, obj_key, str(dest))
            logger.info("Pulled s3://%s/%s → %s", bucket, obj_key, dest)
        return dest_root


def get_runner(backend: str, *, device: str = "cpu") -> TrainRunner:
    name = (backend or "stub").strip().lower()
    if name == "ultralytics":
        return UltralyticsTrainRunner(device=device)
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
