import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from dashboard import render_html, render_panel_html
from runtime import Persistence, RenderGate
from scheduler import schedule_rule_for
from storage import Store, enqueue, commands, append_capture, capture_rows
from tracker import DrinkTracker, drinks_from_capture


def packet(ts, kind=5, sub=2):
    body = bytes([0, kind, sub]) + int(ts).to_bytes(4, "big") + b"\x00"
    return {"ts": ts, "hex": (bytes([1, 0, len(body)]) + body).hex()}


class RuntimeTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_rollback_and_retry(self):
        path = self.root / "history.jsonl"
        path.write_text('{"ts":1}\nbroken\n')
        with self.assertRaises(ValueError):
            Store(self.root)
        path.write_text('{"ts":1}\n')
        for _ in range(2):
            store = Store(self.root)
            self.assertEqual(store.samples(), [{"ts": 1}])
            self.assertEqual(store.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            store.close()
        self.assertEqual(path.read_text(), '{"ts":1}\n')

    def test_checkpoint_and_restart(self):
        now = int(time.time()) - 120
        t = DrinkTracker(self.root)
        t.mark_pour(now)
        t.sample(dict(ts=now, level=30, current_c=60))
        t.sample(dict(ts=now+80, level=15, current_c=59, state="TARGET_TEMPERATURE"))
        t.save_state()
        self.assertEqual(t.all_rows()[0]["consumed_ml"], 207)
        t.close()
        t = DrinkTracker(self.root)
        self.assertEqual(t.current.t0, now)
        self.assertEqual(t.all_rows()[0]["reached_target_after_s"], 80)
        t.mark_empty(now + 110)
        t.close()
        t = DrinkTracker(self.root)
        self.assertIsNone(t.current)
        self.assertEqual(len(t.rows), 1)
        self.assertFalse(t.rows[0]["in_progress"])
        self.assertIn("<html", render_html(t.rows, t.daily_summary()))
        self.assertIn("<html", render_panel_html(t.rows, t.daily_summary(), {"connected": False}))
        t.close()

    def test_delayed_filling_keeps_one_pour_across_restarts(self):
        start = int(time.time()) - 900
        for clock, stamp in (("relative", 3), ("absolute", start + 3)):
            with self.subTest(clock=clock):
                root = self.root / clock
                t = DrinkTracker(root)
                t.mark_pour(start)
                t.sample(dict(ts=start, level=30, current_c=60))
                t.close()

                t = DrinkTracker(root)
                t.feed_packet(bytes.fromhex(packet(stamp)["hex"]), start + 20)
                self.assertEqual(len(t.all_rows()), 1)
                t.mark_empty(start + 600)
                t.close()

                t = DrinkTracker(root)
                self.addCleanup(t.close)
                row, = t.all_rows()
                self.assertEqual((row["anchor"], row["poured_ts"]), ("app", start))
                self.assertEqual(row["start_level"], 30)
                self.assertEqual(len(row["records"]), 1)
                self.assertFalse(row["in_progress"])

    def test_filling_before_app_and_next_pour(self):
        start = int(time.time()) - 900
        t = DrinkTracker(self.root)
        self.addCleanup(t.close)
        t.feed_packet(bytes.fromhex(packet(start + 2)["hex"]), start + 15)
        t.mark_pour(start)
        self.assertEqual(t.current.t0, start)
        t.feed_packet(bytes.fromhex(packet(start + 600)["hex"]), start + 615)
        self.assertEqual([r["poured_ts"] for r in t.all_rows()], [start, start + 600])

    def test_unconfirmed_pour_does_not_absorb_a_later_refill(self):
        start = int(time.time()) - 900
        t = DrinkTracker(self.root)
        self.addCleanup(t.close)
        t.mark_pour(start)
        t.feed_packet(bytes.fromhex(packet(start + 600)["hex"]), start + 615)
        self.assertEqual([r["poured_ts"] for r in t.all_rows()], [start, start + 600])

    def test_no_disk_reads_on_render(self):
        t = DrinkTracker(self.root)
        t.mark_pour(time.time())
        with patch.object(t.store, "samples", side_effect=AssertionError):
            t.today_line()
            t.daily_summary()
            t.save_state()
        t.close()

    def test_concurrent_writers_and_expiry(self):
        enqueue(self.root, {"cmd": "stale"})
        path = next((self.root / "commands").glob("*.json"))
        os.utime(path, (0, 0))
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda i: enqueue(self.root, {"cmd": str(i)}), range(50)))
        with self.assertLogs("ember-mug", level="WARNING"):
            result = list(commands(self.root)) + list(commands(self.root))
        self.assertCountEqual([r["cmd"] for r in result], [str(i) for i in range(50)])
        self.assertEqual(list(commands(self.root)), [])

    def test_fifo_and_legacy(self):
        (self.root / "command.json").write_text('{"cmd":"first"}')
        for cmd in ["second", "third"]:
            enqueue(self.root, {"cmd": cmd})
        self.assertEqual([c["cmd"] for c in commands(self.root)], ["first", "second", "third"])

    def test_rotation(self):
        path = self.root / "capture"
        for n in range(7):
            append_capture(path, {"i": n}, limit=1)
        self.assertEqual([r["i"] for r in capture_rows(path)], [3, 4, 5, 6])

    def test_schedule(self):
        rule = {"start":"22:00", "end":"06:00", "temp_f":135}
        cfg = {"schedule":[rule]}
        for hour, active in [(22, True), (2, True), (6, False), (12, False)]:
            self.assertEqual(schedule_rule_for(cfg, datetime(2026, 12, 1, hour)), rule if active else None)

    def test_coalescing(self):
        pending, calls = [], []
        gate = RenderGate(pending.append, lambda: calls.append(True))
        for i in range(100):
            gate.request()
        self.assertEqual(len(pending), 1)
        pending.pop()()
        gate.request()
        pending.pop()()
        self.assertEqual(len(calls), 2)

    def test_worker_flush_and_replay(self):
        ts = int(time.time()) - 900
        packets = [packet(ts), packet(ts+120, 5, 6), packet(ts+600)]
        worker = Persistence(self.root, 12, lambda: None)
        for row in packets:
            worker.packet(row)
        worker.close()
        recovered = DrinkTracker(self.root)
        replay = drinks_from_capture(packets, [])
        self.assertEqual([r["id"] for r in replay], [r["id"] for r in recovered.all_rows()])
        self.assertEqual(recovered.current.clock_base, ts+600)
        self.assertEqual(len(recovered.rows), 1)
        recovered.close()

    def test_day_window_matches_unsorted_input(self):
        t = DrinkTracker(self.root)
        self.addCleanup(t.close)
        day = datetime(2026, 12, 1)
        midnight = day.timestamp()
        for ts in (midnight - 1, midnight, midnight + 86399, midnight + 86400):
            t.mark_pour(ts)
            t.sample(dict(ts=ts, level=30, current_c=60))
            t.mark_empty(ts + 1)
        summary = t.daily_summary(day)
        self.assertEqual(summary["cups"], 2)
        reverse = t.daily_summary(day, rows=list(reversed(t.all_rows())))
        self.assertCountEqual(summary["drinks"], reverse["drinks"])

    def test_shutdown_during_bluetooth_wait(self):
        import asyncio
        import threading
        from mug_ble import BluetoothSession, Phase

        ready = threading.Event()
        cleaned = threading.Event()

        class Session(BluetoothSession):
            async def _ble_main(self):
                try:
                    ready.set()
                    await asyncio.Event().wait()
                finally:
                    cleaned.set()

        session = Session()
        session._stop = threading.Event()
        thread = threading.Thread(target=session._run_ble_thread, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(2))
        session.stop_bluetooth()
        thread.join(2)
        self.assertTrue(cleaned.is_set())
        self.assertFalse(thread.is_alive())
        self.assertIsNone(session.loop)
        self.assertEqual(session.phase, Phase.STOPPED)
        session.stop_bluetooth()

    def test_sample_order_and_inclusive_bounds(self):
        t = DrinkTracker(self.root)
        self.addCleanup(t.close)
        ts = int(time.time()) - 180
        t.mark_pour(ts)
        for dt in (121, 120, -61, -60, 0, 120):
            t.sample(dict(ts=ts+dt, level=20, current_c=60))
        t.mark_empty(ts+120)
        self.assertEqual([p[0] for p in t.rows[0]["app_temps"]], [-60, 0, 120, 120])
