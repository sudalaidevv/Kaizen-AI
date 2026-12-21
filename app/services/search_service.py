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


def _normalize_result_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/go/"):
        return f"https://search.brave.com{url}"
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    return ""


def web_search(query: str, max_results: int = 5):
    if not SETTINGS.get("web_search_enabled", True):
        return {"status": "disabled", "message": "Web search is disabled in settings."}
    key = _cache_key(query, max_results)
    now = time.monotonic()
    with _search_cache_lock:
        cached = _search_cache.get(key)
        if cached and now - cached["time"] < _SEARCH_CACHE_TTL_SECONDS:
            return dict(cached["value"])

    backends = ("yahoo", "duckduckgo", "startpage", "mojeek", "brave", "auto")
    last_error = None
    no_results_seen = False

    for backend in backends:
        try:
            with DDGS(timeout=10) as ddgs:
                results = list(ddgs.text(query, max_results=max_results, backend=backend))
            output = []
            for item in results:
                href = _normalize_result_url(item.get("href", ""))
                if not href:
                    continue
                output.append({
                    "title": item.get("title", "") or href,
                    "url": href,
                    "snippet": item.get("body", ""),
                })
            if not output:
                no_results_seen = True
                continue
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
            last_error = error
            err_text = str(error).lower()
            if "no results found" in err_text:
                no_results_seen = True
                logger.info("Web search backend '%s' returned no results for %r", backend, query)
                continue
            logger.warning("Web search backend '%s' failed: %s", backend, error)

    if no_results_seen and (last_error is None or "no results found" in str(last_error).lower()):
        return {
            "status": "success",
            "query": query,
            "total_results": 0,
            "results": [],
        }

    error_detail = str(last_error) if last_error else "Unknown search error"
    logger.error("Web search error across all backends: %s", error_detail)
    lowered = error_detail.lower()
    if "timeout" in lowered or "timed out" in lowered:
        message = "Web search timed out while contacting the search provider. Please try again."
    elif "ratelimit" in lowered or "rate limit" in lowered or "429" in lowered:
        message = "Web search is temporarily rate-limited by the search provider. Please try again shortly."
    elif "dns" in lowered or "connect" in lowered or "offline" in lowered:
        message = f"Unable to reach the web search provider ({error_detail})."
    else:
        message = f"Web search failed: {error_detail}"
    return {"status": "error", "message": message}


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
