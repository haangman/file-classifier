"""LLM 프로바이더 팩토리 (plan.md §7-2)."""

from __future__ import annotations

import importlib

from models import LLMProviderConfig

from .base import BaseLLMProvider, LLMAPIError


PROVIDER_REGISTRY: dict[str, str] = {
    "anthropic":  "llm_providers.anthropic_provider.AnthropicProvider",
    "openai":     "llm_providers.openai_provider.OpenAIProvider",
    "gemini":     "llm_providers.gemini_provider.GeminiProvider",
    "ollama":     "llm_providers.ollama_provider.OllamaProvider",
    "claude_cli": "llm_providers.claude_cli_provider.ClaudeCliProvider",
}


_SDK_INSTALL_HINTS: dict[str, str] = {
    "anthropic":  "pip install anthropic",
    "openai":     "pip install openai",
    "gemini":     "pip install google-generativeai",
    "ollama":     "pip install requests",  # requests는 이미 필수 의존성이지만 안전하게
    "claude_cli": "npm install -g @anthropic-ai/claude-code  # 이후 `claude login`",
}


def create_provider(config: LLMProviderConfig) -> BaseLLMProvider:
    """설정된 프로바이더를 동적으로 import하여 인스턴스 생성."""
    provider = config.provider
    if provider not in PROVIDER_REGISTRY:
        valid = ", ".join(PROVIDER_REGISTRY.keys())
        raise ValueError(f"알 수 없는 프로바이더: '{provider}'. 유효: {valid}")

    dotted = PROVIDER_REGISTRY[provider]
    module_path, class_name = dotted.rsplit(".", 1)

    try:
        module = importlib.import_module(module_path)
    except ImportError as e:
        hint = _SDK_INSTALL_HINTS.get(provider, "")
        msg = f"프로바이더 '{provider}' 로드 실패: {e}"
        if hint:
            msg += f"\nSDK 설치 필요: {hint}"
        raise ImportError(msg) from e

    cls = getattr(module, class_name)
    return cls(config)


def list_providers() -> list[str]:
    return list(PROVIDER_REGISTRY.keys())


__all__ = ["BaseLLMProvider", "LLMAPIError", "create_provider", "list_providers",
           "PROVIDER_REGISTRY"]
