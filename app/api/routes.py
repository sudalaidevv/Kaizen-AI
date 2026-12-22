"""FastAPI route definitions for the KAIZEN AI backend."""

import json
import os
import secrets
from urllib.parse import urlencode
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, UploadFile, Request, Response
from fastapi.responses import StreamingResponse, RedirectResponse
import requests

from app.core.config import (
    CHAT_HISTORY_LIMIT,
    KAIZEN_API_KEY,
    SETTINGS,
    SUPABASE_KEY,
    SUPABASE_URL,
    get_user_settings,
    is_deployed_server,
    update_settings,
    update_user_settings,
)
from app.core.models import (
    ActionConfirmRequest,
    ActionRequest,
    LoginRequest,
    RegisterRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    FirebaseSessionRequest,
    ChatRequest,
    ConversationCreateRequest,
    ConversationUpdateRequest,
    FeedbackRequest,
    MemoryCreateRequest,
    MemoryUpdateRequest,
    RagQueryRequest,
    SearchRequest,
    SettingsUpdateRequest,
)
from app.services.auth_service import authenticate_user, create_session, create_password_reset_token, reset_password, get_current_user, get_or_create_google_user, get_or_create_firebase_user, register_user, verify_firebase_id_token
from app.services.conversation_service import (
    create_conversation,
    delete_conversation,
    get_conversation,
    is_conversation_schema_ready,
    list_conversations,
    rename_conversation,
    summarize_conversation,
)
from app.services.feedback_service import (
    get_evaluation_summary,
    get_feedback_list,
    is_feedback_schema_ready,
    submit_feedback,
)
from app.services.history_service import clear_history_cache, get_chat_history, save_chat_pair
from app.services.memory_service import (
    MEMORY_CATEGORIES,
    delete_memory,
    extract_memories,
    get_memories,
    save_memory,
    update_memory,
)
from app.services.ai_provider import get_ai_status
from app.services.embedding_service import get_active_embedding_model
from app.services.rag_service import (
    delete_document,
    get_rag_status,
    ingest_document,
    list_documents,
    retrieve_relevant_chunks,
)
from app.services.router_service import process_kaizen_message, stream_kaizen_message
from app.services.search_service import web_search
from app.tools.action_service import (
    confirm_action,
    get_action_logs,
    is_action_log_schema_ready,
    list_workspace_files,
    open_allowed_app,
    propose_action,
    read_workspace_file,
    search_workspace_files,
)
from app.tools.utility_tools import datetime_tool, system_info
from app.utils.language_utils import contains_memory_intent
from app.core.agent_controller import (
    confirm_pending_action,
    get_available_tools,
    get_tool_status,
    process_agent_message,
    process_agent_message_stream,
)


def verify_api_key(x_kaizen_key: Optional[str] = Header(default=None)):
    """Enforce X-Kaizen-Key authentication only when KAIZEN_API_KEY is configured."""
    if KAIZEN_API_KEY and x_kaizen_key != KAIZEN_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized API request")


def is_admin_user(user: dict) -> bool:
    """Return True if the authenticated user is a configured admin."""
    admin_emails = {
        email.strip().lower()
        for email in os.getenv("KAIZEN_ADMIN_EMAIL", "").split(",")
        if email.strip()
    }
    user_email = str(user.get("email", "")).strip().lower()
    return user.get("role") == "admin" or (bool(user_email) and user_email in admin_emails)


def _require_local_or_admin(current_user: dict) -> None:
    """Block local file/app actions for non-admin users on deployed servers."""
    if is_deployed_server() and not is_admin_user(current_user):
        raise HTTPException(
            status_code=403,
            detail="Local file access and app opening are disabled for other users on the deployed server.",
        )


router = APIRouter(dependencies=[Depends(verify_api_key)])


@router.post("/auth/register")
def auth_register(request: RegisterRequest, response: Response):
    try:
        user = register_user(request.name, request.email, request.password)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    session_token = create_session(user)
    response.set_cookie(
        "kaizen_session",
        session_token,
        httponly=True,
        secure=os.getenv("KAIZEN_COOKIE_SECURE", "").lower() == "true",
        samesite="lax",
        max_age=12 * 60 * 60,
        path="/",
    )
    return {"status": "success", "user": user, "session_token": session_token}


