"""اختبارات v0.32: edl (bkerler) كأداة خارجية — قراءة بس، واللودر إلزامي.

القواعد اللي بنحرسها:
- مفيش كود منقول: edl.py بيتشغّل كعملية منفصلة من tools/edl.
- المسموح: printgpt / gpt / r / rl. أي كتابة أو مسح مرفوضة برسالة واضحة.
- اللودر إلزامي من tools/loaders، ومفيش أي تنزيل تلقائي ولا اتصال شبكة.
- بايثون النظام الأول، والمدمج احتياطي مع بيان المكتبة الناقصة.
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v34-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import edl_tool  # noqa: E402
import python_env  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")
READY_PY = {"found": True, "argv": ["python"], "source": "بايثون النظام",
            "version": "3.11.9", "missing": [], "tried": [], "hint": ""}


def _tool_folder(name="edl-ok"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "edl.py").write_text("# edl\n", encoding="utf-8")
    return folder


def _loaders_folder(name="loaders-ok"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "prog_firehose_ddr.elf").write_bytes(b"x")
    return folder


class AllowListTests(unittest.TestCase):
    def test_only_four_read_commands(self):
        self.assertEqual(edl_tool.ALLOWED_READ, ("printgpt", "gpt", "r", "rl"))

    def test_every_write_command_is_refused_with_a_clear_message(self):
        for bad in ("w", "wf", "wl", "wo", "e", "es", "ess", "erase", "write",
                    "format", "unlock", "reset", "frp", "imei", "patch", ""):
            with self.assertRaises(ValueError, msg=bad) as ctx:
                edl_tool.read_command(bad, "/tmp/loader.elf")
            self.assertIn("مقفول", str(ctx.exception))

    def test_loader_is_mandatory(self):
        with self.assertRaises(ValueError) as ctx:
            edl_tool.read_command("printgpt", "")
        self.assertIn("لودر", str(ctx.exception))

    def test_command_shapes(self):
        self.assertEqual(edl_tool.read_command("printgpt", "/l.elf"),
                         ("printgpt", "--loader", "/l.elf"))
        self.assertEqual(edl_tool.read_command("gpt", "/l.elf"),
                         ("gpt", "--loader", "/l.elf"))
        self.assertEqual(edl_tool.read_command("rl", "/l.elf", "", "/out"),
                         ("rl", "/out", "--loader", "/l.elf"))
        self.assertEqual(edl_tool.read_command("r", "/l.elf", "boot", "/out/boot.bin"),
                         ("r", "boot", "/out/boot.bin", "--loader", "/l.elf"))

    def test_bad_partition_refused(self):
        for bad in ("boot; rm -rf /", "../etc", "", "a b"):
            with self.assertRaises(ValueError):
                edl_tool.read_command("r", "/l.elf", bad, "/out/x.bin")


class LoaderTests(unittest.TestCase):
    def test_loader_must_be_inside_the_folder(self):
        folder = _loaders_folder("loaders-safe")
        with mock.patch.object(edl_tool, "LOADERS_DIR", folder):
            self.assertTrue(edl_tool.loader_path("prog_firehose_ddr.elf").endswith(".elf"))
            for bad in ("../../etc/passwd", "..", "", "sub/file.elf"):
                with self.assertRaises(ValueError):
                    edl_tool.loader_path(bad)

    def test_missing_loader_refused(self):
        folder = _loaders_folder("loaders-empty")
        with mock.patch.object(edl_tool, "LOADERS_DIR", folder):
            with self.assertRaises(ValueError):
                edl_tool.loader_path("nope.elf")

    def test_status_lists_loaders(self):
        folder = _loaders_folder("loaders-list")
        (folder / "second.elf").write_bytes(b"y")
        with mock.patch.object(edl_tool, "TOOLS_DIR", _tool_folder("edl-list")), \
             mock.patch.object(edl_tool, "LOADERS_DIR", folder), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=READY_PY), \
             mock.patch.object(edl_tool.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}):
            info = edl_tool.status()
        self.assertTrue(info["ready"])
        self.assertEqual(info["loaders"], ["prog_firehose_ddr.elf", "second.elf"])

    def test_no_loader_means_not_ready(self):
        with mock.patch.object(edl_tool, "TOOLS_DIR", _tool_folder("edl-noloader")), \
             mock.patch.object(edl_tool, "LOADERS_DIR", Path(TMP) / "missing-loaders"), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=READY_PY), \
             mock.patch.object(edl_tool.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}):
            info = edl_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("لودر", info["message"])
        self.assertIn("البرنامج ما بينزّلش", info["message"])


class StatusTests(unittest.TestCase):
    def test_missing_folder_says_what_to_do(self):
        with mock.patch.object(edl_tool, "TOOLS_DIR", Path(TMP) / "nope-edl"):
            info = edl_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("tools/edl", info["message"])
        steps = " ".join(info["steps"])
        self.assertIn("github.com/bkerler/edl", steps)
        self.assertIn("UsbDk", steps)
        self.assertIn("UsbDkController -n", steps)

    def test_missing_python_modules_gives_the_pip_command(self):
        broken = {"found": False, "argv": ["python"], "source": "بايثون النظام",
                  "version": "3.11.9", "missing": ["usb", "docopt"],
                  "tried": [], "hint": "python -m pip install usb docopt"}
        with mock.patch.object(edl_tool, "TOOLS_DIR", _tool_folder("edl-py")), \
             mock.patch.object(edl_tool, "LOADERS_DIR", _loaders_folder("loaders-py")), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=broken):
            info = edl_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("usb", info["message"])
        self.assertIn("pip install", info["message"])

    def test_usbdk_warning_when_missing(self):
        with mock.patch.object(edl_tool, "TOOLS_DIR", _tool_folder("edl-usbdk")), \
             mock.patch.object(edl_tool, "LOADERS_DIR", _loaders_folder("loaders-usbdk")), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=READY_PY), \
             mock.patch.object(edl_tool.python_env, "usbdk_available",
                               return_value={"found": False, "path": "",
                                             "note": "UsbDk مش متسطّب — نزّله من daynix"}):
            info = edl_tool.status()
        self.assertTrue(info["ready"])
        self.assertIn("UsbDk", info["message"])


class PythonPickTests(unittest.TestCase):
    def test_system_python_wins_when_it_has_the_modules(self):
        calls = []

        def fake_probe(argv):
            calls.append(argv)
            return {"ok": True, "version": "3.11.9", "error": ""}

        def fake_check(argv, modules):
            return {"ok": argv == ["python"], "missing": [] if argv == ["python"] else ["usb"],
                    "error": ""}

        with mock.patch.object(python_env, "probe", side_effect=fake_probe), \
             mock.patch.object(python_env, "check_modules", side_effect=fake_check):
            picked = python_env.pick(("usb",))
        self.assertTrue(picked["found"])
        self.assertEqual(picked["argv"], ["python"])
        self.assertEqual(calls[0], ["python"])

    def test_falls_back_to_bundled_and_reports_missing(self):
        with mock.patch.object(python_env, "probe",
                               side_effect=lambda argv: {"ok": True, "version": "3.11.9",
                                                         "error": ""}), \
             mock.patch.object(python_env, "check_modules",
                               side_effect=lambda argv, modules: {"ok": False,
                                                                  "missing": ["usb"],
                                                                  "error": ""}):
            picked = python_env.pick(("usb",))
        self.assertFalse(picked["found"])
        self.assertIn("usb", picked["missing"])
        self.assertIn("pip install", picked["hint"])
        self.assertEqual(len(picked["tried"]), 3)


class RunTests(unittest.TestCase):
    def _run(self, command, loader="prog_firehose_ddr.elf", partition="", result=None):
        fake = result or mock.Mock(returncode=0, stdout="GPT: ok\n", stderr="")
        tool_dir = _tool_folder("edl-run")
        with mock.patch.object(edl_tool, "TOOLS_DIR", tool_dir), \
             mock.patch.object(edl_tool, "LOADERS_DIR", _loaders_folder("loaders-run")), \
             mock.patch.object(edl_tool, "DUMPS_DIR", Path(TMP) / "dumps"), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=READY_PY), \
             mock.patch.object(edl_tool.python_env, "usbdk_available",
                               return_value={"found": True, "path": "x", "note": ""}), \
             mock.patch.object(edl_tool.subprocess, "run", return_value=fake) as runner:
            got = edl_tool.run(command, loader=loader, partition=partition, serial="R58M00000AB")
        got["_cwd"] = str(tool_dir)
        return got, runner

    def test_printgpt_runs_as_separate_process_with_loader(self):
        result, runner = self._run("printgpt")
        self.assertTrue(result["ok"])
        argv = runner.call_args[0][0]
        self.assertEqual(argv[0], "python")
        self.assertTrue(argv[1].endswith("edl.py"))
        self.assertEqual(argv[2], "printgpt")
        self.assertIn("--loader", argv)
        self.assertIn("prog_firehose_ddr.elf", " ".join(argv))
        self.assertEqual(runner.call_args[1]["cwd"], result["_cwd"])

    def test_rl_writes_into_dumps_with_serial_and_date(self):
        result, runner = self._run("rl")
        self.assertTrue(result["ok"])
        self.assertIn("R58M00000AB", result["dump_dir"])
        self.assertTrue(Path(result["dump_dir"]).is_dir())
        argv = runner.call_args[0][0]
        self.assertEqual(argv[2], "rl")
        self.assertEqual(argv[3], result["dump_dir"])

    def test_write_command_never_runs(self):
        with mock.patch.object(edl_tool, "TOOLS_DIR", _tool_folder("edl-w")), \
             mock.patch.object(edl_tool, "LOADERS_DIR", _loaders_folder("loaders-w")), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=READY_PY), \
             mock.patch.object(edl_tool.subprocess, "run") as runner:
            result = edl_tool.run("wf", loader="prog_firehose_ddr.elf")
        self.assertFalse(result["ok"])
        self.assertIn("مقفول", result["error"])
        runner.assert_not_called()

    def test_no_loader_never_runs(self):
        with mock.patch.object(edl_tool, "TOOLS_DIR", _tool_folder("edl-nl")), \
             mock.patch.object(edl_tool, "LOADERS_DIR", _loaders_folder("loaders-nl")), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=READY_PY), \
             mock.patch.object(edl_tool.subprocess, "run") as runner:
            result = edl_tool.run("printgpt", loader="")
        self.assertFalse(result["ok"])
        self.assertIn("لودر", result["error"])
        runner.assert_not_called()

    def test_failure_reports_exit_and_output(self):
        fake = mock.Mock(returncode=1, stdout="", stderr="No firehose found")
        result, _ = self._run("printgpt", result=fake)
        self.assertFalse(result["ok"])
        self.assertEqual(result["returncode"], 1)
        self.assertIn("No firehose", result["error"])

    def test_no_network_anywhere(self):
        # مفيش أي كود شبكة في طبقتنا: لا urllib ولا socket ولا requests فعلية
        code = (ROOT / "edl_tool.py").read_text(encoding="utf-8").lower()
        for bad in ("urllib", "urlopen", "socket", "requests.get", "requests.post",
                    "http.client"):
            self.assertNotIn(bad, code)
        # واللودر لازم ييجي من الفولدر، مفيش أي مسار تنزيل
        self.assertNotIn("wget", code)
        self.assertNotIn("curl ", code)


class AppTests(unittest.TestCase):
    def test_every_run_is_logged(self):
        with mock.patch.object(app.edl_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "x",
                                             "dump_dir": "/tmp/d", "error": "",
                                             "python": "بايثون النظام", "seconds": 1.0}):
            result = app.edl_run("printgpt", "prog_firehose_ddr.elf")
        self.assertTrue(result["ok"])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = [e for e in entries if "edl-run" in json.dumps(e)]
        self.assertTrue(logged)
        text = json.dumps(logged[-1])
        self.assertIn("printgpt", text)
        self.assertIn("prog_firehose_ddr.elf", text)


class UiTests(unittest.TestCase):
    def test_edl_card(self):
        self.assertIn("Qualcomm — EDL (edl)", INDEX)
        self.assertIn("edlRun('printgpt')", INDEX)
        self.assertIn("edlRun('rl')", INDEX)
        self.assertIn('id="edl-loader"', INDEX)
        self.assertIn("افتح مجلد اللودرات", INDEX)
        self.assertIn("/api/edl/status", INDEX)
        self.assertIn("/api/edl/run", INDEX)

    def test_ui_says_read_only_and_loader_required(self):
        self.assertIn("قراءة بس", INDEX)
        self.assertIn("اللودر", INDEX)
        self.assertIn("ما بينزّلش", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.36.1")
        self.assertIn("v0.36.1", INDEX)


if __name__ == "__main__":
    unittest.main()
