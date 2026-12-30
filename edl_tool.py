"""edl (bkerler، GPL-3.0) كأداة خارجية — قراءة بس.

القواعد:
- مفيش كود منقول: edl بيتحط في tools/edl وبنشغّله كعملية منفصلة بـedl.py.
- قراءة بس: printgpt / gpt / r / rl. أي كتابة أو مسح (w / wf / wl / wo / e / es / ess)
  مرفوضة برسالة واضحة، وأي أمر تاني كمان.
- اللودر إلزامي من tools/loaders — مفيش أي تنزيل تلقائي من النت ولا اتصال شبكة.
- بايثون النظام الأول (لو فيه المكتبات)، وبايثون البرنامج احتياطي — مع بيان الناقص.
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime

import local_time
from pathlib import Path

import python_env

BASE = Path(__file__).resolve().parent
TOOLS_DIR = Path(os.environ.get("WORKSHOP_EDL_DIR") or (BASE / "tools" / "edl"))
LOADERS_DIR = Path(os.environ.get("WORKSHOP_LOADERS_DIR") or (BASE / "tools" / "loaders"))
DUMPS_DIR = Path(os.environ.get("WORKSHOP_DATA_DIR") or (BASE / "data")) / "dumps"

EDL_URL = "https://github.com/bkerler/edl"
USBDK_URL = "https://github.com/daynix/UsbDk/releases"

# مكتبات edl اللي بنحتاجها فعلاً للقراءة المحلية (من غير qrcode/requests/passlib/
# Exscript/paramiko — دول لحاجات الشبكة والتشخيص اللي إحنا مقفولين عليها).
EDL_MODULES = ("usb", "serial", "docopt", "Crypto", "Cryptodome", "colorama", "capstone",
               "lxml")

ALLOWED_READ = ("printgpt", "gpt", "r", "rl")
FORBIDDEN = ("w", "wf", "wl", "wo", "e", "es", "ess", "erase", "write", "format",
             "unlock", "reset", "frp", "imei", "patch")

PARTITION_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

INSTALL_STEPS = [
    "نزّل edl من " + EDL_URL + " (Download ZIP) وفك الضغط.",
    "حط محتوياته جوه tools/edl (لازم يبقى فيه edl.py).",
    "سطّب مكتبات edl اللي بنحتاجها: py -3 -m pip install pyusb pyserial docopt "
    "pycryptodome pycryptodomex colorama capstone lxml",
    "سطّب UsbDk من " + USBDK_URL + " (ملف .msi) + درايفر QC 9008.",
    "اتأكد بـ UsbDkController -n إن الجهاز ظاهر بـpid 0x9008.",
    "حط ملف اللودر بتاع الجهاز في tools/loaders (البرنامج ما بينزّلش لودرات من النت).",
]


def find_entry() -> str:
    for name in ("edl.py", "edl"):
        candidate = TOOLS_DIR / name
        if candidate.is_file():
            return str(candidate)
    return ""


def loaders() -> list[str]:
    """أسماء ملفات اللودر الموجودة في tools/loaders."""
    if not LOADERS_DIR.is_dir():
        return []
    return sorted(p.name for p in LOADERS_DIR.iterdir()
                  if p.is_file() and not p.name.startswith("."))


def loader_path(name: str) -> str:
    """مسار لودر متحقق منه جوه tools/loaders (مفيش مسارات من بره)."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"اسم لودر غير صالح: {name}")
    target = (LOADERS_DIR / name)
    try:
        real = target.resolve()
        real.relative_to(LOADERS_DIR.resolve())
    except (OSError, ValueError):
        raise ValueError("اللودر خارج مجلد tools/loaders") from None
    if not real.is_file():
        raise ValueError(f"اللودر مش موجود: {name}")
    return str(real)


