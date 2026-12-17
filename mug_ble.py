from __future__ import annotations
import asyncio
import json
import time
from datetime import datetime
from enum import StrEnum
from typing import Any, Optional
from PyObjCTools import AppHelper
from settings import (STATS_CAPTURE_PATH, APP_NAME, MIN_TEMP_C, MAX_TEMP_C, SUPPORT_DIR, f_to_c,
                      save_config, notify, log)
from scheduler import schedule_rule_for
from tracker import CUP_MIN_LEVEL
from storage import commands
from bleak import BleakError, BleakScanner
from ember_mug.consts import EMBER_BLE_SIG, LiquidState, MugCharacteristic
from ember_mug.data import Colour, ModelInfo, MugData
from ember_mug.mug import EmberMug
from ember_mug.scanner import find_device
from ember_mug.utils import get_model_info_from_advertiser_data, guess_model_from_name


class Phase(StrEnum):
    STARTING = "starting"
    SETUP = "setup"
    SEARCHING = "searching"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    PAUSED = "paused"
    RETRY = "retry"
    STOPPED = "stopped"


async def connected_devices():
    from ember_mug.consts import DEVICE_SERVICE_UUIDS
    try:
        from bleak import BleakAdapter
    except ImportError:
        # Bleak 2.1 has no public adapter API. Match its CoreBluetooth scanner details.
        from CoreBluetooth import CBUUID
        from bleak.backends.corebluetooth.CentralManagerDelegate import CentralManagerDelegate
        from bleak.backends.device import BLEDevice

        manager = CentralManagerDelegate()
        await manager.wait_until_ready()
        services = [CBUUID.UUIDWithString_(uuid) for uuid in DEVICE_SERVICE_UUIDS]
        peripherals = manager.central_manager.retrieveConnectedPeripheralsWithServices_(services)
        return [
            BLEDevice(str(p.identifier().UUIDString()), p.name(), (p, manager))
            for p in peripherals
        ]

    adapter = await BleakAdapter.get()
    return await adapter.get_connected_devices(DEVICE_SERVICE_UUIDS)


async def find_connected_mug(address: str):
    try:
        devices = await connected_devices()
    except Exception as exc:
        log.debug("Could not list connected devices: %s", exc)
        return None
    if not address:
        return devices[0] if len(devices) == 1 else None
    return next((d for d in devices if d.address.lower() == address.lower()), None)


async def discover(address, timeout):
    if address:
        existing = await find_connected_mug(address)
        if existing is not None:
            return existing, None
    device, adv = await find_device(mac=address or None, timeout=timeout)
    if device is not None:
        return device, adv
    return await find_connected_mug(address), None


