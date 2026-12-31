"""قاعدة أجهزة محلية: كود الموديل أو اسمه ← الشيبست ومصنّع المعالج.

الملف `data/devices.csv` (من mfdl.io، بيتحدث شهريًا) جوه مجلد البرنامج، والقراءة محلية بس.
المطابقة بالترتيب: كود الموديل الأول، وبعدها اسم الموديل. لو فيه أكتر من شيبست مختلف
بنرجّعهم كلهم ومبنختارش واحد. ولو مفيش مطابقة أو الجهاز من اللي بلا شيبست: «غير معروف».
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import store

DB_FILE = store.DATA_DIR / "devices.csv"
COLUMNS = ("brand", "model", "model_code", "chipset", "chip_code", "year", "soc_vendor")
MAX_MATCHES = 4

VENDOR_AR = {
    "mediatek": "MediaTek",
    "qualcomm": "Qualcomm",
    "exynos": "Samsung Exynos",
    "kirin": "HiSilicon Kirin",
    "unisoc": "Unisoc",
    "apple": "Apple",
    "tensor": "Google Tensor",
    "rockchip": "Rockchip",
    "other": "مصنّع تاني",
    "none": "غير معروف",
}

UNKNOWN = "غير معروف"
AMBIGUOUS = "أكتر من احتمال"

_CACHE: dict = {"key": None, "by_code": {}, "by_model": {}, "rows": 0, "no_chipset": 0}


def path() -> Path:
    return DB_FILE


def clean_code(value) -> str:
    """كود الموديل: حروف كبيرة ومن غير مسافات/شرطات/نقط."""
    text = str(value or "").strip().upper()
    return re.sub(r"[^0-9A-Z\u0600-\u06FF]", "", text)


def clean_model(value) -> str:
    """اسم الموديل: شيل المسافات والشرطات وكبّر الحروف."""
    text = str(value or "").strip().upper()
    return re.sub(r"[\s\-_/.,()]+", "", text)


def _vendor(value: str) -> str:
    key = (value or "").strip().lower()
    return VENDOR_AR.get(key, value.strip().title() if value else UNKNOWN)


def _vendor_for(name: str, row_vendor: str) -> str:
    """مصنّع المعالج من اسم الشيبست نفسه (أدق من عمود الملف لو الخانة فيها أكتر من شيبست)."""
    low = (name or "").lower()
    if "exynos" in low:
        return "Samsung Exynos"
    if "snapdragon" in low:
        return "Qualcomm"
    if "dimensity" in low or "helio" in low or low.startswith("mt"):
        return "MediaTek"
    if "kirin" in low:
        return "HiSilicon Kirin"
    if "unisoc" in low or "tiger" in low:
        return "Unisoc"
    if "tensor" in low:
        return "Google Tensor"
    return _vendor(row_vendor)


def _split_codes(raw: str) -> list:
    """خانة الكود ممكن يكون فيها كذا كود مفصولين بفاصلة، وأحيانًا كودنيم بين قوسين."""
    out = []
    for part in re.split(r"[,;]", str(raw or "")):
        text = re.sub(r"\(.*?\)", " ", part)
        key = clean_code(text)
        if key:
            out.append(key)
    return out


def _split_chipsets(raw: str) -> list:
    """خانة الشيبست ممكن يكون فيها أكتر من معالج («Snapdragon 888 5G / Exynos 2100»)."""
    parts = [p.strip() for p in re.split(r"\s*/\s*", str(raw or "")) if p.strip()]
    return parts or [str(raw or "").strip()]


def _load() -> dict:
    """قراءة الملف مرة واحدة (وبتتحدث لو الملف اتغيّر)."""
    file = path()
    try:
        stamp = (str(file), file.stat().st_mtime_ns, file.stat().st_size)
    except OSError:
        stamp = (str(file), 0, 0)
    if _CACHE["key"] == stamp:
        return _CACHE
    by_code: dict = {}
    by_model: dict = {}
    rows = 0
    no_chipset = 0
    if stamp[1]:
        try:
            with file.open(encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    rows += 1
                    chipset = (row.get("chipset") or "").strip()
                    if not chipset:
                        no_chipset += 1
                        continue
                    variants = _split_chipsets(chipset)
                    codes = _split_codes(row.get("model_code"))
                    name_key = clean_model(re.sub(r"\(.*?\)", " ", row.get("model") or ""))
                    for variant in variants:
                        entry = {
                            "brand": (row.get("brand") or "").strip(),
                            "model": re.sub(r"\s*\(.*?\)\s*", " ", (row.get("model") or "")).strip(),
                            "model_code": (row.get("model_code") or "").strip(),
                            "chipset": variant,
                            # لو الخانة فيها أكتر من معالج، الكود مش منسوب لواحد بعينه
                            "chip_code": (row.get("chip_code") or "").strip() if len(variants) == 1 else "",
                            "year": (row.get("year") or "").strip(),
                            "vendor": _vendor_for(variant, row.get("soc_vendor")),
                        }
                        for code_key in codes:
                            by_code.setdefault(code_key, []).append(entry)
                        if name_key:
                            by_model.setdefault(name_key, []).append(entry)
        except (OSError, csv.Error):
            rows = 0
            by_code, by_model = {}, {}
    _CACHE.update({"key": stamp, "by_code": by_code, "by_model": by_model,
                   "rows": rows, "no_chipset": no_chipset})
    return _CACHE


def status() -> dict:
    """حالة القايمة للواجهة: موجودة ولا ناقصة، وكام جهاز، وفين مكانها."""
    data = _load()
    present = bool(data["rows"])
    return {
        "present": present,
        "rows": data["rows"],
        "no_chipset": data["no_chipset"],
        "path": str(path()),
        "file": path().name,
        "hint": ("قايمة الأجهزة بتتحدث شهريًا من mfdl.io — حطّها في "
                 + str(path()) + " والأداة بتقراها محليًا."),
        "missing_note": ("" if present else
                         "قايمة الأجهزة (devices.csv) مش موجودة — حطها في مجلد data جوه "
                         "مجلد البرنامج عشان الأداة تعرف تجيب اسم الشيبست."),
    }


def _dedupe(entries: list) -> list:
    """شيل التكرار: نفس الشيبست أو نفس الكود بيتحسب مرة واحدة."""
    seen = set()
    out = []
    for entry in entries:
        key = (entry["chip_code"].upper() or entry["chipset"].upper(),
               entry["chipset"].upper())
        if key in seen:
            continue
        seen.add(key)
        out.append(entry)
    return out


def lookup(model_code: str = "", model_name: str = "") -> dict:
    """المطابقة: الكود الأول، وبعدها الاسم. النتيجة فيها matches وكل الاحتمالات."""
    data = _load()
    if not data["rows"]:
        return {"found": False, "reason": "missing", "matches": [], "text": UNKNOWN,
                "note": status()["missing_note"]}

    code_key = clean_code(model_code)
    name_key = clean_model(model_name)
    entries = _dedupe(data["by_code"].get(code_key, [])) if code_key else []
    matched_by = "code" if entries else ""
    if not entries and name_key:
        entries = _dedupe(data["by_model"].get(name_key, []))
        matched_by = "model" if entries else ""

    if not entries:
        return {"found": False, "reason": "unknown", "matches": [], "matched_by": "",
                "text": UNKNOWN, "note": "الجهاز مش في القايمة — مش بنخمّن."}

    # لو أكتر من شيبست مختلف: نعرضهم كلهم ومبنختارش
    distinct = {}
    for entry in entries:
        distinct.setdefault(entry["chipset"].upper(), entry)
    picks = list(distinct.values())
    if len(picks) > 1:
        shown = picks[:MAX_MATCHES]
        text = AMBIGUOUS + ": " + " / ".join(
            f"{e['chipset']}" + (f" ({e['chip_code']})" if e["chip_code"] else "") for e in shown)
        if len(picks) > MAX_MATCHES:
            text += f" +{len(picks) - MAX_MATCHES}"
        return {"found": True, "ambiguous": True, "matches": shown, "matched_by": matched_by,
                "count": len(picks), "text": text, "vendor": "",
                "note": "أكتر من شيبست لنفس الكود — الاختيار مش من حق الأداة."}

    entry = picks[0]
    text = " · ".join(part for part in (entry["chipset"], entry["chip_code"], entry["vendor"]) if part)
    return {"found": True, "ambiguous": False, "matches": picks, "matched_by": matched_by,
            "count": 1, "text": text, "chipset": entry["chipset"],
            "chip_code": entry["chip_code"], "vendor": entry["vendor"],
            "model": entry["model"], "brand": entry["brand"], "year": entry["year"], "note": ""}


def rows(result: dict, label: str = "الشيبست (قاعدة الأجهزة)") -> list:
    """صفوف الكارت: الشيبست + الكود + المصنّع، أو سبب عدم المعرفة."""
    data = status()
    if result.get("reason") == "missing":
        return [
            {"k": label, "v": "القايمة مش موجودة", "ltr": False},
            {"k": "مكان القايمة", "v": "data/devices.csv", "ltr": True},
            {"k": "إزاي تضيفها", "v": "نزّل devices.csv من mfdl.io وحطها في مجلد data جوه مجلد البرنامج.", "ltr": False},
        ]
    if not result.get("found"):
        return [
            {"k": label, "v": UNKNOWN, "ltr": False},
            {"k": "سبب", "v": result.get("note") or "مفيش مطابقة بكود الموديل ولا باسمه.", "ltr": False},
        ]
    if result.get("ambiguous"):
        out = [{"k": label, "v": result["text"], "ltr": False},
               {"k": "عدد الاحتمالات", "v": str(result.get("count", len(result.get("matches") or []))), "ltr": True}]
        for index, entry in enumerate(result.get("matches") or [], start=1):
            out.append({"k": f"احتمال {index}", "ltr": False,
                        "v": " · ".join(p for p in (entry["chipset"], entry["chip_code"], entry["vendor"]) if p)})
        return out
    return [
        {"k": label, "v": result.get("chipset") or UNKNOWN, "ltr": False},
        {"k": "كود الشيبست", "v": result.get("chip_code") or "—", "ltr": True},
        {"k": "مصنّع المعالج", "v": result.get("vendor") or UNKNOWN, "ltr": False},
    ]
