"""اختبارات v0.13: الجهاز المرفوض مبقاش عليه مستحقات، وتنبيه الاستلام، والإيصال.

السبب: v0.12 شالت الأجهزة المرفوضة من دخل الورشة، لكن الإيصال كان لسه بيطبع
«الباقي» كأن العميل مدين، ومفيش تنبيه على جهاز مرفوض مستني صاحبه.
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v13-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import business  # noqa: E402
import store  # noqa: E402


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


TODAY = date(2026, 12, 29)


class RefusedMoneyTests(unittest.TestCase):
    def test_refused_has_no_balance(self):
        d = {"status": "مرفوض", "price": "500", "paid": "0"}
        self.assertEqual(business.balance(d), 0.0)
        self.assertEqual(business.overpaid(d), 0.0)
        self.assertEqual(business.refund_due(d), 0.0)

    def test_refused_with_deposit_owes_refund(self):
        d = {"status": "مرفوض", "price": "500", "paid": "150"}
        self.assertEqual(business.balance(d), 0.0)
        self.assertEqual(business.refund_due(d), 150.0)

    def test_normal_device_keeps_balance(self):
        d = {"status": "جاري", "price": "500", "paid": "150"}
        self.assertEqual(business.balance(d), 350.0)
        self.assertEqual(business.refund_due(d), 0.0)

    def test_refused_excluded_from_revenue_and_outstanding(self):
        devices = [{"status": "مرفوض", "price": "900", "paid": "0",
                    "delivered_at": "2026-12-29T10:00:00+02:00"}]
        summary = business.summary(devices, TODAY)
        self.assertEqual(summary["today"]["revenue"], 0.0)
        self.assertEqual(summary["outstanding"], 0.0)


class RefusedAlertTests(unittest.TestCase):
    def test_refused_waiting_gets_alert(self):
        old = (TODAY - timedelta(days=5)).isoformat()
        d = {"status": "مرفوض", "status_at": old + "T10:00:00+02:00"}
        self.assertIn("مستني العميل", business.alert(d, TODAY))

    def test_refused_recent_or_delivered_has_no_alert(self):
        fresh = (TODAY - timedelta(days=1)).isoformat()
        self.assertEqual(business.alert({"status": "مرفوض", "status_at": fresh + "T10:00:00+02:00"}, TODAY), "")
        old = (TODAY - timedelta(days=9)).isoformat()
        self.assertEqual(business.alert({"status": "مرفوض", "status_at": old + "T10:00:00+02:00",
                                         "delivered_at": old + "T12:00:00+02:00"}, TODAY), "")


class RefusedReceiptTests(unittest.TestCase):
    def test_receipt_refused_shows_no_dues(self):
        page = app.receipt_html({"id": "abc1234567", "status": "مرفوض",
                                 "price": "500", "paid": "0", "model": "A15"})
        self.assertIn("بدون إصلاح", page)
        self.assertNotIn(">500<", page)
        self.assertNotIn("الباقي", page)

    def test_receipt_refused_with_deposit_shows_refund(self):
        page = app.receipt_html({"id": "abc1234567", "status": "مرفوض",
                                 "price": "500", "paid": "150", "model": "A15"})
        self.assertIn("مسترد للعميل", page)
        self.assertIn(">150<", page)
        self.assertNotIn("مدفوع زيادة", page)

    def test_receipt_normal_still_has_balance(self):
        page = app.receipt_html({"id": "abc1234567", "status": "جاري",
                                 "price": "500", "paid": "150"})
        self.assertIn("الباقي", page)
        self.assertIn(">350<", page)
        self.assertNotIn("بدون إصلاح", page)

    def test_insights_expose_refund(self):
        devices = [{"id": "a" * 10, "status": "مرفوض", "price": "500", "paid": "150",
                    "created_at": "2026-12-29T10:00:00+02:00"}]
        data = business.insights(devices, TODAY)
        self.assertEqual(data["devices"]["a" * 10]["refund_due"], 150.0)
        self.assertEqual(data["devices"]["a" * 10]["balance"], 0.0)


if __name__ == "__main__":
    unittest.main()
