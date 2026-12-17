from __future__ import annotations
import argparse
import json
import subprocess
import sys
import time
from settings import (APP_NAME, __version__, SUPPORT_DIR, STATS_CAPTURE_PATH, SCRIPT_DIR,
                      LED_BY_NAME, read_status_file, load_config, f_to_c)
from storage import enqueue, capture_rows


def write_command(command):
    enqueue(SUPPORT_DIR, command)


def show_stats_capture() -> int:
    """Print what we've captured from fc540013 so far, with the mug's state at each packet."""
    try:
        rows = list(capture_rows(STATS_CAPTURE_PATH))
    except OSError:
        print(f"No capture yet ({STATS_CAPTURE_PATH}). Leave the app running while you use the mug.")
        return 1
    if not rows:
        print("Capture file is empty so far.")
        return 1
    print(f"{len(rows)} packets captured since {rows[0]['at']}\n")
    print(f"{'time':19} {'len':>3}  {'hex':<60} {'state':10} {'temp':>6} {'lvl':>3} {'bat':>4} base")
    for r in rows[-200:]:
        temp = f"{r['current_c']:.1f}" if r.get("current_c") is not None else "-"
        print(f"{r['at']:19} {r['len']:>3}  {r['hex']:<60} {str(r.get('state')):10} {temp:>6} {str(r.get('level')):>3} {str(r.get('battery')):>4} {r.get('on_base')}")
    lengths: dict[int, int] = {}
    first_bytes: dict[str, int] = {}
    for r in rows:
        lengths[r["len"]] = lengths.get(r["len"], 0) + 1
        first_bytes[r["hex"][:2]] = first_bytes.get(r["hex"][:2], 0) + 1
    print(f"\nPacket lengths: {lengths}")
    print(f"First byte histogram: {first_bytes}")
    return 0


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Ember Mug menu bar app / CLI")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--status", action="store_true", help="print the running app's latest status as JSON")
    parser.add_argument("--brief", action="store_true", help="with --status: one line of text instead of JSON")
    parser.add_argument("--set-temp", metavar="TEMP", help="set target temperature (uses the app's unit, e.g. 140 or 140F / 60C)")
    parser.add_argument("--heating-off", action="store_true", help="turn heating off (target 0)")
    parser.add_argument("--led", metavar="COLOUR", help="LED colour: a name (red, blue, white…) or #rrggbb")
    parser.add_argument("--refresh", action="store_true", help="ask the app to re-read everything now")
    parser.add_argument("--setup", action="store_true", help="open the setup window in the running app")
    parser.add_argument("--panel", action="store_true", help="open the instrument panel (the popover) in the running app")
    parser.add_argument("--handoff", nargs="?", const=30, type=float, metavar="MINUTES", help="release the mug so your phone can connect (default 30 min)")
    parser.add_argument("--takeback", action="store_true", help="end a hand-off and reconnect now")
    parser.add_argument("--dump-gatt", action="store_true", help="read every Bluetooth characteristic on the mug into gatt.json (for the curious)")
    parser.add_argument("--stats", action="store_true", help="show the captured packets from the undocumented statistics characteristic")
    parser.add_argument("--stats-resync", action="store_true", help="unsubscribe/resubscribe to the statistics characteristic (triggers the mug's log flush)")
    parser.add_argument("--probe", metavar="OP", help=argparse.SUPPRESS)  # research: set-clock | read:0006 | reg:N
    parser.add_argument("--drink-report", action="store_true", help="decode the captured drink log into an HTML report and open it")
    args = parser.parse_args(argv)

    if args.stats:
        return show_stats_capture()
    if args.drink_report:
        sys.path.insert(0, str(SCRIPT_DIR))
        import drinklog  # noqa: PLC0415

        out = SUPPORT_DIR / "drink-log.html"
        rc = drinklog.main(["--html", str(out)] + ([] if load_config()["temperature_unit"] == "F" else ["--celsius"]))
        if rc == 0:
            subprocess.Popen(["open", str(out)])
        return rc

    if not any([args.status, args.set_temp, args.heating_off, args.led, args.refresh, args.setup, args.panel, args.handoff is not None, args.takeback, args.dump_gatt, args.stats_resync, args.probe]):
        from menu import run_app
        run_app()
        return 0

    status = read_status_file()
    if status is None:
        print("Ember Mug app is not running (no status file). Launch it first.", file=sys.stderr)
        return 2
    age = time.time() - float(status.get("updated_ts", 0))
    if age > 300:
        print(f"Warning: status is {age / 60:.0f} min old — is the app still running?", file=sys.stderr)

    if args.status:
        if args.brief:
            if not status.get("connected"):
                print(f"Mug: {status.get('status', 'not connected')}")
            else:
                unit = status.get("unit", "F")
                cur = status["current_f"] if unit == "F" else status["current_c"]
                tgt = status["target_f"] if unit == "F" else status["target_c"]
                eta = f", ready in ~{round(status['eta_seconds'] / 60)} min" if status.get("eta_seconds") else ""
                charging = " (charging)" if status.get("charging") else ""
                battery = status.get("battery_percent")
                trend = status.get("battery_trend") or {}
                rate = trend.get("rate_per_hour")
                rate_text = f" {rate:+.0f}%/h" if rate else ""
                battery_text = f" · battery {battery:.0f}%{charging}{rate_text}" if battery is not None else ""
                print(f"{cur:g}°{unit} → {tgt:g}°{unit} · {status.get('liquid_state_label')}{eta}{battery_text}")
        else:
            print(json.dumps(status, indent=2))
        return 0 if status.get("connected") else 1

    if args.handoff is not None:
        write_command({"cmd": "handoff", "seconds": args.handoff * 60})
        print(f"Handing the mug off to your phone for {args.handoff:g} min")
        return 0
    if args.takeback:
        write_command({"cmd": "takeback"})
        print("Taking the mug back")
        return 0
    if args.setup:
        write_command({"cmd": "setup"})
        print("Requested setup window")
        return 0
    if args.panel:
        write_command({"cmd": "panel"})
        print("Opening the instrument panel")
        return 0

    if not status.get("connected"):
        print(f"Mug is not connected right now ({status.get('status')}).", file=sys.stderr)
        return 1

    config = load_config()
    if args.set_temp:
        raw = args.set_temp.strip().upper().replace("°", "")
        unit = config["temperature_unit"]
        if raw.endswith("F") or raw.endswith("C"):
            unit, raw = raw[-1], raw[:-1]
        value = float(raw)
        temp_c = f_to_c(value) if unit == "F" else value
        write_command({"cmd": "set_temp", "temp_c": temp_c})
        print(f"Requested target {value:g}°{unit}")
    if args.heating_off:
        write_command({"cmd": "set_temp", "temp_c": 0})
        print("Requested heating off")
    if args.led:
        raw = args.led.strip().lower()
        if raw in ("off", "default"):
            raw = "white"
        if raw.startswith("#") and len(raw) == 7:
            rgb = tuple(int(raw[i : i + 2], 16) for i in (1, 3, 5))
        elif raw in LED_BY_NAME:
            rgb = LED_BY_NAME[raw]
        else:
            print(f"Unknown colour {args.led!r}. Use one of {', '.join(LED_BY_NAME)} or #rrggbb.", file=sys.stderr)
            return 2
        write_command({"cmd": "led", "rgb": list(rgb)})
        print(f"Requested LED {raw}")
    if args.refresh:
        write_command({"cmd": "refresh"})
        print("Requested refresh")
    if args.probe:
        op, _, arg = args.probe.partition(":")
        if op == "set-clock":
            write_command({"cmd": "probe", "op": "set_clock"})
        elif op == "read":
            write_command({"cmd": "probe", "op": "read", "char": arg})
        elif op == "reg":
            write_command({"cmd": "probe", "op": "register", "addr": int(arg)})
        else:
            print(f"unknown probe {args.probe}", file=sys.stderr)
            return 2
        print(f"Probe queued: {args.probe} (see the log)")
        return 0
    if args.stats_resync:
        write_command({"cmd": "stats_resync"})
        print("Requested statistics re-subscribe")
    if args.dump_gatt:
        write_command({"cmd": "dump_gatt"})
        print(f"Requested GATT dump → {SUPPORT_DIR / 'gatt.json'} (takes a few seconds)")
    return 0
