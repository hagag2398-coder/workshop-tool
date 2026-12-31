"""اختبارات v0.39: استمارة استلام جهاز + شعار المحل + كاتب الـPDF العربي."""
import base64
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("WORKSHOP_DATA_DIR", tempfile.mkdtemp(prefix="workshop-test-"))

import app
import intake
import pdf_ar
import store

INDEX = Path("index.html").read_text(encoding="utf-8")
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02"
       b"\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01"
       b"\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82")
JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x00" * 40
DEVICE_ID = "a1b2c3d4e5"


class IntakeStoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="intake-"))
        self.old = store.DATA_DIR
        store.DATA_DIR = self.dir
        intake.DATA_DIR = self.dir
        intake.INTAKE_DIR = self.dir / "intake"
        intake.PHOTO_DIR = intake.INTAKE_DIR / "photos"
        intake.LOGO_FILE = self.dir / "shop-logo.png"

    def tearDown(self):
        store.DATA_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_blank_from_device(self):
        record = intake.blank({"id": DEVICE_ID, "model": "SM-G991B", "serial_partial": "R5…AB",
                               "customer_name": "أحمد", "fault_text": "شاشة"})
        self.assertEqual(record["model"], "SM-G991B")
        self.assertEqual(record["serial"], "R5…AB")
        self.assertEqual(record["is_owner"], "نعم")
        self.assertEqual(len(record["checklist"]), len(intake.CHECKLIST))
        self.assertTrue(all(v == "سليم" for v in record["checklist"].values()))

    def test_save_and_load_roundtrip(self):
        saved = intake.save(DEVICE_ID, {"device_id": DEVICE_ID, "customer_name": "منى",
                                        "imei1": "356789012345678", "is_owner": "لا",
                                        "relation": "أخوها", "max_amount": "1200",
                                        "checklist": {"الشاشة": "فيه مشكلة"}}, {"id": DEVICE_ID})
        self.assertEqual(saved["customer_name"], "منى")
        self.assertEqual(saved["checklist"]["الشاشة"], "فيه مشكلة")
        self.assertEqual(saved["checklist"]["اللمس"], "سليم")
        loaded = intake.load(DEVICE_ID)
        self.assertEqual(loaded["relation"], "أخوها")
        self.assertTrue(loaded["saved_at"])

    def test_owner_clears_relation(self):
        record = intake.clean_record({"is_owner": "نعم", "relation": "أخوه"}, {"id": DEVICE_ID})
        self.assertEqual(record["relation"], "")

    def test_bad_checklist_value_falls_back(self):
        record = intake.clean_record({"checklist": {"الشاشة": "مكسورة خالص"}}, {"id": DEVICE_ID})
        self.assertEqual(record["checklist"]["الشاشة"], "سليم")

    def test_long_values_are_trimmed(self):
        record = intake.clean_record({"customer_name": "ا" * 500}, {"id": DEVICE_ID})
        self.assertEqual(len(record["customer_name"]), 80)

    def test_invalid_device_id_rejected(self):
        with self.assertRaises(ValueError):
            intake.save("../etc", {"device_id": "../etc"})

    def test_load_unknown_returns_blank(self):
        self.assertEqual(intake.load("ffffffffff")["customer_name"], "")


class PhotoTests(IntakeStoreTests):
    def test_add_and_list(self):
        result = intake.add_photo(DEVICE_ID, PNG)
        self.assertTrue(result["ok"])
        self.assertEqual(result["photos"], ["1.png"])
        self.assertEqual(intake.photos(DEVICE_ID), ["1.png"])

    def test_reject_non_image(self):
        self.assertFalse(intake.add_photo(DEVICE_ID, b"hello world")["ok"])

    def test_reject_oversize(self):
        big = PNG + b"\x00" * (intake.MAX_PHOTO_BYTES + 1)
        self.assertFalse(intake.add_photo(DEVICE_ID, big)["ok"])

    def test_limit_six(self):
        for _ in range(intake.MAX_PHOTOS):
            self.assertTrue(intake.add_photo(DEVICE_ID, JPG)["ok"])
        self.assertFalse(intake.add_photo(DEVICE_ID, JPG)["ok"])

    def test_path_traversal_blocked(self):
        self.assertIsNone(intake.photo_path(DEVICE_ID, "../secret.png"))
        self.assertIsNone(intake.photo_path(DEVICE_ID, "1.exe"))

    def test_remove(self):
        intake.add_photo(DEVICE_ID, PNG)
        self.assertTrue(intake.remove_photo(DEVICE_ID, "1.png")["ok"])
        self.assertEqual(intake.photos(DEVICE_ID), [])


class LogoTests(IntakeStoreTests):
    def test_save_and_remove_logo(self):
        self.assertTrue(intake.save_logo(PNG)["ok"])
        self.assertTrue(intake.logo_path().is_file())
        self.assertTrue(intake.remove_logo()["ok"])
        self.assertIsNone(intake.logo_path())

    def test_reject_text_logo(self):
        self.assertFalse(intake.save_logo(b"not an image")["ok"])

    def test_oversize_logo(self):
        self.assertFalse(intake.save_logo(PNG + b"\x00" * intake.MAX_LOGO_BYTES)["ok"])


