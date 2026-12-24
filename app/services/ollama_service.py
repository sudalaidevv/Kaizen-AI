"""Ollama communication service used by KAIZEN."""

import json
import logging
import os
import re
import threading
import time
from typing import Dict, Iterator, List, Optional

import requests
from requests.adapters import HTTPAdapter

from app.core.config import (
    AI_MODEL,
    OLLAMA_API_KEY,
    OLLAMA_BASE_URL,
    OLLAMA_CONNECT_TIMEOUT,
    OLLAMA_EMBED_MODEL,
    OLLAMA_MODEL,
    OLLAMA_READ_TIMEOUT,
    SETTINGS,
    is_deployed_server,
)


logger = logging.getLogger("KAIZEN")


_session = requests.Session()
_adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
_session.mount("http://", _adapter)
_session.mount("https://", _adapter)

_status_lock = threading.Lock()
_last_status_check = 0.0
_cached_tags_and_ps: Optional[Dict[str, object]] = None
_STATUS_CACHE_TTL = 10.0
_warmup_lock = threading.Lock()
_warmed_up = False


def _get_ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", OLLAMA_BASE_URL).strip().rstrip("/")


def _ollama_headers() -> Dict[str, str]:
    api_key = os.getenv("OLLAMA_API_KEY", OLLAMA_API_KEY).strip()
    if api_key:
        return {"Authorization": f"Bearer {api_key}"}
    return {}


BANNED_PHRASES = (
    "Hello! I'm doing great, and I'm here to help you feel amazing too.",
)

