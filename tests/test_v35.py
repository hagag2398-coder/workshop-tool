"""اختبارات v0.33: spd_dump (spreadtrum_flash) كأداة خارجية — قراءة بس.

القواعد اللي بنحرسها:
- مفيش كود منقول: الباينري الجاهز في tools/spreadtrum وبيتشغّل كعملية منفصلة.
- المسموح: r / read_part / read_parts. أي كتابة أو مسح مرفوضة برسالة عربية.
- FDL1 و FDL2 إلزاميين من tools/loaders، ومفيش أي تنزيل من النت.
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

TMP = tempfile.mkdtemp(prefix="workshop-test-v35-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import spd_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def _tool_folder(name="spd-tool"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "spd_dump.exe").write_bytes(b"MZ")
    return folder


def _loaders_folder(name="spd-loaders"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "fdl1-sign.bin").write_bytes(b"1")
    (folder / "fdl2-cboot.bin").write_bytes(b"2")
    (folder / "partition_list.txt").write_text("system\nboot\n", encoding="utf-8")
    return folder


class AllowListTests(unittest.TestCase):
    def test_only_three_read_commands(self):
        self.assertEqual(spd_tool.ALLOWED_READ, ("r", "read_part", "read_parts"))

    def test_every_write_command_is_refused(self):
        for bad in ("w", "write_part", "write_parts", "write_parts_a", "w_force",
                    "wof", "wov", "g_w_force", "e", "erase_part", "erase_all",
                    "repartition", "format", "unlock", ""):
            with self.assertRaises(ValueError, msg=bad) as ctx:
                spd_tool.build_commands(bad)
            self.assertIn("مقفول", str(ctx.exception))

    def test_command_shapes(self):
        self.assertEqual(spd_tool.build_commands("r", "boot"), ["r", "boot"])
        self.assertEqual(spd_tool.build_commands("r"), ["r", "all"])
        self.assertEqual(spd_tool.build_commands("read_part", "system", "0", "0x1000",
                                                 "", "/d"),
                         ["read_part", "system", "0", "0x1000",
                          str(Path("/d") / "system.bin")])
        self.assertEqual(spd_tool.build_commands("read_parts", list_file="/l.txt"),
                         ["read_parts", "/l.txt"])

    def test_bad_inputs_refused(self):
        for kwargs in ({"partition": "boot; rm -rf /"}, {"partition": "../etc"},
                       {"partition": "system", "size": "abc"},
                       {"partition": "system", "size": "0x10", "offset": "x"}):
            with self.assertRaises(ValueError):
                spd_tool.build_commands("read_part", dump_dir="/d", **kwargs)


class LoaderTests(unittest.TestCase):
    def test_roles_guessed_from_names(self):
        self.assertEqual(spd_tool.guess_role("fdl1-sign.bin"), "fdl1")
        self.assertEqual(spd_tool.guess_role("splloader.bin"), "fdl1")
        self.assertEqual(spd_tool.guess_role("fdl2-cboot.bin"), "fdl2")
        self.assertEqual(spd_tool.guess_role("random.bin"), "")

    def test_loader_must_be_inside_the_folder(self):
        folder = _loaders_folder("spd-safe")
        with mock.patch.object(spd_tool, "LOADERS_DIR", folder):
            self.assertTrue(spd_tool.loader_path("fdl1-sign.bin").endswith(".bin"))
            for bad in ("../../etc/passwd", "..", "", "sub/x.bin"):
                with self.assertRaises(ValueError):
                    spd_tool.loader_path(bad)

    def test_status_requires_binary_and_both_fdls(self):
        tool = _tool_folder("spd-status")
        loaders = _loaders_folder("spd-status-loaders")
        with mock.patch.object(spd_tool, "TOOLS_DIR", tool), \
             mock.patch.object(spd_tool, "LOADERS_DIR", loaders):
            info = spd_tool.status()
        self.assertTrue(info["ready"])
        self.assertEqual(info["fdl1"], ["fdl1-sign.bin"])
        self.assertEqual(info["fdl2"], ["fdl2-cboot.bin"])

    def test_missing_fdl_is_explained(self):
        tool = _tool_folder("spd-nofdl")
        empty = Path(TMP) / "spd-empty-loaders"
        empty.mkdir(exist_ok=True)
        (empty / "fdl1.bin").write_bytes(b"1")
        with mock.patch.object(spd_tool, "TOOLS_DIR", tool), \
             mock.patch.object(spd_tool, "LOADERS_DIR", empty):
            info = spd_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("FDL2", info["message"])

    def test_missing_binary_says_where_to_get_it(self):
        with mock.patch.object(spd_tool, "TOOLS_DIR", Path(TMP) / "no-spd"):
            info = spd_tool.status()
        self.assertFalse(info["ready"])
        self.assertIn("spd_dump", info["message"])
        self.assertIn("nightly.link", " ".join(info["steps"]))


class AddressTests(unittest.TestCase):
    def test_hex_addresses(self):
        for good in ("0x5500", "0x9efffe00", "0x0", "0xABC"):
            self.assertTrue(spd_tool.valid_addr(good), good)
        for bad in ("", "5500", "0x", "0xZZ", "0x12345678901234567"):
            self.assertFalse(spd_tool.valid_addr(bad), bad)

    def test_bad_address_blocks_the_run(self):
        with mock.patch.object(spd_tool, "TOOLS_DIR", _tool_folder("spd-addr")), \
             mock.patch.object(spd_tool, "LOADERS_DIR", _loaders_folder("spd-addr-l")), \
             mock.patch.object(spd_tool.subprocess, "run") as runner:
            result = spd_tool.run("r", fdl1="fdl1-sign.bin", fdl2="fdl2-cboot.bin",
                                  fdl1_addr="nope")
        self.assertFalse(result["ok"])
        self.assertIn("hex", result["error"])
        runner.assert_not_called()


class RunTests(unittest.TestCase):
    def _run(self, command="r", **kwargs):
        tool = _tool_folder("spd-run")
        loaders = _loaders_folder("spd-run-l")
        fake = mock.Mock(returncode=0, stdout="ok\n", stderr="")
        defaults = dict(fdl1="fdl1-sign.bin", fdl2="fdl2-cboot.bin", serial="R58M00000AB")
        defaults.update(kwargs)
        with mock.patch.object(spd_tool, "TOOLS_DIR", tool), \
             mock.patch.object(spd_tool, "LOADERS_DIR", loaders), \
             mock.patch.object(spd_tool, "DUMPS_DIR", Path(TMP) / "dumps"), \
             mock.patch.object(spd_tool.subprocess, "run", return_value=fake) as runner:
            got = spd_tool.run(command, **defaults)
        got["_cwd"] = str(tool)
        return got, runner

    def test_r_all_sends_both_fdls_then_reads(self):
        result, runner = self._run("r")
        self.assertTrue(result["ok"])
        argv = runner.call_args[0][0]
        self.assertTrue(argv[0].endswith("spd_dump.exe"))
        self.assertEqual(argv[1:3], ["--wait", "300"])
        self.assertEqual(argv[3], "fdl")
        self.assertIn("fdl1-sign.bin", argv[4])
        self.assertEqual(argv[5], "0x5500")
        self.assertEqual(argv[6], "fdl")
        self.assertIn("fdl2-cboot.bin", argv[7])
        self.assertEqual(argv[8], "0x9efffe00")
        self.assertEqual(argv[9], "exec")
        self.assertEqual(argv[10], "path")
        self.assertEqual(argv[11], result["dump_dir"])
        self.assertEqual(argv[12:], ["r", "all"])
        self.assertEqual(runner.call_args[1]["cwd"], result["_cwd"])

    def test_dump_folder_has_serial_and_date(self):
        result, _ = self._run("r")
        self.assertIn("R58M00000AB", result["dump_dir"])
        self.assertTrue(Path(result["dump_dir"]).is_dir())
        self.assertIn("spd", result["dump_dir"])

    def test_read_part_writes_into_dump_folder(self):
        result, runner = self._run("read_part", partition="system", size="0x1000")
        self.assertTrue(result["ok"])
        argv = runner.call_args[0][0]
        self.assertEqual(argv[12:16], ["read_part", "system", "0", "0x1000"])
        self.assertTrue(argv[16].endswith("system.bin"))
        self.assertTrue(argv[16].startswith(result["dump_dir"]))

    def test_write_command_never_runs(self):
        with mock.patch.object(spd_tool, "TOOLS_DIR", _tool_folder("spd-w")), \
             mock.patch.object(spd_tool, "LOADERS_DIR", _loaders_folder("spd-w-l")), \
             mock.patch.object(spd_tool.subprocess, "run") as runner:
            result = spd_tool.run("write_part", fdl1="fdl1-sign.bin", fdl2="fdl2-cboot.bin",
                                  partition="boot")
        self.assertFalse(result["ok"])
        self.assertIn("مقفول", result["error"])
        runner.assert_not_called()

    def test_missing_loader_never_runs(self):
        with mock.patch.object(spd_tool, "TOOLS_DIR", _tool_folder("spd-nl")), \
             mock.patch.object(spd_tool, "LOADERS_DIR", _loaders_folder("spd-nl-l")), \
             mock.patch.object(spd_tool.subprocess, "run") as runner:
            result = spd_tool.run("r", fdl1="", fdl2="fdl2-cboot.bin")
        self.assertFalse(result["ok"])
        self.assertIn("لودر", result["error"])
        runner.assert_not_called()

    def test_failure_reports_exit_and_output(self):
        tool = _tool_folder("spd-fail")
        loaders = _loaders_folder("spd-fail-l")
        fake = mock.Mock(returncode=2, stdout="", stderr="BROM connection failed")
        with mock.patch.object(spd_tool, "TOOLS_DIR", tool), \
             mock.patch.object(spd_tool, "LOADERS_DIR", loaders), \
             mock.patch.object(spd_tool, "DUMPS_DIR", Path(TMP) / "dumps2"), \
             mock.patch.object(spd_tool.subprocess, "run", return_value=fake):
            result = spd_tool.run("r", fdl1="fdl1-sign.bin", fdl2="fdl2-cboot.bin")
        self.assertFalse(result["ok"])
        self.assertEqual(result["returncode"], 2)
        self.assertIn("BROM connection failed", result["error"])

    def test_no_network_in_our_layer(self):
        code = (ROOT / "spd_tool.py").read_text(encoding="utf-8").lower()
        for bad in ("urllib", "urlopen", "socket", "requests.get", "http.client"):
            self.assertNotIn(bad, code)


class AppTests(unittest.TestCase):
    def test_run_is_logged(self):
        with mock.patch.object(app.spd_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "x",
                                             "dump_dir": "/tmp/d", "error": "", "seconds": 1.0}):
            result = app.spd_run({"command": "r", "fdl1": "fdl1-sign.bin",
                                  "fdl2": "fdl2-cboot.bin"})
        self.assertTrue(result["ok"])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = [e for e in entries if "spd-run" in json.dumps(e)]
        self.assertTrue(logged)
        self.assertIn("fdl1-sign.bin", json.dumps(logged[-1]))


class HttpRouteTests(unittest.TestCase):
    """الواجهة بتنادي /api/*/status بـGET — لازم ترد JSON مش 404."""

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

    def _get(self, path):
        import urllib.request
        req = urllib.request.Request(self.base + path, headers={"Host": "127.0.0.1"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_spd_status_is_get(self):
        code, body = self._get("/api/spd/status")
        self.assertEqual(code, 200)
        self.assertIn("ready", body)
        self.assertIn("steps", body)

    def test_edl_and_mtk_status_are_get(self):
        for path in ("/api/edl/status", "/api/mtk/status"):
            code, body = self._get(path)
            self.assertEqual(code, 200, path)
            self.assertIn("ready", body, path)

    def test_refusal_reason_is_the_command_not_the_missing_binary(self):
        with mock.patch.object(app.spd_tool, "status",
                               return_value={"binary": "", "message": "مفيش"}):
            result = app.spd_run({"command": "erase_all", "partition": "boot"})
        self.assertFalse(result["ok"])
        self.assertIn("مقفول", result["error"])


class UiTests(unittest.TestCase):
    def test_spd_card(self):
        self.assertIn("Spreadtrum / Unisoc — SPD (spd_dump)", INDEX)
        self.assertIn("spdRun('r')", INDEX)
        self.assertIn("spdRun('read_part')", INDEX)
        self.assertIn("spdRun('read_parts')", INDEX)
        self.assertIn('id="spd-fdl1"', INDEX)
        self.assertIn('id="spd-addr1"', INDEX)
        self.assertIn("/api/spd/status", INDEX)
        self.assertIn("/api/spd/run", INDEX)

    def test_ui_says_read_only(self):
        self.assertIn("قراءة بس", INDEX)
        self.assertIn("مقفولة", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.35.3")
        self.assertIn("v0.35.3", INDEX)


if __name__ == "__main__":
    unittest.main()
