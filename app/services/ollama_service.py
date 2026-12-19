"""Ollama communication service used by KAIZEN."""

import json
import logging
import re
import threading
import time
from typing import Dict, Iterator, List, Optional

import requests

from app.core.config import (
    AI_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_EMBED_MODEL,
    OLLAMA_MODEL,
    REQUEST_TIMEOUT,
    SETTINGS,
)


logger = logging.getLogger("KAIZEN")


_session = requests.Session()
_status_lock = threading.Lock()
_last_status_check = 0.0
_cached_status: Optional[Dict[str, object]] = None
_STATUS_CACHE_TTL = 10.0


BANNED_PHRASES = (
    "Hello! I'm doing great, and I'm here to help you feel amazing too.",
)

SERVICE_ERROR_MESSAGES = {
    "KAIZEN received an empty response.",
    "KAIZEN cannot connect to Ollama.",
    "The response is taking longer than expected. Please try once more.",
    "KAIZEN encountered an Ollama API error.",
    "KAIZEN encountered an internal error.",
}

_request_cache: Dict[str, float] = {}
_REQUEST_CACHE_TTL = 5.0


def _get_active_model() -> str:
    """Return the configured Ollama chat model."""
    return str(SETTINGS.get("model") or OLLAMA_MODEL or AI_MODEL)


def _get_active_embedding_model() -> str:
    """Return the configured Ollama embedding model."""
    return str(SETTINGS.get("embedding_model") or OLLAMA_EMBED_MODEL or "nomic-embed-text")


def _is_duplicate_request(request_id: str) -> bool:
    """Check if a duplicate request was made recently to prevent duplicate Ollama calls."""
    now = time.monotonic()
    expired = [k for k, v in _request_cache.items() if now - v > _REQUEST_CACHE_TTL]
    for k in expired:
        del _request_cache[k]
    if request_id in _request_cache:
        return True
    _request_cache[request_id] = now
    return False


def check_ollama_connection() -> Dict[str, object]:
    """Check whether Ollama is reachable, with cached status for performance."""
    global _last_status_check, _cached_status
    now = time.monotonic()
    with _status_lock:
        if _cached_status is not None and now - _last_status_check < _STATUS_CACHE_TTL:
            return dict(_cached_status)

    try:
        resp = _session.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=3)
        resp.raise_for_status()
        models = [m.get("name") for m in resp.json().get("models", []) if m.get("name")]
        result = {
            "reachable": True,
            "models": models,
            "active_model": _get_active_model(),
            "embedding_model": _get_active_embedding_model(),
            "model_available": _get_active_model() in models or any(
                m.startswith(_get_active_model().split(":")[0]) for m in models
            ),
            "embedding_available": _get_active_embedding_model() in models or any(
                m.startswith(_get_active_embedding_model().split(":")[0]) for m in models
            ),
        }
        with _status_lock:
            _cached_status = result
            _last_status_check = now
        return result
    except Exception as error:
        result = {
            "reachable": False,
            "models": [],
            "active_model": _get_active_model(),
            "embedding_model": _get_active_embedding_model(),
            "model_available": False,
            "embedding_available": False,
            "error": str(error),
        }
        return result


def _clean_answer(answer: str) -> str:
    """Normalize model output by removing hidden think blocks and speaker prefixes."""
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL | re.IGNORECASE).strip()
    answer = re.sub(
        r"^(?:\*{0,2}\s*KAIZEN\s*\*{0,2}\s*:?[ \t]*\r?\n?)+",
        "",
        answer,
        flags=re.I,
    ).strip()
    for phrase in BANNED_PHRASES:
        answer = re.sub(re.escape(phrase), "", answer, flags=re.I)
    return re.sub(r"\n{3,}", "\n\n", answer).strip()