@router.post("/auth/login")
def auth_login(request: LoginRequest, response: Response):
    user = authenticate_user(request.email, request.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    session_token = create_session(user)
    response.set_cookie(
        "kaizen_session",
        session_token,
        httponly=True,
        secure=os.getenv("KAIZEN_COOKIE_SECURE", "").lower() == "true",
        samesite="lax",
        max_age=12 * 60 * 60,
        path="/",
    )
    return {"status": "success", "user": user, "session_token": session_token}


@router.post("/auth/firebase/session")
def auth_firebase_session(request: FirebaseSessionRequest, response: Response):
    firebase_profile = verify_firebase_id_token(request.id_token)
    user = get_or_create_firebase_user(firebase_profile)
    session_token = create_session(user)
    response.set_cookie(
        "kaizen_session",
        session_token,
        httponly=True,
        secure=os.getenv("KAIZEN_COOKIE_SECURE", "").lower() == "true",
        samesite="lax",
        max_age=12 * 60 * 60,
        path="/",
    )
    return {"status": "success", "user": user, "session_token": session_token}


@router.get("/auth/me")
def auth_me(current_user=Depends(get_current_user)):
    return {"status": "success", "user": current_user}


@router.get("/auth/firebase/status")
def auth_firebase_status():
    project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    return {
        "status": "success",
        "configured": bool(project_id and project_id.upper() != "PLACEHOLDER"),
    }


@router.post("/auth/forgot-password")
def auth_forgot_password(request: ForgotPasswordRequest):
    token = create_password_reset_token(request.email)
    # Do not reveal whether an account exists. Local mode returns the token only
    # for the user to configure their mail provider later.
    return {
        "status": "success",
        "message": "If this email is registered, password reset instructions will be sent.",
        "reset_token": token if os.getenv("KAIZEN_RESET_TOKEN_PREVIEW", "").lower() == "true" else None,
    }


@router.post("/auth/reset-password")
def auth_reset_password(request: ResetPasswordRequest):
    try:
        changed = reset_password(request.token, request.password)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    if not changed:
        raise HTTPException(status_code=400, detail="Reset link is invalid or expired")
    return {"status": "success", "message": "Password updated successfully"}


@router.get("/auth/google/status")
def auth_google_status():
    return {
        "status": "success",
        "configured": bool(os.getenv("GOOGLE_CLIENT_ID", "").strip() and os.getenv("GOOGLE_CLIENT_SECRET", "").strip()),
    }


@router.get("/auth/google/start")
def auth_google_start(response: Response):
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    if not client_id:
        raise HTTPException(status_code=501, detail="Google login is not configured")
    state = secrets.token_urlsafe(32)
    response = RedirectResponse(
        url="https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": client_id,
            "redirect_uri": os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:8001/auth/google/callback"),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "prompt": "select_account",
        }),
        status_code=302,
    )
    response.set_cookie(
        "kaizen_google_state",
        state,
        httponly=True,
        secure=os.getenv("KAIZEN_COOKIE_SECURE", "").lower() == "true",
        samesite="lax",
        max_age=600,
        path="/",
    )
    return response


@router.get("/auth/google/callback")
def auth_google_callback(request: Request, response: Response, code: Optional[str] = None, state: Optional[str] = None, error: Optional[str] = None):
    if error:
        raise HTTPException(status_code=401, detail=f"Google login failed: {error}")
    saved_state = request.cookies.get("kaizen_google_state")
    if not code or not state or not saved_state or not secrets.compare_digest(state, saved_state):
        raise HTTPException(status_code=400, detail="Invalid Google login state")

    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:8001/auth/google/callback")
    if not client_id or not client_secret:
        raise HTTPException(status_code=501, detail="Google login is not configured")

    token_response = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=(5, 15),
    )
    if not token_response.ok:
        raise HTTPException(status_code=401, detail="Google authorization could not be completed")

    profile_response = requests.get(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {token_response.json().get('access_token')}"},
        timeout=(5, 15),
    )
    if not profile_response.ok:
        raise HTTPException(status_code=401, detail="Google account details could not be verified")

    user = get_or_create_google_user(profile_response.json())
    session_token = create_session(user)
    frontend_url = os.getenv("KAIZEN_FRONTEND_URL", "http://127.0.0.1:5173").rstrip("/")
    redirect = RedirectResponse(url=f"{frontend_url}/", status_code=302)
    redirect.set_cookie(
        "kaizen_session",
        session_token,
        httponly=True,
        secure=os.getenv("KAIZEN_COOKIE_SECURE", "").lower() == "true",
        samesite="lax",
        max_age=12 * 60 * 60,
        path="/",
    )
    redirect.delete_cookie("kaizen_google_state", path="/")
    return redirect


