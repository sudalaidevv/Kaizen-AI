-- KAIZEN AI Complete Non-Destructive Schema Migration
-- Preserves all existing rows in chat_history (181+ rows) and kaizen_memory.
-- Run this script once in your Supabase SQL Editor.

-- 1. Enable pgvector for RAG embeddings
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Conversations table for isolated chat sessions
CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL DEFAULT 'New Conversation',
    summary TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE conversations
ADD COLUMN IF NOT EXISTS owner_id TEXT;

CREATE INDEX IF NOT EXISTS idx_conversations_owner_id
ON conversations(owner_id, updated_at DESC);

-- 3. Associate chat_history rows with conversations (nullable for legacy rows)
ALTER TABLE chat_history
ADD COLUMN IF NOT EXISTS conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS idx_chat_history_conversation_id
ON chat_history(conversation_id, id);

ALTER TABLE chat_history
ADD COLUMN IF NOT EXISTS owner_id TEXT;

CREATE INDEX IF NOT EXISTS idx_chat_history_owner_id
ON chat_history(owner_id, created_at DESC);

-- 4. Upgrade kaizen_memory with categories and metadata
ALTER TABLE kaizen_memory
ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'general';

ALTER TABLE kaizen_memory
ADD COLUMN IF NOT EXISTS importance INTEGER NOT NULL DEFAULT 3;

ALTER TABLE kaizen_memory
ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'user';

ALTER TABLE kaizen_memory
ADD COLUMN IF NOT EXISTS owner_id TEXT;

CREATE INDEX IF NOT EXISTS idx_kaizen_memory_owner_id
ON kaizen_memory(owner_id);

CREATE INDEX IF NOT EXISTS idx_kaizen_memory_category
ON kaizen_memory(category);

ALTER TABLE kaizen_memory
DROP CONSTRAINT IF EXISTS kaizen_memory_memory_key_key;

CREATE UNIQUE INDEX IF NOT EXISTS idx_kaizen_memory_owner_key
ON kaizen_memory (COALESCE(owner_id, ''), memory_key);

-- 5. RAG Knowledge Base tables
CREATE TABLE IF NOT EXISTS rag_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    filename TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE rag_documents
ADD COLUMN IF NOT EXISTS owner_id TEXT;

CREATE INDEX IF NOT EXISTS idx_rag_documents_owner_id
ON rag_documents(owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS document_chunks (
    id BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES rag_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding vector(768),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id
ON document_chunks(document_id, chunk_index);

-- 6. Remove legacy unscoped RPC if present (owner-scoped RPC is created separately)
DROP FUNCTION IF EXISTS match_document_chunks(vector(768), integer, double precision);

-- 7. User Feedback & Evaluation table
CREATE TABLE IF NOT EXISTS kaizen_feedback (
    id BIGSERIAL PRIMARY KEY,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    rating TEXT NOT NULL CHECK (rating IN ('correct', 'incorrect')),
    correction TEXT,
    failure_category TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE kaizen_feedback
ADD COLUMN IF NOT EXISTS owner_id TEXT;

CREATE INDEX IF NOT EXISTS idx_kaizen_feedback_owner_id
ON kaizen_feedback(owner_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_kaizen_feedback_rating
ON kaizen_feedback(rating, created_at DESC);

-- 8. Permissioned Automation Action Logs
CREATE TABLE IF NOT EXISTS action_logs (
    id BIGSERIAL PRIMARY KEY,
    action_type TEXT NOT NULL,
    target TEXT NOT NULL,
    status TEXT NOT NULL,
    explanation TEXT,
    details TEXT,
    approved_by_user BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE action_logs
ADD COLUMN IF NOT EXISTS owner_id TEXT;

CREATE INDEX IF NOT EXISTS idx_action_logs_owner_id
ON action_logs(owner_id, created_at DESC);
