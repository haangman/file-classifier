# AGENT.md (llm_providers/)

LLM 프로바이더 어댑터 계층. `BaseLLMProvider` 인터페이스 하나로 5개 실행 경로(4개 Python SDK + 1개 CLI subprocess)를 통합한다.

## 설계 원칙 (CLAUDE.md §3)

- **SDK 격리**: 프로바이더별 SDK는 이 디렉토리 밖으로 누출되지 않아야 한다. `llm_classifier.py`는 `BaseLLMProvider`·`LLMAPIError`만 본다.
- **3-파일 추가 규약**: 새 프로바이더는 이 디렉토리에 `<name>_provider.py` 추가 + `__init__.py`의 `PROVIDER_REGISTRY` 등록 + `config_default.yaml`의 `llm.provider_defaults`에 기본값 추가, 이 셋만으로 가능해야 한다.
- **통합 예외**: SDK별 예외(anthropic.APIError, openai.OpenAIError, requests.HTTPError, subprocess.TimeoutExpired 등)는 모두 `LLMAPIError`로 래핑하여 상위 계층이 한 가지 타입만 잡으면 된다.
- **두 가지 과금 모델**: API 종량제(anthropic/openai/gemini/ollama는 로컬 무료)와 구독 정액(`claude_cli`)을 같은 인터페이스로 사용 가능.

## 파일 목록

