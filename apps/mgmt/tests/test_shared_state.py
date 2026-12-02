"""Stream registrations and guardrail evals live in the ops store (fs or postgres).

A second BFF replica (here: a restarted app on the same store) and the Redis worker
(here: executor code with no lifespan, which builds its own store from settings) must
see what the first replica wrote.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app
from app.services.guardrails import reset_eval_store
from app.services.stream import reset_stream_store

SERVICE = {"X-API-Key": "test-mgmt-key"}
APP_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_URL = "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core"


@pytest.fixture(params=["fs", "postgres"])
def backend_env(request, tmp_path: Path) -> Iterator[dict[str, str]]:
    if request.param == "fs":
        yield {"OPS_STORE_BACKEND": "fs", "OPS_STORE_DIR": str(tmp_path / "ops")}
        return
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or _DEFAULT_URL).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3, autocommit=True)
    except Exception as exc:
        pytest.skip(f"Postgres is not reachable ({type(exc).__name__})")
    schema = "state_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    joiner = "&" if "?" in base else "?"
    try:
        yield {"OPS_STORE_BACKEND": "postgres", "OPS_DATABASE_URL": f"{base}{joiner}options=-csearch_path%3D{schema}"}
    finally:
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()


def _env(monkeypatch: pytest.MonkeyPatch, extra: dict[str, str]) -> None:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_TRAIN_EXECUTOR": "stub",
        "PROJECT_API_KEYS": "",
        **extra,
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()


@contextmanager
def replica(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> Iterator[TestClient]:
    """A fresh BFF process: whatever a previous replica kept in module memory is gone."""
    reset_stream_store()
    reset_eval_store()
    _env(monkeypatch, env)
    with TestClient(app) as client:
        yield client


def _fake_registry():
    async def request(method, url, content=None, headers=None):
        response = MagicMock()
        response.status_code = 200
        response.content = b'{"activated":true}'
        response.headers = {"content-type": "application/json"}
        return response

    fake = MagicMock()
    fake.request = request
    return fake


def test_second_replica_sees_streams_and_keeps_the_promote_gate(monkeypatch, backend_env):
    with replica(monkeypatch, backend_env) as first:
        created = first.post(
            "/v1/core/stream/sources",
            headers=SERVICE,
            json={"name": "dock cam", "kind": "rtsp", "url": "rtsp://cam.example/1"},
        )
        assert created.status_code in (200, 201), created.text
        source_id = created.json()["source_id"]
        failed = first.post(
            "/v1/core/guardrails/eval",
            headers=SERVICE,
            json={
                "model_key": "yolo-dock",
                "version": "3",
                "cases": [{"name": "should fail", "text": "count boxes", "expect": "block"}],
            },
        )
        assert failed.status_code == 200, failed.text
        assert failed.json()["passed"] is False

    with patch("app.api.v1.proxy.get_http_client", return_value=_fake_registry()):
        with replica(monkeypatch, backend_env) as second:
            listed = second.get("/v1/core/stream/sources", headers=SERVICE)
            assert [row["source_id"] for row in listed.json()["sources"]] == [source_id]
            assert second.get(f"/v1/core/stream/sources/{source_id}", headers=SERVICE).status_code == 200
            stored = second.get(
                "/v1/core/guardrails/eval", headers=SERVICE, params={"model_key": "yolo-dock", "version": "3"}
            )
            assert stored.status_code == 200 and stored.json()["passed"] is False
            blocked = second.post("/v1/core/registry/v1/models/yolo-dock/versions/3/activate", headers=SERVICE)
            assert blocked.status_code == 409, blocked.text
            other = second.post("/v1/core/registry/v1/models/yolo-dock/versions/4/activate", headers=SERVICE)
            assert other.status_code == 200, other.text


def test_worker_without_lifespan_reads_the_source(monkeypatch, backend_env):
    with replica(monkeypatch, backend_env) as bff:
        created = bff.post(
            "/v1/core/stream/sources",
            headers=SERVICE,
            json={"name": "mic", "kind": "audio", "url": "https://audio.example/live"},
        )
        project_id = created.json()["project_id"]
        source_id = created.json()["source_id"]

    # The Redis worker is another OS process: same settings, no lifespan, nothing shared in memory.
    script = (
        "import json, sys\n"
        "from app.jobs.models import Job, utcnow\n"
        "from app.services.stream import execute_stream_job\n"
        "pid, sid = sys.argv[1], sys.argv[2]\n"
        "def run(project):\n"
        "    job = Job(job_id='j', project_id=project, type='stream', status='running',\n"
        "              payload={'source_id': sid}, webhook_url=None, result=None, error=None,\n"
        "              created_at=utcnow(), updated_at=utcnow())\n"
        "    out = execute_stream_job(job)\n"
        "    return {'status': out.status, 'source': (out.result or {}).get('source')}\n"
        "print(json.dumps([run(pid), run('someone-else')]))\n"
    )
    child_env = {**os.environ, **backend_env, "CORE_API_KEYS": "test-mgmt-key", "PYTHONPATH": str(APP_DIR)}
    done = subprocess.run(
        [sys.executable, "-c", script, project_id, source_id],
        env=child_env,
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    own, other = json.loads(done.stdout.strip().splitlines()[-1])
    assert own["status"] == "succeeded"
    assert own["source"]["source_id"] == source_id
    assert other["status"] == "failed"
