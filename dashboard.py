"""Instrument panel, drink log and charts."""
from __future__ import annotations
import html
from datetime import datetime
from typing import Any, Optional
from tracker import Record, MUG_CAPACITY_ML, CUP_MIN_LEVEL, fmt_dur

INSTRUMENT_CSS = r""":root { color-scheme: dark;
  --bg: #101211; --panel: #171a18; --panel-2: #1d211e; --line: #2a2f2b; --line-2: #363c37;
  --ink: #e9ece8; --ink-2: #a7ada6; --ink-3: #9aa199;  /* ink-3 >= 5:1 on every surface (labels, ticks, units) */
  --s1: #3987e5; --s2: #d95926; --s3: #199e70; --amber: #e0a92a; --live: #2fd27a;
  --mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
  --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", Inter, system-ui, sans-serif; }
* { box-sizing: border-box; }
html { background: var(--bg); }
body { margin: 0; padding: 0 0 80px; color: var(--ink); font: 13px/1.5 var(--sans);
  background: radial-gradient(1200px 500px at 50% -10%, #1b201d 0%, var(--bg) 60%); }
main { max-width: 1200px; margin: 0 auto; padding: 0 24px; }
.rl { display: block; font: 500 11px/1.2 var(--mono); letter-spacing: .14em; text-transform: uppercase; color: var(--ink-3); }
:focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; border-radius: 4px; }
.rv, .tv, .g-value { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.u { color: var(--ink-3); font-size: .7em; letter-spacing: .04em; }
.dim { color: var(--ink-3); } .mono { font-family: var(--mono); } .small { font-size: 11px; }
/* masthead */
.mast { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 8px 24px; padding: 26px 0 18px; border-bottom: 1px solid var(--line); margin-bottom: 20px; }
.mast h1 { margin: 0; font: 600 13px/1 var(--mono); letter-spacing: .28em; text-transform: uppercase; color: var(--ink); }
.mast h1 b { color: var(--amber); font-weight: 600; }
.mast .meta { font: 11px/1.4 var(--mono); color: var(--ink-3); letter-spacing: .04em; }
.mast .meta i { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--ink-3); margin-inline-end: 6px; vertical-align: 1px; }
.mast .meta i.live { background: var(--live); box-shadow: 0 0 8px var(--live); }
/* hero */
.hero { display: grid; grid-template-columns: auto 1fr; gap: 12px 32px; align-items: center; background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 18px 26px; margin-bottom: 14px;
  box-shadow: inset 0 1px 0 #ffffff08, 0 20px 40px -30px #000; }
.hero-gauges { display: flex; gap: 8px; }
.gauge { width: 180px; height: 168px; }
.g-track { fill: none; stroke: var(--line-2); stroke-width: 8; stroke-linecap: round; }
.g-fill { fill: none; stroke: var(--s1); stroke-width: 8; stroke-linecap: round; filter: drop-shadow(0 0 6px #3987e577); }
.g-dot { fill: var(--ink); stroke: var(--panel); stroke-width: 2; }
.g-target { stroke: var(--s2); stroke-width: 3; stroke-linecap: round; }
.g-value { font-size: 30px; font-weight: 600; fill: var(--ink); letter-spacing: -.02em; }
.g-unit { font: 500 11px var(--mono); fill: var(--ink-3); letter-spacing: .12em; }
.g-label { font: 500 11px var(--mono); fill: var(--ink-3); letter-spacing: .14em; text-transform: uppercase; }
.hero-readouts { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 14px 20px; }
.readout .rv { display: block; font-size: 22px; font-weight: 600; letter-spacing: -.01em; margin-top: 3px; }
.readouts .readout .rv { font-size: 17px; }
.state { color: var(--ink-2); font-size: 14px !important; letter-spacing: .12em; } .state.live { color: var(--live); text-shadow: 0 0 10px #2fd27a66; }
/* tiles */
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 22px; }
.tile { background: var(--panel-2); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px 10px; }
.tile .tv { display: block; font-size: 24px; font-weight: 600; margin-top: 4px; letter-spacing: -.02em; }
/* panels */
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 18px 22px 16px; margin-bottom: 14px; box-shadow: inset 0 1px 0 #ffffff08; }
.panel-h { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px 28px; margin-bottom: 14px; align-items: flex-start; }
.readouts { display: flex; flex-wrap: wrap; gap: 10px 26px; }
.panel-title h2 { margin: 3px 0 6px; font: 600 18px/1.2 var(--mono); letter-spacing: -.01em; }
.tag { display: inline-block; font: 500 11px/1 var(--mono); letter-spacing: .12em; text-transform: uppercase; padding: 4px 8px; border-radius: 4px; border: 1px solid var(--line-2); color: var(--ink-2); margin-inline-end: 6px; }
.tag.live { color: var(--live); border-color: #2fd27a55; background: #2fd27a12; } .tag.dimtag { color: var(--ink-3); }
.tag-mini { font: 500 11px var(--mono); letter-spacing: .12em; color: var(--live); margin-inline-start: 6px; }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; }
figure { margin: 0; background: #0f1210; border: 1px solid var(--line); border-radius: 10px; padding: 10px 10px 4px; }
figcaption { font: 500 11px var(--mono); letter-spacing: .12em; text-transform: uppercase; color: var(--ink-3); margin: 0 0 6px; margin-inline-start: 4px; }
.chart { width: 100%; height: auto; display: block; }
.grid { stroke: var(--line); stroke-width: 1; }
.tick { font: 11px var(--mono); fill: var(--ink-3); }
.series-1 { fill: none; stroke: var(--s1); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; filter: drop-shadow(0 0 4px #3987e566); }
.series-2 { fill: none; stroke: var(--s2); stroke-width: 2; stroke-linejoin: round; }
.series-3 { fill: none; stroke: var(--s3); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; filter: drop-shadow(0 0 4px #199e7066); }
.dashed { stroke-dasharray: 5 4; }
.dot-1 { fill: var(--s1); stroke: #0f1210; stroke-width: 2; } .dot-3 { fill: var(--s3); stroke: #0f1210; stroke-width: 2; }
.key { display: inline-block; width: 16px; height: 0; border-top: 2px solid; vertical-align: middle; margin: 0 6px 0 2px; }
.key-1 { border-color: var(--s1); } .key-2 { border-color: var(--s2); margin-inline-start: 12px; } .key-3 { border-color: var(--s3); } .key.dashed { border-top-style: dashed; }
details { margin-top: 12px; } summary { cursor: pointer; font: 500 11px var(--mono); letter-spacing: .14em; text-transform: uppercase; color: var(--ink-3); }
summary:hover { color: var(--ink-2); }
.tablewrap { overflow-x: auto; margin-top: 10px; border: 1px solid var(--line); border-radius: 8px; background: #0f1210; }
table { border-collapse: collapse; width: 100%; font: 12px/1.4 var(--mono); }
th { text-align: start; color: var(--ink-3); font-weight: 500; font-size: 11px; letter-spacing: .12em; text-transform: uppercase; padding: 8px 10px; border-bottom: 1px solid var(--line); }
td { padding: 5px 10px; border-bottom: 1px solid #1c201d; vertical-align: top; white-space: nowrap; }
tr:nth-child(even) td { background: #ffffff04; }
td.num { font-variant-numeric: tabular-nums; }
td.hex { color: #6d8f75; font-size: 11px; }
td.k07 { color: var(--amber); } td.k05 { color: var(--ink); } td.k0f { color: var(--ink-2); } td.k10 { color: var(--s1); } td.k15 { color: #c9a0dc; }
.foot { margin-top: 30px; font: 12px/1.6 var(--mono); color: var(--ink-3); letter-spacing: .04em; }
"""

