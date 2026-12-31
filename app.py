#!/usr/bin/env python3
"""أداة الورشة الموحدة — قراءة وتشخيص وسجل أجهزة وتقرير للعميل.

مبادئ ثابتة:
- قراءة وتشخيص فقط. الفورمات والفلاش معاينة محاكاة، لا تُنفَّذ أبدًا.
- أوامر من قائمة بيضاء بأسماء ثابتة، من غير shell.
- محلي بالكامل: البايند على 127.0.0.1، صفر اتصال شبكة، صفر مكتبات خارجية.
- كل خطوة بتتسجل في logs/evidence-log.jsonl، وسجل الأجهزة في data/devices.json.
- خارج النطاق نهائيًا: تجاوز قفل/تفعيل/FRP/iCloud، تغيير IMEI، قراءة بيانات المالك.
"""
from __future__ import annotations

import base64
import csv
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import business
import store
from reader_core import (ALLOWED_COMMANDS, command, parse_fastboot, parse_getprop,
                         report_from_adb, report_from_fastboot)
import drivers_manager as dm
import modules_runner as mr
import adb_tools
import ads_scan
import device_info
import device_modes
import driver_scan
import edl_tool
import ios_modes
import mtkclient_tool
import pymd3_tool
import python_env
import samloader_tool
import spd_tool
import local_apps
import usb_scan
import devices_db
import intake
import mtp_read
from modules_data import MODULES
from templates_data import FAULT_TEMPLATES

BASE = Path(__file__).resolve().parent
LOG_FILE = Path(os.environ.get("WORKSHOP_LOG_FILE") or (BASE / "logs" / "evidence-log.jsonl"))
VERSION = "0.39.0"
TYPED_CONFIRMATION = "أؤكد"
# قد إيه بنستنى بعد أمر إعادة التشغيل قبل ما نقرا الحالة تاني
MODE_WAIT_SECONDS = 1.5
PORT = 8765

# أدوات خارجية بنكتشفها ونستدعيها لو مثبتة؛ مفيش أي ملف تنفيذي بنضمّه.
EXTERNAL_TOOLS = {
    "adb": "Android platform-tools (Google) — يُكتشف ويُستدعى إن كان مثبتًا، لا يُضمَّن",
    "fastboot": "Android platform-tools (Google) — يُكتشف ويُستدعى إن كان مثبتًا، لا يُضمَّن",
    "idevice_id": "libimobiledevice (LGPL-2.1) — قراءة آيفون بعد Trust، عملية منفصلة",
    "ideviceinfo": "libimobiledevice (LGPL-2.1) — قراءة آيفون بعد Trust، عملية منفصلة",
    "ideviceenterrecovery": "libimobiledevice — إدخال الآيفون وضع الريكفري (مفيش restore)",
    "irecovery": "libirecovery — قراءة وضع الآيفون (Recovery/DFU) من غير ما نغيّره",
    "heimdall": "Heimdall (MIT) — سامسونج Download، عملية منفصلة، خارطة طريق",
}

# معاينات محاكاة فقط: الأمر اللي هيتنفذ في إصدار لاحق بعد البوابات. لا تنفيذ في v0.2.
PREVIEW_TEMPLATES = {
    "format_userdata": ["fastboot", "erase", "userdata"],
    "flash_boot": ["fastboot", "flash", "boot", "<boot.img>"],
    "samsung_flash": ["heimdall", "flash", "--AP", "<AP.tar.md5>"],
}

SAVED_MARK = " — اتحفظ في "  # مسار ملف على كمبيوتر الورشة: للفني بس

# أخطاء معناها إن المتصفح قفل الاتصال (ريفريش، قفل تاب، تنزيل اتلغى) — مش عطل في البرنامج
CLIENT_GONE_WINERRORS = (10053, 10054, 10038, 64, 233)  # aborted, reset, handle, netname deleted, pipe


def is_client_gone(exc: BaseException) -> bool:
    """هل الاستثناء سببه إن العميل (المتصفح) قطع الاتصال؟"""
    if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
        return True
    return getattr(exc, "winerror", None) in CLIENT_GONE_WINERRORS
TEMPLATES_BY_ID = {t["id"]: t for t in FAULT_TEMPLATES}
MODULES_BY_ID = {m["id"]: m for m in MODULES}


# ---------------------------------------------------------------- سجل الدليل

def _attach_chipset(cards: list, model_code: str, model_name: str = "") -> list:
    """يضيف صفوف الشيبست من قاعدة الأجهزة المحلية لكارت الهوية."""
    if not cards:
        return cards
    found = devices_db.lookup(model_code, model_name)
    extra = [device_info.row(item["k"], item["v"], ltr=item.get("ltr", False))
             for item in devices_db.rows(found)]
    for card in cards:
        if card.get("key") == "identity":
            card["rows"].extend(extra)
            return cards
    cards[0]["rows"].extend(extra)
    return cards


def _b64_bytes(value) -> bytes:
    """فك base64 جاي من الواجهة (حد أقصى ٥ ميجا). بيرجّع b'' لو مش صالح."""
    if not isinstance(value, str) or not value:
        return b""
    text = value.split(",", 1)[1] if value.startswith("data:") and "," in value else value
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, TypeError):
        return b""
    return raw if 0 < len(raw) <= 5_000_000 else b""


def log_event(kind: str, detail: dict) -> dict:
    entry = {"time": datetime.now(timezone.utc).isoformat(), "kind": kind, **detail}
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_log(limit: int = 50) -> list[dict]:
    if not LOG_FILE.exists():
        return []
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-limit:]
    out = []
    for line in lines:
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


# ---------------------------------------------------------------- قراءة الجهاز

def tool_status() -> dict:
    """حالة الأدوات: adb و fastboot بيتلاقوا كمان في فولدر platform-tools."""
    out = {}
    for name, note in EXTERNAL_TOOLS.items():
        if name in ("adb", "fastboot"):
            found = adb_tools.resolve(name)
            out[name] = {"found": found["found"], "note": note, "path": found["path"]}
        else:
            out[name] = {"found": bool(shutil.which(name)), "note": note}
    return out


def module_status() -> list[dict]:
    """حالة كل وحدة خارجية: متسطبة ولا لأ، وأين، وإيه اللي ناقص.

    اكتشاف بس — مفيش أي تنفيذ لأوامر الوحدات في v0.3.
    """
    out = []
    for module in MODULES:
        found = []
        for name in module.get("detect", []):
            path = shutil.which(name)
            if path:
                found.append({"name": name, "path": path})
        entry = dict(module)
        entry["installed"] = bool(found)
        entry["found_binaries"] = found
        entry["missing"] = list(module.get("install", [])) if not found else []
        entry["execution"] = "disabled-v0.3"
        out.append(entry)
    return out


def run_read(name: str, timeout: int = 15) -> dict:
    """ينفّذ أمر قراءة واحد من القائمة البيضاء؛ بيتصرف بهدوء لو الأداة أو الجهاز مش موجود.

    adb و fastboot بيتنفّذوا بالمسار المطلق (المضمّن مع الأداة)، مش بالاعتماد على PATH.
    """
    argv = list(command(name))  # ValueError لو الأمر مش في القائمة البيضاء
    if argv[0] in ("adb", "fastboot"):
        found = adb_tools.resolve(argv[0])
        if not found["found"]:
            return {"ok": False, "argv": argv, "stdout": "", "stderr": "",
                    "error": found["error"]}
        argv[0] = found["path"]
    elif not shutil.which(argv[0]):
        return {"ok": False, "argv": argv, "error": f"الأداة {argv[0]} غير مثبتة على هذا الجهاز"}
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
        return {"ok": proc.returncode == 0, "argv": argv,
                "stdout": proc.stdout, "stderr": proc.stderr,
                "returncode": proc.returncode}
    except subprocess.TimeoutExpired:
        return {"ok": False, "argv": argv, "error": "انتهت مهلة الانتظار — تحقق من الكابل والوضع"}
    except OSError as exc:
        return {"ok": False, "argv": argv, "error": f"تعذّر تشغيل {argv[0]}: {exc}"}


STATE_LABELS = {
    "no-device": "مفيش جهاز متوصل",
    "tools-missing": "أدوات الاتصال مش متسطبة",
    "adb": "متوصل في وضع ADB",
    "fastboot": "متوصل في وضع Fastboot",
    "adb-unauthorized": "متوصل بس مش موافق على الكمبيوتر",
    "adb-offline": "متوصل بس offline",
    "adb-recovery": "في وضع Recovery",
    "adb-sideload": "في وضع Sideload",
}


def state_label(state: str) -> str:
    """اسم الحالة بالعربي للواجهة، بدل الكود الإنجليزي."""
    return STATE_LABELS.get(state, state)


def codename_from_adb(props_text: str) -> str:
    """الكودنيم اللي قراه adb من الجهاز نفسه (ro.product.device)."""
    return parse_getprop(props_text or "").get("ro.product.device", "").strip()


def codename_from_fastboot(vars_text: str) -> str:
    """الكودنيم من fastboot getvar all (product)."""
    return parse_fastboot(vars_text or "").get("product", "").strip()


def adb_state(output: str) -> str:
    """حالة أول جهاز في مخرجات adb devices (مع -l الفاصل مسافات مش tab)."""
    states = re.findall(r"^\S+[ \t]+(device|unauthorized|offline|recovery|sideload)\b", output, re.M)
    if "device" in states:
        return "device"
    return states[0] if states else ""


