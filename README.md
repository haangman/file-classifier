# 파일 자동 분류기 (File Classifier)

소프트웨어 프로젝트의 모든 파일을 9개 카테고리로 자동 분류하고 HTML/JSON 레포트를 생성하는 Python CLI 도구.

## 카테고리

| 카테고리 | 설명 |
|---------|------|
| **Source** | 자체 개발 소스코드 (자동 생성 코드 포함) |
| **Vendor** | 외부 의존성 (서드파티 라이브러리·프레임워크) |
| **Build** | 빌드 설정·스크립트 (산출물은 Others) |
| **Config** | 도구·환경 설정 (린터, Git, 에디터 등) |
| **Infra** | 인프라·배포 (CI/CD, 컨테이너, IaC) |
| **Test** | 자체 테스트 코드 |
| **Asset** | 이미지·폰트·번역 파일·정적 데이터 |
| **Doc** | 문서 (README, API 문서 등) |
| **Others** | 그 외 (IDE 설정, 로그, 락 파일, 라이선스) |

## 동작 방식

```
파일 수집 → 룰 기반 1차 분류 (high/medium/unmatched 3-way)
         → LLM 검증 (medium만) → LLM 분류 (unmatched)
         → 재시도 → 레포트
```

- **파일명/확장자/파일명 패턴 매칭** → `high` 확신, 분류 확정
- **경로 패턴 매칭** → `medium` 확신, LLM이 재확인 (오분류 방지)
- **미매칭** → LLM이 분류. `low`면 확장 프리뷰로 재시도, 그래도 실패하면 `Others`+`needs-review` 태그

## 설치

Python 3.10 이상 필요.

```bash
pip install -r requirements.txt
```

### 실행 모드 선택

분류기는 두 과금 모델 중 하나로 동작한다. 둘 다 같은 파이프라인·CLI를 사용하며 `--provider` 인자 하나로 전환된다.

**Mode A — LLM API (종량제)**

사용할 프로바이더의 SDK를 설치하고 API 키를 환경변수로 설정한다.

```bash
pip install anthropic                # anthropic 프로바이더
pip install openai                   # openai 프로바이더
pip install google-generativeai      # gemini 프로바이더
# ollama 프로바이더는 requests만 쓰므로 추가 설치 불필요

export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
export GEMINI_API_KEY=...
```

**Mode B — Claude CLI (Max/Pro 구독 정액제)** ⭐

Anthropic API 비용 없이 기존 Claude 구독으로 돌린다. Node.js Claude Code CLI 설치 후 OAuth 로그인:

```bash
npm install -g @anthropic-ai/claude-code   # Claude Code CLI
claude login                                # 구독 OAuth (한 번)
# CI 환경에서는: claude setup-token → export CLAUDE_CODE_OAUTH_TOKEN=...
```

API 키는 필요 없다. 분류기는 OAuth 세션을 재사용하여 `claude -p` 서브프로세스로 호출한다.

## 사용법

```bash
# 1. 기본 설정 파일 생성 (CWD에 file-classifier.yaml)
python main.py --init-config

# 2. 프로젝트 분류 (기본 프로바이더 = anthropic API)
python main.py /path/to/project

# 구독 요금제로 돌리기 (API 키 불필요)
python main.py /path/to/project --provider claude_cli

# 주요 옵션
python main.py /path/to/project --skip-verify      # LLM 검증 건너뛰기 (비용 절감)
python main.py /path/to/project --skip-llm         # 룰 기반만 (오프라인)
python main.py /path/to/project --provider ollama  # 로컬 Ollama 사용
python main.py /path/to/project --verbose          # 배치별 상세 정보
python main.py /path/to/project -c ./custom.yaml   # 커스텀 설정
python main.py /path/to/project -o ./my-report     # 출력 디렉토리 지정
```

설정 파일 탐색 순서: `CWD/file-classifier.yaml` → `CWD/file-classifier.yml` → 프로그램 디렉토리의 `config_default.yaml`.

## 출력

기본 출력 디렉토리는 `./classification-output/`:

- `classification-result.json` — 전체 원본 데이터 (파일별 카테고리, 방법, 사유, 태그)
- `classification-report.html` — **인터랙티브 트리 탐색기**. 폴더 트리 뷰 + 카테고리 칩 토글(on/off로 트리·배지 동기 필터) + 폴더당 카테고리별 색 원 배지 + 파일 클릭 시 우측 상세 패널. **트리/상세 패널 사이 splitter를 마우스로 드래그**하여 폭 조절(브라우저 localStorage에 저장). **5000+ 파일 데이터셋도 부드럽게 동작** — 펼쳐진 폴더만 DOM 렌더(lazy), 노드별 이벤트 리스너 없음(단일 위임). 외부 의존성 없는 단일 정적 파일이라 그대로 더블클릭/오프라인에서 열린다.
- `classification-debug.log` — 분류 판단 전체 로그 (회전 파일)

## 프로바이더 추가

1. `llm_providers/<name>_provider.py` 작성 — `BaseLLMProvider` 상속, `chat()` + `provider_name` 구현.
2. `llm_providers/__init__.py`의 `PROVIDER_REGISTRY`에 등록.
3. `config_default.yaml`의 `llm.provider_defaults`에 기본값 추가.

다른 모듈 수정 불필요.

## 개발

```bash
pytest                                           # 전체 테스트
pytest tests/test_rule_classifier.py             # 모듈 단위
pytest tests/test_rule_classifier.py::TestMatchOrder::test_filename_exact_match_is_high
pytest -k "exclude_extensions"                   # 키워드 필터
pytest -v                                        # 상세 출력
```

설계 문서는 [`plan.md`](plan.md), Claude Code 작업 가이드는 [`CLAUDE.md`](CLAUDE.md) 참고.

## 디렉토리 구조

```
.
├── main.py                    CLI 엔트리포인트
├── config_loader.py           YAML 로더 + 검증
├── config_default.yaml        기본 설정 템플릿
├── collector.py               파일 메타데이터 수집
├── rule_classifier.py         룰 기반 1차 분류기
├── llm_classifier.py          LLM 검증 + 분류
├── llm_providers/             프로바이더 어댑터
├── progress.py                실시간 진행 상황 (stdout)
├── logger.py                  로깅 (stderr + 파일)
├── reporter.py                HTML/JSON 레포트
├── models.py                  데이터 모델
├── tests/                     pytest 테스트
├── requirements.txt
└── plan.md                    설계 문서 (SSOT)
```
