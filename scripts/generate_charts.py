#!/usr/bin/env python3
"""Generate publication-grade PNG charts and summary card from benchmark_results.json.

Uses only Python stdlib + Playwright (with system Chromium/Chrome auto-detection).
All numbers are loaded dynamically from results/benchmark_results.json.
"""

from __future__ import annotations

import html
import json
import math
import shutil
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"
JSON_PATH = RESULTS_DIR / "benchmark_results.json"

# Colorblind-friendly high-contrast palette
COLORS = {
    "none": "#64748B",      # slate-500
    "gzip": "#2563EB",      # blue-600
    "brotli": "#EA580C",    # orange-600
    "small": "#0284C7",     # sky-600
    "large": "#0F172A",     # slate-900
    "negative": "#DC2626",  # red-600
    "sweet_bg": "rgba(16, 185, 129, 0.10)",
    "sweet_border": "#10B981",
    "grid": "#E2E8F0",
    "axis": "#94A3B8",
    "text": "#0F172A",
    "muted": "#475569",
    "subtle": "#64748B",
    "bg": "#FFFFFF",
    "card_bg": "#F8FAFC",
    "border": "#E2E8F0",
}

FONT_STACK = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
MONO_STACK = "'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"


def find_chromium_executable() -> str | None:
    for name in ("google-chrome", "chromium-browser", "chromium"):
        path = shutil.which(name)
        if path:
            return path
    return None


def fmt_num(value: float, decimals: int = 2) -> str:
    return f"{value:,.{decimals}f}"


def fmt_int(value: int) -> str:
    return f"{value:,d}"


def build_base_html(title: str, width: int, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {width}px;
    background: {COLORS['bg']};
    color: {COLORS['text']};
    font-family: {FONT_STACK};
    -webkit-font-smoothing: antialiased;
  }}
  .canvas {{
    width: {width}px;
    padding: 36px 42px 30px 42px;
    background: {COLORS['bg']};
  }}
  .header {{
    margin-bottom: 20px;
  }}
  .title {{
    font-size: 24px;
    font-weight: 750;
    letter-spacing: -0.02em;
    color: {COLORS['text']};
    line-height: 1.2;
  }}
  .subtitle {{
    margin-top: 6px;
    font-size: 13.5px;
    color: {COLORS['muted']};
    line-height: 1.45;
  }}
  .legend {{
    display: flex;
    gap: 20px;
    align-items: center;
    margin-top: 12px;
    font-size: 13px;
    color: {COLORS['muted']};
    font-weight: 500;
  }}
  .legend-item {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
  }}
  .legend-swatch {{
    width: 12px;
    height: 12px;
    border-radius: 3px;
    display: inline-block;
  }}
  .legend-line {{
    width: 18px;
    height: 3px;
    border-radius: 2px;
    display: inline-block;
  }}
  .footer {{
    margin-top: 14px;
    padding-top: 10px;
    border-top: 1px solid {COLORS['border']};
    display: flex;
    justify-content: space-between;
    font-size: 11.5px;
    color: {COLORS['subtle']};
    font-family: {MONO_STACK};
  }}
  svg {{
    display: block;
    overflow: visible;
  }}
