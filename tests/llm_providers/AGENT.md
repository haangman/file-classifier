# AGENT.md (tests/llm_providers/)

LLM 프로바이더 계층의 테스트. 실제 SDK·CLI가 설치되지 않은 환경에서도 전부 통과하도록 SDK 모듈 주입 또는 subprocess 모킹 기법을 사용한다.

총 **44개 테스트**.

## 모킹 기법 — 두 가지 방식

### (1) SDK 모듈 주입 (anthropic/openai/gemini)

프로바이더 코드는 생성자에서 `import anthropic` 같은 지연 import를 수행한다. 테스트는 이를 가로채기 위해:

```python
@pytest.fixture
def fake_anthropic(monkeypatch):
    fake_module = types.ModuleType("anthropic")
    fake_client_cls = MagicMock(name="Anthropic")
    fake_module.Anthropic = fake_client_cls
    monkeypatch.setitem(sys.modules, "anthropic", fake_module)
    # 이미 import된 provider 모듈 캐시 제거 → 재import 시 모킹된 anthropic 사용
    monkeypatch.delitem(sys.modules, "llm_providers.anthropic_provider", raising=False)
    return fake_module, fake_client_cls
```

이후 픽스처가 활성화된 테스트에서 `from llm_providers.anthropic_provider import AnthropicProvider`가 **모킹된 `anthropic` 모듈**을 집는다.

### (2) subprocess/HTTP 모킹 (ollama/claude_cli)

외부 프로세스나 HTTP 호출을 가로채는 방식.

- **Ollama**: `patch("llm_providers.ollama_provider.requests.post", ...)`.
- **Claude CLI**: `monkeypatch.setattr("llm_providers.claude_cli_provider.shutil.which", ...)` + `subprocess.run` 대체:
  ```python
  monkeypatch.setattr(
      "llm_providers.claude_cli_provider.subprocess.run", MagicMock(),
  )
  ```

`monkeypatch`는 테스트 종료 시 자동으로 원상복구한다.

## 파일 목록