def scan() -> dict:
    tools = tool_status()
    result: dict = {"tools": tools, "state": "no-device", "report_markdown": "", "codename": "",
                    "safe_next_step": "وصّل الجهاز بكابل سليم واختر الوضع المناسب، ثم أعد الفحص."}
    adb = run_read("adb_devices")
    found = adb_state(adb.get("stdout", "")) if adb.get("ok") else ""
    if found == "device":
        props = run_read("adb_getprop")
        batt = run_read("adb_battery")
        report = report_from_adb(props.get("stdout", ""), batt.get("stdout", ""))
        result.update(state="adb", codename=codename_from_adb(props.get("stdout", "")),
                      report_markdown=report.arabic_markdown(),
                      safe_next_step="الجهاز في وضع ADB. راجع التقرير، وخذ نسخة احتياطية قبل أي خطوة كتابة.")
    elif found:
        hint = {"unauthorized": "الجهاز متوصل بس مش موافق: افتح شاشته ووافق على «تصحيح USB» ثم أعد الفحص.",
                "offline": "الجهاز offline: افصل الكابل ووصّله تاني، وأعد تفعيل تصحيح USB."}
        result.update(state="adb-" + found,
                      safe_next_step=hint.get(found, "الجهاز في وضع " + found + " — مفيش قراءة في الوضع ده."))
    else:
        fb = run_read("fastboot_devices")
        if fb.get("ok") and fb.get("stdout", "").strip():
            vars_ = run_read("fastboot_getvar_all")
            fastboot_text = vars_.get("stdout", "") + vars_.get("stderr", "")
            report = report_from_fastboot(fastboot_text)
            result.update(state="fastboot", codename=codename_from_fastboot(fastboot_text),
                          report_markdown=report.arabic_markdown(),
                          safe_next_step="الجهاز في وضع Fastboot. طابق الكودنيم والمنطقة وARB قبل أي معاينة تنفيذ.")
        elif not tools["adb"]["found"] and not tools["fastboot"]["found"]:
            result.update(state="tools-missing",
                          safe_next_step="مفيش أدوات اتصال على الكمبيوتر ده، وده عادي: تسجيل الأجهزة "
                                         "والإيصال والتقرير وقوالب الأعطال شغالين من غيرها من تبويب «سجل الأجهزة». "
                                         "لو عايز تقرا جهاز، ثبّت Android platform-tools الرسمية من Google "
                                         "وضيفها في PATH وبعدها أعد الفحص.")
    result["state_label"] = state_label(result["state"])
    log_event("scan", {"state": result["state"]})
    return result


def preview(payload: dict) -> dict:
    """بوابات الأمان + معاينة أمر محاكى. لا يُنفَّذ أي شيء."""
    action = payload.get("action", "")
    try:
        arb_ok = int(str(payload.get("arb_firmware"))) >= int(str(payload.get("arb_device")))
    except ValueError:
        arb_ok = False
    gates = {
        "owner_consent": bool(payload.get("owner_consent")),
        "backup_done": bool(payload.get("backup_done")),
        "typed_confirmation": str(payload.get("typed_confirmation", "")).strip() == TYPED_CONFIRMATION,
        "codename_match": bool(payload.get("device_codename")) and
                          payload.get("device_codename") == payload.get("firmware_codename"),
        "region_checked": bool(payload.get("region")),
        "arb_checked": arb_ok,
    }
    failed = [k for k, v in gates.items() if not v]
    if action not in PREVIEW_TEMPLATES:
        return {"ok": False, "executed": False, "error": "عملية غير معروفة", "gates": gates}
    if failed:
        log_event("preview-blocked", {"action": action, "failed_gates": failed})
        return {"ok": False, "executed": False, "gates": gates, "failed_gates": failed,
                "error": "بوابات أمان غير مكتملة — التنفيذ موقوف."}
    cmd = PREVIEW_TEMPLATES[action]
    log_event("preview-simulated", {"action": action, "command": cmd})
    return {"ok": True, "executed": False, "simulated": True, "gates": gates,
            "command": " ".join(cmd),
            "note": "محاكاة فقط: هذا هو الأمر الذي سيُنفَّذ في إصدار لاحق بعد المراجعة. لم يُنفَّذ شيء."}


# ---------------------------------------------------------------- الإعلانات المشبوهة

# سقف عدد الحزم في طريقة resolve-activity (بطيئة: أمر لكل حزمة)
RESOLVE_MAX_PACKAGES = 40


def _ads_run(argv: list[str], timeout: int = 60) -> dict:
    """ينفّذ أمر قراءة للأجهزة: مسار adb المطلق مرة واحدة + arguments الأمر."""
    found = adb_tools.resolve("adb")
    if not found["found"]:
        return {"ok": False, "stdout": "", "stderr": "", "error": found["error"]}
    try:
        args = ads_scan.adb_argv(argv)
    except ValueError as exc:
        return {"ok": False, "stdout": "", "stderr": "", "error": str(exc)}
    return adb_tools.run([found["path"]] + args, timeout=timeout)


def ads_scan_device() -> dict:
    """يقرا تطبيقات المستخدم ويعلّم المشبوه منها (قراءة بس)."""
    started = datetime.now()
    status = adb_tools.status(quick=True)
    out = {"ok": False, "apps": [], "summary": {}, "error": "", "raw": "",
           "steps": [], "seconds": 0.0, "connected": bool(status.get("connected"))}
    if not status.get("connected"):
        out["error"] = adb_tools.summary_line(status)
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out

    third_run = _ads_run(list(ads_scan.read_command("pm_list_third")))
    out["steps"].append({"cmd": "pm list packages -3 -f", "ok": bool(third_run.get("ok")),
                         "returncode": third_run.get("returncode"),
                         "stderr": (third_run.get("stderr") or "").strip()[:300]})
    third = ads_scan.parse_third_party(third_run.get("stdout", ""))
    if not third:
        out["error"] = ("مقدرتش أقرا تطبيقات المستخدم — "
                        + (third_run.get("error") or (third_run.get("stderr") or "").strip()[:200]
                           or "مفيش مخرجات"))
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out

    inst_run = _ads_run(list(ads_scan.read_command("pm_installers")))
    out["steps"].append({"cmd": "pm list packages -3 -i", "ok": bool(inst_run.get("ok")),
                         "returncode": inst_run.get("returncode"),
                         "stderr": (inst_run.get("stderr") or "").strip()[:300]})
    installers = ads_scan.parse_installers(inst_run.get("stdout", ""))

    disabled_run = _ads_run(list(ads_scan.read_command("pm_list_disabled")))
    out["steps"].append({"cmd": "pm list packages -3 -d", "ok": bool(disabled_run.get("ok")),
                         "returncode": disabled_run.get("returncode"),
                         "stderr": (disabled_run.get("stderr") or "").strip()[:300]})
    disabled = ads_scan.parse_disabled(disabled_run.get("stdout", ""))

    op_run = _ads_run(list(ads_scan.read_command("appops_overlay")), timeout=90)
    out["steps"].append({"cmd": "appops get SYSTEM_ALERT_WINDOW", "ok": bool(op_run.get("ok")),
                         "returncode": op_run.get("returncode"),
                         "stderr": (op_run.get("stderr") or "").strip()[:300]})
    overlays = ads_scan.parse_overlays(op_run.get("stdout", ""))

    # ---- فحص الأيقونات: كذا طريقة بالترتيب، واللي بيرجّع تطبيقات مستخدم فعلاً هو اللي يتقبل ----
    third_set = set(third)
    icon_debug = []

    def note_attempt(cmd_text: str, run: dict, found=None) -> dict:
        entry = {
            "cmd": cmd_text,
            "ok": bool(run.get("ok")),
            "returncode": run.get("returncode"),
            "stdout_head": "\n".join((run.get("stdout") or "").splitlines()[:20]),
            "stderr_head": "\n".join((run.get("stderr") or "").splitlines()[:5]),
        }
        if found is not None:
            names = sorted(found)
            entry["found_count"] = len(names)
            entry["found_sample"] = ", ".join(names[:10])
            entry["overlap"] = len(set(names) & third_set)
        icon_debug.append(entry)
        return entry

    methods = (
        ("brief", "launcher_activities",
         "adb shell cmd package query-activities --brief -a MAIN -c LAUNCHER --user 0"),
        ("alt", "launcher_activities_alt",
         "adb shell cmd package query-activities -a MAIN -c LAUNCHER --user 0"),
        ("pm", "pm_query_activities",
         "adb shell pm query-activities -a MAIN -c LAUNCHER --user 0"),
    )
    launcher = set()
    icon_source = ""
    for name, key, label in methods:
        run = _ads_run(list(ads_scan.read_command(key)))
        out["steps"].append({"cmd": label, "ok": bool(run.get("ok")),
                             "returncode": run.get("returncode"),
                             "stderr": (run.get("stderr") or "").strip()[:300]})
        found = ads_scan.parse_launcher(run.get("stdout", ""))
        entry = note_attempt(label, run, found)
        # الشرط المهم: لازم تلاقي حزمة واحدة على الأقل من تطبيقات المستخدم،
        # وإلا يبقى رجّعت حزم نظام بس — فاشلة، ونكمّل للطريقة اللي بعدها
        if run.get("ok") and entry.get("overlap", 0) > 0:
            launcher, icon_source = found, name
            break

    icons = ads_scan.launcher_map(third.keys(), launcher, bool(icon_source))

    if not icon_source:
        # طريقة لكل حزمة لوحدها — أبطأ، ومابتتأثرش بمشاكل أمر اللانشر الجماعي
        icons = {}
        for index, package in enumerate(list(third.keys())[:RESOLVE_MAX_PACKAGES]):
            cmd = list(ads_scan.read_command("resolve_activity_prefix")) + [package]
            got = _ads_run(cmd, timeout=20)
            value = ads_scan.parse_resolve(got.get("stdout", ""), package)
            icons[package] = value
            if index < 3:
                note_attempt("adb shell cmd package resolve-activity --brief ... " + package,
                             got)["verdict"] = {True: "ليه أيقونة", False: "مفيش",
                                                None: "مش معروفة"}.get(value, "")
        # لازم تلاقي أيقونة واحدة على الأقل، وإلا تبقى طريقة مش موثوقة
        if any(value is True for value in icons.values()):
            icon_source = "resolve"

    if not icon_source:
        # آخر طريقة: dumpsys package لكل حزمة، وندوّر على فئة اللانشر
        icons = {}
        for index, package in enumerate(list(third.keys())[:RESOLVE_MAX_PACKAGES]):
            cmd = list(ads_scan.read_command("pm_details_prefix")) + [package]
            got = _ads_run(cmd, timeout=25)
            value = ads_scan.parse_launcher_from_dump(got.get("stdout", ""))
            icons[package] = value
            if index < 3:
                note_attempt("adb shell dumpsys package " + package, got)["verdict"] = {
                    True: "فيه فئة اللانشر", False: "مفيش فئة اللانشر",
                    None: "مخرجات فاضية"}.get(value, "")
        if any(value is True for value in icons.values()):
            icon_source = "dump"

    if not icon_source:
        icon_source = "none"
    launcher_ok = icon_source != "none"

    out["icon_debug"] = icon_debug
    out["icon_source"] = icon_source

    apps = ads_scan.scan_payload(third, installers, overlays, icons, None, None, disabled)
    # التفاصيل (إشعارات/قارئ إشعارات/تاريخ التثبيت) للحزم اللي مالهاش أيقونة بس
    details = {}
    for app in [a for a in apps if a["has_icon"] is False][:10]:
        cmd = list(ads_scan.read_command("pm_details_prefix")) + [app["package"]]
        got = _ads_run(cmd, timeout=30)
        parsed = ads_scan.parse_details(got.get("stdout", ""))
        parsed["installed"] = ads_scan.parse_install_date(got.get("stdout", ""))
        details[app["package"]] = parsed
    if details:
        apps = ads_scan.scan_payload(third, installers, overlays, icons, details, None, disabled)

    # قايمة مختصرة لكل حزمة: شغال/معطّل + ليه أيقونة ولا لأ — صورة واحدة تحسم كل حاجة
    out["package_list"] = [{
        "package": a["package"],
        "disabled": bool(a.get("disabled")),
        "has_icon": a["has_icon"],
        "installer_state": a.get("installer_state", "unknown"),
        "suspicious": bool(a["suspicious"]),
    } for a in apps]
    out.update(ok=True, apps=apps, summary=ads_scan.summary(apps),
               icon_check_available=launcher_ok, icon_source=icon_source,
               icon_debug=icon_debug,
               raw=(op_run.get("stdout") or "")[:3000],
               seconds=round((datetime.now() - started).total_seconds(), 1))
    return out


