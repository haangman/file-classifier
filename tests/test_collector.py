"""collector.py 테스트."""

from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest

from collector import _is_binary, _matches_any, _read_preview, collect_files
from config_loader import CollectorConfig
from progress import ProgressDisplay


def _make_collector_cfg(ignore: set[str] | None = None) -> CollectorConfig:
    return CollectorConfig(
        preview_lines=5,
        binary_check_bytes=512,
        max_file_size_for_preview=1_000_000,
        ignore_directories=ignore or {".git", "node_modules", "*.egg-info"},
        skip_ignored_directories=True,
    )


def _make_progress():
    return ProgressDisplay(verbose=False, stream=io.StringIO())


def _make_logger():
    logger = logging.getLogger("test-collector")
    logger.handlers.clear()
    logger.setLevel(logging.DEBUG)
    return logger


class TestMatchesAny:
    def test_exact_match(self):
        assert _matches_any(".git", {".git", "node_modules"})

    def test_glob_pattern(self):
        assert _matches_any("foo.egg-info", {"*.egg-info"})
        assert not _matches_any("foo.py", {"*.egg-info"})

    def test_no_match(self):
        assert not _matches_any("src", {".git"})


class TestIsBinary:
    def test_text_file(self, tmp_path):
        f = tmp_path / "a.txt"
        f.write_bytes(b"hello world\n")
        assert _is_binary(str(f), 512) is False

    def test_binary_file_with_null_bytes(self, tmp_path):
        f = tmp_path / "a.bin"
        f.write_bytes(b"PNG\x00\x00\xff\xff")
        assert _is_binary(str(f), 512) is True

    def test_nonexistent_file_returns_true(self, tmp_path):
        assert _is_binary(str(tmp_path / "missing"), 512) is True


class TestReadPreview:
    def test_utf8_text_preview(self, tmp_path):
        f = tmp_path / "a.py"
        content = "line1\nline2\nline3\nline4\nline5\nline6\n"
        f.write_text(content, encoding="utf-8")
        lines = _read_preview(str(f), is_binary=False, size=len(content),
                              num_lines=3, max_size=1_000_000)
        assert lines == ["line1", "line2", "line3"]

    def test_latin1_fallback(self, tmp_path):
        # utf-8로 디코드 불가능한 라틴-1 바이트
        f = tmp_path / "a.txt"
        f.write_bytes(b"\xe9\xe8\n")
        lines = _read_preview(str(f), is_binary=False, size=3,
                              num_lines=5, max_size=1_000_000)
        # latin-1로는 해석 가능해야 함
        assert len(lines) == 1

    def test_binary_returns_empty(self, tmp_path):
        f = tmp_path / "a.bin"
        f.write_bytes(b"\x00\x01\x02")
        assert _read_preview(str(f), is_binary=True, size=3,
                             num_lines=5, max_size=1_000_000) == []

    def test_large_file_returns_empty(self, tmp_path):
        f = tmp_path / "big.txt"
        f.write_text("x", encoding="utf-8")
        assert _read_preview(str(f), is_binary=False, size=2_000_000,
                             num_lines=5, max_size=1_000_000) == []


class TestCollectFiles:
    def test_nonexistent_root_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            collect_files(str(tmp_path / "nope"), _make_collector_cfg(),
                          _make_progress(), _make_logger())

    def test_file_instead_of_dir_raises(self, tmp_path):
        f = tmp_path / "file.txt"
        f.write_text("x", encoding="utf-8")
        with pytest.raises(NotADirectoryError):
            collect_files(str(f), _make_collector_cfg(),
                          _make_progress(), _make_logger())

    def test_basic_collection(self, tmp_path):
        (tmp_path / "a.py").write_text("print()", encoding="utf-8")
        (tmp_path / "b.md").write_text("# doc", encoding="utf-8")
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "c.js").write_text("console.log()", encoding="utf-8")

        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        paths = [f.path for f in files]
        assert "a.py" in paths
        assert "b.md" in paths
        assert "sub/c.js" in paths

    def test_ignore_directories_are_skipped(self, tmp_path):
        (tmp_path / "a.py").write_text("x", encoding="utf-8")
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "config").write_text("x", encoding="utf-8")
        (tmp_path / "node_modules").mkdir()
        (tmp_path / "node_modules" / "pkg.js").write_text("x", encoding="utf-8")

        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        paths = {f.path for f in files}
        assert paths == {"a.py"}

    def test_glob_ignore_pattern(self, tmp_path):
        (tmp_path / "a.py").write_text("x", encoding="utf-8")
        egg = tmp_path / "myproject.egg-info"
        egg.mkdir()
        (egg / "PKG-INFO").write_text("x", encoding="utf-8")

        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        paths = {f.path for f in files}
        assert paths == {"a.py"}

    def test_skip_ignored_false_includes_everything(self, tmp_path):
        (tmp_path / "a.py").write_text("x", encoding="utf-8")
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "config").write_text("x", encoding="utf-8")

        cfg = _make_collector_cfg()
        cfg.skip_ignored_directories = False
        files = collect_files(str(tmp_path), cfg,
                              _make_progress(), _make_logger())
        paths = {f.path for f in files}
        assert "a.py" in paths
        assert ".git/config" in paths

    def test_metadata_fields(self, tmp_path):
        # write_bytes로 고정 크기 (Windows \r\n 변환 회피)
        content = b"#!/usr/bin/env python\nprint('hi')\n"
        (tmp_path / "script.py").write_bytes(content)
        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        assert len(files) == 1
        f = files[0]
        assert f.filename == "script.py"
        assert f.extension == ".py"
        assert f.size_bytes == len(content)
        assert f.is_binary is False
        assert f.directory == ""
        assert f.preview_lines[0].startswith("#!/usr/bin/env")

    def test_binary_file_detected(self, tmp_path):
        (tmp_path / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        assert len(files) == 1
        assert files[0].is_binary is True
        assert files[0].preview_lines == []

    def test_path_uses_forward_slash(self, tmp_path):
        (tmp_path / "sub" / "nested").mkdir(parents=True)
        (tmp_path / "sub" / "nested" / "x.py").write_text("x", encoding="utf-8")
        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        # 항상 "/"로 통일되어야 한다 (Windows에서도)
        assert files[0].path == "sub/nested/x.py"

    def test_results_sorted_by_path(self, tmp_path):
        for name in ["z.py", "a.py", "m.py"]:
            (tmp_path / name).write_text("x", encoding="utf-8")
        files = collect_files(str(tmp_path), _make_collector_cfg(),
                              _make_progress(), _make_logger())
        assert [f.path for f in files] == ["a.py", "m.py", "z.py"]
