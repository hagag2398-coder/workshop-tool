"""اختبارات v0.24: القراءة من ADB مباشرة + سبب حقيقي لما ترجع فاضية.

الحالة على جهاز الفني: ADB متصل (السيريال ظاهر)، ودوس «اقرأ الجهاز» بيرجع مفيش كروت
والشريط العلوي بيقول «مفيش اتصال». المطلوب: القراءة تبدأ من ADB، والشريط يعكس ADB،
ولو فشلت القراءة يظهر كود الخروج وأول ٣ أسطر stderr.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v28-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

ADB_CONNECTED = {"found": True, "path": r"C:\tool\adb.exe", "source": "جنب البرنامج",
                 "error": "", "version": "1.0.41", "server_ok": True,
                 "serial": "R58M00000AB", "state": "device", "connected": True,
                 "raw": "$ adb devices -l\nR58M00000AB device", "timed_out": False,
                 "port": 5037}

PROPS = ("[ro.product.manufacturer]: [samsung]\n"
         "[ro.product.model]: [SM-J610F]\n"
         "[ro.product.device]: [j6primelte]\n"
         "[ro.build.version.release]: [10]\n"
         "[ro.serialno]: [R58M00000AB]\n")
BATTERY = "  level: 64\n  status: 3\n  health: 2\n  voltage: 4011\n  temperature: 300\n"
STORAGE = ("Filesystem      1K-blocks      Used Available Use% Mounted on\n"
           "/dev/block/dm-2 23855104  13456789   9000000  60% /data\n")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def _no_usb():
    return {"devices": [], "error": "مفيش أجهزة", "note": "", "raw": ""}


class ReadFromAdbTests(unittest.TestCase):
    def test_single_shell_command_is_used_first(self):
        text = f"###PROPS\n{PROPS}###BATTERY\n{BATTERY}###DF\n{STORAGE}"
        calls = []

        def fake_read(name, timeout=15):
            calls.append(name)
            return {"ok": True, "stdout": text, "stderr": "", "returncode": 0}

        with mock.patch.object(app.adb_tools, "status", return_value=ADB_CONNECTED), \
             mock.patch.object(app, "run_read", side_effect=fake_read), \
             mock.patch.object(app.usb_scan, "read_windows_usb", return_value=_no_usb()):
            result = app.read_device()
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "adb")
        self.assertEqual(calls[0], "adb_info")
        self.assertEqual(result["section"], "sec-samsung")
        self.assertTrue(any(c["title"] == "الهوية" for c in result["cards"]))

    def test_falls_back_to_separate_commands(self):
        def fake_read(name, timeout=15):
            if name == "adb_info":
                return {"ok": False, "stdout": "", "stderr": "error: closed", "returncode": 1}
            if name == "adb_getprop":
                return {"ok": True, "stdout": PROPS, "stderr": "", "returncode": 0}
            if name == "adb_battery":
                return {"ok": True, "stdout": BATTERY, "stderr": "", "returncode": 0}
            return {"ok": True, "stdout": STORAGE, "stderr": "", "returncode": 0}

        with mock.patch.object(app.adb_tools, "status", return_value=ADB_CONNECTED), \
             mock.patch.object(app, "run_read", side_effect=fake_read), \
             mock.patch.object(app.usb_scan, "read_windows_usb", return_value=_no_usb()):
            result = app.read_device()
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "adb")
        flat = " ".join(f"{r['k']}={r['v']}" for c in result["cards"] for r in c["rows"])
        self.assertIn("SM-J610F", flat)
        self.assertIn("64%", flat)

    def test_empty_read_explains_itself(self):
        def fake_read(name, timeout=15):
            return {"ok": False, "stdout": "", "stderr": "error: closed\nerror: device offline\n",
                    "returncode": 1}

        with mock.patch.object(app.adb_tools, "status", return_value=ADB_CONNECTED), \
             mock.patch.object(app, "run_read", side_effect=fake_read), \
             mock.patch.object(app.usb_scan, "read_windows_usb", return_value=_no_usb()):
            result = app.read_device()
        self.assertFalse(result["ok"])
        self.assertEqual(result["mode"], "adb")
        self.assertIn("كود الخروج 1", result["error_text"])
        self.assertIn("error: closed", result["error_text"])
        self.assertTrue(any("ADB متصل بس القراءة رجّعت فاضي" in w for w in result["warnings"]))
        self.assertTrue(result["steps"])
        self.assertFalse(result["steps"][0]["ok"])

    def test_steps_record_every_command(self):
        def fake_read(name, timeout=15):
            return {"ok": False, "stdout": "", "stderr": "x", "returncode": 2}

        with mock.patch.object(app.adb_tools, "status", return_value=ADB_CONNECTED), \
             mock.patch.object(app, "run_read", side_effect=fake_read), \
             mock.patch.object(app.usb_scan, "read_windows_usb", return_value=_no_usb()):
            result = app.read_device()
        names = [s["cmd"] for s in result["steps"]]
        self.assertEqual(len(names), 4)  # المجمّع + getprop + battery + storage
        self.assertTrue(all(s["returncode"] == 2 for s in result["steps"]))

    def test_usb_is_only_a_fallback(self):
        usb = {"devices": [{"name": "Galaxy J6+", "vendor": "Samsung", "vid": 0x04E8,
                            "pid": 0x6860, "serial_masked": "b9…03", "instance": "USB\\VID_04E8",
                            "status": "OK"}],
               "error": "", "note": "", "raw": "", "ran": True, "source": "win32_pnpentity"}
        with mock.patch.object(app.adb_tools, "status",
                               return_value=dict(ADB_CONNECTED, connected=False, state="",
                                                 serial="")), \
             mock.patch.object(app, "run_read", return_value={"ok": False, "stdout": ""}), \
             mock.patch.object(app.usb_scan, "read_windows_usb", return_value=usb):
            result = app.read_device()
        self.assertEqual(result["mode"], "usb")
        self.assertFalse(result["ok"])


class UiTests(unittest.TestCase):
    def test_pill_uses_adb_state(self):
        # v0.35.5: الشريط العلوي بيتكتب من setHomePill بحالة ADB نفسها
        self.assertIn("ADB متصل", INDEX)
        self.assertIn("setHomePill(r.adb || {})", INDEX)

    def test_read_steps_are_shown(self):
        self.assertIn("أوامر القراءة", INDEX)
        self.assertIn("كود ", INDEX)

    def test_version(self):
        self.assertTrue(app.VERSION.startswith("0."))
        self.assertIn("v" + app.VERSION.removesuffix(".0"), INDEX)
        readme = (ROOT / "README-AR.md").read_text(encoding="utf-8")
        self.assertIn("v" + app.VERSION.removesuffix(".0"), readme)


if __name__ == "__main__":
    unittest.main()
