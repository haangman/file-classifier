"""HTML 레포트 템플릿/스타일/스크립트 상수 (reporter 패키지 내부)."""

from __future__ import annotations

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
