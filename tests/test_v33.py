"""اختبارات v0.31: MTKClient كأداة خارجية — قراءة بس.

القواعد اللي بنحرسها:
- MTKClient بيتشغّل كعملية منفصلة، مش كود جوه برنامجنا (رخصته GPL-3.0).
- أوامر مسموحة: printgpt و rl بس. أي أمر تاني بيترفض.
- مفيش أي كتابة أو مسح أو فك بوتلودر.
- الـdump بيتحفظ في dumps/mtk/<السيريال>-<التاريخ>.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v33-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import mtkclient_tool as mtk  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


class StatusTests(unittest.TestCase):
    def test_missing_folder_says_what_to_do(self):
        with mock.patch.object(mtk, "TOOLS_DIR", Path(TMP) / "nope"):
            info = mtk.status()
        self.assertFalse(info["ready"])
        self.assertIn("tools/mtkclient", info["message"])
        self.assertTrue(info["steps"])
        self.assertIn("github.com/bkerler/mtkclient", " ".join(info["steps"]))
        self.assertIn("UsbDk", " ".join(info["steps"]))
        self.assertNotIn("Zadig", " ".join(info["steps"]))

    def test_folder_without_entry(self):
        folder = Path(TMP) / "empty-mtk"
        folder.mkdir(exist_ok=True)
        with mock.patch.object(mtk, "TOOLS_DIR", folder):
            info = mtk.status()
        self.assertFalse(info["ready"])
        self.assertIn("mtk.py", info["message"])

    def test_ready_when_entry_exists(self):
        folder = Path(TMP) / "mtk-ok"
        folder.mkdir(exist_ok=True)
        (folder / "mtk.py").write_text("# mtkclient\n", encoding="utf-8")
        ready_python = {"found": True, "argv": ["python"], "source": "بايثون النظام",
                        "version": "3.11.9", "missing": [], "tried": [], "hint": ""}
        with mock.patch.object(mtk, "TOOLS_DIR", folder), \
             mock.patch.object(mtk.python_env, "pick", return_value=ready_python), \
             mock.patch.object(mtk.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}):
            info = mtk.status()
        self.assertTrue(info["ready"])
        self.assertTrue(info["entry"].endswith("mtk.py"))
        self.assertEqual(info["allowed"], ["printgpt", "rl", "r"])


class CommandGuardTests(unittest.TestCase):
    def test_only_printgpt_and_rl(self):
        self.assertEqual(mtk.read_command("printgpt"), ("printgpt",))
        self.assertEqual(mtk.read_command("rl", "/tmp/d"), ("rl", "/tmp/d"))

    def test_every_write_command_is_refused(self):
        for bad in ("w", "wl", "wf", "e", "erase", "format", "payload", "da", "unlock",
                    "lock", "crash", "reset", "frp", "seccfg", "printgpt; rm -rf /", ""):
            with self.assertRaises(ValueError, msg=bad):
                mtk.read_command(bad)

    def test_rl_needs_a_folder(self):
        with self.assertRaises(ValueError):
            mtk.read_command("rl", "")

    def test_extra_guard_blocks_forbidden_words(self):
        with self.assertRaises(ValueError):
            mtk._guard(("rl", "/tmp/write"))
        self.assertEqual(mtk._guard(("printgpt",)), ("printgpt",))

    def test_allowed_list_is_short(self):
        # v0.36.1: اتضاف `r <partition> <outfile>` — قراءة بس برضه
        self.assertEqual(mtk.ALLOWED_READ, ("printgpt", "rl", "r"))


class DumpDirTests(unittest.TestCase):
    def test_dump_folder_has_serial_and_date(self):
        from datetime import datetime
        path = mtk.dump_dir_for("R58M00000AB", datetime(2026, 12, 30, 15, 4, 5))
        self.assertIn("R58M00000AB", str(path))
        self.assertIn("20261230-150405", str(path))
        self.assertEqual(path.parent.name, "mtk")

    def test_unknown_serial(self):
        path = mtk.dump_dir_for("")
        self.assertIn("unknown", str(path))

    def test_serial_is_cleaned(self):
        path = mtk.dump_dir_for("../../etc/passwd")
        self.assertNotIn("..", str(path))
        self.assertNotIn("/etc/", str(path))


class RunTests(unittest.TestCase):
    def _fake_tool(self):
        folder = Path(TMP) / "mtk-run"
        folder.mkdir(exist_ok=True)
        (folder / "mtk.py").write_text("# mtkclient\n", encoding="utf-8")
        return folder

    def _ready_python(self):
        return {"found": True, "argv": ["python"], "source": "بايثون النظام",
                "version": "3.11.9", "missing": [], "tried": [], "hint": ""}

    def test_printgpt_runs_as_separate_process(self):
        folder = self._fake_tool()
        fake = mock.Mock(returncode=0, stdout="GPT table:\n0x0 boot\n", stderr="")
        with mock.patch.object(mtk, "TOOLS_DIR", folder), \
             mock.patch.object(mtk.python_env, "pick", return_value=self._ready_python()), \
             mock.patch.object(mtk.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}), \
             mock.patch.object(mtk, "DUMPS_DIR", Path(TMP) / "dumps"), \
             mock.patch.object(mtk.subprocess, "run", return_value=fake) as runner:
            result = mtk.run("printgpt")
        self.assertTrue(result["ok"])
        self.assertIn("GPT table", result["output"])
        argv = runner.call_args[0][0]
        self.assertTrue(argv[0])                            # عملية منفصلة ببايثون
        self.assertTrue(argv[1].endswith("mtk.py"))
        self.assertEqual(argv[2:], ["printgpt"])
        self.assertEqual(runner.call_args[1]["cwd"], str(folder))

    def test_rl_makes_a_dump_folder(self):
        folder = self._fake_tool()
        fake = mock.Mock(returncode=0, stdout="dumped", stderr="")
        dumps = Path(TMP) / "dumps"
        with mock.patch.object(mtk, "TOOLS_DIR", folder), \
             mock.patch.object(mtk.python_env, "pick", return_value=self._ready_python()), \
             mock.patch.object(mtk.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}), \
             mock.patch.object(mtk, "DUMPS_DIR", dumps), \
             mock.patch.object(mtk.subprocess, "run", return_value=fake) as runner:
            result = mtk.run("rl", serial="R58M00000AB")
        self.assertTrue(result["ok"])
        self.assertTrue(result["dump_dir"])
        self.assertTrue(Path(result["dump_dir"]).is_dir())
        self.assertIn("R58M00000AB", result["dump_dir"])
        argv = runner.call_args[0][0]
        self.assertEqual(argv[2], "rl")
        self.assertEqual(argv[3], result["dump_dir"])

    def test_write_command_never_runs(self):
        folder = self._fake_tool()
        with mock.patch.object(mtk, "TOOLS_DIR", folder), \
             mock.patch.object(mtk.python_env, "pick", return_value=self._ready_python()), \
             mock.patch.object(mtk.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}), \
             mock.patch.object(mtk.subprocess, "run") as runner:
            result = mtk.run("wl")
        self.assertFalse(result["ok"])
        self.assertIn("غير مسموح", result["error"])
        runner.assert_not_called()

    def test_not_ready_gives_reason_not_a_crash(self):
        with mock.patch.object(mtk, "TOOLS_DIR", Path(TMP) / "missing-again"):
            result = mtk.run("printgpt")
        self.assertFalse(result["ok"])
        self.assertIn("tools/mtkclient", result["error"])

    def test_failure_reports_exit_code_and_output(self):
        folder = self._fake_tool()
        fake = mock.Mock(returncode=1, stdout="", stderr="Device not found")
        with mock.patch.object(mtk, "TOOLS_DIR", folder), \
             mock.patch.object(mtk.python_env, "pick", return_value=self._ready_python()), \
             mock.patch.object(mtk.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}), \
             mock.patch.object(mtk, "DUMPS_DIR", Path(TMP) / "dumps2"), \
             mock.patch.object(mtk.subprocess, "run", return_value=fake):
            result = mtk.run("printgpt")
        self.assertFalse(result["ok"])
        self.assertEqual(result["returncode"], 1)
        self.assertIn("Device not found", result["error"])


class AppLogTests(unittest.TestCase):
    def test_every_run_is_logged(self):
        with mock.patch.object(app.mtkclient_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "x",
                                             "dump_dir": "/tmp/d", "error": "", "seconds": 1.0}):
            result = app.mtk_run("printgpt")
        self.assertTrue(result["ok"])
        import json
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = [e for e in entries if "mtk-run" in json.dumps(e)]
        self.assertTrue(logged)
        self.assertIn("printgpt", json.dumps(logged[-1]))


class UiTests(unittest.TestCase):
    def test_mtk_card_and_buttons(self):
        self.assertIn("MTK — BROM (MTKClient)", INDEX)
        self.assertIn("mtkRun('printgpt')", INDEX)
        self.assertIn("mtkRun('rl')", INDEX)
        self.assertIn("mtkOpenFolder()", INDEX)
        self.assertIn("افتح مجلد الأدوات", INDEX)
        self.assertIn("/api/mtk/status", INDEX)
        self.assertIn("/api/mtk/run", INDEX)

    def test_ui_says_read_only(self):
        self.assertIn("قراءة بس", INDEX)
        self.assertIn("مفيش أي كتابة أو مسح أو فك بوتلودر", INDEX)

    def test_version(self):
        parts = tuple(int(x) for x in app.VERSION.split("."))
        self.assertGreaterEqual(parts, (0, 31, 0))
        self.assertIn("MTKClient", INDEX)


if __name__ == "__main__":
    unittest.main()
