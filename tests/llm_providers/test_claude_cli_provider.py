"""claude_cli 프로바이더 테스트 (subprocess·shutil.which 모킹)."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from llm_providers import LLMAPIError
from models import LLMProviderConfig


FAKE_CLI = "/usr/bin/claude"


@pytest.fixture
def mock_cli(monkeypatch):
    """shutil.which가 fake 경로를 반환하도록 + subprocess.run을 MagicMock으로 대체."""
    monkeypatch.setattr(
        "llm_providers.claude_cli_provider.shutil.which",
        lambda name: FAKE_CLI if name == "claude" else None,
    )
    mock_run = MagicMock()
    monkeypatch.setattr(
        "llm_providers.claude_cli_provider.subprocess.run", mock_run,
    )
    return mock_run


def _cfg(model: str = "claude-sonnet-4-5") -> LLMProviderConfig:
    return LLMProviderConfig(
        provider="claude_cli", model=model, api_key=None, base_url=None,
    )


def _ok_result(stdout: str, stderr: str = "", returncode: int = 0):
    return SimpleNamespace(
        stdout=stdout, stderr=stderr, returncode=returncode,
    )


class TestInitialization:
    def test_cli_not_found_raises_import_error(self, monkeypatch):
        monkeypatch.setattr(
            "llm_providers.claude_cli_provider.shutil.which", lambda name: None,
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(ImportError) as exc_info:
            ClaudeCliProvider(_cfg())
        msg = str(exc_info.value)
        assert "npm install -g @anthropic-ai/claude-code" in msg
        assert "claude login" in msg

    def test_successful_initialization_stores_cli_path(self, mock_cli):
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        provider = ClaudeCliProvider(_cfg())
        assert provider._cli_path == FAKE_CLI
        assert provider.provider_name == "claude_cli"
        assert provider.model_name == "claude-sonnet-4-5"


class TestChatSuccess:
    def test_returns_result_field_from_json(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout=json.dumps({
                "result": "CLASSIFIED_RESPONSE",
                "session_id": "abc123",
                "is_error": False,
            })
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        provider = ClaudeCliProvider(_cfg())
        assert provider.chat("SYS", "USR") == "CLASSIFIED_RESPONSE"

    def test_command_has_all_required_flags(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout=json.dumps({"result": "ok"})
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        provider = ClaudeCliProvider(_cfg(model="claude-opus-4-7"))
        provider.chat("MY-SYS", "MY-USR")

        cmd = mock_cli.call_args.args[0]
        assert cmd[0] == FAKE_CLI
        assert "-p" in cmd
        assert cmd[cmd.index("--output-format") + 1] == "json"
        assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
        assert cmd[cmd.index("--system-prompt") + 1] == "MY-SYS"
        assert cmd[cmd.index("--model") + 1] == "claude-opus-4-7"

    def test_user_prompt_passed_via_stdin(self, mock_cli):
        """커맨드라인 길이 제한 회피를 위해 user_prompt는 stdin으로 전달."""
        mock_cli.return_value = _ok_result(stdout=json.dumps({"result": "ok"}))
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        provider = ClaudeCliProvider(_cfg())
        long_prompt = "x" * 20000  # 20KB
        provider.chat("SYS", long_prompt)

        kwargs = mock_cli.call_args.kwargs
        assert kwargs["input"] == long_prompt
        # user_prompt가 커맨드 인자에는 포함되지 않아야 함
        cmd = mock_cli.call_args.args[0]
        assert long_prompt not in cmd

    def test_encoding_is_utf8_for_korean(self, mock_cli):
        """한글 프롬프트가 인코딩 오류 없이 전달됨."""
        mock_cli.return_value = _ok_result(
            stdout=json.dumps({"result": "한글 응답"}, ensure_ascii=False)
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        provider = ClaudeCliProvider(_cfg())
        assert provider.chat("시스템 프롬프트", "사용자 프롬프트") == "한글 응답"
        kwargs = mock_cli.call_args.kwargs
        assert kwargs["encoding"] == "utf-8"
        assert kwargs["text"] is True

    def test_timeout_kwarg_is_set(self, mock_cli):
        mock_cli.return_value = _ok_result(stdout=json.dumps({"result": "ok"}))
        from llm_providers.claude_cli_provider import ClaudeCliProvider, CLI_TIMEOUT_SECONDS
        ClaudeCliProvider(_cfg()).chat("s", "u")
        assert mock_cli.call_args.kwargs["timeout"] == CLI_TIMEOUT_SECONDS


class TestChatErrorPaths:
    def test_is_error_true_raises(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout=json.dumps({"result": "rate limit exceeded", "is_error": True})
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError, match="is_error=true"):
            ClaudeCliProvider(_cfg()).chat("s", "u")

    def test_nonzero_returncode_raises_with_stderr(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout="", stderr="unexpected crash", returncode=2,
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError) as exc_info:
            ClaudeCliProvider(_cfg()).chat("s", "u")
        msg = str(exc_info.value)
        assert "exit 2" in msg
        assert "unexpected crash" in msg

    def test_auth_error_gives_login_hint(self, mock_cli):
        """stderr에 인증 관련 문자열이 있으면 `claude login` 안내."""
        mock_cli.return_value = _ok_result(
            stdout="", stderr="Error: not logged in", returncode=1,
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError) as exc_info:
            ClaudeCliProvider(_cfg()).chat("s", "u")
        assert "claude login" in str(exc_info.value)

    def test_authentication_keyword_also_triggers_hint(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout="", stderr="authentication failed", returncode=1,
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError) as exc_info:
            ClaudeCliProvider(_cfg()).chat("s", "u")
        assert "claude login" in str(exc_info.value)

    def test_timeout_raises_llmapierror(self, mock_cli):
        mock_cli.side_effect = subprocess.TimeoutExpired(cmd=[FAKE_CLI], timeout=600)
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError) as exc_info:
            ClaudeCliProvider(_cfg()).chat("s", "u")
        assert "타임아웃" in str(exc_info.value)
        assert exc_info.value.provider == "claude_cli"
        assert isinstance(exc_info.value.original_error, subprocess.TimeoutExpired)

    def test_cli_missing_at_runtime_raises_llmapierror(self, mock_cli):
        """생성 시에는 있었지만 호출 시 사라진 드문 경우."""
        mock_cli.side_effect = FileNotFoundError(2, "not found")
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError) as exc_info:
            ClaudeCliProvider(_cfg()).chat("s", "u")
        assert exc_info.value.provider == "claude_cli"

    def test_invalid_json_stdout_raises_with_snippet(self, mock_cli):
        mock_cli.return_value = _ok_result(stdout="not-json!!! garbage")
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError) as exc_info:
            ClaudeCliProvider(_cfg()).chat("s", "u")
        msg = str(exc_info.value)
        assert "JSON 파싱 실패" in msg
        assert "not-json" in msg  # stdout 일부가 포함되어야

    def test_missing_result_field_raises(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout=json.dumps({"session_id": "x", "is_error": False})
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError, match="result"):
            ClaudeCliProvider(_cfg()).chat("s", "u")

    def test_result_field_not_string_raises(self, mock_cli):
        mock_cli.return_value = _ok_result(
            stdout=json.dumps({"result": {"nested": "obj"}, "is_error": False})
        )
        from llm_providers.claude_cli_provider import ClaudeCliProvider
        with pytest.raises(LLMAPIError):
            ClaudeCliProvider(_cfg()).chat("s", "u")


class TestFactoryIntegration:
    def test_registered_in_factory(self, mock_cli):
        """create_provider가 claude_cli를 인식."""
        from llm_providers import create_provider
        provider = create_provider(_cfg())
        assert provider.provider_name == "claude_cli"

    def test_install_hint_covers_cli(self, monkeypatch):
        """CLI 미설치 시 create_provider가 npm install 힌트를 포함."""
        monkeypatch.setattr(
            "llm_providers.claude_cli_provider.shutil.which", lambda name: None,
        )
        from llm_providers import create_provider
        with pytest.raises(ImportError) as exc_info:
            create_provider(_cfg())
        assert "npm install -g @anthropic-ai/claude-code" in str(exc_info.value)
