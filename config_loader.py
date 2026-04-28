"""YAML 설정 로더 + 검증 (plan.md §4)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from models import Category, LLMProviderConfig


# ─────────────────────────────────────────────────────────
# 설정 dataclass
# ─────────────────────────────────────────────────────────

@dataclass
class CollectorConfig:
    preview_lines: int
    binary_check_bytes: int
    max_file_size_for_preview: int
    ignore_directories: set[str]
    skip_ignored_directories: bool


@dataclass
class PromptConfig:
    preview_lines: int
    retry_preview_lines: int
    context_examples_per_category: int


@dataclass
class OutputConfig:
    directory: str
    json_filename: str
    html_filename: str
    log_filename: str


@dataclass
class LoggingConfig:
    console_level: str
    file_level: str
    max_file_size: int
    backup_count: int


@dataclass
class PathRule:
    """경로 기반 룰. exclude_extensions가 있으면 해당 확장자는 매칭에서 제외한다."""
    pattern: str
    category: Category
    exclude_extensions: list[str] = field(default_factory=list)


@dataclass
class RuleConfig:
    extension: dict[str, Category]
    filename: dict[str, Category]
    filename_pattern: list[tuple[re.Pattern, Category]]
    path: list[PathRule]
    source_extensions: set[str]
    generated_code_patterns: list[str]


@dataclass
class RepoMapping:
    """폴더 → git repo 매핑. path와 repo_root 모두 프로젝트 루트 기준 POSIX 상대경로."""
    path: str
    repo_root: str
    branch: Optional[str] = None


@dataclass
class GitAnalysisConfig:
    enabled: bool = False
    repos: list[RepoMapping] = field(default_factory=list)
    collection_window_days: int = 365
    default_window_days: int = 30
    default_commit_threshold: int = 5
    max_commits_per_file: int = 500
    no_merges: bool = True
    first_parent: bool = False
    per_repo_timeout_seconds: int = 60
    parallel_workers: int = 4

    @property
    def is_active(self) -> bool:
        return self.enabled and len(self.repos) > 0


@dataclass
class AppConfig:
    llm: LLMProviderConfig
    collector: CollectorConfig
    prompt: PromptConfig
    categories: dict[str, str]
    rules: RuleConfig
    output: OutputConfig
    logging: LoggingConfig
    git_analysis: GitAnalysisConfig = field(default_factory=GitAnalysisConfig)
    skip_llm: bool = False
    skip_verify: bool = False
    skip_git: bool = False
    verbose: bool = False
    project_root: str = ""
    config_path: str = ""


# ─────────────────────────────────────────────────────────
# 공개 API
# ─────────────────────────────────────────────────────────

def load_config(yaml_path: str, cli_overrides: Optional[dict] = None) -> AppConfig:
    """YAML 파일을 로드하고 CLI 오버라이드를 적용하여 AppConfig를 생성한다."""
    path = Path(yaml_path)
    if not path.exists():
        raise FileNotFoundError(f"설정 파일을 찾을 수 없음: {yaml_path}")

    try:
        with path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"YAML 파싱 실패 ({yaml_path}): {e}") from e

    if not isinstance(raw, dict):
        raise ValueError(f"YAML 루트는 매핑이어야 함: {yaml_path}")

    _validate_yaml(raw)

    llm_cfg = _resolve_llm_config(raw, cli_overrides)
    rules_cfg = _parse_rules(raw["rules"])

    collector_raw = raw.get("collector", {})
    collector_cfg = CollectorConfig(
        preview_lines=int(collector_raw.get("preview_lines", 30)),
        binary_check_bytes=int(collector_raw.get("binary_check_bytes", 8192)),
        max_file_size_for_preview=int(collector_raw.get("max_file_size_for_preview", 1_000_000)),
        ignore_directories=set(collector_raw.get("ignore_directories", [])),
        skip_ignored_directories=bool(collector_raw.get("skip_ignored_directories", True)),
    )

    prompt_raw = raw.get("prompt", {})
    prompt_cfg = PromptConfig(
        preview_lines=int(prompt_raw.get("preview_lines", 30)),
        retry_preview_lines=int(prompt_raw.get("retry_preview_lines", 80)),
        context_examples_per_category=int(prompt_raw.get("context_examples_per_category", 5)),
    )

    output_raw = raw["output"]
    output_cfg = OutputConfig(
        directory=str(output_raw["directory"]),
        json_filename=str(output_raw["json_filename"]),
        html_filename=str(output_raw["html_filename"]),
        log_filename=str(output_raw["log_filename"]),
    )

    logging_raw = raw["logging"]
    logging_cfg = LoggingConfig(
        console_level=str(logging_raw.get("console_level", "INFO")),
        file_level=str(logging_raw.get("file_level", "DEBUG")),
        max_file_size=int(logging_raw.get("max_file_size", 10_485_760)),
        backup_count=int(logging_raw.get("backup_count", 3)),
    )

    categories = {str(k): str(v) for k, v in raw["categories"].items()}
    for name in categories:
        # 카테고리 이름 검증 (오타 방지)
        Category.from_string(name)

    git_cfg = _parse_git_analysis(raw.get("git_analysis"))

    overrides = cli_overrides or {}
    app_cfg = AppConfig(
        llm=llm_cfg,
        collector=collector_cfg,
        prompt=prompt_cfg,
        categories=categories,
        rules=rules_cfg,
        output=output_cfg,
        logging=logging_cfg,
        git_analysis=git_cfg,
        skip_llm=bool(overrides.get("skip_llm", False)),
        skip_verify=bool(overrides.get("skip_verify", False)),
        skip_git=bool(overrides.get("skip_git", False)),
        verbose=bool(overrides.get("verbose", False)),
        project_root=str(overrides.get("project_root", "")),
        config_path=str(path.resolve()),
    )

    if overrides.get("output") is not None:
        app_cfg.output.directory = str(overrides["output"])
    if overrides.get("include_ignored"):
        app_cfg.collector.skip_ignored_directories = False
    if overrides.get("git_window_days") is not None:
        app_cfg.git_analysis.default_window_days = int(overrides["git_window_days"])
        if app_cfg.git_analysis.default_window_days > app_cfg.git_analysis.collection_window_days:
            raise ValueError(
                f"--git-window-days({app_cfg.git_analysis.default_window_days}) > "
                f"collection_window_days({app_cfg.git_analysis.collection_window_days})"
            )
    if overrides.get("git_commit_threshold") is not None:
        app_cfg.git_analysis.default_commit_threshold = int(overrides["git_commit_threshold"])

    return app_cfg


def get_default_config_path() -> str:
    """CWD/file-classifier.yaml → CWD/file-classifier.yml → 프로그램 디렉토리/config_default.yaml 순."""
    cwd = Path.cwd()
    for candidate in (cwd / "file-classifier.yaml", cwd / "file-classifier.yml"):
        if candidate.exists():
            return str(candidate)
    program_dir = Path(__file__).resolve().parent
    return str(program_dir / "config_default.yaml")


# ─────────────────────────────────────────────────────────
# 내부
# ─────────────────────────────────────────────────────────

def _validate_yaml(raw: dict) -> None:
    required_top = ["categories", "rules", "output", "logging"]
    missing = [k for k in required_top if k not in raw]
    if missing:
        raise ValueError(f"YAML 필수 키 누락: {missing}")

    required_rules = ["extension", "filename", "path"]
    missing_rules = [k for k in required_rules if k not in raw["rules"]]
    if missing_rules:
        raise ValueError(f"YAML rules 하위 필수 키 누락: {missing_rules}")

    required_output = ["directory", "json_filename", "html_filename", "log_filename"]
    missing_output = [k for k in required_output if k not in raw["output"]]
    if missing_output:
        raise ValueError(f"YAML output 하위 필수 키 누락: {missing_output}")


def _resolve_llm_config(raw: dict, cli_overrides: Optional[dict]) -> LLMProviderConfig:
    llm_raw = raw.get("llm", {})
    overrides = cli_overrides or {}

    provider = overrides.get("provider") or llm_raw.get("provider") or "anthropic"
    provider_defaults_all = llm_raw.get("provider_defaults", {})
    provider_defaults = provider_defaults_all.get(provider, {}) or {}

    model = (
        overrides.get("model")
        or llm_raw.get("model")
        or provider_defaults.get("model")
    )
    if not model:
        raise ValueError(f"프로바이더 '{provider}'의 모델이 설정되지 않음")

    # api_key 우선순위: CLI > YAML > 환경변수
    api_key = overrides.get("api_key") or llm_raw.get("api_key")
    if api_key is None:
        env_name = provider_defaults.get("api_key_env")
        if env_name:
            api_key = os.environ.get(env_name)

    base_url = (
        overrides.get("base_url")
        or llm_raw.get("base_url")
        or provider_defaults.get("base_url")
    )

    temperature = float(llm_raw.get("temperature", 0.0))
    max_tokens = int(llm_raw.get("max_tokens", 4096))

    batch_size = (
        overrides.get("batch_size")
        or llm_raw.get("batch_size")
        or provider_defaults.get("batch_size", 30)
    )
    retry_batch_size = (
        llm_raw.get("retry_batch_size")
        or provider_defaults.get("retry_batch_size", 10)
    )
    max_retries = int(llm_raw.get("max_retries", 3))
    retry_base_delay = float(llm_raw.get("retry_base_delay", 1.0))

    return LLMProviderConfig(
        provider=provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        max_tokens=max_tokens,
        batch_size=int(batch_size),
        retry_batch_size=int(retry_batch_size),
        max_retries=max_retries,
        retry_base_delay=retry_base_delay,
    )


def _normalize_repo_path(p: str) -> str:
    """프로젝트 루트 기준 POSIX 상대경로로 정규화. 절대경로 허용 안 함(설정 파일은 상대경로 컨벤션)."""
    s = str(p).strip()
    if not s:
        return "."
    s = s.replace("\\", "/")
    if s.startswith("./"):
        s = s[2:]
    if s.endswith("/") and len(s) > 1:
        s = s.rstrip("/")
    return s or "."


def _parse_git_analysis(raw: Any) -> GitAnalysisConfig:
    """git_analysis 섹션 파싱. 섹션 자체가 없거나 None이면 기본값(disabled)."""
    if raw is None:
        return GitAnalysisConfig()
    if not isinstance(raw, dict):
        raise ValueError(f"git_analysis 섹션은 매핑이어야 함: {raw!r}")

    enabled = bool(raw.get("enabled", False))
    raw_repos = raw.get("repos", []) or []
    if not isinstance(raw_repos, list):
        raise ValueError(f"git_analysis.repos는 리스트여야 함: {raw_repos!r}")

    repos: list[RepoMapping] = []
    seen_paths: set[str] = set()
    for entry in raw_repos:
        if not isinstance(entry, dict):
            raise ValueError(f"git_analysis.repos 항목은 dict여야 함: {entry!r}")
        path = entry.get("path")
        if path is None:
            raise ValueError(f"git_analysis.repos 항목에 path 필요: {entry!r}")
        repo_root = entry.get("repo_root", path)
        norm_path = _normalize_repo_path(path)
        if norm_path in seen_paths:
            raise ValueError(f"git_analysis.repos에 중복된 path: {norm_path}")
        seen_paths.add(norm_path)
        branch = entry.get("branch")
        repos.append(RepoMapping(
            path=norm_path,
            repo_root=_normalize_repo_path(repo_root),
            branch=str(branch) if branch else None,
        ))

    collection_window = int(raw.get("collection_window_days", 365))
    default_window = int(raw.get("default_window_days", 30))
    if default_window < 1:
        raise ValueError("git_analysis.default_window_days는 1 이상이어야 함")
    if collection_window < 1:
        raise ValueError("git_analysis.collection_window_days는 1 이상이어야 함")
    if default_window > collection_window:
        raise ValueError(
            f"git_analysis.default_window_days({default_window})는 "
            f"collection_window_days({collection_window}) 이하여야 함"
        )

    threshold = int(raw.get("default_commit_threshold", 5))
    if threshold < 1:
        raise ValueError("git_analysis.default_commit_threshold는 1 이상이어야 함")

    max_commits = int(raw.get("max_commits_per_file", 500))
    if max_commits < 1:
        raise ValueError("git_analysis.max_commits_per_file는 1 이상이어야 함")

    return GitAnalysisConfig(
        enabled=enabled,
        repos=repos,
        collection_window_days=collection_window,
        default_window_days=default_window,
        default_commit_threshold=threshold,
        max_commits_per_file=max_commits,
        no_merges=bool(raw.get("no_merges", True)),
        first_parent=bool(raw.get("first_parent", False)),
        per_repo_timeout_seconds=int(raw.get("per_repo_timeout_seconds", 60)),
        parallel_workers=max(1, int(raw.get("parallel_workers", 4))),
    )


def _parse_rules(raw_rules: dict) -> RuleConfig:
    extension = {
        str(k).lower(): Category.from_string(str(v))
        for k, v in (raw_rules.get("extension", {}) or {}).items()
    }

    filename = {
        str(k): Category.from_string(str(v))
        for k, v in (raw_rules.get("filename", {}) or {}).items()
    }

    filename_pattern: list[tuple[re.Pattern, Category]] = []
    for entry in raw_rules.get("filename_pattern", []) or []:
        if not isinstance(entry, dict):
            raise ValueError(f"filename_pattern 항목은 dict여야 함: {entry!r}")
        pattern = entry.get("pattern")
        category = entry.get("category")
        if not pattern or not category:
            raise ValueError(f"filename_pattern 항목에 pattern/category 필요: {entry!r}")
        try:
            compiled = re.compile(str(pattern))
        except re.error as e:
            raise ValueError(f"filename_pattern 정규식 오류 ({pattern!r}): {e}") from e
        filename_pattern.append((compiled, Category.from_string(str(category))))

    path_rules: list[PathRule] = []
    for entry in raw_rules.get("path", []) or []:
        if not isinstance(entry, dict):
            raise ValueError(f"path 룰 항목은 dict여야 함: {entry!r}")
        pattern = entry.get("pattern")
        category = entry.get("category")
        if not pattern or not category:
            raise ValueError(f"path 룰 항목에 pattern/category 필요: {entry!r}")
        exclude = entry.get("exclude_extensions", []) or []
        path_rules.append(PathRule(
            pattern=str(pattern),
            category=Category.from_string(str(category)),
            exclude_extensions=[str(e).lower() for e in exclude],
        ))

    source_extensions = {
        str(e).lower() for e in (raw_rules.get("source_extensions", []) or [])
    }

    generated_code_patterns = [
        str(p) for p in (raw_rules.get("generated_code_patterns", []) or [])
    ]

    return RuleConfig(
        extension=extension,
        filename=filename,
        filename_pattern=filename_pattern,
        path=path_rules,
        source_extensions=source_extensions,
        generated_code_patterns=generated_code_patterns,
    )
