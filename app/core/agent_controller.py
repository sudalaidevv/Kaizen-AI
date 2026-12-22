"""Agent Controller for KAIZEN AI.

Orchestrates the flow from user input to tool execution and final response.
Integrates Qwen3.5:4B with the tool registry and permission system.
"""

import json
import logging
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from app.core.config import SETTINGS
from app.services.chat_service import ask_kaizen, stream_kaizen
from app.services.ai_provider import check_ai_connection, generate_chat
from app.services.router_service import detect_task, process_kaizen_message
from app.tools.action_service import (
    confirm_action,
    get_action_logs,
    is_action_log_schema_ready,
    list_workspace_files,
    open_allowed_app,
    open_allowed_folder,
    propose_action,
    read_workspace_file,
    run_safe_command,
    search_workspace_files,
)
from app.tools.registry import tool_registry
from app.tools.utility_tools import calculator_tool, datetime_tool, system_info
from app.utils.language_utils import response_language_hint

logger = logging.getLogger("KAIZEN")

_pending_tool_results: Dict[str, Dict[str, Any]] = {}
_tool_lock = threading.Lock()

PERMISSION_REQUIRED_TOOLS = {
    "open_app",
    "open_folder",
    "create_folder",
    "close_app",
    "create_file",
    "delete_file",
    "run_python",
    "run_command",
}

READ_ONLY_TOOLS = {
    "list_files",
    "search_files",
    "read_file",
    "system_info",
    "datetime",
    "calculator",
}


