"""KAIZEN AI application entry point.

Business logic lives in service and route modules. This file only creates the
FastAPI application and starts the optional terminal interface.
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.cli.terminal_mode import run as run_terminal
from app.core.agent_controller import get_tool_status
from app.services.history_service import get_chat_history
from app.services.memory_service import get_memories
from app.services.ollama_service import warmup_model
from app.tools.registry import register_default_tools


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def _startup_warmup():
    """Pre-warm caches and Ollama model without blocking FastAPI startup."""
    get_memories()
    get_chat_history()
    warmup_model()
    register_default_tools()
    status = get_tool_status()
    logging.info("KAIZEN startup complete: %s", status)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_startup_warmup, daemon=True).start()
    yield


app = FastAPI(
    title="KAIZEN AI",
    description="KAIZEN Personal AI Assistant",
    version="2.0.0",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://sudalaidevv.github.io",
    ],
    allow_credentials=True,
    allow_private_network=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(router)


def main():
    """Start KAIZEN's optional terminal mode."""
    return run_terminal()


if __name__ == "__main__":
    main()
