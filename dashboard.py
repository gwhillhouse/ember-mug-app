"""Instrument panel, drink log and charts."""
from __future__ import annotations
import html
from datetime import datetime
from typing import Any, Optional
from settings import stepped_target
from tracker import Record, MUG_CAPACITY_ML, CUP_MIN_LEVEL, fmt_dur

INSTRUMENT_CSS = r""":root { color-scheme: light dark;
  --bg: #101211; --panel: #171a18; --panel-2: #1d211e; --line: #2a2f2b; --line-2: #363c37;
  --ink: #e9ece8; --ink-2: #a7ada6; --ink-3: #9aa199;  /* ink-3 >= 5:1 on every surface (labels, ticks, units) */
  --s1: #3987e5; --s2: #d95926; --s3: #199e70; --amber: #e0a92a; --live: #2fd27a;
  --mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
  --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", Inter, system-ui, sans-serif; }
* { box-sizing: border-box; }
html { background: var(--bg); }
body { margin: 0; padding: 0 0 80px; color: var(--ink); font: 13px/1.5 var(--sans);
  background: var(--bg); }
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
.feedback {color:var(--cool); margin:10px 0; font-weight:600}
.foot {flex-wrap:wrap}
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
figure { margin: 0; background: var(--bg); border: 1px solid var(--line); border-radius: 10px; padding: 10px 10px 4px; }
figcaption { font: 500 11px var(--mono); letter-spacing: .12em; text-transform: uppercase; color: var(--ink-3); margin: 0 0 6px; margin-inline-start: 4px; }
.chart { width: 100%; height: auto; display: block; }
.grid { stroke: var(--line); stroke-width: 1; }
.tick { font: 11px var(--mono); fill: var(--ink-3); }
.series-1 { fill: none; stroke: var(--s1); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; filter: drop-shadow(0 0 4px #3987e566); }
.series-2 { fill: none; stroke: var(--s2); stroke-width: 2; stroke-linejoin: round; }
.series-3 { fill: none; stroke: var(--s3); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; filter: drop-shadow(0 0 4px #199e7066); }
.dashed { stroke-dasharray: 5 4; }
.dot-1 { fill: var(--s1); stroke: var(--bg); stroke-width: 2; } .dot-3 { fill: var(--s3); stroke: var(--bg); stroke-width: 2; }
.key { display: inline-block; width: 16px; height: 0; border-top: 2px solid; vertical-align: middle; margin: 0 6px 0 2px; }
.key-1 { border-color: var(--s1); } .key-2 { border-color: var(--s2); margin-inline-start: 12px; } .key-3 { border-color: var(--s3); } .key.dashed { border-top-style: dashed; }
details { margin-top: 12px; } summary { cursor: pointer; font: 500 11px var(--mono); letter-spacing: .14em; text-transform: uppercase; color: var(--ink-3); }
summary:hover { color: var(--ink-2); }
.tablewrap { overflow-x: auto; margin-top: 10px; border: 1px solid var(--line); border-radius: 8px; background: var(--bg); }
table { border-collapse: collapse; width: 100%; font: 12px/1.4 var(--mono); }
th { text-align: start; color: var(--ink-3); font-weight: 500; font-size: 11px; letter-spacing: .12em; text-transform: uppercase; padding: 8px 10px; border-bottom: 1px solid var(--line); }
td { padding: 5px 10px; border-bottom: 1px solid var(--line); vertical-align: top; white-space: nowrap; }
tr:nth-child(even) td { background: #ffffff04; }
td.num { font-variant-numeric: tabular-nums; }
td.hex { color: #6d8f75; font-size: 11px; }
td.k07 { color: var(--amber); } td.k05 { color: var(--ink); } td.k0f { color: var(--ink-2); } td.k10 { color: var(--s1); } td.k15 { color: #c9a0dc; }
.foot { margin-top: 30px; font: 12px/1.6 var(--mono); color: var(--ink-3); letter-spacing: .04em; }
@media (prefers-color-scheme:light) {
  :root {--bg:#f6f5f2; --panel:#fff; --panel-2:#faf9f7; --line:#e1ded9; --line-2:#c9c6c1;
         --ink:#252321; --ink-2:#54514f; --ink-3:#66615c; --s1:#185fa5; --s2:#b64c1d;
         --s3:#137552; --amber:#99400b; --live:#146b4c}
  td.hex {color:#396246} td.k15 {color:#76458a}
  .g-fill,.series-1,.series-3 {filter:none}
  .state.live {text-shadow:none}
}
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
  <p class="foot">Sources: the mug's own log (statistics characteristic fc540013, decoded in docs/statistics-stream.md) and the app's readings. Volume is estimated from the change in liquid level and the mug capacity used at recording time. Entries below {CUP_MIN_LEVEL}/30 at the pour are not counted as cups.</p>
</main>
</body>
</html>
"""



