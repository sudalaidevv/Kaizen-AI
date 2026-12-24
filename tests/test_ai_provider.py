"""Unit tests for KAIZEN AI provider switching, Gemini REST integration, and cloud embeddings."""

import os
import unittest
from unittest.mock import MagicMock, patch

from app.services import ai_provider, embedding_service, gemini_service, ollama_service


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
            patch.dict(os.environ, {"AI_PROVIDER": "gemini","EMBEDDING_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key"}),
            patch.object(gemini_service._session, "post", return_value=mock_resp) as mock_post,
        ):
            self.assertEqual(embedding_service.get_active_embedding_model(), "gemini-embedding-001")
            self.assertTrue(embedding_service.is_embedding_model_available())
            vectors = embedding_service.generate_embeddings(["hello world"])
            self.assertIsNotNone(vectors)
            self.assertEqual(len(vectors[0]), 768)
            sent_payload = mock_post.call_args[1]["json"]
            self.assertEqual(sent_payload["requests"][0]["outputDimensionality"], 768)

    def test_ollama_tags_and_ps_distinguish_idle_loaded_and_missing_models(self):
        tags_resp = MagicMock()
        tags_resp.raise_for_status.return_value = None
        tags_resp.json.return_value = {
            "models": [{"name": "qwen3.5:4b"}, {"name": "nomic-embed-text:latest"}]
        }
        ps_idle_resp = MagicMock()
        ps_idle_resp.ok = True
        ps_idle_resp.json.return_value = {"models": []}

        with patch.object(ollama_service._session, "get", side_effect=[tags_resp, ps_idle_resp]):
            idle_status = ollama_service.check_ollama_connection(force_refresh=True, model="qwen3.5:4b")
            self.assertTrue(idle_status["reachable"])
            self.assertTrue(idle_status["model_available"])
            self.assertFalse(idle_status["model_loaded"])

            missing_status = ollama_service.check_ollama_connection(force_refresh=False, model="qwen3.5:14b")
            self.assertTrue(missing_status["reachable"])
            self.assertFalse(missing_status["model_available"])

        ps_loaded_resp = MagicMock()
        ps_loaded_resp.ok = True
        ps_loaded_resp.json.return_value = {"models": [{"name": "qwen3.5:4b"}]}
        with patch.object(ollama_service._session, "get", side_effect=[tags_resp, ps_loaded_resp]):
            loaded_status = ollama_service.check_ollama_connection(force_refresh=True, model="qwen3.5:4b")
            self.assertTrue(loaded_status["reachable"])
            self.assertTrue(loaded_status["model_available"])
            self.assertTrue(loaded_status["model_loaded"])

    def test_ollama_unreachable_in_cloud_flags_local_only(self):
        with (
            patch.dict(os.environ, {"AI_PROVIDER": "ollama", "RENDER": "true"}),
            patch.object(ollama_service._session, "get", side_effect=ConnectionError("refused")),
        ):
            status = ai_provider.check_ai_connection(force_refresh=True, model="qwen3.5:4b")
            self.assertFalse(status["reachable"])
            self.assertEqual(status["environment"], "cloud")
            self.assertTrue(status["local_only_unreachable"])

    def test_remote_ollama_sends_bearer_auth_and_embeddings(self):
        from app.services import embedding_service

        tags_resp = MagicMock()
        tags_resp.json.return_value = {"models": [{"name": "qwen3.5:4b"}, {"name": "nomic-embed-text"}]}
        ps_resp = MagicMock()
        ps_resp.ok = True
        ps_resp.json.return_value = {"models": [{"name": "qwen3.5:4b"}]}
        chat_resp = MagicMock()
        chat_resp.json.return_value = {"message": {"content": "Hello from remote Qwen"}}
        embed_resp = MagicMock()
        embed_resp.status_code = 200
        embed_resp.json.return_value = {"embeddings": [[0.1] * 768]}

        with (
            patch.dict(
                os.environ,
                {
                    "AI_PROVIDER": "ollama",
                    "EMBEDDING_PROVIDER": "ollama",
                    "RENDER": "true",
                    "OLLAMA_BASE_URL": "https://ollama.example.com",
                    "OLLAMA_API_KEY": "secret-ollama-token",
                },
            ),
            patch.object(ollama_service._session, "get", side_effect=[tags_resp, ps_resp]) as mock_get,
            patch.object(ollama_service._session, "post", return_value=chat_resp) as mock_post,
            patch.object(embedding_service._session, "post", return_value=embed_resp) as mock_embed_post,
        ):
            status = ai_provider.check_ai_connection(force_refresh=True, model="qwen3.5:4b")
            self.assertTrue(status["reachable"])
            self.assertFalse(status["is_local_url"])
            self.assertFalse(status["local_only_unreachable"])
            self.assertEqual(mock_get.call_args_list[0].kwargs["headers"], {"Authorization": "Bearer secret-ollama-token"})

            answer = ollama_service.generate_chat([{"role": "user", "content": "Hi"}])
            self.assertEqual(answer, "Hello from remote Qwen")
            self.assertEqual(mock_post.call_args.kwargs["headers"], {"Authorization": "Bearer secret-ollama-token"})

            vectors = embedding_service.generate_embeddings(["test chunk"])
            self.assertEqual(len(vectors), 1)
            self.assertEqual(len(vectors[0]), 768)
            self.assertEqual(mock_embed_post.call_args.kwargs["headers"], {"Authorization": "Bearer secret-ollama-token"})

    def test_warmup_model_runs_only_once(self):
        ollama_service._warmed_up = False
        with (
            patch.dict(os.environ, {"OLLAMA_BASE_URL": "https://ollama.example.com", "RENDER": "true"}),
            patch.object(ollama_service._session, "post") as mock_post,
        ):
            ollama_service.warmup_model()
            ollama_service.warmup_model()
            self.assertEqual(mock_post.call_count, 1)

    def test_ollama_tunnel_proxy_auth_allowlist_streaming_and_offline(self):
        import requests
        from fastapi.testclient import TestClient
        from scripts import ollama_tunnel_proxy

        self.assertEqual(ollama_tunnel_proxy.PROXY_HOST, "127.0.0.1")
        client = TestClient(ollama_tunnel_proxy.proxy_app)

        with patch.dict(os.environ, {"OLLAMA_API_KEY": "proxy-secret-token"}):
            # Missing or wrong Bearer token -> 401
            self.assertEqual(client.get("/api/tags").status_code, 401)
            self.assertEqual(
                client.get("/api/tags", headers={"Authorization": "Bearer wrong"}).status_code,
                401,
            )

            # Disallowed paths -> 404 / 405
            self.assertEqual(
                client.get("/api/version", headers={"Authorization": "Bearer proxy-secret-token"}).status_code,
                404,
            )
            self.assertEqual(
                client.delete("/api/tags", headers={"Authorization": "Bearer proxy-secret-token"}).status_code,
                405,
            )

            # Oversized body -> 413
            oversized = b"x" * (ollama_tunnel_proxy.MAX_BODY_BYTES + 1)
            self.assertEqual(
                client.post(
                    "/api/chat",
                    headers={"Authorization": "Bearer proxy-secret-token"},
                    content=oversized,
                ).status_code,
                413,
            )

            # Valid GET /api/tags
            tags_resp = MagicMock()
            tags_resp.status_code = 200
            tags_resp.content = b'{"models":[{"name":"qwen3.5:4b"}]}'
            tags_resp.headers = {"content-type": "application/json"}
            with patch.object(ollama_tunnel_proxy._session, "get", return_value=tags_resp):
                res = client.get("/api/tags", headers={"Authorization": "Bearer proxy-secret-token"})
                self.assertEqual(res.status_code, 200)
                self.assertIn("qwen3.5:4b", res.text)

            # Valid streaming POST /api/chat
            stream_resp = MagicMock()
            stream_resp.status_code = 200
            stream_resp.headers = {"content-type": "application/x-ndjson"}
            stream_resp.iter_content.return_value = iter([
                b'{"message":{"content":"Hello "},"done":false}\n',
                b'{"message":{"content":"Qwen"},"done":true}\n',
            ])
            with patch.object(ollama_tunnel_proxy._session, "post", return_value=stream_resp):
                res = client.post(
                    "/api/chat",
                    headers={"Authorization": "Bearer proxy-secret-token"},
                    json={"model": "qwen3.5:4b", "messages": [{"role": "user", "content": "Hi"}], "stream": True},
                )
                self.assertEqual(res.status_code, 200)
                self.assertIn("Hello ", res.text)
                self.assertIn("Qwen", res.text)

            # Valid POST /api/embed
            embed_resp = MagicMock()
            embed_resp.status_code = 200
            embed_resp.content = b'{"embeddings":[[0.25,0.5]]}'
            embed_resp.headers = {"content-type": "application/json"}
            with patch.object(ollama_tunnel_proxy._session, "post", return_value=embed_resp):
                res = client.post(
                    "/api/embed",
                    headers={"Authorization": "Bearer proxy-secret-token"},
                    json={"model": "nomic-embed-text", "input": ["hello"]},
                )
                self.assertEqual(res.status_code, 200)
                self.assertIn("embeddings", res.text)

            # Local Ollama offline -> 503
            with patch.object(
                ollama_tunnel_proxy._session,
                "get",
                side_effect=requests.exceptions.ConnectionError("refused"),
            ):
                res = client.get("/api/tags", headers={"Authorization": "Bearer proxy-secret-token"})
                self.assertEqual(res.status_code, 503)

    def test_remote_tunnel_offline_and_auth_errors_in_ollama_service(self):
        import requests

        bad_gateway = MagicMock()
        bad_gateway.status_code = 502
        http_502 = requests.exceptions.HTTPError("502 Bad Gateway", response=bad_gateway)

        unauthorized = MagicMock()
        unauthorized.status_code = 401
        http_401 = requests.exceptions.HTTPError("401 Unauthorized", response=unauthorized)

        with patch.dict(
            os.environ,
            {"AI_PROVIDER": "ollama", "RENDER": "true", "OLLAMA_BASE_URL": "https://tunnel.trycloudflare.com"},
        ):
            with patch.object(ollama_service._session, "get", side_effect=http_502):
                status = ai_provider.check_ai_connection(force_refresh=True, model="qwen3.5:4b")
                self.assertFalse(status["reachable"])
                self.assertEqual(status["error_code"], "tunnel_offline")

            with patch.object(ollama_service._session, "get", side_effect=http_401):
                status = ai_provider.check_ai_connection(force_refresh=True, model="qwen3.5:4b")
                self.assertFalse(status["reachable"])
                self.assertEqual(status["error_code"], "auth_failed")

            with patch.object(ollama_service._session, "post", side_effect=http_502):
                self.assertIn("tunnel is offline", ollama_service.generate_chat([{"role": "user", "content": "Hi"}]))

            with patch.object(ollama_service._session, "post", side_effect=http_401):
                self.assertIn("authenticate", ollama_service.generate_chat([{"role": "user", "content": "Hi"}]))


if __name__ == "__main__":
    unittest.main()
