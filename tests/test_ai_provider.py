"""Unit tests for KAIZEN AI provider switching, Gemini REST integration, and cloud embeddings."""

import os
import unittest
from unittest.mock import MagicMock, patch

from app.services import ai_provider, embedding_service, gemini_service


class AiProviderTests(unittest.TestCase):
    def test_provider_selection_explicit_and_auto(self):
        with patch.dict(os.environ, {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "test-key"}):
            self.assertEqual(ai_provider.get_active_provider(), "gemini")

        with patch.dict(os.environ, {"AI_PROVIDER": "ollama", "GEMINI_API_KEY": "test-key"}):
            self.assertEqual(ai_provider.get_active_provider(), "ollama")

        with (
            patch.dict(os.environ, {"AI_PROVIDER": "auto", "GEMINI_API_KEY": "test-key", "RENDER": "true"}),
        ):
            self.assertEqual(ai_provider.get_active_provider(), "gemini")

        with (
            patch.dict(os.environ, {"AI_PROVIDER": "auto", "GEMINI_API_KEY": ""}),
            patch("app.services.ollama_service.check_ollama_connection", return_value={"reachable": False}),
        ):
            self.assertEqual(ai_provider.get_active_provider(), "ollama")

    def test_gemini_convert_messages_and_generate_chat(self):
        messages = [
            {"role": "system", "content": "You are KAIZEN."},
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello!"},
            {"role": "user", "content": "What is 2+2?"},
        ]
        sys_text, contents = gemini_service._convert_messages(messages)
        self.assertEqual(sys_text, "You are KAIZEN.")
        self.assertEqual(len(contents), 3)
        self.assertEqual(contents[1]["role"], "model")

        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "KAIZEN: 4"}]}}]
        }

        with (
            patch.dict(os.environ, {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key", "GEMINI_MODEL": "gemini-3.8-flash"}),
            patch.object(gemini_service._session, "post", return_value=mock_resp) as mock_post,
        ):
            answer = ai_provider.generate_chat(messages, max_tokens=100)
            self.assertEqual(answer, "4")
            called_url = mock_post.call_args[0][0]
            self.assertIn("gemini-3.8-flash:generateContent", called_url)
            self.assertEqual(mock_post.call_args[1]["headers"]["x-goog-api-key"], "fake-key")

    def test_gemini_stream_chat_sse(self):
        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False
        mock_resp.iter_lines.return_value = [
            'data: {"candidates":[{"content":{"parts":[{"text":"Hello "}]}}]}',
            'data: {"candidates":[{"content":{"parts":[{"text":"world"}]}}]}',
        ]

        with (
            patch.dict(os.environ, {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key"}),
            patch.object(gemini_service._session, "post", return_value=mock_resp),
        ):
            chunks = list(ai_provider.stream_chat([{"role": "user", "content": "Say hi"}]))
            self.assertEqual("".join(chunks), "Hello world")

    def test_gemini_http_error_handling(self):
        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 429

        with (
            patch.dict(os.environ, {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key"}),
            patch.object(gemini_service._session, "post", return_value=mock_resp),
        ):
            answer = ai_provider.generate_chat([{"role": "user", "content": "Hi"}])
            self.assertIn("rate limit", answer.lower())
            self.assertIn(answer, ai_provider.SERVICE_ERROR_MESSAGES)

    def test_gemini_embeddings_preserve_768_dimensions(self):
        vec_768 = [0.01] * 768
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {"embeddings": [{"values": vec_768}]}

        with (
            patch.dict(os.environ, {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key"}),
            patch.object(gemini_service._session, "post", return_value=mock_resp) as mock_post,
        ):
            self.assertEqual(embedding_service.get_active_embedding_model(), "gemini-embedding-001")
            self.assertTrue(embedding_service.is_embedding_model_available())
            vectors = embedding_service.generate_embeddings(["hello world"])
            self.assertIsNotNone(vectors)
            self.assertEqual(len(vectors[0]), 768)
            sent_payload = mock_post.call_args[1]["json"]
            self.assertEqual(sent_payload["requests"][0]["outputDimensionality"], 768)


if __name__ == "__main__":
    unittest.main()
