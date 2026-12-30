"""كاشف الإعلانات المزعجة: تطبيقات المستخدم اللي بتظهر فوق التطبيقات أو بتقرا الإشعارات.

القواعد:
- تطبيقات المستخدم بس (`pm list packages -3`). تطبيقات النظام مش داخلة هنا خالص.
- قراءة الأول، وبعدين المستخدم بيقرر: تعطيل (`pm disable-user`) أو حذف (`pm uninstall --user 0`).
- اسم الحزمة بيتحقق منه (حروف/أرقام/نقطة) ولازم يكون من القايمة اللي اتقرت فعلًا — مفيش أوامر من الصفحة.
- كل عملية بتتسجل في سجل الأدلة: إيه اللي اتعمل، على أنهي حزمة، نجح ولا لأ.
"""
from __future__ import annotations

import re
from datetime import datetime

PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")

# متاجر معروفة: اللي جاي منها مش «من بره المتجر»
KNOWN_STORES = (
    "com.android.vending",              # Google Play
    "com.samsung.android.galaxyapps",   # Galaxy Store
    "com.sec.android.app.samsungapps",  # Galaxy Store (قديم)
    "com.huawei.appmarket",
    "com.xiaomi.market",
    "com.amazon.venezia",
    "com.google.android.packageinstaller",  # تثبيت يدوي من الملفات
    "com.android.packageinstaller",
)

# تطبيقات معروفة بالاسم — لو واحد منها اتعلّم «مشبوه» يبقى ده فشل عندنا مش إشارة.
# (اسم الحزمة نفسه مش ممكن يتزوّر: مش ممكن تسطّب تطبيق تاني بنفس الـpackage id)
KNOWN_SAFE = (
    "com.facebook.katana", "com.facebook.orca", "com.facebook.lite", "com.facebook.mlite",
    "com.whatsapp", "com.whatsapp.w4b",
    "com.google.android.youtube", "com.android.chrome", "com.google.android.gm",
    "com.google.android.apps.maps", "com.google.android.apps.photos",
    "com.google.android.apps.youtube.music", "com.google.android.googlequicksearchbox",
    "com.instagram.android", "com.spotify.music", "com.netflix.mediaclient",
    "com.telegram.messenger", "org.telegram.messenger", "com.snapchat.android",
    "com.tiktok.musically", "com.zhiliaoapp.musically",
    "com.samsung.android.messaging", "com.samsung.android.dialer",
    "com.microsoft.office.outlook", "com.viber.voip", "com.imo.android.imoim",
)

# حزم نظام معروفة بنشاط إعلانات — بنحذر منها بس، مش بنلمسها
SYSTEM_PREFIXES = ("com.android.", "com.google.android.", "com.samsung.android.",
                   "com.sec.android.", "com.miui.", "android")

