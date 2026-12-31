import io
import json
import tempfile
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import cli
from diagnostics import explain, report
from preferences import validate
from profiles import Profiles
from simulator import simulated_profiles
from storage import atomic_json


class ReleaseTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "config.json"
        self.profiles = Profiles(self.root, self.path)

    def test_replace_and_restore_across_restarts(self):
        old = self.profiles.add("one", "Desk", "C")
        old.config.update(presets_f={"Tea":132}, capacity_ml=350, detected_capacity_ml=355)
        old.save()
        marker = old.root / "history.jsonl"
        marker.write_text("original")
        new = self.profiles.add("two", "", "C", replace="primary")
        self.assertEqual(new.config["presets_f"], {"Tea":132})
        self.assertEqual(new.capacity, 414)
        self.assertIsNone(new.config["detected_capacity_ml"])
        self.assertFalse((new.root / marker.name).exists())
        new.config["presets_f"]["Tea"] = 140
        new.save()
        self.assertEqual(old.config["presets_f"]["Tea"], 132)
        profiles = Profiles(self.root, self.path)
        self.assertIn("primary", profiles.archived)
        self.assertEqual(profiles.resolve("Desk").address, "two")
        with self.assertRaises(ValueError):
            profiles.add("ONE","Old","F")
        profiles.restore("primary")
        again = Profiles(self.root, self.path)
        self.assertEqual(again.resolve("primary").capacity, 350)
        self.assertEqual(marker.read_text(), "original")
        with self.assertRaises(ValueError):
            again.resolve("Desk")

    def test_simulator_isolation_and_cleanup(self):
        folders = []
        def launch(registry):
            self.assertTrue(registry.simulated)
            self.assertEqual(len(registry.items), 5)
            self.assertTrue(registry.root.exists())
            folders.append(registry.root)
        with patch("cli.Profiles", side_effect=AssertionError("real profile access")), \
             patch("menu.run_app", side_effect=launch):
            self.assertEqual(cli.cli(["--simulate"]), 0)
            self.assertEqual(cli.cli(["--replay-day"]), 0)
        self.assertEqual(len(set(folders)), 2)
        self.assertFalse(any(p.exists() for p in folders))
        self.path.write_text("original")
        with self.assertRaises(ValueError):
            simulated_profiles(self.root)
        self.assertEqual(self.path.read_text(), "original")

    def test_reject_conflicting_simulator_flags(self):
        for args in (["0"], ["21"], ["--identify"], ["--set-temp","135"], ["--handoff","0"]):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.cli(["--simulate"] + args)

    def test_diagnostics_are_allowlisted(self):
        snapshot = dict(address="private", label="private", serial="private", command={"message":"private"},
                        status="private", today={"cups":99}, last_battery=0, issue="permission")
        result = report(snapshot)
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn("today", result)
        self.assertEqual(result["last_battery"], 0)
        self.assertEqual(result["issue"], "permission")

    def test_diagnostic_reasons(self):
        self.assertEqual(explain(Exception("turned off"), True)[0], "radio_off")
        self.assertEqual(explain(Exception("not authorized"), True)[0], "permission")
        self.assertEqual(explain(TimeoutError())[0], "timeout")
        self.assertIn("whether", explain(Exception(), True)[1])

    def test_preferences_in_celsius(self):
        data = validate([("Tea","60"), ("","")], [("Night","23:00","00:00","55")],
                        "", "10", "30", False)
        self.assertEqual(data["presets_f"], {"Tea":140})
        self.assertEqual(data["schedule"][0]["temp_f"], 131)
        self.assertIsNone(data["capacity_ml"])

    def test_invalid_preferences(self):
        tea = [("Tea","132")]
        night = [("Night","23:00","01:00","140"), ("Early","00:30","02:00","130")]
        for presets, rules, cap in ((tea, night, ""), (tea, [], "0"), (tea + [("TEA","135")], [], ""),
                                    ([], [], ""), ([("Tea","NaN")], [], ""), (tea, [("X","24:00","12:00","140")], "")):
            with self.assertRaises(ValueError):
                validate(presets, rules, cap, "10", "60", True)

    def test_wait_for_matching_ticket(self):
        profile = self.profiles.add("one","Desk","F")
        status = dict(address=profile.address, connected=True, updated_ts=time.time(), session="abc")
        path = profile.root / "status.json"
        atomic_json(path, status)
        def respond(root, command):
            self.assertEqual(command["session"], "abc")
            self.assertGreater(command["expires"], time.time())
            status["command"] = dict(id=command["id"],state=outcome,message="reply")
            atomic_json(path, status)
        for outcome, code in (("confirmed", 0), ("failed", 1)):
            with patch("cli.Profiles",return_value=self.profiles), patch("cli.enqueue",side_effect=respond), \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(cli.cli(["--identify","--wait"]), code)
