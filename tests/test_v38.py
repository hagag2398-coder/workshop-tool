"""اختبارات v0.35.1: اسم مجلد الـPIT بالسيريال + وقت محلي + مسار عرض مختصر.

العيبين اللي اتكشفوا في تجربة الفني على جهاز حقيقي (SM-J610F):
1. المجلد كان اسمه `unknown-<تاريخ>` لأن السيريال مكانش معروف وقت الـdump.
2. الوقت في الاسم كان UTC مش توقيت الجهاز.
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v38-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import local_time  # noqa: E402
import samloader_tool  # noqa: E402
import spd_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

DETECT_OUT = '{"modelName":"SM-J610F","serialNumber":"R58M00000AB"}\n'


def _tool(name="sl-tool"):
    folder = Path(TMP) / name
    folder.mkdir(exist_ok=True)
    (folder / "samloader.exe").write_bytes(b"MZ")
    return folder


def _patched(tool_name, pit_dir, runner, **extra):
    """كونتكست مانجرز للتشغيل المعزول."""
    stack = [
        mock.patch.object(samloader_tool, "TOOLS_DIR", _tool(tool_name)),
        mock.patch.object(samloader_tool, "PIT_DIR", pit_dir),
        mock.patch.object(samloader_tool.subprocess, "run", **runner),
        mock.patch.object(samloader_tool, "_LAST_SERIAL", ""),
    ]
    return stack


class LocalTimeTests(unittest.TestCase):
    def test_stamp_format(self):
        self.assertEqual(local_time.stamp(datetime(2026, 1, 2, 3, 4, 5)), "20260102-030405")

    def test_tz_env_is_restored(self):
        old = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        try:
            local_time.now()
            self.assertEqual(os.environ.get("TZ"), "UTC")
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old

    def test_now_returns_a_plausible_datetime(self):
        got = local_time.now()
        self.assertIsInstance(got, datetime)
        self.assertGreaterEqual(got.year, 2024)
        self.assertNotIn("1970", got.strftime("%Y"))


class SerialInFolderTests(unittest.TestCase):
    def test_detect_serial_used_by_next_dump(self):
        pit_dir = Path(TMP) / "pit-a"
        outputs = [mock.Mock(returncode=0, stdout=DETECT_OUT, stderr=""),
                   mock.Mock(returncode=0, stdout="done", stderr="")]
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-a")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run", side_effect=outputs), \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            detect = samloader_tool.run("detect")
            self.assertTrue(detect["ok"])
            dump = samloader_tool.run("dump-pit", serial="")
        self.assertTrue(dump["ok"])
        self.assertIn("R58M00000AB", dump["dump_file"])
        self.assertNotIn("unknown", dump["dump_file"])

    def test_dump_auto_detects_when_no_serial_known(self):
        pit_dir = Path(TMP) / "pit-b"
        outputs = [mock.Mock(returncode=0, stdout=DETECT_OUT, stderr=""),
                   mock.Mock(returncode=0, stdout="done", stderr="")]
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-b")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run", side_effect=outputs) as runner, \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            dump = samloader_tool.run("dump-pit", serial="")
        self.assertTrue(dump["ok"])
        self.assertTrue(dump.get("auto_detect"))
        self.assertIn("R58M00000AB", dump["dump_file"])
        first = runner.call_args_list[0][0][0]
        self.assertEqual(first[1:], ["detect", "--json"])

    def test_explicit_serial_wins(self):
        pit_dir = Path(TMP) / "pit-c"
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-c")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout="ok", stderr="")) as runner, \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            dump = samloader_tool.run("dump-pit", serial="R58MZZZ9999")
        self.assertIn("R58MZZZ9999", dump["dump_file"])
        self.assertEqual(len(runner.call_args_list), 1)  # مفيش detect زيادة

    def test_folder_uses_local_time(self):
        pit_dir = Path(TMP) / "pit-d"
        fixed = datetime(2026, 7, 4, 21, 15, 30)
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-d")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout="ok", stderr="")), \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""), \
             mock.patch.object(samloader_tool.local_time, "now", return_value=fixed):
            dump = samloader_tool.run("dump-pit", serial="R58M00000AB")
        self.assertIn("20260704-211530", dump["dump_file"])


class DisplayPathTests(unittest.TestCase):
    def test_display_is_relative_and_masked(self):
        full = str(ROOT / "data" / "dumps" / "pit" / "R58M00000AB-20261230-153000" / "pit.bin")
        shown = samloader_tool.display_path(full)
        self.assertNotIn("R58M00000AB", shown)
        self.assertIn("R58M*******", shown)
        self.assertIn("pit.bin", shown)
        self.assertNotIn(TMP, shown)

    def test_dump_returns_display_path(self):
        pit_dir = Path(TMP) / "pit-e"
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-e")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout="ok", stderr="")), \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            dump = samloader_tool.run("dump-pit", serial="R58M00000AB")
        self.assertTrue(dump["dump_display"])
        self.assertNotIn("R58M00000AB", dump["dump_display"])
        self.assertIn("pit.bin", dump["dump_display"])

    def test_outside_base_keeps_folder_and_file(self):
        shown = samloader_tool.display_path("/var/tmp/x/R58M00000AB-20261230-153000/pit.bin")
        self.assertIn("R58M*******-20261230-153000", shown)
        self.assertIn("pit.bin", shown)
        self.assertNotIn("/var/tmp", shown)

    def test_mask_path_serials_only_touches_serial_segments(self):
        text = "data/dumps/pit/R58M00000AB-20261230-153000/pit.bin"
        self.assertEqual(samloader_tool.mask_path_serials(text),
                         "data/dumps/pit/R58M*******-20261230-153000/pit.bin")


class OtherToolsUseLocalTimeTests(unittest.TestCase):
    def test_spd_dump_dir_uses_local_time(self):
        fixed = datetime(2026, 7, 4, 21, 15, 30)
        with mock.patch.object(spd_tool.local_time, "now", return_value=fixed):
            folder = spd_tool.dump_dir_for("R58M00000AB")
        self.assertIn("20260704-211530", str(folder))

    def test_spd_tool_imports_local_time(self):
        code = (ROOT / "spd_tool.py").read_text(encoding="utf-8")
        self.assertIn("local_time.now()", code)
        self.assertNotIn("started = datetime.now()", code)


class RebootDisclosureTests(unittest.TestCase):
    """samloader بيعمل reboot للجهاز بعد dump-pit — لازم يبقى معلن قبل وبعد."""

    def test_status_has_reboot_note(self):
        info = samloader_tool.status()
        self.assertIn("Rebooting device", info["reboot_note"])
        self.assertIn("Download", info["reboot_note"])

    def test_device_commands_carry_the_note(self):
        pit_dir = Path(TMP) / "pit-r"
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-r")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout="done", stderr="")), \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            dump = samloader_tool.run("dump-pit", serial="R58M00000AB")
        self.assertTrue(dump["reboot_note"])
        self.assertFalse(dump["rebooted"])  # مفيش ذكر للـreboot في المخرجات

    def test_reboot_is_detected_in_output(self):
        pit_dir = Path(TMP) / "pit-s"
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-s")), \
             mock.patch.object(samloader_tool, "PIT_DIR", pit_dir), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0,
                                                      stdout="PIT dumped\nRebooting device...",
                                                      stderr="")), \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            dump = samloader_tool.run("dump-pit", serial="R58M00000AB")
        self.assertTrue(dump["rebooted"])

    def test_detect_does_not_claim_reboot(self):
        with mock.patch.object(samloader_tool, "TOOLS_DIR", _tool("sl-t")), \
             mock.patch.object(samloader_tool.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout=DETECT_OUT, stderr="")), \
             mock.patch.object(samloader_tool, "_LAST_SERIAL", ""):
            detect = samloader_tool.run("detect")
        self.assertEqual(detect["reboot_note"], "")
        self.assertFalse(detect["rebooted"])

    def test_ui_warns_before_the_pit_button(self):
        self.assertIn("sl-reboot-note", INDEX)
        note_at = INDEX.find("sl-reboot-note")
        button_at = INDEX.find("slRun('dump-pit')")
        self.assertGreater(button_at, note_at)
        self.assertIn("بيرجّعه من وضع Download", INDEX)
        self.assertIn("r.rebooted", INDEX)


class UiTests(unittest.TestCase):
    def test_ui_shows_short_path(self):
        self.assertIn("r.dump_display || r.dump_file", INDEX)

    def test_version(self):
        self.assertEqual(app.VERSION, "0.35.1")
        self.assertIn("v0.35.1", INDEX)


if __name__ == "__main__":
    unittest.main()
