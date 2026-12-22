"""Multi-user data isolation tests for memory, RAG, conversations, and chat history."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from app.services import auth_service, history_service, memory_service, rag_service, router_service


class _FakeMemoryTable:
    def __init__(self, rows):
        self.rows = rows
        self._op = None
        self._payload = None
        self._filters = []
        self._limit = None

    def select(self, _cols):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def order(self, _col, desc=False):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def _matches(self, row):
        return all(row.get(col) == val for col, val in self._filters)

    def execute(self):
        if self._op == "insert":
            row = {"id": len(self.rows) + 1, **self._payload}
            self.rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self._op == "update":
            updated = []
            for row in self.rows:
                if self._matches(row):
                    row.update(self._payload)
                    updated.append(dict(row))
            return SimpleNamespace(data=updated)
        if self._op == "delete":
            kept = []
            removed = []
            for row in self.rows:
                if self._matches(row):
                    removed.append(dict(row))
                else:
                    kept.append(row)
            self.rows[:] = kept
            return SimpleNamespace(data=removed)
        matched = [dict(r) for r in self.rows if self._matches(r)]
        if self._limit is not None:
            matched = matched[:self._limit]
        return SimpleNamespace(data=matched)


class _FakeMemorySupabase:
    def __init__(self):
        self.rows = []

    def table(self, name):
        assert name == "kaizen_memory"
        return _FakeMemoryTable(self.rows)


class MultiUserIsolationTests(unittest.TestCase):
    def setUp(self):
        memory_service._invalidate_memory_cache()
        history_service.clear_history_cache()
        rag_service._fallback_docs.clear()
        rag_service._fallback_chunks.clear()

    def test_memory_crud_and_identity_isolated_by_owner(self):
        fake_sb = _FakeMemorySupabase()
        with (
            patch.object(memory_service, "supabase", fake_sb),
            patch.object(memory_service, "_owner_col_supported", True),
            patch.object(memory_service, "_category_cols_supported", True),
        ):
            self.assertTrue(memory_service.save_memory("name", "Alice", category="identity", owner_id="user_a"))
            self.assertTrue(memory_service.save_memory("name", "Bob", category="identity", owner_id="user_b"))
            self.assertTrue(memory_service.save_memory("secret_note", "Alpha99", owner_id="user_a"))

            a_mems = memory_service.get_memories(owner_id="user_a")
            b_mems = memory_service.get_memories(owner_id="user_b")
            self.assertEqual({m["memory_value"] for m in a_mems}, {"Alice", "Alpha99"})
            self.assertEqual({m["memory_value"] for m in b_mems}, {"Bob"})

            # User B cannot update or delete User A's memory
            self.assertFalse(memory_service.update_memory("secret_note", "Hacked", owner_id="user_b"))
            self.assertFalse(memory_service.delete_memory("secret_note", owner_id="user_b"))
            self.assertEqual(
                next(m["memory_value"] for m in memory_service.get_memories(owner_id="user_a") if m["memory_key"] == "secret_note"),
                "Alpha99",
            )

            # Identity question uses only the requesting user's memory
            res_a = router_service.process_kaizen_message("What is my name?", owner_id="user_a")
            res_b = router_service.process_kaizen_message("What is my name?", owner_id="user_b")
            self.assertEqual(res_a["answer"], "Your name is Alice.")
            self.assertEqual(res_b["answer"], "Your name is Bob.")

    def test_rag_upload_search_list_and_delete_isolated_by_owner(self):
        with (
            patch.object(rag_service, "is_rag_schema_ready", return_value=False),
            patch.object(rag_service, "generate_embeddings", return_value=None),
            patch.object(rag_service, "generate_query_embedding", return_value=None),
        ):
            doc_a = rag_service.ingest_document("alpha.txt", b"Apollo secret launch code is 9482.", owner_id="user_a")
            doc_b = rag_service.ingest_document("beta.txt", b"Zephyr weather report is sunny.", owner_id="user_b")
            doc_a_id = doc_a["document"]["id"]
            doc_b_id = doc_b["document"]["id"]

            self.assertEqual([d["filename"] for d in rag_service.list_documents(owner_id="user_a")], ["alpha.txt"])
            self.assertEqual([d["filename"] for d in rag_service.list_documents(owner_id="user_b")], ["beta.txt"])

            # User B cannot retrieve User A's chunks
            self.assertEqual(rag_service.retrieve_relevant_chunks("Apollo secret code", owner_id="user_b"), [])
            self.assertEqual(len(rag_service.retrieve_relevant_chunks("Apollo secret code", owner_id="user_a")), 1)

            # User B cannot delete User A's document
            self.assertFalse(rag_service.delete_document(doc_a_id, owner_id="user_b"))
            self.assertEqual(len(rag_service.list_documents(owner_id="user_a")), 1)
            self.assertTrue(rag_service.delete_document(doc_b_id, owner_id="user_b"))

    def test_rag_supabase_rpc_filters_out_other_users_chunks(self):
        fake_rpc_rows = [
            {"id": 1, "document_id": "doc-a", "filename": "alpha.txt", "chunk_index": 0, "content": "Secret A", "similarity": 0.9},
            {"id": 2, "document_id": "doc-b", "filename": "beta.txt", "chunk_index": 0, "content": "Public B", "similarity": 0.85},
        ]
        mock_sb = unittest.mock.MagicMock()
        mock_sb.rpc.return_value.execute.return_value = SimpleNamespace(data=fake_rpc_rows)

        with (
            patch.object(rag_service, "supabase", mock_sb),
            patch.object(rag_service, "is_rag_schema_ready", return_value=True),
            patch.object(rag_service, "generate_query_embedding", return_value=[0.1] * 768),
            patch.object(rag_service, "list_documents", return_value=[{"id": "doc-b", "filename": "beta.txt"}]),
        ):
            chunks = rag_service.retrieve_relevant_chunks("Secret", owner_id="user_b")
            self.assertEqual(len(chunks), 1)
            self.assertEqual(chunks[0]["document_id"], "doc-b")
            rpc_args = mock_sb.rpc.call_args[0][1]
            self.assertEqual(rpc_args["filter_owner_id"], "user_b")
            self.assertEqual(rag_service.retrieve_relevant_chunks("Secret", owner_id=None), [])

    def test_api_endpoints_enforce_user_isolation(self):
        client = TestClient(app)
        token_a = auth_service.create_session({"id": "user_a", "name": "Alice", "email": "a@example.com"})
        token_b = auth_service.create_session({"id": "user_b", "name": "Bob", "email": "b@example.com"})
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # Unauthenticated /rag/query must be rejected
        self.assertEqual(client.post("/rag/query", json={"query": "Apollo"}).status_code, 401)

        with (
            patch.object(rag_service, "is_rag_schema_ready", return_value=False),
            patch.object(rag_service, "generate_embeddings", return_value=None),
            patch.object(rag_service, "generate_query_embedding", return_value=None),
        ):
            upload_res = client.post(
                "/rag/upload",
                headers=headers_a,
                files={"file": ("private_a.txt", b"Private A content 777", "text/plain")},
            )
            self.assertEqual(upload_res.status_code, 200)
            doc_id = upload_res.json()["document"]["id"]

            # User B cannot see, query, or delete User A's document
            self.assertEqual(client.get("/rag/documents", headers=headers_b).json()["documents"], [])
            self.assertEqual(client.post("/rag/query", headers=headers_b, json={"query": "Private 777"}).json()["chunks"], [])
            self.assertEqual(client.delete(f"/rag/documents/{doc_id}", headers=headers_b).status_code, 404)

    def test_history_cache_is_scoped_by_owner(self):
        history_service._append_cache([{"role": "user", "message": "Alice secret"}], conversation_id=None, owner_id="user_a")
        with patch.object(history_service, "_has_owner_id_column", return_value=False):
            self.assertEqual(history_service.get_chat_history(owner_id="user_b"), [])
            self.assertEqual(len(history_service.get_chat_history(owner_id="user_a")), 1)

    def test_security_routes_require_auth_and_isolate_actions_settings(self):
        from app.core import config
        from app.tools import action_service
        from app.services import feedback_service

        client = TestClient(app)
        token_a = auth_service.create_session({"id": "user_a", "name": "Alice", "email": "a@example.com"})
        token_b = auth_service.create_session({"id": "user_b", "name": "Bob", "email": "b@example.com"})
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # 1. Unauthenticated requests must be rejected with 401
        self.assertEqual(client.post("/search", json={"query": "test"}).status_code, 401)
        self.assertEqual(client.post("/action", json={"action": "list_files", "target": "."}).status_code, 401)
        self.assertEqual(client.post("/actions/propose", json={"action": "open_app", "target": "notepad"}).status_code, 401)
        self.assertEqual(client.post("/actions/confirm", json={"action_id": "x", "approved": True}).status_code, 401)
        self.assertEqual(client.get("/actions/logs").status_code, 401)
        self.assertEqual(client.get("/feedback").status_code, 401)
        self.assertEqual(client.get("/feedback/summary").status_code, 401)

        # 2. Pending actions and logs are isolated per user
        with patch.object(action_service, "_is_action_schema_ready", return_value=False):
            action_service._fallback_logs.clear()
            propose_res = client.post(
                "/actions/propose",
                headers=headers_a,
                json={"action": "open_app", "target": "notepad", "explanation": "Open Notepad"},
            )
            self.assertEqual(propose_res.status_code, 200)
            action_id = propose_res.json()["pending_action"]["action_id"]

            # User B cannot confirm or cancel User A's pending action
            wrong_confirm = client.post(
                "/actions/confirm",
                headers=headers_b,
                json={"action_id": action_id, "approved": False},
            )
            self.assertEqual(wrong_confirm.json()["status"], "error")

            # User A can still cancel their own pending action
            ok_confirm = client.post(
                "/actions/confirm",
                headers=headers_a,
                json={"action_id": action_id, "approved": False},
            )
            self.assertEqual(ok_confirm.json()["status"], "cancelled")

            # User B does not see User A's action logs
            self.assertEqual(len(client.get("/actions/logs", headers=headers_a).json()["logs"]), 1)
            self.assertEqual(client.get("/actions/logs", headers=headers_b).json()["logs"], [])

        # 3. Feedback is isolated per user
        with patch.object(feedback_service, "is_feedback_schema_ready", return_value=False):
            feedback_service._fallback_feedback.clear()
            fb_res = client.post(
                "/feedback",
                headers=headers_a,
                json={"question": "q1", "answer": "a1", "rating": "correct"},
            )
            self.assertEqual(fb_res.status_code, 200)
            self.assertEqual(len(client.get("/feedback", headers=headers_a).json()["feedback"]), 1)
            self.assertEqual(client.get("/feedback", headers=headers_b).json()["feedback"], [])
            self.assertEqual(client.get("/feedback/summary", headers=headers_b).json()["total_evaluated"], 0)

        # 4. Deployed server blocks file access and app opening for non-admin users
        with patch.dict("os.environ", {"RENDER": "true", "KAIZEN_ADMIN_EMAIL": "admin@example.com"}):
            self.assertEqual(
                client.post("/action", headers=headers_b, json={"action": "read_file", "target": "requirements.txt"}).status_code,
                403,
            )
            self.assertEqual(
                client.post("/action", headers=headers_b, json={"action": "open_app", "target": "notepad"}).status_code,
                403,
            )
            self.assertEqual(
                client.post("/actions/propose", headers=headers_b, json={"action": "open_app", "target": "notepad"}).status_code,
                403,
            )

        # 5. Per-user settings isolation
        with patch.object(config, "USER_SETTINGS_FILE", config.BASE_DIR / ".test_user_settings.json"):
            try:
                client.put("/settings", headers=headers_a, json={"theme": "light"})
                self.assertEqual(client.get("/settings", headers=headers_a).json()["settings"]["theme"], "light")
                self.assertNotEqual(client.get("/settings", headers=headers_b).json()["settings"]["theme"], "light")
            finally:
                test_file = config.BASE_DIR / ".test_user_settings.json"
                if test_file.exists():
                    test_file.unlink()


if __name__ == "__main__":
    unittest.main()
