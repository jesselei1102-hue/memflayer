"""Daily tokens and runs as one self-contained HTML page (`./mem traces chart`).

Two panels on one date axis, never one chart with two y-scales: tokens per day as
columns above, runs per day as a line below. A day whose runs have no usage is drawn
as unknown, not as zero. Nothing is fetched: the SVG, styles and the hover script are
all in the page.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, tzinfo
from typing import Any

from traces.view import _local, _ok_usage, _short, _total, coverage_note

_WIDTH = 760
_LEFT = 56
_RIGHT = 16
_TOKENS_HEIGHT = 220
_RUNS_HEIGHT = 140
_TOP = 12
_BOTTOM = 28
_BAR_MAX = 24
_UNKNOWN_HEIGHT = 18


def chart_days(
    traces: Sequence[Mapping[str, Any]],
    *,
    days: int,
    now: datetime,
    tz: tzinfo | None = None,
) -> list[dict[str, Any]]:
    """One row per day of the window, oldest first; a day with no runs is a row of zeros."""
    today = now.astimezone(tz).date()
    start = today - timedelta(days=days - 1)
    rows: dict[str, dict[str, Any]] = {
        (start + timedelta(days=offset)).isoformat(): {
            "date": (start + timedelta(days=offset)).isoformat(),
            "runs": 0,
            "tokens": 0,
            "cached_tokens": 0,
            "runs_without_usage": 0,
        }
        for offset in range(days)
    }
    for trace in traces:
        when = _local(trace, tz)
        if when is None or not start <= when.date() <= today:
            continue
        row = rows[when.date().isoformat()]
        row["runs"] += 1
        usage = _ok_usage(trace)
        if usage:
            row["tokens"] += _total(usage)
            row["cached_tokens"] += int(usage.get("cached_input_tokens") or 0)
        else:
            row["runs_without_usage"] += 1
    return list(rows.values())


def render_chart_html(
    rows: Sequence[Mapping[str, Any]], *, title: str, not_counted: int = 0
) -> str:
    total_tokens = sum(int(row["tokens"]) for row in rows)
    total_runs = sum(int(row["runs"]) for row in rows)
    span = f"{rows[0]['date']} → {rows[-1]['date']}" if rows else ""
    subtitle = (
        f"{span} · {len(rows)} days · {_short(total_tokens)} tokens · {total_runs} runs"
    )
    data = json.dumps([dict(row) for row in rows]).replace("</", "<\\/")
    return _PAGE.format(
        title=html.escape(title),
        subtitle=html.escape(subtitle),
        coverage=html.escape(coverage_note(not_counted), quote=False),
        tokens_svg=_tokens_svg(rows),
        runs_svg=_runs_svg(rows),
        table=_table(rows),
        data=data,
    )


def _x(index: int, count: int) -> tuple[float, float]:
    """The centre of a day's band and the band's width."""
    band = (_WIDTH - _LEFT - _RIGHT) / max(count, 1)
    return _LEFT + band * (index + 0.5), band


def _ticks(peak: float, *, whole: bool) -> list[float]:
    """Four clean steps from zero to at least the peak."""
    if peak <= 0:
        return [0, 1] if whole else [0, 1000]
    raw = peak / 4
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    if whole:
        step = max(1, math.ceil(step))
    return [step * i for i in range(5)]


def _axis(ticks: Sequence[float], height: int, label: Any) -> list[str]:
    top = ticks[-1]
    plot = height - _TOP - _BOTTOM
    parts = []
    for tick in ticks:
        y = _TOP + plot - plot * tick / top
        css = "baseline" if tick == 0 else "grid"
        parts.append(
            f'<line class="{css}" x1="{_LEFT}" x2="{_WIDTH - _RIGHT}" y1="{y:.1f}" y2="{y:.1f}"/>'
        )
        parts.append(f'<text class="tick" x="{_LEFT - 8}" y="{y + 4:.1f}">{label(tick)}</text>')
    return parts


def _dates(rows: Sequence[Mapping[str, Any]], height: int) -> list[str]:
    every = max(1, math.ceil(len(rows) / 10))
    parts = []
    for index, row in enumerate(rows):
        if index % every and index != len(rows) - 1:
            continue
        x, _ = _x(index, len(rows))
        parts.append(f'<text class="date" x="{x:.1f}" y="{height - 8}">{row["date"][5:]}</text>')
    return parts


def _hits(rows: Sequence[Mapping[str, Any]], height: int, *, focusable: bool) -> list[str]:
    parts = []
    for index, row in enumerate(rows):
        x, band = _x(index, len(rows))
        focus = f' tabindex="0" aria-label="{row["date"]}"' if focusable else ""
        parts.append(
            f'<rect class="hit" data-i="{index}" x="{x - band / 2:.1f}" y="0"'
            f' width="{band:.1f}" height="{height}"{focus}/>'
        )
    return parts


def _tokens_svg(rows: Sequence[Mapping[str, Any]]) -> str:
    height = _TOKENS_HEIGHT
    ticks = _ticks(max((int(row["tokens"]) for row in rows), default=0), whole=False)
    plot = height - _TOP - _BOTTOM
    base = _TOP + plot
    parts = _axis(ticks, height, lambda tick: _short(int(tick)))
    for index, row in enumerate(rows):
        x, band = _x(index, len(rows))
        width = min(_BAR_MAX, band * 0.6)
        left = x - width / 2
        if row["tokens"]:
            tall = max(2.0, plot * int(row["tokens"]) / ticks[-1])
            radius = min(4.0, width / 2, tall)
            top = base - tall
            parts.append(
                f'<path class="bar" data-i="{index}" d="M{left:.1f},{base:.1f}'
                f" V{top + radius:.1f} Q{left:.1f},{top:.1f} {left + radius:.1f},{top:.1f}"
                f" H{left + width - radius:.1f} Q{left + width:.1f},{top:.1f}"
                f' {left + width:.1f},{top + radius:.1f} V{base:.1f} Z"/>'
            )
        elif row["runs_without_usage"]:
            parts.append(
                f'<rect class="bar nodata" data-i="{index}" x="{left + 1:.1f}"'
                f' y="{base - _UNKNOWN_HEIGHT:.1f}" width="{width - 2:.1f}"'
                f' height="{_UNKNOWN_HEIGHT - 1}" rx="3"/>'
            )
    parts += _dates(rows, height) + _hits(rows, height, focusable=True)
    return _svg("Tokens per day", height, parts)


def _runs_svg(rows: Sequence[Mapping[str, Any]]) -> str:
    height = _RUNS_HEIGHT
    ticks = _ticks(max((int(row["runs"]) for row in rows), default=0), whole=True)
    plot = height - _TOP - _BOTTOM
    points = []
    for index, row in enumerate(rows):
        x, _ = _x(index, len(rows))
        points.append((x, _TOP + plot - plot * int(row["runs"]) / ticks[-1]))
    parts = _axis(ticks, height, lambda tick: str(int(tick)))
    if points:
        steps = (f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(points))
        path = " ".join(steps)
        parts.append(f'<path class="line" d="{path}"/>')
    for index, (x, y) in enumerate(points):
        parts.append(f'<circle class="dot" data-i="{index}" cx="{x:.1f}" cy="{y:.1f}" r="4"/>')
    parts += _dates(rows, height) + _hits(rows, height, focusable=False)
    return _svg("Runs per day", height, parts)


def _svg(label: str, height: int, parts: Sequence[str]) -> str:
    body = "\n    ".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_WIDTH} {height}"'
        f' role="img" aria-label="{label}">\n    {body}\n  </svg>'
    )


def _table(rows: Sequence[Mapping[str, Any]]) -> str:
    lines = []
    for row in rows:
        tokens = int(row["tokens"])
        cached = f"{round(100 * int(row['cached_tokens']) / tokens)}%" if tokens else "\u2013"
        unknown = int(row["runs_without_usage"])
        lines.append(
            f'<tr data-day="{row["date"]}"><td>{row["date"]}</td><td>{row["runs"]}</td>'
            f"<td>{tokens:,}</td><td>{cached}</td><td>{unknown or ''}</td></tr>"
        )
    return "\n        ".join(lines)


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  .viz-root {{
    color-scheme: light;
    --surface: #fcfcfb; --page: #f9f9f7; --ink: #0b0b0b; --ink-2: #52514e;
    --muted: #898781; --grid: #e1e0d9; --axis: #c3c2b7;
    --tokens: #2a78d6; --runs: #eb6834; --ring: rgba(11,11,11,0.10);
  }}
  @media (prefers-color-scheme: dark) {{
    :root:where(:not([data-theme="light"])) .viz-root {{
      color-scheme: dark;
      --surface: #1a1a19; --page: #0d0d0d; --ink: #f0efec; --ink-2: #c3c2b7;
      --muted: #898781; --grid: #2c2c2a; --axis: #383835;
      --tokens: #3987e5; --runs: #d95926; --ring: rgba(255,255,255,0.10);
    }}
  }}
  :root[data-theme="dark"] .viz-root {{
    color-scheme: dark;
    --surface: #1a1a19; --page: #0d0d0d; --ink: #f0efec; --ink-2: #c3c2b7;
    --muted: #898781; --grid: #2c2c2a; --axis: #383835;
    --tokens: #3987e5; --runs: #d95926; --ring: rgba(255,255,255,0.10);
  }}
  body {{ margin: 0; background: var(--page); }}
  .viz-root {{
    background: var(--page); color: var(--ink); min-height: 100vh; box-sizing: border-box;
    font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
    padding: 24px 16px;
  }}
  main {{ max-width: 800px; margin: 0 auto; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  .sub {{ color: var(--ink-2); margin: 0 0 16px; }}
  .card {{ background: var(--surface); border: 1px solid var(--ring); border-radius: 8px;
    padding: 12px 12px 4px; margin-bottom: 12px; }}
  h2 {{ font-size: 13px; font-weight: 600; color: var(--ink-2); margin: 0 0 4px; }}
  .note {{ color: var(--muted); font-size: 12px; margin: 0 0 4px; }}
  svg {{ display: block; width: 100%; height: auto; overflow: visible; }}
  .grid {{ stroke: var(--grid); stroke-width: 1; }}
  .baseline {{ stroke: var(--axis); stroke-width: 1; }}
  .tick {{ fill: var(--muted); font-size: 11px; text-anchor: end; }}
  .date {{ fill: var(--muted); font-size: 11px; text-anchor: middle; }}
  .bar {{ fill: var(--tokens); }}
  .bar.nodata {{ fill: none; stroke: var(--muted); stroke-width: 1.5; stroke-dasharray: 3 2; }}
  .line {{ fill: none; stroke: var(--runs); stroke-width: 2; stroke-linejoin: round;
    stroke-linecap: round; }}
  .dot {{ fill: var(--runs); stroke: var(--surface); stroke-width: 2; }}
  .hit {{ fill: transparent; cursor: default; outline: none; }}
  .hit.on {{ fill: var(--ink); fill-opacity: 0.05; }}
  .bar.on {{ filter: brightness(1.15); }}
  .dot.on {{ r: 5.5; }}
  #tip {{ position: fixed; pointer-events: none; display: none; background: var(--surface);
    border: 1px solid var(--ring); border-radius: 6px; padding: 8px 10px; font-size: 12px;
    box-shadow: 0 4px 16px rgba(0,0,0,0.12); min-width: 150px; }}
  #tip .when {{ color: var(--ink-2); margin-bottom: 4px; }}
  #tip .row {{ display: flex; align-items: center; gap: 6px; }}
  #tip .key {{ width: 12px; height: 2px; border-radius: 1px; }}
  #tip strong {{ font-weight: 600; }}
  #tip .muted {{ color: var(--muted); }}
  details {{ margin-top: 8px; }}
  summary {{ color: var(--ink-2); cursor: pointer; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 8px;
    font-variant-numeric: tabular-nums; }}
  th, td {{ text-align: right; padding: 4px 8px; border-bottom: 1px solid var(--grid); }}
  th:first-child, td:first-child {{ text-align: left; }}
  th {{ color: var(--ink-2); font-weight: 600; }}
</style>
</head>
<body>
<div class="viz-root">
<main>
  <h1>{title}</h1>
  <p class="sub">{subtitle}</p>
  <p class="note">It {coverage}</p>
  <section class="card">
    <h2>Tokens per day</h2>
    <p class="note">Input + output. A dashed box is a day whose runs left no usage data.</p>
  {tokens_svg}
  </section>
  <section class="card">
    <h2>Runs per day</h2>
  {runs_svg}
  </section>
  <details>
    <summary>Table</summary>
    <table>
      <thead><tr><th>Date</th><th>Runs</th><th>Tokens</th><th>Cached</th>
        <th>No usage</th></tr></thead>
      <tbody>
        {table}
      </tbody>
    </table>
  </details>
</main>
<div id="tip" role="status"></div>
</div>
<script type="application/json" id="days">{data}</script>
<script>
(function () {{
  var days = JSON.parse(document.getElementById("days").textContent);
  var tip = document.getElementById("tip");
  function compact(n) {{
    if (n >= 1e6) return (n / 1e6 >= 10 ? Math.round(n / 1e6) : (n / 1e6).toFixed(1)) + "M";
    if (n >= 1e3) return (n / 1e3 >= 10 ? Math.round(n / 1e3) : (n / 1e3).toFixed(1)) + "k";
    return String(n);
  }}
  function row(color, value, label) {{
    var line = document.createElement("div"); line.className = "row";
    var key = document.createElement("span"); key.className = "key";
    key.style.background = color; line.appendChild(key);
    var strong = document.createElement("strong"); strong.textContent = value;
    line.appendChild(strong);
    var name = document.createElement("span"); name.className = "muted"; name.textContent = label;
    line.appendChild(name);
    return line;
  }}
  function mark(i, on) {{
    document.querySelectorAll('[data-i="' + i + '"]').forEach(function (el) {{
      el.classList.toggle("on", on);
    }});
  }}
  function show(i, x, y) {{
    var d = days[i], css = getComputedStyle(document.querySelector(".viz-root"));
    tip.replaceChildren();
    var when = document.createElement("div"); when.className = "when"; when.textContent = d.date;
    tip.appendChild(when);
    var tokens = d.tokens ? compact(d.tokens) : (d.runs_without_usage ? "unknown" : "0");
    var cached = d.tokens ? Math.round(100 * d.cached_tokens / d.tokens) + "% cached" : "";
    tip.appendChild(row(css.getPropertyValue("--tokens"), tokens, " tokens " + cached));
    tip.appendChild(row(css.getPropertyValue("--runs"), String(d.runs), " runs"));
    if (d.runs_without_usage) {{
      var gap = document.createElement("div"); gap.className = "muted";
      gap.textContent = d.runs_without_usage + " run(s) without usage data";
      tip.appendChild(gap);
    }}
    tip.style.display = "block";
    var w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.min(x + 14, window.innerWidth - w - 8) + "px";
    tip.style.top = Math.max(8, Math.min(y + 14, window.innerHeight - h - 8)) + "px";
  }}
  var current = null;
  document.querySelectorAll(".hit").forEach(function (hit) {{
    var i = Number(hit.getAttribute("data-i"));
    function enter(x, y) {{
      if (current !== null) mark(current, false);
      current = i; mark(i, true); show(i, x, y);
    }}
    hit.addEventListener("pointermove", function (e) {{ enter(e.clientX, e.clientY); }});
    hit.addEventListener("focus", function () {{
      var r = hit.getBoundingClientRect(); enter(r.left + r.width / 2, r.top + 40);
    }});
    function leave() {{ mark(i, false); tip.style.display = "none"; current = null; }}
    hit.addEventListener("pointerleave", leave);
    hit.addEventListener("blur", leave);
  }});
}})();
</script>
</body>
</html>
"""
