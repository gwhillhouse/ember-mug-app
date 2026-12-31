"""Native setup, temperature graph and WebKit popover for the menu bar."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

import rumps

from devices import advertised_model
from settings import APP_NAME, log
from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSBezierPath,
    NSBox,
    NSButton,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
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
    from AppKit import NSPopover, NSScreen, NSViewController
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
        self.replacing = None
        self.scan_generation = 0
        W, H = 510, 570
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, W, H), WINDOW_STYLE, NSBackingStoreBuffered, False
        )
        self.window.setTitle_("Add Ember Mug")
        self.window.setReleasedWhenClosed_(False)
        self.window.center()
        v = self.window.contentView()
        secondary = NSColor.secondaryLabelColor()

        icon_view = NSImageView.alloc().initWithFrame_(NSMakeRect(22, H - 76, 60, 60))
        icon_view.setImage_(NSApplication.sharedApplication().applicationIconImage())
        icon_view.setAccessibilityLabel_(APP_NAME)
        v.addSubview_(icon_view)
        self.heading = make_label("Add a mug", 96, H - 49, W - 118, 30, bold=True, size=22)
        v.addSubview_(self.heading)
        subtitle = make_label("Other mugs will stay connected while you pair this one.", 96, H - 71, W - 118, 20)
        subtitle.setTextColor_(secondary)
        self.subtitle = subtitle
        v.addSubview_(subtitle)

        # --- steps ---
        def add_step(number: int, top: float, title: str, body: str, body_height: float):
            badge = StepBadge.alloc().initWithFrame_number_(NSMakeRect(24, top - 28, 26, 26), number)
            v.addSubview_(badge)
            v.addSubview_(make_label(title, 62, top - 26, W - 86, 22, bold=True, size=14))
            text = make_wrapping_label(body, 62, top - 26 - body_height, W - 86, body_height)
            text.setTextColor_(secondary)
            v.addSubview_(text)
            return badge

        self.badges = [
            add_step(1, H - 91, "Disconnect the mug from your phone",
                     "Your mug can connect to one device at a time.", 22),
            add_step(2, H - 148, "Wait for a blue pulse",
                     "Hold the button underneath the mug for 5–7 seconds, until the light pulses blue. Keep the mug near your Mac.", 38),
            add_step(3, H - 224, "Find your mug",
                     "Choose a mug below, then save. If macOS asks, click Connect.", 24),
        ]
        self.scan_button = make_button("Scan for Mugs", 56, H - 309, 130, 30, self, "scan:")
        v.addSubview_(self.scan_button)
        self.spinner = NSProgressIndicator.alloc().initWithFrame_(NSMakeRect(190, H - 302, 16, 16))
        self.spinner.setStyle_(1)  # spinning
        self.spinner.setControlSize_(1)  # small
        self.spinner.setDisplayedWhenStopped_(False)
        v.addSubview_(self.spinner)
        self.status_label = make_wrapping_label("", 62, H - 353, W - 84, 38)
        self.status_label.setTextColor_(secondary)
        v.addSubview_(self.status_label)

        v.addSubview_(make_button("Bluetooth Settings…", W - 194, H - 309, 174, 30, self, "openBluetooth:"))

        # --- "Your mug" group ---
        box = NSBox.alloc().initWithFrame_(NSMakeRect(24, 66, W - 48, 138))
        box.setTitle_("Your mug")
        box.setTitleFont_(NSFont.boldSystemFontOfSize_(12))
        v.addSubview_(box)
        c = box.contentView()
        cw = c.bounds().size.width

        c.addSubview_(make_label("Mug", 12, 74, 60, 20))
        self.device_popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(76, 70, cw - 88, 28), False)
        self.device_popup.setAccessibilityLabel_("Mug")
        self.device_popup.addItemWithTitle_("Scan to find your mug")
        self.device_popup.setEnabled_(False)
        c.addSubview_(self.device_popup)

        c.addSubview_(make_label("Units", 12, 36, 60, 20))
        self.unit_control = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(76, 33, 110, 24))
        self.unit_control.setAccessibilityLabel_("Temperature unit")
        self.unit_control.setSegmentCount_(2)
        self.unit_control.setLabel_forSegment_("°F", 0)
        self.unit_control.setLabel_forSegment_("°C", 1)
        self.unit_control.setWidth_forSegment_(50, 0)
        self.unit_control.setWidth_forSegment_(50, 1)
        self.unit_control.setSelectedSegment_(0)
        c.addSubview_(self.unit_control)

        c.addSubview_(make_label("Name", 214, 36, 50, 20))
        self.name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(262, 33, cw - 274, 24))
        self.name_field.setPlaceholderString_("Desk, Kitchen…")
        self.name_field.setAccessibilityLabel_("Optional display name")
        c.addSubview_(self.name_field)
        hint = make_label("The optional name only appears on this Mac.", 12, 8, cw - 24, 18, size=12)
        hint.setTextColor_(secondary)
        c.addSubview_(hint)

        # --- footer ---
        cancel = make_button("Cancel", W - 264, 20, 100, 32, self, "cancel:")
        cancel.setKeyEquivalent_("\x1b")
        v.addSubview_(cancel)
        self.save_button = make_button("Save & Connect", W - 164, 20, 144, 32, self, "save:")
        self.save_button.setKeyEquivalent_("\r")
        self.save_button.setEnabled_(False)
        v.addSubview_(self.save_button)
        self.window.setInitialFirstResponder_(self.scan_button)
        return self

    @objc.python_method
    def show(self, replacing=None) -> None:
        if self.window.isVisible() and self.replacing == replacing:
            show_window(self.window)
            return
        self.scan_generation += 1
        self.replacing = replacing
        old = self.app.profiles.items.get(replacing)
        self.heading.setStringValue_("Replace a mug" if old else "Add a mug")
        self.window.setTitle_("Replace Mug" if old else "Add Ember Mug")
        self.subtitle.setStringValue_("Keep the settings and archive the previous drink log." if old
                                     else "Connect over Bluetooth to see the temperature here.")
        self.unit_control.setSelectedSegment_(1 if old and old.config["temperature_unit"] == "C" else 0)
        self.name_field.setStringValue_(old.label if old else "")
        self.found = []
        self.device_popup.removeAllItems()
        self.device_popup.addItemWithTitle_("Scan to find your mug")
        self.device_popup.setEnabled_(False)
        self.spinner.stopAnimation_(None)
        self.scan_button.setTitle_("Scan for Mugs")
        self.scan_button.setEnabled_(True)
        self._ready(False)
        self.status_label.setStringValue_("Only mugs you haven’t already added will appear.")
        self.status_label.setToolTip_(None)
        for badge in self.badges:
            badge.set_done(False)
        show_window(self.window)

    @objc.python_method
    def _ready(self, ready):
        self.save_button.setEnabled_(ready)
        self.save_button.setKeyEquivalent_("\r" if ready else "")
        self.scan_button.setKeyEquivalent_("" if ready else "\r")

    def openBluetooth_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_("x-apple.systempreferences:com.apple.BluetoothSettings"))

    def scan_(self, sender):
        if not self.scan_button.isEnabled():
            return
        self.scan_generation += 1
        generation = self.scan_generation
        self.scan_button.setEnabled_(False)
        self._ready(False)
        self.device_popup.setEnabled_(False)
        self.found = []
        for badge in self.badges:
            badge.set_done(False)
        self.spinner.startAnimation_(None)
        self.status_label.setStringValue_("Looking for nearby mugs for 10 seconds…")
        self.status_label.setToolTip_(None)

        def finished(found, error):
            if generation == self.scan_generation and self.window.isVisible():
                self._scan_done(found, error)

        self.app.submit_setup_scan(finished)

    @objc.python_method
    def _scan_done(self, found: list[tuple[Any, Any]], error: Optional[str]) -> None:
        self.scan_button.setEnabled_(True)
        self.scan_button.setTitle_("Scan Again")
        self.spinner.stopAnimation_(None)
        self.device_popup.removeAllItems()
        if error:
            self.status_label.setStringValue_("Scan failed. Check Bluetooth access in Privacy & Security, then scan again.")
            self.status_label.setToolTip_(error)
            self.device_popup.addItemWithTitle_("Scan failed")
            return
        unique = {}
        for device, adv in found:
            if not self.app.profiles.contains(device.address):
                unique.setdefault(device.address.casefold(), (device, adv))
        self.found = found = list(unique.values())
        if not found:
            self.status_label.setStringValue_("No new mugs found. Check for a blue pulse and scan again.")
            self.device_popup.addItemWithTitle_("No new mugs found")
            return
        for device, adv in found:
            model = advertised_model(adv)
            rssi = getattr(adv, "rssi", None)
            bars = "▂▄▆" if rssi is None or rssi > -60 else "▂▄" if rssi > -75 else "▂"
            self.device_popup.addItemWithTitle_(f"{device.name or 'Ember device'} · {model.name if model else 'Ember'} · {device.address[-6:]}   {bars}")
        self.device_popup.setEnabled_(True)
        self._ready(True)
        for badge in self.badges:
            badge.set_done(True)
        self.status_label.setStringValue_(f"Found {len(found)} mug{'s' if len(found) != 1 else ''} — pick yours below.")

    def cancel_(self, sender):
        self.window.close()

    def save_(self, sender):
        index = self.device_popup.indexOfSelectedItem()
        if not self.found or index < 0 or index >= len(self.found):
            return
        device, adv = self.found[index]
        model = advertised_model(adv)
        try:
            profile = self.app.profiles.add(device.address, str(self.name_field.stringValue()),
                                            "F" if self.unit_control.selectedSegment() == 0 else "C",
                                            replace=self.replacing,
                                            detected_model=model.model.name if model else None)
            if self.replacing:
                self.app.detach(self.replacing)
            self.app.attach(profile)
        except (OSError, ValueError) as exc:
            rumps.alert("Couldn’t add mug", str(exc))
            return
        self.window.close()
        AppHelper.callAfter(self.app.show_profile, profile.key)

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
        self.width = 376
        self.last_content = None
        self.webview = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, self.width, 460), WKWebViewConfiguration.alloc().init())
        self.webview.setNavigationDelegate_(self)
        try:
            self.webview.setValue_forKey_(False, "drawsBackground")
        except Exception:  # noqa: BLE001
            pass
        controller = NSViewController.alloc().init()
        controller.setView_(self.webview)
        self.popover = NSPopover.alloc().init()
        self.popover.setContentViewController_(controller)
        self.popover.setContentSize_((self.width, 460))
        self.popover.setBehavior_(1)  # transient: closes on an outside click
        self.popover.setAnimates_(True)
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
            page = self.app.panel_html()
            self.last_content = page
            self.webview.loadHTMLString_baseURL_(page, None)
        except Exception:  # noqa: BLE001
            log.exception("popover render failed")

    @objc.python_method
    def maybe_refresh(self) -> None:
        page = self.app.panel_html()
        if page == self.last_content:
            return
        if self.webview.isLoading():
            return
        self.last_content = page
        fragment = page[page.index("<main>"):page.index("</main>") + len("</main>")]

        def updated(height, error):
            if self.last_content != page:
                return
            if error:
                log.debug("Panel update failed, reloading: %s", error)
                self.reload()
            else:
                self._fit(height, None)

        self.webview.evaluateJavaScript_completionHandler_("refreshPanel(" + json.dumps(fragment) + ")", updated)

    @objc.python_method
    def _fit(self, height, error):
        if error or not height:
            return
        window = self.webview.window()
        screen = (window.screen() if window else None) or NSScreen.mainScreen()
        cap = int(screen.visibleFrame().size.height) - 32 if screen else 800
        new_h = min(int(height) + 2, cap)
        if abs(new_h - self.popover.contentSize().height) > 2:
            self.popover.setContentSize_((self.width, new_h))

    @objc.python_method
    def _measure(self):
        self.webview.evaluateJavaScript_completionHandler_(
            "document.querySelector('main').getBoundingClientRect().height", self._fit)

    def webView_didFinishNavigation_(self, webview, navigation):
        self._measure()

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, webview, action, handler):
        try:
            url = str(action.request().URL().absoluteString())
        except Exception:  # noqa: BLE001
            url = ""
        if url.startswith("embermug://"):
            handler(0)  # cancel the navigation; we handle it
            if url.rstrip("/") == "embermug://resize":
                self._measure()
            else:
                self.app.handle_action_url(url)
        else:
            handler(1 if url == "about:blank" else 0)
