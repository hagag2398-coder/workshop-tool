"""اختبارات v0.19: adb مضمّن جوّه الأداة + تشخيص حقيقي بدل رسالة عامة.

القصة: `adb devices` على جهاز الفني طلّع حرفين «AC» بدل مخرجات adb، والأداة قالت
«القراءة محتاجة ADB» من غير ما تقول السبب. هنا بنتأكد إن:
- المسار بيتحدد من جوّه الأداة (platform-tools) الأول وبمسار مطلق.
- الملف التالف بيتكشف برسالة واضحة.
- start-server و devices بيتنفّذوا ونتيجتهم بتظهر كما هي.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v23-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import adb_tools  # noqa: E402
import port_tools  # noqa: E402
import app  # noqa: E402
import reader_core  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def make_exe(path: Path, size: int = adb_tools.MIN_EXE_SIZE + 1024, head: bytes = b"MZ") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.write(head)
        handle.write(b"\0" * (size - len(head)))
    return path


class FileCheckTests(unittest.TestCase):
    def test_the_two_letter_file_is_rejected(self):
        # ده بالظبط اللي حصل: ملف «AC» بدل adb.exe
        bad = Path(TMP) / "broken" / "adb.exe"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"AC")
        problem = adb_tools.check_file(bad)
        self.assertIn("تالف", problem)
        self.assertIn("2 بايت", problem)

    def test_text_file_is_rejected(self):
        bad = Path(TMP) / "text" / "adb.exe"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"AC" * (adb_tools.MIN_EXE_SIZE))
        self.assertIn("MZ", adb_tools.check_file(bad))

    def test_real_looking_exe_passes(self):
        good = make_exe(Path(TMP) / "good" / "adb.exe")
        self.assertEqual(adb_tools.check_file(good), "")

    def test_missing_file(self):
        self.assertIn("مش موجود", adb_tools.check_file(Path(TMP) / "nope" / "adb.exe"))


class ResolveTests(unittest.TestCase):
    def test_bundled_folder_wins(self):
        bundled = Path(TMP) / "bundled"
        make_exe(bundled / adb_tools._exe_name("adb"))
        with mock.patch.object(adb_tools, "BUNDLED_DIR", bundled), \
             mock.patch.object(adb_tools, "BASE", Path(TMP) / "app"), \
             mock.patch("shutil.which", return_value="/usr/bin/adb"):
            found = adb_tools.resolve("adb")
        self.assertTrue(found["found"])
        self.assertEqual(found["path"], str(bundled / adb_tools._exe_name("adb")))
        self.assertIn("مضمّن", found["source"])

    def test_next_to_the_app_is_second_choice(self):
        base = Path(TMP) / "app2"
        make_exe(base / adb_tools._exe_name("adb"))
        with mock.patch.object(adb_tools, "BUNDLED_DIR", Path(TMP) / "empty"), \
             mock.patch.object(adb_tools, "BASE", base), \
             mock.patch("shutil.which", return_value=None):
            found = adb_tools.resolve("adb")
        self.assertTrue(found["found"])
        self.assertIn("جنب البرنامج", found["source"])

    def test_broken_bundled_file_reports_why(self):
        bundled = Path(TMP) / "brokenbundle"
        bad = bundled / adb_tools._exe_name("adb")
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"AC")
        with mock.patch.object(adb_tools, "BUNDLED_DIR", bundled), \
             mock.patch.object(adb_tools, "BASE", Path(TMP) / "none"), \
             mock.patch("shutil.which", return_value=None):
            found = adb_tools.resolve("adb")
        self.assertFalse(found["found"])
        self.assertIn("تالف", found["error"])

    def test_nothing_anywhere(self):
        with mock.patch.object(adb_tools, "BUNDLED_DIR", Path(TMP) / "x"), \
             mock.patch.object(adb_tools, "BASE", Path(TMP) / "y"), \
             mock.patch("shutil.which", return_value=None):
            found = adb_tools.resolve("adb")
        self.assertFalse(found["found"])
        self.assertIn("مش موجود", found["error"])


class DevicesParseTests(unittest.TestCase):
    def test_device_line(self):
        out = ("List of devices attached\n"
               "R58M12ABCDE          device product:a51xx model:SM_A515F device:a51\n\n")
        info = adb_tools.parse_devices(out)
        self.assertEqual((info["serial"], info["state"]), ("R58M12ABCDE", "device"))

    def test_unauthorized(self):
        info = adb_tools.parse_devices("List of devices attached\nR58M12ABCDE\tunauthorized\n")
        self.assertEqual(info["state"], "unauthorized")

    def test_no_devices(self):
        info = adb_tools.parse_devices("List of devices attached\n\n")
        self.assertEqual(info["state"], "")


class StatusTests(unittest.TestCase):
    def _run(self, mapping):
        def fake(argv, timeout=15, label="", env_extra=None):
            key = " ".join(argv[1:])
            return mapping.get(key, {"ok": True, "stdout": "", "stderr": "",
                                     "returncode": 0, "error": ""})
        return fake

    def test_connected_device(self):
        # v0.22: السؤال السريع بيرد، فمفيش start-server ولا قتل
        mapping = {
            "version": {"ok": True, "stdout": "Android Debug Bridge version 1.0.41\n", "stderr": ""},
            "devices -l": {"ok": True, "stdout": "List of devices attached\nR58M12ABCDE\tdevice\n",
                           "stderr": ""},
        }
        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "مضمّن", "error": ""}), \
             mock.patch.object(adb_tools, "run", side_effect=self._run(mapping)):
            info = adb_tools.status()
        self.assertTrue(info["connected"])
        self.assertEqual(info["serial"], "R58M12ABCDE")
        self.assertIn("1.0.41", info["version"])
        self.assertIn("ADB: متصل", adb_tools.summary_line(info))

    def test_start_server_failure_shows_real_text(self):
        mapping = {"version": {"ok": True, "stdout": "", "stderr": ""},
                   "devices -l": {"ok": False, "stdout": "", "stderr": "", "timed_out": True},
                   "start-server": {"ok": False, "stdout": "",
                                    "stderr": "error: cannot connect to daemon", "error": ""}}
        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "مضمّن", "error": ""}), \
             mock.patch.object(adb_tools, "run", side_effect=self._run(mapping)):
            info = adb_tools.status()
        self.assertFalse(info["server_ok"])
        self.assertIn("cannot connect to daemon", info["error"])
        self.assertIn("cannot connect to daemon", info["raw"])
        self.assertIn("غير متصل", adb_tools.summary_line(info))

    def test_not_found_line(self):
        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": False, "path": "", "source": "",
                                             "error": "adb مش موجود"}):
            info = adb_tools.status()
        self.assertFalse(info["found"])
        self.assertIn("غير متصل", adb_tools.summary_line(info))


class AbsolutePathTests(unittest.TestCase):
    def test_run_read_uses_the_resolved_path_not_path_env(self):
        seen = {}

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": r"C:\tool\platform-tools\adb.exe",
                                             "source": "مضمّن", "error": ""}), \
             mock.patch("subprocess.run", side_effect=fake_run):
            app.run_read("adb_devices")
        self.assertEqual(seen["argv"][0], r"C:\tool\platform-tools\adb.exe")

    def test_run_read_reports_the_reason_when_adb_is_broken(self):
        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": False, "path": "", "source": "",
                                             "error": "adb مش سليم — مضمّن مع الأداة: الملف صغير أو تالف (2 بايت)"}):
            result = app.run_read("adb_devices")
        self.assertFalse(result["ok"])
        self.assertIn("تالف", result["error"])

    def test_commands_are_still_allowlisted(self):
        for name in ("adb_version", "adb_start", "adb_devices"):
            argv = reader_core.command(name)
            self.assertEqual(argv[0], "adb")
        with self.assertRaises(ValueError):
            reader_core.command("adb kill-server")


class ReadDeviceReasonTests(unittest.TestCase):
    def test_unauthorized_message_mentions_allow_usb_debugging(self):
        status = {"found": True, "path": "/abs/adb", "source": "مضمّن", "error": "",
                  "server_ok": True, "serial": "R58M12ABCDE", "state": "unauthorized",
                  "connected": False, "raw": "R58M12ABCDE\tunauthorized"}
        with mock.patch.object(app.adb_tools, "status", return_value=status), \
             mock.patch.object(app, "run_read", return_value={"ok": True, "stdout": ""}), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            r = app.read_device()
        self.assertFalse(r["ok"])
        self.assertTrue(any("Allow USB debugging" in w for w in r["warnings"]))
        self.assertEqual(r["adb_line"].startswith("ADB:"), True)

    def test_start_server_error_reaches_the_screen(self):
        status = {"found": True, "path": "/abs/adb", "source": "مضمّن",
                  "error": "error: cannot connect to daemon", "server_ok": False,
                  "serial": "", "state": "", "connected": False,
                  "raw": "$ adb start-server\nerror: cannot connect to daemon"}
        with mock.patch.object(app.adb_tools, "status", return_value=status), \
             mock.patch.object(app, "run_read", return_value={"ok": False, "stdout": ""}), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            r = app.read_device()
        self.assertIn("cannot connect to daemon", r["error_text"])


class TimeoutTests(unittest.TestCase):
    def test_hanging_call_is_killed_and_reported(self):
        import time
        started = time.time()
        result = adb_tools.run([sys.executable, "-c", "import time; time.sleep(30)"],
                               timeout=1, label="سيرفر ADB")
        self.assertLess(time.time() - started, 10)
        self.assertTrue(result["timed_out"])
        self.assertFalse(result["ok"])
        self.assertIn("ماردّش في 1 ثانية", result["error"])
        self.assertIn("اتقفلت", result["error"])

    def test_hanging_start_server_is_retried_once(self):
        calls = []

        def fake(argv, timeout=15, label="", env_extra=None):
            calls.append((argv[1:], timeout))
            if argv[1] == "start-server":
                return {"ok": False, "stdout": "starting…", "stderr": "", "timed_out": True,
                        "error": "سيرفر ADB ماردّش في 45 ثانية — العملية اتقفلت والبرنامج شغال"}
            if argv[-1] == "-l":
                return {"ok": False, "stdout": "", "stderr": "", "timed_out": True, "error": ""}
            return {"ok": True, "stdout": "", "stderr": "", "timed_out": False, "error": ""}

        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "جنب البرنامج", "error": ""}), \
             mock.patch.object(port_tools, "port_holder",
                               return_value={"found": False, "pid": 0, "name": "", "is_adb": False,
                                             "raw": ""}), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            info = adb_tools.status()
        self.assertTrue(info["timed_out"])
        self.assertIn("45 ثانية", info["error"])
        self.assertEqual(len([c for c in calls if c[0][:1] == ["start-server"]]), 2)
        self.assertIn("starting…", info["raw"])

    def test_hanging_devices_is_reported(self):
        def fake(argv, timeout=15, label="", env_extra=None):
            if argv[-1] == "-l":
                return {"ok": False, "stdout": "", "stderr": "", "timed_out": True,
                        "error": f"adb devices ماردّش في {timeout} ثانية"}
            return {"ok": True, "stdout": "", "stderr": "", "timed_out": False, "error": ""}

        with mock.patch.object(adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "جنب البرنامج", "error": ""}), \
             mock.patch.object(adb_tools, "run", side_effect=fake):
            info = adb_tools.status()
        self.assertIn("45 ثانية", info["error"])

    def test_read_device_survives_a_hung_adb(self):
        status = {"found": True, "path": "/abs/adb", "source": "جنب البرنامج",
                  "error": "سيرفر ADB ماردّش في 15 ثانية — العملية اتقفلت والبرنامج شغال",
                  "server_ok": False, "serial": "", "state": "", "connected": False,
                  "timed_out": True, "raw": "$ adb start-server\nstarting…"}
        with mock.patch.object(app.adb_tools, "status", return_value=status), \
             mock.patch.object(app, "run_read", return_value={"ok": False, "stdout": ""}), \
             mock.patch.object(app.usb_scan, "read_windows_usb",
                               return_value={"devices": [], "error": "", "note": "", "raw": ""}):
            r = app.read_device()
        self.assertFalse(r["ok"])
        self.assertTrue(any("ماردّش" in w for w in r["warnings"]))
        self.assertIn("start-server", r["error_text"])

    def test_timeout_constants(self):
        # v0.22: مهل أطول على لاب بطيء + سؤال سريع قبلها
        self.assertEqual(adb_tools.PROBE_TIMEOUT, 8)
        self.assertEqual(adb_tools.ADB_TIMEOUT, 45)
        self.assertEqual(adb_tools.START_TIMEOUT, 45)


class UiTests(unittest.TestCase):
    def test_home_has_the_adb_status_line(self):
        self.assertIn('id="adb-line"', INDEX)
        self.assertIn("loadAdb()", INDEX)
        self.assertIn("renderAdb(", INDEX)

    def test_raw_adb_output_is_visible(self):
        self.assertIn("مخرجات ADB كما هي", INDEX)
        self.assertIn('id="adb-raw"', INDEX)

    def test_ui_mentions_allow_usb_debugging(self):
        # الرسالة بتتبعت من السيرفر للواجهة في warnings
        self.assertIn("Allow USB debugging", (ROOT / "app.py").read_text(encoding="utf-8"))

    def test_repair_button_exists(self):
        # v0.20: الزرار بقى «أصلح اتصال ADB» (يقتل ماسك البورت ← start-server ← devices)
        self.assertIn("أصلح اتصال ADB", INDEX)
        self.assertIn("/api/adb/repair", INDEX)

    def test_no_generic_only_message(self):
        # الرسالة العامة القديمة مازالت موجودة كملخص، بس لازم يبقى معاها السبب الحقيقي
        self.assertIn("سبب الفشل", INDEX)


class LookupOrderTests(unittest.TestCase):
    def test_bundled_folder_is_checked_first(self):
        self.assertEqual(adb_tools.BUNDLED_DIR, ROOT / "platform-tools")

    def test_falls_back_to_next_to_the_app(self):
        base = Path(TMP) / "app3"
        make_exe(base / adb_tools._exe_name("adb"))
        with mock.patch.object(adb_tools, "BUNDLED_DIR", Path(TMP) / "no-bundle"), \
             mock.patch.object(adb_tools, "BASE", base), \
             mock.patch("shutil.which", return_value=None):
            found = adb_tools.resolve("adb")
        self.assertTrue(found["found"])
        self.assertIn("جنب البرنامج", found["source"])

    def test_readme_explains_the_lookup_and_the_light_build(self):
        readme = (ROOT / "README-AR.md").read_text(encoding="utf-8")
        self.assertIn("v0.19", readme)
        self.assertIn("PATH", readme)


if __name__ == "__main__":
    unittest.main()
