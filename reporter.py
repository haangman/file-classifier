"""레포트 생성기 (plan.md §11). JSON + 인터랙티브 HTML 출력."""

from __future__ import annotations

import html
import json
import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config_loader import AppConfig
from models import (
    Category,
    ClassificationMethod,
    ClassificationResult,
    Confidence,
)
from progress import ProgressDisplay


# ─────────────────────────────────────────────────────────
# 카테고리 색 팔레트 — 칩·배지·상세 패널·파일 라벨이 공유하는 단일 진실
# ─────────────────────────────────────────────────────────

CATEGORY_COLORS: dict[str, str] = {
    "Source": "#4a90e2",  # 파랑
    "Vendor": "#9b59b6",  # 보라
    "Build":  "#e67e22",  # 주황
    "Config": "#1abc9c",  # 청록
    "Infra":  "#e74c3c",  # 빨강
    "Test":   "#27ae60",  # 초록
    "Asset":  "#e91e63",  # 분홍
    "Doc":    "#795548",  # 갈색
    "Others": "#7f8c8d",  # 회색
}

# 9개 카테고리 모두 색이 정의되어 있는지 import 시점에 확인 (회귀 방지)
_missing = {c.value for c in Category} - set(CATEGORY_COLORS)
if _missing:
    raise RuntimeError(f"CATEGORY_COLORS에 빠진 카테고리: {_missing}")