@router.post("/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie("kaizen_session", path="/")
    return {"status": "success", "message": "Signed out"}


@router.get("/")
def home_route():
    return {"message": "KAIZEN AI is running", "status": "success"}


@router.get("/health")
def health_route(model: Optional[str] = None, refresh: bool = False):
    ai = get_ai_status(force_refresh=refresh, model=model)
    rag = get_rag_status()
    database = {
        "configured": bool(SUPABASE_URL and SUPABASE_KEY),
        "conversations_schema_ready": is_conversation_schema_ready(),
        "rag_schema_ready": rag["schema_ready"],
        "feedback_schema_ready": is_feedback_schema_ready(),
        "action_logs_schema_ready": is_action_log_schema_ready(),
    }
    system_metrics = {}
    try:
        import psutil
        system_metrics = {
            "memory_percent": psutil.virtual_memory().percent,
            "cpu_percent": psutil.cpu_percent(interval=None),
        }
    except Exception:
        pass
    is_healthy = bool(ai.get("reachable") and ai.get("model_available", True))
    return {
        "status": "healthy" if is_healthy else "degraded",
        "service": "KAIZEN AI",
        "ai_provider": ai,
        "ollama": ai,
        "rag": rag,
        "database": database,
        "system": system_metrics,
        "conversations_schema_ready": database["conversations_schema_ready"],
    }


@router.get("/models")
def models_route(model: Optional[str] = None, refresh: bool = False):
    ai = get_ai_status(force_refresh=refresh, model=model)
    return {
        "status": "success",
        "provider": ai.get("provider", "ollama"),
        "environment": ai.get("environment", "local"),
        "active_model": ai["active_model"],
        "installed_models": ai["models"],
        "running_models": ai.get("running_models", []),
        "model_available": ai.get("model_available", False),
        "model_loaded": ai.get("model_loaded", False),
        "embedding_model": get_active_embedding_model(),
        "ollama_reachable": ai["reachable"],
        "ai_reachable": ai["reachable"],
    }


# ---------- Chat & Streaming ----------

@router.post("/chat")
def chat_route(request: ChatRequest, background_tasks: BackgroundTasks, current_user=Depends(get_current_user)):
    question = request.message.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Message is required")
    conv_id = request.conversation_id
    if conv_id and get_conversation(conv_id, current_user["id"]) is None:
        raise HTTPException(status_code=403, detail="Conversation is not accessible")
    history = get_chat_history(
        limit=CHAT_HISTORY_LIMIT,
        conversation_id=conv_id,
        owner_id=current_user["id"],
    )
    result = process_kaizen_message(
        question,
        history,
        deep_research=request.deep_research,
        response_style=request.response_style,
        owner_id=current_user["id"],
    )
    if conv_id:
        background_tasks.add_task(save_chat_pair, question, result["answer"], conv_id, current_user["id"])
    else:
        background_tasks.add_task(save_chat_pair, question, result["answer"], None, current_user["id"])
    if SETTINGS["memory_enabled"] and contains_memory_intent(question):
        background_tasks.add_task(extract_memories, question, current_user["id"])
    return {
        "status": "success",
        "conversation_id": conv_id,
        "user_message": question,
        "kaizen_response": result["answer"],
        "task": result["task"],
        "sources": result.get("sources", []),
        "pending_action": result.get("pending_action"),
        "response_time": result["response_time"],
    }


@router.post("/chat/stream")
def chat_stream_route(request: ChatRequest, background_tasks: BackgroundTasks, current_user=Depends(get_current_user)):
    question = request.message.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Message is required")
    conv_id = request.conversation_id
    if conv_id and get_conversation(conv_id, current_user["id"]) is None:
        raise HTTPException(status_code=403, detail="Conversation is not accessible")
    history = get_chat_history(
        limit=CHAT_HISTORY_LIMIT,
        conversation_id=conv_id,
        owner_id=current_user["id"],
    )

    def event_generator():
        final_answer = ""
        for event in stream_kaizen_message(
            question,
            history,
            deep_research=request.deep_research,
            response_style=request.response_style,
            owner_id=current_user["id"],
        ):
            if event["type"] == "done":
                final_answer = event["answer"]
            yield json.dumps(event, ensure_ascii=False) + "\n"

        if final_answer:
            if conv_id:
                background_tasks.add_task(save_chat_pair, question, final_answer, conv_id, current_user["id"])
            else:
                background_tasks.add_task(save_chat_pair, question, final_answer, None, current_user["id"])
        if SETTINGS["memory_enabled"] and contains_memory_intent(question):
            background_tasks.add_task(extract_memories, question, current_user["id"])

    return StreamingResponse(
        event_generator(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- Conversations ----------

@router.get("/conversations")
def conversations_list_route(current_user=Depends(get_current_user)):
    return {"status": "success", "conversations": list_conversations(owner_id=current_user["id"])}


@router.post("/conversations")
def conversations_create_route(request: ConversationCreateRequest, current_user=Depends(get_current_user)):
    conv = create_conversation(request.title, owner_id=current_user["id"])
    return {"status": "success", "conversation": conv}


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages_route(conversation_id: str, limit: int = 50, current_user=Depends(get_current_user)):
    if get_conversation(conversation_id, current_user["id"]) is None:
        raise HTTPException(status_code=403, detail="Conversation is not accessible")
    messages = get_chat_history(limit=min(max(limit, 1), 200), conversation_id=conversation_id, owner_id=current_user["id"])
    return {"status": "success", "conversation_id": conversation_id, "messages": messages}


@router.patch("/conversations/{conversation_id}")
def conversation_rename_route(conversation_id: str, request: ConversationUpdateRequest, current_user=Depends(get_current_user)):
    updated = rename_conversation(conversation_id, request.title, owner_id=current_user["id"])
    if not updated:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"status": "success", "conversation": updated}


@router.delete("/conversations/{conversation_id}")
def conversation_delete_route(conversation_id: str, current_user=Depends(get_current_user)):
    deleted = delete_conversation(conversation_id, owner_id=current_user["id"])
    clear_history_cache(conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"status": "success", "message": "Conversation deleted"}


@router.post("/conversations/{conversation_id}/summarize")
def conversation_summarize_route(conversation_id: str, current_user=Depends(get_current_user)):
    if get_conversation(conversation_id, current_user["id"]) is None:
        raise HTTPException(status_code=403, detail="Conversation is not accessible")
    messages = get_chat_history(limit=30, conversation_id=conversation_id, owner_id=current_user["id"])
    summary = summarize_conversation(conversation_id, messages)
    return {"status": "success", "conversation_id": conversation_id, "summary": summary}


@router.get("/history")
def history_route(conversation_id: Optional[str] = None, limit: int = 30, current_user=Depends(get_current_user)):
    if conversation_id and get_conversation(conversation_id, current_user["id"]) is None:
        raise HTTPException(status_code=403, detail="Conversation is not accessible")
    return {
        "status": "success",
        "history": get_chat_history(limit=min(max(limit, 1), 200), conversation_id=conversation_id, owner_id=current_user["id"]),
    }


# ---------- Memory Management ----------

@router.get("/memory")
def memory_list_route(category: Optional[str] = None, current_user=Depends(get_current_user)):
    return {
        "status": "success",
        "categories": list(MEMORY_CATEGORIES),
        "memories": get_memories(limit=50, category=category, owner_id=current_user["id"]),
    }


@router.post("/memory")
def memory_create_route(request: MemoryCreateRequest, current_user=Depends(get_current_user)):
    if not save_memory(
        request.memory_key,
        request.memory_value,
        category=request.category or "general",
        importance=request.importance or 3,
        owner_id=current_user["id"],
    ):
        raise HTTPException(status_code=400, detail="Memory could not be saved (empty or restricted content)")
    return {"status": "success", "message": "Memory saved"}


@router.put("/memory/{memory_key}")
def memory_update_route(memory_key: str, request: MemoryUpdateRequest, current_user=Depends(get_current_user)):
    if not update_memory(
        memory_key,
        request.memory_value,
        category=request.category,
        owner_id=current_user["id"],
    ):
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "success", "message": "Memory updated"}


@router.delete("/memory/{memory_key}")
def memory_delete_route(memory_key: str, current_user=Depends(get_current_user)):
    if not delete_memory(memory_key, owner_id=current_user["id"]):
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "success", "message": "Memory deleted"}