# --------------------------------------------------------------------------- #
# HTML report
# --------------------------------------------------------------------------- #


def c_to_f(c: float) -> float:
    return c * 9 / 5 + 32


def svg_line_chart(points: list[tuple[float, float]], secondary: list[tuple[float, float]], y_label: str, unit_fmt, width: int = 560, height: int = 180, y_min: Optional[float] = None, y_max: Optional[float] = None, duration: int = 1, dots: bool = True, cls: str = "1", aria: Optional[str] = None) -> str:
    if not points and not secondary:
        return '<p class="muted">no samples</p>'
    left, right, top, bottom = 48, 16, 12, 28
    all_y = [y for _, y in points] + [y for _, y in secondary]
    pad = 1 if points else 5
    lo = y_min if y_min is not None else min(all_y) - pad
    hi = y_max if y_max is not None else max(all_y) + pad
    if hi - lo < 1:
        hi = lo + 1
    span = max(duration, 60)

    def X(t: float) -> float:
        return left + min(t, span) / span * (width - left - right)

    def Y(v: float) -> float:
        return height - bottom - (v - lo) / (hi - lo) * (height - top - bottom)

    parts = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{html.escape(aria or y_label)}">']
    for i in range(4):
        v = lo + (hi - lo) * i / 3
        y = Y(v)
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" class="tick">{unit_fmt(v)}</text>')
    for i in range(5):
        t = span * i / 4
        parts.append(f'<text x="{X(t):.1f}" y="{height - 8}" text-anchor="middle" class="tick">{int(t // 60)}m</text>')
    if secondary:
        d = " ".join(f"{'M' if i == 0 else 'L'}{X(t):.1f},{Y(v):.1f}" for i, (t, v) in enumerate(secondary))
        parts.append(f'<path d="{d}" class="series-2 dashed"/>')
    if points:
        d = " ".join(f"{'M' if i == 0 else 'L'}{X(t):.1f},{Y(v):.1f}" for i, (t, v) in enumerate(points))
        parts.append(f'<path d="{d}" class="series-{cls}"/>')
        if dots:
            for t, v in points:
                parts.append(f'<circle cx="{X(t):.1f}" cy="{Y(v):.1f}" r="4" class="dot-{cls}"><title>{fmt_dur(int(t))}: {unit_fmt(v)}</title></circle>')
    parts.append("</svg>")
    return "".join(parts)