def ads_action(package: str, action: str) -> dict:
    """تعطيل أو حذف تطبيق مستخدم — بعد تحقق كامل، وبتسجيل في سجل الأدلة."""
    if not ads_scan.valid_package(package):
        return {"ok": False, "error": "اسم حزمة غير صالح"}
    if ads_scan.is_system(package):
        return {"ok": False, "error": "ده تطبيق نظام — القسم ده ما بيلمسش تطبيقات النظام"}
    try:
        argv = ads_scan.action_command(action, package)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    found = adb_tools.resolve("adb")
    if not found["found"]:
        return {"ok": False, "error": found["error"]}
    result = adb_tools.run([found["path"]] + ads_scan.adb_argv(argv), timeout=60,
                           label=f"adb shell pm {action} {package}")
    text = ((result.get("stdout") or "") + (result.get("stderr") or "")).strip()
    ok = bool(result.get("ok")) and "failure" not in text.lower() and "error" not in text.lower()
    log_event("ads-action", {"action": action, "package": package, "ok": ok,
                             "returncode": result.get("returncode"), "output": text[:200]})
    return {"ok": ok, "action": action, "package": package,
            "label": ads_scan.ACTION_LABELS.get(action, action),
            "returncode": result.get("returncode"),
            "output": text[:400],
            "error": "" if ok else (result.get("error") or text or "الأمر فشل من غير رسالة")}


def device_mode(mode: str) -> dict:
    """إعادة تشغيل الجهاز لوضع الداونلود/الريكفري/البوتلودر — إعادة تشغيل بس، وبتتسجل."""
    started = datetime.now()
    out = {"ok": False, "mode": mode, "label": device_modes.mode_label(mode), "error": "",
           "returncode": None, "output": "", "connected": None, "message": "",
           "hint": device_modes.hint(mode), "serial": "", "seconds": 0.0,
           "steps": device_modes.steps(mode), "limits": device_modes.limits(mode)}
    try:
        args = device_modes.mode_command(mode)
    except ValueError as exc:
        out["error"] = str(exc)
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out

    status = adb_tools.status(quick=True)
    out["serial"] = status.get("serial", "")
    if not status.get("connected"):
        out["error"] = "مفيش جهاز متصل — وصّل الكابل وفعّل تصحيح USB الأول."
        out["connected"] = False
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out

    found = adb_tools.resolve("adb")
    if not found["found"]:
        out["error"] = found["error"]
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out

    result = adb_tools.run([found["path"]] + list(args), timeout=30,
                           label="adb " + " ".join(args))
    text = ((result.get("stdout") or "") + (result.get("stderr") or "")).strip()
    ok = bool(result.get("ok"))
    log_event("device-mode", {"mode": mode, "label": out["label"], "serial": out["serial"],
                              "ok": ok, "returncode": result.get("returncode"),
                              "output": text[:200],
                              "at": datetime.now().isoformat(timespec="seconds")})
    out.update(ok=ok, returncode=result.get("returncode"), output=text[:400])
    if not ok:
        special = device_modes.fail_message(mode)
        out["error"] = special or (text or result.get("error")
                                   or "الأمر فشل — الجهاز ممكن مايدعمش الوضع ده.")
        if special and text:
            out["output"] = text[:400]
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out

    # بعد الأمر: لحظة صغيرة ونقرا الحالة تاني — عشان نقول للمستخدم هو فين دلوقتي
    try:
        if MODE_WAIT_SECONDS:
            time.sleep(MODE_WAIT_SECONDS)
    except Exception:
        pass
    after = adb_tools.status(quick=True)
    out["connected"] = bool(after.get("connected"))
    if out["connected"]:
        out["message"] = ("الجهاز لسه متصل — ممكن يكون لسه بيرستر. اقرا الحالة تاني بعد ثانيتين.")
    else:
        out["message"] = device_modes.after_message(mode)
    out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
    return out


def port_check(kind: str = "edl") -> dict:
    """تشخيص صغير: هل بورت EDL (9008) أو MTK (Preloader/VCOM) ظاهر على ويندوز؟"""
    usb = usb_scan.read_windows_usb(timeout=20)
    devices = usb.get("devices", [])
    if kind == "mtk":
        state = device_modes.mtk_port_state(devices)
    else:
        state = device_modes.edl_driver_state(devices)
    out = {"ok": bool(usb.get("ran")), "kind": kind, "present": bool(state["present"]),
           "platform": usb.get("platform", ""), "error": usb.get("error", ""), "text": ""}
    if out["platform"] != "windows":
        out["text"] = "الفحص ده من ويندوز بس — على غير ويندوز شوف إدارة الأجهزة بنفسك."
    elif state["present"]:
        out["text"] = ("بورت MTK ظاهر على ويندوز — جاهز." if kind == "mtk"
                       else "درايفر 9008 ظاهر على ويندوز — جاهز.")
    else:
        out["text"] = ("مفيش بورت MTK ظاهر دلوقتي — اعمل الخطوات اليدوية تحت واراقب تاني."
                       if kind == "mtk" else
                       "درايفر 9008 مش ظاهر — لو الجهاز في EDL وسايبه كده، "
                       "سطّب Qualcomm HS-USB QDLoader 9008.")
    return out


def edl_driver() -> dict:
    return port_check("edl")


def _run_tool(name: str, args: tuple, timeout: int = 25) -> dict:
    """ينفّذ أداة خارجية بمسارها المطلق (لو موجودة)."""
    found = shutil.which(name) or ""
    if not found:
        return {"ok": False, "stdout": "", "stderr": "",
                "error": f"{name} مش متسطّب على الجهاز."}
    try:
        proc = subprocess.run([found] + list(args), capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "stderr": "", "error": f"{name} اتأخر في الرد."}
    except OSError as exc:
        return {"ok": False, "stdout": "", "stderr": "", "error": f"تعذّر تشغيل {name}: {exc}"}
    return {"ok": proc.returncode == 0, "stdout": proc.stdout or "",
            "stderr": proc.stderr or "", "returncode": proc.returncode, "error": ""}


def ios_state() -> dict:
    """وضع الآيفون الحالي: عادي / Recovery / DFU — قراءة بس."""
    tools = {name: bool(shutil.which(name)) for name in
             ("idevice_id", "ideviceinfo", "ideviceenterrecovery", "irecovery")}
    out = {"ok": False, "mode": "none", "label": ios_modes.mode_label("none"),
           "serial": "", "model": "", "message": "", "tools": tools,
           "can_enter_recovery": False, "dfu": ios_modes.dfu_steps(""), "error": ""}

    if not any(tools.values()):
        out["error"] = "مفيش أدوات libimobiledevice — " + ios_modes.INSTALL_HINT
        out["message"] = out["error"]
        return out

    udids = []
    if tools["idevice_id"]:
        listed = _run_tool("idevice_id", ("-l",))
        udids = [line.strip() for line in (listed.get("stdout") or "").splitlines()
                 if ios_modes.valid_udid(line.strip())]

    mode = "none"
    serial = ""
    model = ""
    if udids and tools["ideviceinfo"]:
        product = _run_tool("ideviceinfo", ("-k", "ProductType"))
        if product.get("ok") and (product.get("stdout") or "").strip():
            mode = "normal"
            model = (product.get("stdout") or "").strip()
            got_serial = _run_tool("ideviceinfo", ("-k", "SerialNumber"))
            if got_serial.get("ok"):
                serial = (got_serial.get("stdout") or "").strip()

    if mode == "none" and tools["irecovery"]:
        query = _run_tool("irecovery", ("-q",))
        parsed = ios_modes.parse_irecovery(query.get("stdout", "") + query.get("stderr", ""))
        if parsed["mode"]:
            mode = parsed["mode"]
            model = parsed["product"] or model
            serial = parsed["serial"] or serial

    out.update(ok=True, mode=mode, label=ios_modes.mode_label(mode),
               serial=serial, model=model, can_enter_recovery=bool(udids and mode == "normal"),
               dfu=ios_modes.dfu_steps(model))
    if mode == "normal":
        out["message"] = "الجهاز شغال عادي (وضع Normal) — تقدر تدخّله Recovery من هنا."
    elif mode == "recovery":
        out["message"] = ("الجهاز في وضع Recovery — تقدر تعمل Restore/Update من iTunes أو "
                          "Apple Devices، أو تسيبه يخرج لوحده بعد ١٥ دقيقة.")
    elif mode == "dfu":
        out["message"] = ("الجهاز في وضع DFU — iTunes/Apple Devices هتشوفه محتاج استعادة. "
                          "مفيش أمر بيتنفذ من هنا.")
    else:
        out["message"] = ("مفيش آيفون متصل. لو الجهاز في Recovery/DFU لازم درايفر Apple "
                          "على ويندوز وirecovery متسطّبة.")
    return out