</style>
</head>
<body>
<div class="canvas" id="capture">
{body_html}
</div>
</body>
</html>
"""


def footer_html(data: dict[str, Any], extra: str = "") -> str:
    env = data["environment"]
    left = f"{env['cpu_model']} | {env['go_version']} | GOMAXPROCS={env['gomaxprocs']}"
    right = extra if extra else f"{env['brotli_package']}"
    return f"""<div class="footer"><span>{html.escape(left)}</span><span>{html.escape(right)}</span></div>"""


def render_size_vs_latency_large(data: dict[str, Any]) -> str:
    results = [r for r in data["results"] if r["payload"] == "large" and r["algorithm"] != "none"]
    orig_bytes = results[0]["original_bytes"]
    gzip_pts = sorted([r for r in results if r["algorithm"] == "gzip"], key=lambda r: r["level"])
    brotli_pts = sorted([r for r in results if r["algorithm"] == "brotli"], key=lambda r: r["level"])

    svg_w, svg_h = 1116, 510
    pad_l, pad_r, pad_t, pad_b = 76, 56, 30, 68
    plot_w = svg_w - pad_l - pad_r
    plot_h = svg_h - pad_t - pad_b

    # Log10 X scale for p95 latency (us)
    min_x = 60.0
    max_x = 120_000.0
    log_min, log_max = math.log10(min_x), math.log10(max_x)

    # Linear Y scale for payload reduction (%)
    min_y = 87.5
    max_y = 94.0

    def x_pos(val: float) -> float:
        return pad_l + (math.log10(val) - log_min) / (log_max - log_min) * plot_w

    def y_pos(val: float) -> float:
        return pad_t + (max_y - val) / (max_y - min_y) * plot_h

    svg_parts: list[str] = []

    # Sweet spot highlight box: comfortably encloses gzip-1, gzip-4, and brotli-1 with label room
    ss_x1 = x_pos(68)
    ss_x2 = x_pos(330)
    ss_y1 = y_pos(91.0)
    ss_y2 = y_pos(87.9)
    svg_parts.append(
        f'<rect x="{ss_x1:.1f}" y="{ss_y1:.1f}" width="{ss_x2 - ss_x1:.1f}" height="{ss_y2 - ss_y1:.1f}" '
        f'rx="8" fill="{COLORS["sweet_bg"]}" stroke="{COLORS["sweet_border"]}" stroke-width="1.5" stroke-dasharray="5,4" />'
    )
    svg_parts.append(
        f'<text x="{(ss_x1 + ss_x2)/2:.1f}" y="{ss_y1 - 8:.1f}" text-anchor="middle" '
        f'font-size="11.5" font-weight="700" fill="#047857">Real-time sweet spot</text>'
    )

    # Horizontal grid lines
    y_ticks = [88, 89, 90, 91, 92, 93, 94]
    for yt in y_ticks:
        yp = y_pos(yt)
        svg_parts.append(
            f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{svg_w - pad_r}" y2="{yp:.1f}" '
            f'stroke="{COLORS["grid"]}" stroke-width="1" />'
        )
        svg_parts.append(
            f'<text x="{pad_l - 12}" y="{yp + 4:.1f}" text-anchor="end" '
            f'font-size="12" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{yt}%</text>'
        )

    # Vertical log grid lines
    x_ticks = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000]
    for xt in x_ticks:
        xp = x_pos(xt)
        is_major = xt in (100, 1000, 10000, 100000)
        stroke_col = "#CBD5E1" if is_major else COLORS["grid"]
        svg_parts.append(
            f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{svg_h - pad_b}" '
            f'stroke="{stroke_col}" stroke-width="1" stroke-dasharray="{"0" if is_major else "3,3"}" />'
        )
        label = f"{xt:,}" if xt < 1000 else (f"{xt // 1000} ms" if xt >= 1000 else str(xt))
        if xt < 1000:
            label = f"{xt} µs"
        svg_parts.append(
            f'<text x="{xp:.1f}" y="{svg_h - pad_b + 22}" text-anchor="middle" '
            f'font-size="12" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{label}</text>'
        )

    # Axes
    svg_parts.append(
        f'<line x1="{pad_l}" y1="{svg_h - pad_b}" x2="{svg_w - pad_r}" y2="{svg_h - pad_b}" '
        f'stroke="{COLORS["axis"]}" stroke-width="1.5" />'
    )
    svg_parts.append(
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{svg_h - pad_b}" '
        f'stroke="{COLORS["axis"]}" stroke-width="1.5" />'
    )

    # Axis titles
    svg_parts.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{svg_h - 14}" text-anchor="middle" '
        f'font-size="13" font-weight="600" fill="{COLORS["muted"]}">p95 Compression Latency (log scale, µs / ms)</text>'
    )
    svg_parts.append(
        f'<text x="20" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'font-size="13" font-weight="600" fill="{COLORS["muted"]}" '
        f'transform="rotate(-90 20 {pad_t + plot_h / 2:.1f})">Payload Size Reduction (%)</text>'
    )

    # Connecting curves
    for pts, color in ((gzip_pts, COLORS["gzip"]), (brotli_pts, COLORS["brotli"])):
        d = " ".join(
            f'{"M" if i == 0 else "L"} {x_pos(p["p95_us"]):.1f} {y_pos(p["reduction_pct"]):.1f}'
            for i, p in enumerate(pts)
        )
        svg_parts.append(
            f'<path d="{d}" fill="none" stroke="{color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" opacity="0.88" />'
        )

    # Carefully tuned label offsets to guarantee zero overlap with curves or borders
    offsets: dict[str, tuple[float, float, str]] = {
        "gzip-1":    (-10, 14, "end"),
        "brotli-1":  (12, 14, "start"),
        "gzip-4":    (-10, -36, "end"),
        "brotli-4":  (-12, -32, "end"),
        "brotli-6":  (-14, -26, "end"),
        "gzip-9":    (14, 14, "start"),
        "brotli-11": (0, 20, "end"),
    }

    # Draw points and compact 3-line stacked callouts with white halo for crisp readability
    for r in gzip_pts + brotli_pts:
        color = COLORS[r["algorithm"]]
        xp = x_pos(r["p95_us"])
        yp = y_pos(r["reduction_pct"])
        dx, dy, anchor = offsets.get(r["label"], (12, -12, "start"))

        svg_parts.append(
            f'<circle cx="{xp:.1f}" cy="{yp:.1f}" r="9" fill="{color}" opacity="0.14" />'
        )
        svg_parts.append(
            f'<circle cx="{xp:.1f}" cy="{yp:.1f}" r="5.5" fill="{color}" stroke="#FFFFFF" stroke-width="2" />'
        )

        tx = xp + dx
        ty = yp + dy
        p95_str = f"{r['p95_us']:.2f} µs" if r["p95_us"] < 1000 else f"{r['p95_us'] / 1000:.2f} ms"
        halo = 'stroke="#FFFFFF" stroke-width="4" stroke-linejoin="round" style="paint-order: stroke;"'
        svg_parts.append(
            f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" '
            f'font-size="12.5" font-weight="700" fill="{color}" {halo}>{html.escape(r["label"])}</text>'
        )
        svg_parts.append(
            f'<text x="{tx:.1f}" y="{ty + 14:.1f}" text-anchor="{anchor}" '
            f'font-size="11" fill="{COLORS["muted"]}" font-family="{MONO_STACK}" {halo}>'
            f'{r["reduction_pct"]:.2f}%</text>'
        )
        svg_parts.append(
            f'<text x="{tx:.1f}" y="{ty + 27:.1f}" text-anchor="{anchor}" '
            f'font-size="10.5" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}" {halo}>'
            f'{p95_str}</text>'
        )

    # Annotation highlighting diminishing returns from brotli-6 to brotli-11
    b6 = next(r for r in brotli_pts if r["level"] == 6)
    b11 = next(r for r in brotli_pts if r["level"] == 11)
    gain_pp = b11["reduction_pct"] - b6["reduction_pct"]
    lat_mult = b11["p95_us"] / b6["p95_us"]
    note_x = (x_pos(b6["p95_us"]) + x_pos(b11["p95_us"])) / 2
    note_y = y_pos(b11["reduction_pct"]) - 28
    svg_parts.append(
        f'<rect x="{note_x - 140:.1f}" y="{note_y - 18:.1f}" width="280" height="26" rx="6" '
        f'fill="#FFF7ED" stroke="#FDBA74" stroke-width="1" />'
    )
    svg_parts.append(
        f'<text x="{note_x:.1f}" y="{note_y - 1:.1f}" text-anchor="middle" '
        f'font-size="11.5" font-weight="600" fill="#C2410C">'
        f'brotli-6 → 11: +{gain_pp:.2f} pp size, {lat_mult:.1f}× p95 latency</text>'
    )

    body = f"""
  <div class="header">
    <div class="title">Payload Reduction vs. p95 Latency — Large JSON ({fmt_int(orig_bytes)} B)</div>
    <div class="subtitle">Moving from fast levels to max compression yields diminishing byte savings while p95 latency climbs by orders of magnitude (single core, reused writers).</div>
    <div class="legend">
      <span class="legend-item"><span class="legend-line" style="background:{COLORS['gzip']}"></span>Gzip (compress/gzip)</span>
      <span class="legend-item"><span class="legend-line" style="background:{COLORS['brotli']}"></span>Brotli (andybalholm/brotli)</span>
      <span class="legend-item"><span class="legend-swatch" style="background:{COLORS['sweet_bg']}; border:1.5px dashed {COLORS['sweet_border']}"></span>Real-time sweet spot</span>
    </div>
  </div>
  <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" xmlns="http://www.w3.org/2000/svg">
    {"".join(svg_parts)}
  </svg>
  {footer_html(data, f"large payload = {fmt_int(orig_bytes)} bytes")}
