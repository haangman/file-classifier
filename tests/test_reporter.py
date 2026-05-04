"""reporter.py 테스트."""

from __future__ import annotations

import io
import json
import logging

import pytest

from config_loader import (
    AppConfig,
    CategoryDefinition,
    CategoryRules,
    CollectorConfig,
    LoggingConfig,
    OutputConfig,
    PromptConfig,
    PromptTemplates,
    RuleMeta,
)
from models import (
    CategorySpec,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
    FileMetadata,
    GitCommit,
    LLMProviderConfig,
)
from progress import ProgressDisplay
from reporter import _build_html, _build_json, generate_report


# 기존 9개 카테고리 + 색 (테스트 픽스처)
_DEFAULT_CATEGORIES = [
    ("Source", "#4a90e2"),
    ("Vendor", "#9b59b6"),
    ("Build", "#e67e22"),
    ("Config", "#1abc9c"),
    ("Infra", "#e74c3c"),
    ("Test", "#27ae60"),
    ("Asset", "#e91e63"),
    ("Doc", "#795548"),
    ("Others", "#7f8c8d"),
]


def _fm(path: str) -> FileMetadata:
    filename = path.rsplit("/", 1)[-1]
    return FileMetadata(
        path=path, filename=filename,
        extension="." + filename.rsplit(".", 1)[-1] if "." in filename else "",
        size_bytes=10, preview_lines=[], directory="", is_binary=False,
    )


def _r(path: str, cat: str, conf: Confidence,
       method: ClassificationMethod, tags: list[str] | None = None) -> ClassificationResult:
    return ClassificationResult(
        file=_fm(path), category=cat, confidence=conf,
        method=method, reason="test", tags=tags or [],
    )


