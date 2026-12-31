"""قراءة واحدة لكل بيانات الجهاز + تجهيز كروت الواجهة.

الفكرة: الفني عايز دوسة واحدة تطلع كل حاجة. هنا بنفك مخرجات سكريبت القراءة الواحد
(reader_core.INFO_SCRIPT) ونحوّلها كروت جاهزة للعرض بالعربي.

قراءة بس: كل الأوامر من القائمة البيضاء، مفيش أي أمر بيكتب على الجهاز.
"""
from __future__ import annotations

import re

from reader_core import parse_fastboot, redact

SECTION_MARKERS = ("###PROPS", "###BATTERY", "###DF", "###MEM", "###AID", "###SYS")

BRAND_SECTIONS = {
    "samsung": "sec-samsung",
    "xiaomi": "sec-xiaomi",
    "redmi": "sec-xiaomi",
    "poco": "sec-xiaomi",
    "apple": "sec-iphone",
    "iphone": "sec-iphone",
}


def split_sections(text: str) -> dict:
    """يقسّم مخرجات السكريبت بالأقسام (###PROPS ... إلخ)."""
    out = {}
    current = None
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped in SECTION_MARKERS:
            current = stripped.lstrip("#")
            out[current] = []
            continue
        if current:
            out[current].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def parse_props(text: str) -> dict:
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"\[(.+?)\]: \[(.*)\]", line.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def parse_battery(text: str) -> dict:
    wanted = {"level", "scale", "status", "health", "temperature", "voltage", "technology"}
    out = {}
    for line in (text or "").splitlines():
        if ":" in line:
            key, value = [p.strip() for p in line.split(":", 1)]
            if key in wanted:
                out[key] = value
    return out


