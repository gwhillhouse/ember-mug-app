import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import ember_mug_app as app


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
            self.assertEqual(app.launcher_command(), [os.path.abspath(__file__)])
