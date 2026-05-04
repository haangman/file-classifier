"""HTML 레포트 빌더 — 단일 정적 HTML (외부 의존성 없이 vanilla JS로 동작)."""

from __future__ import annotations

import html
import json
from typing import Optional

from reporter._charts import _build_donut_svg, _build_method_chart_svg
from reporter._template import _CSS, _HTML_TEMPLATE, _JS


def _safe_json_for_html(obj) -> str:
    """`<script type="application/json">` 블록 안에 안전하게 임베드 가능한 JSON 인코딩.

    OWASP 권장: `<`, `>`, `&`, U+2028/2029 모두 unicode escape하여
    데이터에 어떤 HTML 토큰이 들어와도 script 블록을 깰 수 없게 한다.
    JS의 JSON.parse는 unicode escape를 그대로 복원한다.
    """
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def _build_html(data: dict) -> str:
    """단일 정적 HTML. 외부 의존성 없이 vanilla JS로 동작."""
    payload = _safe_json_for_html(data)
    colors_payload = _safe_json_for_html(data.get("category_colors", {}))

    header_meta = _render_header(data)
    chips_html = _render_chips(data)
    git_controls_html = _render_git_controls(data)
    dashboard_html = _render_dashboard(data)
    verification_html = _render_verification(data.get("verification_stats"))

    # CSS와 JS에 중괄호가 많아 str.format 대신 단순 토큰 치환 사용.
    out = _HTML_TEMPLATE
    for token, replacement in (
        ("__CSS__", _CSS),
        ("__HEADER_META__", header_meta),
        ("__CHIPS__", chips_html),
        ("__GIT_CONTROLS__", git_controls_html),
        ("__DASHBOARD__", dashboard_html),
        ("__VERIFICATION__", verification_html),
        ("__DATA_JSON__", payload),
        ("__COLORS_JSON__", colors_payload),
        ("__JS__", _JS),
    ):
        out = out.replace(token, replacement)
    return out


# ─── 헤더 ──────────────────────────────────────────────

def _render_header(data: dict) -> str:
    provider = data.get("llm_provider", {}) or {}
    return (
        f"<h1>파일 분류 레포트</h1>"
        f"<p class='meta'>"
        f"생성 시각: {html.escape(data.get('generated_at', ''))}<br>"
        f"프로젝트 루트: <code>{html.escape(data.get('project_root', ''))}</code><br>"
        f"설정 파일: <code>{html.escape(data.get('config_file', ''))}</code><br>"
        f"LLM 프로바이더: <strong>{html.escape(str(provider.get('provider', '-')))}</strong>"
        f" / {html.escape(str(provider.get('model', '-')))}<br>"
        f"전체 파일: <strong>{data.get('total_files', 0)}</strong>개"
        f"</p>"
    )


# ─── 카테고리 칩 ───────────────────────────────────────

def _render_chips(data: dict) -> str:
    summary = data.get("summary", {})
    colors = data.get("category_colors", {})
    order = data.get("category_order", []) or list(summary.keys())
    chips: list[str] = []
    for name in order:
        info = summary.get(name, {"count": 0})
        color = colors.get(name, "#888888")
        chips.append(
            f"<button type='button' class='chip on' data-cat='{html.escape(name)}' "
            f"style='--c:{color}'>"
            f"<span class='dot' aria-hidden='true'></span>"
            f"<span class='chip-label'>{html.escape(name)}</span>"
            f"<em class='chip-count'>{info.get('count', 0)}</em>"
            f"</button>"
        )
    chips.append(
        "<button type='button' class='chip-toggle-all' id='toggle-all' "
        "title='전체 토글'>전체 토글</button>"
    )
    return "\n  ".join(chips)


# ─── 대시보드 (전체 통계, 토글 영향 없음) ─────────────

