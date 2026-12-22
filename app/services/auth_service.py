"""Local secure account authentication for KAIZEN AI."""

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import os
import requests
import jwt
from pathlib import Path
from typing import Dict, Optional

from fastapi import Header, HTTPException, Request


BASE_DIR = Path(__file__).resolve().parents[2]
USERS_FILE = BASE_DIR / "kaizen_users.json"
SECRET_FILE = BASE_DIR / ".kaizen_session_secret"
AUTH_LOCK = threading.Lock()
SESSION_SECONDS = 12 * 60 * 60


def _secret() -> bytes:
    if "KAIZEN_SESSION_SECRET" in __import__("os").environ:
        return __import__("os").environ["KAIZEN_SESSION_SECRET"].encode("utf-8")
    if SECRET_FILE.exists():
        return SECRET_FILE.read_bytes()
    value = secrets.token_bytes(48)
    SECRET_FILE.write_bytes(value)
    try:
        SECRET_FILE.chmod(0o600)
    except Exception:
        pass
    return value


def _load_users() -> Dict[str, Dict[str, str]]:
    if not USERS_FILE.exists():
        _save_users({})
        return {}
    try:
        data = json.loads(USERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_users(users: Dict[str, Dict[str, str]]) -> None:
    temporary = USERS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(USERS_FILE)
    try:
        USERS_FILE.chmod(0o600)
    except Exception:
        pass


def _hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_value = salt or secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_value.encode("utf-8"), 210000)
    return f"{salt_value}${base64.b64encode(derived).decode('ascii')}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
        candidate = _hash_password(password, salt).split("$", 1)[1]
        return hmac.compare_digest(candidate, digest)
    except Exception:
        return False


def register_user(name: str, email: str, password: str) -> Dict[str, str]:
    name = name.strip()
    email = email.strip().lower()
    if len(name) < 2:
        raise ValueError("Name must contain at least 2 characters")
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters")
    if "@" not in email or "." not in email:
        raise ValueError("Enter a valid email address")

    with AUTH_LOCK:
        users = _load_users()
        if any(user.get("email") == email for user in users.values()):
            raise ValueError("An account with this email already exists")
        user_id = secrets.token_urlsafe(18)
        users[user_id] = {
            "id": user_id,
            "name": name,
            "email": email,
            "password": _hash_password(password),
        }
        _save_users(users)
    return {"id": user_id, "name": name, "email": email}


def authenticate_user(email: str, password: str) -> Optional[Dict[str, str]]:
    email = email.strip().lower()
    with AUTH_LOCK:
        users = _load_users()
        for user_id, user in users.items():
            if hmac.compare_digest(user.get("email", "").lower(), email):
                if _verify_password(password, user.get("password", "")):
                    return {"id": user_id, "name": user["name"], "email": user["email"]}
    return None


def create_password_reset_token(email: str) -> Optional[str]:
    email = email.strip().lower()
    with AUTH_LOCK:
        users = _load_users()
        matched = next((user for user in users.values() if hmac.compare_digest(user.get("email", "").lower(), email)), None)
    if not matched:
        return None
    payload = {
        "sub": matched["id"],
        "email": email,
        "exp": int(time.time()) + 30 * 60,
        "purpose": "password-reset",
    }
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    signature = hmac.new(_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def reset_password(token: str, password: str) -> bool:
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters")
    try:
        encoded, signature = token.rsplit(".", 1)
        expected = hmac.new(_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if payload.get("purpose") != "password-reset" or int(payload["exp"]) < int(time.time()):
            return False
        user_id = payload["sub"]
        with AUTH_LOCK:
            users = _load_users()
            if user_id not in users:
                return False
            users[user_id]["password"] = _hash_password(password)
            users[user_id]["provider"] = "local"
            _save_users(users)
        return True
    except Exception:
        return False


def get_or_create_google_user(profile: Dict[str, str]) -> Dict[str, str]:
    google_id = str(profile.get("sub") or profile.get("id") or "")
    email = str(profile.get("email") or "").strip().lower()
    name = str(profile.get("name") or email.split("@")[0] or "Google User").strip()
    if not google_id or not email:
        raise ValueError("Google did not return a valid account identity")

    with AUTH_LOCK:
        users = _load_users()
        user_id = f"google:{google_id}"
        if user_id not in users:
            users[user_id] = {
                "id": user_id,
                "name": name,
                "email": email,
                "password": "",
                "provider": "google",
            }
            _save_users(users)
        else:
            users[user_id]["name"] = name
            users[user_id]["email"] = email
            _save_users(users)
    return {"id": user_id, "name": name, "email": email}


_FIREBASE_JWKS_URL = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
_firebase_jwks_client: Optional[jwt.PyJWKClient] = None


def _get_firebase_jwks_client() -> jwt.PyJWKClient:
    global _firebase_jwks_client
    if _firebase_jwks_client is None:
        _firebase_jwks_client = jwt.PyJWKClient(_FIREBASE_JWKS_URL, lifespan=3600, timeout=8)
    return _firebase_jwks_client


def verify_firebase_id_token(id_token: str) -> Dict[str, str]:
    project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    if not project_id or project_id.upper() == "PLACEHOLDER":
        raise HTTPException(status_code=501, detail="Firebase Authentication is not configured")
    try:
        jwks_client = _get_firebase_jwks_client()
        signing_key = jwks_client.get_signing_key_from_jwt(id_token)
        payload = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=project_id,
            issuer=f"https://securetoken.google.com/{project_id}",
        )
        if payload.get("auth_time") is None:
            raise ValueError("Missing Firebase authentication time")
        uid = str(payload.get("sub") or payload.get("user_id") or "")
        email = str(payload.get("email") or "").strip().lower()
        name = str(payload.get("name") or email.split("@")[0] or "Firebase User").strip()
        if not uid:
            raise ValueError("Missing Firebase user identity")
        return {"id": f"firebase:{uid}", "name": name, "email": email or f"{uid}@firebase.local"}
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=401, detail="Invalid or expired Firebase session") from error


def get_or_create_firebase_user(profile: Dict[str, str]) -> Dict[str, str]:
    user_id = profile["id"]
    email = profile["email"]
    name = profile["name"]
    with AUTH_LOCK:
        users = _load_users()
        users[user_id] = {
            "id": user_id,
            "name": name,
            "email": email,
            "password": "",
            "provider": "firebase",
        }
        _save_users(users)
    return {"id": user_id, "name": name, "email": email}


def create_session(user: Dict[str, str]) -> str:
    payload = {
        "sub": user["id"],
        "name": user["name"],
        "email": user["email"],
        "exp": int(time.time()) + SESSION_SECONDS,
    }
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    signature = hmac.new(_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def verify_session(token: str) -> Dict[str, str]:
    try:
        encoded, signature = token.rsplit(".", 1)
        expected = hmac.new(_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if int(payload["exp"]) < int(time.time()):
            raise ValueError
        return {"id": payload["sub"], "name": payload["name"], "email": payload["email"]}
    except Exception:
        raise HTTPException(status_code=401, detail="Please sign in again")


def get_current_user(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_session_token: Optional[str] = Header(default=None),
) -> Dict[str, str]:
    bearer_token = None
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            bearer_token = value.strip()
    token = x_session_token or bearer_token or request.cookies.get("kaizen_session")
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    return verify_session(token)
