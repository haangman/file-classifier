"""레포트 생성기 (plan.md §11). JSON + 인터랙티브 HTML 출력.

이 패키지는 reporter.py 단일 파일을 모듈 단위로 분할한 결과이다:
- ``_template``: 거대한 CSS/JS/HTML 템플릿 문자열 상수
- ``_charts``: SVG 도넛/막대 차트 헬퍼
- ``_json_builder``: JSON 페이로드 빌더 (스키마 안정)
- ``_html_builder``: HTML 빌더 + ``_render_*`` 헬퍼

외부 인터페이스(``generate_report``)와 테스트가 의존하는 내부 심볼
(``_build_html``, ``_build_json`` 등)은 패키지 루트에서 그대로 노출한다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from config_loader import AppConfig
from models import ClassificationResult
from progress import ProgressDisplay

from reporter._html_builder import (  # noqa: F401 — 테스트가 import
    _build_html,
    _render_chips,
    _render_dashboard,
    _render_git_controls,
    _render_header,
    _render_verification,
    _safe_json_for_html,
)
from reporter._json_builder import (  # noqa: F401 — 테스트가 import
    _build_json,
    _serialize_git_for_file,
)
from reporter._charts import (  # noqa: F401 — 테스트/내부 사용
    _build_donut_svg,
    _build_method_chart_svg,
)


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


__all__ = [
    "generate_report",
    "_build_html",
    "_build_json",
]
