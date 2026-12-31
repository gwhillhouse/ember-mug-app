"""Per-mug AppKit preferences. Collect edits locally until the user chooses Save."""
import objc
from AppKit import (
    NSAlert, NSApplication, NSBackingStoreBuffered, NSButton, NSColor, NSFont, NSImage, NSMakePoint,
    NSMakeRect, NSScrollView, NSSegmentedControl, NSTabView, NSTabViewItem, NSTextField,
    NSView, NSWindow, NSWindowStyleMaskClosable, NSWindowStyleMaskTitled,
)
from Foundation import NSObject

import menu_display
from preferences import temperature_f, validate
from settings import f_to_c
from views import make_button, make_label, show_window


def degrees(value, use_f):
    return str(value) if use_f else f"{f_to_c(float(value)):.1f}"


def field(parent, x, y, width, text, title):
    control = NSTextField.alloc().initWithFrame_(NSMakeRect(x, y, width, 24))
    control.setStringValue_(str(text))
    control.setAccessibilityLabel_(title)
    parent.addSubview_(control)
    return control


def hint(parent, y, text):
    label = make_label(text, 18, y, 451, 20, size=12)
    label.setTextColor_(NSColor.secondaryLabelColor())
    parent.addSubview_(label)


def values(row):
    return [str(item.stringValue()).strip() for item in row]


