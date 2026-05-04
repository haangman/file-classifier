"""레포트 생성기 (plan.md §11). JSON + 인터랙티브 HTML 출력."""

from __future__ import annotations

import html
import json
import logging
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config_loader import AppConfig
from models import (
    ClassificationMethod,
    ClassificationResult,
    Confidence,
)
from progress import ProgressDisplay


def generate_report(
    results: list[ClassificationResult],
    project_root: str,
    config: AppConfig,
    verification_stats: Optional[dict],
    progress: ProgressDisplay,
    logger: logging.Logger,
    git_meta: Optional[dict] = None,
) -> tuple[str, str]:
    """JSON + HTML 레포트 생성. (json_path, html_path) 반환.

    git_meta가 None이 아니면 git 분석 결과(commit_pool, files[].commits 등)도
    JSON에 포함되고 HTML에 슬라이더/파티션 칩 섹션이 렌더된다.
    """
    out_dir = Path(config.output.directory)
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / config.output.json_filename
    html_path = out_dir / config.output.html_filename
    log_path = out_dir / config.output.log_filename

    data = _build_json(results, project_root, config, verification_stats, git_meta)
    json_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(f"JSON 레포트 생성: {json_path}")

    html_content = _build_html(data)
    html_path.write_text(html_content, encoding="utf-8")
    logger.info(f"HTML 레포트 생성: {html_path}")

    progress.show_report(str(json_path), str(html_path), str(log_path))
    return str(json_path), str(html_path)


# ─────────────────────────────────────────────────────────
# JSON 빌더 (스키마 불변 — 다른 모듈/테스트가 의존)
# ─────────────────────────────────────────────────────────

def _build_json(
    results: list[ClassificationResult],
    project_root: str,
    config: AppConfig,
    verification_stats: Optional[dict],
    git_meta: Optional[dict] = None,
) -> dict:
    total = len(results)

    # 카테고리 순서/색은 사용자 정의(config.categories) 기준
    category_order = config.category_names()
    category_colors = {c.spec.name: c.spec.color for c in config.categories}
    # 결과에 LLM이 알 수 없는 이름을 반환했으면 끝에 추가 (자동 회색)
    for r in results:
        if r.category not in category_order:
            category_order.append(r.category)
            category_colors.setdefault(r.category, "#888888")

    cat_counts = Counter(r.category for r in results)
    summary: dict[str, dict] = {}
    for name in category_order:
        count = cat_counts.get(name, 0)
        pct = 0.0 if total == 0 else round(count / total * 100, 1)
        summary[name] = {"count": count, "percentage": pct}

    method_counts = Counter(r.method for r in results)
    methods = {m.value: method_counts.get(m, 0) for m in ClassificationMethod}

    conf_counts = Counter(r.confidence for r in results)
    confidence = {c.value: conf_counts.get(c, 0) for c in Confidence}

    # commit pool: hash → 메타. 같은 커밋이 여러 파일에 등장하면 풀에서 한 번만 저장.
    commit_pool: dict[str, dict] = {}
    git_active = git_meta is not None

    files_out = []
    for r in results:
        entry = {
            "path": r.file.path,
            "category": r.category,        # 신 형식: 문자열
            "confidence": r.confidence.value,
            "method": r.method.value,
            "reason": r.reason,
            "tags": list(r.tags),
        }
        if git_active:
            commits_field, rename_history = _serialize_git_for_file(r.file, commit_pool)
            entry["repo_id"] = r.file.repo_id
            entry["commits"] = commits_field
            if rename_history:
                entry["rename_history"] = rename_history
            entry["truncated"] = bool(r.file.git_truncated)
        files_out.append(entry)

    output: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project_root": project_root,
        "config_file": config.config_path,
        "total_files": total,
        "llm_provider": {
            "provider": config.llm.provider,
            "model": config.llm.model,
        },
        "summary": summary,
        "category_order": category_order,
        "category_colors": category_colors,
        "classification_methods": methods,
        "verification_stats": verification_stats,
        "confidence_distribution": confidence,
        "files": files_out,
    }

    if git_active:
        output["git_analysis"] = git_meta
        output["commit_pool"] = commit_pool

    return output


def _serialize_git_for_file(file_meta, commit_pool: dict[str, dict]) -> tuple:
    """파일의 git_commits를 (hash 배열, rename_history) 페어로 변환.

    중복 커밋은 commit_pool에 한 번만 저장. 같은 hash가 다른 파일에 등장해도
    페이로드는 hash 4글자 배열로만 추가된다.
    """
    if file_meta.git_commits is None:
        return None, None
    if not file_meta.git_commits:
        return [], None

    hashes: list[str] = []
    rename_history: list[dict] = []
    for c in file_meta.git_commits:
        h = c.hash
        if h not in commit_pool:
            commit_pool[h] = {
                "date": c.date,
                "author": c.author,
                "subject": c.subject,
            }
        hashes.append(h)
        if c.rename_from:
            rename_history.append({"hash": h, "from": c.rename_from})
    return hashes, (rename_history or None)


# ─────────────────────────────────────────────────────────
# HTML 빌더 — 폴더 트리 + 카테고리 토글 + 상세 패널
# ─────────────────────────────────────────────────────────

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

def _build_donut_svg(summary: dict, order: list[str], colors: dict,
                     total: int) -> str:
    """순수 SVG 도넛 차트. 외부 의존성 없음."""
    if total <= 0:
        return ""
    radius = 60
    inner = 36
    cx, cy = 80, 80

    segments: list[str] = []
    angle = -math.pi / 2  # 12시 방향에서 시작
    for name in order:
        info = summary.get(name)
        if not info or info.get("count", 0) <= 0:
            continue
        count = info["count"]
        sweep = (count / total) * 2 * math.pi
        # 단일 카테고리가 100%일 때(전원) full-circle 처리
        if abs(sweep - 2 * math.pi) < 1e-6:
            color = colors.get(name, "#888888")
            segments.append(
                f"<circle cx='{cx}' cy='{cy}' r='{radius}' fill='{color}'"
                f" data-cat='{html.escape(name)}'"
                f" aria-label='{html.escape(name)}: {count}'/>"
                f"<circle cx='{cx}' cy='{cy}' r='{inner}' fill='var(--panel,#fff)'/>"
            )
            angle += sweep
            continue
        large_arc = 1 if sweep > math.pi else 0
        x1 = cx + radius * math.cos(angle)
        y1 = cy + radius * math.sin(angle)
        end = angle + sweep
        x2 = cx + radius * math.cos(end)
        y2 = cy + radius * math.sin(end)
        ix2 = cx + inner * math.cos(end)
        iy2 = cy + inner * math.sin(end)
        ix1 = cx + inner * math.cos(angle)
        iy1 = cy + inner * math.sin(angle)
        color = colors.get(name, "#888888")
        path = (
            f"M{x1:.2f},{y1:.2f} "
            f"A{radius},{radius} 0 {large_arc} 1 {x2:.2f},{y2:.2f} "
            f"L{ix2:.2f},{iy2:.2f} "
            f"A{inner},{inner} 0 {large_arc} 0 {ix1:.2f},{iy1:.2f} "
            f"Z"
        )
        segments.append(
            f"<path d='{path}' fill='{color}'"
            f" data-cat='{html.escape(name)}'"
            f" aria-label='{html.escape(name)}: {count}'/>"
        )
        angle = end

    inner_text = (
        f"<text x='{cx}' y='{cy - 4}' class='donut-num'"
        f" text-anchor='middle' dominant-baseline='middle'>{total}</text>"
        f"<text x='{cx}' y='{cy + 14}' class='donut-lbl'"
        f" text-anchor='middle' dominant-baseline='middle'>files</text>"
    )
    return (
        f"<svg viewBox='0 0 160 160' class='donut'"
        f" role='img' aria-label='카테고리 분포 도넛 차트'>"
        f"{''.join(segments)}{inner_text}"
        f"</svg>"
    )


