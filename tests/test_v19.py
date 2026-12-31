"""اختبارات v0.19: قراءة بيانات الجهاز من غير adb (من قايمة أجهزة USB في ويندوز).

الفني اعترض بحق: الجهاز ظاهر في Device Manager والبرنامج مش بيقرا منه حاجة من غير adb.
الحل: قراءة تعريف USB من ويندوز — الشركة (VID)، والـPID، واسم الجهاز عند ويندوز،
والسيريال لو الجهاز بيبعته (مقنّع). قراءة بس، ومن غير أي كتابة على الموبايل.
"""
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v19-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import store  # noqa: E402
import usb_scan  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class InstanceIdTests(unittest.TestCase):
    def test_samsung_with_serial(self):
        info = usb_scan.parse_instance_id(r"USB\VID_04E8&PID_6860\R58M12ABCDE")
        self.assertEqual((info["vid"], info["pid"], info["vendor"]), (0x04E8, 0x6860, "Samsung"))
        self.assertEqual(info["serial"], "R58M12ABCDE")

    def test_composite_child_has_no_serial(self):
        # أجهزة MI_00 بتحط مسار داخلي مكان السيريال — لازم ما نعتبرهوش سيريال
        info = usb_scan.parse_instance_id(r"USB\VID_04E8&PID_6860&MI_00\6&1a2b3c&0&0000")
        self.assertEqual(info["vendor"], "Samsung")
        self.assertEqual(info["serial"], "")

    def test_lowercase_hex_and_unknown_vendor(self):
        info = usb_scan.parse_instance_id(r"usb\vid_2717&pid_ff40\abcdef123456")
        self.assertEqual((info["vid"], info["vendor"]), (0x2717, "Xiaomi"))
        unknown = usb_scan.parse_instance_id(r"USB\VID_046D&PID_C077\5&2a1b")
        self.assertEqual(unknown["vendor"], "")

    def test_garbage_returns_none(self):
        for bad in ("", None, "not-a-device", "USB\\ROOT_HUB30\\4&1&0"):
            self.assertIsNone(usb_scan.parse_instance_id(bad), bad)


class MaskTests(unittest.TestCase):
    def test_masks_middle(self):
        self.assertEqual(usb_scan.mask_serial("R58M12ABCDE"), "R5…DE")

    def test_short_and_empty(self):
        self.assertEqual(usb_scan.mask_serial("abc"), "…")
        self.assertEqual(usb_scan.mask_serial(""), "")


class ParsePnpTests(unittest.TestCase):
    SAMPLE = json.dumps([
        {"FriendlyName": "SAMSUNG Mobile USB Composite Device",
         "InstanceId": r"USB\VID_04E8&PID_6860\R58M12ABCDE", "Status": "OK", "Class": "USB"},
        {"FriendlyName": "USB Input Device",
         "InstanceId": r"USB\VID_046D&PID_C077\5&2a1b", "Status": "OK", "Class": "HIDClass"},
    ], ensure_ascii=False)

    def test_single_object_is_accepted(self):
        one = json.dumps({"FriendlyName": "SAMSUNG Mobile USB Composite Device",
                          "InstanceId": r"USB\VID_04E8&PID_6860\R58M12ABCDE", "Status": "OK"})
        devices = usb_scan.parse_pnp(one)
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["vendor"], "Samsung")

    def test_list_is_parsed_and_serial_masked(self):
        devices = usb_scan.parse_pnp(self.SAMPLE)
        self.assertEqual(len(devices), 2)
        samsung = devices[0]
        self.assertEqual(samsung["name"], "SAMSUNG Mobile USB Composite Device")
        self.assertEqual(samsung["serial_masked"], "R5…DE")
        self.assertNotIn(samsung["serial"], json.dumps(samsung["serial_masked"]))

    def test_phones_filter_drops_keyboards(self):
        devices = usb_scan.parse_pnp(self.SAMPLE)
        self.assertEqual([d["vendor"] for d in usb_scan.phones(devices)], ["Samsung"])

    def test_broken_or_empty_output(self):
        for bad in ("", "   ", "not json", "{}", "[]", json.dumps([{"InstanceId": "junk"}])):
            self.assertEqual(usb_scan.parse_pnp(bad), [], bad)


class SafetyTests(unittest.TestCase):
    def test_commands_are_read_only(self):
        for command in (usb_scan.PS_PNP, usb_scan.PS_CIM):
            self.assertRegex(command, r"Get-PnpDevice|Get-CimInstance")
            for forbidden in ("Set-", "Remove-", "Restart-", "Update-", "Start-Process",
                              "Invoke-Expression", "New-Item", "Add-", "format", "pnp_", "devcon"):
                self.assertNotIn(forbidden, command, f"{forbidden} في أمر القراءة")

    def test_non_windows_returns_error_without_running(self):
        result = usb_scan.read_windows_usb()
        if os.name == "nt":
            self.assertIn("platform", result)
        else:
            self.assertFalse(result["ran"])
            self.assertEqual(result["devices"], [])
            self.assertIn("ويندوز", result["error"])

    def test_note_explains_the_limits(self):
        self.assertIn("أقل من قراءة ADB", usb_scan.NOTE)
        self.assertIn("مفيش أي كتابة", usb_scan.NOTE)


class UsbEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.make_server(0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_endpoint_shape(self):
        with urllib.request.urlopen(self.base + "/api/usb", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            body = json.loads(resp.read().decode("utf-8"))
        for key in ("platform", "ran", "error", "devices", "note", "raw"):
            self.assertIn(key, body)


class UsbUiTests(unittest.TestCase):
    def test_section_and_button_exist(self):
        # v0.18: القسم اندمج في الرئيسية كزرار بديل جوه كروت القراءة
        self.assertIn("اقرأ من ويندوز", INDEX)
        self.assertIn("loadUsb", INDEX)
        self.assertIn("بيانات من غير ADB", (ROOT / "device_info.py").read_text(encoding="utf-8"))

    def test_raw_output_is_shown_on_failure(self):
        self.assertIn("المخرجات الخام من ويندوز", INDEX)

    def test_ui_shows_vendor_and_masked_serial(self):
        self.assertIn("serial_masked", INDEX)
        self.assertIn("d.vendor", INDEX)


if __name__ == "__main__":
    unittest.main()
