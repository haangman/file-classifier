"""로깅 설정 (plan.md §5).

- 콘솔 핸들러: stderr. verbose=False이면 WARNING (stdout progress와 충돌 방지).
- 파일 핸들러: RotatingFileHandler. 레벨은 logging_config.file_level.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from config_loader import LoggingConfig, OutputConfig


LOGGER_NAME = "file-classifier"
_LOG_FORMAT = "%(asctime)s [%(levelname)-5s] %(name)s - %(message)s"


def setup_logging(
    logging_config: LoggingConfig,
    output_config: OutputConfig,
    verbose: bool = False,
) -> logging.Logger:
    """로거를 초기화하고 반환한다."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG)  # 핸들러별 레벨이 실제 기준

    # 기존 핸들러 제거 (테스트에서 중복 호출 시 핸들러가 누적되지 않도록)
    for h in list(logger.handlers):
        logger.removeHandler(h)

    # 콘솔 핸들러 (stderr)
    console = logging.StreamHandler(sys.stderr)
    console_level = logging.DEBUG if verbose else logging.WARNING
    console.setLevel(console_level)
    console.setFormatter(logging.Formatter(_LOG_FORMAT))
    logger.addHandler(console)

    # 파일 핸들러 (RotatingFileHandler)
    out_dir = Path(output_config.directory)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        log_path = out_dir / output_config.log_filename
        file_handler = logging.handlers.RotatingFileHandler(
            filename=str(log_path),
            maxBytes=logging_config.max_file_size,
            backupCount=logging_config.backup_count,
            encoding="utf-8",
        )
        file_level = getattr(logging, logging_config.file_level.upper(), logging.DEBUG)
        file_handler.setLevel(file_level)
        file_handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        logger.addHandler(file_handler)
    except OSError as e:
        # 파일 로깅 실패 시 콘솔 경고만 출력하고 계속 진행 (plan.md §15)
        print(f"경고: 로그 파일 생성 실패 — {e}. 파일 로깅 없이 계속 진행합니다.",
              file=sys.stderr)

    # propagate 비활성화: 루트 로거로 이중 전파 방지
    logger.propagate = False
    return logger
