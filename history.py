from __future__ import annotations
from collections import deque
import time
from typing import Any, Optional

class TemperatureHistory:
    """Rolling in-memory samples plus an indexed SQLite history."""

    def __init__(self, hours: float, persistence) -> None:
        self.window = hours * 3600
        self.samples: deque[tuple[float, float, Optional[float], str]] = deque()  # (ts, current_c, target_c, state)
        self.battery: deque[tuple[float, float, bool]] = deque()  # (ts, percent, on_base)
        self._last_logged: Optional[tuple[Any, ...]] = None
        self.persistence = persistence
        self._load()


    def _load(self):
        for row in self.persistence.recent:
            self.samples.append((row["ts"], row["current_c"], row.get("target_c"), row.get("state", "")))
            if row.get("battery") is not None:
                self.battery.append((row["ts"], row["battery"], bool(row.get("on_base"))))
        self.persistence.recent = []

    def add(self, current_c: float, target_c: Optional[float], state: str, battery: Optional[float] = None, on_base: bool = False, level: Optional[int] = None) -> None:
        now = time.time()
        key = (round(current_c, 1), round(target_c, 1) if target_c else None, state, battery, on_base, level)
        # Log at most once a minute unless something changed.
        if self._last_logged == key and self.samples and now - self.samples[-1][0] < 60:
            return
        self._last_logged = key
        self.samples.append((now, current_c, target_c, state))
        if battery is not None:
            self.battery.append((now, battery, on_base))
        cutoff = now - self.window
        while self.samples and self.samples[0][0] < cutoff:
            self.samples.popleft()
        while self.battery and self.battery[0][0] < cutoff:
            self.battery.popleft()
        row = {"ts": now, "current_c": current_c, "target_c": target_c, "state": state,
               "battery": battery, "on_base": on_base, "level": level}
        self.persistence.submit(self.persistence.tracker.sample, row)

    def battery_trend(self) -> Optional[dict[str, Any]]:
        """Charge/drain rate (%/hour) over the current uninterrupted on-base or off-base stretch."""
        if len(self.battery) < 2:
            return None
        now = time.time()
        latest_ts, latest_pct, on_base = self.battery[-1]
        # Walk back from the newest sample until the on-base state flips.
        contiguous: list[tuple[float, float]] = []
        for ts, pct, base in reversed(self.battery):
            if base != on_base:
                break
            contiguous.append((ts, pct))
        if len(contiguous) < 2:
            return {"on_base": on_base, "minutes": 0.0, "rate_per_hour": None, "delta": 0.0}
        first_ts, first_pct = contiguous[-1]
        minutes = (now - first_ts) / 60
        delta = latest_pct - first_pct
        rate = delta / (minutes / 60) if minutes >= 5 else None
        return {"on_base": on_base, "minutes": minutes, "rate_per_hour": rate, "delta": delta}

    def eta_seconds(self, current_c: float, target_c: float) -> Optional[float]:
        """Estimate seconds until target using the heating rate over the last few minutes."""
        now = time.time()
        recent = [(ts, temp) for ts, temp, _, _ in self.samples if now - ts <= 240]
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
