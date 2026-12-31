import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import mug_ble as app
from settings import launcher_command


class PairingTests(IsolatedAsyncioTestCase):
    async def test_only_saved_mug(self):
        other = SimpleNamespace(address="BB")
        saved = SimpleNamespace(address="AA")
        with patch.object(app, "connected_devices", AsyncMock(return_value=[other, saved])):
            self.assertIs(await app.find_connected_mug("aa"), saved)
            self.assertIsNone(await app.find_connected_mug("CC"))
            self.assertIsNone(await app.find_connected_mug(""))

    async def test_single_mug_without_address(self):
        mug = SimpleNamespace(address="AA")
        with patch.object(app, "connected_devices", AsyncMock(return_value=[mug])):
            self.assertIs(await app.find_connected_mug(""), mug)

    async def test_adapter_unavailable(self):
        with patch.object(app, "connected_devices", AsyncMock(side_effect=ImportError)):
            self.assertIsNone(await app.find_connected_mug("AA"))

    def test_login_uses_launcher(self):
        with patch.dict(os.environ, {"EMBER_MUG_LAUNCHER": os.path.abspath(__file__)}):
            self.assertEqual(launcher_command(), [os.path.abspath(__file__)])

    async def test_fast_path_without_scan(self):
        saved = SimpleNamespace(address="AA")
        with patch.object(app, "connected_devices", AsyncMock(return_value=[saved])), patch.object(app, "find_device", AsyncMock()) as scan:
            self.assertEqual(await app.discover("aa", 15), (saved, None))
            scan.assert_not_awaited()

    async def test_scans_only_saved_address(self):
        with patch.object(app, "connected_devices", AsyncMock(return_value=[])), patch.object(app, "find_device", AsyncMock(return_value=(None, None))) as scan:
            self.assertEqual(await app.discover("AA", 15), (None, None))
            scan.assert_awaited_once_with(mac="AA", timeout=15)