def parse_df(text: str) -> dict:
    for line in (text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4 and parts[-1] == "/data":
            return {"size": parts[1], "used": parts[2], "free": parts[3]}
    return {}


def parse_mem(text: str) -> dict:
    for line in (text or "").splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return {"total_kb": int(parts[1])}
    return {}


def human_size(value: str) -> str:
    """1.2G أو 34100000 (كيلوبايت من df) → نص مقروء بالعربي."""
    text = str(value or "").strip()
    if text.isdigit():  # df بيدي 1K-blocks
        gb = int(text) / 1024 / 1024
        return f"{gb:.1f} جيجا" if gb >= 1 else f"{int(text) / 1024:.0f} ميجا"
    m = re.fullmatch(r"([\d.]+)([KMGT])", text, re.I)
    if not m:
        return text
    unit = {"K": "كيلو", "M": "ميجا", "G": "جيجا", "T": "تيرا"}[m.group(2).upper()]
    return f"{m.group(1)} {unit}"


def battery_status(value: str) -> str:
    return {"1": "غير معروفة", "2": "بتشحن", "3": "بتفرغ", "4": "مش بتشحن", "5": "ممتلئة"}.get(value, value or "")


def battery_health(value: str) -> str:
    return {"1": "غير معروفة", "2": "جيدة", "3": "ضعيفة", "4": "تالفة", "5": "تحتاج تغيير",
            "6": "مشكلة حرارة", "7": "مشكلة جهد"}.get(value, value or "")


def battery_temp(value: str) -> str:
    try:
        return f"{int(value) / 10:.1f}°C"
    except (TypeError, ValueError):
        return ""


def root_hint(props: dict) -> str:
    """استدلال مش تأكيد: نوع البناء + حالة التحقق."""
    build_type = props.get("ro.build.type", "")
    verified = props.get("ro.boot.verifiedbootstate", "")
    debuggable = props.get("ro.debuggable", "")
    if build_type in ("userdebug", "eng") or debuggable == "1" or verified == "orange":
        return "ممكن يكون معدّل"
    return "مفيش علامات"


def parse_info(text: str) -> dict:
    """كل بيانات القراءة الواحدة في قاموس واحد."""
    parts = split_sections(text)
    props = parse_props(parts.get("PROPS", ""))
    return {
        "props": props,
        "battery": parse_battery(parts.get("BATTERY", "")),
        "df": parse_df(parts.get("DF", "")),
        "mem": parse_mem(parts.get("MEM", "")),
        "android_id": (parts.get("AID", "").strip().splitlines() or [""])[0].strip(),
        "sysbatt": parse_sysbatt(parts.get("SYS", "")),
    }


def parse_sysbatt(text: str) -> dict:
    """قسم SYS: أسطر `key=value` من /sys/class/power_supply/battery.

    ملف مش موجود = قيمة فاضية (مش صفر) — عشان نفرّق بين «مش متاح» و«صفر».
    """
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key:
            out[key] = value
    return out


def _num(value):
    try:
        text = str(value or "").strip()
        if not text:
            return None
        return int(float(text))
    except (TypeError, ValueError):
        return None


def battery_health_detail(info: dict) -> dict:
    """صحة البطارية: عدد الدورات والسعة الحقيقية مقابل المصممة.

    المصادر بالترتيب: /sys (الأدق) ← حقول سامسونج في dumpsys battery.
    اللي مش متاح بيرجع None مع سبب عربي — مفيش صفر مزيف.
    """
    sysb = info.get("sysbatt") or {}
    bat = info.get("battery") or {}
    cycles = _num(sysb.get("cycle_count"))
    design_ua = _num(sysb.get("charge_full_design"))
    full_ua = _num(sysb.get("charge_full"))
    source = "sysfs" if cycles is not None else ""
    note = ""

    # سامسونج: dumpsys battery فيه mSavedBatteryUsage (١٠٠ لكل دورة) و mSavedBatteryAsoc
    usage = _num(bat.get("mSavedBatteryUsage"))
    asoc = _num(bat.get("mSavedBatteryAsoc"))
    if cycles is None and usage:
        cycles = round(usage / 100)
        source = "samsung"
        note = "عدد الدورات تقريبي — سامسونج بيعدّ ١٠٠ لكل دورة كاملة."
    design_mah = round(design_ua / 1000) if design_ua else None
    full_mah = round(full_ua / 1000) if full_ua else None
    health_pct = None
    if design_mah and full_mah:
        health_pct = round(full_mah * 100 / design_mah)
    elif asoc:
        health_pct = asoc
        note = note or "النسبة من حقل سامسونج (mSavedBatteryAsoc)."
    missing = []
    if cycles is None:
        missing.append("عدد الدورات")
    if not design_mah or not full_mah:
        missing.append("السعة الحقيقية/المصممة")
    return {"cycles": cycles, "design_mah": design_mah, "full_mah": full_mah,
            "health_pct": health_pct, "source": source, "note": note,
            "missing": missing}


def knox_state(props: dict) -> dict:
    """Knox: Warranty Void 0x0/0x1 + هل Knox اتفتح."""
    props = props or {}
    raw = (props.get("ro.boot.warranty_bit") or props.get("ro.warranty_bit") or "").strip()
    if raw in ("0", "1"):
        return {"known": True, "raw": raw, "void": "0x" + raw,
                "tripped": raw == "1",
                "text": "متفكّ · 0x1" if raw == "1" else "سليم · 0x0"}
    return {"known": False, "raw": raw, "void": "", "tripped": None,
            "text": "مش معلن على الجهاز"}


def bootloader_state(props: dict) -> dict:
    """حالة البوت لودر من خصائص الجهاز."""
    props = props or {}
    locked = (props.get("ro.boot.flash.locked") or "").strip()
    verified = (props.get("ro.boot.verifiedbootstate") or "").strip().lower()
    if locked == "1":
        return {"locked": True, "verified": verified, "text": "مقفول"}
    if locked == "0":
        return {"locked": False, "verified": verified, "text": "مفتوح"}
    if verified == "green":
        return {"locked": True, "verified": verified, "text": "مقفول (verified boot: green)"}
    if verified in ("orange", "yellow"):
        return {"locked": False, "verified": verified,
                "text": "مفتوح (verified boot: " + verified + ")"}
    if verified == "red":
        return {"locked": False, "verified": verified, "text": "مفتوح/معدّل (verified boot: red)"}
    return {"locked": None, "verified": verified, "text": "مش معلن على الجهاز ده"}


MTK_KEYS = ("ro.hardware", "ro.board.platform", "ro.product.board")
QCOM_PREFIXES = ("msm", "mdm", "sdm", "sm", "qcom", "kona", "lahaina", "waipio",
                 "taro", "kalama", "pineapple", "bengal", "holi", "blair", "cape")

# الحالات اللي مش بتتحل بالـADB — بتتوجه لأداة NCK (أداة الفني المدفوعة) مش بنعملها هنا
NCK_CASES = "FRP / فك شبكة / إيمي / تفليش كامل / BROM-preloader"
NCK_LINE = f"الحالات دي محتاجة NCK: {NCK_CASES} — الأداة دي بتشخّص وتنضّف بالـADB بس."

REPAIR_PATHS = {
    "MTK": ("NCK Box (MTK) — BROM/preloader + scatter",
            "الحالات اللي مش بالـADB محتاجة NCK. الملف لازم يكون رسمي لنفس الموديل، والفلاش بتأكيد صريح."),
    "Qualcomm": ("EDL — وضع 9008 بـfirehose/prog_emmc_ufs (مش شغل الأداة دي)",
                 "الحالات اللي مش بالـADB محتاجة NCK أو أداة EDL. الملف لازم يكون رسمي لنفس الموديل، والفلاش بتأكيد صريح."),
    "Exynos": ("وضع Download (Odin/Heimdall) — سامسونج",
               "الملف لازم يكون رسمي لنفس الموديل والـCSC، والفلاش بعد تأكيد صريح."),
    "": ("مش معروف من الخصائص — جرّب تقراها من وضع Download/Fastboot",
         "من غير شيب معروف مفيش مسار آمن للفلاش."),
}


def chipset(props: dict) -> dict:
    """يحدد الشيب من خصائص الجهاز نفسها: MTK ولا Qualcomm ولا تاني."""
    props = props or {}
    evidence = []
    mtk = False
    qcom = False
    exynos = False

    mtk_release = str(props.get("ro.mediatek.version.release", "")).strip()
    if mtk_release:
        mtk = True
        evidence.append(f"ro.mediatek.version.release={mtk_release}")

    for key in MTK_KEYS:
        value = str(props.get(key, "")).strip().lower()
        if not value:
            continue
        if (value.startswith("mt") and len(value) > 2 and value[2].isdigit()) or \
                value in ("mtk", "mediatek") or "mediatek" in value or "mtk" in value:
            mtk = True
            evidence.append(f"{key}={value}")
        elif any(value.startswith(pref) for pref in QCOM_PREFIXES) or \
                "qualcomm" in value or "qcom" in value:
            qcom = True
            evidence.append(f"{key}={value}")
        elif "exynos" in value or "universal" in value:
            exynos = True
            evidence.append(f"{key}={value}")

    if mtk:
        vendor = "MTK"
    elif qcom:
        vendor = "Qualcomm"
    elif exynos:
        vendor = "Exynos"
    else:
        vendor = ""
    path, note = REPAIR_PATHS.get(vendor, REPAIR_PATHS[""])
    return {
        "vendor": vendor or "مش معروف",
        "code": vendor,
        "platform": str(props.get("ro.board.platform", "")).strip(),
        "hardware": str(props.get("ro.hardware", "")).strip(),
        "board": str(props.get("ro.product.board", "")).strip(),
        "evidence": evidence,
        "path": path,
        "note": note,
    }


def row(label: str, value, ltr: bool = False) -> dict:
    return {"k": label, "v": "" if value is None else str(value), "ltr": bool(ltr)}


def cards_from_info(info: dict) -> list[dict]:
    """كروت الواجهة: هوية / نظام / حماية / بطارية وحرارة / تخزين ورام / شبكة."""
    p = info.get("props") or {}
    bat = info.get("battery") or {}
    df = info.get("df") or {}
    mem = info.get("mem") or {}
    serial = p.get("ro.serialno", "")
    market = p.get("ro.product.marketname", "")
    if market.strip().lower() == p.get("ro.product.model", "").strip().lower():
        market = ""  # مش مفيد يتكرر زي الموديل

    chip = chipset(p)
    identity = [
        row("الموديل", p.get("ro.product.model", ""), ltr=True),
        row("الشيب", chip["vendor"] + (f" — {chip['platform']}" if chip["platform"] else "")),
        row("مسار الريبير", chip["path"]),
        row("مش بالـADB", NCK_LINE),
        row("الاسم التسويقي", market),
        row("الكودنيم", p.get("ro.product.device", ""), ltr=True),
        row("الشركة", p.get("ro.product.manufacturer", "")),
        row("السيريال", redact("serial", serial) if serial else ""),
    ]
    system = [
        row("أندرويد", (p.get("ro.build.version.release", "") +
                        (f" (API {p.get('ro.build.version.sdk')})" if p.get("ro.build.version.sdk") else ""))),
        row("البناء", p.get("ro.build.display.id", ""), ltr=True),
        row("PDA", p.get("ro.build.PDA", "") or p.get("ro.build.version.incremental", ""), ltr=True),
        row("CSC / المنطقة", " — ".join(x for x in (p.get("ro.csc.sales_code", ""),
                                                    p.get("ro.csc.country_code", "")) if x), ltr=True),
        row("تصحيح الأمان", p.get("ro.build.version.security_patch", ""), ltr=True),
        row("اللغة", p.get("persist.sys.locale", "") or p.get("ro.product.locale", ""), ltr=True),
    ]
    verified = p.get("ro.boot.verifiedbootstate", "")
    boot = bootloader_state(p)
    knox = knox_state(p)
    security = [
        row("البوت لودر", boot["text"]),
        row("verified boot", {"green": "green — أصلي", "orange": "orange — معدّل",
                              "yellow": "yellow — مفتاح مخصص", "red": "red — معدّل"}.get(
                                  verified.lower(), verified or "")),
        row("Warranty Void (Knox)", knox["text"]),
        row("حالة Knox", ("متفعّل — الجهاز اتفك قبل كده" if knox["tripped"]
                          else ("سليم — ما اتفكش" if knox["tripped"] is False else ""))),
        row("الروت", root_hint(p)),
        row("ARB", "مش متاح من adb — بيظهر في وضع Download"),
    ]
    health = battery_health_detail(info)
    battery = [
        row("النسبة", f"{bat.get('level', '')}%" if bat.get("level") else ""),
        row("الحالة", battery_status(bat.get("status", ""))),
        row("الصحة", battery_health(bat.get("health", ""))),
        row("عدد الدورات", (str(health["cycles"]) + " دورة") if health["cycles"] is not None
            else "مش متاح من الجهاز ده (مفيش cycle_count)"),
        row("السعة الحقيقية", (f"{health['full_mah']} mAh") if health["full_mah"] else ""),
        row("السعة المصممة", (f"{health['design_mah']} mAh") if health["design_mah"] else ""),
        row("صحة البطارية", (f"{health['health_pct']}%") if health["health_pct"] else ""),
        row("ملاحظة الصحة", health.get("note", "")),
        row("الحرارة", battery_temp(bat.get("temperature", ""))),
        row("الجهد", f"{int(bat['voltage']) / 1000:.2f}V" if str(bat.get("voltage", "")).isdigit() else ""),
        row("التقنية", bat.get("technology", "")),
    ]
    storage = [
        row("فاضي في /data", human_size(df.get("free", ""))),
        row("المستخدم من /data", human_size(df.get("used", ""))),
        row("حجم /data", human_size(df.get("size", ""))),
        row("الرام", f"{round(mem['total_kb'] / 1024 / 1024, 1)} جيجا" if mem.get("total_kb") else ""),
    ]
    network = [
        row("الشريحة", p.get("gsm.sim.operator.alpha", "")),
        row("المشغّل", p.get("gsm.operator.alpha", "")),
        row("نوع الشبكة", p.get("gsm.network.type", "")),
        row("IMEI", "مش بيتقري على adb في معظم الأجهزة الحديثة"),
    ]
    cards = [
        {"key": "identity", "title": "الهوية", "rows": identity},
        {"key": "system", "title": "النظام", "rows": system},
        {"key": "security", "title": "الحماية", "rows": security},
        {"key": "battery", "title": "البطارية والحرارة", "rows": battery},
        {"key": "storage", "title": "التخزين والرام", "rows": storage},
        {"key": "network", "title": "الشبكة والشريحة", "rows": network},
    ]
    for card in cards:
        card["rows"] = [r for r in card["rows"] if (r.get("v") or "").strip()]
    return [c for c in cards if c["rows"]]


def mtp_cards(mtp: dict) -> list[dict]:
    """كروت الوضع السطحي (MTP): اللي بينفع + اللي مش متاح بالاسم.

    ممنوع نسيب حقول فاضية من غير تفسير: كل حاجة مش متاحة بتتكتب «مش متاح في الوضع ده».
    """
    device = (mtp.get("devices") or [{}])[0] if isinstance(mtp, dict) else {}
    capacity = device.get("capacity", "")
    free = device.get("free", "")
    identity = [
        row("الموديل", device.get("model", ""), ltr=True),
        row("الشركة", device.get("vendor", "")),
        row("الاسم عند ويندوز", device.get("name", "")),
        row("السيريال", device.get("serial", ""), ltr=True),
        row("الوضع", "MTP — نقل الملفات"),
        row("مصدر القراءة", "MTP (قراءة سطحية — مش ADB)"),
    ]
    storage = [
        row("المساحة", mtp_read_human(capacity)),
        row("الفاضي", mtp_read_human(free)),
    ]
    limits = [
        row("مش متاح في الوضع ده", MTP_MISSING),
        row("عشان تقراها", "فعّل «تصحيح USB» من خيارات المطوّر ووافق على Allow USB debugging، وبعدها اقرا تاني."),
    ]
    cards = [
        {"key": "identity", "title": "الهوية (MTP)", "rows": identity},
        {"key": "storage", "title": "التخزين (MTP)", "rows": storage},
        {"key": "limits", "title": "حدود القراءة السطحية", "rows": limits},
    ]
    for card in cards:
        card["rows"] = [r for r in card["rows"] if (r.get("v") or "").strip()]
    return [c for c in cards if c["rows"]]


def mtp_read_human(value) -> str:
    """حجم مقروء — من غير استيراد دورة (mtp_read بيستوردنا)."""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return ""
    if number <= 0:
        return ""
    units = ("بايت", "كيلو", "ميجا", "جيجا", "تيرا")
    index = 0
    while number >= 1024 and index < len(units) - 1:
        number /= 1024
        index += 1
    return ("%.1f" % number).rstrip("0").rstrip(".") + " " + units[index]


MTP_MISSING = ("إصدار أندرويد والبناء، البطارية وصحتها، نوكس والبوت لودر، "
               "الحسابات وحالة FRP، وقايمة التطبيقات")


def cards_from_fastboot(text: str) -> list[dict]:
    """كروت لما الجهاز في وضع Fastboot (بيانات أقل من adb)."""
    v = parse_fastboot(text or "")
    serial = v.get("serialno", "")
    return [
        {"key": "identity", "title": "الهوية", "rows": [
            row("الكودنيم", v.get("product", ""), ltr=True),
            row("السيريال", redact("serial", serial) if serial else ""),
            row("الوضع", "Fastboot"),
        ]},
        {"key": "system", "title": "النظام", "rows": [
            row("إصدار البوتلودر", v.get("version-bootloader", ""), ltr=True),
            row("الخانة الحالية", v.get("current-slot", ""), ltr=True),
            row("ملاحظة", "في وضع Fastboot مفيش أندرويد ولا بطارية ولا تخزين — دي بيانات البوتلودر بس."),
        ]},
        {"key": "security", "title": "الحماية", "rows": [
            row("البوتلودر مفتوح", {"yes": "مفتوح", "no": "مقفول"}.get(v.get("unlocked", ""),
                                                                     v.get("unlocked", "غير معلن"))),
            row("secure", v.get("secure", "غير معلن")),
            row("anti-rollback", v.get("anti", v.get("anti-rollback-version", "غير معلن")), ltr=True),
        ]},
    ]


def usb_cards(usb: dict) -> list[dict]:
    """كروت مختصرة لما مفيش adb: اللي ويندوز شايفه."""
    devices = (usb or {}).get("devices") or []
    rows = []
    for d in devices[:4]:
        rows.append(row(d.get("name") or "جهاز بدون اسم",
                        f"{d.get('vendor') or 'شركة غير معروفة'} · VID {d.get('vid', 0):04X} · "
                        f"PID {d.get('pid', 0):04X}" +
                        (f" · سيريال {d['serial_masked']}" if d.get("serial_masked") else "")))
    if not rows:
        rows = [row("النتيجة", (usb or {}).get("error") or "مفيش أجهزة موبايل معروفة متوصلة")]
    return [{"key": "usb", "title": "بيانات من غير ADB (ويندوز)", "rows": rows,
             "note": (usb or {}).get("note", "")}]


def parse_kv(text: str) -> dict:
    """أسطر «Key: Value» زي مخرجات ideviceinfo."""
    out = {}
    for line in (text or "").splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            out[key.strip()] = value.strip()
    return out


def human_bytes(value) -> str:
    """64000000000 بايت → 59.6 جيجا."""
    try:
        num = float(str(value).strip())
    except (TypeError, ValueError):
        return ""
    gb = num / 1024 ** 3
    return f"{gb:.1f} جيجا" if gb >= 1 else f"{num / 1024 ** 2:.0f} ميجا"


def activation_label(value: str) -> str:
    return {"activated": "متفعّل", "unactivated": "مش متفعّل",
            "factoryactivated": "متفعّل من المصنع"}.get((value or "").strip().lower(), value or "")


def cards_from_ios(info: dict) -> list[dict]:
    """كروت الآيفون من قيم ideviceinfo المحددة بس (بدون IMEI ولا UDID)."""
    v = info or {}
    serial = (v.get("SerialNumber") or "").strip()
    battery = v.get("battery") or {}
    disk = v.get("disk") or {}
    identity = [
        row("الموديل", v.get("ProductType", ""), ltr=True),
        row("اسم الجهاز", v.get("DeviceName", "")),
        row("السيريال", redact("serial", serial) if serial else "", ltr=True),
        row("IMEI / UDID", "مش بيتقروا — البرنامج بيقرا قيم محددة بس"),
    ]
    system = [
        row("إصدار iOS", v.get("ProductVersion", ""), ltr=True),
        row("البناء", v.get("BuildVersion", ""), ltr=True),
    ]
    security = [
        row("التنشيط", activation_label(v.get("ActivationState", ""))),
        row("حالة الاتصال", "متوصل ومقبول على الكمبيوتر (Trust)"),
    ]
    battery_card = [
        row("النسبة", f"{battery['BatteryCurrentCapacity']}%" if battery.get("BatteryCurrentCapacity") else ""),
        row("بيشحن", {"true": "أيوه", "false": "لأ"}.get(
            str(battery.get("BatteryIsCharging", "")).lower(), "")),
    ]
    storage = [
        row("المتاح", human_bytes(disk.get("TotalDataAvailable"))),
        row("المساحة كلها", human_bytes(disk.get("TotalDiskCapacity") or disk.get("TotalDataCapacity"))),
    ]
    cards = [
        {"key": "identity", "title": "الهوية", "rows": identity},
        {"key": "system", "title": "النظام", "rows": system},
        {"key": "security", "title": "التنشيط", "rows": security},
        {"key": "battery", "title": "البطارية", "rows": battery_card},
        {"key": "storage", "title": "التخزين", "rows": storage},
    ]
    for card in cards:
        card["rows"] = [r for r in card["rows"] if (r.get("v") or "").strip()]
    return [c for c in cards if c["rows"]]


def section_for(brand: str) -> str:
    return BRAND_SECTIONS.get(str(brand or "").strip().lower(), "")
