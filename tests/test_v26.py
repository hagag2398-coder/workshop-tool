"""اختبارات v0.22: اتصال ADB ثابت على لاب بطيء.

القواعد الجديدة:
- سؤال سريع (8 ثواني) قبل أي انتظار طويل. لو السيرفر رد: مفيش قتل ولا start-server.
- القتل بس لما البورت ماسكه عملية ومش بترد، وبعده استنى ثانيتين.
- start-server 60 ثانية ومحاولتين قبل إعلان الفشل، وdevices 45 ثانية.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v26-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import adb_tools  # noqa: E402
import app  # noqa: E402
import port_tools  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

RESOLVED = {"found": True, "path": "/abs/adb", "source": "جنب البرنامج", "error": ""}
OK = {"ok": True, "stdout": "", "stderr": "", "timed_out": False, "error": ""}
SLOW = {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": "مردّش"}
DEVICES_OK = {"ok": True, "stdout": "List of devices attached\nR58M12ABCDE\tdevice\n",
              "stderr": "", "timed_out": False, "error": ""}
NO_HOLDER = {"found": False, "pid": 0, "name": "", "is_adb": False, "raw": ""}


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class NoKillWhenServerIsHealthyTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def test_repair_reads_without_killing_or_starting(self):
        calls = []

        def fake(argv, timeout=15, label="", env_extra=None):
            calls.append((argv[1:], timeout))
            return DEVICES_OK if argv[-1] == "-l" else OK

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder") as holder, \
             mock.patch.object(port_tools, "kill_pid") as killer, \
             mock.patch.object(adb_tools.time, "sleep") as sleeper, \
             mock.patch.object(adb_tools, "run", side_effect=fake), \
             mock.patch.object(adb_tools, "status",
                               return_value={"found": True, "connected": True, "port": 5037,
                                             "serial": "R58M12ABCDE", "state": "device", "error": ""}):
            result = adb_tools.repair()
        killer.assert_not_called()
        holder.assert_not_called()
        sleeper.assert_not_called()
        self.assertFalse(any(c[0][:1] == ["start-server"] for c in calls))
        self.assertTrue(result["ok"])
        self.assertEqual([s["step"] for s in result["steps"]], ["probe", "devices"])

    def test_probe_uses_the_short_timeout(self):
        seen = {}

        def fake(argv, timeout=15, label="", env_extra=None):
            if argv[-1] == "-l":
                seen["probe_timeout"] = timeout
            return DEVICES_OK if argv[-1] == "-l" else OK

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            adb_tools.status()
        self.assertEqual(seen["probe_timeout"], adb_tools.PROBE_TIMEOUT)


class KillOnlyWhenDeadTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def tearDown(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def test_sleeps_two_seconds_after_killing(self):
        holder = {"found": True, "pid": 5996, "name": "adb.exe", "is_adb": True, "raw": ""}

        def fake(argv, timeout=15, label="", env_extra=None):
            if argv[-1] == "-l":
                return SLOW
            return OK

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder", return_value=holder), \
             mock.patch.object(port_tools, "kill_pid", return_value={"ok": True, "raw": ""}), \
             mock.patch.object(adb_tools.time, "sleep") as sleeper, \
             mock.patch.object(adb_tools, "run", side_effect=fake), \
             mock.patch.object(adb_tools, "status",
                               return_value={"found": True, "connected": True, "port": 5037,
                                             "serial": "R58", "state": "device", "error": ""}):
            result = adb_tools.repair()
        sleeper.assert_called_once_with(2.0)
        kinds = [s.get("kind") or s["step"] for s in result["steps"]]
        self.assertEqual(kinds[:3], ["probe", "kill", "wait"])
        self.assertIn("start", kinds)

    def test_start_server_is_retried_before_failing(self):
        attempts = []

        def fake(argv, timeout=15, label="", env_extra=None):
            if argv[-1] == "-l":
                return SLOW
            if "start-server" in argv:
                attempts.append(timeout)
                return SLOW
            return OK

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder", return_value=NO_HOLDER), \
             mock.patch.object(adb_tools.time, "sleep"), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            result = adb_tools.repair()
        self.assertEqual(len(attempts), adb_tools.MAX_STRATEGIES)
        self.assertTrue(all(t == adb_tools.START_TIMEOUT for t in attempts))
        self.assertFalse(result["ok"])

    def test_status_retries_start_server_too(self):
        attempts = []

        def fake(argv, timeout=15, label="", env_extra=None):
            if argv[-1] == "-l":
                return SLOW
            if "start-server" in argv:
                attempts.append(timeout)
                return SLOW
            return OK

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder", return_value=NO_HOLDER), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            info = adb_tools.status()
        self.assertEqual(len(attempts), 2)  # مسار status المستقل: محاولتين
        self.assertTrue(info["timed_out"])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def tearDown(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def test_saved_port_is_dropped_when_it_dies_and_default_is_free(self):
        os.environ["ANDROID_ADB_SERVER_PORT"] = "5039"

        def fake(argv, timeout=15, label="", env_extra=None):
            if argv[-1] == "-l":
                return SLOW
            return OK

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_is_free", return_value=True), \
             mock.patch.object(port_tools, "port_holder", return_value=NO_HOLDER), \
             mock.patch.object(adb_tools, "run", side_effect=fake), \
             mock.patch.object(adb_tools, "status",
                               return_value={"found": True, "connected": True, "port": 5037,
                                             "serial": "R58", "state": "device", "error": ""}):
            result = adb_tools.repair()
        self.assertEqual(result["port"], 5037)
        self.assertNotIn("ANDROID_ADB_SERVER_PORT", os.environ)


class QuickModeTests(unittest.TestCase):
    """فحص الصفحة مايقعدش دقايق: 8 ثواني وخلاص، والزرار هو اللي بيصلّح."""

    def test_quick_status_does_not_start_the_server(self):
        calls = []

        def fake(argv, timeout=15, label="", env_extra=None):
            calls.append(argv[1:])
            return SLOW

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            info = adb_tools.status(quick=True)
        self.assertFalse(any(c[:1] == ["start-server"] for c in calls))
        self.assertTrue(info["timed_out"])
        self.assertIn("أصلح اتصال ADB", info["error"])

    def test_read_device_is_fast_when_adb_is_dead(self):
        slow = {"found": True, "path": "/abs/adb", "source": "x", "error": "السيرفر ماردّش",
                "server_ok": False, "serial": "", "state": "", "connected": False,
                "timed_out": True, "port": 5037, "raw": "$ adb devices -l\nمردّش"}
        with mock.patch.object(app.adb_tools, "status", return_value=slow) as fake_status, \
             mock.patch.object(app, "run_read", return_value={"ok": False, "stdout": ""}), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            app.read_device()
        self.assertTrue(fake_status.call_args.kwargs.get("quick"))


class ConstantsAndUiTests(unittest.TestCase):
    def test_timeouts(self):
        self.assertEqual(adb_tools.PROBE_TIMEOUT, 8)
        self.assertEqual(adb_tools.START_TIMEOUT, 45)
        self.assertEqual(adb_tools.ADB_TIMEOUT, 45)
        self.assertEqual(adb_tools.KILL_SETTLE, 2.0)

    def test_ui_has_a_waiting_counter(self):
        self.assertIn("startTicker", INDEX)
        self.assertIn("بصلّح الاتصال…", INDEX)
        self.assertIn("بيقرا من الجهاز…", INDEX)
        self.assertIn("ثانية", INDEX)

    def test_read_device_reports_the_slow_path(self):
        slow = {"found": True, "path": "/abs/adb", "source": "x",
                "error": "سيرفر ADB ماردّش في 60 ثانية", "server_ok": False, "serial": "",
                "state": "", "connected": False, "timed_out": True, "port": 5037,
                "raw": "$ adb start-server\nstarting…\nسيرفر ADB ماردّش في 45 ثانية"}
        with mock.patch.object(app.adb_tools, "status", return_value=slow), \
             mock.patch.object(app, "run_read", return_value={"ok": False, "stdout": ""}), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            result = app.read_device()
        self.assertIn("45 ثانية", result["error_text"])
        self.assertTrue(app.VERSION.startswith("0."))


if __name__ == "__main__":
    unittest.main()
