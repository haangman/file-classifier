"""YAML 설정 로더 + 검증 (plan.md §4).

신 형식: 카테고리는 사용자가 list로 정의하며 각 카테고리가 자기 룰·예시·색을 들고 있다.
LLM 프롬프트도 yaml의 prompts 섹션에서 사용자 정의 가능하다.
"""

from __future__ import annotations

import colorsys
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from models import CategorySpec, LLMProviderConfig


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
    exclude_extensions: list[str] = field(default_factory=list)


@dataclass
class CategoryRules:
    """카테고리별 분류 룰. 카테고리 우선순위 = AppConfig.categories 순서."""
    extensions: list[str] = field(default_factory=list)
    filenames: list[str] = field(default_factory=list)
    filename_patterns: list[re.Pattern] = field(default_factory=list)
    paths: list[PathRule] = field(default_factory=list)


@dataclass
class CategoryDefinition:
    """카테고리 메타(spec) + 그 카테고리의 분류 룰을 한 자리에."""
    spec: CategorySpec
    rules: CategoryRules


@dataclass
class RuleMeta:
    """카테고리에 속하지 않는 전역 분류 메타."""
    generated_code_patterns: list[str] = field(default_factory=list)


@dataclass
class PromptTemplates:
    """LLM 프롬프트 템플릿. 본문은 사용자 자유, 응답 포맷은 코드가 자동 부착."""
    classify_system: str
    classify_user: str
    verify_system: str
    verify_user: str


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
    categories: list[CategoryDefinition]    # 사용자 정의 (순서 = 매칭 우선순위)
    fallback_category: str                   # 알 수 없는 카테고리 / 분류 실패 시 대피처
    rule_meta: RuleMeta
    prompts: PromptTemplates
    output: OutputConfig
    logging: LoggingConfig
    git_analysis: GitAnalysisConfig = field(default_factory=GitAnalysisConfig)
    skip_llm: bool = False
    skip_verify: bool = False
    skip_git: bool = False
    verbose: bool = False
    project_root: str = ""
    config_path: str = ""

    def find_category(self, name: str) -> Optional[CategorySpec]:
        for c in self.categories:
            if c.spec.name == name:
                return c.spec
        return None

    def category_names(self) -> list[str]:
        return [c.spec.name for c in self.categories]

    def category_specs(self) -> list[CategorySpec]:
        return [c.spec for c in self.categories]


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

    legacy = _detect_legacy_format(raw)
    if legacy:
        raise ValueError(
            "옛 YAML 형식이 감지되었습니다. 카테고리·룰·프롬프트가 신 형식으로 이전되었습니다.\n"
            f"  감지: {legacy}\n"
            "  해결: `python main.py --init-config`로 기본 설정 파일을 생성한 뒤 "
            "categories 리스트와 prompts 섹션을 자기 도메인에 맞게 편집하세요."
        )

    _validate_yaml(raw)

    llm_cfg = _resolve_llm_config(raw, cli_overrides)
    categories = _parse_categories(raw["categories"])
    rule_meta = _parse_rule_meta(raw.get("rule_meta", {}))
    prompts = _parse_prompts(raw.get("prompts", {}) or raw.get("llm_prompts", {}))

    fallback = raw.get("fallback_category")
    if not fallback:
        raise ValueError("YAML 필수 키 누락: fallback_category")
    fallback = str(fallback)
    if fallback not in {c.spec.name for c in categories}:
        raise ValueError(
            f"fallback_category '{fallback}'은 categories에 없는 이름입니다. "
            f"유효 값: {[c.spec.name for c in categories]}"
        )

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

    git_cfg = _parse_git_analysis(raw.get("git_analysis"))

    overrides = cli_overrides or {}
    app_cfg = AppConfig(
        llm=llm_cfg,
        collector=collector_cfg,
        prompt=prompt_cfg,
        categories=categories,
        fallback_category=fallback,
        rule_meta=rule_meta,
        prompts=prompts,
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
# 내부 — 검증
# ─────────────────────────────────────────────────────────

def _detect_legacy_format(raw: dict) -> Optional[str]:
    """옛 형식이면 감지된 위치를 반환, 신 형식이면 None.

    옛 형식의 결정적 시그니처:
    - categories가 dict (신: list)
    - rules가 글로벌 dict로 extension/filename/path를 들고 있음 (신: 각 카테고리가 rules 보유)
    - rules.source_extensions (신 형식엔 없음)
    """
    if isinstance(raw.get("categories"), dict):
        return "categories가 dict 형태입니다 (신 형식: 리스트)."
    rules = raw.get("rules")
    if isinstance(rules, dict) and any(
        k in rules for k in ("extension", "filename", "path", "source_extensions")
    ):
        return ("rules가 글로벌 dict로 정의되어 있습니다 "
                "(신 형식: categories[].rules로 각 카테고리가 자기 룰을 보유).")
    return None


def _validate_yaml(raw: dict) -> None:
    required_top = ["categories", "fallback_category", "output", "logging"]
    missing = [k for k in required_top if k not in raw]
    if missing:
        raise ValueError(f"YAML 필수 키 누락: {missing}")

    if not isinstance(raw["categories"], list) or not raw["categories"]:
        raise ValueError("categories는 비어 있지 않은 list여야 합니다.")

    required_output = ["directory", "json_filename", "html_filename", "log_filename"]
    missing_output = [k for k in required_output if k not in raw["output"]]
    if missing_output:
        raise ValueError(f"YAML output 하위 필수 키 누락: {missing_output}")


# ─────────────────────────────────────────────────────────
# 내부 — LLM 설정
# ─────────────────────────────────────────────────────────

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


# ─────────────────────────────────────────────────────────
# 내부 — 카테고리 파싱
# ─────────────────────────────────────────────────────────

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _auto_color(idx: int, total: int) -> str:
    """N개 카테고리에 HSL 균등 분포로 가독성 좋은 중간 톤 색을 부여."""
    if total <= 0:
        total = 1
    hue = (idx / total)  # 0..1
    r, g, b = colorsys.hls_to_rgb(hue, 0.55, 0.55)
    return "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))


def _parse_categories(raw_list: Any) -> list[CategoryDefinition]:
    """categories yaml 섹션을 CategoryDefinition 리스트로 파싱.

    - 각 항목은 dict이며 name 필수.
    - color 미지정 시 자동 팔레트로 채움.
    - filename_patterns 정규식 컴파일 실패 시 ValueError.
    - 같은 이름 중복 시 ValueError.
    """
    if not isinstance(raw_list, list):
        raise ValueError("categories는 list여야 합니다.")
    if not raw_list:
        raise ValueError("categories는 최소 1개 이상의 항목이 필요합니다.")

    seen_names: set[str] = set()
    definitions: list[CategoryDefinition] = []
    total = len(raw_list)

    for idx, entry in enumerate(raw_list):
        if not isinstance(entry, dict):
            raise ValueError(f"categories[{idx}]는 dict여야 합니다: {entry!r}")
        name = entry.get("name")
        if not name or not isinstance(name, str):
            raise ValueError(f"categories[{idx}]에 name(문자열)이 필요합니다: {entry!r}")
        if name in seen_names:
            raise ValueError(f"categories에 중복된 name: {name!r}")
        seen_names.add(name)

        description = str(entry.get("description", ""))
        color = entry.get("color")
        if color:
            color = str(color).strip()
            if not _HEX_COLOR_RE.match(color):
                raise ValueError(
                    f"categories[{idx}].color는 #RRGGBB 형식이어야 합니다: {color!r}"
                )
        else:
            color = _auto_color(idx, total)

        examples = tuple(str(x) for x in (entry.get("examples", []) or []))
        counter_examples = tuple(str(x) for x in (entry.get("counter_examples", []) or []))

        spec = CategorySpec(
            name=name,
            description=description,
            color=color,
            examples=examples,
            counter_examples=counter_examples,
        )

        rules_raw = entry.get("rules", {}) or {}
        if not isinstance(rules_raw, dict):
            raise ValueError(f"categories[{idx}].rules는 dict여야 합니다: {rules_raw!r}")
        rules = _parse_category_rules(rules_raw, ctx=f"categories[{idx}]({name})")

        definitions.append(CategoryDefinition(spec=spec, rules=rules))

    return definitions


def _parse_category_rules(raw: dict, ctx: str) -> CategoryRules:
    extensions = [str(e).lower() for e in (raw.get("extensions", []) or [])]
    filenames = [str(f) for f in (raw.get("filenames", []) or [])]

    filename_patterns: list[re.Pattern] = []
    for i, p in enumerate(raw.get("filename_patterns", []) or []):
        try:
            filename_patterns.append(re.compile(str(p)))
        except re.error as e:
            raise ValueError(f"{ctx}.filename_patterns[{i}] 정규식 오류 ({p!r}): {e}") from e

    paths_raw = raw.get("paths", []) or []
    if not isinstance(paths_raw, list):
        raise ValueError(f"{ctx}.paths는 list여야 합니다: {paths_raw!r}")
    paths: list[PathRule] = []
    for i, p in enumerate(paths_raw):
        if not isinstance(p, dict):
            raise ValueError(f"{ctx}.paths[{i}]는 dict여야 합니다: {p!r}")
        pattern = p.get("pattern")
        if not pattern:
            raise ValueError(f"{ctx}.paths[{i}]에 pattern이 필요합니다: {p!r}")
        exclude = p.get("exclude_extensions", []) or []
        paths.append(PathRule(
            pattern=str(pattern),
            exclude_extensions=[str(e).lower() for e in exclude],
        ))

    return CategoryRules(
        extensions=extensions,
        filenames=filenames,
        filename_patterns=filename_patterns,
        paths=paths,
    )


def _parse_rule_meta(raw: Any) -> RuleMeta:
    if raw is None:
        return RuleMeta()
    if not isinstance(raw, dict):
        raise ValueError(f"rule_meta는 dict여야 합니다: {raw!r}")
    patterns = [str(p) for p in (raw.get("generated_code_patterns", []) or [])]
    return RuleMeta(generated_code_patterns=patterns)


def _parse_prompts(raw: Any) -> PromptTemplates:
    """prompts 섹션을 파싱. 누락된 키는 기본 템플릿으로 채운다."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"prompts 섹션은 dict여야 합니다: {raw!r}")

    classify_raw = raw.get("classify", {}) or {}
    verify_raw = raw.get("verify", {}) or {}
    if not isinstance(classify_raw, dict) or not isinstance(verify_raw, dict):
        raise ValueError("prompts.classify와 prompts.verify는 dict여야 합니다.")

    return PromptTemplates(
        classify_system=str(classify_raw.get("system_prompt", "")),
        classify_user=str(classify_raw.get("user_prompt_template", "")),
        verify_system=str(verify_raw.get("system_prompt", "")),
        verify_user=str(verify_raw.get("user_prompt_template", "")),
    )


# ─────────────────────────────────────────────────────────
# 내부 — git_analysis
# ─────────────────────────────────────────────────────────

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
