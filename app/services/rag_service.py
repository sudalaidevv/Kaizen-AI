"""RAG document ingestion, chunking, pgvector search, and lexical fallback."""

import io
import json
import logging
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4

from app.core.config import (
    ALLOWED_UPLOAD_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    RAG_CHUNK_OVERLAP,
    RAG_CHUNK_SIZE,
    RAG_TOP_K,
    SETTINGS,
)
from app.core.database import supabase
from app.services.embedding_service import (
    generate_embeddings,
    generate_query_embedding,
    get_active_embedding_model,
    is_embedding_model_available,
)

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None


logger = logging.getLogger("KAIZEN")

_rag_lock = threading.Lock()
_fallback_docs: Dict[str, Dict[str, object]] = {}
_fallback_chunks: List[Dict[str, object]] = []
_rag_schema_supported: Optional[bool] = None


def is_rag_schema_ready() -> bool:
    global _rag_schema_supported
    if _rag_schema_supported is not None:
        return _rag_schema_supported
    try:
        supabase.table("rag_documents").select("id").limit(1).execute()
        _rag_schema_supported = True
    except Exception:
        _rag_schema_supported = False
    return _rag_schema_supported


def extract_text_from_bytes(filename: str, raw_bytes: bytes) -> str:
    """Extract readable plain text from uploaded TXT, MD, CSV, JSON, or PDF files."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File exceeds maximum size limit of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    if ext == ".pdf":
        if PdfReader is None:
            raise RuntimeError("PDF extraction requires 'pypdf'. Install it in venv to parse PDF files.")
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n\n".join(p.strip() for p in pages if p.strip())
    elif ext == ".json":
        decoded = raw_bytes.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(decoded)
            text = json.dumps(parsed, indent=2, ensure_ascii=False)
        except json.JSONDecodeError:
            text = decoded
    else:
        text = raw_bytes.decode("utf-8", errors="replace")

    cleaned = re.sub(r"\r\n?", "\n", text).strip()
    if not cleaned:
        raise ValueError("No extractable text was found in this document.")
    return cleaned


def chunk_text(
    text: str,
    chunk_size: int = RAG_CHUNK_SIZE,
    overlap: int = RAG_CHUNK_OVERLAP,
) -> List[str]:
    """Split text into overlapping sentence/paragraph-aware chunks."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: List[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > chunk_size:
            sentences = re.split(r"(?<=[.!?])\s+", para)
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if len(current) + len(sent) + 1 <= chunk_size:
                    current = f"{current} {sent}".strip()
                else:
                    if current:
                        chunks.append(current)
                        tail = current[-overlap:] if overlap > 0 else ""
                        current = f"{tail} {sent}".strip()
                    else:
                        for i in range(0, len(sent), max(1, chunk_size - overlap)):
                            chunks.append(sent[i:i + chunk_size])
                        current = ""
            continue

        if len(current) + len(para) + 2 <= chunk_size:
            current = f"{current}\n\n{para}".strip()
        else:
            if current:
                chunks.append(current)
                tail = current[-overlap:] if overlap > 0 else ""
                current = f"{tail}\n\n{para}".strip()
            else:
                current = para

    if current:
        chunks.append(current)
    return chunks


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def ingest_document(
    filename: str,
    raw_bytes: bytes,
    owner_id: Optional[str] = None,
) -> Dict[str, object]:
    """Extract, chunk, embed (when available), and store a knowledge base document."""
    safe_name = Path(filename).name
    text = extract_text_from_bytes(safe_name, raw_bytes)
    chunks = chunk_text(text)
    embeddings = generate_embeddings(chunks)
    has_vectors = embeddings is not None and len(embeddings) == len(chunks)

    doc_id = str(uuid4())
    now = datetime.now(timezone.utc).isoformat()
    doc_record: Dict[str, object] = {
        "id": doc_id,
        "filename": safe_name,
        "file_type": Path(safe_name).suffix.lower().lstrip("."),
        "file_size": len(raw_bytes),
        "chunk_count": len(chunks),
        "created_at": now,
    }
    if owner_id:
        doc_record["owner_id"] = owner_id

    storage = "local_fallback"
    if is_rag_schema_ready():
        try:
            supabase.table("rag_documents").insert(doc_record).execute()
            rows = []
            for idx, chunk in enumerate(chunks):
                meta: Dict[str, object] = {"filename": safe_name}
                if owner_id:
                    meta["owner_id"] = owner_id
                row: Dict[str, object] = {
                    "document_id": doc_id,
                    "chunk_index": idx,
                    "content": chunk,
                    "metadata": meta,
                }
                if has_vectors:
                    row["embedding"] = embeddings[idx]  # type: ignore[index]
                rows.append(row)
            supabase.table("document_chunks").insert(rows).execute()
            storage = "supabase"
        except Exception as error:
            logger.error("RAG Supabase ingest failed, falling back locally: %s", error)

    if storage == "local_fallback":
        with _rag_lock:
            _fallback_docs[doc_id] = doc_record
            for idx, chunk in enumerate(chunks):
                _fallback_chunks.append({
                    "id": len(_fallback_chunks) + 1,
                    "document_id": doc_id,
                    "owner_id": owner_id,
                    "filename": safe_name,
                    "chunk_index": idx,
                    "content": chunk,
                    "embedding": embeddings[idx] if has_vectors else None,  # type: ignore[index]
                })

    return {
        "status": "success",
        "document": doc_record,
        "embeddings_generated": has_vectors,
        "embedding_model": get_active_embedding_model() if has_vectors else None,
        "storage": storage,
    }


