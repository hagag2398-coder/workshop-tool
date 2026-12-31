"""اختبارات v0.16: نسخة ويندوز الجاهزة (بايثون مدمج) وبدء التشغيل لو المخرجات على ترميز قديم.

السبب: على ويندوز، لو مخرجات البرنامج متوجّهة لملف أو pipe، بايثون بيطبع بترميز
الكونسول (cp1256 عند الفني) وطباعة العربي كانت بتوقف البرنامج قبل ما يخدم.
كمان اتأكدنا إن ملف التشغيل بيستعمل النسخة المدمجة مش بايثون المستخدم.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = tempfile.mkdtemp(prefix="workshop-test-v16-")


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class StartupOutputTests(unittest.TestCase):
    def test_starts_even_if_console_encoding_cannot_show_arabic(self):
        port = free_port()
        env = dict(os.environ,
                   WORKSHOP_PORT=str(port), WORKSHOP_NO_BROWSER="1",
                   WORKSHOP_DATA_DIR=TMP, WORKSHOP_LOG_FILE=os.path.join(TMP, "log.jsonl"),
                   # cp1252 زي ويندوز بإعداد إنجليزي: مابيعرفش يطبع العربي
                   PYTHONIOENCODING="cp1252", PYTHONUNBUFFERED="1")
        proc = subprocess.Popen([sys.executable, str(ROOT / "app.py")], cwd=str(ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.time() + 20
            status = None
            while time.time() < deadline and proc.poll() is None:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as resp:
                        status = json.loads(resp.read().decode("utf-8"))
                        break
                except Exception:
                    time.sleep(0.3)
            self.assertIsNotNone(status, "البرنامج ما بدأش يخدم — غالبًا طباعة العربي وقّفته")
            self.assertIn("version", status)
        finally:
            proc.terminate()
            _out, err = proc.communicate(timeout=15)
        self.assertNotIn(b"UnicodeEncodeError", err)
        self.assertNotIn(b"Traceback", err)


class LauncherTests(unittest.TestCase):
    """بنختبر ملف التشغيل اللي اسمه لاتيني؛ نسخة الاسم العربي نفس المحتوى بالظبط."""

    LAUNCHER = "run-windows.bat"

    def read_launcher(self) -> str:
        return (ROOT / self.LAUNCHER).read_text(encoding="utf-8")

    def test_launcher_uses_bundled_python(self):
        bat = self.read_launcher()
        self.assertIn("python\\python.exe", bat)
        self.assertIn("app.py", bat)
        self.assertIn("PYTHONUTF8=1", bat)

    def test_launcher_has_crlf_endings(self):
        self.assertIn(b"\r\n", (ROOT / self.LAUNCHER).read_bytes(), "لازم CRLF عشان cmd يقراه صح")

    def test_launcher_falls_back_to_path_python(self):
        self.assertIn('python "%~dp0app.py"', self.read_launcher())


if __name__ == "__main__":
    unittest.main()
