#!/usr/bin/env python3
"""
Decode the Ember mug's on-device drink log (statistics characteristic fc540013),
track drinks live inside the menu bar app, and render the drink-log page.

    python drinklog.py                  # summary of SQLite (+ the drink in progress)
    python drinklog.py --json           # same, machine-readable
    python drinklog.py --html out.html  # the drink-log page
    python drinklog.py --from-capture   # ignore SQLite; rebuild everything from the raw capture

Two data sources feed each drink:
  * the mug's own log (pour, targets, set-downs, a level/temperature sample every 10 min,
    a battery snapshot) — survives the Mac being away, arrives as a backlog on connect;
  * the app's own readings (SQLite) — second-level detail while connected.
Format reference: docs/statistics-stream.md. No GUI dependencies.
"""

from __future__ import annotations
import argparse
import json
import sys
import time
from contextlib import closing
from pathlib import Path
from tracker import DrinkTracker, drinks_from_capture
from profiles import Profiles
from dashboard import render_html, fmt_dur
from storage import capture_rows

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Ember drink log")
    parser.add_argument("--json", action="store_true", help="print drinks as JSON")
    parser.add_argument("--html", metavar="FILE", help="write the drink-log page")
    parser.add_argument("--celsius", action="store_true", help="report in °C instead of °F")
    parser.add_argument("--briefing", action="store_true", help="print yesterday's and today's one-line summaries (add --json for the data)")
    parser.add_argument("--from-capture", action="store_true", help="rebuild from the raw capture instead of SQLite")
    parser.add_argument("--capture")
    parser.add_argument("--mug", help="Mug ID or unique display name")
    args = parser.parse_args(argv)

    profiles = Profiles()
    try:
        profile = profiles.resolve(args.mug, include_archived=True) if args.mug or profiles.items or profiles.archived else None
    except ValueError as exc:
        parser.error(str(exc))
    root = profile.root if profile else profiles.root
    if profile and profile.config["temperature_unit"] == "C":
        args.celsius = True
    # The briefing never needs more than the last week of completed cups.
    since = time.time() - 7 * 86400 if args.briefing and not args.from_capture else None
    packets = 0
    with closing(DrinkTracker(root, capacity_ml=profile.capacity if profile else 414, since=since)) as tracker:
        if args.from_capture:
            try:
                cap_rows = list(capture_rows(Path(args.capture) if args.capture else root / "stats-capture.jsonl"))
            except (OSError, ValueError) as exc:
                print(f"Cannot read capture: {exc}", file=sys.stderr)
                return 2
            rows = drinks_from_capture(cap_rows, tracker.load_history(), capacity_ml=tracker.capacity_ml)
            packets = len(cap_rows)
        else:
            rows = tracker.all_rows()

    if args.briefing:
        b = tracker.briefing(use_f=not args.celsius, rows=rows)
        if args.json:
            print(json.dumps(b, indent=2, default=str))
        else:
            print(b["yesterday_line"])
            print(b["today_line"])
        return 0
    daily = tracker.daily_summary(rows=rows)
    if args.html:
        mug = None
        try:
            with open(root / "status.json") as f:
                st = json.load(f)
            mug = {k: st.get(k) for k in ("name", "model", "firmware", "serial")}
        except (OSError, json.JSONDecodeError):
            pass
        if profile:
            mug = dict(mug or {}, name=profile.label)
        Path(args.html).write_text(render_html(rows, daily, use_f=not args.celsius, capture_packets=packets, mug=mug))
        print(f"Wrote {args.html} ({len(rows)} drinks)")
        return 0
    if args.json:
        print(json.dumps({"daily": daily, "drinks": [{k: v for k, v in r.items() if k not in ('records', 'app_temps', 'app_levels')} for r in rows]}, indent=2, default=str))
        return 0
    print(tracker.today_line(use_f=not args.celsius, summary=daily))
    for r in rows:
        print(f"  {r['poured_at'] or r['id']:>20}  {fmt_dur(r['duration_s']):>8}  level {r['start_level']}→{r['end_level']}  {r['consumed_ml'] or '—'} ml  ready {fmt_dur(r['reached_target_after_s'])}  {'cup' if r['is_cup'] else 'rinse'}{' · in progress' if r['in_progress'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
