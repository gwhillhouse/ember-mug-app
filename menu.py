from __future__ import annotations
import asyncio
import subprocess
import sys
import threading
import time
from datetime import datetime
from typing import Optional, Any
from settings import (APP_NAME, __version__, MIN_TEMP_C, MAX_TEMP_C, MIN_TEMP_F,
                      MAX_TEMP_F, SUPPORT_DIR, STATUS_PATH, LOG_PATH, CONFIG_PATH,
                      LED_COLOURS, c_to_f, f_to_c, load_config, save_config, log,
                      setup_logging, set_login_item, login_item_installed)
from scheduler import schedule_rule_for
from runtime import RenderGate, Persistence
from storage import atomic_json
from history import TemperatureHistory
from ember_mug.utils import get_model_info_from_advertiser_data
from mug_ble import BluetoothSession, Phase
import dashboard
import rumps
from ember_mug.consts import LiquidState, TemperatureUnit
from ember_mug.data import Colour, MugData
from ember_mug.mug import EmberMug
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSBezierPath,
    NSBox,
    NSButton,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageSymbolConfiguration,
    NSImageView,
    NSMakeRect,
    NSPopUpButton,
    NSProgressIndicator,
    NSSegmentedControl,
    NSTextField,
    NSView,
    NSWindow,
    NSWorkspace,
)
from Foundation import NSObject, NSString, NSURL
from PyObjCTools import AppHelper
import objc

try:
    from AppKit import NSAppearance, NSPopover, NSScreen, NSViewController
    from WebKit import WKWebView, WKWebViewConfiguration

    HAVE_WEBKIT = True
except Exception:  # noqa: BLE001  (pyobjc-framework-WebKit not installed: fall back to the plain menu)
    HAVE_WEBKIT = False

WINDOW_STYLE = 1 | 2 | 4  # titled, closable, miniaturizable

def make_label(text: str, x: float, y: float, w: float, h: float, bold: bool = False, size: float = 13) -> Any:
    label = NSTextField.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
    label.setStringValue_(text)
    label.setBezeled_(False)
    label.setDrawsBackground_(False)
    label.setEditable_(False)
    label.setSelectable_(False)
    label.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    return label

def make_wrapping_label(text: str, x: float, y: float, w: float, h: float) -> Any:
    label = NSTextField.wrappingLabelWithString_(text)
    label.setFrame_(NSMakeRect(x, y, w, h))
    label.setSelectable_(False)
    return label

def make_button(title: str, x: float, y: float, w: float, h: float, target: Any, action: str) -> Any:
    button = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
    button.setTitle_(title)
    button.setBezelStyle_(1)  # rounded
    button.setTarget_(target)
    button.setAction_(action)
    return button

def show_window(window: Any) -> None:
    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    window.makeKeyAndOrderFront_(None)

# ----------------------------------------------------------- setup wizard --

class StepBadge(NSView):
    """A filled accent-colour circle with a step number in it."""

    def initWithFrame_number_(self, frame, number):
        self = objc.super(StepBadge, self).initWithFrame_(frame)
        if self is None:
            return None
        self.number = str(number)
        self.done = False
        return self

    def drawRect_(self, rect):
        bounds = self.bounds()
        (NSColor.systemGreenColor() if self.done else NSColor.controlAccentColor()).set()
        NSBezierPath.bezierPathWithOvalInRect_(bounds).fill()
        text = "✓" if self.done else self.number
        attrs = {NSFontAttributeName: NSFont.boldSystemFontOfSize_(13), NSForegroundColorAttributeName: NSColor.whiteColor()}
        size = NSString.stringWithString_(text).sizeWithAttributes_(attrs)
        NSString.stringWithString_(text).drawAtPoint_withAttributes_(
            ((bounds.size.width - size.width) / 2, (bounds.size.height - size.height) / 2 - 0.5), attrs
        )

    @objc.python_method
    def set_done(self, done: bool) -> None:
        self.done = done
        self.setNeedsDisplay_(True)

