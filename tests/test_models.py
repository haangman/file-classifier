"""models.py 테스트."""

import pytest

from models import (
    CategorySpec,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    GitCommit,
    LLMProviderConfig,
)


class TestCategorySpec:
    def test_required_fields(self):
        s = CategorySpec(name="Source", description="desc", color="#4a90e2")
        assert s.name == "Source"
        assert s.description == "desc"
        assert s.color == "#4a90e2"
        assert s.examples == ()
        assert s.counter_examples == ()

    def test_examples_and_counter_examples(self):
        s = CategorySpec(
            name="Source", description="d", color="#000",
            examples=("src/a.py",),
            counter_examples=("docs/x.py",),
        )
        assert s.examples == ("src/a.py",)
        assert s.counter_examples == ("docs/x.py",)

    def test_frozen(self):
        s = CategorySpec(name="Source", description="d", color="#000")
        with pytest.raises(Exception):
            s.name = "Other"  # type: ignore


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

    def test_git_fields_default_to_none_and_false(self):
        """git_commits/repo_id 기본값이 None이어야 untracked와 commons를 의미적으로 구분 가능."""
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        assert fm.git_commits is None
        assert fm.repo_id is None
        assert fm.git_truncated is False

    def test_git_commits_post_injection_works(self):
        """git_analyzer는 사후에 git_commits를 인플레이스 주입한다."""
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        commits = [GitCommit("abc1234", "2026-04-20T10:00:00+00:00", "Foo", "fix")]
        fm.git_commits = commits
        fm.repo_id = "repo0"
        fm.git_truncated = True
        assert fm.git_commits == commits
        assert fm.repo_id == "repo0"
        assert fm.git_truncated is True

    def test_empty_git_commits_distinguishable_from_none(self):
        """commits=[] (윈도우 외 commons)와 commits=None (untracked)을 구분해야 한다."""
        fm_commons = FileMetadata("a.py", "a.py", ".py", 10, [], "", False,
                                   git_commits=[], repo_id="repo0")
        fm_untracked = FileMetadata("b.py", "b.py", ".py", 10, [], "", False,
                                     git_commits=None, repo_id=None)
        assert fm_commons.git_commits == []
        assert fm_commons.git_commits is not None
        assert fm_untracked.git_commits is None


class TestGitCommit:
    def test_required_fields(self):
        c = GitCommit(
            hash="abc1234",
            date="2026-04-20T10:00:00+09:00",
            author="Foo",
            subject="fix bug",
        )
        assert c.hash == "abc1234"
        assert c.rename_from is None

    def test_rename_from_optional(self):
        c = GitCommit("abc1234", "2026-04-20T10:00:00+00:00", "Foo", "rename",
                      rename_from="old/path.py")
        assert c.rename_from == "old/path.py"

    def test_frozen(self):
        """frozen dataclass — commit pool에서 hashable & 의도치 않은 변경 방지."""
        c = GitCommit("abc1234", "2026-04-20T10:00:00+00:00", "Foo", "fix")
        with pytest.raises(Exception):
            c.hash = "different"  # type: ignore

    def test_equality_for_pool_dedup(self):
        c1 = GitCommit("abc1234", "2026-04-20T10:00:00+00:00", "Foo", "fix")
        c2 = GitCommit("abc1234", "2026-04-20T10:00:00+00:00", "Foo", "fix")
        assert c1 == c2


class TestClassificationResult:
    def test_category_is_string(self):
        """카테고리는 사용자 정의 spec.name (str). enum이 아님."""
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        r = ClassificationResult(
            file=fm,
            category="Source",
            confidence=Confidence.HIGH,
            method=ClassificationMethod.RULE_EXTENSION,
            reason="test",
        )
        assert r.category == "Source"
        assert r.tags == []

    def test_arbitrary_category_name_allowed(self):
        """사용자 정의 카테고리 이름이면 무엇이든 허용."""
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        r = ClassificationResult(fm, "보안취약점", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "")
        assert r.category == "보안취약점"

    def test_tags_are_independent_between_instances(self):
        """default_factory 덕분에 인스턴스 간 리스트 공유가 없어야 한다."""
        fm = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        r1 = ClassificationResult(fm, "Source", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "")
        r2 = ClassificationResult(fm, "Source", Confidence.HIGH,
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
