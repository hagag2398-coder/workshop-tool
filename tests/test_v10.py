"""اختبارات v0.10."""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TMP = tempfile.mkdtemp(prefix="workshop-test-v10-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import business  # noqa: E402
import store  # noqa: E402


class V10Tests(unittest.TestCase):
    def test_deposit_without_price(self):
        d = {"price": "", "paid": "100"}
        self.assertEqual((business.balance(d), business.overpaid(d)), (0.0, 0.0))
        self.assertNotIn("مدفوع زيادة", app.receipt_html(d))
        self.assertEqual(business.overpaid({"price": "0", "paid": "100"}), 100.0)

    def test_warranty_matches_arabic_digits(self):
        old = {"id": "a" * 10, "customer_phone": "01012345678", "model": "A51",
               "delivered_at": "2026-12-20T10:00:00+02:00", "warranty_days": "30"}
        new = {"id": "b" * 10, "customer_phone": "٠١٠١٢٣٤٥٦٧٨", "model": "a51"}
        self.assertEqual(business.previous_warranty(new, [old], date(2026, 12, 28))["id"], old["id"])

    def test_report_hides_local_path(self):
        d = {"steps": [{"time": "", "text": "قراءة: mtk" + app.SAVED_MARK + "C:/Users/x"}]}
        self.assertNotIn("C:/Users", app.report_html(d))

    def test_shop_on_receipt_is_escaped(self):
        store.save_shop({"name": "<b>ورشتي</b>", "phone": "0100"})
        for page in (app.receipt_html({}), app.report_html({})):
            self.assertIn("&lt;b&gt;ورشتي", page)
            self.assertIn("0100", page)


if __name__ == "__main__":
    unittest.main()