# الأوامر المسموحة (قوالب ثابتة + اسم حزمة متحقق منه)
# ملاحظة مهمة: كل الأوامر هنا arguments لـadb نفسه — من غير كلمة "adb" في الأول.
# مسار adb المطلق بيتحط قبلها مرة واحدة بس وقت التنفيذ (app._ads_run).
_READ_COMMANDS = {
    "pm_list_third": ("shell", "pm", "list", "packages", "-3", "-f"),
    "pm_installers": ("shell", "pm", "list", "packages", "-3", "-i"),
    # التطبيقات المعطّلة: query-activities مابيشوفهاش، فمينفعش نحكم على أيقونتها
    "pm_list_disabled": ("shell", "pm", "list", "packages", "-3", "-d"),
    "launcher_activities": ("shell", "cmd", "package", "query-activities",
                            "--brief", "-a", "android.intent.action.MAIN",
                            "-c", "android.intent.category.LAUNCHER", "--user", "0"),
    # نفس السؤال بشكل تاني — بيشتغل على أندرويد ١٠/١١ اللي --brief بيرجع فيه فاضي
    "launcher_activities_alt": ("shell", "cmd", "package", "query-activities",
                                "-a", "android.intent.action.MAIN",
                                "-c", "android.intent.category.LAUNCHER", "--user", "0"),
    # نسخة pm — ساعات دي اللي بترجّع تطبيقات المستخدم على أجهزة سامسونج
    "pm_query_activities": ("shell", "pm", "query-activities",
                            "-a", "android.intent.action.MAIN",
                            "-c", "android.intent.category.LAUNCHER", "--user", "0"),
    # الطريقة البطيئة المضمونة: سؤال لكل حزمة لوحدها
    "resolve_activity_prefix": ("shell", "cmd", "package", "resolve-activity", "--brief",
                                "--user", "0", "-a", "android.intent.action.MAIN",
                                "-c", "android.intent.category.LAUNCHER"),
    # لوب ثابت على تطبيقات المستخدم: حالة «الظهور فوق التطبيقات» لكل حزمة
    "appops_overlay": (
        "shell",
        "for p in $(pm list packages -3); do p=${p#package:}; "
        "echo \"###OP $p\"; appops get $p SYSTEM_ALERT_WINDOW 2>/dev/null; done"),
    # تفاصيل إشعارات الحزم المشبوهة بس (بندخلها بأسماء متحقق منها)
    "pm_details_prefix": ("shell", "dumpsys", "package"),
    "device_policy": ("shell", "dumpsys", "device_policy"),
    "accessibility": ("shell", "settings", "get", "secure",
                      "enabled_accessibility_services"),
}

COMPONENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+/[A-Za-z0-9_.$]+$")

ACTIONS = {
    "disable": ("shell", "pm", "disable-user", "--user", "0"),
    "enable": ("shell", "pm", "enable"),
    "uninstall": ("shell", "pm", "uninstall", "--user", "0"),
}

ACTION_LABELS = {
    "disable": "تعطيل",
    "uninstall": "حذف للمستخدم",
    "enable": "إرجاع",
}


def valid_package(name: str) -> bool:
    return bool(name) and bool(PACKAGE_RE.match(name)) and len(name) <= 120


def adb_argv(argv) -> list:
    """يتأكد إن الأمر arguments لـadb بس — مفيش "adb" جواه."""
    argv = list(argv)
    if not argv:
        raise ValueError("أمر فاضي")
    if argv[0] == "adb":
        raise ValueError("الأمر فيه adb في الأول — المسار المطلق بيتحط لوحده")
    return argv


def read_command(name: str) -> tuple:
    """أمر قراءة ثابت — مفيش أي إدخال من المستخدم بيتحط جواه."""
    try:
        return _READ_COMMANDS[name]
    except KeyError as exc:
        raise ValueError(f"أمر غير مسموح: {name}") from exc


def action_command(action: str, package: str) -> tuple:
    """أمر تعطيل/حذف لحزمة واحدة بعد التحقق من اسمها."""
    if action not in ACTIONS:
        raise ValueError(f"عملية غير معروفة: {action}")
    if not valid_package(package):
        raise ValueError(f"اسم حزمة غير صالح: {package}")
    return ACTIONS[action] + (package,)


def valid_component(name: str) -> bool:
    return bool(name) and bool(COMPONENT_RE.match(name)) and len(name) <= 200


def parse_admins(text: str) -> set:
    """مكوّنات أدمن الجهاز النشطة من dumpsys device_policy."""
    out = set()
    for line in (text or "").splitlines():
        if "ComponentInfo{" not in line:
            continue
        body = line.split("ComponentInfo{", 1)[1].split("}", 1)[0].strip()
        if valid_component(body):
            out.add(body)
    return out


def admin_for(package: str, admins: set) -> str:
    """مكوّن الأدمن الخاص بالحزمة (لو موجود)."""
    for component in admins:
        if component.split("/", 1)[0] == package:
            return component
    return ""


def parse_accessibility(text: str) -> list:
    """settings get secure enabled_accessibility_services → [pkg/cls, ...]."""
    raw = (text or "").strip()
    if not raw or raw.lower() == "null":
        return []
    return [part.strip() for part in raw.split(":") if valid_component(part.strip())]