def _build_method_chart_svg(method_counts: dict[str, int]) -> str:
    """가로 막대 차트 — 메서드별 분포."""
    items = [(m, c) for m, c in method_counts.items() if c > 0]
    if not items:
        return ""
    max_count = max(c for _, c in items)
    bar_max_w = 160
    row_h = 22
    total_h = row_h * len(items) + 12

    rows: list[str] = []
    for i, (method, count) in enumerate(items):
        y = 8 + i * row_h
        w = int(count / max_count * bar_max_w) if max_count else 0
        rows.append(
            f"<rect x='0' y='{y}' width='{w}' height='{row_h - 6}'"
            f" fill='#6366f1' rx='2' aria-label='{html.escape(method)}: {count}'/>"
            f"<text x='{w + 6}' y='{y + (row_h - 6) / 2}'"
            f" class='method-label' dominant-baseline='middle'>{count}</text>"
        )
    return (
        f"<svg viewBox='0 0 240 {total_h}' class='method-chart'"
        f" role='img' aria-label='분류 방법 막대 차트'>"
        f"{''.join(rows)}"
        f"</svg>"
    )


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


# ─────────────────────────────────────────────────────────
# CSS · JS · HTML 템플릿
#
# 카테고리 색은 CSS 변수가 아니라 각 DOM 요소의 인라인 style="--c:#xxx"로
# 부여한다. 카테고리가 사용자 정의이므로 CSS 빌드 시점에는 색을 모른다.
# ─────────────────────────────────────────────────────────

