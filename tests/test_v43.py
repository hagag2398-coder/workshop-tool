"""اختبارات v0.36: الواجهة الجديدة (تصميم الفني).

اللي بيتحرس هنا:
1. عمود تنقّل واحد على اليمين، والأقسام الخمسة مفتوحة تحته، والأدوات عناصر جواه.
2. بطاقة جهاز ثابتة فوق كل الشاشات فيها الموديل/السيريال/البورت/الحالة + زر اتصال واحد.
3. لوحة سجل حيّة على الشمال، والسجل الكامل ليه صفحته.
4. جدول عمليات واحد (اسم، أداة، نوع، حالة، آخر نتيجة، آخر تشغيل) ببحث وفلتر.
5. الحالة بلون + كلمة عربي.
6. كل عملية قراءة معلامة «قراءة فقط»، والخطير شكل مختلف وبيحتاج تأكيد.
7. شريط علوي بعدّادات القدرات.
8. كل الأقسام والأزرار القديمة لسه موجودة.
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v43-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")
SCRIPT = re.findall(r"<script>(.*?)</script>", INDEX, re.S)[0]


class NavTests(unittest.TestCase):
    def test_single_nav_column(self):
        self.assertEqual(INDEX.count('class="nav"'), 1)
        self.assertEqual(INDEX.count('class="side"'), 1)

    def test_five_main_groups(self):
        for sec in ("sec-home", "sec-diagnose", "sec-parts", "sec-ops", "sec-log"):
            self.assertIn('data-sec="%s"' % sec, INDEX, sec)

    def test_tools_are_children_not_second_list(self):
        block = INDEX.split('<div class="sub">')[1].split("</div>")[0]
        for sec in ("sec-mtk", "sec-edl", "sec-spd", "sec-samsung", "sec-iphone"):
            self.assertIn('data-sec="%s"' % sec, block, sec)

    def test_every_old_section_still_exists(self):
        for sec in ("sec-home", "sec-samsung", "sec-xiaomi", "sec-qualcomm", "sec-mediatek",
                    "sec-iphone", "sec-modes", "sec-ads", "sec-diagnose", "sec-drivers",
                    "sec-devices", "sec-log", "sec-advanced"):
            self.assertIn('id="%s"' % sec, INDEX, sec)


class DeviceCardTests(unittest.TestCase):
    def test_card_fields(self):
        for el in ("dev-card", "dev-model", "dev-serial", "dev-port", "dev-state",
                   "dev-mode", "dev-batt", "dev-storage"):
            self.assertIn('id="%s"' % el, INDEX, el)

    def test_one_connect_button(self):
        self.assertEqual(INDEX.count('onclick="connectDevice()"'), 1)
        self.assertEqual(INDEX.count('onclick="readDevice()"'), 1)

    def test_card_is_sticky_above_screens(self):
        block = INDEX.split(".devcard{")[1].split("}")[0]
        self.assertIn("position:sticky", block)
        self.assertLess(INDEX.index('id="dev-card"'), INDEX.index('id="screens"'))


class LogPanelTests(unittest.TestCase):
    def test_live_log_panel(self):
        for el in ("log-col", "live-log", "log-state", "live-log-count"):
            self.assertIn('id="%s"' % el, INDEX, el)

    def test_log_panel_links_to_full_page(self):
        block = INDEX.split('<aside class="logcol"')[1].split("</aside>")[0]
        self.assertIn("gotoSection('sec-log')", block)

    def test_full_log_page_is_a_table_with_filter(self):
        self.assertIn('id="log-table"', INDEX)
        self.assertIn('id="log-filter"', INDEX)
        self.assertIn('id="log-search"', INDEX)
        self.assertIn("function renderLogPage()", SCRIPT)


class OpsTableTests(unittest.TestCase):
    def test_columns(self):
        for head in ("الاسم", "الأداة", "النوع", "الحالة", "آخر نتيجة", "آخر تشغيل"):
            self.assertIn(head, SCRIPT, head)

    def test_search_and_filters(self):
        for el in ("ops-search", "ops-filter", "ops-tool", "ops-table"):
            self.assertIn('id="%s"' % el, INDEX, el)

    def test_read_only_and_danger_are_marked(self):
        self.assertIn("قراءة فقط", SCRIPT)
        self.assertIn("خطير — بتأكيد", SCRIPT)
        self.assertIn("st-danger", INDEX)

    def test_danger_ops_point_to_their_screen(self):
        self.assertIn("go:'sec-modes'", SCRIPT)
        self.assertIn("go:'sec-ads'", SCRIPT)
        self.assertIn("go:'sec-drivers'", SCRIPT)

    def test_registry_has_every_tool(self):
        for tool in ("adb", "MTKClient", "edl", "spd_dump", "samloader", "pymobiledevice3"):
            self.assertIn("tool:'%s'" % tool, SCRIPT, tool)


class StatusAndCapsTests(unittest.TestCase):
    def test_status_is_word_plus_colour(self):
        for cls in ("st-ok", "st-bad", "st-warn", "st-read", "st-danger"):
            self.assertIn(cls, INDEX, cls)
        self.assertIn("'تم'", SCRIPT)
        self.assertIn("'فشل'", SCRIPT)

    def test_capability_counters(self):
        for el in ("cap-tools", "cap-drivers", "cap-modes", "cap-ads"):
            self.assertIn('id="%s"' % el, INDEX, el)

    def test_each_counter_opens_its_screen(self):
        block = INDEX.split('<div class="caps"')[1].split("</header>")[0]
        for sec in ("sec-ops", "sec-drivers", "sec-modes", "sec-ads"):
            self.assertIn("gotoSection('%s')" % sec, block, sec)


class OldButtonsStillWiredTests(unittest.TestCase):
    FUNCS = ("readDevice", "readUsbOnly", "repairAdb", "scan", "scanAds", "adsIconDebug",
             "mtkRun", "edlRun", "spdRun", "slRun", "p3Run", "iosState", "mtkStatus",
             "edlStatus", "spdStatus", "slStatus", "p3Status", "modeAsk", "loadDevices",
             "addDevice", "loadDrivers", "installDriver", "loadTemplates", "preview",
             "loadLog", "runModule", "saveShop", "restoreBackup", "gotoSection")

    def test_every_function_defined(self):
        for name in self.FUNCS:
            self.assertTrue(("function %s(" % name) in SCRIPT or ("window.%s" % name) in SCRIPT,
                            "الدالة مش موجودة: " + name)

    def test_confirmations_untouched(self):
        for el in ("mode-confirm", "typed", "ads-icon-card"):
            self.assertIn('id="%s"' % el, INDEX, el)

    def test_no_new_endpoints(self):
        # الواجهة بتكلّم نفس الـAPI القديم بس
        urls = set(re.findall(r"j\('(/api/[a-z0-9/\-]+)", SCRIPT))
        known = {"/api/adb", "/api/modules", "/api/drivers", "/api/devices", "/api/log",
                 "/api/apps", "/api/shop", "/api/templates", "/api/usb", "/api/status",
                 "/api/ios/state", "/api/device/",
                 "/api/pymd3/status", "/api/samloader/status", "/api/spd/status",
                 "/api/edl/status", "/api/mtk/status", "/api/mtk/progress",
                 "/api/mtk/partitions", "/api/mtk/partition", "/api/mtk/read-partition",
                 "/api/intake", "/api/devicesdb"}
        extra = {u for u in urls if u not in known}
        self.assertEqual(extra, set(), extra)


class PartsScreenTests(unittest.TestCase):
    def test_screen_and_parser(self):
        self.assertIn('id="sec-parts"', INDEX)
        self.assertIn("function parseParts(", SCRIPT)
        self.assertIn('id="parts-table"', INDEX)
        self.assertIn('id="parts-search"', INDEX)

    def test_read_only_buttons_only(self):
        block = INDEX.split('<section id="sec-parts"')[1].split("</section>")[0]
        self.assertIn("mtkRun('printgpt')", block)
        self.assertIn("edlRun('gpt')", block)
        self.assertIn("spdRun('read_parts')", block)
        for forbidden in ("write", "erase", "flash", "wipe"):
            self.assertNotIn(forbidden + "(", block, forbidden)


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(app.VERSION, "0.39.0")


if __name__ == "__main__":
    unittest.main()
