# 소프트웨어 프로젝트 파일 자동 분류 프로그램 개발 플랜

## 1. 프로젝트 개요

### 목적
임의의 디렉토리를 받아 **사용자가 정의한 카테고리**로 모든 파일을 자동 분류하고 HTML/JSON 레포트를 생성하는 범용 CLI. 카테고리 이름·설명·색·룰·LLM 프롬프트가 모두 YAML 한 파일로 튜닝 가능하다. `config_default.yaml`은 소프트웨어 프로젝트용 9개 기본 카테고리(Source/Vendor/Build/Config/Infra/Test/Asset/Doc/Others)를 신 형식으로 제공한다.

### 기술 스택
- **언어**: Python 3.10+
- **LLM API**: 복수 프로바이더 지원 (Anthropic, OpenAI, Google Gemini, 로컬 Ollama)
- **설정 관리**: YAML
- **패키지 매니저**: pip
- **출력 포맷**: HTML 레포트 + JSON 원본 데이터 + 디버그 로그

### 분류 파이프라인

```
파일 수집 (collector)
    ↓
룰 기반 1차 분류 (rule_classifier)
    ├─ confidence: high (파일명·확장자 매칭) → 분류 확정
    ├─ confidence: medium (경로 매칭) → LLM 검증 대상
    └─ 미매칭 → LLM 분류 대상
    ↓
LLM 검증 (llm_classifier) ─ medium confidence 파일만
    ├─ LLM이 동의 → high로 승격, 분류 확정
    └─ LLM이 다른 카테고리 제시 → LLM 결과로 교체
    ↓
LLM 분류 (llm_classifier) ─ 미매칭 파일
    ├─ confidence: high/medium → 분류 확정
    └─ confidence: low → 재시도
    ↓
재시도 (확장 프리뷰)
    ├─ 재분류 성공 → 확정
    └─ 여전히 low → Others + needs-review 태그
    ↓
레포트 생성 (reporter)
```

### 디렉토리 구조
```
file-classifier/
├── main.py                        # CLI 엔트리포인트
├── config_loader.py               # YAML 설정 로더 + 검증
├── config_default.yaml            # 기본 설정 파일 (배포용 템플릿)
├── collector.py                   # 파일 메타데이터 수집기
├── rule_classifier.py             # 룰 기반 1차 분류기
├── llm_classifier.py              # LLM 기반 2차 분류기 (검증 + 분류)
├── llm_providers/                 # LLM 프로바이더 추상화 레이어
│   ├── __init__.py                # 프로바이더 레지스트리 및 팩토리
│   ├── base.py                    # 추상 베이스 클래스
│   ├── anthropic_provider.py      # Anthropic Claude
│   ├── openai_provider.py         # OpenAI GPT / Azure OpenAI
│   ├── gemini_provider.py         # Google Gemini
│   └── ollama_provider.py         # 로컬 Ollama
├── progress.py                    # 실시간 진행 상황 표시기
├── logger.py                      # 로깅 설정 (콘솔 + 파일)
├── reporter.py                    # HTML/JSON 레포트 생성기
├── models.py                      # 데이터 모델 (dataclass)
├── requirements.txt               # 의존성
└── README.md                      # 사용법
```

---

## 2. YAML 설정 파일 (config_default.yaml)

