"""تخزين محلي بسيط: سجل أجهزة الورشة في JSON.

كل البيانات في ملفات محلية جوه مجلد البرنامج. لا سيرفر، لا اتصال خارجي.
الكتابة ذرّية (ملف مؤقت ثم استبدال) عشان ما يحصلش تلف للسجل لو الجهاز فصل.
"""
from __future__ import annotations

import functools
import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

import business

BASE = Path(__file__).resolve().parent
# المسار قابل للتغيير بمتغير بيئة (للاختبار، أو لو حابب تحط السجل في مكان تاني)
DATA_DIR = Path(os.environ.get("WORKSHOP_DATA_DIR") or (BASE / "data"))
DEVICES_FILE = DATA_DIR / "devices.json"

MAX_TEXT = 500
STATUSES = ("جاري", "خلص", "مرفوض", "مستني قطعة")
MONEY_FIELDS = ("price", "parts_cost", "paid")
EXTRA_LIMITS = {"price": 12, "parts_cost": 12, "paid": 12, "condition": 300, "accessories": 200,
                "delivered_at": 40, "warranty_days": 4, "status_at": 40}
KEEP_BACKUPS = 30


_LOCK = threading.RLock()


def _locked(fn):
    """قفل واحد لكل قراءة/كتابة: السيرفر بيخدم كذا طلب في نفس الوقت."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _LOCK:
            return fn(*args, **kwargs)
    return wrapper


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _clean(value, limit: int = MAX_TEXT) -> str:
    """تحويل آمن لنص قصير: شيل الأسطر الزايدة وحدّ الطول."""
    if value is None:
        return ""
    text = str(value).replace("\x00", "").strip()
    return text[:limit]


def _write_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


@_locked
def load_devices() -> list[dict]:
    if not DEVICES_FILE.exists():
        return []
    try:
        data = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
    except ValueError:  # JSON أو ترميز تالف
        data = None
    if isinstance(data, list):
        return data
    # ملف تالف: نحتفظ بيه باسم تاني بدل ما أول تسجيل جديد يمسحه
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    DEVICES_FILE.replace(DEVICES_FILE.with_name(f"{DEVICES_FILE.name}.corrupt-{stamp}"))
    # نسخة النهارده ما تتكتبش فوقها بسجل ناقص
    today = _backup_path()
    if today.exists():
        today.replace(today.with_name(f"{today.stem}-before-{stamp}.json"))
    return []


@_locked
def save_devices(devices: list[dict]) -> None:
    _write_atomic(DEVICES_FILE, devices)
    daily_backup()


def _backup_path() -> Path:
    return DEVICES_FILE.parent / "backups" / f"devices-{datetime.now():%Y-%m-%d}.json"


@_locked
def daily_backup() -> None:
    """نسخة لكل يوم فيه شغل، وبنحتفظ بآخر ٣٠."""
    devices = load_devices()
    if not devices:
        return
    path = _backup_path()
    _write_atomic(path, devices)
    for old in sorted(path.parent.glob("devices-????-??-??.json"))[:-KEEP_BACKUPS]:
        old.unlink()


def _money(value, old: str = "") -> str:
    try:
        return business.money(value)
    except ValueError:
        return old


@_locked
def add_device(payload: dict) -> dict:
    """إضافة جهاز جديد. الحقول الفارغة مسموحة، والمهم الموديل أو العطل."""
    device = {
        "id": uuid.uuid4().hex[:10],
        "created_at": _now(),
        "updated_at": _now(),
        "model": _clean(payload.get("model"), 80),
        "serial_partial": _clean(payload.get("serial_partial"), 24),
        "fault_template": _clean(payload.get("fault_template"), 40),
        "fault_text": _clean(payload.get("fault_text"), 300),
        "customer_name": _clean(payload.get("customer_name"), 60),
        "customer_phone": _clean(payload.get("customer_phone"), 24),
        "status": "جاري",
        "result": "",
        "steps": [],
        "condition": _clean(payload.get("condition"), 300),
        "accessories": _clean(payload.get("accessories"), 200),
        "price": _money(payload.get("price")),
        "parts_cost": _money(payload.get("parts_cost")),
        "paid": _money(payload.get("paid")),
        "delivered_at": "",
        "warranty_days": "",
    }
    device["status_at"] = device["created_at"]
    devices = load_devices()
    devices.append(device)
    save_devices(devices)
    return device


def find_device(device_id: str) -> dict | None:
    for device in load_devices():
        if device.get("id") == device_id:
            return device
    return None


@_locked
def update_device(device_id: str, changes: dict) -> dict | None:
    """تعديل جهاز موجود. الحقول المسموحة بس هي اللي بتتغير."""
    allowed = {"model", "serial_partial", "fault_template", "fault_text",
               "customer_name", "customer_phone", "status", "result",
               "condition", "accessories", *MONEY_FIELDS}
    devices = load_devices()
    for device in devices:
        if device.get("id") != device_id:
            continue
        old_status = device.get("status")
        for key, value in changes.items():
            if key not in allowed:
                continue
            if key == "status":
                value = value if value in STATUSES else device.get("status", "جاري")
                device[key] = value
            elif key in MONEY_FIELDS:
                device[key] = _money(value, device.get(key, ""))
            elif key in ("condition", "accessories"):
                device[key] = _clean(value, EXTRA_LIMITS[key])
            elif key == "result":
                device[key] = _clean(value, 800)
            else:
                limits = {"fault_text": 300, "customer_name": 60,
                          "customer_phone": 24, "serial_partial": 24}
                device[key] = _clean(value, limits.get(key, 80))
        if changes.get("deliver"):
            if device.get("status") == "مرفوض":  # رجع من غير إصلاح: لا ضمان ولا دخل
                device.update(delivered_at=_now(), warranty_days="")
            else:
                days = _money(changes.get("warranty_days")).split(".")[0]
                device.update(status="خلص", delivered_at=_now(), warranty_days=days[:4])
        if device.get("status") != old_status:
            device["status_at"] = _now()
            if device.get("status") != "خلص":
                device["delivered_at"] = ""
        device["updated_at"] = _now()
        save_devices(devices)
        return device
    return None


@_locked
def add_step(device_id: str, text: str, kind: str = "step") -> dict | None:
    """إضافة خطوة/ملاحظة على الجهاز بوقتها."""
    clean = _clean(text, 400)
    if not clean:
        return None
    devices = load_devices()
    for device in devices:
        if device.get("id") != device_id:
            continue
        device.setdefault("steps", []).append(
            {"time": _now(), "kind": _clean(kind, 20) or "step", "text": clean}
        )
        device["updated_at"] = _now()
        save_devices(devices)
        return device
    return None


@_locked
def delete_device(device_id: str) -> bool:
    """مسح جهاز من السجل، مع نسخة منه في deleted.json لو المسح كان غلطة."""
    devices = load_devices()
    removed = [d for d in devices if d.get("id") == device_id]
    if not removed:
        return False
    trash = DATA_DIR / "deleted.json"
    old = []
    if trash.exists():
        try:
            old = json.loads(trash.read_text(encoding="utf-8"))
        except ValueError:
            old = None
        if not isinstance(old, list):  # تالف: نركنه باسم تاني ونبدأ واحد جديد
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            trash.replace(trash.with_name(f"{trash.name}.corrupt-{stamp}"))
            old = []
    _write_atomic(trash, old + removed)
    save_devices([d for d in devices if d.get("id") != device_id])
    return True


def load_shop() -> dict:
    """اسم الورشة وتليفونها للإيصال والتقرير."""
    try:
        data = json.loads((DATA_DIR / "shop.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {"name": _clean(data.get("name"), 60), "phone": _clean(data.get("phone"), 24)}


@_locked
def save_shop(payload: dict) -> dict:
    shop = {"name": _clean(payload.get("name"), 60), "phone": _clean(payload.get("phone"), 24)}
    _write_atomic(DATA_DIR / "shop.json", shop)
    return shop


def _from_backup(item) -> dict | None:
    """تنضيف سجل جاي من ملف نسخة احتياطية: الملف ممكن يكون اتعدّل بإيد."""
    if not isinstance(item, dict) or not re.fullmatch(r"[0-9a-f]{10}", str(item.get("id", ""))):
        return None
    limits = {"created_at": 40, "updated_at": 40, "model": 80, "serial_partial": 80,
              "fault_template": 40, "fault_text": 300, "customer_name": 80,
              "customer_phone": 80, "result": 800, **EXTRA_LIMITS}
    device = {key: _clean(item.get(key), size) for key, size in limits.items()}
    device["id"] = item["id"]
    for key in MONEY_FIELDS:
        device[key] = _money(device[key])
    device["status"] = item.get("status") if item.get("status") in STATUSES else "جاري"
    steps = item.get("steps") if isinstance(item.get("steps"), list) else []
    device["steps"] = [{"time": _clean(s.get("time"), 40), "kind": _clean(s.get("kind"), 20),
                        "text": _clean(s.get("text"), 400)} for s in steps if isinstance(s, dict)]
    return device


@_locked
def restore_devices(items: list) -> dict:
    """دمج نسخة احتياطية: بيضيف الناقص بس، ومش بيكتب فوق أي جهاز موجود."""
    devices = load_devices()
    known = {d.get("id") for d in devices}
    added = skipped = invalid = 0
    for item in items:
        device = _from_backup(item)
        if device is None:
            invalid += 1
        elif device["id"] in known:
            skipped += 1
        else:
            devices.append(device)
            known.add(device["id"])
            added += 1
    if added:
        devices.sort(key=lambda d: d.get("created_at", ""))
        save_devices(devices)
    return {"added": added, "skipped": skipped, "invalid": invalid}
