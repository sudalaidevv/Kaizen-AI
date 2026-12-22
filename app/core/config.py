"""KAIZEN configuration and local settings helpers.

This module keeps environment variables and settings-file handling in one place.
"""

import json
import os
import threading
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

OLLAMA_BASE_URL = os.getenv(
    "OLLAMA_BASE_URL",
    "http://127.0.0.1:11434",
).rstrip("/")
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY", "").strip()
OLLAMA_CONNECT_TIMEOUT = float(os.getenv("OLLAMA_CONNECT_TIMEOUT", "5"))
OLLAMA_READ_TIMEOUT = float(os.getenv("OLLAMA_READ_TIMEOUT", "90"))

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

AI_PROVIDER = os.getenv("AI_PROVIDER", "auto").strip().lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001").strip()
EMBEDDING_DIMENSIONS = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))

AI_MODEL = os.getenv("AI_MODEL", GEMINI_MODEL if AI_PROVIDER == "gemini" else OLLAMA_MODEL)
EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL",
    GEMINI_EMBED_MODEL if AI_PROVIDER == "gemini" else OLLAMA_EMBED_MODEL,
)
MODEL_KEEP_ALIVE = os.getenv("MODEL_KEEP_ALIVE", "-1")
KAIZEN_API_KEY = os.getenv("KAIZEN_API_KEY", "").strip()

CHAT_HISTORY_LIMIT = 3
MEMORY_LIMIT = 8
CHAT_MAX_TOKENS = int(os.getenv("CHAT_MAX_TOKENS", "220"))
SHORT_CHAT_MAX_TOKENS = int(os.getenv("SHORT_CHAT_MAX_TOKENS", "110"))
MEMORY_MAX_TOKENS = 100
MODEL_CONTEXT_SIZE = int(os.getenv("MODEL_CONTEXT_SIZE", "1024"))
REQUEST_TIMEOUT = (10, 120)

RAG_TOP_K = 4
RAG_CHUNK_SIZE = 500
RAG_CHUNK_OVERLAP = 80
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".pdf"}

SETTINGS_FILE = BASE_DIR / "kaizen_settings.json"
USER_SETTINGS_FILE = BASE_DIR / "kaizen_user_settings.json"

DEFAULT_SETTINGS = {
    "model": AI_MODEL,
    "embedding_model": EMBEDDING_MODEL,
    "temperature": 0.25,
    "max_tokens": CHAT_MAX_TOKENS,
    "context_size": MODEL_CONTEXT_SIZE,
    "web_search_enabled": True,
    "memory_enabled": True,
    "history_enabled": True,
    "rag_enabled": True,
    "voice_enabled": True,
    "keep_alive": MODEL_KEEP_ALIVE,
    "language": "English",
    "theme": "dark",
    "font_size": "medium",
    "sidebar_preference": "expanded",
    "enter_to_send": True,
    "assistant_name": "KAIZEN",
    "response_length": "Concise",
    "response_animation_speed": "fast",
    "tone": "Balanced",
    "custom_instructions": "",
    "notifications": True,
}

settings_lock = threading.Lock()


def load_settings():
    """Load settings from the JSON file, using defaults when needed."""
    if not SETTINGS_FILE.exists():
        save_settings(DEFAULT_SETTINGS)
        return DEFAULT_SETTINGS.copy()

    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        return {**DEFAULT_SETTINGS, **data}
    except Exception:
        return DEFAULT_SETTINGS.copy()


def save_settings(data):
    """Save settings safely while preventing simultaneous writes."""
    with settings_lock:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=4)


def update_settings(updates):
    """Thread-safely update in-memory settings and persist them to disk."""
    with settings_lock:
        for key, value in updates.items():
            SETTINGS[key] = value
        with open(SETTINGS_FILE, "w", encoding="utf-8") as file:
            json.dump(SETTINGS, file, indent=4)
        return SETTINGS.copy()


def is_deployed_server() -> bool:
    """Return True when running on a deployed cloud server such as Render."""
    return (
        os.getenv("RENDER", "").strip().lower() in {"1", "true", "yes"}
        or bool(os.getenv("RENDER_SERVICE_ID", "").strip())
        or os.getenv("KAIZEN_ENV", "").strip().lower() in {"production", "cloud", "deployed"}
    )


def _load_all_user_settings() -> dict:
    if not USER_SETTINGS_FILE.exists():
        return {}
    try:
        with open(USER_SETTINGS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_user_settings(owner_id: str = None) -> dict:
    """Return effective settings for a specific user (global defaults + per-user overrides)."""
    if not owner_id:
        return SETTINGS.copy()
    with settings_lock:
        all_user_settings = _load_all_user_settings()
        user_overrides = all_user_settings.get(owner_id, {})
        if not isinstance(user_overrides, dict):
            user_overrides = {}
        return {**SETTINGS, **user_overrides}


def update_user_settings(owner_id: str, updates: dict) -> dict:
    """Persist per-user settings overrides without mutating global settings for other users."""
    if not owner_id:
        return update_settings(updates)
    with settings_lock:
        all_user_settings = _load_all_user_settings()
        current_user = all_user_settings.get(owner_id, {})
        if not isinstance(current_user, dict):
            current_user = {}
        current_user.update(updates)
        all_user_settings[owner_id] = current_user
        with open(USER_SETTINGS_FILE, "w", encoding="utf-8") as file:
            json.dump(all_user_settings, file, indent=4)
        return {**SETTINGS, **current_user}


SETTINGS = load_settings()
