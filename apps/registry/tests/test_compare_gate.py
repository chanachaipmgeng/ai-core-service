"""Offline A/B: compare a candidate with production, and gate promote on the result."""

from __future__ import annotations

import sys
import time
import types
from pathlib import Path
from typing import Any

import pytest

KEY = "det"


def _register(client, headers, version: str, *, score: float | None = None, activate: bool = False, key: str = KEY):
    body: dict[str, Any] = {"modelKey": key, "version": version, "activate": activate}
    if score is not None:
        body["metrics"] = {"mAP50-95": score, "mAP50": score + 0.1}
    return client.post("/v1/models/register", headers=headers, json=body)


def _setup(client, headers, *, prod: float = 0.5, cand: float = 0.6) -> None:
    assert _register(client, headers, "v1", score=prod, activate=True).status_code == 201
    assert _register(client, headers, "v2", score=cand).status_code == 201


def _compare(client, headers, body: dict[str, Any], key: str = KEY) -> dict[str, Any]:
    started = client.post(f"/v1/models/{key}/compare", headers=headers, json=body)
    assert started.status_code == 202, started.text
    compare_id = started.json()["compareId"]
    for _ in range(200):
        got = client.get(f"/v1/models/{key}/compare/{compare_id}", headers=headers)
        assert got.status_code == 200
        if got.json()["status"] in ("completed", "failed"):
            return got.json()
        time.sleep(0.01)
    raise AssertionError("comparison did not finish")


def _gate_on(monkeypatch) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("REGISTRY_PROMOTE_GATE", "compare")
    get_settings.cache_clear()


# --- compare ---------------------------------------------------------------


def test_compare_better_candidate_passes(client, auth_headers):
    _setup(client, auth_headers)
    result = _compare(client, auth_headers, {"candidate": "v2"})
    assert result["status"] == "completed"
    assert result["baselineVersion"] == "v1"
    assert result["candidateVersion"] == "v2"
    assert result["metric"] == "mAP50-95"
    assert result["candidateScore"] == pytest.approx(0.6)
    assert result["baselineScore"] == pytest.approx(0.5)
    assert result["delta"] == pytest.approx(0.1)
    assert result["passed"] is True
    assert result["engine"] == "stub"
    assert result["synthetic"] is True


def test_compare_worse_candidate_fails_unless_within_tolerance(client, auth_headers):
    _setup(client, auth_headers, prod=0.5, cand=0.45)
    strict = _compare(client, auth_headers, {"candidate": "v2"})
    assert strict["passed"] is False
    loose = _compare(client, auth_headers, {"candidate": "v2", "tolerance": 0.1})
    assert loose["passed"] is True


def test_compare_on_map50(client, auth_headers):
    _setup(client, auth_headers, prod=0.5, cand=0.6)
    result = _compare(client, auth_headers, {"candidate": "v2", "metric": "mAP50"})
    assert result["candidateScore"] == pytest.approx(0.7)
    assert result["baselineScore"] == pytest.approx(0.6)


def test_compare_without_stored_metric_uses_stable_synthetic_score(client, auth_headers):
    assert _register(client, auth_headers, "v1", activate=True).status_code == 201
    assert _register(client, auth_headers, "v2").status_code == 201
    first = _compare(client, auth_headers, {"candidate": "v2"})
    second = _compare(client, auth_headers, {"candidate": "v2"})
    assert 0.0 <= first["candidateScore"] <= 1.0
    assert first["candidateScore"] == second["candidateScore"]
    assert first["synthetic"] is True


