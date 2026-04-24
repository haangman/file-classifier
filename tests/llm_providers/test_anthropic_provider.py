"""Anthropic 프로바이더 테스트 (SDK 모킹)."""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

from models import LLMProviderConfig


@pytest.fixture
def fake_anthropic(monkeypatch):
    """anthropic 모듈을 sys.modules에 가짜로 주입."""
    fake_module = types.ModuleType("anthropic")
    fake_client_cls = MagicMock(name="Anthropic")
    fake_module.Anthropic = fake_client_cls
    monkeypatch.setitem(sys.modules, "anthropic", fake_module)
    # 이미 import된 anthropic_provider 캐시를 제거하여 재import 시 모킹 반영
    monkeypatch.delitem(sys.modules, "llm_providers.anthropic_provider", raising=False)
    return fake_module, fake_client_cls


def _cfg(api_key: str | None = "test-key") -> LLMProviderConfig:
    return LLMProviderConfig(
        provider="anthropic",
        model="claude-sonnet-4-20250514",
        api_key=api_key,
        base_url=None,
    )


class TestAnthropicProvider:
    def test_instantiation_creates_client_with_api_key(self, fake_anthropic):
        fake_module, fake_client_cls = fake_anthropic
        from llm_providers.anthropic_provider import AnthropicProvider
        AnthropicProvider(_cfg(api_key="my-key"))
        fake_client_cls.assert_called_once_with(api_key="my-key")

    def test_instantiation_with_base_url(self, fake_anthropic):
        fake_module, fake_client_cls = fake_anthropic
        cfg = _cfg()
        cfg.base_url = "http://custom.endpoint"
        from llm_providers.anthropic_provider import AnthropicProvider
        AnthropicProvider(cfg)
        fake_client_cls.assert_called_once_with(
            api_key="test-key", base_url="http://custom.endpoint",
        )

    def test_missing_api_key_raises(self, fake_anthropic):
        from llm_providers.anthropic_provider import AnthropicProvider
        with pytest.raises(ValueError, match="API 키"):
            AnthropicProvider(_cfg(api_key=None))

    def test_chat_sends_system_param_separately(self, fake_anthropic):
        fake_module, fake_client_cls = fake_anthropic

        # fake client: messages.create returns an object with content list
        fake_block = MagicMock()
        fake_block.text = "RESPONSE"
        fake_response = MagicMock()
        fake_response.content = [fake_block]
        fake_client = MagicMock()
        fake_client.messages.create.return_value = fake_response
        fake_client_cls.return_value = fake_client

        from llm_providers.anthropic_provider import AnthropicProvider
        provider = AnthropicProvider(_cfg())
        result = provider.chat("SYS", "USR")
        assert result == "RESPONSE"
        call = fake_client.messages.create.call_args.kwargs
        assert call["system"] == "SYS"
        assert call["messages"] == [{"role": "user", "content": "USR"}]
        assert call["model"] == "claude-sonnet-4-20250514"

    def test_sdk_exception_wrapped_as_llmapierror(self, fake_anthropic):
        fake_module, fake_client_cls = fake_anthropic
        fake_client = MagicMock()
        fake_client.messages.create.side_effect = RuntimeError("boom")
        fake_client_cls.return_value = fake_client

        from llm_providers import LLMAPIError
        from llm_providers.anthropic_provider import AnthropicProvider

        provider = AnthropicProvider(_cfg())
        with pytest.raises(LLMAPIError) as exc_info:
            provider.chat("s", "u")
        assert exc_info.value.provider == "anthropic"
        assert isinstance(exc_info.value.original_error, RuntimeError)

    def test_response_without_text_block_raises(self, fake_anthropic):
        fake_module, fake_client_cls = fake_anthropic
        fake_response = MagicMock()
        fake_response.content = []
        fake_client = MagicMock()
        fake_client.messages.create.return_value = fake_response
        fake_client_cls.return_value = fake_client

        from llm_providers import LLMAPIError
        from llm_providers.anthropic_provider import AnthropicProvider
        provider = AnthropicProvider(_cfg())
        with pytest.raises(LLMAPIError, match="텍스트 블록"):
            provider.chat("s", "u")
