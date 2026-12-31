import asyncio
import os
import plistlib
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import bleak
from ember_mug.consts import DEVICE_SERVICE_UUIDS, DeviceModel, EMBER_BLE_SIG
from ember_mug.data import ModelInfo
from devices import advertised_model, check_capabilities, resolve_model
from history import CoasterWatch
import mug_ble
from profiles import Profiles
import settings


class Startup(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plist = self.root / "test.plist"
        self.enterContext(patch.object(settings, "LAUNCH_AGENT_PATH", self.plist))
        self.launcher = str(self.root / "ember-launcher")
        Path(self.launcher).touch()
        self.enterContext(patch.dict(os.environ, EMBER_MUG_LAUNCHER=self.launcher))

    def test_process_lock_covers_only_real_app(self):
        script = """import sys, cli, settings
from pathlib import Path
from unittest.mock import patch
cli.SUPPORT_DIR = Path(sys.argv[1])
with patch("menu.run_app") as run:
    cli.cli([])
    assert not run.called
    cli.cli(["--simulate", "1"])
    assert run.called
"""
        with settings.acquire_instance(self.root):
            child = subprocess.run([sys.executable, "-c", script, str(self.root)],
                                   capture_output=True, text=True, cwd=Path(__file__).parent, timeout=10)
            self.assertEqual(child.returncode, 0, child.stderr)
            self.assertIn("already running", child.stderr)
        with settings.acquire_instance(self.root) as new:
            self.assertFalse(new.closed)

    def test_repair_preserves_existing_options_and_is_idempotent(self):
        self.plist.write_bytes(plistlib.dumps(dict(Label=settings.BUNDLE_ID, Program="/old",
                                                 ProgramArguments=["python", "old.py"], RunAtLoad=True)))
        with patch("settings.subprocess.run") as shell:
            self.assertTrue(settings.repair_login())
            self.assertFalse(settings.repair_login())
            shell.assert_not_called()
        saved = plistlib.loads(self.plist.read_bytes())
        self.assertNotIn("Program", saved)
        self.assertTrue(saved["RunAtLoad"])
        self.assertEqual(saved["ProgramArguments"], [self.launcher])

    def test_login_repair_never_enables_or_overwrites_other_items(self):
        self.assertFalse(settings.repair_login())
        self.assertFalse(self.plist.exists())
        for payload in (plistlib.dumps({"Label": "elsewhere"}), b"broken"):
            self.plist.write_bytes(payload)
            with patch.object(settings.log, "exception"):
                self.assertFalse(settings.repair_login())
            self.assertEqual(self.plist.read_bytes(), payload)

    def test_cache_is_per_device_not_per_nickname(self):
        adv = Obj(manufacturer_data={EMBER_BLE_SIG: bytes([0, 9, 2, 1])}, service_uuids=[])
        info = advertised_model(adv)
        self.assertEqual(info.model, DeviceModel.TUMBLER_16_OZ)
        profiles = Profiles(self.root, self.root/"config.json")
        profiles.add("one", "Desk", "F", detected_model=info.model.name)
        profiles = Profiles(self.root, self.root/"config.json")
        device = Obj(name="Travel")
        model, source = resolve_model(device, None, profiles.resolve().config)
        self.assertEqual(model.model, DeviceModel.TUMBLER_16_OZ)
        self.assertEqual(source, "cached")
        new = profiles.add("two", "Desk", "F", replace="primary")
        self.assertIsNone(new.config["detected_model"])
        self.assertEqual(resolve_model(Obj(name=None), None, new.config)[1], "unknown")
        self.assertEqual(resolve_model(device, adv, {"detected_model":"CUP_6_OZ"})[1], "advertisement")

    def test_legacy_decoder_does_not_cache_mug3_as_mug2(self):
        adv = Obj(manufacturer_data={EMBER_BLE_SIG: bytes([0, 1, 3, 0])})
        with patch("devices.get_model_info_from_advertiser_data", return_value=ModelInfo(DeviceModel.MUG_2_10_OZ)):
            self.assertIsNone(advertised_model(adv))

    def test_absent_name_characteristic_only_restricts_this_mug(self):
        model = ModelInfo(DeviceModel.MUG_2_14_OZ)
        other = ModelInfo(DeviceModel.MUG_2_14_OZ)
        services = Obj(get_characteristic=lambda uuid: None)
        mug = Obj(data=Obj(model_info=model), _client=Obj(services=services))
        self.assertNotIn("name", check_capabilities(mug))
        self.assertNotIn("name", model.device_attributes)
        self.assertIn("name", other.device_attributes)
        self.assertIn("target_temp", model.device_attributes)

    def test_mug3_capabilities(self):
        model = Obj(model=Obj(name="MUG_3_14_OZ"), device_attributes={"name","target_temp","dsk","udsk"})
        self.assertEqual(check_capabilities(Obj(data=Obj(model_info=model))), {"target_temp","dsk","udsk"})

    def test_charging_requires_empty_continuous_contact_and_no_progress(self):
        watch = CoasterWatch()
        battery = Obj(percent=42, on_charging_base=True)
        for minute in range(60):
            self.assertFalse(watch.update(minute*60, battery, False))
        for minute in range(60,80):
            self.assertFalse(watch.update(minute*60, battery, True))
        self.assertTrue(watch.update(80*60, battery, True))
        self.assertFalse(watch.update(81*60, battery, True))
        self.assertTrue(watch.stalled)
        battery.percent += 1
        self.assertFalse(watch.update(82*60, battery, True))
        self.assertFalse(watch.stalled)
        self.assertFalse(watch.update(120*60, battery, True))
        battery.percent = 99
        for minute in range(121,147):
            self.assertFalse(watch.update(minute*60, battery, True))
        self.assertFalse(watch.stalled)


class Transport(IsolatedAsyncioTestCase):
    async def test_public_adapter(self):
        adapter = Obj(get_connected_devices=AsyncMock(return_value=["mug"]))
        with patch.object(bleak, "BleakAdapter", Obj(get=AsyncMock(return_value=adapter)), create=True):
            self.assertEqual(await mug_ble.connected_devices(), ["mug"])
            adapter.get_connected_devices.assert_awaited_once_with(DEVICE_SERVICE_UUIDS)

    async def test_legacy_adapter(self):
        manager = Mock()
        manager.wait_until_ready = AsyncMock()
        peripheral = Mock()
        peripheral.identifier().UUIDString.return_value = "AA"
        peripheral.name.return_value = "Desk"
        query = manager.central_manager.retrieveConnectedPeripheralsWithServices_
        query.return_value = [peripheral]
        with patch.object(bleak, "BleakAdapter", None, create=True), \
             patch("bleak.backends.corebluetooth.CentralManagerDelegate.CentralManagerDelegate", return_value=manager):
            devices = await mug_ble.connected_devices()
        self.assertEqual(devices[0].address, "AA")
        self.assertEqual(len(query.call_args.args[0]), len(DEVICE_SERVICE_UUIDS))

    async def test_renamed_device_detected_by_service(self):
        adv = Obj(service_uuids=[DEVICE_SERVICE_UUIDS[-1].upper()], manufacturer_data={}, rssi=-50)
        scanner = Obj(discovered_devices_and_advertisement_data={"AA": (Obj(address="AA",name="Kitchen"),adv)})
        with patch.object(mug_ble, "connected_devices", AsyncMock(return_value=[])), \
             patch.object(mug_ble, "BleakScanner") as scan, patch.object(asyncio, "sleep", AsyncMock()):
            scan.return_value.__aenter__.return_value = scanner
            self.assertEqual(len(await mug_ble.scan_mugs()),1)

    async def test_legacy_context_disconnects_on_cancel_and_success(self):
        client = Obj(is_connected=True)
        async def close():
            client.is_connected = False
        mug = Obj(_client=client,disconnect=AsyncMock(side_effect=close))
        @asynccontextmanager
        async def legacy():
            yield
            await mug.disconnect()
        mug.connection = legacy
        with self.assertRaises(asyncio.CancelledError):
            async with mug_ble.managed_connection(mug):
                raise asyncio.CancelledError
        self.assertFalse(client.is_connected)
        client.is_connected = True
        async with mug_ble.managed_connection(mug):
            pass
        self.assertEqual(mug.disconnect.await_count,2)

    async def test_connected_mug_survives_scan_failure(self):
        mug = Obj(address="AA", name="Kitchen")
        with patch.object(mug_ble, "connected_devices", AsyncMock(return_value=[mug])), \
             patch.object(mug_ble, "BleakScanner", side_effect=TimeoutError()), \
             self.assertLogs("ember-mug", "WARNING"):
            self.assertEqual(await mug_ble.scan_mugs(), [(mug, None)])

    async def test_stale_notifications_do_not_cross_sessions(self):
        session = mug_ble.BluetoothSession()
        session.mug = object()
        session._stop = asyncio.Event()
        session._on_statistics = Mock()
        callback = session._statistics_handler(session.mug)
        callback(None, b"ok")
        session.mug = object()
        callback(None, b"late")
        session._on_statistics.assert_called_once_with(None, b"ok")
