"""قراءة سطحية عبر MTP (Windows Portable Devices) لما ADB مش متاح.

ليه ده موجود:
- لو تصحيح USB مقفول أو الجهاز مش مسموح، لسه ممكن نقرا الموديل والسيريال والمساحة والنوع
  من طبقة MTP/WPD اللي ويندوز شايفها.
- اللي مش بنعرفه في الوضع ده: الحسابات، حالة FRP، إصدار أندرويد بالتفصيل، البطارية، نوكس.
  ولازم نقول ده للمستخدم صريح — ممنوع نسكت أو نعرض حقول فاضية من غير تفسير.

حدود:
- قراءة بس: أوامر PowerShell نصّية ثابتة، مفيش أي كتابة ولا تغيير على الجهاز.
- مفيش تنزيل ولا مكتبات زيادة.
"""
from __future__ import annotations

import os
import subprocess

# أمر ثابت: نعدّد الأجهزة المحمولة اللي ويندوز شايفها في «هذا الكمبيوتر»
PS_MTP = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    "$ErrorActionPreference='SilentlyContinue'; "
    "$shell = New-Object -ComObject Shell.Application; "
    "$ns = $shell.NameSpace(17); "
    "foreach ($item in $ns.Items()) { "
    "  if (-not $item.IsFolder) { continue }; "
    "  if ($item.Path -notlike '::{*') { continue }; "
    "  $model = $item.ExtendedProperty('System.Devices.ModelName'); "
    "  $vendor = $item.ExtendedProperty('System.Devices.Manufacturer'); "
    "  $cap = $item.ExtendedProperty('System.Capacity'); "
    "  $free = $item.ExtendedProperty('System.FreeSpace'); "
    "  $name = $item.Name; "
    "  'DEV|' + $name + '|' + $model + '|' + $vendor + '|' + $cap + '|' + $free "
    "}"
)

NOTICE = "قراءة سطحية عبر MTP — الحسابات وحالة FRP مش متاحة في الوضع ده."

# اللي MTP ما بيقدّمهوش — بنقوله بالاسم بدل ما نسيب خانة فاضية
MISSING = ("إصدار أندرويد والبناء، البطارية وصحتها، نوكس والبوت لودر، الحسابات وحالة FRP، "
           "وقايمة التطبيقات")

BIG = 1024 ** 3


def human_size(value) -> str:
    """حجم مقروء من بايتات."""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return ""
    if number <= 0:
        return ""
    units = ("بايت", "كيلو", "ميجا", "جيجا", "تيرا")
    index = 0
    while number >= 1024 and index < len(units) - 1:
        number /= 1024
        index += 1
    text = ("%.1f" % number).rstrip("0").rstrip(".")
    return f"{text} {units[index]}"


def parse_ps(text: str) -> list[dict]:
    """يفكك مخرجات PowerShell: سطر لكل جهاز DEV|الاسم|الموديل|الشركة|السعة|الفاضي."""
    devices = []
    for line in (text or "").splitlines():
        raw = line.strip()
        if not raw.startswith("DEV|"):
            continue
        parts = raw.split("|")
        while len(parts) < 6:
            parts.append("")
        _, name, model, vendor, capacity, free = parts[:6]
        name = name.strip()
        model = model.strip()
        vendor = vendor.strip()
        if not (name or model):
            continue
        devices.append({"name": name, "model": model or name, "vendor": vendor,
                        "capacity": capacity.strip(), "free": free.strip()})
    return devices


def available() -> bool:
    return os.name == "nt"


def read(timeout: int = 25) -> dict:
    """يقرا أجهزة MTP. على غير ويندوز بيرجع ran=False بسبب واضح."""
    out = {"ok": False, "ran": False, "devices": [], "raw": "", "error": "",
           "note": "", "source": "MTP"}
    if not available():
        out["note"] = "MTP متاح على ويندوز بس — هنا مفيش WPD."
        return out
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_MTP],
                              capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        out["error"] = f"PowerShell ما ردّش في {timeout} ثانية."
        return out
    except OSError as exc:
        out["error"] = f"تعذّر تشغيل PowerShell: {exc}"
        return out
    out["ran"] = True
    out["raw"] = ((proc.stdout or "") + (proc.stderr or ""))[:4000]
    out["devices"] = parse_ps(proc.stdout or "")
    out["ok"] = bool(out["devices"])
    if not out["devices"] and not out["error"]:
        out["note"] = ("ويندوز مش شايف أي جهاز في وضع نقل الملفات (MTP). "
                       "افتح شاشة الجهاز واختار «نقل الملفات / File transfer» بدل «شحن فقط».")
    return out
