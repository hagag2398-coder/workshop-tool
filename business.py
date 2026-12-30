"""حسابات الورشة: الفلوس والضمان والتنبيهات ورسالة واتساب. دوال بس، من غير تخزين."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

LATE_DAYS = 3
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")


def money(value) -> str:
    """مبلغ موجب كنص، أو فاضي. بيقبل الأرقام العربي. ValueError لو مش رقم."""
    text = str("" if value is None else value).translate(_DIGITS).strip()
    if not text:
        return ""
    if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", text):
        raise ValueError("المبلغ لازم يكون رقم موجب")
    return text.rstrip("0").rstrip(".") if "." in text else str(int(text))


def num(value) -> float:
    try:
        return float(money(value) or 0)
    except ValueError:
        return 0.0


def _amount(value) -> Decimal:
    """مبلغ كـDecimal للحساب الدقيق (بدون أخطاء الفاصلة العائمة)."""
    try:
        return Decimal(money(value) or "0")
    except (ValueError, InvalidOperation):
        return Decimal("0")


def _round2(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


def has_price(device: dict) -> bool:
    return str(device.get("price") or "").strip() != ""


def digits(value) -> str:
    """توحيد الأرقام العربي والإنجليزي للمقارنة."""
    return str(value or "").translate(_DIGITS).strip().lower()


def is_refused(device: dict) -> bool:
    """جهاز مرفوض: العميل رفض الإصلاح، فمفيش مستحقات عليه."""
    return device.get("status") == "مرفوض"


def balance(device: dict) -> float:
    """الباقي على العميل. سالب معناه إنه دفع زيادة. مرفوض أو من غير سعر: صفر."""
    if is_refused(device) or not has_price(device):
        return 0.0
    return _round2(_amount(device.get("price")) - _amount(device.get("paid")))


def refund_due(device: dict) -> float:
    """فلوس اتدفعت على جهاز مرفوض وواجب ردّها للعميل."""
    if not is_refused(device):
        return 0.0
    return _round2(_amount(device.get("paid")))


def refund_state(device: dict) -> str:
    """حالة الاسترداد للعرض: due (لسه يترد) / settled (اترد عند التسليم) / فاضي (مفيش)."""
    if not is_refused(device) or _amount(device.get("paid")) <= 0:
        return ""
    return "settled" if device.get("delivered_at") else "due"


def overpaid(device: dict) -> float:
    """المبلغ اللي العميل دفعه زيادة عن السعر المتفق عليه (صفر لو مفيش)."""
    if is_refused(device) or not has_price(device):
        return 0.0
    diff = _amount(device.get("paid")) - _amount(device.get("price"))
    return _round2(diff) if diff > 0 else 0.0


def _day(iso: str) -> date | None:
    try:
        return datetime.fromisoformat(iso).date()
    except (ValueError, TypeError):
        return None


def warranty_until(device: dict) -> date | None:
    start = _day(device.get("delivered_at", ""))
    days = int(num(device.get("warranty_days")))
    return start + timedelta(days=min(days, 3650)) if start and days else None


def alert(device: dict, today: date) -> str:
    status = device.get("status")
    if device.get("delivered_at"):
        return ""
    since = _day(device.get("status_at") or device.get("created_at", ""))
    if not since or (today - since).days < LATE_DAYS:
        return ""
    if status == "مرفوض":
        return f"مرفوض ومستني العميل ياخده من {(today - since).days} يوم"
    what = "خلص ولسه ما اتسلمش" if status == "خلص" else status
    return f"{what} من {(today - since).days} يوم"


def previous_warranty(new: dict, devices: list[dict], today: date) -> dict | None:
    """جهاز اتسلم قبل كده ولسه في الضمان: نفس السيريال، أو نفس التليفون والموديل."""
    def same(key):
        a, b = digits(new.get(key)), digits(old.get(key))
        return bool(a) and a == b

    for old in reversed(devices):
        until = warranty_until(old)
        if old.get("id") != new.get("id") and until and until >= today \
                and (same("serial_partial") or (same("customer_phone") and same("model"))):
            return {"id": old["id"], "until": until.isoformat()}
    return None


def summary(devices: list[dict], today: date) -> dict:
    """ربح الأجهزة المتسلمة النهارده والشهر ده، والفلوس اللي لسه برّه."""
    def block(match):
        rows = [d for d in devices if d.get("status") != "مرفوض"
                and (day := _day(d.get("delivered_at", ""))) and match(day)]
        revenue = sum((_amount(d.get("price")) for d in rows), Decimal("0"))
        parts = sum((_amount(d.get("parts_cost")) for d in rows), Decimal("0"))
        return {"count": len(rows), "revenue": _round2(revenue), "parts": _round2(parts),
                "profit": _round2(revenue - parts)}

    outstanding = sum((max(_amount(d.get("price")) - _amount(d.get("paid")), Decimal("0"))
                       for d in devices if d.get("status") != "مرفوض"), Decimal("0"))
    return {"today": block(lambda d: d == today),
            "month": block(lambda d: (d.year, d.month) == (today.year, today.month)),
            "outstanding": _round2(outstanding)}


def whatsapp_link(device: dict) -> str:
    """رابط واتساب برسالة جاهزة. الإرسال بإيد الفني؛ البرنامج ما بيبعتش حاجة."""
    phone = re.sub(r"\D", "", str(device.get("customer_phone", "")).translate(_DIGITS))
    if phone.startswith("00"):
        phone = phone[2:]
    elif len(phone) == 11 and phone.startswith("01"):
        phone = "2" + phone
    if not 10 <= len(phone) <= 15 or phone.startswith("0"):
        return ""
    model = device.get("model") or "جهازك"
    state = {"خلص": f"{model} جاهز للاستلام.",
             "مستني قطعة": f"{model} مستني قطعة غيار، وهنبلغك أول ما توصل.",
             "مرفوض": f"{model} جاهز تستلمه من غير إصلاح."}.get(
        device.get("status"), f"{model} لسه تحت الإصلاح.")
    left = balance(device)
    money_line = f" الباقي: {left:g} جنيه." if left > 0 and device.get("status") == "خلص" else ""
    text = f"السلام عليكم، {state}{money_line} رقم المتابعة: {device.get('id', '')}"
    return f"https://wa.me/{phone}?text={quote(text)}"


def insights(devices: list[dict], today: date) -> dict:
    per = {}
    for d in devices:
        until = warranty_until(d)
        per[d.get("id")] = {
            "balance": balance(d), "overpaid": overpaid(d), "refund_due": refund_due(d),
            "refund_state": refund_state(d),
            "alert": alert(d, today),
            "whatsapp": whatsapp_link(d),
            "warranty_until": until.isoformat() if until else "",
            "warranty_active": bool(until and until >= today),
            "returned_from": previous_warranty(d, devices, today) if not d.get("delivered_at") else None,
        }
    return {"devices": per, "summary": summary(devices, today)}
