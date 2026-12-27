"""Check an actual shot table and captions before laying out the two portrait views."""

import csv
from fractions import Fraction
import re

from PIL import Image, ImageDraw, ImageFont

from check_plan import require
from layout_render import inside, geometry
from shadow import sha
from workflow_project import save


def check_sheet(recipe, sheet, srt, case, sub, chapters):
    for file, key in ((sheet, "sheet"), (srt, "srt")):
        require(
            sha(file) == recipe[key + "_sha256"],
            f"{file.name} 已变更，需重新核对入点、原话和布局",
        )
    vertical = srt.with_name(srt.name.replace("横屏", "竖屏"))
    script = sheet.with_name("剪辑稿_4K版.md")
    require(
        sha(vertical) == recipe["vertical_sha256"]
        and sha(script) == recipe["script_sha256"],
        "竖版字幕或定剪稿已更换，需复核封面与本镜",
    )
    with sheet.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    targets = [r for r in rows if r["镜号"] == recipe["id"]]
    require(len(targets) == 1, "镜号缺失或重复")
    row = targets[0]
    rate = Fraction(sub["fps"])
    start = case["start"]
    frames = case["frames"]
    t = recipe["timing"]
    window = [
        round(Fraction(row[k]) * rate) - start
        for k in ("起始秒", "结束秒", "视觉入点", "视觉出点")
    ]
    require(window == [0, frames, t["in"], t["out"]], "原稿和本镜入出点不符")
    require(row["问题"] == "".join(recipe["opening"]), "主板问题与文稿不符")
    require(
        any(r["镜号"] == "S06" and recipe["closing"][1] in r["口播"] for r in rows),
        "结论缺原稿依据",
    )

    def time(value):
        h, m, s = value.replace(",", ".").split(":")
        return round((3600 * int(h) + 60 * int(m) + Fraction(s)) * rate) - start

    spoken = []
    for part in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip()):
        num, stamp, *lines = part.splitlines()
        a, b = map(time, stamp.split(" --> "))
        if 0 <= a < frames:
            spoken.append([int(num), a, b, "".join(lines)])
    require(
        [r[-1] for r in spoken] == [w.strip() for w in row["口播"].split("/")],
        "稿件和字幕文案不一致",
    )
    require(
        [r[1:] for r in spoken]
        == [
            [round(c["start"] * rate), round(c["end"] * rate), c["text"]]
            for c in sub["cues"]
        ],
        "字幕区间或文字不一致",
    )
    require(
        [r[1] for r in spoken]
        == [0, t["opening_line2"], t["in"], t["panel"], 206, t["focus"], t["out"]],
        "章节、交接和句级时机不符",
    )
    require(
        [round(c["start"] * rate) for c in chapters["chapters"]]
        == [0, t["panel"], t["focus"]],
        "章节错位",
    )
    cover_shift = []
    for part in re.split(r"\n\s*\n", vertical.read_text(encoding="utf-8-sig").strip()):
        num, stamp, *lines = part.splitlines()
        a, b = map(time, stamp.split(" --> "))
        if 1 <= a < frames + 1:
            cover_shift.append([int(num), a - 1, b - 1, "".join(lines)])
    require(cover_shift == spoken, "竖屏封面多一帧，归一后字幕不符")
    md = re.sub(r"[^\u4e00-\u9fff]", "", script.read_text())
    require("".join(z[3] for z in spoken) in md, "本镜七句与定剪稿不符")
    q = recipe["shot"]
    require(
        q["shot"] == row["镜号"]
        and q["start"] == t["in"]
        and q["frames"] == t["out"] - t["in"],
        "线稿入出点须匹配镜头表",
    )
    require(
        [[c["frame"] + q["start"], c["word"]] for c in q["beats"]]
        == [[z[1], z[3]] for z in spoken[2:6]],
        "线稿触发与原话不一致",
    )
    return {
        "id": row["镜号"],
        "question": row["问题"],
        "source_frame": start,
        "vertical_source_frame": start + 1,
        "vertical_srt_sha256": sha(vertical),
        "script_sha256": sha(script),
        "local_frame_range": window[:2],
        "illustration": window[2:],
        "manuscript": row["选择依据"],
        "cues": spoken,
        "sheet_sha256": sha(sheet),
        "srt_sha256": sha(srt),
        "scope": "按横版定剪句级字幕和分镜原稿就近取整。未替代逐词实听。",
    }


