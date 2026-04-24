"""llm_classifier.py 테스트 (BaseLLMProvider 모킹)."""

from __future__ import annotations

import io
import json
import logging
from unittest.mock import MagicMock

import pytest

from config_loader import (
    AppConfig,
    CollectorConfig,
    LoggingConfig,
    OutputConfig,
    PathRule,
    PromptConfig,
    RuleConfig,
)
from llm_classifier import (
    _build_system_prompt,
    _build_user_prompt,
    _build_verification_prompt,
    _call_llm_with_retry,
    _extract_json_list,
    _parse_llm_response,
    _parse_verification_response,
    classify_by_llm,
    verify_path_classifications,
)
from llm_providers import BaseLLMProvider, LLMAPIError
from models import (
    Category,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    LLMProviderConfig,
)
from progress import ProgressDisplay


# ─────────────────────────────────────────────────────────
# 픽스처
# ─────────────────────────────────────────────────────────

def _make_app_config(batch_size=2, retry_batch_size=2, max_retries=2,
                     retry_base_delay=0.0) -> AppConfig:
    llm = LLMProviderConfig(
        provider="fake", model="test", api_key="k", base_url=None,
        batch_size=batch_size, retry_batch_size=retry_batch_size,
        max_retries=max_retries, retry_base_delay=retry_base_delay,
    )
    return AppConfig(
        llm=llm,
        collector=CollectorConfig(10, 512, 1_000_000, set(), True),
        prompt=PromptConfig(preview_lines=10, retry_preview_lines=30,
                            context_examples_per_category=2),
        categories={c.value: "" for c in Category},
        rules=RuleConfig({}, {}, [], [], set(), []),
        output=OutputConfig("./out", "r.json", "r.html", "r.log"),
        logging=LoggingConfig("INFO", "DEBUG", 1024, 1),
    )


def _fm(path: str, ext: str = ".py", preview: list[str] | None = None) -> FileMetadata:
    filename = path.rsplit("/", 1)[-1]
    return FileMetadata(
        path=path, filename=filename, extension=ext, size_bytes=100,
        preview_lines=preview or [], directory=path.rsplit("/", 1)[0] if "/" in path else "",
        is_binary=False,
    )


def _make_result(path: str, cat: Category = Category.DOC,
                 reason: str = "path rule docs/") -> ClassificationResult:
    return ClassificationResult(
        file=_fm(path), category=cat, confidence=Confidence.MEDIUM,
        method=ClassificationMethod.RULE_PATH, reason=reason,
    )


class FakeProvider(BaseLLMProvider):
    """chat()이 미리 설정된 응답 시퀀스를 반환하는 테스트용 프로바이더."""

    def __init__(self, responses: list, config: LLMProviderConfig | None = None):
        super().__init__(config or LLMProviderConfig(
            provider="fake", model="test", api_key="k", base_url=None,
        ))
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "fake"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if not self._responses:
            raise LLMAPIError("no responses queued", provider="fake")
        r = self._responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def progress():
    return ProgressDisplay(verbose=False, stream=io.StringIO())


@pytest.fixture
def logger():
    lg = logging.getLogger(f"test-llm-{id(object())}")
    lg.handlers.clear()
    lg.setLevel(logging.DEBUG)
    return lg


# ─────────────────────────────────────────────────────────
# JSON 추출
# ─────────────────────────────────────────────────────────

class TestExtractJsonList:
    def test_plain_array(self, logger):
        assert _extract_json_list('[{"a":1}]', logger) == [{"a": 1}]

    def test_markdown_fence(self, logger):
        text = '```json\n[{"a":1}]\n```'
        assert _extract_json_list(text, logger) == [{"a": 1}]

    def test_generic_fence(self, logger):
        text = '```\n[{"a":1}]\n```'
        assert _extract_json_list(text, logger) == [{"a": 1}]

    def test_dict_wrapping_extracts_first_list(self, logger):
        text = '{"results": [{"a":1}], "meta": "x"}'
        assert _extract_json_list(text, logger) == [{"a": 1}]

    def test_surrounding_text_with_brackets(self, logger):
        text = 'Here is: [{"a":1}] done.'
        assert _extract_json_list(text, logger) == [{"a": 1}]

    def test_invalid_returns_none(self, logger):
        assert _extract_json_list("nonsense", logger) is None

    def test_empty_returns_none(self, logger):
        assert _extract_json_list("", logger) is None

    def test_dict_without_list_returns_none(self, logger):
        assert _extract_json_list('{"a": 1}', logger) is None


