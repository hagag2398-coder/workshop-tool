"""MTKClient كأداة خارجية: بنشغّله كعملية منفصلة، مش بنسحب كوده جوه برنامجنا.

القواعد:
- MTKClient مشروع GPL-3.0 (bkerler). إحنا بنستدعيه كأداة خارجية في فولدر tools/mtkclient،
  فبرنامجنا ما بيتأثرش برخصته، والمستخدم هو اللي بينزّله بنفسه — مفيش تنزيل تلقائي.
- v0.31 قراءة بس: `printgpt` (جدول البارتيشنات) و`rl` (dump كامل). أي أمر تاني بيترفض.
- كل تشغيل بيتسجل في سجل الأدلة، والمخرجات بتتعرض للمستخدم زي ما هي.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from datetime import datetime

import local_time
from pathlib import Path

import python_env

BASE = Path(__file__).resolve().parent
TOOLS_DIR = Path(os.environ.get("WORKSHOP_TOOLS_DIR") or (BASE / "tools" / "mtkclient"))
DUMPS_DIR = Path(os.environ.get("WORKSHOP_DATA_DIR") or (BASE / "data")) / "dumps"

MTKCLIENT_URL = "https://github.com/bkerler/mtkclient"
USBDK_URL = "https://github.com/daynix/UsbDk/releases"

# مكتبات الـCLI بس. requirements.txt بتاع MTKClient فيه pyside6 + shiboken6 (واجهة رسومية
# ٢٠٠+ ميجا) وflake8/unicorn/mfusepy — إحنا مش بنستخدم الواجهة ولا الـFUSE، فمش بنطلبهم.
MTK_MODULES = ("usb", "serial", "Crypto", "Cryptodome", "colorama", "capstone", "keystone")

INSTALL_STEPS = [
    "نزّل MTKClient من " + MTKCLIENT_URL + " (Download ZIP) وفك الضغط.",
    "حط محتويات الفولدر جوه tools/mtkclient (لازم يبقى فيه mtk.py).",
    "سطّب مكتبات الـCLI بس: py -3 -m pip install pyusb pyserial pycryptodome pycryptodomex "
    "colorama capstone keystone-engine   (لو python مش موجود استخدم python بدل py -3).",
    "ماتسطّبش requirements.txt كامل — بيجرّ pyside6 (واجهة رسومية ٢٠٠+ ميجا) إحنا مش بنستخدمها.",
    "سطّب UsbDk من " + USBDK_URL + " (ملف .msi) + درايفر MTK Serial Port.",
    "اتأكد بـ UsbDkController -n إن الجهاز ظاهر بـ0x0E8D 0x0003.",
    "وصّل الجهاز مقفول وهو في وضع BROM/Preloader، وبعدها دوس «اقرا البارتيشنات».",
]

# الأوامر المسموحة — قراءة بس (v0.36.1 زوّد `r <partition> <outfile>`)
ALLOWED_READ = ("printgpt", "rl", "r")

# اسم القسم: حروف/أرقام/نقطة/شرطة/تحتية بس — مفيش مسافات ولا مسارات
PART_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
# القسم الكبير: نوقف ونقول للمستخدم الحجم قبل ما نبدأ
LARGE_BYTES = 2 * 1024 ** 3

# حرس زيادة: أي أمر فيه أي كلمة من دي بيترفض حتى لو وصل بطريقة تانية
FORBIDDEN_WORDS = ("write", "erase", "format", "wf", "wl", "w ", "e ", "payload",
                   "unlock", "lock", "da ", "crash", "reset", "frp", "efuse", "seccfg")


def find_entry() -> str:
    """مسار سكريبت mtkclient (mtk.py أو mtk) جوه فولدر الأدوات."""
    for name in ("mtk.py", "mtk"):
        candidate = TOOLS_DIR / name
        if candidate.is_file():
            return str(candidate)
    return ""


def status() -> dict:
    """هل الأدوات جاهزة؟ ولو لأ، إيه الناقص بالظبط."""
    entry = find_entry()
    python = python_env.pick(MTK_MODULES)
    usbdk = python_env.usbdk_available()
    out = {"tool_dir": str(TOOLS_DIR), "dir_exists": TOOLS_DIR.is_dir(),
           "entry": entry, "ready": False, "message": "", "python": python,
           "usbdk": usbdk, "steps": list(INSTALL_STEPS), "url": MTKCLIENT_URL,
           "usbdk_url": USBDK_URL, "allowed": list(ALLOWED_READ)}
    if not out["dir_exists"]:
        out["message"] = ("فولدر tools/mtkclient مش موجود. اعمل الفولدر ده وحط فيه MTKClient "
                          "بنفسك — البرنامج ما بينزّلش حاجة.")
    elif not entry:
        out["message"] = ("الفولدر موجود بس مش لاقي mtk.py جواه — فك ضغط MTKClient جوه "
                          "tools/mtkclient نفسه.")
    elif python.get("no_python"):
        out["message"] = python_env.NO_PYTHON_MESSAGE
    elif not python["found"]:
        missing = "، ".join(python_env.pip_packages(python["missing"]))
        out["message"] = (f"مكتبات MTKClient ناقصة ({missing}). "
                          f"أمر التسطيب: {python['hint']}")
    else:
        out["ready"] = True
        out["message"] = ("MTKClient جاهز — قراءة بس (printgpt و rl و r <partition>). "
                          f"البايثون: {python['source']} {python['version']}.")
        if not usbdk["found"]:
            out["message"] += " تنبيه: " + usbdk["note"]
    return out


def valid_partition(name: str) -> bool:
    """اسم قسم آمن: من غير مسافات ولا مسارات ولا رموز غريبة."""
    text = (name or "").strip()
    return bool(PART_RE.match(text)) and not text.startswith("-")


def read_command(command: str, dump_dir: str = "", partition: str = "",
                 out_file: str = "") -> tuple:
    """أمر قراءة مسموح بس، وبيرفض أي حاجة تانية."""
    name = (command or "").strip()
    if name not in ALLOWED_READ:
        raise ValueError(f"أمر غير مسموح (قراءة بس): {name or '(فاضي)'}")
    if name == "printgpt":
        return ("printgpt",)
    if name == "r":
        part = (partition or "").strip()
        out = (out_file or "").strip()
        if not valid_partition(part):
            raise ValueError(f"اسم قسم غير صالح: {part or '(فاضي)'}")
        if not out:
            raise ValueError("قراءة قسم محتاجة مسار ملف ناتج")
        return ("r", part, out)
    if not dump_dir:
        raise ValueError("rl محتاج مجلد للـdump")
    return ("rl", dump_dir)


def dump_dir_for(serial: str = "", now: datetime | None = None) -> Path:
    """مجلد الـdump: dumps/mtk/<السيريال>-<التاريخ والوقت>."""
    stamp = (now or local_time.now()).strftime("%Y%m%d-%H%M%S")
    safe = "".join(ch for ch in (serial or "") if ch.isalnum() or ch in "-_")[:24]
    return DUMPS_DIR / "mtk" / f"{safe or 'unknown'}-{stamp}"


# ---------- جدول البارتيشنات اللي اتقرا آخر مرة ----------
# بنحتفظ بيه عشان نعرف حجم القسم قبل ما نقراه، ونرفض اسم قسم مش موجود.
PARTITIONS = []
PART_LOCK = threading.Lock()

_HEX = r"0x[0-9a-fA-F]+"


def human_size(size: int) -> str:
    """حجم مقروء: 108 جيجا / 32 ميجا / 8 كيلو."""
    try:
        value = float(size or 0)
    except (TypeError, ValueError):
        return ""
    units = ("بايت", "كيلو", "ميجا", "جيجا", "تيرا")
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    text = ("%.1f" % value).rstrip("0").rstrip(".")
    return f"{text} {units[index]}"


def parse_gpt(text: str) -> list[dict]:
    """يقرا جدول بارتيشنات من مخرجات MTKClient / edl / spd_dump.

    بيفهم التقسيمات الشائعة: أرقام ثم عناوين، أو اسم ثم عنوانين، أو lun/name=.
    بيرجّع [{name, start, size, size_bytes}] من غير تكرار.
    """
    rows = []
    seen = set()

    def add(name, start="", size=""):
        clean = (name or "").strip().strip('"').strip("'")
        if not valid_partition(clean) or clean.lower() in seen:
            return
        if clean.lower() in ("name", "size", "start", "end", "lun", "gpt", "table"):
            return
        seen.add(clean.lower())
        size_bytes = None
        if size:
            try:
                size_bytes = int(size, 16) if size.lower().startswith("0x") else int(size)
            except ValueError:
                size_bytes = None
        rows.append({"name": clean, "start": start, "size": size,
                     "size_bytes": size_bytes})

    for line in (text or "").splitlines():
        raw = line.strip()
        if not raw:
            continue
        match = re.match(r"^(\d{1,3})\s+(%s)\s+(%s)(?:\s+(%s))?\s+\"?([A-Za-z0-9_.\-]+)\"?"
                         % (_HEX, _HEX, _HEX), raw)
        if match:
            add(match.group(5), match.group(2), match.group(4) or match.group(3))
            continue
        match = re.match(r"^(\"?[A-Za-z][A-Za-z0-9_.\-]{1,63}\"?)\s+(%s)\s+(%s)" % (_HEX, _HEX), raw)
        if match:
            add(match.group(1), match.group(2), match.group(3))
            continue
        match = re.search(r"lun\s*\d+[^\n]*?name\s*[=:]\s*\"?([A-Za-z0-9_.\-]+)\"?", raw, re.I)
        if match:
            size = re.search(r"(?:size|len)\s*[=:]\s*(%s|\d+)" % _HEX, raw, re.I)
            add(match.group(1), "", size.group(1) if size else "")
            continue
    return rows


def remember_partitions(text: str) -> list[dict]:
    """يحفظ جدول البارتيشنات من آخر قراءة ناجحة."""
    rows = parse_gpt(text)
    if rows:
        with PART_LOCK:
            PARTITIONS[:] = rows
    return rows


def known_partitions() -> list[dict]:
    with PART_LOCK:
        return [dict(row) for row in PARTITIONS]


def part_out_path(partition: str, serial: str = "", now: datetime | None = None) -> Path:
    """مسار ملف القسم: dumps/mtk/parts/<القسم>-<السيريال>-<التاريخ>.img"""
    stamp = (now or local_time.now()).strftime("%Y%m%d-%H%M%S")
    safe_serial = "".join(ch for ch in (serial or "") if ch.isalnum() or ch in "-_" )[:24]
    safe_part = (partition or "part").strip()[:64]
    name = f"{safe_part}-{safe_serial or 'unknown'}-{stamp}.img"
    return DUMPS_DIR / "mtk" / "parts" / name


def plan_partition(partition: str, serial: str = "", now: datetime | None = None) -> dict:
    """خطة قراءة قسم: المكان، الحجم، وهل محتاج تأكيد قبل ما يبدأ."""
    part = (partition or "").strip()
    out = {"ok": False, "partition": part, "out_path": "", "dir": "",
           "size_bytes": None, "size_human": "", "large": False,
           "needs_confirm": False, "warn": "", "error": "", "known": False}
    if not valid_partition(part):
        out["error"] = "اسم قسم غير صالح — لازم حروف وأرقام ونقطة/شرطة بس."
        return out
    table = known_partitions()
    entry = next((row for row in table if row["name"] == part), None)
    if table and not entry:
        out["error"] = (f"القسم «{part}» مش موجود في جدول الجهاز اللي اتقرا — "
                        "دوس «اقرا البارتيشنات» الأول وتأكد من الاسم.")
        return out
    path = part_out_path(part, serial, now)
    out.update(ok=True, out_path=str(path), dir=str(path.parent))
    if entry:
        size = entry.get("size_bytes") or 0
        out["known"] = True
        out["size_bytes"] = size or None
        out["size_human"] = human_size(size) if size else (entry.get("size") or "")
        if size and size >= LARGE_BYTES:
            out["large"] = True
            out["needs_confirm"] = True
            out["warn"] = (f"القسم «{part}» حجمه {out['size_human']} — القراءة دي ممكن تاخد وقت "
                           f"طويل وتوقف الجهاز. هتتحفظ في: {path}")
    else:
        out["needs_confirm"] = True
        out["warn"] = ("حجم القسم مش معروف لأن جدول البارتيشنات ما اتقراش — اقرا البارتيشنات "
                       f"الأول لو عايز الحجم قبل القراءة. المكان: {path}")
    return out


def _guard(argv: tuple) -> tuple:
    joined = " ".join(argv).lower()
    for word in FORBIDDEN_WORDS:
        if word in joined:
            raise ValueError(f"أمر فيه كلمة ممنوعة ({word.strip()}) — القسم ده قراءة بس")
    return argv


# ---------- تشغيل طويل بمخرجات مباشرة + إعادة محاولة ----------
JOBS = {}
JOB_LOCK = threading.Lock()
OUTPUT_LIMIT = 200_000
DEFAULT_ATTEMPTS = 3
ATTEMPT_TIMEOUT = 180


def _new_job(command: str, attempts: int) -> dict:
    jid = "mtk-%d-%d" % (int(time.time() * 1000), len(JOBS))
    job = {"id": jid, "command": command, "status": "running", "ok": False, "error": "",
           "attempt": 0, "attempts": attempts, "output": "", "dump_dir": "",
           "partition": "", "out_path": "", "saved_bytes": 0,
           "seconds": 0.0, "returncode": None,
           "started": local_time.now().isoformat(timespec="seconds")}
    with JOB_LOCK:
        JOBS[jid] = job
    return job


def job_state(job_id: str) -> dict:
    with JOB_LOCK:
        job = JOBS.get(job_id or "")
        return dict(job) if job else {}


def _append(job: dict, text: str) -> None:
    with JOB_LOCK:
        job["output"] = (job["output"] + (text or ""))[-OUTPUT_LIMIT:]


def _finish(job: dict, **fields) -> None:
    with JOB_LOCK:
        job.update(status="done", **fields)


def _run_once(job: dict, argv: list, timeout: int) -> tuple:
    """عملية MTKClient واحدة بمخرجات مباشرة في الـjob. بيرجّع (ok, returncode, error)."""
    try:
        proc = subprocess.Popen(argv, cwd=str(TOOLS_DIR), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", bufsize=1)
    except OSError as exc:
        return False, None, f"تعذّر تشغيل MTKClient: {exc}"
    killer = threading.Timer(timeout, proc.kill)
    killer.daemon = True
    killer.start()
    timed_out = False
    try:
        for line in proc.stdout:
            _append(job, line)
        proc.wait()
    finally:
        timed_out = not killer.is_alive() and proc.returncode not in (0, None)
        killer.cancel()
    rc = proc.returncode
    if rc == 0:
        return True, 0, ""
    if timed_out:
        return False, rc, f"المحاولة اتأخرت أكتر من {timeout // 60} دقيقة — اتقطعت."
    return False, rc, ""


def _worker(job: dict, serial: str, attempt_timeout: int) -> None:
    started = local_time.now()
    info = status()
    if not info["ready"]:
        _finish(job, ok=False, error=info["message"])
        return
    dump_dir = ""
    if job["command"] == "rl":
        path = dump_dir_for(serial, started)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            _finish(job, ok=False, error=f"مقدرتش أعمل مجلد الـdump: {exc}")
            return
        dump_dir = str(path)
    elif job["command"] == "r":
        target = Path(job.get("out_path") or "")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            _finish(job, ok=False, error=f"مقدرتش أعمل مجلد الحفظ: {exc}")
            return
        dump_dir = str(target.parent)
    try:
        args = _guard(read_command(job["command"], dump_dir,
                                   partition=job.get("partition", ""),
                                   out_file=job.get("out_path", "")))
    except ValueError as exc:
        _finish(job, ok=False, error=str(exc))
        return

    argv = list(info["python"]["argv"]) + [info["entry"]] + list(args)
    with JOB_LOCK:
        job["dump_dir"] = dump_dir
    _append(job, "$ " + " ".join(argv) + "\n")
    last_error = ""
    for attempt in range(1, job["attempts"] + 1):
        with JOB_LOCK:
            job["attempt"] = attempt
        _append(job, f"\n--- محاولة {attempt} من {job['attempts']} ---\n")
        ok, rc, err = _run_once(job, argv, attempt_timeout)
        if ok:
            extra = {}
            if job["command"] == "printgpt":
                remember_partitions(job.get("output", ""))
            if job["command"] == "r":
                target = Path(job.get("out_path") or "")
                if not target.is_file():
                    last_error = ("الأداة خلصت بس ملف القسم مش موجود — جرّب تاني.")
                    _append(job, "\n" + last_error + "\n")
                    if attempt < job["attempts"]:
                        time.sleep(3)
                        continue
                    _finish(job, ok=False, returncode=rc, error=last_error,
                            seconds=round((local_time.now() - started).total_seconds(), 1))
                    return
                extra["saved_bytes"] = target.stat().st_size
            _finish(job, ok=True, returncode=rc, **extra,
                    seconds=round((local_time.now() - started).total_seconds(), 1))
            return
        last_error = err
        if attempt < job["attempts"]:
            _append(job, "\nالجهاز مش مستقر — بستنى ٣ ثواني وأعيد المحاولة…\n")
            time.sleep(3)
    _finish(job, ok=False, returncode=None, error=last_error or "فشل الاتصال بالجهاز",
            seconds=round((local_time.now() - started).total_seconds(), 1))


def start(command: str, serial: str = "", attempts: int = DEFAULT_ATTEMPTS,
          attempt_timeout: int = ATTEMPT_TIMEOUT, partition: str = "",
          out_file: str = "") -> str:
    """يبدأ عملية MTKClient في الخلفية ويرجّع معرّف المهمة."""
    name = (command or "").strip()
    if name not in ALLOWED_READ:
        raise ValueError(f"أمر غير مسموح (قراءة بس): {name or '(فاضي)'}")
    if name == "r":
        # بنتحقق من الاسم والمسار قبل ما نبدأ أي عملية
        read_command("r", partition=partition, out_file=out_file)
    job = _new_job(name, max(1, int(attempts or 1)))
    if name == "r":
        with JOB_LOCK:
            job["partition"] = (partition or "").strip()
            job["out_path"] = (out_file or "").strip()
            job["dump_dir"] = str(Path(out_file).parent)
    threading.Thread(target=_worker, args=(job, serial, int(attempt_timeout)),
                     daemon=True).start()
    return job["id"]


def run(command: str, serial: str = "", timeout: int = 900) -> dict:
    """يشغّل MTKClient كعملية منفصلة ويرجّع المخرجات."""
    started = local_time.now()
    out = {"ok": False, "command": command, "returncode": None, "output": "",
           "error": "", "dump_dir": "", "seconds": 0.0, "argv": []}
    info = status()
    if not info["ready"]:
        out["error"] = info["message"]
        return out

    dump_dir = ""
    if command == "rl":
        path = dump_dir_for(serial, started)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            out["error"] = f"مقدرتش أعمل مجلد الـdump: {exc}"
            return out
        dump_dir = str(path)

    try:
        args = _guard(read_command(command, dump_dir))
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    argv = list(info["python"]["argv"]) + [info["entry"]] + list(args)
    out["argv"] = argv
    out["dump_dir"] = dump_dir
    try:
        proc = subprocess.run(argv, cwd=str(TOOLS_DIR), capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        out["error"] = f"MTKClient اتأخر أكتر من {timeout // 60} دقيقة — اتقطع."
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out
    except OSError as exc:
        out["error"] = f"تعذّر تشغيل MTKClient: {exc}"
        return out

    text = ((proc.stdout or "") + (proc.stderr or "")).strip()
    out.update(ok=proc.returncode == 0, returncode=proc.returncode, output=text[-8000:],
               seconds=round((datetime.now() - started).total_seconds(), 1))
    if not out["ok"] and not out["error"]:
        out["error"] = text[-600:] or f"كود الخروج {proc.returncode}"
    return out
