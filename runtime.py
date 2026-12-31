"""Serialized persistence and burst coalescing for Bluetooth and AppKit."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from storage import append_captures
from tracker import DrinkTracker

log = logging.getLogger("ember-mug")


class RenderGate:
    def __init__(self, dispatch, render):
        self.dispatch, self.render = dispatch, render
        self.lock = threading.Lock()
        self.pending = False

    def request(self):
        with self.lock:
            if self.pending:
                return
            self.pending = True
        self.dispatch(self._flush)

    def _flush(self):
        with self.lock:
            self.pending = False
        self.render()


class Persistence:
    """One thread owns SQLite. Readers only access published drink snapshots."""
    def __init__(self, root, hours, refresh, capacity_ml=414):
        self.root = root
        self.refresh = refresh
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ember-store")
        self.tracker = self.executor.submit(DrinkTracker, root, capacity_ml=capacity_ml, panel_only=True).result()
        self.recent = self.executor.submit(self.tracker.store.samples, time.time() - hours * 3600).result()
        self.lock = threading.Lock()
        self.packets = []
        self.closed = False
        self.write_error = False

    def _run(self, fn, args, refresh):
        try:
            fn(*args)
            if refresh and not self.closed:
                self.refresh()
        except Exception:
            self.write_error = True
            log.exception("Background operation failed: %s", fn)

    def submit(self, fn, *args, refresh=False):
        with self.lock:
            if not self.closed:
                self.packets = []  # preserve ordering across samples and drink transitions
                self.executor.submit(self._run, fn, args, refresh)

    def packet(self, row):
        with self.lock:
            if self.closed:
                return
            if not self.packets:
                self.executor.submit(self._run, self._batch, (self.packets,), True)
            self.packets.append(row)

    def _batch(self, batch):
        with self.lock:
            if batch is self.packets:
                self.packets = []
        try:
            append_captures(self.root / "stats-capture.jsonl", batch)
        except OSError:
            self.write_error = True
            log.exception("Capture write failed")
        changed = False
        for row in batch:
            records = self.tracker.feed_packet(bytes.fromhex(row["hex"]), row["ts"], save=False)
            changed |= bool(records)
        if changed:
            self.tracker.save_state()

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self.executor.submit(self.tracker.close)
        self.executor.shutdown()