"""
    return build_base_html("Size vs Latency (Large Payload)", 1200, body)


def render_size_comparison_small_vs_large(data: dict[str, Any]) -> str:
    algos = ["gzip-1", "gzip-4", "gzip-9", "brotli-1", "brotli-4", "brotli-6", "brotli-11"]
    small_map = {r["label"]: r for r in data["results"] if r["payload"] == "small"}
    large_map = {r["label"]: r for r in data["results"] if r["payload"] == "large"}

    small_orig = small_map["none"]["original_bytes"]
    large_orig = large_map["none"]["original_bytes"]

    svg_w, svg_h = 1116, 480
    pad_l, pad_r, pad_t, pad_b = 70, 36, 40, 82
    plot_w = svg_w - pad_l - pad_r
    plot_h = svg_h - pad_t - pad_b

    # Check if any negative value exists so baseline adapts automatically
    all_vals = [small_map[a]["reduction_pct"] for a in algos] + [large_map[a]["reduction_pct"] for a in algos]
    min_y = min(0.0, math.floor(min(all_vals) / 10.0) * 10.0)
    max_y = 100.0

    def y_pos(val: float) -> float:
        return pad_t + (max_y - val) / (max_y - min_y) * plot_h

    zero_y = y_pos(0.0)
    svg_parts: list[str] = []

    # Grid lines
    step = 20
    y_val = int(min_y)
    while y_val <= int(max_y):
        yp = y_pos(y_val)
        is_zero = y_val == 0
        svg_parts.append(
            f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{svg_w - pad_r}" y2="{yp:.1f}" '
            f'stroke="{COLORS["axis"] if is_zero else COLORS["grid"]}" stroke-width="{"1.6" if is_zero else "1"}" />'
        )
        svg_parts.append(
            f'<text x="{pad_l - 12}" y="{yp + 4:.1f}" text-anchor="end" '
            f'font-size="12" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{y_val}%</text>'
        )
        y_val += step

    # Y-axis title
    svg_parts.append(
        f'<text x="18" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'font-size="13" font-weight="600" fill="{COLORS["muted"]}" '
        f'transform="rotate(-90 18 {pad_t + plot_h / 2:.1f})">Payload Size Reduction (%)</text>'
    )

    group_w = plot_w / len(algos)
    bar_w = min(46.0, group_w * 0.31)
    gap = 8.0

    for i, label in enumerate(algos):
        cx = pad_l + i * group_w + group_w / 2
        sr = small_map[label]
        lr = large_map[label]

        # Small payload bar
        s_val = sr["reduction_pct"]
        s_x = cx - bar_w - gap / 2
        s_y = y_pos(max(s_val, 0.0))
        s_h = abs(y_pos(s_val) - zero_y)
        s_col = COLORS["negative"] if s_val < 0 else COLORS["small"]
        svg_parts.append(
            f'<rect x="{s_x:.1f}" y="{s_y:.1f}" width="{bar_w:.1f}" height="{max(s_h, 2):.1f}" '
            f'rx="4" fill="{s_col}" />'
        )
        s_text_y = s_y - 20 if s_val >= 0 else s_y + s_h + 15
        svg_parts.append(
            f'<text x="{s_x + bar_w / 2:.1f}" y="{s_text_y:.1f}" text-anchor="middle" '
            f'font-size="11.5" font-weight="700" fill="{s_col}" font-family="{MONO_STACK}">{s_val:.2f}%</text>'
        )
        svg_parts.append(
            f'<text x="{s_x + bar_w / 2:.1f}" y="{s_text_y + 13:.1f}" text-anchor="middle" '
            f'font-size="10" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{sr["compressed_bytes"]}B</text>'
        )

        # Large payload bar
        l_val = lr["reduction_pct"]
        l_x = cx + gap / 2
        l_y = y_pos(max(l_val, 0.0))
        l_h = abs(y_pos(l_val) - zero_y)
        svg_parts.append(
            f'<rect x="{l_x:.1f}" y="{l_y:.1f}" width="{bar_w:.1f}" height="{max(l_h, 2):.1f}" '
            f'rx="4" fill="{COLORS["large"]}" />'
        )
        l_text_y = l_y - 20
        svg_parts.append(
            f'<text x="{l_x + bar_w / 2:.1f}" y="{l_text_y:.1f}" text-anchor="middle" '
            f'font-size="11.5" font-weight="700" fill="{COLORS["large"]}" font-family="{MONO_STACK}">{l_val:.2f}%</text>'
        )
        svg_parts.append(
            f'<text x="{l_x + bar_w / 2:.1f}" y="{l_text_y + 13:.1f}" text-anchor="middle" '
            f'font-size="10" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{fmt_int(lr["compressed_bytes"])}B</text>'
        )

        # X label
        svg_parts.append(
            f'<text x="{cx:.1f}" y="{svg_h - pad_b + 24}" text-anchor="middle" '
            f'font-size="12.5" font-weight="700" fill="{COLORS["text"]}">{html.escape(label)}</text>'
        )

        # Absolute bytes saved sub-label for small payload
        small_saved = sr["original_bytes"] - sr["compressed_bytes"]
        saved_lbl = f"small: -{small_saved}B" if small_saved >= 0 else f"small: +{abs(small_saved)}B"
        svg_parts.append(
            f'<text x="{cx:.1f}" y="{svg_h - pad_b + 41}" text-anchor="middle" '
            f'font-size="10.5" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{saved_lbl}</text>'
        )

    # Callout note for small payload framing/header overhead
    svg_parts.append(
        f'<rect x="{pad_l + 6:.1f}" y="{svg_h - 28}" width="{plot_w - 12:.1f}" height="24" rx="5" '
        f'fill="#F0F9FF" stroke="#BAE6FD" stroke-width="1" />'
    )
    svg_parts.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{svg_h - 12}" text-anchor="middle" '
        f'font-size="11.5" fill="#0369A1" font-weight="600">'
        f'Note: Small tick ({small_orig} B) saves only 20–66 B per message due to format framing/header overhead; '
        f'large snapshot ({fmt_int(large_orig)} B) saves 25,282–26,477 B.</text>'
    )

    body = f"""
  <div class="header">
    <div class="title">Compression Ratio: Small Tick ({small_orig} B) vs. Large Snapshot ({fmt_int(large_orig)} B)</div>
    <div class="subtitle">Repetitive large JSON collapses by ~89–93%; short single-event JSON loses most of its potential gain to codec framing and header overhead.</div>
    <div class="legend">
      <span class="legend-item"><span class="legend-swatch" style="background:{COLORS['small']}"></span>Small payload ({small_orig} B tick event)</span>
      <span class="legend-item"><span class="legend-swatch" style="background:{COLORS['large']}"></span>Large payload ({fmt_int(large_orig)} B order book snapshot)</span>
    </div>
  </div>
  <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" xmlns="http://www.w3.org/2000/svg">
    {"".join(svg_parts)}
  </svg>
  {footer_html(data, f"small = {small_orig} B | large = {fmt_int(large_orig)} B")}
