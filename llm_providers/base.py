"""LLM 프로바이더 추상 베이스 (plan.md §7-1)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from models import LLMProviderConfig


class LLMAPIError(Exception):
    """LLM API 호출 실패 시 발생하는 통합 예외."""

    def __init__(
        self,
        message: str,
        provider: str,
        original_error: Optional[Exception] = None,
    ):
        super().__init__(message)
        self.provider = provider
        self.original_error = original_error


class BaseLLMProvider(ABC):
    """모든 LLM 프로바이더가 구현해야 하는 추상 베이스."""

    def __init__(self, config: LLMProviderConfig):
        self.config = config

    @abstractmethod
    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """응답 텍스트를 반환한다. 에러 시 LLMAPIError raise."""
        raise NotImplementedError

    @property
    @abstractmethod
    def provider_name(self) -> str:
        raise NotImplementedError

    @property
    def model_name(self) -> str:
        return self.config.model
