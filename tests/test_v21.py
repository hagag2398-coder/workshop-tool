"""اختبارات v0.18 (إضافة): قراءة الآيفون بـ libimobiledevice + فحص التغطية عند Apple.

القواعد اللي بنحرسها هنا:
- قراءة بس، أوامر ثابتة، قيم محددة — مفيش قراءة الجهاز كله (اللي بتطلّع IMEI ورقم التليفون).
- السيريال مقنّع في الكروت، والكامل بيظهر في خانة النسخ بس.
- مفيش أي خدمة مدفوعة أو API بفلوس: الفحص بيروح على صفحة Apple الرسمية.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v21-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import device_info  # noqa: E402
import reader_core  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

IOS_VALUES = {
    "ios_devices": "F17ABCD12345\n",
    "ios_product": "iPhone12,1\n",
    "ios_version": "17.4.1\n",
    "ios_build": "21E236\n",
    "ios_name": "iPhone Ahmed\n",
    "ios_serial": "F17ABCD12345\n",
    "ios_activation": "Activated\n",
    "ios_battery": "BatteryCurrentCapacity: 86\nBatteryIsCharging: false\n",
    "ios_disk": "TotalDataAvailable: 21474836480\nTotalDiskCapacity: 64000000000\n",
}


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def _tools(adb=False, fastboot=False, ios=True):
    return {"adb": {"found": adb}, "fastboot": {"found": fastboot},
            "idevice_id": {"found": ios}, "ideviceinfo": {"found": ios}}


class IosCommandTests(unittest.TestCase):
    def test_every_ios_command_is_fixed_and_read_only(self):
        ios = {k: v for k, v in reader_core.ALLOWED_COMMANDS.items() if k.startswith("ios_")}
        self.assertGreaterEqual(len(ios), 8)
        for name, argv in ios.items():
            self.assertIn(argv[0], ("idevice_id", "ideviceinfo"), name)
            for part in argv:
                self.assertNotIn(";", part, name)
                self.assertNotIn("|", part, name)
                self.assertNotIn("&", part, name)

    def test_we_never_dump_the_whole_device(self):
        # قراءة كل القيم بتطلّع IMEI ورقم تليفون العميل — ممنوعة
        for argv in reader_core.ALLOWED_COMMANDS.values():
            self.assertNotEqual(tuple(argv), ("ideviceinfo",))
            self.assertNotEqual(tuple(argv), ("ideviceinfo", "-a"))

    def test_install_or_restore_commands_are_absent(self):
        flat = " ".join(" ".join(a) for a in reader_core.ALLOWED_COMMANDS.values())
        for word in ("install", "restore", "backup", "erase", "pair"):
            self.assertNotIn(word, flat, word)


class IosCardTests(unittest.TestCase):
    def test_cards_show_what_matters(self):
        info = {"ProductType": "iPhone12,1", "ProductVersion": "17.4.1", "BuildVersion": "21E236",
                "DeviceName": "iPhone Ahmed", "SerialNumber": "F17ABCD12345",
                "ActivationState": "Activated",
                "battery": {"BatteryCurrentCapacity": "86", "BatteryIsCharging": "false"},
                "disk": {"TotalDataAvailable": "21474836480",
                         "TotalDiskCapacity": "64000000000"}}
        cards = device_info.cards_from_ios(info)
        flat = " ".join(f"{r['k']}={r['v']}" for c in cards for r in c["rows"])
        self.assertIn("iPhone12,1", flat)
        self.assertIn("17.4.1", flat)
        self.assertIn("متفعّل", flat)
        self.assertIn("86%", flat)
        self.assertIn("59.6 جيجا", flat)
        self.assertNotIn("F17ABCD12345", flat)  # السيريال مقنّع
        self.assertIn("F1…45", flat)

    def test_sensitive_keys_are_ignored_even_if_present(self):
        info = {"ProductType": "iPhone12,1", "SerialNumber": "F17ABCD12345",
                "IMEI": "356789012345678", "PhoneNumber": "+201234567890",
                "UniqueDeviceID": "abc123def456"}
        flat = " ".join(f"{r['k']}={r['v']}" for c in device_info.cards_from_ios(info) for r in c["rows"])
        for secret in ("356789012345678", "+201234567890", "abc123def456"):
            self.assertNotIn(secret, flat)

    def test_unactivated_phone_is_reported_honestly(self):
        cards = device_info.cards_from_ios({"ProductType": "iPhone10,3",
                                            "ActivationState": "Unactivated"})
        flat = " ".join(f"{r['k']}={r['v']}" for c in cards for r in c["rows"])
        self.assertIn("مش متفعّل", flat)


class IosReadTests(unittest.TestCase):
    def test_ios_path(self):
        with mock.patch.object(app, "tool_status", return_value=_tools()), \
             mock.patch.object(app, "run_read",
                               side_effect=lambda name, timeout=15: {"ok": True,
                                                                     "stdout": IOS_VALUES.get(name, "")}):
            r = app.read_device()
        self.assertTrue(r["ok"])
        self.assertEqual(r["mode"], "ios")
        self.assertEqual(r["brand"], "apple")
        self.assertEqual(r["section"], "sec-iphone")
        self.assertEqual(r["serial_full"], "F17ABCD12345")
        self.assertTrue(any(c["title"] == "التنشيط" for c in r["cards"]))

    def test_android_wins_when_both_are_plugged(self):
        adb_status = {"found": True, "path": "/x/adb", "source": "مضمّن", "error": "",
                      "server_ok": True, "serial": "R58M12ABCDE", "state": "device",
                      "connected": True, "raw": ""}
        info = ("###PROPS\n[ro.product.manufacturer]: [samsung]\n"
                "[ro.product.model]: [SM-A515F]\n###BATTERY\n  level: 50\n")
        with mock.patch.object(app.adb_tools, "status", return_value=adb_status), \
             mock.patch.object(app, "run_read",
                               side_effect=lambda name, timeout=15: {"ok": True, "stdout": info}):
            r = app.read_device()
        self.assertEqual(r["mode"], "adb")

    def test_no_tools_gives_clear_optional_message(self):
        with mock.patch.object(app, "tool_status", return_value=_tools(ios=False)), \
             mock.patch.object(app, "usb_scan") as fake_usb:
            fake_usb.read_windows_usb.return_value = {"devices": [], "error": "مفيش أجهزة",
                                                      "note": "", "raw": ""}
            r = app.read_device()
        self.assertEqual(r["mode"], "usb")
        self.assertFalse(r["ok"])


class IosUiTests(unittest.TestCase):
    def test_iphone_section_has_the_apple_check(self):
        self.assertIn('id="sec-iphone"', INDEX)
        self.assertIn("https://checkcoverage.apple.com/", INDEX)
        self.assertIn("افحص بالسيريال على Apple", INDEX)
        self.assertIn('id="ios-serial"', INDEX)
        self.assertIn("copySerial", INDEX)

    def test_iphone_section_explains_the_tools_are_optional(self):
        self.assertIn("https://libimobiledevice.org/", INDEX)
        self.assertIn("ثق", INDEX)
        self.assertIn("اختيارية", INDEX)

    def test_no_paid_service_is_referenced(self):
        self.assertIn("مفيش أي خدمة مدفوعة", INDEX)
        # كل رابط خارجي في الواجهة لازم يكون موقع رسمي معروف
        import re
        allowed = {"checkcoverage.apple.com", "libimobiledevice.org", "github.com",
                   "developer.samsung.com", "dl.google.com", "www.apple.com"}
        hosts = {re.sub(r"^https?://([^/]+).*$", r"\1", u)
                 for u in re.findall(r"https?://[^\s\"'<>]+", INDEX)}
        self.assertTrue(hosts)
        self.assertEqual(hosts - allowed, set(), "روابط مش رسمية في الواجهة")

    def test_client_report_still_masks_the_serial(self):
        # التقرير للعميل بياخد السيريال من store (مقنّع) مش من قراءة الآيفون
        self.assertNotIn("serial_full", (ROOT / "business.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
