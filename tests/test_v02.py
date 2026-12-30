"""اختبارات v0.2: السجل، القوالب، تقرير العميل، وحماية السيرفر المحلي.

بتشتغل من غير أي جهاز ومن غير إنترنت: بتفتح السيرفر على بورت عشوائي محلي.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# مجلد مؤقت للبيانات والسجل عشان الاختبار ما يلوّثش سجل الورشة الحقيقي
TMP = tempfile.mkdtemp(prefix="workshop-test-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "evidence-log.jsonl")

import app  # noqa: E402
import store  # noqa: E402
from templates_data import FAULT_TEMPLATES  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self):
        store.DEVICES_FILE.unlink(missing_ok=True)

    def test_add_find_update_step(self):
        d = store.add_device({"model": "Redmi Note 9", "serial_partial": "3F…9A",
                              "fault_template": "dead", "fault_text": "مش بيفتح",
                              "customer_name": "أحمد", "customer_phone": "01000000000"})
        self.assertEqual(d["status"], "جاري")
        self.assertEqual(store.find_device(d["id"])["model"], "Redmi Note 9")

        up = store.update_device(d["id"], {"status": "خلص", "result": "تم تغيير البطارية"})
        self.assertEqual(up["status"], "خلص")
        self.assertEqual(up["result"], "تم تغيير البطارية")

        stepped = store.add_step(d["id"], "قِيس الأمبير: صفر")
        self.assertEqual(len(stepped["steps"]), 1)
        self.assertIn("time", stepped["steps"][0])

    def test_invalid_status_kept_and_empty_step_rejected(self):
        d = store.add_device({"model": "A15"})
        self.assertEqual(store.update_device(d["id"], {"status": "أي كلام"})["status"], "جاري")
        self.assertIsNone(store.add_step(d["id"], "   "))
        self.assertIsNone(store.update_device("لا-يوجد", {"result": "x"}))

    def test_unknown_fields_ignored(self):
        d = store.add_device({"model": "A15", "hack": "1"})
        self.assertNotIn("hack", store.find_device(d["id"]))


class TemplateTests(unittest.TestCase):
    def test_required_templates_present(self):
        ids = [t["id"] for t in FAULT_TEMPLATES]
        for required in ("dead", "charging-no-boot", "overheat", "black-screen-on"):
            self.assertIn(required, ids)
        self.assertEqual(len(ids), len(set(ids)), "معرّفات مكررة")

    def test_every_template_has_steps_and_safety(self):
        for t in FAULT_TEMPLATES:
            self.assertGreaterEqual(len(t["steps"]), 5, t["id"])
            self.assertTrue(t["safety"].strip(), t["id"])


class ReportTests(unittest.TestCase):
    def setUp(self):
        store.DEVICES_FILE.unlink(missing_ok=True)

    def test_report_escapes_html(self):
        d = store.add_device({"model": "<script>alert(1)</script>",
                              "customer_name": "<b>خالد</b>",
                              "fault_text": "عطل & تجربة"})
        page = app.report_html(d)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("&lt;b&gt;خالد", page)
        self.assertIn("&amp; تجربة", page)
        self.assertIn("dir=\"rtl\"", page)
        self.assertIn("طباعة التقرير", page)

    def test_report_without_steps_still_renders(self):
        d = store.add_device({"model": "A15"})
        page = app.report_html(d)
        self.assertIn("لا خطوات مسجلة", page)
        self.assertIn("لسه ما اتحددتش", page)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store.DEVICES_FILE.unlink(missing_ok=True)
        cls.server = app.make_server(0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path, headers=None):
        req = urllib.request.Request(self.base + path, headers=headers or {})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")

    def post(self, path, body, headers=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs = {"Content-Type": "application/json"}
        hdrs.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def test_home_and_status(self):
        status, page = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("أداة الورشة", page)
        status, body = self.get("/api/status")
        self.assertEqual(json.loads(body)["destructive_execution"], "disabled-simulated-only")

    def test_templates_endpoint(self):
        status, body = self.get("/api/templates")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["templates"]), len(FAULT_TEMPLATES))

    def test_device_lifecycle_and_report(self):
        status, body = self.post("/api/devices", {"model": "Redmi Note 9",
                                                  "fault_template": "dead",
                                                  "fault_text": "مش بيفتح",
                                                  "customer_name": "أحمد"})
        self.assertEqual(status, 200)
        device_id = body["device"]["id"]

        status, body = self.post("/api/devices/step", {"id": device_id, "text": "قِيس الأمبير"})
        self.assertEqual(len(body["device"]["steps"]), 1)

        status, body = self.post("/api/devices/update",
                                 {"id": device_id, "status": "خلص", "result": "بطارية"})
        self.assertEqual(body["device"]["status"], "خلص")

        status, page = self.get("/report?id=" + device_id)
        self.assertEqual(status, 200)
        self.assertIn("أحمد", page)
        self.assertIn("بطارية", page)

        status, body = self.get("/api/devices")
        self.assertTrue(any(d["id"] == device_id for d in json.loads(body)["devices"]))

    def test_empty_device_rejected(self):
        status, body = self.post("/api/devices", {})
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_missing_report_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/report?id=nope123")
        self.assertEqual(ctx.exception.code, 404)

    def test_cross_origin_post_blocked(self):
        status, body = self.post("/api/devices", {"model": "X"},
                                 headers={"Origin": "https://example.com"})
        self.assertEqual(status, 403)

    def test_unknown_action_preview_blocked(self):
        status, body = self.post("/api/preview", {"action": "bypass_hello"})
        self.assertEqual(status, 200)
        self.assertFalse(body["ok"])
        self.assertFalse(body["executed"])


if __name__ == "__main__":
    unittest.main()
