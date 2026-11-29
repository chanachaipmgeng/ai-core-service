"""Normalize thin model-card metadata (classList / metrics / framework / task)."""

from __future__ import annotations

from typing import Any


def normalize_class_list(raw: list[str] | None) -> list[str] | None:
    """Strip, drop empties, de-dupe case-insensitively; preserve first-seen casing.

    ``None`` stays ``None`` (caller did not send). Empty iterable → ``[]``.
    """
    if raw is None:
        return None
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        text = str(item).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def normalize_metrics(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    out: dict[str, Any] = {}
    for key, value in raw.items():
        k = str(key).strip()
        if not k:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[k] = value
        elif isinstance(value, (list, dict)):
            out[k] = value
        else:
            out[k] = str(value)
    return out


def normalize_framework(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().lower()
    return text or None


def normalize_task(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().lower()
    return text or None
