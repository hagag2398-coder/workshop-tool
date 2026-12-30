"""اختبارات v0.14: المبلغ المردود على جهاز مرفوض بيظهر في كارت الجهاز ووقت التسليم.

السبب: v0.13 كان بيعرض المسترد في الإيصال بس، فالفني ما كانش شايفه على شاشة السجل
قبل ما يسجّل التسليم. تعديل v0.14 كله في الواجهة (index.html)، فالاختبارات دي
بتقرا الواجهة نفسها: بتستخرج دالة extraInfo ودالة deliver وتتأكد من المحتوى.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

INDEX = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")


def js_function(name: str) -> str:
    """نص دالة JavaScript من الواجهة، من غير ما نفترض شكل السطور جواها."""
    m = re.search(r"(?:async )?function " + re.escape(name) + r"\([^)]*\)\s*\{(.*?)\n\}", INDEX, re.S)
    assert m, f"مفيش دالة {name} في الواجهة"
    return m.group(1)


class RefundOnCardTests(unittest.TestCase):
    def test_card_has_a_refund_line(self):
        body = js_function("extraInfo")
        self.assertIn("يترد للعميل", body)

    def test_card_reads_refund_from_insights(self):
        body = js_function("extraInfo")
        self.assertIn("INFO[d.id]", body)
        self.assertIn("refund", body)

    def test_refused_card_hides_price_and_balance(self):
        body = js_function("extraInfo")
        # السعر والباقي لازم يكونوا محجوبين على الجهاز المرفوض
        self.assertGreaterEqual(body.count("!refused"), 2)
        self.assertIn("الباقي", body)

    def test_delivery_confirmation_mentions_the_refund(self):
        body = js_function("deliver")
        self.assertIn("رجّع للعميل", body)
        self.assertIn("refund", body)


if __name__ == "__main__":
    unittest.main()
