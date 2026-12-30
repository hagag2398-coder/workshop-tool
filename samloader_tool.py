"""samloader (samloader-rs) كأداة خارجية — قراءة بس.

القواعد:
- مفيش كود منقول: الباينري الجاهز بيتحط في tools/samloader، وبنشغّله كعملية منفصلة.
- المسموح: detect / dump-pit / print-pit / verify-md5.
- الممنوع: download / check-update (نت)، flash (كتابة على الجهاز)، reboot-download (تغيير حالة)،
  fix-usb (تعديل udev على لينكس) — كلهم مرفوضين برسالة عربية.
- السيريال بيتقنّع في العرض (آخر جزء بس مش بيظهر).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import local_time

BASE = Path(__file__).resolve().parent
TOOLS_DIR = Path(os.environ.get("WORKSHOP_SAMLOADER_DIR") or (BASE / "tools" / "samloader"))
DATA_DIR = Path(os.environ.get("WORKSHOP_DATA_DIR") or (BASE / "data"))
FIRMWARE_DIR = DATA_DIR / "firmware"
PIT_DIR = DATA_DIR / "dumps" / "pit"

REPO_URL = "https://github.com/topjohnwu/samloader-rs"
BINARY_URL = "https://github.com/topjohnwu/samloader-rs/releases/latest"

ALLOWED = ("detect", "dump-pit", "print-pit", "verify-md5")
FORBIDDEN = ("download", "check-update", "flash", "reboot-download", "fix-usb",
             "help", "erase", "nand-erase", "csc-code", "repartition")
NAME_RE = re.compile(r"^[^/\\:*?\"<>|]{1,120}$")

REBOOT_NOTE = ("تنبيه: samloader بيفتح جلسة Odin مع الجهاز، وبعد القراءة بيرجّعه من وضع "
               "Download لوضع Normal تلقائيًا (Rebooting device). القراءة نفسها مش كتابة على "
               "الفلاشة، بس الجهاز بيخرج من وضع Download.")

# الأوامر اللي بتفتح جلسة مع الجهاز (وبالتالي بتعمل reboot بعدها)
DEVICE_COMMANDS = ("dump-pit", "print-pit")

KEEP_DOWNLOAD_NOTE = ("الجهاز هيفضل في وضع Download بعد القراءة (--no-reboot) — تقدر تكمّل "
                      "بـOdin على طول من غير ما ترجّعه لوضع Normal.")

INSTALL_STEPS = [
    "نزّل samloader-v3.0.0-windows-x86_64.zip من صفحة الإصدارات: " + BINARY_URL,
    "فك الضغط وحط samloader.exe جوه tools/samloader.",
    "سطّب درايفر سامسونج الأصلي (Samsung USB Driver) — على ويندوز الأداة بتستخدم VCOM.",
    "وصّل الجهاز في وضع Download، ودوس «افحص الجهاز».",
    "لتحقق ملفات الفيرموير: حط ملفات .tar.md5 في data/firmware.",
]


# آخر سيريال كامل اتقرا من detect في نفس الجلسة (بيستخدم في اسم مجلد الـdump)
_LAST_SERIAL = ""


def remember_serial(serial: str) -> str:
    global _LAST_SERIAL
    text = (serial or "").strip()
    if text:
        _LAST_SERIAL = text
    return _LAST_SERIAL


def last_serial() -> str:
    return _LAST_SERIAL


def find_binary() -> str:
    for name in ("samloader.exe", "samloader"):
        candidate = TOOLS_DIR / name
        if candidate.is_file():
            return str(candidate)
    return ""


def _list_files(folder: Path, suffixes: tuple[str, ...]) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir()
                  if p.is_file() and not p.name.startswith(".")
                  and p.name.lower().endswith(suffixes))


def firmware_files() -> list[str]:
    return _list_files(FIRMWARE_DIR, (".tar.md5", ".md5"))


def pit_files() -> list[str]:
    """كل ملفات PIT المحفوظة، بمسار نسبي جوه data/dumps/pit (الـdump بيتحفظ في مجلد فرعي)."""
    if not PIT_DIR.is_dir():
        return []
    found = []
    for path in sorted(PIT_DIR.rglob("*")):
        if path.is_file() and path.name.lower().endswith((".pit", ".bin")):
            found.append(path.relative_to(PIT_DIR).as_posix())
    return found


def safe_path(folder: Path, name: str, suffixes: tuple[str, ...]) -> str:
    """مسار ملف متحقق منه جوه المجلد المسموح (بيقبل مجلد فرعي واحد أو أكتر)."""
    if not name or "\\" in name or name.startswith("/") or ":" in name:
        raise ValueError(f"اسم ملف غير صالح: {name}")
    parts = [part for part in name.split("/") if part]
    if not parts or any(part in (".", "..") or not NAME_RE.match(part) for part in parts):
        raise ValueError(f"اسم ملف غير صالح: {name}")
    if not parts[-1].lower().endswith(suffixes):
        raise ValueError(f"نوع الملف مش مسموح: {name}")
    target = (folder.joinpath(*parts)).resolve()
    try:
        target.relative_to(folder.resolve())
    except (OSError, ValueError):
        raise ValueError("الملف خارج مجلد البرنامج") from None
    if not target.is_file():
        raise ValueError(f"الملف مش موجود: {name}")
    return str(target)


def mask_serial(serial: str) -> str:
    """سيريال مقنّع: أول ٤ حروف بس + نجمة."""
    text = (serial or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return text[:4] + "*" * (len(text) - 4)


SERIAL_JSON_RE = re.compile(r'("serialNumber"\s*:\s*")([^"]*)(")')


def scrub_serials(text: str) -> str:
    """يقنّع أي سيريال في نص مخرجات الأداة (detect --json بيرجّع السيريال كامل)."""
    return SERIAL_JSON_RE.sub(lambda m: m.group(1) + mask_serial(m.group(2)) + m.group(3),
                              text or "")


PATH_SEG_RE = re.compile(r"(?<![\w-])([A-Za-z0-9]{5,})-(\d{8}-\d{6})(?![\w-])")


def mask_path_serials(text: str) -> str:
    """يقنّع السيريال اللي جوه اسم مجلد الـdump."""
    return PATH_SEG_RE.sub(lambda m: mask_serial(m.group(1)) + "-" + m.group(2), text or "")


def display_path(path: str) -> str:
    """مسار قصير للعرض: نسبي لمجلد البرنامج، والسيريال مقنّع."""
    if not path:
        return ""
    target = Path(path)
    try:
        rel = target.relative_to(BASE)
    except ValueError:
        # مجلد البيانات بره مجلد البرنامج (بيئة اختبار مثلًا): اسم المجلد + الملف
        rel = Path(target.parent.name) / target.name
    return mask_path_serials(os.sep.join(rel.parts))


def status() -> dict:
    for folder in (FIRMWARE_DIR, PIT_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    binary = find_binary()
    firmware = firmware_files()
    pits = pit_files()
    out = {"tool_dir": str(TOOLS_DIR), "dir_exists": TOOLS_DIR.is_dir(), "binary": binary,
           "firmware_dir": str(FIRMWARE_DIR), "firmware": firmware,
           "pit_dir": str(PIT_DIR), "pits": pits,
           "ready": bool(binary), "message": "", "steps": list(INSTALL_STEPS),
           "reboot_note": REBOOT_NOTE, "keep_download_note": KEEP_DOWNLOAD_NOTE,
           "url": REPO_URL, "binary_url": BINARY_URL,
           "allowed": list(ALLOWED), "refused": list(FORBIDDEN)}
    if not binary:
        out["message"] = ("مفيش samloader في tools/samloader — نزّل الباينري الجاهز من صفحة "
                          "الإصدارات وحطه في الفولدر (البرنامج ما بينزّلش حاجة).")
    else:
        out["message"] = "samloader جاهز — قراءة بس (detect / dump-pit / print-pit / verify-md5)."
    return out


def _detect_quietly(binary: str, timeout: int = 90) -> str:
    """detect سريع لمعرفة السيريال (بيتسجل في ذاكرة الجلسة). بيرجّع السيريال أو فاضي."""
    try:
        proc = subprocess.run([binary, "detect", "--json"], cwd=str(TOOLS_DIR),
                              capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if proc.returncode != 0:
        return ""
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                device = json.loads(line)
            except ValueError:
                continue
            serial = str(device.get("serialNumber", "")).strip()
            if serial:
                return remember_serial(serial)
    return ""


def build_commands(command: str, pit_file: str = "", files: list[str] | None = None,
                   output: str = "", no_reboot: bool = False) -> list[str]:
    """أوامر samloader للقراءة بس — بعد التحقق من كل مدخل."""
    name = (command or "").strip()
    if name in FORBIDDEN or name not in ALLOWED:
        raise ValueError(f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: "
                         + " / ".join(ALLOWED))
    keep = ["--no-reboot"] if (no_reboot and name in DEVICE_COMMANDS) else []
    if name == "detect":
        return ["detect", "--json"]
    if name == "dump-pit":
        if not output:
            raise ValueError("dump-pit محتاج مسار ناتج")
        return ["dump-pit", "--output", output, *keep]
    if name == "print-pit":
        if not pit_file:
            return ["print-pit", *keep]
        return ["print-pit", "--file", pit_file, *keep]
    wanted = [f for f in (files or []) if f]
    if not wanted:
        raise ValueError("verify-md5 محتاج ملف واحد على الأقل من data/firmware")
    return ["verify-md5", *wanted]


def run(command: str, pit_file: str = "", files: list[str] | None = None,
        serial: str = "", timeout: int = 1800, no_reboot: bool = False) -> dict:
    """يشغّل samloader كعملية منفصلة ويرجّع المخرجات."""
    started = local_time.now()
    out = {"ok": False, "command": command, "returncode": None, "output": "",
           "error": "", "dump_file": "", "dump_display": "", "device": {}, "seconds": 0.0,
           "argv": [], "reboot_note": "", "rebooted": False, "no_reboot": bool(no_reboot)}
    name = (command or "").strip()
    if name in FORBIDDEN or name not in ALLOWED:
        out["error"] = (f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: "
                        + " / ".join(ALLOWED))
        return out
    binary = find_binary()
    if not binary:
        out["error"] = status()["message"]
        return out

    output_path = ""
    resolved_pit = ""
    resolved_files: list[str] = []
    try:
        if name == "dump-pit":
            known = (serial or "").strip() or last_serial()
            if not known:
                # مفيش سيريال معروف: بنقراه من detect الأول (قراءة بس) علشان اسم المجلد يبقى مفيد
                quick = _detect_quietly(binary)
                if quick:
                    known = quick
                    out["auto_detect"] = True
            stamp = started.strftime("%Y%m%d-%H%M%S")
            safe_serial = "".join(ch for ch in known if ch.isalnum() or ch in "-_")[:24]
            folder = PIT_DIR / f"{safe_serial or 'unknown'}-{stamp}"
            folder.mkdir(parents=True, exist_ok=True)
            output_path = str(folder / "pit.bin")
            out["dump_file"] = output_path
            out["dump_display"] = display_path(output_path)
        elif name == "print-pit" and pit_file:
            resolved_pit = safe_path(PIT_DIR, pit_file, (".pit", ".bin"))
        elif name == "verify-md5":
            for item in (files or []):
                resolved_files.append(safe_path(FIRMWARE_DIR, item, (".tar.md5", ".md5")))
        commands = build_commands(name, resolved_pit, resolved_files, output_path, no_reboot)
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    argv = [binary, *commands]
    out["argv"] = argv
    try:
        proc = subprocess.run(argv, cwd=str(TOOLS_DIR), capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        out["error"] = f"samloader اتأخر أكتر من {timeout // 60} دقيقة — اتقطع."
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out
    except OSError as exc:
        out["error"] = f"تعذّر تشغيل samloader: {exc}"
        return out

    text = scrub_serials(((proc.stdout or "") + (proc.stderr or "")).strip())
    if name in DEVICE_COMMANDS:
        out["reboot_note"] = KEEP_DOWNLOAD_NOTE if no_reboot else REBOOT_NOTE
        out["rebooted"] = (not no_reboot) and "rebooting" in text.lower()
    out.update(ok=proc.returncode == 0, returncode=proc.returncode, output=text[-8000:],
               seconds=round((datetime.now() - started).total_seconds(), 1))
    if name == "detect" and out["ok"]:
        device = {}
        for line in (proc.stdout or "").splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    device = json.loads(line)
                except ValueError:
                    device = {}
        if device:
            remember_serial(str(device.get("serialNumber", "")))
            out["device"] = {"model": str(device.get("modelName", ""))[:40],
                             "serial": mask_serial(str(device.get("serialNumber", "")))}
    if not out["ok"] and not out["error"]:
        out["error"] = text[-600:] or f"كود الخروج {proc.returncode}"
    return out