SERVICE_ERROR_MESSAGES = {
    "KAIZEN received an empty response.",
    "KAIZEN cannot connect to Ollama.",
    "KAIZEN cannot connect to Ollama (laptop or AI tunnel is offline).",
    "KAIZEN could not authenticate with the remote Ollama tunnel.",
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


def _is_model_in_list(target_model: str, available_models: List[str]) -> bool:
    """Return True if target_model matches an installed or running Ollama model."""
    target = (target_model or "").strip()
    if not target or not available_models:
        return False
    if target in available_models:
        return True
    if ":" not in target and f"{target}:latest" in available_models:
        return True
    return False


def _is_local_ollama_url(url: str) -> bool:
    lowered = (url or "").lower()
    return "127.0.0.1" in lowered or "localhost" in lowered


def check_ollama_connection(
    force_refresh: bool = False,
    model: Optional[str] = None,
) -> Dict[str, object]:
    """Check whether Ollama is reachable (/api/tags) and which models are loaded (/api/ps)."""
    global _last_status_check, _cached_tags_and_ps
    active_model = (model or "").strip() or _get_active_model()
    embed_model = _get_active_embedding_model()
    now = time.monotonic()

    cached_snapshot = None
    if not force_refresh:
        with _status_lock:
            if _cached_tags_and_ps is not None and now - _last_status_check < _STATUS_CACHE_TTL:
                cached_snapshot = dict(_cached_tags_and_ps)

    if cached_snapshot is None:
        base_url = _get_ollama_base_url()
        headers = _ollama_headers()
        try:
            resp = _session.get(f"{base_url}/api/tags", headers=headers, timeout=5)
            resp.raise_for_status()
            models = [m.get("name") for m in resp.json().get("models", []) if m.get("name")]

            running_models: List[str] = []
            try:
                ps_resp = _session.get(f"{base_url}/api/ps", headers=headers, timeout=3)
                if ps_resp.ok:
                    running_models = [
                        m.get("name") for m in ps_resp.json().get("models", []) if m.get("name")
                    ]
            except Exception as ps_error:
                logger.debug("Ollama /api/ps check skipped: %s", ps_error)

            cached_snapshot = {
                "reachable": True,
                "models": models,
                "running_models": running_models,
            }
            with _status_lock:
                _cached_tags_and_ps = cached_snapshot
                _last_status_check = now
        except requests.exceptions.HTTPError as error:
            status_code = error.response.status_code if error.response is not None else 0
            if status_code in (401, 403):
                error_code = "auth_failed"
            elif status_code in (502, 503, 504):
                error_code = "tunnel_offline" if not _is_local_ollama_url(base_url) else "local_offline"
            else:
                error_code = "api_error"
            return {
                "reachable": False,
                "models": [],
                "running_models": [],
                "active_model": active_model,
                "embedding_model": embed_model,
                "model_available": False,
                "model_loaded": False,
                "embedding_available": False,
                "is_local_url": _is_local_ollama_url(base_url),
                "error_code": error_code,
                "error": str(error),
            }
        except requests.exceptions.Timeout as error:
            return {
                "reachable": False,
                "models": [],
                "running_models": [],
                "active_model": active_model,
                "embedding_model": embed_model,
                "model_available": False,
                "model_loaded": False,
                "embedding_available": False,
                "is_local_url": _is_local_ollama_url(base_url),
                "error_code": "timeout",
                "error": str(error),
            }
        except Exception as error:
            return {
                "reachable": False,
                "models": [],
                "running_models": [],
                "active_model": active_model,
                "embedding_model": embed_model,
                "model_available": False,
                "model_loaded": False,
                "embedding_available": False,
                "is_local_url": _is_local_ollama_url(base_url),
                "error_code": "tunnel_offline" if not _is_local_ollama_url(base_url) else "local_offline",
                "error": str(error),
            }

    models = list(cached_snapshot.get("models", []))
    running_models = list(cached_snapshot.get("running_models", []))
    base_url = _get_ollama_base_url()
    return {
        "reachable": True,
        "models": models,
        "running_models": running_models,
        "active_model": active_model,
        "embedding_model": embed_model,
        "model_available": _is_model_in_list(active_model, models),
        "model_loaded": _is_model_in_list(active_model, running_models),
        "embedding_available": _is_model_in_list(embed_model, models),
        "is_local_url": _is_local_ollama_url(base_url),
    }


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
            f"{_get_ollama_base_url()}/api/chat",
            headers=_ollama_headers(),
            json=payload,
            timeout=(OLLAMA_CONNECT_TIMEOUT, OLLAMA_READ_TIMEOUT),
        )
        response.raise_for_status()
        data = response.json()
        answer = _clean_answer(data.get("message", {}).get("content", ""))
        return answer or "KAIZEN received an empty response."
    except requests.exceptions.ConnectionError:
        logger.exception("Ollama connection failed")
        if not _is_local_ollama_url(_get_ollama_base_url()):
            return "KAIZEN cannot connect to Ollama (laptop or AI tunnel is offline)."
        return "KAIZEN cannot connect to Ollama."
    except requests.exceptions.Timeout:
        logger.exception("Ollama timeout")
        return "The response is taking longer than expected. Please try once more."
    except requests.exceptions.HTTPError as error:
        logger.exception("Ollama API error")
        status_code = error.response.status_code if error.response is not None else 0
        if status_code in (401, 403):
            return "KAIZEN could not authenticate with the remote Ollama tunnel."
        if status_code in (502, 503, 504) and not _is_local_ollama_url(_get_ollama_base_url()):
            return "KAIZEN cannot connect to Ollama (laptop or AI tunnel is offline)."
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
    num_ctx = min(int(SETTINGS.get("context_size", 2048)), 2048)

    payload = {
        "model": active_model,
        "messages": messages,
        "stream": True,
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

    try:
        with _session.post(
            f"{_get_ollama_base_url()}/api/chat",
            headers=_ollama_headers(),
            json=payload,
            stream=True,
            timeout=(OLLAMA_CONNECT_TIMEOUT, OLLAMA_READ_TIMEOUT),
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
        if not _is_local_ollama_url(_get_ollama_base_url()):
            yield "KAIZEN cannot connect to Ollama (laptop or AI tunnel is offline)."
        else:
            yield "KAIZEN cannot connect to Ollama."
    except requests.exceptions.Timeout:
        logger.exception("Ollama streaming timeout")
        yield "The response is taking longer than expected. Please try once more."
    except requests.exceptions.HTTPError as error:
        logger.exception("Ollama streaming API error")
        status_code = error.response.status_code if error.response is not None else 0
        if status_code in (401, 403):
            yield "KAIZEN could not authenticate with the remote Ollama tunnel."
        elif status_code in (502, 503, 504) and not _is_local_ollama_url(_get_ollama_base_url()):
            yield "KAIZEN cannot connect to Ollama (laptop or AI tunnel is offline)."
        else:
            yield "KAIZEN encountered an Ollama API error."
    except Exception:
        logger.exception("KAIZEN streaming error")
        yield "KAIZEN encountered an internal error."


def warmup_model() -> None:
    """Keep the configured Ollama model loaded in memory at server startup."""
    global _warmed_up
    base_url = _get_ollama_base_url()
    if is_deployed_server() and _is_local_ollama_url(base_url):
        return
    with _warmup_lock:
        if _warmed_up:
            return
        _warmed_up = True
    try:
        active_model = _get_active_model()
        _session.post(
            f"{base_url}/api/generate",
            headers=_ollama_headers(),
            json={"model": active_model, "prompt": "", "keep_alive": SETTINGS.get("keep_alive", "-1")},
            timeout=(OLLAMA_CONNECT_TIMEOUT, 30),
        )
    except Exception as error:
        logger.warning("Ollama warmup skipped: %s", error)




def get_ollama_status(
    force_refresh: bool = False,
    model: Optional[str] = None,
) -> Dict[str, object]:
    """Check whether Ollama is reachable and list installed/running models."""
    return check_ollama_connection(force_refresh=force_refresh, model=model)
