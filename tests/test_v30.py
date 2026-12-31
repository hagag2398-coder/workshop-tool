"""اختبارات v0.27: كاشف الإعلانات المزعجة + تعطيل/حذف تطبيقات المستخدم.

القواعد اللي بنحرسها:
- القراءة لتطبيقات المستخدم بس (`-3`)، وتطبيقات النظام ممنوعة تمامًا في التنفيذ.
- الأسباب بالعربي، والمشبوهين فوق.
- اسم الحزمة بيتحقق منه، ومفيش أي أمر من الصفحة بيتنفّذ زي ما هو.
- كل عملية بتتسجل في سجل الأدلة.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v30-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ["WORKSHOP_LOG_FILE"] = os.path.join(TMP, "log.jsonl")

import ads_scan  # noqa: E402
import app  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

THIRD = """package:/data/app/~~abc/com.evilads.flash/base.apk=com.evilads.flash
package:/data/app/~~def/com.whatsapp/base.apk=com.whatsapp
package:/data/app/~~ghi/com.random.game/base.apk=com.random.game
"""
INSTALLERS = """package:com.evilads.flash installer=null
package:com.whatsapp installer=com.android.vending
package:com.random.game installer=com.android.vending
"""
OVERLAYS = """###OP com.evilads.flash
AppOp #45: SYSTEM_ALERT_WINDOW
  default: deny
  allow
###OP com.whatsapp
AppOp #45: SYSTEM_ALERT_WINDOW
  default: deny
###OP com.random.game
AppOp #45: SYSTEM_ALERT_WINDOW
  default: deny
"""
LAUNCHER = """priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
  com.whatsapp/.Main