class SetupWindowController(NSObject):
    """One-window setup: pair instructions → scan → pick mug → units/name → save."""

    def initWithApp_(self, app):
        self = objc.super(SetupWindowController, self).init()
        if self is None:
            return None
        self.app = app
        self.found: list[tuple[Any, Any]] = []
        W, H = 560, 680
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, W, H), WINDOW_STYLE, NSBackingStoreBuffered, False
        )
        self.window.setTitle_("Set Up Ember Mug")
        self.window.setReleasedWhenClosed_(False)
        self.window.center()
        v = self.window.contentView()
        secondary = NSColor.secondaryLabelColor()

        # --- header: big cup icon, title, subtitle ---
        icon_view = NSImageView.alloc().initWithFrame_(NSMakeRect(24, H - 84, 56, 56))
        icon = NSImage.imageWithSystemSymbolName_accessibilityDescription_("cup.and.saucer.fill", APP_NAME)
        if icon is not None:
            config = NSImageSymbolConfiguration.configurationWithPointSize_weight_(46, 0)
            icon_view.setImage_(icon.imageWithSymbolConfiguration_(config))
            icon_view.setContentTintColor_(NSColor.controlAccentColor())
        v.addSubview_(icon_view)
        v.addSubview_(make_label("Set up your Ember mug", 96, H - 60, 440, 30, bold=True, size=22))
        subtitle = make_label("Takes about a minute. The mug stays paired with your phone too.", 96, H - 82, 440, 20)
        subtitle.setTextColor_(secondary)
        v.addSubview_(subtitle)

        # --- steps ---
        def add_step(number: int, top: float, title: str, body: str, body_height: float):
            badge = StepBadge.alloc().initWithFrame_number_(NSMakeRect(24, top - 28, 26, 26), number)
            v.addSubview_(badge)
            v.addSubview_(make_label(title, 62, top - 26, 470, 22, bold=True, size=14))
            text = make_wrapping_label(body, 62, top - 30 - body_height, 470, body_height)
            text.setTextColor_(secondary)
            v.addSubview_(text)
            return badge

        self.badges = [
            add_step(1, H - 110, "Turn off Bluetooth on your phone",
                     "The mug talks to one device at a time, and the Ember app will keep grabbing it while you set this up.", 34),
            add_step(2, H - 186, "Pair the mug with this Mac",
                     "Hold the button on the bottom of the mug for 5–7 seconds until the LED pulses blue. In Bluetooth Settings, "
                     "click Connect next to “Ember Ceramic Mug”, then tap the mug button once to leave pairing mode.", 54),
            add_step(3, H - 350, "Wake it up and scan",
                     "Set the mug on its coaster or pour something in, then scan. Every Ember device in range will be listed.", 34),
        ]
        v.addSubview_(make_button("Open Bluetooth Settings…", 62, H - 308, 200, 28, self, "openBluetooth:"))
        self.scan_button = make_button("Scan for Mugs", 62, H - 448, 140, 28, self, "scan:")
        v.addSubview_(self.scan_button)
        self.spinner = NSProgressIndicator.alloc().initWithFrame_(NSMakeRect(210, H - 444, 18, 18))
        self.spinner.setStyle_(1)  # spinning
        self.spinner.setControlSize_(1)  # small
        self.spinner.setDisplayedWhenStopped_(False)
        v.addSubview_(self.spinner)
        self.status_label = make_label("", 234, H - 446, 302, 20)
        self.status_label.setTextColor_(secondary)
        v.addSubview_(self.status_label)

        # --- "Your mug" group ---
        box = NSBox.alloc().initWithFrame_(NSMakeRect(24, 66, W - 48, 138))
        box.setTitle_("Your mug")
        box.setTitleFont_(NSFont.boldSystemFontOfSize_(12))
        v.addSubview_(box)
        c = box.contentView()
        cw = c.bounds().size.width

        c.addSubview_(make_label("Mug", 12, 74, 60, 20))
        self.device_popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(76, 70, cw - 88, 28), False)
        self.device_popup.addItemWithTitle_("Scan to find your mug")
        self.device_popup.setEnabled_(False)
        c.addSubview_(self.device_popup)

        c.addSubview_(make_label("Units", 12, 36, 60, 20))
        self.unit_control = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(76, 33, 110, 24))
        self.unit_control.setSegmentCount_(2)
        self.unit_control.setLabel_forSegment_("°F", 0)
        self.unit_control.setLabel_forSegment_("°C", 1)
        self.unit_control.setWidth_forSegment_(50, 0)
        self.unit_control.setWidth_forSegment_(50, 1)
        self.unit_control.setSelectedSegment_(0 if app.use_f else 1)
        c.addSubview_(self.unit_control)

        c.addSubview_(make_label("Name", 214, 36, 50, 20))
        self.name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(262, 33, cw - 274, 24))
        self.name_field.setPlaceholderString_("Optional")
        c.addSubview_(self.name_field)
        hint = make_label("Up to 16 characters. Shows in the Ember app and under Mug Info; blank keeps the current name.", 12, 8, cw - 24, 18, size=10)
        hint.setTextColor_(secondary)
        c.addSubview_(hint)

        # --- footer ---
        v.addSubview_(make_button("Cancel", W - 254, 20, 100, 32, self, "cancel:"))
        self.save_button = make_button("Save & Connect", W - 150, 20, 126, 32, self, "save:")
        self.save_button.setKeyEquivalent_("\r")
        self.save_button.setEnabled_(False)
        v.addSubview_(self.save_button)
        self.window.setInitialFirstResponder_(self.scan_button)
        return self

    @objc.python_method
    def show(self) -> None:
        self.app.enter_setup_mode()
        if self.app.config["mug_address"]:
            self.status_label.setStringValue_("A mug is already set up; scan again to change it.")
        show_window(self.window)

    def openBluetooth_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_("x-apple.systempreferences:com.apple.BluetoothSettings"))

    def scan_(self, sender):
        self.scan_button.setEnabled_(False)
        self.save_button.setEnabled_(False)
        self.spinner.startAnimation_(None)
        self.status_label.setStringValue_("Listening for mugs for 10 seconds…")
        self.app.submit_setup_scan(self._scan_done)

    @objc.python_method
    def _scan_done(self, found: list[tuple[Any, Any]], error: Optional[str]) -> None:
        self.scan_button.setEnabled_(True)
        self.spinner.stopAnimation_(None)
        self.found = found
        self.device_popup.removeAllItems()
        if error:
            self.status_label.setStringValue_(f"Scan failed: {error}")
            self.device_popup.addItemWithTitle_("Scan failed")
            return
        if not found:
            self.status_label.setStringValue_("No mug seen. Is it awake, paired with this Mac, and is your phone’s Bluetooth off?")
            self.device_popup.addItemWithTitle_("Nothing found — try again")
            self.device_popup.setEnabled_(False)
            return
        for device, adv in found:
            model = get_model_info_from_advertiser_data(adv)
            rssi = getattr(adv, "rssi", None)
            bars = "▂▄▆" if rssi is None or rssi > -60 else "▂▄" if rssi > -75 else "▂"
            self.device_popup.addItemWithTitle_(f"{device.name or 'Ember device'} · {model.name}   {bars}")
        self.device_popup.setEnabled_(True)
        self.save_button.setEnabled_(True)
        for badge in self.badges:
            badge.set_done(True)
        self.status_label.setStringValue_(f"Found {len(found)} mug{'s' if len(found) != 1 else ''} — pick yours below.")

    def cancel_(self, sender):
        self.window.close()
        self.app.leave_setup_mode()

    def save_(self, sender):
        index = self.device_popup.indexOfSelectedItem()
        if not self.found or index < 0 or index >= len(self.found):
            return
        device, _ = self.found[index]
        self.app.config["mug_address"] = device.address
        self.app.set_unit("F" if self.unit_control.selectedSegment() == 0 else "C", render=False)
        name = str(self.name_field.stringValue()).strip()
        self.app.pending_name = name or None
        save_config(self.app.config)
        log.info("Setup saved: %s", device.address)
        self.window.close()
        self.app.leave_setup_mode()

