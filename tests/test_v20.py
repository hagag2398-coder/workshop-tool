"""اختبارات v0.18: الرئيسية بقت قراءة واحدة + أقسام حسب النوع.

اللي بيتأكد هنا:
- read_device بيختار المسار الصح: adb → fastboot → ويندوز.
- الكروت الستة بتتبني من مخرجات حقيقية، والسيريال مقنّع، ومفيش IMEI.
- الواجهة فيها قسم لكل نوع، وزرار قراءة واحد، ومفيش تأكيد على القراءة.
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v20-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import device_info  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

ADB_DEVICES = ("List of devices attached\n"
               "R58M12ABCDE          device product:a51xx model:SM_A515F device:a51 transport_id:1\n\n")

ADB_INFO = """###PROPS
[ro.product.manufacturer]: [samsung]
[ro.product.model]: [SM-A515F]
[ro.product.device]: [a51]
[ro.build.version.release]: [13]
[ro.build.version.sdk]: [33]
[ro.build.display.id]: [A515FXXU5FXD3]
[ro.csc.sales_code]: [EGY]
[persist.sys.locale]: [ar-EG]
[ro.boot.verifiedbootstate]: [green]
[ro.boot.warranty_bit]: [0]
[gsm.operator.alpha]: [Vodafone EG]
[ro.serialno]: [R58M12ABCDE]
###BATTERY
Current Battery Service state:
  status: 2
  health: 2
  level: 78
  voltage: 4012
  temperature: 312
  technology: Li-ion