"""
CONNECTED = {"found": True, "path": "/abs/adb", "source": "x", "error": "", "server_ok": True,
             "serial": "R58M00000AB", "state": "device", "connected": True, "raw": "",
             "timed_out": False, "port": 5037}


def setUpModule():
    store.DATA_DIR = Path(TMP)
    store.DEVICES_FILE = Path(TMP) / "devices.json"


class ParseTests(unittest.TestCase):
    def test_third_party_paths(self):
        third = ads_scan.parse_third_party(THIRD)
        self.assertIn("com.evilads.flash", third)
        self.assertTrue(third["com.evilads.flash"].endswith("base.apk"))

    def test_installers(self):
        inst = ads_scan.parse_installers(INSTALLERS)
        self.assertEqual(inst["com.whatsapp"], "com.android.vending")
        self.assertEqual(inst["com.evilads.flash"], "null")

    def test_overlays(self):
        ops = ads_scan.parse_overlays(OVERLAYS)
        self.assertTrue(ops["com.evilads.flash"])
        self.assertFalse(ops["com.whatsapp"])

    def test_launcher(self):
        self.assertIn("com.whatsapp", ads_scan.parse_launcher(LAUNCHER))

    def test_details(self):
        text = "android.permission.POST_NOTIFICATIONS: granted=true\nNotificationListener: com.x/.Svc\n"
        info = ads_scan.parse_details(text)
        self.assertTrue(info["notifications"])
        self.assertTrue(info["listener"])


class SuspicionTests(unittest.TestCase):
    """قاعدة الاشتباه الجديدة: علامات قوية بس اللي تعلّم «مشبوه».

    القوية: فوق التطبيقات / إشعارات+مفيش أيقونة / تثبيت قريب+مفيش أيقونة.
    الضعيفة (من بره المتجر، مفيش أيقونة لوحدها) بتبقى معلومات رمادية.
    """

    def _apps(self, icons=None, details=None):
        third = ads_scan.parse_third_party(THIRD)
        launcher = ads_scan.parse_launcher(LAUNCHER)
        if icons is None:
            icons = ads_scan.launcher_map(third.keys(), launcher, True)
        return ads_scan.scan_payload(third, ads_scan.parse_installers(INSTALLERS),
                                     ads_scan.parse_overlays(OVERLAYS), icons, details)

    def _by_pkg(self, **kwargs):
        return {a["package"]: a for a in self._apps(**kwargs)}

    def test_overlay_is_the_strong_signal(self):
        apps = self._by_pkg()
        self.assertEqual(apps["com.evilads.flash"]["reasons"], ["بيظهر فوق التطبيقات"])
        self.assertTrue(apps["com.evilads.flash"]["suspicious"])

    def test_missing_store_is_a_note_not_a_warning(self):
        apps = self._by_pkg()
        evil = apps["com.evilads.flash"]
        self.assertNotIn("اتثبت من بره المتجر", evil["reasons"])
        self.assertIn("مصدر التثبيت مش معروف", evil["notes"])   # installer=null

    def test_unknown_installer_is_not_sideloaded(self):
        apps = self._by_pkg()
        self.assertEqual(apps["com.evilads.flash"]["installer_state"], "unknown")
        self.assertEqual(apps["com.whatsapp"]["installer_state"], "store")

    def test_other_installer_is_sideload_note(self):
        third = {"com.weird.app": "/data/app/x.apk"}
        icons = {"com.weird.app": True}
        apps = ads_scan.scan_payload(third, {"com.weird.app": "com.some.tool"}, {}, icons)
        self.assertEqual(apps[0]["installer_state"], "sideload")
        self.assertIn("مصدر التثبيت مش متجر معروف", apps[0]["notes"])
        self.assertFalse(apps[0]["suspicious"])          # لوحده مش تنبيه
        self.assertEqual(apps[0]["reasons"], [])

    def test_icon_alone_is_not_a_warning(self):
        apps = self._by_pkg()
        game = apps["com.random.game"]
        self.assertFalse(game["suspicious"])
        self.assertIn("مفيش له أيقونة في اللانشر", game["notes"])

    def test_icon_unknown_is_not_missing(self):
        # الأمر رجع فاضي (أندرويد ١٠) → None، ومفيش تنبيه «مفيش أيقونة»
        third = ads_scan.parse_third_party(THIRD)
        icons = ads_scan.launcher_map(third.keys(), set(), False)
        apps = {a["package"]: a for a in ads_scan.scan_payload(
            third, ads_scan.parse_installers(INSTALLERS),
            ads_scan.parse_overlays(OVERLAYS), icons)}
        self.assertIsNone(apps["com.random.game"]["has_icon"])
        self.assertIn("فحص الأيقونة مش متاح على الجهاز ده", apps["com.random.game"]["notes"])
        self.assertEqual(apps["com.random.game"]["reasons"], [])

    def test_icon_plus_notifications_is_a_warning(self):
        details = {"com.random.game": {"notifications": True, "listener": False, "installed": None}}
        apps = self._by_pkg(details=details)
        self.assertIn("بيقرا الإشعارات ومفيش له أيقونة", apps["com.random.game"]["reasons"])
        self.assertTrue(apps["com.random.game"]["suspicious"])

    def test_icon_plus_listener_is_a_warning(self):
        details = {"com.random.game": {"notifications": False, "listener": True, "installed": None}}
        apps = self._by_pkg(details=details)
        self.assertTrue(apps["com.random.game"]["suspicious"])

    def test_icon_plus_recent_install_is_a_warning(self):
        from datetime import datetime, timedelta
        details = {"com.random.game": {"notifications": False, "listener": False,
                                       "installed": datetime.now() - timedelta(days=3)}}
        apps = self._by_pkg(details=details)
        self.assertIn("اتثبت قريب ومفيش له أيقونة", apps["com.random.game"]["reasons"])

    def test_old_install_with_icon_stays_quiet(self):
        from datetime import datetime, timedelta
        details = {"com.random.game": {"notifications": False, "listener": False,
                                       "installed": datetime.now() - timedelta(days=400)}}
        apps = self._by_pkg(details=details)
        self.assertFalse(apps["com.random.game"]["suspicious"])

    def test_notifications_with_icon_is_not_a_warning(self):
        details = {"com.whatsapp": {"notifications": True, "listener": False, "installed": None}}
        apps = self._by_pkg(details=details)
        self.assertFalse(apps["com.whatsapp"]["suspicious"])

    def test_suspicious_first(self):
        apps = self._apps()
        self.assertEqual(apps[0]["package"], "com.evilads.flash")
        self.assertTrue(apps[0]["suspicious"])

    def test_summary_counts_are_honest(self):
        s = ads_scan.summary(self._apps())
        self.assertEqual(s["total"], 3)
        self.assertEqual(s["suspicious"], 1)      # الظهور فوق التطبيقات بس
        self.assertEqual(s["overlay"], 1)
        self.assertEqual(s["no_icon"], 2)
        self.assertEqual(s["unknown_installer"], 1)
        self.assertTrue(s["icon_check_available"])

    def test_summary_says_when_icon_check_is_unavailable(self):
        third = ads_scan.parse_third_party(THIRD)
        icons = ads_scan.launcher_map(third.keys(), set(), False)
        s = ads_scan.summary(ads_scan.scan_payload(third, {}, {}, icons))
        self.assertFalse(s["icon_check_available"])
        self.assertEqual(s["no_icon"], 0)
        self.assertEqual(s["icon_unknown"], 3)

    def test_system_packages_are_flagged_as_system(self):
        apps = ads_scan.scan_payload({"com.android.settings": "/system/app/x.apk"}, {}, {}, {})
        self.assertTrue(apps[0]["system"])


class LauncherParseTests(unittest.TestCase):
    """شكل المخرجات الحقيقي على أندرويد ٩/١٠/١١+."""

    def test_brief_format(self):
        text = "2 activities found:\n  com.whatsapp/.Main\n  com.x.y/.A$B\n"
        self.assertEqual(ads_scan.parse_launcher(text), {"com.whatsapp", "com.x.y"})

    def test_full_format_with_package_name(self):
        text = ("  ActivityInfo:\n"
                "    packageName=com.whatsapp\n"
                "    name=com.whatsapp.Main\n")
        self.assertIn("com.whatsapp", ads_scan.parse_launcher(text))

    def test_headers_and_priorities_are_ignored(self):
        text = ("priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n"
                "2 activities found:\n")
        self.assertEqual(ads_scan.parse_launcher(text), set())

    def test_empty_output_means_unknown_not_missing(self):
        self.assertEqual(ads_scan.parse_launcher(""), set())
        self.assertIsNone(ads_scan.launcher_map(["com.a"], set(), False)["com.a"])
        self.assertIsNone(ads_scan.launcher_map(["com.a"], set(), True)["com.a"])
        self.assertFalse(ads_scan.launcher_map(["com.a"], {"com.b"}, True)["com.a"])

    def test_installer_states(self):
        self.assertEqual(ads_scan.installer_state(""), "unknown")
        self.assertEqual(ads_scan.installer_state("null"), "unknown")
        self.assertEqual(ads_scan.installer_state("com.android.vending"), "store")
        self.assertEqual(ads_scan.installer_state("com.some.sideload"), "sideload")

    def test_first_install_parsing(self):
        text = "firstInstallTime=2026-12-01 10:22:11"
        got = ads_scan.parse_install_date(text)
        self.assertIsNotNone(got)
        self.assertEqual(got.year, 2026)
        self.assertIsNone(ads_scan.parse_install_date("مفيش"))

    def test_alt_launcher_command_exists(self):
        self.assertIn("launcher_activities_alt", ads_scan._READ_COMMANDS)
        self.assertNotIn("--brief", ads_scan.read_command("launcher_activities_alt"))


def _android10_scan(n=20, launcher_text=""):
    """يحاكي جهاز أندرويد ١٠ (زي J6+): تطبيقات مسبقة، installer=null، واللانشر بيرجع فاضي."""
    pkgs = [f"com.vendor.preload{i}" for i in range(n)]
    third = "\n".join(f"package:/data/app/{p}/base.apk={p}" for p in pkgs) + "\n"
    inst = "\n".join(f"package:{p} installer=null" for p in pkgs) + "\n"
    ops = "\n".join(f"###OP {p}" for p in pkgs) + "\n"

    def fake_run(argv, timeout=60, label=""):
        cmd = " ".join(argv[1:])
        if "list packages -3 -f" in cmd:
            return {"ok": True, "stdout": third, "stderr": "", "returncode": 0}
        if "list packages -3 -i" in cmd:
            return {"ok": True, "stdout": inst, "stderr": "", "returncode": 0}
        if "SYSTEM_ALERT_WINDOW" in cmd:
            return {"ok": True, "stdout": ops, "stderr": "", "returncode": 0}
        if "query-activities" in cmd:
            return {"ok": True, "stdout": launcher_text, "stderr": "", "returncode": 0}
        return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}

    with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
         mock.patch.object(app.adb_tools, "resolve",
                           return_value={"found": True, "path": "/abs/adb",
                                         "source": "x", "error": ""}), \
         mock.patch.object(app.adb_tools, "run", side_effect=fake_run):
        return app.ads_scan_device()


class Android10Tests(unittest.TestCase):
    """اللي حصل عند الفني على J6+ (أندرويد ١٠): ٢٠ تطبيق كلهم اتعلّموا «مشبوه»."""

    def test_twenty_preinstalled_apps_are_not_all_suspicious(self):
        result = _android10_scan(20)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["apps"]), 20)
        self.assertEqual(result["summary"]["suspicious"], 0)
        for a in result["apps"]:
            self.assertFalse(a["suspicious"], a["package"])
            self.assertEqual(a["reasons"], [])

    def test_unknown_installer_is_reported_as_unknown(self):
        result = _android10_scan(5)
        for a in result["apps"]:
            self.assertEqual(a["installer_state"], "unknown")
            self.assertIn("مصدر التثبيت مش معروف", a["notes"])

    def test_icon_check_unavailable_is_said_out_loud(self):
        result = _android10_scan(5)
        self.assertFalse(result["icon_check_available"])
        self.assertFalse(result["summary"]["icon_check_available"])
        self.assertEqual(result["summary"]["no_icon"], 0)
        for a in result["apps"]:
            self.assertIsNone(a["has_icon"])
            self.assertIn("فحص الأيقونة مش متاح على الجهاز ده", a["notes"])

    def test_alt_launcher_command_is_tried_when_brief_is_empty(self):
        # --brief فاضي، والبديل بيرجّع نتيجة → الأيقونات تبقى معروفة
        alt_text = "  com.vendor.preload0/.Main\n"
        calls = []

        def fake_run(argv, timeout=60, label=""):
            cmd = " ".join(argv[1:])
            calls.append(cmd)
            if "list packages -3 -f" in cmd:
                return {"ok": True, "stdout": "package:/data/app/x/base.apk=com.vendor.preload0\n",
                        "stderr": "", "returncode": 0}
            if "list packages -3 -i" in cmd:
                return {"ok": True, "stdout": "package:com.vendor.preload0 installer=null\n",
                        "stderr": "", "returncode": 0}
            if "SYSTEM_ALERT_WINDOW" in cmd:
                return {"ok": True, "stdout": "###OP com.vendor.preload0\n", "stderr": "",
                        "returncode": 0}
            if "--brief" in cmd:
                return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}
            if "query-activities" in cmd:
                return {"ok": True, "stdout": alt_text, "stderr": "", "returncode": 0}
            return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}

        with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
             mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=fake_run):
            result = app.ads_scan_device()
        self.assertTrue(result["icon_check_available"])
        self.assertTrue(result["apps"][0]["has_icon"])
        self.assertTrue(any("--brief" in c for c in calls))
        self.assertTrue(any("query-activities" in c and "--brief" not in c for c in calls))

    def test_ui_explains_preinstalled_apps(self):
        self.assertIn("التطبيقات المسبقة من الشركة", INDEX)
        self.assertIn("مش مشكلة في حد ذاتها", INDEX)
        self.assertIn("المصدر مش معروف", INDEX)
        self.assertIn("فحص الأيقونات مش متاح", INDEX)


KNOWN_APPS = ("com.facebook.katana", "com.whatsapp", "com.google.android.youtube",
              "com.android.chrome")


class KnownAppTests(unittest.TestCase):
    """تطبيق معروف بيتعلّم «مشبوه» = فشل عندنا، مش إشارة (كلام الفني عن فيسبوك)."""

    def test_known_apps_are_never_suspicious_even_with_every_flag(self):
        third = {p: f"/data/app/{p}/base.apk" for p in KNOWN_APPS}
        installers = {p: "null" for p in KNOWN_APPS}
        overlays = {p: True for p in KNOWN_APPS}          # أسوأ حالة: فوق التطبيقات
        icons = {p: False for p in KNOWN_APPS}            # وأسوأ: مفيش أيقونة
        details = {p: {"notifications": True, "listener": True,
                       "installed": __import__("datetime").datetime.now()} for p in KNOWN_APPS}
        apps = ads_scan.scan_payload(third, installers, overlays, icons, details)
        for a in apps:
            self.assertTrue(a["known_app"], a["package"])
            self.assertFalse(a["suspicious"], a["package"])
            self.assertEqual(a["reasons"], [], a["package"])
        self.assertEqual(ads_scan.summary(apps)["suspicious"], 0)

    def test_known_app_notes_explain_themselves(self):
        apps = ads_scan.scan_payload({"com.facebook.katana": "/x.apk"}, {"com.facebook.katana": "null"},
                                     {"com.facebook.katana": True}, {"com.facebook.katana": True})
        notes = apps[0]["notes"]
        self.assertIn("تطبيق معروف", notes)
        self.assertTrue(any("شات هيدز" in n for n in notes))

    def test_the_four_apps_he_named_are_covered(self):
        for package in KNOWN_APPS:
            self.assertTrue(ads_scan.is_known_app(package), package)

    def test_unknown_app_with_same_flags_is_still_flagged(self):
        apps = ads_scan.scan_payload({"com.evil.ads": "/x.apk"}, {"com.evil.ads": "null"},
                                     {"com.evil.ads": True}, {"com.evil.ads": True})
        self.assertTrue(apps[0]["suspicious"])
        self.assertIn("بيظهر فوق التطبيقات", apps[0]["reasons"])


class IconDebugTests(unittest.TestCase):
    """تشخيص فحص الأيقونات: الطرق التلاتة + المخرجات اللي الفني هيصورها."""

    def _scan(self, brief="", alt="", resolve_map=None):
        resolve_map = resolve_map or {}

        def fake_run(argv, timeout=60, label=""):
            cmd = " ".join(argv[1:])
            if "list packages -3 -f" in cmd:
                pkgs = "\n".join(f"package:/data/app/{p}/base.apk={p}" for p in resolve_map) or \
                       "package:/data/app/a/base.apk=com.a\n"
                return {"ok": True, "stdout": pkgs, "stderr": "", "returncode": 0}
            if "list packages -3 -i" in cmd:
                return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}
            if "SYSTEM_ALERT_WINDOW" in cmd:
                return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}
            if "resolve-activity" in cmd:
                package = argv[-1]
                return {"ok": True, "stdout": resolve_map.get(package, "No activity found"),
                        "stderr": "", "returncode": 0}
            if "--brief" in cmd:
                return {"ok": True, "stdout": brief, "stderr": "", "returncode": 0}
            if "query-activities" in cmd:
                return {"ok": True, "stdout": alt, "stderr": "", "returncode": 0}
            return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}

        with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
             mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=fake_run):
            return app.ads_scan_device()

    def test_parse_resolve(self):
        self.assertTrue(ads_scan.parse_resolve("  com.a/.Main\n", "com.a"))
        self.assertFalse(ads_scan.parse_resolve("No activity found", "com.a"))
        self.assertIsNone(ads_scan.parse_resolve("", "com.a"))
        self.assertIsNone(ads_scan.parse_resolve("haga ghariba", "com.a"))
        self.assertIsNone(ads_scan.parse_resolve("  com.b/.Main\n", "com.a"))

    def test_resolve_fallback_sets_icons(self):
        result = self._scan(brief="", alt="", resolve_map={"com.a": "  com.a/.Main\n",
                                                           "com.b": "No activity found"})
        self.assertEqual(result["icon_source"], "resolve")
        icons = {a["package"]: a["has_icon"] for a in result["apps"]}
        self.assertTrue(icons["com.a"])
        self.assertFalse(icons["com.b"])

    def test_debug_block_has_command_exit_and_output(self):
        result = self._scan(brief="", alt="", resolve_map={"com.a": "  com.a/.Main\n"})
        debug = result["icon_debug"]
        self.assertTrue(debug)
        self.assertIn("query-activities", debug[0]["cmd"])
        self.assertEqual(debug[0]["returncode"], 0)
        self.assertIn("stdout_head", debug[0])
        self.assertIn("stderr_head", debug[0])
        self.assertTrue(any("resolve-activity" in d["cmd"] for d in debug))

    def test_debug_output_is_trimmed(self):
        many = "\n".join(f"line{i}" for i in range(60))

        def fake_run(argv, timeout=60, label=""):
            cmd = " ".join(argv[1:])
            if "list packages -3 -f" in cmd:
                return {"ok": True, "stdout": "package:/data/app/a/base.apk=com.a\n",
                        "stderr": "", "returncode": 0}
            return {"ok": False, "stdout": many, "stderr": many, "returncode": 1}

        with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
             mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=fake_run):
            result = app.ads_scan_device()
        head = result["icon_debug"][0]
        self.assertLessEqual(len(head["stdout_head"].splitlines()), 20)
        self.assertLessEqual(len(head["stderr_head"].splitlines()), 5)

    def test_brief_still_wins_when_it_works(self):
        result = self._scan(brief="  com.a/.Main\n", alt="", resolve_map={"com.a": ""})
        self.assertEqual(result["icon_source"], "brief")
        self.assertTrue(result["icon_check_available"])

    def test_nothing_works_reports_none(self):
        result = self._scan(brief="", alt="", resolve_map={"com.a": ""})
        self.assertEqual(result["icon_source"], "none")
        self.assertFalse(result["icon_check_available"])

    def test_package_list_is_in_the_same_debug_block(self):
        result = self._scan(brief="", alt="", resolve_map={"com.a": "  com.a/.Main\n",
                                                           "com.b": "No activity found"})
        rows = {r["package"]: r for r in result["package_list"]}
        self.assertEqual(set(rows), {"com.a", "com.b"})
        self.assertTrue(rows["com.a"]["has_icon"])
        self.assertFalse(rows["com.b"]["has_icon"])
        self.assertFalse(rows["com.a"]["disabled"])
        self.assertIn("installer_state", rows["com.a"])

    def test_ui_renders_package_state_and_icon(self):
        self.assertIn("ADS_PACKAGE_LIST", INDEX)
        self.assertIn("قايمة التطبيقات", INDEX)
        self.assertIn("معطّل", INDEX)
        self.assertIn("ليه أيقونة", INDEX)
        self.assertIn("مفيش أيقونة", INDEX)

    def test_ui_has_the_debug_button(self):
        self.assertIn("adsIconDebug()", INDEX)
        self.assertIn("اعرض مخرجات فحص الأيقونات", INDEX)
        self.assertIn('id="ads-icon-out"', INDEX)
        self.assertIn("أول ٢٠ سطر", INDEX)
        self.assertIn("adsIconSourceText", INDEX)

    def test_resolve_command_has_no_adb_and_is_fixed(self):
        argv = ads_scan.read_command("resolve_activity_prefix")
        self.assertNotIn("adb", argv)
        self.assertIn("resolve-activity", argv)
        self.assertIn("android.intent.category.LAUNCHER", argv)


# مخرجات حقيقية من جهاز الفني (Samsung J6+ / أندرويد ١٠) — ٤٢ نشاط في اللانشر
REAL_LAUNCHER = """42 activities found:
  Activity #0:
    priority=500 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.gallery3d/com.samsung.android.gallery.app.activity.GalleryActivity
  Activity #1:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.android.settings/com.android.settings.Settings
  Activity #2:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.cron.calendar/com.cron.calendar.MainActivity
  Activity #3:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.calendar/com.samsung.android.app.calendar.activity.MainActivity
  Activity #4:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.camera/com.sec.android.app.camera.Camera
  Activity #5:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.messaging/com.samsung.android.messaging.ui.view.main.WithActivity
  Activity #6:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.dialer/com.samsung.android.dialer.DialerActivity
  Activity #7:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.contacts/com.samsung.android.contacts.contactslist.PeopleActivity
  Activity #8:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.clockpackage/com.sec.android.app.clockpackage.ClockPackage
  Activity #9:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.myfiles/com.sec.android.app.myfiles.MainActivity
  Activity #10:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.notes/com.samsung.android.app.notes.memolist.MemoListActivity
  Activity #11:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.sbrowser/com.sec.android.app.sbrowser.SBrowserMainActivity
  Activity #12:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.google.android.youtube/com.google.android.apps.youtube.app.WatchWhileActivity
  Activity #13:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.android.chrome/com.google.android.apps.chrome.Main
  Activity #14:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.google.android.gm/com.google.android.gm.ConversationListActivityGmail
  Activity #15:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.google.android.apps.maps/com.google.android.maps.MapsActivity
  Activity #16:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.google.android.apps.photos/com.google.android.apps.photos.home.HomeActivity
  Activity #17:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.google.android.googlequicksearchbox/com.google.android.googlequicksearchbox.SearchActivity
  Activity #18:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.whatsapp/com.whatsapp.Main
  Activity #19:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.facebook.katana/com.facebook.katana.LoginActivity
  Activity #20:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.instagram.android/com.instagram.android.activity.MainTabActivity
  Activity #21:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.spotify.music/com.spotify.music.MainActivity
  Activity #22:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.reminder/com.samsung.android.app.reminder.ui.LaunchMainActivity
  Activity #23:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.social/com.samsung.android.app.social.moment.ui.activity.MomentActivity
  Activity #24:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.fm/com.sec.android.app.fm.MainActivity
  Activity #25:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.game.gamehome/com.samsung.android.game.gamehome.activity.StartActivity
  Activity #26:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.voc/com.samsung.android.voc.ui.MainActivity
  Activity #27:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.oneconnect/com.samsung.android.oneconnect.ui.SCMainActivity
  Activity #28:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.tips/com.samsung.android.app.tips.TipsMainActivity
  Activity #29:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.watchmanager/com.samsung.android.app.watchmanager.setupwizard.SetupWizardWelcomeActivity
  Activity #30:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.popupcalculator/com.sec.android.app.popupcalculator.Calculator
  Activity #31:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.voicenote/com.sec.android.app.voicenote.main.VNMainActivity
  Activity #32:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.shealth/com.samsung.android.app.shealth.SHealthActivity
  Activity #33:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.app.music/com.sec.android.app.music.MusicActivity
  Activity #34:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.gallery3d.app/com.samsung.android.gallery.app.activity.GalleryActivity2
  Activity #35:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.email.provider/com.samsung.android.email.ui.activity.MessageListXL
  Activity #36:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.contacts/com.samsung.android.app.contacts.MainActivity
  Activity #37:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.desll.desll/com.desll.desll.MainActivity
  Activity #38:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.arzone/com.samsung.android.arzone.ARZoneActivity
  Activity #39:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.bixby.agent/com.samsung.android.bixby.agent.MainActivity
  Activity #40:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.app.spage/com.samsung.android.app.spage.main.MainActivity
  Activity #41:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.samsung.android.themestore/com.samsung.android.themestore.activity.MainActivity
