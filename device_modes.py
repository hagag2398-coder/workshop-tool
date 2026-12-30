"""أوضاع الجهاز: إعادة تشغيل لوضع الداونلود/الريكفري/البوتلودر.

القواعد:
- إعادة تشغيل بس. مفيش أي أمر بيمسح أو بيفلش أو بيكتب على الجهاز.
- كل أمر لازم يبدأ بـ`reboot`، والقايمة ثابتة (مفيش أي إدخال من المستخدم جوه الأمر).
- بعد التنفيذ بنقرا الحالة تاني، ولو ADB قطع بنقول للمستخدم هو في أنهي وضع يعمل إيه.
"""
from __future__ import annotations

MODES = {
    "download": {
        "label": "وضع الداونلود (Odin)",
        "args": ("reboot", "download"),
        "after": "الجهاز في وضع الداونلود — افتح Odin أو NCK.",
        "hint": "وضع الداونلود مش موجود على كل الأجهزة — لو الأمر فشل جرّب البوتلودر.",
    },
    "recovery": {
        "label": "ريكفري",
        "args": ("reboot", "recovery"),
        "after": "الجهاز في وضع الريكفري — اتنقّل بأزرار الجهاز، وADB غالبًا واقف.",
        "hint": "",
    },
    "bootloader": {
        "label": "بوتلودر / فاست بوت",
        "args": ("reboot", "bootloader"),
        "after": "الجهاز في وضع البوتلودر (Fastboot) — ADB بيقف، والأوامر بتبقى fastboot.",
        "hint": "",
    },
    "edl": {
        "label": "EDL — كوالكوم",
        "args": ("reboot", "edl"),
        "after": ("الجهاز في وضع EDL — محتاج درايفر Qualcomm HS-USB QDLoader 9008 "
                  "على الويندوز، وافتح NCK/MRT."),
        "hint": "",
        "fail": ("الجهاز ده مش بيقبل الدخول لـEDL من ADB — محتاج test points "
                 "أو أداة متخصصة."),
    },
}

# درايفر EDL على ويندوز: Qualcomm VID 0x05C6 / PID 0x9008
EDL_VID = 0x05C6
EDL_PID = 0x9008
# بورت MTK: MediaTek VID 0x0E8D (Preloader / BROM / VCOM)
MTK_VID = 0x0E8D


def edl_driver_state(devices: list[dict]) -> dict:
    """هل درايفر 9008 ظاهر في أجهزة ويندوز؟"""
    for device in devices or []:
        if device.get("vid") == EDL_VID and device.get("pid") == EDL_PID:
            return {"present": True, "device": device}
    return {"present": False, "device": {}}


def mtk_port_state(devices: list[dict]) -> dict:
    """هل في بورت MTK ظاهر (Preloader/BROM/VCOM)؟"""
    for device in devices or []:
        if device.get("vid") == MTK_VID:
            return {"present": True, "device": device}
    return {"present": False, "device": {}}

# كلمات ممنوعة تمامًا في أوامر القسم ده — إعادة تشغيل بس
# ملاحظة (v0.35.4): وضع «BROM/Preloader — MTK» اتشال من هنا. كان بيبعت `adb reboot edl`
# وده على أجهزة MTK مجرد reboot (مش دخول BROM)، وعلى جهاز في boot loop بيقفل نافذة الـpreloader.
# الدخول الحقيقي لـBROM يدوي (زرار صوت + كابل) أو باختصار test point، والقراءة نفسها
# (mtkclient) هي اللي بتستنى البورت.
FORBIDDEN = ("flash", "erase", "wipe", "format", "unlock", "sideload", "update", "set-active")


def valid_mode(mode: str) -> bool:
    return mode in MODES


def mode_label(mode: str) -> str:
    return MODES.get(mode, {}).get("label", "")


def mode_command(mode: str) -> tuple:
    """أمر إعادة التشغيل للوضع المطلوب — arguments لـadb، من غير كلمة adb."""
    if mode not in MODES:
        raise ValueError(f"وضع غير معروف: {mode}")
    args = MODES[mode]["args"]
    if not args or args[0] != "reboot":
        raise ValueError("القسم ده إعادة تشغيل بس")
    joined = " ".join(args).lower()
    for word in FORBIDDEN:
        if word in joined:
            raise ValueError(f"أمر ممنوع في القسم ده: {word}")
    return args


def after_message(mode: str) -> str:
    return MODES.get(mode, {}).get("after", "")


def hint(mode: str) -> str:
    return MODES.get(mode, {}).get("hint", "")


def steps(mode: str) -> list:
    return list(MODES.get(mode, {}).get("steps", []))


def limits(mode: str) -> str:
    return MODES.get(mode, {}).get("limits", "")


def fail_message(mode: str) -> str:
    """رسالة خاصة بالفشل لو للوضع سبب معروف."""
    return MODES.get(mode, {}).get("fail", "")


def payload() -> list[dict]:
    """قايمة الأوضاع للواجهة."""
    return [{"mode": mode, "label": info["label"],
             "cmd": "adb " + " ".join(info["args"]),
             "after": info["after"], "hint": info["hint"],
             "steps": list(info.get("steps", [])),
             "limits": info.get("limits", "")}
            for mode, info in MODES.items()]
