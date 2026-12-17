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


def timed(fn, count):
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        value = fn()
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples), value


def run(old, source, root, count):
    for name in ("history.jsonl", "drinks.jsonl", "current-drink.json"):
        shutil.copyfile(source / name, root / name)
    current = json.loads((root / "current-drink.json").read_text())
    before = old.DrinkTracker(root / "drinks.jsonl", root / "before-current.json",
                              root / "before-daily.json", root / "history.jsonl")
    history = before.load_history()
    before.current = old.Drink(records=[old.Record.from_json(x) for x in current["records"]],
                               t0=current["poured_ts"], anchor_source=current["anchor"],
                               clock_base=int(current["poured_ts"]) if current["anchor"] == "clock" else None)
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

    def save(obj):
        obj.save_state()
        return [json.loads(p.read_text()) for p in (obj.current_path, obj.daily_path)]

    def compare(label, fn):
        a, x = timed(lambda: fn(before), count)
        b, y = timed(lambda: fn(after), count)
        assert x == y, (label, [k for p, q in zip(x, y) if isinstance(p, dict) for k in p if p[k] != q[k]])
        print(f"{label}: {a:.4f} -> {b:.4f} ms, {a/b:.2f}x, equivalent output")

    with patch.object(old, "datetime", Clock), patch.object(tracker, "datetime", Clock):
        assert save(before) == save(after)
        compare("Active menu pair", menu)
        compare("Checkpoint including JSON exports", save)
        before.current = after.current = None
        after.save_state()
        compare("Idle menu pair", menu)
    after.close()
    elapsed, reopened = timed(lambda: tracker.DrinkTracker(root), 1)
    print(f"Reopen {elapsed:.1f} ms")
    reopened.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--source", type=Path, default=tracker.SUPPORT_DIR)
    parser.add_argument("--runs", type=int, default=11)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("prior", args.baseline)
    prior = sys.modules["prior"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prior)
    with tempfile.TemporaryDirectory() as temp:
        run(prior, args.source, Path(temp), args.runs)
