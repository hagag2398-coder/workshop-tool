"""اختبارات v0.3: سجل الوحدات (module registry) واكتشاف الأدوات المتقدمة.

القاعدة اللي بنختبرها: كل وحدة معروضة، وكل أوامرها قراءة بس، ومفيش أي تنفيذ.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v03-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "evidence-log.jsonl")

import app  # noqa: E402
from modules_data import MODULES  # noqa: E402

DANGEROUS = ("flash", "erase", "format", "wipe", "unlock", "frp", "set_active",
             "reboot", "oem", "delete", "install")


class RegistryTests(unittest.TestCase):
    def test_required_fields(self):
        for m in MODULES:
            for field in ("id", "tab", "name", "vendor", "purpose", "license", "detect", "install"):
                self.assertIn(field, m, f"{m.get('id')} ناقصه {field}")
            self.assertTrue(m["detect"], m["id"])
            self.assertTrue(m["install"], m["id"])

    def test_tabs_are_the_agreed_ones(self):
        tabs = {m["tab"] for m in MODULES}
        self.assertEqual(tabs, {"adb", "mediatek", "qualcomm", "samsung", "iphone"})

    def test_ids_unique(self):
        ids = [m["id"] for m in MODULES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_commands_are_read_only(self):
        for m in MODULES:
            for cmd in m.get("read_commands", []):
                # --no-reboot بيقول للأداة ما تعملش ريستارت، فمش أمر خطير
                low = cmd.lower().replace("--no-reboot", "")
                for word in DANGEROUS:
                    self.assertNotIn(word, low, f"{m['id']}: أمر خطير في القائمة: {cmd}")

    def test_vendors_covered(self):
        by_tab = {}
        for m in MODULES:
            by_tab.setdefault(m["tab"], set()).add(m["id"])
        self.assertIn("mtkclient", by_tab["mediatek"])
        self.assertIn("edl", by_tab["qualcomm"])
        self.assertIn("heimdall", by_tab["samsung"])
        self.assertIn("platform-tools", by_tab["adb"])

    def test_no_execution_flag(self):
        for m in app.module_status():
            self.assertEqual(m["execution"], "disabled-v0.3")
            self.assertIn("installed", m)
            self.assertIsInstance(m["installed"], bool)
            if not m["installed"]:
                self.assertTrue(m["missing"], m["id"])


class ServerModuleTests(unittest.TestCase):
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

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_modules_endpoint(self):
        body = self.get("/api/modules")
        self.assertEqual(body["execution"], "disabled-v0.3")
        self.assertEqual(len(body["modules"]), len(MODULES))
        for m in body["modules"]:
            self.assertIn("installed", m)
            self.assertIn("missing", m)

    def test_status_lists_modules(self):
        body = self.get("/api/status")
        self.assertEqual(body["modules_total"], len(MODULES))
        self.assertIsInstance(body["modules_installed"], list)
        self.assertEqual(body["destructive_execution"], "disabled-simulated-only")


if __name__ == "__main__":
    unittest.main()
