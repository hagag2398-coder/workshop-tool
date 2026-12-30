"""اختبارات v0.8: الحساب، التسليم والضمان، التنبيهات، النسخ التلقائي."""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("WORKSHOP_DATA_DIR", tempfile.mkdtemp(prefix="workshop-test-v08-"))

import app  # noqa: E402
import business as bz  # noqa: E402
import store  # noqa: E402


class BusinessTests(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        patch = mock.patch.object(store, "DEVICES_FILE", folder / "devices.json")
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = folder

    def test_money(self):
        self.assertEqual(bz.money("٢٥٠"), "250")
        for bad in ("-5", "abc", "nan", "1e9"):
            with self.assertRaises(ValueError):
                bz.money(bad)

    def test_delivery_profit_warranty_and_return(self):
        d = store.add_device({"model": "A51", "customer_phone": "01012345678",
                              "price": "500", "parts_cost": "200", "paid": "100"})
        self.assertEqual(bz.balance(d), 400)
        d = store.update_device(d["id"], {"deliver": True, "warranty_days": "30"})
        self.assertEqual(bz.summary([d], date.today())["today"]["profit"], 300)
        back = store.add_device({"model": "A51", "customer_phone": "01012345678"})
        info = bz.insights(store.load_devices(), date.today())["devices"][back["id"]]
        self.assertEqual(info["returned_from"]["id"], d["id"])
        d = store.update_device(d["id"], {"status": "جاري"})
        self.assertEqual(d["delivered_at"], "")

    def test_late_alert_and_whatsapp(self):
        d = store.add_device({"model": "A51", "customer_phone": "01012345678"})
        self.assertEqual(bz.alert(d, date.today()), "")
        self.assertTrue(bz.alert(d, date.today() + timedelta(days=4)))
        self.assertIn("wa.me/201012345678?", bz.whatsapp_link(d))
        self.assertEqual(bz.whatsapp_link({"customer_phone": "123"}), "")

    def test_backup_and_restore_keep_money(self):
        d = store.add_device({"model": "A51", "price": "500", "condition": "خدوش"})
        self.assertEqual(len(list((self.folder / "backups").glob("*.json"))), 1)
        store.delete_device(d["id"])
        store.restore_devices([d])
        self.assertEqual(store.find_device(d["id"])["price"], "500")

    def test_receipt_hides_parts_cost_and_escapes(self):
        d = store.add_device({"model": "<b>", "price": "500", "parts_cost": "137"})
        page = app.receipt_html(d)
        self.assertNotIn("137", page.replace(d["id"], ""))
        self.assertNotIn("<b>", page)


if __name__ == "__main__":
    unittest.main()
