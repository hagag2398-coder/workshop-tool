"""اختبارات v0.35.4: ترتيب MTK الصح + إعادة المحاولة + المخرجات المباشرة.

اللي اتغير (بناءً على تجربة جهاز حقيقي في boot loop):
1. اتشال وضع «BROM/Preloader — MTK» اللي كان بيبعت `adb reboot edl`.
2. الكارت بيبدأ بـ«اقرا البارتيشنات» وتحته سطر «دوس اقرا الأول وبعدها وصّل الكابل».
3. التشغيل بقى مهمة في الخلفية: ٣ محاولات، ومخرجات بتظهر أثناء الشغل.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v41-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import mtkclient_tool  # noqa: E402
import device_modes  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

READY = {"ready": True, "python": {"argv": ["py", "-3"], "source": "بايثون (py -3)",
                                  "version": "3.12"}, "entry": "C:/t/mtk.py",
         "message": "جاهز"}


def _tool(name="mtk"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "mtk.py").write_text("x", encoding="utf-8")
    return folder


class FakeProc:
    def __init__(self, lines, returncode=0):
        self._lines = list(lines)
        self.returncode = returncode
        self.stdout = iter(self._lines)
        self.killed = False

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def _wait_done(job_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = mtkclient_tool.job_state(job_id)
        if job and job.get("status") == "done":
            return job
        time.sleep(0.05)
    return mtkclient_tool.job_state(job_id)


class ModeRemovalTests(unittest.TestCase):
    def test_no_mtk_mode(self):
        self.assertNotIn("mtk", device_modes.MODES)
        with self.assertRaises(ValueError):
            device_modes.mode_command("mtk")

    def test_ui_has_no_mtk_mode_button(self):
        self.assertNotIn("modeAsk('mtk')", INDEX)
        self.assertNotIn("adb reboot edl (أول محاولة)", INDEX)

    def test_ui_starts_with_read_and_says_connect_after(self):
        card = INDEX[INDEX.index("MTK — BROM (MTKClient)"):]
        read_at = card.index("mtkRun('printgpt')")
        dump_at = card.index("mtkRun('rl')")
        self.assertLess(read_at, dump_at)
        self.assertIn("mtk-howto", card)
        self.assertIn("دوس", card[:read_at])
        self.assertIn("وصّل الكابل", card[:read_at])


class JobTests(unittest.TestCase):
    def _run_job(self, procs, command="printgpt", attempts=3):
        with mock.patch.object(mtkclient_tool, "TOOLS_DIR", _tool()), \
             mock.patch.object(mtkclient_tool, "status", return_value=READY), \
             mock.patch.object(mtkclient_tool, "DUMPS_DIR", Path(TMP) / "dumps"), \
             mock.patch.object(mtkclient_tool.subprocess, "Popen", side_effect=procs):
            job_id = mtkclient_tool.start(command, attempts=attempts, attempt_timeout=30)
            return _wait_done(job_id)

    def test_single_attempt_success_streams_output(self):
        job = self._run_job([FakeProc(["Status: Waiting for PreLoader VCOM\n",
                                       "GPT: 32 partitions\n"], returncode=0)])
        self.assertTrue(job["ok"])
        self.assertEqual(job["attempt"], 1)
        self.assertIn("Waiting for PreLoader VCOM", job["output"])
        self.assertIn("GPT: 32 partitions", job["output"])
        self.assertIn("محاولة 1 من 3", job["output"])

    def test_retries_after_failure_then_succeeds(self):
        procs = [FakeProc(["Couldn't connect to device, aborting.\n"], returncode=1),
                 FakeProc(["Successfully connected\n", "GPT ok\n"], returncode=0)]
        job = self._run_job(procs)
        self.assertTrue(job["ok"])
        self.assertEqual(job["attempt"], 2)
        self.assertIn("محاولة 2 من 3", job["output"])
        self.assertIn("بستنى ٣ ثواني", job["output"])

    def test_all_attempts_fail(self):
        procs = [FakeProc(["boom\n"], returncode=1) for _ in range(3)]
        job = self._run_job(procs)
        self.assertFalse(job["ok"])
        self.assertEqual(job["attempt"], 3)
        self.assertTrue(job["error"])

    def test_write_command_refused_before_any_process(self):
        with mock.patch.object(mtkclient_tool.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                mtkclient_tool.start("w")
        popen.assert_not_called()

    def test_not_ready_reports_tool_message(self):
        with mock.patch.object(mtkclient_tool, "status",
                               return_value={"ready": False, "message": "مكتبة ناقصة"}):
            job_id = mtkclient_tool.start("printgpt")
            job = _wait_done(job_id)
        self.assertFalse(job["ok"])
        self.assertIn("مكتبة ناقصة", job["error"])

    def test_rl_creates_dump_dir(self):
        job = self._run_job([FakeProc(["dumped\n"], returncode=0)], command="rl")
        self.assertTrue(job["ok"])
        self.assertTrue(job["dump_dir"])
        self.assertTrue(Path(job["dump_dir"]).is_dir())


class EndpointTests(unittest.TestCase):
    def test_start_and_progress_endpoints(self):
        with mock.patch.object(app.mtkclient_tool, "start", return_value="mtk-1") as starter:
            started = app.mtk_start({"command": "printgpt"})
        self.assertEqual(started["job_id"], "mtk-1")
        self.assertTrue(started["ok"])
        starter.assert_called_once()

    def test_bad_command_returns_error(self):
        with mock.patch.object(app.mtkclient_tool, "start",
                               side_effect=ValueError("أمر غير مسموح")):
            result = app.mtk_start({"command": "w"})
        self.assertFalse(result["ok"])
        self.assertIn("غير مسموح", result["error"])

    def test_progress_returns_job(self):
        with mock.patch.object(app.mtkclient_tool, "job_state",
                               return_value={"status": "running", "attempt": 2}):
            self.assertEqual(app.mtk_progress("mtk-1")["attempt"], 2)


class UiWiringTests(unittest.TestCase):
    def test_ui_polls_progress(self):
        self.assertIn("/api/mtk/progress?id=", INDEX)
        self.assertIn("setInterval(tick, 1500)", INDEX)
        self.assertIn("mtk-attempt", INDEX)
        self.assertIn("بستنى بورت الـPreloader", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.36.1")
        self.assertIn("v0.36.1", INDEX)


if __name__ == "__main__":
    unittest.main()
