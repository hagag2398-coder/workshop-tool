"""مين ماسك بورت adb (5037)؟ وإصلاح الاتصال لما السيرفر يعلّق.

المشكلة الحقيقية عند المستخدم: سيرفر adb قديم ماسك 127.0.0.1:5037 ومش بيرد،
فـ`adb devices` بيقف للأبد، و`adb kill-server` نفسه بيستنى السيرفر فيعلّق هو كمان.

الحل هنا: نلاقي العملية اللي ماسكة البورت من نظام التشغيل مباشرة (netstat على ويندوز،
lsof/ss على لينكس/ماك)، ونقتلها — بشرط إن اسمها adb. لو ماسكه عملية تانية، مش بنقتلها:
بنقول اسمها للمستخدم ونروح على بورت بديل. مكتبات: ستاندرد لايبراري بس.
"""
from __future__ import annotations

import os
import re
import socket
import subprocess

IS_WINDOWS = os.name == "nt"
ADB_PORT = 5037
FALLBACK_PORTS = (5038, 5039, 5040)
KILL_TIMEOUT = 10
QUERY_TIMEOUT = 10


def _run(argv: list[str], timeout: int = QUERY_TIMEOUT) -> dict:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "stdout": "", "stderr": str(exc)}
    return {"ok": proc.returncode == 0, "stdout": proc.stdout or "", "stderr": proc.stderr or ""}


def is_adb_name(name: str) -> bool:
    """اسم العملية adb؟ (بنقتل adb بس، مش أي حاجة ماسكة البورت)."""
    raw = (name or "").strip().replace("\\", "/")   # مسارات ويندوز كاملة
    base = raw.rsplit("/", 1)[-1].lower()
    if not base.startswith("adb"):
        return False
    return not base.startswith(("adbwinapi", "adbwinusb"))  # ملفات DLL مش عمليات


def _pid_from_netstat(text: str, port: int) -> int:
    needle = f":{port}"
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        if "LISTENING" not in line.upper():
            continue
        if not parts[1].endswith(needle):
            continue
        try:
            return int(parts[-1])
        except ValueError:
            continue
    return 0


def _process_name_windows(pid: int) -> str:
    result = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
    match = re.search(r'"([^"]+)"', result.get("stdout", ""))
    return match.group(1) if match else ""


def _process_name_posix(pid: int) -> str:
    result = _run(["ps", "-o", "comm=", "-p", str(pid)])
    return (result.get("stdout") or "").strip()


def port_holder(port: int = ADB_PORT) -> dict:
    """يرجع {found, pid, name, is_adb, raw} للعملية اللي ماسكة البورت."""
    info = {"found": False, "pid": 0, "name": "", "is_adb": False, "raw": ""}
    if IS_WINDOWS:
        result = _run(["netstat", "-ano", "-p", "tcp"])
        pid = _pid_from_netstat(result.get("stdout", ""), port)
        info["raw"] = (result.get("stdout") or "")[:2000]
        if pid:
            info.update(found=True, pid=pid, name=_process_name_windows(pid))
    else:
        lsof = _run(["lsof", "-ti", f"tcp:{port}"])
        pid = 0
        for line in (lsof.get("stdout") or "").splitlines():
            if line.strip().isdigit():
                pid = int(line.strip())
                break
        info["raw"] = (lsof.get("stdout") or lsof.get("stderr") or "")[:2000]
        if not pid:
            ss = _run(["ss", "-ltnp"])
            match = re.search(rf":{port}\b.*?pid=(\d+)", ss.get("stdout") or "")
            if match:
                pid = int(match.group(1))
                info["raw"] = (ss.get("stdout") or "")[:2000]
        if pid:
            info.update(found=True, pid=pid, name=_process_name_posix(pid))
    info["is_adb"] = bool(info["found"] and is_adb_name(info["name"]))
    return info


def kill_pid(pid: int) -> dict:
    """يقتل العملية — بيستخدم بس لما نكون متأكدين إنها adb."""
    if not isinstance(pid, int) or pid <= 0:
        return {"ok": False, "error": "رقم العملية غير صالح"}
    argv = ["taskkill", "/F", "/PID", str(pid)] if IS_WINDOWS else ["kill", "-9", str(pid)]
    result = _run(argv, timeout=KILL_TIMEOUT)
    return {"ok": bool(result.get("ok")), "argv": argv,
            "raw": ((result.get("stdout") or "") + (result.get("stderr") or "")).strip()[:500],
            "error": "" if result.get("ok") else "مقدرتش أقفل العملية"}


def port_is_free(port: int) -> bool:
    """بورت فاضي؟ بنحاول نمسكه بلوكال سوكيت."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port() -> int:
    """أول بورت فاضي من 5038..5040، وإلا 5037."""
    for port in FALLBACK_PORTS:
        if port_is_free(port):
            return port
    return ADB_PORT
