"""llm_providers 팩토리/레지스트리 테스트."""

from __future__ import annotations

import sys
import types

import pytest

from llm_providers import (
    BaseLLMProvider,
    PROVIDER_REGISTRY,
    create_provider,
    list_providers,
)
from models import LLMProviderConfig


class TestRegistry:
    def test_list_providers_has_all_five(self):
        providers = set(list_providers())
        assert providers == {"anthropic", "openai", "gemini", "ollama", "claude_cli"}

    def test_unknown_provider_raises_with_valid_list(self):
        cfg = LLMProviderConfig(
            provider="nonsense", model="x", api_key=None, base_url=None,
        )
        with pytest.raises(ValueError, match="알 수 없는 프로바이더"):
            create_provider(cfg)


class TestCreateProviderImportError:
    def test_missing_sdk_gives_install_hint(self, monkeypatch):
        """Anthropic SDK가 없는 상황을 시뮬레이션 — 설치 안내가 포함되어야 한다."""
        # llm_providers.anthropic_provider 모듈은 이미 임포트 되어 있을 수 있음.
        # 팩토리가 importlib를 사용하므로 모듈을 제거하고 import 차단.
        monkeypatch.delitem(sys.modules, "llm_providers.anthropic_provider", raising=False)
        monkeypatch.delitem(sys.modules, "anthropic", raising=False)

        # sys.path와 meta_path를 조작해 anthropic 임포트가 실패하도록 MockFinder 삽입
        class _Blocker:
            def find_spec(self, name, path, target=None):
                if name == "anthropic":
                    raise ImportError("blocked for test")
                return None
        monkeypatch.setattr(sys, "meta_path", [_Blocker(), *sys.meta_path])

        cfg = LLMProviderConfig(
            provider="anthropic", model="m", api_key="k", base_url=None,
        )
        with pytest.raises(ImportError) as exc_info:
            create_provider(cfg)
        msg = str(exc_info.value)
        assert "anthropic" in msg.lower()
        assert "pip install" in msg


class TestOllamaDoesNotRequireSDK:
    """Ollama는 requests만 쓰므로 SDK 설치 없이도 인스턴스 생성 가능해야 한다."""
    def test_ollama_instantiates(self):
        cfg = LLMProviderConfig(
            provider="ollama",
            model="llama3.1:8b",
            api_key=None,
            base_url="http://localhost:11434",
        )
        provider = create_provider(cfg)
        assert isinstance(provider, BaseLLMProvider)
        assert provider.provider_name == "ollama"
        assert provider.model_name == "llama3.1:8b"
