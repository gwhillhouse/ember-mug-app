import asyncio
import io
import json
import tempfile
import threading
import time
from contextlib import asynccontextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

import rumps.rumps as native
from ember_mug.data import MugData
from ember_mug.consts import LiquidState
import cli
import menu
import mug_ble
from profiles import Profiles
from storage import atomic_json, commands
from tracker import DrinkTracker


class MultiTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.primary = self.root / "config.json"
        self.registry = Profiles(self.root, self.primary)

    def pair(self):
        return self.registry.add("AA-11", "Desk", "F"), self.registry.add("BB-22", "Kitchen", "C")

    def host(self, simulate=False):
        # Keep the actual rumps menu hierarchy, bypass WindowServer-dependent painting.
        self.enterContext(patch.object(native, "application_support", return_value=str(self.root)))
        self.enterContext(patch.object(native, "SeparatorMenuItem", lambda: native.MenuItem("sep")))
        self.enterContext(patch.object(native.MenuItem, "title", native.MenuItem.title.setter(lambda obj, value: None)))
        self.enterContext(patch.object(native.MenuItem, "state", 0))
        self.enterContext(patch.object(menu.rumps, "Timer"))
        self.enterContext(patch.object(menu.AppHelper, "callAfter"))
        if not simulate:
            self.enterContext(patch.object(menu.MugController, "_run_ble_thread", return_value=None))
        app = menu.EmberMenuBar(self.registry)
        self.addCleanup(app.shutdown)
        return app

    def test_add_without_replacing_first(self):
        atomic_json(self.primary, {"mug_address": "AA", "temperature_unit": "C",
                                   "presets_f": {"Coffee": 133}})
        self.registry = Profiles(self.root, self.primary)
        app = self.host()
        first = app.controllers["primary"]
        self.assertEqual(first._status_snapshot()["phase"], "starting")
        self.assertIn("Coffee", first.config["presets_f"])
        p = self.registry.add("BB", "Dining", "F")
        app.attach(p)
        second = app.controllers[p.key]
        self.assertIs(app.controllers["primary"], first)
        self.assertEqual(list(app.menu.keys())[:2], ["primary", p.key])
        second.toggle_notify_battery(None)
        second.config["schedule"][0]["temp_f"] = 121
        second.profile.save()
        saved = Profiles(self.root, self.primary)
        self.assertEqual(saved.resolve("Dining").config["schedule"][0]["temp_f"], 121)
        self.assertTrue(saved.resolve().config["notify_low_battery"])
        self.assertFalse(saved.resolve("Dining").config["notify_low_battery"])
        self.assertNotEqual(first.config["schedule"], second.config["schedule"])
        self.assertEqual(first.profile.root, self.root)
        self.assertNotEqual(second.profile.root, self.root)
        self.assertIn("Dining", app.panel_html())
        self.assertNotIn("set-temp/", app.panel_html())

    def test_panel_cache_tracks_other_mugs_controls_and_history(self):
        a, b = self.pair()
        app = self.host()
        x, y = app.controllers.values()
        with patch.object(y, "_status_snapshot", side_effect=AssertionError("full secondary status")), \
             patch.object(menu.dashboard, "render_panel_html", wraps=menu.dashboard.render_panel_html) as render:
            page = app.panel_html()
            self.assertIs(app.panel_html(), page)
            self.assertEqual(render.call_count, 1)
            b.config["nickname"] = "Patio"
            self.assertIn("Patio", app.panel_html())
            x.persistence.write_error = True
            self.assertIn("Saving failed", app.panel_html())
            x.persistence.submit(x.tracker.mark_pour, time.time() - 60)
            x.persistence.executor.submit(lambda: None).result(timeout=5)
            app.panel_html()
            self.assertEqual(render.call_count, 4)
            app.selected = b.key
            self.assertNotIn("Saving failed", app.panel_html())
            self.assertIn(f'embermug://{b.key}/settings', app.panel_html())

    def test_panel_cache_expires_at_midnight_and_on_preset_change(self):
        self.pair()
        app = self.host()
        mug = app.controllers["primary"]
        with patch("menu.datetime") as clock, \
             patch.object(menu.dashboard, "render_panel_html", wraps=menu.dashboard.render_panel_html) as render:
            from datetime import datetime
            clock.now.return_value = datetime(2026, 1, 1, 23, 59)
            app.panel_html()
            clock.now.return_value = datetime(2026, 1, 2)
            app.panel_html()
            mug.config["presets_f"]["Tea"] = 134
            app.panel_html()
            self.assertEqual(render.call_count, 3)

    def test_standby_is_a_real_state_in_menu_panel_and_status(self):
        from simulator import SimMug

        self.pair()
        app = self.host()
        mug = app.controllers["primary"]
        mug.connected = True
        mug.data = SimMug(0).data
        mug.data.current_temp = 24.45
        mug.data.liquid_level = 6
        for state, label in [(LiquidState.STANDBY, "Standby"), (LiquidState.EMPTY, "Empty"),
                             (LiquidState.FILLING, "Filling"), (LiquidState.STANDBY, "Standby")]:
            mug.data.liquid_state = state
            mug._render_items()
            self.assertEqual(mug.title, label)
            snap = mug._status_snapshot()
            self.assertEqual(snap["liquid_state"], state.name.lower())
            self.assertEqual(snap["liquid_state_label"], label)
            self.assertIn(label, app.panel_html())
        self.assertEqual(menu.liquid_state_label(None), "Unknown")
        for state in LiquidState:
            self.assertEqual(menu.liquid_state_label(state), state.label)

    def test_headless_empty(self):
        app = self.host()
        self.assertIn("Add your first mug", app.panel_html())
        self.assertFalse(app.controllers)

    def test_duplicate_addresses_and_primary_binding(self):
        a,b = self.pair()
        with self.assertRaises(ValueError):
            self.registry.add("bb-22", "Other", "F")
        b.config["nickname"] = "Desk"
        with self.assertRaises(ValueError):
            self.registry.resolve("desk")
        atomic_json(self.primary, {"mug_address": "NEW"})
        with self.assertRaises(ValueError):
            Profiles(self.root, self.primary)

    def test_cli_requires_target_and_uses_its_units(self):
        a,b = self.pair()
        with patch.object(cli, "Profiles", return_value=self.registry), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.cli(["--heating-off"])
            atomic_json(b.root/"status.json", dict(address=b.address, connected=True, updated_ts=time.time()))
            self.assertEqual(cli.cli(["--mug","Kitchen","--set-temp","55"]), 0)
        self.assertFalse(list(commands(a.root)))
        self.assertEqual(list(commands(b.root)),[dict(address=b.address,cmd="set_temp",temp_c=55)])

    def test_same_timestamp_history_and_restart(self):
        a,b = self.pair()
        app = self.host()
        ts = int(time.time()) - 150
        for p, level in [(a, 22), (b, 12)]:
            m = app.controllers[p.key]
            m.persistence.submit(m.tracker.mark_pour, ts)
            m.persistence.submit(m.tracker.sample, dict(ts=ts,level=30,current_c=58))
            m.persistence.submit(m.tracker.sample, dict(ts=ts+60,level=level,current_c=56))
            m.persistence.submit(m.tracker.save_state)
        first = app.controllers[a.key]
        first.persistence.submit(first.tracker.mark_empty, ts+120)
        for p, level in [(a,22),(b,12)]:
            m = app.controllers[p.key]
            m.persistence.executor.submit(lambda: None).result(timeout=2)
            tracker = DrinkTracker(p.root)
            self.addCleanup(tracker.close)
            self.assertEqual(len(tracker.all_rows()),1)
            self.assertEqual(tracker.all_rows()[0]["end_level"],level)
            self.assertEqual(tracker.current is None, p == a)

    def test_two_live_sessions_and_stale_actions(self):
        a,b = self.pair()
        ready = {p.address:threading.Event() for p in (a,b)}
        closed = {p.address:threading.Event() for p in (a,b)}
        writes = []
        written = threading.Event()

        async def discover(address, timeout):
            return SimpleNamespace(address=address, name="Ember"), None

        class Transport:
            def __init__(self, device, info, use_metric):
                self.data = MugData(info)
                self.data.liquid_state = LiquidState.HEATING
                self.data.current_temp = 56
                self.data.target_temp = 60
                self.address = device.address
                self._client = SimpleNamespace(is_connected=True, start_notify=AsyncMock(),
                        read_gatt_char=AsyncMock(return_value=b""), write_gatt_char=AsyncMock())

            def register_callback(self, cb):
                self.callback = cb

            @asynccontextmanager
            async def connection(self):
                try:
                    yield self
                finally:
                    closed[self.address].set()

            async def update_initial(self):
                pass

            async def update_all(self):
                ready[self.address].set()

            async def update_queued_attributes(self):
                return []

            async def set_temperature_unit(self, unit):
                self.data.temperature_unit = unit

            async def get_target_temp(self):
                return self.data.target_temp

            async def set_target_temp(self, value):
                self.data.target_temp = value
                writes.append((self.address, value))
                written.set()

        self.enterContext(patch.object(mug_ble,"discover",discover))
        self.enterContext(patch.object(mug_ble,"EmberMug",Transport))
        app = self.host(simulate=True)
        for event in ready.values():
            self.assertTrue(event.wait(3))
        x, y = app.controllers.values()
        # The initial GATT read signals its event just before the controller publishes connected.
        self.wait_for(lambda: x.connected and y.connected)
        self.assertIsNot(x.loop, y.loop)
        self.assertIn("embermug://primary/set-temp/140", app.panel_html())
        app.handle_action_url(f"embermug://{b.key}/select")
        self.assertIn(f"embermug://{b.key}/heating-off", app.panel_html())
        app.handle_action_url("embermug://primary/heating-off")
        app.handle_action_url(f"embermug://{b.key}/set-temp/999")
        with self.assertLogs("ember-mug", level="WARNING"):
            asyncio.run_coroutine_threadsafe(y._execute_command(
                dict(cmd="set_temp", temp_c=49, address=a.address)), y.loop).result(timeout=2)
        app.handle_action_url(f"embermug://{b.key}/set-temp/140")
        self.assertTrue(written.wait(2))
        self.assertEqual(writes, [(b.address, 60)])
        x.hand_off(60)
        self.assertTrue(closed[a.address].wait(2))
        self.assertFalse(closed[b.address].is_set())
        self.assertTrue(y.connected)

    def test_panel_settings_scope_and_escaping(self):
        a,b = self.pair()
        b.config["nickname"] = '<Kitchen & "tea">'
        app = self.host()
        app.handle_action_url(f"embermug://{b.key}/select")
        app.handle_action_url(f"embermug://{b.key}/settings")
        self.assertIn('&lt;Kitchen &amp; &quot;tea&quot;&gt;', app.panel_html())
        self.assertEqual(app.panel_html().count('role="switch"'),4)
        app.handle_action_url("embermug://primary/toggle/notify_low_battery")
        app.handle_action_url(f"embermug://{b.key}/toggle/notify_on_perfect")
        app.handle_action_url(f"embermug://{b.key}/unit/F")
        saved = Profiles(self.root, self.primary)
        self.assertTrue(saved.resolve().config["notify_low_battery"])
        self.assertTrue(saved.resolve().config["notify_on_perfect"])
        self.assertFalse(saved.resolve(b.key).config["notify_on_perfect"])
        self.assertEqual(saved.resolve(b.key).config["temperature_unit"], "F")
        app.handle_action_url(f"embermug://{b.key}/select")
        self.assertFalse(app.in_settings)

    def test_setup_scan_deduplicates_connected_mug(self):
        existing = SimpleNamespace(address="AA",name="Ember")
        other = SimpleNamespace(address="BB",name="Ember")
        adv = SimpleNamespace(rssi=-40)
        scanner = SimpleNamespace(discovered_devices_and_advertisement_data={
            "aa": (existing,adv), "bb":(other,adv)})
        with patch.object(mug_ble,"connected_devices",AsyncMock(return_value=[existing])), \
             patch.object(mug_ble,"BleakScanner") as scan, patch.object(asyncio,"sleep",AsyncMock()):
            scan.return_value.__aenter__.return_value = scanner
            self.assertEqual(len(asyncio.run(mug_ble.scan_mugs())),2)

    def test_archive_restore_menu(self):
        first, other = self.pair()
        app = self.host()
        app.profiles.archive(first.key)
        app.detach(first.key)
        self.assertEqual(app.selected, other.key)
        self.assertNotIn(first.key, app.menu)
        app.restore(first.key)
        self.assertEqual(app.selected, first.key)
        self.assertIn(first.key, app.menu)
        self.assertEqual(len(app.controllers), 2)

    def wait_for(self, check, seconds=4):
        until = time.monotonic() + seconds
        while not check():
            if time.monotonic() >= until:
                self.fail("Simulation did not reach expected state")
            time.sleep(.02)

    def test_day_replay_uses_real_workers_and_separate_databases(self):
        from simulator import simulated_profiles
        self.registry = simulated_profiles(self.root, 5, True)
        day = self.registry.transports["primary"].day
        day.duration = .6
        scan = self.enterContext(patch("mug_ble.discover", side_effect=AssertionError("live scan")))
        notify = self.enterContext(patch("mug_ble.notify"))
        app = self.host(simulate=True)
        self.assertEqual(len(app.controllers), 5)
        self.wait_for(lambda: all(m.sim.cursor == 288 for m in app.controllers.values()))
        for m, ml in zip(app.controllers.values(), (304,216,131,260,347)):
            m.persistence.executor.submit(lambda: None).result()
            self.assertFalse(m.persistence.write_error)
            self.assertEqual([r["consumed_ml"] for r in m.tracker.all_rows()], [ml]*4)
            self.assertEqual(m._status_snapshot()["capacity_source"], "detected")
        self.assertIn("24-hour replay", app.panel_html())
        scan.assert_not_called()
        notify.assert_not_called()

    def test_control_readback_rejection_and_identification(self):
        from simulator import simulated_profiles
        self.registry = simulated_profiles(self.root, 2)
        app = self.host(simulate=True)
        mug, other = app.controllers.values()
        self.wait_for(lambda: mug.connected and other.connected)
        def send(coro):
            return asyncio.run_coroutine_threadsafe(coro, mug.loop).result(timeout=4)
        self.assertTrue(send(mug.control("temperature", 55, "first")))
        self.assertEqual(mug.command_result["id"], "first")
        mug.simulate("reject")
        self.assertFalse(send(mug.control("temperature", 58)))
        self.assertEqual(mug.data.target_temp, 55)
        self.assertEqual(mug.command_result["state"], "failed")
        for extra in ({"session":"old"}, {"expires":0}, {"address":other.profile.address}):
            send(mug._execute_command({"cmd":"set_temp","temp_c":57,**extra}))
        self.assertEqual(mug.data.target_temp, 55)
        self.assertTrue(send(mug.control("led", [100,22,90])))
        original = mug.data.led_colour
        self.assertTrue(send(mug.control("identify")))
        self.assertEqual(mug.sim.led_events[-1], original)
        self.assertEqual(len(mug.sim.led_events), 6)
        self.assertFalse(other.sim.led_events)
        self.assertTrue(send(mug.control("temperature", 0)))
        self.assertEqual(mug.data.target_temp, 0)

    def test_simulation_outage_is_local_and_recovers(self):
        from simulator import simulated_profiles
        self.registry = simulated_profiles(self.root, 2)
        app = self.host(simulate=True)
        mug, other = app.controllers.values()
        self.wait_for(lambda: mug.connected and other.connected and mug.last_seen)
        other_session = other.session_id
        for fault in ("dead", "disconnect"):
            old_session = mug.session_id
            mug.simulate(fault)
            self.wait_for(lambda: not mug.connected and mug.issue == "simulation")
            self.assertTrue(other.connected)
            self.assertIn("Reconnect", app.panel_html())
            mug.simulate("restore")
            self.wait_for(lambda: mug.connected and mug.session_id != old_session)
            self.assertIsNone(mug.issue)
        self.assertEqual(other_session, other.session_id)
        mug.persistence.executor.submit(lambda: None).result()
        self.assertTrue((mug.profile.root / "last-seen.json").exists())

    def test_edit_settings_rebuilds_menu_and_only_updates_selected_mug(self):
        self.pair()
        app = self.host()
        mug, other = app.controllers.values()
        values = dict(presets_f={"Tea":130}, schedule=[], capacity_ml=280)
        with patch("menu.preferences.edit", return_value=values):
            mug.edit_preferences(None)
        mug.persistence.executor.submit(lambda: None).result()
        self.assertEqual(mug.tracker.capacity_ml, 280)
        self.assertEqual(list(mug.preset_items), ["Tea"])
        self.assertFalse(mug.schedule_rule_items)
        self.assertEqual(Profiles(self.root, self.primary).resolve().config["presets_f"], {"Tea":130})
        self.assertNotEqual(other.profile.capacity, 280)

    def test_handoff_interrupts_scan_without_connecting(self):
        self.registry.add("AA", "Desk", "F")
        scanning, cancelled = threading.Event(), threading.Event()
        async def scan(*args):
            scanning.set()
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.set()
        self.enterContext(patch.object(mug_ble, "discover", scan))
        connect = self.enterContext(patch.object(mug_ble, "EmberMug"))
        mug = self.host(simulate=True).controllers["primary"]
        self.assertTrue(scanning.wait(2))
        mug.hand_off(30)
        self.assertTrue(cancelled.wait(2))
        self.assertFalse(mug.connected)
        connect.assert_not_called()

    def test_handoff_expires_without_requiring_ui_callback(self):
        from simulator import simulated_profiles
        self.registry = simulated_profiles(self.root, 2)
        mug, other = self.host(simulate=True).controllers.values()
        self.wait_for(lambda: mug.connected and other.connected)
        before = other.session_id
        mug.hand_off(.4)
        self.wait_for(lambda: not mug.connected)
        self.wait_for(lambda: mug.connected and not mug.paused_until)
        self.assertEqual(other.session_id, before)
        self.assertTrue(other.connected)
