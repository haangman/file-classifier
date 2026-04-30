# 파일 자동 분류기 (File Classifier)

소프트웨어 프로젝트의 모든 파일을 **사용자가 정의한 카테고리**로 자동 분류하고, **인터랙티브 HTML 레포트**를 생성하는 Python CLI 도구.

- **범용 분류기** — 카테고리 이름·설명·룰·LLM 프롬프트까지 YAML로 자유롭게 정의. 9개 기본 카테고리(Source/Vendor/Build/Config/Infra/Test/Asset/Doc/Others)는 출발점일 뿐.
- **하이브리드 파이프라인** — 룰 기반 1차 분류(빠르고 무료) + LLM 검증·분류(애매한 것만, 비용 최소화).
- **5개 LLM 프로바이더 지원** — Anthropic / OpenAI / Gemini / Ollama / Claude CLI(구독).
- **Git history 기반 공통부·가변부 분리** — 같은 카테고리 안에서 자주 바뀌는 파일과 안정적인 파일을 구분. HTML 슬라이더로 기준(N일·K커밋수) 실시간 조절.
- **단일 정적 HTML 레포트** — 5,000+ 파일도 부드럽게 동작하는 lazy 트리, 카테고리×공/가변부 칩 토글, 드래그형 splitter, localStorage 상태 보존.

---

## 목차

