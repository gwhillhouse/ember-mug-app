"""The shared status item and the per-mug controllers."""
from __future__ import annotations
import asyncio
import subprocess
import sys
import threading
import uuid
import time
from datetime import datetime, timedelta
from typing import Optional, Any
from settings import (APP_NAME, __version__, MIN_TEMP_C, MAX_TEMP_C, MIN_TEMP_F,
                      MAX_TEMP_F, SUPPORT_DIR, LOG_PATH, CONFIG_PATH,
                      LED_COLOURS, c_to_f, f_to_c, log, read_status_file,
                      setup_logging, stepped_target, repair_login, set_login_item, login_item_installed)
from scheduler import schedule_rule_for
from runtime import RenderGate, Persistence
from storage import atomic_json
from history import CoasterWatch, TemperatureHistory
from mug_ble import BluetoothSession, Phase, scan_mugs
from profiles import Profiles
from diagnostics import report
from simulator import SCENARIOS
import menu_display
import preferences
import updates
import dashboard
import rumps
from ember_mug.consts import LiquidState, TemperatureUnit
from ember_mug.data import Colour, MugData
from ember_mug.mug import EmberMug
from AppKit import (
    NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered,
    NSImage, NSMakeRect, NSWindow,
)
from PyObjCTools import AppHelper
from views import (
    HAVE_WEBKIT, WINDOW_STYLE, HistoryView, PopoverController, SetupWindowController, show_window,
)


def liquid_state_label(state):
    # STANDBY is zero. Only a missing value means no state was reported.
    return state.label if state is not None else "Unknown"


