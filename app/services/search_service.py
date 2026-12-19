"""Controlled internet search and webpage retrieval service for KAIZEN."""

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import requests
from ddgs import DDGS
from lxml import html as lxml_html
import ipaddress
import socket

from app.core.config import SETTINGS


logger = logging.getLogger("KAIZEN")
_search_cache_lock = threading.Lock()
_search_cache = {}
_page_cache = {}
_SEARCH_CACHE_TTL_SECONDS = 15 * 60


def _cache_key(query: str, max_results: int) -> str:
    return f"{query.strip().lower()}::{max_results}"


def should_search_web(question: str) -> bool:
    """Decide whether a question needs external current information."""
    text = (question or "").strip().lower()
    if not text:
        return False

    current_markers = (
        "latest", "current", "now", "2025", "2026", "2027",
        "recent", "new release", "update", "news", "breaking",
        "price", "stock", "weather", "statistic", "statistics",
        "released", "launch", "election", "chief minister", "president",
        "latest ai", "current technology", "updated",
    )
    tanglish_markers = (
        "ippo", "ipo", "intha", "indha", "latest", "current",
        "சமீபத்திய", "இன்றைய", "தற்போதைய",
    )
    if re.search(
        r"^(?:search\s+(?:web|online|internet|for)\b|google\b|find\s+online\b|"
        r"internet\s+la\s+paaru\b|net\s+la\s+search\b)",
        text,
    ):
        return True
    if "today" in text and any(marker in text for marker in ("weather", "news", "stock", "price", "latest", "current")):
        return True
    if any(marker in text for marker in current_markers + tanglish_markers):
        return True
    return False


def web_search(query: str, max_results: int = 5):
    if not SETTINGS.get("web_search_enabled", True):
        return {"status": "disabled", "message": "Web search is disabled in settings."}
    key = _cache_key(query, max_results)
    now = time.monotonic()
    with _search_cache_lock:
        cached = _search_cache.get(key)
        if cached and now - cached["time"] < _SEARCH_CACHE_TTL_SECONDS:
            return dict(cached["value"])

    try:
        with DDGS(timeout=8) as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
        output = [
            {
                "title": item.get("title", ""),
                "url": item.get("href", ""),
                "snippet": item.get("body", ""),
            }
            for item in results
        ]
        output_result = {
            "status": "success",
            "query": query,
            "total_results": len(output),
            "results": output,
        }
        with _search_cache_lock:
            _search_cache[key] = {"time": now, "value": output_result}
        return output_result
    except Exception as error:
        logger.error("Web search error: %s", error)
        return {"status": "error", "message": "Web search failed. Check internet connection."}


def fetch_webpage_text(url: str, max_chars: int = 2400):
    """Fetch and extract readable body text from a public HTTP(S) page."""
    if not SETTINGS.get("web_search_enabled", True):
        return {"status": "disabled", "message": "Web access is disabled in settings."}

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"status": "error", "message": "Invalid URL."}

    # Block loopback/private targets to avoid SSRF against local services.
    host = (parsed.hostname or "").lower()
    try:
        addresses = {socket.gethostbyname(host)}
    except socket.gaierror:
        addresses = set()
    blocked = host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
    for address in addresses:
        try:
            if ipaddress.ip_address(address).is_private or ipaddress.ip_address(address).is_loopback:
                blocked = True
        except ValueError:
            pass
    if blocked:
        return {"status": "denied", "message": "Private or local network URLs cannot be fetched."}

    page_key = f"{url.strip()}::{max_chars}"
    now = time.monotonic()
    with _search_cache_lock:
        cached_page = _page_cache.get(page_key)
        if cached_page and now - cached_page["time"] < _SEARCH_CACHE_TTL_SECONDS:
            return dict(cached_page["value"])

    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "KAIZEN-AI-Assistant/2.0"},
            timeout=(2, 5),
        )
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "").lower()
        if "text/html" not in content_type and "text/plain" not in content_type:
            return {"status": "error", "message": f"Unsupported page content type: {content_type}"}

        if "text/plain" in content_type:
            cleaned = re.sub(r"\s+", " ", resp.text).strip()
        else:
            doc = lxml_html.fromstring(resp.content)
            for tag in doc.xpath("//script|//style|//noscript|//nav|//footer|//header"):
                tag.drop_tree()
            cleaned = re.sub(r"\s+", " ", doc.text_content() or "").strip()

        page_result = {
            "status": "success",
            "url": url,
            "content": cleaned[:max_chars],
        }
        with _search_cache_lock:
            _page_cache[page_key] = {"time": now, "value": page_result}
        return page_result
    except Exception as error:
        logger.warning("Webpage fetch error for %s: %s", url, error)
        return {"status": "error", "message": "Could not retrieve the webpage."}
