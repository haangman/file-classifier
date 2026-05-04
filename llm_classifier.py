"""LLM 기반 2차 분류기 (plan.md §10).

두 가지 역할:
1. 검증(verify_path_classifications): medium confidence 경로 분류를 LLM으로 확인/교정
2. 분류(classify_by_llm): 룰 미매칭 파일을 LLM으로 분류

신 형식: 프롬프트 템플릿은 config.prompts에서 읽고, 카테고리는
config.categories 기반 (사용자 정의). {{categories_block}}, {{response_format}},
{{file_list}}, {{context_examples}}, {{batch}} 플레이스홀더가 자동 치환된다.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from typing import Optional

from config_loader import AppConfig, CategoryDefinition, PromptConfig, PromptTemplates
from llm_providers import BaseLLMProvider, LLMAPIError
from models import (
    CategorySpec,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    LLMProviderConfig,
)
from progress import ProgressDisplay


# ─────────────────────────────────────────────────────────
# 응답 포맷 상수 — 코드와 강결합. 사용자 system_prompt에서 빠지면 자동 부착.
# ─────────────────────────────────────────────────────────

_CLASSIFY_RESPONSE_FORMAT = """## 응답 형식
JSON 배열로만 응답하라. 마크다운 펜스나 추가 설명 금지.
[
  {
    "path": "파일 경로",
    "category": "카테고리 이름 (위 목록 중 하나)",
    "confidence": "high|medium|low",
    "reason": "분류 사유"
  }
]"""

_VERIFY_RESPONSE_FORMAT = """## 응답 형식
JSON 배열로만 응답하라. 마크다운 펜스나 추가 설명 금지.
[
  {
    "path": "파일 경로",
    "agree": true,
    "suggested_category": "동의하지 않을 경우 제안 카테고리 (agree=true면 null)",
    "reason": "판단 사유"
  }
]"""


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

    valid_names = {c.spec.name for c in config.categories}

    verified: list[ClassificationResult] = []
    for i in range(0, total, batch_size):
        batch = medium_results[i : i + batch_size]
        system_prompt, user_prompt = _render_verify_prompts(
            batch, config.prompts, config.categories,
        )
        t0 = time.monotonic()
        try:
            response = _call_llm_with_retry(
                provider, system_prompt, user_prompt, config.llm, progress, logger,
                batch_num=(i // batch_size) + 1,
            )
            batch_results = _parse_verification_response(
                response, batch, valid_names, logger,
            )
        except LLMAPIError as e:
            logger.warning(f"검증 배치 실패, 원래 medium 유지: {e}")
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


def _parse_verification_response(
    response: str,
    batch: list[ClassificationResult],
    valid_category_names: set[str],
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """검증 응답 파싱. agree=true면 RULE_PATH_VERIFIED/HIGH, false면 LLM_RECLASSIFIED."""
    parsed = _extract_json_list(response, logger)
    if parsed is None:
        # 파싱 실패: 원래 medium 결과 유지 (안전한 fallback)
        logger.debug(f"검증 응답 파싱 실패, medium 유지. 원본: {response[:200]}")
        return list(batch)

    verdicts: dict[str, dict] = {}
    for entry in parsed:
        if isinstance(entry, dict) and "path" in entry:
            verdicts[entry["path"]] = entry

    results: list[ClassificationResult] = []
    for r in batch:
        verdict = verdicts.get(r.file.path)
        if verdict is None:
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
            logger.debug(f"[VERIFY] {r.file.path} → {r.category} confirmed → high")
        else:
            suggested = verdict.get("suggested_category")
            new_cat: Optional[str] = None
            if suggested and str(suggested) in valid_category_names:
                new_cat = str(suggested)
            if new_cat is None:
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
                f"[VERIFY] {r.file.path} → {r.category}→{new_cat} reclassified by LLM"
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
    """미매칭 파일을 LLM으로 분류. low → 재시도 → 여전히 low면 fallback+needs-review."""
    if not unclassified:
        return []

    batch_size = config.llm.batch_size
    total = len(unclassified)
    total_batches = (total + batch_size - 1) // batch_size

    progress.start_llm(
        provider.provider_name, provider.model_name, total, total_batches,
    )

    valid_names = {c.spec.name for c in config.categories}
    system_prompt = _render_classify_system(config.prompts, config.categories)

    # context_examples는 분류 진행 중 변하지 않으므로 한 번만 포맷해 재사용
    context_examples_str = (
        _format_context_examples(
            classified_context, [], config.prompt.context_examples_per_category,
        ) if classified_context else ""
    )

    results: list[ClassificationResult] = []
    start_time = time.monotonic()
    for batch_idx in range(total_batches):
        start = batch_idx * batch_size
        batch = unclassified[start : start + batch_size]
        user_prompt = _render_classify_user_for_batch(
            batch, context_examples_str, config.prompts, config.prompt,
        )

        t0 = time.monotonic()
        try:
            response = _call_llm_with_retry(
                provider, system_prompt, user_prompt, config.llm, progress, logger,
                batch_num=batch_idx + 1,
            )
            batch_results = _parse_llm_response(
                response, batch, valid_names, config.fallback_category, logger,
            )
        except LLMAPIError:
            progress.show_api_failure(batch_idx + 1, len(batch))
            batch_results = [
                make_fallback_result(f, "API 호출 실패", config.fallback_category)
                for f in batch
            ]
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
            provider, low_results, config, system_prompt, valid_names, progress, logger,
        )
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


# ─────────────────────────────────────────────────────────
# 프롬프트 렌더링 (사용자 템플릿 + 자동 치환)
# ─────────────────────────────────────────────────────────

def _format_categories_block(categories: list[CategoryDefinition]) -> str:
    """LLM이 읽기 좋은 카테고리 정의 블록.

    이름·설명·예시·counter_examples를 포함. system_prompt의 {{categories_block}}에 삽입.
    multi-line description은 이어지는 줄을 두 칸 들여써서 마크다운 bullet 안에 안정적으로 머물게 한다.
    """
    lines = ["## 카테고리"]
    for c in categories:
        spec = c.spec
        desc_lines = spec.description.rstrip("\n").split("\n")
        first = desc_lines[0] if desc_lines else ""
        lines.append(f"- **{spec.name}**: {first}")
        for cont in desc_lines[1:]:
            lines.append(f"  {cont}" if cont else "")
        if spec.examples:
            samples = ", ".join(spec.examples[:5])
            lines.append(f"  - 예시: {samples}")
        if spec.counter_examples:
            samples = ", ".join(spec.counter_examples[:5])
            lines.append(f"  - 반례 (이 카테고리가 아닌 예시): {samples}")
    return "\n".join(lines)


def _apply_template(template: str, replacements: dict[str, str]) -> str:
    """단순 {{key}} 치환. 알 수 없는 플레이스홀더는 그대로 두고 호출자가 처리."""
    out = template
    for key, value in replacements.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def _ensure_response_format(rendered: str, fallback_format: str) -> str:
    """system_prompt에 {{response_format}}이 빠졌으면 끝에 자동 부착 (파서 안전망)."""
    # _apply_template으로 치환 후에는 {{response_format}}이 남아 있지 않다.
    # 이 함수는 치환 결과를 받아 fallback_format이 본문에 포함되어 있는지 검사.
    # 부착의 시그너처로 포맷의 첫 줄("## 응답 형식")을 사용.
    marker = "## 응답 형식"
    if marker not in rendered:
        return rendered.rstrip() + "\n\n" + fallback_format
    return rendered


def _render_classify_system(
    prompts: PromptTemplates,
    categories: list[CategoryDefinition],
) -> str:
    cats_block = _format_categories_block(categories)
    rendered = _apply_template(prompts.classify_system, {
        "categories_block": cats_block,
        "response_format": _CLASSIFY_RESPONSE_FORMAT,
    })
    if not rendered.strip():
        # 사용자가 system_prompt를 비워둔 경우: 안전한 디폴트 합성
        rendered = (
            "너는 소프트웨어 프로젝트 파일 분류기다.\n"
            "주어진 파일들을 카테고리 중 하나로 분류하라.\n\n"
            f"{cats_block}\n\n"
            f"{_CLASSIFY_RESPONSE_FORMAT}"
        )
        return rendered
    if "{{" in rendered:
        # 알 수 없는 플레이스홀더 — 빈 문자열로 정리
        rendered = re.sub(r"\{\{[^}]+\}\}", "", rendered)
    rendered = _ensure_response_format(rendered, _CLASSIFY_RESPONSE_FORMAT)
    if cats_block not in rendered:
        rendered = rendered.rstrip() + "\n\n" + cats_block
    return rendered


def _format_file_list(batch: list[FileMetadata], preview_lines: int) -> str:
    lines: list[str] = []
    for idx, f in enumerate(batch, 1):
        preview_lines_used = f.preview_lines[:preview_lines]
        preview = "\n".join(preview_lines_used) if preview_lines_used else "(프리뷰 없음)"
        lines.append(f"[{idx}]")
        lines.append(f"path: {f.path}")
        lines.append(f"extension: {f.extension or '(없음)'}")
        lines.append(f"size: {f.size_bytes} bytes")
        lines.append(f"binary: {f.is_binary}")
        lines.append("preview:")
        lines.append(preview)
        lines.append("")
    return "\n".join(lines)


def _format_context_examples(
    classified_context: Optional[list[ClassificationResult]],
    categories: list[CategoryDefinition],
    examples_per_category: int,
) -> str:
    if not classified_context:
        return ""
    by_cat: dict[str, list[str]] = defaultdict(list)
    for r in classified_context:
        by_cat[r.category].append(r.file.path)

    # 카테고리 순서를 사용자 정의 순서대로
    order = [c.spec.name for c in categories]
    # 정의에 없는 카테고리(예: LLM이 알 수 없는 이름)는 끝에
    for name in by_cat:
        if name not in order:
            order.append(name)

    lines = ["## 프로젝트 구조 맥락 (기존 분류 예시)"]
    has_any = False
    for name in order:
        paths = by_cat.get(name, [])
        if not paths:
            continue
        sample = paths[:examples_per_category]
        lines.append(f"- {name}: {', '.join(sample)}")
        has_any = True
    if not has_any:
        return ""
    return "\n".join(lines) + "\n"


def _render_classify_user_for_batch(
    batch: list[FileMetadata],
    context_examples_str: str,
    prompts: PromptTemplates,
    prompt_cfg: PromptConfig,
) -> str:
    """미리 포맷된 context_examples 문자열을 받아 user prompt를 생성한다.

    `classify_by_llm`은 배치 루프 진입 전에 context_examples_str을 한 번만 만들어
    모든 배치에서 재사용한다 (정렬·포맷 비용을 N→1로 감소).
    """
    file_list = _format_file_list(batch, prompt_cfg.preview_lines)
    template = prompts.classify_user
    if not template.strip():
        if context_examples_str:
            return f"{context_examples_str}\n## 분류 대상\n{file_list}"
        return f"## 분류 대상\n{file_list}"
    return _apply_template(template, {
        "file_list": file_list,
        "context_examples": context_examples_str,
    })


def _render_classify_user(
    batch: list[FileMetadata],
    classified_context: Optional[list[ClassificationResult]],
    prompts: PromptTemplates,
    prompt_cfg: PromptConfig,
) -> str:
    """단발성 렌더 — context를 그때그때 포맷한다 (재시도 경로/테스트용).

    배치 루프 안에서는 `_render_classify_user_for_batch`를 사용해 중복 포맷을 피한다.
    """
    context_examples_str = (
        _format_context_examples(
            classified_context, [], prompt_cfg.context_examples_per_category,
        ) if classified_context else ""
    )
    return _render_classify_user_for_batch(
        batch, context_examples_str, prompts, prompt_cfg,
    )


def _render_verify_prompts(
    batch: list[ClassificationResult],
    prompts: PromptTemplates,
    categories: list[CategoryDefinition],
) -> tuple[str, str]:
    cats_block = _format_categories_block(categories)
    sys_template = prompts.verify_system
    if not sys_template.strip():
        sys_rendered = (
            "너는 소프트웨어 프로젝트 파일 분류 검증자다.\n"
            "각 파일에 대해 현재 분류가 올바른지 판단하라.\n\n"
            f"{cats_block}\n\n"
            f"{_VERIFY_RESPONSE_FORMAT}"
        )
    else:
        sys_rendered = _apply_template(sys_template, {
            "categories_block": cats_block,
            "response_format": _VERIFY_RESPONSE_FORMAT,
        })
        if "{{" in sys_rendered:
            sys_rendered = re.sub(r"\{\{[^}]+\}\}", "", sys_rendered)
        sys_rendered = _ensure_response_format(sys_rendered, _VERIFY_RESPONSE_FORMAT)
        if cats_block not in sys_rendered:
            sys_rendered = sys_rendered.rstrip() + "\n\n" + cats_block

    # 사용자 템플릿
    batch_lines: list[str] = []
    for idx, r in enumerate(batch, 1):
        preview = "\n".join(r.file.preview_lines[:20]) if r.file.preview_lines else "(프리뷰 없음)"
        batch_lines.append(f"[{idx}]")
        batch_lines.append(f"path: {r.file.path}")
        batch_lines.append(f"current_category: {r.category}")
        batch_lines.append(f"classified_by: {r.reason}")
        batch_lines.append("preview:")
        batch_lines.append(preview)
        batch_lines.append("")
    batch_str = "\n".join(batch_lines)

    user_template = prompts.verify_user
    if not user_template.strip():
        user_rendered = (
            "다음 파일들은 경로 기반으로 분류되었다. 각 파일의 분류가 올바른지 검증하라.\n\n"
            f"{batch_str}"
        )
    else:
        user_rendered = _apply_template(user_template, {"batch": batch_str})

    return sys_rendered, user_rendered


# ─────────────────────────────────────────────────────────
# LLM 호출 + 응답 파싱
# ─────────────────────────────────────────────────────────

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
    valid_category_names: set[str],
    fallback_category: str,
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """LLM 응답 파싱. 알 수 없는 카테고리/파싱 실패 시 fallback_category로."""
    parsed = _extract_json_list(response, logger)
    if parsed is None:
        logger.debug(f"LLM 응답 파싱 실패. 원본: {response[:200]}")
        return [
            make_fallback_result(f, "LLM 응답 파싱 실패", fallback_category)
            for f in batch
        ]

    verdicts: dict[str, dict] = {}
    for entry in parsed:
        if isinstance(entry, dict) and "path" in entry:
            verdicts[entry["path"]] = entry

    results: list[ClassificationResult] = []
    for f in batch:
        verdict = verdicts.get(f.path)
        if verdict is None:
            results.append(make_fallback_result(f, "응답에서 누락", fallback_category))
            continue
        cat_str = str(verdict.get("category", fallback_category))
        if cat_str not in valid_category_names:
            logger.debug(
                f"[LLM] {f.path} 알 수 없는 카테고리 '{cat_str}' → {fallback_category}"
            )
            results.append(make_fallback_result(
                f, f"알 수 없는 카테고리 '{cat_str}'", fallback_category,
            ))
            continue
        conf_str = str(verdict.get("confidence", "low")).lower()
        try:
            confidence = Confidence(conf_str) if conf_str in {"high", "medium", "low"} else Confidence.LOW
        except ValueError:
            logger.debug(f"[LLM] {f.path} confidence 해석 실패 → low")
            confidence = Confidence.LOW
        reason = str(verdict.get("reason", ""))
        results.append(ClassificationResult(
            file=f, category=cat_str, confidence=confidence,
            method=ClassificationMethod.LLM_BATCH, reason=reason,
        ))
        logger.debug(f"[LLM] {f.path} → {cat_str} ({confidence.value})")
    return results


def _retry_with_more_context(
    provider: BaseLLMProvider,
    low_results: list[ClassificationResult],
    config: AppConfig,
    base_system_prompt: str,
    valid_category_names: set[str],
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> list[ClassificationResult]:
    """확장 프리뷰로 재분류. 여전히 low면 fallback_category + needs-review."""
    retry_files: list[FileMetadata] = [r.file for r in low_results]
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
        user_prompt = _render_classify_user(batch, None, config.prompts, retry_prompt_cfg)
        try:
            response = _call_llm_with_retry(
                provider, base_system_prompt, user_prompt, config.llm, progress, logger,
                batch_num=1000 + batch_idx,
            )
            batch_results = _parse_llm_response(
                response, batch, valid_category_names, config.fallback_category, logger,
            )
        except LLMAPIError:
            batch_results = [
                make_fallback_result(f, "재시도 API 실패", config.fallback_category)
                for f in batch
            ]

        for r in batch_results:
            r.method = ClassificationMethod.LLM_RETRY
            if r.confidence is Confidence.LOW:
                r.category = config.fallback_category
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
    fence_match = _JSON_FENCE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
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
        for v in parsed.values():
            if isinstance(v, list):
                return v
    return None


def make_fallback_result(
    file: FileMetadata, reason: str, fallback_category: str,
) -> ClassificationResult:
    """API 실패/파싱 실패 시 fallback_category + low + needs-review.

    구 이름 _make_fallback_result는 호환성을 위해 별칭으로 보존.
    """
    return ClassificationResult(
        file=file,
        category=fallback_category,
        confidence=Confidence.LOW,
        method=ClassificationMethod.LLM_BATCH,
        reason=reason,
        tags=["needs-review"],
    )


# 구 이름 호환 (외부 모듈이 import하지 못하도록 향후 제거 예정)
_make_fallback_result = make_fallback_result
