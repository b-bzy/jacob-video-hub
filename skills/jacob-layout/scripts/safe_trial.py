#!/usr/bin/env python3
"""Optional portrait layout study. Never substitutes the project's locked A/B layout."""

import argparse
from fractions import Fraction
import json
from itertools import combinations

PLATFORMS = {"douyin": (1920, 2160), "xiaohongshu": (1440, 2880)}
FORMS = ("right", "stack")


def safe_limits(platform):
    """Project phone Y coordinates to source video at two plausible player offsets."""
    if platform == "douyin":
        h = Fraction(2622 * 1080, 1206)
        top = round(h * Fraction(12, 100))
        bottom = round(h * Fraction(62, 100) - (h - 1920) / 2)
        return (43, top, 929, bottom)
    if platform == "xiaohongshu":
        return (43, 108, 929, 1080)
    raise ValueError("指定 douyin 或 xiaohongshu")


def bounds(rect):
    x, y, w, h = rect
    return (x, y, x + w, y + h)


def outside(rect, limits):
    x, y, r, b = bounds(rect)
    a, c, d, e = limits
    return dict(
        left=max(0, a - x), top=max(0, c - y), right=max(0, r - d), bottom=max(0, b - e)
    )


def overlap(rect, other):
    x, y, r, b = bounds(rect)
    xx, yy, rr, bb = bounds(other)
    return x < rr and y < bb and xx < r and yy < b


def verify(obj):
    w, h = obj["canvas"]
    if obj["study"] != "phone-insets-v1" or obj["approval"] is not False:
        raise ValueError("仅供遮挡试排")
    safe = obj["safe"]
    form = obj["form"]
    if (
        form not in FORMS
        or not 0 <= safe[0] < safe[2] <= w
        or not 0 <= safe[1] < safe[3] <= h
    ):
        raise ValueError("画布或预留范围无效")
    if set(obj["regions"]) != {"nav", "summary", "camera", "board", "caption"}:
        raise ValueError("缺少构图区域")
    for name, rect in obj["regions"].items():
        if min(rect[2:]) <= 0 or any(outside(rect, safe).values()):
            raise ValueError(name + " 超过试排范围")
    for (a, one), (b, two) in combinations(obj["regions"].items(), 2):
        if overlap(one, two):
            raise ValueError(a + " 与 " + b + " 重叠")
    box = obj["regions"]
    camera = box["camera"]
    side = round(w * (302 if form == "right" else 290) / 1080)
    if camera[2:] != [side, side] or not 0 < obj["radius"] < side / 2:
        raise ValueError("人物方窗比例变化")
    a, b = box["summary"], box["board"]
    if form == "right":
        valid = bounds(a)[2] <= camera[0] and bounds(camera)[3] <= b[1]
    else:
        valid = bounds(camera)[2] <= a[0] and bounds(b)[3] <= camera[1]
    if (
        not valid
        or bounds(box["nav"])[3] > min(b[1], camera[1])
        or max(bounds(camera)[3], bounds(b)[3]) > box["caption"][1]
    ):
        raise ValueError("分区顺序变化")
    return obj


def plan(platform, form, profile="preview"):
    if (
        platform not in PLATFORMS
        or form not in FORMS
        or profile not in ("preview", "master")
    ):
        raise ValueError("未知试排选项")
    h, width = PLATFORMS[platform]
    w = 1080 if profile == "preview" else width

    def px(value):
        return round(Fraction(value * w, 1080))

    safe = safe_limits(platform)
    top = safe[1]
    cap = 1194 if platform == "douyin" else 1032

    def rect(x, y, u, v):
        return [px(x), px(y), px(x + u) - px(x), px(y + v) - px(y)]

    regs = dict(nav=rect(76, top + 21, 820, 59), caption=rect(76, cap - 39, 820, 78))
    if form == "right":
        regs.update(
            summary=rect(76, top + 110, 480, 302),
            camera=[px(897) - px(302), px(top + 110), px(302), px(302)],
            board=rect(76, top + 448, 820, 380),
        )
    else:
        regs.update(
            board=rect(76, top + 105, 820, 380),
            camera=[px(76), px(top + 528), px(290), px(290)],
            summary=rect(408, top + 528, 488, 290),
        )
    return verify(
        dict(
            study="phone-insets-v1",
            approval=False,
            platform=platform,
            form=form,
            profile=profile,
            canvas=[w, px(h)],
            safe=[px(i) for i in safe],
            radius=px(44 if form == "right" else 43),
            regions=regs,
            basis="抖音按 1206×2622 贴顶与居中投影取交集。小红书按底部占 25% 压力测试。未作真机确认。",
        )
    )


def audit(subject, platform, profile="preview"):
    template = plan(platform, "right", profile)
    if subject["canvas"] != template["canvas"]:
        raise ValueError("画幅、分辨率不一致")
    return {k: outside(box, template["safe"]) for k, box in subject["regions"].items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=list(PLATFORMS), required=True)
    parser.add_argument("--form", choices=FORMS, required=True)
    parser.add_argument("--profile", choices=["preview", "master"], default="preview")
    args = parser.parse_args()
    print(json.dumps(plan(**vars(args)), indent=2, ensure_ascii=False))
