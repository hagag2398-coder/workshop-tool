"""اختبارات v0.21: دمج الإصلاحين اللي الفني عملهم بنفسه مع Claude.

1. fastboot بيتلاقى في فولدر platform-tools (زي adb)، مش PATH بس.
2. بعد «أصلح اتصال ADB» لو اتنقل لبورت بديل، البورت بيتحفظ في ANDROID_ADB_SERVER_PORT
   وكل أوامر adb بعد كده تروح عليه.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v21b-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import adb_tools  # noqa: E402
import app  # noqa: E402
import port_tools  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def tearDownModule():
    os.environ.pop("ANDROID_ADB_SERVER_PORT", None)


class EnvPortTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def tearDown(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def test_set_and_read(self):
        adb_tools.set_port(5038)
        self.assertEqual(os.environ["ANDROID_ADB_SERVER_PORT"], "5038")
        self.assertEqual(adb_tools.env_port(), 5038)

    def test_default_port_clears_the_variable(self):
        adb_tools.set_port(5039)
        adb_tools.set_port(port_tools.ADB_PORT)
        self.assertNotIn("ANDROID_ADB_SERVER_PORT", os.environ)
        self.assertIsNone(adb_tools.env_port())

    def test_garbage_env_is_ignored(self):
        for bad in ("", "abc", "0", "70000"):
            os.environ["ANDROID_ADB_SERVER_PORT"] = bad
            self.assertIsNone(adb_tools.env_port(), bad)

    def test_status_picks_up_the_saved_port(self):
        adb_tools.set_port(5040)
        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": False, "path": "", "source": "",
                                             "error": "adb مش موجود"}):
            info = adb_tools.status()
        self.assertEqual(info["port"], 5040)


class RepairPortPersistenceTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def tearDown(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def test_fallback_port_is_saved_for_later_calls(self):
        holder = {"found": True, "pid": 777, "name": "someapp.exe", "is_adb": False, "raw": ""}
        status = {"found": True, "path": "/abs/adb", "source": "x", "error": "", "server_ok": True,
                  "serial": "R58", "state": "device", "connected": True, "raw": "",
                  "steps": [], "timed_out": False, "port": 5038}
        timed_out = {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": "مردّش"}
        with mock.patch.object(port_tools, "port_holder", return_value=holder), \
             mock.patch.object(port_tools, "port_is_free", return_value=False), \
             mock.patch.object(port_tools, "pick_port", return_value=5038), \
             mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "x", "error": ""}), \
             mock.patch.object(adb_tools, "run", return_value=timed_out), \
             mock.patch.object(adb_tools, "status", return_value=status):
            result = adb_tools.repair()
        self.assertEqual(result["port"], 5038)
        self.assertEqual(os.environ.get("ANDROID_ADB_SERVER_PORT"), "5038")

    def test_staying_on_5037_clears_old_port(self):
        os.environ["ANDROID_ADB_SERVER_PORT"] = "5039"
        holder = {"found": False, "pid": 0, "name": "", "is_adb": False, "raw": ""}
        status = {"found": True, "path": "/abs/adb", "source": "x", "error": "", "server_ok": True,
                  "serial": "R58", "state": "device", "connected": True, "raw": "",
                  "steps": [], "timed_out": False, "port": 5037}
        timed_out = {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": "مردّش"}
        with mock.patch.object(port_tools, "port_holder", return_value=holder), \
             mock.patch.object(port_tools, "port_is_free", return_value=True), \
             mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "x", "error": ""}), \
             mock.patch.object(adb_tools, "run", return_value=timed_out), \
             mock.patch.object(adb_tools, "status", return_value=status):
            adb_tools.repair()
        self.assertNotIn("ANDROID_ADB_SERVER_PORT", os.environ)


class FastbootLookupTests(unittest.TestCase):
    def test_tool_status_finds_fastboot_next_to_the_app(self):
        def fake_resolve(tool):
            if tool == "fastboot":
                return {"found": True, "path": r"C:\tool\platform-tools\fastboot.exe",
                        "source": "مضمّن مع الأداة", "error": ""}
            return {"found": False, "path": "", "source": "", "error": "مش موجود"}

        with mock.patch.object(app.adb_tools, "resolve", side_effect=fake_resolve):
            status = app.tool_status()
        self.assertTrue(status["fastboot"]["found"])
        self.assertEqual(status["fastboot"]["path"], r"C:\tool\platform-tools\fastboot.exe")
        self.assertFalse(status["adb"]["found"])

    def test_read_device_uses_fastboot_from_platform_tools(self):
        fastboot_status = {"found": False, "path": "", "source": "", "error": "adb مش موجود",
                           "version": "", "server_ok": False, "serial": "", "state": "",
                           "connected": False, "raw": "", "timed_out": False, "port": 5037}
        tools = {"adb": {"found": False}, "fastboot": {"found": True},
                 "idevice_id": {"found": False}, "ideviceinfo": {"found": False}}

        def fake_run_read(name, timeout=15):
            if name == "fastboot_devices":
                return {"ok": True, "stdout": "R58M12ABCDE\tfastboot\n"}
            if name == "fastboot_getvar_all":
                return {"ok": True, "stdout": "(bootloader) product: a51\n(bootloader) serialno: R58M12ABCDE\n"}
            return {"ok": False, "stdout": ""}

        with mock.patch.object(app.adb_tools, "status", return_value=fastboot_status), \
             mock.patch.object(app, "tool_status", return_value=tools), \
             mock.patch.object(app, "run_read", side_effect=fake_run_read):
            result = app.read_device()
        self.assertEqual(result["mode"], "fastboot")
        self.assertTrue(result["ok"])


class UiVersionTests(unittest.TestCase):
    def test_version_and_readme(self):
        self.assertTrue(app.VERSION.startswith("0."))
        self.assertIn("v" + app.VERSION.removesuffix(".0"), INDEX)
        readme = (ROOT / "README-AR.md").read_text(encoding="utf-8")
        self.assertIn("v" + app.VERSION.removesuffix(".0"), readme)
        self.assertIn("ANDROID_ADB_SERVER_PORT", readme)


if __name__ == "__main__":
    unittest.main()