# ---------- RAG Knowledge Base ----------

@router.get("/rag/status")
def rag_status_route(current_user=Depends(get_current_user)):
    return {"status": "success", **get_rag_status(owner_id=current_user["id"])}


@router.get("/rag/documents")
def rag_documents_route(current_user=Depends(get_current_user)):
    return {"status": "success", "documents": list_documents(owner_id=current_user["id"])}


@router.post("/rag/upload")
async def rag_upload_route(file: UploadFile = File(...), current_user=Depends(get_current_user)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required")
    raw_bytes = await file.read()
    try:
        result = ingest_document(file.filename, raw_bytes, owner_id=current_user["id"])
        return result
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except RuntimeError as err:
        raise HTTPException(status_code=501, detail=str(err))


@router.delete("/rag/documents/{doc_id}")
def rag_delete_route(doc_id: str, current_user=Depends(get_current_user)):
    if not delete_document(doc_id, owner_id=current_user["id"]):
        raise HTTPException(status_code=404, detail="Document not found")
    return {"status": "success", "message": "Document deleted"}


@router.post("/rag/query")
def rag_query_route(request: RagQueryRequest, current_user=Depends(get_current_user)):
    chunks = retrieve_relevant_chunks(request.query, top_k=request.top_k, owner_id=current_user["id"])
    return {"status": "success", "query": request.query, "chunks": chunks}


# ---------- Feedback & Continuous Evaluation ----------

@router.post("/feedback")
def feedback_create_route(request: FeedbackRequest, current_user=Depends(get_current_user)):
    try:
        return submit_feedback(
            question=request.question,
            answer=request.answer,
            rating=request.rating,
            correction=request.correction,
            failure_category=request.failure_category,
            conversation_id=request.conversation_id,
            owner_id=current_user["id"],
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


@router.get("/feedback")
def feedback_list_route(limit: int = 50, current_user=Depends(get_current_user)):
    return {
        "status": "success",
        "feedback": get_feedback_list(limit=min(max(limit, 1), 200), owner_id=current_user["id"]),
    }


@router.get("/feedback/summary")
def feedback_summary_route(current_user=Depends(get_current_user)):
    return {"status": "success", **get_evaluation_summary(owner_id=current_user["id"])}


# ---------- Permissioned Actions, Search & Settings ----------

@router.post("/search")
def search_route(request: SearchRequest, current_user=Depends(get_current_user)):
    return web_search(request.query)


@router.post("/actions/propose")
def action_propose_route(request: ActionRequest, current_user=Depends(get_current_user)):
    _require_local_or_admin(current_user)
    proposal = propose_action(
        request.action,
        request.target,
        explanation=request.explanation,
        owner_id=current_user["id"],
    )
    return {"status": "success", "pending_action": proposal}


@router.post("/actions/confirm")
def action_confirm_route(request: ActionConfirmRequest, current_user=Depends(get_current_user)):
    _require_local_or_admin(current_user)
    return confirm_action(request.action_id, request.approved, owner_id=current_user["id"])


@router.get("/actions/logs")
def action_logs_route(limit: int = 30, current_user=Depends(get_current_user)):
    return {
        "status": "success",
        "logs": get_action_logs(limit=min(max(limit, 1), 100), owner_id=current_user["id"]),
    }


@router.post("/action")
def action_route(request: ActionRequest, current_user=Depends(get_current_user)):
    _require_local_or_admin(current_user)
    if request.action == "open_app":
        proposal = propose_action("open_app", request.target, owner_id=current_user["id"])
        return {
            "status": "success",
            "message": "Approval required before this action can execute.",
            "pending_action": proposal,
        }
    if request.action == "read_file":
        return read_workspace_file(request.target)
    if request.action == "list_files":
        return list_workspace_files(request.target)
    if request.action == "search_files":
        return search_workspace_files(request.target)
    return {"status": "denied", "message": "This action is not allowed."}


@router.get("/settings")
def settings_route(current_user=Depends(get_current_user)):
    return {"status": "success", "settings": get_user_settings(current_user["id"])}


@router.put("/settings")
def settings_update_route(request: SettingsUpdateRequest, current_user=Depends(get_current_user)):
    updates = request.model_dump(exclude_none=True)
    updated = update_user_settings(current_user["id"], updates)
    return {"status": "success", "settings": updated}


@router.get("/v2/system-info")
def system_info_route():
    return system_info()


@router.get("/v2/datetime")
def datetime_route():
    return datetime_tool()


# ---------- Agent Controller Routes ----------

@router.get("/agent/status")
def agent_status_route(current_user=Depends(get_current_user)):
    return {"status": "success", **get_tool_status()}


@router.get("/agent/tools")
def agent_tools_route(current_user=Depends(get_current_user)):
    return {"status": "success", "tools": get_available_tools()}


@router.post("/agent/message")
def agent_message_route(request: ChatRequest, current_user=Depends(get_current_user)):
    result = process_agent_message(
        request.message,
        history=None,
        deep_research=request.deep_research,
        response_style=request.response_style,
        owner_id=current_user["id"],
    )
    if result.get("task") == "error":
        raise HTTPException(status_code=503, detail=result.get("answer", "Agent error"))
    if result.get("task") == "permission_required":
        return {
            "status": "pending_action",
            "pending_action": result.get("pending_action"),
            "answer": result.get("answer"),
        }
    return {"status": "success", **result}


@router.post("/agent/confirm")
def agent_confirm_route(request: ActionConfirmRequest, current_user=Depends(get_current_user)):
    _require_local_or_admin(current_user)
    return confirm_pending_action(request.action_id, request.approved, owner_id=current_user["id"])
