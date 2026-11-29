"""Project API keys. Raw secrets are hashed at load and are not retained."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from app.core.settings import Settings

_PROJECT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass(frozen=True)
class ProjectPolicy:
    project_id: str
    rate_limit_per_min: int
    token_quota: int


class KeyDirectory:
    """Maps sha256(key) → project_id. The raw key never enters this object."""

    def __init__(self) -> None:
        self._by_hash: dict[str, str] = {}
        self._policies: dict[str, ProjectPolicy] = {}

    def __contains__(self, project_id: str) -> bool:
        return project_id in self._policies

    @property
    def project_ids(self) -> list[str]:
        return sorted(self._policies)

    def policy(self, project_id: str) -> ProjectPolicy | None:
        return self._policies.get(project_id)

    def resolve(self, raw_key: str) -> tuple[str, ProjectPolicy] | None:
        if not raw_key:
            return None
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        project_id = self._by_hash.get(digest)
        if project_id is None:
            return None
        policy = self._policies.get(project_id)
        if policy is None:
            return None
        return project_id, policy

    def public_view(self) -> dict:
        """Hashes and limits only. Safe to log or return from a test."""
        return {
            "key_hashes": sorted(self._by_hash),
            "projects": {
                pid: {
                    "rate_limit_per_min": policy.rate_limit_per_min,
                    "token_quota": policy.token_quota,
                }
                for pid, policy in sorted(self._policies.items())
            },
        }

    def hashes_for(self, project_id: str) -> list[str]:
        return sorted(digest for digest, pid in self._by_hash.items() if pid == project_id)

    def upsert_policy(self, policy: ProjectPolicy) -> None:
        """Replace limits for a project. Issued keys are not stored here."""
        if not _PROJECT_ID.match(policy.project_id):
            raise ValueError(f"Invalid project_id {policy.project_id!r}")
        if policy.rate_limit_per_min < 1 or policy.token_quota < 1:
            raise ValueError(f"Limits for project {policy.project_id} must be >= 1")
        self._policies[policy.project_id] = policy

    def bind(self, raw_key: str, policy: ProjectPolicy) -> None:
        secret = raw_key.strip()
        if not secret:
            raise ValueError(f"Empty API key for project {policy.project_id}")
        if not _PROJECT_ID.match(policy.project_id):
            raise ValueError(f"Invalid project_id {policy.project_id!r}")
        digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        previous = self._by_hash.get(digest)
        if previous is not None and previous != policy.project_id:
            raise ValueError("Duplicate API key bound to two projects")
        existing = self._policies.get(policy.project_id)
        if existing is not None and existing != policy:
            raise ValueError(f"Conflicting limits for project {policy.project_id}")
        self._by_hash[digest] = policy.project_id
        self._policies[policy.project_id] = policy

    @classmethod
    def from_settings(cls, settings: Settings) -> KeyDirectory:
        directory = cls()
        # Explicit project keys win over the shared service key when the secret collides.
        for item in _parse_project_keys(settings.project_api_keys):
            project_id = str(item.get("project_id", "")).strip()
            if "key" not in item:
                raise ValueError(f"PROJECT_API_KEYS entry for {project_id or '?'} is missing key")
            secret = str(item.get("key", ""))
            rate = _optional_int(item.get("rate_limit_per_min"), settings.default_rate_limit_per_min)
            quota = _optional_int(item.get("token_quota"), settings.default_token_quota)
            if rate < 1 or quota < 1:
                raise ValueError(f"Limits for project {project_id or '?'} must be >= 1")
            directory.bind(
                secret,
                ProjectPolicy(project_id=project_id, rate_limit_per_min=rate, token_quota=quota),
            )
        service_id = settings.service_project_id.strip() or "service"
        if not _PROJECT_ID.match(service_id):
            raise ValueError(f"Invalid SERVICE_PROJECT_ID {service_id!r}")
        service_policy = directory.policy(service_id) or ProjectPolicy(
            project_id=service_id,
            rate_limit_per_min=settings.default_rate_limit_per_min,
            token_quota=settings.default_token_quota,
        )
        for raw in sorted(settings.api_keys()):
            directory.bind(raw, service_policy)
        return directory


def valid_project_id(value: str) -> bool:
    return bool(_PROJECT_ID.match(value))


def _optional_int(value: object, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _parse_project_keys(raw: str) -> list[dict]:
    text = (raw or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("PROJECT_API_KEYS must be a JSON list") from exc
    if not isinstance(data, list):
        raise ValueError("PROJECT_API_KEYS must be a JSON list")
    specs: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("PROJECT_API_KEYS entries must be objects")
        specs.append(item)
    return specs