def test_compare_errors(client, auth_headers):
    _setup(client, auth_headers)
    assert client.post("/v1/models/nope/compare", headers=auth_headers, json={"candidate": "v2"}).status_code == 404
    assert client.post(f"/v1/models/{KEY}/compare", headers=auth_headers, json={"candidate": "v9"}).status_code == 404
    same = client.post(f"/v1/models/{KEY}/compare", headers=auth_headers, json={"candidate": "v1"})
    assert same.status_code == 400
    bad_metric = client.post(
        f"/v1/models/{KEY}/compare", headers=auth_headers, json={"candidate": "v2", "metric": "f1"}
    )
    assert bad_metric.status_code == 422
    missing = client.get(f"/v1/models/{KEY}/compare/unknown", headers=auth_headers)
    assert missing.status_code == 404


def test_compare_list_newest_first(client, auth_headers):
    _setup(client, auth_headers)
    a = _compare(client, auth_headers, {"candidate": "v2"})
    b = _compare(client, auth_headers, {"candidate": "v2", "tolerance": 0.05})
    listed = client.get(f"/v1/models/{KEY}/compare", headers=auth_headers)
    assert listed.status_code == 200
    ids = [row["compareId"] for row in listed.json()["items"]]
    assert ids[:2] == [b["compareId"], a["compareId"]]


# --- gate ------------------------------------------------------------------


def test_gate_off_by_default(client, auth_headers):
    _setup(client, auth_headers)
    r = client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)
    assert r.status_code == 200


def test_gate_blocks_activate_without_comparison(client, auth_headers, monkeypatch):
    _setup(client, auth_headers)
    _gate_on(monkeypatch)
    r = client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)
    assert r.status_code == 409
    err = r.json()["detail"]["error"]
    assert err["code"] == "promote_gated"
    assert "compare" in err["message"]


def test_gate_blocks_failed_comparison(client, auth_headers, monkeypatch):
    _setup(client, auth_headers, prod=0.5, cand=0.4)
    _gate_on(monkeypatch)
    _compare(client, auth_headers, {"candidate": "v2"})
    r = client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)
    assert r.status_code == 409
    assert "failed" in r.json()["detail"]["error"]["message"]


def test_gate_allows_passing_comparison(client, auth_headers, monkeypatch):
    _setup(client, auth_headers)
    _gate_on(monkeypatch)
    _compare(client, auth_headers, {"candidate": "v2"})
    r = client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["isCurrent"] is True


def test_gate_uses_latest_comparison(client, auth_headers, monkeypatch):
    _setup(client, auth_headers, prod=0.5, cand=0.45)
    _gate_on(monkeypatch)
    _compare(client, auth_headers, {"candidate": "v2", "tolerance": 0.1})
    _compare(client, auth_headers, {"candidate": "v2"})
    r = client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)
    assert r.status_code == 409


def test_gate_refuses_comparison_against_old_production(client, auth_headers, monkeypatch):
    _setup(client, auth_headers)
    assert _register(client, auth_headers, "v3", score=0.9).status_code == 201
    _compare(client, auth_headers, {"candidate": "v3"})
    client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)  # gate still off
    _gate_on(monkeypatch)
    r = client.post(f"/v1/models/{KEY}/versions/v3/activate", headers=auth_headers)
    assert r.status_code == 409
    assert "v2" in r.json()["detail"]["error"]["message"]


def test_gate_covers_deploy_and_register(client, auth_headers, monkeypatch):
    _setup(client, auth_headers)
    _gate_on(monkeypatch)
    deploy = client.post(f"/v1/models/{KEY}/deploy", headers=auth_headers, json={"version": "v2", "activate": True})
    assert deploy.status_code == 409
    registered = _register(client, auth_headers, "v4", score=0.9, activate=True)
    assert registered.status_code == 409
    first_of_new_key = _register(client, auth_headers, "v1", score=0.5, activate=True, key="fresh")
    assert first_of_new_key.status_code == 201


