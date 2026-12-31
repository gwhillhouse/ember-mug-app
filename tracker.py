"""Mug packet decoding, active drink checkpoints and daily summaries."""
from __future__ import annotations

from functools import lru_cache
from operator import itemgetter
import time
from bisect import bisect_left, bisect_right, insort_right
from storage import Store, atomic_json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "EmberMug"
CAPTURE_PATH = SUPPORT_DIR / "stats-capture.jsonl"
HISTORY_PATH = SUPPORT_DIR / "history.jsonl"
DRINKS_PATH = SUPPORT_DIR / "drinks.jsonl"
CURRENT_PATH = SUPPORT_DIR / "current-drink.json"
DAILY_PATH = SUPPORT_DIR / "daily.json"

LIQUID_STATES = {0: "Standby", 1: "Empty", 2: "Filling", 3: "Cold", 4: "Cooling", 5: "Heating", 6: "At target", 7: "Warm"}
LIVE_LATENCY_S = 15  # live records arrive ~15-20 s after the event they describe
POUR_MATCH_S = 180  # Match the app transition to the mug's record in either arrival order.
EPOCH_MIN = 1_000_000_000  # a record t above this is an absolute Unix time: the mug has been given a clock (fc540006)
NULL16 = 0x7FFF
MUG_CAPACITY_ML = 414  # 14 oz Mug 2; level is 0-30
CUP_MIN_LEVEL = 8  # below ~25 % full it was a rinse, not a drink
KIND_NAMES = {0x05: "state change", 0x07: "target set by app", 0x0F: "heater engaged", 0x10: "10-min sample", 0x15: "snapshot"}


# --------------------------------------------------------------------------- #
# Records
# --------------------------------------------------------------------------- #


@dataclass
class Record:
    kind: int
    sub: int
    t: int
    payload: bytes
    arrived: float
    burst: bool = False  # part of a backlog flush rather than a live event
    raw_packets: list[str] = field(default_factory=list)
    t_abs: Optional[int] = None  # the mug's own Unix timestamp for this record, when it has a clock; t is then relative to the drink

    @property
    def name(self) -> str:
        return KIND_NAMES.get(self.kind, f"kind 0x{self.kind:02x}")

    def fields(self) -> dict[str, Any]:
        p = self.payload

        def i16(i: int) -> Optional[int]:
            if len(p) < i + 2:
                return None
            v = int.from_bytes(p[i : i + 2], "big")
            return None if v in (NULL16, 0xFFFF) else v

        out: dict[str, Any] = {}
        if self.kind == 0x05:
            out["state"] = LIQUID_STATES.get(self.sub, str(self.sub))
        elif self.kind in (0x07, 0x0F):
            v = i16(0)
            out["target_c"] = v / 100 if v is not None else None
        elif self.kind == 0x10:
            out["level"] = p[0] if p else None
            v = i16(1)
            out["temp_c"] = v / 100 if v is not None else None
        elif self.kind == 0x15:
            out["a_raw"] = int.from_bytes(p[2:4], "big") if len(p) >= 4 else None
            b = i16(4)
            out["b_c"] = b / 100 if b is not None else None
            out["tail_hex"] = p[8:].hex(" ") if len(p) > 8 else ""
        else:
            out["hex"] = p.hex(" ")
        return out

    def describe(self, temp: Callable[[Optional[float]], str]) -> str:
        f = self.fields()
        if self.kind == 0x05:
            return f"state → {f['state']}"
        if self.kind == 0x07:
            return f"app set target {temp(f['target_c'])}"
        if self.kind == 0x0F:
            return f"heater engaged, target {temp(f['target_c'])}"
        if self.kind == 0x10:
            return f"sample: level {f['level']}/30, {temp(f['temp_c'])}"
        if self.kind == 0x15:
            return f"snapshot: A={f['a_raw']}, B={f['b_c']} °C, tail {f['tail_hex']}"
        return f"unknown {f}"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "sub": self.sub, "t": self.t, "t_abs": self.t_abs, "payload": self.payload.hex(), "arrived": self.arrived, "burst": self.burst, "raw": self.raw_packets}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "Record":
        return cls(d["kind"], d["sub"], d["t"], bytes.fromhex(d["payload"]), d["arrived"], d.get("burst", False), d.get("raw", []), d.get("t_abs"))


