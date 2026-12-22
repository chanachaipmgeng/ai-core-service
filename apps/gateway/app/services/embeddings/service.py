"""Text embedding providers: Google 768-d or local 64-d."""

from __future__ import annotations

import logging

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, has_key, uses_keys
from app.services.embeddings.local import embed_text as embed_text_local

logger = logging.getLogger(__name__)

GOOGLE_EMBEDDING_MODEL = "gemini-embedding-001"
GOOGLE_EMBEDDING_DIM = 768
LOCAL_EMBEDDING_DIM = 64


def embedding_provider() -> str:
    settings = get_settings()
    provider = (settings.embedding_provider or "auto").strip().lower()
    if provider == "google":
        return "google" if has_key("google") else "local"
    if provider == "local":
        return "local"
    return "google" if has_key("google") else "local"


def embedding_dimensions() -> int:
    return GOOGLE_EMBEDDING_DIM if embedding_provider() == "google" else LOCAL_EMBEDDING_DIM


async def embed_texts(
    texts: list[str],
    *,
    task_type: str = "RETRIEVAL_DOCUMENT",
) -> tuple[list[list[float]], str, str, int]:
    """Return (vectors, provider, model, dims)."""
    if not texts:
        return [], embedding_provider(), "", embedding_dimensions()

    provider = embedding_provider()
    if provider == "google":
        settings = get_settings()
        # Configured google must not silent-fallback to 64-d local.
        if (settings.embedding_provider or "").strip().lower() == "google" and not has_key("google"):
            raise RuntimeError("GOOGLE_API_KEY required when EMBEDDING_PROVIDER=google")
        try:
            vectors = await _embed_google(texts, task_type=task_type)
        except Exception as exc:  # noqa: BLE001
            if (settings.embedding_provider or "auto").strip().lower() == "google":
                logger.exception("Google embeddings failed; refusing local fallback for google provider")
                raise RuntimeError(
                    "Google embeddings failed; refusing local 64-d fallback while provider is google"
                ) from exc
            raise
        model = settings.embedding_model or GOOGLE_EMBEDDING_MODEL
        return vectors, "google", model, GOOGLE_EMBEDDING_DIM

    vectors = [embed_text_local(t) for t in texts]
    return vectors, "local", "local-hash-64", LOCAL_EMBEDDING_DIM


@uses_keys("google")
async def _embed_google(
    texts: list[str],
    *,
    task_type: str = "RETRIEVAL_DOCUMENT",
) -> list[list[float]]:
    settings = get_settings()
    api_key = current_key("google")
    model = settings.embedding_model or GOOGLE_EMBEDDING_MODEL
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
    resolved_task = (
        task_type if task_type in {"RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"} else "RETRIEVAL_DOCUMENT"
    )
    payload = {
        "requests": [
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": text or " "}]},
                "taskType": resolved_task,
                "outputDimensionality": GOOGLE_EMBEDDING_DIM,
            }
            for text in texts
        ]
    }
    client = get_http_client()
    response = await client.post(
        url,
        json=payload,
        headers={"x-goog-api-key": api_key},
        timeout=60.0,
    )
    response.raise_for_status()
    data = response.json()
    embeddings = data.get("embeddings") or []
    if len(embeddings) != len(texts):
        raise RuntimeError(f"Expected {len(texts)} embeddings, got {len(embeddings)}")

    vectors: list[list[float]] = []
    for item in embeddings:
        values = item.get("values") or []
        if not values:
            raise RuntimeError("Empty embedding vector from Google API")
        vectors.append([float(v) for v in values])
    return vectors
