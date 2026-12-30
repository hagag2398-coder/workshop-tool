"""اختبارات v0.11: مراجعة v0.10 — اتساق الإصدار، بيانات الورشة، والتقرير/الإيصال."""
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v11-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")
os.environ["WORKSHOP_DRIVERS_DIR"] = os.path.join(TMP, "drivers")

import app  # noqa: E402
import store  # noqa: E402

def setUpModule():
    """مجلد بيانات خاص بالاختبار ده، يتثبت قبل اختباراته."""
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class VersionConsistencyTests(unittest.TestCase):
    def test_ui_version_matches_app_version(self):
        page = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
        badge = re.search(r'class="badge">v([0-9.]+)<', page)
        self.assertIsNotNone(badge, "مفيش رقم إصدار في الواجهة")
        # الاتفاق: VERSION = x.y.0 والواجهة بتعرض x.y
        self.assertEqual(badge.group(1), app.VERSION.removesuffix(".0"),
                         "رقم الإصدار في الواجهة مش متطابق مع VERSION")

    def test_readme_headline_matches_version(self):
        readme = (Path(__file__).resolve().parents[1] / "README-AR.md").read_text(encoding="utf-8")
        first = readme.splitlines()[0]
        self.assertIn(app.VERSION.removesuffix(".0"), first)


class ShopTests(unittest.TestCase):
    def setUp(self):
        (Path(TMP) / "shop.json").unlink(missing_ok=True)

    def test_shop_is_truncated(self):
        shop = store.save_shop({"name": "ا" * 500, "phone": "0" * 100})
        self.assertLessEqual(len(shop["name"]), 60)
        self.assertLessEqual(len(shop["phone"]), 24)

    def test_shop_defaults_when_missing(self):
        self.assertEqual(store.load_shop(), {"name": "", "phone": ""})

    def test_corrupt_shop_file_is_ignored(self):
        (Path(TMP) / "shop.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(store.load_shop(), {"name": "", "phone": ""})

    def test_receipt_without_phone_has_no_stray_break(self):
        store.save_shop({"name": "ورشتي", "phone": ""})
        page = app.receipt_html({"id": "abc1234567"})
        self.assertIn("ورشتي", page)
        self.assertNotIn("<br><br>", page)

    def test_receipt_and_report_show_phone_when_set(self):
        store.save_shop({"name": "ورشتي", "phone": "01001234567"})
        for page in (app.receipt_html({}), app.report_html({})):
            self.assertIn("01001234567", page)
            self.assertIn('dir="ltr"', page)

    def test_shop_name_is_escaped_in_both_pages(self):
        store.save_shop({"name": "<script>x</script>", "phone": "1"})
        for page in (app.receipt_html({}), app.report_html({})):
            self.assertNotIn("<script>x</script>", page)
            self.assertIn("&lt;script&gt;", page)


class PrivacyRegressionTests(unittest.TestCase):
    def test_report_hides_local_dump_path_even_mid_text(self):
        device = {"id": "abc1234567", "model": "A15",
                  "steps": [{"time": "2026-12-28T22:00:00",
                             "text": "قراءة: mtk r boot" + app.SAVED_MARK + "C:\\Users\\user\\data"}]}
        page = app.report_html(device)
        self.assertNotIn("C:\\Users", page)
        self.assertIn("mtk r boot", page)

    def test_report_has_no_parts_cost(self):
        device = {"id": "abc1234567", "price": "500", "parts_cost": "333", "paid": "0"}
        page = app.report_html(device)
        self.assertNotIn("333", page)


class ShopEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.make_server(0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_save_and_read_shop(self):
        status, body = self.post("/api/shop", {"name": "ورشة النور", "phone": "01001112223"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        with urllib.request.urlopen(self.base + "/api/shop", timeout=5) as resp:
            shop = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(shop["name"], "ورشة النور")

    def test_shop_post_rejected_from_foreign_origin(self):
        data = json.dumps({"name": "x"}).encode("utf-8")
        req = urllib.request.Request(self.base + "/api/shop", data=data, method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Origin": "https://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
