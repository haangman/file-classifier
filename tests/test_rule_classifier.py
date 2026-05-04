"""rule_classifier.py 테스트 (신 형식: 카테고리별 룰)."""

from __future__ import annotations

import io
import logging
import re
from typing import Optional

import pytest

from config_loader import (
    CategoryDefinition,
    CategoryRules,
    PathRule,
    RuleMeta,
)
from models import (
    CategorySpec,
    ClassificationMethod,
    Confidence,
    FileMetadata,
)
from progress import ProgressDisplay
from rule_classifier import _flatten_rules, classify_by_rules


def _fm(path: str, ext: str | None = None, preview: list[str] | None = None,
        is_binary: bool = False) -> FileMetadata:
    filename = path.rsplit("/", 1)[-1]
    if ext is None:
        ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    directory = path.rsplit("/", 1)[0] if "/" in path else ""
    return FileMetadata(
        path=path, filename=filename, extension=ext,
        size_bytes=100, preview_lines=preview or [], directory=directory,
        is_binary=is_binary,
    )


def _make_categories(
    *,
    extensions: Optional[dict[str, str]] = None,
    filenames: Optional[dict[str, str]] = None,
    filename_patterns: Optional[list[tuple[re.Pattern, str]]] = None,
    paths: Optional[list[tuple[str, str, Optional[list[str]]]]] = None,
) -> list[CategoryDefinition]:
    """간이 헬퍼: 매처별 dict/list를 받아 카테고리 정의 리스트로 변환.

    paths는 (pattern, category_name, exclude_extensions) 튜플 리스트.
    카테고리 순서는 처음 등장 순.
    """
    by_name: dict[str, CategoryRules] = {}
    order: list[str] = []

    def get(name: str) -> CategoryRules:
        if name not in by_name:
            by_name[name] = CategoryRules()
            order.append(name)
        return by_name[name]

    for ext, cat in (extensions or {}).items():
        get(cat).extensions.append(ext.lower())
    for fname, cat in (filenames or {}).items():
        get(cat).filenames.append(fname)
    for regex, cat in (filename_patterns or []):
        get(cat).filename_patterns.append(regex)
    for pattern, cat, excl in (paths or []):
        get(cat).paths.append(PathRule(
            pattern=pattern, exclude_extensions=excl or [],
        ))

    return [
        CategoryDefinition(
            spec=CategorySpec(name=name, description="", color="#888888"),
            rules=by_name[name],
        )
        for name in order
    ]


def _progress_and_logger():
    prog = ProgressDisplay(verbose=False, stream=io.StringIO())
    logger = logging.getLogger(f"test-rule-{id(object())}")
    logger.handlers.clear()
    logger.setLevel(logging.DEBUG)
    return prog, logger


def _empty_meta() -> RuleMeta:
    return RuleMeta()


# ─── 매칭 순서 & confidence ───

