# AGENT.md (tests/)

pytest 테스트 모음. 총 **209개 테스트**가 프로젝트 전 모듈을 커버한다 (이 폴더 165 + `llm_providers/` 44). LLM 관련 테스트는 모두 모킹으로 네트워크 호출 없이 실행. Claude CLI 테스트도 `subprocess.run`·`shutil.which` 모킹으로 CLI 설치 없이 통과. 가상 분류 대상인 `sample-project/`는 루트 `conftest.py`의 `collect_ignore_glob`로 컬렉션에서 제외된다.

## 공통 규약

- **프레임워크**: pytest 9.x.
- **실행**: 프로젝트 루트에서 `python -m pytest` (혹은 `pytest` — 설치되어 있으면).
- **임포트 경로**: 루트 `conftest.py`가 프로젝트 루트를 `sys.path[0]`에 넣어주므로 `from rule_classifier import ...` 식으로 평면 임포트.
- **픽스처**: `tmp_path`(표준 pytest 픽스처)로 격리된 임시 디렉토리. `monkeypatch`로 환경변수·`sys.modules` 조작.
- **스트림 주입**: `ProgressDisplay(stream=io.StringIO())`로 stdout 캡처 없이 출력 검증.
- **LLM 모킹**: `BaseLLMProvider`를 상속한 `FakeProvider`(응답 시퀀스 재생) 또는 `MagicMock`. 실제 SDK 없이도 전부 통과.
- **파일 생성**: Windows에서 `\n` → `\r\n` 변환을 회피하려면 `write_bytes()` 사용 (`write_text`는 CRLF 변환 가능).

## 테스트 실행

```bash
pytest                                        # 전체 (209개)
pytest -v                                     # 상세 출력
pytest tests/test_rule_classifier.py          # 모듈 단위
pytest tests/test_rule_classifier.py::TestMatchOrder   # 클래스 단위
pytest tests/test_rule_classifier.py::TestMatchOrder::test_filename_exact_match_is_high  # 단일
pytest -k "exclude_extensions"                # 키워드 필터
pytest --collect-only                         # 테스트 트리만 출력
```

## 파일 목록