def generate_chat(
    messages: List[Dict[str, str]],
    json_mode: bool = False,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> str:
    """Generate one non-streaming response from Ollama using structured chat messages."""
    if request_id and _is_duplicate_request(request_id):
        logger.warning("Duplicate Ollama request detected, returning cached error")
        return "KAIZEN received a duplicate request. Please try once more."

    keep_alive = SETTINGS.get("keep_alive", "-1")
    try:
        keep_alive = int(keep_alive)
    except (TypeError, ValueError):
        keep_alive = str(keep_alive)

    active_model = _get_active_model()
    num_predict = min(int(max_tokens or SETTINGS.get("max_tokens", 256)), 256)
    num_ctx = min(int(SETTINGS.get("context_size", 2048)), 2048)

    payload = {
        "model": active_model,
        "messages": messages,
        "stream": False,
        "think": False,
        "keep_alive": keep_alive,
        "options": {
            "num_ctx": num_ctx,
            "num_predict": num_predict,
            "num_batch": 256,
            "temperature": SETTINGS.get("temperature", 0.25) if temperature is None else temperature,
            "top_k": 20,
            "top_p": 0.85,
            "repeat_penalty": 1.15,
            "repeat_last_n": 128,
        },
    }

    if json_mode:
        payload["format"] = "json"

    try:
        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json=payload,
            timeout=(2, 90),
        )
        response.raise_for_status()
        data = response.json()
        answer = _clean_answer(data.get("message", {}).get("content", ""))
        return answer or "KAIZEN received an empty response."
    except requests.exceptions.ConnectionError:
        logger.exception("Ollama connection failed")
        return "KAIZEN cannot connect to Ollama."
    except requests.exceptions.Timeout:
        logger.exception("Ollama timeout")
        return "The response is taking longer than expected. Please try once more."
    except requests.exceptions.HTTPError:
        logger.exception("Ollama API error")
        return "KAIZEN encountered an Ollama API error."
    except Exception:
        logger.exception("KAIZEN generation error")
        return "KAIZEN encountered an internal error."


def generate(
    prompt: str,
    json_mode: bool = False,
    max_tokens: Optional[int] = None,
    system_prompt: Optional[str] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> str:
    """Generate one non-streaming response from a single prompt and optional system prompt."""
    messages: List[Dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    return generate_chat(
        messages=messages,
        json_mode=json_mode,
        max_tokens=max_tokens,
        temperature=temperature,
        request_id=request_id,
    )


def stream_chat(
    messages: List[Dict[str, str]],
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> Iterator[str]:
    """Stream response chunks from Ollama /api/chat for low-latency UI updates."""
    if request_id and _is_duplicate_request(request_id):
        yield "KAIZEN received a duplicate request. Please try once more."
        return

    keep_alive = SETTINGS.get("keep_alive", "-1")
    try:
        keep_alive = int(keep_alive)
    except (TypeError, ValueError):
        keep_alive = str(keep_alive)

    active_model = _get_active_model()
    num_predict = min(int(max_tokens or SETTINGS.get("max_tokens", 256)), 256)
    num_ctx = SETTINGS.get("context_size", 1024)
    num_ctx = min(int(num_ctx), 512 if num_predict <= 110 else 768)

    payload = {
        "model": active_model,
        "messages": messages,
        "stream": True,
        "think": False,
        "keep_alive": keep_alive,
        "options": {
            "num_ctx": min(num_ctx, 512),
            "num_predict": num_predict,
            "num_batch": 256,
            "temperature": SETTINGS.get("temperature", 0.25) if temperature is None else temperature,
            "top_k": 20,
            "top_p": 0.85,
            "repeat_penalty": 1.15,
            "repeat_last_n": 128,
        },
    }

    try:
        with _session.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json=payload,
            stream=True,
            timeout=(2, 90),
        ) as response:
            response.raise_for_status()
            for raw_line in response.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                data = json.loads(raw_line)
                token = data.get("message", {}).get("content", "")
                if token:
                    yield token
                if data.get("done"):
                    break
    except requests.exceptions.ConnectionError:
        logger.exception("Ollama streaming connection failed")
        yield "KAIZEN cannot connect to Ollama."
    except requests.exceptions.Timeout:
        logger.exception("Ollama streaming timeout")
        yield "The response is taking longer than expected. Please try once more."
    except requests.exceptions.HTTPError:
        logger.exception("Ollama streaming API error")
        yield "KAIZEN encountered an Ollama API error."
    except Exception:
        logger.exception("KAIZEN streaming error")
        yield "KAIZEN encountered an internal error."


def warmup_model() -> None:
    """Keep the configured Ollama model loaded in memory at server startup."""
    try:
        active_model = _get_active_model()
        _session.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={"model": active_model, "prompt": "", "keep_alive": SETTINGS.get("keep_alive", "-1")},
            timeout=(3, 30),
        )
    except Exception as error:
        logger.warning("Ollama warmup skipped: %s", error)




def get_ollama_status() -> Dict[str, object]:
    """Check whether Ollama is reachable and list installed models."""
    return check_ollama_connection()
