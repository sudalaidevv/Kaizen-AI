"""Permission-based, audited, non-destructive Windows automation for KAIZEN."""

import logging
import os
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4

from app.core.database import supabase


logger = logging.getLogger("KAIZEN")

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_ROOT = Path.home() / "Desktop"
DOCUMENTS_ROOT = Path.home() / "Documents"

MAX_READ_BYTES = 100_000
FORBIDDEN_PATH_PARTS = {"venv", ".venv", "node_modules", "__pycache__", ".git", ".vscode"}
FORBIDDEN_FILENAMES = {"kaizen_settings.json"}

SAFE_READONLY_COMMANDS = {
    "python_version": ["python", "--version"],
    "ollama_list": [r"Z:\Ollama\ollama.exe", "list"],
    "git_status": ["git", "status", "--short"],
}

_action_lock = threading.Lock()
_pending_actions: Dict[str, Dict[str, object]] = {}
_fallback_logs: List[Dict[str, object]] = []
_action_schema_supported: Optional[bool] = None
_action_owner_col_supported: Optional[bool] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_action_schema_ready() -> bool:
    global _action_schema_supported
    if _action_schema_supported is not None:
        return _action_schema_supported
    try:
        supabase.table("action_logs").select("id").limit(1).execute()
        _action_schema_supported = True
    except Exception:
        _action_schema_supported = False
    return _action_schema_supported


def is_action_log_schema_ready() -> bool:
    """Expose the action-log schema state to health and status endpoints."""
    return _is_action_schema_ready()


def _record_action_log(
    action_type: str,
    target: str,
    status: str,
    explanation: str = "",
    details: str = "",
    approved_by_user: bool = False,
    owner_id: Optional[str] = None,
) -> Dict[str, object]:
    global _action_owner_col_supported
    entry: Dict[str, object] = {
        "action_type": action_type,
        "target": target,
        "status": status,
        "explanation": explanation,
        "details": details,
        "approved_by_user": approved_by_user,
        "owner_id": owner_id,
        "created_at": _now_iso(),
    }
    if _is_action_schema_ready():
        try:
            payload = dict(entry)
            if _action_owner_col_supported is False or owner_id is None:
                payload.pop("owner_id", None)
            res = supabase.table("action_logs").insert(payload).execute()
            if "owner_id" in payload:
                _action_owner_col_supported = True
            if res.data:
                return res.data[0]
        except Exception as error:
            if owner_id is not None and _action_owner_col_supported is not False:
                _action_owner_col_supported = False
                try:
                    payload = dict(entry)
                    payload.pop("owner_id", None)
                    res = supabase.table("action_logs").insert(payload).execute()
                    if res.data:
                        return res.data[0]
                except Exception as inner_error:
                    logger.warning("Action log DB insert failed: %s", inner_error)
            else:
                logger.warning("Action log DB insert failed: %s", error)

    with _action_lock:
        _fallback_logs.insert(0, entry)
        del _fallback_logs[100:]
    return entry


def get_action_logs(limit: int = 30, owner_id: Optional[str] = None) -> List[Dict[str, object]]:
    if _is_action_schema_ready():
        try:
            query = supabase.table("action_logs").select("*")
            if owner_id is not None and _action_owner_col_supported is not False:
                query = query.eq("owner_id", owner_id)
            res = query.order("id", desc=True).limit(limit).execute()
            return res.data or []
        except Exception as error:
            logger.warning("Action log DB read failed: %s", error)
    with _action_lock:
        if owner_id is None:
            return list(_fallback_logs[:limit])
        return [entry for entry in _fallback_logs if entry.get("owner_id") == owner_id][:limit]


def _is_forbidden_path(relative_path: Path) -> bool:
    """Block dotfiles, environment files, dependency folders, and settings."""
    for part in relative_path.parts:
        lower = part.lower()
        if lower.startswith(".") or lower in FORBIDDEN_PATH_PARTS or lower in FORBIDDEN_FILENAMES:
            return True
    return False


def _application_paths():
    local_app_data = os.getenv("LOCALAPPDATA", "")
    program_files = os.getenv("ProgramFiles", "C:\\Program Files")
    windir = os.getenv("WINDIR", "C:\\Windows")
    return {
        "chrome": [
            Path(program_files) / "Google/Chrome/Application/chrome.exe",
            Path(local_app_data) / "Google/Chrome/Application/chrome.exe",
        ],
        "notepad": [Path(windir) / "System32/notepad.exe"],
        "calculator": [Path(windir) / "System32/calc.exe"],
        "explorer": [Path(windir) / "explorer.exe"],
        "vs code": [
            Path(local_app_data) / "Programs/Microsoft VS Code/Code.exe",
            Path(program_files) / "Microsoft VS Code/Code.exe",
        ],
    }


