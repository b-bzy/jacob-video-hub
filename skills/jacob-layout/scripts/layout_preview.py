"""Render a semantic scene proof or the full-resolution background plate."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from semantic_layout import WALLPAPERS, WALLS, check


def plate(size, style):
    if style["style"] == "macos-desktop":
        with Image.open(WALLS / WALLPAPERS[style["wallpaper"]]["file"]) as source:
            return ImageOps.fit(source.convert("RGB"), size, Image.Resampling.LANCZOS)
    image = Image.new("RGB", size, "white")
    if style["style"] == "freeform-canvas":
        d = ImageDraw.Draw(image)
        scale = min(size) / 1080
        step, radius = round(40 * scale), round(2 * scale)
        for y in range(step // 2, size[1], step):
            for x in range(step // 2, size[0], step):
                d.ellipse(
                    (x - radius, y - radius, x + radius, y + radius), fill="#DCE2E9"
                )
    return image


def proof(
    track,
    frame,
    person=None,
    material=None,
    caption="",
    font=None,
    guides=False,
    only=False,
):
    check(0 <= frame < track["frames"], "帧号越界")

    def active(key):
        return next(r for r in track[key] if r["start_frame"] <= frame < r["end_frame"])

    row, style = active("scenes"), active("backgrounds")
    size = tuple(map(int, track["canvas"].split("x")))
    image = plate(size, style)
    if only:
        return image
    d = ImageDraw.Draw(image)
    paths = [
        font,
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]

    if font:
        check(Path(font).is_file(), "找不到指定字体，不能自动替换")

    def label(area, text, color, fill, snug=False):
        x, y, w, h = (area[k] for k in ("x", "y", "w", "h"))
        f = ImageFont.truetype(
            next((p for p in paths if p and Path(p).is_file()), ""),
            track["caption_font"],
        )
        check(
            len(text.splitlines()) <= 1 and "\n" not in text and "\r" not in text,
            "当前字幕槽只允许单行",
        )
        _, top, _, bottom = d.textbbox((0, 0), text, font=f, anchor="mm")
        check(
            max(abs(top), abs(bottom)) * 2 <= h,
            "文字高度越界，请复核本期字体和字幕位置",
        )
        text_width = d.textlength(text, font=f)
        pad = round(h * 0.19) if snug else 6
        check(text_width + 2 * pad <= w, "文字过长，请拆句或整章改为 separate")
        if fill:
            inset = (w - text_width) / 2 - pad if snug else 0
            d.rounded_rectangle(
                (x + inset, y, x + w - 1 - inset, y + h - 1), radius=h // 7, fill=fill
            )
        d.text((x + w / 2, y + h / 2), text, font=f, anchor="mm", fill=color)

    for key, source in (("content", material), ("presenter", person)):
        area = row[key]
        if not area:
            continue
        x, y, w, h = (area[k] for k in ("x", "y", "w", "h"))
        if source:
            with Image.open(source) as raw:
                layer = ImageOps.exif_transpose(raw).convert("RGBA")
                if key == "presenter":
                    sw, sh = area["source"]
                    check(
                        layer.width * sh == layer.height * sw,
                        "人像实际比例与 presenter_size 不同",
                    )
                    layer = layer.resize((w, h), Image.Resampling.LANCZOS)
                else:
                    layer = ImageOps.contain(layer, (w, h), Image.Resampling.LANCZOS)
                image.paste(
                    layer,
                    (x + (w - layer.width) // 2, y + (h - layer.height) // 2),
                    layer,
                )
        else:
            label(
                area,
                "A" if key == "presenter" else row["mode"],
                "#10213D",
                style["highlight"] if key == "presenter" else "#DEF0FF",
            )
    if caption:
        chip = None
        if style["style"] == "macos-desktop":
            chip = "#122038" if style["ink"] == "#FFFFFF" else "#F6FAFF"
        label(row["subtitle"], caption, style["ink"], chip, True)
    if guides:
        for key, b in [
            ("safe", track["safe_area"]),
            ("content", row["content"]),
            ("presenter", row["presenter"]),
            ("subtitle", row["subtitle"]),
            ("nav", track["progress_bar"] if row["show_nav"] else None),
        ]:
            if b:
                x, y, w, h = (b[k] for k in ("x", "y", "w", "h"))
                d.rectangle(
                    (x, y, x + w - 1, y + h - 1),
                    outline="#C96642" if key == "safe" else "#2179AB",
                    width=3,
                )
    return image


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("--canvas", required=True)
    p.add_argument("--frame", type=int, default=0)
    p.add_argument("--presenter", type=Path)
    p.add_argument("--content", type=Path)
    p.add_argument("--caption", default="")
    p.add_argument("--font")
    p.add_argument("--guides", action="store_true")
    p.add_argument("--background-only", action="store_true")
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    track = json.loads(a.plan.read_text(encoding="utf-8"))[a.canvas]
    im = proof(
        track,
        a.frame,
        a.presenter,
        a.content,
        a.caption,
        a.font,
        a.guides,
        a.background_only,
    )
    with a.output.open("xb") as f:
        im.save(f, format="PNG")
