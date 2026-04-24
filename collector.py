"""파일 메타데이터 수집기 (plan.md §8)."""

from __future__ import annotations

import fnmatch
import logging
import os
from pathlib import Path

from config_loader import CollectorConfig
from models import FileMetadata
from progress import ProgressDisplay


def collect_files(
    project_root: str,
    config: CollectorConfig,
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> list[FileMetadata]:
    """os.walk로 재귀 순회하여 FileMetadata 목록을 반환한다."""
    root_path = Path(project_root).resolve()
    if not root_path.exists():
        raise FileNotFoundError(f"프로젝트 루트를 찾을 수 없음: {project_root}")
    if not root_path.is_dir():
        raise NotADirectoryError(f"프로젝트 루트가 디렉토리가 아님: {project_root}")

    results: list[FileMetadata] = []
    text_count = 0
    binary_count = 0

    for current_dir, dirnames, filenames in os.walk(str(root_path)):
        # 무시할 디렉토리 필터링 (skip_ignored_directories=True인 경우에만)
        if config.skip_ignored_directories:
            filtered: list[str] = []
            for d in dirnames:
                if _matches_any(d, config.ignore_directories):
                    logger.debug(f"디렉토리 무시: {os.path.join(current_dir, d)}")
                else:
                    filtered.append(d)
            # os.walk가 하위 탐색을 건너뛰도록 dirnames를 in-place 수정
            dirnames[:] = filtered

        for name in filenames:
            abs_path = os.path.join(current_dir, name)
            try:
                size = os.path.getsize(abs_path)
            except OSError as e:
                logger.warning(f"파일 크기 조회 실패 ({abs_path}): {e}")
                continue

            is_binary = _is_binary(abs_path, config.binary_check_bytes)
            preview = _read_preview(
                abs_path,
                is_binary=is_binary,
                size=size,
                num_lines=config.preview_lines,
                max_size=config.max_file_size_for_preview,
            )

            rel_path = os.path.relpath(abs_path, str(root_path)).replace(os.sep, "/")
            ext = os.path.splitext(name)[1].lower()
            rel_dir = os.path.dirname(rel_path)

            metadata = FileMetadata(
                path=rel_path,
                filename=name,
                extension=ext,
                size_bytes=size,
                preview_lines=preview,
                directory=rel_dir,
                is_binary=is_binary,
            )
            results.append(metadata)
            if is_binary:
                binary_count += 1
            else:
                text_count += 1

            logger.debug(
                f"파일 수집: {rel_path} ({size} bytes, "
                f"{'binary' if is_binary else 'text'})"
            )
            progress.update_collecting(len(results))

    results.sort(key=lambda f: f.path)
    logger.info(
        f"파일 수집 완료: 전체={len(results)}, 텍스트={text_count}, 바이너리={binary_count}"
    )
    progress.complete_collecting(len(results), text_count, binary_count)
    return results


def _matches_any(name: str, patterns: set[str]) -> bool:
    """정확 일치 또는 fnmatch 글로브 패턴 매칭."""
    if name in patterns:
        return True
    for pattern in patterns:
        if "*" in pattern or "?" in pattern or "[" in pattern:
            if fnmatch.fnmatch(name, pattern):
                return True
    return False


def _is_binary(filepath: str, check_bytes: int) -> bool:
    """처음 N바이트에 null(0x00) 포함 여부. 읽기 실패 시 True."""
    try:
        with open(filepath, "rb") as f:
            chunk = f.read(check_bytes)
    except OSError:
        return True
    return b"\x00" in chunk


def _read_preview(
    filepath: str,
    is_binary: bool,
    size: int,
    num_lines: int,
    max_size: int,
) -> list[str]:
    """utf-8 → latin-1 fallback. 바이너리/대용량은 빈 리스트."""
    if is_binary:
        return []
    if size > max_size:
        return []

    for encoding in ("utf-8", "latin-1"):
        try:
            with open(filepath, "r", encoding=encoding, errors="strict") as f:
                lines: list[str] = []
                for i, line in enumerate(f):
                    if i >= num_lines:
                        break
                    lines.append(line.rstrip("\n"))
                return lines
        except (UnicodeDecodeError, OSError):
            continue
    return []
