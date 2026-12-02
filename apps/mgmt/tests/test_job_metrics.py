"""Job, queue, and GPU series on /metrics, and the Redis worker's own metrics port."""

from __future__ import annotations

import socket
import time
import urllib.error
import urllib.request

from fastapi.testclient import TestClient

from ai_core_common.observability import Sample, metrics_for, render_samples, serve_metrics
from app.core.settings import get_settings
from app.jobs.executor import set_executor_override
from app.jobs.models import Execution, Job
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}


class Down:
    async def run(self, job: Job) -> Execution:
        raise RuntimeError("upstream unreachable")

    async def refresh(self, job: Job) -> Execution | None:
        return None


def _value(text: str, series: str) -> float:
    for line in text.splitlines():
        if line.startswith(series + " "):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


def _client(monkeypatch):
    for key, value in {
        "CORE_API_KEYS": "test-mgmt-key",
        "OPS_STORE_BACKEND": "memory",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "PROJECT_API_KEYS": "",
        "JOB_MAX_ATTEMPTS": "2",
        "JOB_RETRY_BASE_SECONDS": "0.02",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    return TestClient(app)


def test_queue_gauges_and_job_counters(monkeypatch):
    finished = 'ai_core_jobs_finished_total{dead_letter="true",service="mgmt",status="failed",type="video"}'
    retries = 'ai_core_job_retries_total{service="mgmt",type="video"}'
    set_executor_override(Down())
    try:
        with _client(monkeypatch) as client:
            before = client.get("/metrics").text
            job = client.post("/v1/core/jobs", headers=SERVICE, json={"type": "video"}).json()
            deadline = time.monotonic() + 5
            while client.get(f"/v1/core/jobs/{job['job_id']}", headers=SERVICE).json()["status"] != "failed":
                assert time.monotonic() < deadline
                time.sleep(0.02)
            after = client.get("/metrics").text
    finally:
        set_executor_override(None)
        get_settings.cache_clear()
    assert _value(after, finished) == _value(before, finished) + 1
    assert _value(after, retries) == _value(before, retries) + 1
    assert _value(after, 'ai_core_jobs{service="mgmt",state="dead_letter"}') == 1
    assert _value(after, 'ai_core_jobs{service="mgmt",state="running"}') == 0
    assert _value(after, 'ai_core_jobs_stats_up{service="mgmt"}') == 1
    assert after.count("# TYPE ai_core_jobs gauge") == 1


def test_gpu_gauges_come_only_from_reports(monkeypatch):
    with _client(monkeypatch) as client:
        assert "ai_core_gpu_" not in client.get("/metrics").text
        reported = client.post(
            "/v1/mgmt/gpu/report",
            headers=SERVICE,
            json={
                "workerId": "gpu-a",
                "gpu": {"name": "L4", "utilization": 55, "memoryUsedMb": 1024, "memoryTotalMb": 8192},
            },
        )
        assert reported.status_code in (200, 201), reported.text
        text = client.get("/metrics").text
    get_settings.cache_clear()
    labels = '{gpu="L4",service="mgmt",worker="gpu-a"}'
    assert _value(text, f"ai_core_gpu_utilization_ratio{labels}") == 0.55
    assert _value(text, f"ai_core_gpu_memory_used_bytes{labels}") == 1024 * 1024 * 1024
    assert _value(text, f"ai_core_gpu_memory_total_bytes{labels}") == 8192 * 1024 * 1024


def test_render_samples_groups_headers_and_escapes():
    text = render_samples(
        [
            Sample("x_total", "counter", "X.", {"k": 'a"b'}, 2),
            Sample("x_total", "counter", "X.", {"k": "c"}, 1.5),
        ]
    )
    assert text.count("# TYPE x_total counter") == 1
    assert 'x_total{k="a\\"b"} 2' in text
    assert 'x_total{k="c"} 1.500000' in text


def test_worker_metrics_server():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    metrics_for("worker").inc("ai_core_job_retries_total", "Retries.", {"type": "ocr"})
    server = serve_metrics("worker", port, host="127.0.0.1")
    try:
        body = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=3).read().decode()
        assert 'ai_core_job_retries_total{service="worker",type="ocr"}' in body
        assert "ai_core_process_start_time_seconds" in body
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/other", timeout=3)
            raise AssertionError("expected 404")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
    finally:
        server.shutdown()
