"""One outbound HTTP client for the gateway process."""

from __future__ import annotations

import httpx

_client: httpx.AsyncClient | None = None


def get_http_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        from app.services.provider_keys import record_response_status

        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=10.0),
            # Provider key failover reads each response status (services/provider_keys.py).
            event_hooks={"response": [record_response_status]},
        )
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