class Reassembler:
    """Feed raw notifications one at a time; get complete records back."""

    def __init__(self) -> None:
        self.pending: Optional[tuple[bytes, float, list[str]]] = None

    def feed(self, raw: bytes, arrived: float, burst: bool) -> list[Record]:
        if not raw:
            return []
        hexs = raw.hex(" ")
        ptype = raw[0]
        if ptype == 0x05 and len(raw) == 1:
            return []  # end of batch
        if ptype == 0x01 and len(raw) >= 3:
            return [self._make(raw[3 : 3 + raw[2]], arrived, burst, [hexs])]
        if ptype == 0x02 and len(raw) >= 3:
            self.pending = (raw[3 : 3 + raw[2]], arrived, [hexs])
            return []
        if ptype == 0x04 and len(raw) >= 3 and self.pending is not None:
            body = self.pending[0] + raw[3 : 3 + raw[2]]
            rec = self._make(body, self.pending[1], burst, self.pending[2] + [hexs])
            self.pending = None
            return [rec]
        return [Record(kind=-1, sub=0, t=0, payload=raw, arrived=arrived, burst=burst, raw_packets=[hexs])]

    @staticmethod
    def _make(body: bytes, arrived: float, burst: bool, packets: list[str]) -> Record:
        if len(body) < 8 or body[0] != 0x00:
            return Record(kind=-1, sub=0, t=0, payload=body, arrived=arrived, burst=burst, raw_packets=packets)
        return Record(kind=body[1], sub=body[2], t=int.from_bytes(body[3:7], "big"), payload=body[8:], arrived=arrived, burst=burst, raw_packets=packets)


def _decode_packets(rows, arrivals=None):
    decoder = Reassembler()
    for row in rows:
        ts = row["ts"]
        burst = arrivals is not None and bisect_right(arrivals, ts + 3) - bisect_left(arrivals, ts - 3) >= 4
        yield from decoder.feed(bytes.fromhex(row["hex"]), ts, burst)


def reassemble_rows(rows: list[dict[str, Any]]) -> list[Record]:
    """Decode standalone packets, including burst flags for diagnostic callers."""
    return list(_decode_packets(rows, sorted(row["ts"] for row in rows)))


# --------------------------------------------------------------------------- #
# Drinks
# --------------------------------------------------------------------------- #


def starts_new_drink(r: Record, last_t: int) -> bool:
    """A 'filling' state record starts a drink. Without a clock the mug's counter restarts at each pour
    (so t < 60, or t running backwards, means a new drink); with a clock every t is absolute."""
    if r.t > EPOCH_MIN:
        return r.kind == 0x05 and r.sub == 2
    return (r.kind == 0x05 and r.sub == 2 and r.t < 60) or (0 <= last_t < EPOCH_MIN and r.t < last_t - 30)