def ios_recovery() -> dict:
    """إدخال الآيفون وضع الريكفري — إدخال وضع بس، مفيش restore."""
    state = ios_state()
    out = {"ok": False, "error": "", "mode": state.get("mode", ""), "serial": "",
           "message": "", "returncode": None, "output": ""}
    if not state.get("tools", {}).get("ideviceenterrecovery"):
        out["error"] = ("ideviceenterrecovery مش متسطّبة — " + ios_modes.INSTALL_HINT)
        return out
    if not state.get("can_enter_recovery"):
        out["error"] = ("مفيش آيفون في الوضع العادي. " + (state.get("message") or ""))
        return out

    listed = _run_tool("idevice_id", ("-l",))
    udids = [line.strip() for line in (listed.get("stdout") or "").splitlines()
             if ios_modes.valid_udid(line.strip())]
    if not udids:
        out["error"] = "مفيش UDID — وصّل الكابل ووافق على «Trust» على شاشة الآيفون."
        return out
    try:
        args = ios_modes.recovery_command(udids[0])
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    result = _run_tool(args[0], tuple(args[1:]))
    text = ((result.get("stdout") or "") + (result.get("stderr") or "")).strip()
    ok = bool(result.get("ok"))
    log_event("ios-recovery", {"ok": ok, "udid_tail": udids[0][-6:],
                               "returncode": result.get("returncode"),
                               "output": text[:200],
                               "at": datetime.now().isoformat(timespec="seconds")})
    out.update(ok=ok, returncode=result.get("returncode"), output=text[:300])
    if ok:
        out["message"] = "الجهاز دخل وضع Recovery — الشاشة هتفضل سودة، وiTunes/Apple Devices هيشوفوه."
    else:
        out["error"] = text or result.get("error") or "الأمر فشل."
    return out


def mtk_start(payload: dict) -> dict:
    """يبدأ تشغيل MTKClient في الخلفية (مخرجات حية + إعادة محاولة) ويرجّع معرّف المهمة."""
    serial = ""
    try:
        devices = store.load_devices()
        if devices:
            serial = str(devices[-1].get("serial_partial", "") or "")
    except Exception:
        serial = ""
    command = str(payload.get("command", ""))
    try:
        job_id = mtkclient_tool.start(command, serial=serial)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    log_event("mtk-start", {"command": command, "job": job_id,
                            "at": datetime.now().isoformat(timespec="seconds")})
    return {"ok": True, "job_id": job_id}


def mtk_progress(job_id: str) -> dict:
    return mtkclient_tool.job_state(job_id)


def _current_serial() -> str:
    """سيريال آخر جهاز متسجل — للاسم وللملفات."""
    try:
        devices = store.load_devices()
        if devices:
            return str(devices[-1].get("serial_partial", "") or "")
    except Exception:
        pass
    return ""


def mtk_partitions() -> dict:
    """جدول البارتيشنات اللي اتقرا آخر مرة (للعرض والحجم قبل القراءة)."""
    rows = mtkclient_tool.known_partitions()
    for row in rows:
        row["size_human"] = mtkclient_tool.human_size(row.get("size_bytes") or 0)
    return {"ok": True, "partitions": rows, "count": len(rows),
            "parts_dir": str(mtkclient_tool.part_out_path("x", "").parent),
            "large_bytes": mtkclient_tool.LARGE_BYTES}


def mtk_partition_plan(payload: dict) -> dict:
    """خطة قراءة قسم: المكان والحجم وهل محتاج تحذير قبل البدء."""
    plan = mtkclient_tool.plan_partition(str(payload.get("partition", "")),
                                        serial=_current_serial())
    if not plan.get("ok"):
        return plan
    plan["warn"] = plan.get("warn") or (
        f"هيتحفظ في: {plan['out_path']}" + (f" — الحجم {plan['size_human']}" if plan.get("size_human") else ""))
    return plan


def mtk_read_partition(payload: dict) -> dict:
    """قراءة قسم واحد `r <partition> <outfile>` — قراءة بس وبعد تحذير الحجم."""
    partition = str(payload.get("partition", "")).strip()
    plan = mtkclient_tool.plan_partition(partition, serial=_current_serial())
    if not plan.get("ok"):
        return plan
    if plan.get("needs_confirm") and not payload.get("confirm_large"):
        return {**plan, "needs_confirm": True, "started": False}
    try:
        job_id = mtkclient_tool.start("r", serial=_current_serial(),
                                      partition=partition, out_file=plan["out_path"])
    except ValueError as exc:
        return {"ok": False, "partition": partition, "error": str(exc)}
    log_event("mtk-part", {"partition": partition, "out_path": plan["out_path"],
                           "size_bytes": plan.get("size_bytes"), "job": job_id})
    return {**plan, "ok": True, "started": True, "job_id": job_id}


def mtk_run(command: str) -> dict:
    """تشغيل MTKClient (أداة خارجية) — قراءة بس في v0.31، وكل خطوة بتتسجل."""
    serial = ""
    try:
        devices = store.load_devices()
        if devices:
            serial = str(devices[-1].get("serial_partial", "") or "")
    except Exception:
        serial = ""
    result = mtkclient_tool.run(command, serial=serial)
    log_event("mtk-run", {"command": command, "ok": result.get("ok"),
                          "returncode": result.get("returncode"),
                          "dump_dir": result.get("dump_dir", ""),
                          "output": (result.get("output") or "")[:200],
                          "at": datetime.now().isoformat(timespec="seconds")})
    return result


def edl_run(command: str, loader: str = "", partition: str = "") -> dict:
    """تشغيل edl (أداة خارجية) — قراءة بس، واللودر إلزامي، وكل خطوة بتتسجل."""
    serial = ""
    try:
        devices = store.load_devices()
        if devices:
            serial = str(devices[-1].get("serial_partial", "") or "")
    except Exception:
        serial = ""
    result = edl_tool.run(command, loader=loader, partition=partition, serial=serial)
    log_event("edl-run", {"command": command, "loader": loader, "partition": partition,
                          "ok": result.get("ok"), "returncode": result.get("returncode"),
                          "dump_dir": result.get("dump_dir", ""),
                          "python": result.get("python", ""),
                          "output": (result.get("output") or "")[:200],
                          "at": datetime.now().isoformat(timespec="seconds")})
    return result


def spd_run(payload: dict) -> dict:
    """تشغيل spd_dump (أداة خارجية) — قراءة بس، واللودرات إلزامية، وكل خطوة بتتسجل."""
    serial = ""
    try:
        devices = store.load_devices()
        if devices:
            serial = str(devices[-1].get("serial_partial", "") or "")
    except Exception:
        serial = ""
    command = str(payload.get("command", ""))
    result = spd_tool.run(
        command,
        fdl1=str(payload.get("fdl1", "")),
        fdl2=str(payload.get("fdl2", "")),
        fdl1_addr=str(payload.get("fdl1_addr", spd_tool.DEFAULT_FDL1_ADDR)),
        fdl2_addr=str(payload.get("fdl2_addr", spd_tool.DEFAULT_FDL2_ADDR)),
        partition=str(payload.get("partition", "")),
        offset=str(payload.get("offset", "")),
        size=str(payload.get("size", "")),
        list_file=str(payload.get("list_file", "")),
        serial=serial)
    log_event("spd-run", {"command": command, "partition": str(payload.get("partition", ""))[:40],
                          "fdl1": str(payload.get("fdl1", ""))[:60],
                          "fdl2": str(payload.get("fdl2", ""))[:60],
                          "ok": result.get("ok"), "returncode": result.get("returncode"),
                          "dump_dir": result.get("dump_dir", ""),
                          "output": (result.get("output") or "")[:200],
                          "at": datetime.now().isoformat(timespec="seconds")})
    return result


def samloader_run(payload: dict) -> dict:
    """تشغيل samloader (أداة خارجية) — قراءة بس، وكل خطوة بتتسجل."""
    serial = ""
    try:
        devices = store.load_devices()
        if devices:
            serial = str(devices[-1].get("serial_partial", "") or "")
    except Exception:
        serial = ""
    command = str(payload.get("command", ""))
    files = payload.get("files")
    if not isinstance(files, list):
        files = []
    result = samloader_tool.run(
        command,
        pit_file=str(payload.get("pit_file", "")),
        files=[str(f) for f in files],
        serial=serial,
        no_reboot=bool(payload.get("no_reboot")))
    log_event("samloader-run", {"command": command,
                                "pit_file": str(payload.get("pit_file", ""))[:80],
                                "files": [str(f)[:80] for f in files][:10],
                                "ok": result.get("ok"), "returncode": result.get("returncode"),
                                "dump_file": result.get("dump_file", ""),
                                "no_reboot": bool(payload.get("no_reboot")),
                                "model": (result.get("device") or {}).get("model", ""),
                                "output": (result.get("output") or "")[:200],
                                "at": datetime.now().isoformat(timespec="seconds")})
    return result


def pymd3_run(payload: dict) -> dict:
    """تشغيل pymobiledevice3 (أداة خارجية) — قراءة بس، وكل خطوة بتتسجل."""
    command = str(payload.get("command", ""))
    key = str(payload.get("key", ""))
    result = pymd3_tool.run(command, key=key)
    log_event("pymd3-run", {"command": command, "key": key[:40],
                            "ok": result.get("ok"), "returncode": result.get("returncode"),
                            "python": result.get("python", ""),
                            "output": (result.get("output") or "")[:200],
                            "at": datetime.now().isoformat(timespec="seconds")})
    return result


