import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dashboard
import menu
import settings
import updates
from preferences import temperature_f
from settings_window import degrees


class InterfaceTests(unittest.TestCase):
    def panel(self, **changes):
        status = dict(key="primary", label='Desk <&>', connected=True, current_c=59,
                      target_c=60, unit="F", battery_percent=90, liquid_level_percent=75)
        status.update(changes)
        daily = dict(cups=0, consumed_ml=0, avg_time_to_target_s=None)
        return dashboard.render_panel_html([], daily, status, presets_f={"Coffee": 140}, mugs=[status])

    def test_compact_adaptive_panel(self):
        page = self.panel()
        self.assertNotIn("<nav ", page)
        self.assertIn("Desk &lt;&amp;&gt;", page)
        self.assertIn("75% full", page)
        self.assertIn('aria-label="Raise target by 1°F"', page)
        self.assertIn("embermug://primary/step/down", page)
        for sheet in (dashboard.INSTRUMENT_CSS, dashboard.PANEL_CSS):
            self.assertIn("prefers-color-scheme", sheet)
        self.assertNotIn("main.innerHTML", page)

    def test_controls_respect_heating_state(self):
        for value in (None, 0):
            page = self.panel(target_c=value)
            self.assertEqual(page.count('°F" disabled'), 2)
        pending = self.panel(command={"state": "pending", "message": "Checking"})
        self.assertEqual(pending.count('°F" disabled'), 2)
        self.assertNotIn("embermug://primary/step/", self.panel(connected=False))
        failed = self.panel(command={"state": "failed", "message": "<failed>"})
        self.assertIn('role="alert">&lt;failed&gt;', failed)

    def test_step_targets_follow_display_unit(self):
        self.assertAlmostEqual(settings.stepped_target(60, True, "up"), settings.f_to_c(141))
        self.assertEqual(settings.stepped_target(60.5, False, "down"), 59.5)
        for use_f in (True, False):
            self.assertIsNone(settings.stepped_target(49, use_f, "down"))
            self.assertIsNone(settings.stepped_target(63, use_f, "up"))
            for value in (0, 30, None, "55", float("nan"), float("inf"), 70):
                self.assertIsNone(settings.stepped_target(value, use_f, "up"))
        self.assertIsNone(settings.stepped_target(60, True, "bogus"))

    def test_no_steps_to_wrong_offline_or_paused_mugs(self):
        mug = SimpleNamespace(connected=True, paused_until=None, command_result={}, use_f=False,
                              data=SimpleNamespace(target_temp=60), set_target_c=Mock())
        host = SimpleNamespace(controllers={"a": mug, "b": mug}, selected="a",
                               in_settings=False, _popover=None)

        def run(action):
            menu.EmberMenuBar.handle_action_url(host, "embermug://" + action)

        run("b/step/up")
        run("a/step/999")
        mug.connected = False
        run("a/step/up")
        mug.connected, mug.paused_until = True, 50
        run("a/step/up")
        mug.paused_until = None
        mug.command_result = {"state": "pending"}
        run("a/step/up")
        mug.set_target_c.assert_not_called()
        mug.command_result = {}
        run("a/step/down")
        mug.set_target_c.assert_called_once_with(59)

    def test_settings_round_trip_all_presets(self):
        for value in range(120, 146):
            for use_f in (True, False):
                self.assertEqual(temperature_f(degrees(value, use_f), use_f), value)


class UpdateTests(unittest.TestCase):
    def test_stable_numeric_version_comparison(self):
        self.assertEqual(updates.newer_release({"tag_name": "v2.10.0"}, "2.9.8"), "2.10.0")
        for tag in ("v2.4.0", "v2.3.4"):
            self.assertIsNone(updates.newer_release({"tag_name": tag}, "2.4.0"))
        for data in ([], {}, {"tag_name": "v9.0.0", "draft": True},
                     {"tag_name": "v9.0.0", "prerelease": True},
                     {"tag_name": "v2.5.0-rc1"}, {"tag_name": "https://example.com/"}):
            with self.assertRaises(ValueError):
                updates.newer_release(data)

    @patch("updates.urlopen")
    def test_manual_check_only_uses_the_project(self, fetch):
        fetch.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"tag_name": "v99.0.0", "html_url": "https://example.com/"}).encode()
        self.assertEqual(updates.check(), "99.0.0")
        self.assertEqual(fetch.call_args.args[0].full_url, updates.API)
        self.assertEqual(fetch.call_args.kwargs["timeout"], 8)

    @patch("menu.subprocess.Popen")
    @patch("menu.rumps.alert")
    def test_cancel_offline_or_current_does_not_open_browser(self, alert, popen):
        host = SimpleNamespace(checking_updates=True)
        item = SimpleNamespace(title="Checking")
        alert.return_value = 0
        for latest, failed in ((None, True), (None, False), ("2.5.0", False)):
            menu.EmberMenuBar._checked(host, item, latest, failed)
        self.assertFalse(host.checking_updates)
        self.assertEqual(item.title, "Check for Updates…")
        popen.assert_not_called()
        alert.return_value = 1
        menu.EmberMenuBar._checked(host, item, "2.5.0", False)
        popen.assert_called_once_with(["open", updates.RELEASES])