def generate_report(
    results: list[ClassificationResult],
    project_root: str,
    config: AppConfig,
    verification_stats: Optional[dict],
    progress: ProgressDisplay,
    logger: logging.Logger,
) -> tuple[str, str]:
    """JSON + HTML 레포트 생성. (json_path, html_path) 반환."""
    out_dir = Path(config.output.directory)
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / config.output.json_filename
    html_path = out_dir / config.output.html_filename
    log_path = out_dir / config.output.log_filename

    data = _build_json(results, project_root, config, verification_stats)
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
) -> dict:
    total = len(results)

    cat_counts = Counter(r.category for r in results)
    summary = {}
    for cat in Category:
        count = cat_counts.get(cat, 0)
        pct = 0.0 if total == 0 else round(count / total * 100, 1)
        summary[cat.value] = {"count": count, "percentage": pct}

    method_counts = Counter(r.method for r in results)
    methods = {m.value: method_counts.get(m, 0) for m in ClassificationMethod}

    conf_counts = Counter(r.confidence for r in results)
    confidence = {c.value: conf_counts.get(c, 0) for c in Confidence}

    files_out = []
    for r in results:
        files_out.append({
            "path": r.file.path,
            "category": r.category.value,
            "confidence": r.confidence.value,
            "method": r.method.value,
            "reason": r.reason,
            "tags": list(r.tags),
        })

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project_root": project_root,
        "config_file": config.config_path,
        "total_files": total,
        "llm_provider": {
            "provider": config.llm.provider,
            "model": config.llm.model,
        },
        "summary": summary,
        "classification_methods": methods,
        "verification_stats": verification_stats,
        "confidence_distribution": confidence,
        "files": files_out,
    }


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
    colors_payload = _safe_json_for_html(CATEGORY_COLORS)

    header_meta = _render_header(data)
    chips_html = _render_chips(data)
    dashboard_html = _render_dashboard(data)
    verification_html = _render_verification(data.get("verification_stats"))

    # CSS와 JS에 중괄호가 많아 str.format 대신 단순 토큰 치환 사용.
    out = _HTML_TEMPLATE
    for token, replacement in (
        ("__CSS__", _CSS),
        ("__HEADER_META__", header_meta),
        ("__CHIPS__", chips_html),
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
    chips: list[str] = []
    for cat in Category:
        info = summary.get(cat.value, {"count": 0})
        color = CATEGORY_COLORS[cat.value]
        chips.append(
            f"<button type='button' class='chip on' data-cat='{html.escape(cat.value)}' "
            f"style='--c:{color}'>"
            f"<span class='dot' aria-hidden='true'></span>"
            f"<span class='chip-label'>{html.escape(cat.value)}</span>"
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

    # 카테고리 막대
    bar_rows: list[str] = []
    max_count = max((v["count"] for v in summary.values()), default=0) or 1
    for cat in Category:
        info = summary.get(cat.value, {"count": 0, "percentage": 0.0})
        count = info.get("count", 0)
        pct = info.get("percentage", 0.0)
        bar_w = int(count / max_count * 240) if max_count else 0
        color = CATEGORY_COLORS[cat.value]
        bar_rows.append(
            f"<tr>"
            f"<td><span class='cat-pill' style='--c:{color}'>{html.escape(cat.value)}</span></td>"
            f"<td>{count}</td>"
            f"<td>{pct:.1f}%</td>"
            f"<td><span class='bar' style='width:{bar_w}px;background:{color}'></span></td>"
            f"</tr>"
        )

    # 분류 방법 분포
    method_rows: list[str] = []
    for method, count in data.get("classification_methods", {}).items():
        method_rows.append(
            f"<tr><td><code>{html.escape(method)}</code></td><td>{count}</td></tr>"
        )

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
        f"    <table>"
        f"      <thead><tr><th>카테고리</th><th>파일 수</th><th>비율</th><th>막대</th></tr></thead>"
        f"      <tbody>{''.join(bar_rows)}</tbody>"
        f"    </table>"
        f"  </section>"
        f"  <section class='card'>"
        f"    <h2>분류 방법 분포</h2>"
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


def _render_color_css_vars() -> str:
    """:root 안에 들어갈 카테고리 색 CSS 변수."""
    lines = []
    for name, color in CATEGORY_COLORS.items():
        lines.append(f"  --cat-{name.lower()}: {color};")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────
# CSS · JS · HTML 템플릿
# ─────────────────────────────────────────────────────────

_CSS = r"""
:root {
__COLOR_VARS__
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

  const activeCategories = new Set(ALL_CATS);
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

  // 카테고리 카운트 누적 (한 번만 — 카테고리 토글에 영향 없음)
  function computeCounts(node) {
    if (node.type === 'file') {
      return { [node.fileMeta.category]: 1 };
    }
    const counts = {};
    for (const child of node.children.values()) {
      const childCounts = computeCounts(child);
      for (const [cat, n] of Object.entries(childCounts)) {
        counts[cat] = (counts[cat] || 0) + n;
      }
    }
    node.counts = counts;
    return counts;
  }

  // 활성 카테고리 기준 가시 여부
  function isVisible(node) {
    if (node.type === 'file') {
      return activeCategories.has(node.fileMeta.category);
    }
    for (const cat of Object.keys(node.counts)) {
      if (activeCategories.has(cat) && node.counts[cat] > 0) return true;
    }
    return false;
  }

  function compareNodes(a, b) {
    if (a.type !== b.type) return a.type === 'dir' ? -1 : 1;
    return a.name.localeCompare(b.name);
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
        if (!activeCategories.has(cat)) continue;
        const n = node.counts[cat] || 0;
        if (n === 0) continue;
        const b = document.createElement('span');
        b.className = 'badge';
        b.style.setProperty('--c', COLORS[cat]);
        b.textContent = n;
        b.title = cat + ': ' + n + '개';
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

    panel.appendChild(dl);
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

  // 칩 토글
  function setupChips() {
    document.querySelectorAll('.chip[data-cat]').forEach(chip => {
      chip.addEventListener('click', () => {
        const cat = chip.dataset.cat;
        if (activeCategories.has(cat)) {
          activeCategories.delete(cat);
          chip.classList.add('off');
          chip.classList.remove('on');
        } else {
          activeCategories.add(cat);
          chip.classList.remove('off');
          chip.classList.add('on');
        }
        renderTree();
      });
    });

    document.getElementById('toggle-all').addEventListener('click', () => {
      const allOn = activeCategories.size === ALL_CATS.length;
      activeCategories.clear();
      if (!allOn) ALL_CATS.forEach(c => activeCategories.add(c));
      document.querySelectorAll('.chip[data-cat]').forEach(chip => {
        if (activeCategories.has(chip.dataset.cat)) {
          chip.classList.add('on'); chip.classList.remove('off');
        } else {
          chip.classList.remove('on'); chip.classList.add('off');
        }
      });
      renderTree();
    });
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

  // 부트스트랩
  const treeRoot = buildTree(data.files || []);
  computeCounts(treeRoot);
  indexAndInitExpansion(treeRoot, -1);
  setupChips();
  setupTreeDelegation();
  setupSplitter();
  renderTree();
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

<section class="category-chips" aria-label="카테고리 토글">
  __CHIPS__
</section>

<section class="dashboard">
__DASHBOARD__
</section>

__VERIFICATION__

<main class="explorer">
  <aside class="tree-panel" id="tree-panel" aria-label="폴더 트리">
    <h2>폴더 트리</h2>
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


# CSS 안에 카테고리 색 변수 주입 (CSS는 .format 미사용 — _CSS는 r-string)
def _build_html_finalize_css() -> str:
    """모듈 import 시점에 CSS의 __COLOR_VARS__ 토큰을 실제 변수로 치환."""
    return _CSS.replace("__COLOR_VARS__", _render_color_css_vars())


# 모듈 로딩 시점에 한 번 치환해두기
_CSS = _build_html_finalize_css()
