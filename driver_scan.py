"""فحص الدرايفرات: تصنيف ملفات مجلد drivers، والأجهزة اللي عليها درايفر ناقص، وروابط الشركات.

حدود صريحة:
- قراءة بس: بنقرا مجلد الدرايفرات وقايمة أجهزة ويندوز. مفيش تنزيل ولا تثبيت من هنا.
- روابط الشركات الرسمية بس — مفيش مواقع تجميع درايفرات.
"""
from __future__ import annotations

import json
import os
import subprocess

import usb_scan

CATEGORIES = {
    "samsung": {"label": "سامسونج", "keywords": ("samsung", "odin", "galaxy", "ss_usb",
                                                 "samsung_usb")},
    "mtk": {"label": "MediaTek (MTK)", "keywords": ("mtk", "mediatek", "preloader",
                                                    "sp_flash", "vcom", "brom")},
    "qualcomm": {"label": "Qualcomm", "keywords": ("qualcomm", "qcom", "qdloader", "9008",
                                                   "qusb", "edl", "miflash")},
    "apple": {"label": "Apple", "keywords": ("apple", "iphone", "itunes", "usbaapl",
                                             "ipsw", "ios")},
    "spd": {"label": "SPD / Unisoc", "keywords": ("spd", "spreadtrum", "unisoc",
                                                  "sci_usb2serial", "researchdownload")},
    "google": {"label": "Google", "keywords": ("google", "android_usb", "winusb",
                                               "fastboot", "usb_driver")},
}
OTHER = "other"
OTHER_LABEL = "غير مصنّف"

# نوع الدرايفر من VID الشركة
VID_KINDS = {
    0x04E8: "samsung",
    0x0E8D: "mtk",
    0x05C6: "qualcomm",
    0x05AC: "apple",
    0x18D1: "google",
    0x1782: "spd",      # Spreadtrum / Unisoc
}

LINKS = (
    {"key": "samsung", "label": "Samsung Android USB Driver — موقع سامسونج للمطورين",
     "url": "https://developer.samsung.com/android-usb-driver"},
    {"key": "google", "label": "Google USB Driver — موقع أندرويد للمطورين",
     "url": "https://developer.android.com/studio/run/win-usb"},
    {"key": "apple", "label": "Apple — صفحة التنزيلات الرسمية (iTunes ودرايفراته)",
     "url": "https://support.apple.com/downloads"},
    {"key": "qualcomm", "label": "Qualcomm QDLoader 9008 — بحث في كتالوج تحديثات مايكروسوفت",
     "url": "https://www.catalog.update.microsoft.com/Search.aspx?q=QDLoader%209008"},
    {"key": "mtk", "label": "MediaTek Preloader — بحث في كتالوج تحديثات مايكروسوفت",
     "url": "https://www.catalog.update.microsoft.com/Search.aspx?q=MediaTek%20Preloader"},
    {"key": "spd", "label": "UNISOC (Spreadtrum) — الموقع الرسمي",
     "url": "https://www.unisoc.com/"},
    {"key": "spd", "label": "SPD USB VCOM — بحث في كتالوج تحديثات مايكروسوفت",
     "url": "https://www.catalog.update.microsoft.com/Search.aspx?q=SPD%20USB%20VCOM"},
)

# نصائح على الشاشة لكل نوع
TIPS = {
    "spd": ("درايفر SPD بييجي جوه أداة ResearchDownload / SPD Flash Tool نفسها — "
            "سطّب الأداة الرسمية وهتلاقي الدرايفر معاها."),
    "mtk": "درايفر MTK بييجي مع SP Flash Tool أو مع أداة الشركة المصنّعة.",
    "qualcomm": "درايفر 9008 بييجي مع أداة كوالكوم/البوكس، أو من كتالوج مايكروسوفت.",
}

NOTE = "روابط الشركات بس. البرنامج ما بينزّلش حاجة لوحده، والتسطيب بيتم بتأكيد صريح."

# أوامر PowerShell ثابتة — قراءة بس
PS_PROBLEMS = ("Get-PnpDevice -PresentOnly | Where-Object { $_.Status -ne 'OK' } | "
               "Select-Object Status,Class,FriendlyName,InstanceId,Problem | "
               "ConvertTo-Json -Compress")


def category_label(key: str) -> str:
    if key == OTHER:
        return OTHER_LABEL
    return CATEGORIES.get(key, {}).get("label", OTHER_LABEL)


def categorize(name: str) -> str:
    """تصنيف ملف الدرايفر من اسمه (مش من محتواه — إحنا مش بنفتح الملفات)."""
    lowered = (name or "").lower()
    for key, info in CATEGORIES.items():
        if any(word in lowered for word in info["keywords"]):
            return key
    return OTHER


def guess_kind(vid) -> str:
    """نوع الدرايفر المتوقع من VID الشركة (بيقبل 0x0E8D أو 3725 أو نص)."""
    try:
        if isinstance(vid, str):
            value = int(vid.strip(), 16) if vid.strip().lower().startswith("0x") else int(vid.strip())
        else:
            value = int(vid)
    except (TypeError, ValueError):
        return OTHER
    return VID_KINDS.get(value, OTHER)


def group_files(files: list[dict]) -> list[dict]:
    """يجمع ملفات المجلد تحت تصنيفات."""
    groups: dict[str, list[dict]] = {}
    for item in files or []:
        key = categorize(item.get("name", ""))
        groups.setdefault(key, []).append({**item, "category": key,
                                           "category_label": category_label(key)})
    order = list(CATEGORIES.keys()) + [OTHER]
    return [{"key": key, "label": category_label(key), "files": groups[key]}
            for key in order if groups.get(key)]


def parse_problems(text: str) -> list[dict]:
    """مخرجات Get-PnpDevice (JSON) → أجهزة عليها مشكلة."""
    raw = (text or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        instance = str(item.get("InstanceId") or "")
        info = usb_scan.parse_instance_id(instance) or {}
        vid = info.get("vid")
        kind = guess_kind(vid)
        out.append({
            "status": str(item.get("Status") or ""),
            "class": str(item.get("Class") or ""),
            "name": str(item.get("FriendlyName") or ""),
            "instance_id": instance,
            "vid": vid,
            "pid": info.get("pid"),
            "kind": kind,
            "kind_label": category_label(kind),
            "problem": item.get("Problem"),
        })
    return out


def problem_scan(timeout: int = 25) -> dict:
    """يقرا أجهزة ويندوز اللي عليها درايفر ناقص أو غير معروف."""
    result = {"platform": "windows" if os.name == "nt" else "other",
              "ran": False, "error": "", "devices": []}
    if os.name != "nt":
        result["error"] = "فحص أجهزة ويندوز بيشتغل على ويندوز بس."
        return result
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                               PS_PROBLEMS], capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        result["error"] = "ويندوز اتأخر في الرد — جرّب تاني."
        return result
    except OSError as exc:
        result["error"] = f"تعذّر تشغيل PowerShell: {exc}"
        return result
    devices = parse_problems(proc.stdout or "")
    result.update(ran=True, devices=devices, error="" if devices else "")
    if not devices:
        result["note"] = "مفيش أجهزة عليها درايفر ناقص دلوقتي."
    return result


def links() -> list[dict]:
    return [dict(item) for item in LINKS]


def tips() -> list[dict]:
    """نصايح قصيرة تظهر على الشاشة جنب الروابط."""
    return [{"key": key, "label": category_label(key), "text": text}
            for key, text in TIPS.items()]
