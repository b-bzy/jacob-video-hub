"""Check the actual independent processor without changing a user's subtitles."""

import sys
import unittest
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME / "scripts"))
from run import process


class Meaning(unittest.TestCase):
    def check(self, spoken, display, expected):
        data = {
            "schema": 1,
            "fps": "30",
            "frames": 30,
            "words": [[0, 1, spoken]],
            "cues": [{"start": 0, "end": 1, "text": display}],
        }
        result = process(data, None)
        self.assertEqual(result["status"], expected)
        self.assertEqual(data["words"][0][2], spoken)
        self.assertEqual(data["cues"][0]["text"], display)
        if expected == "blocked":
            self.assertEqual(result["issues"][0][:2], [1, "核对数字与限定语"])

    def test_qualifiers_and_negation(self):
        for original, display in (
            ("三千多次播放", "三千次播放"),
            ("三千余次", "三千次"),
            ("超过3000次", "3000次"),
            ("不可能再发", "可能再发"),
            ("不推荐", "推荐"),
            ("不是三类", "是三类"),
            ("没拿到", "拿到"),
            ("一个也发不出去", "一个也发得出去"),
            ("发出去了", "没发出去"),
            ("可能没有那么专业", "可能那么专业"),
        ):
            with self.subTest(original=original):
                self.check(original, display, "blocked")

    def test_unit_sign_and_scale(self):
        for original, display in (
            ("上升3%", "上升3个百分点"),
            ("-23.5%", "+23.5%"),
            ("只有四篇", "只有四次"),
            ("30万", "30亿"),
            ("2小时", "2分钟"),
            ("5到10人", "5到10家"),
            ("三百二十万", "三百二十亿"),
            ("第九类", "第六类"),
            ("1.5万", "15万"),
            ("3秒", "3毫秒"),
        ):
            with self.subTest(original=original):
                self.check(original, display, "blocked")

    def test_oral_display_is_not_verbatim(self):
        for original, display in (
            ("三千多个的一个播放量", "三千多次播放"),
            ("实际上总体上", "总体上"),
            ("大约７．５％", "大约7.5%"),
            ("我先讲第一类", "先讲第一类"),
            ("3.5 万元", "3.5万元"),
            ("−1,000人", "-1000人"),
            ("可能就没有那么的专业", "可能就没有那么专业"),
            ("三千多次", "三千多次。"),
        ):
            with self.subTest(original=original):
                self.check(original, display, "awaiting_review")
