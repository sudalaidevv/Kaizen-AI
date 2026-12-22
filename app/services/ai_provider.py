"""Unified AI provider facade switching between local Ollama and cloud Gemini."""

import logging
import os
from typing import Dict, Iterator, List, Optional

from app.core.config import AI_PROVIDER, GEMINI_API_KEY
from app.services import gemini_service, ollama_service


logger = logging.getLogger("KAIZEN")

SERVICE_ERROR_MESSAGES = set(ollama_service.SERVICE_ERROR_MESSAGES) | set(
    gemini_service.GEMINI_ERROR_MESSAGES
)


def get_active_provider() -> str:
    """Resolve the active AI provider ('gemini' or 'ollama')."""
    configured = os.getenv("AI_PROVIDER", AI_PROVIDER).strip().lower()
    if configured == "gemini":
        return "gemini"
    if configured == "ollama":
        return "ollama"

    # Auto mode: use Gemini when GEMINI_API_KEY is configured and either running
    # on Render/cloud or local Ollama is not reachable.
    has_gemini_key = bool(os.getenv("GEMINI_API_KEY", GEMINI_API_KEY).strip())
    if has_gemini_key:
        if os.getenv("RENDER", "").strip():
            return "gemini"
        if not ollama_service.check_ollama_connection().get("reachable"):
            return "gemini"
    return "ollama"


def check_ai_connection(
    force_refresh: bool = False,
    model: Optional[str] = None,
) -> Dict[str, object]:
    """Check connectivity and model availability for the active AI provider."""
    provider = get_active_provider()
    is_cloud_env = bool(os.getenv("RENDER", "").strip())
    environment = "cloud" if is_cloud_env else "local"

    if provider == "gemini":
        status = gemini_service.check_gemini_connection(force_refresh=force_refresh)
        return {
            **status,
            "provider": "gemini",
            "environment": environment,
            "running_models": [status.get("active_model")] if status.get("model_available") else [],
            "model_loaded": bool(status.get("model_available")),
            "local_only_unreachable": False,
        }

    status = ollama_service.check_ollama_connection(force_refresh=force_refresh, model=model)
    local_only_unreachable = bool(
        is_cloud_env and not status.get("reachable") and status.get("is_local_url")
    )
    return {
        **status,
        "provider": "ollama",
        "environment": environment,
        "local_only_unreachable": local_only_unreachable,
    }


def get_ai_status(
    force_refresh: bool = False,
    model: Optional[str] = None,
) -> Dict[str, object]:
    """Alias for check_ai_connection."""
    return check_ai_connection(force_refresh=force_refresh, model=model)


def generate_chat(
    messages: List[Dict[str, str]],
    json_mode: bool = False,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> str:
    """Generate a non-streaming chat completion using the active AI provider."""
    if get_active_provider() == "gemini":
        return gemini_service.generate_chat(
            messages=messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
            request_id=request_id,
        )
    return ollama_service.generate_chat(
        messages=messages,
        json_mode=json_mode,
        max_tokens=max_tokens,
        temperature=temperature,
        request_id=request_id,
    )


def generate(
    prompt: str,
    json_mode: bool = False,
    max_tokens: Optional[int] = None,
    system_prompt: Optional[str] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> str:
    """Generate a single-prompt completion using the active AI provider."""
    if get_active_provider() == "gemini":
        return gemini_service.generate(
            prompt=prompt,
            json_mode=json_mode,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
            temperature=temperature,
            request_id=request_id,
        )
    return ollama_service.generate(
        prompt=prompt,
        json_mode=json_mode,
        max_tokens=max_tokens,
        system_prompt=system_prompt,
        temperature=temperature,
        request_id=request_id,
    )


def stream_chat(
    messages: List[Dict[str, str]],
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    request_id: Optional[str] = None,
) -> Iterator[str]:
    """Stream chat completion tokens using the active AI provider."""
    if get_active_provider() == "gemini":
        yield from gemini_service.stream_chat(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            request_id=request_id,
        )
        return
    yield from ollama_service.stream_chat(
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
        request_id=request_id,
    )


def warmup_model() -> None:
    """Warm up local Ollama when active; skip localhost warmup in Gemini mode."""
    provider = get_active_provider()
    if provider == "gemini":
        status = gemini_service.check_gemini_connection()
        logger.info(
            "Gemini AI provider active (model=%s, configured=%s); skipping local Ollama warmup.",
            status.get("active_model"),
            status.get("configured"),
        )
        return
    ollama_service.warmup_model()
