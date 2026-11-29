"""Reset mgmt settings and the executor test seam between tests."""

from __future__ import annotations

import pytest

from app.core.settings import get_settings
from app.jobs.executor import set_executor_override
from app.ops.artifacts import set_artifact_override
from app.services.guardrails import reset_eval_store
from app.services.rag import reset_rag_index
from app.services.stream import reset_stream_store


@pytest.fixture(autouse=True)
def _reset_mgmt_runtime():
    get_settings.cache_clear()
    set_executor_override(None)
    set_artifact_override(None)
    reset_rag_index()
    reset_stream_store()
    reset_eval_store()
    yield
    set_executor_override(None)
    set_artifact_override(None)
    reset_rag_index()
    reset_stream_store()
    reset_eval_store()
    get_settings.cache_clear()