class ShapingTests(unittest.TestCase):
    def test_letters_join(self):
        shaped = pdf_ar.shape_arabic("سلام")
        self.assertNotEqual(shaped, "سلام")
        self.assertTrue(all(0xFE70 <= ord(ch) <= 0xFEFF for ch in shaped))

    def test_lam_alef_ligature(self):
        self.assertEqual(pdf_ar.shape_arabic("لا"), "\uFEFB")

    def test_visual_order_puts_numbers_left(self):
        visual = pdf_ar.prepare("الموديل: SM-G991B")
        self.assertTrue(visual.startswith("SM-G991B"), visual)
        self.assertTrue(any(0xFE70 <= ord(ch) <= 0xFEFF for ch in visual),
                        "العربي لازم يكون موجود بأشكاله المتصلة")

    def test_numbers_keep_direction(self):
        visual = pdf_ar.prepare("الدورات 312 دورة")
        self.assertIn("312", visual)
        self.assertIn("312", visual)
        self.assertNotIn("213", visual)  # الأرقام ما بتتقلبش
        before = visual[:visual.index("312")]
        self.assertTrue(any(0xFE70 <= ord(ch) <= 0xFEFF for ch in before),
                        "لازم يبقى فيه عربي على شمال الرقم كمان")

    def test_empty(self):
        self.assertEqual(pdf_ar.prepare(""), "")


class PdfTests(unittest.TestCase):
    def test_pdf_header_and_eof(self):
        if pdf_ar.find_font() is None:
            self.skipTest("مفيش خط عربي على الجهاز ده")
        record = intake.blank({"id": DEVICE_ID, "model": "SM-G991B"})
        data = intake.pdf_bytes(record, {"name": "ورشة المحل", "phone": "01000000000"}, "0.39.0")
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"%%EOF", data[-40:])
        self.assertGreater(len(data), 20000)

    def test_pdf_has_two_pages(self):
        if pdf_ar.find_font() is None:
            self.skipTest("مفيش خط عربي على الجهاز ده")
        record = intake.blank({"id": DEVICE_ID, "model": "SM-G991B"})
        data = intake.pdf_bytes(record, {"name": "ورشة"}, "0.39.0")
        self.assertEqual(data.count(b"/Type /Page "), 2)

    def test_pdf_embeds_logo(self):
        if pdf_ar.find_font() is None:
            self.skipTest("مفيش خط عربي على الجهاز ده")
        tmp = Path(tempfile.mkdtemp(prefix="logo-"))
        old = intake.LOGO_FILE
        intake.LOGO_FILE = tmp / "logo.png"
        intake.LOGO_FILE.write_bytes(PNG)
        try:
            record = intake.blank({"id": DEVICE_ID})
            data = intake.pdf_bytes(record, {"name": "ورشة"}, "0.39.0")
            self.assertIn(b"/Subtype /Image", data)
        finally:
            intake.LOGO_FILE = old
            shutil.rmtree(tmp, ignore_errors=True)


class AppWiringTests(unittest.TestCase):
    def test_routes_exist(self):
        source = Path("app.py").read_text(encoding="utf-8")
        for path in ('"/api/intake"', '"/api/intake/save"', '"/api/intake/pdf"',
                     '"/api/intake/photo"', '"/api/shop/logo"', '"/api/shop/logo/delete"'):
            self.assertIn(path, source, path)

    def test_b64_helper(self):
        self.assertEqual(app._b64_bytes(base64.b64encode(b"abc").decode()), b"abc")
        self.assertEqual(app._b64_bytes("data:image/png;base64," + base64.b64encode(b"x").decode()), b"x")
        self.assertEqual(app._b64_bytes("not base64!!"), b"")
        self.assertEqual(app._b64_bytes(None), b"")

    def test_logo_in_report_and_receipt(self):
        source = Path("app.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("_logo_html()"), 3)  # التعريف + التقرير + الإيصال

    def test_no_network_in_intake(self):
        for name in ("intake.py", "pdf_ar.py"):
            source = Path(name).read_text(encoding="utf-8")
            for bad in ("urllib", "http.client", "requests", "socket", "subprocess", "eval(", "exec("):
                self.assertNotIn(bad, source, name + " -> " + bad)


class UiTests(unittest.TestCase):
    def test_intake_section(self):
        for el in ('id="sec-intake"', 'id="intake-checklist"', 'id="intake-photos"',
                   'id="intake-fields"', 'id="intake-decl"'):
            self.assertIn(el, INDEX, el)

    def test_intake_button_on_device(self):
        self.assertIn("openIntake(", INDEX)
        self.assertIn("استمارة الاستلام", INDEX)

    def test_logo_controls(self):
        for el in ('id="shop-logo"', 'id="shop-logo-img"', "uploadLogo()", "removeLogo()",
                   "pickLogo()", 'class="hiddenfile"'):
            self.assertIn(el, INDEX, el)

    def test_logo_button_is_arabic(self):
        # مفيش زر ملف إنجليزي ظاهر في الواجهة
        self.assertNotIn("Choose File", INDEX)
        self.assertIn("اختر شعار", INDEX)

    def test_empty_logo_state(self):
        self.assertIn("مفيش شعار مرفوع", INDEX)

    def test_intake_in_sections(self):
        self.assertIn("'sec-intake'", INDEX)


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(app.VERSION, "0.39.0")


if __name__ == "__main__":
    unittest.main()
