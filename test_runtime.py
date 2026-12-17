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

    def test_headless_menu(self):
        from contextlib import ExitStack
        import menu
        with ExitStack() as stack:
            for obj, key, value in [
                (menu, "SUPPORT_DIR", self.root),
                (menu, "STATUS_PATH", self.root / "status.json"),
                (menu.rumps.App, "__init__", lambda *a, **kw: None),
                (menu.rumps.App, "title", ""),
                (menu.rumps.App, "menu", None),
                (menu.EmberMenuBar, "_run_ble_thread", lambda self: None),
            ]:
                stack.enter_context(patch.object(obj, key, value))
            stack.enter_context(patch.object(menu.rumps, "MenuItem"))
            stack.enter_context(patch.object(menu.rumps, "Timer"))
            app = menu.EmberMenuBar()
            try:
                self.assertIn("<html", app.panel_html())
                self.assertEqual(app._status_snapshot()["phase"], "starting")
            finally:
                app.persistence.close()
            self.assertFalse(json.loads((self.root / "status.json").read_text())["connected"])
