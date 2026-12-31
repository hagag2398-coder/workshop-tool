"""اختبارات v0.23: adb في بيت إنجليزي جوّه الأداة + ٣ محاولات + تشخيص.

السبب الحقيقي على جهاز الفني: adb بيكتب .android/adbkey في %USERPROFILE%،
ولو اسم المستخدم فيه حروف غير إنجليزية أو صلاحيات غريبة، start-server بيلف.
الحل: HOME/USERPROFILE على مجلد adb-home جوّه التوزيعة، و٣ ترتيبات مختلفة.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v27-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import adb_tools  # noqa: E402
import app  # noqa: E402
import port_tools  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

RESOLVED = {"found": True, "path": "/abs/adb", "source": "x", "error": ""}
OK = {"ok": True, "stdout": "", "stderr": "", "timed_out": False, "error": ""}
SLOW = {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": "مردّش"}
DEVICES_OK = {"ok": True, "stdout": "List of devices attached\nR58\tdevice\n",
              "stderr": "", "timed_out": False, "error": ""}
NO_HOLDER = {"found": False, "pid": 0, "name": "", "is_adb": False, "raw": ""}
CONNECTED = {"found": True, "connected": True, "port": 5037, "serial": "R58",
             "state": "device", "error": "", "line": "ADB: متصل"}


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class HomeTests(unittest.TestCase):
    def test_home_folder_is_created_and_writable(self):
        with mock.patch.object(adb_tools, "ADB_HOME", Path(TMP) / "adb-home"):
            home = adb_tools.adb_home()
            self.assertTrue(home.is_dir())
            probe = home / "x.txt"
            probe.write_text("ok", encoding="utf-8")
            self.assertTrue(probe.is_file())

    def test_env_sets_home_and_userprofile(self):
        with mock.patch.object(adb_tools, "ADB_HOME", Path(TMP) / "adb-home2"):
            env = adb_tools.home_env()
        self.assertEqual(env["HOME"], env["USERPROFILE"])
        self.assertIn("adb-home2", env["HOME"])

    def test_run_passes_the_env_to_the_process(self):
        seen = {}

        def fake_run(argv, **kwargs):
            seen["env"] = kwargs.get("env")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=fake_run):
            adb_tools.run(["/abs/adb", "devices"], env_extra={"HOME": "/x", "USERPROFILE": "/x"})
        self.assertEqual(seen["env"]["HOME"], "/x")
        self.assertIn("PATH", seen["env"])  # البيئة الأصلية لسه موجودة

    def test_active_strategy_applies_to_later_calls(self):
        seen = {}

        def fake_run(argv, **kwargs):
            seen["env"] = kwargs.get("env")
            return mock.Mock(returncode=0, stdout="", stderr="")

        adb_tools.set_active({"HOME": "/adb-home"})
        try:
            with mock.patch("subprocess.run", side_effect=fake_run):
                adb_tools.run(["/abs/adb", "devices"])
        finally:
            adb_tools.set_active(None)
        self.assertEqual(seen["env"]["HOME"], "/adb-home")


class StrategyTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)

    def tearDown(self):
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)
        adb_tools.set_active(None)

    def test_order_is_home_then_default_then_home_with_port(self):
        names = [s["id"] for s in adb_tools.strategies()]
        self.assertEqual(names, ["أ", "ب", "ج"])
        self.assertIsNotNone(adb_tools.strategies()[0]["env"])
        self.assertIsNone(adb_tools.strategies()[1]["env"])
        self.assertEqual(adb_tools.strategies()[2]["port"], port_tools.FALLBACK_PORTS[0])

    def test_never_more_than_three_attempts(self):
        self.assertLessEqual(len(adb_tools.strategies()), 3)
        self.assertEqual(adb_tools.MAX_STRATEGIES, 3)

    def test_first_working_strategy_wins_and_is_kept(self):
        calls = []

        def fake(argv, timeout=15, label="", env_extra=None):
            calls.append({"argv": argv, "env": env_extra, "timeout": timeout})
            if env_extra and "adb-home" in env_extra.get("HOME", ""):
                return DEVICES_OK          # الاستراتيجية (أ) نجحت
            return SLOW

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder", return_value=NO_HOLDER), \
             mock.patch.object(adb_tools, "run", side_effect=fake), \
             mock.patch.object(adb_tools, "status", return_value=dict(CONNECTED)):
            result = adb_tools.repair()
        self.assertTrue(result["ok"])
        chosen = [st for st in result["steps"] if st.get("strategy") == "أ"]
        self.assertTrue(chosen)
        self.assertTrue(chosen[0]["ok"])
        self.assertIn("أ", adb_tools._ACTIVE["strategy"])
        self.assertIn("HOME", adb_tools._ACTIVE["env"])

    def test_all_fail_gives_diag(self):
        def fake(argv, timeout=15, label="", env_extra=None):
            return SLOW

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder", return_value=NO_HOLDER), \
             mock.patch.object(adb_tools, "run", side_effect=fake), \
             mock.patch.object(adb_tools, "status",
                               return_value={"found": True, "connected": False, "port": 5037,
                                             "serial": "", "state": "", "error": "فشل",
                                             "diag": {"profile": "/home/x"}}):
            result = adb_tools.repair()
        self.assertFalse(result["ok"])
        self.assertEqual(result["diag"]["profile"], "/home/x")
        self.assertEqual(len([s for s in result["steps"] if s.get("kind") == "start"]), 3)

    def test_each_attempt_uses_the_forty_five_second_timeout(self):
        seen = []

        def fake(argv, timeout=15, label="", env_extra=None):
            if "start-server" in argv:
                seen.append(timeout)
            return SLOW

        with mock.patch.object(adb_tools, "resolve", return_value=RESOLVED), \
             mock.patch.object(port_tools, "port_holder", return_value=NO_HOLDER), \
             mock.patch.object(adb_tools, "run", side_effect=fake), \
             mock.patch.object(adb_tools, "status", return_value=dict(CONNECTED)):
            adb_tools.repair()
        self.assertTrue(seen)
        self.assertTrue(all(t == 45 for t in seen))


class DiagnoseTests(unittest.TestCase):
    def test_diagnose_reports_profile_and_adbkey(self):
        with mock.patch.dict(os.environ, {"USERPROFILE": str(Path(TMP) / "الفني")}), \
             mock.patch.object(adb_tools, "ADB_HOME", Path(TMP) / "adb-home3"):
            info = adb_tools.diagnose()
        self.assertEqual(info["profile"], str(Path(TMP) / "الفني"))
        self.assertTrue(info["non_ascii_profile"])
        self.assertIn(".android", info["android_dir"])
        self.assertFalse(info["adbkey"])
        self.assertTrue(info["adb_home_writable"])

    def test_diag_lines_are_readable(self):
        lines = adb_tools.diag_lines({"profile": "/home/x", "android_dir": "/home/x/.android",
                                      "android_dir_exists": True, "adbkey": True,
                                      "adb_home": "/tool/adb-home", "adb_home_writable": True,
                                      "non_ascii_profile": False})
        text = " | ".join(lines)
        self.assertIn("USERPROFILE: /home/x", text)
        self.assertIn("adbkey موجود؟ أيوه", text)
        self.assertIn("إنجليزي", text)


class UiTests(unittest.TestCase):
    def test_diag_is_shown_in_the_ui(self):
        self.assertIn("تشخيص بيت المستخدم", INDEX)
        self.assertIn("USERPROFILE", INDEX)
        self.assertIn("adbkey", INDEX)
        self.assertIn("adb-home", (ROOT / "adb_tools.py").read_text(encoding="utf-8"))

    def test_readme_documents_the_fix(self):
        readme = (ROOT / "README-AR.md").read_text(encoding="utf-8")
        self.assertIn("adb-home", readme)
        self.assertIn("USERPROFILE", readme)

    def test_version(self):
        self.assertTrue(app.VERSION.startswith("0."))
        self.assertIn("v" + app.VERSION.removesuffix(".0"), INDEX)


if __name__ == "__main__":
    unittest.main()