PANEL_CSS = """
:root {
  color-scheme: light dark;
  --paper:rgba(250,248,245,.84); --ink:#24201e; --muted:#66605c; --line:#30201421;
  --heat:#a03d0a; --cool:#176750; --well:#ffffffbc; --chosen:#ffead9;
  --rim:#735644; --coffee:#a95a2d; --surface:#f5a362; --error:#ac271f;
  --text:-apple-system,BlinkMacSystemFont,system-ui,sans-serif;
}
@media (prefers-color-scheme:dark) {
  :root {--paper:rgba(34,32,31,.88); --ink:#fffaf6; --muted:#c5bfbc; --line:#ffffff29;
         --heat:#ffaf74; --cool:#7fdcb9; --well:#ffffff0d; --chosen:#52321e;
         --rim:#e6d6ca; --coffee:#99512b; --surface:#ffb578; --error:#ff9d97}
}
@media (prefers-contrast:more) {
  :root {--muted:var(--ink); --line:var(--ink); --paper:Canvas; --well:Canvas; --ink:CanvasText}
}
@media (prefers-reduced-transparency:reduce) { :root {--paper:Canvas; --well:Canvas} }
* {box-sizing:border-box}
body {margin:0; background:var(--paper); color:var(--ink); font:13px/1.4 var(--text);
      font-variant-numeric:tabular-nums; -webkit-font-smoothing:antialiased}
main {padding:12px 17px 10px; max-width:520px; margin:auto}
h1,h2,p,figure {margin:0}
h1 {font-size:16px; font-weight:650; letter-spacing:-.3px}
h2,summary {font-size:13px; font-weight:600}
a,button,summary {cursor:pointer; -webkit-user-select:none}
a {color:var(--heat); font-weight:550; text-decoration:none; padding:5px 0}
a:hover {text-decoration:underline; text-underline-offset:3px}
:focus-visible {outline:2px solid -webkit-focus-ring-color; outline-offset:2px; border-radius:5px}
header,.row,.foot,.target,.stepper {display:flex; align-items:center; justify-content:space-between; gap:8px}
header {border-bottom:1px solid var(--line); padding-bottom:7px; margin-bottom:10px}
nav {display:flex; overflow-x:auto; padding:4px; margin:-4px; gap:6px; scroll-snap-type:x proximity}
nav a {flex:1 0 126px; min-width:0; padding:7px 10px; color:var(--ink); scroll-snap-align:start}
nav a,button {background:var(--well); border-radius:10px; border:1px solid var(--line)}
nav b,nav span {display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
nav b {font-weight:600}
nav span,small,.muted,figcaption,.legend {color:var(--muted); font-size:12px}
nav a[aria-current],button[aria-pressed=true] {background:var(--chosen); border-color:var(--heat); color:var(--heat)}
nav a:hover,button:enabled:hover {border-color:var(--heat); text-decoration:none}
.hero {display:flex; align-items:center; justify-content:space-between; gap:8px; padding:4px 0 14px}
nav+.hero {padding-top:12px}
.details {flex:1; min-width:0}
.identity {font-size:15px; font-weight:600; overflow-wrap:anywhere}
.identity small {font-weight:400; margin-left:4px; font-size:11px}
.value {font-size:56px; font-weight:550; line-height:1.1; letter-spacing:-2.8px; margin:1px 0 4px}
.value sup {font-size:22px; font-weight:500; display:inline-block; vertical-align:top;
            margin:8px 0 0 4px; letter-spacing:-.5px; color:var(--muted)}
.state {font-weight:600; margin-bottom:2px}
.state:before,.live:before {content:""; display:inline-block; width:7px; height:7px; margin-right:6px;
                           border-radius:50%; background:var(--cool); vertical-align:1px}
.cup {width:30%; text-align:center; color:var(--rim)}
.cup svg {display:block; width:100%; margin-bottom:5px}
.cup figcaption {padding-right:8px}
.offline {margin:6px 0 10px; color:var(--muted); overflow-wrap:anywhere}
.target,.section,.foot {border-top:1px solid var(--line); padding-top:10px}
.target {margin-bottom:10px}
.stepper {gap:4px}
.stepper strong {font-size:16px; min-width:68px; text-align:center}
button {font:inherit; color:inherit; font-weight:600; min-height:30px; padding:6px; overflow-wrap:anywhere}
button:disabled {opacity:.42; cursor:default}
button:enabled:active {background:var(--chosen)}
.stepper button {font-size:20px; font-weight:450; width:34px; padding:0; line-height:1}
.actions {display:grid; grid-template-columns:repeat(auto-fit,minmax(min(60px,100%),1fr)); gap:5px}
.actions button {padding:6px 2px; min-height:42px}
.actions span {display:block; font-size:11px; color:var(--muted); font-weight:500; margin-bottom:1px}
.actions button[aria-pressed=true] span {color:inherit}
.actions.demo {grid-template-columns:repeat(3,1fr); margin-top:8px}
.actions.demo button {font-size:12px; min-height:32px}
.feedback {margin-top:8px; font-weight:500; color:var(--cool)}
[role=alert] {color:var(--error)}
.feedback:empty {margin:0}
.section,.foot {margin-top:13px}
.summary {display:grid; grid-template-columns: .7fr 1fr 1.15fr; margin-top:6px}
.summary div+div {border-left:1px solid var(--line); padding-left:12px}
.summary b {display:block; font-size:17px; font-weight:550; overflow-wrap:anywhere}
summary {padding:3px 0}
summary::marker {color:var(--muted)}
details>.section:first-of-type {border:0; margin-top:6px; padding-top:4px}
.chart {width:100%; height:auto; display:block; margin-top:8px}
.grid {stroke:var(--line)}
.tick {fill:var(--muted); font:11px var(--text)}
.series-1,.series-2 {fill:none; stroke:var(--heat); stroke-width:2; stroke-linejoin:round}
.series-2 {stroke:var(--cool); stroke-dasharray:5 4; stroke-width:1.5}
.dot-1 {fill:var(--heat)}
.legend {color:var(--cool)}
.legend:before {content:""; display:inline-block; width:15px; border-top:2px dashed; vertical-align:middle; margin-right:5px}
table {width:100%; border-collapse:collapse; text-align:left; font-size:11px; margin-top:6px}
td,th {padding:6px 1px; font-weight:500}
th {color:var(--muted)}
td:last-child,th:last-child {text-align:right}
tr+tr {border-top:1px solid var(--line)}
.empty {padding:20px 0; max-width:36ch; color:var(--muted)}
.foot {flex-wrap:wrap; font-size:12px; padding-top:7px}
button[role=switch] {background:transparent; width:100%; border:0; display:flex; align-items:center;
   justify-content:space-between; padding:7px 0; text-align:left; font-weight:400}
button[role=switch] span {background:var(--well); color:var(--muted); font-weight:600; padding:3px 12px;
   border-radius:16px; border:1px solid var(--line); min-width:52px; text-align:center}
button[aria-checked=true] span {background:var(--cool); color:var(--paper)}
button[role=switch]:hover span {border-color:var(--cool)}
@media (max-width:350px) {
  main {padding-inline:10px} .summary div+div {padding-left:6px} .value {font-size:48px}
}
"""

