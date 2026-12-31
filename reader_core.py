"""Read-only device reader core prototype.

No device access here: parsers + command allowlist + Arabic report.
Only explicitly listed read commands can be constructed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Exact argv templates. No free-form shell, no reboot/flash/erase/install/delete.
# سكريبت قراءة واحد: علامات ثابتة بين الأقسام عشان نفك المخرجات بسهولة.
# قراءة بس — مفيش أي أمر بيكتب على الجهاز.
# العلامات بين علامتي تنصيص: في sh علامة # بتبدأ تعليق، فـ`echo ###PROPS` بيطبع
# سطر فاضي والأمر المجمّع كله بيرجع من غير أي قسم — ده اللي كان بيخلي القراءة تفشل.
INFO_SCRIPT = (
    "echo '###PROPS'; getprop; "
    "echo '###BATTERY'; dumpsys battery; "
    "echo '###DF'; df /data; "
    "echo '###MEM'; cat /proc/meminfo; "
    "echo '###AID'; settings get secure android_id; "
    "echo '###SYS'; "
    "for f in cycle_count charge_full_design charge_full charge_counter; do "
    "echo \"$f=$(cat /sys/class/power_supply/battery/$f 2>/dev/null)\"; done"
)

ALLOWED_COMMANDS: dict[str, tuple[str, ...]] = {
    "adb_version": ("adb", "version"),
    "adb_start": ("adb", "start-server"),
    "adb_kill": ("adb", "kill-server"),  # سيرفر adb المحلي بس — مش بيلمس الموبايل
    "adb_devices": ("adb", "devices", "-l"),
    "adb_info": ("adb", "shell", INFO_SCRIPT),
    "adb_getprop": ("adb", "shell", "getprop"),
    "adb_battery": ("adb", "shell", "dumpsys", "battery"),
    "adb_storage": ("adb", "shell", "df", "/data"),
    "fastboot_devices": ("fastboot", "devices"),
    "fastboot_getvar_all": ("fastboot", "getvar", "all"),
    # آيفون: أوامر ثابتة، قيمة واحدة في كل مرة. مش بنقرا الجهاز كله لأن
    # القراءة الكاملة بتطلّع IMEI ورقم تليفون صاحب الجهاز.
    "ios_devices": ("idevice_id", "-l"),
    "ios_product": ("ideviceinfo", "-k", "ProductType"),
    "ios_version": ("ideviceinfo", "-k", "ProductVersion"),
    "ios_build": ("ideviceinfo", "-k", "BuildVersion"),
    "ios_name": ("ideviceinfo", "-k", "DeviceName"),
    "ios_serial": ("ideviceinfo", "-k", "SerialNumber"),
    "ios_activation": ("ideviceinfo", "-k", "ActivationState"),
    "ios_battery": ("ideviceinfo", "-q", "com.apple.mobile.battery"),
    "ios_disk": ("ideviceinfo", "-q", "com.apple.disk_usage"),
}

# Mi Assistant protocol queries documented by open projects. Read queries only;
# deliberately excludes sideload/flash, format/wipe, reboot and server validation.
MIASSISTANT_READ_QUERIES = (
    "getdevice:", "getversion:", "getcodebase:", "getbranch:",
    "getlanguage:", "getregion:", "getromzone:",
    # getsn: intentionally excluded by default for privacy.
)

SENSITIVE_KEYS = {"serialno", "serial", "imei", "meid", "sn", "ro.serialno"}


def command(name: str) -> tuple[str, ...]:
    try:
        return ALLOWED_COMMANDS[name]
    except KeyError as exc:
        raise ValueError(f"command not in read-only allowlist: {name}") from exc


def redact(key: str, value: str) -> str:
    if key.lower() in SENSITIVE_KEYS and len(value) > 4:
        return value[:2] + "…" + value[-2:]
    return value


def parse_getprop(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"\[(.+?)\]: \[(.*)\]", line.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def parse_battery(text: str) -> dict[str, str]:
    wanted = {"level", "status", "health", "temperature", "voltage", "technology"}
    out: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            k, v = [p.strip() for p in line.split(":", 1)]
            if k in wanted:
                out[k] = v
    return out


def parse_fastboot(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("(bootloader)"):
            line = line[len("(bootloader)"):].strip()
        if ":" in line and "total time" not in line.lower():
            # partition-size:boot: 0x.. — اسم المتغير نفسه فيه ":"
            parts = line.rsplit(":", 1) if line.startswith("partition-") else line.split(":", 1)
            k, v = [p.strip() for p in parts]
            if k and k != "all":
                out[k] = v
    return out


def parse_miassistant(pairs: dict[str, str]) -> dict[str, str]:
    """Normalize answers to the read queries above."""
    mapping = {
        "getdevice:": "codename", "getversion:": "version",
        "getcodebase:": "codebase", "getbranch:": "branch",
        "getlanguage:": "language", "getregion:": "region",
        "getromzone:": "romzone",
    }
    return {mapping[k]: v.strip() for k, v in pairs.items() if k in mapping}


@dataclass
class DeviceReport:
    mode: str
    identity: dict[str, str] = field(default_factory=dict)
    system: dict[str, str] = field(default_factory=dict)
    battery: dict[str, str] = field(default_factory=dict)
    security: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def arabic_markdown(self) -> str:
        sections = [
            ("الهوية", self.identity), ("النظام", self.system),
            ("البطارية", self.battery), ("الحماية", self.security),
        ]
        lines = [f"# تقرير قراءة جهاز — الوضع: {self.mode}", "",
                 "> قراءة فقط: لم يتم تعديل أو مسح أو تفليش أي شيء.", ""]
        for title, data in sections:
            lines.append(f"## {title}")
            if data:
                lines += [f"- **{k}:** {redact(k, v)}" for k, v in data.items()]
            else:
                lines.append("- غير متاح في هذا الوضع")
            lines.append("")
        if self.notes:
            lines.append("## ملاحظات")
            lines += [f"- {n}" for n in self.notes]
        return "\n".join(lines)


def report_from_adb(getprop_text: str, battery_text: str) -> DeviceReport:
    p = parse_getprop(getprop_text)
    return DeviceReport(
        mode="ADB",
        identity={
            "الشركة": p.get("ro.product.manufacturer", ""),
            "الموديل": p.get("ro.product.model", ""),
            "الكودنيم": p.get("ro.product.device", ""),
            "serialno": p.get("ro.serialno", ""),
        },
        system={
            "أندرويد": p.get("ro.build.version.release", ""),
            "البناء": p.get("ro.build.display.id", ""),
            "تصحيح الأمان": p.get("ro.build.version.security_patch", ""),
            "المنطقة/الروم": p.get("ro.product.locale", ""),
        },
        battery=parse_battery(battery_text),
        security={"حالة التحقق": p.get("ro.boot.verifiedbootstate", "غير معلنة")},
        notes=["IMEI لا يُقرأ افتراضيًا، والسيريال مخفي جزئيًا في التقرير."],
    )


def report_from_fastboot(text: str) -> DeviceReport:
    v = parse_fastboot(text)
    partitions = {k: val for k, val in v.items() if k.startswith("partition-size:")}
    return DeviceReport(
        mode="Fastboot",
        identity={"الكودنيم": v.get("product", ""), "serialno": v.get("serialno", "")},
        system={"إصدار البوتلودر": v.get("version-bootloader", ""),
                "الخانة الحالية": v.get("current-slot", ""),
                "عدد الأقسام المقروءة": str(len(partitions))},
        security={"البوتلودر مفتوح": v.get("unlocked", "غير معلن"),
                  "secure": v.get("secure", "غير معلن"),
                  "anti-rollback": v.get("anti", v.get("anti-rollback-version", "غير معلن"))},
        notes=["المتغيرات تختلف حسب الموديل؛ غياب متغير لا يعني عطلًا."],
    )


def report_from_miassistant(pairs: dict[str, str]) -> DeviceReport:
    v = parse_miassistant(pairs)
    return DeviceReport(
        mode="Mi Assistant",
        identity={"الكودنيم": v.get("codename", "")},
        system={"الإصدار": v.get("version", ""), "الفرع": v.get("branch", ""),
                "المنطقة": v.get("region", ""), "منطقة الروم": v.get("romzone", ""),
                "اللغة": v.get("language", "")},
        notes=["لم يُطلب السيريال، ولم يتم الاتصال بسيرفر شاومي أو التحقق من روم."],
    )
