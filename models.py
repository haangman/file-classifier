"""데이터 모델 정의 (plan.md §3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Category(Enum):
    SOURCE = "Source"
    VENDOR = "Vendor"
    BUILD = "Build"
    CONFIG = "Config"
    INFRA = "Infra"
    TEST = "Test"
    ASSET = "Asset"
    DOC = "Doc"
    OTHERS = "Others"

    @classmethod
    def from_string(cls, value: str) -> "Category":
        for member in cls:
            if member.value == value:
                return member
        valid = ", ".join(m.value for m in cls)
        raise ValueError(f"알 수 없는 카테고리: '{value}'. 유효 값: {valid}")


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
    category: Category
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