class EmberMenuBar(rumps.App):
    """One macOS status item. Each submenu owns a permanently bound mug controller."""
    def __init__(self, profiles=None):
        self.profiles = profiles if profiles is not None else Profiles(SUPPORT_DIR, CONFIG_PATH)
        self.profiles.bind_primary()
        self.controllers = {}
        self.selected = None
        self.in_settings = False
        self._popover = self._setup_controller = None
        self._status_button = self._cup_image = None
        self._has_symbol = None
        super().__init__(APP_NAME, title="Ember", quit_button=None)
        self.login_item = rumps.MenuItem("Start at Login", callback=self.toggle_login_item)
        self.login_item.state = int(login_item_installed())
        self.anchor = "Simulator" if self.profiles.simulated else "Add Mug…"
        tools = [rumps.MenuItem("Simulator")] if self.profiles.simulated else [
            rumps.MenuItem("Add Mug…", callback=self.open_setup),
            ["Simulator", [rumps.MenuItem("Try Five Mugs", callback=lambda _: self.launch_demo(False)),
                           rumps.MenuItem("Replay a Day in 30 Seconds", callback=lambda _: self.launch_demo(True))]],
            self.login_item, rumps.MenuItem("Open Log", callback=self.open_log)]
        self.archive_menu = rumps.MenuItem("Archived Mugs")
        self.checking_updates = False
        self.menu = tools + [
            self.archive_menu, rumps.separator,
            rumps.MenuItem("Settings…", callback=self.settings, key=","),
            rumps.MenuItem("Check for Updates…", callback=self.check_for_updates),
            rumps.separator, rumps.MenuItem("Quit", callback=self.quit, key="q"),
        ]
        self.refresh_archives()
        for profile in self.profiles.items.values():
            self.attach(profile)
        self._startup_timer = rumps.Timer(self._after_launch, 0.5)
        self._startup_timer.start()
        self._panel_timer = rumps.Timer(self.refresh_visible, 1)
        self._panel_timer.start()

    def settings(self, _):
        if self.selected:
            self.controllers[self.selected].edit_preferences(None)
        elif not self.profiles.simulated:
            self.open_setup(None)
        else:
            rumps.alert("No mug selected", "Restore a mug from Archived Mugs to edit its settings.")

    def check_for_updates(self, _):
        if self.checking_updates:
            return
        self.checking_updates = True
        item = self.menu["Check for Updates…"]
        item.title = "Checking for Updates…"

        def run():
            try:
                latest = updates.check()
            except Exception:
                log.warning("Release check failed", exc_info=True)
                AppHelper.callAfter(self._checked, item, None, True)
            else:
                AppHelper.callAfter(self._checked, item, latest, False)

        threading.Thread(target=run, name="ember-updates", daemon=True).start()

    def _checked(self, item, latest, failed):
        self.checking_updates = False
        item.title = "Check for Updates…"
        if failed:
            title = "Couldn’t check for updates"
            message = "Check your connection or view the latest release on GitHub."
        elif latest:
            title = f"Ember Mug {latest} is available"
            message = f"You’re using {__version__}. View the release on GitHub to download the update."
        else:
            rumps.alert("You’re up to date", f"Ember Mug {__version__} is installed.")
            return
        if rumps.alert(title, message, ok="View Release", cancel="Later") == 1:
            subprocess.Popen(["open", updates.RELEASES])

    def refresh_visible(self, _):
        if self._popover and not self.in_settings and self._popover.popover.isShown():
            self._popover.maybe_refresh()

    def refresh_archives(self):
        if self.archive_menu:
            self.archive_menu.clear()
        if not self.profiles.archived:
            self.archive_menu.add("No archived mugs")
        for key, p in self.profiles.archived.items():
            self.archive_menu.update([[f"{p.label} · {p.address[-6:]}", [
                rumps.MenuItem("Restore Mug", callback=lambda _, k=key: self.restore(k)),
                rumps.MenuItem("View Drink Log…", callback=lambda _, item=p: self.archived_log(item))]]])

    def archived_log(self, profile):
        from tracker import DrinkTracker
        from contextlib import closing
        with closing(DrinkTracker(profile.root, capacity_ml=profile.capacity)) as tracker:
            rows = tracker.all_rows()
            page = dashboard.render_html(rows, tracker.daily_summary(rows=rows),
                         use_f=profile.config["temperature_unit"] == "F", mug={"name":profile.label})
        path = profile.root / "drink-log.html"
        path.write_text(page)
        subprocess.Popen(["open", str(path)])

    def restore(self, key):
        profile = self.profiles.restore(key)
        self.attach(profile)
        self.refresh_archives()
        self.show_profile(key)

    def detach(self, key):
        mug = self.controllers.pop(key)
        mug.stop_bluetooth()
        mug.close()
        del self.menu[key]
        if self.selected == key:
            self.in_settings = False
            self.selected = next(iter(self.controllers), None)
        for other in self.controllers.values():
            other.item.state = int(other.profile.key == self.selected)
        self.refresh_archives()
        self.update_title()
        if self._popover:
            self._popover.popover.performClose_(None)

    def request_archive(self, key):
        if key not in self.controllers:
            return
        from AppKit import NSAlert, NSAlertFirstButtonReturn
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Archive " + self.controllers[key].display_name + "?")
        alert.setInformativeText_("Disconnect this mug and keep its settings and drinks in Archived Mugs.")
        alert.addButtonWithTitle_("Archive")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != NSAlertFirstButtonReturn:
            return
        self.profiles.archive(key)
        self.detach(key)

    def launch_demo(self, replay):
        from settings import SCRIPT_DIR
        import os
        env = dict(os.environ)
        env.pop("EMBER_MUG_LAUNCHER", None)
        subprocess.Popen([sys.executable, str(SCRIPT_DIR / "ember_mug_app.py"),
                          "--replay-day" if replay else "--simulate"], env=env)

    def attach(self, profile):
        controller = MugController(self, profile)
        self.controllers[profile.key] = controller
        self.menu.insert_before(self.anchor, controller.item)
        self.selected = self.selected or profile.key
        controller.start()

    def update_title(self):
        active = self.controllers.get(self.selected)
        if active is None:
            symbol, text = True, "Demo" if self.profiles.simulated else "Ember"
            description = APP_NAME
        else:
            symbol, text = menu_display.format_item(
                active.config["menu_bar_fields"], active.config["menu_icon"].strip(),
                active.profile.label, active.use_f, active.menu_reading(),
                multiple=len(self.controllers) > 1, simulated=self.profiles.simulated)
            description = f"{active.profile.label} · {active.title}"
        button = self._status_button
        if button is not None:
            if symbol != self._has_symbol:
                button.setImage_(self._cup_image if symbol else None)
                self._has_symbol = symbol
            # NSImageLeft, NSImageOnly or NSNoImage. Restore text after icon-only mode.
            button.setImagePosition_((2 if text else 1) if symbol and self._cup_image is not None else 0)
            button.setToolTip_(description)
            button.setAccessibilityLabel_(description)
        if symbol and self._cup_image is None:
            text = ("Ember " + text).strip()
        if text != self.title:
            self.title = text

    def panel_html(self):
        if not self.selected:
            return dashboard.empty_panel(self.profiles.simulated, bool(self.profiles.archived))
        current = self.controllers[self.selected]
        if self.in_settings:
            return dashboard.settings_panel(current._status_snapshot(), current.config)
        return current.panel_html()

    def show_profile(self, key):
        if key not in self.controllers:
            return
        self.in_settings = False
        self.selected = key
        for mug in self.controllers.values():
            mug.item.state = int(mug.profile.key == key)
        self.update_title()
        if self._popover:
            if self._popover.popover.isShown():
                self._popover.reload()
            else:
                self._popover.toggle()

    def handle_action_url(self, url):
        path = url.removeprefix("embermug://").strip("/")
        if path == "demo" and not self.profiles.simulated:
            self.launch_demo(False)
            return
        if path == "add":
            self.open_setup(None)
            return
        key, _, action = path.partition("/")
        if key not in self.controllers:
            return
        if action == "select":
            self.show_profile(key)
            return
        # A delayed event from an old WebView page must never control a new selection.
        if key != self.selected:
            return
        controller = self.controllers[key]
        if action.startswith("sim/") and controller.sim:
            controller.simulate(action[4:])
            return
        if action == "settings":
            self.in_settings = True
        elif action == "editor" or (self.in_settings and action in ("archive", "replace")):
            self.in_settings = False
            if self._popover:
                self._popover.popover.performClose_(None)
            if action == "archive":
                AppHelper.callAfter(self.request_archive, key)
            elif action == "replace":
                AppHelper.callAfter(self.open_setup, None, key)
            else:
                AppHelper.callAfter(controller.edit_preferences, None)
            return
        elif self.in_settings:
            toggles = {
                "notify_on_perfect": controller.toggle_notify_perfect,
                "notify_left_behind": controller.toggle_notify_left_behind,
                "notify_low_battery": controller.toggle_notify_battery,
                "auto_schedule": controller.toggle_auto_schedule,
            }
            if action in ("unit/C", "unit/F"):
                controller.set_unit(action[-1])
            elif action.startswith("toggle/") and action[7:] in toggles:
                toggles[action[7:]](None)
            elif action in ("config", "rename"):
                if self._popover:
                    self._popover.popover.performClose_(None)
                AppHelper.callAfter(controller.open_config if action == "config" else controller.edit_label, None)
        elif action == "identify":
            controller.identify(None)
        elif action == "diagnostics":
            controller.diagnostics(None)
        elif action == "open-log":
            controller.open_drink_log(None)
        elif action == "reconnect":
            controller.reconnect(None)
        elif controller.connected and not controller.paused_until:
            if action == "heating-off":
                controller.heating_off(None)
            elif action in ("step/up", "step/down"):
                if controller.command_result.get("state") == "pending":
                    return
                current = getattr(controller.data, "target_temp", None)
                value = stepped_target(current, controller.use_f, action[5:])
                if value is not None:
                    controller.set_target_c(value)
            elif action.startswith("set-temp/"):
                value = action.removeprefix("set-temp/")
                for preset in controller.config["presets_f"].values():
                    if value == str(preset):
                        controller.set_target_c(f_to_c(preset))
                        break
        if self._popover and self._popover.popover.isShown():
            if self.in_settings or action == "reconnect":
                self._popover.reload()
            else:
                self._popover.maybe_refresh()

    def toggle_login_item(self, _):
        try:
            set_login_item(not login_item_installed())
        except Exception as e:
            rumps.alert("Start at Login", str(e))
        self.login_item.state = int(login_item_installed())

    def open_setup(self, _, replacing=None):
        if self.profiles.simulated:
            return
        if self._popover:
            self._popover.popover.performClose_(None)
        if self._setup_controller is None:
            self._setup_controller = SetupWindowController.alloc().initWithApp_(self)
        self._setup_controller.show(replacing)

    def submit_setup_scan(self, callback):
        def run():
            try:
                found = asyncio.run(scan_mugs())
                AppHelper.callAfter(callback, found, None)
            except Exception as e:
                log.exception("Setup scan failed")
                AppHelper.callAfter(callback, [], str(e) or type(e).__name__)
        threading.Thread(target=run, daemon=True, name="ember-scan").start()

    def open_log(self, _):
        subprocess.Popen(["open", "-a", "Console", str(LOG_PATH)])

    def shutdown(self):
        for mug in self.controllers.values():
            mug.stop_bluetooth()
        for mug in self.controllers.values():
            mug.close()

    def quit(self, _=None):
        self.shutdown()
        rumps.quit_application()

    def _after_launch(self, timer: rumps.Timer) -> None:
        """Runs once the NSApplication loop is up: install the icon, open setup on first run."""
        nsapp = getattr(self, "_nsapp", None)
        item = getattr(nsapp, "nsstatusitem", None)
        if item is None:
            return
        timer.stop()
        self._status_button = item.button()
        self._cup_image = NSImage.imageWithSystemSymbolName_accessibilityDescription_("cup.and.saucer.fill", APP_NAME)
        if self._cup_image is not None:
            self._cup_image.setTemplate_(True)
        self.update_title()
        if HAVE_WEBKIT:
            try:
                self._popover = PopoverController.alloc().initWithApp_(self)
                item.setMenu_(None)
                button = item.button()
                button.setTarget_(self._popover)
                button.setAction_("statusClicked:")
                button.sendActionOn_((1 << 2) | (1 << 4))  # left mouse up | right mouse up
                log.info("Popover ready: left-click for the panel, right-click for the menu")
            except Exception:  # noqa: BLE001
                log.exception("Popover setup failed; using the plain menu")
                self._popover = None
        if not self.controllers and not self.profiles.archived:
            self.open_setup(None)

    def show_menu(self) -> None:
        item = self._nsapp.nsstatusitem
        item.setMenu_(self._menu._menu)
        item.button().performClick_(None)
        AppHelper.callAfter(lambda: item.setMenu_(None))


