"""레포트 생성기 (plan.md §11). JSON + HTML 출력."""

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
# JSON 빌더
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
# HTML 빌더
# ─────────────────────────────────────────────────────────

_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>File Classification Report</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
          max-width: 1200px; margin: 2em auto; padding: 0 1em; color: #222; }}
  h1 {{ border-bottom: 2px solid #333; padding-bottom: 0.3em; }}
  h2 {{ color: #444; margin-top: 2em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1em 0; }}
  th, td {{ border: 1px solid #ddd; padding: 0.4em 0.7em; text-align: left; }}
  th {{ background: #f5f5f5; }}
  .bar {{ background: #4a90e2; height: 18px; display: inline-block; vertical-align: middle; }}
  .meta {{ color: #666; font-size: 0.9em; }}
  .tag {{ display: inline-block; background: #eef; color: #336;
          padding: 1px 6px; border-radius: 3px; font-size: 0.8em; margin-right: 3px; }}
  .tag-review {{ background: #fee; color: #900; }}
  .conf-high {{ color: #2a7; }}
  .conf-medium {{ color: #e80; }}
  .conf-low {{ color: #c33; }}
  .cat-source {{ border-left: 3px solid #4a90e2; }}
  .cat-others {{ border-left: 3px solid #999; }}
</style>
</head>
<body>
<h1>파일 분류 레포트</h1>
<p class="meta">
  생성 시각: {generated_at}<br>
  프로젝트 루트: {project_root}<br>
  설정 파일: {config_file}<br>
  LLM 프로바이더: {provider} / {model}<br>
  전체 파일: <strong>{total_files}</strong>개
</p>

<h2>카테고리별 요약</h2>
<table>
  <tr><th>카테고리</th><th>파일 수</th><th>비율</th><th>막대</th></tr>
  {summary_rows}
</table>

<h2>분류 방법 분포</h2>
<table>
  <tr><th>메서드</th><th>파일 수</th></tr>
  {method_rows}
</table>

<h2>경로 분류 검증 결과</h2>
{verification_section}

<h2>Confidence 분포</h2>
<table>
  <tr><th>Confidence</th><th>파일 수</th></tr>
  {confidence_rows}
</table>

<h2>파일 목록 ({total_files}개)</h2>
<table>
  <tr><th>경로</th><th>카테고리</th><th>Confidence</th><th>방법</th><th>사유</th><th>태그</th></tr>
  {file_rows}
</table>

</body>
</html>
"""


def _build_html(data: dict) -> str:
    total = data["total_files"]

    # 요약 행
    summary_rows: list[str] = []
    max_count = max((v["count"] for v in data["summary"].values()), default=0) or 1
    for cat_name, info in data["summary"].items():
        count = info["count"]
        pct = info["percentage"]
        bar_width = 0 if max_count == 0 else int(count / max_count * 200)
        summary_rows.append(
            f"<tr><td>{html.escape(cat_name)}</td>"
            f"<td>{count}</td><td>{pct:.1f}%</td>"
            f"<td><span class='bar' style='width:{bar_width}px'></span></td></tr>"
        )

    method_rows: list[str] = []
    for method, count in data["classification_methods"].items():
        method_rows.append(
            f"<tr><td>{html.escape(method)}</td><td>{count}</td></tr>"
        )

    confidence_rows: list[str] = []
    for conf, count in data["confidence_distribution"].items():
        confidence_rows.append(
            f"<tr><td class='conf-{html.escape(conf)}'>"
            f"{html.escape(conf)}</td><td>{count}</td></tr>"
        )

    # 파일 목록 (제한: 5000줄)
    file_rows: list[str] = []
    for f in data["files"][:5000]:
        tags_html = " ".join(
            f"<span class='tag{' tag-review' if t == 'needs-review' else ''}'>"
            f"{html.escape(t)}</span>" for t in f["tags"]
        )
        file_rows.append(
            f"<tr>"
            f"<td><code>{html.escape(f['path'])}</code></td>"
            f"<td>{html.escape(f['category'])}</td>"
            f"<td class='conf-{html.escape(f['confidence'])}'>"
            f"{html.escape(f['confidence'])}</td>"
            f"<td>{html.escape(f['method'])}</td>"
            f"<td>{html.escape(f['reason'])}</td>"
            f"<td>{tags_html}</td>"
            f"</tr>"
        )
    if len(data["files"]) > 5000:
        file_rows.append(
            f"<tr><td colspan='6'>... ({len(data['files']) - 5000}개 생략)</td></tr>"
        )

    # 검증 섹션
    vs = data.get("verification_stats")
    if vs:
        verification_section = (
            f"<p>경로 기반 medium 분류 <strong>{vs['total']}</strong>개 중, "
            f"<strong>{vs['confirmed']}</strong>개 LLM 확인됨, "
            f"<strong>{vs['reclassified']}</strong>개 재분류됨.</p>"
        )
    else:
        verification_section = "<p class='meta'>(LLM 검증 단계 건너뜀)</p>"

    return _HTML_TEMPLATE.format(
        generated_at=html.escape(data["generated_at"]),
        project_root=html.escape(data["project_root"]),
        config_file=html.escape(data["config_file"]),
        provider=html.escape(data["llm_provider"]["provider"]),
        model=html.escape(data["llm_provider"]["model"]),
        total_files=total,
        summary_rows="\n  ".join(summary_rows),
        method_rows="\n  ".join(method_rows),
        verification_section=verification_section,
        confidence_rows="\n  ".join(confidence_rows),
        file_rows="\n  ".join(file_rows),
    )