- [빠른 시작](#빠른-시작)
- [동작 원리](#동작-원리)
- [설치](#설치)
- [LLM 프로바이더 선택](#llm-프로바이더-선택)
- [사용법 (CLI)](#사용법-cli)
- [출력](#출력)
- [HTML 레포트 사용법](#html-레포트-사용법)
- [설정 파일 가이드](#설정-파일-가이드)
- [Git history 분석 (공통부·가변부)](#git-history-분석-공통부가변부)
- [프로바이더 추가](#프로바이더-추가)
- [개발·테스트](#개발테스트)
- [디렉토리 구조](#디렉토리-구조)
- [트러블슈팅](#트러블슈팅)

---

## 빠른 시작

```bash
# 1. 의존성 설치
pip install -r requirements.txt
pip install anthropic                       # 사용할 프로바이더 SDK

# 2. API 키 설정 (또는 Claude CLI 구독 사용 시 생략)
export ANTHROPIC_API_KEY=sk-ant-...

# 3. 설정 파일을 작업 디렉토리에 복사 (선택 — 기본값으로 바로 실행해도 됨)
python main.py --init-config

# 4. 분류 실행
python main.py /path/to/your/project

# 5. 결과 열기
open ./classification-output/classification-report.html
```

---

## 동작 원리

```
파일 수집 ─▶ Git history 분석(선택) ─▶ 룰 기반 1차 분류 ─▶ LLM 검증(medium만) ─▶ LLM 분류(unmatched) ─▶ 재시도 ─▶ 레포트
```

**3-way 룰 분기**:

| 매칭 단서 | 결과 | 처리 |
|---|---|---|
| 파일명 / 확장자 / 파일명 패턴 | `high` | 분류 확정 (LLM 호출 안 함) |
| 경로 패턴 | `medium` | LLM이 재확인 (오분류 방지) |
| 미매칭 | unclassified | LLM이 분류. `low`면 확장 프리뷰로 재시도, 그래도 실패하면 fallback 카테고리 + `needs-review` 태그 |

**카테고리 우선순위** = `categories:` 리스트의 **선언 순서**. 한 파일이 여러 카테고리에 매칭되면 먼저 정의된 카테고리가 채택된다.

**LLM 호출 최적화**: high는 호출하지 않고, medium은 검증만, unclassified는 분류한다. `--skip-verify`로 검증 단계를, `--skip-llm`으로 LLM 전체를 끌 수 있다.

---

## 설치

**필수**: Python 3.10 이상.

```bash
git clone <repo-url>
cd NEW_CORA
pip install -r requirements.txt
```

`requirements.txt`는 `pyyaml`과 `requests`만 포함한다. LLM 프로바이더 SDK는 사용하는 것만 추가 설치한다 (아래 참조).

---

## LLM 프로바이더 선택

분류기는 **API 종량제**와 **구독 정액제** 두 가지 과금 모델을 같은 CLI로 지원한다. `--provider` 인자 또는 YAML의 `llm.provider`로 전환된다.

### Mode A — LLM API (종량제)

| 프로바이더 | SDK | 환경 변수 | 기본 모델 |
|---|---|---|---|
| `anthropic` | `pip install anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-4-20250514` |
| `openai` | `pip install openai` | `OPENAI_API_KEY` | `gpt-4o` |
| `gemini` | `pip install google-generativeai` | `GEMINI_API_KEY` | `gemini-2.5-flash` |
| `ollama` | (requests만 사용) | (불필요) | `llama3.1:8b` (`http://localhost:11434`) |

```bash
pip install anthropic
export ANTHROPIC_API_KEY=sk-ant-...
python main.py /path/to/project --provider anthropic
```

### Mode B — Claude CLI (Max/Pro 구독 정액제) ⭐

Anthropic API 비용 없이 기존 Claude 구독으로 돌린다. Node.js Claude Code CLI 설치 후 OAuth 로그인:

```bash
npm install -g @anthropic-ai/claude-code     # Claude Code CLI
claude login                                  # 구독 OAuth (한 번)

# CI 환경에서는 비대화 토큰 사용:
claude setup-token
export CLAUDE_CODE_OAUTH_TOKEN=...
```

API 키는 필요 없다. 분류기는 OAuth 세션을 재사용해 `claude -p` 서브프로세스로 호출한다.

```bash
python main.py /path/to/project --provider claude_cli
```

---

## 사용법 (CLI)

### 기본 명령

```bash
python main.py [PROJECT_ROOT] [OPTIONS]
```

### 옵션 전체

| 옵션 | 의미 |
|---|---|
| `PROJECT_ROOT` | 분류할 프로젝트 루트 경로 (위치 인자) |
| `-c, --config PATH` | YAML 설정 파일 경로 (탐색 순서는 아래 참조) |
| `-o, --output DIR` | 출력 디렉토리 (기본 `./classification-output`) |
| `--init-config` | 기본 설정 파일을 CWD에 `file-classifier.yaml`로 복사하고 종료 |
| `--provider NAME` | LLM 프로바이더 (`anthropic`/`openai`/`gemini`/`ollama`/`claude_cli`) |
| `--model NAME` | 모델명 오버라이드 |
| `--api-key KEY` | API 키 오버라이드 (보통 환경변수 권장) |
| `--base-url URL` | 커스텀 API 엔드포인트 (Azure OpenAI, 원격 Ollama 등) |
| `--batch-size N` | 한 번 LLM 호출에 보낼 파일 수 |
| `--skip-llm` | LLM 호출 전부 건너뛰기 (룰 기반만, 오프라인) |
| `--skip-verify` | medium 분류의 LLM 검증만 건너뛰기 (비용 절감) |
| `--include-ignored` | `node_modules`, `.git` 등 무시 디렉토리도 포함 |
| `--skip-git` | git history 분석 단계 건너뛰기 |
| `--git-window-days N` | HTML 슬라이더 N(최근 일수) 초기값 오버라이드 |
| `--git-commit-threshold K` | HTML 슬라이더 K(기준 커밋수) 초기값 오버라이드 |
| `--verbose` | 배치별 상세 정보, 디버그 정보까지 출력 |
| `-h, --help` | 도움말 |

### 사용 예시

```bash
# 1. 가장 단순한 실행 (Anthropic API, 기본 설정)
python main.py /path/to/project

# 2. 구독 요금제로 (API 키 불필요)
python main.py /path/to/project --provider claude_cli

# 3. 비용 절감 — 경로 분류는 LLM 검증 없이 그대로 신뢰
python main.py /path/to/project --skip-verify

# 4. 완전 오프라인 — LLM 호출 없음 (미매칭은 모두 fallback 카테고리)
python main.py /path/to/project --skip-llm

# 5. 로컬 Ollama 사용
python main.py /path/to/project --provider ollama --model qwen2.5-coder:7b

# 6. 커스텀 설정 + 출력 위치
python main.py /path/to/project -c ./my-config.yaml -o ./reports/q2-audit

# 7. Git 분석 켜고 슬라이더 초기값 지정 (90일 / 10커밋)
python main.py /path/to/project --git-window-days 90 --git-commit-threshold 10

# 8. 회사 사내 Azure OpenAI
python main.py /path/to/project \
    --provider openai \
    --base-url https://my-azure.openai.azure.com/v1 \
    --model gpt-4o

# 9. 디버깅 — 상세 모드
python main.py /path/to/project --verbose
```

### 설정 파일 탐색 순서

`-c` 미지정 시:

1. `<CWD>/file-classifier.yaml`
2. `<CWD>/file-classifier.yml`
3. 프로그램 디렉토리의 `config_default.yaml`

---

## 출력

기본 출력 디렉토리는 `./classification-output/`:

| 파일 | 설명 |
|---|---|
| `classification-result.json` | 전체 원본 데이터. 파일별 카테고리·confidence·method·reason·tags·git 커밋 등. 후속 도구의 입력으로 쓰기 좋음. |
| `classification-report.html` | **인터랙티브 트리 탐색기**. 외부 의존성 없는 단일 정적 파일 — 그대로 더블클릭/오프라인에서 열림. |
| `classification-debug.log` | 분류 판단 전체 로그. 회전 파일(기본 10MB×3). 어떤 룰이 어떤 파일을 어떤 사유로 분류했는지 추적. |

---

## HTML 레포트 사용법

`classification-report.html`을 브라우저로 열면:

### 좌측 — 폴더 트리 탐색기

- 폴더는 클릭으로 펼침/접기. **5,000+ 파일도 부드럽게** 동작하도록 펼쳐진 폴더만 DOM 렌더(lazy)이며 노드별 이벤트 리스너 없이 단일 위임을 사용한다.
- 폴더 옆 **카테고리별 색 원 배지** — 그 폴더 아래 파일이 어떤 카테고리에 얼마나 분포하는지 한눈에.
- 파일을 클릭하면 우측 상세 패널이 열린다.
- 트리/상세 패널 사이 **splitter를 마우스로 드래그**해 폭 조절. 위치는 브라우저 localStorage에 저장.

### 상단 — 필터 칩 (직교 필터)

- **카테고리 칩**: 각 카테고리별 on/off. 끄면 트리·배지·카운트가 즉시 갱신.
- **공통부 / 가변부 / git-미분류 칩**: git 분석을 켰을 때 표시되는 두 번째 축. 카테고리 ON 상태 기준으로 카운트가 계산된다.
- 두 축은 **AND**로 결합 — `Source` ON × `가변부` ON이면 "Source 카테고리이면서 가변부인 파일"만 보임.

### 상단 — Git 슬라이더 (git_analysis 활성 시)

- **최근 N일** (1~365): 윈도우 크기. 슬라이더와 숫자 입력이 동기화.
- **기준 커밋수 K** (1~50): 윈도우 안 커밋 수가 K 미만이면 공통부, 이상이면 가변부.
- 슬라이더를 움직이면 **100ms 디바운스 후 실시간 재계산** — 모든 파일의 partition이 즉시 갱신, 트리 카운트·대시보드·상세 패널까지 반영. 서버 호출 없음(분석 시점에 한 번 수집된 history가 JSON에 임베드).

### 우측 — 파일 상세 패널

- 카테고리·confidence·method·reason·tags·크기·바이너리 여부.
- **모든 git 커밋** (해시·날짜·작성자·subject) 시간순. 현재 슬라이더 윈도우 안 커밋은 강조, 그 밖은 회색.
- rename history (이전 경로) 표시.
- 파일 프리뷰(처음 N줄).

### 상태 보존

슬라이더 값, 칩 on/off 상태, splitter 위치는 **localStorage**에 저장 — 새로고침해도 그대로.

---

## 설정 파일 가이드

`config_default.yaml`이 모든 옵션의 단일 진실의 원천. 카테고리·룰·프롬프트가 모두 여기에 있다. 자기 도메인에 맞게 자유롭게 편집하라.

### 1. LLM 프로바이더 (`llm:`)

```yaml
llm:
  provider: "anthropic"             # 사용할 프로바이더
  model: null                       # null이면 provider_defaults의 기본 모델
  api_key: null                     # null이면 환경변수에서 읽음
  base_url: null                    # 커스텀 엔드포인트
  temperature: 0.0                  # 분류 일관성을 위해 0 권장
  max_tokens: 4096
  batch_size: null                  # null이면 provider_defaults 기본
  retry_batch_size: null
  max_retries: 3                    # API 실패 시 재시도 횟수
  retry_base_delay: 1.0             # 지수 백오프 기본 대기(초)

  provider_defaults:                # 각 프로바이더별 기본값
    anthropic: { model: "claude-sonnet-4-20250514", api_key_env: "ANTHROPIC_API_KEY", batch_size: 30, retry_batch_size: 10 }
    openai:    { model: "gpt-4o",                   api_key_env: "OPENAI_API_KEY",    batch_size: 30, retry_batch_size: 10 }
    gemini:    { model: "gemini-2.5-flash",         api_key_env: "GEMINI_API_KEY",    batch_size: 30, retry_batch_size: 10 }
    ollama:    { model: "llama3.1:8b",              base_url: "http://localhost:11434", batch_size: 10, retry_batch_size: 5 }
    claude_cli: { model: "claude-sonnet-4-5",       batch_size: 20, retry_batch_size: 10 }
```

### 2. 파일 수집 (`collector:`)

```yaml
collector:
  preview_lines: 30                 # LLM에 보낼 프리뷰 줄 수
  binary_check_bytes: 8192          # 바이너리 판별 샘플 크기
  max_file_size_for_preview: 1000000  # 1MB 초과 시 프리뷰 생략
  ignore_directories:               # 수집 제외 디렉토리
    - ".git"
    - "node_modules"
    - "__pycache__"
    # ...
  skip_ignored_directories: true    # --include-ignored로 false 강제 가능
```

### 3. 카테고리 (`categories:` — 가장 중요)

각 카테고리는 자기 룰·예시·반례를 들고 있다. **선언 순서가 매칭 우선순위**.

```yaml
categories:
  - name: "Source"
    description: |
      자체 개발한 애플리케이션·라이브러리의 핵심 로직 코드. ...
      외부 라이브러리(Vendor), 빌드/생성 스크립트 자체(Build), 테스트 코드(Test) 제외.
    color: "#4a90e2"                # 옵션 — 미지정 시 HSL 자동 팔레트
    examples:                       # LLM 프롬프트에 자동 주입
      - "src/main.py"
      - "internal/server/handler.go"
      - "lib/parser/lexer.cpp"
    counter_examples:               # 흔한 오분류 케이스 (LLM 프롬프트에 주입)
      - "vendor/lodash/index.js"    # → Vendor
      - "tests/test_main.py"        # → Test
    rules:
      extensions: [".rs", ".kt"]    # 확장자 정확 매칭 → high
      filenames: ["main.py"]        # 파일명 정확 매칭 → high
      filename_patterns:            # 파일명 정규식 → high
        - "^.*_handler\\.py$"
      paths:                        # 경로 prefix 매칭 → medium (LLM 검증 대상)
        - pattern: "src/"
        - pattern: "lib/"
        - pattern: "infra/"
          exclude_extensions: [".py", ".js"]   # 이 확장자는 매칭 제외
```

**룰 매칭 우선순위** (한 카테고리 안에서):
1. extensions / filenames / filename_patterns → `high`
2. paths → `medium`

**카테고리 간 우선순위**: `categories:` 선언 순서. 첫 매칭이 채택된다.

### 4. fallback 카테고리

```yaml
fallback_category: "Others"         # categories[].name 중 하나여야 함
```

LLM이 알 수 없는 카테고리를 반환하거나 분류 실패 시 대피처. `--skip-llm`이거나 LLM 응답 파싱 실패 시에도 여기로.

### 5. LLM 프롬프트 (`prompts:`)

자유롭게 편집 가능. 다음 플레이스홀더는 시스템이 자동 치환한다:

| 플레이스홀더 | 위치 | 용도 |
|---|---|---|
| `{{categories_block}}` | classify/verify system | 카테고리 정의 블록(이름·설명·예시·반례) 자동 생성 |
| `{{response_format}}` | classify/verify system | JSON 응답 포맷 명세 (코드 보호용 — 누락 시 자동 부착) |
| `{{file_list}}` | classify user | 분류 대상 파일 목록 |
| `{{context_examples}}` | classify user | 이미 분류된 파일 컨텍스트 |
| `{{batch}}` | verify user | 검증 대상 배치 |

```yaml
prompts:
  classify:
    system_prompt: |
      너는 우리 회사 모노레포 파일 분류기다.
      {{categories_block}}
      ## 우리 도메인의 특수 규칙
      - apps/customer-portal/ 안의 .ts는 항상 Frontend 카테고리.
      - libs/protobuf/gen/ 아래 코드는 자동 생성물이지만 우리 코드이므로 Source.
      {{response_format}}
    user_prompt_template: |
      {{context_examples}}
      ## 분류 대상
      {{file_list}}
  verify:
    system_prompt: |
      ...{{categories_block}}...{{response_format}}
    user_prompt_template: |
      {{batch}}
```

`{{response_format}}`을 system_prompt에서 빼도 시스템이 끝에 자동 부착한다 — JSON 응답 포맷이 항상 보호된다.

### 6. 룰 메타 (`rule_meta:`)

```yaml
rule_meta:
  generated_code_patterns:          # 파일 상단 10줄에서 검사 → "generated" 태그 부착
    - "AUTO-GENERATED"
    - "DO NOT EDIT"
    - "@generated"
    - "// Code generated"
```

### 7. 출력·로깅

```yaml
output:
  directory: "./classification-output"
  json_filename: "classification-result.json"
  html_filename: "classification-report.html"
  log_filename: "classification-debug.log"

logging:
  console_level: "INFO"
  file_level: "DEBUG"
  max_file_size: 10485760           # 10MB
  backup_count: 3                   # 회전 파일 개수
```

### 사용자 정의 카테고리 예시 (한국어)

```yaml
categories:
  - name: "백엔드"
    description: "API·서버 로직"
    examples: ["api/server/main.go", "src/handlers/user.py"]
    rules:
      paths: [{pattern: "api/"}, {pattern: "server/"}]
  - name: "프론트엔드"
    description: "웹 UI 코드"
    examples: ["web/src/App.tsx", "frontend/components/Header.vue"]
    rules:
      paths: [{pattern: "web/"}, {pattern: "frontend/"}]
  - name: "INFRA"
    description: "배포·인프라"
    rules:
      filenames: ["Dockerfile", "docker-compose.yml"]
      paths: [{pattern: ".github/workflows/"}, {pattern: "k8s/"}]
  - name: "기타"
    description: "위 어디에도 속하지 않음"
    rules: {}

fallback_category: "기타"
```

---

## Git history 분석 (공통부·가변부)

같은 카테고리 안에서도 자주 바뀌는 파일(가변부)과 안정적인 파일(공통부)을 구분해 보여준다.

### 정의

- **공통부(commons)**: 최근 N일 안에서 커밋 수 < K. 안정적·잘 안 바뀜.
- **가변부(variants)**: 최근 N일 안에서 커밋 수 ≥ K. 자주 변경됨.
- **git-미분류**: 매핑이 없거나 git에 트래킹되지 않는 파일.

N과 K는 HTML 슬라이더로 **실시간 조절** — 분석 시점에 한 번 수집된 history가 JSON에 임베드되어 있어 서버 재호출 없이 클라이언트가 partition을 즉시 재계산한다.

### 활성화

```yaml
git_analysis:
  enabled: true                     # repos가 비어 있으면 자동 비활성
  repos:
    - path: "."                     # 프로젝트 루트 기준 상대경로
      repo_root: "."                # .git 디렉토리 위치
      branch: null                  # null = 현재 HEAD
    - path: "frontend/"             # 모노레포의 서브트리도 가능
      repo_root: "frontend/"
      branch: "main"
  collection_window_days: 365       # 서버에서 수집할 최대 윈도우 (슬라이더 max)
  default_window_days: 30           # 슬라이더 N 초기값
  default_commit_threshold: 5       # 슬라이더 K 초기값
  max_commits_per_file: 500         # 페이로드 안전장치
  no_merges: true                   # 머지 커밋 제외
  first_parent: false               # main의 first-parent만 (선택)
  per_repo_timeout_seconds: 60
  parallel_workers: 4               # repo별 병렬도
```

### Fallback 정책 (실패해도 분류는 항상 성공)

| 상황 | 처리 |
|---|---|
| `git` 명령 없음 | 모든 파일 git-미분류, `git_unavailable=true` 표시 |
| `repo_root`에 `.git` 없음 | 해당 repo의 파일들만 git-미분류 + warning |
| `git log` 타임아웃 | 해당 repo만 git-미분류 + warning |
| Shallow clone | warning 표시(분석은 진행) |
| `--skip-git` | 단계 자체 스킵, 슬라이더 섹션 비표시 |

분류 자체는 **항상 성공**한다. git 분석 실패는 HTML에 warning만 남기고 조용히 fallback.

---

## 프로바이더 추가

새 LLM 프로바이더는 **3개 파일 수정만으로** 추가된다 (CLAUDE.md §7-3):

1. **`llm_providers/<name>_provider.py`** — `BaseLLMProvider` 상속, `chat()`과 `provider_name` 구현.
2. **`llm_providers/__init__.py`** — `PROVIDER_REGISTRY`에 등록.
3. **`config_default.yaml`** — `llm.provider_defaults.<name>`에 기본값 추가.

다른 모듈(특히 `llm_classifier.py`, `main.py`, `reporter.py`)은 수정 불필요. 자세한 구조는 [`llm_providers/AGENT.md`](llm_providers/AGENT.md) 참고.

---

## 개발·테스트

```bash
pytest                                                  # 전체 (300+ 테스트)
pytest tests/test_rule_classifier.py                    # 모듈 단위
pytest tests/test_rule_classifier.py::TestMatchOrder    # 클래스 단위
pytest -k "exclude_extensions"                          # 키워드 필터
pytest -v -s                                            # 상세 출력 + print 표시
pytest tests/llm_providers/                             # 프로바이더만
```

LLM 호출은 모두 `BaseLLMProvider`를 모킹해 테스트 — 네트워크 호출 없이 검증.

설계 문서는 [`plan.md`](plan.md), Claude Code 작업 가이드는 [`CLAUDE.md`](CLAUDE.md), 모듈별 상세는 [`AGENT.md`](AGENT.md) 참고.

---

## 디렉토리 구조

```
.
├── main.py                    CLI 엔트리포인트, 파이프라인 오케스트레이션
├── config_loader.py           YAML 로더 + 검증 (단일 진입점)
├── config_default.yaml        기본 설정 템플릿 (9개 기본 카테고리 + 프롬프트)
├── collector.py               파일 메타데이터 수집 (경로·확장자·프리뷰·바이너리)
├── rule_classifier.py         룰 기반 1차 분류기 (LLM 미사용, 순수 규칙)
├── llm_classifier.py          LLM 검증(medium) + 분류(unmatched) + 재시도
├── llm_providers/             프로바이더 어댑터 (anthropic/openai/gemini/ollama/claude_cli)
├── git_analyzer.py            Git history 수집 → 공통부·가변부 분리
├── reporter.py                HTML/JSON 레포트 생성 (단일 정적 HTML)
├── progress.py                실시간 진행 상황 출력 (stdout)
├── logger.py                  로깅 (stderr + 회전 파일)
├── models.py                  공유 데이터 모델 (CategorySpec, FileMetadata 등)
├── tests/                     pytest 테스트 (300+개)
├── requirements.txt           pyyaml, requests
├── plan.md                    설계 문서 (Single Source of Truth)
├── CLAUDE.md                  Claude Code 작업 가이드
├── AGENT.md                   모듈별 상세 기술 문서
└── README.md                  본 문서
```

---

## 트러블슈팅

| 증상 | 원인·해결 |
|---|---|
| `ModuleNotFoundError: anthropic` | `pip install anthropic` (사용 프로바이더 SDK 미설치) |
| `오류: ANTHROPIC_API_KEY 환경변수 필요` | `export ANTHROPIC_API_KEY=...` 또는 YAML `llm.api_key` 설정 |
| `claude: command not found` | `npm install -g @anthropic-ai/claude-code` 후 `claude login` |
| LLM이 알 수 없는 카테고리 반환 | 자동으로 `fallback_category`로 격하 + `needs-review` 태그. 로그에서 추적 가능 |
| HTML 슬라이더가 안 보임 | `git_analysis.repos`가 비었거나 `--skip-git`. YAML 활성화 확인 |
| Git 분석은 됐는데 모두 git-미분류 | `repo_root`/`path` 매핑 경로 확인. shallow clone이거나 `.git` 누락 가능 |
| 콘솔 출력 깨짐(Windows) | `main.py`가 자동으로 stdout을 UTF-8로 reconfigure. 그래도 깨지면 `chcp 65001` |
| 5,000개 넘는 파일에서 HTML이 무거움 | lazy 트리로 동작하므로 보통 OK. 그래도 느리면 `--include-ignored`을 빼고 `ignore_directories` 보강 |
| `categories:` 선언 순서가 결과를 바꿈 | 의도된 동작 — 우선순위 = 선언 순서. 더 구체적인 카테고리를 먼저 |

문제가 지속되면 `--verbose`로 실행 후 `classification-debug.log`를 확인.