def accessibility_for(package: str, services: list) -> list:
    return [c for c in services if c.split("/", 1)[0] == package]


def remove_admin_command(component: str) -> tuple:
    if not valid_component(component):
        raise ValueError(f"مكوّن غير صالح: {component}")
    return ("shell", "dpm", "remove-active-admin", component)


def set_accessibility_command(remaining: list) -> tuple:
    for component in remaining:
        if not valid_component(component):
            raise ValueError(f"مكوّن غير صالح: {component}")
    return ("shell", "settings", "put", "secure",
            "enabled_accessibility_services", ":".join(remaining))


def is_system(package: str) -> bool:
    return any(package == prefix.rstrip(".") or package.startswith(prefix)
               for prefix in SYSTEM_PREFIXES)


def from_store(installer: str) -> bool:
    """متجر معروف؟ (الفاضي مش متجر — بس مش دليل اشتباه)"""
    return (installer or "").strip() in KNOWN_STORES


def installer_state(installer) -> str:
    """store / sideload / unknown.

    الفاضي أو null = «مش معروف» مش «من بره المتجر» — أغلب التطبيقات المسبقة
    على أجهزة الشركات مصدرها مش مسجل، وده مش دليل اشتباه.
    """
    value = (installer or "").strip()
    if not value or value.lower() == "null":
        return "unknown"
    return "store" if value in KNOWN_STORES else "sideload"


def parse_third_party(text: str) -> dict:
    """`pm list packages -3 -f` → {package: apk_path}.

    الصيغة: `package:<مسار الـapk>=<اسم الحزمة>`. المسار نفسه فيه «=» على
    أندرويد ١١+ (`/data/app/~~<base64>==/<pkg>-<base64>==/base.apk`)، فالتقسيم
    لازم يكون عند **آخر** «=» مش أول واحد — وإلا الاسم بيطلع فيه جزء من المسار
    ومش بيطابق قايمة اللانشر ولا قايمة المصادر.
    """
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:"):]
        path, sep, package = body.rpartition("=")
        if not sep:
            # سطر من غير مسار (مش متوقع من -f) — نقبله لو اسمه حزمة صالحة
            path, package = "", body
        package = package.strip()
        if valid_package(package):
            out[package] = path.strip()
    return out


def parse_installers(text: str) -> dict:
    """`pm list packages -3 -i` → {package: installer} (فاضي يعني مش معروف)."""
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:"):]
        package, _, installer = body.partition(" installer=")
        out[package.strip()] = installer.strip()
    return out


def parse_disabled(text: str) -> set:
    """`pm list packages -3 -d` → أسماء الحزم المعطّلة."""
    out = set()
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("package:"):
            continue
        package = line[len("package:"):].strip()
        if valid_package(package):
            out.add(package)
    return out


def parse_overlays(text: str) -> dict:
    """مخرجات لوب appops → {package: True/False} لحالة SYSTEM_ALERT_WINDOW."""
    out = {}
    current = ""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("###OP "):
            current = line[6:].strip()
            out.setdefault(current, False)
            continue
        if not current:
            continue
        lowered = line.lower()
        if "system_alert_window" in lowered:
            # «SYSTEM_ALERT_WINDOW: allow» أو «... allow; time=...»
            if "allow" in lowered and "deny" not in lowered:
                out[current] = True
            continue
        if lowered.startswith("allow"):
            out[current] = True
        elif lowered.startswith("deny"):
            out[current] = False
    return out


# «com.pkg/.Act» (شكل --brief) — بنرفض أي سطر فيه فراغات زيادة أو عناوين
ACTIVITY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/([A-Za-z0-9_.$]+)$")
PACKAGE_NAME_RE = re.compile(r"packageName=([A-Za-z][A-Za-z0-9_.]*)")