PANEL_SCRIPT = """
const main = document.querySelector("main");
const activeMug = main.querySelector("nav [aria-current]");
if (activeMug) activeMug.scrollIntoView({block:"nearest", inline:"nearest"});
document.addEventListener("click", event => {
  const b = event.target.closest("button[data-href]");
  if (b && !b.disabled) location.href = b.dataset.href;
});
document.addEventListener("keydown", event => {
  if (!event.metaKey || event.key !== ",") return;
  const settings = main.querySelector('a[href$="/settings"], a[href$="/editor"]');
  if (!settings) return;
  event.preventDefault();
  location.href = settings.getAttribute("href").replace(/settings$/, "editor");
});
document.addEventListener("toggle", event => {
  if (event.target.matches("details")) location.href = "embermug://resize";
}, true);

// Keep the real controls, keyboard focus, disclosure state and scroll offsets across readings.
function refreshPanel(html) {
  const template = document.createElement("template");
  template.innerHTML = html;
  function patch(node, incoming) {
    if (node.isEqualNode(incoming)) return;
    if (node.nodeName !== incoming.nodeName) {
      node.replaceWith(incoming.cloneNode(true));
      return;
    }
    if (node.nodeType === Node.TEXT_NODE) {
      node.data = incoming.data;
      return;
    }
    for (const attr of node.getAttributeNames()) {
      if (attr !== "open" && !incoming.hasAttribute(attr)) node.removeAttribute(attr);
    }
    for (const attr of incoming.attributes) {
      if (node.getAttribute(attr.name) !== attr.value) node.setAttribute(attr.name, attr.value);
    }
    const children = node.childNodes;
    while (children.length > incoming.childNodes.length) node.lastChild.remove();
    incoming.childNodes.forEach((child, i) => {
      if (i < children.length) patch(children[i], child);
      else node.append(child.cloneNode(true));
    });
  }
  patch(main, template.content.firstElementChild);
  return main.getBoundingClientRect().height;
}
"""


