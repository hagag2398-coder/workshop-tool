import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from reader_core import ALLOWED_COMMANDS, command

GOOD = {"action": "format_userdata", "owner_consent": True, "backup_done": True,
        "typed_confirmation": "أؤكد", "device_codename": "merlin",
        "firmware_codename": "merlin", "region": "global",
        "arb_device": 2, "arb_firmware": 2}

class WorkshopTests(unittest.TestCase):
    def test_allowlist_read_only(self):
        joined = " ".join(" ".join(c) for c in ALLOWED_COMMANDS.values())
        for w in ("erase", "flash", "reboot", "install", "format", "oem", "unlock"):
            self.assertNotIn(w, joined)
        with self.assertRaises(ValueError):
            command("fastboot_erase")

    def test_preview_never_executes(self):
        r = app.preview(GOOD)
        self.assertTrue(r["ok"]); self.assertFalse(r["executed"]); self.assertTrue(r["simulated"])
        self.assertEqual(r["command"], "fastboot erase userdata")

    def test_gates_block(self):
        for key, bad in [("owner_consent", False), ("backup_done", False),
                         ("typed_confirmation", "yes"), ("firmware_codename", "other"),
                         ("region", ""), ("arb_firmware", 1)]:
            p = dict(GOOD); p[key] = bad
            r = app.preview(p)
            self.assertFalse(r["ok"], key); self.assertFalse(r["executed"])

    def test_unknown_action_blocked(self):
        p = dict(GOOD); p["action"] = "bypass_hello"
        self.assertFalse(app.preview(p)["ok"])

    def test_scan_graceful_without_tools(self):
        r = app.scan()
        self.assertIn(r["state"], ("tools-missing", "no-device", "adb", "fastboot"))
        self.assertTrue(r["safe_next_step"])

if __name__ == "__main__":
    unittest.main()
