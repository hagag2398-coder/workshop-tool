"""اختبارات v0.5: إصلاحات الكشف والسجل والتصدير."""
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TMP = tempfile.mkdtemp(prefix="workshop-test-v05-")
os.environ.setdefault("WORKSHOP_DATA_DIR", TMP)
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import app  # noqa: E402
import reader_core  # noqa: E402
import store  # noqa: E402


class FixTests(unittest.TestCase):
    def setUp(self):
        store.DEVICES_FILE.parent.mkdir(parents=True, exist_ok=True)
        store.save_devices([])

    def test_adb_long_listing(self):
        out = "List of devices attached\nR58M123             device usb:1-1 model:X\n"
        self.assertEqual(app.adb_state(out), "device")
        self.assertEqual(app.adb_state("List of devices attached\nR58   unauthorized usb:1\n"), "unauthorized")
        self.assertEqual(app.adb_state("List of devices attached\n\n"), "")

    def test_partition_count(self):
        text = "(bootloader) partition-size:boot: 0x1\n(bootloader) partition-size:system: 0x2\n"
        self.assertEqual(reader_core.report_from_fastboot(text).system["عدد الأقسام المقروءة"], "2")

    def test_corrupt_file_is_kept(self):
        store.DEVICES_FILE.write_text("{broken", encoding="utf-8")
        store.add_device({"model": "x"})
        kept = list(store.DEVICES_FILE.parent.glob("devices.json.corrupt-*"))
        self.assertTrue(any(p.read_text(encoding="utf-8") == "{broken" for p in kept))

    def test_concurrent_adds(self):
        threads = [threading.Thread(target=store.add_device, args=({"model": "m"},)) for _ in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(store.load_devices()), 30)

    def test_bad_arb_does_not_crash(self):
        self.assertFalse(app.preview({"action": "flash_boot", "arb_device": "1.5", "arb_firmware": "2"})["ok"])

    def test_csv_blocks_formulas(self):
        self.assertIn("'=1+1", app.devices_csv([{"customer_name": "=1+1"}]))

    def test_foreign_host_rejected(self):
        server = app.make_server(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/api/devices"
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(urllib.request.Request(url, headers={"Host": "evil.example"}), timeout=5)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            server.shutdown()
            server.server_close()

    def test_delete_keeps_copy_and_restore_merges(self):
        device = store.add_device({"model": "x"})
        backup = store.load_devices()
        self.assertTrue(store.delete_device(device["id"]))
        self.assertIn(device["id"], (store.DATA_DIR / "deleted.json").read_text(encoding="utf-8"))
        self.assertEqual(store.restore_devices(backup)["added"], 1)
        self.assertEqual(store.restore_devices(backup)["skipped"], 1)

    def test_restore_rejects_bad_ids(self):
        self.assertEqual(store.restore_devices([{"id": "');alert(1)//"}, 5])["invalid"], 2)


if __name__ == "__main__":
    unittest.main()
