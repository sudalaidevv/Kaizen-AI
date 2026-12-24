"""Authenticated local reverse proxy for exposing Ollama via a secure tunnel.

Binds strictly to 127.0.0.1:11435 (never 0.0.0.0), enforces constant-time
Bearer token verification, restricts allowed Ollama API routes, and streams
responses without buffering.
"""

import hmac
import logging
import os
from typing import Dict

import requests
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from requests.adapters import HTTPAdapter


load_dotenv()

logger = logging.getLogger("KAIZEN.proxy")

UPSTREAM_OLLAMA_URL = os.getenv("OLLAMA_LOCAL_URL", "http://127.0.0.1:11434").strip().rstrip("/")
PROXY_HOST = "127.0.0.1"
PROXY_PORT = int(os.getenv("OLLAMA_TUNNEL_PORT", "11435"))
MAX_BODY_BYTES = int(os.getenv("OLLAMA_PROXY_MAX_BODY_BYTES", str(2 * 1024 * 1024)))
CONNECT_TIMEOUT = float(os.getenv("OLLAMA_CONNECT_TIMEOUT", "5"))
READ_TIMEOUT = float(os.getenv("OLLAMA_READ_TIMEOUT", "90"))

_session = requests.Session()
_adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
_session.mount("http://", _adapter)

proxy_app = FastAPI(title="KAIZEN Ollama Auth Proxy", docs_url=None, redoc_url=None, openapi_url=None)


def _configured_api_key() -> str:
    return os.getenv("OLLAMA_API_KEY", "").strip()


def _verify_bearer(request: Request) -> None:
    expected = _configured_api_key()
    if not expected:
        raise HTTPException(status_code=503, detail="Proxy authentication is not configured.")
    auth_header = request.headers.get("authorization", "")
    prefix = "Bearer "
    if not auth_header.startswith(prefix):
        raise HTTPException(status_code=401, detail="Unauthorized")
    provided = auth_header[len(prefix):].strip()
    if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Unauthorized")


async def _read_bounded_body(request: Request) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="Request payload too large.")
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.")
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Request payload too large.")
    return body


def _forward_headers(request: Request) -> Dict[str, str]:
    content_type = request.headers.get("content-type")
    return {"Content-Type": content_type} if content_type else {"Content-Type": "application/json"}


@proxy_app.get("/api/tags")
def proxy_tags(request: Request):
    _verify_bearer(request)
    try:
        resp = _session.get(f"{UPSTREAM_OLLAMA_URL}/api/tags", timeout=(CONNECT_TIMEOUT, 10))
        return Response(content=resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type", "application/json"))
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Local Ollama is offline.")


@proxy_app.get("/api/ps")
def proxy_ps(request: Request):
    _verify_bearer(request)
    try:
        resp = _session.get(f"{UPSTREAM_OLLAMA_URL}/api/ps", timeout=(CONNECT_TIMEOUT, 10))
        return Response(content=resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type", "application/json"))
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Local Ollama is offline.")


@proxy_app.post("/api/chat")
async def proxy_chat(request: Request):
    _verify_bearer(request)
    body = await _read_bounded_body(request)
    return _stream_upstream("/api/chat", body, _forward_headers(request))


@proxy_app.post("/api/generate")
async def proxy_generate(request: Request):
    _verify_bearer(request)
    body = await _read_bounded_body(request)
    return _stream_upstream("/api/generate", body, _forward_headers(request))


@proxy_app.post("/api/embed")
async def proxy_embed(request: Request):
    _verify_bearer(request)
    body = await _read_bounded_body(request)
    return _post_upstream("/api/embed", body, _forward_headers(request), timeout=(CONNECT_TIMEOUT, 60))


@proxy_app.post("/api/embeddings")
async def proxy_embeddings(request: Request):
    _verify_bearer(request)
    body = await _read_bounded_body(request)
    return _post_upstream("/api/embeddings", body, _forward_headers(request), timeout=(CONNECT_TIMEOUT, 30))


def _post_upstream(path: str, body: bytes, headers: Dict[str, str], timeout) -> Response:
    try:
        resp = _session.post(f"{UPSTREAM_OLLAMA_URL}{path}", data=body, headers=headers, timeout=timeout)
        return Response(content=resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type", "application/json"))
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Local Ollama is offline.")


def _stream_upstream(path: str, body: bytes, headers: Dict[str, str]) -> StreamingResponse:
    try:
        upstream = _session.post(
            f"{UPSTREAM_OLLAMA_URL}{path}",
            data=body,
            headers=headers,
            stream=True,
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
        )
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Local Ollama is offline.")

    media_type = upstream.headers.get("content-type", "application/x-ndjson")

    def iter_chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=None):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return StreamingResponse(iter_chunks(), status_code=upstream.status_code, media_type=media_type)


def main() -> None:
    if not _configured_api_key():
        raise SystemExit("OLLAMA_API_KEY must be set before starting the Ollama auth proxy.")
    uvicorn.run(proxy_app, host=PROXY_HOST, port=PROXY_PORT, log_level="warning")


if __name__ == "__main__":
    main()