# ─────────────────────────────────────────────────────────
# 검증 프롬프트/파싱
# ─────────────────────────────────────────────────────────

class TestVerificationPrompt:
    def test_includes_categories_and_json_format(self):
        batch = [_make_result("docs/a.md")]
        sys_prompt, user_prompt = _build_verification_prompt(
            batch, {c.value: "" for c in Category}
        )
        assert "Source" in sys_prompt
        assert "Others" in sys_prompt
        assert "JSON" in sys_prompt or "agree" in sys_prompt
        assert "docs/a.md" in user_prompt
        assert "current_category: Doc" in user_prompt


class TestParseVerificationResponse:
    def test_agree_becomes_rule_path_verified_high(self, logger):
        batch = [_make_result("docs/a.md")]
        response = json.dumps([
            {"path": "docs/a.md", "agree": True, "suggested_category": None,
             "reason": "ok"}
        ])
        results = _parse_verification_response(response, batch, logger)
        assert len(results) == 1
        r = results[0]
        assert r.confidence is Confidence.HIGH
        assert r.method is ClassificationMethod.RULE_PATH_VERIFIED
        assert r.category is Category.DOC

    def test_disagree_becomes_llm_reclassified(self, logger):
        batch = [_make_result("docs/generate.py")]
        response = json.dumps([
            {"path": "docs/generate.py", "agree": False,
             "suggested_category": "Build", "reason": "Sphinx 빌드 스크립트"}
        ])
        results = _parse_verification_response(response, batch, logger)
        assert results[0].method is ClassificationMethod.LLM_RECLASSIFIED
        assert results[0].category is Category.BUILD
        assert results[0].confidence is Confidence.HIGH

    def test_invalid_suggested_category_falls_back(self, logger):
        batch = [_make_result("docs/x.md")]
        response = json.dumps([
            {"path": "docs/x.md", "agree": False,
             "suggested_category": "NotACategory", "reason": "x"}
        ])
        results = _parse_verification_response(response, batch, logger)
        # 원래 medium 결과 유지
        assert results[0].confidence is Confidence.MEDIUM
        assert results[0].method is ClassificationMethod.RULE_PATH

    def test_parsing_failure_keeps_original(self, logger):
        """응답 파싱 실패 시 원래 medium 결과를 유지해야 한다 (plan.md §15)."""
        batch = [_make_result("docs/a.md")]
        results = _parse_verification_response("not json at all", batch, logger)
        assert results == batch

    def test_missing_path_in_response_keeps_original(self, logger):
        batch = [_make_result("docs/a.md"), _make_result("docs/b.md")]
        # 첫 파일만 응답에 포함
        response = json.dumps([
            {"path": "docs/a.md", "agree": True, "reason": "ok"}
        ])
        results = _parse_verification_response(response, batch, logger)
        assert results[0].method is ClassificationMethod.RULE_PATH_VERIFIED
        assert results[1].method is ClassificationMethod.RULE_PATH  # 변경 없음


