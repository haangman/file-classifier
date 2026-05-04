"""JSON 레포트 빌더 — 결과 → JSON 페이로드 (스키마 안정 — 다른 모듈/테스트가 의존)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Optional

from config_loader import AppConfig
from models import (
    ClassificationMethod,
    ClassificationResult,
    Confidence,
)


def _build_json(
    results: list[ClassificationResult],
    project_root: str,
    config: AppConfig,
    verification_stats: Optional[dict],
    git_meta: Optional[dict] = None,
) -> dict:
    total = len(results)

    # 카테고리 순서/색은 사용자 정의(config.categories) 기준
    category_order = config.category_names()
    category_colors = {c.spec.name: c.spec.color for c in config.categories}
    # 결과에 LLM이 알 수 없는 이름을 반환했으면 끝에 추가 (자동 회색)
    for r in results:
        if r.category not in category_order:
            category_order.append(r.category)
            category_colors.setdefault(r.category, "#888888")

    cat_counts = Counter(r.category for r in results)
    summary: dict[str, dict] = {}
    for name in category_order:
        count = cat_counts.get(name, 0)
        pct = 0.0 if total == 0 else round(count / total * 100, 1)
        summary[name] = {"count": count, "percentage": pct}

    method_counts = Counter(r.method for r in results)
    methods = {m.value: method_counts.get(m, 0) for m in ClassificationMethod}

    conf_counts = Counter(r.confidence for r in results)
    confidence = {c.value: conf_counts.get(c, 0) for c in Confidence}

    # commit pool: hash → 메타. 같은 커밋이 여러 파일에 등장하면 풀에서 한 번만 저장.
    commit_pool: dict[str, dict] = {}
    git_active = git_meta is not None

    files_out = []
    for r in results:
        entry = {
            "path": r.file.path,
            "category": r.category,        # 신 형식: 문자열
            "confidence": r.confidence.value,
            "method": r.method.value,
            "reason": r.reason,
            "tags": list(r.tags),
        }
        if git_active:
            commits_field, rename_history = _serialize_git_for_file(r.file, commit_pool)
            entry["repo_id"] = r.file.repo_id
            entry["commits"] = commits_field
            if rename_history:
                entry["rename_history"] = rename_history
            entry["truncated"] = bool(r.file.git_truncated)
        files_out.append(entry)

    output: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project_root": project_root,
        "config_file": config.config_path,
        "total_files": total,
        "llm_provider": {
            "provider": config.llm.provider,
            "model": config.llm.model,
        },
        "summary": summary,
        "category_order": category_order,
        "category_colors": category_colors,
        "classification_methods": methods,
        "verification_stats": verification_stats,
        "confidence_distribution": confidence,
        "files": files_out,
    }

    if git_active:
        output["git_analysis"] = git_meta
        output["commit_pool"] = commit_pool

    return output


def _serialize_git_for_file(file_meta, commit_pool: dict[str, dict]) -> tuple:
    """파일의 git_commits를 (hash 배열, rename_history) 페어로 변환.

    중복 커밋은 commit_pool에 한 번만 저장. 같은 hash가 다른 파일에 등장해도
    페이로드는 hash 4글자 배열로만 추가된다.
    """
    if file_meta.git_commits is None:
        return None, None
    if not file_meta.git_commits:
        return [], None

    hashes: list[str] = []
    rename_history: list[dict] = []
    for c in file_meta.git_commits:
        h = c.hash
        if h not in commit_pool:
            commit_pool[h] = {
                "date": c.date,
                "author": c.author,
                "subject": c.subject,
            }
        hashes.append(h)
        if c.rename_from:
            rename_history.append({"hash": h, "from": c.rename_from})
    return hashes, (rename_history or None)
