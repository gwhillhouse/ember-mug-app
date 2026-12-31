import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from macos.entry import first_launch, import_primary
from profiles import Profiles


class DistributionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config.json"
        self.source = self.root / "old.json"
        self.binding = self.root / "primary-address.json"

    def test_fresh_install_needs_no_import(self):
        self.assertTrue(first_launch(self.root))
        self.assertFalse(self.config.exists())

    def test_upgrade_preserves_settings_and_source(self):
        self.binding.write_text('"Desk"')
        data = json.dumps(dict(mug_address="desk", nickname="Morning", temperature_unit="C"))
        self.source.write_text(data)
        import_primary(self.root, self.source)
        self.assertEqual(self.source.read_text(), data)
        self.assertTrue(first_launch(self.root))
        import_primary(self.root, None)
        p = Profiles(self.root, self.config).resolve(None)
        self.assertEqual((p.label, p.config["temperature_unit"]), ("Morning", "C"))

    def test_other_mug_does_not_inherit_history(self):
        self.binding.write_text('"Desk"')
        self.source.write_text('{"mug_address":"Someone else"}')
        with self.assertRaises(ValueError):
            import_primary(self.root, self.source)
        self.assertFalse(self.config.exists())
        import_primary(self.root, None)
        self.assertEqual(Profiles(self.root, self.config).resolve(None).address, "Desk")
