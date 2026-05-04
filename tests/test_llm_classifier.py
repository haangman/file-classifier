"""llm_classifier.py 테스트 (BaseLLMProvider 모킹).

신 형식:
- 카테고리는 사용자 정의 list[CategoryDefinition]
- 프롬프트는 config.prompts 템플릿 (플레이스홀더 자동 치환)
- fallback_category로 알 수 없는 카테고리/실패 처리
"""

from __future__ import annotations

import io
import json
import logging
from unittest.mock import MagicMock

import pytest

from config_loader import (
    AppConfig,
    CategoryDefinition,
    CategoryRules,
    CollectorConfig,
    LoggingConfig,
    OutputConfig,
    PathRule,
    PromptConfig,
    PromptTemplates,
    RuleMeta,
)
import llm_classifier
from llm_classifier import (
    _CLASSIFY_RESPONSE_FORMAT,
    _VERIFY_RESPONSE_FORMAT,
    _extract_json_list,
    _format_categories_block,
    _parse_llm_response,
    _parse_verification_response,
    _render_classify_system,
    _render_classify_user,
    _render_classify_user_for_batch,
    _render_verify_prompts,
    classify_by_llm,
    make_fallback_result,
    verify_path_classifications,
)
from llm_providers import BaseLLMProvider, LLMAPIError
from models import (
    CategorySpec,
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

_DEFAULT_CATS = [
    ("Source", "src code"),
    ("Vendor", "third-party libs"),
    ("Build", "build configs"),
    ("Config", "tool configs"),
    ("Infra", "infra/CI"),
    ("Test", "self tests"),
    ("Asset", "static assets"),
    ("Doc", "docs"),
    ("Others", "fallback"),
]


def _make_categories(specs: list[tuple[str, str]] = None) -> list[CategoryDefinition]:
    """간이 helper. (name, description) 튜플 리스트 → CategoryDefinition 리스트."""
    use = specs if specs is not None else _DEFAULT_CATS
    return [
        CategoryDefinition(
            spec=CategorySpec(name=n, description=d, color="#888888"),
            rules=CategoryRules(),
        )
        for n, d in use
    ]


def _make_app_config(batch_size=2, retry_batch_size=2, max_retries=2,
                     retry_base_delay=0.0,
                     prompts: PromptTemplates | None = None,
                     categories: list[CategoryDefinition] | None = None,
                     fallback_category: str = "Others") -> AppConfig:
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
        categories=categories or _make_categories(),
        fallback_category=fallback_category,
        rule_meta=RuleMeta(),
        prompts=prompts or PromptTemplates("", "", "", ""),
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


def _make_result(path: str, cat: str = "Doc",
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
# 카테고리 블록 / 프롬프트 렌더링
# ─────────────────────────────────────────────────────────

class TestFormatCategoriesBlock:
    def test_includes_name_and_description(self):
        cats = [
            CategoryDefinition(
                spec=CategorySpec(name="Source", description="src code", color="#000"),
                rules=CategoryRules(),
            ),
            CategoryDefinition(
                spec=CategorySpec(name="Doc", description="docs", color="#111"),
                rules=CategoryRules(),
            ),
        ]
        block = _format_categories_block(cats)
        assert "Source" in block
        assert "src code" in block
        assert "Doc" in block

    def test_includes_examples_and_counter_examples(self):
        cats = [
            CategoryDefinition(
                spec=CategorySpec(
                    name="Source", description="d", color="#000",
                    examples=("src/a.py",),
                    counter_examples=("docs/x.py",),
                ),
                rules=CategoryRules(),
            ),
        ]
        block = _format_categories_block(cats)
        assert "src/a.py" in block
        assert "docs/x.py" in block

    def test_multiline_description_is_indented(self):
        """multi-line description의 이어지는 줄은 2-space로 들여써서 bullet 안에 머문다."""
        cats = [
            CategoryDefinition(
                spec=CategorySpec(
                    name="Source",
                    description="첫 줄.\n둘째 줄.\n셋째 줄.",
                    color="#000",
                ),
                rules=CategoryRules(),
            ),
        ]
        block = _format_categories_block(cats)
        # 첫 줄은 bullet 라인에 붙어 있다
        assert "- **Source**: 첫 줄." in block
        # 이어지는 줄은 2-space 들여쓰기로 시작
        assert "\n  둘째 줄." in block
        assert "\n  셋째 줄." in block


class TestRenderClassifySystem:
    def test_default_template_synthesizes_safe_default(self):
        cats = _make_categories([("Source", "src"), ("Others", "fallback")])
        prompts = PromptTemplates("", "", "", "")
        sys_out = _render_classify_system(prompts, cats)
        assert "Source" in sys_out
        assert "## 응답 형식" in sys_out
        assert "JSON" in sys_out

    def test_template_with_placeholders_substituted(self):
        cats = _make_categories([("Source", "src"), ("Others", "fb")])
        prompts = PromptTemplates(
            classify_system="너는 도메인 분류기다.\n{{categories_block}}\n{{response_format}}",
            classify_user="", verify_system="", verify_user="",
        )
        sys_out = _render_classify_system(prompts, cats)
        assert "너는 도메인 분류기다." in sys_out
        assert "Source" in sys_out
        assert "## 응답 형식" in sys_out

    def test_response_format_auto_appended_if_missing(self):
        """사용자가 {{response_format}}을 빼먹어도 코드가 자동 부착해 파서 보호."""
        cats = _make_categories([("Source", "")])
        prompts = PromptTemplates(
            classify_system="자유로운 본문\n{{categories_block}}",
            classify_user="", verify_system="", verify_user="",
        )
        sys_out = _render_classify_system(prompts, cats)
        assert "## 응답 형식" in sys_out
        # 카테고리도 들어가 있어야
        assert "Source" in sys_out

    def test_categories_block_appended_if_user_omitted(self):
        cats = _make_categories([("Source", "src")])
        prompts = PromptTemplates(
            classify_system="본문만 있음.\n{{response_format}}",
            classify_user="", verify_system="", verify_user="",
        )
        sys_out = _render_classify_system(prompts, cats)
        assert "Source" in sys_out
        assert "## 응답 형식" in sys_out

    def test_unknown_placeholder_cleared(self):
        cats = _make_categories([("Source", "")])
        prompts = PromptTemplates(
            classify_system="본문 {{unknown}} 끝\n{{categories_block}}\n{{response_format}}",
            classify_user="", verify_system="", verify_user="",
        )
        sys_out = _render_classify_system(prompts, cats)
        assert "{{unknown}}" not in sys_out
        assert "{{" not in sys_out


class TestRenderClassifyUser:
    def test_default_template_with_files(self):
        prompts = PromptTemplates("", "", "", "")
        cfg = PromptConfig(preview_lines=5, retry_preview_lines=10,
                           context_examples_per_category=2)
        batch = [_fm("x.py", preview=["import os"])]
        out = _render_classify_user(batch, None, prompts, cfg)
        assert "x.py" in out
        assert "import os" in out

    def test_user_template_with_file_list_placeholder(self):
        prompts = PromptTemplates(
            classify_system="", classify_user="대상:\n{{file_list}}",
            verify_system="", verify_user="",
        )
        cfg = PromptConfig(preview_lines=5, retry_preview_lines=10,
                           context_examples_per_category=2)
        batch = [_fm("x.py")]
        out = _render_classify_user(batch, None, prompts, cfg)
        assert out.startswith("대상:")
        assert "x.py" in out

    def test_preview_lines_truncated(self):
        prompts = PromptTemplates("", "", "", "")
        cfg = PromptConfig(preview_lines=5, retry_preview_lines=10,
                           context_examples_per_category=3)
        batch = [_fm("x.py", preview=[f"line{i}" for i in range(100)])]
        out = _render_classify_user(batch, None, prompts, cfg)
        assert "line4" in out
        assert "line5" not in out


class TestRenderVerifyPrompts:
    def test_includes_categories_and_response_format(self):
        cats = _make_categories([("Source", "src"), ("Doc", "docs")])
        prompts = PromptTemplates("", "", "", "")
        batch = [_make_result("docs/a.md")]
        sys_p, user_p = _render_verify_prompts(batch, prompts, cats)
        assert "Source" in sys_p
        assert "Doc" in sys_p
        assert "agree" in sys_p
        assert "docs/a.md" in user_p
        assert "current_category: Doc" in user_p


# ─────────────────────────────────────────────────────────
# 검증 응답 파싱
# ─────────────────────────────────────────────────────────

class TestParseVerificationResponse:
    def test_agree_becomes_rule_path_verified_high(self, logger):
        valid = {"Source", "Vendor", "Doc", "Others"}
        batch = [_make_result("docs/a.md")]
        response = json.dumps([
            {"path": "docs/a.md", "agree": True,
             "suggested_category": None, "reason": "ok"}
        ])
        results = _parse_verification_response(response, batch, valid, logger)
        assert len(results) == 1
        r = results[0]
        assert r.confidence is Confidence.HIGH
        assert r.method is ClassificationMethod.RULE_PATH_VERIFIED
        assert r.category == "Doc"

    def test_disagree_becomes_llm_reclassified(self, logger):
        valid = {"Build", "Doc", "Others"}
        batch = [_make_result("docs/generate.py")]
        response = json.dumps([
            {"path": "docs/generate.py", "agree": False,
             "suggested_category": "Build", "reason": "Sphinx 빌드 스크립트"}
        ])
        results = _parse_verification_response(response, batch, valid, logger)
        assert results[0].method is ClassificationMethod.LLM_RECLASSIFIED
        assert results[0].category == "Build"
        assert results[0].confidence is Confidence.HIGH

    def test_invalid_suggested_category_falls_back(self, logger):
        valid = {"Doc", "Others"}
        batch = [_make_result("docs/x.md")]
        response = json.dumps([
            {"path": "docs/x.md", "agree": False,
             "suggested_category": "NotACategory", "reason": "x"}
        ])
        results = _parse_verification_response(response, batch, valid, logger)
        # 알 수 없는 카테고리 → 원래 medium 유지
        assert results[0].confidence is Confidence.MEDIUM
        assert results[0].method is ClassificationMethod.RULE_PATH

    def test_parsing_failure_keeps_original(self, logger):
        valid = {"Doc"}
        batch = [_make_result("docs/a.md")]
        results = _parse_verification_response("not json at all", batch, valid, logger)
        assert results == batch

    def test_missing_path_in_response_keeps_original(self, logger):
        valid = {"Doc"}
        batch = [_make_result("docs/a.md"), _make_result("docs/b.md")]
        response = json.dumps([
            {"path": "docs/a.md", "agree": True, "reason": "ok"}
        ])
        results = _parse_verification_response(response, batch, valid, logger)
        assert results[0].method is ClassificationMethod.RULE_PATH_VERIFIED
        assert results[1].method is ClassificationMethod.RULE_PATH


class TestVerifyPathClassifications:
    def test_empty_input_returns_empty(self, progress, logger):
        cfg = _make_app_config()
        result = verify_path_classifications(FakeProvider([]), [], cfg, progress, logger)
        assert result == []

    def test_batches_processed(self, progress, logger):
        cfg = _make_app_config(batch_size=2)
        provider = FakeProvider([
            json.dumps([
                {"path": "docs/a.md", "agree": True, "reason": "ok"},
                {"path": "docs/b.md", "agree": True, "reason": "ok"},
            ]),
            json.dumps([
                {"path": "docs/c.md", "agree": True, "reason": "ok"},
                {"path": "docs/d.md", "agree": True, "reason": "ok"},
            ]),
        ])
        medium = [_make_result(f"docs/{c}.md") for c in "abcd"]
        results = verify_path_classifications(provider, medium, cfg, progress, logger)
        assert len(results) == 4
        assert all(r.method is ClassificationMethod.RULE_PATH_VERIFIED for r in results)

    def test_api_failure_falls_back_to_original(self, progress, logger):
        cfg = _make_app_config(max_retries=1)
        provider = FakeProvider([LLMAPIError("boom", "fake")])
        medium = [_make_result("docs/a.md")]
        results = verify_path_classifications(provider, medium, cfg, progress, logger)
        assert results[0].method is ClassificationMethod.RULE_PATH
        assert results[0].confidence is Confidence.MEDIUM


# ─────────────────────────────────────────────────────────
# 분류 응답 파싱 + fallback_category
# ─────────────────────────────────────────────────────────

class TestParseLlmResponse:
    def test_valid_response(self, logger):
        valid = {"Source", "Doc", "Others"}
        batch = [_fm("a.py")]
        response = json.dumps([
            {"path": "a.py", "category": "Source", "confidence": "high",
             "reason": "python source"}
        ])
        results = _parse_llm_response(response, batch, valid, "Others", logger)
        assert results[0].category == "Source"
        assert results[0].confidence is Confidence.HIGH
        assert results[0].method is ClassificationMethod.LLM_BATCH

    def test_unknown_category_uses_fallback(self, logger):
        valid = {"Source", "Others"}
        batch = [_fm("a.py")]
        response = json.dumps([
            {"path": "a.py", "category": "NotInList", "confidence": "high",
             "reason": ""}
        ])
        results = _parse_llm_response(response, batch, valid, "Others", logger)
        assert results[0].category == "Others"
        assert results[0].confidence is Confidence.LOW
        assert "needs-review" in results[0].tags

    def test_parse_failure_batch_becomes_fallback_low(self, logger):
        valid = {"Source", "Others"}
        batch = [_fm("a.py"), _fm("b.py")]
        results = _parse_llm_response("garbage", batch, valid, "Others", logger)
        assert all(r.category == "Others" for r in results)
        assert all(r.confidence is Confidence.LOW for r in results)
        assert all("needs-review" in r.tags for r in results)

    def test_custom_fallback_category(self, logger):
        """fallback_category가 사용자 정의 카테고리여도 동작."""
        valid = {"보안", "성능", "기타"}
        batch = [_fm("x.py")]
        results = _parse_llm_response("garbage", batch, valid, "기타", logger)
        assert results[0].category == "기타"

    def test_missing_file_in_response_becomes_fallback(self, logger):
        valid = {"Source", "Others"}
        batch = [_fm("a.py"), _fm("b.py")]
        response = json.dumps([
            {"path": "a.py", "category": "Source", "confidence": "high", "reason": ""}
        ])
        results = _parse_llm_response(response, batch, valid, "Others", logger)
        assert results[0].category == "Source"
        assert results[1].category == "Others"
        assert "needs-review" in results[1].tags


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
        assert {r.category for r in results} == {"Source", "Doc"}

    def test_low_confidence_triggers_retry(self, progress, logger):
        cfg = _make_app_config(batch_size=10, retry_batch_size=10,
                               max_retries=1, retry_base_delay=0.0)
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
        assert r.category == "Config"

    def test_still_low_after_retry_becomes_fallback_needs_review(self, progress, logger):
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
        assert r.category == "Others"  # fallback_category
        assert r.confidence is Confidence.LOW
        assert "needs-review" in r.tags
        assert r.method is ClassificationMethod.LLM_RETRY

    def test_batch_api_failure_falls_back(self, progress, logger):
        cfg = _make_app_config(batch_size=10, max_retries=1, retry_base_delay=0.0)
        provider = FakeProvider([LLMAPIError("down", "fake")])
        files = [_fm("x.py")]
        results = classify_by_llm(provider, files, cfg, None, progress, logger)
        assert results[0].category == "Others"
        assert results[0].confidence is Confidence.LOW
        assert "needs-review" in results[0].tags

    def test_user_prompt_template_used(self, progress, logger):
        """사용자가 정의한 user_prompt_template이 실제 호출에 반영된다."""
        prompts = PromptTemplates(
            classify_system="너는 분류기다.\n{{categories_block}}\n{{response_format}}",
            classify_user="DOMAIN_TONE\n{{file_list}}",
            verify_system="", verify_user="",
        )
        cfg = _make_app_config(batch_size=10, prompts=prompts)
        provider = FakeProvider([
            json.dumps([
                {"path": "x.py", "category": "Source", "confidence": "high", "reason": ""}
            ])
        ])
        files = [_fm("x.py")]
        classify_by_llm(provider, files, cfg, None, progress, logger)
        sys_sent, user_sent = provider.calls[0]
        assert "너는 분류기다." in sys_sent
        assert "DOMAIN_TONE" in user_sent

    def test_custom_fallback_category(self, progress, logger):
        """사용자 정의 fallback_category가 batch 실패 시 사용된다."""
        cats = _make_categories([("보안", "security"), ("기타", "fallback")])
        cfg = _make_app_config(
            batch_size=10, max_retries=1, retry_base_delay=0.0,
            categories=cats, fallback_category="기타",
        )
        provider = FakeProvider([LLMAPIError("down", "fake")])
        files = [_fm("x.py")]
        results = classify_by_llm(provider, files, cfg, None, progress, logger)
        assert results[0].category == "기타"


# ─────────────────────────────────────────────────────────
# 헬퍼
# ─────────────────────────────────────────────────────────

class TestMakeFallbackResult:
    def test_uses_provided_fallback_category(self):
        r = make_fallback_result(_fm("x.py"), "boom", "Others")
        assert r.category == "Others"
        assert r.confidence is Confidence.LOW
        assert "needs-review" in r.tags

    def test_custom_fallback(self):
        r = make_fallback_result(_fm("x.py"), "boom", "기타")
        assert r.category == "기타"


# ─────────────────────────────────────────────────────────
# context_examples 캐싱 (1회 렌더링 회귀 방지)
# ─────────────────────────────────────────────────────────

class TestContextExamplesCachedAcrossBatches:
    def test_format_context_examples_called_once_for_multiple_batches(
        self, progress, logger, monkeypatch,
    ):
        """배치가 N개여도 _format_context_examples는 1번만 호출되어야 한다."""
        call_count = {"n": 0}
        original = llm_classifier._format_context_examples

        def counting(*args, **kwargs):
            call_count["n"] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(llm_classifier, "_format_context_examples", counting)

        config = _make_app_config(batch_size=2)
        files = [_fm(f"f{i}.unknown", ext=".unknown") for i in range(5)]
        context = [_make_result(f"src/{i}.py", cat="Source") for i in range(3)]

        # 3 배치 분량의 응답 (모두 high → retry 없음)
        responses = []
        for batch_files in (files[0:2], files[2:4], files[4:5]):
            responses.append(json.dumps([
                {"path": f.path, "category": "Source",
                 "confidence": "high", "reason": "x"}
                for f in batch_files
            ]))
        provider = FakeProvider(responses)

        classify_by_llm(provider, files, config, context, progress, logger)

        # 3 배치이지만 context는 1번만 포맷
        assert call_count["n"] == 1

    def test_all_batches_receive_same_context_block(
        self, progress, logger,
    ):
        """모든 메인 분류 배치 user_prompt에 동일한 context_examples 블록 포함."""
        config = _make_app_config(batch_size=2)
        files = [_fm(f"f{i}.unknown", ext=".unknown") for i in range(4)]
        context = [
            _make_result("src/a.py", cat="Source"),
            _make_result("docs/b.md", cat="Doc"),
        ]

        responses = []
        for batch_files in (files[0:2], files[2:4]):
            responses.append(json.dumps([
                {"path": f.path, "category": "Source",
                 "confidence": "high", "reason": "x"}
                for f in batch_files
            ]))
        provider = FakeProvider(responses)

        classify_by_llm(provider, files, config, context, progress, logger)

        # 두 배치 모두 user_prompt에 동일 context 블록 포함
        # (low가 없으므로 retry 호출은 없고 calls는 정확히 2개)
        assert len(provider.calls) == 2
        marker = "프로젝트 구조 맥락"
        for _sys_p, user_p in provider.calls:
            assert marker in user_p
            assert "src/a.py" in user_p
            assert "docs/b.md" in user_p

    def test_render_classify_user_for_batch_with_empty_context(self):
        """빈 context_examples_str일 때 깔끔한 user prompt 생성."""
        prompts = PromptTemplates("", "", "", "")
        cfg = PromptConfig(preview_lines=5, retry_preview_lines=10,
                           context_examples_per_category=2)
        batch = [_fm("x.py", preview=["import os"])]
        out = _render_classify_user_for_batch(batch, "", prompts, cfg)
        assert "## 분류 대상" in out
        assert "프로젝트 구조 맥락" not in out

    def test_render_classify_user_for_batch_with_context(self):
        prompts = PromptTemplates("", "", "", "")
        cfg = PromptConfig(preview_lines=5, retry_preview_lines=10,
                           context_examples_per_category=2)
        batch = [_fm("x.py")]
        ctx = "## 프로젝트 구조 맥락 (기존 분류 예시)\n- Source: a.py\n"
        out = _render_classify_user_for_batch(batch, ctx, prompts, cfg)
        assert out.startswith("## 프로젝트 구조 맥락")
        assert "## 분류 대상" in out
