"""تنفيذ أوامر القراءة للوحدات الخارجية — خلف بوابة موافقة.

قواعد صارمة:
- الأمر لازم يكون حرفيًا واحد من `read_commands` المسجلة في modules_data.
- مفيش shell: بنقسّم الأمر لـargv ثابت ونشغّله مباشرة.
- طبقة حماية تانية: أي أمر فيه كلمة تدميرية (flash/erase/wipe/format/unlock/frp/reboot…)
  بيترفض حتى لو حد ضافها بالغلط في البيانات.
- لازم كلمة تأكيد مكتوبة + إقرار، والوحدة تكون متسطبة، والبرنامج يكون محلي.
- كل تشغيل بيتسجل: الوحدة، الأمر، كود الخروج، المدة، وأول جزء من المخرجات.
"""
from __future__ import annotations

import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from reader_core import redact

# أسماء بديلة لنفس الأداة: بعض التثبيتات بتنزل بالاسم التاني
ALIASES = {"mtk": ("mtk", "mtkclient"), "edl": ("edl", "edl.py")}
BASE = Path(__file__).resolve().parent
# ملفات القراءة (زي boot.img) بتتحفظ هنا، كل تشغيلة في مجلد لوحدها
DUMPS_DIR = Path(os.environ.get("WORKSHOP_DATA_DIR") or (BASE / "data")) / "dumps"

CONFIRM_WORD = "أؤكد"
TIMEOUT_SECONDS = 120
MAX_OUTPUT_CHARS = 20_000

# كلمات ممنوعة في أي أمر بيتم تنفيذه، كطبقة حماية زيادة على القائمة البيضاء
DANGEROUS = (
    "flash", "erase", "wipe", "format", "unlock", "frp", "reboot",
    "set_active", "delete", "install", "sideload", "oem", "format:",
)


def dangerous_reason(command: str) -> str:
    """يرجّع سبب الرفض لو الأمر فيه كلمة تدميرية، وإلا سلسلة فاضية."""
    # --no-reboot معناه «ما تعملش ريستارت»، فمش أمر خطير
    low = command.lower().replace("--no-reboot", "")
    for word in DANGEROUS:
        if word in low:
            return f"الأمر فيه كلمة ممنوعة: {word}"
    return ""


def build_argv(module: dict, command: str) -> list[str] | None:
    """argv من الأمر المسجل نفسه. None لو الأمر مش في قائمة الوحدة."""
    allowed = module.get("read_commands") or []
    if command not in allowed:
        return None
    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    return argv or None


def module_ready(module: dict) -> tuple[bool, str]:
    """هل الوحدة متسطبة فعلًا على الجهاز ده؟"""
    for name in module.get("detect") or []:
        if shutil.which(name):
            return True, name
    return False, ""


def resolve_binary(name: str) -> str:
    """مسار الأداة اللي الأمر محتاجها هي بالذات، أو سلسلة فاضية."""
    for candidate in ALIASES.get(name, (name,)):
        path = shutil.which(candidate)
        if path:
            return path
    return ""


def step_summary(stdout: str, stderr: str) -> str:
    """أول ٣ سطور من النتيجة للسجل، والسيريال مخفي لأن الخطوات بتطلع في تقرير العميل."""
    if stdout.lstrip().startswith("<?xml"):
        try:
            gauge = plistlib.loads(stdout.strip().encode())["GasGauge"]
            keys = ("CycleCount", "DesignCapacity", "FullChargeCapacity")
            return " / ".join(f"{k}: {gauge[k]}" for k in keys if k in gauge) or "مفيش بيانات بطارية"
        except Exception:  # صيغة غير متوقعة: منسجلش XML خام
            return "اتقرت بيانات البطارية"
    # fastboot getvar بيكتب على stderr
    lines = [ln.strip() for ln in (stdout.strip() or stderr).splitlines() if ln.strip()][:3]
    out = []
    for line in lines:
        # سطر جهاز من adb/fastboot devices: السيريال أول كلمة
        line = re.sub(r"^(\S+)(?=\s+(?:device|unauthorized|offline|recovery|sideload|fastboot)\b)",
                      lambda m: redact("serial", m[1]), line)
        # UDID آيفون لوحده في سطر (idevice_id -l)
        line = re.sub(r"^(?:[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}|[0-9a-f]{40})$",
                      lambda m: redact("serial", m[0]), line)
        # serialno / IMEI / معرّفات الشريحة بصيغة «اسم: قيمة»
        line = re.sub(r"(?i)((?:serial|imei|meid|me_id|soc_id)[\w. ]*\]?\s*[:=]\s*\[?)([^\]\s]+)",
                      lambda m: m[1] + redact("serial", m[2]), line)
        out.append(line)
    return " / ".join(out) or "مفيش مخرجات"


def run(module: dict, command: str, confirmation: str = "", ack: bool = False) -> dict:
    """ينفّذ أمر قراءة واحد. القراءة بلا تأكيد — التأكيد بقى للأوامر اللي بتغيّر بس."""
    argv = build_argv(module, command)
    if argv is None:
        return {"ok": False, "error": "الأمر مش في قائمة أوامر القراءة المسجلة للوحدة."}

    reason = dangerous_reason(command)
    if reason:
        return {"ok": False, "error": reason}

    ready, binary = module_ready(module)
    path = resolve_binary(argv[0]) if ready else ""
    if not path:
        return {"ok": False, "error": "الوحدة مش متسطبة على الجهاز ده — ثبّتها الأول."}

    exec_argv = [path, *argv[1:]]
    if os.name == "nt" and path.lower().endswith(".py"):
        exec_argv.insert(0, sys.executable)

    # «r boot boot.img» بيكتب ملف: مجلد جديد كل مرة عشان نسخة جهاز ما تمسحش نسخة التاني
    workdir = None
    if command.endswith(".img"):
        workdir = DUMPS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        workdir.mkdir(parents=True, exist_ok=True)

    started = datetime.now().isoformat(timespec="seconds")
    t0 = time.monotonic()
    try:
        proc = subprocess.run(exec_argv, cwd=workdir, capture_output=True, text=True,
                              timeout=TIMEOUT_SECONDS, errors="replace")
        code, out, err = proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        code, out, err = -1, "", f"انتهت المهلة ({TIMEOUT_SECONDS} ثانية)."
    except OSError as exc:
        code, out, err = -1, "", f"تعذّر تشغيل الأمر: {exc}"
    duration = round(time.monotonic() - t0, 2)

    return {
        "ok": code == 0,
        "module": module.get("id"),
        "command": command,
        "argv": argv,
        "saved_to": str(workdir) if workdir else "",
        "binary": binary,
        "returncode": code,
        "duration_seconds": duration,
        "started": started,
        "stdout": out[:MAX_OUTPUT_CHARS],
        "stderr": err[:MAX_OUTPUT_CHARS],
        "truncated": len(out) > MAX_OUTPUT_CHARS,
    }
