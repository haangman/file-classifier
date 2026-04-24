"""Google Gemini 프로바이더 (plan.md §7-5)."""

from __future__ import annotations

from models import LLMProviderConfig

from .base import BaseLLMProvider, LLMAPIError


class GeminiProvider(BaseLLMProvider):
    def __init__(self, config: LLMProviderConfig):
        super().__init__(config)
        try:
            import google.generativeai as genai  # type: ignore
        except ImportError as e:
            raise ImportError(
                "google-generativeai SDK가 설치되지 않음. "
                "`pip install google-generativeai` 실행 필요."
            ) from e

        if not config.api_key:
            raise ValueError(
                "Gemini API 키가 설정되지 않음. 환경변수 GEMINI_API_KEY를 설정하거나 "
                "YAML/CLI 인자로 제공하라."
            )

        genai.configure(api_key=config.api_key)
        self._genai = genai

    @property
    def provider_name(self) -> str:
        return "gemini"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        try:
            model = self._genai.GenerativeModel(
                model_name=self.config.model,
                system_instruction=system_prompt,
            )
            response = model.generate_content(
                user_prompt,
                generation_config={
                    "temperature": self.config.temperature,
                    "max_output_tokens": self.config.max_tokens,
                    "response_mime_type": "application/json",
                },
            )
        except Exception as e:
            raise LLMAPIError(
                f"Gemini API 호출 실패: {e}",
                provider="gemini",
                original_error=e,
            ) from e

        text = getattr(response, "text", None)
        if text is None:
            raise LLMAPIError(
                "Gemini 응답에서 텍스트를 찾을 수 없음",
                provider="gemini",
            )
        return text