| 파일 | 대상 | 테스트 수 |
|------|------|-----------|
| [`test_registry.py`](#test_registrypy) | `__init__.py` 팩토리 | 4 |
| [`test_anthropic_provider.py`](#test_anthropic_providerpy) | `anthropic_provider.py` | 6 |
| [`test_openai_provider.py`](#test_openai_providerpy) | `openai_provider.py` | 4 |
| [`test_gemini_provider.py`](#test_gemini_providerpy) | `gemini_provider.py` | 5 |
| [`test_ollama_provider.py`](#test_ollama_providerpy) | `ollama_provider.py` | 7 |
| [`test_claude_cli_provider.py`](#test_claude_cli_providerpy) | `claude_cli_provider.py` | 18 |
| `__init__.py` | 빈 파일 | — |

---

## `test_registry.py`

팩토리·레지스트리의 계약.

| 클래스 | 테스트 | 검증 항목 |
|--------|--------|----------|
| `TestRegistry` | `test_list_providers_has_all_five` | 5개 프로바이더 모두 등록 (anthropic, openai, gemini, ollama, claude_cli) |
| | `test_unknown_provider_raises_with_valid_list` | 미등록 이름 시 유효 목록 포함 ValueError |
| `TestCreateProviderImportError` | `test_missing_sdk_gives_install_hint` | SDK 미설치 시 `pip install ...` 안내 포함 ImportError. `sys.meta_path`에 import 차단 finder 삽입 + `sys.modules` 캐시 제거로 시뮬레이션. |
| `TestOllamaDoesNotRequireSDK` | `test_ollama_instantiates` | **Ollama는 별도 SDK 없이 생성 가능** (requests만 씀). 실제로 `create_provider(config)` 호출하여 `BaseLLMProvider` 인스턴스 반환 확인. |

---

## `test_anthropic_provider.py`

Anthropic SDK 호출 계약. `fake_anthropic` 픽스처로 SDK 모킹.

| 테스트 | 검증 항목 |
|--------|----------|
| `test_instantiation_creates_client_with_api_key` | `anthropic.Anthropic(api_key=...)` 호출됨 |
| `test_instantiation_with_base_url` | `base_url`이 설정되어 있으면 `anthropic.Anthropic(api_key, base_url)` 전달 |
| `test_missing_api_key_raises` | `api_key=None`이면 `ValueError("API 키")` |
| `test_chat_sends_system_param_separately` | **Anthropic 핵심 규약**: `messages.create(..., system="SYS", messages=[{"role":"user","content":"USR"}])` — system과 user가 분리 호출됨 |
| `test_sdk_exception_wrapped_as_llmapierror` | SDK가 던지는 임의 예외가 `LLMAPIError(provider="anthropic", original_error=e)`로 래핑 |
| `test_response_without_text_block_raises` | `response.content = []` 시 "텍스트 블록" 메시지 포함 `LLMAPIError` |

`_cfg(api_key)` 헬퍼로 설정 인스턴스 생성.

---

## `test_openai_provider.py`

OpenAI SDK 호출 계약.

| 테스트 | 검증 항목 |
|--------|----------|
| `test_missing_api_key_raises` | api_key 없으면 ValueError |
| `test_chat_uses_json_object_response_format` | **OpenAI 핵심**: `response_format={"type":"json_object"}`가 전달됨 / `messages=[{system}, {user}]` 순서 |
| `test_chat_with_base_url_passed_to_client` | Azure OpenAI용 `base_url` 전달 확인 |
| `test_sdk_exception_wrapped` | SDK 예외 → `LLMAPIError(provider="openai")` |

`fake_openai` 픽스처는 `openai.OpenAI = MagicMock`을 주입.

---

## `test_gemini_provider.py`

Gemini SDK 호출 계약. SDK가 `google.generativeai` 서브모듈이라 테스트 픽스처가 조금 복잡.

`fake_gemini` 픽스처:
```python
google_module = types.ModuleType("google")
genai_module = types.ModuleType("google.generativeai")
genai_module.configure = MagicMock()
genai_module.GenerativeModel = MagicMock()
google_module.generativeai = genai_module
monkeypatch.setitem(sys.modules, "google", google_module)
monkeypatch.setitem(sys.modules, "google.generativeai", genai_module)
```

| 테스트 | 검증 항목 |
|--------|----------|
| `test_missing_api_key_raises` | api_key 없으면 ValueError |
| `test_configure_called_with_api_key` | **Gemini 핵심**: 모듈 전역 `genai.configure(api_key=...)` 호출됨 |
| `test_chat_uses_system_instruction_and_json_mime` | **매 호출마다 `GenerativeModel(system_instruction=...)` 재생성** / `generation_config.response_mime_type = "application/json"` |
| `test_sdk_exception_wrapped` | SDK 예외 → `LLMAPIError(provider="gemini")` |
| `test_response_without_text_raises` | `response.text` 없으면 `LLMAPIError("텍스트")` |

---

## `test_ollama_provider.py`

유일하게 실제 `requests` 라이브러리를 사용 (네트워크 호출만 모킹).

`_cfg()` 헬퍼가 기본 Ollama 설정(`base_url="http://localhost:11434"`) 반환.

| 테스트 | 검증 항목 |
|--------|----------|
| `test_chat_success` | `requests.post`가 `/api/chat` URL에 올바른 페이로드(`model`, `format:"json"`, `stream:false`, messages 순서) 전송 |
| `test_connection_error_wrapped_with_server_hint` | `ConnectionError` → `LLMAPIError`("Ollama 서버") — 사용자 온보딩 지원 |
| `test_http_error_wrapped` | `raise_for_status()`가 던지는 `HTTPError` → `LLMAPIError` |
| `test_invalid_json_response_raises` | `response.json()` 실패 → `LLMAPIError("JSON 파싱 실패")` |
| `test_missing_message_content_raises` | 응답에 `message.content`가 없으면 `LLMAPIError("message.content")` |
| `test_base_url_trailing_slash_is_stripped` | `"http://localhost:11434/"` → `"http://localhost:11434"` |
| `test_base_url_none_defaults_to_localhost` | `base_url=None`이면 기본값(`localhost:11434`) 사용 |

`unittest.mock.patch("llm_providers.ollama_provider.requests.post", ...)`로 HTTP 계층만 가로챈다.

---

## `test_claude_cli_provider.py`

Claude Code CLI(Node.js) 호출 어댑터의 계약. CLI 설치 없이도 전부 통과해야 하므로 `shutil.which`와 `subprocess.run`을 둘 다 모킹.

**공통 픽스처** (`mock_cli`):
```python
@pytest.fixture
def mock_cli(monkeypatch):
    monkeypatch.setattr(
        "llm_providers.claude_cli_provider.shutil.which",
        lambda name: "/usr/bin/claude" if name == "claude" else None,
    )
    mock_run = MagicMock()
    monkeypatch.setattr(
        "llm_providers.claude_cli_provider.subprocess.run", mock_run,
    )
    return mock_run
```

`_ok_result(stdout, stderr="", returncode=0)`는 `subprocess.run` 반환값을 흉내 내는 `SimpleNamespace` 헬퍼.

### TestInitialization (2개)

| 테스트 | 검증 항목 |
|--------|----------|
| `test_cli_not_found_raises_import_error` | `shutil.which("claude")`가 None → `ImportError`에 `npm install -g @anthropic-ai/claude-code`와 `claude login` 안내 포함 |
| `test_successful_initialization_stores_cli_path` | CLI 경로가 `self._cli_path`에 저장, `provider_name == "claude_cli"`, `model_name == "claude-sonnet-4-5"` |

### TestChatSuccess (5개)

| 테스트 | 검증 항목 |
|--------|----------|
| `test_returns_result_field_from_json` | stdout JSON의 `result` 필드가 `chat()` 반환값 |
| `test_command_has_all_required_flags` | 커맨드에 `-p`, `--output-format json`, `--permission-mode dontAsk`, `--system-prompt <SYS>`, `--model <MODEL>` 모두 포함 |
| `test_user_prompt_passed_via_stdin` | **20KB 프롬프트가 `input=` kwarg로 stdin 전달**, 커맨드 인자에는 미포함 (Windows cmd 8191자 제한 회피) |
| `test_encoding_is_utf8_for_korean` | 한글 프롬프트·한글 응답 왕복, `encoding="utf-8"`, `text=True` |
| `test_timeout_kwarg_is_set` | `subprocess.run(..., timeout=CLI_TIMEOUT_SECONDS)` 전달 확인 |

### TestChatErrorPaths (9개)

| 테스트 | 검증 항목 |
|--------|----------|
| `test_is_error_true_raises` | JSON의 `is_error: true` → `LLMAPIError("is_error=true")` |
| `test_nonzero_returncode_raises_with_stderr` | exit 2에 stderr 포함한 에러 메시지 |
| `test_auth_error_gives_login_hint` | stderr `"not logged in"` → 에러 메시지에 **`claude login` 힌트** 포함 |
| `test_authentication_keyword_also_triggers_hint` | stderr `"authentication failed"` → 동일 힌트 |
| `test_timeout_raises_llmapierror` | `subprocess.TimeoutExpired` → `LLMAPIError("타임아웃")`, `original_error`에 원본 |
| `test_cli_missing_at_runtime_raises_llmapierror` | 생성 이후 CLI 삭제된 드문 경우 (`FileNotFoundError`) → `LLMAPIError` |
| `test_invalid_json_stdout_raises_with_snippet` | stdout이 JSON이 아니면 원본 일부(`not-json`)를 포함한 `LLMAPIError` |
| `test_missing_result_field_raises` | `result` 키 없으면 `LLMAPIError` |
| `test_result_field_not_string_raises` | `result`가 dict/list면 `LLMAPIError` |

### TestFactoryIntegration (2개)

| 테스트 | 검증 항목 |
|--------|----------|
| `test_registered_in_factory` | `create_provider(cfg)`가 `claude_cli`를 인식하여 어댑터 반환 |
| `test_install_hint_covers_cli` | CLI 미설치 시 팩토리 경로로도 `npm install` 힌트 전달 |

**설계 비고**: `_AUTH_HINT_PATTERNS`에 추가 패턴이 등록될 경우 대응 테스트도 함께 추가해야 힌트 로직의 회귀를 막을 수 있다.
