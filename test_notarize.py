from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from macos import notarize


class NotarizationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch("macos.notarize.print"))
        self.root = Path(temp.name)
        sums = []
        for name in notarize.ARCHES:
            dmg = self.root / f"Ember-Mug-{name}.dmg"
            dmg.write_bytes(name.encode())
            sums.append(f"{notarize.sha256(dmg)}  {dmg.name}\n")
        (self.root / "SHA256SUMS.txt").write_text("".join(sums))

    def test_both_inputs_must_match_before_signing(self):
        notarize.check_inputs(self.root)
        (self.root / "Ember-Mug-Intel.dmg").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            notarize.check_inputs(self.root)

    def test_only_one_matching_developer_id_is_usable(self):
        valid = '1) ' + 'A' * 40 + ' "Developer ID Application: Test (EXAMPLE123)"'
        with patch.object(notarize, "output", return_value=valid) as listing:
            self.assertEqual(notarize.identity_for("EXAMPLE123"), 'A' * 40)
            with self.assertRaises(ValueError):
                notarize.identity_for("WRONG12345")
            listing.return_value = valid.replace("Developer ID Application", "Apple Development")
            with self.assertRaises(ValueError):
                notarize.identity_for("EXAMPLE123")
            listing.return_value = valid + "\n" + valid.replace("A" * 40, "B" * 40)
            with self.assertRaises(ValueError):
                notarize.identity_for("EXAMPLE123")

    def test_failed_submission_is_never_stapled(self):
        with patch.object(notarize, "output", return_value='{"status":"Invalid","id":"example"}'), \
                patch.object(notarize, "run") as run:
            with self.assertRaises(ValueError):
                notarize.submit(self.root / "test.dmg", "profile")
            run.assert_called_once_with("xcrun", "notarytool", "log", "example", "--keychain-profile", "profile")

    def test_ticket_and_gatekeeper_are_checked_after_acceptance(self):
        with patch.object(notarize, "output", return_value='{"status":"Accepted","id":"example"}'), \
                patch.object(notarize, "run") as run:
            notarize.submit(self.root / "test.dmg", "profile")
            self.assertEqual([c.args[:3] for c in run.call_args_list], [
                ("xcrun", "notarytool", "log"), ("xcrun", "stapler", "staple"),
                ("xcrun", "stapler", "validate"), ("spctl", "--assess", "--type"),
            ])

    def test_rehearsal_never_submits_or_saves_an_output(self):
        with patch("sys.argv", ["notarize.py", "2.3.4", str(self.root), "--check"]), \
                patch.object(notarize, "package") as package, patch.object(notarize, "output") as output:
            package.side_effect = lambda src, dest, *args: dest.write_bytes(src.read_bytes())
            notarize.main()
            self.assertEqual([c.args[4] for c in package.call_args_list], ["-", "-"])
            output.assert_not_called()
            self.assertFalse((self.root / "notarized-2.3.4").exists())