class SettingsWindow(NSObject):
    def initWithProfile_(self, profile):
        self = objc.super(SettingsWindow, self).init()
        if self is None:
            return None
        cfg = profile.config
        self.result = None
        self.use_f = cfg["temperature_unit"] == "F"
        self.checkboxes = {}
        self.columns = []
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 532, 442), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False)
        self.window.setTitle_(f"{profile.label} — Settings")
        self.window.setReleasedWhenClosed_(False)
        self.window.setDelegate_(self)
        content = self.window.contentView()
        self.tabs = NSTabView.alloc().initWithFrame_(NSMakeRect(16, 61, 500, 362))
        content.addSubview_(self.tabs)

        general = self._tab("General")
        general.addSubview_(make_label("Display name", 18, 280, 153, 22, bold=True))
        self.name = field(general, 178, 280, 273, cfg.get("nickname") or "", "Display name on this Mac")
        self.name.setPlaceholderString_("Use the mug’s name")
        general.addSubview_(make_label("Temperature", 18, 236, 153, 22, bold=True))
        self.units = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(177, 234, 144, 28))
        self.units.setSegmentCount_(2)
        for idx, title in enumerate(("°F", "°C")):
            self.units.setLabel_forSegment_(title, idx)
            self.units.setWidth_forSegment_(66, idx)
        self.units.setSelectedSegment_(0 if self.use_f else 1)
        self.units.setTarget_(self)
        self.units.setAction_("changeUnit:")
        self.units.setAccessibilityLabel_("Temperature unit")
        general.addSubview_(self.units)
        general.addSubview_(make_label("Capacity (ml)", 18, 194, 153, 22, bold=True))
        self.capacity = field(general, 178, 194, 106, cfg["capacity_ml"] or "", "Capacity in milliliters")
        self.capacity.setPlaceholderString_("Automatic")
        hint(general, 166, "Leave capacity blank to use the detected size or the 414 ml estimate.")
        general.addSubview_(make_label("Notifications", 18, 130, 180, 22, bold=True))
        self._check(general, 98, "When my drink reaches its target", cfg, "notify_on_perfect")
        self._check(general, 61, "When battery falls below", cfg, "notify_low_battery")
        self.battery = field(general, 284, 62, 74, cfg["low_battery_percent"], "Low battery percent")
        general.addSubview_(make_label("%", 366, 62, 60, 22))
        self._check(general, 24, "When my drink is untouched for", cfg, "notify_left_behind")
        self.minutes = field(general, 284, 25, 74, cfg["notify_left_behind_min"], "Untouched minutes")
        general.addSubview_(make_label("minutes", 366, 25, 87, 22))

        self._menu_tab(profile)
        presets = self._tab("Presets")
        hint(presets, 288, "Use an empty row to add a preset. Clear a row to remove it.")
        hint(presets, 266, "Temperatures are saved to the nearest degree Fahrenheit.")
        self.presets = self._table(presets, "Preset", [("Name", 306), ("Target", 96)],
                                   [(k, degrees(v, self.use_f)) for k, v in cfg["presets_f"].items()])
        schedule = self._tab("Schedule")
        self._check(schedule, 286, "Apply schedule on refill", cfg, "auto_schedule")
        hint(schedule, 261, "Use 24-hour times. Overnight rules are fine. Clear a row to remove it.")
        self.schedule = self._table(schedule, "Schedule",
                                    [("Name", 138), ("From", 76), ("Until", 76), ("Target", 92)],
                                    [(r.get("label", "Rule"), r["start"], r["end"], degrees(r["temp_f"], self.use_f))
                                     for r in cfg["schedule"]])
        self._label_units()
        cancel = make_button("Cancel", 304, 15, 100, 32, self, "cancel:")
        cancel.setKeyEquivalent_("\x1b")
        content.addSubview_(cancel)
        save = make_button("Save", 407, 15, 102, 32, self, "save:")
        save.setKeyEquivalent_("\r")
        content.addSubview_(save)
        self.window.setInitialFirstResponder_(self.name)
        return self

    @objc.python_method
    def _tab(self, title):
        item = NSTabViewItem.alloc().initWithIdentifier_(title)
        item.setLabel_(title)
        view = NSView.alloc().initWithFrame_(self.tabs.contentRect())
        item.setView_(view)
        self.tabs.addTabViewItem_(item)
        return view

    @objc.python_method
    def _menu_tab(self, profile):
        page = self._tab("Menu Bar")
        cfg = profile.config
        self.multiple = False
        self.default_name = f"Mug {profile.address[-4:].upper()}"
        selected = menu_display.selection(cfg.get("menu_bar_fields"))
        self.layout = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(16, 278, 448, 30))
        self.layout.setSegmentCount_(3)
        for idx, title in enumerate(("Automatic", "Icon only", "Custom")):
            self.layout.setLabel_forSegment_(title, idx)
            self.layout.setWidth_forSegment_(140, idx)
        self.layout.setSelectedSegment_(0 if not selected else 1 if selected == ["icon"] else 2)
        self.layout.setAccessibilityLabel_("Menu bar layout")
        self.layout.setTarget_(self)
        self.layout.setAction_("refreshPreview:")
        page.addSubview_(self.layout)

        self.preview = NSButton.buttonWithTitle_target_action_("", None, None)
        self.preview.setBordered_(False)
        self.preview.setFrame_(NSMakeRect(12, 232, 452, 34))
        self.preview.setFont_(NSFont.menuBarFontOfSize_(14))
        self.preview.setAccessibilityLabel_("Menu bar preview with sample readings")
        self.preview.setRefusesFirstResponder_(True)
        self.cup = NSImage.imageWithSystemSymbolName_accessibilityDescription_("cup.and.saucer.fill", "Cup")
        if self.cup:
            self.cup.setTemplate_(True)
        page.addSubview_(self.preview)
        caption = make_label("Preview with sample readings", 12, 212, 452, 20, size=11)
        caption.setTextColor_(NSColor.secondaryLabelColor())
        caption.setAlignment_(2)
        page.addSubview_(caption)

        self.visible_fields = {}
        chosen = selected if selected and selected != ["icon"] else menu_display.DEFAULT
        for i, (key, title) in enumerate(menu_display.OPTIONS):
            box = NSButton.checkboxWithTitle_target_action_(title, self, "refreshPreview:")
            box.setFrame_(NSMakeRect(18 + i % 2 * 230, 176 - i // 2 * 30, 213, 23))
            box.setState_(int(key in chosen))
            page.addSubview_(box)
            self.visible_fields[key] = box

        page.addSubview_(make_label("Custom icon", 18, 43, 113, 22, bold=True))
        self.original_icon = cfg.get("menu_icon", "").strip()
        self.icon_text = field(page, 138, 43, 310, self.original_icon, "Custom menu bar text or emoji")
        self.icon_text.setPlaceholderString_("Use the system cup")
        self.icon_text.setDelegate_(self)
        self.name.setDelegate_(self)
        hint(page, 14, "Use text or an emoji, or leave this blank for the Mac cup icon.")
        self.refreshPreview_(None)

    @objc.python_method
    def _menu_fields(self):
        layout = self.layout.selectedSegment()
        if layout == 0:
            return None
        if layout == 1:
            return ["icon"]
        return [key for key, box in self.visible_fields.items() if box.state()]

    def controlTextDidChange_(self, notification):
        self.refreshPreview_(None)

    def refreshPreview_(self, sender):
        custom = self.layout.selectedSegment() == 2
        for box in self.visible_fields.values():
            box.setEnabled_(custom)
        fields = self._menu_fields()
        self.icon_text.setEnabled_(fields is None or "icon" in fields)
        name = str(self.name.stringValue()).strip() or self.default_name
        icon = str(self.icon_text.stringValue()).strip()
        sample = dict(connected=True, current_c=56.7, target_c=60, liquid_state="heating",
                      liquid_state_label="Heating", battery_percent=85, liquid_level_percent=68, eta_seconds=180)
        symbol, text = menu_display.format_item(fields, icon, name, self.use_f, sample, multiple=self.multiple)
        if fields == []:
            symbol, text = False, "Select at least one item"
        self.preview.setImage_(self.cup if symbol else None)
        self.preview.setImagePosition_((2 if text else 1) if symbol else 0)
        self.preview.setTitle_(text)
        self.preview.setToolTip_(text or "Cup icon")

    @objc.python_method
    def _check(self, parent, y, title, cfg, key):
        box = NSButton.checkboxWithTitle_target_action_(title, None, None)
        box.setFrame_(NSMakeRect(18, y, 262, 24))
        box.setState_(int(bool(cfg[key])))
        parent.addSubview_(box)
        self.checkboxes[key] = box

    @objc.python_method
    def _table(self, parent, title, columns, rows):
        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(14, 15, 455, 211))
        scroll.setHasVerticalScroller_(True)
        scroll.setDrawsBackground_(False)
        parent.addSubview_(scroll)
        rows += [("",) * len(columns)] * 2
        height = max(211, 33 * len(rows) + 4)
        sheet = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 428, height))
        scroll.setDocumentView_(sheet)
        x = 4
        for name, width in columns:
            label = make_label(name, x + 14, 228, width, 20, bold=True, size=12)
            parent.addSubview_(label)
            x += width + 10
        self.columns.append(label)
        result = []
        for i, row in enumerate(rows, 1):
            controls = []
            x = 4
            for (name, width), text in zip(columns, row):
                controls.append(field(sheet, x, height - i * 33, width, text, f"{title} {i} {name}"))
                x += width + 10
            result.append(controls)
        sheet.scrollPoint_(NSMakePoint(0, height - 211))
        return result

    @objc.python_method
    def _label_units(self):
        unit = "°F" if self.use_f else "°C"
        for label in self.columns:
            label.setStringValue_(f"Target ({unit})")
        for i, rows in enumerate((self.presets, self.schedule)):
            for number, row in enumerate(rows, 1):
                row[-1].setAccessibilityLabel_(f"{('Preset', 'Schedule')[i]} {number} target in {unit}")

    @objc.python_method
    def _error(self, message):
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Check your settings")
        alert.setInformativeText_(str(message))
        alert.runModal()

    def changeUnit_(self, sender):
        use_f = sender.selectedSegment() == 0
        if self.use_f == use_f:
            return
        try:
            converted = [(row[-1], degrees(temperature_f(value, self.use_f), use_f))
                         for row in self.presets + self.schedule
                         if (value := str(row[-1].stringValue()).strip())]
        except ValueError as error:
            sender.setSelectedSegment_(0 if self.use_f else 1)
            self._error(error)
            return
        for control, text in converted:
            control.setStringValue_(text)
        self.use_f = use_f
        self._label_units()
        self.refreshPreview_(None)

    @objc.python_method
    def read(self):
        result = validate(list(map(values, self.presets)), list(map(values, self.schedule)),
                          *values([self.capacity, self.battery, self.minutes]), self.use_f)
        result.update({key: bool(box.state()) for key, box in self.checkboxes.items()})
        name = str(self.name.stringValue()).strip()
        if len(name) > 32:
            raise ValueError("Use up to 32 characters for the display name.")
        fields = self._menu_fields()
        if fields == []:
            self.tabs.selectTabViewItemWithIdentifier_("Menu Bar")
            raise ValueError("Select at least one menu bar item or choose Icon only.")
        icon = str(self.icon_text.stringValue()).strip()
        if len(icon) > 12 and icon != self.original_icon:
            raise ValueError("Use up to 12 characters for the menu bar icon.")
        result.update(nickname=name, temperature_unit="F" if self.use_f else "C",
                      menu_icon=icon, menu_bar_fields=fields)
        return result

    def save_(self, sender):
        self.window.makeFirstResponder_(None)
        try:
            self.result = self.read()
        except ValueError as error:
            self._error(error)
            return
        NSApplication.sharedApplication().stopModal()

    def cancel_(self, sender):
        NSApplication.sharedApplication().stopModal()

    def windowWillClose_(self, notification):
        if NSApplication.sharedApplication().modalWindow() == self.window:
            self.cancel_(None)

    @objc.python_method
    def run(self):
        self.window.center()
        app = NSApplication.sharedApplication()
        show_window(self.window)
        try:
            app.runModalForWindow_(self.window)
        finally:
            self.window.setDelegate_(None)
            self.window.orderOut_(None)
        return self.result
