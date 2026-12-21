"""Google Gemini REST API service for KAIZEN cloud AI and embeddings."""

import json
import logging
import os
import re
import threading
import time
from typing import Dict, Iterator, List, Optional, Tuple

import requests

from app.core.config import (
    EMBEDDING_DIMENSIONS,
    GEMINI_API_KEY,
    GEMINI_EMBED_MODEL,
    GEMINI_MODEL,
    SETTINGS,
)


logger = logging.getLogger("KAIZEN")

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_session = requests.Session()
_status_lock = threading.Lock()
_last_status_check = 0.0
_cached_status: Optional[Dict[str, object]] = None
_STATUS_CACHE_TTL = 60.0

GEMINI_ERROR_MESSAGES = {
    "KAIZEN received an empty response.",
    "Gemini API key is not configured.",
    "Gemini API authentication failed. Please check GEMINI_API_KEY.",
    "Gemini API rate limit reached. Please wait a moment and try again.",
    "Configured Gemini model is unavailable or unsupported.",
    "The response is taking longer than expected. Please try once more.",
    "KAIZEN cannot connect to the Gemini API.",
    "KAIZEN encountered a Gemini API error.",
}


def _api_key() -> str:
    return os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip()


def _active_model() -> str:
    return os.getenv("GEMINI_MODEL", GEMINI_MODEL).strip() or "gemini-3.8-flash"


def _active_embed_model() -> str:
    return os.getenv("GEMINI_EMBED_MODEL", GEMINI_EMBED_MODEL).strip() or "gemini-embedding-001"


def _headers() -> Dict[str, str]:
    return {
        "Content-Type": "application/json",
        "x-goog-api-key": _api_key(),
    }


def _clean_answer(answer: str) -> str:
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL | re.IGNORECASE).strip()
    answer = re.sub(
        r"^(?:\*{0,2}\s*KAIZEN\s*\*{0,2}\s*:?[ \t]*\r?\n?)+",
        "",
        answer,
        flags=re.I,
    ).strip()
    return re.sub(r"\n{3,}", "\n\n", answer).strip()


def _convert_messages(messages: List[Dict[str, str]]) -> Tuple[Optional[str], List[Dict[str, object]]]:
    """Convert OpenAI/Ollama-style chat messages to Gemini system_instruction + contents."""
    system_parts: List[str] = []
    contents: List[Dict[str, object]] = []

    for msg in messages:
        role = (msg.get("role") or "").strip().lower()
        text = (msg.get("content") or "").strip()
        if not text:
            continue
        if role == "system":
            system_parts.append(text)
            continue
        gemini_role = "model" if role == "assistant" else "user"
        if contents and contents[-1]["role"] == gemini_role:
            parts = contents[-1]["parts"]
            if isinstance(parts, list) and parts:
                parts[0]["text"] = f"{parts[0]['text']}\n\n{text}"
        else:
            contents.append({"role": gemini_role, "parts": [{"text": text}]})

    if not contents:
        contents.append({"role": "user", "parts": [{"text": "Hello"}]})
    elif contents[0]["role"] == "model":
        contents.insert(0, {"role": "user", "parts": [{"text": "Continue."}]})

    system_text = "\n\n".join(system_parts).strip() or None
    return system_text, contents


def _build_payload(
    messages: List[Dict[str, str]],
    json_mode: bool = False,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
) -> Dict[str, object]:
    system_text, contents = _convert_messages(messages)
    gen_config: Dict[str, object] = {
        "temperature": float(SETTINGS.get("temperature", 0.25) if temperature is None else temperature),
        "maxOutputTokens": int(max_tokens or SETTINGS.get("max_tokens", 256)),
    }
    if json_mode:
        gen_config["responseMimeType"] = "application/json"

    payload: Dict[str, object] = {
        "contents": contents,
        "generationConfig": gen_config,
    }
    if system_text:
        payload["system_instruction"] = {"parts": [{"text": system_text}]}
    return payload


def _http_error_message(status_code: int) -> str:
    if status_code in (401, 403):
        return "Gemini API authentication failed. Please check GEMINI_API_KEY."
    if status_code == 404:
        return "Configured Gemini model is unavailable or unsupported."
    if status_code == 429:
        return "Gemini API rate limit reached. Please wait a moment and try again."
    return "KAIZEN encountered a Gemini API error."


def check_gemini_connection(force_refresh: bool = False) -> Dict[str, object]:
    """Check whether Gemini API is configured and reachable."""
    global _last_status_check, _cached_status
    key = _api_key()
    model = _active_model()
    embed_model = _active_embed_model()

    if not key:
        return {
            "reachable": False,
            "configured": False,
            "models": [],
            "active_model": model,
            "embedding_model": embed_model,
            "model_available": False,
            "embedding_available": False,
            "error": "GEMINI_API_KEY is not set",
        }

    now = time.monotonic()
    with _status_lock:
        if not force_refresh and _cached_status is not None and now - _last_status_check < _STATUS_CACHE_TTL:
            return dict(_cached_status)

    try:
        resp = _session.get(
            f"{_GEMINI_BASE_URL}/models",
            headers={"x-goog-api-key": key},
            params={"pageSize": 50},
            timeout=(4, 10),
        )
        resp.raise_for_status()
        raw_models = resp.json().get("models", [])
        names = [
            str(m.get("name", "")).removeprefix("models/")
            for m in raw_models
            if m.get("name")
        ]
        result = {
            "reachable": True,
            "configured": True,
            "models": names,
            "active_model": model,
            "embedding_model": embed_model,
            "model_available": (model in names) if names else True,
            "embedding_available": (embed_model in names) if names else True,
        }
        with _status_lock:
            _cached_status = result
            _last_status_check = now
        return dict(result)
    except Exception as error:
        logger.warning("Gemini status check failed: %s", type(error).__name__)
        return {
            "reachable": False,
            "configured": True,
            "models": [],
            "active_model": model,
            "embedding_model": embed_model,
            "model_available": False,
            "embedding_available": False,
            "error": str(error),
        }