```yaml
# =============================================================================
# 파일 분류기 설정 파일
# =============================================================================

# -----------------------------------------------------------------------------
# LLM 프로바이더 설정
# -----------------------------------------------------------------------------
llm:
  provider: "anthropic"              # anthropic | openai | gemini | ollama
  model: null                        # null이면 프로바이더별 기본 모델 사용
  api_key: null                      # null이면 환경변수에서 읽음
  base_url: null                     # 커스텀 엔드포인트 (Azure OpenAI, 원격 Ollama 등)
  temperature: 0.0                   # 분류 일관성을 위해 0 권장
  max_tokens: 4096
  batch_size: null                   # null이면 프로바이더별 기본값
  retry_batch_size: null
  max_retries: 3                     # API 호출 실패 시 재시도 횟수
  retry_base_delay: 1.0              # 재시도 기본 대기 시간 (초, 지수 백오프)

  # 프로바이더별 기본값
  provider_defaults:
    anthropic:
      model: "claude-sonnet-4-20250514"
      api_key_env: "ANTHROPIC_API_KEY"
      batch_size: 30
      retry_batch_size: 10
    openai:
      model: "gpt-4o"
      api_key_env: "OPENAI_API_KEY"
      batch_size: 30
      retry_batch_size: 10
    gemini:
      model: "gemini-2.5-flash"
      api_key_env: "GEMINI_API_KEY"
      batch_size: 30
      retry_batch_size: 10
    ollama:
      model: "llama3.1:8b"
      api_key_env: null
      base_url: "http://localhost:11434"
      batch_size: 10
      retry_batch_size: 5

# -----------------------------------------------------------------------------
# 파일 수집 설정
# -----------------------------------------------------------------------------
collector:
  preview_lines: 30
  binary_check_bytes: 8192
  max_file_size_for_preview: 1000000 # 1MB

  ignore_directories:
    - ".git"
    - "__pycache__"
    - ".cache"
    - ".tmp"
    - "node_modules"
    - ".idea"
    - ".vscode"
    - "dist"
    - "build"
    - "out"
    - "target"
    - "bin"
    - "obj"
    - ".next"
    - ".nuxt"
    - ".output"
    - "*.egg-info"

  skip_ignored_directories: true

# -----------------------------------------------------------------------------
# LLM 프롬프트 설정
# -----------------------------------------------------------------------------
prompt:
  preview_lines: 30
  retry_preview_lines: 80
  context_examples_per_category: 5

# -----------------------------------------------------------------------------
# 카테고리 정의 (LLM 프롬프트에 포함)
# -----------------------------------------------------------------------------
categories:
  Source: "자체 개발 소스코드. 애플리케이션 동작을 위한 핵심 로직. 자동 생성 코드 포함."
  Vendor: "외부 의존성. 서드파티 라이브러리 및 프레임워크. 테스트 프레임워크(gtest 등) 포함."
  Build: "빌드를 수행하기 위한 설정·스크립트. 빌드 산출물은 Others."
  Config: "도구·환경 설정 파일. Git 설정, 린터 설정, 에디터 설정 등."
  Infra: "인프라·배포 관련 파일. CI/CD 파이프라인, 컨테이너, IaC."
  Test: "자체 작성 테스트 코드. 외부 테스트 프레임워크는 Vendor."
  Asset: "비코드 리소스·에셋. 이미지, 폰트, 번역 파일, 정적 데이터."
  Doc: "문서 파일. README, API 문서, 설계 문서."
  Others: "위 어디에도 속하지 않는 파일. IDE 설정, 로그, 캐시, 락 파일, 라이선스."

# -----------------------------------------------------------------------------
# 룰 기반 분류 규칙
# -----------------------------------------------------------------------------
rules:
  # 확장자 → 카테고리 (confidence: high)
  extension:
    ".png": "Asset"
    ".jpg": "Asset"
    ".jpeg": "Asset"
    ".gif": "Asset"
    ".svg": "Asset"
    ".ico": "Asset"
    ".bmp": "Asset"
    ".webp": "Asset"
    ".woff": "Asset"
    ".woff2": "Asset"
    ".ttf": "Asset"
    ".otf": "Asset"
    ".eot": "Asset"
    ".mp3": "Asset"
    ".mp4": "Asset"
    ".wav": "Asset"
    ".ogg": "Asset"
    ".lock": "Others"

  # 파일명 정확 일치 → 카테고리 (confidence: high)
  filename:
    "Makefile": "Build"
    "CMakeLists.txt": "Build"
    "build.gradle": "Build"
    "build.gradle.kts": "Build"
    "pom.xml": "Build"
    "BUILD": "Build"
    "BUILD.bazel": "Build"
    "WORKSPACE": "Build"
    "meson.build": "Build"
    "SConstruct": "Build"
    "SConscript": "Build"
    "Rakefile": "Build"
    "Gulpfile.js": "Build"
    "Gruntfile.js": "Build"
    "rollup.config.js": "Build"
    "rollup.config.mjs": "Build"
    "webpack.config.js": "Build"
    "webpack.config.ts": "Build"
    "vite.config.js": "Build"
    "vite.config.ts": "Build"
    "esbuild.config.js": "Build"
    "turbo.json": "Build"
    "nx.json": "Build"
    "setup.py": "Build"
    "setup.cfg": "Build"
    "pyproject.toml": "Build"
    "Cargo.toml": "Build"
    "go.mod": "Build"
    "go.sum": "Build"
    "package.json": "Build"
    "requirements.txt": "Build"
    "Dockerfile": "Infra"
    "Jenkinsfile": "Infra"
    "Vagrantfile": "Infra"
    "Procfile": "Infra"
    "docker-compose.yml": "Infra"
    "docker-compose.yaml": "Infra"
    "skaffold.yaml": "Infra"
    "helmfile.yaml": "Infra"
    ".gitignore": "Config"
    ".gitattributes": "Config"
    ".gitmodules": "Config"
    ".editorconfig": "Config"
    ".prettierrc": "Config"
    ".prettierrc.json": "Config"
    ".prettierrc.yml": "Config"
    ".prettierignore": "Config"
    ".eslintrc": "Config"
    ".eslintrc.js": "Config"
    ".eslintrc.json": "Config"
    ".eslintrc.yml": "Config"
    ".eslintignore": "Config"
    ".stylelintrc": "Config"
    ".babelrc": "Config"
    "babel.config.js": "Config"
    "babel.config.json": "Config"
    "tsconfig.json": "Config"
    "jsconfig.json": "Config"
    ".env": "Config"
    ".env.example": "Config"
    ".env.local": "Config"
    ".env.development": "Config"
    ".env.production": "Config"
    ".flake8": "Config"
    ".pylintrc": "Config"
    "mypy.ini": "Config"
    ".clang-format": "Config"
    ".clang-tidy": "Config"
    "rustfmt.toml": "Config"
    "clippy.toml": "Config"
    ".dockerignore": "Config"
    ".npmrc": "Config"
    ".yarnrc": "Config"
    ".nvmrc": "Config"
    ".tool-versions": "Config"
    ".python-version": "Config"
    ".ruby-version": "Config"
    ".node-version": "Config"
    "rust-toolchain.toml": "Config"
    "jest.config.js": "Config"
    "jest.config.ts": "Config"
    "vitest.config.js": "Config"
    "vitest.config.ts": "Config"
    "pytest.ini": "Config"
    "tox.ini": "Config"
    ".coveragerc": "Config"
    "codecov.yml": "Config"
    "README.md": "Doc"
    "README.rst": "Doc"
    "README.txt": "Doc"
    "README": "Doc"
    "CHANGELOG.md": "Doc"
    "CHANGELOG.rst": "Doc"
    "CHANGES.md": "Doc"
    "HISTORY.md": "Doc"
    "CONTRIBUTING.md": "Doc"
    "CONTRIBUTORS.md": "Doc"
    "AUTHORS.md": "Doc"
    "CODE_OF_CONDUCT.md": "Doc"
    "SECURITY.md": "Doc"
    "LICENSE": "Others"
    "LICENSE.md": "Others"
    "LICENSE.txt": "Others"
    "NOTICE": "Others"
    "PATENTS": "Others"
    ".mailmap": "Others"

  # 파일명 패턴 (confidence: high)
  filename_pattern:
    - pattern: "^Dockerfile\\..+$"
      category: "Infra"
    - pattern: "^\\.env\\..+$"
      category: "Config"
    - pattern: "^docker-compose\\..+\\.ya?ml$"
      category: "Infra"
    - pattern: ".*\\.tf$"
      category: "Infra"
    - pattern: ".*\\.tfvars$"
      category: "Infra"
    - pattern: ".*\\.hcl$"
      category: "Infra"

  # 경로 패턴 (confidence: medium, exclude_extensions에 해당하면 미매칭 처리)
  # exclude_extensions: 해당 확장자를 가진 파일은 이 경로 룰을 적용하지 않고 LLM으로 넘김
  path:
    # Vendor (소스 확장자 제외 없음 — vendor 내 코드도 Vendor임)
    - pattern: "vendor/"
      category: "Vendor"
    - pattern: "third_party/"
      category: "Vendor"
    - pattern: "third-party/"
      category: "Vendor"
    - pattern: "thirdparty/"
      category: "Vendor"
    - pattern: "external/"
      category: "Vendor"
    - pattern: "deps/"
      category: "Vendor"
    - pattern: "node_modules/"
      category: "Vendor"
    # Test (소스 확장자 제외 없음 — test 내 코드는 Test임)
    - pattern: "test/"
      category: "Test"
    - pattern: "tests/"
      category: "Test"
    - pattern: "__tests__/"
      category: "Test"
    - pattern: "spec/"
      category: "Test"
    - pattern: "test_"
      category: "Test"
    # Infra
    - pattern: ".github/workflows/"
      category: "Infra"
    - pattern: ".github/actions/"
      category: "Infra"
    - pattern: ".gitlab-ci/"
      category: "Infra"
    - pattern: ".circleci/"
      category: "Infra"
    - pattern: "deploy/"
      category: "Infra"
      exclude_extensions: [".py", ".js", ".ts", ".rb", ".go", ".rs", ".java"]
    - pattern: "deployment/"
      category: "Infra"
      exclude_extensions: [".py", ".js", ".ts", ".rb", ".go", ".rs", ".java"]
    - pattern: "infra/"
      category: "Infra"
      exclude_extensions: [".py", ".js", ".ts", ".rb", ".go", ".rs", ".java"]
    - pattern: "infrastructure/"
      category: "Infra"
    - pattern: "terraform/"
      category: "Infra"
    - pattern: "ansible/"
      category: "Infra"
    - pattern: "k8s/"
      category: "Infra"
    - pattern: "kubernetes/"
      category: "Infra"
    - pattern: "helm/"
      category: "Infra"
    # Doc (소스 확장자는 LLM에 위임)
    - pattern: "docs/"
      category: "Doc"
      exclude_extensions: [".py", ".js", ".ts", ".rb", ".go", ".rs", ".java", ".sh"]
    - pattern: "doc/"
      category: "Doc"
      exclude_extensions: [".py", ".js", ".ts", ".rb", ".go", ".rs", ".java", ".sh"]
    - pattern: "documentation/"
      category: "Doc"
      exclude_extensions: [".py", ".js", ".ts", ".rb", ".go", ".rs", ".java", ".sh"]
    # Asset (소스 확장자는 LLM에 위임)
    - pattern: "assets/"
      category: "Asset"
      exclude_extensions: [".py", ".js", ".ts", ".jsx", ".tsx", ".rb", ".go", ".rs", ".java", ".sh"]
    - pattern: "resources/"
      category: "Asset"
      exclude_extensions: [".py", ".js", ".ts", ".jsx", ".tsx", ".rb", ".go", ".rs", ".java", ".sh"]
    - pattern: "static/"
      category: "Asset"
      exclude_extensions: [".py", ".js", ".ts", ".jsx", ".tsx", ".rb", ".go", ".rs", ".java", ".sh"]
    - pattern: "public/"
      category: "Asset"
      exclude_extensions: [".py", ".js", ".ts", ".jsx", ".tsx", ".rb", ".go", ".rs", ".java", ".sh"]
    - pattern: "images/"
      category: "Asset"
    - pattern: "fonts/"
      category: "Asset"
    - pattern: "i18n/"
      category: "Asset"
    - pattern: "locales/"
      category: "Asset"
    - pattern: "locale/"
      category: "Asset"
    # Build
    - pattern: "build/scripts/"
      category: "Build"
    - pattern: "cmake/"
      category: "Build"
    # Source (최하위 우선순위)
    - pattern: "src/"
      category: "Source"
    - pattern: "lib/"
      category: "Source"
    - pattern: "app/"
      category: "Source"
    - pattern: "pkg/"
      category: "Source"
    - pattern: "cmd/"
      category: "Source"
    - pattern: "internal/"
      category: "Source"

  # 소스코드 확장자 목록
  source_extensions:
    - ".py"
    - ".js"
    - ".ts"
    - ".jsx"
    - ".tsx"
    - ".java"
    - ".kt"
    - ".kts"
    - ".cpp"
    - ".cc"
    - ".cxx"
    - ".c"
    - ".h"
    - ".hpp"
    - ".hxx"
    - ".cs"
    - ".go"
    - ".rs"
    - ".rb"
    - ".php"
    - ".swift"
    - ".m"
    - ".mm"
    - ".scala"
    - ".clj"
    - ".cljs"
    - ".erl"
    - ".ex"
    - ".exs"
    - ".lua"
    - ".r"
    - ".R"
    - ".jl"
    - ".dart"
    - ".v"
    - ".zig"
    - ".sh"
    - ".bash"
    - ".zsh"
    - ".fish"
    - ".ps1"
    - ".bat"
    - ".cmd"
    - ".sql"
    - ".graphql"
    - ".gql"
    - ".proto"

  # 자동 생성 코드 감지 패턴 (파일 상단 10줄에서 검사)
  generated_code_patterns:
    - "AUTO-GENERATED"
    - "AUTO GENERATED"
    - "AUTOGENERATED"
    - "DO NOT EDIT"
    - "DO NOT MODIFY"
    - "GENERATED BY"
    - "Generated by"
    - "generated by"
    - "This file is generated"
    - "This file was generated"
    - "Code generated by"
    - "@generated"
    - "// Code generated"
    - "# Code generated"

# -----------------------------------------------------------------------------
# 출력 설정
# -----------------------------------------------------------------------------
output:
  directory: "./classification-output"
  json_filename: "classification-result.json"
  html_filename: "classification-report.html"
  log_filename: "classification-debug.log"

# -----------------------------------------------------------------------------
# 로깅 설정
# -----------------------------------------------------------------------------
logging:
  console_level: "INFO"
  file_level: "DEBUG"
  max_file_size: 10485760  # 10MB
  backup_count: 3
```

