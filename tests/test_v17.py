"""اختبارات v0.17: أول تجربة من غير أدوات اتصال (adb/fastboot).

الفني فتح البرنامج على ويندوز من غير platform-tools، فشاشة الفحص طلعت «الحالة: tools-missing»
وطلبت منه يثبّت أدوات كأن البرنامج ناقص. الصح: الحالة بالعربي، ورسالة تقول إن الأدوات
اختيارية وإن سجل الأجهزة والإيصال شغالين، وزرار ينقله على سجل الأجهزة.
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v17-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import store  # noqa: E402

INDEX = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class StateLabelTests(unittest.TestCase):
    def test_known_states_are_arabic(self):
        for state in ("no-device", "tools-missing", "adb", "fastboot",
                      "adb-unauthorized", "adb-offline"):
            label = app.state_label(state)
            self.assertNotEqual(label, state, state)
            self.assertTrue(re.search(r"[\u0600-\u06FF]", label), state)

    def test_unknown_state_falls_back_to_code(self):
        self.assertEqual(app.state_label("something-new"), "something-new")

    def test_scan_returns_a_label(self):
        result = app.scan()
        self.assertIn("state_label", result)
        self.assertTrue(result["state_label"])
        self.assertNotIn("_", result["state_label"])


class ToolsMissingMessageTests(unittest.TestCase):
    def setUp(self):
        # على الأجهزة اللي مفيهاش adb: الحالة tools-missing. لو adb متسطب، الاختبار ما يخصّناش.
        self.result = app.scan()
        if self.result["state"] != "tools-missing":
            self.skipTest("الجهاز ده فيه أدوات اتصال، فالحالة مش tools-missing")

    def test_message_says_tools_are_optional(self):
        step = self.result["safe_next_step"]
        self.assertIn("عادي", step)
        self.assertIn("سجل الأجهزة", step)

    def test_message_still_explains_how_to_install(self):
        self.assertIn("platform-tools", self.result["safe_next_step"])


class CodenameTests(unittest.TestCase):
    """الكودنيم في تبويب المعاينة: لازم يبان إنه مثال، ولازم يتقري من الجهاز لما يكون فيه جهاز."""

    def test_codename_from_adb_props(self):
        text = "[ro.product.model]: [Redmi Note 9]\n[ro.product.device]: [merlin]\n"
        self.assertEqual(app.codename_from_adb(text), "merlin")

    def test_codename_from_fastboot_vars(self):
        text = "(bootloader) product: merlin\n(bootloader) secure: yes\n"
        self.assertEqual(app.codename_from_fastboot(text), "merlin")

    def test_codename_empty_when_missing(self):
        self.assertEqual(app.codename_from_adb(""), "")
        self.assertEqual(app.codename_from_fastboot(""), "")

    def test_scan_exposes_codename(self):
        result = app.scan()
        self.assertIn("codename", result)
        self.assertIsInstance(result["codename"], str)


class ScanUiTests(unittest.TestCase):
    def test_ui_uses_arabic_label(self):
        self.assertIn("r.state_label", INDEX)

    def test_ui_says_tools_are_optional(self):
        self.assertIn("اختيارية", INDEX)

    def test_ui_has_shortcut_to_devices_section(self):
        self.assertIn("goto-devices", INDEX)
        self.assertIn("gotoSection('sec-devices')", INDEX)

    def test_codename_placeholders_look_like_examples(self):
        # المشكلة اللي الفني شافها: التلميح «merlin» بان كأنه قراءة
        self.assertEqual(INDEX.count('placeholder="merlin"'), 0)
        self.assertEqual(INDEX.count('placeholder="مثال: merlin"'), 2)

    def test_ui_explains_the_codename_field(self):
        self.assertIn("الكودنيم مش بيتقري لوحده", INDEX)

    def test_ui_fills_codename_from_a_real_scan(self):
        self.assertIn("r.codename", INDEX)


if __name__ == "__main__":
    unittest.main()
