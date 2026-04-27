"""rule_classifier.py 테스트."""

from __future__ import annotations

import io
import logging
import re

import pytest

from config_loader import PathRule, RuleConfig
from models import (
    Category,
    ClassificationMethod,
    Confidence,
    FileMetadata,
)
from progress import ProgressDisplay
from rule_classifier import classify_by_rules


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


def _rule_config(
    extension=None, filename=None, filename_pattern=None,
    path=None, generated=None,
) -> RuleConfig:
    return RuleConfig(
        extension=extension or {},
        filename=filename or {},
        filename_pattern=filename_pattern or [],
        path=path or [],
        source_extensions=set(),
        generated_code_patterns=generated or [],
    )


def _progress_and_logger():
    prog = ProgressDisplay(verbose=False, stream=io.StringIO())
    logger = logging.getLogger(f"test-rule-{id(object())}")
    logger.handlers.clear()
    logger.setLevel(logging.DEBUG)
    return prog, logger


# ─── 매칭 순서 & confidence ───

class TestMatchOrder:
    def test_filename_exact_match_is_high(self):
        rules = _rule_config(filename={"Makefile": Category.BUILD})
        files = [_fm("Makefile")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(high) == 1
        assert high[0].category is Category.BUILD
        assert high[0].confidence is Confidence.HIGH
        assert high[0].method is ClassificationMethod.RULE_FILENAME

    def test_filename_pattern_match_is_high(self):
        rules = _rule_config(filename_pattern=[
            (re.compile(r"^Dockerfile\..+$"), Category.INFRA)
        ])
        files = [_fm("Dockerfile.prod")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(high) == 1
        assert high[0].method is ClassificationMethod.RULE_FILENAME_PATTERN

    def test_extension_match_is_high(self):
        rules = _rule_config(extension={".png": Category.ASSET})
        files = [_fm("logo.png", ext=".png", is_binary=True)]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(high) == 1
        assert high[0].category is Category.ASSET
        assert high[0].method is ClassificationMethod.RULE_EXTENSION

    def test_path_match_is_medium(self):
        rules = _rule_config(path=[PathRule("src/", Category.SOURCE)])
        files = [_fm("src/app.unknown", ext=".unknown")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(medium) == 1
        assert medium[0].confidence is Confidence.MEDIUM
        assert medium[0].method is ClassificationMethod.RULE_PATH

    def test_no_match_goes_to_unclassified(self):
        rules = _rule_config()
        files = [_fm("random.xyz", ext=".xyz")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert un == files
        assert high == []
        assert medium == []

    def test_filename_wins_over_extension(self):
        """Makefile은 파일명 룰(Build)이 확장자 룰(Asset)을 이겨야 한다."""
        rules = _rule_config(
            filename={"Makefile": Category.BUILD},
            extension={"": Category.ASSET},  # Makefile은 확장자 없음
        )
        files = [_fm("Makefile", ext="")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert high[0].category is Category.BUILD

    def test_extension_wins_over_path(self):
        """.png 확장자는 path 룰보다 우선 (HIGH vs MEDIUM)."""
        rules = _rule_config(
            extension={".png": Category.ASSET},
            path=[PathRule("src/", Category.SOURCE)],
        )
        files = [_fm("src/logo.png", ext=".png")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(high) == 1
        assert high[0].category is Category.ASSET
        assert medium == []


# ─── exclude_extensions ───

class TestPathExcludeExtensions:
    def test_excluded_extension_becomes_unclassified(self):
        """docs/generate.py는 Doc이 아니라 미매칭으로 넘어가야 한다 (LLM 위임)."""
        rules = _rule_config(path=[
            PathRule("docs/", Category.DOC, exclude_extensions=[".py"]),
        ])
        files = [_fm("docs/generate.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert medium == []
        assert un == files

    def test_non_excluded_extension_still_matches(self):
        """docs/intro.md는 Doc으로 매칭."""
        rules = _rule_config(path=[
            PathRule("docs/", Category.DOC, exclude_extensions=[".py"]),
        ])
        files = [_fm("docs/intro.md", ext=".md")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(medium) == 1
        assert medium[0].category is Category.DOC

    def test_vendor_without_exclusions_still_matches_py(self):
        """vendor/foo.py는 Vendor (exclude_extensions 없으므로)."""
        rules = _rule_config(path=[
            PathRule("vendor/", Category.VENDOR),
        ])
        files = [_fm("vendor/pkg/a.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(medium) == 1
        assert medium[0].category is Category.VENDOR

    def test_rule_order_respected_in_path(self):
        """첫 매칭 우선. assets/가 먼저면 assets/."""
        rules = _rule_config(path=[
            PathRule("assets/", Category.ASSET, exclude_extensions=[".py"]),
            PathRule("src/", Category.SOURCE),
        ])
        # exclude된 assets/x.py는 다음 룰(src/)로 넘어가지 않고 (매칭 '건너뜀'이 아니라)
        # 이 케이스에서 assets/ 룰만 있으므로 미매칭이 된다.
        files = [_fm("assets/x.py", ext=".py")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert un == files  # 다음 src/에는 매칭되지 않음

    def test_skipped_rule_falls_through_to_next_rule(self):
        """assets/ 룰이 제외되었을 때, 이후 src/ 룰에 경로가 매칭되면 매칭 성공."""
        rules = _rule_config(path=[
            PathRule("assets/", Category.ASSET, exclude_extensions=[".py"]),
            PathRule("src/", Category.SOURCE),
        ])
        files = [_fm("src/assets/x.py", ext=".py")]
        # path 검사는 부분 문자열이라 assets/이 먼저 일치하지만 제외 → src/가 대신 매칭
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(medium) == 1
        assert medium[0].category is Category.SOURCE


# ─── 3-way 반환 ───

class TestThreeWayReturn:
    def test_mixed_files_split_correctly(self):
        rules = _rule_config(
            filename={"Makefile": Category.BUILD},
            extension={".png": Category.ASSET},
            path=[PathRule("src/", Category.SOURCE)],
        )
        files = [
            _fm("Makefile"),                   # high
            _fm("logo.png", ext=".png"),       # high
            _fm("src/app.unknown", ext=".x"),  # medium
            _fm("random.xyz", ext=".xyz"),     # unclassified
        ]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(high) == 2
        assert len(medium) == 1
        assert len(un) == 1
        assert {r.category for r in high} == {Category.BUILD, Category.ASSET}
        assert medium[0].category is Category.SOURCE
        assert un[0].filename == "random.xyz"


# ─── generated 태그 ───

class TestGeneratedTag:
    def test_auto_generated_marker_adds_tag(self):
        rules = _rule_config(
            extension={".py": Category.SOURCE},
            generated=["AUTO-GENERATED", "DO NOT EDIT"],
        )
        files = [_fm("build/_pb2.py", ext=".py",
                     preview=["# AUTO-GENERATED: do not modify", "x = 1"])]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert "generated" in high[0].tags

    def test_no_marker_no_tag(self):
        rules = _rule_config(
            extension={".py": Category.SOURCE},
            generated=["AUTO-GENERATED"],
        )
        files = [_fm("a.py", ext=".py", preview=["print('hi')"])]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert "generated" not in high[0].tags

    def test_only_top_10_lines_checked(self):
        rules = _rule_config(
            extension={".py": Category.SOURCE},
            generated=["AUTO-GENERATED"],
        )
        preview = [f"line{i}" for i in range(15)]
        preview[11] = "AUTO-GENERATED"  # 11번째 줄 (인덱스 10 초과)
        files = [_fm("a.py", ext=".py", preview=preview)]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert "generated" not in high[0].tags


# ─── 디렉토리 경계 매칭 ─────────────────────────────────────────

class TestPathBoundaryMatching:
    """`pattern in path` 단순 부분 문자열 매칭은 `vendor/`가 `mavendor/`에도
    걸리는 등 의도하지 않은 매칭을 일으킨다. 디렉토리 경계(`/`)에서만
    매칭되는지 검증한다.
    """

    def test_pattern_does_not_match_partial_directory_name(self):
        """`vendor/` 패턴이 `mavendor/x.js`에 매칭되면 안 된다."""
        rules = _rule_config(path=[PathRule("vendor/", Category.VENDOR)])
        files = [_fm("mavendor/x.js", ext=".js")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert medium == []
        assert un == files

    def test_pattern_does_not_match_word_continuation(self):
        """`cmd/` 패턴이 `frontend/components/cmd-runner/x.ts`에 매칭되면 안 된다."""
        rules = _rule_config(path=[PathRule("cmd/", Category.SOURCE)])
        files = [_fm("frontend/components/cmd-runner/x.ts", ext=".ts")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert medium == []
        assert un == files

    def test_pattern_matches_at_root_boundary(self):
        """`vendor/x.js` (루트의 vendor 디렉토리)는 매칭되어야 한다."""
        rules = _rule_config(path=[PathRule("vendor/", Category.VENDOR)])
        files = [_fm("vendor/x.js", ext=".js")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(medium) == 1
        assert medium[0].category is Category.VENDOR

    def test_pattern_matches_at_nested_boundary(self):
        """`pkg/vendor/x.js` 같은 중첩 위치도 매칭되어야 한다."""
        rules = _rule_config(path=[PathRule("vendor/", Category.VENDOR)])
        files = [_fm("pkg/vendor/x.js", ext=".js")]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert len(medium) == 1
        assert medium[0].category is Category.VENDOR

    def test_test_underscore_pattern_does_not_match_partial(self):
        """`test_` 패턴이 `pkg/attest_data.py` 같은 부분 단어에 매칭되면 안 된다.

        반면 `pkg/test_data.py`(디렉토리 경계 직후 `test_`)는 매칭되어야 한다.
        """
        rules = _rule_config(path=[PathRule("test_", Category.TEST)])
        files = [
            _fm("pkg/attest_data.py", ext=".py"),  # 미매칭 기대
            _fm("pkg/test_data.py", ext=".py"),    # 매칭 기대
        ]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert [r.file.path for r in medium] == ["pkg/test_data.py"]
        assert [f.path for f in un] == ["pkg/attest_data.py"]

    def test_dotgithub_workflows_only_matches_real_workflows(self):
        """`.github/workflows/` 패턴이 임의 폴더 내 `not-dot-github/workflows/`에 안 걸리도록.

        (기존 부분 문자열 매칭에서도 이건 통과했지만, 새 매칭 규칙으로 명시 검증.)
        """
        rules = _rule_config(path=[
            PathRule(".github/workflows/", Category.INFRA),
        ])
        files = [
            _fm(".github/workflows/ci.yml", ext=".yml"),  # 매칭
            _fm("docs/not.github/workflows/x.yml", ext=".yml"),  # 미매칭(.github 앞에 / 경계 없음)
        ]
        prog, logger = _progress_and_logger()
        high, medium, un = classify_by_rules(files, rules, prog, logger)
        assert [r.file.path for r in medium] == [".github/workflows/ci.yml"]
        assert [f.path for f in un] == ["docs/not.github/workflows/x.yml"]
