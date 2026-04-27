# AGENT.md (프로젝트 루트)

이 파일은 루트 디렉토리의 모든 파일에 대한 상세 기술 문서이다. 하위 폴더는 각자의 `AGENT.md`를 참고한다:

- [`llm_providers/AGENT.md`](llm_providers/AGENT.md) — LLM 프로바이더 어댑터 (4개 API + 1개 CLI)
- [`tests/AGENT.md`](tests/AGENT.md) — pytest 테스트
- [`tests/llm_providers/AGENT.md`](tests/llm_providers/AGENT.md) — 프로바이더별 테스트

## 두 가지 실행 모드

분류기는 같은 파이프라인으로 두 과금 모델을 지원한다:

- **API 종량제** — `--provider anthropic|openai|gemini|ollama`. API 키 환경변수 필요.
- **구독 정액제** — `--provider claude_cli`. Claude Max/Pro 구독 로그인(`claude login`) 세션을 재사용. API 키 불필요.

선택은 CLI 인자 또는 YAML(`llm.provider`) 설정으로만 이루어지며 상위 파이프라인(수집/룰/검증/분류/레포트)은 프로바이더 종류를 모른다.

---

## 목차

- [핵심 모듈](#핵심-모듈)
  - [`models.py`](#modelspy)
  - [`config_loader.py`](#config_loaderpy)
  - [`config_default.yaml`](#config_defaultyaml)
  - [`logger.py`](#loggerpy)
  - [`progress.py`](#progresspy)
  - [`collector.py`](#collectorpy)
  - [`rule_classifier.py`](#rule_classifierpy)
  - [`llm_classifier.py`](#llm_classifierpy)
  - [`reporter.py`](#reporterpy)
  - [`main.py`](#mainpy)
- [설정·메타 파일](#설정메타-파일)
  - [`requirements.txt`](#requirementstxt)
  - [`conftest.py`](#conftestpy)
  - [`.gitignore`](#gitignore)
- [문서](#문서)
  - [`plan.md`](#planmd)
  - [`README.md`](#readmemd)
  - [`CLAUDE.md`](#claudemd)

---

## 핵심 모듈

모듈 의존 그래프:

```
main.py ──┬→ config_loader.py ──→ models.py
          ├→ logger.py
          ├→ progress.py  ──────→ models.py
          ├→ collector.py ──────→ models.py, progress.py, config_loader.py
          ├→ rule_classifier.py → models.py, progress.py, config_loader.py
          ├→ llm_classifier.py ─→ models.py, progress.py, config_loader.py, llm_providers/
          ├→ reporter.py  ──────→ models.py, progress.py, config_loader.py
          └→ llm_providers/ ────→ models.py
```

### `models.py`

**역할**: 전 모듈이 공유하는 데이터 타입 정의. `plan.md` §3에 대응.

**정의된 타입**:
| 타입 | 종류 | 설명 |
|------|------|------|
| `Category` | Enum | 9개 카테고리 (Source/Vendor/Build/Config/Infra/Test/Asset/Doc/Others). `from_string()` 팩토리가 잘못된 문자열이면 유효 목록 포함 ValueError. |
| `Confidence` | Enum | `high`/`medium`/`low`. |
| `ClassificationMethod` | Enum | 8개 방법(`rule:extension`, `rule:filename`, `rule:filename_pattern`, `rule:path`, `rule:path+llm`, `llm:reclassified`, `llm:batch`, `llm:retry`). 전 분류 경로를 빠짐없이 커버해야 한다 (CLAUDE.md §4). |
| `FileMetadata` | dataclass | `path`(POSIX 슬래시 상대경로), `filename`, `extension`(소문자·dot 포함), `size_bytes`, `preview_lines`, `directory`, `is_binary`. |
| `ClassificationResult` | dataclass | `file`, `category`, `confidence`, `method`, `reason`, `tags`(default_factory=list로 인스턴스 간 독립). |
| `LLMProviderConfig` | dataclass | 프로바이더 설정(provider, model, api_key, base_url, temperature, max_tokens, batch_size, retry_batch_size, max_retries, retry_base_delay). |

**의존성**: 없음 (순수 데이터 모델).

---

### `config_loader.py`

**역할**: YAML → `AppConfig` 변환의 단일 진입점. CLAUDE.md §3에 따라 다른 모듈은 YAML을 직접 읽지 않는다.

**설정 dataclass** (YAML 섹션과 1:1 대응):
- `CollectorConfig` — `preview_lines`, `binary_check_bytes`, `max_file_size_for_preview`, `ignore_directories(set)`, `skip_ignored_directories`.
- `PromptConfig` — `preview_lines`, `retry_preview_lines`, `context_examples_per_category`.
- `OutputConfig` — `directory`, `json_filename`, `html_filename`, `log_filename`.
- `LoggingConfig` — `console_level`, `file_level`, `max_file_size`, `backup_count`.
- `PathRule` — `pattern`, `category`, `exclude_extensions(list)`. **룰 분류기의 오분류 방지 핵심**이므로 제거 금지 (CLAUDE.md §4).
- `RuleConfig` — `extension`, `filename`, `filename_pattern(컴파일된 regex)`, `path`, `source_extensions`, `generated_code_patterns`.
- `AppConfig` — 위 모든 것을 조립 + 런타임 필드(`skip_llm`, `skip_verify`, `verbose`, `project_root`, `config_path`).

**공개 함수**:
- `load_config(yaml_path, cli_overrides=None) -> AppConfig`
  1. 파일 존재/파싱 검증 (`FileNotFoundError`/`ValueError`).
  2. `_validate_yaml()` 필수 키 검증(`categories`, `rules`, `output`, `logging` + 하위 키).
  3. `_resolve_llm_config()`로 LLM 설정 조립.
  4. `_parse_rules()`로 룰 파싱 (카테고리 문자열 → Enum).
  5. CLI 오버라이드 적용 (`verbose`, `skip_llm`, `skip_verify`, `output`, `include_ignored` 등).
- `get_default_config_path() -> str` — 탐색 순서: `CWD/file-classifier.yaml` → `CWD/file-classifier.yml` → 프로그램 디렉토리의 `config_default.yaml`.

**내부 함수**:
- `_validate_yaml` — 필수 키 누락 메시지.
- `_resolve_llm_config` — **API 키 우선순위**: CLI > YAML > 환경변수. 프로바이더별 기본값(`provider_defaults.{name}`)에서 `model`·`batch_size`·`retry_batch_size`·`base_url` 상속.
- `_parse_rules` — 확장자는 **소문자로 정규화**(비교 일관성). 정규식 컴파일 실패 시 에러. 잘못된 카테고리명이면 유효 목록 포함 ValueError.

**의존성**: `pyyaml`, `models.py`.

---

### `config_default.yaml`

**역할**: 배포용 기본 설정 템플릿. `--init-config`로 사용자 프로젝트에 복사됨.

**주요 섹션**:
- `llm` — 프로바이더 선택·공통 파라미터 + `provider_defaults` (4개 프로바이더의 모델/API 키 환경변수/배치 크기 등).
- `collector` — `preview_lines: 30`, `binary_check_bytes: 8192`, `max_file_size_for_preview: 1MB`, 무시 디렉토리 목록(`.git`, `node_modules`, `*.egg-info` 등 글로브 지원).
- `prompt` — LLM 프롬프트용 프리뷰 길이·재시도 시 확장 프리뷰·카테고리당 컨텍스트 샘플 수.
- `categories` — 9개 카테고리의 한국어 설명 (LLM 프롬프트에 주입됨).
- `rules.extension` — 18개 확장자 매핑 (`.png→Asset`, `.lock→Others` 등).
- `rules.filename` — 105개 파일명 매핑 (빌드 설정, 인프라 파일, 도구 설정, 문서, 라이선스 등).
- `rules.filename_pattern` — 6개 정규식(`Dockerfile.*`, `.env.*`, `*.tf`, `*.hcl` 등).
- `rules.path` — 40여 개 경로 룰. **`exclude_extensions`가 있는 룰**(docs/, doc/, documentation/, assets/, resources/, static/, public/, deploy/, deployment/, infra/)은 소스/스크립트 확장자를 LLM에 위임.
- `rules.source_extensions` — 45개 소스코드 확장자 목록.
- `rules.generated_code_patterns` — 14개 자동 생성 코드 마커.
- `output` — 레포트 파일명(json/html/log)과 기본 디렉토리(`./classification-output`).
- `logging` — 콘솔/파일 레벨, 회전 파일 크기·백업 수.

**수정 시 주의**: dataclass(`config_loader.py`)와 1:1 대응해야 한다. 키 이름·타입을 바꾸면 로더와 테스트를 함께 수정한다.

---

### `logger.py`

**역할**: "file-classifier" 로거 초기화. CLAUDE.md §5에 따라 stdout(progress)과 stderr/파일(log) 분리.

**공개 함수**:
- `setup_logging(logging_config, output_config, verbose=False) -> Logger`
  1. 기존 핸들러 제거(테스트에서 중복 호출 시 누적 방지).
  2. 콘솔 핸들러: `sys.stderr`. `verbose=False`면 **`WARNING`** (stdout progress와 충돌 방지), `True`면 `DEBUG`.
  3. 파일 핸들러: `RotatingFileHandler`, 출력 디렉토리 자동 생성, utf-8 인코딩, 포맷 `"%(asctime)s [%(levelname)-5s] %(name)s - %(message)s"`.
  4. 파일 핸들러 생성 실패 시 stderr 경고만 출력하고 계속 진행(plan.md §15).
  5. `logger.propagate = False`로 루트 로거 이중 전파 차단.

**상수**: `LOGGER_NAME = "file-classifier"`.

**의존성**: `config_loader.LoggingConfig`, `config_loader.OutputConfig`.

---

### `progress.py`

**역할**: 실시간 진행 상황을 stdout에 출력. `plan.md` §6에 대응.

**`ProgressDisplay` 생성자**:
- `verbose: bool = False` — `True`면 배치별 `[H:x M:y L:z]` 카운트 표시.
- `stream = None` — 기본 `sys.stdout`. 테스트에서 `io.StringIO()` 주입 가능.

**단계별 메서드**:
| 단계 | 메서드 |
|------|--------|
| 라이프사이클 | `start()`, `section(title)`, `_elapsed()`, `_bar()` |
| 수집 | `update_collecting(count)` (줄 갱신), `complete_collecting(total, text, binary)` |
| 룰 분류 | `complete_rules(high, medium, unmatched, total)` |
| 검증 | `start_verification(count)`, `complete_verification(confirmed, reclassified)` |
| LLM 분류 | `start_llm(provider, model, total_files, total_batches)`, `update_llm_batch(...)`, `update_llm_progress_bar(batch, total)` (100%에서 줄바꿈) |
| 재시도 | `start_retry(count)`, `complete_retry(reclassified, still_low)` |
| LLM 완료 | `complete_llm(total, h, m, l, elapsed)` |
| API 에러 | `show_api_retry(batch, attempt, max_retries, wait, error)`, `show_api_failure(batch, count)` |
| 레포트 | `show_report(json, html, log)` |
| 최종 요약 | `show_summary(results, provider_info, config_path, verification_stats)` — 9개 카테고리 막대, Method 분포(`Rule · Rule+LLM · LLM`), 검증 통계, needs-review 카운트, 경과 시간. |

**의존성**: `models.py` (요약 집계에서 Category/ClassificationMethod 사용).

---

### `collector.py`

**역할**: 프로젝트 루트를 os.walk로 재귀 순회하여 `FileMetadata` 목록 생성. `plan.md` §8에 대응.

**공개 함수**:
- `collect_files(project_root, config, progress, logger) -> list[FileMetadata]`
  - 루트 검증(`FileNotFoundError`/`NotADirectoryError`).
  - `config.skip_ignored_directories=True`일 때 `dirnames`를 in-place 수정하여 하위 탐색 차단.
  - 무시 디렉토리 매칭은 `_matches_any`(정확 일치 + glob 패턴). 예: `*.egg-info` 지원.
  - 파일마다: 크기 조회 → 바이너리 검사 → 프리뷰 읽기 → 메타데이터 생성 → 진행 상황 갱신.
  - **경로는 항상 POSIX 슬래시**(`os.sep` → `/` 치환)로 정규화.
  - 확장자는 소문자화.
  - 결과는 `path` 기준 정렬 반환.

**내부 함수**:
- `_matches_any(name, patterns)` — 정확 일치 우선, 그 후 `fnmatch.fnmatch`.
- `_is_binary(filepath, check_bytes)` — 처음 N바이트에 `\x00` 포함 여부. 읽기 실패 시 `True`.
- `_read_preview(filepath, is_binary, size, num_lines, max_size)` — utf-8 시도 실패 시 latin-1 fallback. 바이너리/대용량(>max_size) 시 빈 리스트.

**의존성**: `config_loader.CollectorConfig`, `models.FileMetadata`, `progress.ProgressDisplay`, stdlib `os`/`fnmatch`.

---

### `rule_classifier.py`

**역할**: 룰 기반 1차 분류. `plan.md` §9에 대응. **반환이 3-튜플**이라는 것이 이 모듈의 핵심 계약(CLAUDE.md §4).

**공개 함수**:
- `classify_by_rules(files, config, progress, logger) -> tuple[high, medium, unclassified]`
  - 매칭 우선순위 (상→하):
    1. `_classify_by_filename` → `HIGH` / `RULE_FILENAME`
    2. `_classify_by_filename_pattern` → `HIGH` / `RULE_FILENAME_PATTERN`
    3. `_classify_by_extension` → `HIGH` / `RULE_EXTENSION`
    4. `_classify_by_path` → `MEDIUM` / `RULE_PATH`
    5. 미매칭 → `unclassified`
  - 각 매칭 시 `_check_generated_tag`로 상단 10줄에서 자동 생성 마커 검사 → tags에 `"generated"` 추가.
  - 모든 판단이 `[MATCH]`/`[SKIP]`/`[MISS]`/`[TAG]` 접두사로 `logger.debug`에 기록됨.
  - 완료 시 `progress.complete_rules(high, medium, unmatched, total)` 호출.

**`_classify_by_path` 매칭 규칙 (핵심)**:
- **디렉토리 경계 매칭**: path를 앞에 `/`를 붙여 감싼 뒤 패턴 앞에도 `/`를 붙여 부분 문자열 매칭. 즉 패턴은 path 시작이거나 `/` 직후 위치에서만 매칭된다.
  - `vendor/` 패턴 → `vendor/x.js`(루트), `pkg/vendor/x.js`(중첩) 매칭. `mavendor/x.js`는 **미매칭**.
  - `cmd/` 패턴 → `frontend/components/cmd-runner/x.ts`는 **미매칭**(경계가 `-`로 끊김).
  - `test_` 같은 trailing slash 없는 prefix 패턴도 동일 규칙: `pkg/test_data.py`는 매칭, `pkg/attest_data.py`는 미매칭.
- 리스트 순서대로 첫 매칭 반환.
- 룰의 `exclude_extensions`에 파일 확장자가 포함되면 해당 룰 **건너뛰고 다음 룰 시도** (즉 fall-through). 모든 룰에서 제외되면 미매칭으로 간다.
- 예: `docs/generate.py`는 `docs/` 룰이 `.py`를 제외하므로 → LLM으로 위임. `vendor/pkg.py`는 `vendor/` 룰에 제외가 없으므로 Vendor로 매칭.

**의존성**: `config_loader.{PathRule,RuleConfig}`, `models.*`, `progress.ProgressDisplay`.

---

### `llm_classifier.py`

**역할**: LLM 기반 검증 + 분류. 이 프로젝트에서 가장 복잡한 모듈. `plan.md` §10에 대응.

**공개 함수 (검증)**:
- `verify_path_classifications(provider, medium_results, config, progress, logger) -> list[ClassificationResult]`
  - 경로 기반 `medium` 결과를 LLM에 보내 확인/교정.
  - 배치 단위 처리(`config.llm.batch_size`).
  - 응답: `agree=true` → `RULE_PATH_VERIFIED`/`HIGH`로 승격. `false` → `suggested_category`를 검증하여 `LLM_RECLASSIFIED`.
  - **파싱/API 실패 시 원래 medium 결과 유지** (안전한 fallback — plan.md §15).

**공개 함수 (분류)**:
- `classify_by_llm(provider, unclassified, config, classified_context, progress, logger) -> list[ClassificationResult]`
  - 미매칭 파일을 batch로 나누어 프롬프트 구성 → LLM 호출 → 파싱.
  - `low` confidence는 `_retry_with_more_context`(확장 프리뷰)로 재시도.
  - 재시도 후에도 `low`이면 `Category.OTHERS`/`LOW`/`tags=["needs-review"]`로 마킹.
  - `method`: 1차는 `LLM_BATCH`, 재시도 후는 `LLM_RETRY`.

**프롬프트 빌더**:
- `_build_verification_prompt(batch, categories) -> (system, user)` — agree/suggested_category/reason JSON 배열 요구.
- `_build_system_prompt(categories)` — 분류 원칙 + JSON 응답 형식. **문자열 "JSON"을 반드시 포함**해야 OpenAI의 `response_format=json_object`가 동작한다.
- `_build_user_prompt(batch, context, prompt_config)` — 카테고리당 `context_examples_per_category`개 샘플 + 대상 파일별 (path/ext/size/binary/preview) 블록. 프리뷰는 `prompt_config.preview_lines`로 절단.

**재시도/파싱**:
- `_call_llm_with_retry(provider, system, user, llm_config, progress, logger, batch_num)` — 지수 백오프 `retry_base_delay * 2^attempt`. `max_retries` 소진 시 원 예외 재전파.
- `_parse_llm_response(response, batch, logger)` — 응답에서 JSON 추출. 응답 누락/파싱 실패 시 해당 파일만 `Others`/`LOW`/`needs-review`.
- `_parse_verification_response(response, batch, logger)` — 같은 로직이지만 실패 시 원본 medium 유지.
- `_retry_with_more_context(provider, low_results, config, base_system_prompt, progress, logger)` — `retry_preview_lines` 적용한 `PromptConfig`로 재구성, `retry_batch_size` 사용. method를 `LLM_RETRY`로 갱신.

**JSON 추출 헬퍼**:
- `_extract_json_list(response, logger)` — 다음 순서로 시도:
  1. 마크다운 펜스 제거 (```json ... ``` 또는 ``` ... ```).
  2. `json.loads` 직접 시도.
  3. 실패 시 `[...]` 범위 검색 후 재시도.
  4. dict로 파싱되면 **첫 번째 list value 추출** (Gemini/Ollama가 종종 `{"results": [...]}` 형태로 응답).
- `_make_fallback_result(file, reason)` — API/파싱 실패의 통일 fallback (`Others`/`LOW`/`LLM_BATCH`/`needs-review`).

**의존성**: `config_loader.{AppConfig,PromptConfig}`, `models.*`, `llm_providers.{BaseLLMProvider,LLMAPIError}`, `progress`, stdlib `json`/`re`/`time`.

---

### `reporter.py`

**역할**: JSON 원본 + HTML 시각화 레포트 생성. `plan.md` §11에 대응.

**공개 함수**:
- `generate_report(results, project_root, config, verification_stats, progress, logger) -> (json_path, html_path)`
  - 출력 디렉토리 자동 생성.
  - JSON → `_build_json()`으로 조립, UTF-8 + indent 2로 저장.
  - HTML → `_build_html()`로 렌더, utf-8로 저장.
  - `progress.show_report(json, html, log)` 호출.

**내부 함수**:
- `_build_json(results, project_root, config, verification_stats) -> dict`
  - `generated_at` (UTC ISO-8601, 초 단위)
  - `project_root`, `config_file` (설정 파일 절대 경로)
  - `total_files`
  - `llm_provider: {provider, model}`
  - `summary` — **9개 카테고리 전체**를 항상 포함 (count=0이어도).
  - `classification_methods` — **8개 방법 전체** 항상 포함.
  - `verification_stats` — `{total, confirmed, reclassified}` 또는 `None`(검증 건너뛴 경우).
  - `confidence_distribution` — `high/medium/low` 전체 포함.
  - `files` — 파일별 `{path, category, confidence, method, reason, tags}`.

- `_build_html(data) -> str` — 인터랙티브 트리 탐색기.
  - 단일 정적 HTML(외부 CDN/빌드 단계 없음, 오프라인 동작). 인라인 CSS + vanilla JS만 사용.
  - **상단**: 헤더 메타 + 9개 카테고리 칩(클릭 시 on/off 토글) + 대시보드 카드 3개(요약/방법/Confidence) + 검증 결과.
  - **하단 explorer**: flex 3분할 — 좌측 트리 패널(`#tree-panel`, `#tree-root`) · 가운데 드래그 가능한 splitter(`#splitter`, role=separator) · 우측 파일 상세 패널(`#detail-panel`).
  - **Resizable splitter**: 마우스 드래그로 트리/상세 패널 폭 조절. `min 200px`~`max(explorer width - 280px, 1000px)` 제약. localStorage 키 `classifier:tree-width`에 너비 저장(200~1000 범위 검증 후 복원). 모바일(<1024px)에서는 column 적층 + splitter 숨김.
  - 데이터는 `<script id="classifier-data" type="application/json">`에 임베드, 색 매핑은 `classifier-colors`에 임베드. JS가 `JSON.parse`로 읽음.
  - **트리 합성은 클라이언트**: path 배열 → 디렉토리 트리. 각 폴더 노드는 자손 카테고리 카운트를 들고 있고, 활성 카테고리만 색 원 배지로 표시.
  - **Lazy render (대용량 최적화)**: 노드의 `expanded` 플래그로 펼쳐진 폴더의 자식 DOM만 생성. 초기에는 루트 직계 자식 폴더(depth 0)만 펼침. 사용자가 클릭으로 펼치는 순간 `dataset.built='1'`로 마킹하며 한 번만 lazy build. 5000+ 파일에서도 초기 페인트가 가벼움.
  - **Event delegation**: `#tree-root` 한 곳에 click 리스너 1개. `event.target.closest('.tree-row')` + `nodeIndex: Map<fullPath, node>`로 O(1) 디스패치. 노드별 `addEventListener` 0개 — 메모리·이벤트 비용이 파일 수에 무관.
  - **카테고리 토글**: `Set<string> activeCategories`로 상태 관리. 칩 클릭 → `renderTree()` 재호출 (비활성 카테고리만 있는 폴더는 DOM 미생성). 사용자가 펼친 폴더의 expanded 상태는 노드 객체에 보존.
  - **파일 클릭 → 상세 패널**: path / 카테고리 pill / confidence / method / reason / tags 표시.
  - **XSS 방어**: `_safe_json_for_html`이 `<`, `>`, `&`, U+2028/2029를 unicode escape로 인코딩 → 임베디드 데이터에 어떤 HTML 토큰도 raw로 새지 않음 (OWASP 권장 패턴).
  - `needs-review` 태그는 `tag-review` 클래스로 빨간색 강조.

- `CATEGORY_COLORS: dict[str, str]` (모듈 상수) — 9개 카테고리 색 hex 매핑(Source=파랑, Vendor=보라, Build=주황, Config=청록, Infra=빨강, Test=초록, Asset=분홍, Doc=갈색, Others=회색). 칩·배지·상세 패널 pill·파일 라벨·CSS 변수가 모두 이 한 곳을 참조한다. import 시점에 9개 카테고리 누락이 없는지 자동 검증.

- `_safe_json_for_html(obj) -> str` — `<script type="application/json">` 안에 안전하게 임베드 가능한 JSON 인코딩 헬퍼. JS의 `JSON.parse`는 unicode escape를 그대로 복원하므로 데이터 손실 없음.

**의존성**: `config_loader.AppConfig`, `models.*`, `progress.ProgressDisplay`, stdlib `html`/`json`/`collections.Counter`/`datetime`.

---

### `main.py`

**역할**: CLI 엔트리포인트. 전체 파이프라인 오케스트레이션만 담당 (CLAUDE.md §3: 분류 로직 금지).

**공개 함수**:
- `build_parser() -> ArgumentParser` — argparse 파서 조립. 모든 옵션 정의.
- `ensure_utf8_streams()` — Windows cp949 등에서 이모지 출력이 `UnicodeEncodeError`를 내던 버그의 fix. `sys.stdout`/`sys.stderr`의 `reconfigure(encoding="utf-8", errors="replace")` 호출. 이미 UTF-8이면 no-op. reconfigure 미지원 스트림(StringIO 등)은 관대하게 건너뜀.
- `init_config_file(target_dir) -> Path` — `config_default.yaml`을 `target_dir/file-classifier.yaml`로 복사.
- `run(args) -> int` — 실제 파이프라인 실행. 종료 코드 반환.
- `main(argv=None) -> int` — `ensure_utf8_streams` + parser + run.
- `_cli_overrides(args) -> dict` — argparse 네임스페이스 → load_config용 dict.

**실행 흐름**(`run`):
1. `--init-config` 처리 후 조기 종료.
2. `project_root` 검증.
3. `load_config`로 설정 로드.
4. 출력 디렉토리 생성.
5. 로거·프로그레스 초기화.
6. `collect_files` 호출.
7. `classify_by_rules` → `(high, medium, unclassified)`.
8. LLM 필요 여부 판단 (`needs_llm`): medium이 있는데 skip-llm/skip-verify 모두 아니거나, unclassified가 있는데 skip-llm 아닐 때. 필요 시 `create_provider`.
9. LLM 검증:
   - `skip_llm` 또는 `skip_verify` → medium을 그대로 확정, `verification_stats=None`.
   - 아니면 `verify_path_classifications` 호출 후 `confirmed`/`reclassified` 집계.
10. LLM 분류:
    - `skip_llm` → unclassified를 모두 `_make_fallback_result`("LLM 건너뜀")로 변환.
    - 아니면 `classify_by_llm` 호출 (`classified_context = high + verified`).
11. 병합: `all_results = high + verified + llm_results`.
12. `generate_report`.
13. `progress.show_summary`.

**에러 처리**: 설정/환경 오류는 `exit(1)` + stderr 안내. 런타임 오류는 배치 단위 fallback 후 계속 진행.

**의존성**: 모든 하위 모듈 + stdlib `argparse`/`shutil`/`sys`/`pathlib`.

---

## 설정·메타 파일

### `requirements.txt`

필수 의존성: `pyyaml>=6.0`, `requests>=2.28.0` (Ollama 프로바이더용).

선택 의존성 (사용할 프로바이더만): `anthropic`, `openai`, `google-generativeai`. 주석으로 명시되어 있음.

### `conftest.py`

pytest 루트 `conftest`. 프로젝트 루트를 `sys.path[0]`에 삽입하여 테스트에서 `from collector import ...`식 임포트가 가능하도록 한다. 이렇게 해두면 `src/` 레이아웃 없이 평면 구조에서도 테스트가 동작한다.

### `.gitignore`

제외 대상:
- `.claude/settings.local.json` — Claude Code 로컬 사용자 권한 오버라이드. 공유 금지.
- `classification-output/` — 분류기의 기본 출력 디렉토리.
- `.env`, `.env.local` — API 키 유출 방지.
- Python: `__pycache__/`, `*.py[cod]`, `*.egg-info/`, `.eggs/`, `build/`, `dist/`.
- 가상환경: `.venv/`, `venv/`, `env/`.
- 캐시: `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.coverage`, `htmlcov/`.
- 에디터: `.vscode/`, `.idea/`, `*.swp`, `*.swo`.
- OS: `.DS_Store`, `Thumbs.db`.

---

## 문서

### `plan.md`

**역할**: 프로젝트의 단일 진실의 원천(Single Source of Truth). 17개 섹션으로 전체 설계 문서화:

§1 프로젝트 개요 · §2 YAML 스키마 · §3 데이터 모델 · §4 config_loader · §5 logger · §6 progress · §7 LLM 프로바이더 · §8 collector · §9 rule_classifier · §10 llm_classifier · §11 reporter · §12 main · §13 requirements · §14 실행 예시 · §15 에러 처리 표 · §16 프로바이더 추가 방법 · §17 플랜 검증 체크리스트.

구현 방향이 불확실하면 먼저 이 문서를 읽는다. 이 문서와 코드가 충돌하면 문서를 갱신하거나 코드를 수정한다(그대로 방치 금지).

### `README.md`

사용자용 문서. 카테고리 테이블, 설치, CLI 옵션, 출력 파일 설명, 프로바이더 추가 방법, 테스트 명령, 디렉토리 구조.

### `CLAUDE.md`

Claude Code용 작업 가이드. 특히 §7-1(모든 수정에 검증 테스트 필수), §7-2(Conventional Commits 스타일 커밋)는 이 저장소의 필수 개발 규약이다. 본 파일(AGENT.md)과 달리 CLAUDE.md는 규약 중심이고, AGENT.md는 파일 단위 레퍼런스 중심이다.
