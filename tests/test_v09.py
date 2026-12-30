"""اختبارات v0.9: مراجعة أمان وخصوصية وحساب الفلوس.

كل الاختبارات دي بتشتغل على دوال نقية أو على السيرفر المحلي — من غير أي جهاز.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v09-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "evidence-log.jsonl")
os.environ["WORKSHOP_DRIVERS_DIR"] = os.path.join(TMP, "drivers")

import app  # noqa: E402
import business  # noqa: E402
import modules_runner as mr  # noqa: E402
import store  # noqa: E402

def setUpModule():
    """مجلد بيانات خاص بالاختبار ده، يتثبت قبل كل اختباراته (مش وقت الاستيراد)."""
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class MoneyInputTests(unittest.TestCase):
    def test_accepts_arabic_digits_and_normalizes(self):
        self.assertEqual(business.money("٥٠٠"), "500")
        self.assertEqual(business.money("٠"), "0")
        self.assertEqual(business.money("20.00"), "20")
        self.assertEqual(business.money("0.10"), "0.1")
        self.assertEqual(business.money(" 42 "), "42")
        self.assertEqual(business.money(""), "")

    def test_rejects_negative_garbage_and_three_decimals(self):
        for bad in ("-5", "1e5", "1.999", "abc", "1,000"):
            with self.assertRaises(ValueError, msg=bad):
                business.money(bad)

    def test_float_noise_does_not_leak(self):
        # 0.1 + 0.2 بالـfloat بيطلع 0.30000000000000004
        d = {"price": "0.1", "parts_cost": "0.2"}
        summary = business.summary([{**d, "delivered_at": "2026-12-28T10:00:00+02:00",
                                     "status": "خلص"}], date(2026, 12, 28))
        self.assertEqual(summary["today"]["profit"], -0.1)


class BalanceTests(unittest.TestCase):
    def test_balance_exact(self):
        self.assertEqual(business.balance({"price": "100.10", "paid": "0.05"}), 100.05)
        self.assertEqual(business.balance({"price": "100", "paid": "100"}), 0.0)

    def test_overpaid(self):
        self.assertEqual(business.overpaid({"price": "100", "paid": "150"}), 50.0)
        self.assertEqual(business.overpaid({"price": "100", "paid": "100"}), 0.0)
        self.assertEqual(business.overpaid({"price": "100", "paid": "50"}), 0.0)

    def test_outstanding_ignores_overpay_and_rejected(self):
        today = date(2026, 12, 28)
        devices = [
            {"price": "100", "paid": "150", "status": "خلص", "delivered_at": "2026-12-28T10:00:00+02:00"},
            {"price": "200", "paid": "0", "status": "جاري"},
            {"price": "500", "paid": "0", "status": "مرفوض"},
        ]
        summary = business.summary(devices, today)
        self.assertEqual(summary["outstanding"], 200.0)
        self.assertEqual(summary["today"]["count"], 1)
        self.assertEqual(summary["today"]["profit"], 100.0)

    def test_junk_stored_value_is_zero_not_crash(self):
        self.assertEqual(business.balance({"price": "abc", "paid": "10"}), -10.0)
        self.assertEqual(business.num("abc"), 0.0)


class PrivacyTests(unittest.TestCase):
    def test_step_summary_hides_serials(self):
        out = "R58M12345ABC\tdevice product:merlin model:Redmi"
        summary = mr.step_summary(out, "")
        self.assertNotIn("R58M12345ABC", summary)
        self.assertIn("device", summary)

    def test_step_summary_hides_key_value_serials(self):
        summary = mr.step_summary("serialno: 1234567890ABCDEF\nproduct: merlin", "")
        self.assertNotIn("1234567890ABCDEF", summary)

    def test_step_summary_uses_stderr_for_fastboot(self):
        summary = mr.step_summary("", "product: merlin\nunlocked: yes\nsecure: yes")
        self.assertIn("product", summary)
        self.assertNotEqual(summary, "مفيش مخرجات")

    def test_report_has_no_money_and_no_full_serial(self):
        device = {"id": "abc1234567", "model": "A15", "serial_partial": "3F…9A",
                  "customer_name": "أحمد", "price": "500", "parts_cost": "200",
                  "paid": "100", "steps": [{"time": "2026-12-28T21:00:00", "text": "قراءة: mtk printgpt"}]}
        page = app.report_html(device)
        self.assertIn("3F…9A", page)
        self.assertNotIn("parts_cost", page)
        self.assertNotIn(">500<", page)  # السعر مش في تقرير العميل
        self.assertNotIn("200", page)

    def test_receipt_shows_balance_and_overpay(self):
        device = {"id": "abc1234567", "model": "A15", "price": "500", "paid": "600"}
        page = app.receipt_html(device)
        self.assertIn("الباقي", page)
        self.assertIn("مدفوع زيادة", page)
        self.assertIn(">0<", page.replace("\n", ""))  # الباقي مش سالب
        self.assertNotIn("-100", page)


class RedactionEdgeTests(unittest.TestCase):
    def test_imei_line_redacted(self):
        summary = mr.step_summary("imei: 356938035643809", "")
        self.assertNotIn("356938035643809", summary)

    def test_battery_plist_is_summarized(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>GasGauge</key><dict>
<key>CycleCount</key><integer>123</integer>
<key>DesignCapacity</key><integer>3000</integer>
<key>FullChargeCapacity</key><integer>2500</integer>
</dict></dict></plist>"""
        summary = mr.step_summary(xml, "")
        self.assertIn("CycleCount", summary)
        self.assertNotIn("<plist", summary)


class ServerMoneyTests(unittest.TestCase):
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
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_bad_price_rejected(self):
        status, body = self.post("/api/devices", {"model": "A15", "price": "-50"})
        self.assertEqual(status, 400)
        self.assertIn("رقم موجب", body["error"])

    def test_device_with_money_and_insights(self):
        status, body = self.post("/api/devices", {"model": "A15", "price": "500", "paid": "200",
                                                  "parts_cost": "100"})
        self.assertEqual(status, 200)
        device_id = body["device"]["id"]
        data = self.get("/api/devices")
        insight = data["insights"]["devices"][device_id]
        self.assertEqual(insight["balance"], 300.0)
        self.assertEqual(insight["overpaid"], 0.0)

    def test_backup_written_after_save(self):
        self.post("/api/devices", {"model": "A16", "price": "100"})
        backups = list((Path(TMP) / "backups").glob("devices-*.json"))
        self.assertTrue(backups, "نسخة اليوم المفروض تتكتب مع الحفظ")


if __name__ == "__main__":
    unittest.main()
