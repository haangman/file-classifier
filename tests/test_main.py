"""main.py 테스트 (LLM은 모킹)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from main import build_parser, ensure_utf8_streams, init_config_file, main, run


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
