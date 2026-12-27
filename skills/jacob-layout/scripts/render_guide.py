#!/usr/bin/env python3
"""Render the four-panel Jacob-layout guide (pure Pillow).

    python3 render_guide.py --out ../assets/layout_guide.png
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
import sys

sys.path.insert(0, str(HERE))
import jacob_layout as jl  # noqa: E402

BG = "#F3EEE2"
INK = "#26332D"
MUTED = "#647064"
PAPER = "#FFFDF6"
LINE = "#A9A28F"
PROGRESS = "#F2D989"
PROGRESS_LINE = "#B89851"
BLUE = "#C6DCEF"
BLUE_LINE = "#527A9F"
BLUE_INK = "#244E72"
MINT = "#C4E8DB"
MINT_LINE = "#1D7C6B"
MINT_INK = "#124F45"
SALMON = "#F4CABA"
SALMON_LINE = "#B37C67"


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        ("/System/Library/Fonts/STHeiti Medium.ttc", 0) if bold else ("/System/Library/Fonts/STHeiti Light.ttc", 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/System/Library/Fonts/PingFang.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ]
    for path, index in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size, index=index)
            except OSError:
                continue
    return ImageFont.load_default()


def center_text(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str,
                font: ImageFont.FreeTypeFont, fill: str = INK) -> None:
    draw.multiline_text(xy, text, font=font, fill=fill, anchor="mm",
                        align="center", spacing=5)


def scale_rect(box: dict, sx: float, ox: int, oy: int, resize: float = 1.0) -> tuple[int, int, int, int]:
    return (
        int(round(ox + box["x"] * sx)),
        int(round(oy + box["y"] * sx)),
        int(round(ox + (box["x"] + box["w"]) * sx)),
        int(round(oy + (box["y"] + box["h"]) * sx)),
    )


def draw_panel(canvas: Image.Image, draw: ImageDraw.ImageDraw, plan: dict,
               ox: int, oy: int, scale: float) -> None:
    W, H = plan["canvas"]["w"], plan["canvas"]["h"]
    sx = scale
    pw, ph = int(round(W * sx)), int(round(H * sx))

    # Canvas + shadow.
    draw.rounded_rectangle((ox + 5, oy + 5, ox + pw + 5, oy + ph + 5), radius=28, fill="#D8D1C1")
    draw.rounded_rectangle((ox, oy, ox + pw, oy + ph), radius=28, fill="#E7E0D2", outline="#C8BEAB", width=2)

    # Progress band.
    prog = scale_rect(plan["progress"], sx, ox, oy)
    draw.rounded_rectangle(prog, radius=18, fill=PROGRESS, outline=PROGRESS_LINE, width=2)
    center_text(draw, ((prog[0] + prog[2]) / 2, (prog[1] + prog[3]) / 2),
                "进 度 条", load_font(max(16, round(34 * sx / 0.41)), bold=True), "#6B5427")

    # Stage (A frame).
    stage = scale_rect(plan["stage"], sx, ox, oy)
    draw.rounded_rectangle(stage, radius=max(14, int(plan["stage"]["radius"] * sx)),
                           fill=PAPER, outline=LINE, width=2)

    # A content boxes.
    for box in plan["a"]["boxes"]:
        rect = scale_rect(box, sx, ox, oy)
        draw.rounded_rectangle(rect, radius=max(10, int(22 * sx / 0.41)),
                               fill=BLUE, outline=BLUE_LINE, width=2)
        name = "A 主内容" if box["name"] == "a_full" else "A 主内容"
        label = f"{name}\n{box['w']}×{box['h']}"
        center_text(draw, ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2),
                    label, load_font(max(15, round(32 * sx / 0.41)), bold=True), BLUE_INK)

    # B square and guard.
    if plan["b"]:
        b = scale_rect(plan["b"], sx, ox, oy)
        draw.rounded_rectangle(b, radius=max(14, int(plan["b"]["radius"] * sx)),
                               fill=MINT, outline=MINT_LINE, width=3)
        center_text(draw, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2 - 10),
                    "B", load_font(max(24, round(56 * sx / 0.41)), bold=True), MINT_INK)
        center_text(draw, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2 + 35),
                    f"{plan['b']['w']}×{plan['b']['h']}",
                    load_font(max(17, round(29 * sx / 0.41)), bold=True), MINT_INK)

    # Subtitle band.
    sub = scale_rect(plan["subtitle"], sx, ox, oy)
    draw.rounded_rectangle(sub, radius=18, fill=SALMON, outline=SALMON_LINE, width=2)
    center_text(draw, ((sub[0] + sub[2]) / 2, (sub[1] + sub[3]) / 2),
                "台 词", load_font(max(16, round(34 * sx / 0.41)), bold=True), "#6C3C2D")

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE.parent / "assets" / "layout_guide.png"))
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (1960, 1270), BG)
    d = ImageDraw.Draw(img)

    title_font = load_font(62, True)
    sub_font = load_font(25)
    head_font = load_font(25, True)
    note_font = load_font(23)
    small_font = load_font(19)

    d.text((58, 34), "Jacob-layout", font=title_font, fill=INK)
    d.text((62, 111), "竖屏双区版式 · 抖音 9:16 / 小红书 3:4 · A 型与 A+B 型",
           font=sub_font, fill=MUTED)
    d.text((1902, 53), "1080 宽排版基准", font=head_font, fill=INK, anchor="ra")
    d.text((1902, 91), "高清宽 2160 / 2880", font=small_font, fill=MUTED, anchor="ra")

    scale = 0.41
    xs = [58, 58 + 443 + 31, 58 + (443 + 31) * 2, 58 + (443 + 31) * 3]
    top = 202
    order = [
        ("douyin", "a", "抖音 9:16 · A 型"),
        ("douyin", "b", "抖音 9:16 · A+B 型"),
        ("xiaohongshu", "a", "小红书 3:4 · A 型"),
        ("xiaohongshu", "b", "小红书 3:4 · A+B 型"),
    ]
    for x, (platform, variant, heading) in zip(xs, order):
        d.text((x, 161), heading, font=head_font, fill=INK)
        draw_panel(img, d, jl.plan(platform, variant), x, top, scale)

    # Footer. Kept in the image so the reference itself carries the calculation.
    y0 = 1000
    d.rounded_rectangle((58, y0, 1902, y0 + 236), radius=22, fill="#EAE3D5", outline="#CEC3B0", width=2)
    d.text((84, y0 + 20), "固定骨架（不得逐条改数值）", font=head_font, fill=INK)
    lines = [
        "① 先选画布：抖音 1080×1920（9:16），小红书 1080×1440（3:4）；两版单独排版，不互相裁切。",
        "② B 永远按宽度算：边长 0.40W=432，顶边 0.30W=324，右齐 A 外框；3:4 也不许压扁。",
        "③ A 的正文避开 B：上方只排左侧 506 宽，B 下方排满 826 宽；B 四周留 26px 净空。",
        "④ 容量账：B 把 A 的有效正文面积压到 9:16 的 82.5% / 3:4 的 74.0% — 3:4 密集板改回 A 型。",
        "⑤ 顶部进度条 / 底部台词带各自锁区；平台右侧按钮与底部信息区，发布前仍须叠真机 UI 复核。",
    ]
    for i, line in enumerate(lines):
        d.text((86, y0 + 66 + i * 31), line, font=note_font, fill=INK if i < 4 else MUTED)
    d.text((1900, 1250), "jacob-layout · v1.0 · 依据用户标注图归一", font=small_font,
           fill="#708073", anchor="ra")

    img.save(out)
    print(out)


if __name__ == "__main__":
    main()
