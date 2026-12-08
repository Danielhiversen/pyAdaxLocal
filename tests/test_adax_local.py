"""Unit tests for adax_local BLE provisioning helpers."""

import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Allow running tests even in minimal environments without optional deps.
if "async_timeout" not in sys.modules:
    sys.modules["async_timeout"] = types.ModuleType("async_timeout")
if "bleak" not in sys.modules:
    sys.modules["bleak"] = types.ModuleType("bleak")
if "bleak_retry_connector" not in sys.modules:
    brc_stub = types.ModuleType("bleak_retry_connector")
    brc_stub.BleakClientWithServiceCache = object
    brc_stub.establish_connection = AsyncMock()
    sys.modules["bleak_retry_connector"] = brc_stub

import adax_local  # noqa: E402


class FakeBleClient:
    """Minimal fake Bleak client for provisioning tests."""

    def __init__(self, notification_payload=None):
        self.is_connected = True
        self.written_chunks = []
        self.disconnected = False
        self._callback = None
        self._notification_payload = notification_payload

    async def start_notify(self, _uuid, callback):
        self._callback = callback

    async def write_gatt_char(self, _uuid, data):
        self.written_chunks.append(bytes(data))
        if (
            self._callback is not None
            and self._notification_payload is not None
            and data[1] == 1
        ):
            self._callback(None, bytearray(self._notification_payload))

    async def disconnect(self):
        self.is_connected = False
        self.disconnected = True


class TestAdaxLocal(unittest.IsolatedAsyncioTestCase):
    """Tests for AdaxConfig and BLE discovery helpers."""

    async def test_configure_device_with_injected_ble_device(self):
        """Injected ble_device skips BleakScanner.discover and disconnects."""
        fake_device = MagicMock()
        fake_device.name = "Adax-Test"
        fake_client = FakeBleClient(notification_payload=[0, 10, 2, 40, 22])

        config = adax_local.AdaxConfig("MySSID", "MySecret")
        with (
            patch.object(
                adax_local,
                "establish_connection",
                new=AsyncMock(return_value=fake_client),
            ) as mock_connect,
            patch.object(
                adax_local,
                "scan_for_available_ble_device",
                new=AsyncMock(side_effect=AssertionError("Should not scan")),
            ),
        ):
            ok = await config.configure_device(
                ble_device=fake_device, mac_id=334816731268984
            )

        self.assertTrue(ok)
        self.assertEqual(config.device_ip, "10.2.40.22")
        self.assertEqual(config.mac_id, 334816731268984)
        self.assertTrue(fake_client.disconnected)
        mock_connect.assert_awaited_once()

        payload = b"".join(chunk[2:] for chunk in fake_client.written_chunks).decode(
            "ascii"
        )
        self.assertIn("command=join&ssid=MySSID&psk=MySecret&token=", payload)

    async def test_configure_device_invalid_wifi_propagates_and_disconnects(self):
        """Invalid Wi-Fi notification raises InvalidWifiCred and disconnects."""
        fake_device = MagicMock()
        fake_device.name = "Adax-Test"
        fake_client = FakeBleClient(
            notification_payload=[adax_local.BLE_COMMAND_STATUS_INVALID_WIFI]
        )

        config = adax_local.AdaxConfig("MySSID", "WrongPass")
        with patch.object(
            adax_local,
            "establish_connection",
            new=AsyncMock(return_value=fake_client),
        ):
            with self.assertRaises(adax_local.InvalidWifiCred):
                await config.configure_device(ble_device=fake_device, mac_id=12345)

        self.assertTrue(fake_client.disconnected)

    async def test_scan_skips_unavailable_heater_to_find_available_one(self):
        """An already-registered heater does not shadow an available heater."""
        unavailable_dev = MagicMock(name="registered")
        unavailable_adv = MagicMock()
        unavailable_adv.service_uuids = [adax_local.UUID_ADAX_BLE_SERVICE]
        # type=5, status=1 (registered), 8-byte mac_id
        unavailable_adv.manufacturer_data = {
            5 + 1 * 256: bytes([0, 1, 0x30, 0x83, 0x98, 0x55, 0x07, 0x78])
        }

        available_dev = MagicMock(name="available")
        available_adv = MagicMock()
        available_adv.service_uuids = [adax_local.UUID_ADAX_BLE_SERVICE]
        # type=5, status=0 (available), 8-byte mac_id
        available_adv.manufacturer_data = {
            5 + 0 * 256: bytes([0, 1, 0x30, 0x83, 0x98, 0x55, 0x07, 0x79])
        }

        fake_bleak = MagicMock()
        fake_bleak.BleakScanner.discover = AsyncMock(
            return_value={
                "AA:AA": (unavailable_dev, unavailable_adv),
                "BB:BB": (available_dev, available_adv),
            }
        )

        with patch.object(adax_local, "bleak", fake_bleak):
            dev, mac_id = await adax_local.scan_for_available_ble_device(retry=0)

        self.assertIs(dev, available_dev)
        self.assertEqual(mac_id, 0x01308398550779)

    def test_device_available_guards_short_manufacturer_data(self):
        """Short/empty manufacturer_data returns False instead of IndexError."""
        self.assertFalse(adax_local.device_available([]))
        self.assertFalse(adax_local.device_available([5]))
        self.assertFalse(adax_local.device_available([5, 0, 1, 2]))
        self.assertTrue(
            adax_local.device_available([5, 0, 0x30, 0x83, 0x98, 0x55, 0x07, 0x78])
        )
        self.assertTrue(
            adax_local.device_available(
                [5, 0, 0, 1, 0x30, 0x83, 0x98, 0x55, 0x07, 0x78]
            )
        )


if __name__ == "__main__":
    unittest.main()
