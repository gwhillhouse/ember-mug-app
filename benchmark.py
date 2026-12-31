"""Compare with a trusted prior drinklog.py on isolated copies of a saved data set."""
import argparse
import importlib.util
import json
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import tracker
from storage import capture_rows


def timed(fn, count):
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        value = fn()
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples), value


def run(old, source, root, count, replay=0):
    for name in ("history.jsonl", "drinks.jsonl", "current-drink.json"):
        shutil.copyfile(source / name, root / name)
    current = json.loads((root / "current-drink.json").read_text())
    before = old.DrinkTracker(root / "drinks.jsonl", root / "before-current.json",
                              root / "before-daily.json", root / "history.jsonl")
    history = before.load_history()
    before.current = old.Drink(records=[old.Record.from_json(x) for x in current["records"]],
                               t0=current["poured_ts"], anchor_source=current["anchor"],
                               clock_base=int(current["poured_ts"]) if current["anchor"] == "clock" else None)
    # The old tracker classified bursts from *packets*, including split records
    # and end markers. Decoded record times alone can flip a saved burst flag.
    packets = list(capture_rows(source / "stats-capture.jsonl"))
    if packets:
        last = packets[-1]["ts"]
        before.arrivals = sorted(p["ts"] for p in packets if last - p["ts"] <= 600)
    else:
        before.arrivals = sorted(r.arrived for r in before.current.records)
    elapsed, after = timed(lambda: tracker.DrinkTracker(root), 1)
    print(f"Import + startup {elapsed:.1f} ms, {len(history)} samples, {len(before.rows)} drinks")
    assert after.store.db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert sorted(after.rows, key=lambda r: r["id"]) == sorted(before.rows, key=lambda r: r["id"])
    assert sorted(history, key=lambda x: x["ts"]) == after.load_history()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(history[-1]["ts"], tz)

    def menu(obj):
        return obj.today_line(), obj.daily_summary()

    def exports(obj):
        return [json.loads(p.read_text()) for p in (obj.current_path, obj.daily_path)]

    def compare(label, fn, check=None):
        a, x = timed(lambda: fn(before), count)
        b, y = timed(lambda: fn(after), count)
        if check:
            x, y = check(before), check(after)
        assert x == y, (label, [k for p, q in zip(x, y) if isinstance(p, dict) for k in p if p[k] != q[k]])
        print(f"{label}: {a:.4f} -> {b:.4f} ms, {a/b:.2f}x, equivalent output")

    with patch.object(old, "datetime", Clock), patch.object(tracker, "datetime", Clock), \
            patch.object(tracker.time, "time", return_value=history[-1]["ts"]):
        before.save_state()
        after.save_state()
        assert exports(before) == exports(after)
        compare("Active menu pair", menu)
        compare("Checkpoint including JSON exports", lambda obj: obj.save_state(), exports)
        before.current = after.current = None
        after.save_state()
        compare("Idle menu pair", menu)
    after.close()
    elapsed, reopened = timed(lambda: tracker.DrinkTracker(root), 1)
    print(f"Reopen {elapsed:.1f} ms")
    reopened.close()
    if replay:
        if not packets:
            raise ValueError("Replay requires a nonempty stats-capture.jsonl")
        with patch.object(old, "datetime", Clock), patch.object(tracker, "datetime", Clock), \
                patch.object(tracker.time, "time", return_value=history[-1]["ts"]):
            a, baseline = timed(lambda: old.drinks_from_capture(packets, history), replay)
            b, result = timed(lambda: tracker.drinks_from_capture(packets, history), replay)
        assert baseline == result, "Capture replay changed drink data"
        print(f"Replay {len(packets)} packets, {len(result)} identical drinks: "
              f"{a:.1f} -> {b:.1f} ms, {a/b:.2f}x")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--source", type=Path, default=tracker.SUPPORT_DIR)
    parser.add_argument("--runs", type=int, default=11)
    parser.add_argument("--replay", type=int, default=0, help="number of full packet replays per version")
    args = parser.parse_args()
    if args.runs < 1 or args.replay < 0:
        parser.error("use positive --runs and nonnegative --replay")
    spec = importlib.util.spec_from_file_location("prior", args.baseline)
    prior = sys.modules["prior"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prior)
    with tempfile.TemporaryDirectory() as temp:
        run(prior, args.source, Path(temp), args.runs, args.replay)
