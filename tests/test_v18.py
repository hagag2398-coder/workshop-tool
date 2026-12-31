"""اختبارات v0.18: المتصفح لما يقطع الاتصال + رسائل الكونسول.

اللي حصل عند الفني: قفل تاب/عمل ريفريش والمتصفح قطع الاتصال، فالسيرفر طبع traceback كامل
على شاشة الأوامر (ConnectionAbortedError WinError 10053). ده مش عطل، بس شكله مرعب.
كمان العربي في نافذة cmd بيطلع ????? — فالكونسول بقى إنجليزي، والعربي في الواجهة والسجل.
"""
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v18-")
LOG = os.path.join(TMP, "evidence-log.jsonl")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = LOG

import app  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def log_entries(kind=None):
    # بنقرا من ملف السجل الفعلي اللي app فتحه (ممكن يكون اتحدد من موديول اختبار تاني)
    path = Path(app.LOG_FILE)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            if kind is None or entry.get("kind") == kind:
                rows.append(entry)
    return rows


class ClientGoneTests(unittest.TestCase):
    def test_connection_errors_are_client_gone(self):
        for exc in (ConnectionAbortedError(10053, "aborted"), ConnectionResetError(10054, "reset"),
                    BrokenPipeError(32, "pipe")):
            self.assertTrue(app.is_client_gone(exc), type(exc).__name__)

    def test_windows_error_codes_are_client_gone(self):
        class WinError(OSError):
            winerror = 10053

        self.assertTrue(app.is_client_gone(WinError(1, "x")))

    def test_other_errors_are_not(self):
        for exc in (ValueError("bad"), KeyError("k"), RuntimeError("boom")):
            self.assertFalse(app.is_client_gone(exc), type(exc).__name__)


class HandleErrorTests(unittest.TestCase):
    def setUp(self):
        self.server = app.make_server(0)

    def tearDown(self):
        self.server.server_close()

    def call_handle_error(self, exc):
        """بينادي handle_error جوّه except، زي ما socketserver بيعمل بالظبط."""
        out, err = io.StringIO(), io.StringIO()
        try:
            raise exc
        except BaseException:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.server.handle_error(None, ("127.0.0.1", 12345))
        return out.getvalue(), err.getvalue()

    def test_aborted_connection_prints_nothing(self):
        out, err = self.call_handle_error(ConnectionAbortedError(10053, "aborted"))
        self.assertEqual(out, "")
        self.assertEqual(err, "")
        self.assertTrue(log_entries("client-gone"), "لازم يتسجل سطر في السجل")

    def test_aborted_connection_does_not_raise(self):
        try:
            self.call_handle_error(ConnectionResetError(10054, "reset"))
        except BaseException as exc:  # noqa: BLE001
            self.fail(f"handle_error رمى استثناء: {exc!r}")

    def test_real_error_prints_one_short_line_and_logs_details(self):
        out, err = self.call_handle_error(ValueError("حاجة غلط"))
        self.assertEqual(err, "")
        self.assertNotIn("Traceback", out)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertIn("ValueError", out)
        entries = log_entries("request-error")
        self.assertTrue(entries)
        self.assertIn("Traceback", entries[-1]["traceback"])
        self.assertIn("ValueError", entries[-1]["error"])


class AbortedRequestTests(unittest.TestCase):
    """طلب حقيقي والمتصفح يقفل قبل الرد: السيرفر يفضل شغال وما يطبعش traceback."""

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

    def test_abort_then_normal_request_still_works(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            sock = socket.socket()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
            sock.connect(("127.0.0.1", self.port))
            sock.sendall(b"GET /api/devices HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            sock.close()  # قطع فوري (RST) قبل قراءة الرد
            time.sleep(0.7)
            with urllib.request.urlopen(self.base + "/api/status", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
        self.assertIn("version", body)
        self.assertNotIn("Traceback", out.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


class ConsoleLanguageTests(unittest.TestCase):
    def test_console_startup_is_ascii(self):
        """نافذة cmd مش بتعرض العربي؛ لو طبعنا عربي بيطلع ????? — فالكونسول لازم يبقى إنجليزي."""
        port_sock = socket.socket()
        port_sock.bind(("127.0.0.1", 0))
        port = port_sock.getsockname()[1]
        port_sock.close()
        env = dict(os.environ, WORKSHOP_PORT=str(port), WORKSHOP_NO_BROWSER="1",
                   WORKSHOP_DATA_DIR=TMP, WORKSHOP_LOG_FILE=LOG,
                   PYTHONIOENCODING="cp437", PYTHONUNBUFFERED="1")
        proc = subprocess.Popen([sys.executable, str(ROOT / "app.py")], cwd=str(ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.time() + 20
            line = b""
            while time.time() < deadline and proc.poll() is None:
                line = proc.stdout.readline()
                if line:
                    break
            self.assertTrue(line, "مفيش أي سطر على الكونسول")
            self.assertTrue(all(b < 128 for b in line), f"الكونسول فيه حروف مش ASCII: {line!r}")
            self.assertIn(b"listening on", line)
        finally:
            proc.terminate()
            proc.communicate(timeout=15)


if __name__ == "__main__":
    unittest.main()
