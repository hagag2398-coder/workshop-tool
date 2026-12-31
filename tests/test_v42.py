"""اختبارات v0.35.5: قراءة أسماء الباكدجات على أندرويد ١١+ ورسايل الحالة.

اللي اتغير:
1. `parse_third_party` بقى بيقسّم عند آخر «=» — مسار الـapk على أندرويد ١١+ فيه «=» جواه.
2. الشريط العلوي في الرئيسية بيحكي حالة الاتصال بس (متصل / متصل بس مش مسموح / مفيش اتصال).
3. سطر أوضاع الجهاز بعد تنفيذ ناجح بيقول إن الجهاز بيعيد التشغيل بدل «مفيش جهاز متصل».
4. تنبيه إن عنواني FDL1/FDL2 مش ثابتين لكل معالجات Unisoc.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v42-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import ads_scan  # noqa: E402
import spd_tool  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "app.py").read_text(encoding="utf-8")
README_AR = (ROOT / "README-AR.md").read_text(encoding="utf-8")

# الشكل الحقيقي على أندرويد ١١/١٢/١٣: المسار فيه hash بترميز base64 فيه «==»
ANDROID11 = """package:/data/app/~~Q2x9aBcDeFgHiJkLmN==/com.whatsapp-Xy7ZkLmNoPqRsTuV==/base.apk=com.whatsapp
package:/data/app/~~aB3dE5fG7hI9jK1lM==/com.evilads.flash-Zz9Yy8Xx7Ww6Vv5U==/base.apk=com.evilads.flash
package:/data/app/~~mN4oP6qR8sT0uV2wX==/com.random.game-Y3xX2wW1vV0uU9tT==/base.apk=com.random.game
"""
ANDROID10 = """package:/data/app/com.whatsapp-1/base.apk=com.whatsapp
package:/data/app/com.evilads.flash-2/base.apk=com.evilads.flash
"""
LAUNCHER = """com.whatsapp/.Main
com.random.game/.Splash
"""

INSTALLERS = """package:com.whatsapp installer=com.android.vending
package:com.evilads.flash installer=null
"""

OVERLAYS = """###OP com.whatsapp
        SYSTEM_ALERT_WINDOW: deny
###OP com.evilads.flash
        SYSTEM_ALERT_WINDOW: allow; time=+1d0h0m0s123ms
"""


class Android11ParseTests(unittest.TestCase):
    def test_path_with_equals_inside(self):
        third = ads_scan.parse_third_party(ANDROID11)
        self.assertEqual(sorted(third), ["com.evilads.flash", "com.random.game", "com.whatsapp"])

    def test_path_kept_whole(self):
        third = ads_scan.parse_third_party(ANDROID11)
        self.assertEqual(
            third["com.whatsapp"],
            "/data/app/~~Q2x9aBcDeFgHiJkLmN==/com.whatsapp-Xy7ZkLmNoPqRsTuV==/base.apk")

    def test_no_path_junk_in_package_names(self):
        third = ads_scan.parse_third_party(ANDROID11)
        for name in third:
            self.assertNotIn("/", name)
            self.assertTrue(ads_scan.valid_package(name), name)

    def test_android10_paths_still_work(self):
        third = ads_scan.parse_third_party(ANDROID10)
        self.assertEqual(third["com.whatsapp"], "/data/app/com.whatsapp-1/base.apk")

    def test_line_without_equals(self):
        # سطر مش متوقع من -f، بس لو جه من غير مسار ناخد الاسم لو صالح
        third = ads_scan.parse_third_party("package:com.whatsapp\n")
        self.assertEqual(third, {"com.whatsapp": ""})

    def test_garbage_tail_is_dropped(self):
        third = ads_scan.parse_third_party("package:/data/app/a/base.apk=not a package!!\n")
        self.assertEqual(third, {})


class ScanWithAndroid11Tests(unittest.TestCase):
    def _apps(self):
        third = ads_scan.parse_third_party(ANDROID11)
        launcher = ads_scan.parse_launcher(LAUNCHER)
        icons = ads_scan.launcher_map(third.keys(), launcher, True)
        return {a["package"]: a for a in ads_scan.scan_payload(
            third, ads_scan.parse_installers(INSTALLERS),
            ads_scan.parse_overlays(OVERLAYS), icons, None, None, set())}

    def test_icons_are_read_not_all_missing(self):
        apps = self._apps()
        self.assertTrue(apps["com.whatsapp"]["has_icon"])
        self.assertTrue(apps["com.random.game"]["has_icon"])
        # اللعبة مالهاش أيقونة فعلًا (مش في قايمة اللانشر) — ودي حقيقية مش نتيجة بَج
        self.assertFalse(apps["com.evilads.flash"]["has_icon"])

    def test_summary_counts_no_icon_correctly(self):
        apps = self._apps()
        s = ads_scan.summary(list(apps.values()))
        self.assertEqual(s["no_icon"], 1)
        self.assertEqual(s["icon_unknown"], 0)

    def test_installer_and_overlay_match(self):
        apps = self._apps()
        self.assertEqual(apps["com.whatsapp"]["installer_state"], "store")
        # installer=null معناه «مش معروف» مش «من بره المتجر»
        self.assertEqual(apps["com.evilads.flash"]["installer_state"], "unknown")
        self.assertTrue(apps["com.evilads.flash"]["overlay"])
        self.assertFalse(apps["com.whatsapp"]["overlay"])


class StatusMessageTests(unittest.TestCase):
    def test_pill_has_three_states(self):
        block = INDEX.split("function adbPill(info){")[1].split("function setHomePill")[0]
        self.assertIn("ADB متصل", block)
        self.assertIn("unauthorized", block)
        self.assertIn("مفيش اتصال", block)

    def test_pill_label_is_connection_not_mode(self):
        self.assertIn('الاتصال: <b>', INDEX)
        self.assertNotIn("'الوضع: <b>'", INDEX)

    def test_read_result_does_not_rewrite_pill(self):
        # وضع القراءة مكانه شريط القراءة، والشريط العلوي بيفضل حالة الاتصال
        self.assertNotIn("'الوضع: <b>' + modeText", INDEX)
        self.assertIn("setHomePill(r.adb || {})", INDEX)

    def test_modes_line_explains_reboot(self):
        block = INDEX.split("async function modesStatus(){")[1].split("\n}")[0]
        self.assertIn("MODE_RAN", block)
        self.assertIn("بيعيد التشغيل", block)

    def test_mode_success_sets_flag(self):
        block = INDEX.split("async function modeDo(){")[1].split("async function")[0]
        self.assertIn("MODE_RAN = {", block)

    def test_no_mode_sends_reboot_edl_for_mtk(self):
        import device_modes
        self.assertNotIn("mtk", device_modes.MODES)


class SpreadtrumNoteTests(unittest.TestCase):
    def test_addr_note_exists(self):
        self.assertTrue(spd_tool.ADDR_NOTE)
        self.assertIn("FDL1", spd_tool.ADDR_NOTE)

    def test_status_carries_note(self):
        st = spd_tool.status()
        self.assertIn("addr_note", st)
        self.assertEqual(st["addr_note"], spd_tool.ADDR_NOTE)

    def test_ui_shows_note(self):
        self.assertIn("spd-addr-note", INDEX)


class VersionTests(unittest.TestCase):
    def test_app_version(self):
        self.assertIn('VERSION = "0.39.0"', APP)

    def test_readme_version(self):
        self.assertIn("v0.39.0", README_AR.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