def open_tools_folder(target: str = "tools") -> dict:
    """يفتح فولدر الأدوات في مستكشف الملفات — عشان المستخدم يحط MTKClient بنفسه."""
    paths = {"tools": mtkclient_tool.TOOLS_DIR, "edl": edl_tool.TOOLS_DIR,
             "loaders": edl_tool.LOADERS_DIR, "spreadtrum": spd_tool.TOOLS_DIR,
             "samloader": samloader_tool.TOOLS_DIR, "firmware": samloader_tool.FIRMWARE_DIR}
    if target not in paths:
        return {"ok": False, "error": "مسار غير معروف."}
    path = paths[target]
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": f"مقدرتش أعمل الفولدر: {exc}", "path": str(path)}
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        return {"ok": False, "error": f"مقدرتش أفتح الفولدر: {exc}", "path": str(path)}
    log_event("open-tools", {"path": str(path)})
    return {"ok": True, "path": str(path)}


def ads_remove(package: str) -> dict:
    """إزالة تطبيق مشبوه على مراحل: أدمن ← إتاحة ← حذف ← تعطيل، وكل خطوة بتتسجل."""
    steps = []
    if not ads_scan.valid_package(package):
        return {"ok": False, "error": "اسم حزمة غير صالح", "steps": steps}
    if ads_scan.is_system(package):
        return {"ok": False, "error": "ده تطبيق نظام — القسم ده ما بيلمسش تطبيقات النظام",
                "steps": steps}
    found = adb_tools.resolve("adb")
    if not found["found"]:
        return {"ok": False, "error": found["error"], "steps": steps}

    def run_step(name: str, argv: list[str], timeout: int = 60) -> dict:
        result = adb_tools.run([found["path"]] + ads_scan.adb_argv(argv),
                               timeout=timeout, label=name)
        text = ((result.get("stdout") or "") + (result.get("stderr") or "")).strip()
        ok = bool(result.get("ok")) and "failure" not in text.lower() and "error" not in text.lower()
        step = {"step": name, "cmd": " ".join(argv), "ok": ok,
                "returncode": result.get("returncode"),
                "output": text[:300], "error": "" if ok else (result.get("error") or text)}
        steps.append(step)
        log_event("ads-step", {"step": name, "cmd": " ".join(argv), "package": package,
                               "ok": ok, "returncode": result.get("returncode"),
                               "output": text[:150]})
        return step

    # 1) كشف الحالة
    policy = _ads_run(list(ads_scan.read_command("device_policy")), timeout=45)
    admins = ads_scan.parse_admins(policy.get("stdout", ""))
    admin_component = ads_scan.admin_for(package, admins)

    acc = _ads_run(list(ads_scan.read_command("accessibility")), timeout=30)
    services = ads_scan.parse_accessibility(acc.get("stdout", ""))
    acc_components = ads_scan.accessibility_for(package, services)
    detect = {"step": "كشف", "ok": True, "cmd": "",
              "output": (f"أدمن: {admin_component or 'مفيش'} · "
                         f"إتاحة: {', '.join(acc_components) or 'مفيش'}")}
    steps.append(detect)
    log_event("ads-step", {"step": "كشف", "package": package, "ok": True,
                           "admin": admin_component, "accessibility": acc_components})

    # 2) شيل الأدمن
    if admin_component:
        try:
            run_step("إزالة أدمن الجهاز", list(ads_scan.remove_admin_command(admin_component)))
        except ValueError as exc:
            steps.append({"step": "إزالة أدمن الجهاز", "ok": False, "error": str(exc)})

    # 3) اقفل خدمة الإتاحة
    if acc_components:
        remaining = [c for c in services if c not in acc_components]
        try:
            run_step("قفل خدمة الإتاحة", list(ads_scan.set_accessibility_command(remaining)))
        except ValueError as exc:
            steps.append({"step": "قفل خدمة الإتاحة", "ok": False, "error": str(exc)})

    # 4) الحذف
    uninstall = run_step("حذف للمستخدم", list(ads_scan.action_command("uninstall", package)))
    if uninstall["ok"]:
        return {"ok": True, "package": package, "steps": steps, "how": "uninstall",
                "message": "اتحذف خلاص"}

    # 5) لو رفض: تعطيل
    disable = run_step("تعطيل", list(ads_scan.action_command("disable", package)))
    if disable["ok"]:
        return {"ok": True, "package": package, "steps": steps, "how": "disable",
                "message": "الحذف اترفض، فاتعطّل. هيرجع يشتغل لو المستخدم فعّله تاني."}

    # 6) لسه رافض
    return {"ok": False, "package": package, "steps": steps, "how": "",
            "error": ("محتاج تشيله يدوي من الإعدادات: "
                      "الإعدادات ← التطبيقات ← التطبيق ← إلغاء التثبيت. "
                      "ولو مش لاقيه: الإعدادات ← الأمان ← أجهزة الإدارة، أو "
                      "الإعدادات ← سهولة الوصول ← الخدمات.")}


# ---------------------------------------------------------------- القراءة الواحدة

def _read_step(cmd: str, result: dict) -> dict:
    """ملخص أمر قراءة: نجح ولا لأ، كود الخروج، وأول ٣ أسطر من stderr."""
    stderr = (result.get("stderr") or "").strip()
    return {"cmd": cmd,
            "ok": bool(result.get("ok")),
            "returncode": result.get("returncode"),
            "stderr": "\n".join(stderr.splitlines()[:3])[:400],
            "error": (result.get("error") or "")[:200]}


def _steps_error(steps: list[dict]) -> str:
    lines = []
    for step in steps:
        if step.get("ok"):
            continue
        lines.append(f"$ {step['cmd']} → كود الخروج {step.get('returncode')}")
        for line in (step.get("error") or "").splitlines():
            lines.append("  " + line)
        for line in (step.get("stderr") or "").splitlines():
            lines.append("  " + line)
    return "\n".join(lines)[:2000]

