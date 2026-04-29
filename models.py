"""데이터 모델 정의 (plan.md §3).

카테고리는 더 이상 enum이 아니라 사용자 정의 가능한 spec이다.
시스템 고정 enum은 Confidence와 ClassificationMethod 두 개뿐이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Confidence(Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ClassificationMethod(Enum):
    RULE_EXTENSION = "rule:extension"
    RULE_FILENAME = "rule:filename"
    RULE_FILENAME_PATTERN = "rule:filename_pattern"
    RULE_PATH = "rule:path"
    RULE_PATH_VERIFIED = "rule:path+llm"
    LLM_RECLASSIFIED = "llm:reclassified"
    LLM_BATCH = "llm:batch"
    LLM_RETRY = "llm:retry"


@dataclass(frozen=True)
class CategorySpec:
    """사용자 정의 카테고리의 메타데이터 (룰은 별도 CategoryRules에 둔다).

    name은 식별자 — 다른 카테고리와 비교할 때 문자열로 직접 비교.
    color는 항상 채워진다 (사용자 미지정 시 자동 팔레트로 fallback).
    examples / counter_examples는 LLM 프롬프트의 카테고리 정의 블록에 포함된다.
    """
    name: str
    description: str
    color: str
    examples: tuple[str, ...] = ()
    counter_examples: tuple[str, ...] = ()


@dataclass(frozen=True)
class GitCommit:
    hash: str
    date: str
    author: str
    subject: str
    rename_from: Optional[str] = None


@dataclass
class FileMetadata:
    path: str
    filename: str
    extension: str
    size_bytes: int
    preview_lines: list[str]
    directory: str
    is_binary: bool
    git_commits: Optional[list[GitCommit]] = None
    repo_id: Optional[str] = None
    git_truncated: bool = False


@dataclass
class ClassificationResult:
    file: FileMetadata
    category: str                      # CategorySpec.name (사용자 정의)
    confidence: Confidence
    method: ClassificationMethod
    reason: str
    tags: list[str] = field(default_factory=list)


@dataclass
class LLMProviderConfig:
    provider: str
    model: str
    api_key: Optional[str]
    base_url: Optional[str]
    temperature: float = 0.0
    max_tokens: int = 4096
    batch_size: int = 30
    retry_batch_size: int = 10
    max_retries: int = 3
    retry_base_delay: float = 1.0
