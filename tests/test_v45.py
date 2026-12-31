"""اختبارات v0.38: مسار MTP + صحة البطارية والنوكس والبوت لودر.

اللي بيتحرس:
1. قسم SYS في سكريبت القراءة بيتفك صح (cycle_count والسعات)، والملف المش موجود = None مش صفر.
2. صحة البطارية: السعة الحقيقية مقابل المصممة والنسبة، وبديل سامسونج لما sysfs مش موجود.
3. نوكس: Warranty Void 0x0/0x1، والحالة لما تكون مش معلنة.
4. البوت لودر: مقفول/مفتوح من flash.locked، وبديل verified boot.
5. MTP: تفكيك المخرجات، كروت الوضع السطحي فيها اللي مش متاح بالاسم، والمسار التلقائي
   لما ADB يكون مقفول/مش مسموح — مع الرسالة الصريحة.
6. الواجهة: خلايا البطاقة الجديدة + شريحة MTP + السطر التحذيري.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v45-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import app  # noqa: E402
import device_info  # noqa: E402
import mtp_read  # noqa: E402
import reader_core  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

FULL = """###PROPS
[ro.product.model]: [SM-A155F]
[ro.product.manufacturer]: [samsung]
[ro.boot.warranty_bit]: [0]
[ro.boot.flash.locked]: [1]
[ro.build.version.release]: [14]
###BATTERY
  level: 78
  health: 2