class MenuBarTests(unittest.TestCase):
    def setUp(self):
        self.reading = dict(connected=True, current_c=56.7, target_c=60, liquid_state="heating",
                            liquid_state_label="Heating", battery_percent=85, liquid_level_percent=68,
                            eta_seconds=180)

    def item(self, fields=None, icon="", use_f=True, **kwargs):
        return menu.menu_display.format_item(fields, icon, "Desk", use_f, self.reading, **kwargs)

    def test_automatic_and_multiple_mugs(self):
        self.assertEqual(self.item(), (True, "134°F ▲"))
        self.assertEqual(self.item(multiple=True), (True, "Desk 134°F ▲"))
        self.assertEqual(self.item(icon="☕"), (False, "☕ 134°F ▲"))
        self.assertEqual(self.item(["icon"]), (True, ""))
        self.assertEqual(self.item(["icon"], simulated=True), (True, "Demo"))
        self.assertEqual(self.item(["icon"], icon="Tea"), (False, "Tea"))

    def test_custom_fields_and_celsius(self):
        self.assertEqual(self.item(["current"], use_f=False), (False, "56.7°C"))
        self.assertEqual(self.item(["icon", "current", "target", "battery"]), (True, "134°F → 140°F · 85%"))
        self.assertEqual(self.item(["name", "eta", "current", "state"]), (False, "Desk 134°F ▲ · ~3 min"))
        self.assertEqual(self.item(["level", "battery"]), (False, "85% · 68% full"))
        self.reading["target_c"] = 0
        self.assertEqual(self.item(["target"]), (False, "Target Off"))

    def test_no_stale_values_when_disconnected(self):
        self.reading.update(connected=False, offline="on phone")
        self.assertEqual(self.item(["battery", "current", "target"]), (False, "on phone"))
        self.assertEqual(self.item(["icon"]), (True, ""))
        self.reading.update(connected=True, liquid_state="empty", liquid_state_label="Empty", battery_percent=None)
        self.assertEqual(self.item(), (True, "Empty"))
        self.assertEqual(self.item(["battery", "eta"]), (False, "Empty"))

    def test_invalid_fields_cannot_hide_the_status_item(self):
        for invalid in ([], ["made-up"], 7, "name", {"name": True}):
            self.assertEqual(self.item(invalid), self.item())

    def test_layout_persists_per_mug(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from profiles import Profiles
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = Profiles(root, root / "config.json")
            a = registry.add("SIM-A", "Desk", "F")
            registry.add("SIM-B", "Kitchen", "C")
            a.config.update(menu_bar_fields=["battery", "icon"], menu_icon="Tea")
            a.save()
            saved = Profiles(root, root / "config.json")
            self.assertEqual(saved.resolve("Desk").config["menu_bar_fields"], ["battery", "icon"])
            self.assertEqual(saved.resolve("Desk").config["menu_icon"], "Tea")
            self.assertIsNone(saved.resolve("Kitchen").config["menu_bar_fields"])

    def test_changing_from_icon_only_to_text_restores_visible_title(self):
        fields = {"menu_bar_fields": ["icon"], "menu_icon": ""}
        mug = SimpleNamespace(config=fields, use_f=True, title="134°F ▲", profile=SimpleNamespace(label="Desk"),
                              menu_reading=lambda: self.reading)
        button = Mock()
        host = SimpleNamespace(_status_button=button, _has_symbol=None, _cup_image=object(), selected="a",
                               profiles=SimpleNamespace(simulated=False), controllers={"a": mug}, title="Ember")
        menu.EmberMenuBar.update_title(host)
        self.assertEqual(host.title, "")
        button.setImagePosition_.assert_called_with(1)
        fields["menu_bar_fields"] = ["current"]
        menu.EmberMenuBar.update_title(host)
        self.assertEqual(host.title, "134°F")
        button.setImage_.assert_called_with(None)
        button.setImagePosition_.assert_called_with(0)
