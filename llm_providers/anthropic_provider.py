"""Anthropic Claude 프로바이더 (plan.md §7-3)."""

from __future__ import annotations

from models import LLMProviderConfig

from .base import BaseLLMProvider, LLMAPIError


class AnthropicProvider(BaseLLMProvider):
    def __init__(self, config: LLMProviderConfig):
        super().__init__(config)
        try:
            import anthropic  # type: ignore
        except ImportError as e:
            raise ImportError(
                "anthropic SDK가 설치되지 않음. `pip install anthropic` 실행 필요."
            ) from e

        if not config.api_key:
            raise ValueError(
                "Anthropic API 키가 설정되지 않음. 환경변수 ANTHROPIC_API_KEY를 설정하거나 "
                "YAML/CLI 인자로 제공하라."
            )

        client_kwargs = {"api_key": config.api_key}
        if config.base_url:
            client_kwargs["base_url"] = config.base_url
        self._client = anthropic.Anthropic(**client_kwargs)
        self._anthropic_module = anthropic

    @property
    def provider_name(self) -> str:
        return "anthropic"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        try:
            response = self._client.messages.create(
                model=self.config.model,
                max_tokens=self.config.max_tokens,
                temperature=self.config.temperature,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
        except Exception as e:  # anthropic SDK의 다양한 예외를 통합 래핑
            raise LLMAPIError(
                f"Anthropic API 호출 실패: {e}",
                provider="anthropic",
                original_error=e,
            ) from e

        # response.content는 list[ContentBlock]. 첫 번째 text 블록을 반환.
        for block in getattr(response, "content", []) or []:
            text = getattr(block, "text", None)
            if text is not None:
                return text
        raise LLMAPIError(
            "Anthropic 응답에서 텍스트 블록을 찾을 수 없음",
            provider="anthropic",
        )
