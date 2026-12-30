"""اختبارات v0.18 (إضافة 2): كشف 3uTools وفتحه — كشف وفتح بس، مفيش اعتماد عليه.

القواعد:
- الفتح بيقبل معرّف من قايمة ثابتة، مش مسار جاي من الصفحة.
- مفيش أي أمر بيتنفّذ جوه 3uTools، ومفيش قراءة منه.
- لو مش متسطّب: رسالة واضحة والقسم شغال عادي.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v22-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import local_apps  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class DetectTests(unittest.TestCase):
    def test_reports_not_installed_cleanly(self):
        with mock.patch.object(local_apps, "_env_paths", return_value=[]), \
             mock.patch.object(local_apps, "_uninstall_entries", return_value=[]), \
             mock.patch("shutil.which", return_value=None):
            info = local_apps.detect(local_apps.TARGETS[0])
        self.assertFalse(info["installed"])
        self.assertEqual(info["id"], "3utools")
        self.assertTrue(info["note"])

    def test_finds_it_in_the_usual_folder(self):
        exe = Path(TMP) / "3uTools" / "3uTools.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ")
        with mock.patch.object(local_apps, "_env_paths", return_value=[exe]), \
             mock.patch.object(local_apps, "_uninstall_entries", return_value=[]), \
             mock.patch.object(local_apps, "_version_from_file", return_value="3.15.20"):
            info = local_apps.detect(local_apps.TARGETS[0])
        self.assertTrue(info["installed"])
        self.assertEqual(info["path"], str(exe))
        self.assertEqual(info["version"], "3.15.20")

    def test_version_comes_from_the_registry(self):
        with mock.patch.object(local_apps, "_env_paths", return_value=[]), \
             mock.patch.object(local_apps, "_uninstall_entries",
                               return_value=[{"DisplayName": "3uTools", "DisplayVersion": "3.12.002",
                                              "InstallLocation": ""}]), \
             mock.patch("shutil.which", return_value=None):
            info = local_apps.detect(local_apps.TARGETS[0])
        self.assertTrue(info["installed"])
        self.assertEqual(info["version"], "3.12.002")
        self.assertEqual(info["source"], "الريجستري")

    def test_other_programs_are_not_confused_with_it(self):
        with mock.patch.object(local_apps, "_env_paths", return_value=[]), \
             mock.patch.object(local_apps, "_uninstall_entries",
                               return_value=[{"DisplayName": "iTunes", "DisplayVersion": "12",
                                              "InstallLocation": ""}]), \
             mock.patch("shutil.which", return_value=None):
            info = local_apps.detect(local_apps.TARGETS[0])
        self.assertFalse(info["installed"])


class OpenTests(unittest.TestCase):
    def test_unknown_id_is_refused(self):
        r = local_apps.open_app("cmd.exe")
        self.assertFalse(r["ok"])
        self.assertIn("غير معروف", r["error"])

    def test_not_installed_says_so(self):
        with mock.patch.object(local_apps, "detect",
                               return_value={"id": "3utools", "name": "3uTools",
                                             "installed": False, "path": "", "version": ""}):
            r = local_apps.open_app("3utools")
        self.assertFalse(r["ok"])
        self.assertIn("مش متسطّب", r["error"])

    def test_path_from_the_page_is_ignored(self):
        # الإندبوينت بياخد id بس؛ مفيش أي مسار بيتنفّذ من الطلب
        r = local_apps.open_app(r"C:\Windows\System32\calc.exe")
        self.assertFalse(r["ok"])

    def test_opens_the_detected_file(self):
        exe = Path(TMP) / "3uTools" / "3uTools.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ")
        with mock.patch.object(local_apps, "detect",
                               return_value={"id": "3utools", "name": "3uTools", "installed": True,
                                             "path": str(exe), "version": "3.15"}), \
             mock.patch.object(local_apps, "IS_WINDOWS", False), \
             mock.patch.object(local_apps.subprocess, "Popen") as popen:
            r = local_apps.open_app("3utools")
        self.assertTrue(r["ok"])
        popen.assert_called_once()


class ApiTests(unittest.TestCase):
    def test_endpoints_exist(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn('"/api/apps"', source)
        self.assertIn('"/api/apps/open"', source)

    def test_no_command_is_run_inside_3utools(self):
        source = (ROOT / "local_apps.py").read_text(encoding="utf-8")
        for bad in ("--silent", "/run", "-exec", "shell=True"):
            self.assertNotIn(bad, source, bad)


class UiTests(unittest.TestCase):
    def test_card_and_button_exist(self):
        self.assertIn('id="app-3utools"', INDEX)
        self.assertIn("افتح 3uTools", INDEX)
        self.assertIn("loadApps()", INDEX)
        self.assertIn("openApp(", INDEX)

    def test_ui_says_it_is_optional_and_not_depended_on(self):
        self.assertIn("مش متسطّب على الجهاز ده", INDEX)
        self.assertIn("مفيش أي أمر بيتنفّذ جواه", INDEX)

    def test_version_is_shown_next_to_the_button(self):
        self.assertIn("' — إصدار '", INDEX)


if __name__ == "__main__":
    unittest.main()
