"""This process against its part of contracts/openapi.yaml (generated requests, checked responses)."""

from __future__ import annotations

import pytest

pytest.importorskip("schemathesis")

from fastapi.testclient import TestClient  # noqa: E402

from ai_core_common.contract import check_operation, operations  # noqa: E402

OPERATIONS = operations(8091)


@pytest.fixture(scope="module")
def client():
    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as started:
        yield started


@pytest.mark.parametrize("op", OPERATIONS, ids=[f"{op.method.upper()} {op.path}" for op in OPERATIONS])
def test_operation_matches_the_contract(op, client):
    check_operation(op, client, {"X-API-Key": "test-registry-key"})
