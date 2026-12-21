"""Conversation-scoped chat history persistence and context window management."""

import logging
import threading
from typing import Dict, List, Optional

from app.core.config import CHAT_HISTORY_LIMIT, SETTINGS
from app.core.database import supabase
from app.services.conversation_service import touch_conversation


logger = logging.getLogger("KAIZEN")

_history_lock = threading.Lock()
_conv_history_cache: Dict[str, List[Dict[str, str]]] = {}
_GLOBAL_KEY = "__global__"
_conv_col_supported: Optional[bool] = None
_owner_col_supported: Optional[bool] = None


def _has_conversation_id_column() -> bool:
    global _conv_col_supported
    if _conv_col_supported is not None:
        return _conv_col_supported
    try:
        supabase.table("chat_history").select("conversation_id").limit(1).execute()
        _conv_col_supported = True
    except Exception:
        _conv_col_supported = False
    return _conv_col_supported


def _has_owner_id_column() -> bool:
    global _owner_col_supported
    if _owner_col_supported is not None:
        return _owner_col_supported
    try:
        supabase.table("chat_history").select("owner_id").limit(1).execute()
        _owner_col_supported = True
    except Exception:
        _owner_col_supported = False
    return _owner_col_supported


def _cache_key(conversation_id: Optional[str], owner_id: Optional[str] = None) -> str:
    return f"{owner_id or '__anon__'}:{conversation_id or _GLOBAL_KEY}"


def _append_cache(
    entries: List[Dict[str, str]],
    conversation_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> None:
    key = _cache_key(conversation_id, owner_id)
    with _history_lock:
        if key not in _conv_history_cache:
            _conv_history_cache[key] = []
        _conv_history_cache[key].extend(entries)
        if len(_conv_history_cache[key]) > 100:
            del _conv_history_cache[key][:-100]


def save_chat(role: str, message: str, conversation_id: Optional[str] = None, owner_id: Optional[str] = None) -> bool:
    if not SETTINGS["history_enabled"]:
        return False
    _append_cache([{"role": role, "message": message}], conversation_id=conversation_id, owner_id=owner_id)
    row = {"role": role, "message": message}
    if owner_id and _has_owner_id_column():
        row["owner_id"] = owner_id
    if conversation_id and _has_conversation_id_column():
        touch_conversation(conversation_id, first_message=message if role == "user" else None)
        row["conversation_id"] = conversation_id
    elif conversation_id:
        touch_conversation(conversation_id, first_message=message if role == "user" else None)
    try:
        supabase.table("chat_history").insert(row).execute()
        return True
    except Exception as error:
        logger.error("Chat save error: %s", error)
        return False


def save_chat_pair(
    user_message: str,
    assistant_message: str,
    conversation_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> bool:
    """Persist a user+assistant turn in one batch insert and update cache immediately."""
    if not SETTINGS["history_enabled"]:
        return False
    _append_cache(
        [
            {"role": "user", "message": user_message},
            {"role": "assistant", "message": assistant_message},
        ],
        conversation_id=conversation_id,
        owner_id=owner_id,
    )
    if conversation_id:
        touch_conversation(conversation_id, first_message=user_message)

    rows = [
        {"role": "user", "message": user_message},
        {"role": "assistant", "message": assistant_message},
    ]
    if conversation_id and _has_conversation_id_column():
        for row in rows:
            row["conversation_id"] = conversation_id
    if owner_id and _has_owner_id_column():
        for row in rows:
            row["owner_id"] = owner_id

    try:
        supabase.table("chat_history").insert(rows).execute()
        return True
    except Exception as error:
        logger.error("Chat batch save error: %s", error)
        return False


def get_chat_history(
    limit: int = CHAT_HISTORY_LIMIT,
    conversation_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Return chronological messages scoped to conversation_id when provided."""
    if not SETTINGS["history_enabled"]:
        return []

    key = _cache_key(conversation_id, owner_id)
    with _history_lock:
        if key in _conv_history_cache:
            return list(_conv_history_cache[key][-limit:])

    # When conversation_id or owner_id is requested and DB does not have the column yet,
    # never pull unrelated legacy global messages into a user's session.
    if (conversation_id and not _has_conversation_id_column()) or (owner_id and not _has_owner_id_column()):
        with _history_lock:
            _conv_history_cache.setdefault(key, [])
        return []

    try:
        query = supabase.table("chat_history").select("id, role, message, created_at")
        if owner_id and _has_owner_id_column():
            query = query.eq("owner_id", owner_id)
        if conversation_id and _has_conversation_id_column():
            query = query.eq("conversation_id", conversation_id)
        response = query.order("id", desc=True).limit(limit).execute()
        history = response.data or []
        history.reverse()
        with _history_lock:
            _conv_history_cache[key] = list(history)
        return history
    except Exception as error:
        logger.error("Chat history error: %s", error)
        return []


def clear_history_cache(conversation_id: Optional[str] = None) -> None:
    with _history_lock:
        if conversation_id:
            suffix = f":{conversation_id}"
            for k in [key for key in _conv_history_cache if key.endswith(suffix)]:
                _conv_history_cache.pop(k, None)
        else:
            _conv_history_cache.clear()


