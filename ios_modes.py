"""أوضاع الآيفون: قراءة الوضع الحالي، ودخول Recovery، وخطوات DFU اليدوية.

حدود صريحة:
- قراءة وإدخال وضع بس. مفيش restore ولا erase ولا wipe ولا فلاش.
- أوامر ثابتة، والـUDID بيتحقق من شكله قبل ما يتحط في أي أمر.
- DFU مش ممكن برمجيًا — بنوري تركيبة الأزرار الصح حسب الموديل.
"""
from __future__ import annotations

import re

UDID_RE = re.compile(r"^[0-9A-Fa-f]{8,40}$")

MODES = {
    "normal": "عادي",
    "recovery": "Recovery",
    "dfu": "DFU",
    "none": "مفيش جهاز",
}

INSTALL_HINT = ("محتاج libimobiledevice على الويندوز: نزّل الحزمة الرسمية "
                "(libimobiledevice for Windows) وحط idevice_id وideviceinfo و"
                "ideviceenterrecovery وirecovery في PATH، ومعاها Apple Devices "
                "أو iTunes للدرايفر.")

# خطوات DFU حسب الموديل — كل خطوة ليها مدة بالثواني، وبعدها بنتحقق من الوضع
DFU_STEPS = {
    "iphone8": {
        "label": "iPhone 8 وأحدث (ومنهم X و11 و12 و13 و14 و15)",
        "steps": [
            {"text": "وصّل الكابل بالكمبيوتر وسيب الشاشة قدامك.", "seconds": 3},
            {"text": "اضغط زرار الصوت الأعلى وسیبه بسرعة.", "seconds": 1},
            {"text": "اضغط زرار الصوت الأسفل وسیبه بسرعة.", "seconds": 1},
            {"text": "اضغط زرار الطاقة وخليه مضغوط — الشاشة هتسود بعد حوالي ١٠ ثواني.", "seconds": 10},
            {"text": "سیب الطاقة، وكمّل ضغط على زرار الصوت الأسفل ٥ ثواني.", "seconds": 5},
            {"text": "سیب الصوت الأسفل — الشاشة تفضل سودة. افحص الحالة.", "seconds": 1},
        ],
    },
    "iphone7": {
        "label": "iPhone 7 / 7 Plus",
        "steps": [
            {"text": "وصّل الكابل، واقفل الجهاز.", "seconds": 3},
            {"text": "اضغط زرار الصوت الأسفل وخليه مضغوط.", "seconds": 2},
            {"text": "كمّل ضغط ١٠ ثواني لحد ما الشاشة تسود.", "seconds": 10},
            {"text": "سیب الصوت الأسفل وافحص الحالة.", "seconds": 1},
        ],
    },
    "iphone6": {
        "label": "iPhone 6s وأقدم / iPad بزرار Home",
        "steps": [
            {"text": "وصّل الكابل، واقفل الجهاز.", "seconds": 3},
            {"text": "اضغط زرار الهوم وزرار الطاقة مع بعض ١٠ ثواني.", "seconds": 10},
            {"text": "سیب الطاقة وكمّل على الهوم ٥ ثواني.", "seconds": 5},
            {"text": "سیب الهوم وافحص الحالة.", "seconds": 1},
        ],
    },
}


def valid_udid(udid: str) -> bool:
    return bool(udid) and bool(UDID_RE.match(udid.strip()))


def recovery_command(udid: str) -> tuple:
    """أمر إدخال وضع الريكفري — بعد التحقق من شكل الـUDID."""
    if not valid_udid(udid):
        raise ValueError(f"UDID غير صالح: {udid}")
    return ("ideviceenterrecovery", udid.strip())


def mode_label(mode: str) -> str:
    return MODES.get(mode, "")


def dfu_group(product_type: str) -> str:
    """يختار خطوات DFU حسب موديل الجهاز."""
    value = (product_type or "").strip()
    match = re.match(r"^iPhone(\d+),", value)
    if match:
        number = int(match.group(1))
        if number >= 10:
            return "iphone8"
        if number in (9,):
            return "iphone7"
        return "iphone6"
    if value.startswith("iPad") or value.startswith("iPod"):
        return "iphone6"   # أغلب الآيباد القديم بزرار Home — والجديد بياخد نفس تركيبة 8
    return "iphone8"


def dfu_steps(product_type: str = "") -> dict:
    """خطوات DFU كخطوات مرقّمة، كل واحدة بمدة، وبعدها تحقق تلقائي من الوضع."""
    group = dfu_group(product_type)
    info = DFU_STEPS[group]
    return {"group": group, "label": info["label"],
            "steps": [dict(step) for step in info["steps"]],
            "note": ("DFU مش بيتدخل بأمر — لازم بالأزرار، والأداة بتتحقق من الوضع "
                     "بعد كل خطوة. لو رجع الوضع العادي يبقى خرجت بدري، فابدأ من الأول.")}


def parse_irecovery(text: str) -> dict:
    """`irecovery -q` → {"mode": ..., "product": ..., "serial": ...}."""
    out = {"mode": "", "product": "", "serial": ""}
    for line in (text or "").splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().upper()
        value = value.strip()
        if key == "MODE":
            lowered = value.lower()
            if "dfu" in lowered:
                out["mode"] = "dfu"
            elif "recovery" in lowered:
                out["mode"] = "recovery"
        elif key in ("PRODUCT", "PRODUCTTYPE"):
            out["product"] = value
        elif key in ("SRNM", "SERIAL"):
            out["serial"] = value
    return out