def _generate_tool_result(
    tool_name: str,
    tool_args: Dict[str, Any],
    success: bool,
    result: Any = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a standardized tool result dict."""
    return {
        "tool": tool_name,
        "args": tool_args,
        "success": success,
        "result": result,
        "error": error,
        "timestamp": time.time(),
    }


def _execute_tool(
    tool_name: str,
    tool_args: Dict[str, Any],
    approved_by_user: bool = False,
) -> Dict[str, Any]:
    """Execute a registered tool and return standardized result."""
    try:
        tool_def = tool_registry.get_tool(tool_name)
        if not tool_def:
            return _generate_tool_result(
                tool_name, tool_args, False, error=f"Unknown tool: {tool_name}"
            )

        schema = tool_def.get("schema", {})
        required = schema.get("required", [])
        for param in required:
            if param not in tool_args or not tool_args[param]:
                return _generate_tool_result(
                    tool_name,
                    tool_args,
                    False,
                    error=f"Missing required parameter: {param}",
                )

        if tool_name in PERMISSION_REQUIRED_TOOLS and not approved_by_user:
            proposal = propose_action(tool_name, json.dumps(tool_args))
            return {
                "tool": tool_name,
                "args": tool_args,
                "success": False,
                "pending_action": proposal,
                "requires_permission": True,
                "error": f"User approval required for {tool_name}",
            }

        handler = tool_def.get("handler")
        if not handler:
            return _generate_tool_result(
                tool_name, tool_args, False, error=f"No handler for tool: {tool_name}"
            )

        result = handler(**tool_args)

        if tool_name in PERMISSION_REQUIRED_TOOLS:
            _record_action_log(tool_name, json.dumps(tool_args), "success", approved_by_user=approved_by_user)

        return _generate_tool_result(tool_name, tool_args, True, result=result)

    except Exception as error:
        logger.exception("Tool execution failed: %s", tool_name)
        return _generate_tool_result(tool_name, tool_args, False, error=str(error))


def _record_action_log(
    action_type: str,
    target: str,
    status: str,
    explanation: str = "",
    details: str = "",
    approved_by_user: bool = False,
) -> None:
    """Record an action log entry."""
    try:
        from app.core.database import supabase

        entry = {
            "action_type": action_type,
            "target": target,
            "status": status,
            "explanation": explanation,
            "details": details,
            "approved_by_user": approved_by_user,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        supabase.table("action_logs").insert(entry).execute()
    except Exception:
        pass


def _build_agent_prompt(
    question: str,
    tool_results: List[Dict[str, Any]],
    response_style: str = "concise",
    language_hint: str = "",
) -> str:
    """Build a prompt for Qwen3.5:4B that includes tool results."""
    tool_context = ""
    if tool_results:
        tool_lines = []
        for tr in tool_results:
            if tr.get("success"):
                tool_lines.append(
                    f"Tool '{tr['tool']}' result: {json.dumps(tr.get('result', ''), ensure_ascii=False)}"
                )
            elif tr.get("requires_permission"):
                tool_lines.append(
                    f"Tool '{tr['tool']}' requires user permission: {tr.get('error', '')}"
                )
            else:
                tool_lines.append(
                    f"Tool '{tr['tool']}' failed: {tr.get('error', '')}"
                )
        tool_context = "\nTOOL RESULTS:\n" + "\n".join(tool_lines) + "\n"

    prompt = f"""You are KAIZEN, a personal AI assistant powered by Qwen3.5:4B.

{language_hint}

RULES:
- Give ONLY the exact, direct answer to the User's question.
- Do not ramble, add greetings, or unsolicited filler.
- If tool results are provided above, use them to answer the user's question.
- If a tool requires permission, inform the user and wait for their approval.
- If a tool failed, explain what went wrong concisely.
- Never claim an action was completed if the tool result shows failure.
- Reply style: {response_style}

USER QUESTION: {question}
{tool_context}
"""
    return prompt


def process_agent_message(
    question: str,
    history: Optional[List[Dict[str, str]]] = None,
    deep_research: bool = False,
    response_style: str = "concise",
    auto_approve: bool = False,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Process a user message through the Agent Controller."""
    start_time = time.perf_counter()
    sources = []
    pending_action = None
    tool_results = []

    history_list = history or []

    ai_status = check_ai_connection()
    if not ai_status["reachable"]:
        provider_name = ai_status.get("provider", "AI provider")
        return {
            "answer": f"KAIZEN cannot connect to {provider_name}. Please check configuration.",
            "task": "error",
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
            "ollama_connected": False,
        }

    if not ai_status.get("model_available", False):
        return {
            "answer": f"Model {ai_status['active_model']} is not available on {ai_status.get('provider', 'AI provider')}.",
            "task": "error",
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
            "ollama_connected": True,
            "model_available": False,
        }

    router_result = process_kaizen_message(
        question,
        history=history_list,
        deep_research=deep_research,
        response_style=response_style,
        owner_id=owner_id,
    )

    if router_result["task"] != "chat":
        return {
            **router_result,
            "ollama_connected": True,
            "model_available": True,
        }

    tool_invocation = _detect_tool_invocation(question)
    tool_result = None
    if tool_invocation:
        tool_name = tool_invocation["tool"]
        tool_args = tool_invocation["args"]

        if tool_name in PERMISSION_REQUIRED_TOOLS and not auto_approve:
            tool_result = _execute_tool(tool_name, tool_args, approved_by_user=False)
            if tool_result.get("requires_permission"):
                pending_action = tool_result.get("pending_action")
                return {
                    "answer": tool_result.get("error", f"Permission required for {tool_name}"),
                    "task": "permission_required",
                    "sources": [],
                    "pending_action": pending_action,
                    "response_time": round(time.perf_counter() - start_time, 3),
                    "ollama_connected": True,
                    "model_available": True,
                }

        tool_result = _execute_tool(tool_name, tool_args, approved_by_user=auto_approve)
        tool_results.append(tool_result)

        if not tool_result.get("success") and not tool_result.get("requires_permission"):
            return {
                "answer": f"Tool '{tool_name}' failed: {tool_result.get('error', 'Unknown error')}",
                "task": "tool_error",
                "sources": [],
                "pending_action": None,
                "response_time": round(time.perf_counter() - start_time, 3),
                "ollama_connected": True,
                "model_available": True,
            }

    language_hint = response_language_hint(question)
    extra_context = None

    if tool_results:
        tool_context_parts = []
        for tr in tool_results:
            if tr.get("success"):
                tool_context_parts.append(
                    f"Tool '{tr['tool']}' returned: {json.dumps(tr.get('result', ''), ensure_ascii=False)}"
                )
        if tool_context_parts:
            extra_context = "TOOL RESULTS:\n" + "\n".join(tool_context_parts)

    answer = ask_kaizen(
        question,
        history=history_list,
        extra_context=extra_context,
        response_style=response_style,
        owner_id=owner_id,
    )

    return {
        "answer": answer,
        "task": "chat",
        "sources": sources,
        "pending_action": pending_action,
        "response_time": round(time.perf_counter() - start_time, 3),
        "ollama_connected": True,
        "model_available": True,
        "tool_results": tool_results,
    }


def process_agent_message_stream(
    question: str,
    history: Optional[List[Dict[str, str]]] = None,
    deep_research: bool = False,
    response_style: str = "concise",
    auto_approve: bool = False,
):
    """Stream version of process_agent_message."""
    start_time = time.perf_counter()
    history_list = history or []

    ai_status = check_ai_connection()
    if not ai_status["reachable"]:
        provider_name = ai_status.get("provider", "AI provider")
        yield {
            "type": "done",
            "task": "error",
            "answer": f"KAIZEN cannot connect to {provider_name}.",
            "sources": [],
            "pending_action": None,
            "response_time": round(time.perf_counter() - start_time, 3),
        }
        return

    router_result = process_kaizen_message(
        question,
        history=history_list,
        deep_research=deep_research,
        response_style=response_style,
        owner_id=owner_id,
    )

    if router_result["task"] != "chat":
        yield {
            "type": "done",
            **router_result,
            "ollama_connected": True,
            "model_available": True,
        }
        return

    tool_invocation = _detect_tool_invocation(question)
    if tool_invocation:
        tool_name = tool_invocation["tool"]
        tool_args = tool_invocation["args"]

        if tool_name in PERMISSION_REQUIRED_TOOLS and not auto_approve:
            tool_result = _execute_tool(tool_name, tool_args, approved_by_user=False)
            if tool_result.get("requires_permission"):
                yield {
                    "type": "done",
                    "task": "permission_required",
                    "answer": tool_result.get("error", f"Permission required for {tool_name}"),
                    "sources": [],
                    "pending_action": tool_result.get("pending_action"),
                    "response_time": round(time.perf_counter() - start_time, 3),
                }
                return

        tool_result = _execute_tool(tool_name, tool_args, approved_by_user=auto_approve)
        if not tool_result.get("success") and not tool_result.get("requires_permission"):
            yield {
                "type": "done",
                "task": "tool_error",
                "answer": f"Tool '{tool_name}' failed: {tool_result.get('error', 'Unknown error')}",
                "sources": [],
                "pending_action": None,
                "response_time": round(time.perf_counter() - start_time, 3),
            }
            return

    language_hint = response_language_hint(question)
    extra_context = None
    if tool_result and tool_result.get("success"):
        extra_context = f"TOOL RESULT: {json.dumps(tool_result.get('result', ''), ensure_ascii=False)}"

    for chunk in stream_kaizen(
        question,
        history=history_list,
        extra_context=extra_context,
        response_style=response_style,
    ):
        yield {"type": "token", "content": chunk}

    yield {
        "type": "done",
        "task": "chat",
        "sources": [],
        "pending_action": None,
        "response_time": round(time.perf_counter() - start_time, 3),
        "ollama_connected": True,
        "model_available": True,
    }


def _detect_tool_invocation(question: str) -> Optional[Dict[str, Any]]:
    """Detect if the user is requesting a tool action."""
    text = question.strip()
    lower = text.lower()

    if re.match(r"^(?:list|show)\s+(?:project|workspace)\s+files$", lower):
        return {"tool": "list_files", "args": {"relative_dir": "."}}

    find_match = re.match(r"^(?:find|search)\s+file\s+(.+)$", text, flags=re.IGNORECASE)
    if find_match:
        return {"tool": "search_files", "args": {"query": find_match.group(1).strip()}}

    open_app_match = re.match(r"^open\s+(chrome|notepad|vs\s*code|calculator|explorer)\s*$", lower)
    if open_app_match:
        app_name = "vs code" if "code" in open_app_match.group(1) else open_app_match.group(1)
        return {"tool": "open_app", "args": {"app_name": app_name}}

    open_folder_match = re.match(r"^open\s+(desktop|documents|workspace|kaizen)\s+folder\s*$", lower)
    if open_folder_match:
        return {"tool": "open_folder", "args": {"folder_target": open_folder_match.group(1)}}

    create_folder_match = re.match(r"^create\s+folder\s+([a-zA-Z0-9_.\-/\\]+)\s*$", text, flags=re.IGNORECASE)
    if create_folder_match:
        return {"tool": "create_folder", "args": {"relative_folder": create_folder_match.group(1)}}

    if re.search(r"\b(?:system\s+information|computer\s+information|pc\s+information|ram\s+usage|cpu\s+usage|system\s+specs)\b", lower):
        return {"tool": "system_info", "args": {}}

    if re.match(r"^(?:what(?:'s| is)?\s+(?:the\s+)?(?:current\s+)?time|tell\s+me\s+the\s+time|current\s+time)\??$", lower):
        return {"tool": "datetime", "args": {}}

    if re.match(r"^(?:calculate|calc|solve)\s+", lower):
        return {"tool": "calculator", "args": {"expression": question}}

    return None


def confirm_pending_action(action_id: str, approved: bool, owner_id: Optional[str] = None) -> Dict[str, Any]:
    """Confirm or reject a pending tool action."""
    return confirm_action(action_id, approved, owner_id=owner_id)


def get_available_tools() -> List[Dict[str, Any]]:
    """Return list of available tools with their schemas."""
    return tool_registry.list_tools()


def get_tool_status() -> Dict[str, Any]:
    """Return the status of the agent controller and tools."""
    ai_status = check_ai_connection()
    return {
        "provider": ai_status.get("provider", "ollama"),
        "ollama_connected": ai_status["reachable"],
        "model_available": ai_status.get("model_available", False),
        "active_model": ai_status.get("active_model", ""),
        "embedding_available": ai_status.get("embedding_available", False),
        "available_tools": len(tool_registry.list_tools()),
        "permission_required_tools": list(PERMISSION_REQUIRED_TOOLS),
    }