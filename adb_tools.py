"""مسار adb/fastboot: المضمّن جوّه الأداة الأول، وبعده جنب البرنامج، وبعده PATH.

السبب: على جهاز الاختبار `adb devices` من الـcmd طلّع حرفين «AC» بدل أي مخرجات معروفة،
والأداة كانت بتقول «القراءة محتاجة ADB» من غير ما توضّح السبب. هنا بنتأكد إن
الملف فعلًا تنفيذي سليم (MZ + حجم معقول) قبل ما نشغّله، وبنقول السبب الحقيقي لو مش كده.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import port_tools

BASE = Path(__file__).resolve().parent
BUNDLED_DIR = BASE / "platform-tools"

IS_WINDOWS = os.name == "nt"
EXE_SUFFIX = ".exe" if IS_WINDOWS else ""
MIN_EXE_SIZE = 400_000     # adb.exe الحقيقي 8 ميجا؛ ملف ناقص أو مستبدل بيبان هنا
MIN_ELF_SIZE = 50_000      # adb على لينكس/ماك أصغر، بس برضه مش نص صغير

# مهل صارمة: adb عند بعض الأجهزة بيقف ومبيرجعش. من غير مهل البرنامج بيتجمّد.
# المهل دي متظبّطة على لاب بطيء: الأول بنسأل سؤال سريع (8 ثواني) قبل أي انتظار طويل.
PROBE_TIMEOUT = 8      # سؤال سريع: السيرفر بيرد ولا لأ؟
ADB_TIMEOUT = 45       # devices وأي نداء عادي
START_TIMEOUT = 45     # start-server (محاولة واحدة)
VERSION_TIMEOUT = 10
KILL_TIMEOUT = 10
KILL_SETTLE = 2.0      # بعد أي قتل: البورت بياخد وقت يتفك
MAX_STRATEGIES = 3     # أقصى عدد محاولات لإقامة السيرفر

# adb بيكتب .android و adbkey عند أول تشغيل. لو اسم مستخدم ويندوز فيه حروف
# غير إنجليزية أو صلاحيات غريبة، start-server بيلف وبيعلّق. فبنديله بيت إنجليزي
# بسيط جوّه التوزيعة نفسها.
ADB_HOME = BASE / "adb-home"


# الاستراتيجية اللي نجحت آخر مرة — كل نداءات adb بعدها بتمشي عليها
_ACTIVE: dict = {"env": {}, "strategy": ""}


def adb_home() -> Path:
    """مجلد بيت إنجليزي للأداة، موجود وقابل للكتابة."""
    try:
        ADB_HOME.mkdir(parents=True, exist_ok=True)
        probe = ADB_HOME / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError:
        return ADB_HOME
    return ADB_HOME


def home_env() -> dict:
    """بيئة عملية adb لما نستخدم البيت الإنجليزي."""
    home = str(adb_home())
    return {"HOME": home, "USERPROFILE": home}


def strategies() -> list[dict]:
    return [
        {"id": "أ", "label": "بيت إنجليزي جوّه الأداة", "env": home_env(), "port": None},
        {"id": "ب", "label": "الإعداد الافتراضي", "env": None, "port": None},
        {"id": "ج", "label": "بيت إنجليزي + بورت 5038", "env": home_env(),
         "port": port_tools.FALLBACK_PORTS[0]},
    ][:MAX_STRATEGIES]


def set_active(env: dict | None, strategy: str = "") -> None:
    _ACTIVE["env"] = dict(env or {})
    _ACTIVE["strategy"] = strategy


def diagnose() -> dict:
    """فحص سريع لبيت المستخدم: adb محتاج .android/adbkey هناك."""
    profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    dot = Path(profile) / ".android" if profile else Path(".android")
    home = adb_home()
    info = {
        "profile": profile,
        "android_dir": str(dot),
        "android_dir_exists": dot.is_dir(),
        "adbkey": (dot / "adbkey").is_file(),
        "adbkey_pub": (dot / "adbkey.pub").is_file(),
        "adb_home": str(home),
        "adb_home_writable": False,
        "non_ascii_profile": any(ord(ch) > 127 for ch in (profile or "")),
    }
    try:
        probe = home / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        info["adb_home_writable"] = True
    except OSError:
        pass
    return info


def diag_lines(info: dict) -> list[str]:
    if not info:
        return []
    return [
        f"USERPROFILE: {info.get('profile', '')}",
        f"مجلد .android موجود؟ {'أيوه' if info.get('android_dir_exists') else 'لأ'} — {info.get('android_dir', '')}",
        f"ملف adbkey موجود؟ {'أيوه' if info.get('adbkey') else 'لأ'}",
        f"مجلد البيت الإنجليزي: {info.get('adb_home', '')} "
        f"({'قابل للكتابة' if info.get('adb_home_writable') else 'مش قابل للكتابة'})",
        ("مسار المستخدم فيه حروف غير إنجليزية" if info.get("non_ascii_profile") else
         "مسار المستخدم إنجليزي"),
    ]


def _exe_name(tool: str) -> str:
    return tool + EXE_SUFFIX


def check_file(path: Path) -> str:
    """يرجع سبب الرفض، أو "" لو الملف تنفيذي سليم."""
    try:
        if not path.is_file():
            return "الملف مش موجود"
        size = path.stat().st_size
        with path.open("rb") as handle:
            head = handle.read(4)
        if head[:2] == b"#!":  # سكريبت تنفيذي (بيستخدم في التطوير والاختبارات)
            return ""
        if head[:2] == b"MZ":
            if size < MIN_EXE_SIZE:
                return f"الملف صغير أو تالف ({size} بايت) — ده مش adb.exe سليم"
            return ""
        if head[:4] == b"\x7fELF":
            if size < MIN_ELF_SIZE:
                return f"الملف صغير أو تالف ({size} بايت) — ده مش adb سليم"
            return ""
        if size < MIN_ELF_SIZE:
            return f"الملف صغير أو تالف ({size} بايت) — ده مش adb.exe سليم"
        return "الملف مش برنامج تنفيذي (مفيش رأس MZ ولا ELF)"
    except OSError as exc:
        return f"تعذّر قراءة الملف: {exc}"


def resolve(tool: str = "adb") -> dict:
    """يرجع {found, path, source, error} — مسار مطلق جاهز للتنفيذ."""
    name = _exe_name(tool)
    tried = []
    for folder, source in ((BUNDLED_DIR, "مضمّن مع الأداة"), (BASE, "جنب البرنامج")):
        candidate = folder / name
        if candidate.exists():
            problem = check_file(candidate)
            if not problem:
                return {"found": True, "path": str(candidate), "source": source, "error": ""}
            tried.append(f"{source}: {problem}")
    found = shutil.which(tool)
    if found:
        problem = check_file(Path(found))
        if not problem:
            return {"found": True, "path": found, "source": "PATH", "error": ""}
        tried.append(f"PATH: {problem}")
    if tried:
        return {"found": False, "path": "", "source": "",
                "error": f"{tool} مش سليم — " + " | ".join(tried)}
    where = "مش في platform-tools ولا جنب البرنامج ولا في PATH" if BUNDLED_DIR.exists() \
        else "مش جنب البرنامج ولا في PATH — حط adb.exe في نفس فولدر البرنامج"
    return {"found": False, "path": "", "source": "", "error": f"{tool} مش موجود: {where}"}


def _as_text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def env_port() -> int | None:
    """البورت المحفوظ من آخر إصلاح (adb بيقراه لوحده من ANDROID_ADB_SERVER_PORT)."""
    raw = (os.environ.get("ANDROID_ADB_SERVER_PORT") or "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


def set_port(port: int | None) -> None:
    """يحفظ البورت لكل نداءات adb الجاية (أو يرجّع الافتراضي لو None/5037)."""
    if not port or port == port_tools.ADB_PORT:
        os.environ.pop("ANDROID_ADB_SERVER_PORT", None)
    else:
        os.environ["ANDROID_ADB_SERVER_PORT"] = str(port)


def with_port(path: str, port: int | None, *args: str) -> list[str]:
    """أمر adb على بورت معيّن: adb -P 5038 devices. البورت الافتراضي بيتساب زي ما هو."""
    base = [path]
    if port and port != port_tools.ADB_PORT:
        base += ["-P", str(port)]
    return base + list(args)


def run(argv: list[str], timeout: int = ADB_TIMEOUT, label: str = "",
        env_extra: dict | None = None) -> dict:
    """ينفّذ أمر بالمسار المطلق بمهلة صارمة، ويجمع stdout و stderr و كود الخروج.

    لو المهلة خلصت: العملية بتتقفل، والمخرجات اللي اتجمعت بترجع مع رسالة واضحة.
    """
    name = label or Path(argv[0]).name
    extra = _ACTIVE["env"] if env_extra is None else env_extra
    env = {**os.environ, **extra} if extra else None
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace", env=env)
    except subprocess.TimeoutExpired as exc:
        return {"ok": False, "argv": argv, "stdout": _as_text(exc.stdout),
                "stderr": _as_text(exc.stderr), "returncode": None, "timed_out": True,
                "error": f"{name} ماردّش في {timeout} ثانية — العملية اتقفلت والبرنامج شغال"}
    except OSError as exc:
        return {"ok": False, "argv": argv, "stdout": "", "stderr": "",
                "returncode": None, "timed_out": False,
                "error": f"تعذّر تشغيل {argv[0]}: {exc}"}
    return {"ok": proc.returncode == 0, "argv": argv, "stdout": proc.stdout,
            "stderr": proc.stderr, "returncode": proc.returncode, "timed_out": False,
            "error": ""}


def responded(result: dict) -> bool:
    """السيرفر رد فعلًا (مش مجرد إنه قفل بالكود صفر)؟"""
    if result.get("timed_out"):
        return False
    if result.get("ok"):
        return True
    return "list of devices" in ((result.get("stdout") or "").lower())


def parse_devices(output: str) -> dict:
    """أول جهاز في مخرجات adb devices -l: السيريال والحالة."""
    for line in (output or "").splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] in ("device", "unauthorized", "offline",
                                            "recovery", "sideload", "bootloader"):
            return {"serial": parts[0], "state": parts[1], "line": line}
    return {"serial": "", "state": "", "line": ""}


def status(port: int | None = None, server_started: bool = False,
           quick: bool = False) -> dict:
    """حالة ADB كاملة للواجهة: المسار، الإصدار، السيرفر، الجهاز، البورت، والخطأ الحقيقي.

    الترتيب: سؤال سريع (8 ثواني) ← لو رد يبقى السيرفر سليم ونقرا على طول،
    ولو ما ردّش نشغّل start-server (60 ثانية) ونعيد المحاولة مرة، وبعدها devices (45 ثانية).
    """
    port = port or env_port() or port_tools.ADB_PORT
    out = {"found": False, "path": "", "source": "", "error": "", "version": "",
           "server_ok": False, "serial": "", "state": "", "connected": False,
           "raw": "", "steps": [], "timed_out": False, "port": port,
           "probe": "", "killed_pid": 0, "diag": {}}

    found = resolve("adb")
    out.update(found=found["found"], path=found["path"], source=found["source"],
               error=found["error"])
    if not found["found"]:
        return out

    def step(args, timeout, label=""):
        argv = with_port(found["path"], port, *args)
        shown = "adb " + (f"-P {port} " if port != port_tools.ADB_PORT else "") + " ".join(args)
        result = run(argv, timeout=timeout, label=label or shown)
        out["steps"].append({"cmd": shown,
                             **{k: result.get(k, "") for k in ("ok", "stdout", "stderr", "error")}})
        return result

    version = run(with_port(found["path"], port, "version"), timeout=VERSION_TIMEOUT,
                  label="adb version")
    out["steps"].append({"cmd": "adb version",
                         **{k: version.get(k, "") for k in ("ok", "stdout", "stderr")}})
    for line in (version.get("stdout") or "").splitlines():
        if "Android Debug Bridge" in line:
            out["version"] = line.strip()
            break

    # 1) سؤال سريع: السيرفر شغال؟ لو رد، مش محتاجين start-server ولا قتل
    probe = step(["devices", "-l"], PROBE_TIMEOUT, "adb devices")
    if responded(probe):
        info = parse_devices(probe.get("stdout", ""))
        out.update(server_ok=True, probe="رد بسرعة",
                   serial=info["serial"], state=info["state"],
                   connected=(info["state"] == "device"))
        if not info["state"]:
            out["error"] = "السيرفر شغال بس مش شايف جهاز — الكابل أو تصحيح USB أو الدرايفر"
        out["diag"] = diagnose()
        out["raw"] = _steps_text(out["steps"])[:4000] + "\n\n" + "\n".join(diag_lines(out["diag"]))
        return out

    # 2) ما ردّش
    out["probe"] = "ما ردّش في " + str(PROBE_TIMEOUT) + " ثانية"
    if quick:
        # فحص سريع للواجهة: مش بنستنى دقايق — بنقول للمستخدم يدوس «أصلح اتصال ADB»
        out["timed_out"] = True
        out["error"] = (f"السيرفر ماردّش في {PROBE_TIMEOUT} ثانية — "
                        "دوس «أصلح اتصال ADB»")
        out["diag"] = diagnose()
        out["raw"] = _steps_text(out["steps"])[:4000] + "\n\n" + "\n".join(diag_lines(out["diag"]))
        return out
    if server_started:
        # سيرفر اتشغّل للتو في نفس العملية — مش محتاجين نعيده ولا نطوّل الانتظار
        devices = step(["devices", "-l"], ADB_TIMEOUT, "adb devices")
        if devices.get("timed_out"):
            out["timed_out"] = True
            out["error"] = (f"adb devices ماردّش في {ADB_TIMEOUT} ثانية — "
                            "جرّب «أصلح اتصال ADB» تاني")
            out["raw"] = _steps_text(out["steps"])[:4000]
            return out
        info = parse_devices(devices.get("stdout", ""))
        out.update(server_ok=True, serial=info["serial"], state=info["state"],
                   connected=(info["state"] == "device"))
        if not info["state"]:
            out["error"] = "adb شغال بس مش شايف أي جهاز — الكابل أو تصحيح USB أو الدرايفر"
        out["raw"] = _steps_text(out["steps"])[:4000]
        return out

    server = step(["start-server"], START_TIMEOUT, "سيرفر ADB")
    if not server.get("ok"):
        server = step(["start-server"], START_TIMEOUT, "سيرفر ADB (محاولة تانية)")

    # 3) لو الرسالة بتقول سيرفر قديم ماسك البورت: نقفله (لو adb) ونعيد المحاولة
    noise = ((server.get("stderr") or "") + (server.get("stdout") or "")).lower()
    if not server.get("ok") and ("doesn't match" in noise or "cannot connect" in noise
                                 or "protocol fault" in noise):
        holder = port_tools.port_holder(port)
        if holder.get("found") and holder.get("is_adb"):
            killed = port_tools.kill_pid(holder["pid"])
            out["killed_pid"] = holder["pid"]
            out["steps"].append({"cmd": f"kill {holder['pid']}", "ok": killed["ok"],
                                 "stdout": killed.get("raw", ""), "stderr": "", "error": ""})
            if killed["ok"]:
                time.sleep(KILL_SETTLE)
                server = step(["start-server"], START_TIMEOUT, "سيرفر ADB بعد إغلاق المعلّق")

    out["server_ok"] = bool(server.get("ok"))
    if not server.get("ok"):
        out["timed_out"] = bool(server.get("timed_out"))
        out["error"] = (server.get("error") or
                        (server.get("stderr") or "").strip() or
                        (server.get("stdout") or "").strip() or
                        "adb start-server فشل من غير رسالة")
        out["raw"] = _steps_text(out["steps"])[:4000]
        return out

    devices = step(["devices", "-l"], ADB_TIMEOUT, "adb devices")
    if devices.get("timed_out"):
        out["timed_out"] = True
        out["error"] = (f"adb devices ماردّش في {ADB_TIMEOUT} ثانية — "
                        "جرّب «أصلح اتصال ADB» تاني")
        out["raw"] = _steps_text(out["steps"])[:4000]
        return out

    info = parse_devices(devices.get("stdout", ""))
    out.update(serial=info["serial"], state=info["state"],
               connected=(info["state"] == "device"))
    if not info["state"] and not out["error"]:
        out["error"] = "adb شغال بس مش شايف أي جهاز — الكابل أو تصحيح USB أو الدرايفر"
    out["raw"] = _steps_text(out["steps"])[:4000]
    return out


def _steps_text(steps: list[dict]) -> str:
    chunks = []
    for step in steps:
        chunks.append(f"$ {step['cmd']}")
        for key in ("stdout", "stderr", "error"):
            text = (step.get(key) or "").strip()
            if text:
                chunks.append(text)
    return "\n".join(chunks)


def repair() -> dict:
    """أصلح اتصال ADB — بترتيب آمن:

    1. سؤال سريع: لو السيرفر بيرد، مفيش قتل ولا start-server — نقرا على طول.
    2. لو ما ردّش وماسك البورت adb: نقفله، نستنى ثانيتين، ونشغّل سيرفر جديد.
    3. لو ماسكه برنامج تاني: مش بنقتله — بورت بديل.
    4. start-server بمحاولتين قبل ما نعلن الفشل.
    """
    steps = []
    found = resolve("adb")
    if not found["found"]:
        diag = diagnose()
        steps.append({"step": "adb", "ok": False, "note": found["error"]})
        steps.extend({"step": "تشخيص", "ok": True, "note": line} for line in diag_lines(diag))
        return {"ok": False, "error": found["error"], "steps": steps, "diag": diag,
                "port": env_port() or port_tools.ADB_PORT}

    port = env_port() or port_tools.ADB_PORT

    probe = run(with_port(found["path"], port, "devices", "-l"),
                timeout=PROBE_TIMEOUT, label="adb devices")
    steps.append({"step": "probe", "ok": responded(probe),
                  "port": port,
                  "note": ("السيرفر شغال ورد بسرعة — مش هقتله" if responded(probe)
                           else f"مردّش في {PROBE_TIMEOUT} ثانية")})
    if responded(probe):
        info = status(port=port)
        info["line"] = summary_line(info)
        steps.append({"step": "devices", "ok": bool(info.get("connected")),
                      "state": info.get("state", ""), "serial": info.get("serial", "")})
        return {"ok": bool(info.get("connected")), "port": port, "steps": steps,
                "status": info, "error": info.get("error", ""),
                "raw": _steps_text([{"cmd": s.get("step", ""), **s} for s in steps])[:2000]}

    # لو البورت المحفوظ من مرة فاتت مش بيرد والافتراضي بقى فاضي، نرجع للافتراضي
    if port != port_tools.ADB_PORT and port_tools.port_is_free(port_tools.ADB_PORT):
        port = port_tools.ADB_PORT
        steps.append({"step": "port", "ok": True, "port": port,
                      "note": f"البورت المحفوظ مردّش و{port_tools.ADB_PORT} فاضي — رجعت للافتراضي"})

    holder = port_tools.port_holder(port)
    if holder["found"] and holder["is_adb"]:
        killed = port_tools.kill_pid(holder["pid"])
        steps.append({"step": "kill", "ok": killed["ok"], "pid": holder["pid"],
                      "name": holder["name"], "raw": killed.get("raw", "")})
        if killed["ok"]:
            time.sleep(KILL_SETTLE)
            steps.append({"step": "wait", "ok": True,
                          "note": f"استنيت {KILL_SETTLE:.0f} ثانية بعد القتل"})
        else:
            port = port_tools.pick_port()
            steps.append({"step": "port", "ok": True, "port": port,
                          "note": "مقدرتش أقفل السيرفر — هجرّب بورت تاني"})
    elif holder["found"]:
        port = port_tools.pick_port()
        steps.append({"step": "port", "ok": True, "port": port, "pid": holder["pid"],
                      "name": holder["name"],
                      "note": f"بورت {port_tools.ADB_PORT} ماسكه {holder['name'] or 'عملية تانية'} مش adb — مش هقتله"})
    else:
        steps.append({"step": "port", "ok": True, "port": port, "note": "مفيش حاجة ماسكة البورت"})

    set_port(port)

    # محاولات إقامة السيرفر — أقصاها 3، وكل واحدة بترتيب مختلف
    chosen = None
    attempts = []
    for strat in strategies():
        try_port = strat["port"] or port
        label = f"محاولة {strat['id']}: {strat['label']}"
        probe = run(with_port(found["path"], try_port, "devices", "-l"),
                    timeout=PROBE_TIMEOUT, label=label, env_extra=strat["env"])
        if responded(probe):
            chosen = {"strategy": strat, "port": try_port, "how": "رد على السؤال السريع"}
            attempts.append({"step": label, "kind": "probe", "strategy": strat["id"],
                             "ok": True, "port": try_port,
                             "note": "رد على السؤال السريع — مش محتاج start-server"})
            break

        server = run(with_port(found["path"], try_port, "start-server"),
                     timeout=START_TIMEOUT, label=label, env_extra=strat["env"])
        note = (server.get("error") or (server.get("stderr") or "").strip()
                or (server.get("stdout") or "").strip())[:200]
        attempts.append({"step": label, "kind": "start", "strategy": strat["id"],
                         "ok": bool(server.get("ok")), "port": try_port,
                         "timed_out": bool(server.get("timed_out")),
                         "note": ("السيرفر قام" if server.get("ok") else note)})
        if not server.get("ok"):
            continue
        devices = run(with_port(found["path"], try_port, "devices", "-l"),
                      timeout=ADB_TIMEOUT, label=label, env_extra=strat["env"])
        if responded(devices):
            chosen = {"strategy": strat, "port": try_port, "how": "start-server نجح"}
            attempts.append({"step": label + " → devices", "kind": "devices",
                             "strategy": strat["id"], "ok": True, "port": try_port,
                             "note": "قرأ الجهاز"})
            break
        attempts.append({"step": label + " → devices", "kind": "devices",
                         "strategy": strat["id"], "ok": False, "port": try_port,
                         "note": "السيرفر قام بس devices ماردّش"})

    steps.extend(attempts)
    if chosen:
        set_active(chosen["strategy"]["env"], chosen["strategy"]["id"])
        set_port(chosen["port"])
        port = chosen["port"]
        steps.append({"step": "تم", "ok": True, "port": port,
                      "note": f"المحاولة {chosen['strategy']['id']} هي اللي نجحت ({chosen['how']})"})
    else:
        set_active(None, "")
        steps.append({"step": "تم", "ok": False,
                      "note": "كل المحاولات فشلت — شوف مخرجات ADB تحت"})

    info = status(port=port, server_started=True)
    info["line"] = summary_line(info)
    steps.append({"step": "devices", "ok": bool(info.get("connected")),
                  "state": info.get("state", ""), "serial": info.get("serial", "")})
    return {"ok": bool(info.get("connected")), "port": port, "steps": steps,
            "status": info, "error": info.get("error", ""),
            "diag": info.get("diag") or diagnose(),
            "raw": _steps_text([{"cmd": s.get("step", ""), **s} for s in steps])[:2000]}


def kill_server() -> dict:
    """متوافق مع v0.19: إصلاح كامل بدل kill-server اللي بيعلّق مع سيرفر ماردّش."""
    return repair()


def summary_line(info: dict) -> str:
    """سطر واحد مختصر للواجهة، وفيه البورت لو مش الافتراضي."""
    port = info.get("port") or port_tools.ADB_PORT
    port_note = f" · بورت {port}" if port != port_tools.ADB_PORT else ""
    if not info.get("found"):
        return "ADB: غير متصل — " + (info.get("error") or "مش موجود")
    if info.get("connected"):
        return ("ADB: متصل" + (f" — السيريال {info['serial']}" if info.get("serial") else "")
                + port_note)
    if info.get("state") == "unauthorized":
        return "ADB: متصل بس مش مسموح — وافق على Allow USB debugging على الموبايل" + port_note
    reason = info.get("error") or "مفيش جهاز ظاهر"
    return "ADB: غير متصل — " + reason + port_note
