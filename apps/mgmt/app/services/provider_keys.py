"""Upstream provider keys managed from the Ops Console (ADR-026).

Operators add any number of keys per provider (Google Gemini, OpenAI, ElevenLabs, ...). Rows hold
Fernet ciphertext under ``PROVIDER_KEYS_SECRET`` plus the last four characters for display; the
raw key never leaves this module except through :func:`resolved_keys`, which only the gateway's
own key may call (``GET /v1/mgmt/provider-keys/resolve``).
"""

from __future__ import annotations

import base64
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.core.settings import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    env: str
    used_for: tuple[str, ...]
    test_url: str
    test_header: str


# Add a provider here, then teach the gateway to use it (apps/gateway/app/services/provider_keys.py).
PROVIDERS: dict[str, ProviderInfo] = {
    "google": ProviderInfo(
        id="google",
        name="Google Gemini",
        env="GOOGLE_API_KEY",
        used_for=("llm", "stt", "tts", "embeddings", "images"),
        test_url="https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
        test_header="x-goog-api-key",
    ),
    "openai": ProviderInfo(
        id="openai",
        name="OpenAI",
        env="OPENAI_API_KEY",
        used_for=("stt",),
        test_url="https://api.openai.com/v1/models",
        test_header="authorization",
    ),
    "elevenlabs": ProviderInfo(
        id="elevenlabs",
        name="ElevenLabs",
        env="ELEVENLABS_API_KEY",
        used_for=("tts",),
        test_url="https://api.elevenlabs.io/v1/user",
        test_header="xi-api-key",
    ),
}

MAX_KEY_CHARS = 512
MAX_LABEL_CHARS = 80


class ProviderKeyError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _fernet(settings: Settings) -> Fernet:
    secret = (settings.provider_keys_secret or "").strip()
    if not secret:
        # Development only (production refuses to start without it): derive from the service key
        # so a fresh stack works. Rotating CORE_API_KEYS then makes stored keys unreadable.
        secret = "dev:" + (sorted(settings.api_keys()) or [""])[0]
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(settings: Settings, raw: str) -> str:
    return _fernet(settings).encrypt(raw.encode("utf-8")).decode("ascii")


def decrypt(settings: Settings, ciphertext: str) -> str | None:
    try:
        return _fernet(settings).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def public_row(row: dict) -> dict:
    """What the console sees: never the ciphertext, never the key."""
    return {
        "keyId": row["keyId"],
        "provider": row["provider"],
        "label": row["label"],
        "masked": "••••" + str(row.get("last4") or ""),
        "priority": int(row.get("priority") or 0),
        "enabled": bool(row.get("enabled")),
        "lastTestStatus": row.get("lastTestStatus"),
        "lastTestOk": row.get("lastTestOk"),
        "lastTestedAt": row.get("lastTestedAt"),
        "createdAt": row.get("createdAt"),
        "updatedAt": row.get("updatedAt"),
    }


def catalog(rows: list[dict]) -> list[dict]:
    out = []
    for info in PROVIDERS.values():
        mine = [r for r in rows if r["provider"] == info.id]
        out.append(
            {
                "id": info.id,
                "name": info.name,
                "env": info.env,
                "usedFor": list(info.used_for),
                "keys": len(mine),
                "enabledKeys": sum(1 for r in mine if r.get("enabled")),
            }
        )
    return out


def _clean_label(value: object, fallback: str) -> str:
    text = " ".join(str(value or "").split())[:MAX_LABEL_CHARS]
    return text or fallback


def _clean_priority(value: object, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10_000:
        raise ProviderKeyError(400, "bad_request", "priority must be an integer from 0 to 10000")
    return value


def _clean_key(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise ProviderKeyError(400, "bad_request", "apiKey is required")
    if len(raw) > MAX_KEY_CHARS or any(ch.isspace() for ch in raw):
        raise ProviderKeyError(400, "bad_request", "apiKey must be one token without spaces")
    return raw


def new_row(settings: Settings, body: dict, existing: list[dict]) -> dict:
    provider = str(body.get("provider") or "").strip().lower()
    if provider not in PROVIDERS:
        raise ProviderKeyError(400, "bad_request", f"provider must be one of {', '.join(PROVIDERS)}")
    raw = _clean_key(body.get("apiKey"))
    same = [r for r in existing if r["provider"] == provider]
    for row in same:
        if decrypt(settings, row["ciphertext"]) == raw:
            raise ProviderKeyError(409, "conflict", "This key is already stored for the provider")
    default_priority = (max((int(r.get("priority") or 0) for r in same), default=0) + 10) if same else 10
    now = _utcnow()
    return {
        "keyId": "pk_" + uuid.uuid4().hex[:12],
        "provider": provider,
        "label": _clean_label(body.get("label"), f"{PROVIDERS[provider].name} key {len(same) + 1}"),
        "ciphertext": encrypt(settings, raw),
        "last4": raw[-4:],
        "priority": _clean_priority(body.get("priority"), default_priority),
        "enabled": bool(body.get("enabled", True)),
        "lastTestStatus": None,
        "lastTestOk": None,
        "lastTestedAt": None,
        "createdAt": now,
        "updatedAt": now,
    }


def changes_from(settings: Settings, body: dict) -> dict:
    changes: dict = {}
    if "label" in body:
        changes["label"] = _clean_label(body.get("label"), "key")
    if "priority" in body:
        changes["priority"] = _clean_priority(body.get("priority"), 0)
    if "enabled" in body:
        if not isinstance(body.get("enabled"), bool):
            raise ProviderKeyError(400, "bad_request", "enabled must be true or false")
        changes["enabled"] = body["enabled"]
    if "apiKey" in body:
        raw = _clean_key(body.get("apiKey"))
        changes.update(
            ciphertext=encrypt(settings, raw),
            last4=raw[-4:],
            lastTestStatus=None,
            lastTestOk=None,
            lastTestedAt=None,
        )
    if not changes:
        raise ProviderKeyError(400, "bad_request", "Send label, priority, enabled, or apiKey")
    return changes


def resolved_keys(settings: Settings, rows: list[dict]) -> dict[str, list[str]]:
    """Enabled keys per provider in priority order. Unreadable rows are skipped and logged."""
    out: dict[str, list[str]] = {pid: [] for pid in PROVIDERS}
    for row in rows:
        if not row.get("enabled") or row["provider"] not in out:
            continue
        raw = decrypt(settings, row["ciphertext"])
        if raw is None:
            logger.warning(
                "Provider key cannot be decrypted; check PROVIDER_KEYS_SECRET", extra={"key_id": row["keyId"]}
            )
            continue
        out[row["provider"]].append(raw)
    return out


async def test_key(client: httpx.AsyncClient, settings: Settings, row: dict) -> dict:
    """Call the provider's cheapest authenticated endpoint. Returns test fields for the row."""
    info = PROVIDERS[row["provider"]]
    raw = decrypt(settings, row["ciphertext"])
    if raw is None:
        raise ProviderKeyError(409, "conflict", "Stored key cannot be decrypted with PROVIDER_KEYS_SECRET")
    value = f"Bearer {raw}" if info.test_header == "authorization" else raw
    try:
        res = await client.get(info.test_url, headers={info.test_header: value}, timeout=10.0)
        status = res.status_code
    except httpx.HTTPError:
        status = 0
    return {
        "lastTestStatus": status,
        "lastTestOk": 200 <= status < 300,
        "lastTestedAt": _utcnow(),
    }
