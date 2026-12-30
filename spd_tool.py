"""spd_dump (spreadtrum_flash) كأداة خارجية — قراءة بس.

القواعد:
- مفيش كود منقول: الباينري الجاهز بيتحط في tools/spreadtrum، وبنشغّله كعملية منفصلة.
- قراءة بس: r / read_part / read_parts. أي كتابة أو مسح (w / write_part / write_parts /
  w_force / wof / wov / e / erase_part / erase_all / repartition) مرفوضة برسالة عربية.
- FDL1 و FDL2 إلزاميين من tools/loaders — مفيش أي تنزيل من النت.
- عناوين التحميل (addr) بتتحدد من المستخدم (ليها قيم شائعة كافتراضي) وبتتحقق كـhex.
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime

import local_time
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOOLS_DIR = Path(os.environ.get("WORKSHOP_SPD_DIR") or (BASE / "tools" / "spreadtrum"))
LOADERS_DIR = Path(os.environ.get("WORKSHOP_LOADERS_DIR") or (BASE / "tools" / "loaders"))
DUMPS_DIR = Path(os.environ.get("WORKSHOP_DATA_DIR") or (BASE / "data")) / "dumps"

REPO_URL = "https://github.com/TomKing062/spreadtrum_flash"
BINARY_URL = "https://nightly.link/TomKing062/action_spd_dump_it/workflows/build/main"

ALLOWED_READ = ("r", "read_part", "read_parts")
FORBIDDEN = ("w", "write_part", "write_parts", "write_parts_a", "write_parts_b",
             "w_force", "wof", "wov", "g_w_force", "e", "erase_part", "erase_all",
             "erase", "repartition", "format", "unlock", "rawdata")

DEFAULT_FDL1_ADDR = "0x5500"
DEFAULT_FDL2_ADDR = "0x9efffe00"
# التنبيه ده بيتعرض في الواجهة: العنوان مش ثابت لكل المعالجات
ADDR_NOTE = ("العنوانين دول القيم الشائعة لأغلب معالجات Unisoc — spd_dump بياخد العنوان "
             "مع كل ملف لودر (fdl FILE addr)، ولو العنوان غلط اللودر مش بيشتغل. لو الأداة "
             "رفضت اللودر، اتأكد من عنوان FDL1/FDL2 الصح لمعالج جهازك.")
ADDR_RE = re.compile(r"^0x[0-9A-Fa-f]{1,16}$")
PART_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
SIZE_RE = re.compile(r"^(0x[0-9A-Fa-f]{1,16}|\d{1,12})$")

INSTALL_STEPS = [
    "نزّل الباينري الجاهز لويندوز من " + BINARY_URL + " (spd_dump.exe).",
    "حط spd_dump.exe جوه tools/spreadtrum.",
    "حط ملفي اللودر (fdl1 و fdl2 / splloader) في tools/loaders — مفيش تنزيل تلقائي.",
    "سطّب درايفر SPD (SPRD U2S Diag) أو LibUSB حسب تعليمات المشروع: " + REPO_URL,
    "وصّل الجهاز وهو مقفول، ودوس «اقرا البارتيشنات».",
]


def find_binary() -> str:
    for name in ("spd_dump.exe", "spd_dump"):
        candidate = TOOLS_DIR / name
        if candidate.is_file():
            return str(candidate)
    return ""


def loaders() -> list[str]:
    if not LOADERS_DIR.is_dir():
        return []
    return sorted(p.name for p in LOADERS_DIR.iterdir()
                  if p.is_file() and not p.name.startswith("."))


def guess_role(name: str) -> str:
    """تخمين دور اللودر من اسمه: fdl1 / fdl2 / غير معروف."""
    lowered = (name or "").lower()
    if "fdl1" in lowered or "splloader" in lowered:
        return "fdl1"
    if "fdl2" in lowered:
        return "fdl2"
    return ""


def loader_path(name: str) -> str:
    """مسار لودر متحقق منه جوه tools/loaders."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"اسم لودر غير صالح: {name}")
    target = LOADERS_DIR / name
    try:
        real = target.resolve()
        real.relative_to(LOADERS_DIR.resolve())
    except (OSError, ValueError):
        raise ValueError("اللودر خارج مجلد tools/loaders") from None
    if not real.is_file():
        raise ValueError(f"اللودر مش موجود: {name}")
    return str(real)


def valid_addr(value: str) -> bool:
    return bool(ADDR_RE.match((value or "").strip()))


def status() -> dict:
    binary = find_binary()
    available = loaders()
    roles = {name: guess_role(name) for name in available}
    fdl1 = [name for name, role in roles.items() if role == "fdl1"]
    fdl2 = [name for name, role in roles.items() if role == "fdl2"]
    out = {"tool_dir": str(TOOLS_DIR), "loaders_dir": str(LOADERS_DIR),
           "dir_exists": TOOLS_DIR.is_dir(), "binary": binary,
           "loaders": available, "fdl1": fdl1, "fdl2": fdl2,
           "defaults": {"fdl1_addr": DEFAULT_FDL1_ADDR, "fdl2_addr": DEFAULT_FDL2_ADDR},
           "addr_note": ADDR_NOTE,
           "ready": False, "message": "", "steps": list(INSTALL_STEPS),
           "url": REPO_URL, "binary_url": BINARY_URL,
           "allowed": list(ALLOWED_READ), "refused": list(FORBIDDEN)}
    if not out["dir_exists"] or not binary:
        out["message"] = ("مفيش spd_dump في tools/spreadtrum — نزّل الباينري الجاهز من "
                          "الرابط اللي تحت وحطه في الفولدر (البرنامج ما بينزّلش حاجة).")
    elif not fdl1 or not fdl2:
        missing = " و".join(x for x, ok in (("FDL1", fdl1), ("FDL2", fdl2)) if not ok)
        out["message"] = (f"{missing} مش موجود في tools/loaders — لازم تحط ملفات اللودر "
                          "بنفسك (مفيش تنزيل تلقائي).")
    else:
        out["ready"] = True
        out["message"] = "spd_dump جاهز — قراءة بس (r / read_part / read_parts)."
    return out


