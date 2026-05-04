"""main.py 테스트 (LLM은 모킹)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from main import (
    build_parser,
    ensure_utf8_streams,
    init_config_file,
    main,
    run,
    run_interactive_wizard,
)


# ─────────────────────────────────────────────────────────
# argparse 파서
# ─────────────────────────────────────────────────────────

class TestBuildParser:
    def test_project_root_is_optional(self):
        parser = build_parser()
        args = parser.parse_args([])
        assert args.project_root is None

    def test_all_flags_parsed(self):
        parser = build_parser()
        args = parser.parse_args([
            "/proj", "-c", "cfg.yaml", "-o", "out",
            "--skip-llm", "--skip-verify",
            "--provider", "ollama", "--model", "llama3",
            "--api-key", "k", "--base-url", "http://x",
            "--batch-size", "50", "--include-ignored", "--verbose",
        ])
        assert args.project_root == "/proj"
        assert args.config == "cfg.yaml"
        assert args.output == "out"
        assert args.skip_llm is True
        assert args.skip_verify is True
        assert args.provider == "ollama"
        assert args.model == "llama3"
        assert args.api_key == "k"
        assert args.base_url == "http://x"
        assert args.batch_size == 50
        assert args.include_ignored is True
        assert args.verbose is True

    def test_git_flags_parsed(self):
        parser = build_parser()
        args = parser.parse_args([
            "/proj", "--skip-git",
            "--git-window-days", "60", "--git-commit-threshold", "10",
        ])
        assert args.skip_git is True
        assert args.git_window_days == 60
        assert args.git_commit_threshold == 10

    def test_git_flags_default_to_none_or_false(self):
        parser = build_parser()
        args = parser.parse_args(["/proj"])
        assert args.skip_git is False
        assert args.git_window_days is None
        assert args.git_commit_threshold is None


# ─────────────────────────────────────────────────────────
# init-config
# ─────────────────────────────────────────────────────────

class TestInitConfig:
    def test_copies_default_yaml(self, tmp_path):
        dest = init_config_file(tmp_path)
        assert dest == tmp_path / "file-classifier.yaml"
        assert dest.exists()
        content = dest.read_text(encoding="utf-8")
        assert "llm:" in content
        assert "categories:" in content


class TestInteractiveWizard:
    """--init-config --interactive 마법사."""

    def _wizard_with_inputs(self, tmp_path, inputs: list[str]):
        import io
        dest = init_config_file(tmp_path)
        out = io.StringIO()
        it = iter(inputs)
        run_interactive_wizard(dest, input_fn=lambda: next(it), output=out)
        return dest, out.getvalue()

    def test_applies_provider_change(self, tmp_path):
        # provider=ollama, model 빈, batch_size 빈
        dest, _ = self._wizard_with_inputs(tmp_path, ["ollama", "", ""])
        text = dest.read_text(encoding="utf-8")
        assert 'provider: "ollama"' in text
        # 기존 anthropic은 provider 라인에서 사라졌어야 함 (다른 곳 anthropic 키는 여전히 있음)
        # 첫 provider: 라인만 변경
        first_provider = next(
            line for line in text.splitlines() if line.lstrip().startswith("provider:")
        )
        assert "ollama" in first_provider

    def test_default_provider_when_blank(self, tmp_path):
        dest, _ = self._wizard_with_inputs(tmp_path, ["", "", ""])
        text = dest.read_text(encoding="utf-8")
        assert 'provider: "anthropic"' in text

    def test_invalid_provider_reprompts(self, tmp_path):
        dest, output = self._wizard_with_inputs(
            tmp_path, ["bogus", "openai", "", ""],
        )
        text = dest.read_text(encoding="utf-8")
        assert 'provider: "openai"' in text
        assert "알 수 없는 프로바이더" in output

    def test_applies_model_override(self, tmp_path):
        dest, _ = self._wizard_with_inputs(
            tmp_path, ["anthropic", "claude-haiku-4-5", ""],
        )
        text = dest.read_text(encoding="utf-8")
        # 첫 model: 라인이 변경되었는지 — model: null 이었던 항목이 우선 치환
        first_model = next(
            line for line in text.splitlines() if line.lstrip().startswith("model:")
        )
        assert "claude-haiku-4-5" in first_model

    def test_applies_batch_size(self, tmp_path):
        dest, _ = self._wizard_with_inputs(
            tmp_path, ["anthropic", "", "50"],
        )
        text = dest.read_text(encoding="utf-8")
        first_bs = next(
            line for line in text.splitlines() if line.lstrip().startswith("batch_size:")
        )
        assert "50" in first_bs

    def test_invalid_batch_size_reprompts(self, tmp_path):
        dest, output = self._wizard_with_inputs(
            tmp_path, ["anthropic", "", "abc", "-1", "30"],
        )
        text = dest.read_text(encoding="utf-8")
        first_bs = next(
            line for line in text.splitlines() if line.lstrip().startswith("batch_size:")
        )
        assert "30" in first_bs
        assert "숫자가 아닙니다" in output
        assert "양의 정수" in output

    def test_main_init_config_interactive_flag(self, tmp_path, monkeypatch):
        """--init-config --interactive: 마법사가 호출되어야 한다."""
        called = {"yes": False}

        def fake_wizard(dest, input_fn=None, output=None):
            called["yes"] = True

        monkeypatch.setattr("main.run_interactive_wizard", fake_wizard)
        monkeypatch.chdir(tmp_path)
        code = main(["--init-config", "--interactive"])
        assert code == 0
        assert called["yes"] is True

    def test_main_init_config_without_interactive_skips_wizard(
        self, tmp_path, monkeypatch,
    ):
        called = {"yes": False}

        def fake_wizard(dest, input_fn=None, output=None):
            called["yes"] = True

        monkeypatch.setattr("main.run_interactive_wizard", fake_wizard)
        monkeypatch.chdir(tmp_path)
        code = main(["--init-config"])
        assert code == 0
        assert called["yes"] is False


# ─────────────────────────────────────────────────────────
# CLI run
# ─────────────────────────────────────────────────────────

class TestRunErrorPaths:
    def test_no_project_root_returns_error(self):
        args = build_parser().parse_args([])
        assert run(args) == 1

    def test_nonexistent_project_root_returns_error(self, tmp_path, capsys):
        args = build_parser().parse_args([str(tmp_path / "nope")])
        assert run(args) == 1
        err = capsys.readouterr().err
        assert "찾을 수 없음" in err

    def test_missing_config_returns_error(self, tmp_path, capsys):
        (tmp_path / "src").mkdir()
        args = build_parser().parse_args([
            str(tmp_path), "-c", str(tmp_path / "nope.yaml"),
        ])
        assert run(args) == 1
        err = capsys.readouterr().err
        assert "설정 로드 실패" in err


class TestRunSkipLlm:
    def test_skip_llm_produces_report_without_calling_provider(self, tmp_path, capsys):
        """--skip-llm 시 프로바이더 생성 없이 룰 + Others 병합으로 레포트 생성."""
        # 테스트 프로젝트 준비
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "Makefile").write_bytes(b"all:\n")
        (proj / "src").mkdir()
        (proj / "src" / "app.unknown").write_bytes(b"???\n")
        (proj / "mystery.xyz").write_bytes(b"?\n")

        out = tmp_path / "out"
        args = build_parser().parse_args([
            str(proj), "-c", str(Path(__file__).resolve().parent.parent / "config_default.yaml"),
            "-o", str(out), "--skip-llm",
        ])
        # create_provider이 호출되지 않아야 함을 확인
        with patch("main.create_provider") as mock_factory:
            code = run(args)
        assert code == 0
        mock_factory.assert_not_called()

        # JSON 레포트 검증
        json_path = out / "classification-result.json"
        assert json_path.exists()
        data = json.loads(json_path.read_text(encoding="utf-8"))
        assert data["total_files"] == 3
        assert data["verification_stats"] is None
        # Makefile은 Build, src/app.unknown은 path 룰 medium 유지, mystery.xyz는 Others
        paths_by_cat = {f["path"]: f["category"] for f in data["files"]}
        assert paths_by_cat["Makefile"] == "Build"
        assert paths_by_cat["src/app.unknown"] == "Source"  # path 룰로 medium 유지
        assert paths_by_cat["mystery.xyz"] == "Others"


class TestRunSkipVerify:
    def test_skip_verify_keeps_medium_but_still_classifies_unmatched(self, tmp_path):
        """--skip-verify: medium은 유지, unmatched는 LLM 분류 실행."""
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "src").mkdir()
        (proj / "src" / "app.unknown").write_bytes(b"x\n")  # medium (src/)
        (proj / "mystery.xyz").write_bytes(b"?\n")          # unclassified → LLM

        out = tmp_path / "out"
        cfg_path = Path(__file__).resolve().parent.parent / "config_default.yaml"
        args = build_parser().parse_args([
            str(proj), "-c", str(cfg_path), "-o", str(out),
            "--skip-verify", "--provider", "ollama",
        ])
        # ollama 프로바이더를 모킹하여 고정 응답
        fake_provider = MagicMock()
        fake_provider.provider_name = "ollama"
        fake_provider.model_name = "llama3.1:8b"
        fake_provider.chat.return_value = json.dumps([
            {"path": "mystery.xyz", "category": "Config",
             "confidence": "high", "reason": "test"},
        ])

        with patch("main.create_provider", return_value=fake_provider):
            code = run(args)
        assert code == 0

        data = json.loads((out / "classification-result.json").read_text(encoding="utf-8"))
        # verification_stats는 None (검증 건너뜀)
        assert data["verification_stats"] is None
        paths_by_cat = {f["path"]: f["category"] for f in data["files"]}
        assert paths_by_cat["src/app.unknown"] == "Source"
        assert paths_by_cat["mystery.xyz"] == "Config"


class TestRunHappyPath:
    def test_full_pipeline_with_mocked_provider(self, tmp_path):
        """검증 + LLM 분류 전체 흐름."""
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "Makefile").write_bytes(b"all:\n")
        (proj / "src").mkdir()
        (proj / "src" / "a.unknown").write_bytes(b"x\n")
        (proj / "mystery.xyz").write_bytes(b"?\n")

        out = tmp_path / "out"
        cfg_path = Path(__file__).resolve().parent.parent / "config_default.yaml"
        args = build_parser().parse_args([
            str(proj), "-c", str(cfg_path), "-o", str(out),
            "--provider", "ollama",
        ])

        fake_provider = MagicMock()
        fake_provider.provider_name = "ollama"
        fake_provider.model_name = "llama3.1:8b"
        # 첫 호출: 검증, 두 번째: 분류
        fake_provider.chat.side_effect = [
            # 검증 응답
            json.dumps([
                {"path": "src/a.unknown", "agree": True, "reason": "ok"},
            ]),
            # 분류 응답
            json.dumps([
                {"path": "mystery.xyz", "category": "Config",
                 "confidence": "high", "reason": "test"},
            ]),
        ]

        with patch("main.create_provider", return_value=fake_provider):
            code = run(args)
        assert code == 0
        data = json.loads((out / "classification-result.json").read_text(encoding="utf-8"))
        # 검증 통계 포함
        assert data["verification_stats"] is not None
        assert data["verification_stats"]["total"] == 1
        assert data["verification_stats"]["confirmed"] == 1


class TestRunClaudeCliProvider:
    def test_provider_claude_cli_is_wired_into_pipeline(self, tmp_path):
        """--provider claude_cli가 config.llm.provider까지 전달되고, 모킹된 프로바이더로 전체 흐름이 성공해야 한다."""
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "mystery.xyz").write_bytes(b"?\n")

        out = tmp_path / "out"
        cfg_path = Path(__file__).resolve().parent.parent / "config_default.yaml"
        args = build_parser().parse_args([
            str(proj), "-c", str(cfg_path), "-o", str(out),
            "--provider", "claude_cli",
        ])

        # create_provider로 들어오는 config가 provider=claude_cli인지 단언
        fake_provider = MagicMock()
        fake_provider.provider_name = "claude_cli"
        fake_provider.model_name = "claude-sonnet-4-5"
        fake_provider.chat.return_value = json.dumps([
            {"path": "mystery.xyz", "category": "Config",
             "confidence": "high", "reason": "test"},
        ])

        received_configs: list = []
        def capture_factory(llm_config):
            received_configs.append(llm_config)
            return fake_provider

        with patch("main.create_provider", side_effect=capture_factory):
            code = run(args)
        assert code == 0
        assert len(received_configs) == 1
        assert received_configs[0].provider == "claude_cli"
        assert received_configs[0].model == "claude-sonnet-4-5"

        data = json.loads((out / "classification-result.json").read_text(encoding="utf-8"))
        assert data["llm_provider"]["provider"] == "claude_cli"
        assert data["llm_provider"]["model"] == "claude-sonnet-4-5"


class TestRunGitAnalysis:
    def test_skip_git_does_not_call_analyzer(self, tmp_path):
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "Makefile").write_bytes(b"all:\n")

        out = tmp_path / "out"
        cfg_path = Path(__file__).resolve().parent.parent / "config_default.yaml"
        args = build_parser().parse_args([
            str(proj), "-c", str(cfg_path), "-o", str(out),
            "--skip-llm", "--skip-git",
        ])
        with patch("main.analyze_git_files") as mock_git:
            code = run(args)
        assert code == 0
        mock_git.assert_not_called()

        data = json.loads((out / "classification-result.json").read_text(encoding="utf-8"))
        assert "git_analysis" not in data

    def test_git_analysis_runs_when_config_active(self, tmp_path):
        """설정에 git_analysis.enabled + repos가 있으면 analyzer가 호출되어야 한다."""
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "Makefile").write_bytes(b"all:\n")

        out = tmp_path / "out"
        # config_default.yaml을 베이스로 git_analysis 활성화한 임시 yaml 작성
        base_cfg = (Path(__file__).resolve().parent.parent / "config_default.yaml").read_text("utf-8")
        # enabled: false → enabled: true, repos: [] → 단일 매핑
        modified = base_cfg.replace(
            "git_analysis:\n  enabled: false\n  repos: []",
            "git_analysis:\n  enabled: true\n  repos:\n    - path: \".\"\n      repo_root: \".\"\n      branch: null",
        )
        custom_cfg = tmp_path / "cfg.yaml"
        custom_cfg.write_text(modified, encoding="utf-8")

        args = build_parser().parse_args([
            str(proj), "-c", str(custom_cfg), "-o", str(out),
            "--skip-llm",
        ])
        called: list = []
        def mock_analyze(files, root, gcfg, progress, logger):
            called.append((root, gcfg))
            return {
                "generated_at": "2026-04-28T00:00:00+00:00",
                "collection_window_days": 365,
                "default_window_days": 30,
                "default_commit_threshold": 5,
                "repos": [],
                "warnings": [],
                "untracked_count": 1,
                "git_unavailable": True,
            }
        with patch("main.analyze_git_files", side_effect=mock_analyze):
            code = run(args)
        assert code == 0
        assert len(called) == 1

        data = json.loads((out / "classification-result.json").read_text(encoding="utf-8"))
        assert "git_analysis" in data
        assert data["git_analysis"]["git_unavailable"] is True

    def test_git_analyzer_exception_does_not_break_pipeline(self, tmp_path):
        """git_analyzer가 예외를 던져도 분류는 정상 완료되어야 한다 (요구사항 9: 조용히 fallback)."""
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "Makefile").write_bytes(b"all:\n")

        out = tmp_path / "out"
        base_cfg = (Path(__file__).resolve().parent.parent / "config_default.yaml").read_text("utf-8")
        modified = base_cfg.replace(
            "git_analysis:\n  enabled: false\n  repos: []",
            "git_analysis:\n  enabled: true\n  repos:\n    - path: \".\"\n      repo_root: \".\"",
        )
        custom_cfg = tmp_path / "cfg.yaml"
        custom_cfg.write_text(modified, encoding="utf-8")

        args = build_parser().parse_args([
            str(proj), "-c", str(custom_cfg), "-o", str(out), "--skip-llm",
        ])
        with patch("main.analyze_git_files", side_effect=RuntimeError("boom")):
            code = run(args)
        assert code == 0  # 분류는 성공
        data = json.loads((out / "classification-result.json").read_text(encoding="utf-8"))
        # git_meta=None이므로 키 없음
        assert "git_analysis" not in data


class TestMainEntryPoint:
    def test_main_init_config_returns_0(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        code = main(["--init-config"])
        assert code == 0
        assert (tmp_path / "file-classifier.yaml").exists()

    def test_main_no_args_returns_nonzero(self, capsys):
        code = main([])
        assert code == 1


class TestEnsureUtf8Streams:
    def test_reconfigures_non_utf8_stream(self, monkeypatch):
        """비-UTF8 인코딩 스트림이 utf-8로 재구성되어야 한다."""
        from unittest.mock import MagicMock

        fake_stdout = MagicMock()
        fake_stdout.encoding = "cp949"
        fake_stdout.reconfigure = MagicMock()
        fake_stderr = MagicMock()
        fake_stderr.encoding = "cp949"
        fake_stderr.reconfigure = MagicMock()

        monkeypatch.setattr(sys, "stdout", fake_stdout)
        monkeypatch.setattr(sys, "stderr", fake_stderr)

        ensure_utf8_streams()
        fake_stdout.reconfigure.assert_called_once_with(
            encoding="utf-8", errors="replace"
        )
        fake_stderr.reconfigure.assert_called_once_with(
            encoding="utf-8", errors="replace"
        )

    def test_skips_already_utf8_stream(self, monkeypatch):
        from unittest.mock import MagicMock

        fake_stdout = MagicMock()
        fake_stdout.encoding = "utf-8"
        fake_stdout.reconfigure = MagicMock()

        monkeypatch.setattr(sys, "stdout", fake_stdout)
        monkeypatch.setattr(sys, "stderr", fake_stdout)  # 같은 객체

        ensure_utf8_streams()
        fake_stdout.reconfigure.assert_not_called()

    def test_stream_without_reconfigure_is_tolerated(self, monkeypatch):
        """reconfigure 메서드가 없는 스트림도 에러 없이 처리."""
        import io

        monkeypatch.setattr(sys, "stdout", io.StringIO())
        monkeypatch.setattr(sys, "stderr", io.StringIO())
        ensure_utf8_streams()  # 예외 없이 반환