def word_focus(anchor, checked, shot, source):
    """Select only a heard keyword, without moving sentence boundaries or pen events."""
    matching = [z for z in checked["cues"] if z[0] == anchor["cue"]]
    require(
        len(matching) == 1
        and anchor["trigger"] in matching[0][3]
        and anchor["shot"] == checked["id"] == shot["shot"]
        and anchor["source_sha256"] == source,
        "对词证据属于另一镜或另一版本",
    )
    _, a, b, words = matching[0]
    start, end = anchor["range"]
    frame = anchor["frame"]
    require(a <= start <= frame < end <= b and abs(frame - start) <= 2, "对词时点越界")
    require(
        any(
            beat["word"] == words and beat["frame"] + shot["start"] == a
            for beat in shot["beats"]
        ),
        "对词结果未对应分镜原话",
    )
    stroke = shot["strokes"][anchor["linked_stroke"]]["span"]
    require(
        shot["start"] + stroke[0] <= frame < shot["start"] + stroke[1],
        "岗位高亮需落在本镜交接连线期间",
    )
    return frame


def plate(plan, recipe, at, font):
    w, h = map(int, plan["canvas"].split("x"))
    portrait = plan["layout"] != "horizontal"
    if portrait:
        geometry(plan)
    scale = w / (1080 if portrait else 1920)

    def px(z):
        return round(z * scale)

    if portrait:
        main, lower = plan["a"]["boxes"]
        top = plan["stage"]
    else:
        lower = plan["board"]
        top = dict(lower, radius=px(26))
    image = Image.new("RGB", (w, h), "#F2EEE3")
    draw = ImageDraw.Draw(image)

    def rect(box):
        return (box["x"], box["y"], box["x"] + box["w"] - 1, box["y"] + box["h"] - 1)

    draw.rounded_rectangle(
        rect(top), top["radius"], fill="#FFFCF4", outline="#E0DCCF", width=px(2)
    )
    ink = "#193832"
    teal = "#087F76"
    t = recipe["timing"]
    recorded = []

    def text(box, position, words, size, color, bold=False, anchor="lm"):
        face = ImageFont.truetype(str(font), px(size), index=2 if bold else 0)
        bbox = draw.textbbox(position, words, font=face, anchor=anchor)
        l, u, r, b = bbox
        require(inside(dict(x=l, y=u, w=r - l, h=b - u), box), "主板文字越界 " + words)
        draw.text(position, words, font=face, anchor=anchor, fill=color)
        recorded.append([words, bbox])

    focus = []
    if portrait and recipe.get("sequence"):
        moment = next(item for item in reversed(recipe["sequence"]) if item["at"] <= at)
        left = main["x"]
        y = main["y"] + (main["h"] - px(423)) // 2
        text(main, (left + px(9), y + px(32)), moment["heading"], 43, "#795131", True)
        line_left = recorded[-1][1][2] + px(27)
        require(line_left < left + main["w"] - px(6), "分类标题过长")
        draw.line(
            (line_left, y + px(31), left + main["w"] - px(6), y + px(31)),
            fill="#D3CDBD",
            width=px(3),
        )
        require(len(moment["rows"]) == 3 and 0 <= moment["active"] <= 3, "三行主板缺项")
        for i, (label, value) in enumerate(moment["rows"], 1):
            active = i == moment["active"]
            row = dict(x=left, y=y + px(76 + 120 * (i - 1)), w=main["w"], h=px(106))
            require(inside(row, main), "三行主板越界")
            draw.rounded_rectangle(
                rect(row), radius=px(16), fill=teal if active else "#EFEEE5"
            )
            focus.append(list(row.values()))
            cy = row["y"] + row["h"] // 2
            text(row, (left + px(18), cy), label, 58, "white" if active else ink, True)
            draw.line(
                (left + px(165), cy - px(23), left + px(165), cy + px(23)),
                fill="#AADDD0" if active else "#CBCDC4",
                width=px(2),
            )
            text(row, (left + px(196), cy), value, 52, "white" if active else "#425951")
    elif portrait:
        left = main["x"]
        y = main["y"] + (main["h"] - px(407)) // 2
        text(main, (left + px(9), y + px(34)), recipe["heading"], 42, "#795131", True)
        draw.line(
            (left + px(206), y + px(35), left + main["w"] - px(6), y + px(35)),
            fill="#D3CDBD",
            width=px(3),
        )
        for i, (role, meaning) in enumerate(recipe["roles"]):
            active = (at >= t["focus"]) == bool(i)
            row = dict(x=left, y=y + px(89 + 168 * i), w=main["w"], h=px(147))
            require(inside(row, main), "分工标签超出左上区")
            draw.rounded_rectangle(
                rect(row), radius=px(20), fill=teal if active else "#EFEEE5"
            )
            focus.append(list(row.values()))
            center = row["y"] + row["h"] // 2
            text(
                row, (left + px(20), center), role, 65, "white" if active else ink, True
            )
            draw.line(
                (left + px(177), center - px(30), left + px(177), center + px(30)),
                fill="#AADDD0" if active else "#CBCDC4",
                width=px(2),
            )
            text(
                row,
                (left + px(199), center),
                meaning,
                56,
                "white" if active else "#425951",
            )
    if at < t["in"] or at >= t["out"]:
        opening = at < t["in"]
        line1, line2 = recipe["opening" if opening else "closing"]
        x = lower["x"] + lower["w"] // 2
        y = lower["y"] + lower["h"] // 2
        gap = px(58 if plan["layout"] == "vertical" else 49)
        text(lower, (x, y - gap), line1, 65, ink, False, "mm")
        if not opening or at >= t["opening_line2"]:
            text(
                lower,
                (x, y + gap),
                line2,
                81 if plan["layout"] == "vertical" else 73,
                teal,
                True,
                "mm",
            )
    return image, recorded, focus


