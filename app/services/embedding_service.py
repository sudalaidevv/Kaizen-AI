"""Embedding generation service for KAIZEN RAG (Ollama local + Gemini cloud)."""

import logging
import os
from typing import List, Optional

import requests

from app.core.config import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    GEMINI_API_KEY,
    GEMINI_EMBED_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_EMBED_MODEL,
    SETTINGS,
)
from app.services import gemini_service
from app.services.ai_provider import get_active_provider


logger = logging.getLogger("KAIZEN")
_session = requests.Session()


def _use_gemini_embeddings() -> bool:
    embed_provider = os.getenv("EMBEDDING_PROVIDER", "").strip().lower()
    has_gemini = bool(os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip())
    if embed_provider == "gemini":
        return has_gemini
    if embed_provider == "ollama":
        return False
    return get_active_provider() == "gemini" and has_gemini


def get_active_embedding_model() -> str:
    if _use_gemini_embeddings():
        return os.getenv("GEMINI_EMBED_MODEL", GEMINI_EMBED_MODEL).strip() or "gemini-embedding-001"
    configured = str(SETTINGS.get("embedding_model") or EMBEDDING_MODEL or OLLAMA_EMBED_MODEL)
    if configured.startswith("gemini-"):
        return OLLAMA_EMBED_MODEL
    return configured


def is_embedding_model_available() -> bool:
    """Return True if the configured embedding model is available for the active provider."""
    if _use_gemini_embeddings():
        return bool(os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip())
    target = get_active_embedding_model().split(":")[0]
    try:
        resp = _session.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=3)
        resp.raise_for_status()
        installed = [m.get("name", "") for m in resp.json().get("models", [])]
        return any(name == get_active_embedding_model() or name.split(":")[0] == target for name in installed)
    except Exception:
        return False


def generate_embeddings(texts: List[str]) -> Optional[List[List[float]]]:
    """Generate 768-dim vector embeddings via Gemini (cloud) or Ollama (local)."""
    if not texts:
        return []
    if _use_gemini_embeddings():
        return gemini_service.generate_embeddings(
            texts,
            output_dimensionality=EMBEDDING_DIMENSIONS,
        )

    model = get_active_embedding_model()
    try:
        resp = _session.post(
            f"{OLLAMA_BASE_URL}/api/embed",
            json={"model": model, "input": texts},
            timeout=(5, 60),
        )
        if resp.status_code == 404:
            # Fallback for older Ollama versions using /api/embeddings per item.
            vectors: List[List[float]] = []
            for item in texts:
                single = _session.post(
                    f"{OLLAMA_BASE_URL}/api/embeddings",
                    json={"model": model, "prompt": item},
                    timeout=(5, 30),
                )
                single.raise_for_status()
                vec = single.json().get("embedding")
                if not vec:
                    return None
                vectors.append(vec)
            return vectors

        resp.raise_for_status()
        embeddings = resp.json().get("embeddings")
        if not embeddings or len(embeddings) != len(texts):
            return None
        return embeddings
    except Exception as error:
        logger.warning("Embedding generation unavailable (%s): %s", model, error)
        return None


def generate_query_embedding(query: str) -> Optional[List[float]]:
    vectors = generate_embeddings([query])
    if not vectors:
        return None
    return vectors[0]