def dump_dir_for(serial: str = "", now: datetime | None = None) -> Path:
    stamp = (now or local_time.now()).strftime("%Y%m%d-%H%M%S")
    safe = "".join(ch for ch in (serial or "") if ch.isalnum() or ch in "-_")[:24]
    return DUMPS_DIR / "spd" / f"{safe or 'unknown'}-{stamp}"


def build_commands(command: str, partition: str = "", offset: str = "", size: str = "",
                   list_file: str = "", dump_dir: str = "") -> list[str]:
    """أوامر spd_dump للقراءة بس — بعد التحقق من كل مدخل."""
    name = (command or "").strip()
    if name in FORBIDDEN or name not in ALLOWED_READ:
        raise ValueError(f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: "
                         + " / ".join(ALLOWED_READ))
    if name == "r":
        target = (partition or "all").strip()
        if not PART_RE.match(target):
            raise ValueError(f"اسم بارتيشن غير صالح: {target}")
        return ["r", target]
    if name == "read_part":
        if not PART_RE.match(partition or ""):
            raise ValueError(f"اسم بارتيشن غير صالح: {partition}")
        if not SIZE_RE.match((size or "").strip()):
            raise ValueError(f"الحجم غير صالح: {size}")
        if offset and not SIZE_RE.match(offset.strip()):
            raise ValueError(f"الإزاحة غير صالحة: {offset}")
        if not dump_dir:
            raise ValueError("read_part محتاج مجلد ناتج")
        out_file = str(Path(dump_dir) / f"{partition.strip()}.bin")
        return ["read_part", partition.strip(), (offset or "0").strip(), size.strip(), out_file]
    # read_parts
    if not list_file:
        raise ValueError("read_parts محتاج ملف قايمة بارتيشنات")
    return ["read_parts", list_file]


def run(command: str, fdl1: str = "", fdl2: str = "", fdl1_addr: str = DEFAULT_FDL1_ADDR,
        fdl2_addr: str = DEFAULT_FDL2_ADDR, partition: str = "", offset: str = "",
        size: str = "", list_file: str = "", serial: str = "", timeout: int = 3600) -> dict:
    """يشغّل spd_dump كعملية منفصلة ويرجّع المخرجات."""
    started = local_time.now()
    out = {"ok": False, "command": command, "returncode": None, "output": "",
           "error": "", "dump_dir": "", "seconds": 0.0, "argv": []}
    # الأمر الأول بالترتيب: أي محاولة كتابة/مسح تترفض بسبب الأمر نفسه،
    # مش بسبب إن الأداة لسه مش متسطبة.
    name = (command or "").strip()
    if name in FORBIDDEN or name not in ALLOWED_READ:
        out["error"] = (f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: "
                        + " / ".join(ALLOWED_READ))
        return out
    info = status()
    if not info["binary"]:
        out["error"] = info["message"]
        return out
    if not valid_addr(fdl1_addr) or not valid_addr(fdl2_addr):
        out["error"] = "عناوين تحميل FDL لازم تكون hex زي 0x5500 و0x9efffe00."
        return out
    try:
        fdl1_file = loader_path(fdl1)
        fdl2_file = loader_path(fdl2)
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    dump_dir = ""
    if command in ("r", "read_part"):
        target = dump_dir_for(serial, started)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            out["error"] = f"مقدرتش أعمل مجلد الناتج: {exc}"
            return out
        dump_dir = str(target)
        out["dump_dir"] = dump_dir

    list_path = ""
    if command == "read_parts":
        try:
            list_path = loader_path(list_file)
        except ValueError as exc:
            out["error"] = str(exc)
            return out

    try:
        commands = build_commands(command, partition, offset, size, list_path, dump_dir)
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    argv = [info["binary"], "--wait", "300",
            "fdl", fdl1_file, fdl1_addr.strip(),
            "fdl", fdl2_file, fdl2_addr.strip(),
            "exec"]
    if dump_dir:
        argv += ["path", dump_dir]
    argv += commands
    out["argv"] = argv
    try:
        proc = subprocess.run(argv, cwd=str(TOOLS_DIR), capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        out["error"] = f"spd_dump اتأخر أكتر من {timeout // 60} دقيقة — اتقطع."
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out
    except OSError as exc:
        out["error"] = f"تعذّر تشغيل spd_dump: {exc}"
        return out

    text = ((proc.stdout or "") + (proc.stderr or "")).strip()
    out.update(ok=proc.returncode == 0, returncode=proc.returncode, output=text[-8000:],
               seconds=round((datetime.now() - started).total_seconds(), 1))
    if not out["ok"] and not out["error"]:
        out["error"] = text[-600:] or f"كود الخروج {proc.returncode}"
    return out