class TestVerifyPathClassifications:
    def test_empty_input_returns_empty(self, progress, logger):
        cfg = _make_app_config()
        result = verify_path_classifications(FakeProvider([]), [], cfg, progress, logger)
        assert result == []

    def test_batches_processed(self, progress, logger):
        cfg = _make_app_config(batch_size=2)
        batch_response = json.dumps([
            {"path": "docs/a.md", "agree": True, "reason": "ok"},
            {"path": "docs/b.md", "agree": True, "reason": "ok"},
        ])
        provider = FakeProvider([batch_response, batch_response])
        medium = [_make_result(f"docs/{c}.md") for c in "abcd"]
        # 수동 배치 조정: 2/2 로 나뉨
        cfg.llm.batch_size = 2
        provider._responses = [
            json.dumps([
                {"path": "docs/a.md", "agree": True, "reason": "ok"},
                {"path": "docs/b.md", "agree": True, "reason": "ok"},
            ]),
            json.dumps([
                {"path": "docs/c.md", "agree": True, "reason": "ok"},
                {"path": "docs/d.md", "agree": True, "reason": "ok"},
            ]),
        ]
        results = verify_path_classifications(provider, medium, cfg, progress, logger)
        assert len(results) == 4
        assert all(r.method is ClassificationMethod.RULE_PATH_VERIFIED for r in results)

    def test_api_failure_falls_back_to_original(self, progress, logger):
        cfg = _make_app_config(max_retries=1)
        provider = FakeProvider([LLMAPIError("boom", "fake")])
        medium = [_make_result("docs/a.md")]
        results = verify_path_classifications(provider, medium, cfg, progress, logger)
        # API 실패 → 원래 medium 유지
        assert results[0].method is ClassificationMethod.RULE_PATH
        assert results[0].confidence is Confidence.MEDIUM


# ─────────────────────────────────────────────────────────
# 분류 프롬프트/파싱
# ─────────────────────────────────────────────────────────

class TestClassificationPrompt:
    def test_system_prompt_has_json_word_for_openai(self):
        prompt = _build_system_prompt({"Source": "", "Others": ""})
        assert "JSON" in prompt  # OpenAI response_format=json_object 요구사항

    def test_user_prompt_includes_context_samples(self):
        context = [
            ClassificationResult(
                file=_fm(f"src/a{i}.py"),
                category=Category.SOURCE, confidence=Confidence.HIGH,
                method=ClassificationMethod.RULE_EXTENSION, reason="",
            ) for i in range(10)
        ]
        batch = [_fm("unknown.xyz")]
        prompt_cfg = PromptConfig(
            preview_lines=5, retry_preview_lines=10,
            context_examples_per_category=3,
        )
        prompt = _build_user_prompt(batch, context, prompt_cfg)
        assert "Source" in prompt
        # 카테고리당 3개만 포함
        assert prompt.count("src/a") == 3

    def test_user_prompt_truncates_preview_lines(self):
        batch = [_fm("x.py", preview=[f"line{i}" for i in range(100)])]
        cfg = PromptConfig(preview_lines=5, retry_preview_lines=10,
                           context_examples_per_category=3)
        prompt = _build_user_prompt(batch, None, cfg)
        assert "line4" in prompt
        assert "line5" not in prompt


class TestParseLlmResponse:
    def test_valid_response(self, logger):
        batch = [_fm("a.py")]
        response = json.dumps([
            {"path": "a.py", "category": "Source", "confidence": "high",
             "reason": "python source"}
        ])
        results = _parse_llm_response(response, batch, logger)
        assert results[0].category is Category.SOURCE
        assert results[0].confidence is Confidence.HIGH
        assert results[0].method is ClassificationMethod.LLM_BATCH

    def test_parse_failure_batch_becomes_others_low(self, logger):
        batch = [_fm("a.py"), _fm("b.py")]
        results = _parse_llm_response("garbage", batch, logger)
        assert all(r.category is Category.OTHERS for r in results)
        assert all(r.confidence is Confidence.LOW for r in results)
        assert all("needs-review" in r.tags for r in results)

    def test_missing_file_in_response_becomes_others_low(self, logger):
        batch = [_fm("a.py"), _fm("b.py")]
        response = json.dumps([
            {"path": "a.py", "category": "Source", "confidence": "high", "reason": ""}
        ])
        results = _parse_llm_response(response, batch, logger)
        assert results[0].category is Category.SOURCE
        assert results[1].category is Category.OTHERS
        assert "needs-review" in results[1].tags


# ─────────────────────────────────────────────────────────
# 재시도 로직
# ─────────────────────────────────────────────────────────

