"""Response validation helpers for KAIZEN AI outputs."""

import re
from difflib import SequenceMatcher
from typing import Dict, List

from app.services.ollama_service import SERVICE_ERROR_MESSAGES


JAPANESE_CHAR_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")
PROMPT_LEAK_RE = re.compile(
    r"^(?:SAVED MEMORIES|RECENT CONVERSATION|CURRENT USER QUESTION|USER MEMORIES|IDENTITY RULES|RESPONSE RULES|Rules:|System Prompt)\s*:?",
    re.IGNORECASE | re.MULTILINE,
)


def is_service_error(answer: str) -> bool:
    """Return True when the model layer returned a transport or runtime error string."""
    return not answer or answer.strip() in SERVICE_ERROR_MESSAGES


def _normalize_for_similarity(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()


def is_repetitive_answer(candidate: str, history: List[Dict[str, str]], threshold: float = 0.94) -> bool:
    """Detect whether candidate repeats a recent assistant reply verbatim or nearly verbatim."""
    norm_candidate = _normalize_for_similarity(candidate)
    if len(norm_candidate) < 20:
        return False

    recent_assistant = [
        item.get("message", "")
        for item in (history or [])
        if item.get("role") == "assistant" and item.get("message")
    ][-3:]

    for prev in recent_assistant:
        norm_prev = _normalize_for_similarity(prev)
        if not norm_prev:
            continue
        if norm_candidate == norm_prev:
            return True
        if SequenceMatcher(None, norm_candidate, norm_prev).ratio() >= threshold:
            return True
    return False


def sanitize_response(answer: str, user_question: str) -> str:
    """Clean minor formatting/leakage artifacts without fabricating content."""
    cleaned = (answer or "").strip()
    if not cleaned:
        return ""

    if "japanese" not in user_question.lower() and not JAPANESE_CHAR_RE.search(user_question):
        cleaned = JAPANESE_CHAR_RE.sub("", cleaned)

    cleaned = PROMPT_LEAK_RE.sub("", cleaned).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def validate_response(answer: str, user_question: str, history: List[Dict[str, str]]) -> Dict[str, object]:
    """Validate an assistant reply and report whether regeneration is recommended."""
    if is_service_error(answer):
        return {
            "answer": answer or "KAIZEN received an empty response.",
            "valid": False,
            "reason": "service_error",
            "should_retry": False,
        }

    cleaned = sanitize_response(answer, user_question)
    if not cleaned:
        return {
            "answer": "I could not generate a clear response. Could you rephrase your question?",
            "valid": False,
            "reason": "empty_after_sanitization",
            "should_retry": True,
        }

    if is_repetitive_answer(cleaned, history):
        return {
            "answer": cleaned,
            "valid": False,
            "reason": "repetitive_response",
            "should_retry": True,
        }

    return {
        "answer": cleaned,
        "valid": True,
        "reason": "ok",
        "should_retry": False,
    }