def parse_launcher(text: str) -> set:
    """أسماء الحزم اللي ليها أيقونة في اللانشر.

    بيفهم الشكلين: `--brief` («com.pkg/.Act») والعادي («packageName=com.pkg»)،
    وبيتجاهل العناوين زي «2 activities found:» و«priority=...».
    """
    packages = set()
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = ACTIVITY_RE.match(stripped)
        if match:
            packages.add(match.group(1))
            continue
        for found in PACKAGE_NAME_RE.findall(stripped):
            if valid_package(found):
                packages.add(found)
    return packages


def launcher_map(packages, launcher: set, run_ok: bool) -> dict:
    """لكل حزمة: True/False/None.

    None = الفحص نفسه مش متاح على الجهاز ده (أمر فاضي/فشل)، مش «مفيش أيقونة».
    """
    packages = list(packages)
    if not run_ok or not launcher:
        return {p: None for p in packages}
    return {p: (p in launcher) for p in packages}


def parse_resolve(text: str, package: str):
    """`resolve-activity --brief` لحزمة واحدة → True/False/None.

    True: فيه أكتيفيتي للانشر. False: الجهاز قال «No activity found» صريح.
    None: مفيش مخرجات مفهومة — يعني مش عارفين، مش «مفيش أيقونة».
    """
    stripped = (text or "").strip()
    if not stripped:
        return None
    lowered = stripped.lower()
    if "no activity found" in lowered or "no activities found" in lowered:
        return False
    for line in stripped.splitlines():
        match = ACTIVITY_RE.match(line.strip())
        if match and match.group(1) == package:
            return True
    return None


LAUNCHER_CATEGORY = "android.intent.category.LAUNCHER"


def parse_launcher_from_dump(text: str):
    """`dumpsys package <pkg>` → True/False/None (آخر طريقة، وأضمنها).

    True لو الحزمة فيها أكتيفيتي من فئة اللانشر. False لو المخرجات موجودة
    ومفيش فيها الفئة دي. None لو المخرجات فاضية.
    """
    stripped = (text or "").strip()
    if not stripped:
        return None
    return LAUNCHER_CATEGORY in stripped


def parse_details(text: str) -> dict:
    """تفاصيل حزمة واحدة: إذن الإشعارات، خدمة قراءة الإشعارات، تاريخ أول تثبيت."""
    info = {"notifications": False, "listener": False, "first_install": ""}
    lowered = (text or "").lower()
    if "post_notifications" in lowered:
        info["notifications"] = "granted=true" in lowered or "granted true" in lowered
    if "notificationlistener" in lowered or "notification listener" in lowered:
        info["listener"] = True
    match = re.search(r"firstInstallTime=([0-9]{4}-[0-9]{2}-[0-9]{2})[ T]([0-9]{2}:[0-9]{2})",
                      text or "")
    if match:
        info["first_install"] = match.group(1) + " " + match.group(2)
    return info


def parse_install_date(text: str):
    """firstInstallTime → datetime، أو None لو مش موجود."""
    got = parse_details(text).get("first_install", "")
    if not got:
        return None
    try:
        return datetime.strptime(got, "%Y-%m-%d %H:%M")
    except ValueError:
        return None


RECENT_DAYS = 30


def is_recent(installed, now=None, days: int = RECENT_DAYS) -> bool:
    if not installed:
        return False
    now = now or datetime.now()
    try:
        return 0 <= (now - installed).days <= days
    except TypeError:
        return False


def is_known_app(package: str) -> bool:
    return (package or "").strip() in KNOWN_SAFE


def reasons_for(app: dict) -> list[str]:
    """العلامات القوية بس — اللي تستاهل تنبيه أحمر.

    القوية: الظهور فوق التطبيقات، أو قراءة الإشعارات مع مفيش أيقونة،
    أو تثبيت قريب مع مفيش أيقونة.
    تطبيق معروف بالاسم (فيسبوك/واتساب/يوتيوب/كروم…) مايتعلّمش «مشبوه» أبدًا —
    لو حصل يبقى ده فشل في القاعدة نفسها.
    """
    if app.get("known_app"):
        return []
    if app.get("disabled"):
        # تطبيق معطّل مش شغال: query-activities مابيشوفهوش، فمفيش حكم على أيقونته
        return []
    reasons = []
    icon_missing = app.get("has_icon") is False
    if app.get("overlay"):
        reasons.append("بيظهر فوق التطبيقات")
    if icon_missing and (app.get("listener") or app.get("notifications")):
        reasons.append("بيقرا الإشعارات ومفيش له أيقونة")
    if icon_missing and app.get("recent"):
        reasons.append("اتثبت قريب ومفيش له أيقونة")
    return reasons


