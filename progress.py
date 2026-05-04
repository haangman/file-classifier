"""실시간 진행 상황 표시 (plan.md §6). stdout에만 출력 — 로그는 stderr/파일로 분리."""

from __future__ import annotations

import os
import sys
import time
import unicodedata
from typing import Optional

from models import ClassificationMethod, ClassificationResult


def _display_width(s: str) -> int:
    """터미널 표시 폭. CJK Wide/Fullwidth 글자는 2칸으로 카운트."""
    width = 0
    for ch in s:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            width += 2
        else:
            width += 1
    return width


_ANSI_CODES = {
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "cyan": "\033[36m",
    "bold": "\033[1m",
    "reset": "\033[0m",
}


def _color_supported(stream) -> bool:
    """NO_COLOR 환경변수 / 비-tty 시 비활성. tty면 활성."""
    if os.environ.get("NO_COLOR"):
        return False
    isatty = getattr(stream, "isatty", None)
    if callable(isatty):
        try:
            return bool(isatty())
        except Exception:
            return False
    return False


class ProgressDisplay:
    """stdout에 실시간 진행 상황 표시."""

    def __init__(self, verbose: bool = False, stream=None,
                 color: Optional[bool] = None):
        self.verbose = verbose
        self._start_time: Optional[float] = None
        self._stream = stream if stream is not None else sys.stdout
        self._llm_start_time: Optional[float] = None
        self._llm_processed_files: int = 0
        self._collecting_last_update_ts: float = 0.0
        self._collecting_last_update_count: int = 0
        self._color_enabled = (
            color if color is not None else _color_supported(self._stream)
        )

    # ─── 내부 유틸 ───
    def _write(self, text: str, end: str = "\n") -> None:
        self._stream.write(text + end)
        self._stream.flush()

    def _elapsed(self) -> str:
        if self._start_time is None:
            return "0.0s"
        delta = time.monotonic() - self._start_time
        if delta < 60:
            return f"{delta:.1f}s"
        minutes, seconds = divmod(int(delta), 60)
        return f"{minutes}m {seconds}s"

    def _color(self, text: str, color: str) -> str:
        if not self._color_enabled:
            return text
        code = _ANSI_CODES.get(color)
        if not code:
            return text
        return f"{code}{text}{_ANSI_CODES['reset']}"

    def _format_seconds(self, sec: float) -> str:
        if sec < 1:
            return "<1s"
        if sec < 60:
            return f"{sec:.0f}s"
        minutes, seconds = divmod(int(sec), 60)
        return f"{minutes}m {seconds}s"

    def _bar(self, value: int, total: int, width: int = 20) -> str:
        if total <= 0:
            filled = 0
        else:
            filled = min(width, round(value / total * width))
        return "█" * filled + "░" * (width - filled)

    # ─── 라이프사이클 ───
    def start(self) -> None:
        self._start_time = time.monotonic()

    def section(self, title: str) -> None:
        bar = "─" * 34
        self._write(bar)
        self._write(f"▶ {title}")
        self._write(bar)

    # ─── 수집 ───
    # 매 파일마다 호출되어도 stdout flush는 100개 또는 50ms 단위로만 발생.
    _COLLECTING_COUNT_STEP = 100
    _COLLECTING_TIME_STEP = 0.05

    def update_collecting(self, current_count: int) -> None:
        now = time.monotonic()
        first_call = self._collecting_last_update_ts == 0.0
        count_delta = current_count - self._collecting_last_update_count
        time_delta = now - self._collecting_last_update_ts
        if (
            first_call
            or count_delta >= self._COLLECTING_COUNT_STEP
            or time_delta >= self._COLLECTING_TIME_STEP
        ):
            self._stream.write(f"\r⏳ Scanning... {current_count} files found")
            self._stream.flush()
            self._collecting_last_update_ts = now
            self._collecting_last_update_count = current_count

    def complete_collecting(self, total: int, text_count: int, binary_count: int) -> None:
        # 줄 끝 개행 + 요약
        self._stream.write("\r" + " " * 60 + "\r")
        self._write(self._color(
            f"✅ {total} files collected ({text_count} text, {binary_count} binary) "
            f"[{self._elapsed()}]",
            "green",
        ))

    # ─── Git 분석 ───
    def start_git_analysis(self, repo_count: int, file_count: int) -> None:
        self._write(f"🔍 Git analysis: scanning {repo_count} repo(s), {file_count} files...")

    def update_git_repo(self, repo_idx: int, total_repos: int,
                        repo_path: str, commit_count: int) -> None:
        self._write(f"  └─ repo {repo_idx}/{total_repos} ({repo_path}) — {commit_count} commits")

    def complete_git_analysis(self, matched: int, untracked: int,
                              warnings: int, elapsed: Optional[float] = None) -> None:
        elapsed_text = f"{elapsed:.1f}s" if elapsed is not None else self._elapsed()
        self._write(self._color(
            f"✅ Git analysis: {matched} matched, {untracked} untracked, "
            f"{warnings} warning(s) [{elapsed_text}]",
            "green",
        ))

    def show_git_warning(self, message: str) -> None:
        self._write(self._color(f"⚠️  {message}", "yellow"))

    # ─── 룰 분류 ───
    def complete_rules(self, high_count: int, medium_count: int,
                       unmatched_count: int, total: int) -> None:
        matched = high_count + medium_count
        self._write(self._color(
            f"✅ Rule-based: {matched} / {total} classified [{self._elapsed()}]",
            "green",
        ))
        self._write(f"   High confidence:   {high_count} (filename/extension)")
        self._write(f"   Medium confidence: {medium_count} (path-based, LLM verification needed)")
        self._write(f"   Unmatched:         {unmatched_count} (LLM classification needed)")

    # ─── LLM 검증 ───
    def start_verification(self, count: int) -> None:
        self._write(f"🔍 Verifying {count} path-based classifications with LLM...")

    def complete_verification(self, confirmed: int, reclassified: int) -> None:
        self._write(self._color(
            f"✅ Verification: {confirmed} confirmed, {reclassified} reclassified "
            f"[{self._elapsed()}]",
            "green",
        ))

    # ─── LLM 분류 ───
    def start_llm(self, provider: str, model: str,
                  total_files: int, total_batches: int) -> None:
        self._write(f"▶ LLM classification ({provider} / {model})")
        self._write(f"  {total_files} files in {total_batches} batches")
        self._llm_start_time = time.monotonic()
        self._llm_processed_files = 0

    def update_llm_batch(self, batch_num: int, total_batches: int,
                         files_in_batch: int, batch_time: float,
                         high: int, medium: int, low: int) -> None:
        line = (
            f"📦 Batch {batch_num:>2}/{total_batches} · "
            f"{files_in_batch:>3} files · "
            f"{batch_time:>4.1f}s"
        )
        if self.verbose:
            line += f"  [H:{high} M:{medium} L:{low}]"
        self._write(line)
        self._llm_processed_files += files_in_batch

    def update_llm_progress_bar(self, batch_num: int, total_batches: int) -> None:
        pct = 0 if total_batches == 0 else int(batch_num / total_batches * 100)
        bar = self._bar(batch_num, total_batches, width=32)

        # ETA · 처리량 — 첫 배치 후부터 표시, 마지막 배치는 의미 없으므로 생략
        extra = ""
        if (
            self._llm_start_time is not None
            and 0 < batch_num < total_batches
            and self._llm_processed_files > 0
        ):
            elapsed = time.monotonic() - self._llm_start_time
            if elapsed > 0:
                rate = self._llm_processed_files / elapsed
                avg_batch_time = elapsed / batch_num
                eta_sec = (total_batches - batch_num) * avg_batch_time
                extra = (
                    f" · ETA {self._format_seconds(eta_sec)}"
                    f" · {rate:.1f} f/s"
                )

        self._stream.write(
            f"\r{bar} {pct:>3}% ({batch_num}/{total_batches} batches){extra}"
        )
        self._stream.flush()
        if batch_num == total_batches:
            self._write("")  # 줄바꿈

    def start_retry(self, count: int) -> None:
        self._write(f"🔄 Retrying {count} low-confidence files...")

    def complete_retry(self, reclassified: int, still_low: int) -> None:
        self._write(self._color(
            f"✅ Retry: {reclassified} reclassified, {still_low} still need review",
            "green",
        ))

    def complete_llm(self, total: int, high: int, medium: int, low: int,
                     elapsed: float) -> None:
        self._write(self._color(
            f"✅ LLM complete: {total} files [H:{high} M:{medium} L:{low}] ({elapsed:.1f}s)",
            "green",
        ))

    # ─── API 에러 ───
    def show_api_retry(self, batch_num: int, attempt: int,
                       max_retries: int, wait: float, error: str) -> None:
        self._write(self._color(
            f"⚠️  Batch {batch_num} API error: {error}. "
            f"Retry {attempt}/{max_retries} in {wait:.1f}s...",
            "yellow",
        ))

    def show_api_failure(self, batch_num: int, file_count: int) -> None:
        self._write(self._color(
            f"❌ Batch {batch_num} failed. {file_count} files → Others (needs-review)",
            "red",
        ))

    # ─── 레포트 ───
    def show_report(self, json_path: str, html_path: str, log_path: str) -> None:
        self._write("📊 Reports generated:")
        self._write(f"   JSON: {json_path}")
        self._write(f"   HTML: {html_path}")
        self._write(f"   Log:  {log_path}")

    # ─── 최종 요약 ───
    def show_summary(
        self,
        results: list[ClassificationResult],
        provider_info: Optional[dict],
        config_path: str,
        verification_stats: Optional[dict],
        category_order: Optional[list[str]] = None,
    ) -> None:
        """카테고리 순서는 사용자 정의(config.category_names() 순). 미지정 시 등장 순."""
        total = len(results)
        bar = "═" * 34
        self._write(bar)
        self._write(" SUMMARY")
        self._write(bar)
        self._write(f" Total files:  {total:,}")
        self._write("─" * 34)

        # 카테고리별 막대 — 사용자 정의 순서 우선, 미지정 시 결과에서 등장한 순
        by_cat: dict[str, int] = {}
        for r in results:
            by_cat[r.category] = by_cat.get(r.category, 0) + 1

        if category_order:
            ordered = list(category_order)
            # 결과에 있는데 순서에 빠진 카테고리는 끝에 (LLM이 알 수 없는 이름 반환 등)
            for name in by_cat:
                if name not in ordered:
                    ordered.append(name)
        else:
            ordered = list(by_cat.keys())

        # 카테고리 라벨 폭 계산 — 한글(W/F) 글자는 2칸으로 셈
        label_w = max((_display_width(n) for n in ordered), default=8) + 1

        for name in ordered:
            count = by_cat.get(name, 0)
            pct = 0.0 if total == 0 else count / total * 100
            pad = " " * max(0, label_w - _display_width(name))
            self._write(
                f" {name}{pad}{self._bar(count, total)} {count:>4}  {pct:>5.1f}%"
            )

        self._write("─" * 34)

        # 메서드 분포
        rule_methods = {
            ClassificationMethod.RULE_EXTENSION,
            ClassificationMethod.RULE_FILENAME,
            ClassificationMethod.RULE_FILENAME_PATTERN,
            ClassificationMethod.RULE_PATH,
        }
        verified_methods = {
            ClassificationMethod.RULE_PATH_VERIFIED,
            ClassificationMethod.LLM_RECLASSIFIED,
        }
        llm_methods = {
            ClassificationMethod.LLM_BATCH,
            ClassificationMethod.LLM_RETRY,
        }

        rule_count = sum(1 for r in results if r.method in rule_methods)
        verified_count = sum(1 for r in results if r.method in verified_methods)
        llm_count = sum(1 for r in results if r.method in llm_methods)

        if total > 0:
            parts = [f"Rule {rule_count / total * 100:.1f}%"]
            if verified_count > 0:
                parts.append(f"Rule+LLM {verified_count / total * 100:.1f}%")
            parts.append(f"LLM {llm_count / total * 100:.1f}%")
            self._write(" Method:     " + " · ".join(parts))

        if verification_stats:
            self._write(
                f" Verified:   {verification_stats['total']} path-based "
                f"({verification_stats['confirmed']} confirmed, "
                f"{verification_stats['reclassified']} reclassified)"
            )

        if provider_info:
            self._write(f" Provider:   {provider_info['provider']} / {provider_info['model']}")

        if config_path:
            self._write(f" Config:     {config_path}")

        review_count = sum(1 for r in results if "needs-review" in r.tags)
        if review_count:
            self._write(f" Review:     {review_count} files need manual review")

        self._write(f" Elapsed:    {self._elapsed()}")
        self._write(bar)