def generate_chat(
    messages: List[Dict[str, str]],
    json_mode: bool = False,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> str:
    """Generate one non-streaming response from the Google Gemini API."""
    if not _api_key():
        return "Gemini API key is not configured."

    model = _active_model()
    payload = _build_payload(
        messages=messages,
        json_mode=json_mode,
        max_tokens=max_tokens,
        temperature=temperature,
    )

    try:
        resp = _session.post(
            f"{_GEMINI_BASE_URL}/models/{model}:generateContent",
            headers=_headers(),
            json=payload,
            timeout=(5, 60),
        )
        if not resp.ok:
            logger.error("Gemini generateContent HTTP %s for model %s", resp.status_code, model)
            return _http_error_message(resp.status_code)

        data = resp.json()
        candidates = data.get("candidates") or []
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
        cleaned = _clean_answer(text)
        return cleaned or "KAIZEN received an empty response."
    except requests.exceptions.Timeout:
        logger.exception("Gemini API timeout")
        return "The response is taking longer than expected. Please try once more."
    except requests.exceptions.ConnectionError:
        logger.exception("Gemini API connection failed")
        return "KAIZEN cannot connect to the Gemini API."
    except Exception:
        logger.exception("Gemini generation error")
        return "KAIZEN encountered a Gemini API error."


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
    """Stream response chunks from Gemini streamGenerateContent?alt=sse."""
    if not _api_key():
        yield "Gemini API key is not configured."
        return

    model = _active_model()
    payload = _build_payload(
        messages=messages,
        json_mode=False,
        max_tokens=max_tokens,
        temperature=temperature,
    )

    try:
        with _session.post(
            f"{_GEMINI_BASE_URL}/models/{model}:streamGenerateContent",
            params={"alt": "sse"},
            headers=_headers(),
            json=payload,
            stream=True,
            timeout=(5, 60),
        ) as resp:
            if not resp.ok:
                logger.error("Gemini streamGenerateContent HTTP %s for model %s", resp.status_code, model)
                yield _http_error_message(resp.status_code)
                return

            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                json_str = raw_line[5:].strip()
                if not json_str or json_str == "[DONE]":
                    continue
                try:
                    chunk = json.loads(json_str)
                except json.JSONDecodeError:
                    continue
                candidates = chunk.get("candidates") or []
                if not candidates:
                    continue
                parts = candidates[0].get("content", {}).get("parts", [])
                for part in parts:
                    if isinstance(part, dict):
                        token = part.get("text", "")
                        if token:
                            yield token
    except requests.exceptions.Timeout:
        logger.exception("Gemini streaming timeout")
        yield "The response is taking longer than expected. Please try once more."
    except requests.exceptions.ConnectionError:
        logger.exception("Gemini streaming connection failed")
        yield "KAIZEN cannot connect to the Gemini API."
    except Exception:
        logger.exception("Gemini streaming error")
        yield "KAIZEN encountered a Gemini API error."


def generate_embeddings(
    texts: List[str],
    output_dimensionality: int = EMBEDDING_DIMENSIONS,
) -> Optional[List[List[float]]]:
    """Generate fixed-dimension embeddings via Gemini batchEmbedContents."""
    if not texts:
        return []
    key = _api_key()
    if not key:
        return None

    embed_model = _active_embed_model()
    model_resource = f"models/{embed_model}" if not embed_model.startswith("models/") else embed_model
    vectors: List[List[float]] = []

    try:
        # Gemini batchEmbedContents accepts up to 100 requests per call.
        for start in range(0, len(texts), 100):
            batch = texts[start:start + 100]
            payload = {
                "requests": [
                    {
                        "model": model_resource,
                        "content": {"parts": [{"text": text}]},
                        "outputDimensionality": output_dimensionality,
                    }
                    for text in batch
                ]
            }
            resp = _session.post(
                f"{_GEMINI_BASE_URL}/{model_resource}:batchEmbedContents",
                headers=_headers(),
                json=payload,
                timeout=(5, 45),
            )
            resp.raise_for_status()
            embeddings = resp.json().get("embeddings") or []
            if len(embeddings) != len(batch):
                return None
            for item in embeddings:
                values = item.get("values")
                if not values:
                    return None
                vectors.append(values)
        return vectors
    except Exception as error:
        logger.warning("Gemini embedding generation unavailable (%s): %s", embed_model, error)
        return None
