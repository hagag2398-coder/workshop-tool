"""اختبارات v0.39: قاعدة الأجهزة المحلية (الشيبست من الكود أو الاسم)."""
import csv
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("WORKSHOP_DATA_DIR", tempfile.mkdtemp(prefix="workshop-test-"))

import app
import device_info
import devices_db
import store

INDEX = Path("index.html").read_text(encoding="utf-8")

SAMPLE = """brand,brand_slug,model,model_code,chipset,chip_code,year,soc_vendor,vendor_on_site
Samsung,samsung,Samsung Galaxy A15,SM-A155F,Helio G99,MT6789,2023,mediatek,mtk
Samsung,samsung,Samsung Galaxy S21 5G,"SM-G991B, SM-G991U, SM-G991W",Snapdragon 888 5G / Exynos 2100,SM8350,2021,qualcomm,qc
Xiaomi,xiaomi,Xiaomi 11T,21081111RG (agate),Dimensity 1200,MT6893,2021,mediatek,mtk
Nokia,nokia,Nokia 105,, ,,,none,oth
Samsung,samsung,Samsung Galaxy A01,SM-A015F,Snapdragon 439,SDM439,2019,qualcomm,qc
"""


class DbTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="devicesdb-"))
        self.old_data = store.DATA_DIR
        self.old_file = devices_db.DB_FILE
        store.DATA_DIR = self.dir
        devices_db.DB_FILE = self.dir / "devices.csv"
        devices_db.DB_FILE.write_text(SAMPLE, encoding="utf-8")
        devices_db._CACHE.update({"key": None})

    def tearDown(self):
        store.DATA_DIR = self.old_data
        devices_db.DB_FILE = self.old_file
        devices_db._CACHE.update({"key": None})
        shutil.rmtree(self.dir, ignore_errors=True)


class CleanTests(unittest.TestCase):
    def test_clean_code(self):
        self.assertEqual(devices_db.clean_code(" sm-g991b "), "SMG991B")
        self.assertEqual(devices_db.clean_code("2109119DG (lisa)"), "2109119DGLISA")

    def test_clean_model(self):
        self.assertEqual(devices_db.clean_model("Samsung Galaxy S21 5G"), "SAMSUNGGALAXYS215G")
        self.assertEqual(devices_db.clean_model("Xiaomi 11T-Pro"), "XIAOMI11TPRO")

    def test_vendor_names(self):
        self.assertEqual(devices_db._vendor("mediatek"), "MediaTek")
        self.assertEqual(devices_db._vendor("qualcomm"), "Qualcomm")
        self.assertEqual(devices_db._vendor("none"), "غير معروف")

    def test_vendor_from_chipset_name(self):
        self.assertEqual(devices_db._vendor_for("Exynos 2100", "qualcomm"), "Samsung Exynos")
        self.assertEqual(devices_db._vendor_for("Dimensity 1200", "other"), "MediaTek")
        self.assertEqual(devices_db._vendor_for("Kirin 990", "other"), "HiSilicon Kirin")


class LookupTests(DbTestBase):
    def test_mediatek_by_code(self):
        found = devices_db.lookup("SM-A155F")
        self.assertTrue(found["found"])
        self.assertFalse(found["ambiguous"])
        self.assertEqual(found["chipset"], "Helio G99")
        self.assertEqual(found["chip_code"], "MT6789")
        self.assertEqual(found["vendor"], "MediaTek")
        self.assertEqual(found["matched_by"], "code")

    def test_qualcomm_by_code(self):
        found = devices_db.lookup("SM-A015F")
        self.assertEqual(found["vendor"], "Qualcomm")
        self.assertEqual(found["chip_code"], "SDM439")

    def test_code_list_in_one_cell(self):
        # الخانة فيها كذا كود مفصول بفاصلة: أي واحد فيهم لازم يطابق
        for code in ("SM-G991B", "SM-G991U", "SM-G991W"):
            self.assertTrue(devices_db.lookup(code)["found"], code)

    def test_codename_in_parentheses(self):
        found = devices_db.lookup("21081111RG")
        self.assertTrue(found["found"])
        self.assertEqual(found["chipset"], "Dimensity 1200")

    def test_ambiguous_two_chipsets(self):
        found = devices_db.lookup("SM-G991B")
        self.assertTrue(found["found"])
        self.assertTrue(found["ambiguous"])
        self.assertIn("أكتر من احتمال", found["text"])
        self.assertEqual(len(found["matches"]), 2)
        names = {m["chipset"] for m in found["matches"]}
        self.assertEqual(names, {"Snapdragon 888 5G", "Exynos 2100"})
        # مفيش اختيار من دماغ الأداة
        self.assertNotIn("chipset", found)

    def test_unknown_code(self):
        found = devices_db.lookup("XXX-000")
        self.assertFalse(found["found"])
        self.assertEqual(found["text"], "غير معروف")
        self.assertEqual(found["reason"], "unknown")

    def test_match_by_model_name(self):
        found = devices_db.lookup("", "Samsung Galaxy A15")
        self.assertTrue(found["found"])
        self.assertEqual(found["matched_by"], "model")

    def test_code_wins_over_name(self):
        found = devices_db.lookup("SM-A015F", "Samsung Galaxy A15")
        self.assertEqual(found["matched_by"], "code")
        self.assertEqual(found["chipset"], "Snapdragon 439")

    def test_no_guess_when_name_unknown(self):
        self.assertFalse(devices_db.lookup("", "جهاز مش موجود خالص")["found"])

    def test_status_counts(self):
        status = devices_db.status()
        self.assertTrue(status["present"])
        self.assertEqual(status["rows"], 5)
        self.assertEqual(status["no_chipset"], 1)
        self.assertIn("mfdl.io", status["hint"])


class MissingFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nodb-"))
        self.old_file = devices_db.DB_FILE
        devices_db.DB_FILE = self.dir / "devices.csv"
        devices_db._CACHE.update({"key": None})

    def tearDown(self):
        devices_db.DB_FILE = self.old_file
        devices_db._CACHE.update({"key": None})
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_missing_status(self):
        status = devices_db.status()
        self.assertFalse(status["present"])
        self.assertIn("devices.csv", status["missing_note"])

    def test_missing_lookup_is_not_a_crash(self):
        found = devices_db.lookup("SM-A155F")
        self.assertFalse(found["found"])
        self.assertEqual(found["reason"], "missing")
        rows = devices_db.rows(found)
        self.assertEqual(rows[0]["v"], "القايمة مش موجودة")
        self.assertIn("data/devices.csv", rows[1]["v"])


class RowTests(DbTestBase):
    def test_rows_single(self):
        rows = devices_db.rows(devices_db.lookup("SM-A155F"))
        values = {r["k"]: r["v"] for r in rows}
        self.assertEqual(values["الشيبست (قاعدة الأجهزة)"], "Helio G99")
        self.assertEqual(values["كود الشيبست"], "MT6789")
        self.assertEqual(values["مصنّع المعالج"], "MediaTek")

    def test_rows_ambiguous(self):
        rows = devices_db.rows(devices_db.lookup("SM-G991B"))
        self.assertIn("أكتر من احتمال", rows[0]["v"])
        self.assertTrue(any(r["k"].startswith("احتمال") for r in rows))

    def test_rows_unknown(self):
        rows = devices_db.rows(devices_db.lookup("XXX-000"))
        self.assertEqual(rows[0]["v"], "غير معروف")


class WiringTests(unittest.TestCase):
    def test_attach_chipset_into_identity_card(self):
        cards = device_info.cards_from_info(device_info.parse_info(
            "###PROPS\n[ro.product.manufacturer]: [samsung]\n[ro.product.model]: [SM-A155F]\n"))
        app._attach_chipset(cards, "SM-A155F")
        labels = {r["k"] for r in cards[0]["rows"]}
        self.assertIn("الشيبست (قاعدة الأجهزة)", labels)

    def test_api_route(self):
        source = Path("app.py").read_text(encoding="utf-8")
        self.assertIn('"/api/devicesdb"', source)
        self.assertIn("_attach_chipset(", source)
        self.assertEqual(source.count("_attach_chipset("), 3)  # تعريف + ADB + MTP

    def test_no_network(self):
        source = Path("devices_db.py").read_text(encoding="utf-8")
        for bad in ("urllib", "requests", "socket", "http.client", "subprocess", "eval(", "exec("):
            self.assertNotIn(bad, source, bad)


class UiTests(unittest.TestCase):
    def test_card_cell(self):
        self.assertIn('id="dev-chip"', INDEX)
        self.assertIn("الشيبست (قايمة الأجهزة)", INDEX)

    def test_mfdl_note(self):
        self.assertIn("mfdl.io", INDEX)
        self.assertIn("data/devices.csv", INDEX)
        self.assertIn("loadDevicesDb", INDEX)

    def test_missing_note_mentions_folder(self):
        self.assertTrue("devices.csv) مش موجودة" in INDEX)


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(app.VERSION, "0.39.0")


if __name__ == "__main__":
    unittest.main()
