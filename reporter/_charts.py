"""SVG 차트 헬퍼 — 외부 의존성 없이 순수 SVG로 도넛/막대 차트를 생성한다."""

from __future__ import annotations

import html
import math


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