_CSS = r"""
:root {
  --bg: #fafafa;
  --panel: #fff;
  --border: #e5e7eb;
  --text: #1f2937;
  --muted: #6b7280;
  --hover: #f3f4f6;
  --accent: #4338ca;
}
* { box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  background: var(--bg); color: var(--text);
  margin: 0; padding: 1.5em 2em 3em; line-height: 1.45;
}
header { max-width: 1400px; margin: 0 auto 1em; }
h1 { margin: 0 0 0.4em; font-size: 1.8em; border-bottom: 2px solid #333; padding-bottom: 0.3em; }
h2 { margin: 0 0 0.6em; font-size: 1.05em; color: #374151; }
.meta { color: var(--muted); font-size: 0.88em; margin: 0; }
.meta code { background: #eef2ff; padding: 1px 5px; border-radius: 3px; }

/* 카테고리 칩 */
.category-chips {
  display: flex; flex-wrap: wrap; gap: 0.5em;
  max-width: 1400px; margin: 1em auto;
  padding: 0.6em; background: var(--panel);
  border: 1px solid var(--border); border-radius: 8px;
}
.chip {
  --c: #888;
  display: inline-flex; align-items: center; gap: 0.4em;
  padding: 0.35em 0.8em; border-radius: 999px;
  border: 1.5px solid var(--c); background: var(--c); color: #fff;
  font-size: 0.85em; cursor: pointer; user-select: none;
  font-family: inherit;
  transition: opacity 0.1s, background 0.1s;
}
.chip.off { background: transparent; color: var(--c); opacity: 0.55; }
.chip .dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: #fff; flex-shrink: 0;
}
.chip.off .dot { background: var(--c); }
.chip-count {
  font-style: normal; font-weight: 600;
  background: rgba(255,255,255,0.25); padding: 0 6px; border-radius: 10px;
  font-size: 0.85em;
}
.chip.off .chip-count { background: rgba(0,0,0,0.06); }
.chip-toggle-all {
  margin-left: auto; padding: 0.35em 0.9em;
  background: transparent; border: 1px solid var(--border);
  border-radius: 999px; color: var(--muted); font-size: 0.8em;
  cursor: pointer; font-family: inherit;
}
.chip-toggle-all:hover { background: var(--hover); color: var(--text); }

/* axis 라벨 (카테고리/변경 빈도 시각 그룹핑) */
.axis-label {
  font-size: 0.78em; color: var(--muted); font-weight: 500;
  margin-right: 0.4em; align-self: center;
}

/* git-controls (슬라이더 + 파티션 칩 + 경고) */
.git-controls {
  max-width: 1400px; margin: 1em auto;
  padding: 0.8em 1em; background: var(--panel);
  border: 1px solid var(--border); border-radius: 8px;
  display: flex; flex-direction: column; gap: 0.7em;
}
.git-controls .slider-row {
  display: flex; flex-wrap: wrap; gap: 1.2em; align-items: center;
}
.slider-label {
  display: inline-flex; align-items: center; gap: 0.5em;
  font-size: 0.88em;
}
.slider-title {
  color: var(--muted); font-weight: 500; min-width: 90px;
}
.slider-label input[type=range] { width: 200px; }
.slider-label input[type=number] {
  width: 64px; padding: 2px 4px; font-size: 0.9em;
  border: 1px solid var(--border); border-radius: 4px; font-family: inherit;
}
.slider-hint { color: var(--muted); font-size: 0.78em; }
.partition-chips {
  display: flex; flex-wrap: wrap; gap: 0.5em; align-items: center;
}
.partition-chip {
  /* 카테고리 칩과 동일한 .chip 클래스 재활용 — 추가 스타일 불필요 */
}
.git-warnings, .git-repos {
  font-size: 0.85em; background: var(--hover);
  border-radius: 6px; padding: 0.5em 0.8em;
}
.git-warnings summary, .git-repos summary {
  cursor: pointer; font-weight: 500; color: #b45309;
}
.git-repos summary { color: var(--accent); }
.git-warnings ul { margin: 0.5em 0 0; padding-left: 1.4em; }
.git-warnings li { color: #92400e; }
.git-shallow {
  display: inline-block; padding: 0 6px; border-radius: 8px;
  background: #fef3c7; color: #92400e; font-size: 0.7em; font-weight: 600;
  margin-left: 6px;
}

/* 파일 detail의 git history 패널 */
.git-history { margin-top: 1.2em; }
.git-history h3 {
  margin: 0 0 0.5em; font-size: 0.95em; color: #374151;
  display: flex; align-items: center; gap: 0.5em;
}
.git-history-summary {
  font-size: 0.82em; color: var(--muted); font-weight: 400;
}
.git-history-empty {
  color: var(--muted); font-size: 0.85em; margin: 0.5em 0;
  font-style: italic;
}
.commit-list {
  max-height: 400px; overflow-y: auto;
  border: 1px solid var(--border); border-radius: 6px;
}
.commit-row {
  display: grid;
  grid-template-columns: max-content max-content max-content 1fr;
  gap: 0.6em; padding: 4px 8px;
  border-bottom: 1px solid var(--border);
  font-size: 0.82em;
  align-items: center;
}
.commit-row:last-child { border-bottom: none; }
.commit-row.in-window { background: #ecfdf5; }
.commit-row.in-window .commit-date { color: #047857; font-weight: 600; }
.commit-row.out-window { opacity: 0.55; }
.commit-row .commit-hash {
  font-family: ui-monospace, monospace; font-size: 0.92em; color: var(--muted);
}
.commit-row .commit-date {
  font-family: ui-monospace, monospace; font-size: 0.85em;
}
.commit-row .commit-author { color: #6366f1; font-size: 0.82em; }
.commit-row .commit-subject { word-break: break-word; }
.commit-row .commit-rename {
  display: block; font-size: 0.8em; color: #b45309;
  margin-top: 2px;
}
.partition-pill {
  display: inline-block; padding: 1px 8px; border-radius: 10px;
  font-size: 0.78em; font-weight: 600; color: #fff;
}
.partition-commons { background: #3aa55d; }
.partition-variants { background: #d65a5a; }
.partition-untracked { background: #9aa5b1; }

/* 대시보드 */
.dashboard-grid {
  display: grid; grid-template-columns: 2fr 1fr 1fr; gap: 1em;
  max-width: 1400px; margin: 0 auto 1em;
}
.card {
  background: var(--panel); border: 1px solid var(--border);
  border-radius: 8px; padding: 1em;
}
.card.verification { max-width: 1400px; margin: 0 auto 1em; }
table { border-collapse: collapse; width: 100%; font-size: 0.88em; }
th, td { padding: 0.35em 0.5em; text-align: left; border-bottom: 1px solid var(--border); }
th { background: var(--hover); font-weight: 600; }
.bar { display: inline-block; height: 14px; vertical-align: middle; border-radius: 2px; }
.cat-pill {
  display: inline-block; padding: 1px 8px; border-radius: 10px;
  background: var(--c); color: #fff; font-size: 0.85em; font-weight: 500;
}
.conf-high { color: #15803d; font-weight: 600; }
.conf-medium { color: #c2410c; font-weight: 600; }
.conf-low { color: #b91c1c; font-weight: 600; }

/* 헤더 액션 버튼 */
.report-actions {
  max-width: 1400px; margin: 0 auto 0.75em;
  display: flex; justify-content: flex-end; gap: 6px;
}
.action-btn {
  padding: 6px 12px; font-size: 0.88em;
  border: 1px solid var(--border); border-radius: 5px;
  background: var(--panel); color: #1f2937;
  cursor: pointer; font-weight: 500;
  transition: background 0.1s, border-color 0.1s;
}
.action-btn:hover { background: var(--hover); border-color: var(--accent); }
.action-btn:active { background: var(--border); }

/* SVG 차트 (도넛 + 메서드 막대) */
.chart-row {
  display: flex; justify-content: center; margin: 0.25em 0 0.75em;
}
.donut { width: 160px; height: 160px; flex-shrink: 0; }
.donut path, .donut circle[data-cat] {
  transition: opacity 0.15s, transform 0.15s;
  transform-origin: 80px 80px;
}
.donut path:hover, .donut circle[data-cat]:hover {
  opacity: 0.85; transform: scale(1.03);
}
.donut-num {
  font-size: 22px; font-weight: 700; fill: #1f2937;
  font-family: -apple-system, "Segoe UI", system-ui, sans-serif;
}
.donut-lbl {
  font-size: 10px; fill: #6b7280;
  font-family: -apple-system, "Segoe UI", system-ui, sans-serif;
}
.method-chart { width: 100%; height: auto; max-width: 240px; }
.method-label {
  font-size: 10px; fill: #374151;
  font-family: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
}

/* Explorer (트리 + splitter + 상세) */
.explorer {
  display: flex; gap: 0;
  max-width: 1400px; margin: 0 auto;
}
.tree-panel {
  flex: 0 0 360px; min-width: 200px;
  background: var(--panel); border: 1px solid var(--border);
  border-radius: 8px 0 0 8px; padding: 1em; min-height: 400px;
  overflow: auto; max-height: 80vh;
}
.splitter {
  flex: 0 0 6px; cursor: col-resize;
  background: var(--border);
  transition: background 0.1s;
  position: relative;
}
.splitter:hover, .splitter.dragging { background: var(--accent); }
.splitter::before {
  content: ''; position: absolute; left: -3px; right: -3px;
  top: 0; bottom: 0;  /* 클릭 영역 확장 */
}
.detail-panel {
  flex: 1 1 auto; min-width: 280px;
  background: var(--panel); border: 1px solid var(--border);
  border-left: none;
  border-radius: 0 8px 8px 0; padding: 1em; min-height: 400px;
  overflow: auto; max-height: 80vh;
}

/* 트리 검색 */
.tree-search-row {
  display: flex; gap: 4px; margin-bottom: 8px; align-items: center;
}
.tree-search {
  flex: 1 1 auto; min-width: 0;
  padding: 5px 10px; font-size: 0.88em;
  border: 1px solid var(--border); border-radius: 4px;
  background: #fff; color: #1f2937;
}
.tree-search:focus {
  outline: none; border-color: var(--accent);
  box-shadow: 0 0 0 2px rgba(99, 102, 241, 0.15);
}
.tree-search-clear {
  flex: 0 0 auto;
  width: 26px; height: 26px;
  border: 1px solid var(--border); border-radius: 4px;
  background: var(--hover); color: var(--muted);
  cursor: pointer; font-size: 1.1em; line-height: 1;
  padding: 0;
  visibility: hidden;
}
.tree-search-row.has-query .tree-search-clear { visibility: visible; }
.tree-search-clear:hover { color: #1f2937; background: var(--border); }
.tree-row.search-hidden { display: none !important; }
.tree-row.search-hit { background: #fef3c7; }
.tree-row.search-hit .tree-name { font-weight: 600; }

/* 트리 노드 */
.tree-node { padding-left: 16px; }
.tree-row {
  display: flex; align-items: center; gap: 6px;
  padding: 2px 4px; border-radius: 4px; cursor: pointer;
  font-size: 0.9em;
}
.tree-row:hover { background: var(--hover); }
.tree-row.selected { background: #ede9fe; color: var(--accent); font-weight: 600; }
.tree-arrow {
  display: inline-block; width: 12px; flex-shrink: 0;
  color: var(--muted); transition: transform 0.1s;
  font-size: 0.7em; user-select: none;
}
.tree-arrow.collapsed { transform: rotate(-90deg); }
.tree-arrow.leaf { visibility: hidden; }
.tree-icon {
  flex-shrink: 0; font-size: 0.9em; opacity: 0.8;
}
.tree-name { flex: 0 1 auto; word-break: break-all; }
.tree-name.dir { font-weight: 500; color: #1e40af; }
.tree-badges { display: inline-flex; gap: 3px; margin-left: auto; flex-wrap: nowrap; }

/* 폴더 카운트 배지 (색 원 + 숫자) */
.badge {
  --c: #888;
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 18px; height: 18px; padding: 0 5px;
  background: var(--c); color: #fff;
  border-radius: 999px; font-size: 0.7em; font-weight: 600;
  line-height: 1;
}

/* 파일 라벨 미니 컬러바 */
.tree-cat-bar {
  width: 4px; height: 14px; border-radius: 1px;
  background: var(--c); flex-shrink: 0;
}

/* 상세 패널 */
.detail-panel .placeholder {
  color: var(--muted); margin-top: 4em; text-align: center; font-size: 0.95em;
}
.detail-path {
  font-family: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  font-size: 1.05em; word-break: break-all;
  background: var(--hover); padding: 8px 12px; border-radius: 6px;
  margin: 0 0 1em;
}
.detail-grid {
  display: grid; grid-template-columns: max-content 1fr;
  gap: 0.4em 1.2em; font-size: 0.92em;
}
.detail-grid dt { color: var(--muted); font-weight: 500; }
.detail-grid dd { margin: 0; word-break: break-word; }
.detail-reason { white-space: pre-wrap; line-height: 1.5; }

.tag {
  display: inline-block; background: #e0e7ff; color: #3730a3;
  padding: 1px 7px; border-radius: 4px; font-size: 0.78em;
  margin-right: 4px; font-weight: 500;
}
.tag-review { background: #fee2e2; color: #991b1b; }

@media (max-width: 1024px) {
  .dashboard-grid { grid-template-columns: 1fr; }
  .explorer { flex-direction: column; }
  .tree-panel, .detail-panel {
    flex: 1 1 auto; max-height: 50vh;
    border-radius: 8px; border-left: 1px solid var(--border);
  }
  .splitter { display: none; }
}
"""


