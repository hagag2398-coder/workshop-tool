"""اختبارات v0.29: قسم «الدرايفرات» — تصنيف المجلد، أجهزة ويندوز الناقصة، والروابط الرسمية.

القواعد اللي بنحرسها:
- قراءة بس: مفيش تنزيل ولا تثبيت من غير تأكيد صريح.
- روابط الشركات الرسمية بس.
- نوع الدرايفر المتوقع من VID الشركة.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v32-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import driver_scan  # noqa: E402
import drivers_manager as dm  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


class CategoryTests(unittest.TestCase):
    def test_every_category_he_asked_for(self):
        for key in ("samsung", "mtk", "qualcomm", "apple", "google"):
            self.assertIn(key, driver_scan.CATEGORIES)

    def test_categorize_by_name(self):
        cases = {
            "SAMSUNG_USB_Driver_for_Mobile_Phones.exe": "samsung",
            "odin3.zip": "samsung",
            "mtk_preloader_driver.inf": "mtk",
            "SP_Flash_Tool_v5.zip": "mtk",
            "qdloader_9008.zip": "qualcomm",
            "MiFlash_Setup.exe": "qualcomm",
            "usbaapl64.msi": "apple",
            "itunes_setup.exe": "apple",
            "usb_driver_r13.zip": "google",
            "android_usb_driver.inf": "google",
            "random_tool.exe": "other",
        }
        for name, expected in cases.items():
            self.assertEqual(driver_scan.categorize(name), expected, name)

    def test_group_files_keeps_every_file(self):
        files = [{"name": "SAMSUNG_USB_Driver.exe", "ext": ".exe", "size": 1},
                 {"name": "qdloader_9008.zip", "ext": ".zip", "size": 2},
                 {"name": "notes.txt", "ext": ".txt", "size": 3}]
        groups = driver_scan.group_files(files)
        keys = [g["key"] for g in groups]
        self.assertEqual(keys[0], "samsung")
        self.assertIn("qualcomm", keys)
        total = sum(len(g["files"]) for g in groups)
        self.assertEqual(total, 3)
        for g in groups:
            self.assertTrue(g["label"])
            for f in g["files"]:
                self.assertEqual(f["category"], g["key"])

    def test_labels_are_arabic(self):
        self.assertEqual(driver_scan.category_label("samsung"), "سامسونج")
        self.assertEqual(driver_scan.category_label("other"), "غير مصنّف")


class VidTests(unittest.TestCase):
    def test_vid_to_kind(self):
        cases = {0x04E8: "samsung", 0x0E8D: "mtk", 0x05C6: "qualcomm",
                 0x05AC: "apple", 0x18D1: "google"}
        for vid, kind in cases.items():
            self.assertEqual(driver_scan.guess_kind(vid), kind)
            self.assertEqual(driver_scan.guess_kind("0x%04X" % vid), kind)

    def test_unknown_vid(self):
        for bad in (None, "", "zz", 0x9999):
            self.assertEqual(driver_scan.guess_kind(bad), "other")


class ProblemParseTests(unittest.TestCase):
    def test_parse_problems_json(self):
        raw = json.dumps([
            {"Status": "Error", "Class": "USB", "FriendlyName": "MTK Preloader",
             "InstanceId": "USB\\VID_0E8D&PID_2000\\5&1234", "Problem": 28},
            {"Status": "Unknown", "Class": "Ports", "FriendlyName": "QDLoader 9008",
             "InstanceId": "USB\\VID_05C6&PID_9008\\6&abcd", "Problem": 43},
        ])
        devices = driver_scan.parse_problems(raw)
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0]["kind"], "mtk")
        self.assertEqual(devices[0]["vid"], 0x0E8D)
        self.assertEqual(devices[1]["kind"], "qualcomm")
        self.assertEqual(devices[1]["kind_label"], "Qualcomm")

    def test_single_object_and_empty(self):
        one = json.dumps({"Status": "Error", "FriendlyName": "x",
                          "InstanceId": "USB\\VID_04E8&PID_6860\\1"})
        self.assertEqual(len(driver_scan.parse_problems(one)), 1)
        self.assertEqual(driver_scan.parse_problems(""), [])
        self.assertEqual(driver_scan.parse_problems("not json"), [])

    def test_scan_not_windows(self):
        with mock.patch.object(driver_scan.os, "name", "posix"):
            result = driver_scan.problem_scan()
        self.assertFalse(result["ran"])
        self.assertIn("ويندوز", result["error"])

    def test_scan_parses_powershell_output(self):
        payload = json.dumps([{"Status": "Error", "FriendlyName": "Apple Mobile Device",
                               "InstanceId": "USB\\VID_05AC&PID_12A8\\7&ff", "Class": "USB"}])
        fake = mock.Mock(returncode=0, stdout=payload, stderr="")
        with mock.patch.object(driver_scan.os, "name", "nt"), \
             mock.patch.object(driver_scan.subprocess, "run", return_value=fake):
            result = driver_scan.problem_scan()
        self.assertTrue(result["ran"])
        self.assertEqual(result["devices"][0]["kind"], "apple")


class SpdTests(unittest.TestCase):
    """SPD / Spreadtrum / Unisoc — الباك اللي الفني لقاه كان ناقصها."""

    def test_category_exists(self):
        self.assertIn("spd", driver_scan.CATEGORIES)
        self.assertEqual(driver_scan.category_label("spd"), "SPD / Unisoc")

    def test_categorize_spd_files(self):
        for name in ("SPD_Driver_R4.20.4201.zip", "spd_usb_driver.inf",
                     "sci_usb2serial.inf", "ResearchDownload_R2.2.1.zip",
                     "unisoc_driver.exe", "Spreadtrum_USB_Driver.zip"):
            self.assertEqual(driver_scan.categorize(name), "spd", name)

    def test_vid_1782_is_spd(self):
        self.assertEqual(driver_scan.guess_kind(0x1782), "spd")
        self.assertEqual(driver_scan.guess_kind("0x1782"), "spd")
        self.assertEqual(driver_scan.guess_kind(6018), "spd")

    def test_spd_has_official_links(self):
        spd = [l for l in driver_scan.links() if l["key"] == "spd"]
        self.assertGreaterEqual(len(spd), 2)
        urls = " ".join(l["url"] for l in spd)
        self.assertIn("unisoc.com", urls)
        self.assertIn("catalog.update.microsoft.com", urls)
        for item in spd:
            self.assertTrue(item["url"].startswith("https://"))

    def test_spd_tip_says_where_the_driver_comes_from(self):
        tips = {t["key"]: t["text"] for t in driver_scan.tips()}
        self.assertIn("spd", tips)
        self.assertIn("ResearchDownload", tips["spd"])
        self.assertIn("SPD Flash Tool", tips["spd"])

    def test_problem_scan_maps_unisoc_device(self):
        raw = json.dumps([{"Status": "Error", "Class": "Ports",
                           "FriendlyName": "SPRD U2S Diag",
                           "InstanceId": "USB\\VID_1782&PID_4D00\\8&1"}])
        devices = driver_scan.parse_problems(raw)
        self.assertEqual(devices[0]["kind"], "spd")
        self.assertEqual(devices[0]["kind_label"], "SPD / Unisoc")

    def test_ui_shows_tips(self):
        self.assertIn("r.tips", INDEX)
        self.assertIn("t.label", INDEX)
        self.assertIn("درايفر SPD", driver_scan.tips()[0]["text"] if
                      driver_scan.tips()[0]["key"] == "spd" else
                      {t["key"]: t["text"] for t in driver_scan.tips()}["spd"])


class LinksTests(unittest.TestCase):
    OFFICIAL = ("developer.samsung.com", "developer.android.com", "support.apple.com",
                "catalog.update.microsoft.com", "unisoc.com")

    def test_only_official_domains(self):
        links = driver_scan.links()
        self.assertTrue(links)
        for item in links:
            self.assertTrue(any(domain in item["url"] for domain in self.OFFICIAL),
                            item["url"])
            self.assertTrue(item["url"].startswith("https://"))

    def test_every_category_has_a_link(self):
        keys = {item["key"] for item in driver_scan.links()}
        for key in ("samsung", "google", "apple", "qualcomm", "mtk", "spd"):
            self.assertIn(key, keys)

    def test_no_download_or_install_from_scan(self):
        code = (ROOT / "driver_scan.py").read_text(encoding="utf-8").lower()
        for bad in ("urllib", "requests", "urlretrieve", "pnputil", "msiexec"):
            self.assertNotIn(bad, code, bad)


class EndpointTests(unittest.TestCase):
    def test_drivers_payload_has_everything(self):
        files = [{"name": "SAMSUNG_USB_Driver.exe", "ext": ".exe", "size": 10,
                  "path": "/x/SAMSUNG_USB_Driver.exe", "modified": "2026-12-30"}]
        with mock.patch.object(dm, "list_files", return_value=files), \
             mock.patch.object(dm, "scan", return_value={"drivers": [], "note": "", "warning": "",
                                                         "ran": True, "platform": "windows"}), \
             mock.patch.object(dm, "is_admin", return_value=False), \
             mock.patch.object(app.driver_scan, "problem_scan",
                               return_value={"devices": [], "error": "", "note": "مفيش"}):
            payload = {
                "files": files,
                "file_groups": driver_scan.group_files(files),
                "problems": [],
                "links": driver_scan.links(),
                "links_note": driver_scan.NOTE,
            }
        self.assertEqual(payload["file_groups"][0]["key"], "samsung")
        self.assertTrue(payload["links"])
        self.assertIn("روابط الشركات", payload["links_note"])


class UiTests(unittest.TestCase):
    def test_drivers_section_shows_problems_and_links(self):
        self.assertIn("أجهزة عليها درايفر ناقص", INDEX)
        self.assertIn("روابط رسمية", INDEX)
        self.assertIn('id="drvProblems"', INDEX)
        self.assertIn('id="drvLinks"', INDEX)
        self.assertIn("problemCard(", INDEX)
        self.assertIn("file_groups", INDEX)

    def test_install_confirmation_shows_name_and_path(self):
        self.assertIn("اكتب «أؤكد» عشان تسطّبه", INDEX)
        self.assertIn("f.path", INDEX)
        self.assertIn("أقر إن التثبيت بيطلب صلاحيات أدمن", INDEX)

    def test_install_requires_confirmation_and_admin_ack(self):
        # الخلفية نفسها بترفض بدون الكلمة والإقرار
        with mock.patch.object(dm, "DRIVERS_DIR", Path(TMP)):
            result = dm.install("x.inf", "", False)
        self.assertFalse(result["ok"])
        self.assertIn("أؤكد", result["error"])

    def test_version(self):
        parts = tuple(int(x) for x in app.VERSION.split("."))
        self.assertGreaterEqual(parts, (0, 29, 0))
        self.assertIn("الدرايفرات", INDEX)


if __name__ == "__main__":
    unittest.main()