| 파일 | 역할 |
|------|------|
| [`base.py`](#basepy) | 추상 베이스 + 공통 예외 |
| [`__init__.py`](#__init__py) | 프로바이더 팩토리·레지스트리 |
| [`anthropic_provider.py`](#anthropic_providerpy) | Anthropic Claude (API 종량제) |
| [`openai_provider.py`](#openai_providerpy) | OpenAI GPT / Azure OpenAI |
| [`gemini_provider.py`](#gemini_providerpy) | Google Gemini |
| [`ollama_provider.py`](#ollama_providerpy) | 로컬 Ollama (SDK 없음) |
| [`claude_cli_provider.py`](#claude_cli_providerpy) | Claude Code CLI (구독 요금제, subprocess) |

프로바이더별 요약 비교:

| 프로바이더 | SDK 필요 | 과금 | system 전달 | JSON 강제 방법 | base_url 지원 |
|------------|----------|------|-------------|----------------|----------------|
| Anthropic | `anthropic` | API 종량제 | `system` 파라미터(별도) | 프롬프트로 유도 | ✅ (Proxy·게이트웨이) |
| OpenAI | `openai` | API 종량제 | `messages[0].role=system` | `response_format={"type":"json_object"}` | ✅ (Azure OpenAI) |
| Gemini | `google-generativeai` | API 종량제 | `GenerativeModel(system_instruction=...)` | `response_mime_type="application/json"` | ❌ (SDK가 사용 안 함) |
| Ollama | 없음(requests) | 로컬(무료) | `messages[0].role=system` | `format: "json"` | ✅ (원격 Ollama) |
| Claude CLI | 없음(subprocess) | **구독 Max/Pro** | `--system-prompt` | `--output-format json` | ❌ (CLI가 엔드포인트 관리) |

---

## `base.py`

**역할**: 모든 프로바이더가 구현해야 하는 최소 인터페이스. 외부 SDK 임포트 금지.

**`LLMAPIError` 예외**:
- 생성자: `message`, `provider`, `original_error=None`.
- `provider` 속성으로 어떤 프로바이더에서 발생했는지 식별 가능.
- `original_error` 속성으로 원본 예외 래핑.

**`BaseLLMProvider` 추상 클래스**:
- `__init__(self, config: LLMProviderConfig)` — 설정 저장.
- `chat(system_prompt, user_prompt) -> str` (추상) — 응답 텍스트 반환, 실패 시 `LLMAPIError` raise.
- `provider_name` (추상 property) — 프로바이더 식별 문자열.
- `model_name` (property) — `self.config.model`의 얕은 래퍼.

**의존성**: `models.LLMProviderConfig`, stdlib `abc`.

---

## `__init__.py`

**역할**: 프로바이더 팩토리. 동적 import로 SDK가 설치되지 않은 프로바이더는 사용하지 않으면 로드되지 않도록 한다.

**공개 상수**:
- `PROVIDER_REGISTRY` — `{"anthropic": "llm_providers.anthropic_provider.AnthropicProvider", ...}` 형태의 dotted-path 매핑.
- 내부 `_SDK_INSTALL_HINTS` — SDK 미설치 시 보여줄 `pip install ...` 안내.

**공개 함수**:
- `create_provider(config: LLMProviderConfig) -> BaseLLMProvider`
  - 미등록 프로바이더 → `ValueError` (유효 목록 포함).
  - SDK 미설치 → `ImportError` + `pip install ...` 안내.
  - 정상 → 프로바이더 인스턴스 반환.
- `list_providers() -> list[str]` — 등록된 프로바이더 이름 목록 (테스트/도움말용).

**재수출**: `BaseLLMProvider`, `LLMAPIError`, `create_provider`, `list_providers`, `PROVIDER_REGISTRY` (`__all__`에 명시).

---

## `anthropic_provider.py`

**역할**: Anthropic Claude 어댑터. `anthropic` SDK의 Messages API 사용.

**`AnthropicProvider` 클래스**:
- 생성자:
  - `anthropic` 모듈 import (실패 시 `ImportError` + 안내).
  - `api_key` 검증 (None이면 `ValueError` — 환경변수 `ANTHROPIC_API_KEY` 설정 안내).
  - `anthropic.Anthropic(api_key=..., [base_url=...])` 클라이언트 생성.
- `chat(system_prompt, user_prompt)`:
  - `messages.create(model, max_tokens, temperature, system=system_prompt, messages=[{"role":"user","content":user_prompt}])` 호출.
  - **`system`은 별도 파라미터**로 전달 (Anthropic API 규약). `messages` 배열에는 user 메시지만.
  - `response.content`는 list of ContentBlock — 첫 번째 `text` 블록의 `text` 속성을 반환.
  - 모든 SDK 예외를 `LLMAPIError`(provider="anthropic")로 래핑.
  - 텍스트 블록이 없으면 `LLMAPIError("텍스트 블록을 찾을 수 없음")`.
- `provider_name` → `"anthropic"`.

**테스트 전략**: SDK 모듈을 `sys.modules["anthropic"]`에 MagicMock으로 주입. 실제 SDK 설치 없이도 테스트 가능. 자세한 건 [`tests/llm_providers/AGENT.md`](../tests/llm_providers/AGENT.md).

---

## `openai_provider.py`

**역할**: OpenAI GPT / Azure OpenAI 어댑터. Chat Completions API 사용.

**`OpenAIProvider` 클래스**:
- 생성자:
  - `openai` 모듈 import (실패 시 `ImportError` + 안내).
  - `api_key` 검증 (없으면 `ValueError` — `OPENAI_API_KEY` 안내).
  - `openai.OpenAI(api_key=..., [base_url=...])` 생성. `base_url`이 있으면 Azure OpenAI/프록시로 동작.
- `chat(system_prompt, user_prompt)`:
  - `client.chat.completions.create(model, temperature, max_tokens, messages=[{system}, {user}], response_format={"type":"json_object"})` 호출.
  - **`response_format=json_object`는 OpenAI가 JSON만 반환하도록 강제**하는 기능. 이걸 사용하려면 프롬프트 어딘가에 "JSON" 단어가 포함되어야 한다(`llm_classifier._build_system_prompt`가 이 조건을 충족).
  - `response.choices[0].message.content` 반환.
  - SDK 예외 및 응답 구조 예외 모두 `LLMAPIError`(provider="openai")로 래핑.
- `provider_name` → `"openai"`.

---

## `gemini_provider.py`

**역할**: Google Gemini 어댑터. `google.generativeai` SDK 사용.

**`GeminiProvider` 클래스**:
- 생성자:
  - `google.generativeai as genai` 모듈 import (실패 시 `ImportError` + 안내).
  - `api_key` 검증 (없으면 `ValueError` — `GEMINI_API_KEY` 안내).
  - `genai.configure(api_key=...)` — **모듈 전역 설정**. Gemini SDK는 글로벌 상태라서 인스턴스가 아닌 모듈에 키를 설정.
- `chat(system_prompt, user_prompt)`:
  - **매 호출마다 `GenerativeModel(model_name=..., system_instruction=system_prompt)`를 재생성**. Gemini는 system instruction이 모델 생성 시점에 고정되므로, 호출마다 다른 system이 필요하면 재생성이 필요하다.
  - `generate_content(user_prompt, generation_config={"temperature","max_output_tokens","response_mime_type":"application/json"})` 호출.
  - `response.text`로 텍스트 추출. 없으면 `LLMAPIError`.
  - SDK 예외 모두 `LLMAPIError`(provider="gemini")로 래핑.
- `provider_name` → `"gemini"`.

**주의**: `base_url`은 사용하지 않는다 (`google.generativeai` SDK가 엔드포인트 커스텀을 지원하지 않음).

---

## `ollama_provider.py`

**역할**: 로컬 Ollama 서버 어댑터. **SDK 없이 `requests`만 사용** — 이 프로젝트의 필수 의존성이므로 추가 설치 불필요.

**상수**: `DEFAULT_BASE_URL = "http://localhost:11434"`.

**`OllamaProvider` 클래스**:
- 생성자:
  - `config.base_url` 또는 `DEFAULT_BASE_URL`에서 trailing slash 제거 후 저장.
  - API 키 불필요.
- `chat(system_prompt, user_prompt)`:
  - `POST {base_url}/api/chat` HTTP 호출.
  - 페이로드:
    ```json
    {
      "model": "...",
      "messages": [{"role":"system","content":...}, {"role":"user","content":...}],
      "format": "json",
      "stream": false,
      "options": {"temperature": ..., "num_predict": max_tokens}
    }
    ```
  - `format: "json"`으로 JSON 응답 강제. `stream: false`로 한 번에 전체 응답 수신.
  - `timeout=300` (5분) — 로컬 모델이 느릴 수 있음.
  - `requests.ConnectionError` → **서버 URL 안내 메시지** 포함 `LLMAPIError`. 사용자 온보딩 시 흔한 실수(Ollama 서버 미실행).
  - `requests.HTTPError` → 일반 `LLMAPIError`.
  - JSON 디코드 실패 → `LLMAPIError`.
  - `response_json["message"]["content"]`에서 텍스트 추출. 없으면 `LLMAPIError`.
- `provider_name` → `"ollama"`.

**원격 Ollama**: `config.base_url`을 `http://remote-host:11434`로 지정하면 SSH 터널링·VPN 뒤의 Ollama 서버 사용 가능.

---

## `claude_cli_provider.py`

**역할**: Claude Code CLI(Node.js) 어댑터. Anthropic API 종량제 **대신 Claude Max/Pro 구독 요금제**로 Claude를 호출한다. `claude login`으로 저장된 OAuth 세션을 재사용하므로 `ANTHROPIC_API_KEY` 불필요.

**사전 요구**:
- `npm install -g @anthropic-ai/claude-code`
- `claude login` (한 번, OAuth 대화형) 또는 CI에서는 `claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN` 환경변수

**상수**: `CLI_TIMEOUT_SECONDS = 600` (10분. 큰 배치 + 모델 응답 지연 여유).

**`ClaudeCliProvider` 클래스**:
- 생성자:
  - `shutil.which("claude")`로 CLI 감지. 없으면 `ImportError` + `npm install` · `claude login` 안내.
  - API 키 검증 없음 (인증은 CLI에 위임).
- `chat(system_prompt, user_prompt)`:
  - 커맨드 구성:
    ```
    claude -p
      --output-format json
      --permission-mode dontAsk
      --system-prompt "<system_prompt>"
      --model <config.model>
    ```
  - `--permission-mode dontAsk` → 툴 사용 시도가 있으면 **자동 거부** (non-interactive 블로킹 방지).
  - `--system-prompt` → Claude Code의 기본 agent 지시를 완전히 교체 (순수 분류 응답만 수신).
  - **user_prompt는 stdin으로 전달** (Windows 커맨드라인 8191자 제한과 특수문자 이스케이프 회피).
  - `subprocess.run(..., text=True, encoding="utf-8", timeout=CLI_TIMEOUT_SECONDS)`.
  - 응답 처리:
    - `returncode != 0` → stderr에 `"not logged in"`·`"authentication"` 등 키워드가 있으면 `claude login` 힌트 포함한 `LLMAPIError`. 그 외에는 exit 코드·stderr 포함 `LLMAPIError`.
    - stdout을 `json.loads()` → `{"result": "...", "session_id": ..., "is_error": ...}`.
    - `is_error: true` → `LLMAPIError` (rate limit, 구독 한도 초과 등).
    - JSON 파싱 실패 → stdout 일부(300자) 포함한 `LLMAPIError`.
    - `result` 필드가 없거나 문자열이 아니면 `LLMAPIError`.
  - `subprocess.TimeoutExpired` → `LLMAPIError("타임아웃")`.
  - `FileNotFoundError` (생성 후 CLI 삭제된 드문 경우) → `LLMAPIError`.
- `provider_name` → `"claude_cli"`.

**보조 함수**:
- `_looks_like_auth_error(stderr)` — 소문자 stderr가 `_AUTH_HINT_PATTERNS`(not logged in / authentication / unauthenticated / please log in / login required) 중 하나라도 포함하면 True.

**트레이드오프**:
- **속도**: 매 호출마다 Node.js 프로세스 기동(~수백 ms). 배치 크기(기본 20)로 오버헤드 희석.
- **구독 한도**: 분당/일일 사용량 한도에 걸리면 `is_error=true`로 돌아와 `LLMAPIError` 재시도 체인이 자동 백오프한다.
- **버전 호환성**: CLI의 플래그 이름이 변경되면 어댑터 수정 필요. 현재 검증된 플래그: `-p`, `--output-format`, `--permission-mode`, `--system-prompt`, `--model`.

**에러 메시지 전략**: `ollama_provider.py`가 "Ollama 서버 미실행"을 안내하듯, 여기서는 "구독 로그인 필요"를 안내. 사용자 온보딩 시 가장 흔한 실수를 첫 에러 메시지에 즉시 드러낸다.
