"""اختبارات v0.28: قسم «أوضاع الجهاز».

القواعد اللي بنحرسها:
- إعادة تشغيل بس: كل أمر لازم يبدأ بـ`reboot`، ومفيش flash/erase/wipe/format/unlock.
- كل عملية بتتسجل في سجل الأدلة (الوضع + الوقت + السيريال).
- بعد التنفيذ بنقرا الحالة تاني، ولو ADB قطع بنقول للمستخدم هو في أنهي وضع.
- الفشل بيظهر بسببه الحقيقي (كود الخروج + stderr).
"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v31-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import device_modes  # noqa: E402
import ios_modes  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
app.MODE_WAIT_SECONDS = 0   # مفيش استنى في الاختبارات
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

CONNECTED = {"found": True, "path": "/abs/adb", "source": "x", "error": "", "server_ok": True,
             "serial": "R58M00000AB", "state": "device", "connected": True, "raw": "",
             "timed_out": False, "port": 5037}
DISCONNECTED = dict(CONNECTED, connected=False, state="", serial="")
ADB_PATH = "/abs/adb"


def _patch(run_result=None, statuses=None, side_effect=None):
    statuses = list(statuses or [CONNECTED])
    calls = {"n": 0}

    def status(*a, **k):
        index = min(calls["n"], len(statuses) - 1)
        calls["n"] += 1
        return statuses[index]

    return (
        mock.patch.object(app.adb_tools, "resolve",
                          return_value={"found": True, "path": ADB_PATH,
                                        "source": "x", "error": ""}),
        mock.patch.object(app.adb_tools, "status", side_effect=status),
        mock.patch.object(app.adb_tools, "run",
                          side_effect=side_effect) if side_effect else
        mock.patch.object(app.adb_tools, "run", return_value=run_result),
    )


OK = {"ok": True, "stdout": "", "stderr": "", "returncode": 0}


class ModeCommandTests(unittest.TestCase):
    def test_every_mode_is_a_reboot_only(self):
        for mode in device_modes.MODES:
            args = device_modes.mode_command(mode)
            self.assertEqual(args[0], "reboot", mode)
            joined = " ".join(args).lower()
            for bad in ("flash", "erase", "wipe", "format", "unlock", "sideload"):
                self.assertNotIn(bad, joined, f"{mode}: {bad}")
            self.assertNotIn("adb", args, mode)

    def test_the_five_modes_he_asked_for(self):
        for mode in ("download", "recovery", "bootloader", "edl", "mtk"):
            self.assertIn(mode, device_modes.MODES)
        self.assertEqual(device_modes.mode_command("download"), ("reboot", "download"))
        self.assertEqual(device_modes.mode_command("recovery"), ("reboot", "recovery"))
        self.assertEqual(device_modes.mode_command("bootloader"), ("reboot", "bootloader"))
        self.assertEqual(device_modes.mode_command("edl"), ("reboot", "edl"))
        # MTK بيجرّب edl الأول زي ما محمد طلب
        self.assertEqual(device_modes.mode_command("mtk"), ("reboot", "edl"))

    def test_unknown_mode_refused(self):
        for bad in ("", "wipe", "flash", "recovery; rm -rf /"):
            with self.assertRaises(ValueError, msg=bad):
                device_modes.mode_command(bad)


class RunTests(unittest.TestCase):
    def test_download_reboots_and_logs(self):
        p1, p2, p3 = _patch(OK, statuses=[CONNECTED, DISCONNECTED])
        with p1, p2, p3 as runner:
            result = app.device_mode("download")
        self.assertTrue(result["ok"])
        argv = runner.call_args[0][0]
        self.assertEqual(argv, [ADB_PATH, "reboot", "download"])
        self.assertFalse(result["connected"])
        self.assertIn("وضع الداونلود", result["message"])
        self.assertIn("Odin", result["message"])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = [e for e in entries if "device-mode" in json.dumps(e)]
        self.assertTrue(logged)
        text = json.dumps(logged[-1])
        self.assertIn("download", text)
        self.assertIn("R58M00000AB", text)      # السيريال
        self.assertIn("at", text)            # الوقت

    def test_recovery_and_bootloader_messages(self):
        for mode, needle in (("recovery", "الريكفري"), ("bootloader", "البوتلودر")):
            p1, p2, p3 = _patch(OK, statuses=[CONNECTED, DISCONNECTED])
            with p1, p2, p3:
                result = app.device_mode(mode)
            self.assertTrue(result["ok"])
            self.assertIn(needle, result["message"])

    def test_edl_message_mentions_driver_and_nck(self):
        p1, p2, p3 = _patch(OK, statuses=[CONNECTED, DISCONNECTED])
        with p1, p2, p3:
            result = app.device_mode("edl")
        self.assertIn("9008", result["message"])
        self.assertIn("NCK", result["message"])

    def test_edl_refused_gives_the_clear_message(self):
        fail = {"ok": False, "stdout": "", "stderr": "error: device does not support edl",
                "returncode": 1, "error": ""}
        p1, p2, p3 = _patch(fail, statuses=[CONNECTED])
        with p1, p2, p3:
            result = app.device_mode("edl")
        self.assertFalse(result["ok"])
        self.assertIn("test points", result["error"])

    def test_mtk_failure_gives_manual_steps(self):
        fail = {"ok": False, "stdout": "", "stderr": "error: closed", "returncode": 1, "error": ""}
        p1, p2, p3 = _patch(fail, statuses=[CONNECTED])
        with p1, p2, p3:
            result = app.device_mode("mtk")
        self.assertFalse(result["ok"])
        self.assertTrue(result["steps"])
        joined = " ".join(result["steps"])
        for needle in ("زرار الصوت", "Preloader", "USB"):
            self.assertIn(needle, joined)
        self.assertIn("MTKClient", result["limits"])
        self.assertIn("closed", result["output"])

    def test_failure_reports_exit_code_and_stderr(self):
        fail = {"ok": False, "stdout": "", "stderr": "error: no devices/emulators found",
                "returncode": 1, "error": ""}
        p1, p2, p3 = _patch(fail, statuses=[CONNECTED])
        with p1, p2, p3:
            result = app.device_mode("recovery")
        self.assertFalse(result["ok"])
        self.assertEqual(result["returncode"], 1)
        self.assertIn("no devices", result["error"])

    def test_no_device_gives_a_clear_reason(self):
        p1, p2, p3 = _patch(OK, statuses=[DISCONNECTED])
        with p1, p2, p3 as runner:
            result = app.device_mode("download")
        self.assertFalse(result["ok"])
        self.assertIn("مفيش جهاز متصل", result["error"])
        runner.assert_not_called()

    def test_still_connected_says_wait(self):
        p1, p2, p3 = _patch(OK, statuses=[CONNECTED, CONNECTED])
        with p1, p2, p3:
            result = app.device_mode("bootloader")
        self.assertTrue(result["connected"])
        self.assertIn("لسه متصل", result["message"])


class PortCheckTests(unittest.TestCase):
    def _usb(self, devices):
        return {"ran": True, "platform": "windows", "devices": devices, "error": ""}

    def test_edl_driver_present(self):
        devices = [{"vid": 0x05C6, "pid": 0x9008, "vendor": "Qualcomm"}]
        with mock.patch.object(app.usb_scan, "read_windows_usb", return_value=self._usb(devices)):
            result = app.port_check("edl")
        self.assertTrue(result["present"])
        self.assertIn("9008", result["text"])

    def test_edl_driver_missing(self):
        with mock.patch.object(app.usb_scan, "read_windows_usb", return_value=self._usb([])):
            result = app.port_check("edl")
        self.assertFalse(result["present"])
        self.assertIn("QDLoader", result["text"])

    def test_mtk_port_present(self):
        devices = [{"vid": 0x0E8D, "pid": 0x2000, "vendor": "MediaTek"}]
        with mock.patch.object(app.usb_scan, "read_windows_usb", return_value=self._usb(devices)):
            result = app.port_check("mtk")
        self.assertTrue(result["present"])
        self.assertIn("MTK", result["text"])

    def test_not_windows(self):
        usb = {"ran": False, "platform": "other", "devices": [], "error": "ويندوز بس"}
        with mock.patch.object(app.usb_scan, "read_windows_usb", return_value=usb):
            result = app.port_check("mtk")
        self.assertFalse(result["ok"])
        self.assertIn("ويندوز", result["text"])


class IosTests(unittest.TestCase):
    """الآيفون: قراءة الوضع، دخول Recovery، وDFU بالأزرار (مفيش restore)."""

    def _state(self, tools, answers):
        def fake_run_tool(name, args, timeout=25):
            for needle, reply in answers:
                if needle == name:
                    return reply
            return {"ok": False, "stdout": "", "stderr": "", "error": f"{name} مش متسطّب"}

        with mock.patch.object(app.shutil, "which",
                               side_effect=lambda name: "/abs/" + name if tools.get(name) else None), \
             mock.patch.object(app, "_run_tool", side_effect=fake_run_tool):
            return app.ios_state()

    def test_normal_mode_reads_serial_and_model(self):
        tools = {"idevice_id": True, "ideviceinfo": True}
        answers = [("idevice_id", {"ok": True, "stdout": "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567\n"}),
                   ("ideviceinfo", {"ok": True, "stdout": "iPhone10,3\n"})]
        result = self._state(tools, answers)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "normal")
        self.assertEqual(result["model"], "iPhone10,3")
        self.assertTrue(result["can_enter_recovery"])

    def test_recovery_mode_from_irecovery(self):
        tools = {"idevice_id": True, "irecovery": True}
        answers = [("idevice_id", {"ok": True, "stdout": ""}),
                   ("irecovery", {"ok": True, "stdout": "MODE: Recovery\nPRODUCT: iPhone9,1\n"})]
        result = self._state(tools, answers)
        self.assertEqual(result["mode"], "recovery")
        self.assertFalse(result["can_enter_recovery"])

    def test_dfu_mode(self):
        tools = {"idevice_id": True, "irecovery": True}
        answers = [("idevice_id", {"ok": True, "stdout": ""}),
                   ("irecovery", {"ok": True, "stdout": "MODE: DFU\nPRODUCT: iPhone10,6\n"})]
        result = self._state(tools, answers)
        self.assertEqual(result["mode"], "dfu")
        self.assertIn("DFU", result["message"])

    def test_no_tools_gives_install_hint_not_silence(self):
        result = self._state({}, [])
        self.assertFalse(result["ok"])
        self.assertIn("libimobiledevice", result["error"])
        self.assertIn("idevice_id", result["error"])

    def test_dfu_steps_follow_the_model(self):
        self.assertEqual(ios_modes.dfu_group("iPhone10,3"), "iphone8")
        self.assertEqual(ios_modes.dfu_group("iPhone9,1"), "iphone7")
        self.assertEqual(ios_modes.dfu_group("iPhone8,1"), "iphone6")
        steps = ios_modes.dfu_steps("iPhone10,3")
        self.assertEqual(steps["group"], "iphone8")
        self.assertTrue(any("الصوت الأسفل" in st["text"] for st in steps["steps"]))
        self.assertIn("مش بيتدخل بأمر", steps["note"])

    def test_every_dfu_step_has_a_duration(self):
        for model in ("iPhone10,3", "iPhone9,1", "iPhone8,1"):
            steps = ios_modes.dfu_steps(model)["steps"]
            self.assertTrue(steps, model)
            for st in steps:
                self.assertIn("text", st)
                self.assertIsInstance(st["seconds"], int)
                self.assertGreaterEqual(st["seconds"], 1)
            # آخر خطوة لازم تكون «افحص الحالة»
            self.assertIn("افحص", steps[-1]["text"])

    def test_guided_flow_ui(self):
        # خطوة بمؤقت، وتحقق تلقائي بعد كل خطوة، وتنبيه لو خرج بدري
        self.assertIn("function dfuStart(", INDEX)
        self.assertIn("function dfuVerify(", INDEX)
        self.assertIn("بيتحقق", INDEX)
        self.assertIn("خرجت بدري", INDEX)
        self.assertIn("ابدأ الخطوة", INDEX)
        self.assertIn("ابدأ من الأول", INDEX)
        self.assertIn("dfuReset()", INDEX)

    def test_udid_validation(self):
        self.assertTrue(ios_modes.valid_udid("0a1b2c3d4e5f60718293a4b5c6d7e8f901234567"))
        for bad in ("", "x; rm -rf /", "../../etc", "abc"):
            self.assertFalse(ios_modes.valid_udid(bad), bad)
            with self.assertRaises(ValueError):
                ios_modes.recovery_command(bad)

    def test_recovery_command_shape(self):
        args = ios_modes.recovery_command("0a1b2c3d4e5f60718293a4b5c6d7e8f901234567")
        self.assertEqual(args[0], "ideviceenterrecovery")
        self.assertEqual(len(args), 2)

    def test_enter_recovery_success_logs(self):
        udid = "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567"
        state = {"ok": True, "mode": "normal", "can_enter_recovery": True,
                 "tools": {"ideviceenterrecovery": True, "idevice_id": True}, "message": ""}

        def fake_run_tool(name, args, timeout=25):
            if name == "idevice_id":
                return {"ok": True, "stdout": udid + "\n"}
            return {"ok": True, "stdout": "Recovery Mode", "stderr": "", "returncode": 0}

        with mock.patch.object(app, "ios_state", return_value=state), \
             mock.patch.object(app, "_run_tool", side_effect=fake_run_tool):
            result = app.ios_recovery()
        self.assertTrue(result["ok"])
        self.assertIn("Recovery", result["message"])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = [e for e in entries if "ios-recovery" in json.dumps(e)]
        self.assertTrue(logged)
        self.assertIn("at", json.dumps(logged[-1]))

    def test_enter_recovery_without_tool_says_what_to_install(self):
        state = {"ok": True, "mode": "normal", "can_enter_recovery": True,
                 "tools": {"ideviceenterrecovery": False}, "message": ""}
        with mock.patch.object(app, "ios_state", return_value=state):
            result = app.ios_recovery()
        self.assertFalse(result["ok"])
        self.assertIn("ideviceenterrecovery", result["error"])
        self.assertIn("libimobiledevice", result["error"])

    def test_enter_recovery_needs_a_normal_device(self):
        state = {"ok": True, "mode": "dfu", "can_enter_recovery": False,
                 "tools": {"ideviceenterrecovery": True}, "message": "الجهاز في DFU"}
        with mock.patch.object(app, "ios_state", return_value=state):
            result = app.ios_recovery()
        self.assertFalse(result["ok"])
        self.assertIn("مفيش آيفون في الوضع العادي", result["error"])

    def test_only_read_and_enter_tools(self):
        """أدوات الآيفون المسموحة بس — ومفيش أي أمر restore/erase/wipe/format."""
        allowed = {"idevice_id", "ideviceinfo", "ideviceenterrecovery", "irecovery"}
        code = (ROOT / "ios_modes.py").read_text(encoding="utf-8")
        for name in re.findall(r'"(idevice[a-z]+|irecovery)"', code):
            self.assertIn(name, allowed)
        app_code = (ROOT / "app.py").read_text(encoding="utf-8")
        for name in re.findall(r'_run_tool\("([a-z]+)"', app_code):
            self.assertIn(name, allowed, name)
        udid = "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567"
        joined = " ".join(ios_modes.recovery_command(udid)).lower()
        for bad in ("restore", "erase", "wipe", "format"):
            self.assertNotIn(bad, joined)

    def test_ui_has_iphone_controls(self):
        self.assertIn("iosState()", INDEX)
        self.assertIn("iosAskRecovery()", INDEX)
        self.assertIn("ideviceenterrecovery", INDEX)
        self.assertIn("dfuStart(", INDEX)
        self.assertIn("خرجت بدري", INDEX)
        self.assertIn("/api/ios/state", INDEX)
        self.assertIn("/api/ios/recovery", INDEX)


class UiTests(unittest.TestCase):
    def test_section_exists_with_five_buttons(self):
        self.assertIn('id="sec-modes"', INDEX)
        self.assertIn('data-sec="sec-modes"', INDEX)
        for mode in ("download", "recovery", "bootloader", "edl", "mtk"):
            self.assertIn("modeAsk('%s')" % mode, INDEX)

    def test_confirmation_before_every_mode(self):
        self.assertIn("MODE_CONFIRM", INDEX)
        self.assertIn("متأكد إنك عايز تشغّل", INDEX)
        self.assertIn("إعادة تشغيل بس", INDEX)

    def test_after_state_messages_in_ui(self):
        self.assertIn("وضع الداونلود", INDEX)
        self.assertIn("Odin", INDEX)
        self.assertIn("QDLoader 9008", INDEX)
        self.assertIn("MTKClient", INDEX)

    def test_port_check_buttons(self):
        self.assertIn("portCheck('edl')", INDEX)
        self.assertIn("portCheck('mtk')", INDEX)
        self.assertIn("/api/device/' + (kind === 'mtk' ? 'mtk-port' : 'edl-driver')", INDEX)

    def test_version(self):
        # v0.28 هو أساس قسم أوضاع الجهاز — الإصدار الحالي ممكن يكون أحدث
        parts = tuple(int(x) for x in app.VERSION.split("."))
        self.assertGreaterEqual(parts, (0, 28, 0))
        self.assertIn("أوضاع الجهاز", INDEX)


if __name__ == "__main__":
    unittest.main()
