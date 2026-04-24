# AGENT.md (tests/llm_providers/)

LLM 프로바이더 계층의 테스트. 실제 SDK가 설치되지 않은 환경에서도 전부 통과하도록 SDK 모듈을 `sys.modules`에 주입하는 기법을 사용한다.

총 **26개 테스트**.

## SDK 모킹 기법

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

`monkeypatch`가 테스트 종료 시 자동으로 원상복구하므로 다른 테스트에 영향 없음.

## 파일 목록

| 파일 | 대상 | 테스트 수 |
|------|------|-----------|
| [`test_registry.py`](#test_registrypy) | `__init__.py` 팩토리 | 4 |
| [`test_anthropic_provider.py`](#test_anthropic_providerpy) | `anthropic_provider.py` | 6 |
| [`test_openai_provider.py`](#test_openai_providerpy) | `openai_provider.py` | 4 |
| [`test_gemini_provider.py`](#test_gemini_providerpy) | `gemini_provider.py` | 5 |
| [`test_ollama_provider.py`](#test_ollama_providerpy) | `ollama_provider.py` | 7 |
| `__init__.py` | 빈 파일 | — |

---

## `test_registry.py`

팩토리·레지스트리의 계약.

| 클래스 | 테스트 | 검증 항목 |
|--------|--------|----------|
| `TestRegistry` | `test_list_providers_has_all_four` | 4개 프로바이더 모두 등록 |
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
