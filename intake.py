"""استمارة استلام جهاز — بيانات، تخزين محلي، وملف PDF عربي A4.

كل حاجة محلية: الملفات في `data/intake/` جوه مجلد البرنامج، ومفيش أي اتصال بالنت.
الـPDF بيتولّد من pdf_ar.py (خط عربي مضمّن من ويندوز) عشان يطلع جاهز للطباعة على A4.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pdf_ar
import store

DATA_DIR = store.DATA_DIR
INTAKE_DIR = DATA_DIR / "intake"
PHOTO_DIR = INTAKE_DIR / "photos"
LOGO_FILE = DATA_DIR / "shop-logo.png"
MAX_PHOTOS = 6
MAX_PHOTO_BYTES = 3_000_000
MAX_LOGO_BYTES = 1_500_000

STATES = ("سليم", "فيه مشكلة", "مش متاح")
CHECKLIST = ("الشاشة", "اللمس", "الكاميرات", "السماعة", "المايك", "مدخل الشحن",
             "الواي فاي", "البلوتوث", "البصمة", "الأزرار", "الاهتزاز")

FIELDS = {
    "brand": ("الماركة", 40),
    "model": ("الموديل", 60),
    "serial": ("السيريال", 40),
    "imei1": ("IMEI 1", 20),
    "imei2": ("IMEI 2", 20),
    "customer_name": ("اسم الزبون", 80),
    "customer_phone": ("رقم الهاتف", 24),
    "national_id": ("الرقم القومي", 20),
    "relation": ("صفته لو مش المالك", 60),
    "accessories": ("الملحقات المستلمة", 200),
    "fault": ("العطل المطلوب", 300),
    "max_amount": ("أقصى مبلغ بدون الرجوع", 12),
    "notes": ("ملاحظات", 400),
    "delivered_at": ("تاريخ التسليم", 40),
}

OWNER_YES = "نعم"
OWNER_NO = "لا"

DECLARATIONS = (
    ("الملكية", "أقر بأن الجهاز الموصوف في الاستمارة دي ملكي، وبأن كل البيانات اللي كتبتها صحيحة."),
    ("مش مسروق", "أقر بأن الجهاز مش مسروق ومش مطلوب لأي جهة، وأتحمل أي مسؤولية قانونية لو ظهر غير كده."),
    ("فقدان البيانات", "الورشة مش مسؤولة عن فقدان أي بيانات أثناء الفحص أو الإصلاح. "
                       "أنا مسؤول عن عمل نسخة احتياطية قبل تسليم الجهاز."),
    ("مدة الحفظ وبدل التخزين", "الجهاز يُحفظ ٣٠ يومًا من تاريخ إبلاغي بجاهزيته، وبعدها يحق للورشة "
                               "تحصيل بدل تخزين يومي. وبعد ٩٠ يومًا من تاريخ الإبلاغ الورشة مش مسؤولة عن الجهاز."),
    ("الضمان وقطع الغيار", "الضمان على شغل الإصلاح نفسه بس، ومش بيشمل سوء الاستخدام أو دخول مياه أو "
                           "فك الجهاز عند جهة تانية. القطع القديمة بتتسلم لصاحب الجهاز لو طلبها وقت الاستلام."),
)


def _clean(value, limit: int = 200) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", "").strip()
    return text[:limit]


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def valid_id(device_id: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{10}", str(device_id or "")))


def record_path(device_id: str) -> Path:
    return INTAKE_DIR / f"{device_id}.json"


def blank(device: dict | None = None) -> dict:
    """استمارة فاضية، ومليانة باللي السجل عارفه عن الجهاز."""
    device = device or {}
    record = {key: "" for key in FIELDS}
    record["brand"] = _clean(device.get("brand"), 40)
    record["model"] = _clean(device.get("model"), 60)
    record["serial"] = _clean(device.get("serial_partial"), 40)
    record["customer_name"] = _clean(device.get("customer_name"), 80)
    record["customer_phone"] = _clean(device.get("customer_phone"), 24)
    record["accessories"] = _clean(device.get("accessories"), 200)
    record["fault"] = _clean(device.get("fault_text"), 300)
    record["is_owner"] = OWNER_YES
    record["checklist"] = {item: "سليم" for item in CHECKLIST}
    record["device_id"] = _clean(device.get("id"), 20)
    record["received_at"] = _clean(device.get("created_at"), 40) or _now()
    record["photos"] = []
    record["saved_at"] = ""
    return record


def clean_record(payload: dict, device: dict | None = None) -> dict:
    """تنضيف أي بيانات جاية من الواجهة (مش بنثق في الشكل)."""
    payload = payload if isinstance(payload, dict) else {}
    record = blank(device)
    for key, (_, limit) in FIELDS.items():
        if key in payload:
            record[key] = _clean(payload.get(key), limit)
    owner = _clean(payload.get("is_owner"), 4)
    record["is_owner"] = OWNER_NO if owner == OWNER_NO else OWNER_YES
    if record["is_owner"] == OWNER_YES:
        record["relation"] = ""
    checklist = payload.get("checklist") if isinstance(payload.get("checklist"), dict) else {}
    record["checklist"] = {item: (checklist.get(item) if checklist.get(item) in STATES else "سليم")
                           for item in CHECKLIST}
    if valid_id(payload.get("device_id")):
        record["device_id"] = payload["device_id"]
    if _clean(payload.get("received_at"), 40):
        record["received_at"] = _clean(payload.get("received_at"), 40)
    record["photos"] = [p for p in photos(record["device_id"])]
    return record


def load(device_id: str, device: dict | None = None) -> dict:
    """الاستمارة المحفوظة، أو استمارة جديدة مليانة من السجل."""
    if not valid_id(device_id):
        return blank(device)
    try:
        data = json.loads(record_path(device_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return blank(device)
    if not isinstance(data, dict):
        return blank(device)
    data.setdefault("device_id", device_id)
    record = clean_record(data, device)
    record["saved_at"] = _clean(data.get("saved_at"), 40)
    return record


def save(device_id: str, payload: dict, device: dict | None = None) -> dict:
    """حفظ الاستمارة (كتابة ذرّية زي باقي السجل)."""
    if not valid_id(device_id):
        raise ValueError("رقم جهاز غير صالح")
    record = clean_record({**(payload or {}), "device_id": device_id}, device)
    record["saved_at"] = _now()
    INTAKE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = record_path(device_id).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(record_path(device_id))
    return record


# ------------------------------------------------------------------ الصور

def _image_kind(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:2] == b"\xff\xd8":
        return "jpg"
    return ""


def photos(device_id: str) -> list[str]:
    if not valid_id(device_id):
        return []
    folder = PHOTO_DIR / device_id
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and _image_kind(p.read_bytes()[:8]))


def photo_path(device_id: str, name: str) -> Path | None:
    """مسار صورة محفوظة (مع منع الخروج من المجلد)."""
    if not valid_id(device_id) or not re.fullmatch(r"[0-9]{1,2}\.(png|jpg)", str(name or "")):
        return None
    path = PHOTO_DIR / device_id / name
    return path if path.is_file() else None


def add_photo(device_id: str, data: bytes) -> dict:
    """إضافة صورة للجهاز: PNG أو JPG، بحد أقصى ٦ صور و٣ ميجا للصورة."""
    if not valid_id(device_id):
        return {"ok": False, "error": "رقم جهاز غير صالح"}
    kind = _image_kind(data or b"")
    if not kind:
        return {"ok": False, "error": "الملف لازم يكون صورة PNG أو JPG"}
    if len(data) > MAX_PHOTO_BYTES:
        return {"ok": False, "error": "الصورة أكبر من ٣ ميجا — صغّرها وجرب تاني"}
    folder = PHOTO_DIR / device_id
    folder.mkdir(parents=True, exist_ok=True)
    existing = photos(device_id)
    if len(existing) >= MAX_PHOTOS:
        return {"ok": False, "error": f"الحد {MAX_PHOTOS} صور للجهاز — امسح واحدة الأول"}
    for number in range(1, MAX_PHOTOS + 1):
        name = f"{number}.{kind}"
        if not (folder / name).exists():
            (folder / name).write_bytes(data)
            return {"ok": True, "name": name, "photos": photos(device_id)}
    return {"ok": False, "error": "مفيش مكان لصورة جديدة"}


def remove_photo(device_id: str, name: str) -> dict:
    path = photo_path(device_id, name)
    if not path:
        return {"ok": False, "error": "الصورة مش موجودة"}
    path.unlink()
    return {"ok": True, "photos": photos(device_id)}


# ---------------------------------------------------------------- شعار المحل

def logo_path() -> Path | None:
    return LOGO_FILE if LOGO_FILE.is_file() else None


def save_logo(data: bytes) -> dict:
    kind = _image_kind(data or b"")
    if not kind:
        return {"ok": False, "error": "الملف لازم يكون صورة PNG أو JPG"}
    if len(data) > MAX_LOGO_BYTES:
        return {"ok": False, "error": "الشعار أكبر من ١٫٥ ميجا — صغّره وجرب تاني"}
    LOGO_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOGO_FILE.write_bytes(data)
    return {"ok": True, "size": len(data)}


def remove_logo() -> dict:
    if LOGO_FILE.is_file():
        LOGO_FILE.unlink()
    return {"ok": True}


# ------------------------------------------------------------------- PDF

def _date_ar(value: str) -> str:
    text = _clean(value, 40)
    if not text:
        return ""
    try:
        stamp = datetime.fromisoformat(text)
        return stamp.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text


def _header(doc, shop: dict, record: dict, title: str) -> None:
    """ترويسة الصفحة: شعار أو اسم الورشة + عنوان الاستمارة + رقم الاستمارة."""
    top = doc.height - doc.margin
    logo = logo_path()
    text_right = doc.width - doc.margin
    if logo and doc.image(str(logo), doc.margin, top - 44, 96, 44):
        text_right = doc.width - doc.margin - 108
    doc.text(text_right, top - 12, shop.get("name") or "ورشة صيانة المحمول", 13, bold=True)
    if shop.get("phone"):
        doc.text(text_right, top - 28, "تليفون: " + shop["phone"], 9)
    doc.text(text_right, top - 44, "استمارة استلام جهاز رقم " + (record.get("device_id") or "—"), 9)
    doc.text(doc.width / 2, top - 66, title, 15, bold=True, align="center")
    doc.line(doc.margin, top - 74, doc.width - doc.margin, top - 74, 1.1, 0.45)
    doc.y = top - 84


def _mini_header(doc, shop: dict, record: dict) -> None:
    """ترويسة مختصرة لأي صفحة تانية."""
    top = doc.height - doc.margin
    doc.text(doc.width - doc.margin, top - 10, shop.get("name") or "ورشة صيانة المحمول", 10, bold=True)
    doc.text(doc.width - doc.margin, top - 24,
             "استمارة استلام جهاز رقم " + (record.get("device_id") or "—"), 8.5)
    doc.line(doc.margin, top - 32, doc.width - doc.margin, top - 32, 0.8, 0.5)
    doc.y = top - 44


def _section(doc, title: str) -> None:
    doc.ensure(44)
    doc.rect(doc.margin, doc.y - 15, doc.width - 2 * doc.margin, 17, fill=(0.92, 0.95, 0.99))
    doc.text(doc.width - doc.margin - 6, doc.y - 11, title, 10.5, bold=True)
    doc.y -= 24


def _pairs(doc, pairs: list, columns: int = 2, size: float = 10) -> None:
    """شبكة حقول: عنوان + قيمة، من اليمين للشمال."""
    usable = doc.width - 2 * doc.margin
    col_width = usable / columns
    row_height = 16.5
    for index, (label, value) in enumerate(pairs):
        if index and index % columns == 0:
            doc.y -= row_height
        doc.ensure(row_height + 6)
        column = index % columns
        right = doc.width - doc.margin - column * col_width
        doc.text(right, doc.y, label + ":", size, bold=True, color=(0.25, 0.3, 0.4))
        doc.text(right - col_width * 0.42, doc.y, value or "—", size)
        doc.line(right - col_width + 10, doc.y - 4.5, right - 2, doc.y - 4.5, 0.4, 0.85)
    doc.y -= row_height + 4


def _paragraph(doc, text: str, size: float = 9.5) -> None:
    usable = doc.width - 2 * doc.margin - 8
    for line in doc.wrap(text, size, usable):
        doc.ensure(size + 6)
        doc.text(doc.width - doc.margin - 4, doc.y, line, size)
        doc.y -= size + 3.5
    doc.y -= 2


def _state_x(doc, index: int, col_state: float) -> float:
    """مكان عمود الحالة: سليم على اليمين، وبعده فيه مشكلة، وبعده مش متاح."""
    return doc.margin + col_state * (len(STATES) - 1 - index) + col_state / 2


def _checklist(doc, checklist: dict) -> None:
    col_state = 70
    row_height = 14.5
    doc.ensure(60)
    doc.text(doc.width - doc.margin - 4, doc.y, "البند", 9.5, bold=True)
    for index, state in enumerate(STATES):
        doc.text(_state_x(doc, index, col_state), doc.y, state, 9.5, bold=True, align="center")
    doc.y -= 13
    doc.line(doc.margin, doc.y + 5, doc.width - doc.margin, doc.y + 5, 0.5, 0.6)
    for item in CHECKLIST:
        doc.ensure(row_height + 2)
        doc.text(doc.width - doc.margin - 4, doc.y, item, 9.5)
        current = checklist.get(item, "سليم")
        for index, state in enumerate(STATES):
            cx = _state_x(doc, index, col_state)
            box = 8
            if state == current:
                doc.rect(cx - box / 2, doc.y - 1, box, box, fill=(0.1, 0.35, 0.6), stroke=(0.1, 0.3, 0.5))
            else:
                doc.rect(cx - box / 2, doc.y - 1, box, box, stroke=(0.6, 0.65, 0.7), width=0.5)
        doc.line(doc.margin, doc.y - 4.5, doc.width - doc.margin, doc.y - 4.5, 0.3, 0.88)
        doc.y -= row_height
    doc.y -= 6


def _photos_section(doc, record: dict) -> None:
    """صور الجهاز: المرفوعة بتتطبع، ولو مفيش بتتساب مربعات فاضية للطباعة."""
    _section(doc, "صور الجهاز")
    names = [n for n in (record.get("photos") or []) if photo_path(record.get("device_id"), n)]
    box_w = (doc.width - 2 * doc.margin - 16) / 2
    box_h = 96
    rows = 2
    for row in range(rows):
        doc.ensure(box_h + 18)
        for column in range(2):
            index = row * 2 + column
            right = doc.width - doc.margin - column * (box_w + 16)
            x = right - box_w
            doc.rect(x, doc.y - box_h, box_w, box_h, stroke=(0.7, 0.75, 0.8), width=0.6)
            if index < len(names):
                doc.image(str(photo_path(record["device_id"], names[index])), x + 2, doc.y - box_h + 2,
                          box_w - 4, box_h - 4)
            else:
                doc.text(x + box_w / 2, doc.y - box_h / 2, f"صورة {index + 1}", 8.5,
                         align="center", color=(0.55, 0.58, 0.62))
        doc.y -= box_h + 6
    doc.y -= 4


def _signature_block(doc, title: str, line2: str, right: float, half: float) -> None:
    doc.text(right - 6, doc.y, title, 10, bold=True)
    doc.text(right - 6, doc.y - 14, line2, 9)
    doc.line(right - half + 16, doc.y - 32, right - 6, doc.y - 32, 0.7, 0.5)
    doc.line(right - half + 16, doc.y - 46, right - 6, doc.y - 46, 0.7, 0.5)


def _signatures(doc) -> None:
    usable = doc.width - 2 * doc.margin
    half = usable / 2
    doc.ensure(120)
    _signature_block(doc, "توقيع العميل — عند الاستلام", "التاريخ:  ____ / ____ / ______",
                     doc.width - doc.margin, half)
    _signature_block(doc, "توقيع الفني — عند الاستلام", "الاسم: ____________________",
                     doc.width - doc.margin - half, half)
    doc.y -= 66
    doc.ensure(110)
    _signature_block(doc, "توقيع العميل — عند التسليم", "التاريخ:  ____ / ____ / ______",
                     doc.width - doc.margin, half)
    _signature_block(doc, "توقيع الفني — عند التسليم", "الاسم: ____________________",
                     doc.width - doc.margin - half, half)
    doc.y -= 62


def pdf_bytes(record: dict, shop: dict, version: str = "") -> bytes:
    """الاستمارة كملف PDF عربي A4 (بيرفع RuntimeError لو مفيش خط عربي)."""
    record = record or {}
    shop = shop or {}
    doc = pdf_ar.Doc(margin=36)
    _header(doc, shop, record, "استمارة استلام جهاز")

    _section(doc, "بيانات الجهاز")
    _pairs(doc, [
        ("الماركة", record.get("brand")),
        ("الموديل", record.get("model")),
        ("السيريال", record.get("serial")),
        ("IMEI 1", record.get("imei1")),
        ("IMEI 2", record.get("imei2")),
        ("تاريخ الاستلام", _date_ar(record.get("received_at"))),
    ])

    _section(doc, "بيانات العميل")
    _pairs(doc, [
        ("اسم الزبون", record.get("customer_name")),
        ("رقم الهاتف", record.get("customer_phone")),
        ("الرقم القومي", record.get("national_id")),
        ("المالك؟", record.get("is_owner") or OWNER_YES),
        ("صفته لو مش المالك", record.get("relation")),
        ("الملحقات المستلمة", record.get("accessories")),
    ])

    _section(doc, "العطل المطلوب")
    _paragraph(doc, record.get("fault") or "—", 10)
    _pairs(doc, [("أقصى مبلغ بدون الرجوع", record.get("max_amount"))], columns=1)

    if record.get("notes"):
        _section(doc, "ملاحظات")
        _paragraph(doc, record["notes"], 9.5)

    _photos_section(doc, record)

    doc.new_page()
    _mini_header(doc, shop, record)
    _section(doc, "حالة الجهاز عند الاستلام")
    _checklist(doc, record.get("checklist") or {})
    _section(doc, "الإقرارات")
    for index, (title, text) in enumerate(DECLARATIONS, start=1):
        doc.ensure(30)
        doc.text(doc.width - doc.margin - 4, doc.y, f"{index}. {title}", 9.5, bold=True)
        doc.y -= 12.5
        _paragraph(doc, text, 8.8)

    _section(doc, "التوقيعات")
    _signatures(doc)

    footer = "طُبع من أداة الورشة" + (f" v{version}" if version else "") + " — كل البيانات محفوظة عند الورشة فقط"
    doc.footer_all(footer)
    return doc.to_bytes()
