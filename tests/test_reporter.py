"""reporter.py 테스트."""

from __future__ import annotations

import io
import json
import logging

import pytest

from config_loader import (
    AppConfig,
    CollectorConfig,
    LoggingConfig,
    OutputConfig,
    PromptConfig,
    RuleConfig,
)
from models import (
    Category,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    LLMProviderConfig,
)
from progress import ProgressDisplay
from reporter import _build_html, _build_json, generate_report


def _fm(path: str) -> FileMetadata:
    filename = path.rsplit("/", 1)[-1]
    return FileMetadata(
        path=path, filename=filename,
        extension="." + filename.rsplit(".", 1)[-1] if "." in filename else "",
        size_bytes=10, preview_lines=[], directory="", is_binary=False,
    )


def _r(path: str, cat: Category, conf: Confidence,
       method: ClassificationMethod, tags: list[str] | None = None) -> ClassificationResult:
    return ClassificationResult(
        file=_fm(path), category=cat, confidence=conf,
        method=method, reason="test", tags=tags or [],
    )


def _make_app_config(tmp_path, out_name="out") -> AppConfig:
    out_dir = tmp_path / out_name
    return AppConfig(
        llm=LLMProviderConfig(provider="anthropic", model="claude-test",
                              api_key=None, base_url=None),
        collector=CollectorConfig(10, 512, 1_000_000, set(), True),
        prompt=PromptConfig(10, 30, 3),
        categories={c.value: "" for c in Category},
        rules=RuleConfig({}, {}, [], [], set(), []),
        output=OutputConfig(
            directory=str(out_dir),
            json_filename="r.json",
            html_filename="r.html",
            log_filename="r.log",
        ),
        logging=LoggingConfig("INFO", "DEBUG", 1024, 1),
        config_path="./cfg.yaml",
    )


# ─────────────────────────────────────────────────────────
# JSON
# ─────────────────────────────────────────────────────────