# ---------------------------------------------------------- history view --

class HistoryView(NSView):
    def initWithFrame_app_(self, frame, app):
        self = objc.super(HistoryView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.app = app
        return self

    def drawRect_(self, rect):
        NSColor.windowBackgroundColor().set()
        NSBezierPath.fillRect_(self.bounds())
        samples = list(self.app.history.samples)
        w, h = self.bounds().size.width, self.bounds().size.height
        left, right, top, bottom = 44, 12, 12, 28
        font = NSFont.systemFontOfSize_(10)
        attrs = {NSFontAttributeName: font, NSForegroundColorAttributeName: NSColor.secondaryLabelColor()}
        if len(samples) < 2:
            NSString.stringWithString_("No readings yet — history fills in as the mug reports temperatures.").drawAtPoint_withAttributes_((left, h / 2), attrs)
            return
        t0, t1 = samples[0][0], samples[-1][0]
        span = max(t1 - t0, 600)
        temps = [s[1] for s in samples] + [s[2] for s in samples if s[2]]
        lo = min(temps) - 2
        hi = max(temps) + 2

        def X(ts: float) -> float:
            return left + (ts - t0) / span * (w - left - right)

        def Y(temp_c: float) -> float:
            return bottom + (temp_c - lo) / (hi - lo) * (h - top - bottom)

        # gridlines + labels
        NSColor.separatorColor().set()
        for i in range(5):
            temp_c = lo + (hi - lo) * i / 4
            y = Y(temp_c)
            NSBezierPath.strokeLineFromPoint_toPoint_((left, y), (w - right, y))
            NSString.stringWithString_(self.app.fmt_temp(temp_c)).drawAtPoint_withAttributes_((2, y - 6), attrs)
        for i in range(4):
            ts = t0 + span * i / 3
            x = X(ts)
            NSString.stringWithString_(datetime.fromtimestamp(ts).strftime("%H:%M")).drawAtPoint_withAttributes_((x - 14, 4), attrs)

        # target (dashed)
        target = NSBezierPath.bezierPath()
        target.setLineWidth_(1)
        target.setLineDash_count_phase_([4, 3], 2, 0)
        NSColor.systemOrangeColor().set()
        started = False
        for ts, _, tgt, _ in samples:
            if not tgt:
                started = False
                continue
            (target.lineToPoint_ if started else target.moveToPoint_)((X(ts), Y(tgt)))
            started = True
        target.stroke()

        # current temperature
        line = NSBezierPath.bezierPath()
        line.setLineWidth_(2)
        NSColor.systemBlueColor().set()
        for i, (ts, temp, _, _) in enumerate(samples):
            (line.moveToPoint_ if i == 0 else line.lineToPoint_)((X(ts), Y(temp)))
        line.stroke()

class PopoverController(NSObject):
    """Left-click on the menu bar icon: an instrument panel in a popover. Right-click: the menu."""

    def initWithApp_(self, app):
        self = objc.super(PopoverController, self).init()
        if self is None:
            return None
        self.app = app
        self.last_reload = 0.0
        self.restore_y = 0  # scroll offset to put back after a refresh, so a 10 s reload doesn't jump to the top
        self.webview = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, 520, 740), WKWebViewConfiguration.alloc().init())
        self.webview.setNavigationDelegate_(self)
        try:
            self.webview.setValue_forKey_(False, "drawsBackground")
        except Exception:  # noqa: BLE001
            pass
        controller = NSViewController.alloc().init()
        controller.setView_(self.webview)
        self.popover = NSPopover.alloc().init()
        self.popover.setContentViewController_(controller)
        self.popover.setContentSize_((520, 740))
        self.popover.setBehavior_(1)  # transient: closes on an outside click
        self.popover.setAnimates_(True)
        try:
            self.popover.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameVibrantDark"))
        except Exception:  # noqa: BLE001
            pass
        return self

    def statusClicked_(self, sender):
        event = NSApplication.sharedApplication().currentEvent()
        etype = event.type() if event is not None else 0
        control = bool(event is not None and event.modifierFlags() & (1 << 18))
        if etype in (3, 4) or control:  # right mouse down/up, or ctrl-click
            self.app.show_menu()
        else:
            self.toggle()

    @objc.python_method
    def toggle(self) -> None:
        if self.popover.isShown():
            self.popover.performClose_(None)
            return
        self.reload()
        button = self.app._nsapp.nsstatusitem.button()
        self.popover.showRelativeToRect_ofView_preferredEdge_(button.bounds(), button, 1)  # below the icon
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    @objc.python_method
    def reload(self) -> None:
        try:
            self.webview.loadHTMLString_baseURL_(self.app.panel_html(), None)
            self.last_reload = time.time()
        except Exception:  # noqa: BLE001
            log.exception("popover render failed")

    @objc.python_method
    def maybe_refresh(self) -> None:
        if self.popover.isShown() and time.time() - self.last_reload > 10:
            self.last_reload = time.time()  # don't re-enter while the scroll query is in flight

            def then(result, error):
                try:
                    self.restore_y = int(float(result or 0))
                except (TypeError, ValueError):
                    self.restore_y = 0
                self.reload()

            self.webview.evaluateJavaScript_completionHandler_("window.scrollY", then)

    def webView_didFinishNavigation_(self, webview, navigation):
        """Fit the popover to the rendered page (capped to the screen) and restore the scroll offset."""
        y, self.restore_y = self.restore_y, 0

        def sized(result, error):
            try:
                h = int(float(result or 0))
            except (TypeError, ValueError):
                h = 0
            if h > 0:
                screen = NSScreen.mainScreen()
                cap = int(screen.visibleFrame().size.height) - 24 if screen is not None else 900
                new_h = max(420, min(h + 2, cap))
                if abs(new_h - self.popover.contentSize().height) > 2:
                    self.popover.setContentSize_((520, new_h))
            if y:
                webview.evaluateJavaScript_completionHandler_(f"window.scrollTo(0, {y})", None)

        webview.evaluateJavaScript_completionHandler_("document.documentElement.scrollHeight", sized)

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, webview, action, handler):
        try:
            url = str(action.request().URL().absoluteString())
        except Exception:  # noqa: BLE001
            url = ""
        if url.startswith("embermug://"):
            handler(0)  # cancel the navigation; we handle it
            self.app.handle_action_url(url)
        else:
            handler(1)