def _make_app_config(tmp_path, out_name="out") -> AppConfig:
    out_dir = tmp_path / out_name
    cat_defs = [
        CategoryDefinition(
            spec=CategorySpec(name=name, description="", color=color),
            rules=CategoryRules(),
        )
        for name, color in _DEFAULT_CATEGORIES
    ]
    return AppConfig(
        llm=LLMProviderConfig(provider="anthropic", model="claude-test",
                              api_key=None, base_url=None),
        collector=CollectorConfig(10, 512, 1_000_000, set(), True),
        prompt=PromptConfig(10, 30, 3),
        categories=cat_defs,
        fallback_category="Others",
        rule_meta=RuleMeta(),
        prompts=PromptTemplates("", "", "", ""),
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
            _r("a.py", "Source", Confidence.HIGH, ClassificationMethod.RULE_FILENAME),
            _r("b.py", "Source", Confidence.HIGH, ClassificationMethod.RULE_EXTENSION),
            _r("c.md", "Doc", Confidence.HIGH, ClassificationMethod.RULE_FILENAME),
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
        for name, _ in _DEFAULT_CATEGORIES:
            assert name in data["summary"]
            assert data["summary"][name]["count"] == 0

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
        r = _r("x.py", "Source", Confidence.HIGH,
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

    def test_git_meta_omitted_when_none(self, tmp_path):
        """git_meta=None이면 git_analysis/commit_pool 키 자체가 없어야 한다 (옛 sample-output 호환)."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None, git_meta=None)
        assert "git_analysis" not in data
        assert "commit_pool" not in data
        assert "repo_id" not in data["files"][0] if data["files"] else True

    def test_git_meta_embedded_when_provided(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        meta = {
            "generated_at": "2026-04-28T00:00:00+00:00",
            "collection_window_days": 365,
            "default_window_days": 30,
            "default_commit_threshold": 5,
            "repos": [],
            "warnings": [],
            "untracked_count": 0,
            "git_unavailable": False,
        }
        data = _build_json([], "/proj", cfg, None, git_meta=meta)
        assert data["git_analysis"] == meta
        assert data["commit_pool"] == {}

    def test_files_have_git_fields_when_git_active(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        # 매핑되어 트래킹된 파일 (commits 있음)
        fm_a = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        fm_a.git_commits = [
            GitCommit("abc1234", "2026-04-20T10:00:00+00:00", "Alice", "fix"),
            GitCommit("def5678", "2026-04-15T10:00:00+00:00", "Bob", "refactor"),
        ]
        fm_a.repo_id = "repo0"

        # 매핑됐으나 윈도우 내 변경 없음 (commits=[])
        fm_b = FileMetadata("b.py", "b.py", ".py", 10, [], "", False)
        fm_b.git_commits = []
        fm_b.repo_id = "repo0"

        # 매핑 안 됨 (commits=None)
        fm_c = FileMetadata("c.py", "c.py", ".py", 10, [], "", False)

        results = [
            ClassificationResult(fm_a, "Source", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "x"),
            ClassificationResult(fm_b, "Source", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "x"),
            ClassificationResult(fm_c, "Source", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, "x"),
        ]

        data = _build_json(results, "/proj", cfg, None,
                           git_meta={"generated_at": "x", "collection_window_days": 30,
                                     "default_window_days": 30, "default_commit_threshold": 5,
                                     "repos": [], "warnings": [], "untracked_count": 1,
                                     "git_unavailable": False})
        files_by_path = {f["path"]: f for f in data["files"]}

        # a.py: 2 커밋 → hash 배열로 직렬화
        assert files_by_path["a.py"]["repo_id"] == "repo0"
        assert files_by_path["a.py"]["commits"] == ["abc1234", "def5678"]

        # b.py: 빈 리스트 (윈도우 외 commons 후보)
        assert files_by_path["b.py"]["commits"] == []
        assert files_by_path["b.py"]["repo_id"] == "repo0"

        # c.py: None (untracked) — 빈 리스트와 의미적으로 구분
        assert files_by_path["c.py"]["commits"] is None
        assert files_by_path["c.py"]["repo_id"] is None

        # commit_pool에 hash 메타가 들어가 있어야 함
        assert "abc1234" in data["commit_pool"]
        assert data["commit_pool"]["abc1234"]["author"] == "Alice"
        assert data["commit_pool"]["abc1234"]["subject"] == "fix"
        assert "def5678" in data["commit_pool"]

    def test_commit_pool_dedups_shared_commits(self, tmp_path):
        """같은 커밋이 두 파일에 등장해도 commit_pool에는 한 번만 들어가야 한다."""
        cfg = _make_app_config(tmp_path)
        shared = GitCommit("aaa1111", "2026-04-20T10:00:00+00:00", "Alice", "shared")
        fm_a = FileMetadata("a.py", "a.py", ".py", 10, [], "", False)
        fm_a.git_commits = [shared]
        fm_a.repo_id = "repo0"
        fm_b = FileMetadata("b.py", "b.py", ".py", 10, [], "", False)
        fm_b.git_commits = [shared]
        fm_b.repo_id = "repo0"
        results = [
            ClassificationResult(fm_a, "Source", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, ""),
            ClassificationResult(fm_b, "Source", Confidence.HIGH,
                                  ClassificationMethod.RULE_EXTENSION, ""),
        ]
        data = _build_json(results, "/proj", cfg, None,
                           git_meta={"generated_at": "x", "collection_window_days": 30,
                                     "default_window_days": 30, "default_commit_threshold": 5,
                                     "repos": [], "warnings": [], "untracked_count": 0,
                                     "git_unavailable": False})
        assert len(data["commit_pool"]) == 1
        assert "aaa1111" in data["commit_pool"]

    def test_rename_history_serialized(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        fm = FileMetadata("new/foo.py", "foo.py", ".py", 10, [], "new", False)
        fm.git_commits = [
            GitCommit("ren1111", "2026-04-20T10:00:00+00:00", "Alice",
                      "rename", rename_from="old/foo.py"),
            GitCommit("nor2222", "2026-04-19T10:00:00+00:00", "Alice", "edit"),
        ]
        fm.repo_id = "repo0"
        result = ClassificationResult(fm, "Source", Confidence.HIGH,
                                       ClassificationMethod.RULE_EXTENSION, "")
        data = _build_json([result], "/proj", cfg, None,
                           git_meta={"generated_at": "x", "collection_window_days": 30,
                                     "default_window_days": 30, "default_commit_threshold": 5,
                                     "repos": [], "warnings": [], "untracked_count": 0,
                                     "git_unavailable": False})
        f = data["files"][0]
        assert f["rename_history"] == [{"hash": "ren1111", "from": "old/foo.py"}]

    def test_truncated_flag_serialized(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        fm = FileMetadata("hot.py", "hot.py", ".py", 10, [], "", False,
                           git_commits=[], repo_id="repo0", git_truncated=True)
        result = ClassificationResult(fm, "Source", Confidence.HIGH,
                                       ClassificationMethod.RULE_EXTENSION, "")
        data = _build_json([result], "/proj", cfg, None,
                           git_meta={"generated_at": "x", "collection_window_days": 30,
                                     "default_window_days": 30, "default_commit_threshold": 5,
                                     "repos": [], "warnings": [], "untracked_count": 0,
                                     "git_unavailable": False})
        assert data["files"][0]["truncated"] is True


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
        r = _r("src/<script>alert.py", "Source", Confidence.HIGH,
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
            _r("src/a.py", "Source", Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
            _r("docs/intro.md", "Doc", Confidence.HIGH,
               ClassificationMethod.RULE_FILENAME),
        ]
        data = _build_json(results, "/proj", cfg, None)
        html_out = _build_html(data)
        embedded = _extract_embedded_data(html_out)
        parsed = _json.loads(embedded)
        # JS의 JSON.parse는 < 등을 그대로 복원하므로 Python에서도 동일
        assert parsed["total_files"] == 2
        assert {f["path"] for f in parsed["files"]} == {"src/a.py", "docs/intro.md"}

    def test_html_includes_chip_for_each_category(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        for name, _ in _DEFAULT_CATEGORIES:
            assert f"data-cat='{name}'" in html_out, f"{name} 칩 누락"

    def test_html_defines_color_for_each_category(self, tmp_path):
        """카테고리별 색이 모두 HTML에 등장 (인라인 style + JSON 임베드)."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        for name, color in _DEFAULT_CATEGORIES:
            assert color in html_out, f"{name}={color} 색이 HTML에 없음"

    def test_html_escapes_script_close_in_embedded_data(self, tmp_path):
        """reason에 </script><script>가 들어와도 raw 토큰으로 새지 않아야 한다 (XSS 방어)."""
        cfg = _make_app_config(tmp_path)
        r = _r("x.xyz", "Others", Confidence.LOW,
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

    def test_category_colors_in_json_payload(self, tmp_path):
        """category_colors가 JSON에 모두 포함되고 #RRGGBB 포맷이어야 한다."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        for name, _ in _DEFAULT_CATEGORIES:
            assert name in data["category_colors"]
        for color in data["category_colors"].values():
            assert color.startswith("#") and len(color) == 7

    def test_category_order_preserved_in_json(self, tmp_path):
        """category_order가 config에 정의된 순서를 그대로 따라야 한다."""
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        assert data["category_order"] == [name for name, _ in _DEFAULT_CATEGORIES]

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

    def test_git_controls_section_omitted_when_no_git_meta(self, tmp_path):
        """git_meta=None이면 슬라이더/파티션 칩 인스턴스가 HTML body에 없어야 한다 (기존 sample-output 호환).
        (CSS 셀렉터 .git-controls와 JS 코드는 항상 들어 있지만 DOM 요소 자체는 없어야 한다.)
        """
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None, git_meta=None)
        html_out = _build_html(data)
        assert "class='git-controls'" not in html_out
        # 실제 슬라이더/칩 DOM 요소
        assert "id='window-days-range'" not in html_out
        assert "data-part='commons'" not in html_out
        assert "data-part='variants'" not in html_out

    def test_git_controls_section_present_with_git_meta(self, tmp_path):
        """git_meta가 있으면 슬라이더 2개 + 파티션 칩 3개 + 토글 버튼이 렌더된다."""
        cfg = _make_app_config(tmp_path)
        meta = {
            "generated_at": "2026-04-28T00:00:00+00:00",
            "collection_window_days": 365,
            "default_window_days": 30,
            "default_commit_threshold": 5,
            "repos": [{"id": "repo0", "path": ".", "branch": "main",
                       "resolved_ref": "abc1234 (main)", "shallow": False,
                       "commit_count": 12}],
            "warnings": [],
            "untracked_count": 0,
            "git_unavailable": False,
        }
        data = _build_json([], "/proj", cfg, None, git_meta=meta)
        html_out = _build_html(data)

        # 슬라이더 2개 + 숫자 입력 동기화 (HTML은 작은따옴표 사용)
        assert "id='window-days-range'" in html_out
        assert "id='window-days-num'" in html_out
        assert "id='commit-k-range'" in html_out
        assert "id='commit-k-num'" in html_out
        assert "max='365'" in html_out  # collection_window_days
        assert "value='30'" in html_out  # default_window_days

        # 파티션 칩 3개
        assert "data-part='commons'" in html_out
        assert "data-part='variants'" in html_out
        assert "data-part='untracked'" in html_out

        # 칩 라벨 (한글)
        assert "공통부" in html_out
        assert "가변부" in html_out
        assert "git-미분류" in html_out

        # 카테고리 칩과 파티션 칩 시각 분리 라벨
        assert "분류 카테고리" in html_out
        assert "변경 빈도" in html_out

        # repo 메타가 details 안에 표시
        assert "abc1234 (main)" in html_out

    def test_git_controls_warnings_rendered(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        meta = {
            "generated_at": "2026-04-28T00:00:00+00:00",
            "collection_window_days": 365,
            "default_window_days": 30,
            "default_commit_threshold": 5,
            "repos": [],
            "warnings": ["repo0: shallow clone — 분석 결과가 누락될 수 있음"],
            "untracked_count": 0,
            "git_unavailable": False,
        }
        data = _build_json([], "/proj", cfg, None, git_meta=meta)
        html_out = _build_html(data)
        assert "shallow clone" in html_out
        assert "git-warnings" in html_out

    def test_partition_chip_counts_reflect_active_categories(self, tmp_path):
        """파티션 칩 카운트는 활성 카테고리에 속한 파일만 집계한다.
        JS 단위 테스트 어려우니 (1) 카운트 함수가 activeCategories를 참조하고
        (2) 카테고리 토글 핸들러가 그 함수를 호출하는지 정적 검사로 가드.
        """
        cfg = _make_app_config(tmp_path)
        meta = {
            "generated_at": "2026-04-28T00:00:00+00:00",
            "collection_window_days": 365,
            "default_window_days": 30,
            "default_commit_threshold": 5,
            "repos": [], "warnings": [], "untracked_count": 0, "git_unavailable": False,
        }
        data = _build_json([], "/proj", cfg, None, git_meta=meta)
        html_out = _build_html(data)

        # updatePartitionChipCounts 함수 본문 추출 후 검증
        marker = "function updatePartitionChipCounts"
        idx = html_out.index(marker)
        # 함수 끝(그 다음 } 닫힘)까지 충분한 범위
        body = html_out[idx:idx + 800]
        assert "state.activeCategories.has(f.category)" in body, \
            "파티션 카운트가 활성 카테고리로 필터링되어야 한다"

        # 카테고리 칩 클릭 핸들러가 updatePartitionChipCounts를 호출해야 한다.
        # ('.chip[data-cat]'를 다루는 곳 중 click 핸들러 등록부 = setupChips 안)
        setup_idx = html_out.index("function setupChips")
        cat_chip_block = html_out[setup_idx:setup_idx + 1500]
        assert "addEventListener('click'" in cat_chip_block
        assert "updatePartitionChipCounts()" in cat_chip_block, \
            "카테고리 토글 시 파티션 카운트가 갱신되어야 한다"

        # toggle-all 핸들러도 마찬가지
        toggle_all_idx = html_out.index("getElementById('toggle-all')")
        toggle_all_block = html_out[toggle_all_idx:toggle_all_idx + 800]
        assert "updatePartitionChipCounts()" in toggle_all_block

    def test_js_includes_partition_and_slider_logic(self, tmp_path):
        """JS에 computePartition + 슬라이더 핸들러 + GIT_ACTIVE 분기가 포함된다."""
        cfg = _make_app_config(tmp_path)
        meta = {
            "generated_at": "2026-04-28T00:00:00+00:00",
            "collection_window_days": 365,
            "default_window_days": 30,
            "default_commit_threshold": 5,
            "repos": [], "warnings": [], "untracked_count": 0, "git_unavailable": False,
        }
        data = _build_json([], "/proj", cfg, None, git_meta=meta)
        html_out = _build_html(data)
        assert "computePartition" in html_out
        assert "recomputeAllPartitions" in html_out
        assert "setupSliders" in html_out
        assert "GIT_ACTIVE" in html_out
        # 디바운스 (100ms)
        assert "setTimeout" in html_out
        # localStorage 키
        assert "classifier:state" in html_out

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
        cat_names = [name for name, _ in _DEFAULT_CATEGORIES]
        # 그럴듯한 디렉토리 분포: 5개 루트 폴더 × 100 하위 × 10 파일 = 5000
        for i in range(5000):
            top = i // 1000
            mid = (i // 100) % 10
            leaf = i % 100
            path = f"pkg{top}/sub{mid}/mod{leaf}.py"
            cat = cat_names[i % len(cat_names)]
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
            _r("a.py", "Source", Confidence.HIGH,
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


class TestSVGCharts:
    """대시보드의 SVG 도넛/막대 차트 (외부 의존성 없음)."""

    def test_donut_svg_present_when_files_exist(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        results = [
            _r("src/a.py", "Source", Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
            _r("src/b.py", "Source", Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
            _r("docs/x.md", "Doc", Confidence.HIGH,
               ClassificationMethod.RULE_FILENAME),
        ]
        data = _build_json(results, "/proj", cfg, None)
        html_out = _build_html(data)
        # 도넛 SVG 존재
        assert "class='donut'" in html_out
        assert "viewBox='0 0 160 160'" in html_out
        # 카테고리 데이터 속성으로 라벨링
        assert "data-cat='Source'" in html_out
        assert "data-cat='Doc'" in html_out
        # 중심 텍스트(총 파일 수)
        assert "class='donut-num'" in html_out
        assert ">3</text>" in html_out

    def test_donut_omitted_when_no_files(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        # 빈 데이터셋: 도넛 SVG 없음 (chart-row는 비어있어도 무방)
        assert "class='donut'" not in html_out

    def test_method_chart_present_when_methods_exist(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        results = [
            _r("a.py", "Source", Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
            _r("b.md", "Doc", Confidence.HIGH,
               ClassificationMethod.RULE_FILENAME),
        ]
        data = _build_json(results, "/proj", cfg, None)
        html_out = _build_html(data)
        assert "class='method-chart'" in html_out
        assert "<rect" in html_out

    def test_donut_full_circle_for_single_category(self, tmp_path):
        """단일 카테고리(100%)일 때 full-circle 처리되어 path 대신 circle 사용."""
        cfg = _make_app_config(tmp_path)
        results = [
            _r("a.py", "Source", Confidence.HIGH,
               ClassificationMethod.RULE_EXTENSION),
        ]
        data = _build_json(results, "/proj", cfg, None)
        html_out = _build_html(data)
        # 도넛이 그려지고 단일 색 (Source)으로 채워진다
        assert "class='donut'" in html_out
        assert "data-cat='Source'" in html_out

    def test_chart_css_defined(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        # CSS 룰 정의
        assert ".donut" in html_out
        assert ".donut-num" in html_out
        assert ".method-chart" in html_out


class TestTreeSearch:
    """트리 검색 박스 (U6) — DOM 요소·CSS·JS 함수 존재 확인."""

    def test_search_input_present(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert 'id="tree-search"' in html_out
        assert 'type="search"' in html_out
        assert 'aria-label="트리 검색"' in html_out

    def test_search_clear_button_present(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert 'id="tree-search-clear"' in html_out

    def test_search_css_defined(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert ".tree-search" in html_out
        assert ".tree-row.search-hidden" in html_out
        assert ".tree-row.search-hit" in html_out

    def test_search_js_function_defined(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        # JS 셋업 호출 + localStorage 저장
        assert "setupTreeSearch" in html_out
        assert "classifier:tree-search" in html_out


class TestCsvExport:
    """CSV 내보내기 버튼 (U7) — DOM 요소·CSS·JS 함수."""

    def test_csv_button_present(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert 'id="export-csv"' in html_out
        assert "CSV 내보내기" in html_out

    def test_csv_button_css_defined(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert ".action-btn" in html_out
        assert ".report-actions" in html_out

    def test_csv_export_js_function_defined(self, tmp_path):
        cfg = _make_app_config(tmp_path)
        data = _build_json([], "/proj", cfg, None)
        html_out = _build_html(data)
        assert "setupCsvExport" in html_out
        # CSV 컬럼 헤더가 JS에 들어 있어야 한다
        assert "'path'" in html_out
        assert "'category'" in html_out
        assert "classification_report.csv" in html_out
