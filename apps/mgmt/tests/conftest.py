"""Reset mgmt settings and the executor test seam between tests."""

from __future__ import annotations

import pytest

from app.core.settings import get_settings
from app.jobs.executor import set_executor_override
from app.ops.artifacts import set_artifact_override


@pytest.fixture(autouse=True)
def _reset_mgmt_runtime():
    get_settings.cache_clear()
    set_executor_override(None)
    set_artifact_override(None)
    yield
    set_executor_override(None)
    set_artifact_override(None)
    get_settings.cache_clear()