class TestBuildJson:
    def test_summary_counts_and_percentages(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        results = [
            _r("a.py", Category.SOURCE, Confidence.HIGH, ClassificationMethod.RULE_FILENAME),
            _r("b.py", Category.SOURCE, Confidence.HIGH, ClassificationMethod.RULE_EXTENSION),
            _r("c.md", Category.DOC, Confidence.HIGH, ClassificationMethod.RULE_FILENAME),
        ]
        data = _build_json(results, "/proj", cfg, None)
        assert data["total_files"] == 3
        assert data["summary"]["Source"]["count"] == 2
        assert data["summary"]["Source"]["percentage"] == 66.7
        assert data["summary"]["Doc"]["count"] == 1
        assert data["summary"]["Vendor"]["count"] == 0

    def test_all_categories_present_even_if_zero(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        for cat in Category:
            assert cat.value in data["summary"]
            assert data["summary"][cat.value]["count"] == 0

    def test_all_methods_present(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        for m in ClassificationMethod:
            assert m.value in data["classification_methods"]

    def test_verification_stats_propagated(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        stats = {"total": 100, "confirmed": 95, "reclassified": 5}
        data = _build_json([], "/proj", cfg, stats)
        assert data["verification_stats"] == stats

    def test_verification_stats_none_when_skipped(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        assert data["verification_stats"] is None

    def test_files_have_all_fields(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        r = _r("x.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION, tags=["generated"])
        data = _build_json([r], "/proj", cfg, None)
        f = data["files"][0]
        assert f == {
            "path": "x.py", "category": "Source", "confidence": "high",
            "method": "rule:extension", "reason": "test", "tags": ["generated"],
        }

    def test_llm_provider_info_in_json(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        cfg.llm.provider = "openai"
        cfg.llm.model = "gpt-4o"
        data = _build_json([], "/proj", cfg, None)
        assert data["llm_provider"] == {"provider": "openai", "model": "gpt-4o"}


# ─────────────────────────────────────────────────────────
# HTML
# ─────────────────────────────────────────────────────────

_REAL_SCRIPT_TAGS = 3  # <style>… </style>는 카운트 X. <script id="classifier-data">, <script id="classifier-colors">, <script>JS</script> 3개.


def _extract_embedded_data(html_out: str) -> str:
    """`<script id="classifier-data" ...>` 블록의 본문(JSON 텍스트)만 잘라낸다."""
    marker = 'id="classifier-data"'
    start = html_out.index(marker)
    body_start = html_out.index(">", start) + 1
    body_end = html_out.index("</script>", body_start)
    return html_out[body_start:body_end]


class TestBuildHtml:
    def test_contains_html_skeleton(self, tmp_path):
        """기본 HTML 골격: doctype + 카테고리 칩/대시보드/explorer 컨테이너."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert "<!DOCTYPE html>" in html_out
        assert 'class="category-chips"' in html_out
        assert 'id="tree-root"' in html_out
        assert 'id="detail-panel"' in html_out
        assert "카테고리별 요약" in html_out  # 대시보드 카드 헤더

    def test_path_with_html_metachars_does_not_inject_raw_tags(self, tmp_path):
        """path/reason에 <script> 등이 있어도 임베디드 JSON에 raw HTML 토큰으로 새지 않음."""
        cfg = _make_app_config(tmp_path)
        r = _r("src/<script>alert.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION)
        data = _build_json([r], "/proj", cfg, None)
        html_out = _build_html(data)
        embedded = _extract_embedded_data(html_out)
        # 임베디드 데이터 안에 raw HTML 토큰이 없어야 한다
        assert "<script" not in embedded
        assert "</script" not in embedded
        # 대신 unicode escape (<)로 들어가 있어야 한다
        assert "\\u003cscript\\u003e" in embedded

    def test_verification_section_present_with_stats(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg,
                           {"total": 50, "confirmed": 45, "reclassified": 5})
        html_out = _build_html(data)
        assert "50" in html_out
        assert "45" in html_out
        assert "재분류" in html_out or "reclassified" in html_out.lower()

    def test_verification_section_skip_message_when_none(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert "건너뜀" in html_out

    def test_needs_review_class_defined_in_css(self, tmp_path):
        """tag-review CSS 클래스가 출력에 정의되어야 한다 (실제 적용은 JS 런타임)."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert ".tag-review" in html_out

    # ─── 신규: 트리 뷰 + 카테고리 토글 + 색 일관성 ─────────

    def test_html_embeds_files_data_as_json(self, tmp_path):
        """파일 메타가 <script id='classifier-data'>에 임베드되고 파싱 가능."""
        import json as _json
        cfg = _make_app_config(tmp_path)
        results = [
            _r("src/a.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
            _r("docs/intro.md", Category.DOC, Confidence.HIGH,
               ClassificationMethod.RULE_FILENAME),
        ]
        data = _build_json(results, "/proj", cfg, None)
        html_out = _build_html(data)
        embedded = _extract_embedded_data(html_out)
        parsed = _json.loads(embedded)
        # JS의 JSON.parse는 < 등을 그대로 복원하므로 Python에서도 동일
        assert parsed["total_files"] == 2
        assert {f["path"] for f in parsed["files"]} == {"src/a.py", "docs/intro.md"}

    def test_html_includes_chip_for_each_of_nine_categories(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        for cat in Category:
            assert f"data-cat='{cat.value}'" in html_out, f"{cat.value} 칩 누락"

    def test_html_defines_color_for_each_category(self, tmp_path):
        """9개 카테고리 색이 모두 HTML 출력에 등장 (CSS 변수 + 인라인 style + JSON)."""
        from reporter import CATEGORY_COLORS
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        for cat in Category:
            color = CATEGORY_COLORS[cat.value]
            assert color in html_out, f"{cat.value}={color} 색이 HTML에 없음"

    def test_html_escapes_script_close_in_embedded_data(self, tmp_path):
        """reason에 </script><script>가 들어와도 raw 토큰으로 새지 않아야 한다 (XSS 방어)."""
        cfg = _make_app_config(tmp_path)
        r = _r("x.xyz", Category.OTHERS, Confidence.LOW,
               ClassificationMethod.LLM_BATCH)
        r.reason = "</script><script>alert('xss')</script>"
        data = _build_json([r], "/proj", cfg, None)
        html_out = _build_html(data)
        embedded = _extract_embedded_data(html_out)
        assert "</script>" not in embedded
        assert "<script>" not in embedded
        assert "alert" in embedded  # 데이터 자체는 보존
        # script 태그는 정확히 3개 (정적 구조: classifier-data + classifier-colors + JS body)
        assert html_out.count("<script") == _REAL_SCRIPT_TAGS

    def test_html_tree_panel_and_detail_panel_present(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert 'class="tree-panel"' in html_out
        assert 'id="tree-root"' in html_out
        assert 'class="detail-panel"' in html_out or 'class="detail-panel ' in html_out
        assert 'id="detail-panel"' in html_out

    def test_category_colors_covers_all_nine_categories(self):
        """모듈 상수 CATEGORY_COLORS는 9개 카테고리를 모두 커버해야 한다."""
        from reporter import CATEGORY_COLORS
        assert {c.value for c in Category} == set(CATEGORY_COLORS.keys())
        for color in CATEGORY_COLORS.values():
            assert color.startswith("#") and len(color) == 7

    # ─── 신규: Splitter + lazy render + 5000+ 파일 회귀 가드 ─────

    def test_html_includes_splitter_element(self, tmp_path):
        """패널 사이 드래그 가능한 splitter 컨테이너가 있어야 한다."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert 'id="splitter"' in html_out
        assert 'class="splitter"' in html_out
        assert 'role="separator"' in html_out
        # 트리 패널은 splitter가 잡을 수 있도록 id 노출
        assert 'id="tree-panel"' in html_out

    def test_css_defines_splitter_styles(self, tmp_path):
        """splitter용 col-resize 커서 + flex 기반 레이아웃 + dragging 상태."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert ".splitter" in html_out
        assert "col-resize" in html_out
        # explorer는 더 이상 grid가 아니라 flex (splitter가 동적으로 폭 조절 가능)
        assert ".explorer" in html_out
        assert "flex: 0 0" in html_out  # tree-panel의 고정 폭 flex-basis
        assert "splitter.dragging" in html_out or ".splitter.dragging" in html_out

    def test_js_uses_event_delegation_and_lazy_render(self, tmp_path):
        """노드별 click 리스너가 아니라 위임 + lazy render."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        # 단일 위임 엔트리포인트
        assert "setupTreeDelegation" in html_out
        assert "closest('.tree-row')" in html_out
        # lazy render 마커: expanded 플래그 + 펼쳐진 폴더만 자식 렌더 + 첫 펼침 시 lazy build
        assert "node.expanded" in html_out
        assert "dataset.built" in html_out
        # splitter 부트스트랩
        assert "setupSplitter" in html_out
        # 노드별 row.addEventListener('click'…) 직접 부착이 사라졌어야 한다
        # (위임 한 곳에서 쓰는 treeRootEl.addEventListener('click'…)는 허용)
        import re
        node_listeners = len(re.findall(r"row\.addEventListener\('click'", html_out))
        assert node_listeners == 0, f"노드별 click 리스너가 아직 {node_listeners}개 남아 있음"

    def test_html_handles_5000_files_within_budget(self, tmp_path):
        """5000개 파일 데이터셋: _build_html이 합리적 시간/사이즈 내 종료."""
        import time
        cfg = _make_app_config(tmp_path)
        results = []
        cats = list(Category)
        # 그럴듯한 디렉토리 분포: 5개 루트 폴더 × 100 하위 × 10 파일 = 5000
        for i in range(5000):
            top = i // 1000
            mid = (i // 100) % 10
            leaf = i % 100
            path = f"pkg{top}/sub{mid}/mod{leaf}.py"
            cat = cats[i % len(cats)]
            results.append(_r(path, cat, Confidence.HIGH,
                              ClassificationMethod.LLM_BATCH))

        t0 = time.monotonic()
        data = _build_json(results, "/proj", cfg, None)
        html_out = _build_html(data)
        elapsed = time.monotonic() - t0

        assert elapsed < 2.0, f"_build_html이 5000개 파일에 {elapsed:.2f}s 걸림 (budget 2s)"
        # 파일 1개당 임베디드 JSON 수 백 바이트 + 정적 골격 ~25KB → 합리 범위
        assert 100_000 <= len(html_out) <= 6_000_000, \
            f"5000-files HTML 크기 {len(html_out)} 바이트 (예상 100KB~6MB)"
        # 임베디드 JSON 안에 모든 파일 path가 들어가 있어야 한다
        embedded = _extract_embedded_data(html_out)
        import json as _json
        parsed = _json.loads(embedded)
        assert len(parsed["files"]) == 5000


# ─────────────────────────────────────────────────────────
# generate_report 엔드투엔드
# ─────────────────────────────────────────────────────────

class TestGenerateReport:
    def test_writes_json_and_html_files(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        progress = ProgressDisplay(verbose=False, stream=io.StringIO())
        logger = logging.getLogger("test-reporter")
        logger.handlers.clear()
        logger.setLevel(logging.DEBUG)

        results = [
            _r("a.py", Category.SOURCE, Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
        ]
        json_path, html_path = generate_report(
            results, "/proj", cfg, None, progress, logger,
        )
        assert (tmp_path / "out" / "r.json").exists()
        assert (tmp_path / "out" / "r.html").exists()

        loaded = json.loads((tmp_path / "out" / "r.json").read_text(encoding="utf-8"))
        assert loaded["total_files"] == 1
        assert loaded["summary"]["Source"]["count"] == 1

    def test_creates_output_directory_if_missing(self, tmp_path):
        cfg = _make_app_config(tmp_path, out_name="deep/nested/out")
        progress = ProgressDisplay(verbose=False, stream=io.StringIO())
        logger = logging.getLogger("test-reporter-2")
        logger.handlers.clear()
        generate_report([], "/proj", cfg, None, progress, logger)
        assert (tmp_path / "deep" / "nested" / "out" / "r.json").exists()