"""


class RealOutputTests(unittest.TestCase):
    """البارسر على النص الحقيقي اللي رجع من جهازه — مش على شكل متخيّل."""

    def test_parser_finds_all_42_packages(self):
        got = ads_scan.parse_launcher(REAL_LAUNCHER)
        self.assertEqual(len(got), 42, sorted(got))
        for package, _ in [("com.sec.android.gallery3d", ""), ("com.cron.calendar", ""),
                           ("com.whatsapp", ""), ("com.desll.desll", "")]:
            self.assertIn(package, got)

    def test_no_junk_is_taken_as_a_package(self):
        got = ads_scan.parse_launcher(REAL_LAUNCHER)
        self.assertFalse([p for p in got if not ads_scan.valid_package(p)])
        self.assertNotIn("42 activities found", got)
        self.assertNotIn("priority", " ".join(got))

    def test_header_line_alone_gives_nothing(self):
        self.assertEqual(ads_scan.parse_launcher("42 activities found:\n"), set())

    def test_package_with_icon_is_marked_true_and_without_is_false(self):
        third = {
            "com.sec.android.gallery3d": "/data/app/g/base.apk",   # عندها أيقونة
            "com.cron.calendar": "/data/app/c/base.apk",            # عندها أيقونة (في النص)
            "com.desll.desll": "/data/app/d/base.apk",              # في النص كمان
            "com.vendor.hidden": "/data/app/h/base.apk",            # مش في النص
        }
        launcher = ads_scan.parse_launcher(REAL_LAUNCHER)
        icons = ads_scan.launcher_map(third.keys(), launcher, True)
        apps = {a["package"]: a for a in ads_scan.scan_payload(third, {}, {}, icons)}
        self.assertTrue(apps["com.sec.android.gallery3d"]["has_icon"])
        self.assertTrue(apps["com.cron.calendar"]["has_icon"])
        self.assertTrue(apps["com.desll.desll"]["has_icon"])
        self.assertFalse(apps["com.vendor.hidden"]["has_icon"])

    def test_none_of_the_42_gets_an_icon_warning(self):
        third = {p: f"/data/app/{p}/base.apk" for p, _ in
                 [("com.sec.android.gallery3d", ""), ("com.whatsapp", ""),
                  ("com.cron.calendar", ""), ("com.desll.desll", "")]}
        launcher = ads_scan.parse_launcher(REAL_LAUNCHER)
        icons = ads_scan.launcher_map(third.keys(), launcher, True)
        details = {p: {"notifications": True, "listener": True, "installed": None} for p in third}
        apps = ads_scan.scan_payload(third, {p: "null" for p in third}, {}, icons, details)
        for a in apps:
            self.assertTrue(a["has_icon"], a["package"])
            self.assertFalse(a["suspicious"], a["package"])
            self.assertEqual(a["reasons"], [], a["package"])

    def test_disabled_apps_are_not_judged_on_icons(self):
        # تطبيق معطّل: query-activities مابيشوفهوش، فمينفعش يتقال «مفيش له أيقونة»
        third = {"com.cron.calendar": "/data/app/c/base.apk"}
        launcher = ads_scan.parse_launcher("42 activities found:\n")
        icons = ads_scan.launcher_map(third.keys(), launcher, True)
        details = {"com.cron.calendar": {"notifications": True, "listener": False,
                                         "installed": None}}
        apps = ads_scan.scan_payload(third, {"com.cron.calendar": "null"}, {}, icons, details,
                                     None, {"com.cron.calendar"})
        app_row = apps[0]
        self.assertTrue(app_row["disabled"])
        self.assertIsNone(app_row["has_icon"])
        self.assertFalse(app_row["suspicious"])
        self.assertTrue(any("معطّل" in n for n in app_row["notes"]))

    def test_disabled_list_parsing(self):
        text = "package:com.cron.calendar\npackage:com.desll.desll\n"
        self.assertEqual(ads_scan.parse_disabled(text),
                         {"com.cron.calendar", "com.desll.desll"})
        self.assertEqual(ads_scan.parse_disabled(""), set())
        self.assertIn("pm_list_disabled", ads_scan._READ_COMMANDS)
        self.assertIn("-d", ads_scan.read_command("pm_list_disabled"))


SYSTEM_ONLY = """42 activities found:
  Activity #0:
    priority=500 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.sec.android.gallery3d/com.samsung.android.gallery.app.activity.GalleryActivity
  Activity #1:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.android.settings/com.android.settings.Settings
