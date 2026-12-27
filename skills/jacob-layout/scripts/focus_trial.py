#!/usr/bin/env python3
"""Optional two-state phone study. Derive both states from the same inset geometry."""

import argparse
import json
from itertools import combinations

from safe_trial import FORMS, PLATFORMS, outside, overlap, plan


def verify(schedule):
    """Return an unchanged reference schedule or reject ambiguous layer ownership."""
    frames = schedule["frames"]
    a, b = schedule["illustration"]
    if not (all(type(x) is int for x in (a, b, frames)) and 0 < a < b < frames):
        raise ValueError("需完整的讲者、图解和收尾，时点用正文整数帧")
    if schedule["approval"] is not False or schedule["study"] != "focus-trial-v1":
        raise ValueError("试排不能授予审批")
    basis = plan(schedule["platform"], schedule["form"], schedule["profile"])
    if any(schedule[k] != basis[k] for k in ("canvas", "safe", "radius")):
        raise ValueError("试排画布、预留或圆角有变")
    parts = schedule["parts"]
    if len(parts) != 3 or [p["span"] for p in parts] != [[0, a], [a, b], [b, frames]]:
        raise ValueError("时间表须从正文首帧连续覆盖至末帧")
    for p, kind in zip(parts, ("camera", "drawing", "camera")):
        regs = p["regions"]
        if p["motion"] != kind or ("camera" in regs) != (kind == "camera"):
            raise ValueError("同一时间只能有讲者或图解一处动态内容")
        if kind == "camera" and regs != basis["regions"]:
            raise ValueError("讲者回场必须回到同一位置")
        if kind == "drawing" and set(regs) != {"nav", "caption", "summary", "board"}:
            raise ValueError("演示环节只能保留章节、台词、提示语和图解")
        for key in ("nav", "caption", "board"):
            if regs[key] != basis["regions"][key]:
                raise ValueError("讲解与演示的其他位置应保持不动")
        if kind == "drawing" and regs["summary"] != centered(basis):
            raise ValueError("提示语必须居中承接人物区")
        for r in regs.values():
            if min(r[2:]) <= 0 or any(outside(r, basis["safe"]).values()):
                raise ValueError("超出预留范围")
        if any(overlap(one, two) for one, two in combinations(regs.values(), 2)):
            raise ValueError("文字、人物或图解重叠")
    return schedule


def centered(basis):
    x, _, width, _ = basis["regions"]["board"]
    _, top, _, height = basis["regions"]["summary"]
    return [x, top, width, height]


def schedule(platform, form, profile, frames, start, stop):
    basis = plan(platform, form, profile)

    def part(a, b, mode):
        regions = {k: list(v) for k, v in basis["regions"].items()}
        if mode == "drawing":
            del regions["camera"]
            regions["summary"] = centered(basis)
        return {"span": [a, b], "motion": mode, "regions": regions}

    return verify(
        {
            **{k: v for k, v in basis.items() if k not in ("regions", "study")},
            "frames": frames,
            "study": "focus-trial-v1",
            "illustration": [start, stop],
            "parts": [
                part(0, start, "camera"),
                part(start, stop, "drawing"),
                part(stop, frames, "camera"),
            ],
        }
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--platform", choices=PLATFORMS, required=True)
    cli.add_argument("--form", choices=FORMS, required=True)
    cli.add_argument("--profile", choices=("preview", "master"), default="preview")
    for key in ("frames", "start", "stop"):
        cli.add_argument("--" + key, type=int, required=True)
    print(json.dumps(schedule(**vars(cli.parse_args())), ensure_ascii=False, indent=2))