---

## 3. 데이터 모델 (models.py)

> **갱신**: §18 "범용화 리팩터링"에 따라 `Category` enum은 제거되었다. 카테고리는 사용자 정의 `CategorySpec` 리스트이며 `ClassificationResult.category`는 문자열(`spec.name`)이다. 아래 옛 enum 정의는 역사적 맥락으로 남겨둔다.

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

# (옛 형식 — 신 형식은 §18 참고)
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

class Confidence(Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

class ClassificationMethod(Enum):
    RULE_EXTENSION = "rule:extension"         # 확장자 매칭 → high
    RULE_FILENAME = "rule:filename"           # 파일명 매칭 → high
    RULE_FILENAME_PATTERN = "rule:filename_pattern"  # 파일명 패턴 매칭 → high
    RULE_PATH = "rule:path"                   # 경로 매칭 → medium
    RULE_PATH_VERIFIED = "rule:path+llm"      # 경로 매칭 후 LLM 검증 통과 → high
    LLM_RECLASSIFIED = "llm:reclassified"     # 경로 매칭 후 LLM이 다른 카테고리 제시
    LLM_BATCH = "llm:batch"                   # LLM 1차 분류
    LLM_RETRY = "llm:retry"                   # LLM 재시도

@dataclass(frozen=True)
class GitCommit:
    hash: str                          # short hash (7자)
    date: str                          # ISO 8601 with offset
    author: str                        # 트림됨
    subject: str                       # 최대 120자 트림
    rename_from: Optional[str] = None  # rename 추적 시 이전 경로

@dataclass
class FileMetadata:
    path: str                          # 프로젝트 루트 기준 상대경로
    filename: str                      # 파일명
    extension: str                     # 확장자 (소문자, dot 포함)
    size_bytes: int                    # 파일 크기
    preview_lines: list[str]           # 파일 상단 N줄
    directory: str                     # 상위 디렉토리 경로
    is_binary: bool                    # 바이너리 파일 여부
    # ─ git_analyzer가 사후 주입 (선택 단계)
    git_commits: Optional[list[GitCommit]] = None  # None=untracked, []=in-tree but no changes
    repo_id: Optional[str] = None                   # 매핑된 repo id ("repo0", "repo1", ...)
    git_truncated: bool = False                     # max_commits_per_file 도달 시 True

@dataclass
class ClassificationResult:
    file: FileMetadata                 # 파일 메타데이터
    category: Category                 # 분류 카테고리
    confidence: Confidence             # 신뢰도
    method: ClassificationMethod       # 분류 방법
    reason: str                        # 분류 사유
    tags: list[str] = field(default_factory=list)  # 추가 태그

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
```

---

## 4. YAML 설정 로더 (config_loader.py)

### 구현 사양

```python
import yaml
import os
from dataclasses import dataclass, field
from models import LLMProviderConfig, Category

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
    extension: dict[str, Category]           # 확장자 → 카테고리
    filename: dict[str, Category]            # 파일명 → 카테고리
    filename_pattern: list[tuple[str, Category]]  # (regex, Category)
    path: list[PathRule]                     # 경로 룰 (exclude_extensions 포함)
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
    verbose: bool = False
    project_root: str = ""
    config_path: str = ""               # 사용된 설정 파일 경로 (레포트에 포함)

def load_config(yaml_path: str, cli_overrides: dict | None = None) -> AppConfig:
    """
    YAML 파일을 로드하고 CLI 오버라이드를 적용하여 AppConfig를 생성한다.

    동작:
    1. YAML 파일 읽기 (실패 시 에러 위치 포함 메시지)
    2. _validate_yaml() 호출
    3. CLI 오버라이드 적용 (우선순위: CLI > YAML > 기본값)
    4. _resolve_llm_config()로 LLM 설정 해석
    5. _parse_rules()로 룰 파싱 (카테고리 문자열 → Category enum)
    6. AppConfig 반환
    """

def _validate_yaml(raw: dict) -> None:
    """
    필수 키 검증.
    필수: categories, rules, output, logging
    선택: llm, collector, prompt (없으면 기본값)
    rules 하위 필수: extension, filename, path
    """

def _resolve_llm_config(raw: dict, cli_overrides: dict | None) -> LLMProviderConfig:
    """
    provider_defaults에서 기본값 → YAML 상위 키로 오버라이드 → CLI로 최종 오버라이드.
    api_key: 직접 지정 > 환경변수 > None.
    """

def _parse_rules(raw_rules: dict) -> RuleConfig:
    """
    룰 파싱.
    - path 항목에 exclude_extensions가 있으면 PathRule에 포함
    - 없으면 빈 리스트
    - 잘못된 카테고리명 → ValueError (유효 목록 포함)
    """

def get_default_config_path() -> str:
    """탐색 순서: CWD/file-classifier.yaml → CWD/file-classifier.yml → 프로그램 디렉토리/config_default.yaml"""
```

---

## 5. 로깅 시스템 (logger.py)

```python
import logging
import logging.handlers

def setup_logging(logging_config: LoggingConfig, output_config: OutputConfig,
                  verbose: bool = False) -> logging.Logger:
    """
    동작:
    1. 로거 이름: "file-classifier"
    2. 콘솔 핸들러: StreamHandler(sys.stderr)
       - verbose=True이면 레벨 DEBUG, 아니면 WARNING
         (WARNING으로 설정하여 progress.py의 stdout 출력과 충돌 방지)
    3. 파일 핸들러: RotatingFileHandler
       - 경로: {output_config.directory}/{output_config.log_filename}
       - 레벨: logging_config.file_level (기본 DEBUG)
       - 포맷: "%(asctime)s [%(levelname)-5s] %(name)s - %(message)s"
       - 인코딩: utf-8
    4. 출력 디렉토리 없으면 생성
    5. 로거 반환
    """
```

---

## 6. 실시간 진행 상황 표시기 (progress.py)

```python
import sys
import time

class ProgressDisplay:
    """stdout에 실시간 진행 상황 표시. 로그는 stderr/파일로 분리."""

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self._start_time = None

    def start(self) -> None:
        """타이머 시작"""

    def section(self, title: str) -> None:
        """
        ──────────────────────────────────
        ▶ {title}
        ──────────────────────────────────
        """

    # === 수집 단계 ===
    def update_collecting(self, current_count: int) -> None:
        """⏳ Scanning... {n} files found (같은 줄 갱신)"""

    def complete_collecting(self, total: int, text_count: int, binary_count: int) -> None:
        """✅ {n} files collected ({text} text, {binary} binary) [{elapsed}]"""

    # === 룰 분류 단계 ===
    def complete_rules(self, high_count: int, medium_count: int,
                       unmatched_count: int, total: int) -> None:
        """
        ✅ Rule-based: {total_matched} / {total} classified [{elapsed}]
           High confidence: {high_count} (filename/extension)
           Medium confidence: {medium_count} (path-based, LLM verification needed)
           Unmatched: {unmatched_count} (LLM classification needed)
        """

    # === LLM 검증 단계 ===
    def start_verification(self, count: int) -> None:
        """🔍 Verifying {n} path-based classifications with LLM..."""

    def complete_verification(self, confirmed: int, reclassified: int) -> None:
        """
        ✅ Verification: {confirmed} confirmed, {reclassified} reclassified [{elapsed}]
        """

    # === LLM 분류 단계 ===
    def start_llm(self, provider: str, model: str,
                  total_files: int, total_batches: int) -> None:
        """
        ▶ LLM classification ({provider} / {model})
          {n} files in {batches} batches
        """

    def update_llm_batch(self, batch_num: int, total_batches: int,
                         files_in_batch: int, batch_time: float,
                         high: int, medium: int, low: int) -> None:
        """
        📦 Batch {n}/{total} · {files} files · {time}s
        verbose 모드: [H:{h} M:{m} L:{l}] 추가
        """

    def update_llm_progress_bar(self, batch_num: int, total_batches: int) -> None:
        """████████████░░░░░░░░░░░░  52% ({n}/{total} batches)"""

    def start_retry(self, count: int) -> None:
        """🔄 Retrying {n} low-confidence files..."""

    def complete_retry(self, reclassified: int, still_low: int) -> None:
        """✅ Retry: {n} reclassified, {n} still need review"""

    def complete_llm(self, total: int, high: int, medium: int,
                     low: int, elapsed: float) -> None:
        """✅ LLM complete: {n} files [H:{h} M:{m} L:{l}] ({elapsed})"""

    # === API 에러 ===
    def show_api_retry(self, batch_num: int, attempt: int,
                       max_retries: int, wait: float, error: str) -> None:
        """⚠️  Batch {n} API error: {error}. Retry {a}/{max} in {wait}s..."""

    def show_api_failure(self, batch_num: int, file_count: int) -> None:
        """❌ Batch {n} failed. {count} files → Others (needs-review)"""

    # === 레포트 ===
    def show_report(self, json_path: str, html_path: str, log_path: str) -> None:
        """
        📊 Reports generated:
           JSON: {path}
           HTML: {path}
           Log:  {path}
        """

    # === 최종 요약 ===
    def show_summary(self, results: list, provider_info: dict | None,
                     config_path: str, verification_stats: dict | None) -> None:
        """
        ══════════════════════════════════
         SUMMARY
        ══════════════════════════════════
         Total files:  1,847
        ──────────────────────────────────
         Source   ██████████████░░░░░░  642  34.8%
         Vendor   ██████░░░░░░░░░░░░░░  298  16.1%
         ...
        ──────────────────────────────────
         Method:     Rule 65.1% · LLM 34.9%
         Verified:   120 path-based (115 confirmed, 5 reclassified)
         Provider:   anthropic / claude-sonnet-4-20250514
         Config:     ./file-classifier.yaml
         Review:     5 files need manual review
         Elapsed:    2m 34s
        ══════════════════════════════════
        """

    def _elapsed(self) -> str:
        """경과 시간 포맷팅"""

    def _bar(self, value: int, total: int, width: int = 20) -> str:
        """막대 그래프 문자열"""
```

---

## 7. LLM 프로바이더 추상화 (llm_providers/)

### 7-1. base.py

```python
from abc import ABC, abstractmethod
from models import LLMProviderConfig

class BaseLLMProvider(ABC):
    def __init__(self, config: LLMProviderConfig):
        self.config = config

    @abstractmethod
    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """응답 텍스트 반환. 에러 시 LLMAPIError raise."""
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        pass

    @property
    def model_name(self) -> str:
        return self.config.model

class LLMAPIError(Exception):
    def __init__(self, message: str, provider: str, original_error: Exception | None = None):
        super().__init__(message)
        self.provider = provider
        self.original_error = original_error
```

### 7-2. __init__.py — 팩토리

```python
PROVIDER_REGISTRY = {
    "anthropic": "llm_providers.anthropic_provider.AnthropicProvider",
    "openai":    "llm_providers.openai_provider.OpenAIProvider",
    "gemini":    "llm_providers.gemini_provider.GeminiProvider",
    "ollama":    "llm_providers.ollama_provider.OllamaProvider",
}

def create_provider(config: LLMProviderConfig) -> BaseLLMProvider:
    """importlib 동적 import. SDK 미설치 시 설치 안내 포함 ImportError."""

def list_providers() -> list[str]:
    return list(PROVIDER_REGISTRY.keys())
```

### 7-3~7-6. 각 프로바이더 구현

| 프로바이더 | SDK | system 전달 방식 | JSON 강제 | 에러 래핑 |
|------------|-----|------------------|-----------|-----------|
| Anthropic | `anthropic` | `system` 파라미터 | 불필요 (프롬프트로 유도) | anthropic 예외 → LLMAPIError |
| OpenAI | `openai` | messages[0] system role | `response_format: {"type": "json_object"}` | openai 예외 → LLMAPIError |
| Gemini | `google-generativeai` | `system_instruction` (모델 재생성) | `response_mime_type: "application/json"` | google 예외 → LLMAPIError |
| Ollama | `requests` (SDK 불필요) | messages[0] system role | `format: "json"` | requests 예외 → LLMAPIError |

---

## 8. 파일 메타데이터 수집기 (collector.py)

```python
def collect_files(project_root: str, config: CollectorConfig,
                  progress: ProgressDisplay, logger: logging.Logger) -> list[FileMetadata]:
    """
    os.walk()로 재귀 순회.
    - ignore_directories 건너뜀 → logger.debug("디렉토리 무시: {dir}")
    - 각 파일 → logger.debug("파일 수집: {path} ({size} bytes, {type})")
    - progress.update_collecting(count) 실시간 갱신
    - 완료: logger.info + progress.complete_collecting
    - path 기준 정렬 반환
    """

def _is_binary(filepath: str) -> bool:
    """처음 N바이트에 null(0x00) 포함 여부. 읽기 실패 시 True."""

def _read_preview(filepath: str, is_binary: bool, num_lines: int) -> list[str]:
    """utf-8 시도, 실패 시 latin-1 fallback. 바이너리/대용량 시 빈 리스트."""
```

---

## 9. 룰 기반 1차 분류기 (rule_classifier.py)

### 핵심 변경사항: 차등 confidence와 exclude_extensions

```python
def classify_by_rules(
    files: list[FileMetadata],
    config: RuleConfig,
    progress: ProgressDisplay,
    logger: logging.Logger
) -> tuple[list[ClassificationResult], list[ClassificationResult], list[FileMetadata]]:
    """
    룰 기반으로 파일을 분류한다.

    반환값이 3개 리스트인 것이 핵심:
    - high_confidence: 파일명/확장자 매칭. 분류 확정. (list[ClassificationResult])
    - medium_confidence: 경로 매칭. LLM 검증 필요. (list[ClassificationResult])
    - unclassified: 어떤 룰에도 매칭되지 않음. LLM 분류 필요. (list[FileMetadata])

    동작:
    1. 각 파일에 대해 순서대로 룰 적용:

       a. _classify_by_filename(file, config.filename)
          → 매칭 시: confidence=HIGH, method=RULE_FILENAME
          → logger.debug("[MATCH] {path} → {cat} (rule:filename, 정확 일치)")

       b. _classify_by_filename_pattern(file, config.filename_pattern)
          → 매칭 시: confidence=HIGH, method=RULE_FILENAME_PATTERN
          → logger.debug("[MATCH] {path} → {cat} (rule:filename_pattern, {regex})")

       c. _classify_by_extension(file, config.extension)
          → 매칭 시: confidence=HIGH, method=RULE_EXTENSION
          → logger.debug("[MATCH] {path} → {cat} (rule:extension, {ext})")

       d. _classify_by_path(file, config.path)
          → exclude_extensions 체크:
            - 파일 확장자가 exclude_extensions에 포함되면 매칭 건너뜀
            → logger.debug("[SKIP] {path} → {cat} 경로 매칭이지만 확장자 {ext} 제외")
          → 매칭 시: confidence=MEDIUM, method=RULE_PATH
          → logger.debug("[MATCH] {path} → {cat} (rule:path, 패턴: {pattern}) [medium]")

       e. 미매칭:
          → logger.debug("[MISS] {path} → 매칭 룰 없음")

    2. 분류된 파일에 generated 태그 검사:
       → logger.debug("[TAG] {path} → generated ({pattern})")

    3. 완료:
       - logger.info("룰 분류 완료: high={h}, medium={m}, 미매칭={u} / 전체={t}")
       - progress.complete_rules(high, medium, unmatched, total)

    4. (high_confidence, medium_confidence, unclassified) 반환
    """

def _classify_by_filename(file, rules) -> Optional[tuple[Category, str]]:
    """정확 일치. 매칭 시 (Category, reason) 반환."""

def _classify_by_filename_pattern(file, rules) -> Optional[tuple[Category, str]]:
    """정규식 매칭. 리스트 순서대로, 첫 매칭 반환."""

def _classify_by_extension(file, rules) -> Optional[tuple[Category, str]]:
    """확장자 매칭."""

def _classify_by_path(file, path_rules: list[PathRule]) -> Optional[tuple[Category, str]]:
    """
    경로 매칭.
    - 리스트 순서대로 시도
    - rule.exclude_extensions가 비어있지 않고,
      file.extension이 exclude_extensions에 포함되면 해당 룰 건너뜀
    - 첫 매칭 반환
    """

def _check_generated_tag(result: ClassificationResult) -> None:
    """상단 10줄에서 generated 패턴 검사. 감지 시 tags에 "generated" 추가."""
```

### 룰 분류 confidence 기준 정리

| 매칭 방법 | confidence | 근거 |
|-----------|------------|------|
| 파일명 정확 일치 | HIGH | `Dockerfile`은 무조건 Infra. 오분류 가능성 거의 없음 |
| 파일명 패턴 | HIGH | `Dockerfile.prod` 등 패턴도 확실함 |
| 확장자 매칭 | HIGH | `.png`은 무조건 Asset. 확장자와 역할이 1:1 대응 |
| 경로 매칭 | MEDIUM | `docs/generate.py`처럼 경로와 역할이 불일치할 수 있음 |

---

## 10. LLM 기반 2차 분류기 (llm_classifier.py)

### 핵심 변경사항: 검증(verify) 기능 추가

이 모듈은 두 가지 역할을 수행한다:
1. **검증(verify)**: 경로 기반 medium confidence 결과를 LLM으로 확인/교정
2. **분류(classify)**: 룰 미매칭 파일을 LLM으로 분류

```python
from llm_providers.base import BaseLLMProvider, LLMAPIError

# ──────────────────────────────────────────
# 검증 (medium confidence 대상)
# ──────────────────────────────────────────

def verify_path_classifications(
    provider: BaseLLMProvider,
    medium_results: list[ClassificationResult],
    config: AppConfig,
    progress: ProgressDisplay,
    logger: logging.Logger
) -> list[ClassificationResult]:
    """
    경로 기반으로 분류된 medium confidence 결과를 LLM에 보내 검증한다.

    동작:
    1. medium_results를 batch_size로 나눈다.
    2. 각 배치에 대해 검증 전용 프롬프트를 구성한다.
       - _build_verification_prompt(batch)
    3. LLM 응답을 파싱한다.
       - LLM이 "agree"이면:
         confidence → HIGH, method → RULE_PATH_VERIFIED
         → logger.debug("[VERIFY] {path} → {cat} confirmed → high")
       - LLM이 다른 카테고리를 제시하면:
         category → LLM 제안값, method → LLM_RECLASSIFIED
         → logger.debug("[VERIFY] {path} → {old_cat}→{new_cat} reclassified by LLM")
    4. 결과 리스트 반환

    인자:
        medium_results: 경로 기반 medium confidence 결과
    반환:
        list[ClassificationResult] (검증 완료된 결과)
    """

def _build_verification_prompt(batch: list[ClassificationResult]) -> tuple[str, str]:
    """
    검증 전용 시스템/사용자 프롬프트를 구성한다.

    시스템 프롬프트:
    ---
    너는 소프트웨어 프로젝트 파일 분류 검증자다.
    각 파일에 대해 현재 분류가 올바른지 판단하라.

    {카테고리 정의}

    ## 응답 형식
    JSON 배열로만 응답하라.
    [
      {
        "path": "파일 경로",
        "agree": true/false,
        "suggested_category": "동의하지 않을 경우 제안 카테고리",
        "reason": "판단 사유"
      }
    ]
    ---

    사용자 프롬프트:
    ---
    다음 파일들은 경로 기반으로 분류되었다. 각 파일의 분류가 올바른지 검증하라.

    [1]
    path: docs/generate.py
    current_category: Doc
    classified_by: 경로 패턴 "docs/"
    preview:
    #!/usr/bin/env python
    """Sphinx documentation builder script"""
    ...

    [2]
    path: public/js/app.js
    current_category: Asset
    classified_by: 경로 패턴 "public/"
    preview:
    import React from 'react';
    export default function App() {
    ...
    ---
    """

# ──────────────────────────────────────────
# 분류 (미매칭 파일 대상)
# ──────────────────────────────────────────

def classify_by_llm(
    provider: BaseLLMProvider,
    unclassified: list[FileMetadata],
    config: AppConfig,
    classified_context: list[ClassificationResult] | None,
    progress: ProgressDisplay,
    logger: logging.Logger
) -> list[ClassificationResult]:
    """
    미매칭 파일을 LLM으로 분류한다.

    동작:
    1. batch_size로 분할
    2. 각 배치: 프롬프트 구성 → API 호출 → 파싱
       - logger.debug: 프롬프트 길이, API 응답 시간, 파싱 결과, 개별 파일 분류
       - progress: 배치 진행 상황, 프로그레스 바
    3. low confidence → 재시도 (_retry_with_more_context)
    4. 최종 low → Others + needs-review
    """

def _build_system_prompt(categories: dict[str, str]) -> str:
    """
    분류 전용 시스템 프롬프트.
    - 카테고리 정의 (YAML에서 로드)
    - 분류 원칙, 판단 기준
    - JSON 응답 형식 (OpenAI 호환을 위해 "JSON" 단어 포함)
    """

def _build_user_prompt(batch: list[FileMetadata],
                       classified_context: list[ClassificationResult] | None,
                       prompt_config: PromptConfig) -> str:
    """
    분류 대상 파일 목록 + 프로젝트 구조 맥락.
    - 컨텍스트: 카테고리당 prompt_config.context_examples_per_category개
    - 프리뷰: prompt_config.preview_lines줄
    """

def _call_llm_with_retry(provider: BaseLLMProvider, system_prompt: str,
                         user_prompt: str, llm_config: LLMProviderConfig,
                         logger: logging.Logger) -> str:
    """지수 백오프 재시도. 대기: retry_base_delay * 2^attempt."""

def _parse_llm_response(response: str, batch,
                        logger: logging.Logger) -> list[ClassificationResult]:
    """
    JSON 파싱. 프로바이더별 응답 차이 처리:
    - 마크다운 펜스 제거
    - dict 래핑 시 첫 번째 list value 추출
    - 파싱 실패: 원본 응답 logger.debug 기록, 배치 전체 Others/low
    """

def _parse_verification_response(response: str,
                                 batch: list[ClassificationResult],
                                 logger: logging.Logger) -> list[ClassificationResult]:
    """
    검증 응답 파싱.
    - agree=true: confidence→HIGH, method→RULE_PATH_VERIFIED
    - agree=false: category→suggested_category, method→LLM_RECLASSIFIED
    - 파싱 실패: 원래 medium 결과 유지 (안전한 fallback)
    """

def _retry_with_more_context(provider, low_files, config, logger) -> list[ClassificationResult]:
    """확장 프리뷰(retry_preview_lines)로 재분류. 여전히 low이면 Others + needs-review."""
```

---

## 11. 레포트 생성기 (reporter.py)

```python
def generate_report(
    results: list[ClassificationResult],
    project_root: str,
    config: AppConfig,
    verification_stats: dict,
    progress: ProgressDisplay,
    logger: logging.Logger
) -> tuple[str, str]:
    """
    JSON + HTML 레포트 생성.

    verification_stats 구조:
    {
        "total": 120,
        "confirmed": 115,
        "reclassified": 5
    }
    또는 skip_llm이면 None

    JSON 추가 필드:
    - config_file, llm_provider, verification_stats

    HTML 추가 섹션:
    - 요약 대시보드에 "경로 분류 검증 결과" 포함
    - method별 통계에 rule:path+llm, llm:reclassified 포함
    """
```

### JSON 출력 구조

```json
{
  "generated_at": "2025-04-22T12:00:00Z",
  "config_file": "./file-classifier.yaml",
  "total_files": 1847,
  "llm_provider": {
    "provider": "anthropic",
    "model": "claude-sonnet-4-20250514"
  },
  "summary": {
    "Source": { "count": 642, "percentage": 34.8 },
    "...": "..."
  },
  "classification_methods": {
    "rule:filename": 280,
    "rule:filename_pattern": 20,
    "rule:extension": 150,
    "rule:path": 0,
    "rule:path+llm": 700,
    "llm:reclassified": 53,
    "llm:batch": 590,
    "llm:retry": 30
  },
  "verification_stats": {
    "total": 753,
    "confirmed": 700,
    "reclassified": 53
  },
  "confidence_distribution": {
    "high": 1150,
    "medium": 643,
    "low": 54
  },
  "git_analysis": {
    "generated_at": "2026-04-28T00:00:00+09:00",
    "collection_window_days": 365,
    "default_window_days": 30,
    "default_commit_threshold": 5,
    "repos": [
      {"id": "repo0", "path": ".", "branch": "main",
       "resolved_ref": "abc1234 (main)", "shallow": false, "commit_count": 1820}
    ],
    "warnings": [],
    "untracked_count": 3,
    "git_unavailable": false
  },
  "commit_pool": {
    "abc1234": {"date": "...", "author": "Alice", "subject": "fix"}
  },
  "files": [
    {
      "path": "docs/generate.py",
      "category": "Build",
      "confidence": "high",
      "method": "llm:reclassified",
      "reason": "경로는 docs/이지만 Sphinx 빌드 스크립트",
      "tags": [],
      "repo_id": "repo0",
      "commits": ["abc1234", "def5678"],
      "rename_history": [{"hash": "ren1111", "from": "docs/old.py"}],
      "truncated": false
    }
  ]
}
```

`git_analysis`/`commit_pool`/`files[].commits`는 git 분석이 실행된 경우에만 포함된다. 비활성/실패 시 키 자체가 생략되어 기존 sample-output과 호환된다.

---

## 12. CLI 엔트리포인트 (main.py)

```python
def main():
    """
    사용법: python main.py <project_root> [options]

    옵션:
      -c, --config          설정 파일 경로
      -o, --output          출력 디렉토리
      --skip-llm            LLM 건너뛰기
      --skip-verify         경로 분류 LLM 검증 건너뛰기
      --skip-git            git history 분석 건너뛰기
      --git-window-days N   HTML 슬라이더 N의 초기값 오버라이드
      --git-commit-threshold K  HTML 슬라이더 K의 초기값 오버라이드
      --provider            프로바이더
      --model               모델명
      --api-key             API 키
      --base-url            엔드포인트 URL
      --batch-size          배치 크기
      --include-ignored     무시 디렉토리 포함
      --verbose             상세 모드
      --init-config         기본 설정 파일 생성

    실행 흐름:
    1. 인자 파싱
    2. --init-config이면 config_default.yaml 복사 후 종료
    3. 설정 로드: config_loader.load_config(yaml_path, cli_overrides)
    4. 출력 디렉토리 생성
    5. 로깅 초기화: logger.setup_logging(...)
    6. ProgressDisplay 생성
    7. progress.start()

    8. [수집] collector.collect_files(...)

    8.5. [Git 분석 (선택)] git_analyzer.analyze_files(...)
        - config.git_analysis.is_active이고 --skip-git이 아니면 실행.
        - 각 FileMetadata에 git_commits / repo_id / git_truncated 사후 주입.
        - 실패 시 git_meta=None으로 두고 분류 단계는 정상 진행 (조용한 fallback).
        - 반환된 git_meta는 reporter에 그대로 전달되어 JSON에 임베드됨.

    9. [룰 분류] rule_classifier.classify_by_rules(...)
       → high_confidence, medium_confidence, unclassified

    10. [LLM 검증] --skip-llm도 --skip-verify도 아니고 medium_confidence가 있으면:
        - provider = create_provider(config.llm)
        - verified = llm_classifier.verify_path_classifications(
            provider, medium_confidence, config, progress, logger)
        - verification_stats 계산
        --skip-llm이거나 --skip-verify이면:
        - medium_confidence를 그대로 확정 (confidence는 medium 유지)
        - verification_stats = None

    11. [LLM 분류] --skip-llm이 아니고 unclassified가 있으면:
        - classified_context = high_confidence + verified
        - llm_results = llm_classifier.classify_by_llm(
            provider, unclassified, config, classified_context, progress, logger)
        --skip-llm이면:
        - unclassified를 모두 Others/low/needs-review로 처리

    12. [병합] all_results = high_confidence + verified + llm_results

    13. [레포트] reporter.generate_report(
            all_results, project_root, config, verification_stats, progress, logger)

    14. progress.show_summary(all_results, provider_info, config.config_path, verification_stats)
    """

    parser = argparse.ArgumentParser(description="소프트웨어 프로젝트 파일 자동 분류기")
    parser.add_argument("project_root", nargs="?", default=None)
    parser.add_argument("-c", "--config", default=None)
    parser.add_argument("-o", "--output", default=None)
    parser.add_argument("--skip-llm", action="store_true")
    parser.add_argument("--skip-verify", action="store_true")
    parser.add_argument("--provider", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--include-ignored", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--init-config", action="store_true")
    args = parser.parse_args()
```

---

## 13. 의존성 (requirements.txt)

```
pyyaml>=6.0
requests>=2.28.0

# 프로바이더별 (사용하는 것만 설치)
# pip install anthropic
# pip install openai
# pip install google-generativeai
```

---

## 14. 실행 예시

```bash
# 기본 설정 파일 생성
python main.py --init-config

# 기본 실행 (YAML 설정 사용)
python main.py /path/to/project

# LLM 검증 건너뛰기 (비용 절감, 속도 우선)
python main.py /path/to/project --skip-verify

# 룰 기반만 실행
python main.py /path/to/project --skip-llm

# Ollama 사용 + 상세 모드
python main.py /path/to/project --provider ollama --verbose

# 설정 파일 직접 지정
python main.py /path/to/project -c ./custom-config.yaml
```

### 예상 콘솔 출력

```
──────────────────────────────────
▶ Collecting files...
──────────────────────────────────
✅ 1,847 files collected (1,203 text, 644 binary) [2.1s]

──────────────────────────────────
▶ Rule-based classification
──────────────────────────────────
✅ Rule-based: 1,503 / 1,847 classified [0.3s]
   High confidence:   750 (filename/extension)
   Medium confidence:  753 (path-based, LLM verification needed)
   Unmatched:          344 (LLM classification needed)

──────────────────────────────────
▶ Verifying path-based classifications
──────────────────────────────────
🔍 Verifying 753 path-based classifications with LLM...
📦 Batch  1/26 ·  30 files ·  1.5s
...
✅ Verification: 700 confirmed, 53 reclassified [38.2s]

──────────────────────────────────
▶ LLM classification (anthropic / claude-sonnet-4-20250514)
  344 files in 12 batches
──────────────────────────────────
📦 Batch  1/12 ·  30 files ·  2.1s
...
████████████████████████████████ 100% (12/12 batches)

🔄 Retrying 15 low-confidence files...
✅ Retry: 10 reclassified, 5 still need review

✅ LLM complete: 344 files [H:280 M:49 L:15] (52.3s)

──────────────────────────────────
📊 Reports generated:
   JSON: ./classification-output/classification-result.json
   HTML: ./classification-output/classification-report.html
   Log:  ./classification-output/classification-debug.log
──────────────────────────────────

══════════════════════════════════
 SUMMARY
══════════════════════════════════
 Total files:  1,847
──────────────────────────────────
 Source   ██████████████░░░░░░  642  34.8%
 Vendor   ██████░░░░░░░░░░░░░░  298  16.1%
 Build    ██░░░░░░░░░░░░░░░░░░   87   4.7%
 Config   ███░░░░░░░░░░░░░░░░░  124   6.7%
 Infra    █░░░░░░░░░░░░░░░░░░░   56   3.0%
 Test     ██████░░░░░░░░░░░░░░  312  16.9%
 Asset    ███░░░░░░░░░░░░░░░░░  143   7.7%
 Doc      ██░░░░░░░░░░░░░░░░░░   78   4.2%
 Others   ██░░░░░░░░░░░░░░░░░░  107   5.8%
──────────────────────────────────
 Method:     Rule 40.6% · Rule+LLM 37.9% · LLM 21.5%
 Verified:   753 path-based (700 confirmed, 53 reclassified)
 Provider:   anthropic / claude-sonnet-4-20250514
 Config:     ./file-classifier.yaml
 Review:     5 files need manual review
 Elapsed:    1m 35s
══════════════════════════════════
```

---

## 15. 에러 처리

| 상황 | 처리 |
|------|------|
| project_root 없음 | 에러 + exit(1) |
| YAML 파일 없음/파싱 실패 | 에러 위치 포함 + exit(1) |
| YAML 필수 키 누락 | 누락 키 명시 + exit(1) |
| YAML 잘못된 카테고리명 | 유효 목록 포함 + exit(1) |
| API 키 미설정 (ollama 외) | 환경변수명 안내 + exit(1) |
| SDK 미설치 | pip install 안내 + exit(1) |
| Ollama 서버 미실행 | URL 안내 + exit(1) |
| API 호출 실패 (재시도 초과) | 배치 → Others/low, WARNING 로그, 계속 진행 |
| API 응답 파싱 실패 | 배치 → Others/low, 원본 응답 DEBUG 기록, 계속 진행 |
| 검증 응답 파싱 실패 | 원래 medium 결과 유지 (안전한 fallback), 계속 진행 |
| 파일 읽기 실패 | 해당 파일 Others/low, WARNING 로그, 계속 진행 |
| 출력 디렉토리 생성 실패 | 에러 + exit(1) |
| 로그 파일 생성 실패 | 콘솔 경고 출력, 파일 로깅 없이 계속 진행 |
| git 명령 없음 (PATH에 git 미설치) | git_unavailable=true 표시, 모든 파일 untracked 처리, 분류 정상 진행 |
| git_analysis.repo_root에 .git 없음 | 해당 repo 모든 파일 untracked + warning, 다른 repo는 정상 진행 |
| git log 타임아웃 | 해당 repo만 untracked + warning, 분류 정상 진행 |
| git log 비-0 종료 | 해당 repo만 untracked + warning + stderr 로그, 분류 정상 진행 |
| git_analyzer 내부 예외 (Popen 실패 등) | git_meta=None 설정, 분류 정상 진행 (분류는 항상 성공해야 함) |
| shallow clone | warning 추가 (분석은 진행), HTML 레포트에 표기 |

---

## 16. 프로바이더 추가 방법

1. `llm_providers/{name}_provider.py` → `BaseLLMProvider` 상속, `chat()` + `provider_name` 구현
2. `llm_providers/__init__.py` → `PROVIDER_REGISTRY` 등록
3. `config_default.yaml` → `llm.provider_defaults`에 기본 설정 추가

다른 모듈은 수정 불필요.

---

## 17. Git 기반 공통부/가변부 분리 (직교 축)

9개 카테고리 분류와 **직교**하는 두 번째 축. 파일별 git 커밋 history로 공통/가변을 판정한다.

### 17-1. 정의
- **공통부(commons)**: 최근 N일 윈도우 안에서 커밋 수 < K 인 파일.
- **가변부(variants)**: 같은 윈도우에서 커밋 수 ≥ K 인 파일.
- **git-미분류(untracked)**: 매핑이 없거나 git에 트래킹되지 않거나 분석 실패한 파일.

N(윈도우 일수)와 K(기준 커밋수)는 HTML 슬라이더로 **클라이언트사이드 실시간 조절**된다 (서버 재호출 없음). 따라서 git history는 분석 시점에 한 번 수집해서 JSON에 임베드한다.

### 17-2. 설정 (`git_analysis` 섹션)
- `enabled`, `repos[]` (path/repo_root/branch), `collection_window_days`, `default_window_days`, `default_commit_threshold`, `max_commits_per_file`, `no_merges`, `first_parent`, `per_repo_timeout_seconds`, `parallel_workers`.
- `repos`가 비거나 `enabled=false`면 단계 자체를 건너뛴다. 매핑이 있으면 자동 실행.
- `default_window_days <= collection_window_days` (위반 시 설정 검증 실패).

### 17-3. 모듈 책임
- `git_analyzer.analyze_files(...)`가 단일 진입점. ThreadPoolExecutor로 repo 병렬, NUL 구분 git log 스트리밍 파서로 안전하게 수집.
- `--name-status -M -C`로 rename/copy 페어 추적하여 `rename_history` 별도 직렬화.
- `git ls-tree --name-only -z`로 트래킹 파일 셋 산출 → 매핑됐지만 셋에 없는 파일은 untracked로 격하 (.gitignore된 파일도 자연스럽게 untracked로 묶임).
- 모든 실패는 warnings로 잡아 사용자에게 표시하되 분류 자체는 절대 막지 않는다.

### 17-4. 매핑 규칙
- 단일 repo 케이스(`path: "."`)와 하위 폴더별 다른 repo (subtree/별도 repo 둘 다) 지원.
- 파일→repo 매칭은 **가장 긴 path prefix가 우선** (most-specific wins).
- prefix는 디렉토리 경계만 매칭 (`frontend/`가 `frontend2/file.py`를 잡지 않음).

### 17-5. JSON 페이로드 절감
- 같은 커밋이 여러 파일에 등장하면 `commit_pool`에 한 번만 저장하고, `files[].commits`는 hash 배열로만 직렬화.
- subject는 120자 트림, author는 80자 트림.
- `max_commits_per_file` 도달 시 `truncated=true` 표시 (클라이언트는 이 경우 보수적으로 variants로 단정).

### 17-6. HTML/JS UX
- 헤더 아래에 슬라이더 2개 (range + number 동기화) + 파티션 칩 3개 (공통부/가변부/git-미분류) + repo 메타 details + warnings details.
- 카테고리 칩 행과 파티션 칩 행은 시각적으로 분리 (라벨 "분류 카테고리:" / "변경 빈도:"). 두 축은 직교 필터로 동작.
- 슬라이더 변경 → 디바운스 100ms → 모든 파일 partition 재계산 → 트리/칩 카운트 in-place 갱신 → 선택된 파일 detail의 "윈도우 내 커밋 강조"도 즉시 반영.
- `now`는 `git_analysis.generated_at` 고정값 사용 (브라우저 시간 X — 같은 HTML을 두 번 열어도 동일한 결과).
- 트리 노드의 파일 row에 partition pill 작은 배지 표시.
- 파일 detail 패널에 git history 섹션 추가: 모든 커밋 리스트, 윈도우 내 커밋은 `in-window` 클래스로 강조, 그 외는 회색. truncated/rename_history 안내 표시. 윈도우 내 0개일 땐 "최근 N일 윈도우 내 변경 없음" 헤더.
- localStorage `classifier:state`에 슬라이더 값 + 카테고리/파티션 활성 상태 저장 (페이지 새로고침 후 복원).
- `git_analysis`가 JSON에 없으면 슬라이더/파티션 칩 DOM 요소를 렌더하지 않음 (기존 sample-output 호환).

### 17-7. 사용자 가시 한계 / 정책
- **머지 커밋**: 기본 `--no-merges`. config의 `no_merges: false`로 토글 가능.
- **rename 추적**: `--name-status -M -C` 기반. 단일 파일 `--follow`보다 정확하며 모든 파일 일괄 처리. 결과는 `rename_history`에 별도 직렬화.
- **shallow clone**: 감지 시 warning 표시. 분석은 진행하지만 결과가 누락될 수 있음을 사용자에게 알림.
- **squash/rebase 머지**: 메인 브랜치 history만 보면 평탄해서 "공통부"가 과대평가될 수 있음. `first_parent` 토글로 first-parent only 분석 가능.
- **submodule**: 명시적 매핑이 없는 submodule 내 파일은 untracked. 별도 repo로 보고 싶으면 `repos`에 항목 추가.
- **detached HEAD + branch=null**: `resolved_ref`에 hash만 기록. 명시적 브랜치 권장.

### 17-8. CLI 오버라이드
- `--skip-git`: 강제 비활성.
- `--git-window-days N` / `--git-commit-threshold K`: 슬라이더 초기값 오버라이드.

---

## 18. 플랜 검증 체크리스트

| 검증 항목 | 결과 |
|-----------|------|
| YAML 구조와 config_loader의 dataclass가 1:1 대응하는가 | ✅ 모든 YAML 섹션에 대응하는 Config dataclass 존재. PathRule에 exclude_extensions 포함 |
| config_loader의 출력(AppConfig)을 모든 모듈이 올바르게 수신하는가 | ✅ collector→CollectorConfig, rule_classifier→RuleConfig, llm_classifier→AppConfig, reporter→AppConfig |
| 룰 분류의 3분할 출력(high/medium/unclassified)이 main.py에서 올바르게 처리되는가 | ✅ high→확정, medium→검증, unclassified→LLM분류 |
| ClassificationMethod enum이 모든 분류 경로를 커버하는가 | ✅ RULE_EXTENSION, RULE_FILENAME, RULE_FILENAME_PATTERN, RULE_PATH, RULE_PATH_VERIFIED, LLM_RECLASSIFIED, LLM_BATCH, LLM_RETRY |
| LLM 검증 실패 시 안전한 fallback이 있는가 | ✅ 파싱 실패 시 원래 medium 결과 유지 |
| --skip-llm 시 모든 LLM 관련 단계가 건너뛰어지는가 | ✅ 검증 건너뜀(medium 유지) + 분류 건너뜀(Others/low) |
| --skip-verify 시 검증만 건너뛰고 분류는 실행되는가 | ✅ medium 그대로 확정 + unclassified는 LLM 분류 |
| progress.py가 모든 단계(수집/룰/검증/LLM/재시도/레포트/요약)를 커버하는가 | ✅ 각 단계별 메서드 존재 |
| 로그 파일이 모든 분류 판단을 기록하는가 | ✅ MATCH/SKIP/MISS/TAG/VERIFY/LLM/RETRY 모두 DEBUG 레벨 |
| stdout(progress)과 stderr(logging)이 분리되어 충돌하지 않는가 | ✅ verbose=False이면 콘솔 핸들러 WARNING, stdout에 progress만 표시 |
| JSON 레포트에 모든 통계(method별, confidence별, 검증 통계)가 포함되는가 | ✅ classification_methods에 rule:path+llm, llm:reclassified 포함 |
| 새 프로바이더 추가 시 수정이 3파일(provider, registry, yaml)로 제한되는가 | ✅ llm_classifier, main, reporter, progress, logger 수정 불필요 |
| 경로 룰의 exclude_extensions가 실제 오분류를 방지하는가 | ✅ docs/.py→Doc 대신 LLM으로 위임, vendor/.py→Vendor는 유지 (의도적) |
| API 키 해석 우선순위가 일관되는가 (CLI > YAML > 환경변수) | ✅ _resolve_llm_config에서 단계적 오버라이드 |

---

## 18. 범용화 리팩터링 — 카테고리·룰·LLM 프롬프트의 사용자 정의

### 18-1. 동기

§1~§17은 9개 고정 카테고리 + 코드에 박힌 LLM 프롬프트를 전제로 한다. 사용자가 자기 도메인(보안 감사, 컴플라이언스, 데이터 파이프라인 등)에 맞는 카테고리와 프롬프트로 튜닝할 수 있도록 다음을 변경한다:

1. `Category` enum을 제거하고 `CategorySpec`(`models.py`)으로 대체. `ClassificationResult.category`는 `str`.
2. 각 카테고리가 자기 룰을 들고 있는 `CategoryDefinition`(`config_loader.py`).
3. LLM 프롬프트는 `prompts.classify` / `prompts.verify` YAML 섹션. 본문은 자유, JSON 응답 포맷은 코드가 자동 부착해 파서를 보호.
4. `fallback_category` 신규 필드 — 알 수 없는 카테고리/실패 시 대피처.
5. 옛 형식(global `rules` dict, `categories: dict`) 감지 시 친절한 에러 + exit(1).

공가변부(git history) 기능은 그대로 유지된다.

### 18-2. 신 YAML 스키마 (요약)

```yaml
categories:
  - name: "Source"
    description: "..."
    color: "#4a90e2"           # 옵션 — 미지정 시 자동 팔레트 (HSL 균등)
    examples: ["src/main.py"]
    counter_examples: ["docs/generate.py"]
    rules:
      extensions: [".py"]
      filenames: ["main.py"]
      filename_patterns: ["^src_.+\.go$"]
      paths:
        - pattern: "src/"
        - pattern: "lib/"
          exclude_extensions: [".md"]
  - name: "Others"
    rules: {}

fallback_category: "Others"     # categories[].name 중 하나여야 함

rule_meta:
  generated_code_patterns: ["AUTO-GENERATED", "DO NOT EDIT"]

prompts:
  classify:
    system_prompt: |
      너는 보안 감사용 분류기다.
      ...
      {{categories_block}}
      {{response_format}}
    user_prompt_template: |
      {{context_examples}}
      ## 분류 대상
      {{file_list}}
  verify:
    system_prompt: |
      ...{{categories_block}}{{response_format}}
    user_prompt_template: |
      {{batch}}
```

### 18-3. 플레이스홀더

| 키 | 의미 | 자동 부착 |
|----|------|---------|
| `{{categories_block}}` | 카테고리 정의(이름·설명·예시·반례) 자동 포맷팅 | system에 누락 시 끝에 부착 |
| `{{response_format}}` | JSON 응답 포맷 (코드 상수, 변경 금지) | system에 누락 시 끝에 부착 |
| `{{file_list}}` | classify의 분류 대상 배치 | classify user에서만 |
| `{{context_examples}}` | classify의 high-confidence 컨텍스트 | classify user에서만 |
| `{{batch}}` | verify의 검증 대상 배치 | verify user에서만 |

알 수 없는 플레이스홀더는 빈 문자열로 정리되어 LLM에 그대로 새지 않는다.

### 18-4. 카테고리 우선순위와 룰 평탄화

각 카테고리가 자기 룰을 들고 있으므로 매칭 시점에 `_flatten_rules()`로 매처별 dict/list로 변환한다:
- 매처 우선순위는 기존과 동일: filename → filename_pattern → extension → path
- 같은 키가 여러 카테고리에 등장하면 **첫 카테고리가 채택**(setdefault)
- `filename_patterns`/`paths`는 list 순서대로 평가 — 카테고리 순서 보존

### 18-5. fallback_category 정책

- LLM이 카테고리 외의 이름 반환 → `make_fallback_result(file, "알 수 없는 카테고리", fallback)` (LOW + needs-review)
- LLM 응답 파싱 실패 → 배치 전체 fallback (LOW + needs-review)
- `_retry_with_more_context` 후에도 LOW → fallback + needs-review
- API 호출 실패 (재시도 초과) → 배치 전체 fallback

`fallback_category`는 검증에서 필수 키로 강제되며 `categories[].name` 중 하나여야 한다.

### 18-6. 자동 색 팔레트

`color`를 명시 안 한 카테고리는 HSL 균등 분포(채도 55%, 명도 55%)로 자동 부여:
```python
def _auto_color(idx: int, total: int) -> str:
    hue = idx / total
    r, g, b = colorsys.hls_to_rgb(hue, 0.55, 0.55)
    return "#{:02x}{:02x}{:02x}".format(int(r*255), int(g*255), int(b*255))
```
같은 config면 항상 같은 색이 나온다(결정적).

### 18-7. 옛 형식 감지

`_detect_legacy_format(raw)`는 다음 시그니처를 보면 옛 형식으로 판정:
- `categories`가 dict (신: list)
- `rules`가 글로벌 dict로 `extension`/`filename`/`path`/`source_extensions` 보유

감지 시 친절한 에러 메시지 + exit(1):
```
오류: 옛 YAML 형식이 감지되었습니다. 카테고리·룰·프롬프트가 신 형식으로 이전되었습니다.
  감지: categories가 dict 형태입니다 (신 형식: 리스트).
  해결: `python main.py --init-config`로 기본 설정 파일을 생성한 뒤
        categories 리스트와 prompts 섹션을 자기 도메인에 맞게 편집하세요.
```

### 18-8. JSON 출력 변경

```json
{
  "summary": {"Source": {"count": 5, "percentage": 12.5}, ...},
  "category_order": ["Source", "Vendor", ...],   // config 순서, 클라이언트 렌더 안정성
  "category_colors": {"Source": "#4a90e2", "MyCustom": "#auto"},
  "files": [
    {"category": "Source", ...}                  // 카테고리는 문자열
  ]
}
```

기존 sample-output JSON 스키마와의 차이는 `category_order`/`category_colors` 추가뿐이고, 파일 항목의 `category`는 항상 문자열이라 호환 유지.

### 18-9. 회귀 검증

기존 9개 카테고리 default config로 sample-project 분류 시 결과가 리팩터링 이전과 **정확히 동일**해야 한다 (기준 회귀):
```
Source 13 / Vendor 2 / Build 8 / Config 11 / Infra 12 /
Test 4 / Asset 7 / Doc 7 / Others 9
```
sample-project는 73 파일, --skip-llm 모드. 신 형식의 자동 팔레트, fallback_category, 카테고리 우선 매칭이 모두 적용된 상태에서 동일.

또한 한글 카테고리 이름(`백엔드`, `프론트엔드`, `INFRA`, `기타`)으로 sample-project 재실행 시 4개 사용자 정의 카테고리에 정상 분류됨을 수동 검증.
