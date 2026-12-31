"""Exercise real AppKit and WebKit surfaces using a disposable mug. Requires a GUI session."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from AppKit import (
    NSApplication, NSApplicationActivationPolicyAccessory, NSAppearance, NSBitmapImageRep,
    NSImage, NSMakeRect, NSPNGFileType,
)
from Foundation import NSDate, NSRunLoop

from dashboard import render_panel_html
from profiles import Profiles
from settings import DEFAULT_PRESETS_F
from settings_window import SettingsWindow
from views import SetupWindowController, PopoverController


def wait_until(check):
    deadline = NSDate.dateWithTimeIntervalSinceNow_(12)
    while not check():
        if deadline.timeIntervalSinceNow() <= 0:
            raise RuntimeError("Timed out waiting for WebKit")
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(.03))


def response(start):
    result = []

    def done(value, error):
        result.extend([value, error])

    start(done)
    wait_until(lambda: bool(result))
    assert not result[1], result[1]
    return result[0]


def capture(view, destination):
    view.layoutSubtreeIfNeeded()
    view.displayIfNeeded()
    bitmap = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
    view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), bitmap)
    assert bitmap.representationUsingType_properties_(NSPNGFileType, {}).writeToFile_atomically_(str(destination), True)


def native_windows(host, profile, output):
    editor = SettingsWindow.alloc().initWithProfile_(profile)
    initial = editor.read()
    assert initial["presets_f"] == DEFAULT_PRESETS_F
    for index in (1, 0):
        editor.units.setSelectedSegment_(index)
        editor.changeUnit_(editor.units)
        assert editor.read()["presets_f"] == DEFAULT_PRESETS_F
    assert editor.read() == initial
    editor.layout.setSelectedSegment_(1)
    editor.refreshPreview_(None)
    assert editor.read()["menu_bar_fields"] == ["icon"]
    assert not editor.preview.title() and editor.preview.image()
    editor.layout.setSelectedSegment_(2)
    editor.visible_fields["battery"].setState_(1)
    editor.refreshPreview_(None)
    assert "85%" in editor.preview.title()
    editor.window.orderFront_(None)
    for index, page in enumerate(("general", "menu-bar", "presets", "schedule")):
        editor.tabs.selectTabViewItemAtIndex_(index)
        capture(editor.window.contentView(), output / f"settings-{page}.png")
    editor.window.close()

    callbacks = []
    host.submit_setup_scan = callbacks.append
    setup = SetupWindowController.alloc().initWithApp_(host)
    setup.show()
    capture(setup.window.contentView(), output / "add-mug.png")
    setup.scan_(None)
    setup.cancel_(None)
    setup.show()
    setup.scan_(None)
    callbacks[0]([], "Expired scan")
    assert not setup.scan_button.isEnabled()
    callbacks[1]([], None)
    assert setup.scan_button.isEnabled() and not setup.save_button.isEnabled()
    setup.cancel_(None)
    print("Settings, unit round-trip, onboarding and scan retry passed")


def panel(host, profile, output):
    daily = dict(cups=2, consumed_ml=445, avg_time_to_target_s=145)
    status = dict(key="primary", label=profile.label, address=profile.address, unit="F",
                  connected=True, current_c=56.7, target_c=60, liquid_state_label="Heating",
                  eta_seconds=170, liquid_level_percent=68, battery_percent=85)
    rows = [dict(duration_s=450, app_temps=[(i * 45, 48 + i * .9, 140) for i in range(11)],
                 mug_samples=[], target_series=[], in_progress=True, is_cup=True,
                 poured_at="2026-12-28T09:30:00", consumed_ml=73, abandoned=False)]
    host.panel_html = lambda: render_panel_html(rows, daily, status, presets_f=DEFAULT_PRESETS_F, mugs=[status])
    ui = PopoverController.alloc().initWithApp_(host)
    web = ui.webview

    def js(script):
        return response(lambda done: web.evaluateJavaScript_completionHandler_(script, done))

    ui.reload()
    wait_until(lambda: not web.isLoading())
    assert js("typeof refreshPanel === 'function'")
    for theme, name in (("NSAppearanceNameAqua", "light"), ("NSAppearanceNameDarkAqua", "dark")):
        web.setAppearance_(NSAppearance.appearanceNamed_(theme))
        wait_until(lambda: js("matchMedia('(prefers-color-scheme:dark)').matches") == (name == "dark"))
        height = js("document.querySelector('main').getBoundingClientRect().height")
        web.setFrame_(NSMakeRect(0, 0, ui.width, height + 2))
        assert js("document.documentElement.scrollWidth") <= ui.width
        image = response(lambda done: web.takeSnapshotWithConfiguration_completionHandler_(None, done))
        bitmap = NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
        data = bitmap.representationUsingType_properties_(NSPNGFileType, {})
        assert data.writeToFile_atomically_(str(output / f"panel-{name}.png"), True)
        print(f"WebKit {name} layout {ui.width} x {height}")

    js("""window.step = document.querySelector('.stepper button');
          step.focus(); document.querySelector('details').open = true; true""")
    status.update(current_c=57.7, command=dict(state="confirmed", message="Confirmed 140°F"))
    ui.maybe_refresh()
    assert js("""document.activeElement === step && document.querySelector('details').open &&
                 document.querySelector('.value').textContent.includes('136') &&
                 document.body.innerText.includes('Confirmed')""")
    print("Live reading changed with focus and expanded history preserved")


if __name__ == "__main__":
    destination = Path(sys.argv[1]).resolve()
    destination.mkdir(exist_ok=True, parents=True)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    icon = NSImage.alloc().initWithContentsOfFile_(str(Path("macos/Ember.icns").resolve()))
    assert icon and icon.isValid()
    app.setApplicationIconImage_(icon)
    with TemporaryDirectory() as temp:
        profiles = Profiles(Path(temp), Path(temp) / "config.json")
        mug = profiles.add("SIM-000001", "Morning cup", "F")
        host = SimpleNamespace(profiles=profiles)
        native_windows(host, mug, destination)
        panel(host, mug, destination)