class EmberMenuBar(BluetoothSession, rumps.App):
    def __init__(self) -> None:
        self.config = load_config()
        self.icon_text = self.config["menu_icon"].strip()
        self.prefix = f"{self.icon_text} " if self.icon_text else "Ember "
        super().__init__(APP_NAME, title=f"{self.prefix}…", quit_button=None)

        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.mug: Optional[EmberMug] = None
        self.data: Optional[MugData] = None
        self.connected = False
        self.status_text = "Starting…"
        self.setup_mode = False
        self.paused_until: float = 0.0  # "hand off to phone" — don't reconnect until then
        self._seen_but_refused = False
        self.battery_temp_c: Optional[float] = None
        self.pending_name: Optional[str] = None
        self._reconnect_requested = asyncio.Event()
        self._stop = threading.Event()
        self._last_liquid_state: Optional[LiquidState] = None
        self._low_battery_notified = False
        self._left_behind_since: Optional[float] = None   # when the drink was last seen dropping
        self._left_behind_level: Optional[int] = None
        self._left_behind_notified = False
        self.phase = Phase.STARTING
        self.gate = RenderGate(AppHelper.callAfter, self._render)
        hours = float(self.config["history_hours"])
        self.persistence = Persistence(SUPPORT_DIR, hours, self._render_later)
        self.history = TemperatureHistory(hours, self.persistence)
        self.tracker = self.persistence.tracker
        self.eta_seconds: Optional[float] = None
        self._setup_controller: Optional[SetupWindowController] = None
        self._popover: Optional[Any] = None
        self._history_window: Optional[Any] = None
        self._history_view: Optional[Any] = None

        # --- menu ---
        self.status_item = rumps.MenuItem("Status: Starting…")
        self.today_item = rumps.MenuItem("Today: —")
        self.battery_item = rumps.MenuItem("Battery: --")
        self.liquid_item = rumps.MenuItem("Liquid: --")
        self.current_item = rumps.MenuItem("Current: --")
        self.target_item = rumps.MenuItem("Target: --")
        self.eta_item = rumps.MenuItem("Ready in: --")
        self.led_item = rumps.MenuItem("LED: --")

        self.preset_items: dict[str, rumps.MenuItem] = {}
        temp_menu = []
        for label, temp_f in self.config["presets_f"].items():
            item = rumps.MenuItem(self._preset_title(label, temp_f), callback=self._make_preset_cb(temp_f))
            self.preset_items[label] = item
            temp_menu.append(item)
        temp_menu += [rumps.separator, rumps.MenuItem("Custom…", callback=self.custom_temperature), rumps.MenuItem("Heating Off", callback=self.heating_off)]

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

        self.schedule_rule_items: list[rumps.MenuItem] = []
        schedule_menu = []
        for rule in self.config["schedule"]:
            item = rumps.MenuItem(self._rule_title(rule))
            self.schedule_rule_items.append(item)
            schedule_menu.append(item)
        self.auto_schedule_item = rumps.MenuItem("Apply automatically on refill", callback=self.toggle_auto_schedule)
        schedule_menu += [rumps.separator, self.auto_schedule_item, rumps.MenuItem("Apply now", callback=self.apply_schedule_now), rumps.MenuItem("Edit schedule (config.json)…", callback=self.open_config)]

        self.unit_f_item = rumps.MenuItem("Fahrenheit (°F)", callback=lambda _: self.set_unit("F"))
        self.unit_c_item = rumps.MenuItem("Celsius (°C)", callback=lambda _: self.set_unit("C"))
        self.notify_perfect_item = rumps.MenuItem("When drink reaches target", callback=self.toggle_notify_perfect)
        self.notify_battery_item = rumps.MenuItem("Low battery", callback=self.toggle_notify_battery)
        self.notify_left_behind_item = rumps.MenuItem("Drink left untouched", callback=self.toggle_notify_left_behind)
        self.login_item = rumps.MenuItem("Start at Login", callback=self.toggle_login_item)
        self.handoff_item = rumps.MenuItem("Hand Off to Phone (30 min)", callback=self.toggle_handoff)

        self.menu = [
            self.status_item,
            self.today_item,
            rumps.separator,
            self.battery_item, self.liquid_item, self.current_item, self.target_item, self.eta_item, self.led_item,
            rumps.separator,
            ["Set Temperature", temp_menu],
            ["LED Colour", led_menu],
            ["Schedule", schedule_menu],
            ["Mug Info", info_menu],
            rumps.MenuItem("Drink Log…", callback=self.open_drink_log),
            rumps.separator,
            ["Units", [self.unit_f_item, self.unit_c_item]],
            ["Notifications", [self.notify_perfect_item, self.notify_battery_item, self.notify_left_behind_item]],
            self.login_item,
            rumps.MenuItem("Set Up Mug…", callback=self.open_setup),
            rumps.separator,
            self.handoff_item,
            rumps.MenuItem("Reconnect", callback=self.reconnect),
            rumps.MenuItem("Open Log", callback=self.open_log),
            rumps.MenuItem("Quit", callback=self.quit, key="q"),
        ]
        self._refresh_settings_marks()
        self._render()

        self._startup_timer = rumps.Timer(self._after_launch, 0.5)
        self._startup_timer.start()
        threading.Thread(target=self._run_ble_thread, name="ble", daemon=True).start()

    # ------------------------------------------------------------- startup --

    def _after_launch(self, timer: rumps.Timer) -> None:
        """Runs once the NSApplication loop is up: install the icon, open setup on first run."""
        nsapp = getattr(self, "_nsapp", None)
        item = getattr(nsapp, "nsstatusitem", None)
        if item is None:
            return
        timer.stop()
        if not self.icon_text:
            try:
                image = NSImage.imageWithSystemSymbolName_accessibilityDescription_("cup.and.saucer.fill", APP_NAME)
                if image is not None:
                    image.setTemplate_(True)
                    button = item.button()
                    button.setImage_(image)
                    button.setImagePosition_(2)  # NSImageLeft
                    self.prefix = ""
                    self._render()
            except Exception as e:  # noqa: BLE001
                log.debug("Could not install symbol icon: %s", e)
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
        if not self.config["mug_address"]:
            self.open_setup(None)

    def show_menu(self) -> None:
        item = self._nsapp.nsstatusitem
        item.setMenu_(self._menu._menu)
        item.button().performClick_(None)
        AppHelper.callAfter(lambda: item.setMenu_(None))

    def panel_html(self) -> str:
        rows = self.tracker.all_rows()
        from datetime import timedelta as _td
        yesterday = self.tracker.daily_summary(day=datetime.now() - _td(days=1), rows=rows)
        daily = self.tracker.daily_summary(rows=rows)
        return dashboard.render_panel_html(rows, daily, self._status_snapshot(daily), use_f=self.use_f, presets_f=self.config["presets_f"], yesterday=yesterday)

    def handle_action_url(self, url: str) -> None:
        path = url[len("embermug://"):].strip("/")
        log.info("Panel action: %s", path)
        if path.startswith("set-temp/"):
            try:
                self.set_target_c(f_to_c(float(path.split("/", 1)[1])))
            except ValueError:
                pass
        elif path == "heating-off":
            self.set_target_c(0)
        elif path == "open-log":
            self.open_drink_log(None)
        if self._popover is not None:
            timer = rumps.Timer(lambda t: (t.stop(), self._popover.reload()), 2.0)
            timer.start()

    # --------------------------------------------------------------- units --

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
        self._submit(self._write_target(temp_c))

    async def _write_target(self, temp_c: float) -> None:
        assert self.mug is not None
        await self.mug.set_target_temp(temp_c)
        log.info("Target set to %.1fC", temp_c)
        self._render_later()

    def set_led(self, rgb: tuple[int, int, int]) -> None:
        if not self._require_connection():
            return
        self.config["led_colour"] = None if rgb == (255, 255, 255) else list(rgb)
        save_config(self.config)
        self._submit(self._write_led(rgb))

    async def _write_led(self, rgb: tuple[int, int, int]) -> None:
        assert self.mug is not None
        await self.mug.set_led_colour(Colour(*rgb))
        log.info("LED set to %s", rgb)
        self._render_later()

    def set_unit(self, unit: str, render: bool = True) -> None:
        self.config["temperature_unit"] = unit
        save_config(self.config)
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
        current = self.data.name if self.data else ""
        response = rumps.Window("New name (up to 16 characters):", "Rename Mug", default_text=current, ok="Rename", cancel="Cancel", dimensions=(300, 24)).run()
        if response.clicked and response.text.strip():
            self._submit(self._write_name(response.text.strip()))

    async def _write_name(self, name: str) -> None:
        assert self.mug is not None
        await self.mug.set_name(name)
        log.info("Mug renamed to %r", name)
        self._render_later()

    def toggle_notify_perfect(self, _) -> None:
        self.config["notify_on_perfect"] = not self.config["notify_on_perfect"]
        save_config(self.config)
        self._refresh_settings_marks()

    def toggle_notify_left_behind(self, _) -> None:
        self.config["notify_left_behind"] = not self.config.get("notify_left_behind", True)
        save_config(self.config)
        self._refresh_settings_marks()

    def toggle_notify_battery(self, _) -> None:
        self.config["notify_low_battery"] = not self.config["notify_low_battery"]
        save_config(self.config)
        self._refresh_settings_marks()

    def toggle_auto_schedule(self, _) -> None:
        self.config["auto_schedule"] = not self.config["auto_schedule"]
        save_config(self.config)
        self._refresh_settings_marks()

    def apply_schedule_now(self, _) -> None:
        rule = schedule_rule_for(self.config)
        if rule is None:
            rumps.alert("Schedule", "No schedule rule covers the current time.")
            return
        self.set_target_c(f_to_c(float(rule["temp_f"])))

    def toggle_login_item(self, _) -> None:
        try:
            set_login_item(not login_item_installed())
        except Exception as e:  # noqa: BLE001
            rumps.alert("Start at Login", f"Couldn't update the login item:\n{e}")
        self._refresh_settings_marks()

    def open_setup(self, _) -> None:
        if self._setup_controller is None:
            self._setup_controller = SetupWindowController.alloc().initWithApp_(self)
        self._setup_controller.show()

    def show_history(self, _) -> None:
        if self._history_window is None:
            self._history_window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, 640, 300), WINDOW_STYLE | 8, NSBackingStoreBuffered, False)
            self._history_window.setTitle_("Ember Mug — Temperature History")
            self._history_window.setReleasedWhenClosed_(False)
            self._history_window.center()
            self._history_view = HistoryView.alloc().initWithFrame_app_(NSMakeRect(0, 0, 640, 300), self)
            self._history_view.setAutoresizingMask_(18)  # width + height sizable
            self._history_window.contentView().addSubview_(self._history_view)
        self._history_view.setNeedsDisplay_(True)
        show_window(self._history_window)

    def open_drink_log(self, _) -> None:
        out = SUPPORT_DIR / "drink-log.html"
        snap = self._status_snapshot()
        mug = {k: snap.get(k) for k in ("name", "model", "firmware", "serial")}
        use_f = self.use_f

        def export():
            try:
                rows = self.tracker.all_rows()
                out.write_text(dashboard.render_html(rows, self.tracker.daily_summary(rows=rows), use_f=use_f, mug=mug))
                subprocess.Popen(["open", str(out)])
            except Exception as exc:
                log.exception("drink log failed")
                AppHelper.callAfter(rumps.alert, "Drink Log", str(exc))

        self.persistence.submit(export)

    def open_config(self, _) -> None:
        if not CONFIG_PATH.exists():
            save_config(self.config)
        subprocess.Popen(["open", "-t", str(CONFIG_PATH)])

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
        self.status_text = "Reconnecting…"
        self._render()
        if self.loop:
            self.loop.call_soon_threadsafe(self._reconnect_requested.set)

    def open_log(self, _) -> None:
        subprocess.Popen(["open", "-a", "Console", str(LOG_PATH)])

    def quit(self, _=None) -> None:
        self._stop.set()
        self.phase = Phase.STOPPED
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._reconnect_requested.set)
        self.persistence.close()
        if self.loop and self.mug:
            future = asyncio.run_coroutine_threadsafe(self.mug.disconnect(), self.loop)
            try:
                future.result(timeout=3)
            except Exception:  # noqa: BLE001
                pass
        try:
            STATUS_PATH.unlink()
        except OSError:
            pass
        rumps.quit_application()

    def _require_connection(self) -> bool:
        if self.connected and self.mug is not None:
            return True
        rumps.alert("Not Connected", "The mug isn't connected yet. Wake it (lift it or put it on the coaster) and try again.")
        return False

    def _submit(self, coro) -> None:
        if not self.loop:
            return

        def done(fut: asyncio.Future) -> None:
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001
                log.error("Command failed: %s", e)
                AppHelper.callAfter(rumps.alert, "Mug Error", str(e))

        asyncio.run_coroutine_threadsafe(coro, self.loop).add_done_callback(done)

    # ---------------------------------------------------------- setup mode --

    def enter_setup_mode(self) -> None:
        self.phase = Phase.SETUP
        self.setup_mode = True
        self.status_text = "Setup in progress…"
        self._render()
        if self.loop:
            self.loop.call_soon_threadsafe(self._reconnect_requested.set)

    def leave_setup_mode(self) -> None:
        self.setup_mode = False
        if self.loop:
            self.loop.call_soon_threadsafe(self._reconnect_requested.set)

    def _battery_text(self, data: MugData) -> str:
        if not data.battery:
            return "Battery: --"
        text = f"Battery: {data.battery.percent:.0f}%"
        trend = self.history.battery_trend()
        if data.battery.on_charging_base:
            text += " ⚡ charging"
            if trend and trend["on_base"] and trend["minutes"] >= 5:
                if trend["rate_per_hour"] and trend["rate_per_hour"] > 0:
                    text += f" · +{trend['rate_per_hour']:.0f}%/h"
                elif trend["minutes"] >= 15:
                    text += f" · no gain in {trend['minutes']:.0f} min ⚠︎"
        elif trend and not trend["on_base"] and trend["rate_per_hour"] and trend["rate_per_hour"] < 0:
            hours_left = data.battery.percent / -trend["rate_per_hour"]
            text += f" · {trend['rate_per_hour']:.0f}%/h (~{hours_left:.1f} h left)"
        return text

    def _render_later(self) -> None:
        if not self._stop.is_set():
            self.gate.request()

    def _status_snapshot(self, daily=None) -> dict[str, Any]:
        data = self.data
        snap: dict[str, Any] = {
            "connected": self.connected,
            "phase": self.phase.value,
            "status": self.status_text,
            "address": self.config["mug_address"],
            "unit": self.config["temperature_unit"],
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "updated_ts": time.time(),
        }
        try:
            if daily is None:
                daily = self.tracker.daily_summary()
            snap["today"] = {k: daily[k] for k in ("date", "cups", "consumed_ml", "first_pour", "last_pour", "avg_time_to_target_s", "abandoned", "in_progress")}
        except Exception:  # noqa: BLE001
            pass
        if data and self.connected:
            snap.update(
                {
                    "name": data.name,
                    "model": data.model_info.name if data.model_info else None,
                    "serial": data.meta.serial_number if data.meta else None,
                    "firmware": data.firmware.version if data.firmware else None,
                    "battery_percent": data.battery.percent if data.battery else None,
                    "charging": data.battery.on_charging_base if data.battery else None,
                    "liquid_state": data.liquid_state.name.lower() if data.liquid_state is not None else None,
                    "liquid_state_label": data.liquid_state_display,
                    "liquid_level_percent": round(min(100, data.liquid_level / 30 * 100)),
                    "current_c": round(data.current_temp, 2),
                    "current_f": round(c_to_f(data.current_temp), 1),
                    "target_c": round(data.target_temp, 2) if data.target_temp else 0,
                    "target_f": round(c_to_f(data.target_temp), 1) if data.target_temp else 0,
                    "led": data.led_colour.as_hex(),
                    "eta_seconds": round(self.eta_seconds) if self.eta_seconds else None,
                    "battery_trend": self.history.battery_trend(),
                    "battery_temp_c": self.battery_temp_c,
                    "mug_display_unit": data.temperature_unit.value,
                }
            )
        return snap

    def _render(self) -> None:
        if self._stop.is_set():
            return
        data = self.data
        p = self.prefix
        daily = self.tracker.daily_summary()
        self.today_item.title = self.tracker.today_line(self.use_f, daily)
        self.persistence.submit(atomic_json, STATUS_PATH, self._status_snapshot(daily))
        if self._popover is not None:
            self._popover.maybe_refresh()
        if self._history_view is not None and self._history_window is not None and self._history_window.isVisible():
            self._history_view.setNeedsDisplay_(True)

        model = ""
        if data and data.model_info and data.model_info.model:
            model = f" · {data.model_info.name}"

        if not self.connected or data is None:
            if self.paused_until > time.time():
                self.title = f"{p}on phone"
            else:
                self.title = f"{p}…" if "…" in self.status_text else f"{p}--"
            self.status_item.title = f"Status: {self.status_text}"
            self.eta_item.title = "Ready in: --"
            return

        state = data.liquid_state
        state_label = data.liquid_state_display if state is not None else "Unknown"
        temp = self.fmt_temp(data.current_temp)

        if state in (LiquidState.EMPTY, LiquidState.STANDBY):
            self.title = f"{p}Empty"
        elif state == LiquidState.FILLING:
            self.title = f"{p}Filling"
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

        self.info_name_item.title = f"Name: {data.name or '—'}"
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
        self.login_item.state = 1 if login_item_installed() else 0



def run_app():
    setup_logging()
    log.info("Starting %s %s (python %s)", APP_NAME, __version__, sys.version.split()[0])
    # Menu-bar-only: no Dock icon. Done in code rather than via LSUIElement so it works whether
    # we're launched from the .app bundle, a LaunchAgent, or plain `python ember_mug_app.py`.
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    EmberMenuBar().run()
