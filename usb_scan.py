"""قراءة بيانات الجهاز من غير adb: من قايمة أجهزة USB اللي ويندوز شايفها.

حدود صريحة:
- قراءة بس: بنقرا قايمة أجهزة ويندوز، مفيش أي أمر بيكتب على الموبايل ولا بيغيّر درايفر.
- أوامر PowerShell نصّية ثابتة، مفيش أي مدخلات من المستخدم جواها.
- اللي بنعرفه: الشركة (VID)، والـPID، واسم الجهاز اللي ويندوز شايفه، والسيريال لو الجهاز بيبعته (مقنّع).
- اللي مش بنعرفه من غير adb: إصدار أندرويد، بناء الروم، البطارية، والموديل التجاري
  (الموديل الحقيقي في طبقة MTP/WPD، مش في تعريف USB).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

# جدول الشركات من قاعدة usb.ids (الأرقام الستاندرد لتعريفات USB)
VENDORS = {
    0x04E8: "Samsung",
    0x2717: "Xiaomi",
    0x18D1: "Google",
    0x12D1: "Huawei",
    0x22D9: "OPPO",
    0x2A70: "OnePlus",
    0x22B8: "Motorola",
    0x0FCE: "Sony",
    0x1004: "LG",
    0x2E04: "HMD (Nokia)",
    0x05C6: "Qualcomm",
}

# أوامر ثابتة — قراءة بس. أي تعديل هنا لازم يفضل قراءة بس.
PS_PNP = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    "Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
    "Where-Object { $_.InstanceId -like 'USB\\VID_*' } | "
    "Select-Object FriendlyName,InstanceId,Status,Class | ConvertTo-Json -Compress"
)
PS_CIM = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    "Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue | "
    "Where-Object { $_.DeviceID -like 'USB\\VID_*' } | "
    "Select-Object @{n='FriendlyName';e={$_.Name}},@{n='InstanceId';e={$_.DeviceID}},Status,ClassGuid | "
    "ConvertTo-Json -Compress"
)

INSTANCE_RE = re.compile(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", re.I)
SERIAL_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{5,40}$")

NOTE = ("ده أقل من قراءة ADB: مفيش إصدار أندرويد ولا بناء ولا بطارية، ومفيش أي كتابة على الجهاز. "
        "الموديل التجاري مش موجود في تعريف USB — اللي بيظهر هو اسم الجهاز عند ويندوز.")


def parse_instance_id(instance_id: str) -> dict | None:
    """يفكك معرّف الجهاز: VID و PID والسيريال (لو موجود)."""
    text = str(instance_id or "")
    match = INSTANCE_RE.search(text)
    if not match:
        return None
    vid, pid = int(match.group(1), 16), int(match.group(2), 16)
    tail = text.rsplit("\\", 1)[-1] if "\\" in text else ""
    # أجهزة مركّبة (MI_00) بيكتب مكان السيريال مسار داخلي فيه & — ده مش سيريال
    serial = tail if tail and "&" not in tail and SERIAL_RE.match(tail) else ""
    return {"vid": vid, "pid": pid, "vendor": VENDORS.get(vid, ""), "serial": serial}


def mask_serial(serial: str) -> str:
    """السيريال مقنّع زي باقي البرنامج: أول حرفين وآخر حرفين."""
    text = str(serial or "")
    return f"{text[:2]}…{text[-2:]}" if len(text) > 4 else ("…" if text else "")


def parse_pnp(text: str) -> list[dict]:
    """تحليل مخرجات PowerShell (JSON) لقايمة أجهزة USB. بيرجّع فاضي لو الصيغة مش مفهومة."""
    raw = str(text or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        instance = str(item.get("InstanceId") or "")
        info = parse_instance_id(instance)
        if not info:
            continue
        out.append({
            "name": str(item.get("FriendlyName") or "").strip(),
            "instance": instance,
            "status": str(item.get("Status") or "").strip(),
            "cls": str(item.get("Class") or "").strip(),
            "vid": info["vid"],
            "pid": info["pid"],
            "vendor": info["vendor"],
            "serial": info["serial"],
            "serial_masked": mask_serial(info["serial"]),
        })
    return out


def phones(devices: list[dict]) -> list[dict]:
    """أجهزة الشركات المعروفة بس (مش الكيبورد والماوس)."""
    return [d for d in devices if d.get("vendor")]


def _run_ps(command: str, timeout: int) -> tuple[int, str, str]:
    proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                          capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def read_windows_usb(timeout: int = 25) -> dict:
    """يقرا أجهزة USB من ويندوز. قراءة بس، وبيجرّب أمرين قبل ما يستسلم."""
    result = {"platform": "windows" if os.name == "nt" else "other",
              "ran": False, "error": "", "note": NOTE, "source": "",
              "devices": [], "total_usb": 0, "raw": ""}
    if os.name != "nt":
        result["error"] = "القراءة دي من ويندوز بس. على غير ويندوز استعمل adb."
        return result
    if not shutil.which("powershell"):
        result["error"] = "مفيش PowerShell على الجهاز ده."
        return result

    for source, command in (("Get-PnpDevice", PS_PNP), ("Win32_PnPEntity", PS_CIM)):
        try:
            _code, stdout, stderr = _run_ps(command, timeout)
        except subprocess.TimeoutExpired:
            result["error"] = "ويندوز اتأخر في الرد — جرّب تاني."
            continue
        except OSError as exc:
            result["error"] = f"تعذّر تشغيل PowerShell: {exc}"
            continue
        entries = parse_pnp(stdout)
        if not result["raw"]:
            result["raw"] = (stdout or stderr or "")[-4000:]
        if entries:
            result.update(ran=True, source=source, total_usb=len(entries),
                          devices=phones(entries), error="")
            if not result["devices"]:
                result["error"] = "مفيش موبايل من شركة معروفة متوصل (شوف قايمة USB الخام تحت)."
            return result
        if stderr.strip() and not result["error"]:
            result["error"] = "ويندوز رجّع خطأ في القراءة (شوف المخرجات الخام تحت)."
    if not result["error"]:
        result["error"] = "مفيش أجهزة USB ظاهرة لويندوز، أو المخرجات مش مفهومة (شوف الخام تحت)."
    return result