class MugController(BluetoothSession):
    def __init__(self, host, profile):
        self.host, self.profile = host, profile
        self.sim = host.profiles.transports.get(profile.key)
        self.init_controls()
        self.session_id = uuid.uuid4().hex
        self.issue, self.attempts = None, 0
        seen = read_status_file(profile.root / "last-seen.json") or {}
        self.last_seen = self._saved_seen = seen.get("ts", 0)
        self.last_battery = self._saved_battery = seen.get("battery")
        self.config = profile.config
        self.status_path = profile.root / "status.json"
        self.title = "…"
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.mug: Optional[EmberMug] = None
        self.data: Optional[MugData] = None
        self.connected = False
        self.status_text = "Starting…"
        self.paused_until: float = 0.0  # "hand off to phone" — don't reconnect until then
        self._seen_but_refused = False
        self.battery_temp_c: Optional[float] = None
        self._reconnect_requested = asyncio.Event()
        self._stop = threading.Event()
        self._last_liquid_state: Optional[LiquidState] = None
        self.coaster = CoasterWatch()
        self.model_source = "unknown"
        self._low_battery_notified = False
        self._left_behind_since: Optional[float] = None   # when the drink was last seen dropping
        self._left_behind_level: Optional[int] = None
        self._left_behind_notified = False
        self.phase = Phase.STARTING
        self.gate = RenderGate(AppHelper.callAfter, self._render)
        hours = float(self.config["history_hours"])
        self.persistence = Persistence(profile.root, hours, self._render_later, profile.capacity)
        self.history = TemperatureHistory(hours, self.persistence)
        self._panel_cache = None
        self.tracker = self.persistence.tracker
        self.eta_seconds: Optional[float] = None
        self._history_window: Optional[Any] = None
        self._history_view: Optional[Any] = None

        # --- menu ---
        self.result_item = rumps.MenuItem("No commands sent")
        self.status_item = rumps.MenuItem("Status: Starting…")
        self.today_item = rumps.MenuItem("Today: —")
        self.battery_item = rumps.MenuItem("Battery: --")
        self.liquid_item = rumps.MenuItem("Liquid: --")
        self.current_item = rumps.MenuItem("Current: --")
        self.target_item = rumps.MenuItem("Target: --")
        self.eta_item = rumps.MenuItem("Ready in: --")
        self.led_item = rumps.MenuItem("LED: --")

        self.led_items: dict[tuple[int, int, int], rumps.MenuItem] = {}
        led_menu = []
        for label, rgb in LED_COLOURS:
            item = rumps.MenuItem(label, callback=self._make_led_cb(rgb))
            self.led_items[rgb] = item
            led_menu.append(item)

        self.info_name_item = rumps.MenuItem("Name: --")
        self.info_model_item = rumps.MenuItem("Model: --")
        self.info_serial_item = rumps.MenuItem("Serial: --")
        self.info_firmware_item = rumps.MenuItem("Firmware: --")
        self.info_address_item = rumps.MenuItem("Address: --")
        self.info_unit_item = rumps.MenuItem("Mug display unit: --")
        self.info_battery_temp_item = rumps.MenuItem("Battery temperature: --")
        info_menu = [
            self.info_name_item, self.info_model_item, self.info_serial_item, self.info_firmware_item,
            self.info_address_item, self.info_unit_item, self.info_battery_temp_item, rumps.separator,
            rumps.MenuItem("Rename Mug…", callback=self.rename_mug),
        ]

        self.temp_menu = rumps.MenuItem("Set Temperature")
        self.rules_menu = rumps.MenuItem("Schedule")
        self.build_choices()

        self.unit_f_item = rumps.MenuItem("Fahrenheit (°F)", callback=lambda _: self.set_unit("F"))
        self.unit_c_item = rumps.MenuItem("Celsius (°C)", callback=lambda _: self.set_unit("C"))
        self.notify_perfect_item = rumps.MenuItem("When drink reaches target", callback=self.toggle_notify_perfect)
        self.notify_battery_item = rumps.MenuItem("Low battery", callback=self.toggle_notify_battery)
        self.notify_left_behind_item = rumps.MenuItem("Drink left untouched", callback=self.toggle_notify_left_behind)
        self.handoff_item = rumps.MenuItem("Hand Off to Phone (30 min)", callback=self.toggle_handoff)

        self.item = rumps.MenuItem(profile.key)
        if self.sim:
            self.item.update([["Simulate", [rumps.MenuItem(label, callback=lambda _, event=k: self.simulate(event))
                                              for k, label in SCENARIOS.items()]]])
        self.item.update([
            rumps.MenuItem("Show in Panel", callback=lambda _: host.show_profile(profile.key)),
            rumps.MenuItem("Edit Display Name…", callback=self.edit_label),
            self.status_item, self.result_item,
            rumps.MenuItem("Identify Mug", callback=self.identify),
            rumps.MenuItem("Diagnostics…", callback=self.diagnostics),
            self.today_item,
            rumps.separator,
            self.battery_item, self.liquid_item, self.current_item, self.target_item, self.eta_item, self.led_item,
            rumps.separator,
            self.temp_menu,
            ["LED Colour", led_menu],
            self.rules_menu,
            ["Mug Info", info_menu],
            rumps.MenuItem("Drink Log…", callback=self.open_drink_log),
            rumps.MenuItem("Temperature History…", callback=self.show_history),
            rumps.separator,
            ["Units", [self.unit_f_item, self.unit_c_item]],
            ["Notifications", [self.notify_perfect_item, self.notify_battery_item, self.notify_left_behind_item]],
            rumps.MenuItem("Edit Mug Settings…", callback=self.edit_preferences),
            rumps.separator,
            rumps.MenuItem("Archive Mug…", callback=lambda _: host.request_archive(profile.key)),
            self.handoff_item,
            rumps.MenuItem("Reconnect", callback=self.reconnect),
        ])
        if not self.sim:
            self.item.add(rumps.MenuItem("Replace Mug…", callback=lambda _: host.open_setup(None, profile.key)))
        self._refresh_settings_marks()

    @property
    def display_name(self):
        return f"{self.profile.label} · {self.profile.address[-6:]}"

    def build_choices(self):
        for sub in (self.temp_menu, self.rules_menu):
            if sub:
                sub.clear()
        self.preset_items: dict[str, rumps.MenuItem] = {}
        temp_menu = []
        for label, temp_f in self.config["presets_f"].items():
            item = rumps.MenuItem(self._preset_title(label, temp_f), callback=self._make_preset_cb(temp_f))
            self.preset_items[label] = item
            temp_menu.append(item)
        temp_menu += [rumps.separator, rumps.MenuItem("Custom…", callback=self.custom_temperature), rumps.MenuItem("Heating Off", callback=self.heating_off)]

        self.schedule_rule_items: list[rumps.MenuItem] = []
        schedule_menu = []
        for rule in self.config["schedule"]:
            item = rumps.MenuItem(self._rule_title(rule))
            self.schedule_rule_items.append(item)
            schedule_menu.append(item)
        self.auto_schedule_item = rumps.MenuItem("Apply automatically on refill", callback=self.toggle_auto_schedule)
        schedule_menu += [rumps.separator, self.auto_schedule_item, rumps.MenuItem("Apply now", callback=self.apply_schedule_now), rumps.MenuItem("Edit Presets & Schedule…", callback=self.edit_preferences)]

        self.temp_menu.update(temp_menu)
        self.rules_menu.update(schedule_menu)

    def edit_preferences(self, _):
        values = preferences.edit(self.profile, len(self.host.controllers) > 1)
        if values is not None:
            old = self.config.copy()
            self.config.update(values)
            try:
                self.profile.save()
            except OSError as exc:
                self.config.update(old)
                rumps.alert("Could not save settings", str(exc))
                return
            if old["temperature_unit"] != self.config["temperature_unit"] and self.connected and self.config["sync_unit_to_mug"]:
                self._submit(self._sync_unit())
            self.persistence.submit(self.tracker.set_capacity, self.profile.capacity, refresh=True)
            self.build_choices()
            self._refresh_settings_marks()
            self._render()

    def edit_label(self, _):
        response = rumps.Window("Name on this Mac", "Edit Display Name", default_text=self.profile.label,
                                ok="Save", cancel="Cancel", dimensions=(300, 24)).run()
        if response.clicked:
            self.config["nickname"] = response.text.strip()[:32]
            self.profile.save()
            self._render()

    def simulate(self, event):
        if self.sim and event in SCENARIOS and self.loop:
            def apply():
                self.sim.action(event)
                if self.sim.fault or not self.connected:
                    self._reconnect_requested.set()
                self._render_later()
            self.loop.call_soon_threadsafe(apply)

    def start(self):
        self._render()
        self._ble_thread = threading.Thread(target=self._run_ble_thread, name="ble-" + self.profile.key, daemon=True)
        self._ble_thread.start()

    def panel_html(self) -> str:
        # Published rows are replaced, never mutated, by the persistence worker.
        rows = self.tracker.all_rows()
        now = datetime.now()
        status = self._panel_status(self.data)
        mugs = [status if mug is self else mug._navigation_status(mug.data)
                for mug in self.host.controllers.values()]
        presets = dict(self.config["presets_f"])
        inputs = (now.date(), time.tzname, status, mugs, tuple(presets.items()))
        cached = self._panel_cache
        if cached and rows is cached[0] and inputs == cached[1]:
            return cached[2]
        daily = self.tracker.daily_summary(day=now, rows=rows)
        yesterday = self.tracker.daily_summary(day=now - timedelta(days=1), rows=rows)
        page = dashboard.render_panel_html(rows, daily, status, use_f=self.use_f,
                                           presets_f=presets, yesterday=yesterday, mugs=mugs)
        self._panel_cache = rows, inputs, page
        return page

    @property
    def use_f(self) -> bool:
        return self.config["temperature_unit"] == "F"

    def fmt_temp(self, temp_c: float, decimals: int = 0) -> str:
        if self.use_f:
            return f"{c_to_f(temp_c):.{decimals}f}°F"
        return f"{temp_c:.{max(decimals, 1)}f}°C"

    def _preset_title(self, label: str, temp_f: int) -> str:
        return f"{label} ({self.fmt_temp(f_to_c(temp_f))})"

    def _rule_title(self, rule: dict[str, Any]) -> str:
        return f"{rule.get('label', 'Rule')}: {rule.get('start', '?')}–{rule.get('end', '?')} → {self.fmt_temp(f_to_c(float(rule.get('temp_f', 0))))}"

    # ----------------------------------------------------------- callbacks --

    def _make_preset_cb(self, temp_f: int):
        return lambda _: self.set_target_c(f_to_c(temp_f))

    def _make_led_cb(self, rgb: tuple[int, int, int]):
        return lambda _: self.set_led(rgb)

    def custom_temperature(self, _) -> None:
        if not self._require_connection():
            return
        unit = "°F" if self.use_f else "°C"
        lo, hi = (MIN_TEMP_F, MAX_TEMP_F) if self.use_f else (MIN_TEMP_C, MAX_TEMP_C)
        current = ""
        if self.data and self.data.target_temp:
            current = f"{c_to_f(self.data.target_temp):.0f}" if self.use_f else f"{self.data.target_temp:.1f}"
        response = rumps.Window(f"Target temperature ({lo:g}–{hi:g}{unit}):", "Set Custom Temperature", default_text=current, ok="Set", cancel="Cancel", dimensions=(300, 24)).run()
        if not response.clicked:
            return
        try:
            value = float(response.text.strip().rstrip("°FCfc "))
        except ValueError:
            rumps.alert("Invalid Input", "Enter a number.")
            return
        temp_c = f_to_c(value) if self.use_f else value
        if not (MIN_TEMP_C - 0.2 <= temp_c <= MAX_TEMP_C + 0.2):
            rumps.alert("Out of Range", f"Ember mugs heat between {lo:g} and {hi:g}{unit}.")
            return
        self.set_target_c(temp_c)

    def heating_off(self, _) -> None:
        if self._require_connection():
            self.set_target_c(0)

    def set_target_c(self, temp_c: float) -> None:
        if not self._require_connection():
            return
        if temp_c != 0:
            temp_c = max(MIN_TEMP_C, min(MAX_TEMP_C, temp_c))
        self._submit(self.control("temperature", temp_c))

    def set_led(self, rgb):
        if self._require_connection():
            self._submit(self.control("led", rgb))

    def identify(self, _):
        if self._require_connection():
            self._submit(self.control("identify"))

    def diagnostics(self, _):
        path = self.profile.root / "diagnostics.json"
        atomic_json(path, report(self._status_snapshot()))
        subprocess.Popen(["open", "-t", str(path)])

    def set_unit(self, unit: str, render: bool = True) -> None:
        self.config["temperature_unit"] = unit
        self.profile.save()
        for label, item in self.preset_items.items():
            item.title = self._preset_title(label, self.config["presets_f"][label])
        for item, rule in zip(self.schedule_rule_items, self.config["schedule"]):
            item.title = self._rule_title(rule)
        self._refresh_settings_marks()
        if self.connected and self.config["sync_unit_to_mug"]:
            self._submit(self._sync_unit())
        if render:
            self._render()

    async def _sync_unit(self) -> None:
        if self.mug is None:
            return
        desired = TemperatureUnit.FAHRENHEIT if self.use_f else TemperatureUnit.CELSIUS
        if self.mug.data.temperature_unit != desired:
            await self.mug.set_temperature_unit(desired)
            log.info("Mug display unit set to %s", desired.value)
            self._render_later()

    def rename_mug(self, _) -> None:
        if not self._require_connection():
            return
        if not self.can_rename:
            rumps.alert("Device name unavailable", "Use Edit Display Name to rename this mug on your Mac.")
            return
        current = getattr(self.data, "name", "") or ""
        response = rumps.Window("New name (up to 16 characters):", "Rename Mug", default_text=current, ok="Rename", cancel="Cancel", dimensions=(300, 24)).run()
        if response.clicked and response.text.strip():
            self._submit(self._write_name(response.text.strip()))

    async def _write_name(self, name: str) -> None:
        if not self.connected or not self.mug or not self.can_rename:
            return
        await self.mug.set_name(name)
        log.info("Mug renamed to %r", name)
        self._render_later()

    def toggle_notify_perfect(self, _) -> None:
        self.config["notify_on_perfect"] = not self.config["notify_on_perfect"]
        self.profile.save()
        self._refresh_settings_marks()

    def toggle_notify_left_behind(self, _) -> None:
        self.config["notify_left_behind"] = not self.config.get("notify_left_behind", True)
        self.profile.save()
        self._refresh_settings_marks()

    def toggle_notify_battery(self, _) -> None:
        self.config["notify_low_battery"] = not self.config["notify_low_battery"]
        self.profile.save()
        self._refresh_settings_marks()

    def toggle_auto_schedule(self, _) -> None:
        self.config["auto_schedule"] = not self.config["auto_schedule"]
        self.profile.save()
        self._refresh_settings_marks()

    def apply_schedule_now(self, _) -> None:
        rule = schedule_rule_for(self.config)
        if rule is None:
            rumps.alert("Schedule", "No schedule rule covers the current time.")
            return
        self.set_target_c(f_to_c(float(rule["temp_f"])))

    def show_history(self, _) -> None:
        if self._history_window is None:
            self._history_window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, 640, 300), WINDOW_STYLE | 8, NSBackingStoreBuffered, False)
            self._history_window.setTitle_(f"{self.display_name} · Temperature history")
            self._history_window.setReleasedWhenClosed_(False)
            self._history_window.center()
            self._history_view = HistoryView.alloc().initWithFrame_app_(NSMakeRect(0, 0, 640, 300), self)
            self._history_view.setAutoresizingMask_(18)  # width + height sizable
            self._history_window.contentView().addSubview_(self._history_view)
        self._history_view.setNeedsDisplay_(True)
        show_window(self._history_window)

    def open_drink_log(self, _) -> None:
        out = self.profile.root / "drink-log.html"
        snap = self._status_snapshot()
        mug = {k: snap.get(k) for k in ("name", "model", "firmware", "serial")}
        mug["name"] = self.display_name
        use_f = self.use_f

        def export():
            try:
                rows = self.tracker.report_rows()
                out.write_text(dashboard.render_html(rows, self.tracker.daily_summary(rows=rows), use_f=use_f, mug=mug))
                subprocess.Popen(["open", str(out)])
            except Exception as exc:
                log.exception("drink log failed")
                AppHelper.callAfter(rumps.alert, "Drink Log", str(exc))

        self.persistence.submit(export)

    def open_config(self, _) -> None:
        if not self.profile.path.exists():
            self.profile.save()
        subprocess.Popen(["open", "-t", str(self.profile.path)])

    def toggle_handoff(self, _) -> None:
        if self.paused_until > time.time():
            self.take_back()
        else:
            self.hand_off(30 * 60)

    def hand_off(self, seconds: float) -> None:
        """Drop the connection and stay off the mug so the phone's Ember app can take it."""
        self.phase = Phase.PAUSED
        self.paused_until = time.time() + seconds
        self.status_text = f"Handed off to phone until {datetime.fromtimestamp(self.paused_until):%H:%M}"
        self.handoff_item.title = "Take Mug Back Now"
        log.info("Hand-off: pausing until %s", datetime.fromtimestamp(self.paused_until).isoformat(timespec="minutes"))
        self._render()
        if self.loop:
            self.loop.call_soon_threadsafe(self._reconnect_requested.set)

    def take_back(self) -> None:
        self.paused_until = 0.0
        self.handoff_item.title = "Hand Off to Phone (30 min)"
        self.reconnect(None)

    def reconnect(self, _) -> None:
        self.paused_until = 0.0
        self.handoff_item.title = "Hand Off to Phone (30 min)"
        if self.sim and self.sim.fault:
            self.simulate("restore")
            return
        self.status_text = "Reconnecting…"
        self._render()
        if self.loop:
            self.loop.call_soon_threadsafe(self._reconnect_requested.set)

    def close(self):
        self._ble_thread.join(timeout=3)
        self.persist_seen()
        self.persistence.close()
        self.status_path.unlink(missing_ok=True)

    def _require_connection(self) -> bool:
        if self.connected and self.mug is not None and not self.paused_until:
            return True
        rumps.alert("Not Connected", "The mug isn't connected yet. Wake it (lift it or put it on the coaster) and try again.")
        return False

    def _submit(self, coro) -> None:
        if not self.loop:
            coro.close()
            return

        def done(fut: asyncio.Future) -> None:
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001
                log.error("Command failed: %s", e)
                AppHelper.callAfter(rumps.alert, "Mug Error", str(e))

        asyncio.run_coroutine_threadsafe(coro, self.loop).add_done_callback(done)

    def coaster_status(self, data):
        if not data.battery or not data.battery.on_charging_base:
            return None
        if self.coaster.stalled:
            return "Check coaster"
        if data.liquid_state in (LiquidState.HEATING, LiquidState.TARGET_TEMPERATURE, LiquidState.COOLING):
            return "Keeping warm"
        if data.battery.percent >= 100:
            return "Fully charged"
        return "On coaster"

    def _battery_text(self, data: MugData) -> str:
        if not data.battery:
            return "Battery: --"
        text = f"Battery: {data.battery.percent:.0f}%"
        trend = self.history.battery_trend()
        if data.battery.on_charging_base:
            text += " · " + self.coaster_status(data)
        elif trend and not trend["on_base"] and trend["rate_per_hour"] and trend["rate_per_hour"] < 0:
            hours_left = data.battery.percent / -trend["rate_per_hour"]
            text += f" · {trend['rate_per_hour']:.0f}%/h (~{hours_left:.1f} h left)"
        return text

    def _render_later(self) -> None:
        if not self._stop.is_set():
            self.gate.request()

    def _navigation_status(self, data):
        """The mug picker needs no history, diagnostics or battery calculations."""
        snap = {
            "key": self.profile.key, "label": self.profile.label,
            "address": self.profile.address, "unit": self.config["temperature_unit"],
            "connected": self.connected and not self.paused_until, "phase": self.phase.value,
        }
        if data and self.connected:
            snap.update(
                liquid_state=data.liquid_state.name.lower() if data.liquid_state is not None else None,
                liquid_state_label=liquid_state_label(data.liquid_state),
                current_c=round(data.current_temp, 2),
                current_f=round(c_to_f(data.current_temp), 1),
            )
        return snap

    def menu_reading(self):
        """Read only the current telemetry. Never use stale values during a handoff."""
        data = self.data
        if not self.connected or not data or self.paused_until:
            offline = "on phone" if self.paused_until else "…" if "…" in self.status_text else "--"
            return dict(connected=False, offline=offline)
        return dict(
            connected=True, current_c=data.current_temp, target_c=data.target_temp,
            liquid_state=data.liquid_state.name.lower() if data.liquid_state is not None else None,
            liquid_state_label=liquid_state_label(data.liquid_state),
            battery_percent=data.battery.percent if data.battery else None,
            charging=bool(data.battery and data.battery.on_charging_base),
            liquid_level_percent=min(100, max(0, data.liquid_level / 30 * 100)) if data.liquid_level is not None else None,
            eta_seconds=self.eta_seconds,
        )

    def _panel_status(self, data):
        snap = self._navigation_status(data)
        snap.update(
            last_seen=self.last_seen, last_battery=self.last_battery, status=self.status_text,
            command=dict(self.command_result), write_error=self.persistence.write_error,
        )
        if self.sim:
            snap.update(simulation=True, reject_next=self.sim.reject)
            if self.sim.day:
                snap["replay"] = max(0, self.sim.cursor) / 288
        if data and self.connected:
            snap.update(
                name=getattr(data, "name", None),
                battery_percent=data.battery.percent if data.battery else None,
                charging=data.battery.on_charging_base if data.battery else None,
                coaster_status=self.coaster_status(data),
                liquid_level_percent=round(min(100, data.liquid_level / 30 * 100)),
                target_c=round(data.target_temp, 2) if data.target_temp else 0,
                target_f=round(c_to_f(data.target_temp), 1) if data.target_temp else 0,
                led=data.led_colour.as_hex(),
                eta_seconds=round(self.eta_seconds) if self.eta_seconds else None,
            )
        return snap

    def _status_snapshot(self, daily=None) -> dict[str, Any]:
        data = self.data
        snap = self._panel_status(data)
        snap.update(
            session=self.session_id, attempts=self.attempts, issue=self.issue,
            command_state=snap["command"].get("state"), capacity_ml=self.profile.capacity,
            capacity_source=("manual" if self.config["capacity_ml"] else
                             "detected" if self.config["detected_capacity_ml"] else "estimate"),
            updated_at=datetime.now().isoformat(timespec="seconds"), updated_ts=time.time(),
        )
        if daily is None:
            daily = self.tracker.daily_summary()
        snap["today"] = {k: daily[k] for k in (
            "date", "cups", "consumed_ml", "first_pour", "last_pour",
            "avg_time_to_target_s", "abandoned", "in_progress",
        )}
        if data and self.connected:
            snap.update(
                model_source=self.model_source, can_rename=self.can_rename,
                model=data.model_info.name if data.model_info else None,
                serial=data.meta.serial_number if data.meta else None,
                firmware=data.firmware.version if data.firmware else None,
                battery_trend=self.history.battery_trend(), battery_temp_c=self.battery_temp_c,
                mug_display_unit=data.temperature_unit.value,
            )
        return snap

    def _render(self) -> None:
        if self._stop.is_set():
            return
        self._render_items()
        if self.connected:
            self.result_item.title = self.command_result.get("message","No commands sent")
        self.item.title = f"{self.display_name}   {self.title}"
        self.item.state = int(self.host.selected == self.profile.key)
        self.host.update_title()

    def _render_items(self):
        self.handoff_item.title = "Take Mug Back Now" if self.paused_until else "Hand Off to Phone (30 min)"
        data = self.data
        p = ""
        daily = self.tracker.daily_summary()
        self.today_item.title = self.tracker.today_line(self.use_f, daily)
        self.persistence.submit(atomic_json, self.status_path, self._status_snapshot(daily))
        if self._history_view is not None and self._history_window is not None and self._history_window.isVisible():
            self._history_view.setNeedsDisplay_(True)

        model = ""
        if data and data.model_info and data.model_info.model:
            model = f" · {data.model_info.name}"

        if not self.connected or data is None or self.paused_until:
            if self.paused_until > time.time():
                self.title = f"{p}on phone"
            else:
                self.title = f"{p}…" if "…" in self.status_text else f"{p}--"
            self.status_item.title = f"Status: {self.status_text}"
            if self.last_seen:
                self.result_item.title = "Last seen " + datetime.fromtimestamp(self.last_seen).strftime("%b %d at %H:%M")
            self.eta_item.title = "Ready in: --"
            self.current_item.title = "Current: —"
            self.target_item.title = "Target: —"
            self.battery_item.title = f"Last battery: {self.last_battery:.0f}%" if self.last_battery is not None else "Battery: —"
            self.liquid_item.title = "Liquid: —"
            return

        state = data.liquid_state
        state_label = liquid_state_label(state)
        temp = self.fmt_temp(data.current_temp)

        if state in (LiquidState.EMPTY, LiquidState.STANDBY, LiquidState.FILLING):
            self.title = f"{p}{state_label}"
        else:
            arrow = {LiquidState.HEATING: " ▲", LiquidState.COOLING: " ▼", LiquidState.TARGET_TEMPERATURE: " ✓"}.get(state, "")
            self.title = f"{p}{temp}{arrow}"

        self.status_item.title = f"Status: Connected{model}"
        self.battery_item.title = self._battery_text(data)

        level = ""
        if state not in (LiquidState.EMPTY, LiquidState.STANDBY, None) and data.liquid_level:
            level = f" · {min(100, data.liquid_level / 30 * 100):.0f}% full"
        self.liquid_item.title = f"Liquid: {state_label}{level}"
        self.current_item.title = f"Current: {self.fmt_temp(data.current_temp, 1)}"
        self.target_item.title = f"Target: {self.fmt_temp(data.target_temp)}" if data.target_temp else "Target: Heating off"

        if state == LiquidState.HEATING:
            if self.eta_seconds:
                minutes = max(1, round(self.eta_seconds / 60))
                self.eta_item.title = f"Ready in: ~{minutes} min"
            else:
                self.eta_item.title = "Ready in: estimating…"
        elif state == LiquidState.TARGET_TEMPERATURE:
            self.eta_item.title = "Ready in: now ✓"
        else:
            self.eta_item.title = "Ready in: --"

        colour = data.led_colour
        self.led_item.title = f"LED: {colour.as_hex()}"
        current_rgb = (colour.red, colour.green, colour.blue)
        for rgb, item in self.led_items.items():
            item.state = 1 if rgb == current_rgb else 0

        self.info_name_item.title = f"Name: {getattr(data, 'name', None) or '—'}"
        self.info_model_item.title = f"Model: {data.model_info.name if data.model_info else '—'}"
        self.info_serial_item.title = f"Serial: {data.meta.serial_number if data.meta else '—'}"
        if data.firmware:
            self.info_firmware_item.title = f"Firmware: {data.firmware.version} (hw {data.firmware.hardware}, boot {data.firmware.bootloader})"
        self.info_address_item.title = f"Address: {self.config['mug_address']}"
        self.info_unit_item.title = f"Mug display unit: {data.temperature_unit.value}"
        self.info_battery_temp_item.title = f"Battery temperature: {self.fmt_temp(self.battery_temp_c, 1)}" if self.battery_temp_c else "Battery temperature: --"

        active = schedule_rule_for(self.config)
        for item, rule in zip(self.schedule_rule_items, self.config["schedule"]):
            item.state = 1 if rule is active else 0

    def _refresh_settings_marks(self) -> None:
        self.unit_f_item.state = 1 if self.use_f else 0
        self.unit_c_item.state = 0 if self.use_f else 1
        self.notify_perfect_item.state = 1 if self.config["notify_on_perfect"] else 0
        self.notify_battery_item.state = 1 if self.config["notify_low_battery"] else 0
        self.notify_left_behind_item.state = 1 if self.config.get("notify_left_behind", True) else 0
        self.auto_schedule_item.state = 1 if self.config["auto_schedule"] else 0



def run_app(profiles=None):
    if profiles is None:
        setup_logging()
        repair_login()
    log.info("Starting %s %s (python %s)", APP_NAME, __version__, sys.version.split()[0])
    # Menu-bar-only: no Dock icon. Done in code rather than via LSUIElement so it works whether
    # we're launched from the .app bundle, a LaunchAgent, or plain `python ember_mug_app.py`.
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    EmberMenuBar(profiles).run()
