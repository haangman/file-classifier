"""LLM 기반 2차 분류기 (plan.md §10).

두 가지 역할:
1. 검증(verify_path_classifications): medium confidence 경로 분류를 LLM으로 확인/교정
2. 분류(classify_by_llm): 룰 미매칭 파일을 LLM으로 분류
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from typing import Optional

from config_loader import AppConfig, PromptConfig
from llm_providers import BaseLLMProvider, LLMAPIError
from models import (
    Category,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    LLMProviderConfig,
)
from progress import ProgressDisplay


# ─────────────────────────────────────────────────────────
# 검증 (medium confidence 대상)
# ─────────────────────────────────────────────────────────

def verify_path_classifications(
    provider: BaseLLMProvider,
    medium_results: list[ClassificationResult],
    config: AppConfig,
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """경로 기반 medium confidence 결과를 LLM으로 검증."""
    if not medium_results:
        return []

    batch_size = config.llm.batch_size
    total = len(medium_results)
    progress.start_verification(total)

    verified: list[ClassificationResult] = []
    for i in range(0, total, batch_size):
        batch = medium_results[i : i + batch_size]
        system_prompt, user_prompt = _build_verification_prompt(
            batch, config.categories
        )
        t0 = time.monotonic()
        try:
            response = _call_llm_with_retry(
                provider, system_prompt, user_prompt, config.llm, progress, logger,
                batch_num=(i // batch_size) + 1,
            )
            batch_results = _parse_verification_response(response, batch, logger)
        except LLMAPIError as e:
            logger.warning(f"검증 배치 실패, 원래 medium 유지: {e}")
            # fallback: 원래 medium 결과 유지
            batch_results = list(batch)
        elapsed = time.monotonic() - t0
        logger.debug(f"검증 배치 {len(batch)}개 완료 ({elapsed:.1f}s)")
        verified.extend(batch_results)

    confirmed = sum(
        1 for r in verified if r.method == ClassificationMethod.RULE_PATH_VERIFIED
    )
    reclassified = sum(
        1 for r in verified if r.method == ClassificationMethod.LLM_RECLASSIFIED
    )
    progress.complete_verification(confirmed, reclassified)
    return verified


def _build_verification_prompt(
    batch: list[ClassificationResult],
    categories: dict[str, str],
) -> tuple[str, str]:
    """검증 전용 시스템/사용자 프롬프트."""
    cat_section = "\n".join(f"- {name}: {desc}" for name, desc in categories.items())
    system_prompt = f"""너는 소프트웨어 프로젝트 파일 분류 검증자다.
각 파일에 대해 현재 분류가 올바른지 판단하라.

## 카테고리
{cat_section}

