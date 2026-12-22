"""Embedding generation service for KAIZEN RAG (Ollama local + Gemini cloud)."""

import logging
import os
from typing import List, Optional

import requests
from requests.adapters import HTTPAdapter

from app.core.config import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    GEMINI_API_KEY,
    GEMINI_EMBED_MODEL,
    OLLAMA_API_KEY,
    OLLAMA_BASE_URL,
    OLLAMA_CONNECT_TIMEOUT,
    OLLAMA_EMBED_MODEL,
    SETTINGS,
)
from app.services import gemini_service
from app.services.ai_provider import get_active_provider


logger = logging.getLogger("KAIZEN")
_session = requests.Session()
_adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
_session.mount("http://", _adapter)
_session.mount("https://", _adapter)


def _get_ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", OLLAMA_BASE_URL).strip().rstrip("/")


def _ollama_headers() -> dict:
    api_key = os.getenv("OLLAMA_API_KEY", OLLAMA_API_KEY).strip()
    if api_key:
        return {"Authorization": f"Bearer {api_key}"}
    return {}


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
        resp = _session.get(f"{_get_ollama_base_url()}/api/tags", headers=_ollama_headers(), timeout=5)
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
    base_url = _get_ollama_base_url()
    headers = _ollama_headers()
    try:
        resp = _session.post(
            f"{base_url}/api/embed",
            headers=headers,
            json={"model": model, "input": texts},
            timeout=(OLLAMA_CONNECT_TIMEOUT, 60),
        )
        if resp.status_code == 404:
            # Fallback for older Ollama versions using /api/embeddings per item.
            vectors: List[List[float]] = []
            for item in texts:
                single = _session.post(
                    f"{base_url}/api/embeddings",
                    headers=headers,
                    json={"model": model, "prompt": item},
                    timeout=(OLLAMA_CONNECT_TIMEOUT, 30),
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
