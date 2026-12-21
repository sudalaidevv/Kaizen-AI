"""Modular Agentic Task Planner & Tool Orchestrator for KAIZEN AI."""

import re
from typing import Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.core.config import SETTINGS
from app.services.feedback_service import get_relevant_feedback
from app.services.rag_service import retrieve_relevant_chunks
from app.services.search_service import fetch_webpage_text, web_search
from app.tools.action_service import (
    list_workspace_files,
    propose_action,
    search_workspace_files,
)


DOC_QUERY_HINT_RE = re.compile(
    r"\b(document|documents|doc|pdf|file|uploaded|knowledge\s+base|notes|according\s+to|in\s+my\s+file)\b",
    re.IGNORECASE,
)


def plan_agent_context(question: str, owner_id: Optional[str] = None) -> Dict[str, object]:
    """Gather relevant RAG document chunks and past correction hints without unnecessary overhead."""
    sources: List[Dict[str, str]] = []
    context_sections: List[str] = []

    if SETTINGS.get("rag_enabled", True):
        chunks = retrieve_relevant_chunks(question, top_k=4, similarity_threshold=0.28, owner_id=owner_id)
        if chunks:
            doc_lines = []
            seen_files = set()
            for idx, chunk in enumerate(chunks, 1):
                fname = str(chunk.get("filename", "Document"))
                doc_lines.append(f"[Doc {idx}: {fname}]\n{chunk.get('content', '')}")
                if fname not in seen_files:
                    seen_files.add(fname)
                    sources.append({"type": "document", "label": fname, "detail": f"similarity={chunk.get('similarity', 'match')}"})
            context_sections.append(
                "UPLOADED KNOWLEDGE BASE CONTEXT (cite filenames when used; if insufficient, state what is missing):\n"
                + "\n\n".join(doc_lines)
            )
        elif DOC_QUERY_HINT_RE.search(question):
            context_sections.append(
                "NOTE: No matching content was found in uploaded documents. Tell the user clearly if the answer is not in their uploaded documents."
            )

    corrections = get_relevant_feedback(question, limit=2)
    if corrections:
        corr_lines = [
            f"- Correct answer to a similar past question '{c.get('question', '')}': {c.get('correction', '')}"
            for c in corrections
        ]
        context_sections.append(
            "USER-CORRECTED ANSWERS (these corrections take priority over guessing; "
            "for the same or a similar question, return the corrected answer directly):\n"
            + "\n".join(corr_lines)
        )

    return {
        "extra_context": "\n\n".join(context_sections) if context_sections else None,
        "sources": sources,
    }


def detect_agentic_action(question: str) -> Optional[Dict[str, object]]:
    """Detect natural-language requests for workspace inspection or permissioned PC actions."""
    text = question.strip()
    lower = text.lower()

    # Read-only workspace inspection
    if re.match(r"^(?:list|show)\s+(?:project|workspace)\s+files$", lower):
        res = list_workspace_files(".")
        if res["status"] == "success":
            items = "\n".join(f"- [{e['type']}] {e['path']}" for e in res["entries"][:25])
            return {"task": "workspace", "answer": f"Workspace files:\n{items}", "sources": []}
        return {"task": "workspace", "answer": res.get("message", "Could not list files."), "sources": []}

    find_match = re.match(r"^(?:find|search)\s+file\s+(.+)$", text, flags=re.IGNORECASE)
    if find_match:
        res = search_workspace_files(find_match.group(1).strip())
        matches = res.get("matches", [])
        if not matches:
            return {"task": "workspace", "answer": f"No files matched '{find_match.group(1).strip()}'.", "sources": []}
        items = "\n".join(f"- [{m['type']}] {m['path']}" for m in matches)
        return {"task": "workspace", "answer": f"Matching workspace files:\n{items}", "sources": []}

    # Permissioned modifying / desktop automation requests -> ALWAYS propose first, never auto-execute
    open_app_match = re.match(r"^open\s+(chrome|notepad|vs\s*code|calculator|explorer)\s*$", lower)
    if open_app_match:
        app_name = "vs code" if "code" in open_app_match.group(1) else open_app_match.group(1)
        proposal = propose_action("open_app", app_name)
        return {
            "task": "action_proposal",
            "answer": f"Permission required: {proposal['explanation']} Click Approve to run it.",
            "pending_action": proposal,
            "sources": [],
        }

    open_folder_match = re.match(r"^open\s+(desktop|documents|workspace|kaizen)\s+folder\s*$", lower)
    if open_folder_match:
        folder_name = open_folder_match.group(1)
        proposal = propose_action("open_folder", folder_name)
        return {
            "task": "action_proposal",
            "answer": f"Permission required: {proposal['explanation']} Click Approve to open it.",
            "pending_action": proposal,
            "sources": [],
        }

    create_folder_match = re.match(r"^create\s+folder\s+([a-zA-Z0-9_.\-/\\]+)\s*$", text, flags=re.IGNORECASE)
    if create_folder_match:
        folder_target = create_folder_match.group(1)
        proposal = propose_action("create_folder", folder_target)
        return {
            "task": "action_proposal",
            "answer": f"Permission required: {proposal['explanation']} Click Approve to create it.",
            "pending_action": proposal,
            "sources": [],
        }

    return None


def enrich_search_results(query: str, max_results: int = 3) -> Dict[str, object]:
    """Run web search and fetch a small set of relevant pages in parallel."""
    search_res = web_search(query, max_results=max_results)
    if search_res.get("status") != "success" or not search_res.get("results"):
        return search_res

    results = search_res["results"][:3]
    def fetch_result(index_url):
        index, url = index_url
        page = fetch_webpage_text(url, max_chars=800)
        if page.get("status") == "success" and page.get("content"):
            return index, page["content"]
        return index, ""

    fetch_limit = min(max_results, 5)
    indexed_urls = [
        (index, item.get("url", ""))
        for index, item in enumerate(results)
        if item.get("url")
    ][:fetch_limit]
    with ThreadPoolExecutor(max_workers=min(3, max(1, len(indexed_urls)))) as executor:
        futures = [executor.submit(fetch_result, item) for item in indexed_urls]
        for future in as_completed(futures):
            index, excerpt = future.result()
            if excerpt:
                results[index]["page_excerpt"] = excerpt
    return search_res
