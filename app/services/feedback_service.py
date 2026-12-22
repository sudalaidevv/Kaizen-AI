"""User feedback storage, retrieval hints, and evaluation metrics."""

import logging
import re
import threading
from collections import Counter
from difflib import SequenceMatcher
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.core.database import supabase


logger = logging.getLogger("KAIZEN")

VALID_RATINGS = {"correct", "incorrect"}
VALID_FAILURE_CATEGORIES = {
    "incorrect",
    "repeated",
    "context",
    "memory",
    "rag",
    "api",
    "tool",
}

_feedback_lock = threading.Lock()
_fallback_feedback: List[Dict[str, object]] = []
_feedback_schema_supported: Optional[bool] = None
_feedback_owner_col_supported: Optional[bool] = None


def is_feedback_schema_ready() -> bool:
    global _feedback_schema_supported
    if _feedback_schema_supported is not None:
        return _feedback_schema_supported
    try:
        supabase.table("kaizen_feedback").select("id").limit(1).execute()
        _feedback_schema_supported = True
    except Exception:
        _feedback_schema_supported = False
    return _feedback_schema_supported


def submit_feedback(
    question: str,
    answer: str,
    rating: str,
    correction: Optional[str] = None,
    failure_category: Optional[str] = None,
    conversation_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> Dict[str, object]:
    """Store user evaluation of a KAIZEN answer (does NOT claim model retraining)."""
    global _feedback_owner_col_supported
    clean_rating = rating.strip().lower()
    if clean_rating not in VALID_RATINGS:
        raise ValueError("Rating must be 'correct' or 'incorrect'.")

    cat = (failure_category or ("incorrect" if clean_rating == "incorrect" else "")).strip().lower() or None
    if cat and cat not in VALID_FAILURE_CATEGORIES:
        cat = "incorrect"

    record: Dict[str, object] = {
        "question": question.strip(),
        "answer": answer.strip(),
        "rating": clean_rating,
        "correction": (correction or "").strip() or None,
        "failure_category": cat,
        "conversation_id": conversation_id,
        "owner_id": owner_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    storage = "local_fallback"
    if is_feedback_schema_ready():
        try:
            payload = dict(record)
            if _feedback_owner_col_supported is False or owner_id is None:
                payload.pop("owner_id", None)
            res = supabase.table("kaizen_feedback").insert(payload).execute()
            if "owner_id" in payload:
                _feedback_owner_col_supported = True
            if res.data:
                record = res.data[0]
            storage = "supabase"
        except Exception as error:
            if owner_id is not None and _feedback_owner_col_supported is not False:
                _feedback_owner_col_supported = False
                try:
                    payload = dict(record)
                    payload.pop("owner_id", None)
                    res = supabase.table("kaizen_feedback").insert(payload).execute()
                    if res.data:
                        record = res.data[0]
                    storage = "supabase"
                except Exception as inner_error:
                    logger.warning("Feedback DB save failed, storing locally: %s", inner_error)
            else:
                logger.warning("Feedback DB save failed, storing locally: %s", error)

    if storage == "local_fallback":
        with _feedback_lock:
            record["id"] = len(_fallback_feedback) + 1
            _fallback_feedback.insert(0, record)
            del _fallback_feedback[200:]

    return {"status": "success", "feedback": record, "storage": storage}


def get_feedback_list(limit: int = 50, owner_id: Optional[str] = None) -> List[Dict[str, object]]:
    if is_feedback_schema_ready():
        try:
            query = supabase.table("kaizen_feedback").select("*")
            if owner_id is not None and _feedback_owner_col_supported is not False:
                query = query.eq("owner_id", owner_id)
            res = query.order("id", desc=True).limit(limit).execute()
            return res.data or []
        except Exception as error:
            logger.warning("Feedback DB list failed: %s", error)

    with _feedback_lock:
        if owner_id is None:
            return list(_fallback_feedback[:limit])
        return [item for item in _fallback_feedback if item.get("owner_id") == owner_id][:limit]


def get_relevant_feedback(query: str, limit: int = 2) -> List[Dict[str, object]]:
    """Retrieve relevant user corrections to avoid repeating past mistakes."""
    normalized_query = re.sub(r"\s+", " ", (query or "").strip().lower())
    q_tokens = set(re.findall(r"[a-zA-Z0-9\u0B80-\u0BFF]{3,}", normalized_query))
    if not q_tokens:
        return []

    items = get_feedback_list(limit=60)
    matches = []
    for item in items:
        if item.get("rating") != "incorrect" or not item.get("correction"):
            continue
        past_question = re.sub(r"\s+", " ", str(item.get("question", "")).strip().lower())
        item_tokens = set(re.findall(r"[a-zA-Z0-9\u0B80-\u0BFF]{3,}", past_question))
        overlap = len(q_tokens & item_tokens)
        similarity = SequenceMatcher(None, normalized_query, past_question).ratio()
        contains_similarity = (
            len(normalized_query) >= 8
            and len(past_question) >= 8
            and (normalized_query in past_question or past_question in normalized_query)
        )
        if overlap >= 2 or (len(q_tokens) == 1 and overlap == 1) or similarity >= 0.72 or contains_similarity:
            score = overlap * 4 + similarity
            if contains_similarity:
                score += 3
            matches.append((score, item))

    matches.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in matches[:limit]]


def get_evaluation_summary(owner_id: Optional[str] = None) -> Dict[str, object]:
    """Compute live quality metrics and failure category breakdown."""
    items = get_feedback_list(limit=200, owner_id=owner_id)
    total = len(items)
    correct = sum(1 for item in items if item.get("rating") == "correct")
    incorrect = sum(1 for item in items if item.get("rating") == "incorrect")
    breakdown = Counter(
        str(item.get("failure_category"))
        for item in items
        if item.get("rating") == "incorrect" and item.get("failure_category")
    )
    accuracy = round((correct / total) * 100, 1) if total > 0 else None
    return {
        "total_evaluated": total,
        "correct_count": correct,
        "incorrect_count": incorrect,
        "accuracy_percent": accuracy,
        "failure_breakdown": dict(breakdown),
        "schema_ready": is_feedback_schema_ready(),
    }
