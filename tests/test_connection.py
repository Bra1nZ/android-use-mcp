from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from android_use import mdns
from android_use.adb import _is_disconnect_error
from android_use.connection import (
    Connector,
    DeviceRecord,
    StateStore,
    parse_device_lines,
    split_serial,
)
from android_use.errors import ConnectionError

PAIR_DIALOG = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node text="Wi-Fi pairing" bounds="[0,0][1080,100]" />
  <node text="Wi-Fi pairing code" bounds="[0,100][1080,200]" />
  <node text="123 456" bounds="[0,200][1080,300]" />
  <node text="IP address &amp; Port" bounds="[0,300][1080,400]" />
  <node text="192.168.1.20:46031" bounds="[0,400][1080,500]" />
</hierarchy>
"""


def service(instance: str, host: str, port: int) -> mdns.MdnsService:
    return mdns.MdnsService(
        instance=instance,
        service_type=mdns.CONNECT_SERVICE,
        host=host,
        port=port,
    )


class SerialTests(unittest.TestCase):
    def test_split_wireless_and_usb(self) -> None:
        self.assertEqual(split_serial("192.168.1.20:33683"), ("192.168.1.20", 33683))
        self.assertEqual(split_serial("R58M12345AB"), (None, None))
        self.assertEqual(split_serial("emulator-5554"), (None, None))

    def test_parse_devices(self) -> None:
        output = (
            "List of devices attached\n"
            "192.168.1.20:33683    device product:c1sser model:SM_N980F device:c1s\n"
            "192.168.1.21:40589    unauthorized\n"
        )
        devices = parse_device_lines(output)
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0]["state"], "device")
        self.assertEqual(devices[0]["model"], "SM_N980F")
        self.assertEqual(devices[1]["state"], "unauthorized")

    def test_disconnect_detection(self) -> None:
        self.assertTrue(
            _is_disconnect_error("adb: device '192.168.1.20:33683' not found")
        )
        self.assertTrue(_is_disconnect_error("error: device offline"))
        self.assertFalse(_is_disconnect_error("uiautomator dump failed"))


class StateTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(Path(tmp) / "state.json")
            self.assertIsNone(store.load())
            record = DeviceRecord(
                serial="192.168.1.20:33683",
                host="192.168.1.20",
                port=33683,
                instance="adb-R58M12345AB-zy98vQ._adb-tls-connect._tcp.local",
                model="SM-N980F",
                subnet="192.168.1.0/24",
            )
            store.save(record)
            loaded = store.load()
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.serial, record.serial)
            self.assertEqual(loaded.instance, record.instance)
            self.assertEqual(loaded.updated_at is not None, True)

    def test_corrupt_state_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(StateStore(path).load())


class PairingDialogTests(unittest.TestCase):
    def test_reads_code_and_address(self) -> None:
        host, port, code = Connector._pair_dialog_details(PAIR_DIALOG)
        self.assertEqual(host, "192.168.1.20")
        self.assertEqual(port, 46031)
        self.assertEqual(code, "123456")

    def test_six_digit_code_is_not_a_port(self) -> None:
        xml = '<hierarchy><node text="46031" /><node text="123456" /></hierarchy>'
        host, port, code = Connector._pair_dialog_details(xml)
        self.assertIsNone(host)
        self.assertEqual(port, 46031)
        self.assertEqual(code, "123456")


class MatchingTests(unittest.TestCase):
    def test_port_change_matches_by_host_and_model(self) -> None:
        record = DeviceRecord(
            serial="192.168.1.20:33683",
            host="192.168.1.20",
            port=33683,
            model="SM_N980F",
        )
        device = {
            "serial": "192.168.1.20:55555",
            "state": "device",
            "model": "SM_N980F",
        }
        self.assertTrue(Connector._matches_record(device, record, None))

    def test_reused_ip_with_another_model_is_rejected(self) -> None:
        record = DeviceRecord(
            serial="192.168.1.20:33683",
            host="192.168.1.20",
            port=33683,
            model="SM_N980F",
        )
        device = {
            "serial": "192.168.1.20:55555",
            "state": "device",
            "model": "Pixel_7",
        }
        self.assertFalse(Connector._matches_record(device, record, None))

    def test_explicit_serial_always_matches(self) -> None:
        self.assertTrue(
            Connector._matches_record(
                {"serial": "192.168.1.21:40589", "state": "device"},
                None,
                "192.168.1.21:40589",
            )
        )

    def test_present_adopts_changed_port(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            connector = Connector(
                adb_path="/bin/true", state_path=Path(tmp) / "state.json"
            )
            connector.store.save(
                DeviceRecord(
                    serial="192.168.1.20:33683",
                    host="192.168.1.20",
                    port=33683,
                    instance="adb-R58M12345AB._adb-tls-connect._tcp.local",
                    model="SM_N980F",
                    subnet="192.168.1.0/24",
                )
            )
            record = connector._present(
                [
                    {
                        "serial": "192.168.1.20:41234",
                        "state": "device",
                        "model": "SM_N980F",
                    }
                ],
                wanted=None,
                record=connector.store.load(),
            )
            self.assertIsNotNone(record)
            assert record is not None
            self.assertEqual(record.port, 41234)

    def test_usb_recovery_for_a_wireless_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            connector = Connector(
                adb_path="/bin/true", state_path=Path(tmp) / "state.json"
            )
            connector.store.save(
                DeviceRecord(
                    serial="192.168.1.20:33683",
                    host="192.168.1.20",
                    port=33683,
                    model="SM_N980F",
                    subnet="192.168.1.0/24",
                )
            )
            record = connector._present(
                [{"serial": "R58M12345AB", "state": "device", "model": "SM_N980F"}],
                wanted=None,
                record=connector.store.load(),
            )
            self.assertIsNotNone(record)
            assert record is not None
            self.assertEqual(record.serial, "R58M12345AB")
            self.assertEqual(record.transport, "usb")

    def test_usb_device_with_another_model_is_not_adopted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            connector = Connector(
                adb_path="/bin/true", state_path=Path(tmp) / "state.json"
            )
            connector.store.save(
                DeviceRecord(
                    serial="192.168.1.20:33683",
                    host="192.168.1.20",
                    port=33683,
                    model="SM_N980F",
                    subnet="192.168.1.0/24",
                )
            )
            record = connector._present(
                [{"serial": "ZY22ABCDEF", "state": "device", "model": "Pixel_7"}],
                wanted=None,
                record=connector.store.load(),
            )
            self.assertIsNone(record)


class ChooseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connector = Connector(adb_path="/bin/true")

    def test_single_candidate_without_history(self) -> None:
        candidate = service("adb-AAA", "192.168.1.20", 33683)
        self.assertEqual(
            self.connector._choose([candidate], wanted=None, record=None), [candidate]
        )

    def test_multiple_candidates_without_history_are_rejected(self) -> None:
        candidates = [
            service("adb-AAA", "192.168.1.20", 33683),
            service("adb-BBB", "192.168.1.21", 40589),
        ]
        with self.assertRaises(ConnectionError):
            self.connector._choose(candidates, wanted=None, record=None)

    def test_known_instance_wins(self) -> None:
        known = service("adb-known", "192.168.1.22", 40000)
        other = service("adb-other", "192.168.1.21", 40589)
        record = DeviceRecord(serial="192.168.1.20:33683", host="192.168.1.20")
        record.instance = "adb-known"
        self.assertEqual(
            self.connector._choose([other, known], wanted=None, record=record), [known]
        )

    def test_unknown_phone_is_never_adopted_silently(self) -> None:
        other = service("adb-other", "192.168.1.21", 40589)
        record = DeviceRecord(
            serial="192.168.1.20:33683", host="192.168.1.20", instance="adb-known"
        )
        with self.assertRaises(ConnectionError) as context:
            self.connector._choose([other], wanted=None, record=record)
        self.assertIn("Not connecting to them automatically", str(context.exception))

    def test_single_candidate_after_a_usb_record_is_accepted(self) -> None:
        candidate = service("adb-AAA", "192.168.1.20", 33683)
        record = DeviceRecord(serial="R58M12345AB", host=None)
        self.assertEqual(
            self.connector._choose([candidate], wanted=None, record=record),
            [candidate],
        )


if __name__ == "__main__":
    unittest.main()
