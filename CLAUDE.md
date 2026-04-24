# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## 1. 프로젝트 개요

**소프트웨어 프로젝트 파일 자동 분류 CLI 프로그램**이다.
임의의 소프트웨어 프로젝트 디렉토리를 입력받아, 모든 파일을 9개 카테고리로 자동 분류하고 HTML/JSON 레포트를 생성한다.

- **카테고리 (9개)**: Source, Vendor, Build, Config, Infra, Test, Asset, Doc, Others
- **상세 설계**: 본 저장소의 `plan.md`가 단일 진실의 원천(Single Source of Truth). 구현 전에 반드시 해당 섹션을 확인한다.
- **현재 상태**: 저장소에는 아직 `plan.md`와 본 파일만 존재한다. 구현은 백지 상태에서 시작하며, 하위 섹션에서 언급하는 모듈/파일들은 모두 `plan.md`에 명세된 **목표 구조**이다.

### 분류 파이프라인 (요약)

```
파일 수집 → 룰 기반 1차 분류 (high/medium/unmatched 3-way 분기)
         → LLM 검증 (medium만) → LLM 분류 (unmatched) → 재시도 → 레포트
```

- 파일명/확장자 매칭 → `high` confidence, 분류 확정
- 경로 매칭 → `medium` confidence, LLM 검증 대상
- 미매칭 → LLM 분류 대상 (low 나오면 재시도 후 Others+needs-review)

---

## 2. 기술 스택

- **언어**: Python 3.10+
- **LLM 프로바이더**: Anthropic / OpenAI / Google Gemini / Ollama (YAML 설정으로 전환)
- **설정 파일**: YAML (`config_default.yaml`)
- **출력**: HTML 레포트 + JSON 원본 + 디버그 로그

---

## 3. 모듈 책임 (목표 구조)

전체 파일 트리는 `plan.md` §1 "디렉토리 구조"를 참고한다. 모듈 간 책임 분할의 **핵심 원칙**은 다음과 같다:

- `config_loader.py`는 YAML → `AppConfig` 변환의 **유일한** 진입점이다. 다른 모듈은 YAML을 직접 읽지 않는다.
- `rule_classifier.py`는 LLM을 호출하지 않는다. 순수 규칙 엔진이다.
- `llm_classifier.py`는 파일시스템을 읽지 않는다. `collector.py`가 준 `FileMetadata`만 소비한다.
- `progress.py`(stdout)와 `logger.py`(stderr + 파일)는 서로의 출력 스트림을 침범하지 않는다 (§5 참고).
- `llm_providers/`는 `BaseLLMProvider`를 구현하는 어댑터 계층이다. 프로바이더별 SDK는 이 디렉토리 밖으로 누출되면 안 된다.
- `main.py`는 오케스트레이션만 담당한다. 분류 로직 금지.

---

## 4. 핵심 데이터 모델 원칙

- `Category`, `Confidence`, `ClassificationMethod`는 모두 `Enum`이다. 문자열 직접 비교 금지.
- `ClassificationMethod`는 전 분류 경로를 커버해야 한다:
  `RULE_EXTENSION`, `RULE_FILENAME`, `RULE_FILENAME_PATTERN`, `RULE_PATH`, `RULE_PATH_VERIFIED`, `LLM_RECLASSIFIED`, `LLM_BATCH`, `LLM_RETRY`.
- 룰 분류기의 반환 타입은 3-튜플이다: `(high_confidence, medium_confidence, unclassified)`.
- `PathRule.exclude_extensions`는 실제 오분류 방지 로직이다 (예: `docs/generate.py`는 Doc이 아니라 LLM으로 위임). 제거하거나 단순화하지 말 것.

---

## 5. 출력/로깅 분리 원칙

- **stdout**: `progress.py`의 실시간 진행 상황만.
- **stderr + 파일**: `logger.py`의 로그 메시지.
- `verbose=False`일 때 콘솔 로그 핸들러 레벨은 `WARNING`이어야 한다 (stdout의 progress 출력과 충돌 방지).
- 파일 로그 포맷: `"%(asctime)s [%(levelname)-5s] %(name)s - %(message)s"` (utf-8).

---

## 6. 에러 처리 원칙

`plan.md` §15 "에러 처리" 표를 따른다. 핵심:

- 설정/환경 오류 (YAML 누락, API 키 없음, SDK 미설치 등) → 안내 메시지 + `exit(1)`.
- 런타임 오류 (API 호출 실패, 응답 파싱 실패, 파일 읽기 실패 등) → 로그 기록 + 해당 단위만 `Others`/`low` + `needs-review` 태그로 마킹하고 **계속 진행**.
- 검증 응답 파싱 실패 시에는 원래 medium 결과를 유지한다 (안전한 fallback).