def _render_dashboard(data: dict) -> str:
    total = data.get("total_files", 0)
    summary = data.get("summary", {})
    colors = data.get("category_colors", {})
    order = data.get("category_order", []) or list(summary.keys())

    # 카테고리 막대
    bar_rows: list[str] = []
    max_count = max((v["count"] for v in summary.values()), default=0) or 1
    for name in order:
        info = summary.get(name, {"count": 0, "percentage": 0.0})
        count = info.get("count", 0)
        pct = info.get("percentage", 0.0)
        bar_w = int(count / max_count * 240) if max_count else 0
        color = colors.get(name, "#888888")
        bar_rows.append(
            f"<tr>"
            f"<td><span class='cat-pill' style='--c:{color}'>{html.escape(name)}</span></td>"
            f"<td>{count}</td>"
            f"<td>{pct:.1f}%</td>"
            f"<td><span class='bar' style='width:{bar_w}px;background:{color}'></span></td>"
            f"</tr>"
        )

    donut = _build_donut_svg(summary, order, colors, total)

    # 분류 방법 분포
    method_counts = data.get("classification_methods", {})
    method_rows: list[str] = []
    for method, count in method_counts.items():
        method_rows.append(
            f"<tr><td><code>{html.escape(method)}</code></td><td>{count}</td></tr>"
        )
    method_chart = _build_method_chart_svg(method_counts)

    # Confidence 분포
    conf_rows: list[str] = []
    for conf, count in data.get("confidence_distribution", {}).items():
        conf_rows.append(
            f"<tr><td class='conf-{html.escape(conf)}'>{html.escape(conf)}</td>"
            f"<td>{count}</td></tr>"
        )

    return (
        f"<div class='dashboard-grid'>"
        f"  <section class='card'>"
        f"    <h2>카테고리별 요약 ({total}개)</h2>"
        f"    <div class='chart-row'>{donut}</div>"
        f"    <table>"
        f"      <thead><tr><th>카테고리</th><th>파일 수</th><th>비율</th><th>막대</th></tr></thead>"
        f"      <tbody>{''.join(bar_rows)}</tbody>"
        f"    </table>"
        f"  </section>"
        f"  <section class='card'>"
        f"    <h2>분류 방법 분포</h2>"
        f"    <div class='chart-row'>{method_chart}</div>"
        f"    <table>"
        f"      <thead><tr><th>메서드</th><th>파일 수</th></tr></thead>"
        f"      <tbody>{''.join(method_rows)}</tbody>"
        f"    </table>"
        f"  </section>"
        f"  <section class='card'>"
        f"    <h2>Confidence 분포</h2>"
        f"    <table>"
        f"      <thead><tr><th>Confidence</th><th>파일 수</th></tr></thead>"
        f"      <tbody>{''.join(conf_rows)}</tbody>"
        f"    </table>"
        f"  </section>"
        f"</div>"
    )