class TestMatchOrder:
    def test_filename_exact_match_is_high(self):
        cats = _make_categories(filenames={"Makefile": "Build"})
        files = [_fm("Makefile")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(high) == 1
        assert high[0].category == "Build"
        assert high[0].confidence is Confidence.HIGH
        assert high[0].method is ClassificationMethod.RULE_FILENAME

    def test_filename_pattern_match_is_high(self):
        cats = _make_categories(filename_patterns=[
            (re.compile(r"^Dockerfile\..+$"), "Infra")
        ])
        files = [_fm("Dockerfile.prod")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(high) == 1
        assert high[0].method is ClassificationMethod.RULE_FILENAME_PATTERN

    def test_extension_match_is_high(self):
        cats = _make_categories(extensions={".png": "Asset"})
        files = [_fm("logo.png", ext=".png", is_binary=True)]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(high) == 1
        assert high[0].category == "Asset"
        assert high[0].method is ClassificationMethod.RULE_EXTENSION

    def test_path_match_is_medium(self):
        cats = _make_categories(paths=[("src/", "Source", None)])
        files = [_fm("src/app.unknown", ext=".unknown")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].confidence is Confidence.MEDIUM
        assert medium[0].method is ClassificationMethod.RULE_PATH

    def test_no_match_goes_to_unclassified(self):
        cats = _make_categories()
        files = [_fm("random.xyz", ext=".xyz")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        # _make_categories가 빈 카테고리 리스트면 spec 검증을 우회하도록 더미 추가
        # 실제로 빈 cats이면 classify_by_rules 호출은 가능 (룰 평탄화 결과 모두 빈 dict/list)
        assert un == files
        assert high == []
        assert medium == []

    def test_filename_wins_over_extension(self):
        """Makefile은 파일명 룰(Build)이 확장자 룰(Asset)을 이겨야 한다."""
        cats = _make_categories(
            filenames={"Makefile": "Build"},
            extensions={"": "Asset"},   # Makefile은 확장자 없음
        )
        files = [_fm("Makefile", ext="")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert high[0].category == "Build"

    def test_extension_wins_over_path(self):
        """.png 확장자는 path 룰보다 우선 (HIGH vs MEDIUM)."""
        cats = _make_categories(
            extensions={".png": "Asset"},
            paths=[("src/", "Source", None)],
        )
        files = [_fm("src/logo.png", ext=".png")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(high) == 1
        assert high[0].category == "Asset"
        assert medium == []


# ─── exclude_extensions ───

class TestPathExcludeExtensions:
    def test_excluded_extension_becomes_unclassified(self):
        """docs/generate.py는 Doc이 아니라 미매칭으로 넘어가야 한다 (LLM 위임)."""
        cats = _make_categories(paths=[
            ("docs/", "Doc", [".py"]),
        ])
        files = [_fm("docs/generate.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert medium == []
        assert un == files

    def test_non_excluded_extension_still_matches(self):
        """docs/intro.md는 Doc으로 매칭."""
        cats = _make_categories(paths=[
            ("docs/", "Doc", [".py"]),
        ])
        files = [_fm("docs/intro.md", ext=".md")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Doc"

    def test_vendor_without_exclusions_still_matches_py(self):
        """vendor/foo.py는 Vendor (exclude_extensions 없으므로)."""
        cats = _make_categories(paths=[
            ("vendor/", "Vendor", None),
        ])
        files = [_fm("vendor/pkg/a.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Vendor"

    def test_skipped_rule_falls_through_to_next_rule(self):
        """assets/ 룰이 제외되었을 때, 이후 src/ 룰에 경로가 매칭되면 매칭 성공."""
        cats = _make_categories(paths=[
            ("assets/", "Asset", [".py"]),
            ("src/", "Source", None),
        ])
        files = [_fm("src/assets/x.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Source"


# ─── 3-way 반환 ───

class TestThreeWayReturn:
    def test_mixed_files_split_correctly(self):
        cats = _make_categories(
            filenames={"Makefile": "Build"},
            extensions={".png": "Asset"},
            paths=[("src/", "Source", None)],
        )
        files = [
            _fm("Makefile"),                   # high
            _fm("logo.png", ext=".png"),       # high
            _fm("src/app.unknown", ext=".x"),  # medium
            _fm("random.xyz", ext=".xyz"),     # unclassified
        ]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(high) == 2
        assert len(medium) == 1
        assert len(un) == 1
        assert {r.category for r in high} == {"Build", "Asset"}
        assert medium[0].category == "Source"
        assert un[0].filename == "random.xyz"


# ─── generated 태그 ───

class TestGeneratedTag:
    def test_auto_generated_marker_adds_tag(self):
        cats = _make_categories(extensions={".py": "Source"})
        meta = RuleMeta(generated_code_patterns=["AUTO-GENERATED", "DO NOT EDIT"])
        files = [_fm("build/_pb2.py", ext=".py",
                     preview=["# AUTO-GENERATED: do not modify", "x = 1"])]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, meta, prog, logger)
        assert "generated" in high[0].tags

    def test_no_marker_no_tag(self):
        cats = _make_categories(extensions={".py": "Source"})
        meta = RuleMeta(generated_code_patterns=["AUTO-GENERATED"])
        files = [_fm("a.py", ext=".py", preview=["print('hi')"])]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, meta, prog, logger)
        assert "generated" not in high[0].tags

    def test_only_top_10_lines_checked(self):
        cats = _make_categories(extensions={".py": "Source"})
        meta = RuleMeta(generated_code_patterns=["AUTO-GENERATED"])
        preview = [f"line{i}" for i in range(15)]
        preview[11] = "AUTO-GENERATED"
        files = [_fm("a.py", ext=".py", preview=preview)]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, meta, prog, logger)
        assert "generated" not in high[0].tags


# ─── 디렉토리 경계 매칭 ─────────────────────────────────────────

class TestPathBoundaryMatching:
    def test_pattern_does_not_match_partial_directory_name(self):
        cats = _make_categories(paths=[("vendor/", "Vendor", None)])
        files = [_fm("mavendor/x.js", ext=".js")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert medium == []
        assert un == files

    def test_pattern_does_not_match_word_continuation(self):
        cats = _make_categories(paths=[("cmd/", "Source", None)])
        files = [_fm("frontend/components/cmd-runner/x.ts", ext=".ts")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert medium == []
        assert un == files

    def test_pattern_matches_at_root_boundary(self):
        cats = _make_categories(paths=[("vendor/", "Vendor", None)])
        files = [_fm("vendor/x.js", ext=".js")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Vendor"

    def test_pattern_matches_at_nested_boundary(self):
        cats = _make_categories(paths=[("vendor/", "Vendor", None)])
        files = [_fm("pkg/vendor/x.js", ext=".js")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Vendor"

    def test_test_underscore_pattern_does_not_match_partial(self):
        cats = _make_categories(paths=[("test_", "Test", None)])
        files = [
            _fm("pkg/attest_data.py", ext=".py"),
            _fm("pkg/test_data.py", ext=".py"),
        ]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert [r.file.path for r in medium] == ["pkg/test_data.py"]
        assert [f.path for f in un] == ["pkg/attest_data.py"]

    def test_dotgithub_workflows_only_matches_real_workflows(self):
        cats = _make_categories(paths=[
            (".github/workflows/", "Infra", None),
        ])
        files = [
            _fm(".github/workflows/ci.yml", ext=".yml"),
            _fm("docs/not.github/workflows/x.yml", ext=".yml"),
        ]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert [r.file.path for r in medium] == [".github/workflows/ci.yml"]
        assert [f.path for f in un] == ["docs/not.github/workflows/x.yml"]


# ─── 신 기능: 카테고리 우선순위 ─────────────────────────────────

class TestPathRuleIndexing:
    """슬래시 패턴은 첫 토큰 인덱스, 슬래시 없는 패턴은 fallback."""

    def test_slash_pattern_goes_to_indexed_bucket(self):
        cats = _make_categories(paths=[
            ("src/", "Source", None),
            (".github/workflows/", "Infra", None),
        ])
        flat = _flatten_rules(cats)
        assert "src" in flat["paths_indexed"]
        assert ".github" in flat["paths_indexed"]
        assert flat["paths_fallback"] == []

    def test_no_slash_pattern_goes_to_fallback(self):
        cats = _make_categories(paths=[("test_", "Test", None)])
        flat = _flatten_rules(cats)
        assert flat["paths_indexed"] == {}
        assert len(flat["paths_fallback"]) == 1
        assert flat["paths_fallback"][0][1].pattern == "test_"

    def test_mixed_indexed_and_fallback_preserve_registration_order(self):
        cats = _make_categories(paths=[
            ("vendor/", "Vendor", None),     # idx=0, indexed: "vendor"
            ("test_", "Test", None),         # idx=1, fallback
            ("src/", "Source", None),        # idx=2, indexed: "src"
        ])
        flat = _flatten_rules(cats)
        assert flat["paths_indexed"]["vendor"][0][0] == 0
        assert flat["paths_indexed"]["src"][0][0] == 2
        assert flat["paths_fallback"][0][0] == 1

    def test_two_rules_same_first_token_grouped(self):
        cats = _make_categories(paths=[
            ("src/lib/", "Source", None),
            ("src/tests/", "Test", None),
        ])
        flat = _flatten_rules(cats)
        assert len(flat["paths_indexed"]["src"]) == 2

    def test_indexing_preserves_classification_outcome_complex(self):
        """인덱싱 후에도 룰 우선순위(등록 순)가 유지되는지: 같은 파일이 두 룰에 매칭"""
        # vendor/ 와 src/ 가 모두 매칭되는 파일은 첫 룰(Vendor) 우선
        cats = [
            CategoryDefinition(
                spec=CategorySpec(name="Vendor", description="", color="#000"),
                rules=CategoryRules(paths=[PathRule(pattern="vendor/")]),
            ),
            CategoryDefinition(
                spec=CategorySpec(name="Source", description="", color="#111"),
                rules=CategoryRules(paths=[PathRule(pattern="src/")]),
            ),
        ]
        # 두 토큰을 모두 가진 파일 — 등록 순으로 Vendor가 우선
        files = [_fm("src/vendor/lib.unknown", ext=".unknown")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Vendor"

    def test_unrelated_file_skips_indexed_rules(self):
        """파일 토큰이 인덱스에 없으면 해당 룰은 평가되지 않음 (fallback만)."""
        cats = _make_categories(paths=[
            ("vendor/", "Vendor", None),    # indexed
            ("test_", "Test", None),        # fallback
        ])
        # docs/test_helper.py — vendor 토큰 없음, test_ fallback에서 매칭
        files = [_fm("docs/test_helper.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert len(medium) == 1
        assert medium[0].category == "Test"


class TestCategoryPriority:
    def test_first_category_wins_when_same_filename(self):
        """같은 filename이 여러 카테고리에 등장하면 첫 카테고리 우선."""
        # _make_categories가 처음 등장 순으로 카테고리 추가
        cats = _make_categories(filenames={"Foo": "First"})
        # 두 번째 카테고리에도 같은 filename — 동일 dict라 한 번만 들어감
        # 실제 multi-category 충돌은 dict로 못 만들므로, 직접 구성:
        cats = [
            CategoryDefinition(
                spec=CategorySpec(name="First", description="", color="#000000"),
                rules=CategoryRules(filenames=["Foo"]),
            ),
            CategoryDefinition(
                spec=CategorySpec(name="Second", description="", color="#111111"),
                rules=CategoryRules(filenames=["Foo"]),
            ),
        ]
        files = [_fm("Foo")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, cats, _empty_meta(), prog, logger)
        assert high[0].category == "First"