def test_gate_leaves_rollback_and_current_alone(client, auth_headers, monkeypatch):
    _setup(client, auth_headers)
    _compare(client, auth_headers, {"candidate": "v2"})
    assert client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers).status_code == 200
    _gate_on(monkeypatch)
    again = client.post(f"/v1/models/{KEY}/versions/v2/activate", headers=auth_headers)
    assert again.status_code == 200
    plain_deploy = client.post(f"/v1/models/{KEY}/deploy", headers=auth_headers, json={})
    assert plain_deploy.status_code == 200
    rollback = client.post(f"/v1/models/{KEY}/rollback", headers=auth_headers, json={})
    assert rollback.status_code == 200, rollback.text
    assert rollback.json()["version"] == "v1"


def test_unknown_gate_value_refuses_to_start(monkeypatch):
    from app.core.settings import get_settings
    from app.services.registry.compare import promote_gate

    monkeypatch.setenv("REGISTRY_PROMOTE_GATE", "maybe")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError):
            promote_gate(get_settings())
    finally:
        get_settings.cache_clear()


# --- train auto-activate under the gate ------------------------------------


def test_train_auto_activate_is_skipped_under_gate(client, auth_headers, monkeypatch, tmp_path):
    from app.services.registry.store import get_store
    from app.services.registry.train import TrainJobStore

    _setup(client, auth_headers)
    _gate_on(monkeypatch)
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"weights")
    store = TrainJobStore(work_dir=str(tmp_path / "w"), auto_activate=True)
    metrics: dict[str, Any] = {"weightsPath": str(weights)}
    store._register_weights({"jobId": "abcdef123456", "modelKey": KEY}, metrics)
    detail = get_store().get_model(KEY)
    assert detail is not None
    assert detail.currentVersion == "v1"
    assert any(v.version == "train-abcdef12" for v in detail.versions)
    assert "promote_gated" in str(metrics.get("autoActivateSkipped"))


# --- ultralytics evaluator -------------------------------------------------


def test_ultralytics_evaluator_runs_val_on_the_artifact(tmp_path, monkeypatch):
    from app.services.registry.compare import UltralyticsEvaluator

    seen: list[tuple[str, bytes, dict[str, Any]]] = []

    class _FakeYOLO:
        def __init__(self, weights: str) -> None:
            self.weights = weights

        def val(self, **kwargs: Any):
            seen.append((self.weights, Path(self.weights).read_bytes(), kwargs))
            return types.SimpleNamespace(box=types.SimpleNamespace(map=0.42, map50=0.61))

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=_FakeYOLO))
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("train: images\nval: images\nnames: [a]\n", encoding="utf-8")
    evaluator = UltralyticsEvaluator(device="0")
    score = evaluator.score(
        artifact=b"pt-bytes",
        version="v2",
        metrics=None,
        model_key=KEY,
        dataset_uri=str(data_yaml),
        metric="mAP50-95",
        imgsz=320,
        work_dir=tmp_path / "work",
    )
    assert score == pytest.approx(0.42)
    weights_path, data, kwargs = seen[0]
    assert data == b"pt-bytes"
    assert kwargs["data"] == str(data_yaml)
    assert kwargs["imgsz"] == 320
    assert kwargs["device"] == "0"
    assert evaluator.score(
        artifact=b"pt",
        version="v1",
        metrics=None,
        model_key=KEY,
        dataset_uri=str(data_yaml),
        metric="mAP50",
        imgsz=640,
        work_dir=tmp_path / "work",
    ) == pytest.approx(0.61)


def test_ultralytics_evaluator_needs_dataset_and_artifact(tmp_path):
    from app.services.registry.compare import UltralyticsEvaluator

    evaluator = UltralyticsEvaluator(device="0")
    with pytest.raises(ValueError):
        evaluator.score(
            artifact=b"x", version="v", metrics=None, model_key=KEY, dataset_uri=None,
            metric="mAP50-95", imgsz=640, work_dir=tmp_path,
        )
    with pytest.raises(ValueError):
        evaluator.score(
            artifact=None, version="v", metrics=None, model_key=KEY, dataset_uri="x.yaml",
            metric="mAP50-95", imgsz=640, work_dir=tmp_path,
        )