def plates(d, plan, recipe, font, n, fps):
    t = recipe["timing"]
    if recipe.get("sequence"):
        events = [e["at"] for e in recipe["sequence"]]
        require(
            events[0] == 0
            and all(a < b for a, b in zip(events, events[1:]))
            and events[-1] < n
            and 0 < t["opening_line2"] < t["in"] < t["out"] < n,
            "主板时间轴冲突",
        )
        pts = sorted({*events, t["opening_line2"], t["in"], t["out"], n})
    else:
        pts = [0, t["opening_line2"], t["in"], t["focus"], t["out"], n]
    require(all(a < b for a, b in zip(pts, pts[1:])), "主板时段有误")
    rows = ["ffconcat version 1.0"]
    evidence = []
    for a, b in zip(pts, pts[1:]):
        im, words, regions = plate(plan, recipe, a, font)
        name = f"plate-{a}.png"
        im.save(d / name)
        rows.extend(
            [
                f"file {name}",
                f"option framerate {fps}",
                f"duration {float((b - a) / fps):.9f}",
            ]
        )
        evidence.append(
            {"span": [a, b], "content": words, "focus": regions, "file": name}
        )
    rows.extend([f"file {name}", f"option framerate {fps}"])
    path = d / "plates.ffconcat"
    path.write_text("\n".join(rows) + "\n")
    save(d / "主板排版.json", evidence)
    return path, regions