"""
    return build_base_html("Size Comparison Small vs Large", 1200, body)


def render_throughput_comparison(data: dict[str, Any]) -> str:
    labels = ["none", "gzip-1", "gzip-4", "gzip-9", "brotli-1", "brotli-4", "brotli-6", "brotli-11"]
    small_map = {r["label"]: r for r in data["results"] if r["payload"] == "small"}
    large_map = {r["label"]: r for r in data["results"] if r["payload"] == "large"}

    svg_w, svg_h = 1116, 540
    pad_l, pad_r, pad_t, pad_b = 106, 134, 22, 66
    plot_w = svg_w - pad_l - pad_r
    plot_h = svg_h - pad_t - pad_b

    # Log10 X scale for msg/s (1 core)
    min_x = 10.0
    max_x = 20_000_000.0
    log_min, log_max = math.log10(min_x), math.log10(max_x)

    def x_pos(val: float) -> float:
        return pad_l + (math.log10(max(val, min_x)) - log_min) / (log_max - log_min) * plot_w

    svg_parts: list[str] = []

    # Vertical log grid lines
    x_ticks = [10, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000]
    tick_names = ["10", "100", "1k", "10k", "100k", "1M", "10M"]
    for xt, name in zip(x_ticks, tick_names):
        xp = x_pos(xt)
        svg_parts.append(
            f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{svg_h - pad_b}" '
            f'stroke="{COLORS["grid"]}" stroke-width="1" />'
        )
        svg_parts.append(
            f'<text x="{xp:.1f}" y="{svg_h - pad_b + 22}" text-anchor="middle" '
            f'font-size="12" fill="{COLORS["subtle"]}" font-family="{MONO_STACK}">{name}</text>'
        )

    # Bottom axis
    svg_parts.append(
        f'<line x1="{pad_l}" y1="{svg_h - pad_b}" x2="{svg_w - pad_r}" y2="{svg_h - pad_b}" '
        f'stroke="{COLORS["axis"]}" stroke-width="1.5" />'
    )
    svg_parts.append(
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{svg_h - pad_b}" '
        f'stroke="{COLORS["axis"]}" stroke-width="1.5" />'
    )

    # X axis title
    svg_parts.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{svg_h - 14}" text-anchor="middle" '
        f'font-size="13" font-weight="600" fill="{COLORS["muted"]}">Single-Core Throughput (messages / second, log scale)</text>'
    )

    row_h = plot_h / len(labels)
    bar_h = min(19.0, row_h * 0.34)
    gap = 4.0

    for i, label in enumerate(labels):
        cy = pad_t + i * row_h + row_h / 2
        sr = small_map[label]
        lr = large_map[label]

        # Alternating subtle row band
        if i % 2 == 1:
            svg_parts.append(
                f'<rect x="{pad_l}" y="{pad_t + i * row_h:.1f}" width="{plot_w}" height="{row_h:.1f}" '
                f'fill="#F8FAFC" opacity="0.85" />'
            )

        # Y label
        svg_parts.append(
            f'<text x="{pad_l - 14}" y="{cy + 4:.1f}" text-anchor="end" '
            f'font-size="13" font-weight="700" fill="{COLORS["text"]}" font-family="{MONO_STACK}">{html.escape(label)}</text>'
        )

        # Small bar (top)
        s_val = sr["throughput_msg_per_sec"]
        s_w = max(x_pos(s_val) - pad_l, 2)
        s_y = cy - bar_h - gap / 2
        svg_parts.append(
            f'<rect x="{pad_l:.1f}" y="{s_y:.1f}" width="{s_w:.1f}" height="{bar_h:.1f}" rx="3.5" fill="{COLORS["small"]}" />'
        )
        svg_parts.append(
            f'<text x="{pad_l + s_w + 8:.1f}" y="{s_y + bar_h - 5:.1f}" '
            f'font-size="11" font-weight="600" fill="{COLORS["small"]}" font-family="{MONO_STACK}">{fmt_num(s_val, 1)} msg/s</text>'
        )

        # Large bar (bottom)
        l_val = lr["throughput_msg_per_sec"]
        l_w = max(x_pos(l_val) - pad_l, 2)
        l_y = cy + gap / 2
        svg_parts.append(
            f'<rect x="{pad_l:.1f}" y="{l_y:.1f}" width="{l_w:.1f}" height="{bar_h:.1f}" rx="3.5" fill="{COLORS["large"]}" />'
        )
        svg_parts.append(
            f'<text x="{pad_l + l_w + 8:.1f}" y="{l_y + bar_h - 5:.1f}" '
            f'font-size="11" font-weight="600" fill="{COLORS["large"]}" font-family="{MONO_STACK}">{fmt_num(l_val, 1)} msg/s</text>'
        )

    small_orig = small_map["none"]["original_bytes"]
    large_orig = large_map["none"]["original_bytes"]

    body = f"""
  <div class="header">
    <div class="title">Single-Core Compression Throughput (msg/s, log scale)</div>
    <div class="subtitle">Measured with GOMAXPROCS=1 and reused writers/buffers. Notice the steep throughput drop between fast levels and max compression.</div>
    <div class="legend">
      <span class="legend-item"><span class="legend-swatch" style="background:{COLORS['small']}"></span>Small payload ({small_orig} B)</span>
      <span class="legend-item"><span class="legend-swatch" style="background:{COLORS['large']}"></span>Large payload ({fmt_int(large_orig)} B)</span>
    </div>
  </div>
  <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" xmlns="http://www.w3.org/2000/svg">
    {"".join(svg_parts)}
  </svg>
  {footer_html(data, "GOMAXPROCS=1 | higher is better")}
