"""كشف برامج مساعدة متسطّبة على الجهاز (زي 3uTools) وفتحها للمستخدم.

قواعد الأمان:
- كشف وفتح بس. مفيش أي أمر بيتنفّذ جوه البرنامج التاني، ومفيش اعتماد عليه.
- الفتح بيقبل معرّف من قايمة ثابتة، مش مسار جاي من الصفحة.
- أي مسار بيتفتح لازم يكون اتكشف من عندنا وموجود على الجهاز فعلًا.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = os.name == "nt"

try:  # الريجستري على ويندوز بس
    import winreg
except ImportError:  # pragma: no cover - على لينكس
    winreg = None


TARGETS = [
    {
        "id": "3utools",
        "name": "3uTools",
        "exe": "3uTools.exe",
        "match": "3utools",
        "note": "برنامج مساعد للآيفون. البرنامج بيفتحه بس — مفيش أي أمر بيتنفّذ جواه.",
    },
]


def _env_paths(exe: str) -> list[Path]:
    out = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")):
        if not base:
            continue
        out.append(Path(base) / exe.split(".")[0] / exe)
        out.append(Path(base) / "Programs" / exe.split(".")[0] / exe)
    return out


def _uninstall_entries() -> list[dict]:
    """يقرا قايمة البرامج المتسطبة من الريجستري (قراءة بس)."""
    if not winreg or not IS_WINDOWS:
        return []
    roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE,
              r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    found = []
    for hive, sub in roots:
        try:
            key = winreg.OpenKey(hive, sub)
        except OSError:
            continue
        with key:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(key, name) as entry:
                        data = {}
                        for field in ("DisplayName", "DisplayVersion", "InstallLocation"):
                            try:
                                data[field] = str(winreg.QueryValueEx(entry, field)[0])
                            except OSError:
                                data[field] = ""
                        if data["DisplayName"]:
                            found.append(data)
                except OSError:
                    continue
    return found


def _version_from_file(path: Path) -> str:
    """إصدار الملف من خصائص ويندوز — قراءة محلية بس، بدون تشغيل البرنامج."""
    if not IS_WINDOWS:
        return ""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"(Get-Item -LiteralPath '{path}').VersionInfo.ProductVersion"],
            capture_output=True, text=True, timeout=8, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    return (proc.stdout or "").strip()


def detect(target: dict) -> dict:
    """بيدوّر على البرنامج: مسارات معتادة ← PATH ← الريجستري."""
    info = {"id": target["id"], "name": target["name"], "installed": False,
            "path": "", "version": "", "source": "", "note": target.get("note", "")}

    candidates = _env_paths(target["exe"])
    for path in candidates:
        if path.is_file():
            info.update(installed=True, path=str(path), source="مسار معتاد")
            break

    if not info["installed"]:
        try:
            import shutil
            found = shutil.which(target["exe"]) or shutil.which(target["exe"][:-4])
            if found:
                info.update(installed=True, path=found, source="PATH")
        except OSError:
            pass

    for entry in _uninstall_entries():
        if target["match"] in entry["DisplayName"].lower():
            info["version"] = entry["DisplayVersion"]
            if not info["installed"]:
                location = entry["InstallLocation"]
                exe = Path(location) / target["exe"] if location else None
                if exe and exe.is_file():
                    info.update(installed=True, path=str(exe), source="الريجستري")
                else:
                    info.update(installed=True, source="الريجستري")
            break

    if info["installed"] and not info["version"] and info["path"]:
        info["version"] = _version_from_file(Path(info["path"]))
    return info


def detect_all() -> list[dict]:
    return [detect(t) for t in TARGETS]


def open_app(app_id: str) -> dict:
    """بيفتح البرنامج للمستخدم. المعرّف بس، والمسار بيتحدد من عندنا."""
    target = next((t for t in TARGETS if t["id"] == app_id), None)
    if not target:
        return {"ok": False, "error": "برنامج غير معروف"}
    info = detect(target)
    if not info["installed"]:
        return {"ok": False, "error": f"{target['name']} مش متسطّب على الجهاز ده"}
    if not info["path"] or not Path(info["path"]).is_file():
        return {"ok": False,
                "error": f"لقينا {target['name']} في الريجستري بس مساره مش معروف — افتحه من قايمة البرامج."}
    try:
        if IS_WINDOWS:
            os.startfile(info["path"])  # noqa: S606 - مسار اتكشف محليًا
        else:
            subprocess.Popen([info["path"]], close_fds=True)
    except OSError as exc:
        return {"ok": False, "error": f"تعذّر فتح {target['name']}: {exc}"}
    return {"ok": True, "name": target["name"], "path": info["path"]}


def platform_note() -> str:
    if IS_WINDOWS:
        return ""
    return "الكشف والفتح بيشتغلوا على ويندوز. على غير ويندوز بيرجع «مش متسطّب»."
