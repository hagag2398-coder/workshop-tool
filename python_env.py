"""اختيار بايثون لتشغيل الأدوات الخارجية (MTKClient / edl).

القرار: بايثون النظام الأول، وبايثون البرنامج المدمج كاحتياطي.
- السبب: البايثون المدمج اللي بنشحنه مفيهوش pip ومابيشوفش site-packages، فمكتبات
  الأدوات (pyusb وغيره) مش هتتسطّب فيه. المستخدم بيسطّب على بايثون النظام.
- لو مفيش بايثون فيه المكتبات، بنرجّع اسم المكتبة الناقصة وأمر التسطيب بالحرف.
"""
from __future__ import annotations

import os
import subprocess
import sys

CHECK_TIMEOUT = 20

MISSING_CODE = (
    "import importlib\n"
    "missing = []\n"
    "for name in %r:\n"
    "    try:\n"
    "        importlib.import_module(name)\n"
    "    except Exception:\n"
    "        missing.append(name)\n"
    "print('|'.join(missing))\n"
)


def _run(argv: list[str], code: str, timeout: int = CHECK_TIMEOUT) -> dict:
    try:
        proc = subprocess.run(argv + ["-c", code], capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {"ok": False, "out": "", "err": "اتأخر في الرد", "returncode": None}
    except OSError as exc:
        return {"ok": False, "out": "", "err": f"تعذّر التشغيل: {exc}", "returncode": None}
    return {"ok": proc.returncode == 0, "out": (proc.stdout or "").strip(),
            "err": (proc.stderr or "").strip(), "returncode": proc.returncode}


def candidates() -> list[dict]:
    """مرشحي بايثون: النظام الأول، وبايثون البرنامج آخر واحد."""
    out = [
        {"argv": ["python"], "source": "بايثون النظام (python)"},
        {"argv": ["py", "-3"], "source": "بايثون النظام (py -3)"},
    ]
    if sys.executable:
        out.append({"argv": [sys.executable], "source": "بايثون البرنامج المدمج"})
    return out


def probe(argv: list[str]) -> dict:
    """إصدار البايثون، أو فشل لو الأمر مش موجود."""
    result = _run(argv, "import sys; print(sys.version.split()[0])")
    if not result["ok"] or not result["out"]:
        return {"ok": False, "version": "", "error": result["err"] or "مش متاح"}
    return {"ok": True, "version": result["out"].splitlines()[0].strip(), "error": ""}


def check_modules(argv: list[str], modules) -> dict:
    """المكتبات الناقصة عند بايثون معين."""
    modules = tuple(modules)
    result = _run(argv, MISSING_CODE % (modules,))
    if not result["ok"]:
        return {"ok": False, "missing": list(modules), "error": result["err"]}
    missing = [name for name in result["out"].split("|") if name.strip()]
    return {"ok": not missing, "missing": missing, "error": ""}


def install_hint(missing, requirements: str = "") -> str:
    """أمر التسطيب بالحرف للمكتبات الناقصة."""
    if not missing:
        return ""
    packages = " ".join(missing)
    hint = f"python -m pip install {packages}"
    if requirements:
        hint += f"   (أو من فولدر الأداة: python -m pip install -r {requirements})"
    return hint


def pick(modules=("usb",)) -> dict:
    """أول بايثون فيه كل المكتبات المطلوبة؛ ولو مفيش، بيرجّع الناقص بالاسم."""
    tried = []
    for item in candidates():
        info = probe(item["argv"])
        if not info["ok"]:
            tried.append({"source": item["source"], "argv": item["argv"],
                          "version": "", "missing": list(modules), "error": info["error"]})
            continue
        checked = check_modules(item["argv"], modules)
        entry = {"source": item["source"], "argv": item["argv"], "version": info["version"],
                 "missing": checked["missing"], "error": checked.get("error", "")}
        tried.append(entry)
        if checked["ok"]:
            return {"found": True, "argv": item["argv"], "source": item["source"],
                    "version": info["version"], "missing": [], "tried": tried,
                    "hint": ""}
    # مفيش واحد كامل: نرجّع اللي ناقصه أقل حاجة (عشان التسطيب يبقى أقل)
    usable = [t for t in tried if t.get("version")] or tried
    best = min(usable, key=lambda t: len(t.get("missing", []))) if usable else \
        {"argv": [sys.executable], "source": "بايثون البرنامج المدمج",
         "missing": list(modules), "version": ""}
    return {"found": False, "argv": best["argv"], "source": best["source"],
            "version": best.get("version", ""), "missing": best.get("missing", list(modules)),
            "tried": tried, "hint": install_hint(best.get("missing", []))}


def usbdk_available() -> dict:
    """هل UsbDk متسطّب؟ (لأدوات MTK/EDL على ويندوز)."""
    import shutil
    path = shutil.which("UsbDkController") or ""
    return {"found": bool(path), "path": path,
            "note": ("UsbDk متسطّب — اتأكد بـ UsbDkController -n إن الجهاز ظاهر."
                     if path else
                     "UsbDk مش متسطّب — نزّله من github.com/daynix/UsbDk/releases "
                     "(ملف .msi) وسطّبه، وبعدها اتأكد بـ UsbDkController -n.")}
