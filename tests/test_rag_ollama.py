import io
import json
from unittest.mock import patch

import numpy as np
import pytest

from app.rag import embeddings, ollama_client


def test_embeddings_are_normalized_and_model_load_is_lazy(monkeypatch):
    class FakeModel:
        def encode(self, texts, **kwargs):
            assert kwargs["normalize_embeddings"] is True
            return np.asarray([[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(embeddings, "_load_model", lambda model: FakeModel())
    vectors = embeddings.embed_texts(["one", "two"], "local-test-model")
    assert len(vectors) == 2
    assert np.frombuffer(vectors[0], dtype="<f4").tolist() == [1.0, 0.0]


def test_ollama_request_uses_configured_local_endpoint_and_json_schema():
    output = {"message": {"content": '{"plain_language_explanation":"ok"}'}}
    response = io.BytesIO(json.dumps(output).encode())
    response.__enter__ = lambda self: self
    response.__exit__ = lambda *args: None
    with patch("app.rag.ollama_client.urlopen", return_value=response) as open_url:
        result = ollama_client.generate_json(base_url="http://127.0.0.1:11434", model="small-local", timeout=4,
                                             output_schema={"type": "object"}, system_prompt="system", user_data={"x": 1})
    assert result == {"plain_language_explanation": "ok"}
    request = open_url.call_args.args[0]
    assert request.full_url == "http://127.0.0.1:11434/api/chat"
    sent = json.loads(request.data)
    assert sent["model"] == "small-local" and sent["format"] == {"type": "object"}
    assert sent["stream"] is False


def test_ollama_errors_are_sanitized_and_malformed_output_rejected():
    with patch("app.rag.ollama_client.urlopen", side_effect=OSError("credential=secret")):
        with pytest.raises(ollama_client.LocalModelUnavailable, match="unavailable") as error:
            ollama_client.generate_json(base_url="http://127.0.0.1:11434", model="x", timeout=1,
                                        output_schema={}, system_prompt="s", user_data={})
    assert "secret" not in str(error.value)
    response = io.BytesIO(b'{"message":{"content":"not json"}}')
    response.__enter__ = lambda self: self
    response.__exit__ = lambda *args: None
    with patch("app.rag.ollama_client.urlopen", return_value=response):
        with pytest.raises(ollama_client.LocalModelUnavailable, match="malformed"):
            ollama_client.generate_json(base_url="http://127.0.0.1:11434", model="x", timeout=1,
                                        output_schema={}, system_prompt="s", user_data={})
