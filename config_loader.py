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
class AppConfig:
    llm: LLMProviderConfig
    collector: CollectorConfig
    prompt: PromptConfig
    categories: dict[str, str]
    rules: RuleConfig
    output: OutputConfig
    logging: LoggingConfig
    skip_llm: bool = False
    skip_verify: bool = False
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

    overrides = cli_overrides or {}
    app_cfg = AppConfig(
        llm=llm_cfg,
        collector=collector_cfg,
        prompt=prompt_cfg,
        categories=categories,
        rules=rules_cfg,
        output=output_cfg,
        logging=logging_cfg,
        skip_llm=bool(overrides.get("skip_llm", False)),
        skip_verify=bool(overrides.get("skip_verify", False)),
        verbose=bool(overrides.get("verbose", False)),
        project_root=str(overrides.get("project_root", "")),
        config_path=str(path.resolve()),
    )

    if overrides.get("output") is not None:
        app_cfg.output.directory = str(overrides["output"])
    if overrides.get("include_ignored"):
        app_cfg.collector.skip_ignored_directories = False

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
