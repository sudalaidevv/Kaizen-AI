"""Local Ollama embedding generation service for KAIZEN RAG."""

import logging
from typing import List, Optional

import requests

from app.core.config import EMBEDDING_MODEL, OLLAMA_BASE_URL, SETTINGS


logger = logging.getLogger("KAIZEN")
_session = requests.Session()


def get_active_embedding_model() -> str:
    return str(SETTINGS.get("embedding_model") or EMBEDDING_MODEL)


def is_embedding_model_available() -> bool:
    """Return True if the configured embedding model is installed in Ollama."""
    target = get_active_embedding_model().split(":")[0]
    try:
        resp = _session.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=3)
        resp.raise_for_status()
        installed = [m.get("name", "") for m in resp.json().get("models", [])]
        return any(name == get_active_embedding_model() or name.split(":")[0] == target for name in installed)
    except Exception:
        return False


def generate_embeddings(texts: List[str]) -> Optional[List[List[float]]]:
    """Generate vector embeddings for a list of text chunks via Ollama."""
    if not texts:
        return []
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
