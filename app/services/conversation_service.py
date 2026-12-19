"""Conversation session management and summarization for KAIZEN."""

import logging
import threading
from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import uuid4

from app.core.database import supabase
from app.services.ollama_service import SERVICE_ERROR_MESSAGES, generate


logger = logging.getLogger("KAIZEN")

_conv_lock = threading.Lock()
_fallback_conversations: Dict[str, Dict[str, str]] = {}
_schema_supported: Optional[bool] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_conversation_schema_ready() -> bool:
    global _schema_supported
    if _schema_supported is not None:
        return _schema_supported
    try:
        supabase.table("conversations").select("id").limit(1).execute()
        _schema_supported = True
    except Exception:
        _schema_supported = False
    return _schema_supported


def _default_title_from_text(text: str) -> str:
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return "New Conversation"
    return (cleaned[:48] + "...") if len(cleaned) > 48 else cleaned


def create_conversation(title: Optional[str] = None, owner_id: Optional[str] = None) -> Dict[str, str]:
    """Create a new conversation session in Supabase (or in-memory fallback)."""
    conv_id = str(uuid4())
    now = _now_iso()
    record = {
        "id": conv_id,
        "title": _default_title_from_text(title or "New Conversation"),
        "summary": "",
        "created_at": now,
        "updated_at": now,
    }
    if owner_id:
        record["owner_id"] = owner_id
    if is_conversation_schema_ready():
        try:
            res = supabase.table("conversations").insert(record).execute()
            if res.data:
                return res.data[0]
        except Exception as error:
            logger.warning("Conversation DB create failed, using local fallback: %s", error)

    with _conv_lock:
        _fallback_conversations[conv_id] = record
    return record


def list_conversations(limit: int = 30, owner_id: Optional[str] = None) -> List[Dict[str, str]]:
    """Return recent conversations sorted by updated_at descending."""
    if is_conversation_schema_ready():
        try:
            query = supabase.table("conversations").select("id, title, summary, created_at, updated_at, owner_id")
            if owner_id:
                query = query.eq("owner_id", owner_id)
            res = query.order("updated_at", desc=True).limit(limit).execute()
            return res.data or []
        except Exception as error:
            logger.warning("Conversation DB owner list failed, trying legacy list: %s", error)
            try:
                res = (
                    supabase.table("conversations")
                    .select("id, title, summary, created_at, updated_at")
                    .order("updated_at", desc=True)
                    .limit(limit)
                    .execute()
                )
                return [] if owner_id else (res.data or [])
            except Exception:
                pass

    with _conv_lock:
        items = [
            item for item in _fallback_conversations.values()
            if not owner_id or item.get("owner_id") == owner_id
        ]
    items.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
    return items[:limit]


def get_conversation(conversation_id: str, owner_id: Optional[str] = None) -> Optional[Dict[str, str]]:
    if not conversation_id:
        return None
    if is_conversation_schema_ready():
        try:
            res = (
                supabase.table("conversations")
                .select("id, title, summary, created_at, updated_at, owner_id")
                .eq("id", conversation_id)
                .limit(1)
                .execute()
            )
            if res.data:
                record = res.data[0]
                if owner_id and record.get("owner_id") not in (None, owner_id):
                    return None
                return record
        except Exception as error:
            logger.warning("Conversation fetch failed: %s", error)

    with _conv_lock:
        record = _fallback_conversations.get(conversation_id)
        if record and owner_id and record.get("owner_id") not in (None, owner_id):
            return None
        return record


def touch_conversation(conversation_id: str, first_message: Optional[str] = None) -> None:
    """Update conversation updated_at and auto-title if still 'New Conversation'."""
    if not conversation_id:
        return
    existing = get_conversation(conversation_id)
    updates: Dict[str, str] = {"updated_at": _now_iso()}
    if first_message and existing and existing.get("title") == "New Conversation":
        updates["title"] = _default_title_from_text(first_message)

    if is_conversation_schema_ready():
        try:
            if existing is None:
                create_data = {
                    "id": conversation_id,
                    "title": _default_title_from_text(first_message or "New Conversation"),
                    "summary": "",
                    "created_at": updates["updated_at"],
                    "updated_at": updates["updated_at"],
                }
                supabase.table("conversations").upsert(create_data, on_conflict="id").execute()
            else:
                supabase.table("conversations").update(updates).eq("id", conversation_id).execute()
            return
        except Exception as error:
            logger.warning("Conversation touch DB failed: %s", error)

    with _conv_lock:
        if conversation_id not in _fallback_conversations:
            _fallback_conversations[conversation_id] = {
                "id": conversation_id,
                "title": _default_title_from_text(first_message or "New Conversation"),
                "summary": "",
                "created_at": updates["updated_at"],
                "updated_at": updates["updated_at"],
            }
        else:
            _fallback_conversations[conversation_id].update(updates)


def rename_conversation(conversation_id: str, title: str, owner_id: Optional[str] = None) -> Optional[Dict[str, str]]:
    clean_title = _default_title_from_text(title)
    if is_conversation_schema_ready():
        try:
            query = supabase.table("conversations").update({"title": clean_title, "updated_at": _now_iso()}).eq("id", conversation_id)
            if owner_id:
                query = query.eq("owner_id", owner_id)
            res = query.execute()
            if res.data:
                return res.data[0]
        except Exception as error:
            logger.warning("Conversation rename DB failed: %s", error)

    with _conv_lock:
        if conversation_id in _fallback_conversations:
            existing = _fallback_conversations[conversation_id]
            if owner_id and existing.get("owner_id") not in (None, owner_id):
                return None
            _fallback_conversations[conversation_id]["title"] = clean_title
            _fallback_conversations[conversation_id]["updated_at"] = _now_iso()
            return _fallback_conversations[conversation_id]
    return None


def delete_conversation(conversation_id: str, owner_id: Optional[str] = None) -> bool:
    deleted = False
    if is_conversation_schema_ready():
        try:
            query = supabase.table("conversations").delete().eq("id", conversation_id)
            if owner_id:
                query = query.eq("owner_id", owner_id)
            res = query.execute()
            deleted = bool(res.data)
        except Exception as error:
            logger.warning("Conversation delete DB failed: %s", error)

    with _conv_lock:
        if conversation_id in _fallback_conversations:
            record = _fallback_conversations[conversation_id]
            if owner_id and record.get("owner_id") not in (None, owner_id):
                return False
            del _fallback_conversations[conversation_id]
            deleted = True
    return deleted


def summarize_conversation(conversation_id: str, messages: List[Dict[str, str]]) -> str:
    """Summarize a conversation concisely and persist the summary if supported."""
    if not messages:
        return ""

    transcript = "\n".join(
        f"{'User' if m.get('role') == 'user' else 'KAIZEN'}: {(m.get('message') or '')[:220]}"
        for m in messages[-12:]
        if m.get("message")
    )
    prompt = (
        "Summarize this conversation in 2-3 crisp sentences capturing the user's goal, "
        "key facts, and current outcome. Do not invent details.\n\n"
        f"{transcript}"
    )
    summary = generate(prompt, max_tokens=120, temperature=0.2)
    if summary in SERVICE_ERROR_MESSAGES:
        return ""

    if is_conversation_schema_ready():
        try:
            supabase.table("conversations").update(
                {"summary": summary, "updated_at": _now_iso()}
            ).eq("id", conversation_id).execute()
        except Exception as error:
            logger.warning("Conversation summary save failed: %s", error)
    else:
        with _conv_lock:
            if conversation_id in _fallback_conversations:
                _fallback_conversations[conversation_id]["summary"] = summary
    return summary
