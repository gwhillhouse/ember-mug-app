from __future__ import annotations
from collections import deque
import time
from typing import Any, Optional

class TemperatureHistory:
    """Rolling in-memory samples plus an indexed SQLite history."""

    def __init__(self, hours: float, persistence) -> None:
        self.window = hours * 3600
        self.samples: deque[tuple[float, float, Optional[float], str]] = deque()  # (ts, current_c, target_c, state)
        self._battery: deque[tuple[float, float, bool]] = deque()
        self._trend = None
        self._battery_start = None
        self._ordered = True
        self._last_logged: Optional[tuple[Any, ...]] = None
        self.persistence = persistence
        self._load()

    def _load(self):
        for row in self.persistence.recent:
            self.samples.append((row["ts"], row["current_c"], row.get("target_c"), row.get("state", "")))
            if row.get("battery") is not None:
                self._add_battery(row["ts"], row["battery"], bool(row.get("on_base")))
        self._trend = self._battery_trend()
        self.persistence.recent = []

    def add(self, current_c: float, target_c: Optional[float], state: str, battery: Optional[float] = None, on_base: bool = False, level: Optional[int] = None, timestamp=None) -> None:
        now = time.time() if timestamp is None else timestamp
        key = (round(current_c, 1), round(target_c, 1) if target_c else None, state, battery, on_base, level)
        # Log at most once a minute unless something changed.
        if self.samples and now < self.samples[-1][0]:
            self._ordered = False
        elif self._last_logged == key and self.samples and now - self.samples[-1][0] < 60:
            return
        self._last_logged = key
        self.samples.append((now, current_c, target_c, state))
        if battery is not None:
            self._add_battery(now, battery, on_base)
        cutoff = now - self.window
        while self.samples and self.samples[0][0] < cutoff:
            self.samples.popleft()
        while self._battery and self._battery[0][0] < cutoff:
            if self._battery.popleft() is self._battery_start:
                self._battery_start = self._battery[0] if self._battery else None
        self._trend = self._battery_trend()
        row = {"ts": now, "current_c": current_c, "target_c": target_c, "state": state,
               "battery": battery, "on_base": on_base, "level": level}
        self.persistence.submit(self.persistence.tracker.sample, row)

    def _add_battery(self, ts, percent, on_base):
        sample = (ts, percent, on_base)
        if not self._battery or self._battery[-1][2] != on_base:
            self._battery_start = sample
        self._battery.append(sample)

    def battery_trend(self) -> Optional[dict[str, Any]]:
        # Never iterate the Bluetooth thread's deque from AppKit.
        trend = self._trend
        return trend.copy() if trend else None

    def _battery_trend(self):
        if len(self._battery) < 2:
            return None
        first_ts, first_pct, _ = self._battery_start
        latest_ts, latest_pct, on_base = self._battery[-1]
        minutes = (latest_ts - first_ts) / 60
        delta = latest_pct - first_pct
        rate = delta / (minutes / 60) if minutes >= 5 else None
        return {"on_base": on_base, "minutes": minutes, "rate_per_hour": rate, "delta": delta}

    def eta_seconds(self, current_c: float, target_c: float) -> Optional[float]:
        """Estimate seconds until target using the heating rate over the last few minutes."""
        now = time.time()
        recent = []
        for ts, temp, _, _ in reversed(self.samples):
            if now - ts <= 240:
                recent.append((ts, temp))
            elif self._ordered:
                break
        recent.reverse()
        if len(recent) < 3 or recent[-1][0] - recent[0][0] < 30:
            return None
        n = len(recent)
        mean_t = sum(ts for ts, _ in recent) / n
        mean_v = sum(v for _, v in recent) / n
        var = sum((ts - mean_t) ** 2 for ts, _ in recent)
        if var == 0:
            return None
        slope = sum((ts - mean_t) * (v - mean_v) for ts, v in recent) / var  # °C per second
        remaining = target_c - current_c
        if remaining <= 0 or slope <= 0.002:
            return None
        return remaining / slope


class CoasterWatch:
    """Count only continuous, observed time when charging is expected."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.last_ts = self.last_pct = self.since = None
        self.stalled = False

    def update(self, now, battery, empty):
        if not empty or not battery or not battery.on_charging_base or not 0 <= battery.percent < 95:
            self.reset()
            return False
        if (self.last_ts is None or not 0 <= now - self.last_ts <= 150
                or battery.percent > self.last_pct):
            self.since = now
            self.stalled = False
        self.last_ts, self.last_pct = now, battery.percent
        if not self.stalled and now - self.since >= 20 * 60:
            self.stalled = True
            return True
        return False
