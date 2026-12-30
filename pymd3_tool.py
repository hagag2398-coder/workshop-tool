"""pymobiledevice3 كأداة خارجية — قراءة بس.

الأداة دي مكتبة بايثون مش باينري، فبنشغّلها بـpython -m pymobiledevice3 على أول بايثون
فيه المكتبة (نفس منطق python_env اللي بستخدمه edl و MTKClient).

المسموح: usbmux list / lockdown info / lockdown get <key> / version.
الممنوع: restore و recovery و dfu و afc و backup و syslog و crash و mount و developer
و processes و forward — كلهم مرفوضين قبل أي تشغيل.
مفيش أي تنزيل من النت: التسطيب بأمر pip على مسؤولية المستخدم.
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime

import python_env

MODULES = ("pymobiledevice3",)

REPO_URL = "https://github.com/doronz88/pymobiledevice3"
DOCS_URL = "https://doronz88.github.io/pymobiledevice3/installation/"

# الأفعال المسموحة: اسم داخلي -> أوامر pymobiledevice3
ALLOWED = {
    "list": ["usbmux", "list"],
    "info": ["lockdown", "info"],
    "get": ["lockdown", "get"],
    "version": ["version"],
}
ALLOWED_NAMES = ("list", "info", "get", "version")

FORBIDDEN = ("restore", "recovery", "dfu", "afc", "backup2", "backup", "syslog", "crash",
             "mounter", "mount", "developer", "profile", "provision", "processes",
             "springboard", "webinspector", "remote", "forward", "apps", "activation",
             "companion", "cryptex", "amfi", "idam", "notification", "pcap", "pair",
             "unpair", "set", "remove", "shell", "install", "uninstall")

KEY_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# UDID بصيغته القديمة (40 hex) أو الجديدة (8-16 hex) — وSerialNumber في JSON
UDID_OLD_RE = re.compile(r"\b[0-9a-fA-F]{40}\b")
UDID_NEW_RE = re.compile(r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}\b")
SERIAL_JSON_RE = re.compile(r'("(?:SerialNumber|UniqueDeviceID|TargetIdentifier)"\s*:\s*")([^"]*)(")')

INSTALL_STEPS = [
    "سطّب بايثون ٣٫٩+ على ويندوز (من python.org) — الأداة مكتبة بايثون مش باينري.",
    "سطّب iTunes أو usbmuxd على ويندوز، وشغّل خدمة Apple Mobile Device.",
    "من نافذة أوامر: python -m pip install pymobiledevice3",
    "وصّل الآيفون وافتح القفل، واضغط Trust على الجهاز.",
    "دوس «افحص الأدوات» — لو المكتبة ناقصة، الأمر اللي محتاجه بيظهر هنا بالحرف.",
]


def mask_id(value: str) -> str:
    """تقنيع معرّف: أول ٤ حروف بس."""
    text = (value or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "*" * len(text)
    return text[:4] + "*" * (len(text) - 4)


def mask_ids(text: str) -> str:
    """يقنّع أي UDID/سيريال في نص المخرجات (usbmux list و lockdown info بيظهّروهم كامل)."""
    out = SERIAL_JSON_RE.sub(lambda m: m.group(1) + mask_id(m.group(2)) + m.group(3), text or "")
    out = UDID_NEW_RE.sub(lambda m: mask_id(m.group(0)), out)
    out = UDID_OLD_RE.sub(lambda m: mask_id(m.group(0)), out)
    return out


def pick_python() -> dict:
    return python_env.pick(MODULES)


def status() -> dict:
    picked = pick_python()
    out = {"python": picked.get("source", ""), "version": picked.get("version", ""),
           "argv": picked.get("argv", []), "found": bool(picked.get("found")),
           "missing": picked.get("missing", []), "hint": picked.get("hint", ""),
           "tried": picked.get("tried", []), "url": REPO_URL, "docs": DOCS_URL,
           "allowed": list(ALLOWED_NAMES), "refused": list(FORBIDDEN),
           "steps": list(INSTALL_STEPS), "ready": bool(picked.get("found")), "message": ""}
    if out["ready"]:
        out["message"] = ("pymobiledevice3 جاهز — قراءة بس (list / info / get / version) "
                          f"على {out['python']} {out['version']}.")
    elif picked.get("no_python"):
        out["message"] = python_env.NO_PYTHON_MESSAGE
    elif out["missing"]:
        out["message"] = ("pymobiledevice3 مش مسطّب على البايثون اللي عندك — "
                          f"الأمر: {out['hint']}")
    else:
        out["message"] = python_env.NO_PYTHON_MESSAGE
    return out


def build_commands(command: str, key: str = "") -> list[str]:
    """أوامر pymobiledevice3 للقراءة بس — بعد التحقق من كل مدخل."""
    name = (command or "").strip().lower()
    if name in FORBIDDEN or name not in ALLOWED:
        raise ValueError(f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: "
                         + " / ".join(ALLOWED_NAMES))
    if name == "get":
        if not KEY_RE.match((key or "").strip()):
            raise ValueError(f"المفتاح غير صالح: {key or '(فاضي)'}")
        return ["lockdown", "get", key.strip()]
    return list(ALLOWED[name])


def run(command: str, key: str = "", timeout: int = 180) -> dict:
    """يشغّل pymobiledevice3 كعملية منفصلة ويرجّع المخرجات (بمعرّفات مقنّعة)."""
    started = datetime.now()
    out = {"ok": False, "command": command, "returncode": None, "output": "",
           "error": "", "seconds": 0.0, "argv": [], "python": ""}
    name = (command or "").strip().lower()
    if name in FORBIDDEN or name not in ALLOWED:
        out["error"] = (f"الأمر «{name or '(فاضي)'}» مقفول في الأداة — قراءة بس: "
                        + " / ".join(ALLOWED_NAMES))
        return out
    try:
        commands = build_commands(name, key)
    except ValueError as exc:
        out["error"] = str(exc)
        return out

    picked = pick_python()
    if not picked.get("found"):
        out["error"] = (python_env.NO_PYTHON_MESSAGE if picked.get("no_python")
                        else f"pymobiledevice3 مش مسطّب — {picked.get('hint')}")
        return out

    argv = list(picked["argv"]) + ["-m", "pymobiledevice3", *commands]
    out["argv"] = argv
    out["python"] = picked.get("source", "")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace", env=env)
    except subprocess.TimeoutExpired:
        out["error"] = f"pymobiledevice3 اتأخر أكتر من {timeout // 60} دقيقة — اتقطع."
        out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
        return out
    except OSError as exc:
        out["error"] = f"تعذّر تشغيل pymobiledevice3: {exc}"
        return out

    text = mask_ids(((proc.stdout or "") + (proc.stderr or "")).strip())
    out.update(ok=proc.returncode == 0, returncode=proc.returncode, output=text[-8000:],
               seconds=round((datetime.now() - started).total_seconds(), 1))
    if not out["ok"] and not out["error"]:
        out["error"] = text[-600:] or f"كود الخروج {proc.returncode}"
    return out
