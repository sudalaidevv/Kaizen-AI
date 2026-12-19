"""Tool Registry for KAIZEN AI.

Manages available tools, their schemas, and handlers.
"""

import logging
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("KAIZEN")


class ToolRegistry:
    """Registry for managing KAIZEN tools with input validation schemas."""

    def __init__(self):
        self._tools: Dict[str, Dict[str, Any]] = {}

    def register(
        self,
        name: str,
        handler: Callable,
        schema: Optional[Dict[str, Any]] = None,
        description: str = "",
        requires_permission: bool = False,
    ) -> None:
        """Register a tool with its handler and input schema."""
        self._tools[name] = {
            "name": name,
            "handler": handler,
            "schema": schema or {},
            "description": description,
            "requires_permission": requires_permission,
        }
        logger.info("Tool registered: %s", name)

    def get_tool(self, name: str) -> Optional[Dict[str, Any]]:
        """Get a tool definition by name."""
        return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        """List all registered tools (without handlers)."""
        return [
            {
                "name": t["name"],
                "schema": t["schema"],
                "description": t["description"],
                "requires_permission": t["requires_permission"],
            }
            for t in self._tools.values()
        ]

    def has_tool(self, name: str) -> bool:
        """Check if a tool is registered."""
        return name in self._tools


tool_registry = ToolRegistry()


def register_default_tools() -> None:
    """Register all default KAIZEN tools."""
    from app.tools.action_service import (
        create_workspace_folder,
        list_workspace_files,
        open_allowed_app,
        open_allowed_folder,
        read_workspace_file,
        run_safe_command,
        search_workspace_files,
    )
    from app.tools.utility_tools import calculator_tool, datetime_tool, system_info

    # Read-only tools (no permission required)
    tool_registry.register(
        name="list_files",
        handler=list_workspace_files,
        schema={
            "type": "object",
            "properties": {
                "relative_dir": {"type": "string", "default": "."}
            },
            "required": [],
        },
        description="List files in the KAIZEN workspace",
        requires_permission=False,
    )

    tool_registry.register(
        name="search_files",
        handler=search_workspace_files,
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"}
            },
            "required": ["query"],
        },
        description="Search for files in the workspace",
        requires_permission=False,
    )

    tool_registry.register(
        name="read_file",
        handler=read_workspace_file,
        schema={
            "type": "object",
            "properties": {
                "relative_path": {"type": "string"}
            },
            "required": ["relative_path"],
        },
        description="Read a file from the workspace",
        requires_permission=False,
    )

    tool_registry.register(
        name="system_info",
        handler=system_info,
        schema={
            "type": "object",
            "properties": {},
            "required": [],
        },
        description="Get system information (CPU, RAM, disk, OS)",
        requires_permission=False,
    )

    tool_registry.register(
        name="datetime",
        handler=datetime_tool,
        schema={
            "type": "object",
            "properties": {},
            "required": [],
        },
        description="Get current date and time",
        requires_permission=False,
    )

    tool_registry.register(
        name="calculator",
        handler=calculator_tool,
        schema={
            "type": "object",
            "properties": {
                "expression": {"type": "string"}
            },
            "required": ["expression"],
        },
        description="Safely calculate a mathematical expression",
        requires_permission=False,
    )

    # Permission-required tools
    tool_registry.register(
        name="open_app",
        handler=open_allowed_app,
        schema={
            "type": "object",
            "properties": {
                "app_name": {"type": "string"}
            },
            "required": ["app_name"],
        },
        description="Open an approved Windows application",
        requires_permission=True,
    )

    tool_registry.register(
        name="open_folder",
        handler=open_allowed_folder,
        schema={
            "type": "object",
            "properties": {
                "folder_target": {"type": "string"}
            },
            "required": ["folder_target"],
        },
        description="Open an allowed folder in Windows Explorer",
        requires_permission=True,
    )

    tool_registry.register(
        name="create_folder",
        handler=create_workspace_folder,
        schema={
            "type": "object",
            "properties": {
                "relative_folder": {"type": "string"}
            },
            "required": ["relative_folder"],
        },
        description="Create a folder in the KAIZEN workspace",
        requires_permission=True,
    )

    tool_registry.register(
        name="run_command",
        handler=run_safe_command,
        schema={
            "type": "object",
            "properties": {
                "command_key": {"type": "string"}
            },
            "required": ["command_key"],
        },
        description="Run a pre-approved safe diagnostic command",
        requires_permission=True,
    )

    logger.info("Default tools registered: %d tools", len(tool_registry.list_tools()))


# Initialize tools eagerly so standalone agent scripts and API workers have the
# same tool registry immediately, instead of depending on the FastAPI lifespan.
register_default_tools()