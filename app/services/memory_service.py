"""Categorized long-term memory persistence, relevance retrieval, and extraction."""

import json
import logging
import re
import threading
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.core.config import MEMORY_LIMIT, MEMORY_MAX_TOKENS, SETTINGS
from app.core.database import supabase
from app.services.ai_provider import generate
from app.utils.language_utils import contains_memory_intent


logger = logging.getLogger("KAIZEN")

MEMORY_CATEGORIES = (
    "identity",
    "preference",
    "instruction",
    "project",
    "learning",
    "summary",
    "frequent",
    "general",
)

_SENSITIVE_PATTERN = re.compile(
    r"\b(password|passwd|api[_\s-]?key|secret|token|otp|pin|cvv|credit\s*card|aadhaar|ssn)\b",
    re.IGNORECASE,
)

_MEMORY_CACHE_TTL_SECONDS = 30.0
_memory_cache_lock = threading.Lock()
_memory_cache: Dict[str, Dict[str, object]] = {}
_category_cols_supported: Optional[bool] = None
_owner_col_supported: Optional[bool] = None


def _has_category_columns() -> bool:
    global _category_cols_supported
    if _category_cols_supported is not None:
        return _category_cols_supported
    try:
        supabase.table("kaizen_memory").select("category, importance, source").limit(1).execute()
        _category_cols_supported = True
    except Exception:
        _category_cols_supported = False
    return _category_cols_supported


def _has_owner_id_column() -> bool:
    global _owner_col_supported
    if _owner_col_supported is not None:
        return _owner_col_supported
    try:
        supabase.table("kaizen_memory").select("owner_id").limit(1).execute()
        _owner_col_supported = True
    except Exception:
        _owner_col_supported = False
    return _owner_col_supported


def _cache_scope(owner_id: Optional[str]) -> str:
    return owner_id or "__global__"


def _invalidate_memory_cache(owner_id: Optional[str] = None) -> None:
    with _memory_cache_lock:
        if owner_id is None:
            _memory_cache.clear()
        else:
            _memory_cache.pop(_cache_scope(owner_id), None)


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_category(category: Optional[str]) -> str:
    val = (category or "general").strip().lower()
    return val if val in MEMORY_CATEGORIES else "general"


def save_memory(
    memory_key: str,
    memory_value: str,
    category: str = "general",
    importance: int = 3,
    source: str = "user",
    owner_id: Optional[str] = None,
) -> bool:
    try:
        key = re.sub(r"\s+", "_", memory_key.strip().lower())
        value = memory_value.strip()
        if not key or not value or _SENSITIVE_PATTERN.search(f"{key} {value}"):
            return False

        if owner_id and not _has_owner_id_column():
            logger.warning("Cannot save scoped memory: kaizen_memory.owner_id column is missing.")
            return False

        # Avoid redundant writes if identical key+value is already cached for this owner.
        existing = next(
            (m for m in get_memories(limit=50, owner_id=owner_id) if m.get("memory_key") == key),
            None,
        )
        cat = _normalize_category(category)
        if existing and existing.get("memory_value") == value and existing.get("category", "general") == cat:
            return True

        payload: Dict[str, object] = {
            "memory_key": key,
            "memory_value": value,
            "updated_at": _timestamp(),
        }
        if owner_id and _has_owner_id_column():
            payload["owner_id"] = owner_id
        if _has_category_columns():
            payload["category"] = cat
            payload["importance"] = max(1, min(5, int(importance)))
            payload["source"] = source

        if owner_id and _has_owner_id_column():
            if existing:
                (
                    supabase.table("kaizen_memory")
                    .update(payload)
                    .eq("memory_key", key)
                    .eq("owner_id", owner_id)
                    .execute()
                )
            else:
                supabase.table("kaizen_memory").insert(payload).execute()
        else:
            supabase.table("kaizen_memory").upsert(payload, on_conflict="memory_key").execute()
        _invalidate_memory_cache(owner_id)
        return True
    except Exception as error:
        logger.error("Memory save error: %s", error)
        return False