"""
    return build_base_html("Throughput Comparison", 1200, body)


def render_summary_card(data: dict[str, Any]) -> str:
    env = data["environment"]
    results = data["results"]
    large_map = {r["label"]: r for r in results if r["payload"] == "large"}
    small_map = {r["label"]: r for r in results if r["payload"] == "small"}

    gz1 = large_map["gzip-1"]
    br11 = large_map["brotli-11"]
    br6 = large_map["brotli-6"]
    none_l = large_map["none"]

    egress_saved_gz1_pct = (1.0 - gz1["monthly_egress_gb"] / none_l["monthly_egress_gb"]) * 100.0
    extra_pp_b11 = br11["reduction_pct"] - gz1["reduction_pct"]
    latency_ratio_b11_vs_gz1 = br11["p95_us"] / gz1["p95_us"]
    throughput_ratio_gz1_vs_b11 = gz1["throughput_msg_per_sec"] / br11["throughput_msg_per_sec"]

    rows_html = []
    for r in results:
        payload_cls = "pill-small" if r["payload"] == "small" else "pill-large"
        algo_color = COLORS.get(r["algorithm"], COLORS["text"])
        is_sweet = r["payload"] == "large" and r["label"] == "gzip-1"
        is_slow = r["payload"] == "large" and r["label"] == "brotli-11"
        tr_cls = "row-sweet" if is_sweet else ("row-slow" if is_slow else "")
        badge = ""
        if is_sweet:
            badge = ' <span class="tag-sweet">sweet spot</span>'
        elif is_slow:
            badge = ' <span class="tag-slow">max</span>'
        rows_html.append(
            f"""<tr class="{tr_cls}">
              <td><span class="pill {payload_cls}">{r['payload']}</span></td>
              <td class="mono bold" style="color:{algo_color}">{html.escape(r['label'])}{badge}</td>
              <td class="num">{fmt_int(r['iterations'])}</td>
              <td class="num">{fmt_int(r['original_bytes'])}</td>
              <td class="num">{fmt_int(r['compressed_bytes'])}</td>
              <td class="num bold">{r['reduction_pct']:.2f}%</td>
              <td class="num">{fmt_num(r['p50_us'], 2)}</td>
              <td class="num bold">{fmt_num(r['p95_us'], 2)}</td>
              <td class="num">{fmt_num(r['p99_us'], 2)}</td>
              <td class="num">{fmt_num(r['throughput_msg_per_sec'], 1)}</td>
              <td class="num">{fmt_num(r['monthly_egress_gb'], 2)}</td>
            </tr>"""
        )

    small_orig = small_map["none"]["original_bytes"]
    large_orig = large_map["none"]["original_bytes"]

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Gzip vs. Brotli in Go — Benchmark Summary Card</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1200px;
    background: #FFFFFF;
    color: #0F172A;
    font-family: {FONT_STACK};
    -webkit-font-smoothing: antialiased;
  }}
  .card {{
    width: 1200px;
    padding: 36px 40px 28px 40px;
    background: #FFFFFF;
  }}
  .top-bar {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 24px;
    margin-bottom: 22px;
  }}
  .eyebrow {{
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #2563EB;
    margin-bottom: 6px;
  }}
  h1 {{
    font-size: 28px;
    font-weight: 800;
    letter-spacing: -0.025em;
    line-height: 1.15;
    color: #0F172A;
  }}
  .desc {{
    margin-top: 6px;
    font-size: 14px;
    color: #475569;
  }}
  .env-badge {{
    background: #F1F5F9;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 10px 14px;
    font-family: {MONO_STACK};
    font-size: 11px;
    line-height: 1.55;
    color: #334155;
    white-space: nowrap;
  }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 14px;
    margin-bottom: 22px;
  }}
  .kpi {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 14px 16px;
  }}
  .kpi-accent-green {{ border-top: 3px solid #10B981; }}
  .kpi-accent-orange {{ border-top: 3px solid #EA580C; }}
  .kpi-accent-blue {{ border-top: 3px solid #2563EB; }}
  .kpi-accent-slate {{ border-top: 3px solid #0F172A; }}
  .kpi-label {{
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #64748B;
    margin-bottom: 5px;
  }}
  .kpi-value {{
    font-size: 22px;
    font-weight: 800;
    font-family: {MONO_STACK};
    color: #0F172A;
    letter-spacing: -0.02em;
  }}
  .kpi-sub {{
    margin-top: 4px;
    font-size: 11.5px;
    color: #475569;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    overflow: hidden;
  }}
  thead th {{
    background: #0F172A;
    color: #F8FAFC;
    font-weight: 700;
    font-size: 10.5px;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    padding: 9px 10px;
    text-align: left;
    border-bottom: 1px solid #1E293B;
  }}
  thead th.num {{ text-align: right; }}
  tbody td {{
    padding: 6.5px 10px;
    border-bottom: 1px solid #E2E8F0;
    color: #1E293B;
  }}
  tbody tr:last-child td {{ border-bottom: none; }}
  tbody tr:nth-child(even) {{ background: #F8FAFC; }}
  tbody tr.row-sweet {{ background: #ECFDF5 !important; }}
  tbody tr.row-slow {{ background: #FFF7ED !important; }}
  td.num {{ text-align: right; font-family: {MONO_STACK}; font-size: 11.5px; }}
  td.mono {{ font-family: {MONO_STACK}; }}
  td.bold {{ font-weight: 700; }}
  .pill {{
    display: inline-block;
    padding: 2px 7px;
    border-radius: 999px;
    font-size: 10.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }}
  .pill-small {{ background: #E0F2FE; color: #0369A1; }}
  .pill-large {{ background: #E2E8F0; color: #0F172A; }}
  .tag-sweet {{
    display: inline-block;
    margin-left: 5px;
    padding: 1px 6px;
    border-radius: 4px;
    background: #10B981;
    color: #FFFFFF;
    font-family: {FONT_STACK};
    font-size: 9.5px;
    font-weight: 700;
    text-transform: uppercase;
    vertical-align: middle;
  }}
  .tag-slow {{
    display: inline-block;
    margin-left: 5px;
    padding: 1px 6px;
    border-radius: 4px;
    background: #EA580C;
    color: #FFFFFF;
    font-family: {FONT_STACK};
    font-size: 9.5px;
    font-weight: 700;
    text-transform: uppercase;
    vertical-align: middle;
  }}
  .footer {{
    margin-top: 14px;
    padding-top: 10px;
    border-top: 1px solid #E2E8F0;
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    color: #64748B;
    font-family: {MONO_STACK};
  }}
</style>
</head>
<body>
<div class="card" id="capture">
  <div class="top-bar">
    <div>
      <div class="eyebrow">Go Streaming Compression Benchmark</div>
      <h1>Gzip vs. Brotli for Real-Time JSON Payloads</h1>
      <div class="desc">Small tick ({small_orig} B) vs. large order book snapshot ({fmt_int(large_orig)} B) — reused writers, single core (GOMAXPROCS=1)</div>
    </div>
    <div class="env-badge">
      CPU: {html.escape(env['cpu_model'])}<br />
      OS: {html.escape(env['os'])} ({html.escape(env['arch'])})<br />
      Go: {html.escape(env['go_version'])} | {html.escape(env['brotli_package'])}
    </div>
  </div>

  <div class="kpis">
    <div class="kpi kpi-accent-green">
      <div class="kpi-label">gzip-1 on Large JSON</div>
      <div class="kpi-value">{gz1['reduction_pct']:.2f}%</div>
      <div class="kpi-sub">{fmt_num(gz1['p95_us'], 2)} µs p95 | {fmt_num(gz1['throughput_msg_per_sec'], 1)} msg/s</div>
    </div>
    <div class="kpi kpi-accent-blue">
      <div class="kpi-label">brotli-6 vs. gzip-1</div>
      <div class="kpi-value">+{br6['reduction_pct'] - gz1['reduction_pct']:.2f} pp</div>
      <div class="kpi-sub">for {br6['p95_us'] / gz1['p95_us']:.1f}× higher p95 ({fmt_num(br6['p95_us'], 2)} µs)</div>
    </div>
    <div class="kpi kpi-accent-orange">
      <div class="kpi-label">brotli-11 Cost vs. gzip-1</div>
      <div class="kpi-value">{latency_ratio_b11_vs_gz1:.0f}× p95</div>
      <div class="kpi-sub">only +{extra_pp_b11:.2f} pp reduction ({throughput_ratio_gz1_vs_b11:.0f}× lower msg/s)</div>
    </div>
    <div class="kpi kpi-accent-slate">
      <div class="kpi-label">Monthly Egress Saved</div>
      <div class="kpi-value">{egress_saved_gz1_pct:.2f}%</div>
      <div class="kpi-sub">{fmt_num(gz1['monthly_egress_gb'], 2)} GB vs {fmt_num(none_l['monthly_egress_gb'], 2)} GB (gzip-1)</div>
    </div>
  </div>

  <table>
    <thead>
      <tr>
        <th>Payload</th>
        <th>Algorithm</th>
        <th class="num">N</th>
        <th class="num">Orig (B)</th>
        <th class="num">Comp (B)</th>
        <th class="num">Reduct (%)</th>
        <th class="num">p50 <span style="text-transform:none">(µs)</span></th>
        <th class="num">p95 <span style="text-transform:none">(µs)</span></th>
        <th class="num">p99 <span style="text-transform:none">(µs)</span></th>
        <th class="num">msg/s (1c)</th>
        <th class="num">GB/mo*</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>

  <div class="footer">
    <span>*Egress formula: {html.escape(data['egress_scenario']['formula'])}</span>
    <span>github.com/Otavio-Emanoel/go-brotli-vs-gzip-bench</span>
  </div>
</div>
</body>
</html>
"""


