"""models.py 테스트."""

import pytest

from models import (
    Category,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    LLMProviderConfig,
)


class TestCategory:
    def test_all_nine_categories_exist(self):
        names = {c.value for c in Category}
        assert names == {
            "Source", "Vendor", "Build", "Config", "Infra",
            "Test", "Asset", "Doc", "Others",
        }

    def test_from_string_valid(self):
        assert Category.from_string("Source") is Category.SOURCE
        assert Category.from_string("Others") is Category.OTHERS

    def test_from_string_invalid_raises_with_valid_list(self):
        with pytest.raises(ValueError) as exc_info:
            Category.from_string("Unknown")
        msg = str(exc_info.value)
        assert "Unknown" in msg
        # 에러 메시지에 유효 카테고리 목록이 포함되어야 한다 (plan.md §4)
        assert "Source" in msg
        assert "Others" in msg


class TestConfidence:
    def test_three_levels(self):
        assert {c.value for c in Confidence} == {"high", "medium", "low"}


class TestClassificationMethod:
    def test_covers_all_classification_paths(self):
        """CLAUDE.md §4: ClassificationMethod는 전 분류 경로를 커버해야 한다."""
        required = {
            "rule:extension",
            "rule:filename",
            "rule:filename_pattern",
            "rule:path",
            "rule:path+llm",
            "llm:reclassified",
            "llm:batch",
            "llm:retry",
        }
        actual = {m.value for m in ClassificationMethod}
        assert actual == required


class TestFileMetadata:
    def test_can_instantiate_with_all_fields(self):
        fm = FileMetadata(
            path="src/main.py",
            filename="main.py",
            extension=".py",
            size_bytes=1024,
            preview_lines=["import os", ""],
            directory="src",
            is_binary=False,
        )
        assert fm.path == "src/main.py"
        assert fm.is_binary is False


class TestClassificationResult:
    def test_default_tags_is_empty_list(self):
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        r = ClassificationResult(
            file=fm,
            category=Category.SOURCE,
            confidence=Confidence.HIGH,
            method=ClassificationMethod.RULE_EXTENSION,
            reason="test",
        )
        assert r.tags == []

    def test_tags_are_independent_between_instances(self):
        """default_factory 덕분에 인스턴스 간 리스트 공유가 없어야 한다."""
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        r1 = ClassificationResult(fm, Category.SOURCE, Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "")
        r2 = ClassificationResult(fm, Category.SOURCE, Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "")
        r1.tags.append("generated")
        assert r2.tags == []


class TestLLMProviderConfig:
    def test_defaults(self):
        cfg = LLMProviderConfig(
            provider="anthropic",
            model="claude-sonnet-4-20250514",
            api_key="key",
            base_url=None,
        )
        assert cfg.temperature == 0.0
        assert cfg.max_tokens == 4096
        assert cfg.batch_size == 30
        assert cfg.retry_batch_size == 10
        assert cfg.max_retries == 3
        assert cfg.retry_base_delay == 1.0