def panel_page(content, simulation=False):
    add = '<span class="muted">Simulator</span>' if simulation else '<a href="embermug://add">＋ Add mug</a>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ember Mug</title><style>{PANEL_CSS}</style></head>
<body><main><header><h1>Ember Mug</h1>{add}</header>
{content}</main>
<script>{PANEL_SCRIPT}</script></body></html>"""


def empty_panel(simulation=False, archived=False):
    if archived:
        return panel_page('<p class="empty">Right-click the menu bar icon and choose Archived Mugs to restore a mug.</p>', simulation)
    return panel_page('<p class="empty">Add your first mug to see its temperature and set up a drink log.</p><a href="embermug://demo">Try five simulated mugs</a>')


def cup_level(level):
    """The horizontal fill follows the mug's volume reading."""
    pct = max(0, min(100, level or 0))
    y = 98 - pct * .77
    fill = (f'<path d="M21 {y}h88v90H21Z" fill="var(--coffee)"/>'
            f'<ellipse cx="65" cy="{y}" rx="43" ry="4" fill="var(--surface)"/>') if pct else ""
    return f"""<svg viewBox="0 0 150 116" aria-hidden="true">
    <path d="M110 29h9c30 0 24 48-10 48" fill="none" stroke="currentColor" stroke-width="7"/>
    <defs><clipPath id="inside"><path d="M20 16h90l-3 74q-1 10-12 10H35q-11 0-12-10Z"/></clipPath></defs>
    <path d="M16 14h98l-3 79q-1 13-15 13H34q-14 0-15-13Z" fill="var(--well)" stroke="currentColor" stroke-width="2.5"/>
    <g clip-path="url(#inside)">{fill}</g>
    <ellipse cx="65" cy="14" rx="49" ry="5" fill="var(--well)" stroke="currentColor" stroke-width="2.5"/>
    <path d="M59 105h12" stroke="var(--heat)" stroke-width="3" stroke-linecap="round"/></svg>"""