def status() -> dict:
    entry = find_entry()
    python = python_env.pick(EDL_MODULES)
    usbdk = python_env.usbdk_available()
    available_loaders = loaders()
    out = {"tool_dir": str(TOOLS_DIR), "loaders_dir": str(LOADERS_DIR),
           "dir_exists": TOOLS_DIR.is_dir(), "entry": entry,
           "python": python, "usbdk": usbdk, "loaders": available_loaders,
           "ready": False, "message": "", "steps": list(INSTALL_STEPS),
           "url": EDL_URL, "allowed": list(ALLOWED_READ), "refused": list(FORBIDDEN)}
    if not out["dir_exists"]:
        out["message"] = "فولدر tools/edl مش موجود — اعمل الفولدر وحط فيه edl (مفيش تنزيل تلقائي)."
    elif not entry:
        out["message"] = "الفولدر موجود بس مش لاقي edl.py جواه — فك ضغط edl جوه tools/edl نفسه."
    elif python.get("no_python"):
        out["message"] = python_env.NO_PYTHON_MESSAGE
    elif not python["found"]:
        missing = "، ".join(python_env.pip_packages(python["missing"]))
        out["message"] = (f"مكتبات edl ناقصة ({missing}). "
                          f"أمر التسطيب: {python['hint']}")
    elif not available_loaders:
        out["message"] = ("مفيش لودر في tools/loaders — لازم تحط ملف اللودر بنفسك "
                          "(البرنامج ما بينزّلش لودرات من النت).")
    else:
        out["ready"] = True
        out["message"] = ("edl جاهز — قراءة بس (" + " / ".join(ALLOWED_READ) + "). "
                          f"البايثون: {python['source']} {python['version']}.")
        if not usbdk["found"]:
            out["message"] += " تنبيه: " + usbdk["note"]
    return out


def dump_dir_for(serial: str = "", now: datetime | None = None) -> Path:
    stamp = (now or local_time.now()).strftime("%Y%m%d-%H%M%S")
    safe = "".join(ch for ch in (serial or "") if ch.isalnum() or ch in "-_")[:24]
    return DUMPS_DIR / "edl" / f"{safe or 'unknown'}-{stamp}"


def read_command(command: str, loader: str, partition: str = "",
                 output: str = "") -> tuple:
    """أمر قراءة مسموح + لودر إلزامي. بيرفض أي كتابة أو مسح برسالة واضحة."""
    name = (command or "").strip()
    if name in FORBIDDEN or name not in ALLOWED_READ:
        raise ValueError(
            f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: " + " / ".join(ALLOWED_READ))
    if not loader:
        raise ValueError("لازم لودر من tools/loaders الأول — البرنامج ما بينزّلش لودرات.")
    args = [name]
    if name == "r":
        if not PARTITION_RE.match(partition or ""):
            raise ValueError(f"اسم بارتيشن غير صالح: {partition}")
        if not output:
            raise ValueError("r محتاج مسار ملف للناتج")
        args += [partition, output]
    elif name == "rl":
        if not output:
            raise ValueError("rl محتاج مجلد للناتج")
        args += [output]
    return tuple(args) + ("--loader", loader)


def run(command: str, loader: str = "", partition: str = "", serial: str = "",
        timeout: int = 1800) -> dict:
    """يشغّل edl كعملية منفصلة ويرجّع المخرجات."""
    started = local_time.now()
    out = {"ok": False, "command": command, "returncode": None, "output": "",
           "error": "", "dump_dir": "", "seconds": 0.0, "argv": [], "python": ""}
    info = status()
    if not info["dir_exists"] or not info["entry"]:
        out["error"] = info["message"]
        return out
    if not info["python"]["found"]:
        out["error"] = info["message"]
        return out
    try:
        loader_file = loader_path(loader)
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    output_path = ""
    if command in ("r", "rl"):
        target = dump_dir_for(serial, started)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            out["error"] = f"مقدرتش أعمل مجلد الناتج: {exc}"
            return out
        output_path = str(target) if command == "rl" else str(target / "dump.bin")
        out["dump_dir"] = str(target)

    try:
        args = read_command(command, loader_file, partition, output_path)
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    argv = list(info["python"]["argv"]) + [info["entry"]] + list(args)
    out["argv"] = argv
    out["python"] = info["python"]["source"]
    try:
        proc = subprocess.run(argv, cwd=str(TOOLS_DIR), capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        out["error"] = f"edl اتأخر أكتر من {timeout // 60} دقيقة — اتقطع."
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out
    except OSError as exc:
        out["error"] = f"تعذّر تشغيل edl: {exc}"
        return out

    text = ((proc.stdout or "") + (proc.stderr or "")).strip()
    out.update(ok=proc.returncode == 0, returncode=proc.returncode, output=text[-8000:],
               seconds=round((datetime.now() - started).total_seconds(), 1))
    if not out["ok"] and not out["error"]:
        out["error"] = text[-600:] or f"كود الخروج {proc.returncode}"
    return out