| 파일 | 대상 모듈 | 테스트 수 |
|------|-----------|-----------|
| [`test_models.py`](#test_modelspy) | `models.py` | 9 |
| [`test_config_loader.py`](#test_config_loaderpy) | `config_loader.py` | 23 |
| [`test_logger.py`](#test_loggerpy) | `logger.py` | 8 |
| [`test_progress.py`](#test_progresspy) | `progress.py` | 13 |
| [`test_collector.py`](#test_collectorpy) | `collector.py` | 20 |
| [`test_rule_classifier.py`](#test_rule_classifierpy) | `rule_classifier.py` | 22 |
| [`test_llm_classifier.py`](#test_llm_classifierpy) | `llm_classifier.py` | 31 |
| [`test_reporter.py`](#test_reporterpy) | `reporter.py` | 24 |
| [`test_main.py`](#test_mainpy) | `main.py` | 15 |
| [`__init__.py`](#__init__py) | (빈 파일) | — |

프로바이더별 테스트는 [`tests/llm_providers/AGENT.md`](llm_providers/AGENT.md) 참고 (44개).

---

## `test_models.py`

데이터 모델의 계약 고정.

| 클래스 | 검증 항목 |
|--------|----------|
| `TestCategory` | 9개 카테고리 존재, `from_string` 유효값, 무효값이면 유효 목록 포함 ValueError |
| `TestConfidence` | 3개 레벨(`high`/`medium`/`low`) |
| `TestClassificationMethod` | **8개 방법 전부 존재 검증** (CLAUDE.md §4 핵심 계약) |
| `TestFileMetadata` | 전 필드 인스턴스화 |
| `TestClassificationResult` | 기본 `tags=[]`, 인스턴스 간 tags 독립성 (`default_factory` 검증) |
| `TestLLMProviderConfig` | 기본값(temperature 0.0, max_tokens 4096, batch_size 30, ...) |

---

## `test_config_loader.py`

가장 많은 테스트. 우선순위 체인과 스키마 검증이 중심.

| 클래스 | 검증 항목 |
|--------|----------|
| `TestValidateYaml` | 필수 키 누락 시 명확한 에러 메시지 (`categories`, `rules`, `output`, `logging`, `rules.*`, `output.*` 각각) |
| `TestResolveLLMConfig` | `provider_defaults` → YAML → CLI 오버라이드 체인 / **API 키 우선순위 CLI > YAML > 환경변수** / 모델 미설정 시 에러 |
| `TestParseRules` | 확장자 소문자 정규화 / `exclude_extensions` 파싱 및 소문자화 / 빈 list 기본값 / 정규식 컴파일 / 잘못된 카테고리명 에러 / 잘못된 정규식 에러 |
| `TestLoadConfig` | 최소 YAML 로드 / 파일 없음 `FileNotFoundError` / 파싱 실패 `ValueError` / CLI 오버라이드 적용 / **실제 `config_default.yaml` 스모크 테스트** |
| `TestGetDefaultConfigPath` | CWD 우선 탐색, 프로그램 디렉토리 fallback |

**모듈 상수**: `MINIMAL_YAML` — 테스트용 최소 유효 YAML 문자열.

---

## `test_logger.py`

로깅의 stdout/stderr 분리 계약과 파일 회전 동작.

| 테스트 | 검증 항목 |
|--------|----------|
| `test_returns_logger_with_expected_name` | `"file-classifier"` 이름 |
| `test_console_level_warning_when_not_verbose` | **CLAUDE.md §5 핵심** — `verbose=False`면 콘솔 핸들러는 `WARNING`이어야 stdout progress와 충돌 안 함 |
| `test_console_level_debug_when_verbose` | `verbose=True`면 DEBUG |
| `test_file_handler_writes_debug_logs` | 파일에 debug/info 모두 기록 |
| `test_file_handler_respects_file_level` | `file_level=INFO`면 DEBUG는 기록 안 됨 |
| `test_output_directory_is_created` | 중첩 디렉토리 자동 생성 |
| `test_repeated_setup_does_not_duplicate_handlers` | 재호출해도 핸들러 2개(console+file) 유지 |
| `test_log_format_includes_timestamp_and_level` | `"YYYY-MM-DD HH:MM:SS,mmm [LEVEL] name - msg"` 포맷 |

**헬퍼**: `_make_configs(tmp_path, file_level)`.

---

## `test_progress.py`

stdout 메시지의 형태·집계 로직 검증.

| 테스트 | 검증 항목 |
|--------|----------|
| `test_section_draws_borders` | `▶ {title}` + 위아래 경계선 |
| `test_complete_collecting_shows_counts` | "N files collected (T text, B binary)" |
| `test_complete_rules_shows_three_way_counts` | `matched = high + medium`, 세 줄 표시 |
| `test_verification_messages` | 검증 시작/완료 메시지 |
| `test_update_llm_batch_verbose_includes_h_m_l` | `verbose=True`에서 `[H:... M:... L:...]` 포함 |
| `test_update_llm_batch_non_verbose_hides_h_m_l` | `verbose=False`에서 카운트 숨김 |
| `test_progress_bar_reaches_100` | 100%에서 줄바꿈 |
| `test_api_error_messages` | retry/failure 메시지 |
| `test_show_report_paths` | JSON/HTML/log 3개 경로 표시 |
| `test_summary_includes_all_categories_and_totals` | **9개 카테고리 모두 출력** + Method 분포 + `needs-review` 카운트 + 검증 통계 |
| `test_summary_no_verification_stats` | `None`이면 Verified 줄 생략 |
| `test_elapsed_format` | 60초 이상이면 `"Xm Ys"`, 미만이면 `"X.Xs"` |
| `test_bar_width` | 막대 너비 고정, 0/0 방어 |

**픽스처**: `buf`(StringIO), `progress`(`ProgressDisplay(verbose=False, stream=buf)` + `start()`).

---

## `test_collector.py`

파일시스템 순회와 메타데이터 추출.

| 클래스 | 검증 항목 |
|--------|----------|
| `TestMatchesAny` | 정확 매칭 / glob 매칭(`*.egg-info`) / 미매칭 |
| `TestIsBinary` | 텍스트 파일 false / null 바이트 포함 파일 true / 없는 파일 true |
| `TestReadPreview` | utf-8 성공 / latin-1 fallback / 바이너리는 빈 리스트 / 대용량(>max) 빈 리스트 |
| `TestCollectFiles` | 없는 루트 `FileNotFoundError` / 파일인 경우 `NotADirectoryError` / 기본 수집 / 무시 디렉토리 스킵 / glob 무시 패턴 / `skip_ignored=False`면 전부 포함 / **메타데이터 전 필드** (`write_bytes`로 CRLF 회피) / 바이너리 감지 / **POSIX 슬래시 정규화 (`sub/nested/x.py`)** / 경로 정렬 |

---

## `test_rule_classifier.py`

CLAUDE.md §4의 핵심 계약들:

| 클래스 | 검증 항목 |
|--------|----------|
| `TestMatchOrder` | 매칭 순서(filename → filename_pattern → extension → path → unclassified) / 각 단계의 method와 confidence / **filename이 extension 이김** / **extension이 path 이김** (HIGH vs MEDIUM) |
| `TestPathExcludeExtensions` | **오분류 방지 핵심**: excluded 확장자는 미매칭 / 제외 없는 확장자는 여전히 매칭 / `vendor/`는 exclusion 없으므로 .py도 Vendor / **fall-through**: 제외된 룰 다음의 룰에 매칭되면 그 결과로 분류 |
| `TestThreeWayReturn` | 혼합 입력이 `(high, medium, unclassified)`로 정확히 분할 |
| `TestGeneratedTag` | `AUTO-GENERATED` 등 마커 감지 → `"generated"` tag 추가 / 마커 없으면 tag 없음 / **상단 10줄만 검사** (11번째 줄 마커는 무시) |
| `TestPathBoundaryMatching` (6) | **디렉토리 경계 매칭 회귀 가드**: `vendor/` 패턴이 `mavendor/`에 미매칭 / `cmd/`가 `cmd-runner/`에 미매칭 / 루트(`vendor/x.js`)·중첩(`pkg/vendor/x.js`) 매칭 유지 / `test_` 패턴이 `attest_`에 미매칭이지만 경계 직후 `test_`엔 매칭 / `.github/workflows/` 패턴이 `not.github/workflows/`에 미매칭 |

**헬퍼**:
- `_fm(path, ext=None, preview=None, is_binary=False)` — 편의 FileMetadata 생성기.
- `_rule_config(...)` — RuleConfig 편의 생성기.
- `_progress_and_logger()` — 테스트용 프로그레스·로거.

---

## `test_llm_classifier.py`

가장 큰 테스트 파일(31개). 복잡한 LLM 파이프라인 전체 커버.

| 클래스 | 검증 항목 |
|--------|----------|
| `TestExtractJsonList` | 순수 배열 / 마크다운 펜스(```json / 일반```) / dict 래핑 첫 list 추출 / 주변 텍스트 포함 JSON / 실패 시 None / 빈 문자열 None / dict without list None |
| `TestVerificationPrompt` | 9개 카테고리 포함, JSON 형식 언급, 대상 파일 경로·카테고리 포함 |
| `TestParseVerificationResponse` | **agree=true → RULE_PATH_VERIFIED/HIGH** / **agree=false → LLM_RECLASSIFIED/HIGH(제안 카테고리)** / 잘못된 suggested_category면 원본 medium 유지 / **파싱 실패 시 원본 유지(안전한 fallback, plan.md §15)** / 응답에 누락된 파일은 원본 유지 |
| `TestVerifyPathClassifications` | 빈 입력 빈 반환 / 배치 분할 / **API 실패 시 원본 medium 유지** |
| `TestClassificationPrompt` | **system prompt에 "JSON" 단어 포함** (OpenAI json_object 요구사항) / 컨텍스트 샘플 개수 제한(`context_examples_per_category`) / 프리뷰 절단(`preview_lines`) |
| `TestParseLlmResponse` | 유효 응답 파싱 / 파싱 실패 시 배치 전체 Others/LOW/needs-review / 응답 누락된 파일은 개별적으로 Others/LOW |
| `TestCallLLMWithRetry` | 첫 시도 성공 / 중간 재시도 성공 / 재시도 소진 시 예외 전파 |
| `TestClassifyByLLM` | 빈 입력 / happy path 단일 배치 / **low → 재시도 → high 복구** / **재시도에도 low → Others/needs-review + LLM_RETRY method** / 배치 API 실패 → 해당 배치만 Others/needs-review |

**`FakeProvider` 클래스**: 응답 큐(list)를 받아 `chat()` 호출마다 하나씩 반환. `Exception` 인스턴스를 큐에 넣으면 raise. `provider.calls`로 호출 이력 확인 가능.

**`_make_app_config(batch_size, retry_batch_size, max_retries, retry_base_delay=0.0)`**: 빠른 테스트를 위해 `retry_base_delay=0.0`으로 지수 백오프를 즉시 완료.

---

## `test_reporter.py`

JSON 스키마(7) + 인터랙티브 HTML 빌더(15) + 엔드투엔드 파일 기록(2) = 총 24개.

| 클래스 | 검증 항목 |
|--------|----------|
| `TestBuildJson` (7) | **카운트·퍼센트 계산** / **9개 카테고리 항상 포함(0이어도)** / **8개 방법 항상 포함** / verification_stats 전파 / 검증 건너뜀 시 None / 파일 엔트리 전 필드 / LLM provider 정보 |
| `TestBuildHtml` (15) | doctype + 칩/트리/상세 컨테이너 / 임베디드 JSON에 raw HTML 토큰 미주입(unicode escape) / 검증 통계 표시 / 검증 건너뜀 메시지 / `tag-review` CSS 정의 / `<script id="classifier-data">` JSON 임베드 + `JSON.loads` 파싱 가능 / **9개 카테고리 칩 모두 존재** / **9개 카테고리 색 hex 모두 출력** / `</script>` 페이로드 차단(script 태그 정확히 3개) / `tree-panel`+`detail-panel` 컨테이너 / `CATEGORY_COLORS` 9개 커버 / **splitter 컨테이너**(id/class/role=separator/tree-panel id) / **CSS splitter 스타일**(.splitter+col-resize+flex+.dragging) / **JS event delegation + lazy render**(setupTreeDelegation·closest·node.expanded·dataset.built·setupSplitter, 노드별 row.addEventListener('click') 0회) / **5000개 파일 회귀 가드**(_build_html < 2초, 출력 100KB~6MB, 임베디드 JSON에 5000개 모두) |
| `TestGenerateReport` (2) | JSON/HTML 파일 실제 기록 / 중첩 출력 디렉토리 자동 생성 |

**헬퍼**: `_fm`, `_r`(ClassificationResult 생성), `_make_app_config(tmp_path, out_name)`, `_extract_embedded_data(html_out)` — `<script id="classifier-data">` 본문(JSON) 추출.

---

## `test_main.py`

CLI 엔트리포인트의 파싱, 오케스트레이션, 에러 처리.

| 클래스 | 검증 항목 |
|--------|----------|
| `TestBuildParser` | `project_root` 선택적 / 모든 플래그 파싱 |
| `TestInitConfig` | `config_default.yaml` → `file-classifier.yaml` 복사 |
| `TestRunErrorPaths` | `project_root` 없음 → 1 / 존재하지 않는 루트 → 1 + stderr 안내 / 설정 파일 없음 → 1 + stderr 안내 |
| `TestRunSkipLlm` | **`--skip-llm`**: 프로바이더 생성 없이 레포트 생성 / verification_stats=None / medium은 그대로 확정 / unclassified는 Others |
| `TestRunSkipVerify` | **`--skip-verify`**: medium은 유지, unclassified는 LLM 분류 실행 |
| `TestRunHappyPath` | **전 단계 엔드투엔드**: 검증 + 분류 모두 호출, verification_stats 포함 |
| `TestRunClaudeCliProvider` | **구독 프로바이더 연결**: `--provider claude_cli`가 `create_provider`에 전달된 `config.llm.provider == "claude_cli"`, 리포트에도 기록 |
| `TestMainEntryPoint` | `main(["--init-config"])` → 0 / 인자 없음 → 1 |
| `TestEnsureUtf8Streams` | **Windows cp949 대응**: 비-UTF8 스트림 재구성 / 이미 UTF-8이면 no-op / `reconfigure` 없는 스트림(StringIO)도 허용 |

**LLM 모킹**: `patch("main.create_provider", return_value=MagicMock)`으로 프로바이더 팩토리를 대체. `fake_provider.chat.side_effect = [...]`로 검증/분류 각 단계의 응답 시퀀스 지정.

**실제 설정 파일 사용**: `TestRunSkipLlm`/`TestRunSkipVerify`/`TestRunHappyPath`는 실제 `config_default.yaml`을 `-c`로 지정 — 이로써 YAML 로더 + 전 모듈 통합이 한 번에 검증된다.

---

## `__init__.py`

빈 파일. pytest 패키지 인식용.