@dataclass
class Drink:
    records: list[Record] = field(default_factory=list)
    t0: Optional[float] = None  # epoch of the pour
    anchor_source: str = "none"  # "app" (saw the pour), "clock" (the mug's own timestamps), "live" (record latency), "none"
    clock_base: Optional[int] = None  # mug-clock epoch that this drink's relative t values count from
    ended_at: Optional[float] = None
    end_reason: str = ""
    finished: bool = False

    # Recomputing the high-water mark per packet made long drinks quadratic.
    last_t: int = field(init=False)

    def __post_init__(self):
        self.last_t = max((r.t for r in self.records), default=-1)

    # ---- building ----
    def add(self, r: Record) -> None:
        if r.t > EPOCH_MIN and r.t_abs is None:
            if self.clock_base is None:
                # first stamped record: the pour itself, unless the clock was set mid-drink, in which case keep t continuous
                self.clock_base = r.t if not self.records else r.t - (self.last_t + LIVE_LATENCY_S)
            r.t_abs, r.t = r.t, r.t - self.clock_base
        self.last_t = max(self.last_t, r.t) if self.records else r.t
        self.records.append(r)

    def reanchor(self, arrivals: list[float]) -> None:
        """Classify records as backlog-flush vs live from packet timing, then anchor t0 from a live one.
        Done lazily because the first packets of a flush look 'live' until the rest arrive."""
        if self.anchor_source == "app":
            return
        if self.clock_base is not None:
            self.t0, self.anchor_source = float(self.clock_base), "clock"
            for r in self.records:
                r.burst = (bisect_right(arrivals, r.arrived + 3) - bisect_left(arrivals, r.arrived - 3)) >= 4
            return
        live: list[Record] = []
        for r in self.records:
            r.burst = (bisect_right(arrivals, r.arrived + 3) - bisect_left(arrivals, r.arrived - 3)) >= 4
            if not r.burst and r.kind >= 0:
                live.append(r)
        if live:
            self.t0 = min(r.arrived - r.t - LIVE_LATENCY_S for r in live)
            self.anchor_source = "live"
        else:
            self.t0, self.anchor_source = None, "none"

    def _identity(self):
        if self.t0:
            poured = datetime.fromtimestamp(self.t0)
            return poured.strftime("%Y%m%d-%H%M%S"), poured.isoformat(timespec="seconds")
        first = min((r.arrived for r in self.records), default=0)
        return "unanchored-" + datetime.fromtimestamp(first).strftime("%Y%m%d-%H%M%S"), None

    @property
    def id(self) -> str:
        return self._identity()[0]

    # ---- metrics ----
    def mug_samples(self) -> list[tuple[int, Optional[int], Optional[float]]]:
        samples = []
        for record in self.records:
            if record.kind == 0x10:
                fields = record.fields()
                samples.append((record.t, fields["level"], fields["temp_c"]))
        return samples

    def target_series(self) -> list[tuple[int, float]]:
        out: list[tuple[int, float]] = []
        for r in sorted(self.records, key=lambda r: r.t):
            if r.kind in (0x07, 0x0F):
                tc = r.fields().get("target_c")
                if tc:
                    out.append((r.t, tc))
        return out

    def to_row(self, history: list[dict[str, Any]], now: Optional[float] = None, *, capacity_ml=MUG_CAPACITY_ML) -> dict[str, Any]:
        end = self.ended_at or ((self.t0 + self.last_t) if (self.finished and self.t0) else now)
        if end is None:
            end = time.time()
        duration = int(max(self.last_t, (end - self.t0) if self.t0 else 0))
        # The store and offline replay both supply timestamp-ordered readings.
        app = []
        if self.t0:
            stamp = itemgetter("ts")
            start = bisect_left(history, self.t0 - 60, key=stamp)
            stop = bisect_right(history, end, lo=start, key=stamp)
            app = history[start:stop]
        levels_app = [(h["ts"] - self.t0, h["level"]) for h in app if h.get("level") is not None]
        temps_app = [(h["ts"] - self.t0, h["current_c"], h.get("target_c")) for h in app if h.get("current_c")]
        mug = self.mug_samples()

        # level: prefer the app's readings, fall back to the mug's 10-minute samples
        if levels_app:
            start_level = max(lv for t, lv in levels_app if t <= 600) if any(t <= 600 for t, _ in levels_app) else levels_app[0][1]
            end_level = levels_app[-1][1]
        elif mug:
            start_level, end_level = mug[0][1], mug[-1][1]
        else:
            start_level = end_level = None
        consumed_ml = round((start_level - end_level) / 30 * capacity_ml) if start_level is not None and end_level is not None and start_level >= end_level else None

        # time to target: app state stream first, then the mug's "reached target" state record
        reached: Optional[int] = None
        for h in app:
            if h.get("state") == "TARGET_TEMPERATURE" and h["ts"] > self.t0 + 30:
                reached = int(h["ts"] - self.t0)
                break
        if reached is None:
            reached = next((r.t for r in self.records if r.kind == 0x05 and r.sub == 6), None)

        targets = self.target_series()
        first_target = targets[0][1] if targets else None
        last_temp = temps_app[-1][1] if temps_app else (mug[-1][2] if mug else None)
        snap = next((r.fields() for r in self.records if r.kind == 0x15), None)
        is_cup = start_level is not None and start_level >= CUP_MIN_LEVEL
        abandoned = self.finished and end_level is not None and end_level >= CUP_MIN_LEVEL
        drink_id, poured_at = self._identity()
        return {
            "id": drink_id,
            "poured_at": poured_at,
            "poured_ts": self.t0,
            "anchor": self.anchor_source,
            "ended_at": datetime.fromtimestamp(self.ended_at).isoformat(timespec="seconds") if self.ended_at else None,
            "end_reason": self.end_reason,
            "in_progress": not self.finished,
            "duration_s": duration,
            "first_target_c": first_target,
            "targets_set": [(t, tc) for t, tc in ((r.t, r.fields().get("target_c")) for r in self.records if r.kind == 0x07)],
            "set_downs": sum(1 for r in self.records if r.kind == 0x0F),
            "reached_target_after_s": reached,
            "start_level": start_level,
            "end_level": end_level,
            "consumed_ml": consumed_ml,
            "last_temp_c": last_temp,
            "is_cup": is_cup,
            "abandoned": abandoned,
            "snapshot": {"a": snap.get("a_raw"), "b_c": snap.get("b_c")} if snap else None,
            "mug_samples": mug,
            "app_temps": [(round(t), c, tg) for t, c, tg in temps_app[-720:]],
            "app_levels": [(round(t), lv) for t, lv in levels_app[-720:]],
            "target_series": targets,
            "records": [r.to_json() for r in self.records],
        }


