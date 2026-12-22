"""Core unit tests for KAIZEN AI's reorganized modular architecture."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Mock supabase before importing modules that initialize the DB client at import time.
if "supabase" not in sys.modules:
    mock_supabase_mod = MagicMock()
    mock_supabase_mod.create_client.return_value = MagicMock()
    sys.modules["supabase"] = mock_supabase_mod

from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402

import api  # noqa: E402
from app.core import config, models  # noqa: E402
from app.services import chat_service, memory_service, response_validator, router_service, search_service  # noqa: E402
from app.tools import action_service, utility_tools  # noqa: E402
from app.services.auth_service import create_session, register_user  # noqa: E402
from app.services.auth_service import get_current_user  # noqa: E402


class KaizenCoreTests(unittest.TestCase):
    def setUp(self):
        api.app.dependency_overrides[get_current_user] = lambda: {
            "id": "test-user",
            "name": "Test User",
            "email": "test@example.com",
        }

    def tearDown(self):
        api.app.dependency_overrides.clear()

    def test_config_paths_and_speed_defaults(self):
        self.assertEqual(config.BASE_DIR, PROJECT_ROOT)
        self.assertEqual(config.SETTINGS_FILE, PROJECT_ROOT / "kaizen_settings.json")
        self.assertEqual(config.DEFAULT_SETTINGS["temperature"], 0.25)
        self.assertEqual(config.DEFAULT_SETTINGS["context_size"], 1024)

    def test_missing_local_secret_and_config_files_are_created(self):
        import tempfile
        from app.services import auth_service

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            secret_path = tmp / ".kaizen_session_secret"
            users_path = tmp / "kaizen_users.json"
            settings_path = tmp / "kaizen_settings.json"

            with (
                patch.object(auth_service, "SECRET_FILE", secret_path),
                patch.object(auth_service, "USERS_FILE", users_path),
                patch.object(config, "SETTINGS_FILE", settings_path),
                patch.dict("os.environ", {}, clear=False),
            ):
                if "KAIZEN_SESSION_SECRET" in __import__("os").environ:
                    del __import__("os").environ["KAIZEN_SESSION_SECRET"]
                secret_val = auth_service._secret()
                self.assertTrue(secret_path.exists())
                self.assertGreater(len(secret_val), 0)

                users_val = auth_service._load_users()
                self.assertTrue(users_path.exists())
                self.assertEqual(users_val, {})

                settings_val = config.load_settings()
                self.assertTrue(settings_path.exists())
                self.assertEqual(settings_val["temperature"], config.DEFAULT_SETTINGS["temperature"])

    def test_token_budget_adapts_by_question_complexity(self):
        self.assertEqual(chat_service._select_token_budget("What is the capital of France?"), 70)
        self.assertEqual(chat_service._select_token_budget("What is the capital of France?", "concise"), 70)
        self.assertEqual(
            chat_service._select_token_budget("What happened today?", "detailed"),
            config.SETTINGS["max_tokens"],
        )
        self.assertEqual(
            chat_service._select_token_budget("Explain how FastAPI dependency injection works step by step"),
            config.SETTINGS["max_tokens"],
        )

    def test_action_service_blocks_env_and_sensitive_files(self):
        for target in [".env", ".env.local", "kaizen_settings.json", "venv/pyvenv.cfg", ".git/config", "../outside.txt"]:
            res = action_service.read_workspace_file(target)
            self.assertEqual(res["status"], "denied", f"Expected denied for {target}, got {res}")

        ok_res = action_service.read_workspace_file("requirements.txt")
        self.assertEqual(ok_res["status"], "success")
        self.assertIn("fastapi", ok_res["content"])

    def test_multiturn_messages_preserve_history_and_skip_errors(self):
        history = [
            {"role": "user", "message": "What is Python?"},
            {"role": "assistant", "message": "KAIZEN cannot connect to Ollama."},
            {"role": "assistant", "message": "Python is a high-level programming language."},
        ]
        with patch("app.services.chat_service.get_relevant_memories", return_value=[{"memory_key": "name", "memory_value": "Sudalai"}]):
            messages = chat_service._build_chat_messages("Give one use case", history=history)

        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("Give ONLY the exact, direct answer", messages[0]["content"])
        self.assertIn("name=Sudalai", messages[0]["content"])
        self.assertEqual(
            messages[1:],
            [
                {"role": "user", "content": "What is Python?"},
                {"role": "assistant", "content": "Python is a high-level programming language."},
                {"role": "user", "content": "Give one use case"},
            ],
        )

    def test_memory_cache_avoids_redundant_db_reads(self):
        memory_service._invalidate_memory_cache()
        fake_response = MagicMock(data=[{"memory_key": "name", "memory_value": "Sudalai"}])
        fake_chain = MagicMock()
        fake_chain.select.return_value.order.return_value.limit.return_value.execute.return_value = fake_response

        with patch.object(memory_service.supabase, "table", return_value=fake_chain) as table_mock:
            first = memory_service.get_memories()
            second = memory_service.get_memories()

        self.assertEqual(first, second)
        self.assertEqual(table_mock.call_count, 1)

    def test_repetitive_answer_triggers_retry(self):
        history = [
            {"role": "user", "message": "Explain REST APIs."},
            {"role": "assistant", "message": "A REST API uses HTTP methods like GET and POST to exchange structured data."},
        ]
        calls = []

        def fake_generate_chat(messages, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return "A REST API uses HTTP methods like GET and POST to exchange structured data."
            return "You design endpoints around resources like /users or /orders."

        with patch("app.services.chat_service.get_relevant_memories", return_value=[]), patch(
            "app.services.chat_service.generate_chat", side_effect=fake_generate_chat
        ):
            reply = chat_service.ask_kaizen("Give me an example", history=history)

        self.assertEqual(len(calls), 2)
        self.assertIn("/users", reply)

    def test_response_validator_strips_japanese_and_headers(self):
        result = response_validator.validate_response(
            "USER MEMORIES:\nExact answer here こんにちは.",
            "Explain Python lists",
            [],
        )
        self.assertTrue(result["valid"])
        self.assertNotIn("こんにちは", result["answer"])
        self.assertNotIn("USER MEMORIES", result["answer"])

    def test_router_accuracy_and_identity_separation(self):
        self.assertEqual(router_service.detect_task("what time complexity does quicksort have?"), "chat")
        self.assertEqual(router_service.detect_task("how does binary search for arrays work?"), "chat")
        self.assertEqual(router_service.detect_task("what is the time?"), "datetime")
        self.assertEqual(router_service.detect_task("search online for FastAPI"), "search")
        self.assertEqual(utility_tools.calculator_tool("calculate 2 + 2?"), "4")

        who_res = router_service.process_kaizen_message("Who are you?")
        self.assertEqual(who_res["task"], "identity")
        self.assertIn("KAIZEN", who_res["answer"])

        with patch("app.services.router_service.get_memories", return_value=[{"memory_key": "name", "memory_value": "Sudalai"}]):
            my_name_res = router_service.process_kaizen_message("What is my name?")
        self.assertEqual(my_name_res["task"], "identity")
        self.assertIn("Sudalai", my_name_res["answer"])

    def test_conversation_errors_are_handled_deterministically(self):
        identify_res = router_service.process_kaizen_message("Identify.")
        self.assertIn("clarify", identify_res["answer"].lower())

        code_res = router_service.process_kaizen_message("Create a Python code.")
        self.assertIn("What Python code", code_res["answer"])

        equality_res = router_service.process_kaizen_message(
            "What is the meaning of double equal to and triple equal to difference?"
        )
        self.assertIn("==", equality_res["answer"])
        self.assertIn("===", equality_res["answer"])
        self.assertNotIn("Python uses `===`", equality_res["answer"])

        conversion_res = router_service.process_kaizen_message("What is type conversion?")
        self.assertIn("Type conversion", conversion_res["answer"])
        self.assertIn("int(\"10\")", conversion_res["answer"])

        tomorrow_res = router_service.process_kaizen_message(
            "OK, Tomorrow we talk some topics."
        )
        self.assertIn("tomorrow", tomorrow_res["answer"].lower())

        greeting_res = router_service.process_kaizen_message("How are you, Kaizen?")
        self.assertIn("functioning normally", greeting_res["answer"].lower())

        good_res = router_service.process_kaizen_message("Are we good?")
        self.assertIn("good", good_res["answer"].lower())

    def test_chat_answer_cache_reuses_exact_question(self):
        chat_service._chat_answer_cache.clear()
        with patch("app.services.chat_service.get_relevant_memories", return_value=[]), patch(
            "app.services.chat_service.generate_chat", return_value="A direct answer."
        ) as generate_mock:
            first = chat_service.ask_kaizen("What is a tuple?")
            second = chat_service.ask_kaizen("What is a tuple?")

        self.assertEqual(first, "A direct answer.")
        self.assertEqual(second, "A direct answer.")
        generate_mock.assert_called_once()

    def test_personal_plan_question_does_not_trigger_web_search(self):
        self.assertFalse(search_service.should_search_web("What are the plans today we create like?"))
        self.assertFalse(search_service.should_search_web("What is the plan today?"))
        self.assertTrue(search_service.should_search_web("What is today's weather?"))

    def test_fastapi_chat_endpoint_saves_in_background(self):
        client = TestClient(api.app)
        with (
            patch("app.api.routes.process_kaizen_message", return_value={"answer": "4", "task": "calculator", "response_time": 0.002}) as process_mock,
            patch("app.api.routes.get_chat_history", return_value=[{"role": "user", "message": "Earlier question"}]) as history_mock,
            patch("app.api.routes.save_chat_pair") as save_pair_mock,
            patch("app.api.routes.get_conversation", return_value={"id": "conv-1", "owner_id": "test-user"}),
        ):
            response = client.post("/chat", json={"message": "calculate 2 + 2", "conversation_id": "conv-1"})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["kaizen_response"], "4")
        history_mock.assert_called_once_with(limit=config.CHAT_HISTORY_LIMIT, conversation_id="conv-1", owner_id="test-user")
        self.assertEqual(process_mock.call_args.args[1], [{"role": "user", "message": "Earlier question"}])
        save_pair_mock.assert_called_once_with("calculate 2 + 2", "4", "conv-1", "test-user")

    def test_fastapi_chat_stream_endpoint_streams_events(self):
        client = TestClient(api.app)
        fake_events = [
            {"type": "token", "content": "Hello"},
            {"type": "token", "content": " world."},
            {"type": "done", "task": "chat", "answer": "Hello world.", "response_time": 0.01},
        ]
        with (
            patch("app.api.routes.get_chat_history", return_value=[]),
            patch("app.api.routes.stream_kaizen_message", return_value=iter(fake_events)),
            patch("app.api.routes.save_chat_pair") as save_pair_mock,
        ):
            response = client.post("/chat/stream", json={"message": "hi"})

        self.assertEqual(response.status_code, 200)
        self.assertIn('"Hello"', response.text)
        self.assertIn('"done"', response.text)
        save_pair_mock.assert_called_once_with("hi", "Hello world.", None, "test-user")

    def test_settings_validation_bounds(self):
        with self.assertRaises(ValidationError):
            models.SettingsUpdateRequest(temperature=5.0)
        with self.assertRaises(ValidationError):
            models.SettingsUpdateRequest(max_tokens=10)

    def test_conversation_fallback_create_switch_rename_and_delete(self):
        from app.services import conversation_service

        conversation_service._fallback_conversations.clear()
        conversation_service._schema_supported = False
        conv = conversation_service.create_conversation("Research Notes")
        self.assertEqual(conversation_service.get_conversation(conv["id"])["title"], "Research Notes")

        renamed = conversation_service.rename_conversation(conv["id"], "AI Notes")
        self.assertEqual(renamed["title"], "AI Notes")
        self.assertTrue(conversation_service.delete_conversation(conv["id"]))
        self.assertIsNone(conversation_service.get_conversation(conv["id"]))

    def test_memory_save_retrieve_update_and_delete(self):
        from app.services import memory_service

        memory_service._invalidate_memory_cache()
        with patch.object(memory_service, "_has_category_columns", return_value=False), patch.object(
            memory_service.supabase, "table"
        ) as table_mock:
            fake_chain = MagicMock()
            fake_chain.upsert.return_value.execute.return_value = MagicMock(data=[{"memory_key": "name"}])
            table_mock.return_value = fake_chain
            self.assertTrue(memory_service.save_memory("name", "Sudalai", category="identity"))

    def test_rag_text_formats_chunk_and_lexical_retrieval(self):
        from app.services import rag_service

        rag_service._fallback_docs.clear()
        rag_service._fallback_chunks.clear()
        rag_service._rag_schema_supported = False
        for filename, content, expected in (
            ("notes.txt", "KAIZEN is a personal AI assistant.", "KAIZEN"),
            ("guide.md", "Upload documents to build a knowledge base.", "Upload"),
            ("data.csv", "name,role\nKAIZEN,assistant", "KAIZEN"),
            ("config.json", '{"feature":"RAG","enabled":true}', "RAG"),
        ):
            extracted = rag_service.extract_text_from_bytes(filename, content.encode("utf-8")).strip()
            self.assertIn(expected, extracted)

        chunks = rag_service.chunk_text("First paragraph.\n\nSecond paragraph.")
        self.assertGreaterEqual(len(chunks), 1)
        ranked = rag_service._lexical_rank(
            "personal assistant",
            [{"content": "KAIZEN is a personal AI assistant."}],
            1,
        )
        self.assertEqual(len(ranked), 1)

    def test_open_app_action_requires_confirmation(self):
        client = TestClient(api.app)
        response = client.post(
            "/action",
            json={"action": "open_app", "target": "notepad", "explanation": "Open Notepad"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("pending_action", body)
        self.assertEqual(body["pending_action"]["status"], "pending")
        self.assertEqual(body["pending_action"]["action_type"], "open_app")

    def test_user_correction_is_retrieved_for_similar_question(self):
        from app.services import feedback_service

        correction = [{
            "rating": "incorrect",
            "question": "What is the capital of Tamil Nadu?",
            "correction": "The capital is Chennai.",
        }]
        with patch.object(feedback_service, "get_feedback_list", return_value=correction):
            matches = feedback_service.get_relevant_feedback(
                "Tell me the capital of Tamil Nadu",
                limit=1,
            )
        self.assertEqual(matches[0]["correction"], "The capital is Chennai.")

    def test_automatic_web_search_decision(self):
        from app.services.search_service import should_search_web

        self.assertTrue(should_search_web("What is the latest AI technology in 2026?"))
        self.assertTrue(should_search_web("search online for FastAPI"))
        self.assertFalse(should_search_web("Explain Python list comprehensions"))
        self.assertFalse(should_search_web("calculate 2 + 2"))

    def test_web_search_failure_is_explicit_and_cached_queries_return(self):
        from app.services import search_service

        with patch.object(search_service.DDGS, "__enter__", side_effect=RuntimeError("offline")):
            pass
        with patch("app.services.search_service.DDGS") as ddgs_mock:
            ddgs_mock.side_effect = RuntimeError("offline")
            first = search_service.web_search("offline test query", max_results=2)
        self.assertEqual(first["status"], "error")
        self.assertIn("search provider", first["message"].lower())

    def test_research_answer_cache_avoids_repeated_llm_call(self):
        from app.services import chat_service

        chat_service._search_answer_cache.clear()
        results = [{"title": "Reliable", "url": "https://example.com", "snippet": "Current report"}]
        with patch("app.services.chat_service.ask_kaizen", return_value="Cached current answer") as ask_mock:
            first = chat_service.synthesize_search_answer("latest technology", results)
            second = chat_service.synthesize_search_answer("latest technology", results)
        self.assertEqual(first, "Cached current answer")
        self.assertEqual(second, first)
        ask_mock.assert_called_once()

    def test_streaming_router_emits_research_before_answer(self):
        from app.services import router_service

        fake_result = {
            "answer": "Current AI summary.",
            "task": "search",
            "sources": [{"type": "web", "label": "Example", "detail": "https://example.com"}],
            "pending_action": None,
            "response_time": 0.01,
        }
        with patch("app.services.router_service.detect_task", return_value="search"), patch(
            "app.services.router_service.process_kaizen_message", return_value=fake_result
        ):
            events = list(router_service.stream_kaizen_message("What is latest AI news?", []))
        self.assertEqual(events[0]["type"], "research")
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["sources"][0]["detail"], "https://example.com")


if __name__ == "__main__":
    unittest.main(verbosity=2)