## 응답 형식
JSON 배열로만 응답하라. 마크다운 펜스나 추가 설명 금지.
[
  {{
    "path": "파일 경로",
    "agree": true/false,
    "suggested_category": "동의하지 않을 경우 제안 카테고리 (agree=true면 null)",
    "reason": "판단 사유"
  }}
]"""

    lines = ["다음 파일들은 경로 기반으로 분류되었다. 각 파일의 분류가 올바른지 검증하라.\n"]
    for idx, r in enumerate(batch, 1):
        preview = "\n".join(r.file.preview_lines[:20]) if r.file.preview_lines else "(프리뷰 없음)"
        lines.append(f"[{idx}]")
        lines.append(f"path: {r.file.path}")
        lines.append(f"current_category: {r.category.value}")
        lines.append(f"classified_by: {r.reason}")
        lines.append("preview:")
        lines.append(preview)
        lines.append("")
    return system_prompt, "\n".join(lines)


def _parse_verification_response(
    response: str,
    batch: list[ClassificationResult],
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """검증 응답 파싱. agree=true면 RULE_PATH_VERIFIED/HIGH, false면 LLM_RECLASSIFIED."""
    parsed = _extract_json_list(response, logger)
    if parsed is None:
        # 파싱 실패: 원래 medium 결과 유지 (안전한 fallback, plan.md §15)
        logger.debug(f"검증 응답 파싱 실패, medium 유지. 원본: {response[:200]}")
        return list(batch)

    # path → verdict 매핑
    verdicts: dict[str, dict] = {}
    for entry in parsed:
        if isinstance(entry, dict) and "path" in entry:
            verdicts[entry["path"]] = entry

    results: list[ClassificationResult] = []
    for r in batch:
        verdict = verdicts.get(r.file.path)
        if verdict is None:
            # 응답 누락: 원래 결과 유지
            results.append(r)
            continue

        agree = bool(verdict.get("agree", True))
        reason = str(verdict.get("reason", r.reason))

        if agree:
            results.append(ClassificationResult(
                file=r.file,
                category=r.category,
                confidence=Confidence.HIGH,
                method=ClassificationMethod.RULE_PATH_VERIFIED,
                reason=reason,
                tags=list(r.tags),
            ))
            logger.debug(f"[VERIFY] {r.file.path} → {r.category.value} confirmed → high")
        else:
            suggested = verdict.get("suggested_category")
            try:
                new_cat = Category.from_string(str(suggested)) if suggested else r.category
            except ValueError:
                logger.debug(
                    f"[VERIFY] {r.file.path} → 제안 카테고리 '{suggested}' 무효, 원래 유지"
                )
                results.append(r)
                continue
            results.append(ClassificationResult(
                file=r.file,
                category=new_cat,
                confidence=Confidence.HIGH,
                method=ClassificationMethod.LLM_RECLASSIFIED,
                reason=reason,
                tags=list(r.tags),
            ))
            logger.debug(
                f"[VERIFY] {r.file.path} → {r.category.value}→{new_cat.value} "
                f"reclassified by LLM"
            )
    return results


# ─────────────────────────────────────────────────────────
# 분류 (미매칭 파일 대상)
# ─────────────────────────────────────────────────────────

def classify_by_llm(
    provider: BaseLLMProvider,
    unclassified: list[FileMetadata],
    config: AppConfig,
    classified_context: Optional[list[ClassificationResult]],
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """미매칭 파일을 LLM으로 분류. low → 재시도 → 여전히 low면 Others+needs-review."""
    if not unclassified:
        return []

    batch_size = config.llm.batch_size
    total = len(unclassified)
    total_batches = (total + batch_size - 1) // batch_size

    progress.start_llm(
        provider.provider_name, provider.model_name, total, total_batches,
    )

    system_prompt = _build_system_prompt(config.categories)

    results: list[ClassificationResult] = []
    start_time = time.monotonic()
    for batch_idx in range(total_batches):
        start = batch_idx * batch_size
        batch = unclassified[start : start + batch_size]
        user_prompt = _build_user_prompt(batch, classified_context, config.prompt)

        t0 = time.monotonic()
        try:
            response = _call_llm_with_retry(
                provider, system_prompt, user_prompt, config.llm, progress, logger,
                batch_num=batch_idx + 1,
            )
            batch_results = _parse_llm_response(response, batch, logger)
        except LLMAPIError:
            progress.show_api_failure(batch_idx + 1, len(batch))
            batch_results = [_make_fallback_result(f, "API 호출 실패") for f in batch]
        batch_time = time.monotonic() - t0

        h = sum(1 for r in batch_results if r.confidence is Confidence.HIGH)
        m = sum(1 for r in batch_results if r.confidence is Confidence.MEDIUM)
        lw = sum(1 for r in batch_results if r.confidence is Confidence.LOW)
        progress.update_llm_batch(
            batch_idx + 1, total_batches, len(batch), batch_time, h, m, lw,
        )
        progress.update_llm_progress_bar(batch_idx + 1, total_batches)
        results.extend(batch_results)

    # low confidence 재시도
    low_results = [r for r in results if r.confidence is Confidence.LOW]
    if low_results:
        progress.start_retry(len(low_results))
        reclassified = _retry_with_more_context(
            provider, low_results, config, system_prompt, progress, logger,
        )
        # 원본 리스트에서 low 항목을 재시도 결과로 교체
        path_to_retry = {r.file.path: r for r in reclassified}
        final_results: list[ClassificationResult] = []
        still_low = 0
        now_ok = 0
        for r in results:
            if r.confidence is Confidence.LOW and r.file.path in path_to_retry:
                new = path_to_retry[r.file.path]
                final_results.append(new)
                if new.confidence is Confidence.LOW:
                    still_low += 1
                else:
                    now_ok += 1
            else:
                final_results.append(r)
        progress.complete_retry(now_ok, still_low)
        results = final_results

    elapsed = time.monotonic() - start_time
    h = sum(1 for r in results if r.confidence is Confidence.HIGH)
    m = sum(1 for r in results if r.confidence is Confidence.MEDIUM)
    lw = sum(1 for r in results if r.confidence is Confidence.LOW)
    progress.complete_llm(len(results), h, m, lw, elapsed)
    return results


def _build_system_prompt(categories: dict[str, str]) -> str:
    """분류 시스템 프롬프트 (JSON 단어 포함 — OpenAI json_object 요구사항)."""
    cat_section = "\n".join(f"- {name}: {desc}" for name, desc in categories.items())
    return f"""너는 소프트웨어 프로젝트 파일 분류기다.
