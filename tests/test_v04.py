"""اختبارات v0.4: مدير الدرايفرات (سجل، فحص، ملفات، تثبيت بضوابط)."""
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

TMP = tempfile.mkdtemp(prefix="workshop-test-v04-")
DRV = Path(TMP) / "drivers"
DRV.mkdir(parents=True, exist_ok=True)
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "evidence-log.jsonl")
os.environ["WORKSHOP_DRIVERS_DIR"] = str(DRV)

import app  # noqa: E402
import drivers_manager as dm  # noqa: E402

# ممكن تكون الوحدة اتحمّلت قبل كده من اختبار تاني، فبنثبّت المسار هنا صراحة
dm.DRIVERS_DIR = DRV
from drivers_data import DRIVERS, WARNING  # noqa: E402


class RegistryTests(unittest.TestCase):
    def test_fields(self):
        for d in DRIVERS:
            for field in ("id", "vendor", "name", "purpose", "official_url", "official_name",
                          "keywords", "hwids", "notes"):
                self.assertIn(field, d, d.get("id"))
            self.assertTrue(d["official_url"].startswith("https://"), d["id"])
            self.assertTrue(d["keywords"], d["id"])

    def test_ids_unique_and_vendors_covered(self):
        ids = [d["id"] for d in DRIVERS]
        self.assertEqual(len(ids), len(set(ids)))
        vendors = " ".join(d["vendor"].lower() for d in DRIVERS)
        for v in ("mediatek", "qualcomm", "samsung", "unisoc"):
            self.assertIn(v, vendors)

    def test_warning_present(self):
        self.assertIn("مصدر مش معروف", WARNING)

    def test_no_driver_files_bundled(self):
        root = Path(__file__).resolve().parents[1]
        bundled = [p.name for p in (root / "drivers").iterdir()
                   if p.suffix.lower() in {".exe", ".msi", ".inf"}]
        self.assertEqual(bundled, [], "مفيش ملف درايفر يتضمّن جوه البرنامج")


class ScanTests(unittest.TestCase):
    def test_scan_matches_the_system(self):
        """على غير ويندوز الفحص بيقول «غير معروفة»؛ على ويندوز بيجرّب يقرا فعلًا."""
        result = dm.scan()
        self.assertEqual(result["platform"], "windows" if os.name == "nt" else "other")
        self.assertTrue(result["note"])
        self.assertEqual(len(result["drivers"]), len(DRIVERS))
        if os.name == "nt":
            for d in result["drivers"]:
                self.assertIn(d["status"], ("installed", "missing", "unknown"))
        else:
            self.assertFalse(result["ran"])
            for d in result["drivers"]:
                self.assertEqual(d["status"], "unknown")


class FileTests(unittest.TestCase):
    def setUp(self):
        for p in DRV.iterdir():
            if p.is_file():
                p.unlink()

    def test_lists_only_allowed_extensions(self):
        (DRV / "good.inf").write_bytes(b"[Version]\n")
        (DRV / "setup.exe").write_bytes(b"MZ")
        (DRV / "notes.txt").write_text("x", encoding="utf-8")
        (DRV / ".gitkeep").write_text("", encoding="utf-8")
        names = [f["name"] for f in dm.list_files()]
        self.assertEqual(sorted(names), ["good.inf", "setup.exe"])
        entry = [f for f in dm.list_files() if f["name"] == "good.inf"][0]
        self.assertEqual(len(entry["sha256"]), 64)


class InstallGuardTests(unittest.TestCase):
    def setUp(self):
        for p in DRV.iterdir():
            if p.is_file():
                p.unlink()
        (DRV / "good.inf").write_bytes(b"[Version]\n")

    def test_rejects_bad_name(self):
        for bad in ("../evil.exe", "sub/evil.exe", "a\"b.exe", ""):
            r = dm.install(bad, dm.CONFIRM_WORD, True)
            self.assertFalse(r["ok"], bad)

    def test_requires_typed_confirmation(self):
        r = dm.install("good.inf", "أيوه", True)
        self.assertFalse(r["ok"])
        self.assertIn("أؤكد", r["error"])

    def test_requires_admin_ack(self):
        r = dm.install("good.inf", dm.CONFIRM_WORD, False)
        self.assertFalse(r["ok"])

    def test_rejects_missing_file(self):
        r = dm.install("nope.inf", dm.CONFIRM_WORD, True)
        self.assertFalse(r["ok"])
        self.assertIn("غير موجود", r["error"])

    def test_rejects_extension(self):
        (DRV / "notes.txt").write_text("x", encoding="utf-8")
        r = dm.install("notes.txt", dm.CONFIRM_WORD, True)
        self.assertFalse(r["ok"])
        self.assertIn("مش مسموح", r["error"])

    def test_no_execution_off_windows(self):
        r = dm.install("good.inf", dm.CONFIRM_WORD, True)
        if os.name == "nt":
            self.skipTest("بنجرب ده على غير ويندوز")
        self.assertFalse(r["ok"])
        self.assertIn("ويندوز", r["error"])

    def test_command_shapes(self):
        inf = dm.build_command(DRV / "good.inf")
        self.assertIn("pnputil", " ".join(inf))
        self.assertIn("/install", " ".join(inf))
        msi = dm.build_command(DRV / "setup.msi")
        self.assertIn("msiexec", " ".join(msi))
        exe = dm.build_command(DRV / "setup.exe")
        self.assertIn("setup.exe", " ".join(exe))
        if not dm.is_admin():
            joined = " ".join(inf)
            self.assertIn("-Verb RunAs", joined)


class ServerDriverTests(unittest.TestCase):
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

    def post(self, path, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def test_drivers_endpoint(self):
        body = self.get("/api/drivers")
        self.assertEqual(body["downloads_from_program"], "none-links-only")
        self.assertTrue(body["warning"])
        self.assertEqual(len(body["drivers"]), len(DRIVERS))
        self.assertIn("files", body)
        self.assertIn("drivers_dir", body)

    def test_install_rejected_without_confirmation(self):
        status, body = self.post("/api/drivers/install", {"file": "good.inf"})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])


if __name__ == "__main__":
    unittest.main()
