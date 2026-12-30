"""مدير الدرايفرات: فحص المتسطّب، عرض ملفات مجلد drivers، وتثبيت بضغطة.

حدود صريحة:
- البرنامج ما بينزّلش أي حاجة من النت. لينك صفحة التحميل الرسمية بس.
- التثبيت بيشتغل على ويندوز بس، وبملفات موجودة في مجلد drivers جوه البرنامج.
- أي تثبيت بيطلب تأكيد مكتوب + إقرار صلاحيات، وبيتسجل في سجل الدليل ببصمة الملف.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
from datetime import datetime
from pathlib import Path

from drivers_data import DRIVERS, WARNING

BASE = Path(__file__).resolve().parent
DRIVERS_DIR = Path(os.environ.get("WORKSHOP_DRIVERS_DIR") or (BASE / "drivers"))
ALLOWED_EXT = {".exe", ".msi", ".inf"}
IS_WINDOWS = os.name == "nt"
CONFIRM_WORD = "أؤكد"


# ------------------------------------------------------------------ أدوات

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def is_admin() -> bool:
    """هل البرنامج شغال بصلاحيات أدمن؟ (ويندوز بس)"""
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _run(argv: list[str], timeout: int = 40) -> str:
    """تشغيل أمر ويندوز محلي بأسماء وأرغيومنتس ثابتة، من غير shell."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, errors="replace")
        return (proc.stdout or "") + "\n" + (proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ------------------------------------------------------------------ الفحص

def scan() -> dict:
    """فحص الدرايفرات المتسطّبة على الويندوز.

    بيرجّع لكل درايفر: installed / missing / unknown، مع الدليل اللي اتطابق.
    """
    result = {"platform": "windows" if IS_WINDOWS else "other",
              "ran": False, "note": "", "warning": WARNING, "drivers": []}

    if not IS_WINDOWS:
        result["note"] = "فحص الدرايفرات بيشتغل على ويندوز بس. هنا العرض للتوضيح، والحالة «غير معروفة»."
        for d in DRIVERS:
            result["drivers"].append({**d, "status": "unknown", "evidence": ""})
        return result

    texts = [
        _run(["driverquery", "/fo", "csv", "/nh"]),
        _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
              "Get-PnpDevice -PresentOnly | Select-Object -Property FriendlyName,InstanceId,Status | ConvertTo-Csv -NoTypeInformation"]),
        _run(["pnputil", "/enum-drivers"]),
    ]
    haystack = "\n".join(t for t in texts if t).lower()
    result["ran"] = bool(haystack.strip())
    if not result["ran"]:
        result["note"] = "مقدرتش أقرأ قائمة الدرايفرات (ممكن تحتاج تشغّل البرنامج كمسؤول)."
        for d in DRIVERS:
            result["drivers"].append({**d, "status": "unknown", "evidence": ""})
        return result

    result["note"] = "الفحص تم على الجهاز ده."
    for d in DRIVERS:
        evidence = ""
        needles = [k.lower() for k in d.get("keywords", [])] + [h.lower() for h in d.get("hwids", [])]
        for line in haystack.splitlines():
            low = line.lower()
            if any(n in low for n in needles):
                evidence = line.strip()[:120]
                break
        status = "installed" if evidence else "missing"
        result["drivers"].append({**d, "status": status, "evidence": evidence})
    return result


# ------------------------------------------------------------------ ملفات مجلد drivers

def _safe_name(name: str) -> bool:
    """اسم ملف نضيف: من غير مسارات ولا أحرف غريبة."""
    if not name or len(name) > 180:
        return False
    # PowerShell بيعتبر ‘ ’ ‚ ‛ علامات اقتباس زي '
    if any(ch in name for ch in ('/', '\\', '"', "'", "\n", "\r", "\x00", "\u2018", "\u2019", "\u201a", "\u201b")):
        return False
    return name not in (".", "..")


