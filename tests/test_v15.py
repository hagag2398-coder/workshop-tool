"""اختبارات v0.15: حالة الاسترداد (لسه يترد / اترد عند التسليم) ومنع الباقي السالب في الكارت.

السبب: v0.14 كان بيظهر تحذير «يترد للعميل» على جهاز مرفوض للأبد، حتى بعد رجوع الجهاز
والفلوس، وكان بيعرض «الباقي» بالسالب لو العميل دفع أكتر من السعر.
"""
import os
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v15-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import business  # noqa: E402
import store  # noqa: E402

INDEX = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


def js_function(name: str) -> str:
    m = re.search(r"(?:async )?function " + re.escape(name) + r"\([^)]*\)\s*\{(.*?)\n\}", INDEX, re.S)
    assert m, f"مفيش دالة {name} في الواجهة"
    return m.group(1)


class RefundStateTests(unittest.TestCase):
    def test_refused_with_deposit_still_due_before_handback(self):
        d = {"status": "مرفوض", "price": "500", "paid": "150"}
        self.assertEqual(business.refund_state(d), "due")

    def test_refused_with_deposit_settled_after_handback(self):
        d = {"status": "مرفوض", "price": "500", "paid": "150",
             "delivered_at": "2026-12-29T10:00:00+02:00"}
        self.assertEqual(business.refund_state(d), "settled")

    def test_refused_without_deposit_has_no_refund_state(self):
        self.assertEqual(business.refund_state({"status": "مرفوض", "price": "500", "paid": ""}), "")
        self.assertEqual(business.refund_state({"status": "مرفوض", "price": "500", "paid": "0"}), "")

    def test_normal_device_has_no_refund_state(self):
        d = {"status": "جاري", "price": "500", "paid": "150"}
        self.assertEqual(business.refund_state(d), "")

    def test_refund_due_unchanged_by_state(self):
        # الإيصال لسه بيعرض المسترد بعد التسليم كسجل، فـrefund_due ما اتغيرش
        d = {"status": "مرفوض", "price": "500", "paid": "150",
             "delivered_at": "2026-12-29T10:00:00+02:00"}
        self.assertEqual(business.refund_due(d), 150.0)
        self.assertEqual(business.balance(d), 0.0)

    def test_insights_expose_refund_state(self):
        devices = [
            {"id": "a" * 10, "status": "مرفوض", "price": "500", "paid": "150",
             "created_at": "2026-12-29T10:00:00+02:00"},
            {"id": "b" * 10, "status": "مرفوض", "price": "500", "paid": "150",
             "created_at": "2026-12-29T09:00:00+02:00", "delivered_at": "2026-12-29T12:00:00+02:00"},
        ]
        data = business.insights(devices, date(2026, 12, 29))
        self.assertEqual(data["devices"]["a" * 10]["refund_state"], "due")
        self.assertEqual(data["devices"]["b" * 10]["refund_state"], "settled")
        self.assertEqual(data["devices"]["a" * 10]["refund_due"], 150.0)


class HandbackThroughStoreTests(unittest.TestCase):
    def test_handing_back_moves_refund_to_settled(self):
        d = store.add_device({"model": "A15", "price": "500", "paid": "150"})
        store.update_device(d["id"], {"status": "مرفوض"})
        self.assertEqual(business.refund_state(store.find_device(d["id"])), "due")
        store.update_device(d["id"], {"deliver": True})
        after = store.find_device(d["id"])
        self.assertTrue(after["delivered_at"])
        self.assertEqual(business.refund_state(after), "settled")


class CardDisplayTests(unittest.TestCase):
    def test_card_shows_settled_refund_line(self):
        body = js_function("extraInfo")
        self.assertIn("refund_state === 'due'", body)
        self.assertIn("refund_state === 'settled'", body)
        self.assertIn("اترد للعميل", body)

    def test_card_never_shows_negative_balance(self):
        body = js_function("extraInfo")
        self.assertIn("مدفوع زيادة", body)
        self.assertIn("i.overpaid", body)

    def test_delivery_confirmation_uses_refund_state(self):
        body = js_function("deliver")
        self.assertIn("refund_state === 'due'", body)


if __name__ == "__main__":
    unittest.main()
