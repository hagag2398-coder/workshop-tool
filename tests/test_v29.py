"""اختبارات v0.26: ثلاث حاجات مدموجة من نسخة الفني التانية.

1. علامات الأقسام بين تنصيص — بدونها `echo ###PROPS` بيطبع سطر فاضي (الـ# تعليق في sh)
   والأمر المجمّع بيفشل دايمًا.
2. /api/adb من غير أي كتابة في السجل، والواجهة بتسأل كل 8 ثواني.
3. خطوات القراءة + الخطة البديلة (موجودين من v0.24، وبنحرسهم هنا).
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v29-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import device_info  # noqa: E402
import reader_core  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "app.py").read_text(encoding="utf-8")

ADB_CONNECTED = {"found": True, "path": "/abs/adb", "source": "x", "error": "",
                 "version": "1.0.41", "server_ok": True, "serial": "R58M00000AB",
                 "state": "device", "connected": True, "raw": "", "timed_out": False,
                 "port": 5037}


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class MarkerQuotingTests(unittest.TestCase):
    def test_markers_are_quoted(self):
        script = reader_core.INFO_SCRIPT
        for marker in ("PROPS", "BATTERY", "DF", "MEM", "AID"):
            self.assertIn(f"'###{marker}'", script, marker)

    def test_no_bare_hash_marker(self):
        # echo ###X بدون تنصيص = تعليق في sh = سطر فاضي
        self.assertIsNone(re.search(r"echo\s+###", reader_core.INFO_SCRIPT))

    def test_sections_still_parse(self):
        text = ("###PROPS\n[ro.product.model]: [SM-J610F]\n"
                "###BATTERY\n  level: 74\n###DF\n/dev/block 100 50 50 50% /data\n")
        info = device_info.parse_info(text)
        self.assertEqual(info["props"]["ro.product.model"], "SM-J610F")
        self.assertEqual(info["battery"]["level"], "74")

    def test_command_uses_the_script(self):
        argv = reader_core.command("adb_info")
        self.assertEqual(argv[:2], ("adb", "shell"))
        self.assertIn("'###PROPS'", argv[2])


class NoLogOnStatusTests(unittest.TestCase):
    def test_api_adb_does_not_log(self):
        block = APP.split('if path == "/api/adb":')[1].split("if path ==")[0]
        self.assertNotIn("log_event", block)

    def test_repair_still_logs(self):
        block = APP.split('if path in ("/api/adb/repair", "/api/adb/kill"):')[1].split("if path ==")[0]
        self.assertIn("log_event", block)


class LivePillTests(unittest.TestCase):
    def test_polling_every_eight_seconds(self):
        self.assertIn("setInterval(loadAdb, 8000)", INDEX)

    def test_pill_follows_adb_state(self):
        # الشريط العلوي بيتكتب من دالة واحدة (setHomePill) وبتقرا حالة ADB
        load = INDEX.split("async function loadAdb(){")[1].split("\n}")[0]
        self.assertIn("setHomePill(r)", load)
        pill = INDEX.split("function adbPill(info){")[1].split("function setHomePill")[0]
        self.assertIn("ADB متصل", pill)
        setter = INDEX.split("function setHomePill(info){")[1].split("\n}")[0]
        self.assertIn("home-pill", setter)

    def test_read_does_not_hide_a_connected_adb(self):
        # في فرع الفشل الشريط بيقرا حالة ADB مش نتيجة القراءة
        self.assertIn("setHomePill(r.adb || {})", INDEX)


class FallbackAndStepsTests(unittest.TestCase):
    def test_fallback_builds_cards_from_separate_commands(self):
        def fake_read(name, timeout=15):
            if name == "adb_info":
                return {"ok": True, "stdout": "###PROPS\n", "stderr": "", "returncode": 0}
            if name == "adb_getprop":
                return {"ok": True, "stdout": "[ro.product.manufacturer]: [samsung]\n"
                                             "[ro.product.model]: [SM-J610F]\n", "stderr": "",
                        "returncode": 0}
            if name == "adb_battery":
                return {"ok": True, "stdout": "  level: 74\n", "stderr": "", "returncode": 0}
            return {"ok": True, "stdout": "Filesystem 1K-blocks Used Available Use% Mounted on\n"
                                          "/dev/x 1000 500 500 50% /data\n", "stderr": "",
                    "returncode": 0}

        with mock.patch.object(app.adb_tools, "status", return_value=ADB_CONNECTED), \
             mock.patch.object(app, "run_read", side_effect=fake_read), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            result = app.read_device()
        self.assertTrue(result["ok"])
        flat = " ".join(f"{r['k']}={r['v']}" for c in result["cards"] for r in c["rows"])
        self.assertIn("SM-J610F", flat)
        self.assertIn("74%", flat)

    def test_steps_payload_shape(self):
        def fake_read(name, timeout=15):
            return {"ok": False, "stdout": "", "stderr": "error: closed\nerror: x\nerror: y\nerror: z\n",
                    "returncode": 3}

        with mock.patch.object(app.adb_tools, "status", return_value=ADB_CONNECTED), \
             mock.patch.object(app, "run_read", side_effect=fake_read), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            result = app.read_device()
        step = result["steps"][0]
        self.assertEqual(set(step), {"cmd", "ok", "returncode", "stderr", "error"})
        self.assertEqual(step["returncode"], 3)
        self.assertEqual(len(step["stderr"].splitlines()), 3)  # أول ٣ أسطر بس
        self.assertIn("كود الخروج 3", result["error_text"])

    def test_ui_shows_check_and_cross_with_exit_code(self):
        self.assertIn("'✓ '", INDEX)
        self.assertIn("'✗ '", INDEX)
        self.assertIn("كود ", INDEX)


class TheirBuildTests(unittest.TestCase):
    """حاجات من نسختهم مقصود عدم أخذها."""

    def test_no_prebuilt_exe_in_our_tree(self):
        for path in ROOT.rglob("*.exe"):
            if "python" in path.parts:
                continue
            self.fail(f"ملف تنفيذي مش متوقع: {path}")

    def test_no_launcher_binary_shipped(self):
        self.assertFalse((ROOT / "WorkshopTool.exe").exists())

    def test_data_folder_present(self):
        self.assertTrue((ROOT / "data").is_dir())


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertTrue(app.VERSION.startswith("0."))
        self.assertIn("v" + app.VERSION.removesuffix(".0"), INDEX)
        readme = (ROOT / "README-AR.md").read_text(encoding="utf-8")
        self.assertIn("v" + app.VERSION.removesuffix(".0"), readme)


if __name__ == "__main__":
    unittest.main()
