"""اختبارات v0.6: تنفيذ أوامر القراءة للوحدات خلف بوابة موافقة."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v06-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "evidence-log.jsonl")

import app  # noqa: E402
import modules_runner as mr  # noqa: E402
from modules_data import MODULES  # noqa: E402

# أمر تجريبي بيشتغل على لينكس وويندوز: بنستخدم نفس مفسّر بايثون اللي بيشغّل الاختبار
PY_EXE = Path(sys.executable).as_posix()
FAKE_CMD = f'"{PY_EXE}" -c print(42)'
FAKE_MODULE = {
    "id": "fake-py",
    "tab": "adb",
    "name": "أداة تجريبية",
    "detect": [Path(sys.executable).name],
    "read_commands": [FAKE_CMD],
}


class GuardTests(unittest.TestCase):
    def test_rejects_command_not_in_module(self):
        argv = mr.build_argv(FAKE_MODULE, "rm -rf /")
        self.assertIsNone(argv)

    def test_rejects_dangerous_words_even_if_listed(self):
        bad = {"id": "x", "detect": ["echo"],
               "read_commands": ["fastboot flash boot boot.img", "adb reboot"]}
        for cmd in bad["read_commands"]:
            reason = mr.dangerous_reason(cmd)
            self.assertTrue(reason, cmd)
            with mock.patch("shutil.which", return_value="/bin/echo"):
                r = mr.run(bad, cmd, mr.CONFIRM_WORD, True)
            self.assertFalse(r["ok"], cmd)

    def test_read_runs_without_confirmation(self):
        # v0.18: القراءة بلا تأكيد — التأكيد بقى لأوامر الكتابة بس (في بوابة المعاينة)
        with mock.patch("shutil.which", return_value=PY_EXE):
            self.assertTrue(mr.run(FAKE_MODULE, FAKE_CMD)["ok"])
            self.assertTrue(mr.run(FAKE_MODULE, FAKE_CMD, "", False)["ok"])

    def test_requires_installed_module(self):
        with mock.patch("shutil.which", return_value=None):
            r = mr.run(FAKE_MODULE, FAKE_CMD, mr.CONFIRM_WORD, True)
        self.assertFalse(r["ok"])
        self.assertIn("مش متسطبة", r["error"])

    def test_argv_is_split_without_shell(self):
        with mock.patch("shutil.which", return_value=PY_EXE):
            r = mr.run(FAKE_MODULE, FAKE_CMD, mr.CONFIRM_WORD, True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["argv"], [PY_EXE, "-c", "print(42)"])
        self.assertIn("42", r["stdout"])
        self.assertEqual(r["returncode"], 0)
        self.assertGreaterEqual(r["duration_seconds"], 0)

    def test_output_is_truncated(self):
        with mock.patch("shutil.which", return_value=PY_EXE):
            with mock.patch.object(mr, "MAX_OUTPUT_CHARS", 2):
                r = mr.run(FAKE_MODULE, FAKE_CMD, mr.CONFIRM_WORD, True)
        self.assertTrue(r["truncated"])
        self.assertLessEqual(len(r["stdout"]), 2)


class ServerRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.make_server(0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def test_unknown_module_404(self):
        status, body = self.post("/api/modules/run", {"module_id": "لا-يوجد",
                                                      "command": "echo x"})
        self.assertEqual(status, 404)

    def test_uninstalled_module_refused(self):
        status, body = self.post("/api/modules/run", {"module_id": "mtkclient",
                                                      "command": "mtk printgpt",
                                                      "confirmation": mr.CONFIRM_WORD,
                                                      "ack": True})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])

    def test_command_outside_whitelist_refused(self):
        status, body = self.post("/api/modules/run", {"module_id": "mtkclient",
                                                      "command": "mtk e metadata",
                                                      "confirmation": mr.CONFIRM_WORD,
                                                      "ack": True})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])


class RegistrySanityTests(unittest.TestCase):
    def test_every_read_command_is_safe(self):
        for module in MODULES:
            for cmd in module.get("read_commands", []):
                self.assertEqual(mr.dangerous_reason(cmd), "", f"{module['id']}: {cmd}")
                self.assertIsNotNone(mr.build_argv(module, cmd), f"{module['id']}: {cmd}")

    def test_app_exposes_module_index(self):
        self.assertEqual(set(app.MODULES_BY_ID), {m["id"] for m in MODULES})


if __name__ == "__main__":
    unittest.main()