class BluetoothSession:
    def submit_setup_scan(self, callback) -> None:
        async def scan() -> None:
            found: list[tuple[Any, Any]] = []
            error: Optional[str] = None
            try:
                # Give the main loop a moment to drop any live connection first.
                for _ in range(20):
                    if not self.connected:
                        break
                    await asyncio.sleep(0.25)
                async with BleakScanner() as scanner:
                    await asyncio.sleep(10)
                    for device, adv in scanner.discovered_devices_and_advertisement_data.values():
                        is_ember = (device.name or "").startswith("Ember") or EMBER_BLE_SIG in (adv.manufacturer_data or {})
                        if is_ember:
                            found.append((device, adv))
                found.sort(key=lambda pair: -(getattr(pair[1], "rssi", None) or -999))
            except Exception as e:  # noqa: BLE001
                error = str(e) or e.__class__.__name__
                log.warning("Setup scan failed: %s", error)
            AppHelper.callAfter(callback, found, error)

        if self.loop:
            asyncio.run_coroutine_threadsafe(scan(), self.loop)

    # ----------------------------------------------------------------- BLE --

    def _run_ble_thread(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._ble_main())
        finally:
            self.loop.close()

    async def _ble_main(self) -> None:
        backoff = 5
        while not self._stop.is_set():
            self._reconnect_requested.clear()
            self.mug = None
            if self.setup_mode:
                self.phase = Phase.SETUP
                # The setup window owns Bluetooth while it's open.
                await self._sleep_or_reconnect(5)
                continue
            if self.paused_until > time.time():
                self.phase = Phase.PAUSED
                await self._run_pending_command()
                await self._sleep_or_reconnect(min(5, self.paused_until - time.time()))
                if self.paused_until and self.paused_until <= time.time():
                    AppHelper.callAfter(self.take_back)
                continue
            try:
                await self._session()
                backoff = 5
            except (BleakError, TimeoutError, OSError, asyncio.TimeoutError) as e:
                self.connected = False
                self.phase = Phase.RETRY
                self.mug = None
                reason = str(e).strip() or e.__class__.__name__
                log.warning("Connection lost: %s", reason)
                if self._seen_but_refused:
                    # The mug is advertising but won't let us in: something else (the phone) holds it.
                    backoff = min(backoff, 20)
                    self.status_text = f"Mug is connected to another device (your phone?) — retrying in {backoff}s"
                else:
                    self.status_text = f"Mug not reachable — retrying in {backoff}s"
                self._render_later()
                await self._sleep_or_reconnect(backoff)
                backoff = min(backoff * 2, 60)
            except Exception:  # noqa: BLE001
                self.connected = False
                self.phase = Phase.RETRY
                self.mug = None
                log.exception("Unexpected BLE error")
                self.status_text = "Error — see log"
                self._render_later()
                await self._sleep_or_reconnect(backoff)
                backoff = min(backoff * 2, 60)

    async def _sleep_or_reconnect(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while not self._reconnect_requested.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                await asyncio.wait_for(self._reconnect_requested.wait(), timeout=min(2, left))
            except asyncio.TimeoutError:
                if not self.connected:
                    await self._run_pending_command()

    async def _session(self) -> None:
        address = self.config["mug_address"]
        timeout = int(self.config["scan_timeout_seconds"])

        self.phase = Phase.SEARCHING
        self.status_text = "Searching for mug…"
        self._seen_but_refused = False
        self._render_later()
        device, adv = await discover(address, timeout)
        if self._reconnect_requested.is_set() or self.setup_mode or self._stop.is_set():
            return
        if device is None:
            raise BleakError("mug not found (asleep, out of range, or connected to your phone)")
        model_info = ModelInfo(guess_model_from_name(device.name)) if adv is None else None
        if device.address != address:
            log.info("Saving mug address %s", device.address)
            self.config["mug_address"] = device.address
            save_config(self.config)

        if model_info is None:
            model_info = get_model_info_from_advertiser_data(adv)
        mug = EmberMug(device, model_info, use_metric=True)
        mug.register_callback(self._on_mug_data)
        self.mug = mug
        self.data = mug.data
        log.info("Found %s (%s) at %s", device.name, model_info.name, device.address)

        self.phase = Phase.CONNECTING
        self.status_text = "Connecting…"
        self._seen_but_refused = True  # cleared once the connection succeeds
        self._render_later()
        async with mug.connection():
            self._seen_but_refused = False
            self.phase = Phase.CONNECTED
            self.connected = True
            self.status_text = "Connected"
            log.info("Connected")
            try:
                await mug.update_initial()
            except Exception as e:  # noqa: BLE001
                log.debug("update_initial failed (non-fatal): %s", e)
            await mug.update_all()
            await self._read_battery_extras()
            await self._subscribe_statistics(mug)
            await self._set_mug_clock(mug)
            if mug.data.liquid_state == LiquidState.EMPTY:
                self.persistence.submit(self.tracker.mark_empty, time.time(), refresh=True)
            self._last_liquid_state = mug.data.liquid_state
            await self._apply_saved_led()
            if self.config["sync_unit_to_mug"]:
                await self._sync_unit()
            if self.pending_name:
                try:
                    await mug.set_name(self.pending_name)
                    log.info("Mug renamed to %r", self.pending_name)
                except Exception as e:  # noqa: BLE001
                    log.warning("Could not rename mug: %s", e)
                self.pending_name = None
            self._record_sample()
            self._render_later()

            full_every = float(self.config["full_refresh_seconds"])
            last_full = time.monotonic()
            while not self._stop.is_set() and not self._reconnect_requested.is_set():
                await self._sleep_or_reconnect(1)
                if self._reconnect_requested.is_set():
                    break
                client = getattr(mug, "_client", None)
                if client is None or not client.is_connected:
                    raise BleakError("disconnected")
                await self._run_pending_command()
                changes = await mug.update_queued_attributes()
                full = time.monotonic() - last_full >= full_every
                if full:
                    changes += await mug.update_all()
                    await self._read_battery_extras()
                    last_full = time.monotonic()
                    await self._apply_saved_led()
                    self._record_sample()
                    self.persistence.submit(self.tracker.save_state, refresh=True)
                if changes:
                    for change in changes:
                        log.info("%s", change)
                    if not full:
                        self._record_sample()
                    self._render_later()

        self.connected = False
        self.phase = Phase.PAUSED if self.paused_until else Phase.SETUP if self.setup_mode else Phase.SEARCHING
        self.mug = None
        log.info("Session ended")
        self._render_later()

    async def _set_mug_clock(self, mug: EmberMug) -> None:
        """Give the mug the time (fc540006: uint32 LE Unix time + int8 UTC offset in hours), as the Ember app does
        on every connect. Reading the characteristic only returns what was written, but once set, the mug's
        on-device drink log stamps every record with absolute time instead of seconds-since-pour (see
        docs/statistics-stream.md)."""
        client = getattr(mug, "_client", None)
        if client is None or not client.is_connected:
            return
        try:
            now = int(time.time())
            offset_h = int(round((datetime.now() - datetime.utcnow()).total_seconds() / 3600))
            payload = now.to_bytes(4, "little") + (offset_h & 0xFF).to_bytes(1, "big")
            await client.write_gatt_char(str(MugCharacteristic.DATE_TIME_AND_ZONE.uuid), payload, response=True)
            log.info("Set mug clock to %d (UTC%+d)", now, offset_h)
        except Exception as e:  # noqa: BLE001
            log.warning("Could not set the mug clock: %s", e)

    async def _subscribe_statistics(self, mug: EmberMug) -> None:
        """Listen to the undocumented 'statistics' characteristic (fc540013) and log every packet
        alongside what the mug was doing, so the format can be worked out offline."""
        client = getattr(mug, "_client", None)
        if client is None or not client.is_connected:
            return
        try:
            await client.start_notify(str(MugCharacteristic.STATISTICS.uuid), self._on_statistics)
            log.info("Subscribed to statistics stream (fc540013); capturing to %s", STATS_CAPTURE_PATH.name)
        except Exception as e:  # noqa: BLE001
            log.warning("Could not subscribe to statistics: %s", e)

    def _on_statistics(self, characteristic: Any, data: bytearray) -> None:
        raw = bytes(data)
        d = self.data
        row = {
            "ts": time.time(),
            "at": datetime.now().isoformat(timespec="seconds"),
            "len": len(raw),
            "hex": raw.hex(" "),
            "state": d.liquid_state.name if d and d.liquid_state is not None else None,
            "current_c": round(d.current_temp, 2) if d else None,
            "target_c": round(d.target_temp, 2) if d else None,
            "level": d.liquid_level if d else None,
            "battery": d.battery.percent if d and d.battery else None,
            "on_base": d.battery.on_charging_base if d and d.battery else None,
            "battery_temp_c": self.battery_temp_c,
        }
        self.persistence.packet(row)

    async def _read_battery_extras(self) -> None:
        """The battery characteristic carries 5 bytes; python-ember-mug only decodes the first two.
        Bytes 2-3 are the battery temperature (x0.01 °C, little-endian) per orlopau's reverse engineering."""
        client = getattr(self.mug, "_client", None)
        if client is None or not client.is_connected:
            return
        try:
            raw = bytes(await client.read_gatt_char(str(MugCharacteristic.BATTERY.uuid)))
        except Exception as e:  # noqa: BLE001
            log.debug("battery raw read failed: %s", e)
            return
        if len(raw) >= 4:
            temp = int.from_bytes(raw[2:4], "little") / 100
            self.battery_temp_c = temp if 0 < temp < 100 else None
        log.debug("battery raw: %s", raw.hex(" "))

    async def _probe(self, command: dict[str, Any]) -> None:
        """Research helpers (--probe): raw reads, the clock write, and the control register. Logged, not shown."""
        client = getattr(self.mug, "_client", None)
        if client is None or not client.is_connected:
            log.warning("probe: not connected")
            return
        base = "fc54{}-236c-4c94-8fa9-944a3e5353fa"
        op = command.get("op")
        if op == "read":
            uuid = base.format(command["char"])
            raw = bytes(await client.read_gatt_char(uuid))
            log.info("probe read %s: %s (%d bytes)", command["char"], raw.hex(" "), len(raw))
        elif op == "set_clock":
            now = int(time.time())
            offset_h = int(round((datetime.now() - datetime.utcnow()).total_seconds() / 3600))
            payload = now.to_bytes(4, "little") + (offset_h & 0xFF).to_bytes(1, "big")
            before = bytes(await client.read_gatt_char(base.format("0006")))
            await client.write_gatt_char(base.format("0006"), payload, response=True)
            after = bytes(await client.read_gatt_char(base.format("0006")))
            log.info("probe set_clock: wrote %s (t=%d, tz=%+d) — before %s, after %s", payload.hex(" "), now, offset_h, before.hex(" "), after.hex(" "))
        elif op == "register":
            addr = int(command["addr"])
            addr_uuid, data_uuid = base.format("0010"), base.format("0011")
            before = bytes(await client.read_gatt_char(addr_uuid))
            await client.write_gatt_char(addr_uuid, bytes([addr]), response=True)
            sel = bytes(await client.read_gatt_char(addr_uuid))
            try:
                data = bytes(await client.read_gatt_char(data_uuid))
                log.info("probe register %d: address reads %s, data %s (%d bytes)", addr, sel.hex(" "), data.hex(" "), len(data))
            except Exception as e:  # noqa: BLE001
                log.info("probe register %d: address reads %s, data read failed: %s", addr, sel.hex(" "), e)
            await client.write_gatt_char(addr_uuid, before, response=True)
        else:
            log.warning("probe: unknown op %s", op)

    async def _dump_gatt(self) -> None:
        """Read every service/characteristic/descriptor on the mug and save it as JSON."""
        if self.mug is None:
            return
        services = await self.mug.discover_services()

        def clean(value: Any) -> Any:
            if isinstance(value, (bytes, bytearray)):
                return {"hex": bytes(value).hex(" "), "len": len(value)}
            if isinstance(value, Exception):
                return {"error": str(value)}
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            if isinstance(value, list):
                return [clean(v) for v in value]
            return value

        SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
        with open(SUPPORT_DIR / "gatt.json", "w") as f:
            json.dump({"dumped_at": datetime.now().isoformat(timespec="seconds"), "services": clean(services)}, f, indent=2)
        log.info("GATT dump written to %s", SUPPORT_DIR / "gatt.json")

    async def _apply_saved_led(self) -> None:
        wanted = self.config.get("led_colour")
        if not wanted or self.mug is None:
            return
        colour = Colour(*wanted)
        current = self.mug.data.led_colour
        if (current.red, current.green, current.blue) != (colour.red, colour.green, colour.blue):
            try:
                await self.mug.set_led_colour(colour)
                log.info("Re-applied LED colour %s", wanted)
            except Exception as e:  # noqa: BLE001
                log.warning("Could not re-apply LED colour: %s", e)

    async def _maybe_apply_schedule(self, reason: str) -> None:
        if not self.config["auto_schedule"] or self.mug is None:
            return
        rule = schedule_rule_for(self.config)
        if rule is None:
            return
        target_c = max(MIN_TEMP_C, min(MAX_TEMP_C, f_to_c(float(rule["temp_f"]))))
        if abs(self.mug.data.target_temp - target_c) > 0.3:
            await self.mug.set_target_temp(target_c)
            log.info("Schedule (%s): applied %s → %.1fC", reason, rule.get("label"), target_c)

    async def _run_pending_command(self) -> None:
        for command in commands(SUPPORT_DIR):
            try:
                await self._execute_command(command)
            except (ValueError, KeyError, TypeError):
                log.warning("Invalid arguments for %s", command["cmd"])

    async def _execute_command(self, command):
        cmd = command.get("cmd")
        log.info("CLI command: %s", command)
        if cmd == "handoff":
            AppHelper.callAfter(self.hand_off, float(command.get("seconds", 1800)))
            return
        if cmd == "takeback":
            AppHelper.callAfter(self.take_back)
            return
        if cmd == "setup":
            AppHelper.callAfter(self.open_setup, None)
            return
        if cmd == "panel":
            if self._popover is not None:
                AppHelper.callAfter(self._popover.toggle)
            return
        if self.mug is None or not self.connected:
            log.warning("Ignoring %s: mug not connected", cmd)
            return
        try:
            if cmd == "set_temp":
                temp_c = float(command["temp_c"])
                if temp_c != 0:
                    temp_c = max(MIN_TEMP_C, min(MAX_TEMP_C, temp_c))
                await self.mug.set_target_temp(temp_c)
            elif cmd == "led":
                rgb = tuple(int(v) for v in command["rgb"])
                self.config["led_colour"] = None if rgb == (255, 255, 255) else list(rgb)
                save_config(self.config)
                await self.mug.set_led_colour(Colour(*rgb))
            elif cmd == "refresh":
                await self.mug.update_all()
                await self._read_battery_extras()
            elif cmd == "dump_gatt":
                await self._dump_gatt()
            elif cmd == "probe":
                await self._probe(command)
            elif cmd == "stats_resync":
                client = getattr(self.mug, "_client", None)
                if client is not None:
                    uuid = str(MugCharacteristic.STATISTICS.uuid)
                    try:
                        await client.stop_notify(uuid)
                    except Exception as e:  # noqa: BLE001
                        log.debug("stop_notify: %s", e)
                    await asyncio.sleep(1)
                    await client.start_notify(uuid, self._on_statistics)
                    log.info("Re-subscribed to statistics stream")
        except Exception as e:  # noqa: BLE001
            log.error("CLI command failed: %s", e)
        self._render_later()

    def _on_mug_data(self, data: MugData) -> None:
        self.data = data
        self._check_transitions(data)
        self._record_sample()
        self._render_later()

    def _record_sample(self) -> None:
        data = self.data
        if not data or not self.connected:
            return
        state = data.liquid_state.name if data.liquid_state is not None else ""
        self.history.add(
            data.current_temp, data.target_temp or None, state,
            battery=data.battery.percent if data.battery else None,
            on_base=bool(data.battery and data.battery.on_charging_base),
            level=data.liquid_level,
        )
        self._check_charging_health()
        self._check_left_behind(data)
        if data.liquid_state == LiquidState.HEATING and data.target_temp:
            self.eta_seconds = self.history.eta_seconds(data.current_temp, data.target_temp)
        else:
            self.eta_seconds = None

    def _check_left_behind(self, data: MugData) -> None:
        """Nudge when a full, at-target mug goes untouched: level hasn't dropped for N minutes while ready.
        Reset when the level falls (you drank), the mug is emptied, or it leaves the target."""
        if not self.config.get("notify_left_behind", True):
            return
        level = data.liquid_level
        at_target = data.liquid_state == LiquidState.TARGET_TEMPERATURE
        full_enough = level is not None and level >= CUP_MIN_LEVEL
        if not (at_target and full_enough):
            self._left_behind_since = None
            self._left_behind_notified = False
            return
        now_ts = time.time()
        if self._left_behind_level is None or level < self._left_behind_level:
            # first reading at target, or the level just dropped (a sip): (re)start the clock
            self._left_behind_level = level
            self._left_behind_since = now_ts
            self._left_behind_notified = False
            return
        mins = int(self.config.get("notify_left_behind_min", 20))
        if not self._left_behind_notified and self._left_behind_since and now_ts - self._left_behind_since >= mins * 60:
            notify(APP_NAME, f"Your coffee's getting lonely — it's been ready and untouched for {mins} min.")
            self._left_behind_notified = True

    def _check_charging_health(self) -> None:
        """Warn once if the mug has sat on the coaster for a while without gaining charge."""
        trend = self.history.battery_trend()
        if not trend or not trend["on_base"]:
            self._no_charge_notified = False
            return
        if trend["minutes"] >= 20 and trend["delta"] <= 0 and not getattr(self, "_no_charge_notified", False):
            notify(APP_NAME, f"On the coaster {trend['minutes']:.0f} min with no charge gained — check the coaster is plugged in and the mug is seated.")
            self._no_charge_notified = True

    def _check_transitions(self, data: MugData) -> None:
        state = data.liquid_state
        previous = self._last_liquid_state
        if state is not None and state != previous:
            now_ts = time.time()
            try:
                if state == LiquidState.EMPTY:
                    self.persistence.submit(self.tracker.mark_empty, now_ts, refresh=True)
                elif previous == LiquidState.EMPTY and state not in (LiquidState.STANDBY,):
                    self.persistence.submit(self.tracker.mark_pour, now_ts, refresh=True)
            except Exception:  # noqa: BLE001
                log.exception("drink tracker failed on state change")
            if self.config["notify_on_perfect"] and state == LiquidState.TARGET_TEMPERATURE and previous in (LiquidState.HEATING, LiquidState.COOLING):
                notify(APP_NAME, f"Your drink is ready — {self.fmt_temp(data.current_temp)}")
            # Only a true empty -> filled transition counts; STANDBY is a transient the mug reports mid-drink.
            refilled = previous == LiquidState.EMPTY and state not in (LiquidState.EMPTY, LiquidState.STANDBY)
            if refilled and self.loop:
                asyncio.run_coroutine_threadsafe(self._maybe_apply_schedule("refill"), self.loop)
            self._last_liquid_state = state

        battery = data.battery
        if battery is not None and self.config["notify_low_battery"]:
            low = float(self.config["low_battery_percent"])
            if battery.percent <= low and not battery.on_charging_base:
                if not self._low_battery_notified:
                    notify(APP_NAME, f"Mug battery is at {battery.percent:.0f}% — put it on the coaster")
                    self._low_battery_notified = True
            elif battery.on_charging_base or battery.percent > low + 5:
                self._low_battery_notified = False
