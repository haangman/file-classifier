"""Ollama 프로바이더 테스트 (requests 모킹)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from llm_providers import LLMAPIError
from llm_providers.ollama_provider import OllamaProvider
from models import LLMProviderConfig


def _cfg() -> LLMProviderConfig:
    return LLMProviderConfig(
        provider="ollama",
        model="llama3.1:8b",
        api_key=None,
        base_url="http://localhost:11434",
    )


class TestOllamaProvider:
    def test_chat_success(self):
        provider = OllamaProvider(_cfg())
        fake_response = MagicMock()
        fake_response.json.return_value = {
            "message": {"content": '{"answer": "hello"}'},
        }
        fake_response.raise_for_status = MagicMock()

        with patch("llm_providers.ollama_provider.requests.post",
                   return_value=fake_response) as mock_post:
            result = provider.chat("sys", "user")

        assert result == '{"answer": "hello"}'
        args, kwargs = mock_post.call_args
        assert args[0] == "http://localhost:11434/api/chat"
        payload = kwargs["json"]
        assert payload["model"] == "llama3.1:8b"
        assert payload["format"] == "json"
        assert payload["stream"] is False
        assert payload["messages"][0] == {"role": "system", "content": "sys"}
        assert payload["messages"][1] == {"role": "user", "content": "user"}

    def test_connection_error_wrapped_with_server_hint(self):
        provider = OllamaProvider(_cfg())
        with patch(
            "llm_providers.ollama_provider.requests.post",
            side_effect=requests.ConnectionError("refused"),
        ):
            with pytest.raises(LLMAPIError) as exc_info:
                provider.chat("s", "u")
        assert "Ollama 서버" in str(exc_info.value)
        assert exc_info.value.provider == "ollama"

    def test_http_error_wrapped(self):
        provider = OllamaProvider(_cfg())
        fake_response = MagicMock()
        fake_response.raise_for_status.side_effect = requests.HTTPError("500")
        with patch("llm_providers.ollama_provider.requests.post",
                   return_value=fake_response):
            with pytest.raises(LLMAPIError):
                provider.chat("s", "u")

    def test_invalid_json_response_raises(self):
        provider = OllamaProvider(_cfg())
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.side_effect = json.JSONDecodeError("bad", "doc", 0)
        with patch("llm_providers.ollama_provider.requests.post",
                   return_value=fake_response):
            with pytest.raises(LLMAPIError, match="JSON 파싱 실패"):
                provider.chat("s", "u")

    def test_missing_message_content_raises(self):
        provider = OllamaProvider(_cfg())
        fake_response = MagicMock()
        fake_response.raise_for_status = MagicMock()
        fake_response.json.return_value = {"message": {}}
        with patch("llm_providers.ollama_provider.requests.post",
                   return_value=fake_response):
            with pytest.raises(LLMAPIError, match="message.content"):
                provider.chat("s", "u")

    def test_base_url_trailing_slash_is_stripped(self):
        cfg = _cfg()
        cfg.base_url = "http://localhost:11434/"
        provider = OllamaProvider(cfg)
        assert provider._base_url == "http://localhost:11434"

    def test_base_url_none_defaults_to_localhost(self):
        cfg = _cfg()
        cfg.base_url = None
        provider = OllamaProvider(cfg)
        assert provider._base_url == "http://localhost:11434"