def mug_nav(mugs, selected):
    from collections import Counter
    counts = Counter(m["label"].casefold() for m in mugs)
    links = []
    for mug in mugs:
        key = html.escape(mug["key"])
        label = html.escape(mug["label"])
        live = mug.get("connected", False)
        state = mug.get("liquid_state_label") or "Connected"
        if live:
            unit = mug["unit"]
            reading = mug.get("current_f" if unit == "F" else "current_c")
            text = f"{reading:.0f}°{unit} · {state}" if reading is not None and mug.get("liquid_state") != "empty" else state
        else:
            text = {"paused": "On phone", "searching": "Searching…", "connecting": "Connecting…"}.get(mug.get("phase"), "Offline")
        current = ' aria-current="true"' if mug["key"] == selected else ""
        tail = html.escape(mug.get("address", "")[-6:])
        if counts[mug["label"].casefold()] > 1:
            label = f"{tail} · {label}"
        links.append(f'<a href="embermug://{key}/select"{current} title="{label}"><b>{label}</b>'
                     f'<span class="{"live" if live else ""}">{html.escape(text)}</span></a>')
    return '<nav aria-label="Choose mug">' + "".join(links) + '</nav>'


def render_panel_html(rows, daily, status, use_f=True, presets_f=None, yesterday=None, mugs=None):
    """Every control carries the stable key of the mug shown when it was rendered."""
    key = status.get("key", "primary")
    url = "embermug://" + html.escape(key) + "/"
    label = html.escape(status.get("label") or status.get("name") or "Ember")
    suffix = html.escape(status.get("address", "")[-6:])
    unit = "°F" if use_f else "°C"
    connected = status.get("connected")
    latest = rows[-1] if rows else None
    nav = mug_nav(mugs, key) if mugs and len(mugs) > 1 else ""

    def convert(c):
        return c_to_f(c) if use_f else c

    def volume(ml):
        return f"{ml} ml" if not use_f else f"{ml / 29.57:.1f} oz"

    actions = ""
    identity = f'<div class="identity">{label} <small>{suffix}</small></div>'
    if connected:
        current, target = status.get("current_c"), status.get("target_c")
        level, battery = status.get("liquid_level_percent"), status.get("battery_percent")
        state = html.escape(status.get("liquid_state_label") or "Connected")
        eta = status.get("eta_seconds")
        if eta and eta > 0:
            state += f" · about {max(1, round(eta/60))} min"
        value = f'{convert(current):.{0 if use_f else 1}f}<sup>{unit}</sup>' if current is not None else "—"
        power = f"{battery:.0f}%" if battery is not None else "—"
        power += " · " + html.escape(status.get("coaster_status") or "On coaster") if status.get("charging") else " battery"
        level_text = f"{level:.0f}% full" if level is not None else "Level unknown"
        hero = f"""<section class="hero" aria-label="Live readings">
          <div class="details">{identity}<div class="value">{value}</div>
          <p class="state">{state}</p><p class="muted">{power}</p></div>
          <figure class="cup">{cup_level(level)}<figcaption>{level_text}</figcaption></figure></section>"""
        target_f = round(c_to_f(target)) if target else None
        busy = status.get("command", {}).get("state") == "pending"

        def step(direction, symbol, title):
            enabled = not busy and stepped_target(target, use_f, direction) is not None
            disabled = "" if enabled else " disabled"
            return (f'<button data-href="{url}step/{direction}" aria-label="{title} target by 1{unit}"'
                    f'{disabled}>{symbol}</button>')

        choices = []
        for name, f in (presets_f or {}).items():
            display = f"{f}°F" if use_f else f"{(f-32)*5/9:.1f}°C"
            choices.append((f"set-temp/{f}", html.escape(name), display, f == target_f))
        choices.append(("heating-off", "Heating", "Off", target == 0))
        buttons = "".join(f'<button data-href="{url}{action}" aria-pressed="{str(pressed).lower()}">'
                          f'<span>{name}</span>{value}</button>' for action, name, value, pressed in choices)
        goal = f"{convert(target):.{0 if use_f else 1}f}{unit}" if target else ("Off" if target == 0 else "—")
        actions = f"""<div class="target"><h2>Target temperature</h2>
          <div class="stepper">{step("down", "−", "Lower")}<strong>{goal}</strong>{step("up", "+", "Raise")}</div></div>
          <section class="actions" aria-label="Set temperature for {label}">{buttons}</section>"""
    else:
        reason = html.escape(status.get("status") or "No connection")
        retry = "Take back from phone" if status.get("phase") == "paused" else "Reconnect"
        hero = f"""<section class="hero"><div class="details">{identity}<p class="offline">{reason}</p>
          <a class="action" href="{url}reconnect">{retry}</a></div></section>"""

    if not connected and status.get("last_seen"):
        when = datetime.fromtimestamp(status["last_seen"]).strftime("%b %d at %H:%M")
        last = status.get("last_battery")
        battery = f" · {last:.0f}% battery" if last is not None else ""
        hero += f'<p class="muted">Last seen {when}{battery}</p>'
    command = status.get("command", {})
    if connected:
        role = "alert" if command.get("state") == "failed" else "status"
        actions += f'<p class="feedback" role="{role}">{html.escape(command.get("message", ""))}</p>'
    if status.get("write_error"):
        actions += '<p class="feedback" role="alert">Saving failed. Check available disk space and the app log.</p>'
    chart = ""
    if latest:
        duration = latest["duration_s"]
        points = [(t, convert(c)) for t,c,_ in latest["app_temps"] if t >= 0]
        points = points or [(t, convert(c)) for t,_,c in latest["mug_samples"] if c is not None]
        targets = [(t, convert(c)) for t,c in step_series(latest["target_series"], duration)]
        title = "Current drink" if latest["in_progress"] and connected else "Last recorded drink"
        if points:
            graph = svg_line_chart(points, targets, "Drink temperature", lambda x:f"{x:.0f}{unit}",
                                   width=340, height=124, duration=duration, dots=len(points)<12)
            legend = '<span class="legend">Target</span>' if targets else ""
            chart = f'<figure class="section"><div class="row"><h2>{title} · {fmt_dur(duration)}</h2>{legend}</div>{graph}</figure>'
    summary = f"""<section class="section">
      <div class="row"><h2>Today</h2><a href="{url}open-log">Drink log ↗</a></div>
      <div class="summary"><div><small>Cups</small><b>{daily["cups"]}</b></div>
      <div><small>Consumed</small><b>{volume(daily["consumed_ml"])}</b></div>
      <div><small>Avg. to target</small><b>{fmt_dur(daily["avg_time_to_target_s"])}</b></div></div></section>"""
    recent = []
    for r in reversed(rows):
        if not r["is_cup"]:
            continue
        when = datetime.fromisoformat(r["poured_at"]).strftime("%a %H:%M") if r["poured_at"] else "—"
        amount = volume(r["consumed_ml"]) if r["consumed_ml"] is not None else "—"
        state = ("In progress" if connected else "Last seen") if r["in_progress"] else "Went cold" if r["abandoned"] else "Finished"
        recent.append(f'<tr><td>{when}</td><td>{fmt_dur(r["duration_s"])}</td><td>{amount}</td><td>{state}</td></tr>')
        if len(recent) == 5:
            break
    history = '<p class="muted section">Your first cup will appear here after a pour.</p>'
    if recent:
        history = f"""<section class="section"><h2>Recent cups</h2><table><thead><tr><th>Poured</th>
        <th>Duration</th><th>Consumed</th><th>Status</th></tr></thead><tbody>{"".join(recent)}</tbody></table></section>"""
    if yesterday and yesterday["cups"]:
        noun = "cup" if yesterday["cups"] == 1 else "cups"
        history += f'<p class="section muted">Yesterday · {yesterday["cups"]} {noun} · {volume(yesterday["consumed_ml"])}</p>'
    identify = f'<a href="{url}identify">Flash LED</a>' if connected else ""
    foot = f'<footer class="foot"><a href="{url}settings">Mug settings</a>{identify}<a href="{url}diagnostics">Diagnostics ↗</a></footer>'
    demo = ""
    if status.get("simulation"):
        from simulator import SCENARIOS
        progress = status.get("replay")
        heading = "Sample data only" if progress is None else f"24-hour replay · {progress:.0%}"
        if status.get("reject_next"):
            heading += " · Next target will be rejected"
        if connected:
            led = html.escape(status.get("led") or "#ffffff")
            heading += f' <span title="Simulated LED" style="color:{led}">●</span>'
        buttons = "".join(f'<button data-href="{url}sim/{k}">{v}</button>' for k,v in SCENARIOS.items()
                          if connected or k in ("restore", "charge"))
        demo = f'<section class="section"><h2>{heading}</h2><div class="actions demo">{buttons}</div></section>'
    if chart or recent:
        history = f'<details class="section"><summary>Temperature &amp; recent cups</summary>{chart}{history}</details>'
    return panel_page(nav + hero + actions + demo + summary + history + foot, bool(demo))


