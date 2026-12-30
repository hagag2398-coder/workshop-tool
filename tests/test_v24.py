"""اختبارات v0.20: السيرفر المعلّق على بورت 5037 — اقتل اللي ماسكه، وإلا بورت بديل.

الحالة الحقيقية عند المستخدم: adb.exe قديم ماسك 127.0.0.1:5037 ومش بيرد،
فـ`adb devices` بيقف، و`adb kill-server` نفسه بيعلّق. الحل: نلاقي العملية من
نظام التشغيل ونقتلها (لو اسمها adb)، أو نروح على بورت 5038..5040.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v24-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import adb_tools  # noqa: E402
import app  # noqa: E402
import port_tools  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

NETSTAT = """\
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       980
  TCP    127.0.0.1:5037         0.0.0.0:0              LISTENING       12096
  TCP    127.0.0.1:5037         127.0.0.1:52134        ESTABLISHED     12096
  TCP    [::]:445               [::]:0                 LISTENING       4
"""


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class NetstatParseTests(unittest.TestCase):
    def test_finds_the_listening_pid(self):
        self.assertEqual(port_tools._pid_from_netstat(NETSTAT, 5037), 12096)

    def test_ignores_established_lines(self):
        only_established = "  TCP    127.0.0.1:5037   127.0.0.1:52134   ESTABLISHED   12096\n"
        self.assertEqual(port_tools._pid_from_netstat(only_established, 5037), 0)

    def test_ignores_other_ports(self):
        self.assertEqual(port_tools._pid_from_netstat(NETSTAT, 5038), 0)

    def test_garbage_is_safe(self):
        self.assertEqual(port_tools._pid_from_netstat("", 5037), 0)
        self.assertEqual(port_tools._pid_from_netstat("hello world", 5037), 0)


class NameTests(unittest.TestCase):
    def test_adb_names(self):
        for name in ("adb.exe", "adb", r"C:\platform-tools\adb.exe", "ADB.EXE"):
            self.assertTrue(port_tools.is_adb_name(name), name)

    def test_other_programs_are_not_adb(self):
        for name in ("python.exe", "chrome.exe", "node.exe", "adbwinapi.dll", ""):
            self.assertFalse(port_tools.is_adb_name(name), name)


class HolderTests(unittest.TestCase):
    def test_adb_holder_is_flagged(self):
        with mock.patch.object(port_tools, "IS_WINDOWS", True), \
             mock.patch.object(port_tools, "_run",
                               side_effect=lambda argv, timeout=10: {"ok": True, "stdout": NETSTAT,
                                                                     "stderr": ""}), \
             mock.patch.object(port_tools, "_process_name_windows", return_value="adb.exe"):
            holder = port_tools.port_holder(5037)
        self.assertTrue(holder["found"])
        self.assertTrue(holder["is_adb"])
        self.assertEqual(holder["pid"], 12096)

    def test_foreign_holder_is_not_adb(self):
        with mock.patch.object(port_tools, "IS_WINDOWS", True), \
             mock.patch.object(port_tools, "_run",
                               side_effect=lambda argv, timeout=10: {"ok": True, "stdout": NETSTAT,
                                                                     "stderr": ""}), \
             mock.patch.object(port_tools, "_process_name_windows", return_value="someapp.exe"):
            holder = port_tools.port_holder(5037)
        self.assertTrue(holder["found"])
        self.assertFalse(holder["is_adb"])


class KillTests(unittest.TestCase):
    def test_kill_uses_taskkill_on_windows(self):
        with mock.patch.object(port_tools, "IS_WINDOWS", True), \
             mock.patch.object(port_tools, "_run", return_value={"ok": True, "stdout": "", "stderr": ""}) as runner:
            result = port_tools.kill_pid(12096)
        self.assertTrue(result["ok"])
        self.assertEqual(runner.call_args[0][0], ["taskkill", "/F", "/PID", "12096"])

    def test_kill_uses_kill_9_elsewhere(self):
        with mock.patch.object(port_tools, "IS_WINDOWS", False), \
             mock.patch.object(port_tools, "_run", return_value={"ok": True, "stdout": "", "stderr": ""}) as runner:
            port_tools.kill_pid(4321)
        self.assertEqual(runner.call_args[0][0], ["kill", "-9", "4321"])

    def test_bad_pid_is_refused(self):
        for bad in (0, -5, None, "12096"):
            self.assertFalse(port_tools.kill_pid(bad)["ok"], bad)


class RepairTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def tearDown(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def _status(self, connected=False, port=5037, state=""):
        return {"found": True, "path": "/abs/adb", "source": "جنب البرنامج", "error": "",
                "server_ok": True, "serial": "R58M12ABCDE" if connected else "",
                "state": state or ("device" if connected else ""), "connected": connected,
                "raw": "", "steps": [], "timed_out": False, "port": port}

    def test_kills_adb_holder_then_connects(self):
        holder = {"found": True, "pid": 12096, "name": "adb.exe", "is_adb": True, "raw": NETSTAT}
        timed_out = {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": "مردّش"}
        with mock.patch.object(port_tools, "port_holder", return_value=holder), \
             mock.patch.object(port_tools, "kill_pid", return_value={"ok": True, "raw": "SUCCESS"}) as killer, \
             mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "جنب البرنامج",
                                             "error": ""}), \
             mock.patch.object(adb_tools, "run", return_value=timed_out), \
             mock.patch.object(adb_tools.time, "sleep") as sleeper, \
             mock.patch.object(adb_tools, "status", return_value=self._status(connected=True)):
            result = adb_tools.repair()
        killer.assert_called_once_with(12096)
        sleeper.assert_called_once_with(adb_tools.KILL_SETTLE)
        self.assertTrue(result["ok"])
        self.assertEqual(result["port"], 5037)
        # v0.23: بعد القتل بتتجرّب الاستراتيجيات بالترتيب (3 كحد أقصى)
        kinds = [s.get("kind") or s["step"] for s in result["steps"]]
        self.assertEqual(kinds[:3], ["probe", "kill", "wait"])
        self.assertEqual(kinds.count("start"), adb_tools.MAX_STRATEGIES)

    def test_foreign_holder_is_never_killed_and_port_switches(self):
        holder = {"found": True, "pid": 777, "name": "someapp.exe", "is_adb": False, "raw": ""}
        timed_out = {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": "مردّش"}
        with mock.patch.object(port_tools, "port_holder", return_value=holder), \
             mock.patch.object(port_tools, "kill_pid") as killer, \
             mock.patch.object(port_tools, "pick_port", return_value=5038), \
             mock.patch.object(port_tools, "port_is_free", return_value=False), \
             mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "جنب البرنامج",
                                             "error": ""}), \
             mock.patch.object(adb_tools, "run", return_value=timed_out) as runner, \
             mock.patch.object(adb_tools, "status", return_value=self._status(connected=True, port=5038)):
            result = adb_tools.repair()
        killer.assert_not_called()
        self.assertEqual(result["port"], 5038)
        ports = [c[0][0] for c in runner.call_args_list]
        self.assertTrue(any("-P" in argv and "5038" in argv for argv in ports))
        self.assertIn("someapp.exe", [s.get("note", "") for s in result["steps"] if s["step"] == "port"][0])

    def test_no_holder_keeps_5037(self):
        holder = {"found": False, "pid": 0, "name": "", "is_adb": False, "raw": ""}
        with mock.patch.object(port_tools, "port_holder", return_value=holder), \
             mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "جنب البرنامج",
                                             "error": ""}), \
             mock.patch.object(adb_tools, "run", return_value={"ok": True, "stdout": "", "stderr": ""}), \
             mock.patch.object(adb_tools, "status", return_value=self._status(connected=True)):
            result = adb_tools.repair()
        self.assertEqual(result["port"], 5037)
        self.assertTrue(result["ok"])

    def test_repair_still_reports_when_adb_missing(self):
        with mock.patch.object(port_tools, "port_holder",
                               return_value={"found": False, "pid": 0, "name": "", "is_adb": False, "raw": ""}), \
             mock.patch.object(adb_tools, "resolve",
                               return_value={"found": False, "path": "", "source": "",
                                             "error": "adb مش موجود"}):
            result = adb_tools.repair()
        self.assertFalse(result["ok"])
        self.assertIn("مش موجود", result["error"])


class PortArgTests(unittest.TestCase):
    def test_with_port(self):
        self.assertEqual(adb_tools.with_port("/abs/adb", 5038, "devices", "-l"),
                         ["/abs/adb", "-P", "5038", "devices", "-l"])
        self.assertEqual(adb_tools.with_port("/abs/adb", None, "devices"),
                         ["/abs/adb", "devices"])

    def test_status_uses_the_given_port(self):
        seen = []

        def fake(argv, timeout=15, label="", env_extra=None):
            seen.append(argv)
            if argv[-1] == "-l":
                return {"ok": True, "stdout": "List of devices attached\nR58\tdevice\n",
                        "stderr": "", "timed_out": False, "error": ""}
            return {"ok": True, "stdout": "", "stderr": "", "timed_out": False, "error": ""}

        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "x", "error": ""}), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            info = adb_tools.status(port=5039)
        self.assertEqual(info["port"], 5039)
        self.assertTrue(any("-P" in argv and "5039" in argv for argv in seen))
        self.assertIn("بورت 5039", adb_tools.summary_line(info))


class UiTests(unittest.TestCase):
    def test_repair_button_and_endpoint(self):
        self.assertIn("أصلح اتصال ADB", INDEX)
        self.assertIn("/api/adb/repair", INDEX)
        self.assertIn("repairAdb()", INDEX)

    def test_port_is_shown_when_not_default(self):
        self.assertIn("بورت ", (ROOT / "adb_tools.py").read_text(encoding="utf-8"))

    def test_no_new_dependency(self):
        # مكتبات: ستاندرد لايبراري بس
        for module in ("port_tools.py", "adb_tools.py"):
            source = (ROOT / module).read_text(encoding="utf-8")
            self.assertNotIn("import psutil", source, module)
            self.assertNotIn("pip install", source, module)


if __name__ == "__main__":
    unittest.main()
