# المساهمة — Contributing

شكرًا إنك مهتم. المشروع ده أداة ورشة عربية للصيانة، وبنرحّب بالمساهمات اللي بتخليه أأمن وأنفع.

Thanks for your interest. This is an Arabic-first workshop tool for phone repair; contributions
that make it safer or more useful are welcome.

## الإبلاغ عن عيب — Reporting a bug

افتح Issue وفيه:

- إصدار البرنامج (من عنوان الصفحة أو `VERSION` في `app.py`).
- نظام التشغيل (ويندوز ١٠/١١ مثلًا) وإصدار بايثون.
- خطوات إعادة المشكلة: إيه اللي عملته، وإيه اللي كان متوقع، وإيه اللي حصل فعلًا.
- آخر أسطر من `logs/evidence-log.jsonl` — **بعد ما تشيل أي بيانات شخصية** (سيريال، IMEI، أسماء عملاء، مسارات فيها اسمك).

**ما تبعتش أبدًا:** نسخة من `data/` أو `dumps/` أو ملفات لودر أو درايفر من عندك، ولا أرقام سيريال/IMEI حقيقية.

Open an issue with the version, OS, Python version, steps to reproduce, and the last lines of
`logs/evidence-log.jsonl` with all personal data removed. Never attach `data/`, `dumps/`, loader
or driver files, or real serial/IMEI numbers.

## اقتراح تحسين — Suggesting a feature

افتح Issue واشرح: المشكلة اللي بتواجهها في الورشة، وإزاي الأداة المفروض تتعامل معاها، وليه
الطريقة الحالية مش كافية. اقتراحات بتزوّد خطوات أو تأكيدات زيادة على الفني غالبًا مش هتتقبل —
الهدف خطوات أقل وفاعلية أكتر.

## المساهمة بكود — Pull requests

1. **الترخيص:** المشروع منشور تحت **GNU GPL v3**. أي مساهمة بتبعتها بتفترض إنها تحت نفس
   الترخيص، وبتأكد إنك صاحب الحق في الكود اللي بتبعته.
2. **قواعد ثابتة** (أي PR بيخالفها بيترفض):
   - **مفيش أي اتصال بالإنترنت** ومفيش أي تنزيل تلقائي.
   - **مفيش `eval` / `exec` / `shell=True`** ولا بناء أوامر من نص المستخدم.
   - **مفيش كتابة على الجهاز** (فلاش/مسح/فورمات) ولا تجاوز قفل/FRP/iCloud ولا تغيير IMEI.
   - الأدوات الخارجية بتتنفّذ **كعملية منفصلة** من `tools/`، ومفيش كود طرف تالت منسوخ في المستودع.
   - الكتابة على القرص جوه مجلد البرنامج بس (`data/`, `logs/`, `dumps/`).
   - **الحسابات المالية بـ`Decimal`** مش `float`، وتقرير العميل بدون IMEI وبدون تكلفة قطع الغيار.
   - **نافذة الأوامر (console) بالإنجليزي بس** — الواجهة عربي.
3. **الاختبارات:** شغّل `python -m unittest discover -s tests -p "test_*.py"` قبل ما تبعت.
   أي إصلاح لازم ييجي مع اختبار بيثبت العيب، وأي ميزة جديدة مع اختباراتها.
4. **الأسلوب:** بايثون ٣٫٩+، مكتبة قياسية بس، وواجهة عربية واضحة للفني.

---

**License:** contributions are accepted under **GNU GPL v3** (see `LICENSE`), the same license as
the project. By submitting a pull request you confirm you have the right to contribute that code.

Fixed rules any PR must respect: no network access, no auto-downloads, no `eval`/`exec`/`shell=True`,
no device writes (flash/erase/format), no lock/FRP/iCloud bypass, no IMEI changes, third-party tools
run as separate processes from `tools/` with no copied code, disk writes only inside the program
folder, money math in `Decimal`, client report without IMEI or parts cost, English-only console.
Run the test suite before submitting; every fix comes with a test.