def settings_panel(status, config):
    key = html.escape(status["key"])
    name = html.escape(status["label"])
    suffix = html.escape(status["address"][-6:])
    url = f"embermug://{key}/"
    units = "".join(f'<button aria-pressed="{str(config["temperature_unit"] == u).lower()}" '
                    f'data-href="{url}unit/{u}">°{u}</button>' for u in ("F","C"))
    controls = []
    for field, title in [
        ("notify_on_perfect", "Drink is ready"),
        ("notify_low_battery", f'Battery below {int(config["low_battery_percent"])}%'),
        ("notify_left_behind", f'Untouched for {int(config["notify_left_behind_min"])} min'),
        ("auto_schedule", "Apply schedule on refill"),
    ]:
        active = bool(config[field])
        controls.append(f'<button role="switch" aria-checked="{str(active).lower()}" '
                        f'data-href="{url}toggle/{field}">{title}<span>{"On" if active else "Off"}</span></button>')
    replace = "" if status.get("simulation") else f'<a href="{url}replace">Replace mug…</a>'
    capacity = status.get("capacity_ml", 414)
    source = status.get("capacity_source", "estimate")
    return panel_page(f"""
    <div class="row"><h2 class="identity">{name} <small>{suffix}</small></h2><a href="{url}select">Done</a></div>
    <section class="section"><div class="target"><h2>Temperature unit</h2></div>
    <div class="actions" aria-label="Temperature unit">{units}</div></section>
    <section class="section"><h2>Notifications</h2>{"".join(controls[:3])}</section>
    <section class="section"><h2>Temperature schedule</h2>{controls[3]}
    <p class="muted">Mug capacity · {capacity} ml ({source})</p>
    <div class="row section"><a href="{url}editor">Open Settings…</a></div></section>
    <footer class="foot"><a href="{url}rename">Display name…</a>{replace}<a href="{url}archive">Archive mug…</a></footer>""",status.get("simulation"))
