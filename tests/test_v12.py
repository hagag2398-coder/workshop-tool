"""اختبارات v0.12: تسليم المرفوض، deleted.json التالف، صفر التليفون في CSV."""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v12-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import app  # noqa: E402
import business  # noqa: E402
import store  # noqa: E402


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class V12Tests(unittest.TestCase):
    def test_refused_handback_is_not_a_sale(self):
        d = store.add_device({"model": "x", "price": "500"})
        store.update_device(d["id"], {"status": "مرفوض"})
        d = store.update_device(d["id"], {"deliver": True, "warranty_days": "30"})
        self.assertEqual((d["status"], d["warranty_days"]), ("مرفوض", ""))
        self.assertTrue(d["delivered_at"])
        total = business.summary([d], date.today())
        self.assertEqual((total["today"]["count"], total["today"]["revenue"], total["outstanding"]), (0, 0, 0))

    def test_damaged_trash_file_does_not_block_delete(self):
        for bad in ("{oops", "{}"):
            (Path(TMP) / "deleted.json").write_text(bad, encoding="utf-8")
            d = store.add_device({"model": "x"})
            self.assertTrue(store.delete_device(d["id"]))
        self.assertTrue(list(Path(TMP).glob("deleted.json.corrupt-*")))

    def test_csv_keeps_leading_zero_and_blocks_formulas(self):
        out = app.devices_csv([{"customer_phone": "01012345678"}, {"customer_phone": "=1+1"}])
        self.assertIn('"=""01012345678"""', out)
        self.assertIn("'=1+1", out)

    def test_edit_uses_same_limits_as_add(self):
        d = store.add_device({"model": "x"})
        d = store.update_device(d["id"], {"customer_phone": "1" * 90, "customer_name": "a" * 90})
        self.assertEqual((len(d["customer_phone"]), len(d["customer_name"])), (24, 60))


if __name__ == "__main__":
    unittest.main()