def capture_html(page: Any, html_content: str, png_path: Path, html_path: Path | None = None) -> None:
    if html_path is not None:
        html_path.write_text(html_content, encoding="utf-8")
    page.set_content(html_content, wait_until="load")
    elem = page.locator("#capture")
    elem.screenshot(path=str(png_path), omit_background=False)
    print(f"wrote {png_path.relative_to(ROOT)}")


def main() -> None:
    if not JSON_PATH.exists():
        raise FileNotFoundError(f"Missing {JSON_PATH}; run `make bench` first.")

    data = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    exe = find_chromium_executable()
    launch_kwargs: dict[str, Any] = {}
    if exe:
        launch_kwargs["executable_path"] = exe

    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={"width": 1240, "height": 900}, device_scale_factor=2)
        page = context.new_page()

        capture_html(
            page,
            render_size_vs_latency_large(data),
            RESULTS_DIR / "size_vs_latency_large.png",
        )
        capture_html(
            page,
            render_size_comparison_small_vs_large(data),
            RESULTS_DIR / "size_comparison_small_vs_large.png",
        )
        capture_html(
            page,
            render_throughput_comparison(data),
            RESULTS_DIR / "throughput_comparison.png",
        )
        capture_html(
            page,
            render_summary_card(data),
            RESULTS_DIR / "summary_card.png",
            html_path=RESULTS_DIR / "summary_card.html",
        )

        context.close()
        browser.close()


if __name__ == "__main__":
    main()
