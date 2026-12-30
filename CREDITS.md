# شكر وتراخيص الأطراف التالتة — Credits & third-party notices

## قاعدة أساسية

**مفيش أي كود من طرف تالت منسوخ جوه المستودع ده.** الأدوات اللي تحت بتتحط في `tools/`
بواسطة المستخدم، والبرنامج بينفّذها **كعملية منفصلة (subprocess)**. كل أداة بترخيصها
وبحقوق أصحابها، ومفيش أي التزام ترخيص بيتسحب على كودنا من استدعائها.

## أدوات بيستدعيها البرنامج (مش جزء من الشحنة)

| الأداة | الاستخدام | الترخيص | منين |
|---|---|---|---|
| **MTKClient** (bkerler) | قراءة بارتيشنات/ dump أجهزة MediaTek من وضع BROM | **GPL-3.0** | https://github.com/bkerler/mtkclient |
| **edl** (bkerler) | قراءة بارتيشنات/ dump أجهزة Qualcomm عبر Firehose/EDL | **GPL-3.0** | https://github.com/bkerler/edl |
| **spd_dump** (spreadtrum_flash — TomKing062) | قراءة/ dump أجهزة Spreadtrum/Unisoc (SPD) | الأصل (ilyakurdyukov) **Unlicense / public domain**؛ فرع TomKing062 منشور **بدون ملف ترخيص واضح** — بنستدعيه كأداة منفصلة ومش بنوزّعه | https://github.com/TomKing062/spreadtrum_flash |
| **samloader** (samloader-rs — topjohnwu) | قراءة أجهزة سامسونج في وضع Download و dump الـPIT والتحقق من MD5 | **Apache-2.0** | https://github.com/topjohnwu/samloader-rs |
| **pymobiledevice3** (doronz88) | قراءة أجهزة iOS عبر USB (قائمة الأجهزة، معلومات الجهاز، قيم lockdown) | **GPL-3.0** | https://github.com/doronz88/pymobiledevice3 |
| **Android Platform-Tools** (`adb`, `fastboot`) | قراءة أجهزة أندرويد وتغيير وضع الإقلاع | Android SDK terms (Google) | https://developer.android.com/tools/releases/platform-tools |
| **libimobiledevice** (`idevice_id`, `ideviceinfo`, `ideviceenterrecovery`) | قراءة وضع الآيفون ودخول Recovery | LGPL-2.1 | https://libimobiledevice.org/ |
| **libirecovery** (`irecovery`) | قراءة وضع Recovery/DFU | LGPL-2.1 | https://github.com/libimobiledevice/libirecovery |
| **UsbDk** (daynix) | وصول USB لأدوات MTK/Qualcomm على ويندوز | راجع ترخيص المشروع | https://github.com/daynix/UsbDk/releases |
| **Python** | بيئة التشغيل | PSF License | https://www.python.org/ |

> تراخيص MTKClient و edl اتأكدت من صفحة الترخيص الرسمية لكل مشروع على GitHub (GPL-3.0).
> spreadtrum_flash: الأصل Unlicense (public domain)، وفرع TomKing062 مفيش فيه ملف ترخيص — علشان كده مش بنوزّعه، بنستدعيه بس.
> الباقي: راجع ملف LICENSE في كل مشروع قبل أي توزيع أو استخدام تجاري.

## ملفات اللودر والدرايفرات

- **ملفات اللودر** (`tools/loaders`) و**الدرايفرات** (`drivers/`) بيحطها المستخدم بنفسه من
  موقع الشركة المصنعة. البرنامج **ما بينزّلش** أي حاجة، ومابيضمّنش أي ملف درايفر.
- الدرايفر واللودر ملك أصحابهم، وبيمتثلوا لشروط ترخيصهم.

## شكر

- **bkerler** على MTKClient و edl — الأداتين اللي بيعتمد عليهم الشغل العميق مع MTK وQualcomm.
- **libimobiledevice** و **libirecovery** على أدوات الآيفون مفتوحة المصدر.
- **ilyakurdyukov** و **TomKing062** على spreadtrum_flash / spd_dump.
- **topjohnwu** و **Henrik Grimler** (Heimdall) على samloader-rs.
- **doronz88** على pymobiledevice3.
- **daynix** على UsbDk.
- مجتمع **Android Platform-Tools** و **Python**.
