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
from progress import ProgressDisplay, _color_supported, _display_width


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


class TestANSIColor:
    """ANSI 컬러 헬퍼와 활성/비활성 정책."""

    def test_disabled_in_stringio_default(self, buf):
        # StringIO는 isatty() False → 컬러 비활성
        p = ProgressDisplay(verbose=False, stream=buf)
        assert p._color_enabled is False
        assert p._color("hello", "red") == "hello"

    def test_force_enable_via_init_param(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=True)
        out = p._color("hello", "red")
        assert out.startswith("\033[31m")
        assert out.endswith("\033[0m")
        assert "hello" in out

    def test_force_disable_via_init_param(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=False)
        assert p._color("hi", "green") == "hi"

    def test_unknown_color_passes_through(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=True)
        assert p._color("x", "magenta-puce") == "x"

    def test_no_color_env_disables(self, buf, monkeypatch):
        monkeypatch.setenv("NO_COLOR", "1")
        # tty인 척하는 fake stream
        class FakeTTY:
            def isatty(self): return True
            def write(self, *a, **k): pass
            def flush(self): pass
        assert _color_supported(FakeTTY()) is False

    def test_tty_without_no_color_enables(self, buf, monkeypatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        class FakeTTY:
            def isatty(self): return True
        assert _color_supported(FakeTTY()) is True

    def test_complete_collecting_colored_when_enabled(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=True)
        p.start()
        p.complete_collecting(total=5, text_count=3, binary_count=2)
        out = buf.getvalue()
        assert "\033[32m" in out  # green
        assert "\033[0m" in out
        assert "5 files collected" in out

    def test_complete_collecting_plain_when_disabled(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=False)
        p.start()
        p.complete_collecting(total=5, text_count=3, binary_count=2)
        out = buf.getvalue()
        assert "\033[" not in out
        assert "5 files collected" in out

    def test_api_failure_red_when_enabled(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=True)
        p.show_api_failure(3, file_count=10)
        out = buf.getvalue()
        assert "\033[31m" in out  # red
        assert "Batch 3 failed" in out

    def test_api_retry_yellow_when_enabled(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=True)
        p.show_api_retry(2, attempt=1, max_retries=3, wait=1.5, error="timeout")
        out = buf.getvalue()
        assert "\033[33m" in out  # yellow

    def test_git_warning_yellow_when_enabled(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf, color=True)
        p.show_git_warning("repo not clean")
        out = buf.getvalue()
        assert "\033[33m" in out


class TestUpdateCollectingThrottle:
    """매 파일 호출에도 stdout flush는 제한되어야 한다."""

    def test_first_call_always_writes(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        p.update_collecting(1)
        assert "Scanning... 1 files found" in buf.getvalue()

    def test_rapid_consecutive_calls_throttled(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        # 50ms 미만, 100개 미만 변동
        p.update_collecting(1)
        p.update_collecting(2)
        p.update_collecting(3)
        p.update_collecting(50)
        # 첫 호출(1)만 출력. 이후 99개 미만, 50ms 이내 → 무시
        out = buf.getvalue()
        assert out.count("Scanning...") == 1
        assert "1 files found" in out

    def test_count_step_triggers_update(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        p.update_collecting(1)
        p.update_collecting(101)  # +100 → 트리거
        out = buf.getvalue()
        assert out.count("Scanning...") == 2
        assert "101 files found" in out

    def test_time_step_triggers_update(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        p.update_collecting(1)
        # 50ms 이상 경과한 것처럼 강제
        p._collecting_last_update_ts -= 0.1
        p.update_collecting(2)
        out = buf.getvalue()
        assert out.count("Scanning...") == 2

    def test_many_calls_dont_explode_output(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        for i in range(1, 1001):
            p.update_collecting(i)
        # 1000번 호출했지만 출력은 ~10번 (100개 단위)
        out_count = buf.getvalue().count("Scanning...")
        assert out_count <= 12, f"throttle 미작동: {out_count}회 출력"


class TestLLMProgressBarETA:
    """LLM 진행 바의 ETA·처리량 표시."""

    def test_first_batch_no_eta(self, buf):
        # 진행 바를 처음 호출할 때(통계 부족) ETA 미표시
        p = ProgressDisplay(verbose=False, stream=buf)
        p.start()
        p.start_llm("anthropic", "claude-test", total_files=100, total_batches=10)
        p.update_llm_progress_bar(0, 10)
        out = buf.getvalue()
        assert "ETA" not in out
        assert "f/s" not in out

    def test_eta_shown_mid_progress(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        p.start()
        p.start_llm("anthropic", "claude-test", total_files=100, total_batches=10)
        # 1초 전에 시작한 것처럼 강제, 30개 파일 처리
        p._llm_start_time = p._llm_start_time - 5.0  # 5초 경과로 강제
        p._llm_processed_files = 30
        p.update_llm_progress_bar(3, 10)
        out = buf.getvalue()
        assert "ETA" in out
        assert "f/s" in out
        # 30 files / 5s = 6.0 f/s
        assert "6.0 f/s" in out

    def test_eta_hidden_on_last_batch(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        p.start()
        p.start_llm("anthropic", "claude-test", total_files=100, total_batches=10)
        p._llm_start_time = p._llm_start_time - 5.0
        p._llm_processed_files = 100
        p.update_llm_progress_bar(10, 10)  # 마지막
        out = buf.getvalue()
        assert "100%" in out
        assert "ETA" not in out

    def test_update_llm_batch_accumulates_processed_files(self, buf):
        p = ProgressDisplay(verbose=False, stream=buf)
        p.start()
        p.start_llm("anthropic", "claude-test", total_files=100, total_batches=10)
        p.update_llm_batch(1, 10, 30, 1.5, 20, 8, 2)
        p.update_llm_batch(2, 10, 25, 1.2, 18, 5, 2)
        assert p._llm_processed_files == 55


class TestFormatSeconds:
    def test_under_one_second(self, progress):
        assert progress._format_seconds(0.5) == "<1s"

    def test_seconds(self, progress):
        assert progress._format_seconds(45.0) == "45s"

    def test_minutes_seconds(self, progress):
        assert progress._format_seconds(125.0) == "2m 5s"


class TestDisplayWidth:
    """CJK 글자 폭 계산 — 한글/한자/일본어는 2칸, 영문/숫자는 1칸."""

    def test_ascii_one_per_char(self):
        assert _display_width("Source") == 6
        assert _display_width("") == 0

    def test_korean_two_per_char(self):
        assert _display_width("보안") == 4
        assert _display_width("기타") == 4

    def test_mixed(self):
        # "Source" (6) + "(보안)" → ( =1, 보안 =4, ) =1 → 12
        assert _display_width("Source(보안)") == 12

    def test_fullwidth_punctuation(self):
        # 전각 괄호 등도 2칸
        assert _display_width("（）") == 4


class TestSummaryCJKAlignment:
    """한글 카테고리 라벨이 막대그래프를 한 컬럼에 정렬시키는지 확인."""

    def _summary_lines(self, buf):
        # 막대(█/░)를 포함하는 데이터 라인만 추출
        return [
            line for line in buf.getvalue().splitlines()
            if "█" in line or "░" in line
        ]

    def _bar_display_column(self, line: str) -> int | None:
        """첫 막대 문자가 등장하는 **표시 폭** 위치를 반환."""
        col = 0
        for ch in line:
            if ch in ("█", "░"):
                return col
            col += _display_width(ch)
        return None

    def test_korean_categories_align_bars(self, buf):
        progress = ProgressDisplay(verbose=False, stream=buf)
        progress.start()
        results = [
            _make_result("보안", ClassificationMethod.LLM_BATCH),
            _make_result("성능", ClassificationMethod.LLM_BATCH),
            _make_result("Source", ClassificationMethod.RULE_FILENAME),
            _make_result("DocumentRoot", ClassificationMethod.RULE_PATH),
        ]
        progress.show_summary(
            results=results, provider_info=None,
            config_path="", verification_stats=None,
            category_order=["보안", "성능", "Source", "DocumentRoot"],
        )

        lines = self._summary_lines(buf)
        positions = [self._bar_display_column(line) for line in lines]
        assert len(positions) >= 4
        assert all(p is not None for p in positions)
        assert len(set(positions)) == 1, (
            f"막대 표시 폭 위치 불일치: {positions}\n라인:\n" + "\n".join(lines)
        )

    def test_mixed_width_summary_uses_display_width(self, buf):
        """한글-only 카테고리 집합에서도 정렬이 깨지지 않는다."""
        progress = ProgressDisplay(verbose=False, stream=buf)
        progress.start()
        results = [
            _make_result("소스", ClassificationMethod.RULE_FILENAME),
            _make_result("벤더", ClassificationMethod.RULE_FILENAME),
            _make_result("기타", ClassificationMethod.LLM_BATCH),
        ]
        progress.show_summary(
            results=results, provider_info=None,
            config_path="", verification_stats=None,
            category_order=["소스", "벤더", "기타"],
        )
        lines = [
            line for line in buf.getvalue().splitlines()
            if "█" in line or "░" in line
        ]
        positions = [self._bar_display_column(line) for line in lines]
        assert len(set(positions)) == 1, f"불일치: {positions}"

    def test_ascii_categories_unchanged(self, buf):
        """기존 영문 카테고리도 정렬이 유지된다 (회귀 방지)."""
        progress = ProgressDisplay(verbose=False, stream=buf)
        progress.start()
        results = [
            _make_result("Source", ClassificationMethod.RULE_FILENAME),
            _make_result("Vendor", ClassificationMethod.RULE_FILENAME),
            _make_result("Build", ClassificationMethod.LLM_BATCH),
        ]
        progress.show_summary(
            results=results, provider_info=None,
            config_path="", verification_stats=None,
            category_order=["Source", "Vendor", "Build"],
        )
        lines = [
            line for line in buf.getvalue().splitlines()
            if "█" in line or "░" in line
        ]
        positions = [self._bar_display_column(line) for line in lines]
        assert len(set(positions)) == 1