@lru_cache(maxsize=8)
def day_bounds(date, zone):
    # Include the timezone in the key. Local days span 23 or 25 hours at DST changes.
    start = datetime.combine(date, datetime.min.time())
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


class DrinkTracker:
    """Holds the drink in progress, finalises drinks in SQLite, writes daily.json."""

    def __init__(self, root=SUPPORT_DIR, *, replay=False, capacity_ml=MUG_CAPACITY_ML,
                 panel_only=False, since=None):
        self.capacity_ml = capacity_ml
        self.virtual_time = None
        self.store = None if replay else Store(root)
        self._replay_history = []
        self.current_path = root / "current-drink.json"
        self.daily_path = root / "daily.json"
        self.reassembler = Reassembler()
        self.current = None
        self.rows = []
        if self.store:
            if panel_only:
                self.rows = self.store.panel_drinks(time.time() - 7 * 86400)
            else:
                self.rows = self.store.drinks(since)
        self.arrivals = []
        self._since = None
        self._window = []
        self._pending = []
        self._published = self.rows
        self._restored = False
        row = self.store.active() if self.store else None
        if row:
            records = [Record.from_json(x) for x in row["records"]]
            clock = next((r.t_abs - r.t for r in records if r.t_abs is not None), None)
            if clock is None and row["anchor"] == "clock":
                clock = row["poured_ts"]
            self.current = Drink(records, row["poured_ts"], row["anchor"], clock)
            self.arrivals = sorted(row.get("_arrivals", [r.arrived for r in records]))
            self._restored = True
            if self.current.t0:
                self._since = self.current.t0 - 60
                self._window = self.store.samples(self._since)
            row.pop("_arrivals", None)
            self._publish(self._active_row() or row)

    def close(self):
        if self.store:
            self.store.close()

    def load_history(self):
        return self.store.samples()

    def set_capacity(self, capacity_ml):
        if self.capacity_ml != capacity_ml:
            self.capacity_ml = capacity_ml
            if self.current:
                self.save_state()

    def sample(self, row):
        self.store.append(row)
        if self._since is not None and row["ts"] >= self._since:
            if self._window and row["ts"] < self._window[-1]["ts"]:
                # A wall-clock adjustment can move a new reading backwards.
                index = bisect_right(self._window, row["ts"], key=itemgetter("ts"))
                self._window.insert(index, row)
            else:
                self._window.append(row)
            active = self._active_row()
            if active:
                self._publish(active)

    def _active_row(self):
        if not self.current or not (self.current.records or self.current.t0):
            self._since, self._window = None, []
            return None
        since = self.current.t0 - 60 if self.current.t0 else None
        if self._since != since:
            self._window = self.store.samples(since) if since is not None else []
            self._since = since
        return self.current.to_row(self._window, self.virtual_time, capacity_ml=self.capacity_ml)

    def _append_row(self, row):
        self._pending.append(row)
        self.rows = [r for r in self.rows if r["id"] != row["id"]] + [row]

    def _publish(self, row):
        if row is None:
            self._published = self.rows
        elif not self.rows or (self.rows[-1].get("poured_ts") or 0) <= (row.get("poured_ts") or 0):
            self._published = self.rows + [row]
        else:
            self._published = sorted(self.rows + [row], key=lambda r: r.get("poured_ts") or 0)

    def save_state(self):
        """Commit a transition and its replacement checkpoint together."""
        if self.current and not self._restored:
            self.current.reanchor(self.arrivals)
        row = self._active_row()
        with self.store.db:
            for finished in self._pending:
                self.store.put_drink(finished)
            self.store.checkpoint(dict(row, _arrivals=self.arrivals) if row else None)
        if self._pending:
            self.rows = sorted(self.rows, key=lambda r: r.get("poured_ts") or 0)
            self._pending.clear()
        self._publish(row)
        if row:
            atomic_json(self.current_path, row)
        else:
            self.current_path.unlink(missing_ok=True)
        atomic_json(self.daily_path, self.daily_summary())

    # ---- events from the app ----
    def feed_packet(self, raw: bytes, arrived: float, *, save=True) -> list[Record]:
        cutoff = bisect_left(self.arrivals, arrived - 600)
        if cutoff:
            del self.arrivals[:cutoff]
        insort_right(self.arrivals, arrived)
        records = self.reassembler.feed(raw, arrived, False)
        for r in records:
            self._ingest(r)
        if records and save:
            self.save_state()
        return records

    def _ingest(self, r: Record) -> None:
        if r.kind < 0:
            return
        if self.current is None:
            self.current = Drink()
        elif starts_new_drink(r, self.current.last_t):
            # The first Filling packet can confirm a pour already seen by the app.
            # Use the mug clock when available so a late backlog keeps distinct pours.
            event_ts = r.t if r.t > EPOCH_MIN else r.arrived - LIVE_LATENCY_S
            confirms_pour = (not self.current.records and self.current.t0 is not None
                             and abs(event_ts - self.current.t0) < POUR_MATCH_S)
            if not confirms_pour:
                self.finalize("next pour", None)
                self.current = Drink()
        self._restored = False
        self.current.add(r)

    def mark_pour(self, ts: float) -> None:
        """The app saw the mug go Empty → Filling/Heating: the most trustworthy pour timestamp."""
        if self.current and self.current.records and self.current.ended_at is None:
            # If the current drink is young (< 3 min by its own clock) it IS this pour; otherwise a new one begins.
            young = self.current.last_t < POUR_MATCH_S and (
                self.current.t0 is None or abs(self.current.t0 - ts) < POUR_MATCH_S
            )
            if not young:
                self.finalize("next pour", ts)
                self.current = Drink()
        elif self.current is None:
            self.current = Drink()
        self._restored = False
        self.current.t0 = ts
        self.current.anchor_source = "app"
        self.save_state()

    def mark_empty(self, ts: float) -> None:
        if self.current and (self.current.records or self.current.t0):
            self.finalize("emptied", ts)
            self.current = None
            self.save_state()

    def finalize(self, reason: str, ended_at: Optional[float]) -> None:
        if not self.current or not (self.current.records or self.current.t0):
            return
        if not self._restored:
            self.current.reanchor(self.arrivals)
        self.current.finished = True
        self.current.ended_at = ended_at  # None = unknown (backlog drink); to_row uses the mug's own clock then
        self.current.end_reason = reason
        if self.store:
            self._append_row(self._active_row())
        else:
            self.rows.append(self.current.to_row(self._replay_history, capacity_ml=self.capacity_ml))

    # ---- summaries ----
    def report_rows(self):
        """Expand a panel snapshot to the whole archive on the SQLite worker."""
        rows = self.store.drinks()
        active = next((r for r in reversed(self._published) if r["in_progress"]), None)
        if active:
            rows.append(active)
            rows.sort(key=lambda r: r.get("poured_ts") or 0)
        return rows

    def all_rows(self, history: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
        """Read the published snapshot. A panel-only tracker holds recent rows."""
        if history is None:
            return self._published
        rows = list(self.rows)
        if self.current:
            self.current.reanchor(self.arrivals)
        if self.current and (self.current.records or self.current.t0):
            rows.append(self.current.to_row(history, capacity_ml=self.capacity_ml))
        return sorted(rows, key=lambda r: r.get("poured_ts") or 0)

    def daily_summary(self, day: Optional[datetime] = None, history: Optional[list[dict[str, Any]]] = None, rows: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        now = datetime.now()
        day = day or now
        start, end = day_bounds(day.date(), time.tzname)
        if rows is None and history is None:
            # Published snapshots are ordered. Keep a single reference across both lookups.
            snapshot = self._published
            def poured(row):
                return row.get("poured_ts") or 0
            left = bisect_left(snapshot, start, key=poured)
            right = bisect_left(snapshot, end, lo=left, key=poured)
            rows = snapshot[left:right]
        else:
            source = rows if rows is not None else self.all_rows(history)
            rows = [r for r in source if r.get("poured_ts") and start <= r["poured_ts"] < end]
        cups = [r for r in rows if r["is_cup"]]
        ml = sum(r["consumed_ml"] or 0 for r in cups)
        finished = [r for r in cups if not r["in_progress"]]
        times = [r["reached_target_after_s"] for r in finished if r["reached_target_after_s"]]
        return {
            "date": day.date().isoformat(),
            "cups": len(cups),
            "consumed_ml": ml,
            "first_pour": min((r["poured_at"] for r in cups), default=None),
            "last_pour": max((r["poured_at"] for r in cups), default=None),
            "avg_duration_s": round(sum(r["duration_s"] for r in finished) / len(finished)) if finished else None,
            "avg_time_to_target_s": round(sum(times) / len(times)) if times else None,
            "abandoned": sum(1 for r in cups if r["abandoned"]),
            "in_progress": any(r["in_progress"] for r in cups),
            "drinks": [{k: r[k] for k in ("id", "poured_at", "duration_s", "consumed_ml", "reached_target_after_s", "abandoned", "in_progress")} for r in cups],
            "updated_at": now.isoformat(timespec="seconds"),
        }

    def today_line(self, use_f: bool = True, summary=None) -> str:
        s = summary if summary is not None else self.daily_summary()
        if not s["cups"]:
            return "Today: no cups yet"
        parts = [f"Today: {s['cups']} cup{'s' if s['cups'] != 1 else ''}"]
        if s["consumed_ml"]:
            parts.append(f"{s['consumed_ml']} ml" if not use_f else f"{s['consumed_ml'] / 29.57:.0f} oz")
        if s["last_pour"]:
            parts.append(f"poured {s['last_pour'][11:16]}")
        return " · ".join(parts)

    def day_line(self, summary: dict[str, Any], label: str, use_f: bool = True) -> str:
        """One sentence for a briefing: 'Yesterday: 3 cups · 41 oz · 07:12–15:40 · ~22 min to target · 1 left to go cold'."""
        s = summary
        if not s["cups"]:
            return f"{label}: no cups"
        parts = [f"{label}: {s['cups']} cup{'s' if s['cups'] != 1 else ''}"]
        if s["consumed_ml"]:
            parts.append(f"{s['consumed_ml']} ml" if not use_f else f"{s['consumed_ml'] / 29.57:.0f} oz")
        if s["first_pour"]:
            span = s["first_pour"][11:16]
            if s["last_pour"] and s["last_pour"] != s["first_pour"]:
                span += f"–{s['last_pour'][11:16]}"
            parts.append(span)
        if s["avg_time_to_target_s"]:
            parts.append(f"~{fmt_dur(s['avg_time_to_target_s'])} to target")
        if s["abandoned"]:
            parts.append(f"{s['abandoned']} left to go cold")
        if s["in_progress"]:
            parts.append("one in progress")
        return " · ".join(parts)

    def briefing(self, use_f: bool = True, rows: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        """Yesterday and today, as data and as lines, for morning summaries and scripts."""
        rows = rows if rows is not None else self.all_rows()
        now = datetime.now()
        cutoff = now.timestamp() - 7 * 86400
        today = self.daily_summary(day=now, rows=rows)
        yesterday = self.daily_summary(day=now - timedelta(days=1), rows=rows)
        week_rows = [r for r in rows if r["is_cup"] and (r.get("poured_ts") or 0) >= cutoff]
        return {
            "today": today,
            "yesterday": yesterday,
            "today_line": self.day_line(today, "Today", use_f),
            "yesterday_line": self.day_line(yesterday, "Yesterday", use_f),
            "week_cups": len(week_rows),
            "week_ml": sum(r["consumed_ml"] or 0 for r in week_rows),
        }


def drinks_from_capture(rows: list[dict[str, Any]], history: list[dict[str, Any]], *, capacity_ml=MUG_CAPACITY_ML) -> list[dict[str, Any]]:
    """Rebuild every drink from the raw capture (validation path; ignores drinks.jsonl)."""
    history = sorted(history, key=itemgetter("ts"))
    tracker = DrinkTracker(replay=True, capacity_ml=capacity_ml)
    tracker._replay_history = history
    tracker.arrivals = sorted(r["ts"] for r in rows)
    # Each completed drink is reanchored against all arrivals. No second
    # sorting or preliminary burst classification is needed here.
    for record in _decode_packets(rows):
        tracker._ingest(record)
    return tracker.all_rows(history)


def fmt_dur(s: Optional[int]) -> str:
    if s is None:
        return "—"
    h, m = divmod(int(s) // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m} min"