주어진 파일들을 9개 카테고리 중 하나로 분류하라.

## 카테고리
{cat_section}

## 분류 원칙
1. 파일 경로, 파일명, 프리뷰 내용을 종합적으로 고려하라.
2. 확신이 높으면 confidence=high, 경로와 내용이 맞지 않는 등 애매하면 medium, 판단 근거가 부족하면 low.
3. 자체 테스트 코드는 Test, 외부 테스트 프레임워크는 Vendor.
4. 빌드 산출물은 Others (빌드 스크립트·설정은 Build).

## 응답 형식
JSON 배열로만 응답하라. 마크다운 펜스나 추가 설명 금지.
[
  {{
    "path": "파일 경로",
    "category": "카테고리명",
    "confidence": "high|medium|low",
    "reason": "분류 사유"
  }}
]"""


def _build_user_prompt(
    batch: list[FileMetadata],
    classified_context: Optional[list[ClassificationResult]],
    prompt_config: PromptConfig,
) -> str:
    lines: list[str] = []

    # 프로젝트 구조 맥락 (카테고리당 N개 샘플)
    if classified_context:
        lines.append("## 프로젝트 구조 맥락 (기존 분류 예시)")
        by_cat: dict[Category, list[str]] = defaultdict(list)
        for r in classified_context:
            by_cat[r.category].append(r.file.path)
        for cat, paths in sorted(by_cat.items(), key=lambda x: x[0].value):
            sample = paths[: prompt_config.context_examples_per_category]
            lines.append(f"- {cat.value}: {', '.join(sample)}")
        lines.append("")

    lines.append("## 분류 대상")
    for idx, f in enumerate(batch, 1):
        preview_lines = f.preview_lines[: prompt_config.preview_lines]
        preview = "\n".join(preview_lines) if preview_lines else "(프리뷰 없음)"
        lines.append(f"[{idx}]")
        lines.append(f"path: {f.path}")
        lines.append(f"extension: {f.extension or '(없음)'}")
        lines.append(f"size: {f.size_bytes} bytes")
        lines.append(f"binary: {f.is_binary}")
        lines.append("preview:")
        lines.append(preview)
        lines.append("")
    return "\n".join(lines)


def _call_llm_with_retry(
    provider: BaseLLMProvider,
    system_prompt: str,
    user_prompt: str,
    llm_config: LLMProviderConfig,
    progress: ProgressDisplay,
    logger: logging.Logger,
    batch_num: int,
) -> str:
    """지수 백오프 재시도. 대기 = retry_base_delay * 2^attempt."""
    last_error: Optional[Exception] = None
    for attempt in range(llm_config.max_retries):
        try:
            return provider.chat(system_prompt, user_prompt)
        except LLMAPIError as e:
            last_error = e
            wait = llm_config.retry_base_delay * (2 ** attempt)
            if attempt + 1 < llm_config.max_retries:
                progress.show_api_retry(
                    batch_num, attempt + 1, llm_config.max_retries, wait, str(e)
                )
                logger.warning(
                    f"API 호출 실패 (batch {batch_num}, 시도 {attempt + 1}): {e}. "
                    f"{wait:.1f}s 대기 후 재시도."
                )
                time.sleep(wait)
            else:
                logger.error(f"API 호출 최종 실패 (batch {batch_num}): {e}")
    assert last_error is not None
    raise last_error


def _parse_llm_response(
    response: str,
    batch: list[FileMetadata],
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """LLM 응답 파싱. 실패 시 배치 전체 Others/low."""
    parsed = _extract_json_list(response, logger)
    if parsed is None:
        logger.debug(f"LLM 응답 파싱 실패. 원본: {response[:200]}")
        return [_make_fallback_result(f, "LLM 응답 파싱 실패") for f in batch]

    verdicts: dict[str, dict] = {}
    for entry in parsed:
        if isinstance(entry, dict) and "path" in entry:
            verdicts[entry["path"]] = entry

    results: list[ClassificationResult] = []
    for f in batch:
        verdict = verdicts.get(f.path)
        if verdict is None:
            results.append(_make_fallback_result(f, "응답에서 누락"))
            continue
        try:
            category = Category.from_string(str(verdict.get("category", "Others")))
            conf_str = str(verdict.get("confidence", "low")).lower()
            confidence = Confidence(conf_str) if conf_str in {"high", "medium", "low"} else Confidence.LOW
        except ValueError:
            logger.debug(f"[LLM] {f.path} 응답 해석 실패 → Others/low")
            results.append(_make_fallback_result(f, "응답 해석 실패"))
            continue
        reason = str(verdict.get("reason", ""))
        results.append(ClassificationResult(
            file=f, category=category, confidence=confidence,
            method=ClassificationMethod.LLM_BATCH, reason=reason,
        ))
        logger.debug(f"[LLM] {f.path} → {category.value} ({confidence.value})")
    return results


def _retry_with_more_context(
    provider: BaseLLMProvider,
    low_results: list[ClassificationResult],
    config: AppConfig,
    base_system_prompt: str,
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """확장 프리뷰로 재분류. 여전히 low면 Others + needs-review."""
    # 확장 프리뷰로 파일 메타데이터 가공
    retry_files: list[FileMetadata] = []
    for r in low_results:
        file = r.file
        # 이미 읽어둔 preview_lines가 preview_lines보다 작으면 그대로 사용
        retry_files.append(file)  # 여기서는 preview 재로드를 하지 않음 — 기존 값 사용

    # 재시도 프롬프트: 더 긴 프리뷰(여기선 retry_preview_lines 사용)와 명시적 지시
    batch_size = config.llm.retry_batch_size
    retry_prompt_cfg = PromptConfig(
        preview_lines=config.prompt.retry_preview_lines,
        retry_preview_lines=config.prompt.retry_preview_lines,
        context_examples_per_category=config.prompt.context_examples_per_category,
    )

    results: list[ClassificationResult] = []
    total_batches = (len(retry_files) + batch_size - 1) // batch_size
    for batch_idx in range(total_batches):
        start = batch_idx * batch_size
        batch = retry_files[start : start + batch_size]
        user_prompt = _build_user_prompt(batch, None, retry_prompt_cfg)
        try:
            response = _call_llm_with_retry(
                provider, base_system_prompt, user_prompt, config.llm, progress, logger,
                batch_num=1000 + batch_idx,  # 구분용
            )
            batch_results = _parse_llm_response(response, batch, logger)
        except LLMAPIError:
            batch_results = [_make_fallback_result(f, "재시도 API 실패") for f in batch]

        # method를 LLM_RETRY로 갱신, 여전히 low면 needs-review
        for r in batch_results:
            r.method = ClassificationMethod.LLM_RETRY
            if r.confidence is Confidence.LOW:
                r.category = Category.OTHERS
                if "needs-review" not in r.tags:
                    r.tags.append("needs-review")
        results.extend(batch_results)
    return results


# ─────────────────────────────────────────────────────────
# 공용 헬퍼
# ─────────────────────────────────────────────────────────

_JSON_FENCE = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL)


def _extract_json_list(response: str, logger: logging.Logger) -> Optional[list]:
    """응답 텍스트에서 JSON 배열을 추출. 마크다운 펜스/dict 래핑 처리."""
    if not response:
        return None
    text = response.strip()
    # 마크다운 펜스 제거
    fence_match = _JSON_FENCE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # 응답 중간에 JSON이 있을 수 있음 — [ ... ] 패턴 검색
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return None
        else:
            return None

    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        # dict 래핑 시 첫 번째 list value 추출
        for v in parsed.values():
            if isinstance(v, list):
                return v
    return None


def _make_fallback_result(file: FileMetadata, reason: str) -> ClassificationResult:
    """API 실패/파싱 실패 시 Others + low + needs-review."""
    return ClassificationResult(
        file=file,
        category=Category.OTHERS,
        confidence=Confidence.LOW,
        method=ClassificationMethod.LLM_BATCH,
        reason=reason,
        tags=["needs-review"],
    )
