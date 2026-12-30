"""اختبارات v0.35: pymobiledevice3 كأداة خارجية — قراءة بس.

القواعد اللي بنحرسها:
- الأداة مكتبة بايثون: بتتشغّل بـpython -m pymobiledevice3 كعملية منفصلة.
- المسموح: usbmux list / lockdown info / lockdown get <key> / version.
- الممنوع: restore / recovery / dfu / afc / backup / syslog / forward … مرفوضة قبل أي تشغيل.
- مفيش تنزيل من النت: التسطيب بأمر pip على مسؤولية المستخدم.
- الـUDID والسيريال بيتقنّعوا في العرض والسجل.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v37-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import pymd3_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

FOUND = {"found": True, "argv": ["python"], "source": "بايثون النظام (python)",
         "version": "3.10.12", "missing": [], "tried": [], "hint": ""}
MISSING = {"found": False, "argv": ["python"], "source": "بايثون النظام (python)",
           "version": "3.10.12", "missing": ["pymobiledevice3"], "tried": [],
           "hint": "python -m pip install pymobiledevice3"}


class AllowListTests(unittest.TestCase):
    def test_allowed_actions(self):
        self.assertEqual(pymd3_tool.ALLOWED_NAMES, ("list", "info", "get", "version"))

    def test_every_write_or_network_action_is_refused(self):
        for bad in ("restore", "recovery", "dfu", "afc", "backup", "backup2", "syslog",
                    "crash", "mount", "mounter", "developer", "processes", "forward",
                    "apps", "set", "pair", "unpair", "shell", "install", ""):
            with self.assertRaises(ValueError, msg=bad) as ctx:
                pymd3_tool.build_commands(bad)
            self.assertIn("مقفول", str(ctx.exception))

    def test_command_shapes(self):
        self.assertEqual(pymd3_tool.build_commands("list"), ["usbmux", "list"])
        self.assertEqual(pymd3_tool.build_commands("info"), ["lockdown", "info"])
        self.assertEqual(pymd3_tool.build_commands("version"), ["version"])
        self.assertEqual(pymd3_tool.build_commands("get", "ProductVersion"),
                         ["lockdown", "get", "ProductVersion"])

    def test_bad_key_refused(self):
        for bad in ("", "Product Version", "a;rm -rf /", "../etc/passwd", "x" * 65):
            with self.assertRaises(ValueError):
                pymd3_tool.build_commands("get", bad)


class MaskTests(unittest.TestCase):
    def test_udid_and_serial_masked(self):
        raw = '{"SerialNumber":"F2LXYZ12345","UniqueDeviceID":"00008030-001A2C3E0AF8802E"}'
        masked = pymd3_tool.mask_ids(raw)
        self.assertNotIn("F2LXYZ12345", masked)
        self.assertNotIn("001A2C3E0AF8802E", masked)
        self.assertIn("F2LX", masked)

    def test_old_style_udid_masked(self):
        raw = "3f2a9b1c4d5e6f708192a3b4c5d6e7f8091a2b3c"
        self.assertNotIn(raw, pymd3_tool.mask_ids(raw))

    def test_mask_id_short(self):
        self.assertEqual(pymd3_tool.mask_id("AB"), "**")
        self.assertEqual(pymd3_tool.mask_id(""), "")


class StatusTests(unittest.TestCase):
    def test_ready_message(self):
        with mock.patch.object(pymd3_tool, "pick_python", return_value=FOUND):
            info = pymd3_tool.status()
        self.assertTrue(info["ready"])
        self.assertIn("قراءة بس", info["message"])

    def test_missing_module_gives_pip_command(self):
        with mock.patch.object(pymd3_tool, "pick_python", return_value=MISSING):
            info = pymd3_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("pip install pymobiledevice3", info["message"])
        self.assertIn("pip install pymobiledevice3", info["hint"])

    def test_no_python_at_all(self):
        none = {"found": False, "argv": [], "source": "", "version": "", "missing": [],
                "tried": [], "hint": ""}
        with mock.patch.object(pymd3_tool, "pick_python", return_value=none):
            info = pymd3_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("بايثون", info["message"])


class RunTests(unittest.TestCase):
    def _run(self, command, **kwargs):
        fake = mock.Mock(returncode=0, stdout="ok", stderr="")
        with mock.patch.object(pymd3_tool, "pick_python", return_value=FOUND), \
             mock.patch.object(pymd3_tool.subprocess, "run", return_value=fake) as runner:
            got = pymd3_tool.run(command, **kwargs)
        return got, runner

    def test_runs_through_python_module(self):
        result, runner = self._run("list")
        self.assertTrue(result["ok"])
        argv = runner.call_args[0][0]
        self.assertEqual(argv[:3], ["python", "-m", "pymobiledevice3"])
        self.assertEqual(argv[3:], ["usbmux", "list"])

    def test_get_passes_key(self):
        result, runner = self._run("get", key="ProductVersion")
        self.assertTrue(result["ok"])
        self.assertEqual(runner.call_args[0][0][3:], ["lockdown", "get", "ProductVersion"])

    def test_write_never_runs(self):
        with mock.patch.object(pymd3_tool, "pick_python", return_value=FOUND), \
             mock.patch.object(pymd3_tool.subprocess, "run") as runner:
            result = pymd3_tool.run("restore")
        self.assertFalse(result["ok"])
        self.assertIn("مقفول", result["error"])
        runner.assert_not_called()

    def test_missing_module_never_runs(self):
        with mock.patch.object(pymd3_tool, "pick_python", return_value=MISSING), \
             mock.patch.object(pymd3_tool.subprocess, "run") as runner:
            result = pymd3_tool.run("list")
        self.assertFalse(result["ok"])
        self.assertIn("pip install", result["error"])
        runner.assert_not_called()

    def test_output_is_masked(self):
        fake = mock.Mock(returncode=0,
                         stdout='{"SerialNumber":"F2LXYZ12345",'
                                '"UniqueDeviceID":"00008030-001A2C3E0AF8802E"}', stderr="")
        with mock.patch.object(pymd3_tool, "pick_python", return_value=FOUND), \
             mock.patch.object(pymd3_tool.subprocess, "run", return_value=fake):
            result = pymd3_tool.run("info")
        self.assertNotIn("F2LXYZ12345", result["output"])
        self.assertNotIn("001A2C3E0AF8802E", result["output"])

    def test_failure_reports_output(self):
        fake = mock.Mock(returncode=1, stdout="", stderr="No device connected")
        with mock.patch.object(pymd3_tool, "pick_python", return_value=FOUND), \
             mock.patch.object(pymd3_tool.subprocess, "run", return_value=fake):
            result = pymd3_tool.run("list")
        self.assertFalse(result["ok"])
        self.assertEqual(result["returncode"], 1)
        self.assertIn("No device connected", result["error"])

    def test_utf8_env_is_set(self):
        _, runner = self._run("version")
        env = runner.call_args[1]["env"]
        self.assertEqual(env.get("PYTHONUTF8"), "1")

    def test_no_network_in_our_layer(self):
        code = (ROOT / "pymd3_tool.py").read_text(encoding="utf-8").lower()
        for bad in ("urllib", "urlopen", "socket", "requests.get", "http.client"):
            self.assertNotIn(bad, code)


class AppTests(unittest.TestCase):
    def test_run_is_logged(self):
        with mock.patch.object(app.pymd3_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "x",
                                             "error": "", "python": "python", "seconds": 1.0}):
            result = app.pymd3_run({"command": "list"})
        self.assertTrue(result["ok"])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertTrue([e for e in entries if "pymd3-run" in json.dumps(e)])


class HttpRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import threading
        from http.server import ThreadingHTTPServer
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_status_is_get(self):
        import urllib.request
        req = urllib.request.Request(self.base + "/api/pymd3/status",
                                     headers={"Host": "127.0.0.1"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(resp.status, 200)
        self.assertIn("ready", body)
        self.assertIn("hint", body)


class UiTests(unittest.TestCase):
    def test_card(self):
        self.assertIn("pymobiledevice3 — قراءة بس", INDEX)
        for call in ("p3Run('list')", "p3Run('info')", "p3Run('get')", "p3Run('version')"):
            self.assertIn(call, INDEX)
        self.assertIn("/api/pymd3/status", INDEX)
        self.assertIn("/api/pymd3/run", INDEX)

    def test_ui_says_read_only(self):
        self.assertIn("مقفولين", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.35.3")
        self.assertIn("v0.35.3", INDEX)


if __name__ == "__main__":
    unittest.main()