def list_documents(owner_id: Optional[str] = None) -> List[Dict[str, object]]:
    if is_rag_schema_ready():
        try:
            query = supabase.table("rag_documents").select(
                "id, filename, file_type, file_size, chunk_count, created_at, owner_id"
            )
            if owner_id:
                query = query.eq("owner_id", owner_id)
            res = query.order("created_at", desc=True).execute()
            return res.data or []
        except Exception as error:
            logger.warning("RAG list documents failed: %s", error)

    with _rag_lock:
        docs = [
            d for d in _fallback_docs.values()
            if not owner_id or d.get("owner_id") == owner_id
        ]
    docs.sort(key=lambda d: str(d.get("created_at", "")), reverse=True)
    return docs


def delete_document(doc_id: str, owner_id: Optional[str] = None) -> bool:
    deleted = False
    if is_rag_schema_ready():
        try:
            query = supabase.table("rag_documents").delete().eq("id", doc_id)
            if owner_id:
                query = query.eq("owner_id", owner_id)
            res = query.execute()
            deleted = bool(res.data)
        except Exception as error:
            logger.warning("RAG delete document failed: %s", error)

    with _rag_lock:
        if doc_id in _fallback_docs:
            doc = _fallback_docs[doc_id]
            if owner_id and doc.get("owner_id") != owner_id:
                return deleted
            del _fallback_docs[doc_id]
            _fallback_chunks[:] = [c for c in _fallback_chunks if c.get("document_id") != doc_id]
            deleted = True
    return deleted


def _lexical_rank(query: str, chunks: List[Dict[str, object]], top_k: int) -> List[Dict[str, object]]:
    tokens = set(re.findall(r"[a-zA-Z0-9\u0B80-\u0BFF]{2,}", query.lower()))
    if not tokens:
        return []
    scored = []
    for chunk in chunks:
        content = str(chunk.get("content", ""))
        c_tokens = set(re.findall(r"[a-zA-Z0-9\u0B80-\u0BFF]{2,}", content.lower()))
        overlap = len(tokens & c_tokens)
        if overlap > 0:
            score = overlap / math.sqrt(max(1, len(c_tokens)))
            scored.append({**chunk, "similarity": round(score, 4)})
    scored.sort(key=lambda item: float(item.get("similarity", 0)), reverse=True)
    return scored[:top_k]


def retrieve_relevant_chunks(
    query: str,
    top_k: int = RAG_TOP_K,
    similarity_threshold: float = 0.25,
    owner_id: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Retrieve the most relevant document chunks scoped to owner_id."""
    if not SETTINGS.get("rag_enabled", True) or not (query or "").strip():
        return []

    query_vec = generate_query_embedding(query)

    if is_rag_schema_ready():
        if not owner_id:
            return []

        docs_map = {str(d["id"]): d["filename"] for d in list_documents(owner_id=owner_id)}
        if not docs_map:
            return []

        if query_vec is not None:
            try:
                res = supabase.rpc(
                    "match_document_chunks",
                    {
                        "query_embedding": query_vec,
                        "filter_owner_id": owner_id,
                        "match_count": top_k,
                        "similarity_threshold": similarity_threshold,
                    },
                ).execute()
                if res.data:
                    filtered = [
                        row for row in res.data
                        if str(row.get("document_id")) in docs_map
                    ]
                    if filtered:
                        return filtered[:top_k]
            except Exception as error:
                logger.warning("RAG pgvector RPC failed, trying lexical fallback: %s", error)

        # Lexical fallback over Supabase chunks scoped to the owner's documents.
        try:
            res = (
                supabase.table("document_chunks")
                .select("id, document_id, chunk_index, content")
                .in_("document_id", list(docs_map.keys()))
                .limit(200)
                .execute()
            )
            rows = [
                {**r, "filename": docs_map.get(str(r.get("document_id")), "Document")}
                for r in (res.data or [])
            ]
            return _lexical_rank(query, rows, top_k)
        except Exception as error:
            logger.warning("RAG Supabase lexical fallback failed: %s", error)

    with _rag_lock:
        local_chunks = [
            c for c in _fallback_chunks
            if not owner_id or c.get("owner_id") == owner_id
        ]

    if not local_chunks:
        return []

    if query_vec is not None and any(c.get("embedding") for c in local_chunks):
        scored = []
        for c in local_chunks:
            vec = c.get("embedding")
            if isinstance(vec, list):
                sim = _cosine_similarity(query_vec, vec)
                if sim >= similarity_threshold:
                    scored.append({**{k: v for k, v in c.items() if k != "embedding"}, "similarity": round(sim, 4)})
        if scored:
            scored.sort(key=lambda item: float(item["similarity"]), reverse=True)
            return scored[:top_k]

    return _lexical_rank(query, [{k: v for k, v in c.items() if k != "embedding"} for c in local_chunks], top_k)


def get_rag_status(owner_id: Optional[str] = None) -> Dict[str, object]:
    return {
        "schema_ready": is_rag_schema_ready(),
        "embedding_model": get_active_embedding_model(),
        "embedding_model_available": is_embedding_model_available(),
        "pdf_supported": PdfReader is not None,
        "document_count": len(list_documents(owner_id=owner_id)),
    }