def notes_for(app: dict) -> list[str]:
    """معلومات مش تنبيهات — سطر رمادي تحت التطبيق."""
    notes = []
    state = app.get("installer_state", "unknown")
    if state == "sideload":
        notes.append("مصدر التثبيت مش متجر معروف")
    elif state == "unknown":
        notes.append("مصدر التثبيت مش معروف")
    if app.get("has_icon") is False:
        if not app.get("reasons"):
            notes.append("مفيش له أيقونة في اللانشر")
    elif app.get("has_icon") is None:
        notes.append("فحص الأيقونة مش متاح على الجهاز ده")
    if app.get("listener") and not app.get("reasons"):
        notes.append("بيقرا الإشعارات")
    if app.get("recent"):
        notes.append("اتثبت في آخر " + str(RECENT_DAYS) + " يوم")
    if app.get("disabled"):
        notes.append("التطبيق معطّل — مش شغال دلوقتي، فمفيش حكم على أيقونته")
    if app.get("known_app"):
        notes.append("تطبيق معروف")
    if app.get("known_app") and app.get("overlay"):
        notes.append("بيظهر فوق التطبيقات (زي شات هيدز) — مش تنبيه لأنه تطبيق معروف")
    return notes


def scan_payload(third: dict, installers: dict, overlays: dict, icons: dict | None,
                 details: dict | None = None, now=None, disabled=None) -> list[dict]:
    """يبني قايمة التطبيقات مرتبة: المشبوهين الأول.

    icons: {package: True/False/None} — None يعني فحص الأيقونة مش متاح.
    details: {package: {"notifications", "listener", "installed"}}.
    """
    icons = icons or {}
    details = details or {}
    disabled = disabled or set()
    apps = []
    for package, path in third.items():
        extra = details.get(package, {})
        installer = installers.get(package, "")
        state = installer_state(installer)
        app = {
            "package": package,
            "path": path,
            "installer": "" if state == "unknown" else installer,
            "installer_state": state,
            "from_store": state == "store",
            "overlay": bool(overlays.get(package)),
            "has_icon": icons.get(package),
            "notifications": bool(extra.get("notifications")),
            "listener": bool(extra.get("listener")),
            "recent": is_recent(extra.get("installed"), now),
            "system": is_system(package),
            "known_app": is_known_app(package),
            "disabled": package in disabled,
        }
        if app["disabled"]:
            # الأيقونة مش مقياس لتطبيق معطّل — الحالة «مش معروفة»
            app["has_icon"] = None
        app["reasons"] = reasons_for(app)
        app["notes"] = notes_for(app)
        app["suspicious"] = bool(app["reasons"])
        apps.append(app)
    apps.sort(key=lambda a: (not a["suspicious"], -len(a["reasons"]), a["package"]))
    return apps


def summary(apps: list[dict]) -> dict:
    """أرقام القسم — بتفرّق بين «مشبوه» و«معلومة» و«مش معروف»."""
    return {
        "total": len(apps),
        "suspicious": sum(1 for a in apps if a["suspicious"]),
        "overlay": sum(1 for a in apps if a["overlay"]),
        "sideloaded": sum(1 for a in apps if a.get("installer_state") == "sideload"),
        "unknown_installer": sum(1 for a in apps if a.get("installer_state") == "unknown"),
        "no_icon": sum(1 for a in apps if a["has_icon"] is False),
        "icon_unknown": sum(1 for a in apps if a["has_icon"] is None),
        "listeners": sum(1 for a in apps if a["listener"]),
        "icon_check_available": any(a["has_icon"] is not None for a in apps),
    }