###DF
Filesystem 1K-blocks Used Available Use% Mounted on
/dev/block/dm-50 116331520 44605440 71726080 39% /data
###MEM
MemTotal:        3821148 kB
###AID
abc123
###SYS
cycle_count=302
charge_full_design=5000000
charge_full=4400000
charge_counter=
"""


class SysSectionTests(unittest.TestCase):
    def test_marker_added(self):
        self.assertIn("'###SYS'", reader_core.INFO_SCRIPT)
        self.assertIn("cycle_count", reader_core.INFO_SCRIPT)

    def test_parse_values(self):
        info = device_info.parse_info(FULL)
        self.assertEqual(info["sysbatt"]["cycle_count"], "302")
        self.assertEqual(info["sysbatt"]["charge_full_design"], "5000000")
        self.assertEqual(info["sysbatt"]["charge_counter"], "")

    def test_missing_file_is_empty_not_zero(self):
        info = device_info.parse_info("###SYS\ncycle_count=\ncharge_full_design=\n")
        health = device_info.battery_health_detail(info)
        self.assertIsNone(health["cycles"])
        self.assertIsNone(health["design_mah"])


class BatteryHealthTests(unittest.TestCase):
    def test_real_vs_design(self):
        health = device_info.battery_health_detail(device_info.parse_info(FULL))
        self.assertEqual(health["cycles"], 302)
        self.assertEqual(health["design_mah"], 5000)
        self.assertEqual(health["full_mah"], 4400)
        self.assertEqual(health["health_pct"], 88)
        self.assertEqual(health["missing"], [])

    def test_samsung_fallback(self):
        info = {"battery": {"mSavedBatteryUsage": "30200", "mSavedBatteryAsoc": "91"},
                "sysbatt": {}}
        health = device_info.battery_health_detail(info)
        self.assertEqual(health["cycles"], 302)
        self.assertEqual(health["health_pct"], 91)
        self.assertEqual(health["source"], "samsung")
        self.assertIn("تقريبي", health["note"])

    def test_card_says_not_available(self):
        info = device_info.parse_info("###PROPS\n[ro.product.model]: [X]\n###BATTERY\n  level: 50\n")
        rows = {}
        for card in device_info.cards_from_info(info):
            for r in card["rows"]:
                rows[r["k"]] = r["v"]
        self.assertIn("مش متاح", rows.get("عدد الدورات", ""))


class KnoxAndBootTests(unittest.TestCase):
    def test_knox_clean(self):
        state = device_info.knox_state({"ro.boot.warranty_bit": "0"})
        self.assertTrue(state["known"])
        self.assertEqual(state["void"], "0x0")
        self.assertFalse(state["tripped"])
        self.assertEqual(state["text"], "سليم · 0x0")

    def test_knox_tripped(self):
        state = device_info.knox_state({"ro.boot.warranty_bit": "1"})
        self.assertEqual(state["void"], "0x1")
        self.assertTrue(state["tripped"])
        self.assertEqual(state["text"], "متفكّ · 0x1")

    def test_knox_unknown(self):
        state = device_info.knox_state({})
        self.assertFalse(state["known"])
        self.assertEqual(state["text"], "مش معلن على الجهاز")

    def test_bootloader_locked(self):
        self.assertEqual(device_info.bootloader_state({"ro.boot.flash.locked": "1"})["text"], "مقفول")
        self.assertEqual(device_info.bootloader_state({"ro.boot.flash.locked": "0"})["text"], "مفتوح")

    def test_bootloader_from_verified_state(self):
        state = device_info.bootloader_state({"ro.boot.verifiedbootstate": "orange"})
        self.assertFalse(state["locked"])
        self.assertIn("orange", state["text"])

    def test_card_has_all_three(self):
        rows = {}
        for card in device_info.cards_from_info(device_info.parse_info(FULL)):
            for r in card["rows"]:
                rows[r["k"]] = r["v"]
        self.assertEqual(rows["Warranty Void (Knox)"], "سليم · 0x0")
        self.assertEqual(rows["البوت لودر"], "مقفول")
        self.assertEqual(rows["عدد الدورات"], "302 دورة")
        self.assertEqual(rows["صحة البطارية"], "88%")


class MtpParseTests(unittest.TestCase):
    def test_parse_devices(self):
        devices = mtp_read.parse_ps("DEV|Galaxy A15|SM-A155F|Samsung|128849018880|64424509440\n")
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["model"], "SM-A155F")
        self.assertEqual(devices[0]["vendor"], "Samsung")

    def test_ignore_noise(self):
        self.assertEqual(mtp_read.parse_ps("warning: something\n\n"), [])

    def test_human_size(self):
        self.assertIn("جيجا", mtp_read.human_size("128849018880"))

    def test_notice_text(self):
        self.assertIn("MTP", mtp_read.NOTICE)
        self.assertIn("FRP", mtp_read.NOTICE)

    def test_cards_show_limits(self):
        cards = device_info.mtp_cards({"devices": mtp_read.parse_ps(
            "DEV|A15|SM-A155F|Samsung|128849018880|64424509440")})
        titles = [c["title"] for c in cards]
        self.assertIn("حدود القراءة السطحية", titles)
        blob = str(cards)
        for word in ("FRP", "البطارية", "نوكس"):
            self.assertIn(word, blob, word)


class MtpFallbackTests(unittest.TestCase):
    """لما ADB مش متاح/مش مسموح: لازم ينزل على MTP لوحده ويقول الرسالة."""

    def _read(self, adb_state):
        adb_info = {"found": True, "state": adb_state, "connected": adb_state == "device",
                    "serial": "", "path": "adb", "error": "", "raw": "", "version": "1.0.41"}
        mtp = {"ok": True, "ran": True, "devices": [{"name": "A15", "model": "SM-A155F",
                                                    "vendor": "Samsung", "capacity": "128849018880",
                                                    "free": "64424509440"}],
               "raw": "", "error": "", "note": ""}
        with mock.patch.object(app.adb_tools, "status", return_value=adb_info), \
             mock.patch.object(app, "tool_status",
                               return_value={"fastboot": {"found": False},
                                             "idevice_id": {"found": False}}), \
             mock.patch.object(app.mtp_read, "read", return_value=mtp):
            return app.read_device()

    def test_unauthorized_falls_back_to_mtp(self):
        result = self._read("unauthorized")
        self.assertEqual(result["mode"], "mtp")
        self.assertTrue(result["ok"])
        self.assertTrue(any("MTP" in w for w in result["warnings"]))
        self.assertTrue(any("FRP" in w for w in result["warnings"]))

    def test_no_device_falls_back_to_mtp(self):
        result = self._read("")
        self.assertEqual(result["mode"], "mtp")
        self.assertTrue(result["cards"])

    def test_mtp_cards_have_model_and_storage(self):
        result = self._read("")
        blob = str(result["cards"])
        self.assertIn("SM-A155F", blob)
        self.assertIn("جيجا", blob)


class UiTests(unittest.TestCase):
    def test_card_cells(self):
        for el in ("dev-batt-health", "dev-knox", "dev-boot"):
            self.assertIn('id="%s"' % el, INDEX, el)

    def test_mtp_chip_and_line(self):
        self.assertIn("MTP — قراءة سطحية", INDEX)
        self.assertIn("r.mode === 'mtp'", INDEX)

    def test_labels_in_card(self):
        for label in ("صحة البطارية", "نوكس", "البوت لودر"):
            self.assertIn(label, INDEX, label)

    def test_card_refreshes_right_after_read(self):
        """بعد القراءة الكارت لازم يتحدّث فورًا، مش يستنى مؤقت الـ8 ثواني."""
        body = INDEX[INDEX.index("function renderRead(r){"):]
        head = body[:body.index("async function copySerial")]
        self.assertIn("LAST_READ_AT = Date.now();", head)
        self.assertIn("paintDevCard();", head)
        self.assertLess(head.index("LAST_READ_AT = Date.now();"), head.index("paintDevCard();"))

    def test_mtp_empty_cells_are_explained(self):
        """في وضع MTP ممنوع خلية فاضية من غير تفسير."""
        self.assertIn("'مش متاح'", INDEX)
        self.assertIn("الحالة: MTP (مش ADB)", INDEX)
        self.assertIn("قراءة سطحية عبر MTP — الحسابات وحالة FRP مش متاحة في الوضع ده.", INDEX)
        self.assertIn("mtp_read.NOTICE", open("app.py", encoding="utf-8").read())


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(app.VERSION, "0.38.0")


if __name__ == "__main__":
    unittest.main()
