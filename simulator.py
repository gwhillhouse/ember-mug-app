"""Isolated, hardware-free transport and deterministic 24-hour drink scenarios."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
import time

from ember_mug.consts import DeviceModel, LiquidState
from ember_mug.data import BatteryInfo, ModelInfo, MugData
from profiles import Profiles

NAMES = ("Desk", "Kitchen", "Studio", "Porch", "Workshop")
MODELS = (DeviceModel.MUG_2_14_OZ, DeviceModel.MUG_2_10_OZ, DeviceModel.CUP_6_OZ,
          DeviceModel.TRAVEL_MUG_12_OZ, DeviceModel.TUMBLER_16_OZ)
SCENARIOS = {"pour":"Pour", "sip":"Take a sip", "empty":"Empty", "charge":"Charge",
             "low":"Low battery", "dead":"Dead battery", "disconnect":"Disconnect",
             "restore":"Reconnect", "reject":"Reject next target"}


@dataclass
class Day:
    origin: float
    start: float
    duration: float = 30

    def step(self):
        return min(288, max(0, int((time.monotonic() - self.start) * 288 / self.duration)))


def simulated_profiles(folder: Path, count=5, replay=False):
    if not 1 <= count <= 20:
        raise ValueError("Choose 1–20 simulated mugs.")
    if any(folder.iterdir()):
        raise ValueError("Simulation requires an empty directory.")
    registry = Profiles(folder, folder / "config.json")
    registry.simulated = True
    registry.transports = {}
    day = Day(time.time() - 86400, time.monotonic()) if replay else None
    for i in range(count):
        name = NAMES[i] if i < len(NAMES) else f"Demo {i+1}"
        p = registry.add(f"SIM-{i+1:04}", name, "C" if i % 2 else "F")
        registry.transports[p.key] = SimMug(i, day)
    return registry


class SimMug:
    """No CoreBluetooth objects. The controller and persistence pipeline are real."""
    def __init__(self, index, day=None):
        self.index, self.day = index, day
        self.cursor = -1
        self.data = MugData(ModelInfo(MODELS[index % len(MODELS)]))
        self.data.name = f"Demo {index+1}"
        self.data.target_temp = 60 - index % 5
        self.data.battery = BatteryInfo(87 - index % 5 * 16, False)
        self.data.liquid_state = LiquidState.EMPTY
        self.data.current_temp = 22
        self.fault = ""
        self.reject = False
        self.is_connected = False
        self._client = self
        self.last_tick = time.monotonic()
        self.callback = None
        self.ts = day.origin if day else time.time()
        self.led_events = []
        if not day:
            self.action(("pour","pour","empty","low","charge")[index % 5])
            if index % 5 == 1:
                self.data.current_temp = self.data.target_temp
                self.data.liquid_state = LiquidState.TARGET_TEMPERATURE

    @asynccontextmanager
    async def connection(self):
        self.is_connected = True
        try:
            yield self
        finally:
            self.is_connected = False

    def register_callback(self, callback):
        self.callback = callback

    def action(self, event):
        d = self.data
        if event == "disconnect":
            self.fault = "Simulated signal loss"
        elif event == "dead":
            d.battery = BatteryInfo(0, False)
            self.fault = "Simulated dead battery"
        elif event in ("restore", "charge", "low"):
            self.fault = ""
            d.battery = BatteryInfo(8 if event == "low" else max(15, d.battery.percent), event == "charge")
        elif event == "reject":
            self.reject = True
        elif event == "pour":
            if d.liquid_level:
                self.action("empty")
            d.liquid_level, d.current_temp = 30, 50
            d.liquid_state = LiquidState.FILLING
        elif event in ("sip", "empty"):
            d.liquid_level = max(0, d.liquid_level - 5) if event == "sip" else 0
            if not d.liquid_level:
                d.liquid_state, d.current_temp = LiquidState.EMPTY, 22
        else:
            raise ValueError("Unknown simulated event")
        if self.callback and self.is_connected and not self.fault:
            self.callback(d)

    async def update_initial(self):
        pass

    async def update_all(self):
        pass

    async def set_target_temp(self, value):
        if not self.reject:
            self.data.target_temp = value
        self.reject = False

    async def get_target_temp(self):
        return self.data.target_temp

    async def set_led_colour(self, colour):
        self.led_events.append(colour)
        self.data.led_colour = colour

    async def get_led_colour(self):
        return self.data.led_colour

    async def set_temperature_unit(self, unit):
        self.data.temperature_unit = unit

    async def set_name(self, name):
        self.data.name = name

    def advance(self, step):
        """Each step is five virtual minutes. Stagger the pours across devices."""
        self.cursor = step
        self.ts = self.day.origin + step * 300
        age = (step - 6 - self.index % 5 * 3) % 72
        d = self.data
        if age == 0:
            self.action("pour")
        elif age == 12:
            self.action("empty")
        elif 0 < age < 12 and d.liquid_level:
            d.liquid_level = max(1, 30 - age * 2)
            self._heat(3)
        d.battery = BatteryInfo(max(5, 99 - age * 4) if age < 12 else min(100, 55 + (age-12)*3), age >= 12)
        if self.callback and self.is_connected:
            self.callback(d)

    def _heat(self, degrees):
        d = self.data
        goal = d.target_temp or 22
        d.current_temp += max(-degrees, min(degrees, goal - d.current_temp))
        d.liquid_state = (LiquidState.WARM_NO_TEMP_CONTROL if not d.target_temp else
                          LiquidState.HEATING if d.current_temp < goal else
                          LiquidState.COOLING if d.current_temp > goal else LiquidState.TARGET_TEMPERATURE)

    async def update_queued_attributes(self):
        if self.day:
            for step in range(self.cursor + 1, self.day.step() + 1):
                self.advance(step)
                await asyncio.sleep(0)
        elif time.monotonic() - self.last_tick >= 1:
            self.last_tick = time.monotonic()
            if self.data.liquid_level:
                self._heat(.5)
            if self.data.battery.on_charging_base:
                self.data.battery = BatteryInfo(min(100, self.data.battery.percent+1), True)
            self.callback(self.data)
        return []