def list_files() -> list[dict]:
    """كل ملفات الدرايفرات اللي المستخدم حطها في المجلد."""
    if not DRIVERS_DIR.exists():
        return []
    out = []
    for path in sorted(DRIVERS_DIR.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        ext = path.suffix.lower()
        if ext not in ALLOWED_EXT:
            continue
        try:
            real = path.resolve()
            real.relative_to(DRIVERS_DIR.resolve())  # ما يخرجش بره المجلد
            stat = real.stat()
        except (OSError, ValueError):
            continue
        out.append({
            "name": path.name,
            "ext": ext,
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(sep=" ", timespec="seconds"),
            "sha256": _sha256(real) if stat.st_size <= 400 * 1024 * 1024 else "",
            "path": str(real),
        })
    return out


def build_command(path: Path) -> list[str]:
    """أمر التثبيت حسب نوع الملف، مع طلب صلاحيات أدمن لو محتاج."""
    ext = path.suffix.lower()
    if ext == ".inf":
        base = ["pnputil", "/add-driver", str(path), "/install"]
    elif ext == ".msi":
        base = ["msiexec", "/i", str(path)]
    else:
        base = [str(path)]

    if is_admin():
        return base

    # مش أدمن: نطلب رفع الصلاحيات عن طريق UAC
    def q(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    # Start-Process مش بيحط اقتباس للمسارات اللي فيها مسافات، فبنحطه إحنا
    script = f"$p = Start-Process -FilePath {q(base[0])}"
    if len(base) > 1:
        args = " ".join(f'"{a}"' if " " in a else a for a in base[1:])
        script += f" -ArgumentList {q(args)}"
    script += " -Verb RunAs -Wait -PassThru -ErrorAction Stop"
    # نستنى المثبّت ونرجّع كود خروجه الحقيقي، ورفض UAC يبقى فشل
    script = "try { " + script + "; exit $p.ExitCode } catch { Write-Error $_; exit 1 }"
    return ["powershell", "-NoProfile", "-Command", script]


def install(filename: str, confirmation: str, admin_ack: bool) -> dict:
    """تثبيت درايفر من مجلد drivers، بعد التحقق من كل الشروط."""
    if not _safe_name(filename):
        return {"ok": False, "error": "اسم ملف غير صالح."}
    if (confirmation or "").strip() != CONFIRM_WORD:
        return {"ok": False, "error": "لازم تكتب كلمة التأكيد: أؤكد"}
    if not admin_ack:
        return {"ok": False, "error": "لازم تقر إن التثبيت بيطلب صلاحيات أدمن."}

    target = (DRIVERS_DIR / filename)
    try:
        real = target.resolve()
        real.relative_to(DRIVERS_DIR.resolve())
    except (OSError, ValueError):
        return {"ok": False, "error": "الملف خارج مجلد الدرايفرات."}
    if not real.is_file():
        return {"ok": False, "error": "الملف غير موجود في مجلد الدرايفرات."}
    if real.suffix.lower() not in ALLOWED_EXT:
        return {"ok": False, "error": "نوع الملف مش مسموح (.exe أو .msi أو .inf بس)."}
    if not IS_WINDOWS:
        return {"ok": False, "error": "تثبيت الدرايفرات بيشتغل على ويندوز بس."}

    argv = build_command(real)
    started = datetime.now().isoformat(timespec="seconds")
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=600, errors="replace")
        code, out, err = proc.returncode, (proc.stdout or "")[-2000:], (proc.stderr or "")[-2000:]
    except subprocess.TimeoutExpired:
        code, out, err = -1, "", "انتهت المهلة (١٠ دقايق)."
    except OSError as exc:
        code, out, err = -1, "", f"تعذّر تشغيل أمر التثبيت: {exc}"

    return {"ok": code in (0, 3010), "reboot_required": code == 3010,
            "returncode": code, "command": " ".join(argv),
            "stdout": out, "stderr": err, "file": real.name,
            "sha256": _sha256(real), "started": started}
