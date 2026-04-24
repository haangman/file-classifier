"""로컬 Ollama 프로바이더 (plan.md §7-6). requests로 HTTP 호출."""

from __future__ import annotations

import json

import requests

from models import LLMProviderConfig

from .base import BaseLLMProvider, LLMAPIError


DEFAULT_BASE_URL = "http://localhost:11434"


class OllamaProvider(BaseLLMProvider):
    def __init__(self, config: LLMProviderConfig):
        super().__init__(config)
        self._base_url = (config.base_url or DEFAULT_BASE_URL).rstrip("/")

    @property
    def provider_name(self) -> str:
        return "ollama"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        url = f"{self._base_url}/api/chat"
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "format": "json",
            "stream": False,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
        }

        try:
            response = requests.post(url, json=payload, timeout=300)
            response.raise_for_status()
        except requests.ConnectionError as e:
            raise LLMAPIError(
                f"Ollama 서버에 연결할 수 없음 ({self._base_url}). "
                f"서버가 실행 중인지 확인하라.",
                provider="ollama",
                original_error=e,
            ) from e
        except requests.RequestException as e:
            raise LLMAPIError(
                f"Ollama HTTP 요청 실패: {e}",
                provider="ollama",
                original_error=e,
            ) from e

        try:
            data = response.json()
        except json.JSONDecodeError as e:
            raise LLMAPIError(
                f"Ollama 응답 JSON 파싱 실패: {e}",
                provider="ollama",
                original_error=e,
            ) from e

        message = data.get("message") or {}
        content = message.get("content")
        if not content:
            raise LLMAPIError(
                f"Ollama 응답에 message.content가 없음: {data}",
                provider="ollama",
            )
        return content
