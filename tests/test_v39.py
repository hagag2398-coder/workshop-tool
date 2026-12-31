"""اختبارات v0.35.2: خيار «سيب الجهاز في وضع Download» (--no-reboot).

الافتراضي مقفول (نفس السلوك القديم: الجهاز يرجع لوضع Normal)، ولما يتشيّك بنبعت
--no-reboot لأوامر الجلسة بس (dump-pit / print-pit)، وسطر التنبيه بيتغير.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v39-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import samloader_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def _tool(name="sl-tool"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "samloader.exe").write_bytes(b"MZ")
    return folder


class BuildCommandTests(unittest.TestCase):
    def test_default_has_no_flag(self):
        self.assertEqual(samloader_tool.build_commands("dump-pit", output="/d/pit.bin"),
                         ["dump-pit", "--output", "/d/pit.bin"])
        self.assertEqual(samloader_tool.build_commands("print-pit"), ["print-pit"])

    def test_flag_added_for_session_commands(self):
        self.assertEqual(samloader_tool.build_commands("dump-pit", output="/d/pit.bin",
                                                       no_reboot=True),
                         ["dump-pit", "--output", "/d/pit.bin", "--no-reboot"])
        self.assertEqual(samloader_tool.build_commands("print-pit", no_reboot=True),
                         ["print-pit", "--no-reboot"])
        self.assertEqual(samloader_tool.build_commands("print-pit", pit_file="/d/p.bin",
                                                       no_reboot=True),
                         ["print-pit", "--file", "/d/p.bin", "--no-reboot"])

    def test_flag_not_added_where_it_does_not_apply(self):
        self.assertEqual(samloader_tool.build_commands("detect", no_reboot=True),
                         ["detect", "--json"])
        self.assertEqual(samloader_tool.build_commands("verify-md5", files=["/f/a.tar.md5"],
                                                       no_reboot=True),
                         ["verify-md5", "/f/a.tar.md5"])


class RunTests(unittest.TestCase):
    def _run(self, no_reboot, stdout="done", serial="R58M00000AB"):
        pit_dir = Path(TMP) / ("pit-nr-" + str(no_reboot))
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-nr")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout=stdout,
                                                      stderr="")) as runner, \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            got = samloader_tool.run("dump-pit", serial=serial, no_reboot=no_reboot)
        return got, runner

    def test_flag_reaches_the_process(self):
        result, runner = self._run(True)
        self.assertTrue(result["ok"])
        self.assertIn("--no-reboot", runner.call_args[0][0])
        self.assertTrue(result["no_reboot"])

    def test_default_run_has_no_flag(self):
        result, runner = self._run(False)
        self.assertNotIn("--no-reboot", runner.call_args[0][0])
        self.assertFalse(result["no_reboot"])

    def test_note_changes(self):
        keep, _ = self._run(True)
        back, _ = self._run(False)
        self.assertIn("وضع Download", keep["reboot_note"])
        self.assertIn("هيفضل", keep["reboot_note"])
        self.assertIn("Rebooting device", back["reboot_note"])

    def test_rebooted_flag_respects_no_reboot(self):
        keep, _ = self._run(True, stdout="Rebooting device...")
        back, _ = self._run(False, stdout="Rebooting device...")
        self.assertFalse(keep["rebooted"])
        self.assertTrue(back["rebooted"])


class AppTests(unittest.TestCase):
    def test_payload_flag_is_passed(self):
        with mock.patch.object(app.samloader_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "",
                                             "error": "", "dump_file": "", "seconds": 0.0}) as runner:
            app.samloader_run({"command": "dump-pit", "no_reboot": True})
        self.assertTrue(runner.call_args[1]["no_reboot"])

    def test_payload_default_is_false(self):
        with mock.patch.object(app.samloader_tool, "run",
                               return_value={"ok": True, "returncode": 0, "output": "",
                                             "error": "", "dump_file": "", "seconds": 0.0}) as runner:
            app.samloader_run({"command": "dump-pit"})
        self.assertFalse(runner.call_args[1]["no_reboot"])


class UiTests(unittest.TestCase):
    def test_checkbox_exists_and_defaults_unchecked(self):
        self.assertIn('id="sl-noreboot"', INDEX)
        self.assertIn("سيب الجهاز في وضع Download", INDEX)
        self.assertNotIn('id="sl-noreboot" checked', INDEX)

    def test_note_switches(self):
        self.assertIn("slRebootNote()", INDEX)
        self.assertIn("SL_KEEP_NOTE", INDEX)
        self.assertIn("note.className = keep ? 'note' : 'warnbar'", INDEX)

    def test_body_sends_the_flag(self):
        self.assertIn("no_reboot: !!($('sl-noreboot') || {}).checked", INDEX)

    def test_result_line_mentions_kept_download(self):
        self.assertIn("الجهاز هيفضل في وضع Download (--no-reboot)", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.36.1")
        self.assertIn("v0.36.1", INDEX)


if __name__ == "__main__":
    unittest.main()