# JS는 r-string. format에서 충돌하지 않도록 중괄호는 그대로 둔다 (str.format 미사용 영역).
_JS = r"""
(function() {
  const dataEl = document.getElementById('classifier-data');
  const colorsEl = document.getElementById('classifier-colors');
  const data = JSON.parse(dataEl.textContent);
  const COLORS = JSON.parse(colorsEl.textContent);
  const ALL_CATS = Object.keys(COLORS);

  const GIT = data.git_analysis || null;
  const COMMIT_POOL = data.commit_pool || {};
  const GIT_ACTIVE = GIT !== null;
  // 분석 시점 고정 (브라우저 시간 X). 슬라이더는 이 시점 기준 N일 윈도우.
  const NOW_MS = GIT_ACTIVE ? new Date(GIT.generated_at).getTime() : 0;
  const ALL_PARTS = ['commons', 'variants', 'untracked'];

  const STORAGE_KEY = 'classifier:state';

  const state = {
    activeCategories: new Set(ALL_CATS),
    activePartitions: new Set(ALL_PARTS),
    windowDays: GIT_ACTIVE ? GIT.default_window_days : 30,
    commitK: GIT_ACTIVE ? GIT.default_commit_threshold : 5,
  };

  // 저장된 상태 복원
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
    if (Array.isArray(saved.activeCategories)) {
      state.activeCategories = new Set(saved.activeCategories.filter(c => ALL_CATS.includes(c)));
      if (state.activeCategories.size === 0) state.activeCategories = new Set(ALL_CATS);
    }
    if (Array.isArray(saved.activePartitions)) {
      state.activePartitions = new Set(saved.activePartitions.filter(p => ALL_PARTS.includes(p)));
      if (state.activePartitions.size === 0) state.activePartitions = new Set(ALL_PARTS);
    }
    if (GIT_ACTIVE) {
      if (typeof saved.windowDays === 'number'
          && saved.windowDays >= 1 && saved.windowDays <= GIT.collection_window_days) {
        state.windowDays = saved.windowDays;
      }
      if (typeof saved.commitK === 'number' && saved.commitK >= 1) {
        state.commitK = saved.commitK;
      }
    }
  } catch (e) { /* 무시 */ }

  function persistState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        activeCategories: [...state.activeCategories],
        activePartitions: [...state.activePartitions],
        windowDays: state.windowDays,
        commitK: state.commitK,
      }));
    } catch (e) { /* quota 초과 등 */ }
  }

  // 파일별 partition 계산 (commits=null → untracked, []=commons, count<K=commons, ≥K=variants)
  // truncated=true이면 윈도우 내 commits.length가 K 이상인지가 부정확할 수 있어
  // count >= K이면 보수적으로 variants로 단정 (실제로는 더 많을 수 있음).
  function computePartition(file) {
    if (!GIT_ACTIVE) return 'untracked';
    if (!file.commits || file.repo_id == null) return 'untracked';
    const cutoff = NOW_MS - state.windowDays * 86400000;
    let inWindow = 0;
    for (const h of file.commits) {
      const meta = COMMIT_POOL[h];
      if (!meta) continue;
      const t = new Date(meta.date).getTime();
      if (t >= cutoff) inWindow++;
    }
    if (file.truncated && inWindow >= state.commitK) return 'variants';
    return inWindow < state.commitK ? 'commons' : 'variants';
  }

  // 모든 파일의 partition을 fileMeta에 캐싱 (트리 isVisible/배지에서 재참조).
  function recomputeAllPartitions() {
    for (const f of (data.files || [])) {
      f._partition = computePartition(f);
    }
  }

  const activeCategories = state.activeCategories;
  // path → 노드 객체. 위임 핸들러가 path로 노드를 O(1) 조회.
  const nodeIndex = new Map();
  let selectedPath = null;

  // 트리 합성: files 배열 → 디렉토리 트리
  function buildTree(files) {
    const root = { name: '', type: 'dir', fullPath: '', children: new Map(),
                   counts: {}, expanded: true };
    for (const f of files) {
      const parts = f.path.split('/').filter(Boolean);
      let cur = root;
      for (let i = 0; i < parts.length; i++) {
        const seg = parts[i];
        const isFile = (i === parts.length - 1);
        if (isFile) {
          cur.children.set(seg, {
            name: seg, type: 'file', fullPath: f.path, fileMeta: f,
          });
        } else {
          if (!cur.children.has(seg)) {
            const childPath = parts.slice(0, i + 1).join('/');
            cur.children.set(seg, {
              name: seg, type: 'dir', fullPath: childPath,
              children: new Map(), counts: {}, expanded: false,
            });
          }
          cur = cur.children.get(seg);
        }
      }
    }
    return root;
  }

  // 노드 인덱스 (fullPath → node) + 초기 펼침 상태 설정
  function indexAndInitExpansion(node, depth) {
    if (node.type === 'dir') {
      // 루트(depth=-1)의 직계 자식(폴더 깊이 0)은 펼침, 그 이하는 접힘.
      // 대용량에서 초기 DOM 노드 수를 직계 자식 수준으로 제한.
      if (depth >= 0) node.expanded = (depth === 0);
      nodeIndex.set(node.fullPath, node);
      for (const c of node.children.values()) indexAndInitExpansion(c, depth + 1);
    } else {
      nodeIndex.set(node.fullPath, node);
    }
  }

  // 카테고리 [+ 파티션] 카운트 누적.
  // GIT_ACTIVE면 키는 "Category|partition" (예: "Source|commons"),
  // 아니면 그냥 "Category". 슬라이더 변경 시 재호출 필요.
  function computeCounts(node) {
    if (node.type === 'file') {
      const cat = node.fileMeta.category;
      if (GIT_ACTIVE) {
        const part = node.fileMeta._partition || 'untracked';
        return { [cat + '|' + part]: 1 };
      }
      return { [cat]: 1 };
    }
    const counts = {};
    for (const child of node.children.values()) {
      const childCounts = computeCounts(child);
      for (const [k, n] of Object.entries(childCounts)) {
        counts[k] = (counts[k] || 0) + n;
      }
    }
    node.counts = counts;
    return counts;
  }

  // 디렉토리 노드의 카테고리별 합계 (배지 표시용 — 활성 파티션 합산).
  function categoryBadgeCount(node, cat) {
    if (!GIT_ACTIVE) return node.counts[cat] || 0;
    let total = 0;
    for (const part of state.activePartitions) {
      total += node.counts[cat + '|' + part] || 0;
    }
    return total;
  }

  // 활성 카테고리 + 파티션 기준 가시 여부 (직교 필터)
  function isVisible(node) {
    if (node.type === 'file') {
      if (!state.activeCategories.has(node.fileMeta.category)) return false;
      if (GIT_ACTIVE) {
        const part = node.fileMeta._partition || 'untracked';
        if (!state.activePartitions.has(part)) return false;
      }
      return true;
    }
    // 폴더: 자식 중 보이는 게 하나라도 있는지 (lazy 카운트)
    if (GIT_ACTIVE) {
      for (const cat of state.activeCategories) {
        for (const part of state.activePartitions) {
          const key = cat + '|' + part;
          if ((node.counts[key] || 0) > 0) return true;
        }
      }
      return false;
    }
    for (const cat of state.activeCategories) {
      if ((node.counts[cat] || 0) > 0) return true;
    }
    return false;
  }

  function compareNodes(a, b) {
    if (a.type !== b.type) return a.type === 'dir' ? -1 : 1;
    return a.name.localeCompare(b.name);
  }

  function partitionLabel(part) {
    if (part === 'commons') return '공통부';
    if (part === 'variants') return '가변부';
    return 'git-미분류';
  }

  // 파티션 칩 카운트 갱신.
  // 활성 카테고리에 속한 파일만 집계 (카테고리 토글에 따라 동적으로 변함).
  function updatePartitionChipCounts() {
    if (!GIT_ACTIVE) return;
    const counts = { commons: 0, variants: 0, untracked: 0 };
    for (const f of (data.files || [])) {
      if (!state.activeCategories.has(f.category)) continue;
      const p = f._partition || 'untracked';
      counts[p] = (counts[p] || 0) + 1;
    }
    document.querySelectorAll('[data-part-count]').forEach(el => {
      const k = el.dataset.partCount;
      el.textContent = counts[k] || 0;
    });
  }

  // 렌더 — 트리 영역 전체를 갈아끼움 (카테고리 토글 시).
  // 단 expanded=false인 폴더는 자식 DOM을 만들지 않으므로 비용은 펼쳐진 노드 수에만 비례.
  function renderTree() {
    const container = document.getElementById('tree-root');
    container.innerHTML = '';
    if (treeRoot.children.size === 0) {
      container.textContent = '(파일 없음)';
      return;
    }
    const sorted = [...treeRoot.children.values()].sort(compareNodes);
    const frag = document.createDocumentFragment();
    for (const child of sorted) {
      if (!isVisible(child)) continue;
      frag.appendChild(renderNode(child, 0));
    }
    container.appendChild(frag);
  }

  // row 헤더만 만든다. 자식은 expanded일 때만 같이 렌더.
  function buildRow(node) {
    const row = document.createElement('div');
    row.className = 'tree-row';
    row.dataset.path = node.fullPath;
    row.dataset.type = node.type;
    if (selectedPath === node.fullPath) row.classList.add('selected');

    if (node.type === 'dir') {
      const arrow = document.createElement('span');
      arrow.className = 'tree-arrow';
      if (!node.expanded) arrow.classList.add('collapsed');
      arrow.textContent = '▼';
      row.appendChild(arrow);

      const icon = document.createElement('span');
      icon.className = 'tree-icon';
      icon.textContent = '📁';
      row.appendChild(icon);

      const name = document.createElement('span');
      name.className = 'tree-name dir';
      name.textContent = node.name;
      row.appendChild(name);

      const badges = document.createElement('span');
      badges.className = 'tree-badges';
      for (const cat of ALL_CATS) {
        if (!state.activeCategories.has(cat)) continue;
        const n = categoryBadgeCount(node, cat);
        if (n === 0) continue;
        const b = document.createElement('span');
        b.className = 'badge';
        b.style.setProperty('--c', COLORS[cat]);
        b.textContent = n;
        b.title = cat + ': ' + n + '개';
        b.dataset.cat = cat;
        badges.appendChild(b);
      }
      row.appendChild(badges);
    } else {
      const arrow = document.createElement('span');
      arrow.className = 'tree-arrow leaf';
      arrow.textContent = '·';
      row.appendChild(arrow);

      const bar = document.createElement('span');
      bar.className = 'tree-cat-bar';
      bar.style.setProperty('--c', COLORS[node.fileMeta.category] || '#888');
      bar.title = node.fileMeta.category;
      row.appendChild(bar);

      const name = document.createElement('span');
      name.className = 'tree-name file';
      name.textContent = node.name;
      row.appendChild(name);

      if (GIT_ACTIVE) {
        const part = node.fileMeta._partition || 'untracked';
        const pp = document.createElement('span');
        pp.className = 'partition-pill partition-' + part;
        pp.textContent = partitionLabel(part);
        pp.dataset.part = part;
        row.appendChild(pp);
      }

      if ((node.fileMeta.tags || []).indexOf('needs-review') !== -1) {
        const t = document.createElement('span');
        t.className = 'tag tag-review';
        t.textContent = 'needs-review';
        row.appendChild(t);
      }
    }
    return row;
  }

  function renderNode(node) {
    const wrap = document.createElement('div');
    wrap.className = 'tree-node';
    wrap.appendChild(buildRow(node));

    if (node.type === 'dir') {
      const children = document.createElement('div');
      children.className = 'tree-children';
      if (node.expanded) {
        const sorted = [...node.children.values()].sort(compareNodes);
        const frag = document.createDocumentFragment();
        for (const c of sorted) {
          if (!isVisible(c)) continue;
          frag.appendChild(renderNode(c));
        }
        children.appendChild(frag);
        children.dataset.built = '1';
      } else {
        children.style.display = 'none';
      }
      wrap.appendChild(children);
    }
    return wrap;
  }

  // 위임 클릭 핸들러 — 노드별 addEventListener 0개.
  function setupTreeDelegation() {
    const treeRootEl = document.getElementById('tree-root');
    treeRootEl.addEventListener('click', (e) => {
      const row = e.target.closest('.tree-row');
      if (!row || !treeRootEl.contains(row)) return;
      const node = nodeIndex.get(row.dataset.path);
      if (!node) return;
      if (node.type === 'dir') toggleDir(node, row);
      else selectFile(node.fileMeta, row);
    });
  }

  function toggleDir(node, rowEl) {
    node.expanded = !node.expanded;
    const arrow = rowEl.querySelector('.tree-arrow');
    if (arrow) arrow.classList.toggle('collapsed', !node.expanded);
    const childrenWrap = rowEl.parentElement.querySelector(':scope > .tree-children');
    if (!childrenWrap) return;
    if (node.expanded) {
      // 처음 펼치는 경우에만 lazy build
      if (childrenWrap.dataset.built !== '1') {
        const sorted = [...node.children.values()].sort(compareNodes);
        const frag = document.createDocumentFragment();
        for (const c of sorted) {
          if (!isVisible(c)) continue;
          frag.appendChild(renderNode(c));
        }
        childrenWrap.appendChild(frag);
        childrenWrap.dataset.built = '1';
      }
      childrenWrap.style.display = '';
    } else {
      childrenWrap.style.display = 'none';
    }
  }

  function selectFile(fileMeta, rowEl) {
    selectedPath = fileMeta.path;
    document.querySelectorAll('.tree-row.selected').forEach(el => el.classList.remove('selected'));
    rowEl.classList.add('selected');

    const panel = document.getElementById('detail-panel');
    panel.innerHTML = '';

    const path = document.createElement('div');
    path.className = 'detail-path';
    path.textContent = fileMeta.path;
    panel.appendChild(path);

    const dl = document.createElement('dl');
    dl.className = 'detail-grid';

    const cat = document.createElement('span');
    cat.className = 'cat-pill';
    cat.style.setProperty('--c', COLORS[fileMeta.category] || '#888');
    cat.textContent = fileMeta.category;
    appendRow(dl, '카테고리', cat);

    const conf = document.createElement('span');
    conf.className = 'conf-' + fileMeta.confidence;
    conf.textContent = fileMeta.confidence;
    appendRow(dl, 'Confidence', conf);

    appendRow(dl, '분류 방법', textNode(fileMeta.method, 'code'));

    const reason = document.createElement('div');
    reason.className = 'detail-reason';
    reason.textContent = fileMeta.reason || '(없음)';
    appendRow(dl, '사유', reason);

    if (fileMeta.tags && fileMeta.tags.length) {
      const tagsWrap = document.createElement('div');
      for (const t of fileMeta.tags) {
        const span = document.createElement('span');
        span.className = 'tag' + (t === 'needs-review' ? ' tag-review' : '');
        span.textContent = t;
        tagsWrap.appendChild(span);
      }
      appendRow(dl, '태그', tagsWrap);
    }

    // GIT_ACTIVE이면 partition도 표시
    if (GIT_ACTIVE) {
      const part = fileMeta._partition || 'untracked';
      const pp = document.createElement('span');
      pp.className = 'partition-pill partition-' + part;
      pp.textContent = partitionLabel(part);
      appendRow(dl, '변경 빈도', pp);
      if (fileMeta.repo_id) {
        appendRow(dl, 'Git repo', textNode(fileMeta.repo_id, 'code'));
      }
    }

    panel.appendChild(dl);

    // Git history 섹션
    if (GIT_ACTIVE) {
      panel.appendChild(renderGitHistory(fileMeta));
    }
  }

  function renderGitHistory(fileMeta) {
    const wrap = document.createElement('div');
    wrap.className = 'git-history';

    const h3 = document.createElement('h3');
    h3.textContent = 'Git History ';
    const summary = document.createElement('span');
    summary.className = 'git-history-summary';
    h3.appendChild(summary);
    wrap.appendChild(h3);

    if (!fileMeta.commits) {
      // null = untracked (매핑 안 됨 또는 git 트래킹 안 됨)
      const p = document.createElement('p');
      p.className = 'git-history-empty';
      p.textContent = '이 파일은 git에 트래킹되지 않거나 매핑된 repo가 없습니다.';
      wrap.appendChild(p);
      summary.textContent = '(untracked)';
      return wrap;
    }
    if (fileMeta.commits.length === 0) {
      const p = document.createElement('p');
      p.className = 'git-history-empty';
      p.textContent = '수집 윈도우(' + GIT.collection_window_days + '일) 내 커밋이 없습니다.';
      wrap.appendChild(p);
      summary.textContent = '(0 커밋)';
      return wrap;
    }

    const cutoff = NOW_MS - state.windowDays * 86400000;
    let inWindow = 0;
    for (const h of fileMeta.commits) {
      const meta = COMMIT_POOL[h];
      if (!meta) continue;
      if (new Date(meta.date).getTime() >= cutoff) inWindow++;
    }

    summary.textContent =
      '(' + fileMeta.commits.length + '개 중 윈도우 내 ' + inWindow + '개, ' +
      '기준 K=' + state.commitK + ')';

    if (fileMeta.truncated) {
      const t = document.createElement('p');
      t.className = 'git-history-empty';
      t.textContent = '주의: 최신 ' + fileMeta.commits.length + '개 커밋만 보유 (이전 history는 절단됨).';
      wrap.appendChild(t);
    }

    if (inWindow === 0) {
      const t = document.createElement('p');
      t.className = 'git-history-empty';
      t.textContent = '최근 ' + state.windowDays + '일 윈도우 내 변경 없음 — 아래는 그 이전 history입니다.';
      wrap.appendChild(t);
    }

    const list = document.createElement('div');
    list.className = 'commit-list';
    const renameByHash = {};
    for (const rh of (fileMeta.rename_history || [])) {
      renameByHash[rh.hash] = rh.from;
    }

    for (const h of fileMeta.commits) {
      const meta = COMMIT_POOL[h];
      if (!meta) continue;
      const ts = new Date(meta.date).getTime();
      const inWin = ts >= cutoff;
      const row = document.createElement('div');
      row.className = 'commit-row ' + (inWin ? 'in-window' : 'out-window');

      const hashEl = document.createElement('span');
      hashEl.className = 'commit-hash';
      hashEl.textContent = h;
      row.appendChild(hashEl);

      const dateEl = document.createElement('span');
      dateEl.className = 'commit-date';
      dateEl.textContent = (meta.date || '').slice(0, 10);
      dateEl.title = meta.date || '';
      row.appendChild(dateEl);

      const authorEl = document.createElement('span');
      authorEl.className = 'commit-author';
      authorEl.textContent = meta.author || '';
      row.appendChild(authorEl);

      const subjEl = document.createElement('span');
      subjEl.className = 'commit-subject';
      subjEl.textContent = meta.subject || '';
      if (renameByHash[h]) {
        const ren = document.createElement('span');
        ren.className = 'commit-rename';
        ren.textContent = '← 이전 경로: ' + renameByHash[h];
        subjEl.appendChild(ren);
      }
      row.appendChild(subjEl);

      list.appendChild(row);
    }
    wrap.appendChild(list);
    return wrap;
  }

  function appendRow(dl, label, valueNode) {
    const dt = document.createElement('dt');
    dt.textContent = label;
    const dd = document.createElement('dd');
    if (typeof valueNode === 'string') dd.textContent = valueNode;
    else dd.appendChild(valueNode);
    dl.appendChild(dt);
    dl.appendChild(dd);
  }

  function textNode(text, tag) {
    const el = document.createElement(tag || 'span');
    el.textContent = text;
    return el;
  }

  // 칩 토글 (카테고리 + 파티션 공통 핸들러)
  function refreshCategoryChipUI() {
    document.querySelectorAll('.chip[data-cat]').forEach(chip => {
      if (state.activeCategories.has(chip.dataset.cat)) {
        chip.classList.add('on'); chip.classList.remove('off');
      } else {
        chip.classList.remove('on'); chip.classList.add('off');
      }
    });
  }

  function refreshPartitionChipUI() {
    document.querySelectorAll('.chip[data-part]').forEach(chip => {
      if (state.activePartitions.has(chip.dataset.part)) {
        chip.classList.add('on'); chip.classList.remove('off');
      } else {
        chip.classList.remove('on'); chip.classList.add('off');
      }
    });
  }

  function setupChips() {
    document.querySelectorAll('.chip[data-cat]').forEach(chip => {
      chip.addEventListener('click', () => {
        const cat = chip.dataset.cat;
        if (state.activeCategories.has(cat)) state.activeCategories.delete(cat);
        else state.activeCategories.add(cat);
        refreshCategoryChipUI();
        updatePartitionChipCounts();  // 활성 카테고리만 집계하므로 갱신
        renderTree();
        persistState();
      });
    });

    document.getElementById('toggle-all').addEventListener('click', () => {
      const allOn = state.activeCategories.size === ALL_CATS.length;
      state.activeCategories.clear();
      if (!allOn) ALL_CATS.forEach(c => state.activeCategories.add(c));
      refreshCategoryChipUI();
      updatePartitionChipCounts();
      renderTree();
      persistState();
    });

    if (!GIT_ACTIVE) return;

    document.querySelectorAll('.chip[data-part]').forEach(chip => {
      chip.addEventListener('click', () => {
        const p = chip.dataset.part;
        if (state.activePartitions.has(p)) state.activePartitions.delete(p);
        else state.activePartitions.add(p);
        refreshPartitionChipUI();
        renderTree();
        persistState();
      });
    });

    const partAll = document.getElementById('partition-toggle-all');
    if (partAll) {
      partAll.addEventListener('click', () => {
        const allOn = state.activePartitions.size === ALL_PARTS.length;
        state.activePartitions.clear();
        if (!allOn) ALL_PARTS.forEach(p => state.activePartitions.add(p));
        refreshPartitionChipUI();
        renderTree();
        persistState();
      });
    }
  }

  // 슬라이더 (range + number 동기화) + 디바운스 100ms
  function setupSliders() {
    if (!GIT_ACTIVE) return;
    const wRange = document.getElementById('window-days-range');
    const wNum = document.getElementById('window-days-num');
    const kRange = document.getElementById('commit-k-range');
    const kNum = document.getElementById('commit-k-num');
    if (!wRange || !kRange) return;

    // 초기값 복원
    wRange.value = state.windowDays;
    wNum.value = state.windowDays;
    kRange.value = state.commitK;
    kNum.value = state.commitK;

    let timer = null;
    function schedule() {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        recomputeAllPartitions();
        // counts는 partition을 포함하므로 재계산
        computeCounts(treeRoot);
        updatePartitionChipCounts();
        renderTree();
        if (selectedPath) {
          const node = nodeIndex.get(selectedPath);
          if (node && node.type === 'file') {
            const row = document.querySelector('.tree-row.selected');
            selectFile(node.fileMeta, row || document.createElement('div'));
          }
        }
      }, 100);
    }

    function syncN(val) {
      const v = clamp(parseInt(val, 10) || 1, 1, parseInt(wRange.max, 10));
      state.windowDays = v;
      wRange.value = v;
      wNum.value = v;
      schedule();
    }
    function syncK(val) {
      const v = clamp(parseInt(val, 10) || 1, 1, parseInt(kRange.max, 10));
      state.commitK = v;
      kRange.value = v;
      kNum.value = v;
      schedule();
    }

    wRange.addEventListener('input', e => syncN(e.target.value));
    wNum.addEventListener('input', e => syncN(e.target.value));
    kRange.addEventListener('input', e => syncK(e.target.value));
    kNum.addEventListener('input', e => syncK(e.target.value));

    // 슬라이더 'change'(놓는 순간)에 영구 저장
    wRange.addEventListener('change', persistState);
    wNum.addEventListener('change', persistState);
    kRange.addEventListener('change', persistState);
    kNum.addEventListener('change', persistState);
  }

  function clamp(n, lo, hi) {
    return Math.min(Math.max(n, lo), hi);
  }

  // 트리/상세 패널 사이 splitter 드래그.
  function setupSplitter() {
    const splitter = document.getElementById('splitter');
    const treePanel = document.getElementById('tree-panel');
    if (!splitter || !treePanel) return;

    const KEY = 'classifier:tree-width';
    const saved = parseInt(localStorage.getItem(KEY) || '0', 10);
    if (saved >= 200 && saved <= 1000) {
      treePanel.style.flexBasis = saved + 'px';
    }

    splitter.addEventListener('mousedown', (e) => {
      e.preventDefault();
      splitter.classList.add('dragging');
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';

      const startX = e.clientX;
      const startW = treePanel.getBoundingClientRect().width;
      const explorer = treePanel.parentElement;
      const maxW = Math.max(280, explorer.getBoundingClientRect().width - 280);

      function onMove(ev) {
        let w = startW + (ev.clientX - startX);
        w = Math.max(200, Math.min(maxW, w));
        treePanel.style.flexBasis = w + 'px';
      }
      function onUp() {
        splitter.classList.remove('dragging');
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        const w = parseInt(treePanel.style.flexBasis, 10);
        if (w) localStorage.setItem(KEY, String(w));
      }
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    });
  }

  // 트리 검색: 입력 시 매칭 노드만 표시. 디렉토리 매칭이면 자식 펼침.
  function setupTreeSearch() {
    const input = document.getElementById('tree-search');
    const clearBtn = document.getElementById('tree-search-clear');
    const row = input ? input.closest('.tree-search-row') : null;
    const treeRootEl2 = document.getElementById('tree-root');
    if (!input || !treeRootEl2) return;

    const SEARCH_KEY = 'classifier:tree-search';
    const saved = localStorage.getItem(SEARCH_KEY) || '';
    if (saved) input.value = saved;

    function applyFilter() {
      const q = input.value.trim().toLowerCase();
      if (row) row.classList.toggle('has-query', q.length > 0);
      localStorage.setItem(SEARCH_KEY, q);

      const rows = treeRootEl2.querySelectorAll('.tree-row');
      if (!q) {
        rows.forEach(r => {
          r.classList.remove('search-hidden', 'search-hit');
        });
        return;
      }

      // 1차 매칭 표시
      const matched = new Set();
      rows.forEach(r => {
        const nameEl = r.querySelector('.tree-name');
        const text = (nameEl ? nameEl.textContent : '').toLowerCase();
        if (text.includes(q)) {
          matched.add(r);
          r.classList.add('search-hit');
        } else {
          r.classList.remove('search-hit');
        }
      });

      // 2차: 매칭된 노드의 모든 조상 노드도 표시 (트리 가시성 보존)
      const visible = new Set(matched);
      matched.forEach(node => {
        let parent = node.parentElement;
        while (parent && parent !== treeRootEl2) {
          if (parent.classList && parent.classList.contains('tree-node')) {
            const headerRow = parent.querySelector(':scope > .tree-row');
            if (headerRow) visible.add(headerRow);
          }
          parent = parent.parentElement;
        }
      });

      // 3차: 디렉토리가 매칭되면 그 하위 전부 보이게
      matched.forEach(node => {
        const wrapper = node.parentElement;  // .tree-node
        if (wrapper) {
          wrapper.querySelectorAll('.tree-row').forEach(r => visible.add(r));
        }
      });

      rows.forEach(r => {
        if (visible.has(r)) r.classList.remove('search-hidden');
        else r.classList.add('search-hidden');
      });
    }

    input.addEventListener('input', applyFilter);
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        input.value = '';
        applyFilter();
        input.focus();
      });
    }
    if (saved) applyFilter();
  }

  // CSV 내보내기 — 임베디드 JSON을 클라이언트에서 CSV로 변환 후 다운로드.
  function setupCsvExport() {
    const btn = document.getElementById('export-csv');
    if (!btn) return;
    btn.addEventListener('click', () => {
      const header = ['path', 'category', 'confidence', 'method', 'reason', 'tags'];
      const rows = [header];
      for (const f of data.files || []) {
        rows.push([
          f.path || '',
          f.category || '',
          f.confidence || '',
          f.method || '',
          String(f.reason || '').replace(/[\r\n]+/g, ' '),
          Array.isArray(f.tags) ? f.tags.join('|') : '',
        ]);
      }
      function quote(s) {
        const v = String(s);
        if (/[",\r\n]/.test(v)) return '"' + v.replace(/"/g, '""') + '"';
        return v;
      }
      const csv = rows.map(row => row.map(quote).join(',')).join('\r\n');
      // BOM 포함 (Excel 한글 호환)
      const blob = new Blob(['﻿' + csv], {type: 'text/csv;charset=utf-8;'});
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'classification_report.csv';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    });
  }

  // 부트스트랩
  recomputeAllPartitions();
  const treeRoot = buildTree(data.files || []);
  computeCounts(treeRoot);
  indexAndInitExpansion(treeRoot, -1);
  refreshCategoryChipUI();
  refreshPartitionChipUI();
  updatePartitionChipCounts();
  setupChips();
  setupSliders();
  setupTreeDelegation();
  setupSplitter();
  renderTree();
  setupTreeSearch();
  setupCsvExport();
})();
"""


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>File Classification Report</title>
<style>__CSS__</style>
</head>
<body>
<header>
__HEADER_META__
</header>

