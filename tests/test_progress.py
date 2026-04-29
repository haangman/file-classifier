"""progress.py 테스트."""

from __future__ import annotations

import io

import pytest

from models import (
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
)
from progress import ProgressDisplay


def _make_result(cat: str, method: ClassificationMethod,
                 tags: list[str] | None = None) -> ClassificationResult:
    fm = FileMetadata(
        path="x", filename="x", extension=".x", size_bytes=0,
        preview_lines=[], directory="", is_binary=False,
    )
    return ClassificationResult(
        file=fm, category=cat, confidence=Confidence.HIGH,
        method=method, reason="", tags=tags or [],
    )


_DEFAULT_ORDER = ["Source", "Vendor", "Build", "Config", "Infra",
                  "Test", "Asset", "Doc", "Others"]


@pytest.fixture
def buf():
    return io.StringIO()


@pytest.fixture
def progress(buf):
    p = ProgressDisplay(verbose=False, stream=buf)
    p.start()
    return p


class TestProgressDisplay:
    def test_section_draws_borders(self, progress, buf):
        progress.section("Collecting files")
        out = buf.getvalue()
        assert "▶ Collecting files" in out
        assert "─" in out

    def test_complete_collecting_shows_counts(self, progress, buf):
        progress.complete_collecting(total=100, text_count=80, binary_count=20)
        out = buf.getvalue()
        assert "100 files collected" in out
        assert "80 text" in out
        assert "20 binary" in out

    def test_complete_rules_shows_three_way_counts(self, progress, buf):
        progress.complete_rules(high_count=500, medium_count=300,
                                unmatched_count=100, total=900)
        out = buf.getvalue()
        assert "800 / 900" in out  # matched = high + medium
        assert "High confidence:   500" in out
        assert "Medium confidence: 300" in out
        assert "Unmatched:         100" in out

    def test_verification_messages(self, progress, buf):
        progress.start_verification(50)
        progress.complete_verification(confirmed=45, reclassified=5)
        out = buf.getvalue()
        assert "Verifying 50" in out
        assert "45 confirmed, 5 reclassified" in out

    def test_update_llm_batch_verbose_includes_h_m_l(self, buf):
        p = ProgressDisplay(verbose=True, stream=buf)
        p.start()
        p.update_llm_batch(1, 10, 30, 1.5, high=20, medium=8, low=2)
        out = buf.getvalue()
        assert "Batch  1/10" in out
        assert "[H:20 M:8 L:2]" in out

    def test_update_llm_batch_non_verbose_hides_h_m_l(self, progress, buf):
        progress.update_llm_batch(1, 10, 30, 1.5, high=20, medium=8, low=2)
        out = buf.getvalue()
        assert "Batch  1/10" in out
        assert "[H:" not in out

    def test_progress_bar_reaches_100(self, progress, buf):
        progress.update_llm_progress_bar(10, 10)
        out = buf.getvalue()
        assert "100%" in out
        assert "(10/10" in out

    def test_api_error_messages(self, progress, buf):
        progress.show_api_retry(3, attempt=1, max_retries=3, wait=2.0, error="timeout")
        progress.show_api_failure(3, file_count=30)
        out = buf.getvalue()
        assert "Batch 3 API error" in out
        assert "Retry 1/3 in 2.0s" in out
        assert "❌ Batch 3 failed" in out
        assert "30 files → Others" in out

    def test_show_report_paths(self, progress, buf):
        progress.show_report("/a/r.json", "/a/r.html", "/a/r.log")
        out = buf.getvalue()
        assert "/a/r.json" in out
        assert "/a/r.html" in out
        assert "/a/r.log" in out

    def test_summary_includes_all_categories_and_totals(self, progress, buf):
        results = [
            _make_result("Source", ClassificationMethod.RULE_FILENAME),
            _make_result("Source", ClassificationMethod.RULE_PATH_VERIFIED),
            _make_result("Vendor", ClassificationMethod.RULE_EXTENSION),
            _make_result("Others", ClassificationMethod.LLM_BATCH, tags=["needs-review"]),
        ]
        progress.show_summary(
            results=results,
            provider_info={"provider": "anthropic", "model": "claude-test"},
            config_path="./cfg.yaml",
            verification_stats={"total": 50, "confirmed": 48, "reclassified": 2},
            category_order=_DEFAULT_ORDER,
        )
        out = buf.getvalue()
        assert "SUMMARY" in out
        assert "Total files:  4" in out
        # 명시한 카테고리 순서대로 모두 표시
        for name in _DEFAULT_ORDER:
            assert name in out
        # 메서드 분포
        assert "Method:" in out
        assert "Rule+LLM" in out
        # 프로바이더/설정/리뷰 줄
        assert "anthropic / claude-test" in out
        assert "./cfg.yaml" in out
        assert "1 files need manual review" in out
        assert "Verified:   50 path-based" in out

    def test_summary_no_verification_stats(self, progress, buf):
        progress.show_summary(results=[], provider_info=None,
                              config_path="", verification_stats=None,
                              category_order=_DEFAULT_ORDER)
        out = buf.getvalue()
        assert "Verified:" not in out

    def test_summary_with_custom_categories(self, progress, buf):
        """사용자 정의 카테고리도 그대로 표시되어야 한다."""
        results = [
            _make_result("보안", ClassificationMethod.LLM_BATCH),
            _make_result("성능", ClassificationMethod.LLM_BATCH),
        ]
        progress.show_summary(
            results=results, provider_info=None,
            config_path="", verification_stats=None,
            category_order=["보안", "성능", "기타"],
        )
        out = buf.getvalue()
        assert "보안" in out
        assert "성능" in out
        assert "기타" in out  # count=0이어도 표시

    def test_elapsed_format(self, progress):
        # _elapsed은 초 단위, 1분 이상이면 'Xm Ys' 포맷
        progress._start_time = progress._start_time - 125  # 125초 전
        elapsed = progress._elapsed()
        assert elapsed == "2m 5s"

    def test_bar_width(self, progress):
        assert len(progress._bar(50, 100, width=20)) == 20
        assert progress._bar(0, 100) == "░" * 20
        # 반올림 → 100/100 는 width 전체
        assert progress._bar(100, 100, width=20) == "█" * 20
        assert progress._bar(5, 0) == "░" * 20  # 0 나누기 방어
