# أداة الورشة الموحدة — Unified Workshop Tool

أداة سطح مكتب عربية (Windows أولًا) لفنيي صيانة الموبايل: تقرأ الجهاز، تشخّص، تنضّف،
وتسجّل كل خطوة — **محلي بالكامل، بدون أي اتصال بالإنترنت**.

An Arabic-first desktop tool for phone repair technicians: read the device, diagnose,
clean up, and log every step — **fully local, no network connection at all**.

- الإصدار / Version: **0.35.2**
- الترخيص / License: **GNU GPL v3** (انظر `LICENSE`)
- Copyright (C) 2026 Mohamed Hagag

---

## ١) بتعمل إيه — What it does

| القسم | الوظيفة |
|---|---|
| قراءة الجهاز | قراءة واحدة بـADB: الهوية، النظام، الحماية، البطارية، التخزين، الشبكة — كروت جاهزة للعرض |
| كشف الشيب | MTK / Qualcomm / Exynos / Unisoc من خصائص الجهاز + مسار الريبير المناسب |
| الإعلانات المشبوهة | تطبيقات المستخدم اللي بتظهر فوق التطبيقات أو بتقرا الإشعارات، مع تعطيل/إزالة بتأكيد صريح |
| أوضاع الجهاز | داونلود (Odin) / ريكفري / بوتلودر / EDL / MTK BROM + قراءة وضع الآيفون ومعالج DFU بخطوات ومؤقت |
| الدرايفرات | تصنيف مجلد الدرايفرات، أجهزة ويندوز اللي عليها درايفر ناقص، وروابط الشركات الرسمية |
| أدوات خارجية | MTKClient و edl و spd_dump (Spreadtrum/Unisoc) كأدوات منفصلة (قراءة بس): جدول بارتيشنات و dump كامل |
| السجل والتقارير | سجل أجهزة، سجل أدلة لكل عملية، وتقرير/إيصال للعميل بدون IMEI وبدون أسعار قطع الغيار |
| التشخيص | قوالب أعطال استرشادية + أدوات ودرايفرات مكتشفة |

## ٢) اللي **مش** جزء من الأداة — What it is NOT

- **مفيش فلاش ولا مسح ولا فورمات** من البرنامج. مفيش تجاوز قفل/FRP/iCloud، ولا تغيير IMEI،
  ولا قراءة بيانات شخصية للمالك.
- **مفيش تنزيل من الإنترنت** ولا تنصيب تلقائي لأي حاجة.
- **مفيش أدوات حد تاني جوه الشحنة.** MTKClient و edl و spd_dump و samloader و pymobiledevice3 وغيرهم بتتحط في `tools/` بواسطة
  المستخدم، والبرنامج بينفّذها **كعملية منفصلة** — كل أداة بترخيصها (انظر `CREDITS.md`).

### أدوات خارجية مدعومة — Supported external tools

| الأداة | الجهاز/الوضع | المسموح | ممنوع |
|---|---|---|---|
| MTKClient | MediaTek BROM | قراءة/بارتيشنات | أي كتابة |
| edl | Qualcomm EDL (9008) | `printgpt` / `gpt` / `r` / `rl` | أي كتابة |
| spd_dump (spreadtrum_flash) | Spreadtrum/Unisoc | `r` / `read_part` / `read_parts` | `w` / `write_part` / `erase` … |
| samloader (samloader-rs) | سامسونج (Download mode) | `detect` / `dump-pit` / `print-pit` / `verify-md5` | `download` / `check-update` / `flash` / `reboot-download` |
| pymobiledevice3 | آيفون/iOS | `usbmux list` / `lockdown info` / `lockdown get` / `version` | `restore` / `recovery` / `dfu` / `afc` / `backup` / `syslog` |

كل أداة بتتحط في `tools/` بواسطة المستخدم، وبتتنفّذ كعملية منفصلة. اللودرات (loader / FDL1 / FDL2)
من `tools/loaders` وإلزامية — البرنامج ما بينزّلش حاجة من النت.

## ٣) المتطلبات — Requirements

- Windows 10/11 (64-bit) — أو Linux/Mac للتشغيل الأساسي.
- **Python 3.9+** (البرنامج بيشتغل عليه، وكذلك الأدوات الخارجية).
- **Android Platform-Tools** (`adb`, `fastboot`) في `PATH` لقراءة أجهزة أندرويد.
- اختياري: `libimobiledevice` + `libirecovery` لقراءة الآيفون ودخول Recovery.
- اختياري للأدوات الخارجية: **UsbDk** + درايفر البورت (MTK Serial / QC 9008).

التفاصيل خطوة بخطوة في `تجهيز-ويندوز.md`.

## ٤) إزاي تشغّل — How to run

```
python app.py
```

أو على ويندوز: دوس `تشغيل-ويندوز.bat` (أو `run-windows.bat`).

البرنامج بيفتح على `http://127.0.0.1:8765` في المتصفح، وكل حاجة بتتخزن محليًا:

```
data/       بيانات محلية (سجل أجهزة، إعدادات) — مش جزء من المستودع
logs/       سجل الأدلة (JSONL)
dumps/      مخرجات الـdump من الأدوات الخارجية
drivers/    الدرايفرات اللي انت حاططها
tools/      الأدوات الخارجية (mtkclient / edl / loaders)
```

## ٥) الاختبارات — Tests

```
python -m unittest discover -s tests -p "test_*.py"
```

الاختبارات بتشتغل على أي نظام (مش محتاجة جهاز متوصل)، وبتغطي: منطق القراءة والتحليل،
قواعد الاشتباه، قوائم الأوامر المسموحة والمرفوضة، حساب الفلوس بـDecimal، خصوصية تقرير
العميل، وسلامة الأوامر النهائية اللي بتتنفذ.

## ٦) الخصوصية — Privacy

- البرنامج بيسمع على `127.0.0.1` بس، ومفيش أي طلب شبكة خارجي.
- تقرير العميل بيستخدم سيريال جزئي، ومفيش IMEI، ومفيش تكلفة قطع غيار أو أرباح.
- سجل الأدلة بيسجّل العملية والنتيجة — عشان تعرف بعدين عملت إيه على أنهي جهاز.

## ٧) الترخيص — License

GNU General Public License v3.0 — النص الكامل في `LICENSE`.
أي تعديل أو توزيع لازم يفضل تحت نفس الترخيص، ومعاه المصدر.

---

**English summary:** Arabic-first, offline Windows desktop tool for phone repair shops:
one-shot ADB device read, chipset detection, adware detection with staged removal,
boot-mode helpers (Odin download / recovery / bootloader / Qualcomm EDL / MTK BROM),
iPhone mode reading and a guided DFU wizard, driver-folder classification with official
vendor links, and read-only wrappers around external tools (MTKClient, edl) that the user
installs themselves. No flashing, no wiping, no FRP/IMEI work, no network, no telemetry.
Licensed GPL-3.0.