"""

WITH_USER_APP = SYSTEM_ONLY + """  Activity #2:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.whatsapp/com.whatsapp.Main
"""


class LauncherAcceptanceTests(unittest.TestCase):
    """النتيجة اللي فيها تطبيقات نظام بس = فاشلة، ونكمّل للطريقة اللي بعدها."""

    def _scan(self, answers):
        base = [
            ("list packages -3 -f", {"ok": True, "returncode": 0, "stderr": "",
                                     "stdout": "package:/data/app/a/base.apk=com.whatsapp\n"}),
            ("list packages -3 -i", {"ok": True, "returncode": 0, "stderr": "",
                                     "stdout": "package:com.whatsapp installer=com.android.vending\n"}),
            ("list packages -3 -d", {"ok": True, "returncode": 0, "stderr": "", "stdout": ""}),
            ("SYSTEM_ALERT_WINDOW", {"ok": True, "returncode": 0, "stderr": "", "stdout": ""}),
        ]

        def fake_run(argv, timeout=60, label=""):
            cmd = " ".join(argv[1:])
            for needle, reply in answers + base:
                if needle in cmd:
                    return reply
            return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}

        third = "package:/data/app/a/base.apk=com.whatsapp\n"
        with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
             mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb",
                                             "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=fake_run):
            return app.ads_scan_device(), third

    def test_system_only_result_is_rejected(self):
        # الأمرين الأولين بيرجّعوا حزم نظام بس → لازم يترفضوا والطريقة التالتة تكسب
        answers = [
            ("query-activities --brief", {"ok": True, "stdout": SYSTEM_ONLY,
                                          "stderr": "", "returncode": 0}),
            ("cmd package query-activities", {"ok": True, "stdout": SYSTEM_ONLY,
                                              "stderr": "", "returncode": 0}),
            ("pm query-activities", {"ok": True, "stdout": WITH_USER_APP,
                                     "stderr": "", "returncode": 0}),
        ]
        result, _ = self._scan(answers)
        self.assertEqual(result["icon_source"], "pm")
        self.assertTrue(result["apps"][0]["has_icon"])

    def test_debug_shows_names_and_overlap(self):
        answers = [
            ("query-activities --brief", {"ok": True, "stdout": SYSTEM_ONLY,
                                          "stderr": "", "returncode": 0}),
            ("cmd package query-activities", {"ok": True, "stdout": WITH_USER_APP,
                                              "stderr": "", "returncode": 0}),
        ]
        result, _ = self._scan(answers)
        first, second = result["icon_debug"][0], result["icon_debug"][1]
        self.assertEqual(first["found_count"], 2)
        self.assertEqual(first["overlap"], 0)
        self.assertIn("com.sec.android.gallery3d", first["found_sample"])
        self.assertEqual(second["overlap"], 1)
        self.assertIn("com.whatsapp", second["found_sample"])

    def test_falls_back_to_resolve_when_all_queries_give_system_only(self):
        answers = [
            ("query-activities", {"ok": True, "stdout": SYSTEM_ONLY,
                                  "stderr": "", "returncode": 0}),
            ("pm query-activities", {"ok": True, "stdout": SYSTEM_ONLY,
                                     "stderr": "", "returncode": 0}),
            ("resolve-activity", {"ok": True, "stdout": "  com.whatsapp/.Main\n",
                                  "stderr": "", "returncode": 0}),
        ]
        result, _ = self._scan(answers)
        self.assertEqual(result["icon_source"], "resolve")
        self.assertTrue(result["apps"][0]["has_icon"])

    def test_falls_back_to_dumpsys_as_last_resort(self):
        answers = [
            ("query-activities", {"ok": True, "stdout": SYSTEM_ONLY,
                                  "stderr": "", "returncode": 0}),
            ("pm query-activities", {"ok": True, "stdout": SYSTEM_ONLY,
                                     "stderr": "", "returncode": 0}),
            ("resolve-activity", {"ok": True, "stdout": "No activity found",
                                  "stderr": "", "returncode": 0}),
            ("dumpsys package", {"ok": True, "returncode": 0, "stderr": "",
                                 "stdout": "Activity Resolver Table:\n"
                                           "  android.intent.category.LAUNCHER\n"}),
        ]
        result, _ = self._scan(answers)
        self.assertEqual(result["icon_source"], "dump")
        self.assertTrue(result["apps"][0]["has_icon"])

    def test_dump_parser(self):
        self.assertTrue(ads_scan.parse_launcher_from_dump("android.intent.category.LAUNCHER"))
        self.assertFalse(ads_scan.parse_launcher_from_dump("Package [com.x] (abc):"))
        self.assertIsNone(ads_scan.parse_launcher_from_dump(""))

    def test_pm_query_command_has_user_zero(self):
        argv = ads_scan.read_command("pm_query_activities")
        self.assertNotIn("adb", argv)
        self.assertIn("--user", argv)
        self.assertIn("query-activities", argv)
        for key in ("launcher_activities", "launcher_activities_alt", "resolve_activity_prefix"):
            self.assertIn("--user", ads_scan.read_command(key), key)

    def test_ui_shows_count_names_and_overlap(self):
        self.assertIn("حزم لقاها", INDEX)
        self.assertIn("من تطبيقات المستخدم", INDEX)
        self.assertIn("أول ١٠ أسماء", INDEX)
        self.assertIn("pm query-activities", INDEX)


class CommandTests(unittest.TestCase):
    def test_read_commands_are_fixed(self):
        for name in ("pm_list_third", "pm_installers", "appops_overlay", "launcher_activities"):
            argv = ads_scan.read_command(name)
            self.assertEqual(argv[0], "shell")   # arguments لـadb، مش adb نفسه
            self.assertNotIn("adb", argv)

    def test_unknown_read_command_refused(self):
        with self.assertRaises(ValueError):
            ads_scan.read_command("rm -rf /")

    def test_action_commands(self):
        self.assertEqual(ads_scan.action_command("disable", "com.evilads.flash"),
                         ("shell", "pm", "disable-user", "--user", "0", "com.evilads.flash"))
        self.assertEqual(ads_scan.action_command("uninstall", "com.evilads.flash"),
                         ("shell", "pm", "uninstall", "--user", "0", "com.evilads.flash"))

    def test_bad_package_refused(self):
        for bad in ("com.x; rm -rf /", "", "com", "../../etc", "a b"):
            with self.assertRaises(ValueError, msg=bad):
                ads_scan.action_command("uninstall", bad)

    def test_unknown_action_refused(self):
        with self.assertRaises(ValueError):
            ads_scan.action_command("wipe", "com.evilads.flash")


ADB_PATH = "/abs/adb"


class CommandShapeTests(unittest.TestCase):
    """الأمر النهائي اللي بيتنفذ: مسار adb المطلق مرة واحدة، وبعده arguments بس.

    العطل اللي ظهر عند الفني: `adb.exe adb shell ...` لأن الأوامر كانت بتبدأ بـ"adb"
    والتقسيم كان بيحط المسار المطلق قبله. الاختبارات دي بتمنع رجوعه.
    """

    def _run_and_get_argv(self, call):
        with mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": ADB_PATH,
                                             "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "status",
                               return_value={"found": True, "connected": True, "state": "device",
                                             "line": "", "raw": ""}), \
             mock.patch.object(app.adb_tools, "run",
                               return_value={"ok": True, "stdout": "", "stderr": "",
                                             "returncode": 0}) as runner:
            call()
        return [c[0][0] for c in runner.call_args_list]

    def assert_good(self, argv, where=""):
        self.assertEqual(argv[0], ADB_PATH, where)
        self.assertNotIn("adb", argv[1:], f"{where}: فيه adb تانية جوه الأمر: {argv}")
        self.assertNotIn("adb.exe", argv[1:], where)

    def test_scan_commands_shape(self):
        calls = self._run_and_get_argv(app.ads_scan_device)
        self.assertTrue(calls)
        for argv in calls:
            self.assert_good(argv, "scan")

    def test_remove_commands_shape(self):
        def fake_run(argv, timeout=60, label=""):
            cmd = " ".join(argv[1:])
            if "device_policy" in cmd:
                return {"ok": True, "stdout": POLICY_WITH_ADMIN, "stderr": "", "returncode": 0}
            if "enabled_accessibility_services" in cmd:
                return {"ok": True, "stdout": "com.evilads.flash/.A11y:com.other/.Svc",
                        "stderr": "", "returncode": 0}
            return {"ok": True, "stdout": "Success", "stderr": "", "returncode": 0}

        with mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": ADB_PATH,
                                             "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=fake_run) as runner:
            result = app.ads_remove("com.evilads.flash")
        self.assertTrue(result["ok"])
        cmds = [" ".join(c[0][0]) for c in runner.call_args_list]
        for argv in [c[0][0] for c in runner.call_args_list]:
            self.assert_good(argv, "remove")
        joined = "\n".join(cmds)
        self.assertIn(ADB_PATH + " shell dpm remove-active-admin com.evilads.flash/.Admin", joined)
        self.assertIn(ADB_PATH + " shell settings put secure", joined)
        self.assertIn(ADB_PATH + " shell pm uninstall --user 0 com.evilads.flash", joined)

    def test_disable_and_uninstall_shape(self):
        for action in ("disable", "uninstall"):
            with mock.patch.object(app.adb_tools, "resolve",
                                   return_value={"found": True, "path": ADB_PATH,
                                                 "source": "x", "error": ""}), \
                 mock.patch.object(app.adb_tools, "run",
                                   return_value={"ok": True, "stdout": "Success", "stderr": "",
                                                 "returncode": 0}) as runner:
                app.ads_action("com.evilads.flash", action)
            argv = runner.call_args[0][0]
            self.assert_good(argv, action)
            self.assertEqual(argv[:2], [ADB_PATH, "shell"])

    def test_adb_argv_rejects_a_leading_adb(self):
        with self.assertRaises(ValueError):
            ads_scan.adb_argv(["adb", "shell", "pm", "list", "packages"])
        with self.assertRaises(ValueError):
            ads_scan.adb_argv([])

    def test_no_command_definition_starts_with_adb(self):
        for name, argv in ads_scan._READ_COMMANDS.items():
            self.assertNotIn("adb", argv, name)
        for name, argv in ads_scan.ACTIONS.items():
            self.assertNotIn("adb", argv, name)
        self.assertNotIn("adb", ads_scan.remove_admin_command("com.x/.A"))
        self.assertNotIn("adb", ads_scan.set_accessibility_command(["com.x/.A"]))


class ScanEndpointTests(unittest.TestCase):
    def _run(self, mapping):
        def fake(argv, timeout=60, label="", env_extra=None):
            cmd = " ".join(argv[1:])
            for key, value in mapping.items():
                if key in cmd:
                    return {"ok": True, "stdout": value, "stderr": "", "returncode": 0}
            return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}
        return fake

    def test_scan_returns_sorted_apps(self):
        mapping = {"list packages -3 -f": THIRD, "list packages -3 -i": INSTALLERS,
                   "SYSTEM_ALERT_WINDOW": OVERLAYS, "query-activities": LAUNCHER,
                   "dumpsys package": "POST_NOTIFICATIONS: granted=true\n"}
        with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
             mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=self._run(mapping)):
            result = app.ads_scan_device()
        self.assertTrue(result["ok"])
        self.assertEqual(result["apps"][0]["package"], "com.evilads.flash")
        self.assertEqual(result["summary"]["suspicious"], 2)

    def test_scan_without_adb_explains(self):
        offline = dict(CONNECTED, connected=False, state="", serial="",
                       error="السيرفر ماردّش في 8 ثانية")
        with mock.patch.object(app.adb_tools, "status", return_value=offline):
            result = app.ads_scan_device()
        self.assertFalse(result["ok"])
        self.assertIn("ADB", result["error"])

    def test_failed_pm_read_gives_reason(self):
        with mock.patch.object(app.adb_tools, "status", return_value=CONNECTED), \
             mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run",
                               return_value={"ok": False, "stdout": "", "stderr": "error: closed",
                                             "returncode": 1, "error": ""}):
            result = app.ads_scan_device()
        self.assertFalse(result["ok"])
        self.assertIn("error: closed", result["error"])


class ActionTests(unittest.TestCase):
    def test_system_package_refused(self):
        result = app.ads_action("com.android.settings", "uninstall")
        self.assertFalse(result["ok"])
        self.assertIn("تطبيق نظام", result["error"])

    def test_bad_name_refused(self):
        result = app.ads_action("com.x; reboot", "disable")
        self.assertFalse(result["ok"])

    def test_disable_runs_and_logs(self):
        with mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run",
                               return_value={"ok": True, "stdout": "Package com.evilads.flash new state: disabled-user",
                                             "stderr": "", "returncode": 0}) as runner:
            result = app.ads_action("com.evilads.flash", "disable")
        self.assertTrue(result["ok"])
        self.assertEqual(result["label"], "تعطيل")
        argv = runner.call_args[0][0]
        self.assertEqual(argv[-1], "com.evilads.flash")
        self.assertIn("disable-user", argv)
        # مسار السجل بيحدده أول موديول استورد app، فبنقرا من app.LOG_FILE نفسه
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertTrue(any("ads-action" in json.dumps(e) for e in entries))

    def test_failed_action_reports_output(self):
        with mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run",
                               return_value={"ok": False, "stdout": "Failure [DELETE_FAILED_INTERNAL_ERROR]",
                                             "stderr": "", "returncode": 1, "error": ""}):
            result = app.ads_action("com.evilads.flash", "uninstall")
        self.assertFalse(result["ok"])
        self.assertIn("DELETE_FAILED", result["error"] or result["output"])


POLICY_WITH_ADMIN = """Current Device Policy Manager state:
  Enabled Device Admins (User 0, uid=10123):
    admin=ComponentInfo{com.evilads.flash/.Admin}: uid=10123
