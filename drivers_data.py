"""سجل الدرايفرات — كل درايفر باسمه الرسمي ولينك صفحة التحميل الرسمية.

قواعد ثابتة:
- البرنامج ما بينزّلش أي حاجة. الزرار بيفتح الصفحة الرسمية في متصفح المستخدم بس.
- مفيش أي ملف درايفر متضمّن جوه البرنامج. المستخدم هو اللي بيحط الملفات في مجلد drivers.
- التحذير جزء من البيانات، وبيتعرض مع كل عملية تثبيت.
"""

# مفاتيح البحث عن كل درايفر في مخرجات فحص الويندوز (أسماء أجهزة + أسماء مُصنّعين + VID)
DRIVERS: list[dict] = [
    {
        "id": "google_usb",
        "vendor": "Google",
        "name": "Google USB Driver (Android)",
        "purpose": "تعرّف أجهزة أندرويد في وضع ADB/Fastboot على ويندوز.",
        "hwids": ["VID_18D1"],
        "keywords": ["google usb driver", "android adb interface", "android bootloader interface"],
        "official_url": "https://developer.android.com/studio/run/win-usb",
        "official_name": "Google USB Driver (Android SDK extras)",
        "notes": "بييجي كمان مع Android Studio (SDK Manager ← Google USB Driver).",
    },
    {
        "id": "samsung_usb",
        "vendor": "Samsung",
        "name": "Samsung USB Driver for Mobile Phones",
        "purpose": "تعرّف أجهزة سامسونج في وضع MTP وDownload (Odin/Heimdall).",
        "hwids": ["VID_04E8"],
        "keywords": ["samsung mobile usb", "samsung usb driver", "samsung android"],
        "official_url": "https://developer.samsung.com/android-usb-driver",
        "official_name": "Samsung Android USB Driver for Windows",
        "notes": "النسخة الرسمية من موقع سامسونج للمطورين. ثبّتها قبل أي شغل Heimdall.",
    },
    {
        "id": "apple_mobile",
        "vendor": "Apple",
        "name": "Apple Mobile Device Support / Apple Devices",
        "purpose": "تعرّف أجهزة آيفون على ويندوز (قراءة عبر libimobiledevice أو iTunes).",
        "hwids": ["VID_05AC"],
        "keywords": ["apple mobile device", "apple iphone", "usbapple"],
        "official_url": "https://support.apple.com/downloads",
        "official_name": "Apple Devices (Microsoft Store) أو iTunes for Windows",
        "notes": "على ويندوز ١١ الأفضل تطبيق Apple Devices من متجر مايكروسوفت.",
    },
    {
        "id": "mtk_usb",
        "vendor": "MediaTek",
        "name": "MediaTek USB Port / PreLoader (VCOM)",
        "purpose": "تعرّف أجهزة ميديا تيك في وضع BROM/PreLoader — أساس شغل MTKClient.",
        "hwids": ["VID_0E8D"],
        "keywords": ["mediatek usb", "mtk usb", "preloader", "mtk usb port", "media tek"],
        "official_url": "https://www.mediatek.com/",
        "official_name": "MediaTek USB VCOM Driver",
        "notes": "ميديا تيك مش بتنشر الدرايفر لوحده للعامة. الطريق الرسمي إنه بييجي مع أداة الشركة المصنعة "
                 "(شاومي/أوبو/فيفو) أو مع حزمة خدمة معتمدة. متاخدهوش من مواقع تحميل عشوائية.",
    },
    {
        "id": "qc_9008",
        "vendor": "Qualcomm",
        "name": "Qualcomm HS-USB QDLoader 9008",
        "purpose": "تعرّف أجهزة كوالكوم في وضع EDL (9008) — أساس شغل edl وqdl.",
        "hwids": ["VID_05C6&PID_9008"],
        "keywords": ["qualcomm hs-usb qdloader", "qdloader 9008", "qualcomm hs-usb diagnostics"],
        "official_url": "https://www.qualcomm.com/",
        "official_name": "Qualcomm HS-USB QDLoader 9008 Driver",
        "notes": "زي ميديا تيك: كوالكوم مش بتنشره للعامة. بييجي مع أدوات الشركة المصنعة أو حزم الخدمة المعتمدة. "
                 "أي نسخة من موقع تحميل مجهول تبقى مخاطرة.",
    },
    {
        "id": "sprd_usb",
        "vendor": "UNISOC / Spreadtrum",
        "name": "SPRD U2S Diag / Spreadtrum USB Driver",
        "purpose": "تعرّف أجهزة سبريدتروم/يونيسوك في وضع التشخيص والتفليش.",
        "hwids": ["VID_1782"],
        "keywords": ["sprd u2s", "spreadtrum", "unisoc", "sprd composite"],
        "official_url": "https://www.unisoc.com/",
        "official_name": "SPRD USB Driver (ResearchDownload)",
        "notes": "بييجي مع أداة ResearchDownload الرسمية من يونيسوك. نفس التحذير: مصدر معروف بس.",
    },
    {
        "id": "usbdk",
        "vendor": "daynix",
        "name": "UsbDk 64-bit (مطلوب لـMTKClient وedl)",
        "purpose": "بيسمح للأدوات دي بالوصول المباشر لجهاز USB على ويندوز.",
        "hwids": [],
        "keywords": ["usbdk"],
        "official_url": "https://github.com/daynix/UsbDk/releases",
        "official_name": "UsbDk Runtime Library",
        "notes": "درايفر على مستوى النظام. ثبّته من صفحة المشروع الرسمية على GitHub بس.",
    },
    {
        "id": "zadig_libusb",
        "vendor": "Zadig / libusb",
        "name": "Zadig (تركيب libusb/WinUSB لجهاز معيّن)",
        "purpose": "لما Heimdall مش شايف الجهاز، Zadig بيركّب libusb على منفذ الجهاز.",
        "hwids": [],
        "keywords": ["libusb", "libusbk"],
        "official_url": "https://zadig.akeo.ie/",
        "official_name": "Zadig",
        "notes": "استخدمه على منفذ الجهاز بس، مش على كل المنافذ. غلطة Zadig بتمنع الجهاز من الشغل الطبيعي.",
    },
]

DRIVERS_BY_ID = {d["id"]: d for d in DRIVERS}

WARNING = ("متسطّبش درايفر من مصدر مش معروف. الدرايفرات بتشتغل بصلاحيات النظام، "
           "وملف واحد معدّل بيقدر ياخد الجهاز كله. خد الدرايفر من موقع الشركة المصنعة بس، "
           "وقارن بصمة SHA-256 لو الشركة ناشرة بصمة.")
