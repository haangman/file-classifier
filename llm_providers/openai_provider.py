"""OpenAI / Azure OpenAI 프로바이더 (plan.md §7-4)."""

from __future__ import annotations

from models import LLMProviderConfig

from .base import BaseLLMProvider, LLMAPIError


class OpenAIProvider(BaseLLMProvider):
    def __init__(self, config: LLMProviderConfig):
        super().__init__(config)
        try:
            import openai  # type: ignore
        except ImportError as e:
            raise ImportError(
                "openai SDK가 설치되지 않음. `pip install openai` 실행 필요."
            ) from e

        if not config.api_key:
            raise ValueError(
                "OpenAI API 키가 설정되지 않음. 환경변수 OPENAI_API_KEY를 설정하거나 "
                "YAML/CLI 인자로 제공하라."
            )

        client_kwargs = {"api_key": config.api_key}
        if config.base_url:
            client_kwargs["base_url"] = config.base_url
        self._client = openai.OpenAI(**client_kwargs)
        self._openai_module = openai

    @property
    def provider_name(self) -> str:
        return "openai"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        try:
            response = self._client.chat.completions.create(
                model=self.config.model,
                temperature=self.config.temperature,
                max_tokens=self.config.max_tokens,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
            )
        except Exception as e:
            raise LLMAPIError(
                f"OpenAI API 호출 실패: {e}",
                provider="openai",
                original_error=e,
            ) from e

        try:
            return response.choices[0].message.content or ""
        except (AttributeError, IndexError) as e:
            raise LLMAPIError(
                "OpenAI 응답 구조 해석 실패", provider="openai", original_error=e,
            ) from e
