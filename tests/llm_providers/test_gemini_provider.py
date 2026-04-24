"""Gemini 프로바이더 테스트 (SDK 모킹)."""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

from models import LLMProviderConfig


@pytest.fixture
def fake_gemini(monkeypatch):
    # google.generativeai 모듈 가짜 트리 생성
    google_module = types.ModuleType("google")
    genai_module = types.ModuleType("google.generativeai")

    genai_module.configure = MagicMock(name="configure")
    genai_module.GenerativeModel = MagicMock(name="GenerativeModel")

    google_module.generativeai = genai_module

    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.generativeai", genai_module)
    monkeypatch.delitem(sys.modules, "llm_providers.gemini_provider", raising=False)
    return genai_module


def _cfg(api_key: str | None = "test-key") -> LLMProviderConfig:
    return LLMProviderConfig(
        provider="gemini", model="gemini-2.5-flash",
        api_key=api_key, base_url=None,
    )


class TestGeminiProvider:
    def test_missing_api_key_raises(self, fake_gemini):
        from llm_providers.gemini_provider import GeminiProvider
        with pytest.raises(ValueError, match="API 키"):
            GeminiProvider(_cfg(api_key=None))

    def test_configure_called_with_api_key(self, fake_gemini):
        from llm_providers.gemini_provider import GeminiProvider
        GeminiProvider(_cfg(api_key="my-gemini-key"))
        fake_gemini.configure.assert_called_once_with(api_key="my-gemini-key")

    def test_chat_uses_system_instruction_and_json_mime(self, fake_gemini):
        model_instance = MagicMock()
        response = MagicMock()
        response.text = '{"ok": true}'
        model_instance.generate_content.return_value = response
        fake_gemini.GenerativeModel.return_value = model_instance

        from llm_providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(_cfg())
        result = provider.chat("sys", "user")
        assert result == '{"ok": true}'
        fake_gemini.GenerativeModel.assert_called_once_with(
            model_name="gemini-2.5-flash",
            system_instruction="sys",
        )
        gen_kwargs = model_instance.generate_content.call_args
        assert gen_kwargs.args[0] == "user"
        assert gen_kwargs.kwargs["generation_config"]["response_mime_type"] == "application/json"

    def test_sdk_exception_wrapped(self, fake_gemini):
        fake_gemini.GenerativeModel.side_effect = RuntimeError("quota")

        from llm_providers import LLMAPIError
        from llm_providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(_cfg())
        with pytest.raises(LLMAPIError) as exc_info:
            provider.chat("s", "u")
        assert exc_info.value.provider == "gemini"

    def test_response_without_text_raises(self, fake_gemini):
        model_instance = MagicMock()
        response = MagicMock(spec=[])  # text 속성 없음
        model_instance.generate_content.return_value = response
        fake_gemini.GenerativeModel.return_value = model_instance

        from llm_providers import LLMAPIError
        from llm_providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(_cfg())
        with pytest.raises(LLMAPIError, match="텍스트"):
            provider.chat("s", "u")