"""


def _fake_run(answers):
    """يرد على كل أمر بالرد المحدد له، ويسجل الأوامر اللي اتنفذت."""
    seen = []

    def _run(argv, timeout=60, label=""):
        cmd = " ".join(argv[1:]) if len(argv) > 1 else ""
        seen.append(cmd)
        for needle, reply in answers:
            if needle in cmd:
                return reply
        return {"ok": True, "stdout": "", "stderr": "", "returncode": 0}

    return _run, seen


OK = {"ok": True, "stdout": "Success", "stderr": "", "returncode": 0}
FAIL = {"ok": False, "stdout": "Failure [DELETE_FAILED_INTERNAL_ERROR]", "stderr": "",
        "returncode": 1, "error": ""}


class RemoveTests(unittest.TestCase):
    """الإزالة على مراحل: أدمن ← إتاحة ← حذف ← تعطيل ← إرشاد يدوي."""

    def _remove(self, answers, package="com.evilads.flash"):
        runner, seen = _fake_run(answers)
        with mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": True, "path": "/abs/adb", "source": "x", "error": ""}), \
             mock.patch.object(app.adb_tools, "run", side_effect=runner):
            result = app.ads_remove(package)
        return result, seen

    def test_admin_removed_before_uninstall(self):
        result, seen = self._remove([
            ("dumpsys device_policy", {"ok": True, "stdout": POLICY_WITH_ADMIN, "stderr": "", "returncode": 0}),
            ("enabled_accessibility_services", {"ok": True, "stdout": "null", "stderr": "", "returncode": 0}),
            ("uninstall", OK),
        ])
        self.assertTrue(result["ok"])
        self.assertEqual(result["how"], "uninstall")
        dpm = [c for c in seen if "dpm remove-active-admin" in c]
        self.assertEqual(len(dpm), 1)
        self.assertIn("com.evilads.flash/.Admin", dpm[0])
        # الأدمن بيتشال قبل الحذف
        self.assertLess(seen.index(dpm[0]), [i for i, c in enumerate(seen) if "uninstall" in c][0])
        names = [s["step"] for s in result["steps"]]
        self.assertEqual(names[0], "كشف")
        self.assertIn("إزالة أدمن الجهاز", names)

    def test_accessibility_closed_and_others_kept(self):
        result, seen = self._remove([
            ("dumpsys device_policy", {"ok": True, "stdout": "", "stderr": "", "returncode": 0}),
            ("enabled_accessibility_services", {"ok": True,
                                                "stdout": "com.evilads.flash/.A11y:com.other/.Svc",
                                                "stderr": "", "returncode": 0}),
            ("uninstall", OK),
        ])
        self.assertTrue(result["ok"])
        put = [c for c in seen if "settings put secure" in c]
        self.assertEqual(len(put), 1)
        self.assertIn("com.other/.Svc", put[0])
        self.assertNotIn("com.evilads.flash", put[0])
        self.assertLess(seen.index(put[0]), [i for i, c in enumerate(seen) if "uninstall" in c][0])

    def test_no_admin_no_accessibility_goes_straight_to_uninstall(self):
        result, seen = self._remove([
            ("dumpsys device_policy", {"ok": True, "stdout": "", "stderr": "", "returncode": 0}),
            ("enabled_accessibility_services", {"ok": True, "stdout": "null", "stderr": "", "returncode": 0}),
            ("uninstall", OK),
        ])
        self.assertTrue(result["ok"])
        self.assertFalse([c for c in seen if "dpm " in c or "settings put" in c])

    def test_falls_back_to_disable_when_uninstall_refused(self):
        result, seen = self._remove([
            ("dumpsys device_policy", {"ok": True, "stdout": "", "stderr": "", "returncode": 0}),
            ("enabled_accessibility_services", {"ok": True, "stdout": "null", "stderr": "", "returncode": 0}),
            ("uninstall", FAIL),
            ("disable-user", {"ok": True, "stdout": "new state: disabled-user", "stderr": "", "returncode": 0}),
        ])
        self.assertTrue(result["ok"])
        self.assertEqual(result["how"], "disable")
        self.assertTrue([c for c in seen if "disable-user" in c])

    def test_manual_instructions_when_everything_refused(self):
        result, seen = self._remove([
            ("dumpsys device_policy", {"ok": True, "stdout": POLICY_WITH_ADMIN, "stderr": "", "returncode": 0}),
            ("enabled_accessibility_services", {"ok": True, "stdout": "null", "stderr": "", "returncode": 0}),
            ("uninstall", FAIL),
            ("disable-user", FAIL),
        ])
        self.assertFalse(result["ok"])
        self.assertIn("يدوي", result["error"])
        self.assertIn("الإعدادات", result["error"])

    def test_system_and_bad_names_refused(self):
        self.assertFalse(app.ads_remove("com.android.settings")["ok"])
        self.assertFalse(app.ads_remove("com.x; reboot")["ok"])

    def test_every_step_is_logged(self):
        result, _ = self._remove([
            ("dumpsys device_policy", {"ok": True, "stdout": POLICY_WITH_ADMIN, "stderr": "", "returncode": 0}),
            ("enabled_accessibility_services", {"ok": True, "stdout": "null", "stderr": "", "returncode": 0}),
            ("uninstall", OK),
        ])
        entries = [json.loads(line) for line in
                   Path(app.LOG_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
        steps = [e for e in entries if "ads-step" in json.dumps(e)]
        self.assertGreaterEqual(len(steps), 2)
        self.assertTrue(any("remove-active-admin" in json.dumps(e) for e in steps))

    def test_no_adb_gives_reason(self):
        with mock.patch.object(app.adb_tools, "resolve",
                               return_value={"found": False, "path": "", "source": "", "error": "adb مش موجود"}):
            result = app.ads_remove("com.evilads.flash")
        self.assertFalse(result["ok"])
        self.assertIn("adb", result["error"])


MTK_PROPS = {"ro.hardware": "mt6765", "ro.board.platform": "mt6765",
             "ro.mediatek.version.release": "ALPS-MP20"}
QCOM_PROPS = {"ro.hardware": "qcom", "ro.board.platform": "sdm660"}
EXYNOS_PROPS = {"ro.hardware": "exynos990", "ro.board.platform": "exynos990"}


class ChipsetTests(unittest.TestCase):
    """الشيب من خصائص الجهاز، ومسار الريبير المناسب له."""

    def test_mtk(self):
        chip = app.device_info.chipset(MTK_PROPS)
        self.assertEqual(chip["vendor"], "MTK")
        self.assertIn("NCK", chip["path"])
        self.assertIn("BROM", chip["path"])
        self.assertIn("scatter", chip["path"])

    def test_mtk_points_to_nck_for_what_adb_cannot_do(self):
        chip = app.device_info.chipset(MTK_PROPS)
        self.assertIn("NCK", chip["note"])
        line = app.device_info.NCK_LINE
        for case in ("FRP", "فك شبكة", "إيمي", "تفليش كامل", "BROM"):
            self.assertIn(case, line)

    def test_tool_does_not_claim_to_do_frp_or_imei(self):
        # مفيش أي أمر مسموح بيلمس FRP أو الإيمي — التوجيه لـNCK بس
        allowed = list(ads_scan.ACTIONS.values()) + list(ads_scan._READ_COMMANDS.values())
        for argv in allowed:
            joined = " ".join(argv).lower()
            for bad in ("frp", "imei", "bypass"):
                self.assertNotIn(bad, joined)
        # وطبقة الحماية بترفض الكلمات دي لو جت من أي مكان
        import modules_runner
        for bad in ("frp", "flash", "erase", "format"):
            self.assertIn(bad, modules_runner.DANGEROUS)
        self.assertTrue(modules_runner.dangerous_reason("adb shell content insert --uri content://settings/secure --where frp"))

    def test_qualcomm(self):
        chip = app.device_info.chipset(QCOM_PROPS)
        self.assertEqual(chip["vendor"], "Qualcomm")
        self.assertIn("EDL", chip["path"])

    def test_exynos_goes_to_download_mode(self):
        chip = app.device_info.chipset(EXYNOS_PROPS)
        self.assertEqual(chip["vendor"], "Exynos")
        self.assertIn("Download", chip["path"])

    def test_unknown_says_unknown_and_warns(self):
        chip = app.device_info.chipset({})
        self.assertEqual(chip["vendor"], "مش معروف")
        self.assertIn("مفيش مسار آمن", chip["note"])

    def test_every_chip_warns_official_firmware_and_confirmation(self):
        for props in (MTK_PROPS, QCOM_PROPS, EXYNOS_PROPS):
            chip = app.device_info.chipset(props)
            self.assertIn("رسمي", chip["note"])
            self.assertIn("تأكيد", chip["note"])

    def test_evidence_is_shown(self):
        chip = app.device_info.chipset(MTK_PROPS)
        self.assertTrue(any("ro.hardware" in e for e in chip["evidence"]))

    def test_device_card_has_chip_and_repair_rows(self):
        info = app.device_info.parse_info("###PROPS\n" + "\n".join(
            f"[{k}]: [{v}]" for k, v in MTK_PROPS.items()) + "\n")
        cards = app.device_info.cards_from_info(info)
        rows = {r["k"]: r["v"] for card in cards for r in card["rows"]}
        self.assertEqual(rows.get("الشيب"), "MTK — mt6765")
        self.assertIn("NCK", rows.get("مسار الريبير", ""))
        self.assertIn("محتاجة NCK", rows.get("مش بالـADB", ""))

    def test_chipset_never_runs_commands(self):
        # دالة قراءة/تحليل بس — مفيش أي تنفيذ
        with mock.patch.object(app.adb_tools, "run") as runner:
            app.device_info.chipset(MTK_PROPS)
        runner.assert_not_called()


class UiTests(unittest.TestCase):
    def test_section_and_controls(self):
        self.assertIn('id="sec-ads"', INDEX)
        self.assertIn('data-sec="sec-ads"', INDEX)
        self.assertIn("scanAds()", INDEX)
        self.assertIn("افحص التطبيقات", INDEX)
        self.assertIn("الإعلانات المشبوهة", INDEX)

    def test_confirmation_shows_the_exact_package(self):
        self.assertIn("متأكد إنك عايز", INDEX)
        self.assertIn("esc(a.package)", INDEX)
        self.assertIn("adsAsk(", INDEX)

    def test_actions_call_the_endpoint(self):
        self.assertIn("/api/ads/action", INDEX)
        self.assertIn("/api/ads/scan", INDEX)

    def test_remove_button_and_steps_preview(self):
        self.assertIn("/api/ads/remove", INDEX)
        self.assertIn("'remove'", INDEX)
        self.assertIn(">إزالة<", INDEX)
        self.assertIn("أدمن الجهاز", INDEX)
        self.assertIn("الإتاحة", INDEX)

    def test_section_shows_a_clear_message_without_a_device(self):
        self.assertIn("function adsStatus", INDEX)
        self.assertIn("مفيش جهاز متصل", INDEX)
        self.assertIn("تصحيح USB", INDEX)
        self.assertIn("if (sec === 'sec-ads') safeCall('الإعلانات', adsStatus);", INDEX)
        self.assertIn("مفيش تطبيقات معروضة لسه", INDEX)

    def test_one_broken_section_does_not_stop_the_page(self):
        self.assertIn("function safeCall", INDEX)
        for name in ("loadDevices", "loadLog", "loadDrivers", "loadTemplates"):
            self.assertIn("safeCall(", INDEX)
        # كل نداءات الأقسام بقت آمنة
        self.assertNotIn("if (sec === 'sec-devices') loadDevices();", INDEX)

    def test_scan_and_action_survive_a_dropped_connection(self):
        self.assertIn("الفحص اتقطع", INDEX)
        self.assertIn("العملية اتقطعت", INDEX)

    def test_version(self):
        # v0.27 هو أساس القسم ده — الإصدار الحالي ممكن يكون أحدث
        parts = tuple(int(x) for x in app.VERSION.split("."))
        self.assertGreaterEqual(parts, (0, 27, 0))
        self.assertIn("الإعلانات المشبوهة", INDEX)


if __name__ == "__main__":
    unittest.main()