class TestCallLLMWithRetry:
    def test_immediate_success(self, progress, logger):
        cfg = _make_app_config()
        provider = FakeProvider(["success"])
        assert _call_llm_with_retry(
            provider, "s", "u", cfg.llm, progress, logger, batch_num=1
        ) == "success"
        assert len(provider.calls) == 1

    def test_retries_on_llm_error(self, progress, logger):
        cfg = _make_app_config(max_retries=3, retry_base_delay=0.0)
        provider = FakeProvider([
            LLMAPIError("err1", "fake"),
            LLMAPIError("err2", "fake"),
            "ok",
        ])
        result = _call_llm_with_retry(
            provider, "s", "u", cfg.llm, progress, logger, batch_num=1
        )
        assert result == "ok"
        assert len(provider.calls) == 3

    def test_all_retries_exhausted_raises(self, progress, logger):
        cfg = _make_app_config(max_retries=2, retry_base_delay=0.0)
        provider = FakeProvider([
            LLMAPIError("err", "fake"),
            LLMAPIError("err", "fake"),
        ])
        with pytest.raises(LLMAPIError):
            _call_llm_with_retry(
                provider, "s", "u", cfg.llm, progress, logger, batch_num=1
            )


# ─────────────────────────────────────────────────────────
# 엔드투엔드 분류
# ─────────────────────────────────────────────────────────

class TestClassifyByLLM:
    def test_empty_returns_empty(self, progress, logger):
        cfg = _make_app_config()
        assert classify_by_llm(FakeProvider([]), [], cfg, None, progress, logger) == []

    def test_happy_path_single_batch(self, progress, logger):
        cfg = _make_app_config(batch_size=10)
        provider = FakeProvider([
            json.dumps([
                {"path": "x.py", "category": "Source", "confidence": "high", "reason": ""},
                {"path": "y.md", "category": "Doc", "confidence": "high", "reason": ""},
            ]),
        ])
        files = [_fm("x.py"), _fm("y.md", ext=".md")]
        results = classify_by_llm(provider, files, cfg, None, progress, logger)
        assert len(results) == 2
        assert {r.category for r in results} == {Category.SOURCE, Category.DOC}

    def test_low_confidence_triggers_retry(self, progress, logger):
        cfg = _make_app_config(batch_size=10, retry_batch_size=10,
                               max_retries=1, retry_base_delay=0.0)
        # 첫 응답: low, 재시도 응답: high
        provider = FakeProvider([
            json.dumps([
                {"path": "x.xyz", "category": "Others", "confidence": "low", "reason": ""},
            ]),
            json.dumps([
                {"path": "x.xyz", "category": "Config", "confidence": "high", "reason": ""},
            ]),
        ])
        files = [_fm("x.xyz", ext=".xyz")]
        results = classify_by_llm(provider, files, cfg, None, progress, logger)
        assert len(results) == 1
        r = results[0]
        assert r.method is ClassificationMethod.LLM_RETRY
        assert r.confidence is Confidence.HIGH
        assert r.category is Category.CONFIG

    def test_still_low_after_retry_becomes_others_needs_review(self, progress, logger):
        cfg = _make_app_config(batch_size=10, retry_batch_size=10,
                               max_retries=1, retry_base_delay=0.0)
        provider = FakeProvider([
            json.dumps([
                {"path": "x.xyz", "category": "Source", "confidence": "low", "reason": ""},
            ]),
            json.dumps([
                {"path": "x.xyz", "category": "Source", "confidence": "low", "reason": ""},
            ]),
        ])
        files = [_fm("x.xyz", ext=".xyz")]
        results = classify_by_llm(provider, files, cfg, None, progress, logger)
        r = results[0]
        assert r.category is Category.OTHERS
        assert r.confidence is Confidence.LOW
        assert "needs-review" in r.tags
        assert r.method is ClassificationMethod.LLM_RETRY

    def test_batch_api_failure_falls_back_to_others(self, progress, logger):
        cfg = _make_app_config(batch_size=10, max_retries=1, retry_base_delay=0.0)
        provider = FakeProvider([LLMAPIError("down", "fake")])
        files = [_fm("x.py")]
        results = classify_by_llm(provider, files, cfg, None, progress, logger)
        assert results[0].category is Category.OTHERS
        assert results[0].confidence is Confidence.LOW
        assert "needs-review" in results[0].tags
