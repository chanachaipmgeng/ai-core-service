"""Train runner unit tests (stub only — no GPU)."""

from __future__ import annotations

from pathlib import Path

from app.services.registry.train_runner import (
    StubTrainRunner,
    UltralyticsTrainRunner,
    _resolve_base_weights,
    get_runner,
)


def test_resolve_base_weights_prefers_existing_file(tmp_path: Path):
    weight = tmp_path / "custom.pt"
    weight.write_bytes(b"pt")
    assert _resolve_base_weights(str(weight)) == str(weight)


def test_resolve_base_weights_uses_models_dir(tmp_path: Path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    weight = models / "yolov8n.pt"
    weight.write_bytes(b"pt")

    def fake_path(value):
        text = str(value)
        if text == "/models" or text.startswith("/models/") or text.startswith("/models\\"):
            return Path(str(models) + text[len("/models") :])
        return Path(value)

    monkeypatch.setattr("app.services.registry.train_runner.Path", fake_path)
    assert _resolve_base_weights("yolov8n.pt") == str(weight)


def test_get_runner_defaults_to_stub():
    assert isinstance(get_runner("stub"), StubTrainRunner)
    assert isinstance(get_runner(""), StubTrainRunner)


def test_get_runner_ultralytics_returns_typed():
    runner = get_runner("ultralytics", device="0")
    assert isinstance(runner, UltralyticsTrainRunner)
    assert runner.device == "0"


def test_stub_runner_metrics(tmp_path: Path):
    metrics = StubTrainRunner().run({"epochs": 3, "jobId": "x"}, work_dir=tmp_path)
    assert metrics["stub"] is True
    assert metrics["epochs"] == 3
    assert len(metrics["history"]) == 3
    assert metrics["history"][2]["loss"] < metrics["history"][0]["loss"]


def test_history_from_results_csv(tmp_path: Path):
    from app.services.registry.train_runner import history_from_results_csv

    empty, logs = history_from_results_csv(tmp_path)
    assert empty == []
    assert logs == []
    path = tmp_path / "results.csv"
    path.write_text(
        "epoch,train/box_loss,metrics/precision(B)\n1,1.2,0.4\n2,0.5,0.7\n",
        encoding="utf-8",
    )
    history, logs = history_from_results_csv(tmp_path)
    assert [row["epoch"] for row in history] == [1, 2]
    assert history[1]["loss"] == 0.5
    assert history[1]["accuracy"] == 0.7
    assert logs


def test_ultralytics_resolve_file_dataset(tmp_path: Path):
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("train: images\nval: images\nnames: [a]\n", encoding="utf-8")
    runner = UltralyticsTrainRunner(device="cpu")
    resolved = runner._resolve_dataset(f"file://{data_yaml}", tmp_path / "work")
    assert resolved == data_yaml


def test_ultralytics_pull_s3_yaml(tmp_path: Path, monkeypatch):
    class _FakeS3:
        def download_file(self, bucket, key, filename):  # noqa: ANN001
            Path(filename).write_text("train: x\nval: x\nnames: [a]\n", encoding="utf-8")

        def list_objects_v2(self, Bucket, Prefix):  # noqa: N803
            return {"Contents": []}

    class _FakeBoto3:
        @staticmethod
        def client(**kwargs):  # noqa: ANN003
            return _FakeS3()

    monkeypatch.setenv("REGISTRY_S3_ACCESS_KEY", "x")
    monkeypatch.setenv("REGISTRY_S3_SECRET_KEY", "y")
    monkeypatch.setenv("REGISTRY_S3_ENDPOINT", "http://127.0.0.1:9000")
    from app.core.settings import get_settings

    get_settings.cache_clear()

    import sys
    import types

    botocore = types.ModuleType("botocore")
    botocore_client = types.ModuleType("botocore.client")

    class Config:  # noqa: D401
        def __init__(self, **kwargs):  # noqa: ANN003
            self.kwargs = kwargs

    botocore_client.Config = Config
    monkeypatch.setitem(sys.modules, "boto3", _FakeBoto3())
    monkeypatch.setitem(sys.modules, "botocore", botocore)
    monkeypatch.setitem(sys.modules, "botocore.client", botocore_client)

    runner = UltralyticsTrainRunner(device="cpu")
    resolved = runner._resolve_dataset("s3://ai-core-registry/sets/data.yaml", tmp_path / "work")
    assert resolved.exists()
    assert resolved.name == "data.yaml"
    get_settings.cache_clear()
