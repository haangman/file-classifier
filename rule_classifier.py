"""룰 기반 1차 분류기 (plan.md §9).

3-way 반환: (high_confidence, medium_confidence, unclassified)
- 파일명/확장자/파일명 패턴 매칭 → high
- 경로 매칭 → medium (exclude_extensions 적용)
- 미매칭 → unclassified

신 형식: 카테고리 리스트를 평탄화하여 매칭. 매처 종류별 우선순위
(filename → filename_pattern → extension → path)는 유지하고, 같은 매처
안에서는 카테고리 순서가 우선.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from config_loader import CategoryDefinition, PathRule, RuleMeta
from models import (
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
)
from progress import ProgressDisplay


def classify_by_rules(
    files: list[FileMetadata],
    categories: list[CategoryDefinition],
    rule_meta: RuleMeta,
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> tuple[list[ClassificationResult], list[ClassificationResult], list[FileMetadata]]:
    """룰 기반 분류. (high, medium, unclassified) 반환."""
    flat = _flatten_rules(categories)

    high: list[ClassificationResult] = []
    medium: list[ClassificationResult] = []
    unclassified: list[FileMetadata] = []

    for f in files:
        # a. 파일명 정확 일치 → HIGH
        match = _classify_by_filename(f, flat["filenames"])
        if match is not None:
            cat_name, reason = match
            result = ClassificationResult(
                file=f, category=cat_name, confidence=Confidence.HIGH,
                method=ClassificationMethod.RULE_FILENAME, reason=reason,
            )
            _check_generated_tag(result, rule_meta.generated_code_patterns, logger)
            high.append(result)
            logger.debug(f"[MATCH] {f.path} → {cat_name} (rule:filename, 정확 일치)")
            continue

        # b. 파일명 패턴 → HIGH
        match = _classify_by_filename_pattern(f, flat["filename_patterns"])
        if match is not None:
            cat_name, reason = match
            result = ClassificationResult(
                file=f, category=cat_name, confidence=Confidence.HIGH,
                method=ClassificationMethod.RULE_FILENAME_PATTERN, reason=reason,
            )
            _check_generated_tag(result, rule_meta.generated_code_patterns, logger)
            high.append(result)
            logger.debug(f"[MATCH] {f.path} → {cat_name} (rule:filename_pattern, {reason})")
            continue

        # c. 확장자 → HIGH
        match = _classify_by_extension(f, flat["extensions"])
        if match is not None:
            cat_name, reason = match
            result = ClassificationResult(
                file=f, category=cat_name, confidence=Confidence.HIGH,
                method=ClassificationMethod.RULE_EXTENSION, reason=reason,
            )
            _check_generated_tag(result, rule_meta.generated_code_patterns, logger)
            high.append(result)
            logger.debug(f"[MATCH] {f.path} → {cat_name} (rule:extension, {f.extension})")
            continue

        # d. 경로 → MEDIUM (exclude_extensions 적용)
        match = _classify_by_path(
            f, flat["paths_indexed"], flat["paths_fallback"], logger,
        )
        if match is not None:
            cat_name, reason = match
            result = ClassificationResult(
                file=f, category=cat_name, confidence=Confidence.MEDIUM,
                method=ClassificationMethod.RULE_PATH, reason=reason,
            )
            _check_generated_tag(result, rule_meta.generated_code_patterns, logger)
            medium.append(result)
            logger.debug(
                f"[MATCH] {f.path} → {cat_name} (rule:path, {reason}) [medium]"
            )
            continue

        # e. 미매칭
        unclassified.append(f)
        logger.debug(f"[MISS] {f.path} → 매칭 룰 없음")

    total = len(files)
    logger.info(
        f"룰 분류 완료: high={len(high)}, medium={len(medium)}, "
        f"미매칭={len(unclassified)} / 전체={total}"
    )
    progress.complete_rules(len(high), len(medium), len(unclassified), total)
    return high, medium, unclassified


# ─────────────────────────────────────────────────────────
# 내부 — 카테고리 리스트를 평탄한 룰 lookup으로 변환
# ─────────────────────────────────────────────────────────

def _flatten_rules(categories: list[CategoryDefinition]) -> dict:
    """카테고리별 룰을 매처별 평탄 구조로 변환.

    같은 키(예: 같은 filename)가 여러 카테고리에 등장하면 **첫 카테고리 우선**.
    filename_patterns/paths는 list 순서대로 평가되며 카테고리 순서를 보존.

    Path 룰은 첫 디렉토리 토큰 기반 인덱스(`paths_indexed`)와 fallback 리스트
    (`paths_fallback`)로 분리한다. 매칭 시 파일 경로 토큰 lookup으로 후보를 좁혀
    선형 순회 비용을 줄인다 (전체 순서는 등록 순으로 복원).

    반환:
      filenames: dict[filename, category_name]
      extensions: dict[extension, category_name]
      filename_patterns: list[(re.Pattern, category_name)]
      paths_indexed: dict[token, list[(idx, PathRule, category_name)]]
      paths_fallback: list[(idx, PathRule, category_name)]
    """
    filenames: dict[str, str] = {}
    extensions: dict[str, str] = {}
    filename_patterns: list[tuple[re.Pattern, str]] = []
    paths_indexed: dict[str, list[tuple[int, PathRule, str]]] = {}
    paths_fallback: list[tuple[int, PathRule, str]] = []
    rule_idx = 0

    for c in categories:
        for fname in c.rules.filenames:
            filenames.setdefault(fname, c.spec.name)
        for ext in c.rules.extensions:
            extensions.setdefault(ext, c.spec.name)
        for regex in c.rules.filename_patterns:
            filename_patterns.append((regex, c.spec.name))
        for p in c.rules.paths:
            entry = (rule_idx, p, c.spec.name)
            first_token = p.pattern.split("/", 1)[0] if "/" in p.pattern else ""
            if first_token:
                paths_indexed.setdefault(first_token, []).append(entry)
            else:
                # 슬래시 없는 패턴(`test_` 등) — 모든 파일에서 검사
                paths_fallback.append(entry)
            rule_idx += 1

    return {
        "filenames": filenames,
        "extensions": extensions,
        "filename_patterns": filename_patterns,
        "paths_indexed": paths_indexed,
        "paths_fallback": paths_fallback,
    }


# ─────────────────────────────────────────────────────────
# 내부 매처
# ─────────────────────────────────────────────────────────

def _classify_by_filename(
    file: FileMetadata, rules: dict[str, str]
) -> Optional[tuple[str, str]]:
    cat = rules.get(file.filename)
    if cat is None:
        return None
    return cat, f"파일명 '{file.filename}' 정확 일치"


def _classify_by_filename_pattern(
    file: FileMetadata, rules: list[tuple[re.Pattern, str]]
) -> Optional[tuple[str, str]]:
    for regex, cat in rules:
        if regex.match(file.filename):
            return cat, f"패턴 '{regex.pattern}'"
    return None


def _classify_by_extension(
    file: FileMetadata, rules: dict[str, str]
) -> Optional[tuple[str, str]]:
    cat = rules.get(file.extension)
    if cat is None:
        return None
    return cat, f"확장자 '{file.extension}'"


def _classify_by_path(
    file: FileMetadata,
    paths_indexed: dict[str, list[tuple[int, PathRule, str]]],
    paths_fallback: list[tuple[int, PathRule, str]],
    logger: logging.Logger,
) -> Optional[tuple[str, str]]:
    """경로 룰을 등록 순서대로 적용. exclude_extensions에 해당하면 해당 룰 건너뜀.

    매칭은 **디렉토리 경계**에서만 일어난다. path 앞에 `/`를 붙인 뒤 패턴 앞에도
    `/`를 붙여 부분 문자열 매칭을 하므로, 경계 없이 단어가 이어지는 경우(예:
    `vendor/`가 `mavendor/x.js`에 매칭)는 더 이상 매칭되지 않는다.

    인덱스 lookup으로 후보 룰을 좁힌 뒤 등록 순으로 정렬해 평가한다.
    """
    search_path = file.path.replace("\\", "/")
    bounded = "/" + search_path

    # 파일 경로의 모든 디렉토리/파일 토큰을 인덱스 키로 사용
    candidates: list[tuple[int, PathRule, str]] = []
    if paths_indexed:
        seen_tokens: set[str] = set()
        for token in search_path.split("/"):
            if token and token not in seen_tokens:
                seen_tokens.add(token)
                bucket = paths_indexed.get(token)
                if bucket:
                    candidates.extend(bucket)
    if paths_fallback:
        candidates.extend(paths_fallback)

    if not candidates:
        return None

    candidates.sort(key=lambda e: e[0])

    for _, rule, cat in candidates:
        needle = "/" + rule.pattern
        if needle in bounded:
            if rule.exclude_extensions and file.extension in rule.exclude_extensions:
                logger.debug(
                    f"[SKIP] {file.path} → {cat} 경로 매칭이지만 "
                    f"확장자 {file.extension} 제외"
                )
                continue
            return cat, f"경로 패턴 '{rule.pattern}'"
    return None


def _check_generated_tag(
    result: ClassificationResult,
    patterns: list[str],
    logger: logging.Logger,
) -> None:
    """상단 10줄에서 generated 패턴 감지 시 tags에 'generated' 추가."""
    if not patterns or not result.file.preview_lines:
        return
    for line in result.file.preview_lines[:10]:
        for pattern in patterns:
            if pattern in line:
                if "generated" not in result.tags:
                    result.tags.append("generated")
                logger.debug(f"[TAG] {result.file.path} → generated ({pattern})")
                return