def get_memories(
    limit: int = 50,
    category: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> List[Dict[str, object]]:
    if owner_id and not _has_owner_id_column():
        return []

    scope = _cache_scope(owner_id)
    now = time.monotonic()
    with _memory_cache_lock:
        entry = _memory_cache.get(scope)
        cached = entry.get("data") if entry else None
        if (
            category is None
            and limit >= 50
            and cached is not None
            and entry is not None
            and now < float(entry["expires_at"])
        ):
            return list(cached)  # type: ignore[arg-type]

    try:
        cols = "memory_key, memory_value, category, importance, source, updated_at"
        query = supabase.table("kaizen_memory").select(cols)
        if owner_id and _has_owner_id_column():
            query = query.eq("owner_id", owner_id)
        if category:
            query = query.eq("category", _normalize_category(category))
        try:
            response = query.order("id", desc=True).limit(limit).execute()
        except Exception:
            fallback_cols = "memory_key, memory_value, updated_at"
            query = supabase.table("kaizen_memory").select(fallback_cols)
            if owner_id and _has_owner_id_column():
                query = query.eq("owner_id", owner_id)
            response = query.order("id", desc=True).limit(limit).execute()
        data = response.data or []
        for item in data:
            item.setdefault("category", "identity" if item.get("memory_key") == "name" else "general")
            item.setdefault("importance", 5 if item.get("memory_key") == "name" else 3)

        if category is None and limit >= 50:
            with _memory_cache_lock:
                _memory_cache[scope] = {
                    "data": list(data),
                    "expires_at": time.monotonic() + _MEMORY_CACHE_TTL_SECONDS,
                }
        return data
    except Exception as error:
        logger.error("Memory retrieval error: %s", error)
        return []


def get_relevant_memories(
    query: str,
    limit: int = MEMORY_LIMIT,
    owner_id: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Return core identity/instruction memories plus query-relevant long-term memories."""
    all_memories = get_memories(limit=50, owner_id=owner_id)
    if not all_memories:
        return []

    query_tokens = set(re.findall(r"[a-zA-Z0-9\u0B80-\u0BFF]{2,}", (query or "").lower()))
    scored = []
    for item in all_memories:
        key = str(item.get("memory_key", ""))
        val = str(item.get("memory_value", ""))
        cat = str(item.get("category", "general"))
        importance = int(item.get("importance", 3))
        item_tokens = set(re.findall(r"[a-zA-Z0-9\u0B80-\u0BFF]{2,}", f"{key} {val}".lower()))
        overlap = len(query_tokens & item_tokens)

        score = overlap * 3 + importance
        if cat == "identity" or key == "name":
            score += 10
        elif cat == "instruction":
            score += 6
        elif cat in ("preference", "project"):
            score += 2
        scored.append((score, item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:limit]]


def update_memory(
    memory_key: str,
    new_value: str,
    category: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> bool:
    try:
        if owner_id and not _has_owner_id_column():
            return False
        value = new_value.strip()
        if not value or _SENSITIVE_PATTERN.search(value):
            return False
        updates: Dict[str, object] = {"memory_value": value, "updated_at": _timestamp()}
        if category and _has_category_columns():
            updates["category"] = _normalize_category(category)
        query = (
            supabase.table("kaizen_memory")
            .update(updates)
            .eq("memory_key", memory_key.strip().lower())
        )
        if owner_id and _has_owner_id_column():
            query = query.eq("owner_id", owner_id)
        response = query.execute()
        if response.data:
            _invalidate_memory_cache(owner_id)
        return bool(response.data)
    except Exception as error:
        logger.error("Memory update error: %s", error)
        return False


def delete_memory(memory_key: str, owner_id: Optional[str] = None) -> bool:
    try:
        if owner_id and not _has_owner_id_column():
            return False
        query = (
            supabase.table("kaizen_memory")
            .delete()
            .eq("memory_key", memory_key.strip().lower())
        )
        if owner_id and _has_owner_id_column():
            query = query.eq("owner_id", owner_id)
        response = query.execute()
        if response.data:
            _invalidate_memory_cache(owner_id)
        return bool(response.data)
    except Exception as error:
        logger.error("Memory delete error: %s", error)
        return False


def extract_memories(user_message: str, owner_id: Optional[str] = None) -> None:
    if not SETTINGS.get("memory_enabled", True):
        return
    text = (user_message or "").strip()
    if not text or text.endswith("?") or _SENSITIVE_PATTERN.search(text):
        return
    if not contains_memory_intent(text):
        return

    name_patterns = (
        r"^\s*(?:my\s+name\s+is|call\s+me)\s+(.+?)\s*[.!?]*\s*$",
        r"^\s*en\s+(?:peru|peyar)\s+(.+?)\s*[.!?]*\s*$",
        r"^\s*என்\s+பெயர்\s+(.+?)\s*[.!?]*\s*$",
    )
    for pattern in name_patterns:
        match = re.match(pattern, text, flags=re.IGNORECASE)
        if match:
            name = re.sub(r"[.!?,]+$", "", match.group(1)).strip()
            if name and len(name) <= 100:
                save_memory("name", name, category="identity", importance=5, source="auto", owner_id=owner_id)
            return

    prompt = f"""Extract ONLY lasting user facts explicitly stated below.
Categories: identity, preference, instruction, project, learning, frequent, general.
Never save passwords, secrets, tokens, or questions.
Return JSON only: {{"memories": [{{"memory_key": "short_key", "memory_value": "value", "category": "category"}}]}}
If none: {{"memories": []}}

USER MESSAGE:
{text}
"""
    try:
        result = generate(prompt, json_mode=True, max_tokens=MEMORY_MAX_TOKENS, temperature=0.1)
        start, end = result.find("{"), result.rfind("}")
        if start == -1 or end == -1:
            return
        data = json.loads(result[start:end + 1])
        for item in data.get("memories", []):
            key = item.get("memory_key")
            val = item.get("memory_value")
            cat = item.get("category", "general")
            if key and val:
                save_memory(str(key), str(val), category=str(cat), source="auto", owner_id=owner_id)
    except Exception as error:
        logger.error("Memory extraction error: %s", error)