---

## 7. 개발 규칙 (중요)

### 7-1. 수정 내용을 검증하는 테스트 작성은 필수

- **모든 코드 수정에는 해당 수정을 검증할 수 있는 테스트를 반드시 함께 추가/갱신한다.** 테스트 없는 구현 변경은 완료된 것으로 보지 않는다.
- 새 기능을 추가할 때는 해당 기능의 성공 경로와 주요 실패 경로 모두를 커버하는 테스트를 작성한다.
- 버그 수정 시에는 **먼저 버그를 재현하는 실패 테스트를 작성**하고, 수정 후 그 테스트가 통과하는지 확인한다 (회귀 방지).
- 리팩터링 시에는 기존 동작이 유지되는지 확인할 수 있는 테스트가 통과해야 한다.
- 테스트 프레임워크는 `pytest`를 사용하고, 테스트 파일은 `tests/` 디렉토리에 `test_<모듈명>.py` 형태로 둔다.
- LLM 호출은 `BaseLLMProvider`를 모킹하여 테스트한다 (네트워크 호출 없이 검증 가능해야 함).
- 작업을 마치기 전에 `pytest`를 실행하여 전체 테스트가 통과하는지 반드시 확인한다.

### 7-2. 수정사항은 적절한 커밋 메시지와 함께 커밋

- **모든 수정사항은 적절한 커밋 메시지와 함께 git에 커밋한다.** 여러 변경을 묶어 방치하지 말고 논리 단위로 나누어 커밋한다.
- 커밋 메시지는 Conventional Commits 스타일을 따른다:
  - `feat: <요약>` — 새 기능 추가
  - `fix: <요약>` — 버그 수정
  - `refactor: <요약>` — 동작 변경 없는 리팩터링
  - `test: <요약>` — 테스트 추가/수정
  - `docs: <요약>` — 문서 변경
  - `chore: <요약>` — 빌드/설정/의존성 등
- 제목 줄은 50자 이내, 한국어 또는 영어 모두 허용. 본문에는 **왜** 변경했는지(의도/배경)를 적는다. "무엇을"은 diff를 보면 알 수 있으므로 장황하게 나열하지 않는다.
- 기능 추가/수정 커밋은 그 변경을 검증하는 테스트를 같은 커밋에 포함한다 (§7-1과 연계).
- 사용자가 명시적으로 요청하기 전에는 `git push`, `git reset --hard`, force push 등 파괴적·외부 영향 명령을 실행하지 않는다.

### 7-3. 프로바이더 추가 규약

새 LLM 프로바이더 추가는 **3개 파일 수정만으로** 가능해야 한다: `llm_providers/<name>_provider.py` 신규, `llm_providers/__init__.py` 레지스트리 등록, `config_default.yaml`에 기본값 추가. 다른 모듈(특히 `llm_classifier.py`, `main.py`, `reporter.py`)을 건드려야 한다면 추상화가 깨진 것이므로 재설계한다.

---

## 8. 자주 쓰는 명령

아래 명령들은 `main.py` 구현 후 사용 가능한 **목표 인터페이스**이다 (plan.md §12, §14 기반).

```bash
# 기본 설정 파일 생성 (config_default.yaml → ./file-classifier.yaml 복사)
python main.py --init-config

# 분류 실행 (기본)
python main.py /path/to/project

# 경로 기반 medium 분류의 LLM 검증만 건너뛰기 (비용 절감)
python main.py /path/to/project --skip-verify

# 룰 기반만 실행 (LLM 호출 없음)
python main.py /path/to/project --skip-llm

# 프로바이더/모델 오버라이드
python main.py /path/to/project --provider ollama --verbose

# 테스트 (pytest)
pytest                                     # 전체
pytest tests/test_rule_classifier.py       # 모듈 단위
pytest tests/test_rule_classifier.py::test_classify_by_filename  # 단일 테스트
pytest -k "exclude_extensions"             # 키워드로 필터
pytest -v -s                               # 상세 출력 + print 표시
```

---

## 9. 참고 문서

- `plan.md` — 전체 설계 문서. 각 모듈의 함수 시그니처, YAML 스키마, 에러 처리 표, 프롬프트 구조 등은 모두 여기에 있다. 구현 방향이 불확실하면 먼저 이 문서를 확인한다.