def read_device() -> dict:
    """دوسة واحدة: كل اللي نقدر نقراه. adb الأول، وبعده fastboot، وبعده آيفون، وبعده ويندوز."""
    started = datetime.now()
    tools = tool_status()
    adb_info = adb_tools.status(quick=True)
    result = {"ok": False, "mode": "none", "brand": "", "section": "", "cards": [],
              "warnings": [], "raw": "", "seconds": 0.0, "serial_full": "",
              "adb": {k: adb_info.get(k) for k in ("found", "path", "source", "error",
                                                  "version", "server_ok", "serial",
                                                  "state", "connected", "raw", "timed_out")},
              "adb_line": adb_tools.summary_line(adb_info),
              "error_text": "", "steps": []}

    def finish(**changes) -> dict:
        result.update(**changes)
        result["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return result

    if adb_info.get("found"):
        state = adb_info.get("state", "")
        if state == "device":
            steps = []
            text = ""
            info_run = run_read("adb_info", timeout=40)
            steps.append(_read_step("adb shell (كل البيانات مرة واحدة)", info_run))
            combined = info_run.get("stdout") or ""
            if info_run.get("ok") and "###PROPS" in combined and "[ro." in combined:
                text = info_run.get("stdout", "")
            else:
                # خطة بديلة: أوامر منفصلة — لو الأمر المجمّع فشل لأي سبب
                parts = []
                for name, key in (("adb_getprop", "PROPS"), ("adb_battery", "BATTERY"),
                                  ("adb_storage", "DF")):
                    got = run_read(name, timeout=25)
                    steps.append(_read_step(name, got))
                    if got.get("ok") and (got.get("stdout") or "").strip():
                        parts.append(f"###{key}\n{got['stdout']}")
                if parts:
                    text = "\n".join(parts)

            if text.strip():
                info = device_info.parse_info(text)
                brand = info["props"].get("ro.product.manufacturer", "")
                props = info["props"]
                cards = _attach_chipset(device_info.cards_from_info(info),
                                        props.get("ro.product.model", ""),
                                        props.get("ro.product.marketname", "")
                                        or props.get("ro.product.model", ""))
                result = finish(ok=True, mode="adb", brand=brand,
                                section=device_info.section_for(brand),
                                chip=device_info.chipset(props),
                                cards=cards,
                                raw=text[:6000], steps=steps)
                return result

            # ADB متصل: منروحش لويندوز — لازم نقول السبب الحقيقي ونقف هنا
            result["warnings"].append(
                "ADB متصل بس القراءة رجّعت فاضي — شوف سبب الفشل تحت (كود الخروج وأول أسطر stderr).")
            return finish(ok=False, mode="adb", cards=[], steps=steps,
                          error_text=_steps_error(steps))
        elif state == "unauthorized":
            result["warnings"].append(
                "الموبايل ظاهر بس مش مسموح: افتح شاشته ووافق على «Allow USB debugging» "
                "(وعلّم «Always allow from this computer») ثم اقرا تاني.")
            result["error_text"] = adb_info.get("raw", "")
        elif state == "offline":
            result["warnings"].append(
                "الجهاز offline: افصل الكابل ووصّله تاني، وشغّل تصحيح USB من جديد، ثم اقرا تاني.")
            result["error_text"] = adb_info.get("raw", "")
        else:
            result["warnings"].append(adb_tools.summary_line(adb_info))
            result["error_text"] = adb_info.get("raw", "") or adb_info.get("error", "")
    if tools["fastboot"]["found"]:
        fb = run_read("fastboot_devices")
        if fb.get("ok") and fb.get("stdout", "").strip():
            vars_ = run_read("fastboot_getvar_all", timeout=40)
            text = vars_.get("stdout", "") + vars_.get("stderr", "")
            cards = device_info.cards_from_fastboot(text)
            brand = ""
            for card in cards:
                for r in card["rows"]:
                    if r["k"] == "الكودنيم":
                        brand = r["v"]
            return finish(ok=True, mode="fastboot", brand=brand, cards=cards, raw=text[:6000])

    # آيفون: libimobiledevice — قيم محددة بس، مفيش IMEI ولا UDID
    if tools.get("idevice_id", {}).get("found"):
        ids = run_read("ios_devices")
        if ids.get("ok") and ids.get("stdout", "").strip():
            vals = {}
            for name, key in (("ios_product", "ProductType"), ("ios_version", "ProductVersion"),
                              ("ios_build", "BuildVersion"), ("ios_name", "DeviceName"),
                              ("ios_serial", "SerialNumber"), ("ios_activation", "ActivationState")):
                got = run_read(name)
                if got.get("ok"):
                    vals[key] = (got.get("stdout") or "").strip()
            vals["battery"] = device_info.parse_kv(run_read("ios_battery").get("stdout", ""))
            vals["disk"] = device_info.parse_kv(run_read("ios_disk").get("stdout", ""))
            cards = device_info.cards_from_ios(vals)
            if cards:
                return finish(ok=True, mode="ios", brand="apple", section="sec-iphone",
                              cards=cards, serial_full=vals.get("SerialNumber", ""),
                              raw="\n".join(f"{k}: {v}" for k, v in vals.items()
                                             if isinstance(v, str))[:6000])
            result["warnings"].append(
                "الآيفون متوصل بس مفيش قراءة: افتح شاشته واضغط «ثق» على الكمبيوتر ثم اقرا تاني.")

    # ADB مش متاح أو التصحيح مقفول: ننزل تلقائيًا على MTP
    mtp = mtp_read.read()
    if mtp.get("devices"):
        result["warnings"].append(mtp_read.NOTICE)
        cards = device_info.mtp_cards(mtp)
        brand = (mtp["devices"][0].get("vendor") or "")
        _attach_chipset(cards, mtp["devices"][0].get("model", ""),
                        mtp["devices"][0].get("name", ""))
        return finish(ok=True, mode="mtp", brand=brand, section="", cards=cards,
                      raw=(mtp.get("raw") or "")[:6000])
    if mtp.get("note"):
        result["warnings"].append(mtp["note"])
    elif mtp.get("error"):
        result["warnings"].append(mtp["error"])

    # مفيش adb ولا fastboot: نقرا اللي ويندوز شايفه
    usb = usb_scan.read_windows_usb()
    cards = device_info.usb_cards(usb)
    brand = ""
    if usb.get("devices"):
        brand = usb["devices"][0].get("vendor", "")
    if usb.get("error") and not usb.get("devices"):
        result["warnings"].append(usb["error"])
    return finish(ok=False, mode="usb", brand=brand, cards=cards, raw=(usb.get("raw") or "")[:6000])


# ---------------------------------------------------------------- صفحة التقرير

def _esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _fmt_dt(iso: str) -> str:
    """تاريخ ووقت للعرض بترتيب لاتيني واضح (بدون لخبطة اتجاه)."""
    if not iso:
        return ""
    return iso[:16].replace("T", " ")


def _status_label(device: dict) -> str:
    status = device.get("status", "جاري")
    return {"خلص": "تم", "مرفوض": "العميل رفض", "مستني قطعة": "مستني قطعة"}.get(status, "جاري العمل")


def _shop_name() -> str:
    return _esc(store.load_shop()["name"] or "ورشة صيانة المحمول")


def _logo_html() -> str:
    """شعار المحل في الترويسة، أو فاضي لو مفيش شعار مرفوع."""
    return '<img class="shoplogo" src="/api/shop/logo" alt="شعار المحل">' if intake.logo_path() else ""


def _shop_phone_html() -> str:
    """رقم تليفون الورشة كعنصر <bdi> (عشان الأرقام ما تتقلبش في RTL)، أو فاضي."""
    phone = store.load_shop()["phone"]
    return f'<bdi dir="ltr">{_esc(phone)}</bdi>' if phone else ""


def report_html(device: dict) -> str:
    """صفحة تقرير عربية للطباعة من المتصفح. كل القيم مهرّبة، ومفيش بيانات حساسة."""
    template = TEMPLATES_BY_ID.get(device.get("fault_template", ""))
    fault_title = template["title"] if template else ""
    steps = device.get("steps") or []
    rows = "".join(
        f"<li><span class='t' dir=\"ltr\">{_esc(s.get('time', '')[11:16])}</span> {_esc(s.get('text', '').split(SAVED_MARK)[0])}</li>"
        for s in steps
    ) or "<li class='muted'>لا خطوات مسجلة.</li>"

    def field(label: str, value: str) -> str:
        return f"<div class='f'><dt>{_esc(label)}</dt><dd>{_esc(value) or '—'}</dd></div>"

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>تقرير جهاز — {_esc(device.get('model')) or 'بدون موديل'}</title>
<style>
  :root{{--ink:#111827;--muted:#6b7280;--line:#d1d5db;--accent:#0e7490}}
  *{{box-sizing:border-box}}
  body{{margin:0;background:#f3f4f6;color:var(--ink);font-family:system-ui,"Segoe UI",Tahoma,sans-serif;line-height:1.8}}
  .sheet{{max-width:820px;margin:24px auto;background:#fff;padding:32px;border-radius:12px}}
  header{{display:flex;justify-content:space-between;align-items:flex-start;border-bottom:3px solid var(--accent);padding-bottom:12px;margin-bottom:20px;gap:16px}}
  .shoplogo{{max-height:54px;max-width:160px;object-fit:contain;margin-bottom:6px;display:block;margin-inline-start:auto}}
  h1{{margin:0;font-size:1.5rem}}
  .shop{{color:var(--muted);font-size:.95rem;text-align:left}}
  dl{{display:grid;grid-template-columns:1fr 1fr;gap:8px 20px;margin:0 0 18px}}
  .f{{border-bottom:1px dotted var(--line);padding-bottom:4px}}
  dt{{font-size:.8rem;color:var(--muted)}}
  dd{{margin:0;font-weight:600}}
  h2{{font-size:1.05rem;color:var(--accent);margin:22px 0 8px}}
  ul{{margin:0;padding-inline-start:20px}}
  li{{margin-bottom:6px}}
  .t{{color:var(--muted);font-size:.85rem;font-variant-numeric:tabular-nums}}
  dd[dir=ltr]{{font-variant-numeric:tabular-nums}}
  .box{{border:1px solid var(--line);border-radius:10px;padding:12px}}
  .muted{{color:var(--muted)}}
  footer{{margin-top:26px;border-top:1px solid var(--line);padding-top:10px;color:var(--muted);font-size:.8rem}}
  .print{{position:fixed;inset-block-start:16px;inset-inline-start:16px;background:var(--accent);color:#fff;border:0;border-radius:10px;padding:12px 20px;font-size:1rem;font-weight:700;cursor:pointer;min-height:48px}}
  @media print{{
    body{{background:#fff}}
    .sheet{{margin:0;padding:0;border-radius:0;max-width:none}}
    .print{{display:none}}
    @page{{margin:16mm}}
  }}
</style>
</head>
<body>
<button class="print" onclick="window.print()">طباعة التقرير</button>
<div class="sheet">
  <header>
    <div>
      <h1>تقرير فحص جهاز</h1>
      <div class="muted">تاريخ التقرير: <span dir="ltr">{_esc(datetime.now().astimezone().strftime('%Y-%m-%d %H:%M'))}</span></div>
    </div>
    <div class="shop">{_logo_html()}{_shop_name()}{"<br>" + _shop_phone_html() if _shop_phone_html() else ""}<br>رقم المتابعة: {_esc(device.get('id'))}</div>
  </header>

  <dl>
    {field('العميل', device.get('customer_name'))}
    {field('تليفون', device.get('customer_phone'))}
    {field('الموديل', device.get('model'))}
    {field('سيريال (جزئي)', device.get('serial_partial'))}
    <div class='f'><dt>تاريخ الدخول</dt><dd dir="ltr" style="text-align:right">{_esc(_fmt_dt(device.get('created_at', ''))) or '—'}</dd></div>
    {field('حالة العمل', _status_label(device))}
  </dl>

  <h2>الشكوى / العطل</h2>
  <div class="box">{_esc(fault_title)}<br>{_esc(device.get('fault_text')) or '<span class="muted">لم يُكتب وصف.</span>'}</div>

  <h2>الخطوات اللي اتعملت</h2>
  <ul>{rows}</ul>

  <h2>النتيجة</h2>
  <div class="box">{_esc(device.get('result')) or '<span class="muted">لسه ما اتحددتش.</span>'}</div>

  <footer>
    التقرير ده بيوصف الفحص والخطوات اللي اتعملت على الجهاز. البرنامج بيشتغل محليًا عند الورشة،
    والسجل محفوظ عندها فقط. بيانات شخصية أو صور العميل مش جزء من التقرير.
  </footer>
</div>
</body>
</html>"""


def receipt_html(device: dict) -> str:
    """إيصال استلام للطباعة: حالة الجهاز وقت الدخول والحساب. تكلفة القطع مش بتظهر."""
    def row(label, value):
        return f"<tr><th>{_esc(label)}</th><td>{_esc(value) or '—'}</td></tr>"

    refused = business.is_refused(device)
    overpaid = business.overpaid(device)
    refund = business.refund_due(device)
    rows = "".join([
        row("رقم المتابعة", device.get("id")),
        row("التاريخ", _fmt_dt(device.get("created_at", ""))),
        row("العميل", device.get("customer_name")),
        row("التليفون", device.get("customer_phone")),
        row("الموديل", device.get("model")),
        row("السيريال (جزئي)", device.get("serial_partial")),
        row("العطل", device.get("fault_text")),
        row("حالة الجهاز وقت الاستلام", device.get("condition")),
        row("الملحقات", device.get("accessories")),
        row("الحالة", "بدون إصلاح — الجهاز رجع للعميل زي ما هو") if refused else "",
        "" if refused else row("السعر المتفق عليه", device.get("price")),
        row("المدفوع", device.get("paid")),
        "" if refused else row("الباقي", f"{max(business.balance(device), 0):g}" if device.get("price") else ""),
        "" if refused else (row("مدفوع زيادة", f"{overpaid:g}") if overpaid else ""),
        row("مسترد للعميل", f"{refund:g}") if refund else "",
    ])
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>إيصال استلام {_esc(device.get('id'))}</title>
<style>
body{{font-family:system-ui,"Segoe UI",Tahoma,sans-serif;max-width:640px;margin:20px auto;padding:0 16px;color:#111}}
.shoplogo{{max-height:52px;max-width:150px;object-fit:contain;display:block}}
table{{width:100%;border-collapse:collapse}}th,td{{border:1px solid #bbb;padding:6px 10px;text-align:right;vertical-align:top}}
th{{width:38%;background:#f3f4f6}}.sign{{display:flex;justify-content:space-between;margin-top:48px}}
@media print{{button{{display:none}}}}
</style></head><body>
<button onclick="window.print()">طباعة</button>
{_logo_html()}
<h2>إيصال استلام جهاز — {_shop_name()}</h2>
<p>{_shop_phone_html()}</p>
<table>{rows}</table>
<p>يُرجى الاحتفاظ بالإيصال وتقديمه عند الاستلام.</p>
<div class="sign"><span>توقيع العميل: ____________</span><span>توقيع الفني: ____________</span></div>
</body></html>"""


# ---------------------------------------------------------------- التصدير

CSV_FIELDS = ("id", "created_at", "updated_at", "model", "serial_partial", "fault_template",
              "fault_text", "customer_name", "customer_phone", "status", "result",
              "condition", "accessories", "price", "parts_cost", "paid",
              "delivered_at", "warranty_days")


def devices_csv(devices: list[dict]) -> str:
    def cell(value) -> str:
        text = str(value or "")
        # منع Excel من تنفيذ خلية كمعادلة
        return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text

    def phone(value) -> str:
        text = str(value or "")
        # Excel بيشيل صفر البداية من الرقم؛ الصيغة دي بتخليه نص (أرقام بس، فمفيش خطر)
        return f'="{text}"' if re.fullmatch(r"0[0-9]+", text) else cell(text)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_FIELDS + ("steps",))
    for d in devices:
        steps = " | ".join(s.get("text", "") for s in d.get("steps") or [])
        writer.writerow([(phone if f == "customer_phone" else cell)(d.get(f)) for f in CSV_FIELDS] + [cell(steps)])
    return buf.getvalue()


# ---------------------------------------------------------------- السيرفر

class Handler(BaseHTTPRequestHandler):
    server_version = "WorkshopTool/" + VERSION

    # ---------- أدوات
    def _write_body(self, body: bytes) -> bool:
        """كتابة الرد. لو المتصفح قطع الاتصال، بنسكت ونسجل سطر في السجل بدل traceback."""
        try:
            self.wfile.write(body)
            return True
        except OSError as exc:
            if is_client_gone(exc):
                log_event("client-gone", {"path": self.path[:120], "error": type(exc).__name__})
                return False
            raise

    def _json(self, data, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self._write_body(body)

    def _html(self, text: str, status: int = 200):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self._write_body(body)

    def _download(self, text: str, content_type: str, filename: str):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self._write_body(body)

    def _download_bytes(self, body: bytes, content_type: str, filename: str, inline: bool = False):
        # اسم الملف ممكن يكون عربي: الهيدر لازم يبقى ASCII، والاسم الحقيقي بيتحط في filename*
        ascii_name = filename.encode("ascii", "ignore").decode().strip() or "file"
        encoded = quote(filename, safe="")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition",
                         ('inline; ' if inline else 'attachment; ')
                         + f'filename="{ascii_name}"; filename*=UTF-8\'\'{encoded}')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._write_body(body)

    def _host_ok(self) -> bool:
        """رفض أي اسم مضيف غير محلي (حماية من DNS rebinding)."""
        try:
            host = urlparse("//" + (self.headers.get("Host") or "")).hostname
        except ValueError:
            return False
        return host in ("127.0.0.1", "localhost")

    def _origin_ok(self) -> bool:
        """رفض أي POST جاي من صفحة خارجية (حماية من CSRF على السيرفر المحلي)."""
        origin = self.headers.get("Origin")
        if not origin:
            return True  # طلب محلي مباشر أو أداة سطر أوامر
        try:
            host = urlparse(origin).hostname or ""
        except ValueError:
            return False
        return host in ("127.0.0.1", "localhost")

    def _payload(self, limit: int = 200_000) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return None
        if length <= 0 or length > limit:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    # ---------- GET
    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "طلب مرفوض: مضيف غير محلي"}, 403)
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            return self._html((BASE / "index.html").read_text(encoding="utf-8"))
        if path == "/api/adb":
            # بدون تسجيل في السجل: الواجهة بتسأل كل 8 ثواني، والسجل مايتملاش بصفحات
            info = adb_tools.status(quick=True)
            return self._json({**info, "line": adb_tools.summary_line(info)})
        if path == "/api/apps":
            return self._json({"apps": local_apps.detect_all(),
                               "note": local_apps.platform_note()})
        if path == "/api/pymd3/status":
            return self._json(pymd3_tool.status())
        if path == "/api/samloader/status":
            return self._json(samloader_tool.status())
        if path == "/api/mtk/progress":
            return self._json(mtk_progress((query.get("id") or [""])[0]))
        if path == "/api/spd/status":
            return self._json(spd_tool.status())
        if path == "/api/edl/status":
            return self._json(edl_tool.status())
        if path == "/api/mtk/status":
            return self._json(mtkclient_tool.status())
        if path == "/api/mtk/partitions":
            return self._json(mtk_partitions())
        if path == "/api/status":
            modules = module_status()
            return self._json({"version": VERSION, "tools": tool_status(),
                               "destructive_execution": "disabled-simulated-only",
                               "modules_installed": [m["id"] for m in modules if m["installed"]],
                               "modules_total": len(modules)})
        if path == "/api/modules":
            return self._json({"version": VERSION, "modules": module_status(),
                               "execution": "disabled-v0.3"})
        if path == "/api/drivers":
            scan = dm.scan()
            files = dm.list_files()
            problems = driver_scan.problem_scan()
            return self._json({"version": VERSION, **scan,
                               "files": files,
                               "file_groups": driver_scan.group_files(files),
                               "problems": problems.get("devices", []),
                               "problems_error": problems.get("error", ""),
                               "problems_note": problems.get("note", ""),
                               "links": driver_scan.links(),
                               "tips": driver_scan.tips(),
                               "links_note": driver_scan.NOTE,
                               "drivers_dir": str(dm.DRIVERS_DIR),
                               "is_admin": dm.is_admin(),
                               "downloads_from_program": "none-links-only"})
        if path == "/api/usb":
            result = usb_scan.read_windows_usb()
            log_event("usb-read", {"ran": result.get("ran"), "source": result.get("source", ""),
                                   "count": len(result.get("devices") or []),
                                   "error": result.get("error", "")[:120]})
            return self._json(result)
        if path == "/api/log":
            return self._json({"entries": read_log()})
        if path == "/api/shop":
            return self._json({**store.load_shop(), "has_logo": bool(intake.logo_path())})
        if path == "/api/shop/logo":
            logo = intake.logo_path()
            if not logo:
                return self._json({"error": "مفيش شعار مرفوع"}, 404)
            kind = "image/png" if logo.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
            return self._download_bytes(logo.read_bytes(), kind, "shop-logo", inline=True)
        if path == "/api/devicesdb":
            return self._json(devices_db.status())
        if path == "/api/intake":
            device_id = (query.get("id") or [""])[0]
            device = store.find_device(device_id) if device_id else None
            if device_id and not device:
                return self._json({"ok": False, "error": "الجهاز مش موجود في السجل"}, 404)
            record = intake.load(device_id, device)
            return self._json({
                "ok": True,
                "record": record,
                "fields": [{"key": key, "label": label, "limit": limit}
                           for key, (label, limit) in intake.FIELDS.items()],
                "checklist": list(intake.CHECKLIST),
                "states": list(intake.STATES),
                "declarations": [{"title": title, "text": text} for title, text in intake.DECLARATIONS],
                "has_logo": bool(intake.logo_path()),
            })
        if path == "/api/intake/photo":
            device_id = (query.get("id") or [""])[0]
            photo = intake.photo_path(device_id, (query.get("name") or [""])[0])
            if not photo:
                return self._json({"error": "الصورة مش موجودة"}, 404)
            kind = "image/png" if photo.suffix == ".png" else "image/jpeg"
            return self._download_bytes(photo.read_bytes(), kind, photo.name, inline=True)
        if path == "/api/intake/pdf":
            device_id = (query.get("id") or [""])[0]
            device = store.find_device(device_id) if device_id else None
            if not device:
                return self._json({"error": "الجهاز مش موجود في السجل"}, 404)
            record = intake.load(device_id, device)
            try:
                data = intake.pdf_bytes(record, store.load_shop(), VERSION)
            except RuntimeError as exc:
                return self._json({"error": str(exc)}, 500)
            log_event("intake-pdf", {"device_id": device_id, "bytes": len(data)})
            return self._download_bytes(data, "application/pdf", f"استمارة-{device_id}.pdf")
        if path == "/api/templates":
            return self._json({"templates": FAULT_TEMPLATES})
        if path == "/api/devices":
            devices = store.load_devices()
            return self._json({"devices": devices,
                               "insights": business.insights(devices, datetime.now().date())})
        if path == "/api/export.csv":
            log_event("export-csv", {})
            return self._download("\ufeff" + devices_csv(store.load_devices()),
                                  "text/csv; charset=utf-8", "devices.csv")
        if path == "/api/backup":
            log_event("backup", {})
            return self._download(json.dumps(store.load_devices(), ensure_ascii=False, indent=2),
                                  "application/json; charset=utf-8", "devices-backup.json")
        if path in ("/report", "/api/report", "/receipt"):
            device_id = (query.get("id") or [""])[0]
            device = store.find_device(device_id) if device_id else None
            if not device:
                return self._html("<!DOCTYPE html><html lang='ar' dir='rtl'><meta charset='utf-8'>"
                                  "<body style='font-family:system-ui;padding:40px;text-align:center'>"
                                  "<h2>الجهاز غير موجود في السجل</h2>"
                                  "<p><a href='/'>رجوع للأداة</a></p></body></html>", 404)
            log_event("report-view", {"device_id": device_id, "page": path})
            return self._html(receipt_html(device) if path == "/receipt" else report_html(device))
        return self._json({"error": "not found"}, 404)

    # ---------- POST
    def do_POST(self):
        if not (self._host_ok() and self._origin_ok()):
            return self._json({"error": "طلب مرفوض: مصدر غير محلي"}, 403)
        path = urlparse(self.path).path
        big = path in ("/api/restore", "/api/intake/photo", "/api/shop/logo")
        payload = self._payload(10_000_000 if big else 200_000)
        if payload is None:
            return self._json({"error": "JSON غير صالح"}, 400)

        if path in ("/api/adb/repair", "/api/adb/kill"):
            fixed = adb_tools.repair()
            log_event("adb-repair", {"ok": fixed.get("ok"), "port": fixed.get("port"),
                                     "steps": [s.get("step") for s in fixed.get("steps", [])]})
            return self._json(fixed)
        if path == "/api/apps/open":
            result = local_apps.open_app(str(payload.get("id", "")))
            log_event("app-open", {"id": str(payload.get("id", ""))[:40], "ok": result.get("ok")})
            return self._json(result)
        if path == "/api/ads/scan":
            result = ads_scan_device()
            log_event("ads-scan", {"ok": result.get("ok"), "apps": len(result.get("apps") or []),
                                   "suspicious": (result.get("summary") or {}).get("suspicious")})
            return self._json(result)
        if path == "/api/device/mode":
            result = device_mode(str(payload.get("mode", "")))
            return self._json(result)
        if path == "/api/pymd3/status":
            return self._json(pymd3_tool.status())
        if path == "/api/pymd3/run":
            return self._json(pymd3_run(payload))
        if path == "/api/samloader/status":
            return self._json(samloader_tool.status())
        if path == "/api/samloader/run":
            return self._json(samloader_run(payload))
        if path == "/api/spd/status":
            return self._json(spd_tool.status())
        if path == "/api/spd/run":
            return self._json(spd_run(payload))
        if path == "/api/edl/status":
            return self._json(edl_tool.status())
        if path == "/api/edl/run":
            return self._json(edl_run(str(payload.get("command", "")),
                                      str(payload.get("loader", "")),
                                      str(payload.get("partition", ""))))
        if path == "/api/mtk/status":
            return self._json(mtkclient_tool.status())
        if path == "/api/mtk/run":
            return self._json(mtk_start(payload))
        if path == "/api/mtk/partition":
            return self._json(mtk_partition_plan(payload))
        if path == "/api/mtk/read-partition":
            return self._json(mtk_read_partition(payload))
        if path == "/api/tools/open":
            return self._json(open_tools_folder(str(payload.get("target", "tools"))))
        if path == "/api/ios/state":
            return self._json(ios_state())
        if path == "/api/ios/recovery":
            return self._json(ios_recovery())
        if path == "/api/device/edl-driver":
            return self._json(port_check("edl"))
        if path == "/api/device/mtk-port":
            return self._json(port_check("mtk"))
        if path == "/api/device/modes":
            return self._json({"modes": device_modes.payload()})
        if path == "/api/ads/remove":
            result = ads_remove(str(payload.get("package", "")))
            log_event("ads-remove", {"package": str(payload.get("package", ""))[:80],
                                     "ok": result.get("ok"), "how": result.get("how", "")})
            return self._json(result)
        if path == "/api/ads/action":
            result = ads_action(str(payload.get("package", "")), str(payload.get("action", "")))
            return self._json(result)
        if path == "/api/read":
            result = read_device()
            log_event("read", {"ok": result.get("ok"), "mode": result.get("mode"),
                               "brand": result.get("brand", "")[:40],
                               "seconds": result.get("seconds")})
            return self._json(result)
        if path == "/api/shop":
            return self._json({"ok": True, **store.save_shop(payload),
                               "has_logo": bool(intake.logo_path())})
        if path == "/api/shop/logo":
            result = intake.save_logo(_b64_bytes(payload.get("data")))
            if result.get("ok"):
                log_event("shop-logo", {"bytes": result.get("size")})
            return self._json(result)
        if path == "/api/shop/logo/delete":
            return self._json(intake.remove_logo())
        if path == "/api/intake/save":
            device_id = str(payload.get("device_id", ""))
            device = store.find_device(device_id) if device_id else None
            if not device:
                return self._json({"ok": False, "error": "الجهاز مش موجود في السجل"}, 404)
            try:
                record = intake.save(device_id, payload, device)
            except ValueError as exc:
                return self._json({"ok": False, "error": str(exc)}, 400)
            log_event("intake-save", {"device_id": device_id})
            return self._json({"ok": True, "record": record})
        if path == "/api/intake/photo":
            device_id = str(payload.get("device_id", ""))
            if not store.find_device(device_id):
                return self._json({"ok": False, "error": "الجهاز مش موجود في السجل"}, 404)
            result = intake.add_photo(device_id, _b64_bytes(payload.get("data")))
            if result.get("ok"):
                log_event("intake-photo", {"device_id": device_id, "name": result.get("name")})
            return self._json(result)
        if path == "/api/intake/photo/delete":
            result = intake.remove_photo(str(payload.get("device_id", "")), str(payload.get("name", "")))
            return self._json(result)
        if path == "/api/restore":
            items = payload.get("devices")
            if not isinstance(items, list):
                return self._json({"error": "ملف النسخة غير صالح أو أكبر من المسموح"}, 400)
            counts = store.restore_devices(items)
            log_event("restore", counts)
            return self._json({"ok": True, **counts})
        if path == "/api/devices/delete":
            device_id = str(payload.get("id", ""))
            if not store.delete_device(device_id):
                return self._json({"error": "الجهاز غير موجود"}, 404)
            log_event("device-deleted", {"device_id": device_id})
            return self._json({"ok": True})
        if path == "/api/modules/run":
            module = MODULES_BY_ID.get(str(payload.get("module_id", "")))
            if not module:
                return self._json({"error": "وحدة غير معروفة"}, 404)
            result = mr.run(module, str(payload.get("command", "")),
                            str(payload.get("confirmation", "")),
                            bool(payload.get("ack")))
            log_event("module-run", {
                "module": module.get("id"),
                "command": str(payload.get("command", "")),
                "ok": result.get("ok", False),
                "returncode": result.get("returncode"),
                "duration": result.get("duration_seconds"),
                "error": result.get("error", ""),
            })
            device_id = str(payload.get("device_id") or "")
            if result.get("ok") and device_id:
                store.add_step(device_id,
                               "قراءة: " + result.get("command", "") + " — " +
                               mr.step_summary(result.get("stdout", ""), result.get("stderr", "")) +
                               (SAVED_MARK + result["saved_to"] if result.get("saved_to") else ""),
                               "module-run")
            return self._json(result, 200 if result.get("ok") else 400)
        if path == "/api/scan":
            return self._json(scan())
        if path == "/api/preview":
            return self._json(preview(payload))
        if path == "/api/drivers/install":
            result = dm.install(str(payload.get("file", "")),
                                str(payload.get("confirmation", "")),
                                bool(payload.get("admin_ack")))
            log_event("driver-install", {
                "file": str(payload.get("file", "")),
                "ok": result.get("ok", False),
                "returncode": result.get("returncode"),
                "sha256": result.get("sha256", ""),
                "error": result.get("error", ""),
            })
            return self._json(result, 200 if result.get("ok") else 400)
        if path in ("/api/devices", "/api/devices/update"):
            try:
                for key in store.MONEY_FIELDS + ("warranty_days",):
                    business.money(payload.get(key))
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/devices":
            if not (str(payload.get("model", "")).strip() or str(payload.get("fault_text", "")).strip()
                    or payload.get("fault_template")):
                return self._json({"error": "اكتب الموديل أو العطل على الأقل"}, 400)
            device = store.add_device(payload)
            log_event("device-added", {"device_id": device["id"], "model": device["model"],
                                       "fault": device["fault_template"]})
            return self._json({"ok": True, "device": device})
        if path == "/api/devices/update":
            device = store.update_device(str(payload.get("id", "")), payload)
            if not device:
                return self._json({"error": "الجهاز غير موجود"}, 404)
            log_event("device-updated", {"device_id": device["id"],
                                         "status": device.get("status"),
                                         "result": device.get("result", "")[:80]})
            return self._json({"ok": True, "device": device})
        if path == "/api/devices/step":
            device = store.add_step(str(payload.get("id", "")), str(payload.get("text", "")),
                                    str(payload.get("kind", "step")))
            if not device:
                return self._json({"error": "الجهاز غير موجود أو الخطوة فاضية"}, 400)
            log_event("device-step", {"device_id": device["id"],
                                      "text": str(payload.get("text", ""))[:120]})
            return self._json({"ok": True, "device": device})
        return self._json({"error": "not found"}, 404)

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    # على ويندوز SO_REUSEADDR بيسمح لنسختين على نفس البورت ويكتبوا في نفس السجل
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        """بدل traceback كامل على الشاشة: سطر واحد مفهوم، والتفاصيل في ملف السجل."""
        exc = sys.exc_info()[1]
        if exc is not None and is_client_gone(exc):
            # المتصفح قطع الاتصال (ريفريش/قفل تاب/تنزيل اتلغى) — مش عطل
            try:
                log_event("client-gone", {"error": type(exc).__name__})
            except OSError:
                pass
            return
        name = type(exc).__name__ if exc is not None else "unknown"
        try:
            log_event("request-error", {"error": f"{name}: {exc}",
                                        "traceback": traceback.format_exc()[-4000:]})
        except OSError:
            pass
        print(f"[!] Request failed ({name}) - full details in logs/evidence-log.jsonl")


def make_server(port: int = PORT) -> ThreadingHTTPServer:
    return Server(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    # على ويندوز: لو المخرجات متوجّهة لملف أو pipe، البايثون بيستخدم ترميز الكونسول
    # (cp1256 مثلًا) وطباعة العربي بتفشل وتوقّف البرنامج. بنثبّت UTF-8 مع استبدال أي حرف غريب.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    port = int(os.environ.get("WORKSHOP_PORT", str(PORT)))
    # الكونسول إنجليزي بس: نافذة cmd في ويندوز مش بتعرض العربي (بيطلع ?????)
    print(f"Workshop tool v{VERSION} - listening on http://127.0.0.1:{port}")
    print("Keep this window open. Close it (or press Ctrl+C) to stop the tool.")
    url = f"http://127.0.0.1:{port}"
    open_browser = not os.environ.get("WORKSHOP_NO_BROWSER")
    try:
        server = make_server(port)
    except OSError:
        print(f"Port {port} is busy - the tool is probably already open on {url}")
        raise SystemExit(1)
    store.daily_backup()
    if open_browser:
        webbrowser.open(url)
    server.serve_forever()