def step_series(targets: list[tuple[int, float]], duration: int) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for t, v in targets:
        if out:
            out.append((t, out[-1][1]))
        out.append((t, v))
    if out:
        out.append((duration, out[-1][1]))
    return out


def svg_gauge(current: Optional[float], target: Optional[float], lo: float, hi: float, label: str, unit: str, aria: Optional[str] = None) -> str:
    """270° arc gauge: current value as the filled arc, target as a tick."""
    import math

    cx, cy, r = 90, 92, 70
    a0, a1 = 135, 405  # degrees, clockwise from +x, sweeping through the bottom

    def pt(angle: float, radius: float) -> tuple[float, float]:
        rad = math.radians(angle)
        return cx + radius * math.cos(rad), cy + radius * math.sin(rad)

    def arc(from_deg: float, to_deg: float, radius: float) -> str:
        x0, y0 = pt(from_deg, radius)
        x1, y1 = pt(to_deg, radius)
        large = 1 if to_deg - from_deg > 180 else 0
        return f"M{x0:.1f},{y0:.1f} A{radius},{radius} 0 {large} 1 {x1:.1f},{y1:.1f}"

    def ang(v: float) -> float:
        v = max(lo, min(hi, v))
        return a0 + (v - lo) / (hi - lo) * (a1 - a0)

    parts = [f'<svg viewBox="0 0 180 168" class="gauge" role="img" aria-label="{html.escape(aria or label)}">']
    parts.append(f'<path d="{arc(a0, a1, r)}" class="g-track"/>')
    if current is not None:
        parts.append(f'<path d="{arc(a0, ang(current), r)}" class="g-fill"/>')
        x, y = pt(ang(current), r)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" class="g-dot"/>')
    if target is not None:
        x0, y0 = pt(ang(target), r - 11)
        x1, y1 = pt(ang(target), r + 11)
        parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" class="g-target"/>')
    parts.append(f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" class="g-value">{f"{current:.0f}" if current is not None else "—"}</text>')
    parts.append(f'<text x="{cx}" y="{cy + 22}" text-anchor="middle" class="g-unit">{unit}</text>')
    parts.append(f'<text x="{cx}" y="{cy + 66}" text-anchor="middle" class="g-label">{html.escape(label)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_html(rows: list[dict[str, Any]], daily: dict[str, Any], use_f: bool = True, capture_packets: int = 0, mug: Optional[dict[str, Any]] = None) -> str:
    unit = "°F" if use_f else "°C"

    def temp(c: Optional[float], d: int = 0) -> str:
        if c is None:
            return "—"
        return f"{c_to_f(c):.{d}f}{unit}" if use_f else f"{c:.1f}{unit}"

    def conv(c: float) -> float:
        return c_to_f(c) if use_f else c

    def num(v: Any, suffix: str = "") -> str:
        return f'{v}<span class="u">{suffix}</span>' if v not in (None, "—") else '<span class="dim">—</span>'

    cups = [r for r in rows if r["is_cup"]]
    live = next((r for r in reversed(rows) if r["in_progress"]), None)
    latest = live or (rows[-1] if rows else None)

    # ---- hero: the drink in progress (or the last one) as an instrument cluster ----
    if latest:
        cur_c = latest["last_temp_c"]
        tgt_c = latest["first_target_c"]
        if latest["target_series"]:
            tgt_c = latest["target_series"][-1][1]
        lo_c, hi_c = (20, 70)
        g_temp = svg_gauge(conv(cur_c) if cur_c is not None else None, conv(tgt_c) if tgt_c else None, conv(lo_c), conv(hi_c), "drink temperature", unit)
        lvl = latest["end_level"]
        g_level = svg_gauge(lvl / 30 * 100 if lvl is not None else None, None, 0, 100, "liquid level", "%")
        poured = datetime.fromisoformat(latest["poured_at"]).strftime("%H:%M") if latest["poured_at"] else "—"
        state = "IN PROGRESS" if latest["in_progress"] else ("ABANDONED" if latest["abandoned"] else (latest["end_reason"] or "finished").upper())
        hero = f"""
    <section class="hero">
      <div class="hero-gauges">{g_temp}{g_level}</div>
      <div class="hero-readouts">
        <div class="readout"><span class="rl">{'poured' if latest['in_progress'] else 'last poured'}</span><span class="rv">{poured}</span></div>
        <div class="readout"><span class="rl">elapsed</span><span class="rv">{fmt_dur(latest['duration_s'])}</span></div>
        <div class="readout"><span class="rl">ready after</span><span class="rv">{fmt_dur(latest['reached_target_after_s'])}</span></div>
        <div class="readout"><span class="rl">set-downs</span><span class="rv">{latest['set_downs']}</span></div>
        <div class="readout"><span class="rl">consumed</span><span class="rv">{num(latest['consumed_ml'], ' ml')}</span></div>
        <div class="readout"><span class="rl">state</span><span class="rv state {'live' if latest['in_progress'] else ''}">{state}</span></div>
      </div>
    </section>"""
    else:
        hero = '<section class="hero"><p class="dim">No drinks logged yet. Pour something.</p></section>'

    tiles = f"""
    <section class="tiles">
      <div class="tile"><span class="rl">cups today</span><span class="tv">{daily['cups']}</span></div>
      <div class="tile"><span class="rl">consumed today</span><span class="tv">{num(daily['consumed_ml'] or 0, ' ml')}</span></div>
      <div class="tile"><span class="rl">avg time to target</span><span class="tv">{fmt_dur(daily['avg_time_to_target_s'])}</span></div>
      <div class="tile"><span class="rl">avg drink</span><span class="tv">{fmt_dur(daily['avg_duration_s'])}</span></div>
      <div class="tile"><span class="rl">abandoned</span><span class="tv">{daily['abandoned']}</span></div>
      <div class="tile"><span class="rl">log entries</span><span class="tv">{len(cups)}<span class="u"> cups / {len(rows)}</span></span></div>
    </section>"""

    cards = []
    for r in reversed(rows):
        duration = max(r["duration_s"], 60)
        temps = [(t, conv(c)) for t, c, _ in r["app_temps"]] or [(t, conv(c)) for t, _, c in r["mug_samples"] if c is not None]
        fine = bool(r["app_temps"])
        levels = [(t, lv / 30 * 100) for t, lv in r["app_levels"]] or [(t, lv / 30 * 100) for t, lv, _ in r["mug_samples"] if lv is not None]
        targets = [(t, conv(v)) for t, v in step_series(r["target_series"], duration)]
        poured = datetime.fromisoformat(r["poured_at"]).strftime("%a %-d %b · %H:%M") if r["poured_at"] else "unanchored backlog"
        state = "in progress" if r["in_progress"] else ("abandoned" if r["abandoned"] else r["end_reason"] or "finished")
        tags = f'<span class="tag {"live" if r["in_progress"] else ""}">{state}</span>'
        if not r["is_cup"]:
            tags += '<span class="tag dimtag">not a cup</span>'
        tags += f'<span class="tag dimtag">{r["anchor"]}-anchored</span>'
        snap = r.get("snapshot")
        snap_text = f"POUR SNAPSHOT  A={snap['a']}  B={snap['b_c']}°C   (battery % / battery temp, unconfirmed)" if snap else ""
        records = [Record.from_json(x) for x in r["records"]]
        t0 = r.get("poured_ts")
        tape = "".join(
            f"<tr><td class='num'>{fmt_dur(x.t)}</td><td class='num dim'>{datetime.fromtimestamp(t0 + x.t).strftime('%H:%M:%S') if t0 else '—'}</td>"
            f"<td class='k{x.kind:02x}'>{html.escape(x.describe(temp))}{'' if x.burst else ' <span class=tag-mini>LIVE</span>'}</td><td class='hex'>{html.escape(' · '.join(x.raw_packets))}</td></tr>"
            for x in sorted(records, key=lambda x: x.t)
        )
        cards.append(f"""
    <section class="panel">
      <header class="panel-h">
        <div class="panel-title"><span class="rl">drink</span><h2>{poured}</h2>{tags}</div>
        <div class="readouts">
          <div class="readout"><span class="rl">target</span><span class="rv">{temp(r['first_target_c'])}</span></div>
          <div class="readout"><span class="rl">ready after</span><span class="rv">{fmt_dur(r['reached_target_after_s'])}</span></div>
          <div class="readout"><span class="rl">duration</span><span class="rv">{fmt_dur(r['duration_s'])}</span></div>
          <div class="readout"><span class="rl">set-downs</span><span class="rv">{r['set_downs']}</span></div>
          <div class="readout"><span class="rl">level</span><span class="rv">{r['start_level'] if r['start_level'] is not None else '—'}<span class="u"> → </span>{r['end_level'] if r['end_level'] is not None else '—'}</span></div>
          <div class="readout"><span class="rl">consumed</span><span class="rv">{num(r['consumed_ml'], ' ml')}</span></div>
        </div>
      </header>
      <div class="charts">
        <figure>
          <figcaption><span class="key key-1"></span>drink temperature <span class="key key-2 dashed"></span>target{' <span class="dim">· app readings</span>' if fine else ' <span class="dim">· mug samples</span>'}</figcaption>
          {svg_line_chart(temps, targets, "temperature", lambda v: f"{v:.0f}{unit}", duration=duration, dots=not fine)}
        </figure>
        <figure>
          <figcaption><span class="key key-3"></span>liquid level</figcaption>
          {svg_line_chart(levels, [], "liquid level", lambda v: f"{v:.0f}%", y_min=0, y_max=100, duration=duration, dots=not fine, cls="3")}
        </figure>
      </div>
      {f'<p class="mono dim small">{html.escape(snap_text)}</p>' if snap_text else ''}
      <details><summary>tape · {len(records)} mug records</summary>
        <div class="tablewrap"><table><thead><tr><th>t+</th><th>clock</th><th>record</th><th>bytes</th></tr></thead><tbody>{tape}</tbody></table></div>
      </details>
    </section>""")

    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    mug_line = ""
    if mug:
        mug_line = " · ".join(str(v) for v in (mug.get("name"), mug.get("model"), f"fw {mug.get('firmware')}" if mug.get("firmware") else None, mug.get("serial")) if v)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ember Drink Log</title>
<style>
{INSTRUMENT_CSS}</style>
</head>
<body>
<main>
  <header class="mast">
    <h1><b>Ember</b> · Drink Log</h1>
    <div class="meta">{'<i></i>LIVE · ' if live else ''}{html.escape(mug_line) + ' · ' if mug_line else ''}{daily['date']} · generated {generated}{f' · {capture_packets} packets' if capture_packets else ''}</div>
  </header>
  {hero}
  {tiles}
  {''.join(cards)}
  <p class="foot">Sources: the mug's own log (statistics characteristic fc540013, decoded in docs/statistics-stream.md) and the app's readings. Consumption assumes 30 level units = {MUG_CAPACITY_ML} ml; entries below {CUP_MIN_LEVEL}/30 at the pour are not counted as cups.</p>
</main>
</body>
</html>
"""



PANEL_CSS = r"""
body { padding: 0 0 14px; background: #101211; font-size: 12px; }
main { padding: 0 16px; max-width: none; }
.mast { padding: 14px 0 10px; margin-bottom: 12px; }
.mast h1 { font-size: 11px; letter-spacing: .24em; }
.mast .meta { font-size: 11px; }
.hero { grid-template-columns: 1fr; gap: 8px; padding: 12px 14px 8px; border-radius: 18px; }
.hero-gauges { justify-content: space-between; }
.gauge { width: 150px; height: 140px; }
.g-value { font-size: 26px; }
.hero-readouts { grid-template-columns: repeat(3, 1fr); gap: 10px 14px; margin-top: 4px; }
.readout .rv { font-size: 18px; }
.note { margin: 2px 0 4px; font: 11px/1.4 var(--mono); color: var(--ink-3); letter-spacing: .04em; }
.tiles { grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }
.tile { padding: 9px 11px 7px; border-radius: 10px; display: flex; flex-direction: column; }
.tile .rl { letter-spacing: .1em; } .tile .tv { margin-top: auto; }
.tile .tv { font-size: 19px; }
.panel { padding: 12px 14px 10px; margin-bottom: 12px; border-radius: 18px; }
.panel-title { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.panel-title h2 { font-size: 14px; }
.charts { grid-template-columns: 1fr; gap: 10px; }
figure { padding: 8px 8px 2px; border-radius: 6px; }
.tablewrap { border-radius: 6px; }
/* actions: presets + heating off, as real buttons */
.actions { display: grid; grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); gap: 6px; margin: 0 0 12px; }
.actions button { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; min-height: 44px; padding: 8px 6px; cursor: pointer;
  font: 500 12px/1 var(--mono); letter-spacing: .06em; color: var(--ink); background: var(--panel-2); border: 1px solid var(--line-2); border-radius: 8px;
  transition-property: color, border-color, background-color, scale; transition-duration: 150ms; transition-timing-function: ease-out; }
.actions button .rl { font-size: 10.5px; color: var(--ink-3); }
.actions button:hover { border-color: var(--ink-3); }
.actions button:active { scale: .96; }
.actions button[aria-pressed="true"] { color: var(--amber); border-color: #e0a92a88; background: #e0a92a14; }
.actions button[aria-pressed="true"] .rl { color: var(--amber); }
.actions button[aria-pressed="true"]::after { content: "current"; font: 500 9.5px/1 var(--mono); letter-spacing: .12em; text-transform: uppercase; color: var(--amber); }
.more { font: 500 11px/1.2 var(--mono); letter-spacing: .1em; text-transform: uppercase; color: var(--amber); text-decoration: none; white-space: nowrap; }
.more:hover { text-decoration: underline; text-underline-offset: 3px; }
.recent { width: 100%; }
.recent td, .recent th { padding: 6px 8px; }
.recent td:first-child { color: var(--ink); }
.recent td.empty { white-space: normal; color: var(--ink-2); padding: 10px 8px; }
.yday { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; padding: 10px 14px; }
.yday .yv { font: 500 12px/1.3 var(--mono); color: var(--ink-2); font-variant-numeric: tabular-nums; text-align: end; }
.foot { margin-top: 10px; font-size: 11px; }
.foot a { color: var(--ink-2); }
@media (prefers-reduced-motion: reduce) { .actions button { transition: none; } .actions button:active { scale: 1; } }
"""


def render_panel_html(rows: list[dict[str, Any]], daily: dict[str, Any], status: dict[str, Any], use_f: bool = True, presets_f: Optional[dict[str, int]] = None, yesterday: Optional[dict[str, Any]] = None) -> str:
    """Compact instrument panel for the menu-bar popover. Actions navigate to embermug:// URLs the app intercepts."""
    unit = "°F" if use_f else "°C"

    def temp(c: Optional[float], d: int = 0) -> str:
        if c is None:
            return "—"
        return f"{c_to_f(c):.{d}f}{unit}" if use_f else f"{c:.1f}{unit}"

    def conv(c: float) -> float:
        return c_to_f(c) if use_f else c

    def num(v: Any, suffix: str = "") -> str:
        return f'{v}<span class="u">{suffix}</span>' if v not in (None, "—") else '<span class="dim">—</span>'

    def hm(iso: Optional[str], fmt: str = "%H:%M") -> str:
        return datetime.fromisoformat(iso).strftime(fmt) if iso else "—"

    connected = bool(status.get("connected"))
    live = next((r for r in reversed(rows) if r["in_progress"]), None)
    latest = live or (rows[-1] if rows else None)

    # gauges from the *live* status when connected, else from the last drink (and say so)
    cur_c = status.get("current_c") if connected else (latest["last_temp_c"] if latest else None)
    tgt_c = (status.get("target_c") or None) if connected else (latest["target_series"][-1][1] if latest and latest["target_series"] else None)
    lvl_pct = status.get("liquid_level_percent") if connected else ((latest["end_level"] or 0) / 30 * 100 if latest and latest["end_level"] is not None else None)
    batt = status.get("battery_percent")
    drink_label = "drink" if connected else "last drink"
    g_temp = svg_gauge(conv(cur_c) if cur_c is not None else None, conv(tgt_c) if tgt_c else None, conv(20), conv(70), drink_label, unit,
                       aria=f"{drink_label} temperature {temp(cur_c)}" + (f", target {temp(tgt_c)}" if tgt_c else ", heating off"))
    g_level = svg_gauge(lvl_pct, None, 0, 100, "level", "%", aria=f"level {lvl_pct:.0f}%" if lvl_pct is not None else "level unknown")
    batt_label = "charging" if (connected and status.get("charging")) else "battery"
    g_batt = svg_gauge(batt, None, 0, 100, batt_label, "%", aria=f"{batt_label} {batt:.0f}%" if batt is not None else "battery unknown")

    state = status.get("liquid_state_label") if connected else (status.get("status") or "not connected")
    eta = status.get("eta_seconds")
    note = ""
    if not connected and latest:
        note = f'<p class="note">Mug not connected. Showing the last readings (drink poured {hm(latest["poured_at"], "%a %H:%M")}).</p>'
    readouts = f"""
      <div class="hero-readouts">
        <div class="readout"><span class="rl">state</span><span class="rv state {'live' if connected else ''}">{html.escape(str(state).upper())}</span></div>
        <div class="readout"><span class="rl">target</span><span class="rv">{temp(tgt_c) if tgt_c else '<span class="dim">off</span>'}</span></div>
        <div class="readout"><span class="rl">ready in</span><span class="rv">{('~' + fmt_dur(eta)) if eta else ('now' if state == 'Perfect' else '—')}</span></div>
        <div class="readout"><span class="rl">poured</span><span class="rv">{hm(latest['poured_at']) if latest else '—'}</span></div>
        <div class="readout"><span class="rl">elapsed</span><span class="rv">{fmt_dur(latest['duration_s']) if latest else '—'}</span></div>
        <div class="readout"><span class="rl">consumed</span><span class="rv">{num(latest['consumed_ml'] if latest else None, ' ml')}</span></div>
      </div>"""
    hero = f'<section class="hero" aria-label="Mug status"><div class="hero-gauges">{g_temp}{g_level}{g_batt}</div>{note}{readouts}</section>'

    tiles = f"""
    <section class="tiles" aria-label="Today">
      <div class="tile"><span class="rl">cups today</span><span class="tv">{daily['cups']}</span></div>
      <div class="tile"><span class="rl">drank today</span><span class="tv">{num(daily['consumed_ml'] or 0, ' ml')}</span></div>
      <div class="tile"><span class="rl">avg to target</span><span class="tv">{fmt_dur(daily['avg_time_to_target_s'])}</span></div>
      <div class="tile"><span class="rl">avg drink</span><span class="tv">{fmt_dur(daily['avg_duration_s'])}</span></div>
    </section>"""

    # presets are stored in °F; show them in the panel's unit and mark the one that matches the current target
    presets = presets_f or {}
    target_f = round(c_to_f(tgt_c)) if (connected and tgt_c) else None

    def button(href: str, label: str, value: str, pressed: bool = False) -> str:
        return (f'<button type="button" data-href="{href}" aria-pressed="{"true" if pressed else "false"}">'
                f'<span class="rl">{html.escape(label)}</span><span>{value}</span></button>')

    actions = "".join(button(f"embermug://set-temp/{v}", k, f"{v}°F" if use_f else f"{(v - 32) * 5 / 9:.0f}°C", pressed=(target_f == v)) for k, v in presets.items())
    actions += button("embermug://heating-off", "Heating", "off", pressed=(connected and not tgt_c))
    actions = f'<section class="actions" aria-label="Set temperature">{actions}</section>'

    chart = ""
    if latest:
        duration = max(latest["duration_s"], 60)
        temps = [(t, conv(c)) for t, c, _ in latest["app_temps"]] or [(t, conv(c)) for t, _, c in latest["mug_samples"] if c is not None]
        fine = bool(latest["app_temps"])
        targets = [(t, conv(v)) for t, v in step_series(latest["target_series"], duration)]
        which = "current drink" if latest["in_progress"] else "last drink"
        chart = f"""
    <section class="panel" aria-label="{which} temperature">
      <div class="panel-title"><span class="rl">{which}</span></div>
      <div class="charts"><figure>
        <figcaption><span class="key key-1"></span>temperature <span class="key key-2 dashed"></span>target</figcaption>
        {svg_line_chart(temps, targets, "temperature", lambda v: f"{v:.0f}{unit}", width=480, height=150, duration=duration, dots=not fine,
                        aria=f"{which}: temperature over {fmt_dur(duration)}, {len(temps)} readings, now {temp(latest['last_temp_c'])}")}
      </figure></div>
    </section>"""

    recent_rows = "".join(
        f"<tr><td class='num'>{hm(r['poured_at'], '%a %H:%M')}</td>"
        f"<td class='num'>{fmt_dur(r['duration_s'])}</td><td class='num'>{r['consumed_ml'] if r['consumed_ml'] is not None else '—'} ml</td>"
        f"<td class='num'>{fmt_dur(r['reached_target_after_s'])}</td><td class='dim'>{'in progress' if r['in_progress'] else ('abandoned' if r['abandoned'] else 'done')}</td></tr>"
        for r in [x for x in reversed(rows) if x["is_cup"]][:6]
    )
    empty = "<tr><td class='empty' colspan='5'>No cups yet. Pour a drink and it shows up here within a minute.</td></tr>"
    recent = f"""
    <section class="panel" aria-label="Recent cups">
      <div class="panel-title"><span class="rl">recent cups</span><a class="more" href="embermug://open-log">Open full log ↗</a></div>
      <div class="tablewrap"><table class="recent"><thead><tr><th>poured</th><th>lasted</th><th>drank</th><th>ready</th><th>status</th></tr></thead><tbody>{recent_rows or empty}</tbody></table></div>
    </section>"""

    yday = ""
    if yesterday and yesterday.get("cups"):
        ml = yesterday["consumed_ml"]
        vol = f"{ml} ml" if not use_f else f"{ml / 29.57:.0f} oz"
        span = ""
        if yesterday.get("first_pour"):
            span = yesterday["first_pour"][11:16]
            if yesterday.get("last_pour") and yesterday["last_pour"] != yesterday["first_pour"]:
                span += "\u2013" + yesterday["last_pour"][11:16]
        bits = [f"{yesterday['cups']} cup{'s' if yesterday['cups'] != 1 else ''}"]
        if ml:
            bits.append(vol)
        if span:
            bits.append(span)
        if yesterday.get("abandoned"):
            bits.append(f"{yesterday['abandoned']} went cold")
        yday = '<section class="panel yday" aria-label="Yesterday"><span class="rl">yesterday</span><span class="yv">' + html.escape(" · ".join(bits)) + '</span></section>'
    name = status.get("name")
    mug_line = " · ".join(str(v) for v in (name if name and str(name).strip().upper() != "EMBER" else None, status.get("model")) if v)
    meta = f'<i class="{"live" if connected else ""}" aria-hidden="true"></i>{"connected" if connected else "not connected"}' + (f' · {html.escape(mug_line)}' if mug_line else "")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Ember</title>
<style>{INSTRUMENT_CSS}{PANEL_CSS}</style></head>
<body><main>
  <header class="mast"><h1><b>Ember</b> · Mug</h1><div class="meta" role="status">{meta}</div></header>
  {hero}
  {tiles}
  {actions}
  {chart}
  {recent}
  {yday}
  <p class="foot">Control-click or right-click the menu bar icon for settings.</p>
</main>
<script>
document.addEventListener("click", function (e) {{
  var b = e.target.closest("button[data-href]");
  if (b) {{ e.preventDefault(); var a = document.createElement("a"); a.href = b.getAttribute("data-href"); document.body.appendChild(a); a.click(); a.remove(); }}
}});
</script>
</body></html>
"""


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