<div class="report-actions">
  <button type="button" id="export-csv" class="action-btn"
          aria-label="현재 분류 결과를 CSV로 내보내기">
    📥 CSV 내보내기
  </button>
</div>

<section class="category-chips" aria-label="카테고리 토글">
  <span class="axis-label">분류 카테고리:</span>
  __CHIPS__
</section>

__GIT_CONTROLS__

<section class="dashboard">
__DASHBOARD__
</section>

__VERIFICATION__

<main class="explorer">
  <aside class="tree-panel" id="tree-panel" aria-label="폴더 트리">
    <h2>폴더 트리</h2>
    <div class="tree-search-row">
      <input type="search" id="tree-search" class="tree-search"
             placeholder="🔍 파일/폴더 검색..."
             aria-label="트리 검색" autocomplete="off">
      <button type="button" id="tree-search-clear" class="tree-search-clear"
              aria-label="검색어 지우기" title="지우기">×</button>
    </div>
    <div id="tree-root"></div>
  </aside>
  <div id="splitter" class="splitter" role="separator"
       aria-orientation="vertical" aria-label="패널 크기 조절"
       title="드래그하여 패널 폭 조절" tabindex="0"></div>
  <section class="detail-panel" id="detail-panel" aria-label="파일 상세">
    <h2>파일 상세</h2>
    <p class="placeholder">트리에서 파일을 클릭하면 분류 메타가 여기 표시됩니다.</p>
  </section>
</main>

<script id="classifier-data" type="application/json">__DATA_JSON__</script>
<script id="classifier-colors" type="application/json">__COLORS_JSON__</script>
<script>__JS__</script>
</body>
</html>
"""