###DF
Filesystem      1K-blocks      Used Available Use% Mounted on
/dev/block/dm-6 115343360  41234567  74108793  36% /data
###MEM
MemTotal:        3739452 kB
MemAvailable:    1201123 kB
###AID
a1b2c3d4e5f60718
"""

ADB_STATUS = {"found": True, "path": r"C:\tool\platform-tools\adb.exe", "source": "مضمّن مع الأداة",
              "error": "", "version": "Android Debug Bridge version 1.0.41", "server_ok": True,
              "serial": "R58M12ABCDE", "state": "device", "connected": True,
              "raw": "$ adb devices -l\nR58M12ABCDE device product:a51xx model:SM_A515F"}

FASTBOOT_DEVICES = "R58M12ABCDE\tfastboot\n"
FASTBOOT_VARS = ("(bootloader) product: a51\n"
                 "(bootloader) serialno: R58M12ABCDE\n"
                 "(bootloader) unlocked: no\n"
                 "(bootloader) version-bootloader: A515FXXU5FXD3\n"
                 "(bootloader) current-slot: a\n")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def _tools(adb=True, fastboot=False):
    return {"adb": {"found": adb, "note": ""}, "fastboot": {"found": fastboot, "note": ""}}


class ParseTests(unittest.TestCase):
    def test_df_values_are_1k_blocks(self):
        # 34100000 كيلوبايت = 32.5 جيجا، مش 34100 جيجا
        self.assertEqual(device_info.human_size("34100000"), "32.5 جيجا")
        self.assertEqual(device_info.human_size("512000"), "500 ميجا")
        self.assertEqual(device_info.human_size("1.2G"), "1.2 جيجا")

    def test_battery_numbers(self):
        self.assertEqual(device_info.battery_temp("312"), "31.2°C")
        self.assertEqual(device_info.battery_status("2"), "بتشحن")
        self.assertEqual(device_info.battery_health("2"), "جيدة")

    def test_parse_info_splits_sections(self):
        info = device_info.parse_info(ADB_INFO)
        self.assertEqual(info["props"]["ro.product.model"], "SM-A515F")
        self.assertEqual(info["battery"]["level"], "78")
        self.assertTrue(info["df"]["free"])
        self.assertEqual(info["android_id"], "a1b2c3d4e5f60718")


class ReadDeviceTests(unittest.TestCase):
    def test_adb_path_gives_six_cards(self):
        with mock.patch.object(app.adb_tools, "status",
                               return_value=ADB_STATUS), \
             mock.patch.object(app, "run_read",
                               side_effect=lambda name, timeout=15: {"ok": True,
                                                                     "stdout": ADB_INFO}):
            r = app.read_device()
        self.assertTrue(r["ok"])
        self.assertEqual(r["mode"], "adb")
        self.assertEqual(r["brand"], "samsung")
        self.assertEqual(r["section"], "sec-samsung")
        titles = [c["title"] for c in r["cards"]]
        self.assertEqual(len(titles), 6)
        self.assertIn("الحماية", titles)

    def test_serial_is_masked_and_imei_is_never_read(self):
        with mock.patch.object(app.adb_tools, "status", return_value=ADB_STATUS), \
             mock.patch.object(app, "run_read",
                               side_effect=lambda name, timeout=15: {"ok": True,
                                                                     "stdout": ADB_INFO}):
            r = app.read_device()
        flat = " ".join(f"{x['k']}={x['v']}" for c in r["cards"] for x in c["rows"])
        self.assertNotIn("R58M12ABCDE", flat)
        self.assertIn("R5…DE", flat)
        self.assertNotIn("a1b2c3d4e5f60718", flat)  # ANDROID_ID مش بيتعرض

    def test_unauthorized_device_explains_what_to_do(self):
        denied = dict(ADB_STATUS, connected=False, state="unauthorized",
                      raw="R58M12ABCDE\tunauthorized")
        with mock.patch.object(app.adb_tools, "status", return_value=denied), \
             mock.patch.object(app, "run_read",
                               side_effect=lambda name, timeout=15: {"ok": True, "stdout": ""}):
            r = app.read_device()
        self.assertFalse(r["ok"])
        self.assertTrue(any("Allow USB debugging" in w for w in r["warnings"]))
        self.assertIn("unauthorized", r["error_text"])

    def test_fastboot_path(self):
        def fake(name, timeout=15):
            return {"ok": True, "stdout": {"fastboot_devices": FASTBOOT_DEVICES,
                                           "fastboot_getvar_all": FASTBOOT_VARS}.get(name, "")}
        with mock.patch.object(app, "tool_status", return_value=_tools(adb=False, fastboot=True)), \
             mock.patch.object(app, "run_read", side_effect=fake):
            r = app.read_device()
        self.assertEqual(r["mode"], "fastboot")
        self.assertTrue(r["ok"])
        flat = " ".join(f"{x['k']}={x['v']}" for c in r["cards"] for x in c["rows"])
        self.assertIn("الكودنيم=a51", flat)
        self.assertNotIn("R58M12ABCDE", flat)

    def test_usb_fallback_when_no_tools(self):
        usb = {"platform": "posix", "ran": False, "error": "القراءة دي من ويندوز بس.",
               "devices": [], "note": "", "raw": ""}
        with mock.patch.object(app, "tool_status", return_value=_tools(adb=False, fastboot=False)), \
             mock.patch.object(app, "usb_scan") as fake_usb:
            fake_usb.read_windows_usb.return_value = usb
            r = app.read_device()
        self.assertFalse(r["ok"])
        self.assertEqual(r["mode"], "usb")
        self.assertEqual(r["cards"][0]["title"], "بيانات من غير ADB (ويندوز)")
        self.assertTrue(r["warnings"])


class UiTests(unittest.TestCase):
    SECTIONS = ["sec-home", "sec-samsung", "sec-xiaomi", "sec-qualcomm", "sec-mediatek",
                "sec-iphone", "sec-diagnose", "sec-drivers", "sec-devices", "sec-log", "sec-advanced"]

    def test_every_section_and_sidebar_link_exists(self):
        for sec in self.SECTIONS:
            self.assertIn('id="%s"' % sec, INDEX, sec)
            self.assertIn('data-sec="%s"' % sec, INDEX, sec)

    def test_one_big_read_button(self):
        self.assertEqual(INDEX.count('onclick="readDevice()"'), 1)
        self.assertIn("اقرأ الجهاز", INDEX)
        self.assertNotIn("showTab", INDEX)

    def test_read_asks_for_no_confirmation(self):
        # مفيش خانة «اكتب أؤكد» ولا قرّ على أوامر القراءة
        self.assertNotIn("اكتب أؤكد للتشغيل", INDEX)
        self.assertNotIn("run-ok-", INDEX)
        self.assertNotIn("run-ack-", INDEX)

    def test_auto_jump_to_brand_section(self):
        self.assertIn("gotoSection(r.section)", INDEX)
        self.assertIn("انتقلت هنا تلقائيًا", INDEX)
        self.assertIn('onclick="gotoSection(\'sec-home\')"', INDEX)

    def test_confirmation_still_gates_destructive_preview(self):
        self.assertIn('id="typed"', INDEX)
        self.assertIn("preview()", INDEX)

    def test_client_facing_cards_have_no_cost_or_profit(self):
        for word in ("سعر الشراء", "تكلفة القطعة", "الربح", "المكسب"):
            self.assertNotIn(word, INDEX, word)


if __name__ == "__main__":
    unittest.main()
