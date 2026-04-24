"""logger.py 테스트."""

from __future__ import annotations

import logging
import logging.handlers
import sys

import pytest

from config_loader import LoggingConfig, OutputConfig
from logger import LOGGER_NAME, setup_logging


def _make_configs(tmp_path, file_level: str = "DEBUG"):
    output = OutputConfig(
        directory=str(tmp_path),
        json_filename="r.json",
        html_filename="r.html",
        log_filename="test.log",
    )
    logging_cfg = LoggingConfig(
        console_level="INFO",
        file_level=file_level,
        max_file_size=1024,
        backup_count=1,
    )
    return logging_cfg, output


class TestSetupLogging:
    def test_returns_logger_with_expected_name(self, tmp_path):
        logging_cfg, output = _make_configs(tmp_path)
        logger = setup_logging(logging_cfg, output)
        assert logger.name == LOGGER_NAME

    def test_console_level_warning_when_not_verbose(self, tmp_path):
        """verbose=False일 때 콘솔 핸들러는 WARNING이어야 한다 (stdout progress와 충돌 방지)."""
        logging_cfg, output = _make_configs(tmp_path)
        logger = setup_logging(logging_cfg, output, verbose=False)
        console_handlers = [
            h for h in logger.handlers
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.handlers.RotatingFileHandler)
        ]
        assert len(console_handlers) == 1
        assert console_handlers[0].level == logging.WARNING
        assert console_handlers[0].stream is sys.stderr

    def test_console_level_debug_when_verbose(self, tmp_path):
        logging_cfg, output = _make_configs(tmp_path)
        logger = setup_logging(logging_cfg, output, verbose=True)
        console_handlers = [
            h for h in logger.handlers
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.handlers.RotatingFileHandler)
        ]
        assert console_handlers[0].level == logging.DEBUG

    def test_file_handler_writes_debug_logs(self, tmp_path):
        logging_cfg, output = _make_configs(tmp_path, file_level="DEBUG")
        logger = setup_logging(logging_cfg, output)
        logger.debug("hello-debug")
        logger.info("hello-info")

        # 파일 핸들러 flush
        for h in logger.handlers:
            if isinstance(h, logging.handlers.RotatingFileHandler):
                h.flush()

        log_file = tmp_path / "test.log"
        assert log_file.exists()
        content = log_file.read_text(encoding="utf-8")
        assert "hello-debug" in content
        assert "hello-info" in content

    def test_file_handler_respects_file_level(self, tmp_path):
        """file_level=INFO면 DEBUG는 기록되면 안 된다."""
        logging_cfg, output = _make_configs(tmp_path, file_level="INFO")
        logger = setup_logging(logging_cfg, output)
        logger.debug("should-not-appear")
        logger.info("should-appear")

        for h in logger.handlers:
            if isinstance(h, logging.handlers.RotatingFileHandler):
                h.flush()

        content = (tmp_path / "test.log").read_text(encoding="utf-8")
        assert "should-not-appear" not in content
        assert "should-appear" in content

    def test_output_directory_is_created(self, tmp_path):
        """출력 디렉토리가 없으면 생성한다."""
        sub = tmp_path / "nested" / "output"
        output = OutputConfig(
            directory=str(sub),
            json_filename="r.json",
            html_filename="r.html",
            log_filename="t.log",
        )
        logging_cfg = LoggingConfig("INFO", "DEBUG", 1024, 1)
        setup_logging(logging_cfg, output)
        assert sub.exists()
        assert (sub / "t.log").exists()

    def test_repeated_setup_does_not_duplicate_handlers(self, tmp_path):
        logging_cfg, output = _make_configs(tmp_path)
        setup_logging(logging_cfg, output)
        logger = setup_logging(logging_cfg, output)
        # 콘솔 1 + 파일 1 = 2개여야 한다
        assert len(logger.handlers) == 2

    def test_log_format_includes_timestamp_and_level(self, tmp_path):
        logging_cfg, output = _make_configs(tmp_path)
        logger = setup_logging(logging_cfg, output)
        logger.warning("format-check")
        for h in logger.handlers:
            if isinstance(h, logging.handlers.RotatingFileHandler):
                h.flush()
        content = (tmp_path / "test.log").read_text(encoding="utf-8")
        # 포맷: "YYYY-MM-DD HH:MM:SS,mmm [WARN ] file-classifier - format-check"
        assert "[WARNI" in content or "[WARN " in content  # levelname-5 패딩
        assert "file-classifier" in content
        assert "format-check" in content
