"""اختبارات v0.34: samloader (samloader-rs) كأداة خارجية — قراءة بس.

القواعد اللي بنحرسها:
- مفيش كود منقول: الباينري الجاهز في tools/samloader وبيتشغّل كعملية منفصلة.
- المسموح: detect / dump-pit / print-pit / verify-md5.
- الممنوع: download / check-update (نت)، flash (كتابة)، reboot-download، fix-usb.
- ملفات الفيرموير من data/firmware بس، والسيريال بيتقنّع في العرض.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v36-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import samloader_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def _tool_folder(name="sl-tool"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "samloader.exe").write_bytes(b"MZ")
    return folder


def _firmware_folder(name="sl-fw"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "AP_V1.tar.md5").write_bytes(b"md5")
    (folder / "BL_V1.tar.md5").write_bytes(b"md5")
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    return folder


class AllowListTests(unittest.TestCase):
    def test_allowed_read_commands(self):
        self.assertEqual(samloader_tool.ALLOWED,
                         ("detect", "dump-pit", "print-pit", "verify-md5"))

    def test_network_and_write_commands_refused(self):
        for bad in ("download", "check-update", "flash", "reboot-download", "fix-usb",
                    "erase", "help", ""):
            with self.assertRaises(ValueError, msg=bad) as ctx:
                samloader_tool.build_commands(bad)
            self.assertIn("مقفول", str(ctx.exception))

    def test_command_shapes(self):
        self.assertEqual(samloader_tool.build_commands("detect"), ["detect", "--json"])
        self.assertEqual(samloader_tool.build_commands("dump-pit", output="/d/pit.bin"),
                         ["dump-pit", "--output", "/d/pit.bin"])
        self.assertEqual(samloader_tool.build_commands("print-pit"), ["print-pit"])
        self.assertEqual(samloader_tool.build_commands("print-pit", pit_file="/d/pit.bin"),
                         ["print-pit", "--file", "/d/pit.bin"])
        self.assertEqual(samloader_tool.build_commands("verify-md5", files=["/f/a.tar.md5"]),
                         ["verify-md5", "/f/a.tar.md5"])

    def test_missing_inputs_refused(self):
        for kwargs in ({"command": "verify-md5"}, {"command": "dump-pit"},
                       {"command": "verify-md5", "files": []}):
            with self.assertRaises(ValueError):
                samloader_tool.build_commands(**kwargs)


class FileSafetyTests(unittest.TestCase):
    def test_only_tar_md5_from_firmware_folder(self):
        folder = _firmware_folder("sl-safe")
        self.assertTrue(samloader_tool.safe_path(folder, "AP_V1.tar.md5",
                                                 (".tar.md5",)).endswith("AP_V1.tar.md5"))
        for bad in ("notes.txt", "../x.tar.md5", "", "AP_V1.tar.md5/../../y"):
            with self.assertRaises(ValueError):
                samloader_tool.safe_path(folder, bad, (".tar.md5",))

    def test_lists(self):
        folder = _firmware_folder("sl-list")
        with mock.patch.object(samloader_tool, "FIRMWARE_DIR", folder):
            self.assertEqual(samloader_tool.firmware_files(),
                             ["AP_V1.tar.md5", "BL_V1.tar.md5"])

    def test_serial_is_masked(self):
        self.assertEqual(samloader_tool.mask_serial("R58M00000AB"), "R58M*******")
        self.assertEqual(samloader_tool.mask_serial("AB"), "**")
        self.assertEqual(samloader_tool.mask_serial(""), "")


class StatusTests(unittest.TestCase):
    def test_status_without_binary(self):
        with mock.patch.object(samloader_tool, "TOOLS_DIR", Path(TMP) / "nope"):
            info = samloader_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("samloader", info["message"])
        self.assertIn("github.com/topjohnwu/samloader-rs", " ".join(info["steps"]))

    def test_status_creates_folders(self):
        base = Path(TMP) / "sl-mkdir"
        with mock.patch.object(samloader_tool, "TOOLS_DIR", Path(TMP) / "nope-sl"), \
             mock.patch.object(samloader_tool, "FIRMWARE_DIR", base / "firmware"), \
             mock.patch.object(samloader_tool, "PIT_DIR", base / "pit"):
            info = samloader_tool.status()
        self.assertTrue((base / "firmware").is_dir())
        self.assertTrue((base / "pit").is_dir())
        self.assertEqual(info["firmware"], [])

    def test_status_ready(self):
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool_folder("sl-ready")):
            info = samloader_tool.status()
        self.assertTrue(info["ready"])


class RunTests(unittest.TestCase):
    def _run(self, command="detect", **kwargs):
        tool = _tool_folder("sl-run")
        fake = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(samloader_tool, "TOOLS_DIR", tool), \
             mock.patch.object(samloader_tool, "PIT_DIR", Path(TMP) / "dumps" / "pit"), \
             mock.patch.object(samloader_tool, "FIRMWARE_DIR", _firmware_folder("sl-run-fw")), \
             mock.patch.object(samloader_tool.subprocess, "run", return_value=fake) as runner:
            got = samloader_tool.run(command, serial="R58M00000AB", **kwargs)
        return got, runner

    def test_detect_parses_and_masks_serial(self):
        tool = _tool_folder("sl-detect")
        fake = mock.Mock(returncode=0,
                         stdout='{"modelName":"SM-S931B","serialNumber":"R58M00000AB"}\n',
                         stderr="")
        with mock.patch.object(samloader_tool, "TOOLS_DIR", tool), \
             mock.patch.object(samloader_tool.subprocess, "run", return_value=fake) as runner:
            result = samloader_tool.run("detect")
        self.assertTrue(result["ok"])
        self.assertEqual(result["device"]["model"], "SM-S931B")
        self.assertEqual(result["device"]["serial"], "R58M*******")
        self.assertNotIn("R58M00000AB", json.dumps(result))
        self.assertEqual(runner.call_args[0][0][1:], ["detect", "--json"])

    def test_dump_pit_writes_inside_program_folder(self):
        result, runner = self._run("dump-pit")
        self.assertTrue(result["ok"])
        self.assertTrue(result["dump_file"].endswith("pit.bin"))
        self.assertIn("R58M00000AB", result["dump_file"])
        self.assertTrue(Path(result["dump_file"]).parent.is_dir())
        argv = runner.call_args[0][0]
        self.assertEqual(argv[1:3], ["dump-pit", "--output"])
        self.assertEqual(argv[3], result["dump_file"])

    def test_saved_pit_appears_in_list(self):
        pit_dir = Path(TMP) / "dumps" / "pit-nested"
        (pit_dir / "R58M00000AB-20261230-101010").mkdir(parents=True, exist_ok=True)
        (pit_dir / "R58M00000AB-20261230-101010" / "pit.bin").write_bytes(b"PIT")
        with mock.patch.object(samloader_tool, "PIT_DIR", pit_dir):
            names = samloader_tool.pit_files()
        self.assertEqual(names, ["R58M00000AB-20261230-101010/pit.bin"])

    def test_nested_pit_path_is_accepted(self):
        pit_dir = Path(TMP) / "dumps" / "pit-nested2"
        (pit_dir / "run-1").mkdir(parents=True, exist_ok=True)
        (pit_dir / "run-1" / "pit.bin").write_bytes(b"PIT")
        self.assertTrue(samloader_tool.safe_path(pit_dir, "run-1/pit.bin",
                                                 (".pit", ".bin")).endswith("pit.bin"))
        for bad in ("run-1/../../etc/passwd", "/etc/passwd", "run-1/pit.bin/../x.bin"):
            with self.assertRaises(ValueError):
                samloader_tool.safe_path(pit_dir, bad, (".pit", ".bin"))

    def test_print_pit_with_saved_file(self):
        pit_dir = Path(TMP) / "dumps" / "pit"
        pit_dir.mkdir(parents=True, exist_ok=True)
        (pit_dir / "pit.bin").write_bytes(b"PIT")
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool_folder("sl-pp")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout="ok", stderr="")) as runner:
            result = samloader_tool.run("print-pit", pit_file="pit.bin")
        self.assertTrue(result["ok"])
        self.assertEqual(runner.call_args[0][0][1:], ["print-pit", "--file",
                                                       str(pit_dir / "pit.bin")])

    def test_verify_md5_uses_firmware_files(self):
        result, runner = self._run("verify-md5", files=["AP_V1.tar.md5"])
        self.assertTrue(result["ok"])
        argv = runner.call_args[0][0]
        self.assertEqual(argv[1], "verify-md5")
        self.assertTrue(argv[2].endswith("AP_V1.tar.md5"))

    def test_write_command_never_runs(self):
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool_folder("sl-w")), \
             mock.patch.object(samloader_tool.subprocess, "run") as runner:
            result = samloader_tool.run("flash", files=["AP_V1.tar.md5"])
        self.assertFalse(result["ok"])
        self.assertIn("مقفول", result["error"])
        runner.assert_not_called()

    def test_download_never_runs(self):
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool_folder("sl-d")), \
             mock.patch.object(samloader_tool.subprocess, "run") as runner:
            result = samloader_tool.run("download")
        self.assertFalse(result["ok"])
        self.assertIn("مقفول", result["error"])
        runner.assert_not_called()

    def test_failure_reports_output(self):
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool_folder("sl-f")), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=1, stdout="",
                                                      stderr="Failed to detect device")):
            result = samloader_tool.run("detect")
        self.assertFalse(result["ok"])
        self.assertEqual(result["returncode"], 1)
        self.assertIn("Failed to detect device", result["error"])

    def test_no_network_in_our_layer(self):
        code = (ROOT / "samloader_tool.py").read_text(encoding="utf-8").lower()
        for bad in ("urllib", "urlopen", "socket", "requests.get", "http.client"):
            self.assertNotIn(bad, code)


class AppTests(unittest.TestCase):
    def test_run_is_logged_without_full_serial(self):
        with mock.patch.object(app.samloader_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "x",
                                             "dump_file": "/tmp/pit.bin", "error": "",
                                             "device": {"model": "SM-S931B",
                                                        "serial": "R58M*******"},
                                             "seconds": 1.0}):
            result = app.samloader_run({"command": "detect"})
        self.assertTrue(result["ok"])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = [e for e in entries if "samloader-run" in json.dumps(e)]
        self.assertTrue(logged)
        self.assertNotIn("R58M00000AB", json.dumps(logged[-1]))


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
        req = urllib.request.Request(self.base + "/api/samloader/status",
                                     headers={"Host": "127.0.0.1"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(resp.status, 200)
        self.assertIn("ready", body)
        self.assertIn("firmware", body)


class UiTests(unittest.TestCase):
    def test_samloader_card(self):
        self.assertIn("samloader (سامسونج) — قراءة بس", INDEX)
        self.assertIn("slRun('detect')", INDEX)
        self.assertIn("slRun('dump-pit')", INDEX)
        self.assertIn("slRun('print-pit')", INDEX)
        self.assertIn("slRun('verify-md5')", INDEX)
        self.assertIn("/api/samloader/status", INDEX)
        self.assertIn("/api/samloader/run", INDEX)

    def test_ui_says_read_only(self):
        self.assertIn("قراءة بس", INDEX)
        self.assertIn("مقفولين", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.35.1")
        self.assertIn("v0.35.1", INDEX)


if __name__ == "__main__":
    unittest.main()