def _render_git_controls(data: dict) -> str:
    """git_analysis가 있을 때만 슬라이더 + 파티션 칩 + 경고 섹션을 렌더.

    슬라이더의 초기값/max는 git_analysis의 default/collection_window_days 사용.
    """
    git = data.get("git_analysis")
    if not git:
        return ""

    n_default = int(git.get("default_window_days", 30))
    n_max = int(git.get("collection_window_days", 365))
    k_default = int(git.get("default_commit_threshold", 5))
    # K의 max는 하드코딩 (커밋수 50 이상은 거의 의미 없음)
    k_max = max(50, k_default + 10)

    warnings = git.get("warnings") or []
    warnings_html = ""
    if warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
        warnings_html = (
            f"<details class='git-warnings' open>"
            f"<summary>git 분석 경고 {len(warnings)}건</summary>"
            f"<ul>{items}</ul></details>"
        )

    repo_meta_rows = []
    for r in git.get("repos", []):
        shallow_tag = " <span class='git-shallow'>shallow</span>" if r.get("shallow") else ""
        repo_meta_rows.append(
            f"<tr>"
            f"<td><code>{html.escape(str(r.get('id', '')))}</code></td>"
            f"<td><code>{html.escape(str(r.get('path', '')))}</code></td>"
            f"<td><code>{html.escape(str(r.get('branch') or '(HEAD)'))}</code></td>"
            f"<td><code>{html.escape(str(r.get('resolved_ref') or '-'))}</code>{shallow_tag}</td>"
            f"<td>{r.get('commit_count', 0)}</td>"
            f"</tr>"
        )
    repo_table = ""
    if repo_meta_rows:
        repo_table = (
            "<details class='git-repos'>"
            "<summary>분석된 repo</summary>"
            "<table><thead><tr><th>id</th><th>path</th><th>branch</th>"
            "<th>resolved</th><th>commits</th></tr></thead>"
            f"<tbody>{''.join(repo_meta_rows)}</tbody></table>"
            "</details>"
        )

    return (
        f"<section class='git-controls' aria-label='Git 분석 컨트롤'>"
        f"  <div class='slider-row'>"
        f"    <label class='slider-label'>"
        f"      <span class='slider-title'>최근 N일</span>"
        f"      <input type='range' id='window-days-range' min='1' max='{n_max}' value='{n_default}'>"
        f"      <input type='number' id='window-days-num' min='1' max='{n_max}' value='{n_default}' aria-label='N (일)'>"
        f"      <span class='slider-hint'>(수집 범위: {n_max}일)</span>"
        f"    </label>"
        f"    <label class='slider-label'>"
        f"      <span class='slider-title'>기준 커밋수 K</span>"
        f"      <input type='range' id='commit-k-range' min='1' max='{k_max}' value='{k_default}'>"
        f"      <input type='number' id='commit-k-num' min='1' max='{k_max}' value='{k_default}' aria-label='K (커밋수)'>"
        f"      <span class='slider-hint'>커밋 < K = 공통부, ≥ K = 가변부</span>"
        f"    </label>"
        f"  </div>"
        f"  <div class='partition-chips' aria-label='공통/가변 토글'>"
        f"    <span class='axis-label'>변경 빈도:</span>"
        f"    <button type='button' class='chip on partition-chip' data-part='commons' style='--c:#3aa55d'>"
        f"      <span class='dot' aria-hidden='true'></span>"
        f"      <span class='chip-label'>공통부</span>"
        f"      <em class='chip-count' data-part-count='commons'>0</em>"
        f"    </button>"
        f"    <button type='button' class='chip on partition-chip' data-part='variants' style='--c:#d65a5a'>"
        f"      <span class='dot' aria-hidden='true'></span>"
        f"      <span class='chip-label'>가변부</span>"
        f"      <em class='chip-count' data-part-count='variants'>0</em>"
        f"    </button>"
        f"    <button type='button' class='chip on partition-chip' data-part='untracked' style='--c:#9aa5b1'>"
        f"      <span class='dot' aria-hidden='true'></span>"
        f"      <span class='chip-label'>git-미분류</span>"
        f"      <em class='chip-count' data-part-count='untracked'>0</em>"
        f"    </button>"
        f"    <button type='button' class='chip-toggle-all' id='partition-toggle-all'>전체 토글</button>"
        f"  </div>"
        f"  {repo_table}"
        f"  {warnings_html}"
        f"</section>"
    )


def _render_verification(stats: Optional[dict]) -> str:
    if stats:
        return (
            f"<section class='card verification'>"
            f"<h2>경로 분류 검증 결과</h2>"
            f"<p>경로 기반 medium 분류 <strong>{stats['total']}</strong>개 중, "
            f"<strong>{stats['confirmed']}</strong>개 LLM 확인됨, "
            f"<strong>{stats['reclassified']}</strong>개 재분류됨.</p>"
            f"</section>"
        )
    return (
        "<section class='card verification meta'>"
        "<h2>경로 분류 검증 결과</h2>"
        "<p>(LLM 검증 단계 건너뜀)</p>"
        "</section>"
    )
