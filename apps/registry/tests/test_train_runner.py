"""Train runner unit tests (stub only — no GPU)."""

from __future__ import annotations

from pathlib import Path

from app.services.registry.train_runner import StubTrainRunner, get_runner


def test_get_runner_defaults_to_stub():
    assert isinstance(get_runner("stub"), StubTrainRunner)
    assert isinstance(get_runner(""), StubTrainRunner)


def test_stub_runner_metrics(tmp_path: Path):
    metrics = StubTrainRunner().run({"epochs": 3, "jobId": "x"}, work_dir=tmp_path)
    assert metrics["stub"] is True
    assert metrics["epochs"] == 3
