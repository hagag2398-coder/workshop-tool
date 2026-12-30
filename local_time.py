"""وقت الجهاز المحلي — مش UTC.

السبب: على ويندوز، لو المتغير TZ متسطة على UTC في البيئة، `datetime.now()` بترجع UTC
ووقت الجهاز بيبان غلط في أسماء مجلدات الـdump. هنا بنقرا الوقت المحلي من النظام نفسه
(GetLocalTime على ويندوز)، ومن غير ما نلمس TZ في باقي البرنامج.
"""
from __future__ import annotations

import os
import time
from datetime import datetime


def now() -> datetime:
    """الوقت المحلي الحقيقي للجهاز."""
    if os.name == "nt":
        try:
            import ctypes

            class _SystemTime(ctypes.Structure):
                _fields_ = [("wYear", ctypes.c_ushort), ("wMonth", ctypes.c_ushort),
                            ("wDayOfWeek", ctypes.c_ushort), ("wDay", ctypes.c_ushort),
                            ("wHour", ctypes.c_ushort), ("wMinute", ctypes.c_ushort),
                            ("wSecond", ctypes.c_ushort), ("wMilliseconds", ctypes.c_ushort)]

            st = _SystemTime()
            if ctypes.windll.kernel32.GetLocalTime(ctypes.byref(st)) and st.wYear >= 2000:
                return datetime(st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond)
        except Exception:
            pass
    saved = os.environ.pop("TZ", None)
    try:
        if hasattr(time, "tzset"):
            time.tzset()
        return datetime.now()
    finally:
        if saved is not None:
            os.environ["TZ"] = saved
            if hasattr(time, "tzset"):
                time.tzset()


def stamp(when: datetime | None = None) -> str:
    """طابع زمني للاستخدام في أسماء المجلدات."""
    return (when or now()).strftime("%Y%m%d-%H%M%S")
