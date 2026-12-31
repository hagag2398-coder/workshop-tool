"""كاتب PDF عربي بسيط — stdlib بس (بدون إنترنت وبدون مكتبات خارجية).

ليه مكتوب بإيدنا: البرنامج لازم يصدّر PDF عربي RTL جاهز للطباعة على ويندوز،
من غير أي تنزيل ولا مكتبة خارجية. بنعمل حاجتين:
1. تشكيل عربي: الحروف بتتحول لأشكالها (أول/وسط/آخر/منفصل) + لام-ألف،
   وبعدها بنرتّب السطر بصريًا من اليمين للشمال (والأرقام واللاتيني بيفضلوا LTR).
2. خط مضمّن: بنقرا ملف خط TTF من النظام (Tahoma/Arial على ويندوز) وبنضمّه
   كـ CIDFontType2 مع Identity-H، والكتابة بالـ glyph ids مش بالكود بوينت.

الوحدة دي مسؤولة عن الرسم بس (نص/خطوط/مستطيلات/صور). شكل الاستمارة في intake.py.
"""
from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path

A4 = (595.28, 841.89)  # نقاط (72/inch)

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\tahoma.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
LATIN_CANDIDATES = (
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
BOLD_CANDIDATES = (
    r"C:\Windows\Fonts\tahomabd.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


# ------------------------------------------------------------------ الخط

def _tables(data: bytes) -> dict:
    count = struct.unpack(">H", data[4:6])[0]
    out = {}
    for i in range(count):
        off = 12 + 16 * i
        tag = data[off:off + 4].decode("latin1")
        start, length = struct.unpack(">II", data[off + 8:off + 16])
        out[tag] = (start, length)
    return out


def _cmap(data: bytes, tables: dict) -> dict:
    """خريطة كود بوينت ← رقم الشكل (glyph id)."""
    base = tables["cmap"][0]
    count = struct.unpack(">H", data[base + 2:base + 4])[0]
    best = None
    for i in range(count):
        pid, eid, off = struct.unpack(">HHI", data[base + 4 + 8 * i:base + 12 + 8 * i])
        if (pid, eid) in ((3, 10), (3, 1), (0, 4), (0, 3)):
            best = base + off
            if (pid, eid) == (3, 10):
                break
    out = {}
    if best is None:
        return out
    fmt = struct.unpack(">H", data[best:best + 2])[0]
    if fmt == 4:
        segx2 = struct.unpack(">H", data[best + 6:best + 8])[0]
        seg = segx2 // 2
        ends = struct.unpack(">%dH" % seg, data[best + 14:best + 14 + segx2])
        starts = struct.unpack(">%dH" % seg, data[best + 16 + segx2:best + 16 + 2 * segx2])
        deltas = struct.unpack(">%dh" % seg, data[best + 16 + 2 * segx2:best + 16 + 3 * segx2])
        range_off_pos = best + 16 + 3 * segx2
        range_offs = struct.unpack(">%dH" % seg, data[range_off_pos:range_off_pos + segx2])
        for i in range(seg):
            for code in range(starts[i], min(ends[i], 0xFFFE) + 1):
                if range_offs[i] == 0:
                    gid = (code + deltas[i]) & 0xFFFF
                else:
                    addr = range_off_pos + 2 * i + range_offs[i] + 2 * (code - starts[i])
                    if addr + 2 > len(data):
                        continue
                    gid = struct.unpack(">H", data[addr:addr + 2])[0]
                    if gid:
                        gid = (gid + deltas[i]) & 0xFFFF
                if gid:
                    out[code] = gid
    elif fmt == 12:
        groups = struct.unpack(">I", data[best + 12:best + 16])[0]
        for i in range(groups):
            start, end, gid0 = struct.unpack(">III", data[best + 16 + 12 * i:best + 28 + 12 * i])
            for code in range(start, min(end, 0x10FFFF) + 1):
                out[code] = gid0 + (code - start)
    return out


class Font:
    """خط TTF مقروء من النظام + مقاييسه، جاهز للضم في PDF."""

    def __init__(self, path: str):
        self.path = str(path)
        self.data = Path(path).read_bytes()
        self.tables = _tables(self.data)
        self.cmap = _cmap(self.data, self.tables)
        head = self.tables["head"][0]
        self.units = struct.unpack(">H", self.data[head + 18:head + 20])[0] or 1000
        self.bbox = struct.unpack(">4h", self.data[head + 36:head + 44])
        hhea = self.tables["hhea"][0]
        self.ascent = struct.unpack(">h", self.data[hhea + 4:hhea + 6])[0]
        self.descent = struct.unpack(">h", self.data[hhea + 6:hhea + 8])[0]
        self.num_hmetrics = struct.unpack(">H", self.data[hhea + 34:hhea + 36])[0]
        self.num_glyphs = struct.unpack(">H", self.data[self.tables["maxp"][0] + 4:
                                                       self.tables["maxp"][0] + 6])[0]
        self._widths = self._read_widths()

    def _read_widths(self) -> list:
        base = self.tables["hmtx"][0]
        widths = []
        last = 0
        for i in range(min(self.num_hmetrics, self.num_glyphs)):
            adv = struct.unpack(">H", self.data[base + 4 * i:base + 4 * i + 2])[0]
            widths.append(adv)
            last = adv
        while len(widths) < self.num_glyphs:
            widths.append(last)
        return widths

    def gid(self, code: int) -> int:
        return self.cmap.get(code, 0)

    def has(self, code: int) -> bool:
        return bool(self.cmap.get(code))

    def width(self, gid: int) -> int:
        """عرض الشكل بوحدات الخط (unitsPerEm)."""
        if 0 <= gid < len(self._widths):
            return self._widths[gid]
        return self.units // 2


def find_font(preferred: str = "") -> Font | None:
    for path in ([preferred] if preferred else []) + list(FONT_CANDIDATES):
        try:
            if path and os.path.isfile(path):
                return Font(path)
        except Exception:
            continue
    return None


def find_latin(preferred: str = "") -> Font | None:
    for path in ([preferred] if preferred else []) + list(LATIN_CANDIDATES):
        try:
            if path and os.path.isfile(path):
                return Font(path)
        except Exception:
            continue
    return None


def find_bold(preferred: str = "") -> Font | None:
    for path in ([preferred] if preferred else []) + list(BOLD_CANDIDATES):
        try:
            if path and os.path.isfile(path):
                return Font(path)
        except Exception:
            continue
    return None


# --------------------------------------------------------------- التشكيل

# (منفصل، آخر، أول، وسط) لكل حرف عربي بيوصل
_FORMS = {
    0x0621: (0xFE80, 0xFE80, 0xFE80, 0xFE80),  # ء
    0x0622: (0xFE81, 0xFE82, 0xFE81, 0xFE82),  # آ
    0x0623: (0xFE83, 0xFE84, 0xFE83, 0xFE84),  # أ
    0x0624: (0xFE85, 0xFE86, 0xFE85, 0xFE86),  # ؤ
    0x0625: (0xFE87, 0xFE88, 0xFE87, 0xFE88),  # إ
    0x0626: (0xFE89, 0xFE8A, 0xFE8B, 0xFE8C),  # ئ
    0x0627: (0xFE8D, 0xFE8E, 0xFE8D, 0xFE8E),  # ا
    0x0628: (0xFE8F, 0xFE90, 0xFE91, 0xFE92),  # ب
    0x0629: (0xFE93, 0xFE94, 0xFE93, 0xFE94),  # ة
    0x062A: (0xFE95, 0xFE96, 0xFE97, 0xFE98),  # ت
    0x062B: (0xFE99, 0xFE9A, 0xFE9B, 0xFE9C),  # ث
    0x062C: (0xFE9D, 0xFE9E, 0xFE9F, 0xFEA0),  # ج
    0x062D: (0xFEA1, 0xFEA2, 0xFEA3, 0xFEA4),  # ح
    0x062E: (0xFEA5, 0xFEA6, 0xFEA7, 0xFEA8),  # خ
    0x062F: (0xFEA9, 0xFEAA, 0xFEA9, 0xFEAA),  # د
    0x0630: (0xFEAB, 0xFEAC, 0xFEAB, 0xFEAC),  # ذ
    0x0631: (0xFEAD, 0xFEAE, 0xFEAD, 0xFEAE),  # ر
    0x0632: (0xFEAF, 0xFEB0, 0xFEAF, 0xFEB0),  # ز
    0x0633: (0xFEB1, 0xFEB2, 0xFEB3, 0xFEB4),  # س
    0x0634: (0xFEB5, 0xFEB6, 0xFEB7, 0xFEB8),  # ش
    0x0635: (0xFEB9, 0xFEBA, 0xFEBB, 0xFEBC),  # ص
    0x0636: (0xFEBD, 0xFEBE, 0xFEBF, 0xFEC0),  # ض
    0x0637: (0xFEC1, 0xFEC2, 0xFEC3, 0xFEC4),  # ط
    0x0638: (0xFEC5, 0xFEC6, 0xFEC7, 0xFEC8),  # ظ
    0x0639: (0xFEC9, 0xFECA, 0xFECB, 0xFECC),  # ع
    0x063A: (0xFECD, 0xFECE, 0xFECF, 0xFED0),  # غ
    0x0641: (0xFED1, 0xFED2, 0xFED3, 0xFED4),  # ف
    0x0642: (0xFED5, 0xFED6, 0xFED7, 0xFED8),  # ق
    0x0643: (0xFED9, 0xFEDA, 0xFEDB, 0xFEDC),  # ك
    0x0644: (0xFEDD, 0xFEDE, 0xFEDF, 0xFEE0),  # ل
    0x0645: (0xFEE1, 0xFEE2, 0xFEE3, 0xFEE4),  # م
    0x0646: (0xFEE5, 0xFEE6, 0xFEE7, 0xFEE8),  # ن
    0x0647: (0xFEE9, 0xFEEA, 0xFEEB, 0xFEEC),  # ه
    0x0648: (0xFEED, 0xFEEE, 0xFEED, 0xFEEE),  # و
    0x0649: (0xFEEF, 0xFEF0, 0xFEEF, 0xFEF0),  # ى
    0x064A: (0xFEF1, 0xFEF2, 0xFEF3, 0xFEF4),  # ي
}
# حروف بتوصل باللي بعدها بس (مش بتوصل باللي قبلها)
_RIGHT_ONLY = {0x0621, 0x0622, 0x0623, 0x0624, 0x0625, 0x0627, 0x0629, 0x062F, 0x0630,
               0x0631, 0x0632, 0x0648, 0x0649}
# لام + ألف (المدجمة)
_LAM_ALEF = {0x0622: (0xFEF5, 0xFEF6), 0x0623: (0xFEF7, 0xFEF8),
             0x0625: (0xFEF9, 0xFEFA), 0x0627: (0xFEFB, 0xFEFC)}
_TASHKEEL = set(range(0x064B, 0x0660)) | {0x0670} | set(range(0x06D6, 0x06EE))


def _can_join_prev(code: int) -> bool:
    """الحرف ده يقدر يوصل بالحرف اللي قبله؟"""
    return code in _FORMS


def _can_join_next(code: int) -> bool:
    """الحرف ده يوصل بالحرف اللي بعده؟"""
    return code in _FORMS and code not in _RIGHT_ONLY


def shape_arabic(text: str) -> str:
    """تحويل النص لأشكال الحروف المتصلة (بدون ترتيب بصري)."""
    chars = [ord(c) for c in text]
    out = []
    i = 0
    n = len(chars)
    while i < n:
        code = chars[i]
        if code in _TASHKEEL:  # التشكيل بيتشال: الخطوط مش مضمونة فيه
            i += 1
            continue
        if code == 0x0644 and i + 1 < n and chars[i + 1] in _LAM_ALEF:
            prev_join = i > 0 and _can_join_next(chars[i - 1])
            isolated, final = _LAM_ALEF[chars[i + 1]]
            out.append(final if prev_join else isolated)
            i += 2
            continue
        if code in _FORMS:
            prev_join = i > 0 and _can_join_next(chars[i - 1])
            next_code = chars[i + 1] if i + 1 < n else 0
            next_join = next_code in _FORMS and _can_join_prev(next_code) and code not in _RIGHT_ONLY
            if prev_join and next_join:
                form = 3
            elif prev_join:
                form = 1
            elif next_join:
                form = 2
            else:
                form = 0
            out.append(_FORMS[code][form])
            i += 1
            continue
        out.append(code)
        i += 1
    return "".join(chr(c) for c in out)


def _is_rtl(code: int) -> bool:
    return (0x0590 <= code <= 0x08FF) or (0xFB1D <= code <= 0xFDFF) or (0xFE70 <= code <= 0xFEFF)


_LTR_EXTRA = {0x25, 0x2E, 0x2C, 0x2B, 0x2D, 0x2F, 0x23, 0x24, 0x5F}


def _is_ltr_strong(code: int) -> bool:
    """حرف/رقم لاتيني أو رقم — بيتكتب LTR جوه السطر العربي."""
    return ((0x30 <= code <= 0x39) or (0x41 <= code <= 0x5A) or (0x61 <= code <= 0x7A)
            or code in _LTR_EXTRA)


def _classes(text: str) -> list:
    """لكل حرف: 'L' لاتيني/رقم، 'R' عربي، 'N' محايد (مسافة/ترقيم)."""
    out = []
    for ch in text:
        code = ord(ch)
        if _is_ltr_strong(code):
            out.append("L")
        elif _is_rtl(code):
            out.append("R")
        else:
            out.append("N")
    return out


def _resolve_neutrals(classes: list) -> list:
    """المحايد بياخد اتجاه أقرب حرفين حواليه؛ ولو الاتجاهين مختلفين يبقى RTL."""
    resolved = list(classes)
    for i, cls in enumerate(classes):
        if cls != "N":
            continue
        left = None
        for j in range(i - 1, -1, -1):
            if classes[j] != "N":
                left = classes[j]
                break
        right = None
        for j in range(i + 1, len(classes)):
            if classes[j] != "N":
                right = classes[j]
                break
        resolved[i] = "L" if (left == "L" and right == "L") else "R"
    return resolved


def visual_order(text: str) -> str:
    """ترتيب بصري: نقلب السطر كله، وبعدها نرجّع المقاطع اللاتينية/الأرقام LTR."""
    if not text:
        return ""
    resolved = _resolve_neutrals(_classes(text))
    items = list(zip(text, resolved))
    items.reverse()
    out = []
    i = 0
    while i < len(items):
        if items[i][1] == "L":
            j = i
            while j < len(items) and items[j][1] == "L":
                j += 1
            out.extend(reversed(items[i:j]))
            i = j
        else:
            out.append(items[i])
            i += 1
    return "".join(ch for ch, _ in out)


def prepare(text: str) -> str:
    """النص جاهز للرسم: تشكيل + ترتيب بصري."""
    return visual_order(shape_arabic(str(text or "")))


# ----------------------------------------------------------------- الصور

def _png_to_rgb(data: bytes):
    """فك PNG بسيط (8-بت، بلا تداخل) ويرجّع (عرض، طول، RGB خام)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    width = height = depth = color = None
    idat = b""
    palette = b""
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"PLTE":
            palette = chunk
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    if not width or depth != 8 or color not in (0, 2, 3, 4, 6):
        return None
    raw = zlib.decompress(idat)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    stride = width * channels
    out = bytearray()
    prev = bytearray(stride)
    pos = 0
    for _ in range(height):
        if pos >= len(raw):
            return None
        ftype = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if ftype == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        prev = line
        if color == 2:
            out += line
        elif color == 6:
            for i in range(0, stride, 4):
                out += line[i:i + 3]
        elif color == 0:
            for i in range(stride):
                out += bytes([line[i]] * 3)
        elif color == 4:
            for i in range(0, stride, 2):
                out += bytes([line[i]] * 3)
        elif color == 3:
            for i in range(stride):
                idx = line[i] * 3
                out += palette[idx:idx + 3] if idx + 3 <= len(palette) else b"\xff\xff\xff"
    return width, height, bytes(out)


def _jpeg_size(data: bytes):
    """(عرض، طول، عدد القنوات) من ملف JPEG، أو None."""
    if data[:2] != b"\xff\xd8":
        return None
    pos = 2
    while pos + 9 < len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[pos + 5:pos + 9])
            comps = data[pos + 9]
            return width, height, comps
        pos += 2 + length
    return None


# ------------------------------------------------------------------ PDF

def _escape_pdf(text: str) -> bytes:
    return text.encode("latin-1", "replace")


class Doc:
    """صفحة A4 واحدة أو أكتر، والمحتوى بيتضاف من فوق لتحت."""

    def __init__(self, margin: float = 36, font: Font | None = None, bold: Font | None = None):
        self.width, self.height = A4
        self.margin = margin
        self.font = font or find_font()
        if self.font is None:
            raise RuntimeError("مفيش خط عربي متاح للـPDF")
        self.bold = bold or find_bold() or self.font
        # خط تاني للأرقام/اللاتيني لو الخط العربي مش فيه حروف لاتينية
        self.latin = self.font if self.font.has(0x41) else (find_latin() or self.font)
        self.fonts = {"F1": self.font, "F3": self.latin}
        if self.bold is not self.font:
            self.fonts["F2"] = self.bold
        self.used: dict = {name: set() for name in self.fonts}
        self.pages: list[list[bytes]] = []
        self.images: list[dict] = []
        self._new_page()

    # -- إدارة الصفحات
    def _new_page(self):
        self.pages.append([])
        self.y = self.height - self.margin

    def new_page(self):
        self._new_page()

    def ensure(self, height: float):
        if self.y - height < self.margin:
            self._new_page()
        return self.y

    @property
    def page(self) -> list:
        if getattr(self, "_target", None) is not None:
            return self.pages[self._target]
        return self.pages[-1]

    def footer_all(self, text: str, size: float = 7.5, color=(0.45, 0.45, 0.45)) -> None:
        """نفس سطر التذييل في كل الصفحات."""
        for index in range(len(self.pages)):
            self._target = index
            self.text(self.width / 2, self.margin - 10, text, size, align="center", color=color)
        self._target = None

    # -- قياس النص
    def _font_name(self, bold: bool) -> str:
        if bold and "F2" in self.fonts:
            return "F2"
        return "F1"

    def _runs(self, body: str, bold: bool) -> list:
        """يقسّم السطر لمقاطع حسب الخط: (اسم الخط، النص)."""
        main_name = self._font_name(bold)
        main_font = self.fonts[main_name]
        latin_name = "F3" if "F3" in self.fonts else main_name
        latin_font = self.fonts[latin_name]
        runs: list[list] = []
        for ch in body:
            code = ord(ch)
            name = main_name
            if not main_font.has(code) and latin_font.has(code):
                name = latin_name
            if runs and runs[-1][0] == name:
                runs[-1][1].append(ch)
            else:
                runs.append([name, [ch]])
        return [(name, "".join(chars)) for name, chars in runs]

    def text_width(self, text: str, size: float, bold: bool = False) -> float:
        total = 0.0
        for name, chunk in self._runs(prepare(text), bold):
            font = self.fonts[name]
            for ch in chunk:
                total += font.width(font.gid(ord(ch))) * size / font.units
        return total

    def wrap(self, text: str, size: float, max_width: float, bold: bool = False) -> list[str]:
        """تقسيم النص لسطور بالعرض المتاح (بالكلمة)."""
        words = str(text or "").split()
        if not words:
            return [""]
        lines, current = [], ""
        for word in words:
            trial = (current + " " + word).strip()
            if self.text_width(trial, size, bold) <= max_width or not current:
                current = trial
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    # -- الرسم
    def text(self, x: float, y: float, text: str, size: float = 10,
             align: str = "right", bold: bool = False, color=(0.06, 0.09, 0.16)) -> None:
        if text is None or str(text) == "":
            return
        body = prepare(text)
        width = self.text_width(text, size, bold)
        if align == "right":
            x = x - width
        elif align == "center":
            x = x - width / 2
        cursor = x
        for name, chunk in self._runs(body, bold):
            font = self.fonts[name]
            gids = []
            for ch in chunk:
                gid = font.gid(ord(ch))
                if not gid:
                    gid = font.gid(0x20)
                gids.append(gid)
                self.used[name].add(gid)
            if not gids:
                continue
            hexed = "".join("%04X" % g for g in gids)
            self.page.append(
                b"BT /" + name.encode() + b" %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td <" %
                (size, color[0], color[1], color[2], cursor, y) + hexed.encode() + b"> Tj ET")
            for ch in chunk:
                cursor += font.width(font.gid(ord(ch))) * size / font.units

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float = 0.7, gray: float = 0.72):
        self.page.append(b"%.2f w %.3f g %.2f %.2f m %.2f %.2f l S" % (width, gray, x1, y1, x2, y2))

    def rect(self, x: float, y: float, w: float, h: float, fill=None, stroke=None, width: float = 0.7):
        ops = b""
        if fill is not None:
            ops += b"%.3f %.3f %.3f rg " % fill
        if stroke is not None:
            ops += b"%.3f %.3f %.3f RG %.2f w " % (stroke[0], stroke[1], stroke[2], width)
        ops += b"%.2f %.2f %.2f %.2f re " % (x, y, w, h)
        ops += b"B" if (fill is not None and stroke is not None) else (b"f" if fill is not None else b"S")
        self.page.append(ops)

    def image(self, path: str, x: float, y: float, w: float, h: float) -> bool:
        """رسم صورة PNG أو JPEG في المستطيل المحدد (مع الحفاظ على النسبة)."""
        try:
            data = Path(path).read_bytes()
        except OSError:
            return False
        info = None
        if data[:2] == b"\xff\xd8":
            meta = _jpeg_size(data)
            if not meta:
                return False
            iw, ih, comps = meta
            name = "/Im%d" % len(self.images)
            self.images.append({"name": name, "data": data, "filter": b"/DCTDecode",
                                "w": iw, "h": ih, "space": b"/DeviceRGB" if comps >= 3 else b"/DeviceGray",
                                "bpc": 8})
            info = (iw, ih, name)
        else:
            rgb = _png_to_rgb(data)
            if not rgb:
                return False
            iw, ih, raw = rgb
            name = "/Im%d" % len(self.images)
            self.images.append({"name": name, "data": zlib.compress(raw), "filter": b"/FlateDecode",
                                "w": iw, "h": ih, "space": b"/DeviceRGB", "bpc": 8})
            info = (iw, ih, name)
        iw, ih, name = info
        scale = min(w / iw, h / ih)
        dw, dh = iw * scale, ih * scale
        self.page.append(b"q %.2f 0 0 %.2f %.2f %.2f cm %s Do Q"
                         % (dw, dh, x + (w - dw) / 2, y + (h - dh) / 2, name.encode()))
        return True

    # -- الحفظ
    def to_bytes(self) -> bytes:
        objects: list[bytes] = []

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        catalog_id = add(b"")  # placeholder، بيتكتب في الآخر
        pages_id = add(b"")
        font_ids = {}
        for name, font in self.fonts.items():
            packed = zlib.compress(font.data, 9)
            file_id = add(b"<< /Length %d /Length1 %d /Filter /FlateDecode >>\nstream\n"
                          % (len(packed), len(font.data)) + packed + b"\nendstream")
            desc_id = add(b"")
            objects[desc_id - 1] = (
                b"<< /Type /FontDescriptor /FontName /%s /Flags 4 /FontBBox [%d %d %d %d] "
                b"/ItalicAngle 0 /Ascent %d /Descent %d /CapHeight %d /StemV 80 /FontFile2 %d 0 R >>"
                % (name.encode(), font.bbox[0], font.bbox[1], font.bbox[2], font.bbox[3],
                   font.ascent, font.descent, int(font.ascent * 0.7), file_id))
            cid_id = add(b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /%s "
                         b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                         b"/FontDescriptor %d 0 R /DW 1000 /W [%s] /CIDToGIDMap /Identity >>"
                         % (name.encode(), desc_id, self._widths_array(font, self.used.get(name, set())).encode()))
            font_ids[name] = add(b"<< /Type /Font /Subtype /Type0 /BaseFont /%s /Encoding /Identity-H "
                                 b"/DescendantFonts [%d 0 R] >>" % (name.encode(), cid_id))
        image_ids = {}
        for img in self.images:
            image_ids[img["name"]] = add(
                b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s "
                b"/BitsPerComponent %d /Filter %s /Length %d >>\nstream\n"
                % (img["w"], img["h"], img["space"], img["bpc"], img["filter"], len(img["data"]))
                + img["data"] + b"\nendstream")
        font_res = b" ".join(b"/%s %d 0 R" % (n.encode(), i) for n, i in font_ids.items())
        xobj_res = b" ".join(b"/%s %d 0 R" % (n[1:].encode(), i) for n, i in image_ids.items())
        resources = b"<< /Font << " + font_res + b" >> /XObject << " + xobj_res + b" >> >>"
        page_ids = []
        for ops in self.pages:
            content = b"\n".join(ops)
            content_id = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
            page_ids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] "
                                b"/Resources %s /Contents %d 0 R >>"
                                % (pages_id, self.width, self.height, resources, content_id)))
        objects[pages_id - 1] = (b"<< /Type /Pages /Count %d /Kids [%s] >>"
                                 % (len(page_ids), b" ".join(b"%d 0 R" % p for p in page_ids)))
        objects[catalog_id - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for index, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % index + body + b"\nendobj\n"
        xref_at = len(out)
        out += b"xref\n0 %d\n" % (len(objects) + 1)
        out += b"0000000000 65535 f \n"
        for offset in offsets:
            out += b"%010d 00000 n \n" % offset
        out += (b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objects) + 1, catalog_id, xref_at))
        return bytes(out)

    def _widths_array(self, font: Font, used_set=None) -> str:
        used = sorted(g for g in (used_set if used_set is not None else self.used) if g)
        if not used:
            return ""
        chunks = []
        for gid in used:
            width = round(font.width(gid) * 1000 / font.units)
            chunks.append("%d [%d]" % (gid, width))
        return " ".join(chunks)

    def save(self, path: str) -> str:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(self.to_bytes())
        return str(path)
