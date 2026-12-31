"""Output and workload checks for the fast paths. Avoid timing assertions in CI."""
import json
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from history import TemperatureHistory
from runtime import Persistence
from storage import append_captures, capture_rows
from tracker import Drink, DrinkTracker, Record, reassemble_rows


class PerformanceTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_sparse_cups_and_complete_export(self):
        day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        full = DrinkTracker(self.root)
        self.addCleanup(full.close)
        for i in range(16):
            ts = day - (30 - i) * 86400
            full.mark_pour(ts)
            full.sample(dict(ts=ts, level=28 if i % 2 == 0 else 0, current_c=60))
            full.mark_empty(ts + 60)
        full.mark_pour(day)
        full.sample(dict(ts=day, level=30, current_c=60))
        full.save_state()
        panel = DrinkTracker(self.root, panel_only=True)
        self.addCleanup(panel.close)
        self.assertEqual(panel.rows[-1]["id"], full.rows[-1]["id"])  # last rinse
        self.assertEqual([r["id"] for r in panel.rows if r["is_cup"]],
                         [r["id"] for r in full.rows if r["is_cup"]][-5:])
        self.assertLess(len(panel.rows), len(full.rows))
        self.assertEqual(panel.daily_summary()["cups"], 1)
        self.assertEqual([r["id"] for r in panel.report_rows()], [r["id"] for r in full.all_rows()])
        panel.mark_empty(day + 90)
        self.assertEqual(len(panel.report_rows()), 17)
        self.assertFalse(panel.report_rows()[-1]["in_progress"])

    def test_briefing_cutoff_inclusive_and_undated(self):
        now = datetime(2026, 6, 15, 12)
        cutoff = now.timestamp() - 7 * 86400
        full = DrinkTracker(self.root)
        self.addCleanup(full.close)
        for ts in [cutoff - 1, cutoff, cutoff + 1, now.timestamp() - 86400, now.timestamp()]:
            full.mark_pour(ts)
            full.sample(dict(ts=ts, level=22, current_c=56))
            full.mark_empty(ts + 20)
        recent = DrinkTracker(self.root, since=cutoff)
        self.addCleanup(recent.close)
        with patch("tracker.datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            self.assertEqual(recent.briefing(), full.briefing())
            self.assertEqual(recent.briefing()["week_cups"], 4)
            self.assertEqual(full.briefing(rows=[{"is_cup": True, "poured_ts": None}])["week_cups"], 0)

    def test_max_timestamp_restored_then_out_of_order(self):
        drink = Drink([Record(5, 2, ts, b"", 1) for ts in (60, 88, 12)])
        self.assertEqual(drink.last_t, 88)
        drink.add(Record(5, 6, 10, b"", 2))
        self.assertEqual(drink.last_t, 88)
        drink.add(Record(5, 6, 123, b"", 2))
        self.assertEqual(drink.last_t, 123)

    def test_standalone_decoder_counts_packet_markers_for_bursts(self):
        raw = "01 00 08 00 05 02 00 00 00 00 00"
        packets = [{"ts": t, "hex": raw if t in (3, 15) else "05"} for t in [0, 3, 5, 6, 15]]
        self.assertEqual([r.burst for r in reassemble_rows(packets)], [True, False])

    def test_sorted_arrivals_cutoff_and_duplicate_times(self):
        t = DrinkTracker(self.root)
        self.addCleanup(t.close)
        for ts in [100, 102, 101, 101, 701]:
            t.feed_packet(b"\x05", ts, save=False)
        self.assertEqual(t.arrivals, [101, 101, 102, 701])

    def test_buffered_rotation_matches_single_appends(self):
        rows = [{"i": i, "text": "à" * (i % 3)} for i in range(100)]
        path = self.root / "capture"
        append_captures(path, rows[:4], limit=99)
        append_captures(path, rows[4:], limit=99)
        files = [b""]
        for row in rows:
            if len(files[-1]) >= 99:
                files.append(b"")
            files[-1] += (json.dumps(row) + "\n").encode()
        for i, expected in enumerate(reversed(files[-4:])):
            file = Path(f"{path}.{i}") if i else path
            self.assertEqual(file.read_bytes(), expected)
        self.assertEqual(list(capture_rows(path))[-1], rows[-1])

    def test_capture_failure_preserves_drink_tracking(self):
        worker = Persistence(self.root, 12, lambda: None)
        self.addCleanup(worker.close)
        with patch("runtime.append_captures", side_effect=OSError("full")), self.assertLogs("ember-mug"):
            worker.packet({"ts": 3600, "hex": "01 00 08 00 05 02 00 00 00 00 00"})
            worker.executor.submit(lambda: None).result(timeout=5)
        self.assertTrue(worker.write_error)
        self.assertEqual(len(worker.tracker.all_rows()), 1)

    def test_trend_switch_expiry_and_copy(self):
        sink = Mock(recent=[])
        hist = TemperatureHistory(1, sink)
        def add(t, pct, base):
            hist.add(59, 60, "HEATING", pct, base, timestamp=t)
            return hist.battery_trend()
        self.assertIsNone(add(0, 80, False))
        self.assertEqual(add(600, 70, False)["rate_per_hour"], -60)
        self.assertIsNone(add(601, 70, True)["rate_per_hour"])
        trend = add(1201, 80, True)
        self.assertEqual(trend["rate_per_hour"], 60)
        trend.clear()
        self.assertEqual(hist.battery_trend()["minutes"], 10)
        self.assertEqual(add(4202, 90, True)["delta"], 10)
        self.assertIsNone(add(8000, 100, True))

    def test_eta_four_minute_window_and_clock_jump(self):
        recent = [dict(ts=ts, current_c=c) for ts, c in [(759, 91), (760, 50), (880, 52), (1000, 54)]]
        hist = TemperatureHistory(1, SimpleNamespace(recent=recent, tracker=Mock(), submit=Mock()))
        with patch("history.time.time", return_value=1000):
            self.assertAlmostEqual(hist.eta_seconds(54, 56), 120)
            hist.add(2, 60, "HEATING", timestamp=500)
            hist.add(54, 60, "HEATING", timestamp=1000)
            self.assertAlmostEqual(hist.eta_seconds(54, 56), 120)