# ---------- Read-only workspace operations (safe without modifying computer) ----------

def list_workspace_files(relative_dir: str = ".") -> Dict[str, object]:
    requested = (WORKSPACE_ROOT / relative_dir).resolve()
    try:
        rel = requested.relative_to(WORKSPACE_ROOT)
    except ValueError:
        return {"status": "denied", "message": "Only folders inside the KAIZEN workspace can be listed."}
    if str(rel) != "." and _is_forbidden_path(rel):
        return {"status": "denied", "message": "Access to restricted folders is denied."}
    if not requested.is_dir():
        return {"status": "error", "message": "Directory not found."}

    entries = []
    for child in sorted(requested.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        child_rel = child.relative_to(WORKSPACE_ROOT)
        if _is_forbidden_path(child_rel):
            continue
        entries.append({
            "name": child.name,
            "path": str(child_rel).replace("\\", "/"),
            "type": "dir" if child.is_dir() else "file",
        })
    return {"status": "success", "path": str(rel).replace("\\", "/"), "entries": entries[:100]}


def search_workspace_files(query: str) -> Dict[str, object]:
    pattern = (query or "").strip().lower()
    if not pattern:
        return {"status": "error", "message": "Search query is required."}
    matches = []
    for path in WORKSPACE_ROOT.rglob("*"):
        try:
            rel = path.relative_to(WORKSPACE_ROOT)
        except ValueError:
            continue
        if _is_forbidden_path(rel):
            continue
        if pattern in path.name.lower():
            matches.append({"path": str(rel).replace("\\", "/"), "type": "dir" if path.is_dir() else "file"})
            if len(matches) >= 30:
                break
    return {"status": "success", "query": query, "matches": matches}


def read_workspace_file(relative_path: str) -> Dict[str, object]:
    requested = (WORKSPACE_ROOT / relative_path).resolve()
    try:
        rel_path = requested.relative_to(WORKSPACE_ROOT)
    except ValueError:
        return {"status": "denied", "message": "Only files inside the KAIZEN workspace can be read."}

    if _is_forbidden_path(rel_path):
        return {"status": "denied", "message": "Access to restricted or sensitive files is denied."}
    if not requested.is_file():
        return {"status": "error", "message": "File was not found."}
    if requested.stat().st_size > MAX_READ_BYTES:
        return {"status": "denied", "message": "File is too large to read through KAIZEN."}

    try:
        return {
            "status": "success",
            "path": str(rel_path).replace("\\", "/"),
            "content": requested.read_text(encoding="utf-8"),
        }
    except (OSError, UnicodeDecodeError):
        return {"status": "error", "message": "File could not be read as UTF-8 text."}


# ---------- Modifying / system operations (audited + permission-gated) ----------

def open_allowed_app(app_name: str, approved_by_user: bool = False, owner_id: Optional[str] = None) -> Dict[str, object]:
    name = app_name.strip().lower()
    if name not in _application_paths():
        _record_action_log("open_app", app_name, "denied", "Application not in allowlist.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "denied", "message": "This application is not in the allowlist."}

    executable = next((path for path in _application_paths()[name] if path.exists()), None)
    if executable is None:
        _record_action_log("open_app", name, "error", "Executable not found on computer.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "error", "message": f"{app_name} was not found on this computer."}

    try:
        subprocess.Popen([str(executable)], shell=False)
        _record_action_log("open_app", name, "success", f"Opened {name}.", str(executable), approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "success", "message": f"Opened {app_name}."}
    except OSError as error:
        _record_action_log("open_app", name, "error", str(error), approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "error", "message": f"Could not open {app_name}."}


def open_allowed_folder(folder_target: str, approved_by_user: bool = False, owner_id: Optional[str] = None) -> Dict[str, object]:
    target_key = folder_target.strip().lower()
    allowed_roots = {
        "kaizen": WORKSPACE_ROOT,
        "workspace": WORKSPACE_ROOT,
        "desktop": DESKTOP_ROOT,
        "documents": DOCUMENTS_ROOT,
    }
    folder = allowed_roots.get(target_key)
    if folder is None or not folder.exists():
        _record_action_log("open_folder", folder_target, "denied", "Folder is not in allowed roots.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "denied", "message": "Only allowed folders (workspace, desktop, documents) can be opened."}

    try:
        subprocess.Popen(["explorer.exe", str(folder)], shell=False)
        _record_action_log("open_folder", str(folder), "success", f"Opened folder {target_key}.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "success", "message": f"Opened {target_key} folder."}
    except OSError as error:
        _record_action_log("open_folder", str(folder), "error", str(error), approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "error", "message": f"Could not open {folder_target}."}


def create_workspace_folder(relative_folder: str, approved_by_user: bool = False, owner_id: Optional[str] = None) -> Dict[str, object]:
    requested = (WORKSPACE_ROOT / relative_folder).resolve()
    try:
        rel = requested.relative_to(WORKSPACE_ROOT)
    except ValueError:
        _record_action_log("create_folder", relative_folder, "denied", "Outside workspace.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "denied", "message": "Folders can only be created inside the KAIZEN workspace."}

    if _is_forbidden_path(rel):
        _record_action_log("create_folder", relative_folder, "denied", "Restricted path.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "denied", "message": "Cannot create folder in restricted path."}

    try:
        requested.mkdir(parents=True, exist_ok=True)
        _record_action_log("create_folder", str(rel), "success", f"Created folder {rel}.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "success", "message": f"Folder '{rel}' is ready."}
    except OSError as error:
        _record_action_log("create_folder", str(rel), "error", str(error), approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "error", "message": "Could not create folder."}


def run_safe_command(command_key: str, approved_by_user: bool = False, owner_id: Optional[str] = None) -> Dict[str, object]:
    cmd = SAFE_READONLY_COMMANDS.get(command_key.strip().lower())
    if not cmd:
        _record_action_log("run_command", command_key, "denied", "Unknown command blocked.", approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "denied", "message": "Only pre-approved diagnostic commands are allowed."}

    try:
        output = subprocess.check_output(cmd, cwd=str(WORKSPACE_ROOT), text=True, timeout=8, stderr=subprocess.STDOUT)
        _record_action_log("run_command", command_key, "success", "Executed approved command.", output[:300], approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "success", "output": output.strip()}
    except Exception as error:
        _record_action_log("run_command", command_key, "error", str(error), approved_by_user=approved_by_user, owner_id=owner_id)
        return {"status": "error", "message": "Command execution failed."}


def explain_action(action_type: str, target: str) -> str:
    descriptions = {
        "open_app": f"Launch the local application '{target}' on your Windows PC.",
        "open_folder": f"Open the '{target}' folder in Windows File Explorer.",
        "create_folder": f"Create the folder '{target}' inside the KAIZEN AI workspace.",
        "run_command": f"Run the safe read-only diagnostic command '{target}'.",
    }
    return descriptions.get(action_type, f"Perform '{action_type}' on '{target}'.")


def propose_action(
    action_type: str,
    target: str,
    explanation: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> Dict[str, object]:
    """Queue an action for explicit user approval before execution."""
    action_id = str(uuid4())
    clean_explanation = explanation or explain_action(action_type, target)
    proposal = {
        "action_id": action_id,
        "action_type": action_type.strip().lower(),
        "target": target.strip(),
        "explanation": clean_explanation,
        "status": "pending",
        "owner_id": owner_id,
        "created_at": _now_iso(),
    }
    with _action_lock:
        _pending_actions[action_id] = proposal
    return {k: v for k, v in proposal.items() if k != "owner_id"}


def confirm_action(action_id: str, approved: bool, owner_id: Optional[str] = None) -> Dict[str, object]:
    with _action_lock:
        proposal = _pending_actions.get(action_id)
        if not proposal:
            return {"status": "error", "message": "Pending action not found or already handled."}
        proposal_owner = proposal.get("owner_id")
        if owner_id is not None and proposal_owner is not None and proposal_owner != owner_id:
            return {"status": "error", "message": "Pending action not found or already handled."}
        proposal = _pending_actions.pop(action_id)

    action_type = str(proposal["action_type"])
    target = str(proposal["target"])
    explanation = str(proposal["explanation"])
    effective_owner = proposal.get("owner_id") or owner_id

    if not approved:
        _record_action_log(action_type, target, "cancelled", explanation, "User declined action.", approved_by_user=False, owner_id=effective_owner)
        return {"status": "cancelled", "message": f"Cancelled: {explanation}"}

    if action_type == "open_app":
        return open_allowed_app(target, approved_by_user=True, owner_id=effective_owner)
    if action_type == "open_folder":
        return open_allowed_folder(target, approved_by_user=True, owner_id=effective_owner)
    if action_type == "create_folder":
        return create_workspace_folder(target, approved_by_user=True, owner_id=effective_owner)
    if action_type == "run_command":
        return run_safe_command(target, approved_by_user=True, owner_id=effective_owner)

    _record_action_log(action_type, target, "denied", explanation, "Unsupported action type.", approved_by_user=True, owner_id=effective_owner)
    return {"status": "denied", "message": "This action type is not allowed."}
