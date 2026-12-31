"""Compare a trusted 2.3.1 checkout and this tree in separate processes on a copied backup."""
import argparse
import hashlib
import json
import shutil
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def measure(checkout, source, runs, stamp):
    # PyObjC classes can only be registered once in each process.
    sys.path[0] = str(checkout.resolve())
    import storage
    import tracker
    from runtime import Persistence
    from simulator import simulated_profiles
    from test_multiple import MultiTests

    data = {}

    def bench(name, fn, iterations=1):
        fn()  # warm imports and caches
        times = []
        for _ in range(runs):
            start = time.perf_counter_ns()
            for _ in range(iterations):
                fn()
            times.append((time.perf_counter_ns() - start) / (iterations * 1e6))
        data[name] = statistics.median(times)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(stamp, tz)

    # Use the same headless menu fixture as the simulator tests. No Bluetooth.
    case = MultiTests()
    case.setUp()
    try:
        case.registry = simulated_profiles(case.root)
        for name in ("history.jsonl", "drinks.jsonl", "current-drink.json"):
            if (source / name).is_file():
                shutil.copyfile(source / name, case.root / name)
        app = case.host()
        for mug in app.controllers.values():
            mug.data = mug.sim.data
            mug.connected = True
        primary = app.controllers["primary"]
        worker = primary.persistence
        t = primary.tracker
        history = worker.executor.submit(t.load_history).result()
        packets = list(storage.capture_rows(source / "stats-capture.jsonl"))
        if not history or not packets:
            raise ValueError("Expected readings and a packet capture in the legacy backup.")

        def freeze_drink():
            t.virtual_time = stamp
            if t.current:
                t._publish(t._active_row())

        worker.executor.submit(freeze_drink).result()

        def changing_panel():
            primary.data.current_temp = 51 if primary.data.current_temp != 51 else 52
            return app.panel_html()

        def open_history():
            Persistence(case.root, 12, lambda: None).close()

        def briefing():
            log = tracker.DrinkTracker(case.root, **brief_options)
            try:
                return log.briefing()
            finally:
                log.close()

        def replay():
            return tracker.drinks_from_capture(packets, history)

        brief_options = {"since": stamp - 7 * 86400} if hasattr(t, "report_rows") else {}
        bench("History worker open + close", open_history)
        bench("Five mugs, changing reading", changing_panel, 10)
        bench("Five mugs, unchanged", app.panel_html, 10)
        bench("Briefing including database open", briefing)
        bench("Full packet replay", replay)
        # Freeze time only for equality checks, never during the timed runs.
        with patch.object(tracker, "datetime", Clock), patch.object(time, "time", return_value=stamp):
            primary.data.current_temp = 51
            first = app.panel_html()
            primary.data.current_temp = 52
            second = app.panel_html()
            if first == second or second != app.panel_html():
                raise AssertionError("Panel did not track the current reading")
            full = worker.executor.submit(getattr(t, "report_rows", t.all_rows)).result()
            rebuilt = replay()
            outputs = {"panel": digest([first, second]), "briefing": digest(briefing()),
                       "log": digest(full), "replay": digest(rebuilt)}
        return dict(ms=data, outputs=outputs, counts=[len(history), len(packets), len(full), len(rebuilt)])
    finally:
        case.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Legacy backup folder")
    parser.add_argument("--baseline", required=True, type=Path, help="Trusted 2.3.1 source directory")
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--worker", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.worker is not None:
        print(json.dumps(measure(args.baseline, args.source, args.runs, args.worker)))
        return
    stamp = str(time.time())

    def run(directory):
        cmd = [sys.executable, "-B", __file__, "--baseline", str(directory), "--source", str(args.source),
               "--runs", str(args.runs), "--worker", stamp]
        return json.loads(subprocess.check_output(cmd, text=True))

    before = run(args.baseline)
    after = run(Path(__file__).parent)
    for name, ref in before["outputs"].items():
        if after["outputs"][name] != ref:
            raise AssertionError(f"Different {name} output")
    print("Identical panels, briefing, full log and replay.")
    print("Readings, packets, log rows, replay rows:", *after["counts"])
    for name, old in before["ms"].items():
        new = after["ms"][name]
        print(f"{name:34} {old:9.3f} -> {new:9.3f} ms  {old/new:5.2f}x")


if __name__ == "__main__":
    main()
