"""OpenAI 프로바이더 테스트 (SDK 모킹)."""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

from models import LLMProviderConfig


@pytest.fixture
def fake_openai(monkeypatch):
    fake_module = types.ModuleType("openai")
    fake_client_cls = MagicMock(name="OpenAI")
    fake_module.OpenAI = fake_client_cls
    monkeypatch.setitem(sys.modules, "openai", fake_module)
    monkeypatch.delitem(sys.modules, "llm_providers.openai_provider", raising=False)
    return fake_module, fake_client_cls


def _cfg(api_key: str | None = "test-key") -> LLMProviderConfig:
    return LLMProviderConfig(
        provider="openai", model="gpt-4o",
        api_key=api_key, base_url=None,
    )


class TestOpenAIProvider:
    def test_missing_api_key_raises(self, fake_openai):
        from llm_providers.openai_provider import OpenAIProvider
        with pytest.raises(ValueError, match="API 키"):
            OpenAIProvider(_cfg(api_key=None))

    def test_chat_uses_json_object_response_format(self, fake_openai):
        fake_module, fake_client_cls = fake_openai
        message = MagicMock()
        message.content = '{"ok": true}'
        choice = MagicMock()
        choice.message = message
        response = MagicMock()
        response.choices = [choice]
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = response
        fake_client_cls.return_value = fake_client

        from llm_providers.openai_provider import OpenAIProvider
        provider = OpenAIProvider(_cfg())
        result = provider.chat("sys", "user")
        assert result == '{"ok": true}'
        call = fake_client.chat.completions.create.call_args.kwargs
        assert call["response_format"] == {"type": "json_object"}
        assert call["messages"][0] == {"role": "system", "content": "sys"}
        assert call["messages"][1] == {"role": "user", "content": "user"}

    def test_chat_with_base_url_passed_to_client(self, fake_openai):
        fake_module, fake_client_cls = fake_openai
        cfg = _cfg()
        cfg.base_url = "https://azure.example/api"
        from llm_providers.openai_provider import OpenAIProvider
        OpenAIProvider(cfg)
        fake_client_cls.assert_called_once_with(
            api_key="test-key", base_url="https://azure.example/api",
        )

    def test_sdk_exception_wrapped(self, fake_openai):
        fake_module, fake_client_cls = fake_openai
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = RuntimeError("rate-limit")
        fake_client_cls.return_value = fake_client

        from llm_providers import LLMAPIError
        from llm_providers.openai_provider import OpenAIProvider
        provider = OpenAIProvider(_cfg())
        with pytest.raises(LLMAPIError) as exc_info:
            provider.chat("s", "u")
        assert exc_info.value.provider == "openai"
