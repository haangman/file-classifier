"""reporter.py 테스트."""

from __future__ import annotations

import io
import json
import logging

import pytest

from config_loader import (
    AppConfig,
    CollectorConfig,
    LoggingConfig,
    OutputConfig,
    PromptConfig,
    RuleConfig,
)
from models import (
    Category,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    LLMProviderConfig,
)
from progress import ProgressDisplay
from reporter import _build_html, _build_json, generate_report


def _fm(path: str) -> FileMetadata:
    filename = path.rsplit("/", 1)[-1]
    return FileMetadata(
        path=path, filename=filename,
        extension="." + filename.rsplit(".", 1)[-1] if "." in filename else "",
        size_bytes=10, preview_lines=[], directory="", is_binary=False,
    )


def _r(path: str, cat: Category, conf: Confidence,
       method: ClassificationMethod, tags: list[str] | None = None) -> ClassificationResult:
    return ClassificationResult(
        file=_fm(path), category=cat, confidence=conf,
        method=method, reason="test", tags=tags or [],
    )


def _make_app_config(tmp_path, out_name="out") -> AppConfig:
    out_dir = tmp_path / out_name
    return AppConfig(
        llm=LLMProviderConfig(provider="anthropic", model="claude-test",
                              api_key=None, base_url=None),
        collector=CollectorConfig(10, 512, 1_000_000, set(), True),
        prompt=PromptConfig(10, 30, 3),
        categories={c.value: "" for c in Category},
        rules=RuleConfig({}, {}, [], [], set(), []),
        output=OutputConfig(
            directory=str(out_dir),
            json_filename="r.json",
            html_filename="r.html",
            log_filename="r.log",
        ),
        logging=LoggingConfig("INFO", "DEBUG", 1024, 1),
        config_path="./cfg.yaml",
    )


# ─────────────────────────────────────────────────────────
# JSON
# ─────────────────────────────────────────────────────────

class TestBuildJson:
    def test_summary_counts_and_percentages(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        results = [
            _r("a.py", Category.SOURCE, Confidence.HIGH, ClassificationMethod.RULE_FILENAME),
            _r("b.py", Category.SOURCE, Confidence.HIGH, ClassificationMethod.RULE_EXTENSION),
            _r("c.md", Category.DOC, Confidence.HIGH, ClassificationMethod.RULE_FILENAME),
        ]
        data = _build_json(results, "/proj", cfg, None)
        assert data["total_files"] == 3
        assert data["summary"]["Source"]["count"] == 2
        assert data["summary"]["Source"]["percentage"] == 66.7
        assert data["summary"]["Doc"]["count"] == 1
        assert data["summary"]["Vendor"]["count"] == 0

    def test_all_categories_present_even_if_zero(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        for cat in Category:
            assert cat.value in data["summary"]
            assert data["summary"][cat.value]["count"] == 0

    def test_all_methods_present(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        for m in ClassificationMethod:
            assert m.value in data["classification_methods"]

    def test_verification_stats_propagated(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        stats = {"total": 100, "confirmed": 95, "reclassified": 5}
        data = _build_json([], "/proj", cfg, stats)
        assert data["verification_stats"] == stats

    def test_verification_stats_none_when_skipped(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        assert data["verification_stats"] is None

    def test_files_have_all_fields(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        r = _r("x.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION, tags=["generated"])
        data = _build_json([r], "/proj", cfg, None)
        f = data["files"][0]
        assert f == {
            "path": "x.py", "category": "Source", "confidence": "high",
            "method": "rule:extension", "reason": "test", "tags": ["generated"],
        }

    def test_llm_provider_info_in_json(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        cfg.llm.provider = "openai"
        cfg.llm.model = "gpt-4o"
        data = _build_json([], "/proj", cfg, None)
        assert data["llm_provider"] == {"provider": "openai", "model": "gpt-4o"}


# ─────────────────────────────────────────────────────────
# HTML
# ─────────────────────────────────────────────────────────

class TestBuildHtml:
    def test_contains_html_skeleton(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert "<!DOCTYPE html>" in html_out
        assert "<table>" in html_out
        assert "카테고리별 요약" in html_out

    def test_path_escapes_special_chars(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        r = _r("src/<script>alert.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION)
        data = _build_json([r], "/proj", cfg, None)
        html_out = _build_html(data)
        # HTML 이스케이프되어야 함
        assert "<script>" not in html_out  # 원본 태그가 렌더되면 안됨
        assert "&lt;script&gt;" in html_out

    def test_verification_section_present_with_stats(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg,
                           {"total": 50, "confirmed": 45, "reclassified": 5})
        html_out = _build_html(data)
        assert "50" in html_out
        assert "45" in html_out
        assert "재분류" in html_out or "reclassified" in html_out.lower()

    def test_verification_section_skip_message_when_none(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert "건너뜀" in html_out

    def test_needs_review_tag_uses_highlighted_class(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        r = _r("x.xyz", Category.OTHERS, Confidence.LOW,
               ClassificationMethod.LLM_RETRY, tags=["needs-review"])
        data = _build_json([r], "/proj", cfg, None)
        html_out = _build_html(data)
        assert "tag-review" in html_out


# ─────────────────────────────────────────────────────────
# generate_report 엔드투엔드
# ─────────────────────────────────────────────────────────

class TestGenerateReport:
    def test_writes_json_and_html_files(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        progress = ProgressDisplay(verbose=False, stream=io.StringIO())
        logger = logging.getLogger("test-reporter")
        logger.handlers.clear()
        logger.setLevel(logging.DEBUG)

        results = [
            _r("a.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
        ]
        json_path, html_path = generate_report(
            results, "/proj", cfg, None, progress, logger,
        )
        assert (tmp_path / "out" / "r.json").exists()
        assert (tmp_path / "out" / "r.html").exists()

        loaded = json.loads((tmp_path / "out" / "r.json").read_text(encoding="utf-8"))
        assert loaded["total_files"] == 1
        assert loaded["summary"]["Source"]["count"] == 1

    def test_creates_output_directory_if_missing(self, tmp_path):
        cfg = _make_app_config(tmp_path, out_name="deep/nested/out")
        progress = ProgressDisplay(verbose=False, stream=io.StringIO())
        logger = logging.getLogger("test-reporter-2")
        logger.handlers.clear()
        generate_report([], "/proj", cfg, None, progress, logger)
        assert (tmp_path / "deep" / "nested" / "out" / "r.json").exists()
