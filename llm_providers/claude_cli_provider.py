"""Claude Code CLI 프로바이더 (구독 요금제용).

Anthropic API 종량제 대신 Claude Max/Pro 구독으로 실행하기 위한 어댑터.
`claude -p` 명령을 subprocess로 호출하여 OAuth 구독 세션을 재사용한다.

## 사전 요구사항
- Node.js Claude Code CLI 설치: `npm install -g @anthropic-ai/claude-code`
- 로그인 (한 번): `claude login` (OAuth)
- 또는 CI 환경: `claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN` 환경변수

## 설계 요약
- 프롬프트는 **stdin으로 전달**하여 Windows 커맨드라인 길이 제한(8191자)·특수문자 이스케이프 문제를 회피.
- `--output-format json`으로 구조화 응답 수신 후 `result` 필드 반환.
- `--permission-mode dontAsk`로 툴 사용 시도가 있으면 자동 거부 (non-interactive 블로킹 방지).
- `--system-prompt`로 Claude Code 기본 agent 지시를 교체 (순수 분류 응답만 받음).
"""

from __future__ import annotations

import json
import shutil
import subprocess

from models import LLMProviderConfig

from .base import BaseLLMProvider, LLMAPIError


CLI_TIMEOUT_SECONDS = 600  # 10분. 큰 배치 + 모델 응답 지연에 대한 여유.

_AUTH_HINT_PATTERNS = (
    "not logged in",
    "authentication",
    "unauthenticated",
    "please log in",
    "login required",
)


class ClaudeCliProvider(BaseLLMProvider):
    def __init__(self, config: LLMProviderConfig):
        super().__init__(config)
        cli_path = shutil.which("claude")
        if cli_path is None:
            raise ImportError(
                "Claude Code CLI가 설치되지 않았거나 PATH에 없음.\n"
                "설치: npm install -g @anthropic-ai/claude-code\n"
                "로그인: claude login (구독 OAuth)\n"
                "또는 CI 환경에서는 `claude setup-token` 후 "
                "CLAUDE_CODE_OAUTH_TOKEN 환경변수를 설정하라."
            )
        self._cli_path = cli_path

    @property
    def provider_name(self) -> str:
        return "claude_cli"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        cmd = [
            self._cli_path, "-p",
            "--output-format", "json",
            "--permission-mode", "dontAsk",
            "--system-prompt", system_prompt,
            "--model", self.config.model,
        ]

        try:
            result = subprocess.run(
                cmd,
                input=user_prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=CLI_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as e:
            raise LLMAPIError(
                f"Claude CLI 호출 타임아웃 ({CLI_TIMEOUT_SECONDS}s)",
                provider="claude_cli",
                original_error=e,
            ) from e
        except FileNotFoundError as e:
            # CLI가 생성 시점 이후에 사라진 드문 경우
            raise LLMAPIError(
                f"Claude CLI 실행 실패: {e}",
                provider="claude_cli",
                original_error=e,
            ) from e

        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            if _looks_like_auth_error(stderr):
                raise LLMAPIError(
                    f"Claude CLI 인증 실패. `claude login`으로 구독 로그인을 확인하라.\n"
                    f"stderr: {stderr}",
                    provider="claude_cli",
                )
            raise LLMAPIError(
                f"Claude CLI 비정상 종료 (exit {result.returncode}): {stderr}",
                provider="claude_cli",
            )

        stdout = result.stdout or ""
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as e:
            snippet = stdout[:300]
            raise LLMAPIError(
                f"Claude CLI 응답 JSON 파싱 실패: {e}. stdout 일부: {snippet!r}",
                provider="claude_cli",
                original_error=e,
            ) from e

        if payload.get("is_error"):
            message = payload.get("result") or payload.get("error") or str(payload)
            raise LLMAPIError(
                f"Claude CLI 응답이 is_error=true: {message}",
                provider="claude_cli",
            )

        text = payload.get("result")
        if not isinstance(text, str):
            raise LLMAPIError(
                f"Claude CLI 응답에 'result' 필드가 없거나 문자열이 아님: {payload!r}",
                provider="claude_cli",
            )
        return text


def _looks_like_auth_error(stderr: str) -> bool:
    lowered = stderr.lower()
    return any(pattern in lowered for pattern in _AUTH_HINT_PATTERNS)
