"""Contract tests: generated requests against an app, every response checked against
contracts/openapi.yaml (status code documented, content type, headers, response schema, and no
undocumented 5xx). Used by each app's tests/test_contract.py; needs schemathesis (CI installs it).

Only the operations whose ``servers`` URL ends in ``:{port}`` are run, so each process is held to
its own part of the contract.
"""

from __future__ import annotations

import datetime
import logging
from pathlib import Path
from typing import Any

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "openapi.yaml"
_CHECKS = {
    "not_a_server_error",
    "status_code_conformance",
    "content_type_conformance",
    "response_headers_conformance",
    "response_schema_conformance",
}


def _server(spec: dict, path: str, method: str) -> str:
    item = spec["paths"][path]
    op = item[method]
    return (op.get("servers") or item.get("servers") or spec.get("servers") or [{}])[0].get("url", "")


def operations(port: int) -> list[Any]:
    """Schemathesis operations served on ``port`` (for pytest parametrize ids)."""
    import schemathesis
    import yaml

    spec = yaml.safe_load(CONTRACT.read_text())
    schema = schemathesis.openapi.from_path(str(CONTRACT)).include(
        func=lambda ctx: _server(spec, ctx.operation.path, ctx.operation.method.lower()).endswith(f":{port}")
    )
    return [result.ok() for result in schema.get_all_operations()]


def check_operation(op: Any, client: Any, headers: dict[str, str], examples: int = 6) -> None:
    """Run ``examples`` generated requests for ``op`` through ``client`` (a started TestClient)."""
    import httpx
    import yaml
    from hypothesis import HealthCheck, Phase, assume, given, settings
    from schemathesis.checks import CHECKS, load_all_checks

    load_all_checks()
    checks = {f.__name__: f for f in CHECKS.get_all() if f.__name__ in _CHECKS}
    spec = yaml.safe_load(CONTRACT.read_text())
    documented = set((spec["paths"][op.path][op.method.lower()].get("responses") or {}).keys())
    logging.disable(logging.CRITICAL)

    @given(case=op.as_strategy())
    @settings(
        max_examples=examples,
        deadline=None,
        derandomize=True,
        phases=[Phase.generate],
        suppress_health_check=list(HealthCheck),
    )
    def run(case: Any) -> None:
        kwargs = case.as_transport_kwargs(base_url="http://testserver")
        sent = {**(kwargs.get("headers") or {}), **headers}
        # Header values must be ASCII; the generator is not told that.
        assume(all(str(v).isascii() and "\n" not in str(v) and "\r" not in str(v) for v in sent.values()))
        response = client.request(
            kwargs["method"],
            kwargs["url"],
            headers=sent,
            **{k: v for k, v in kwargs.items() if k in ("params", "json", "content", "data", "files", "cookies")},
        )
        # The TestClient answers with its own response class; schemathesis reads httpx.Response.
        std = httpx.Response(
            response.status_code,
            headers=list(response.headers.multi_items()),
            content=response.content,
            request=httpx.Request(op.method.upper(), "http://testserver" + op.path),
        )
        std.elapsed = datetime.timedelta(0)
        allowed_5xx = str(response.status_code) in documented  # e.g. Triton infer is a documented 503
        active = [f for name, f in checks.items() if not (name == "not_a_server_error" and allowed_5xx)]
        case.validate_response(std, checks=active)

    try:
        run()
    finally:
        logging.disable(logging.NOTSET)
