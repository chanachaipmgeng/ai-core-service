"""Best-effort webhook. Delivery does not decide the job status.

Egress policy (SSRF guard). A project chooses ``webhook_url``, so the BFF must not
become a way to reach its own network:

- only http(s), no credentials in the URL, at most 500 characters
- the host must be on ``JOB_WEBHOOK_ALLOWED_HOSTS`` when that list is set
- every address the host resolves to must be public (not private, loopback,
  link-local / cloud metadata, multicast, reserved, or unspecified), unless
  ``JOB_WEBHOOK_ALLOW_PRIVATE=true`` (dev only; production refuses it)

The URL is checked when the job is submitted (literal IPs and ``localhost``) and
again right before delivery (DNS resolved). Redirects are never followed.

DNS rebinding: delivery resolves the host once, checks every answer, and then
connects to one of those checked addresses. The request keeps the original
``Host`` header, and HTTPS keeps the original name for SNI and certificate
checks. A second lookup that could return a private address never happens.
Pinned delivery ignores ``HTTPS_PROXY``/``HTTP_PROXY``: it connects directly.

When ``JOB_WEBHOOK_SECRET`` is set, each delivery is signed:
``X-AI-Core-Signature: sha256=HMAC_SHA256(secret, "{timestamp}.{body}")`` with
``X-AI-Core-Timestamp`` in unix seconds. Receivers should reject stale timestamps.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
from urllib.parse import urlsplit

import httpx

from app.core.settings import Settings, get_settings
from app.jobs.models import Job

logger = logging.getLogger(__name__)

MAX_WEBHOOK_URL = 500
_LOCAL_NAMES = ("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback")


class WebhookRejected(ValueError):
    """The URL is outside the webhook egress policy. The message is safe to return."""


def _blocked_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return (
        not address.is_global
        or address.is_multicast
        or address.is_loopback
        or address.is_link_local
        or address.is_private
        or address.is_reserved
        or address.is_unspecified
    )


def _host_allowed(host: str, allowed: list[str]) -> bool:
    return any(host == entry or host.endswith("." + entry) for entry in allowed)


def check_webhook_url(url: str, settings: Settings) -> str:
    """Static checks (no DNS). Returns the hostname. Raises WebhookRejected."""
    if len(url) > MAX_WEBHOOK_URL:
        raise WebhookRejected("webhook_url must be an http(s) URL of at most 500 characters")
    try:
        parts = urlsplit(url)
        port = parts.port  # raises on a bad port
    except ValueError as exc:
        raise WebhookRejected("webhook_url must be an http(s) URL") from exc
    del port
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise WebhookRejected("webhook_url must be an http(s) URL")
    if parts.username or parts.password:
        raise WebhookRejected("webhook_url must not carry credentials")
    host = parts.hostname.lower().rstrip(".")
    allowed = settings.webhook_hosts()
    if allowed and not _host_allowed(host, allowed):
        raise WebhookRejected("webhook_url host is not in JOB_WEBHOOK_ALLOWED_HOSTS")
    if settings.job_webhook_allow_private:
        return host
    if host in _LOCAL_NAMES or host.endswith(".localhost"):
        raise WebhookRejected("webhook_url must not target a private or local address")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        return host
    if _blocked_ip(literal):
        raise WebhookRejected("webhook_url must not target a private or local address")
    return host


async def resolve_public(host: str, port: int) -> list[str]:
    """Resolve ``host`` and require every address to be public. Raises WebhookRejected."""
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebhookRejected("webhook_url host does not resolve") from exc
    addresses = sorted({info[4][0] for info in infos})
    if not addresses:
        raise WebhookRejected("webhook_url host does not resolve")
    for raw in addresses:
        if _blocked_ip(ipaddress.ip_address(raw.split("%", 1)[0])):
            raise WebhookRejected("webhook_url must not target a private or local address")
    return addresses


def _port(url: str) -> int:
    parts = urlsplit(url)
    return parts.port or (443 if parts.scheme == "https" else 80)


async def check_webhook_target(url: str, settings: Settings) -> list[str]:
    """Full check before delivery: static rules, then DNS.

    Returns the checked addresses to connect to, or ``[]`` when
    ``JOB_WEBHOOK_ALLOW_PRIVATE`` is on (the URL is then used as given).
    """
    host = check_webhook_url(url, settings)
    if settings.job_webhook_allow_private:
        return []
    return await resolve_public(host, _port(url))


def pinned_request(url: str, address: str) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
    """The URL rewritten to ``address``, plus the Host header and TLS extensions to keep the name."""
    original = httpx.URL(url)
    host_header = original.host if original.port is None else f"{original.host}:{original.port}"
    extensions = {"sni_hostname": original.host} if original.scheme == "https" else {}
    return original.copy_with(host=address), {"Host": host_header}, extensions


def sign_body(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


async def deliver_webhook(
    job: Job, *, timeout: float = 3.0, transport: httpx.AsyncBaseTransport | None = None
) -> None:
    if not job.webhook_url:
        return
    settings = get_settings()
    addresses = await check_webhook_target(job.webhook_url, settings)
    body = json.dumps(job.to_public(), separators=(",", ":"), default=str).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "ai-core-webhook/1"}
    secret = settings.job_webhook_secret.strip()
    if secret:
        timestamp = str(int(time.time()))
        headers["X-AI-Core-Timestamp"] = timestamp
        headers["X-AI-Core-Signature"] = sign_body(secret, timestamp, body)
    # trust_env=False: an HTTPS_PROXY tunnel would do TLS against the pinned IP instead of the
    # original name (httpcore ignores sni_hostname there), so pinned delivery connects directly.
    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, transport=transport, trust_env=not addresses
    ) as client:
        if not addresses:
            response = await client.post(job.webhook_url, content=body, headers=headers)
        else:
            response = await _post_pinned(client, job.webhook_url, addresses, body, headers)
        response.raise_for_status()
    logger.info("webhook delivered job_id=%s project_id=%s", job.job_id, job.project_id)


async def _post_pinned(
    client: httpx.AsyncClient,
    url: str,
    addresses: list[str],
    body: bytes,
    headers: dict[str, str],
) -> httpx.Response:
    """POST to each checked address in turn until one accepts a connection."""
    last_error: httpx.ConnectError | None = None
    for address in addresses:
        target, host_header, extensions = pinned_request(url, address)
        request = client.build_request(
            "POST", target, content=body, headers={**headers, **host_header}, extensions=extensions
        )
        try:
            return await client.send(request)
        except httpx.ConnectError as exc:
            last_error = exc
    assert last_error is not None
    raise last_error
