#!/usr/bin/env python3
"""Render the chapter timeline as a transparent animated overlay."""

import argparse
import hashlib
from bisect import bisect_right
from functools import lru_cache
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

from layout_plan import LAYOUTS, plan_layout, vertical_layout
from raccoon_motion import PET_CARD, event_sprites, pet_pose, pet_position, plan_pet

from ip_motion import BASE, CARD, PEOPLE, choreography, choose_style, pose_at, sprite_at, work_seed

CARD_FILE = CARD / "card.json"
CONFIG = json.loads(CARD_FILE.read_text(encoding="utf-8")) if CARD_FILE.is_file() else None
DEFAULT_STYLE = "line"
STYLES = (CONFIG or {}).get("styles", {}).copy()
if (PET_CARD / "card.json").is_file():
    STYLES["raccoon"] = json.loads((PET_CARD / "card.json").read_text(encoding="utf-8"))

INK = "#263a37"
MUTED = "#566866"
ACCENT = "#b34c32"
PAPER = "#fff9ef"
LINE = "#b8b6a4"
ACTIVE_BG = "#fae1ce"
DONE_BG = "#e4ebe0"
FONT_FALLBACKS = (
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)


def chapter_position(starts, duration, time):
    time = max(0, min(time, duration))
    chapter = bisect_right(starts, time) - 1
    end = starts[chapter + 1] if chapter + 1 < len(starts) else duration
    fraction = (time - starts[chapter]) / (end - starts[chapter])
    return chapter, (chapter + fraction) / len(starts)


def walking_character(draw, x, ground, size, travelled):
    """Walk forward in short cycles driven by distance along the rail."""
    unit = size / 70
    stride = 37 * unit
    phase = (travelled / stride) % 1
    bob = 1.9 * (1 - math.cos(4 * math.pi * phase))
    step_back = 2 * math.pi * phase
    line_width = max(2, round(2.6 * unit))

    def point(px, py):
        return x + px * unit, ground + py * unit

    def curve(points, color=INK, width=line_width):
        pts = [point(px, py) for px, py in points]
        draw.line(pts, fill=color, width=width, joint="curve")
        for cx, cy in (pts[0], pts[-1]):
            radius = width / 2
            draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=color)

    def ellipse(x0, y0, x1, y1, fill, outline=None):
        draw.ellipse((*point(x0, y0), *point(x1, y1)), fill=fill, outline=outline, width=line_width)

    def foot(offset):
        half = (phase + offset) % 1
        if half < 0.56:
            return 10 - 20 * half / 0.56, -1
        swing = (half - 0.56) / 0.44
        return -10 + 20 * (swing * swing * (3 - 2 * swing)), -1 - 8 * math.sin(math.pi * swing)

    ellipse(-19, -3, 19, 3, "#dccbb6")
    for offset, color in ((0.5, MUTED), (0, INK)):
        fx, fy = foot(offset)
        curve([(-2, -23 - bob), (fx * 0.40 + 2, (fy - 24 - bob) / 2), (fx, fy)], color)
        curve([(fx - 2, fy), (fx + 5, fy), (fx + 8, fy + 1)], color, line_width + 1)

    back_arm = math.sin(step_back + math.pi)
    curve([(1, -37 - bob), (back_arm * 10, -29 - bob), (back_arm * 13 + 3, -22 - bob)], MUTED)
    draw.polygon([point(*p) for p in [(-8, -41 - bob), (8, -41 - bob), (9, -24 - bob),
                 (-10, -24 - bob)]], fill="#def0db")
    curve([(-8, -41 - bob), (-10, -24 - bob), (9, -24 - bob), (8, -41 - bob)])
    arm = math.sin(step_back)
    curve([(-5, -37 - bob), (-4 + arm * 9, -29 - bob), (1 + arm * 12, -23 - bob)])

    ellipse(-18, -69 - bob, 19, -39 - bob, "#ffe7cf", INK)
    curve([(-18, -56 - bob), (-14, -63 - bob), (-8, -65 - bob), (2, -65 - bob),
           (10, -63 - bob), (17, -58 - bob)])
    curve([(-8, -66 - bob), (-8, -73 - bob), (-3, -69 - bob), (-1, -74 - bob),
           (4, -69 - bob)])
    ellipse(-4, -56 - bob, 4, -48 - bob, "#ffe7cf", INK)
    ellipse(8, -56 - bob, 16, -48 - bob, "#ffe7cf", INK)
    curve([(4, -53 - bob), (8, -53 - bob)], INK, max(1, line_width - 1))
    ellipse(-1, -53 - bob, 1, -51 - bob, INK)
    ellipse(11, -53 - bob, 13, -51 - bob, INK)
    curve([(8, -45 - bob), (11, -44 - bob), (13, -45 - bob)], ACCENT, max(1, line_width - 1))


class ChapterOverlay:
    def __init__(self, width, height, chapters, duration, font_path=None, *, style=DEFAULT_STYLE, clear=False,
                 motion="auto", seed=None, highlights=(), interactive=True, large_labels=False):
        self.width, self.height = width, height
        self.names = [str(chapter.get("short_name") or chapter["name"]).strip() for chapter in chapters]
        self.starts = [float(chapter["start"]) for chapter in chapters]
        self.duration = duration
        if (not 3 <= len(chapters) <= 7 or any(not name for name in self.names)
                or not math.isfinite(duration) or duration <= 0
                or any(not math.isfinite(start) for start in self.starts)
                or self.starts[0] != 0 or self.starts[-1] >= duration
                or any(a >= b for a, b in zip(self.starts, self.starts[1:]))):
            raise ValueError("需要 3–7 个有名称的章节，从 0 秒开始且切点递增")
        self.font_path = font_path or next((f for f in FONT_FALLBACKS if Path(f).is_file()), None)
        if self.font_path is None:
            raise ValueError("请用 --font 提供支持中文的字体")
        if seed is None:
            seed = json.dumps([chapters,float(duration)],sort_keys=True,ensure_ascii=False)
        if style == "auto":
            if not PEOPLE:
                raise ValueError("自动选人像需要本地个人 IP 图集")
            style = choose_style(style,seed)
        self.plan = None
        if style in PEOPLE:
            self.plan = choreography(style,seed,chapters,duration,motion,highlights,interactive)
        elif style == "raccoon" and motion == "auto":
            if interactive:
                self.plan = plan_pet(self.starts,duration)
                self.plan["skipped_highlights"] = list(highlights)
        elif motion!="auto" or highlights:
            raise ValueError("当前角色不支持个人 IP 动作")
        self.style, self.clear = style, clear
        self.skin = None
        if style != "line":
            if style not in STYLES:
                raise ValueError("此 IP 卡片不可用，请检查 Jacob-cut 的 assets/boxing")
            self.skin = STYLES[style]
            if style not in PEOPLE:
                self.load_cycle()
        self.pad = round(height * (self.skin.get("inset", .31 if self.plan else .21) if self.skin else .23))
        self.rail_length = width - 2 * self.pad
        self.rail_y = round(height * (0.665 if self.skin else 0.585))
        self.width_per_chapter = self.rail_length / len(chapters)
        self.text_y = round(height * (0.835 if self.skin else 0.785))
        self.mark_radius = max(2, round(height * 0.026))
        self.stroke_width = max(1, round(height * 0.015))
        self.gait_size = height * 0.44
        labels = [f"{i:02} {name}" for i,name in enumerate(self.names,1)]
        if self.skin and self.skin.get("motion") == "crawl" and len(chapters) >= 6:
            labels = [f"{i} {name}" for i,name in enumerate(self.names,1)]
        allowed = self.width_per_chapter - height * .086
        for size in range(round(height * (.232 if large_labels else .163)), math.ceil(height * .097)-1, -1):
            font = self.font(size)
            if all(font.getlength(label) <= allowed for label in labels):
                self.labels = [(label, font) for label in labels]
                break
        else:
            raise ValueError("章节名太长，请在章节表填写 short_name")

    def load_cycle(self):
        method = Image.Resampling.NEAREST if self.skin["pixel"] else Image.Resampling.LANCZOS
        directory = PET_CARD if self.style == "raccoon" else CARD
        path = directory / self.skin.get("atlas", f"{self.style}.png")
        with Image.open(path) as atlas:
            if atlas.width != atlas.height or atlas.width % 4 or atlas.mode != "RGBA":
                raise ValueError("进度条需要 4×4 透明动作图集")
            tile = atlas.width // 4
            # Use a single registration window so the paws stay on the rail.
            l,t,r,b = self.skin.get("viewport", (0,0,tile,tile))
            count = self.skin.get("frames",16)
            if not (0 <= l < r <= tile and 0 <= t < b <= tile and 1 <= count <= 16):
                raise ValueError("动作帧范围无效")
            scale = self.height * self.skin.get("scale",.66) / tile
            size = (round((r-l)*scale), round((b-t)*scale))
            self.cycle = []
            for i in range(count):
                x,y = (i%4)*tile, (i//4)*tile
                self.cycle.append(atlas.crop((x+l,y+t,x+r,y+b)).resize(size,method))

    def character_position(self, time, progress):
        if self.style == "raccoon" and self.plan:
            progress = pet_position(self.plan, time)
        return self.pad + progress * self.rail_length

    def walk(self, image, time, pos):
        if self.style == "raccoon" and self.plan:
            period = .60 if self.width > 6*self.height else 26/34
            _,index,_ = pet_pose(self.plan,time,period)
            if index < 8:
                sprite = self.cycle[index]
            else:
                sprite = event_sprites(self.skin["atlas"],self.skin["event_atlas"],self.height)[index]
        elif self.plan:
            chapter,_=chapter_position(self.starts,self.duration,time)
            action,phase=pose_at(self.plan,chapter,time-self.starts[chapter],time)
            sprite=sprite_at(self.style,action,phase,round(self.height*.665))
            # Shoes land at 485/500 of the atlas unit. Align that plane to the rail.
            image.alpha_composite(sprite,(round(pos-sprite.width/2),self.rail_y-round(.97*sprite.height)))
            return
        else:
            seconds = 1.0
            if self.skin.get("motion") == "crawl":
                seconds = .60 if self.width > 6*self.height else 26/34
            count = len(self.cycle)
            sprite = self.cycle[int(max(0,time)*count/seconds) % count]
        image.alpha_composite(sprite, (round(pos-sprite.width/2),self.rail_y-sprite.height))

    @lru_cache(maxsize=24)
    def font(self, size):
        return ImageFont.truetype(self.font_path, size)

    @lru_cache(maxsize=7)
    def chapter_card(self, active):
        w, h = self.width, self.height
        image = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(image)
        if self.skin:
            if not self.clear:
                d.rounded_rectangle((0,0,w-1,h-1), radius=round(h*.1), fill=self.skin["paper"])
            d.line((self.pad,self.rail_y,w-self.pad,self.rail_y),
                   fill=self.skin["rail"],width=max(2,self.stroke_width))
            for i, (label,font) in enumerate(self.labels):
                x = self.pad + (i+.5)*self.width_per_chapter
                color = self.skin["accent" if i == active else "text"]
                d.text((x,self.text_y),label,font=font,anchor="mm",fill=color,
                       stroke_width=round(h*.004) if i==active else 0)
            return image
        stroke = self.stroke_width
        d.rounded_rectangle((stroke, stroke, w - stroke - 1, h - stroke - 1),
                            radius=round(h * .18), fill=PAPER, outline=INK, width=stroke)
        d.line((self.pad, self.rail_y, w - self.pad, self.rail_y), fill=LINE, width=max(2, stroke))
        for i, (label, font) in enumerate(self.labels):
            x = self.pad + (i + .5) * self.width_per_chapter
            half = font.getlength(label) / 2 + h * .055
            if i <= active:
                d.rounded_rectangle((x - half, self.text_y - h * .119, x + half, self.text_y + h * .145),
                                    radius=round(h * .07), fill=ACTIVE_BG if i == active else DONE_BG)
            d.text((x, self.text_y), label, font=font, anchor="mm", fill=ACCENT if i == active else MUTED)
        return image

    def frame(self, time):
        active, progress = chapter_position(self.starts, self.duration, time)
        image = self.chapter_card(active).copy()
        d = ImageDraw.Draw(image)
        pos = self.pad + progress * self.rail_length
        y = self.rail_y
        if self.skin:
            accent = self.skin["accent"]
            d.line((self.pad,y,pos,y),fill=accent,width=max(2,self.stroke_width))
            r = round(self.height*.014)
            for i in range(len(self.names)+1):
                x = round(self.pad+i*self.width_per_chapter)
                c = accent if x <= round(pos) else self.skin["rail"]
                mark = d.rectangle if self.skin["pixel"] else d.ellipse
                mark((x-r,y-r,x+r,y+r),fill=c)
            self.walk(image,time,self.character_position(time,progress))
            return image
        radius = self.mark_radius
        d.line((self.pad, y, pos, y), fill=ACCENT, width=max(2, self.stroke_width))
        for index in range(len(self.names) + 1):
            x = self.pad + index * self.width_per_chapter
            d.ellipse((x - radius, y - radius, x + radius, y + radius),
                      fill=ACCENT if x <= pos else PAPER, outline=ACCENT if x <= pos else MUTED,
                      width=max(1, self.stroke_width // 2))
        walking_character(d, pos, y - radius * 0.5, self.gait_size, pos - self.pad)
        return image


class SlimOverlay:
    """One quiet label and a line. Stamp visibility from the actual scene track."""

    style = "slim"
    plan = None

    def __init__(self, layout, chapters, font_path):
        box = layout["progress_bar"]
        self.size = w, h = box["w"], box["h"]
        self.scenes = layout["scenes"]
        self.starts = [s["start_frame"] for s in self.scenes]
        self.plates = layout["backgrounds"]
        self.edges = [p["start_frame"] for p in self.plates]
        self.frames = layout["frames"]
        path = font_path or next((f for f in FONT_FALLBACKS if Path(f).is_file()), None)
        if not path:
            raise ValueError("请指定中文字体 --font")
        self.font_path = path
        self.font = ImageFont.truetype(path, min(round(h * 0.68),round(w * 0.045)))
        self.labels = [
            f"{i:02}  {c.get('short_name') or c['name']}"
            for i, c in enumerate(chapters, 1)
        ]
        self.left = round(max(self.font.getlength(s) for s in self.labels) + h * 0.6)
        if self.left > w * 0.65:
            raise ValueError("章节名太长，请填写 short_name")

    def at_frame(self, frame):
        im = Image.new("RGBA", self.size)
        if not self.scenes[bisect_right(self.starts, frame) - 1]["show_nav"]:
            return im
        w, h = self.size
        idx = bisect_right(self.edges, frame) - 1
        palette = self.plates[idx]
        d = ImageDraw.Draw(im)
        d.text(
            (1, h // 2),
            self.labels[idx],
            fill=palette["ink"],
            font=self.font,
            anchor="lm",
        )
        d.line(
            (self.left, h // 2, w - 1, h // 2),
            fill=palette["ink"] + "44",
            width=max(1, h // 13),
        )
        end = self.left + round((w - 1 - self.left) * (frame + 1) / self.frames)
        d.line(
            (self.left, h // 2, end, h // 2),
            fill=palette["accent"],
            width=max(2, h // 11),
        )
        return im


class HiddenOverlay:
    """Only available when the project explicitly opts out of navigation."""

    style = "none"
    plan = None

    def __init__(self, box, font_path):
        self.size = box["w"], box["h"]
        self.font_path = font_path or next(
            (f for f in FONT_FALLBACKS if Path(f).is_file()), None
        )
        if not self.font_path:
            raise ValueError("请指定可用字体 --font")

    def at_frame(self, frame):
        return Image.new("RGBA", self.size)


def check_plan_visibility(layout, style, settings=None):
    """Never let a layout's all-transparent track satisfy a visible request."""
    if layout is None:
        return
    policy = layout.get("navigation", {"style": "slim", "visibility": "scene"})
    target = policy["style"]
    mode = policy["visibility"]
    if target != style and not (target == "auto" and style in PEOPLE):
        raise ValueError("所选模板与版式不符，请先设置 progress.style 并重排")
    if settings is not None:
        wanted = settings.get("style", target)
        visibility = settings.get(
            "visibility", "scene" if wanted == "slim" else "always"
        )
        if wanted != target or mode != ("never" if wanted == "none" else visibility):
            raise ValueError("项目导航与本版配置不一致")
    if mode not in ("always", "scene", "never") or (mode == "never") != (
        target == "none"
    ):
        raise ValueError("只有明确选择 none 才能关闭进度条")
    rows = layout["scenes"]
    detail = ("P4", "P5")
    all_detail = all(row["mode"] in detail for row in rows)
    cursor = 0
    for row in rows:
        show = mode == "always" or (
            mode == "scene" and (all_detail or row["mode"] not in detail)
        )
        if (
            row["start_frame"] != cursor
            or row["end_frame"] <= cursor
            or row["show_nav"] is not show
        ):
            raise ValueError("导航区间缺帧、全隐或与明确的显示要求冲突")
        cursor = row["end_frame"]
    if cursor != layout["frames"]:
        raise ValueError("导航区间没有覆盖正文")
    if style not in ("slim", "none"):
        rect = layout["progress_bar"]
        if rect["h"] < min(map(int, layout["canvas"].split("x"))) * 0.09:
            raise ValueError("人物和章名无法放在旧细线槽，请重新生成版式")


def make_overlay(
    box,
    chapters,
    duration,
    font,
    *,
    style,
    clear,
    motion,
    seed,
    highlights,
    interactive,
    large_labels,
    semantic,
    fps,
    frames,
):
    check_plan_visibility(semantic, style)
    if style == "none":
        return HiddenOverlay(box, font)
    if style == "slim":
        if semantic is None:
            semantic = {
                "progress_bar": box,
                "frames": frames,
                "scenes": [dict(start_frame=0, end_frame=frames, show_nav=True)],
                "backgrounds": [
                    dict(
                        start_frame=round(Fraction(str(c["start"])) * fps),
                        ink="#142C43",
                        accent="#155AB7",
                    )
                    for c in chapters
                ],
            }
        return SlimOverlay(semantic, chapters, font)
    if semantic:
        # Use the same nearest-frame chapter boundaries as semantic backgrounds.
        edges = [round(Fraction(str(c["start"])) * fps) for c in chapters]
        if edges != [b["start_frame"] for b in semantic["backgrounds"]]:
            raise ValueError("导航和语义背景的章点不一致")
        chapters = [dict(c, start=float(f / fps)) for c, f in zip(chapters, edges)]
    overlay = ChapterOverlay(
        box["w"],
        box["h"],
        chapters,
        duration,
        font,
        style=style,
        clear=clear,
        motion=motion,
        seed=seed,
        highlights=highlights,
        interactive=interactive,
        large_labels=large_labels,
    )
    if semantic:
        # Reserve at least 18 px per character at a 1080 px short edge.
        if (
            overlay.labels[0][1].size
            < min(map(int, semantic["canvas"].split("x"))) / 60
        ):
            raise ValueError("章名字号太小，请填写更短的 short_name")
    return overlay


def render_frame(overlay, index, fps, frames, semantic):
    if overlay.style in ("none", "slim"):
        return overlay.at_frame(index)
    if semantic is not None:
        scene = next(
            item
            for item in semantic["scenes"]
            if item["start_frame"] <= index < item["end_frame"]
        )
        if not scene["show_nav"]:
            return Image.new("RGBA", (overlay.width, overlay.height))
    t = float(frames / fps) if index == frames - 1 else float(index / fps)
    return overlay.frame(t)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "chapters", type=Path, help="章节 JSON，或包含 chapters 的分镜任务 JSON"
    )
    cli.add_argument("--output", required=True, type=Path, help="透明 MOV 输出路径")
    cli.add_argument(
        "--duration", required=True, type=float, help="剪辑后的正文时长，秒"
    )
    cli.add_argument("--fps", type=Fraction, default=Fraction(30))
    cli.add_argument("--aroll", required=True, help="原片尺寸，如 1080x1920")
    cli.add_argument("--canvas", choices=LAYOUTS, required=True)
    cli.add_argument("--profile", choices=("master", "preview"), default="master")
    group = cli.add_mutually_exclusive_group()
    group.add_argument(
        "--layout-json", type=Path, help="旧版 Jacob-layout 竖屏 preview JSON"
    )
    group.add_argument(
        "--semantic-layout",
        type=Path,
        help="本画幅已生成的语义版式.json，沿用明确选款和显示区间",
    )
    cli.add_argument("--font")
    cli.add_argument("--large-labels", action="store_true", help="竖屏预览放大短章节名")
    cli.add_argument(
        "--style",
        choices=(("auto",) if PEOPLE else ()) + (*STYLES, "line", "slim", "none"),
    )
    cli.add_argument(
        "--motion",
        choices=("auto", *BASE),
        default="auto",
        help="个人 IP 固定使用拳击步",
    )
    cli.add_argument("--seed", help="三画幅共用的抽取种子，默认存于章节表旁")
    cli.add_argument(
        "--highlight",
        action="append",
        type=float,
        help="兼容旧版重点时间，拳击步连续播放",
    )
    cli.add_argument(
        "--no-events", action="store_true", help="关闭小浣熊互动，个人 IP 固定拳击步"
    )
    cli.add_argument(
        "--clear", action="store_true", help="个人 IP 版去掉浅色底，适合浅色画布"
    )
    args = cli.parse_args()
    if args.output.suffix.lower() != ".mov" or args.fps <= 0:
        cli.error("需要 .mov 输出文件和正帧率")
    if args.output.exists() or args.output.with_suffix(".json").exists():
        cli.error("输出文件已存在，请使用新文件名")
    source = tuple(map(int, args.aroll.lower().split("x")))
    if args.semantic_layout:
        layout_bytes = args.semantic_layout.read_bytes()
        layout = json.loads(layout_bytes)[args.canvas]
        if layout.get("strategy") != "semantic" or layout["profile"] != args.profile:
            cli.error("请提供对应画幅和档位的语义版式")
    else:
        layout = (
            vertical_layout(args.layout_json, args.canvas, args.profile)
            if args.layout_json
            else plan_layout(source, args.canvas, args.profile)
        )
    semantic = layout if args.semantic_layout else None
    config = args.chapters.parent / "style.json"
    settings = {}
    if config.is_file() and (args.chapters.parent / "project.json").is_file():
        settings = json.loads(config.read_text()).get("progress", {})
    policy = layout.get("navigation", {})
    default = "slim" if semantic else DEFAULT_STYLE
    args.style = args.style or policy.get("style") or settings.get("style") or default
    if args.style not in (*STYLES, "line", "slim", "none") and not (
        args.style == "auto" and PEOPLE
    ):
        cli.error("缺本期选定的进度条素材，不能回退为其他模板")
    if args.motion == "auto":
        args.motion = settings.get("motion", "auto")
    args.clear = args.clear or settings.get("clear", False)
    if args.clear and args.style == "line":
        cli.error("线稿模板不支持去底")
    args.large_labels = args.large_labels or settings.get(
        "large_labels", bool(semantic and args.style in ("auto", *PEOPLE))
    )
    args.no_events = args.no_events or not settings.get("interactive", True)
    box = layout["progress_bar"]
    chapters = json.loads(args.chapters.read_text(encoding="utf-8"))
    meta = chapters if isinstance(chapters, dict) else {}
    chapters = meta.get("chapters", chapters)
    if "frames" in meta and "fps" in meta:
        frames = meta["frames"]
        if (
            type(frames) is not int
            or frames <= 0
            or Fraction(str(meta["fps"])) != args.fps
            or abs(float(frames / args.fps) - args.duration) > 0.001
        ):
            cli.error("帧数或帧率与正文时间表不符")
        args.duration = float(frames / args.fps)
    else:
        frames = math.ceil(Fraction(str(args.duration)) * args.fps)
        args.duration = float(frames / args.fps)
    highlights = (
        args.highlight if args.highlight is not None else meta.get("highlights", [])
    )
    seed = args.seed if args.seed is not None else meta.get("seed")
    if args.semantic_layout:
        starts = [round(Fraction(str(c["start"])) * args.fps) for c in chapters]
        if (
            frames != layout["frames"]
            or args.fps != Fraction(layout["fps"])
            or starts != [c["start_frame"] for c in layout["backgrounds"]]
        ):
            cli.error("语义版式的时钟或章点已变化")
    check_plan_visibility(semantic, args.style, settings or None)
    if args.style in ("auto", *PEOPLE):
        if (
            seed is not None
            and "seed" not in meta
            and (args.chapters.parent / "versions.lock").exists()
        ):
            key = args.chapters.with_suffix(".ip-seed")
            if not key.exists():
                with key.open("x", encoding="utf-8") as f:
                    f.write(str(seed) + "\n")
            if key.read_text().strip() != str(seed):
                cli.error("本期已有不同人物种子，请保持三版一致")
        seed = work_seed(args.chapters, seed)
    opts = {
        "style": args.style,
        "motion": args.motion,
        "interactive": not args.no_events,
        "large_labels": args.large_labels,
    }
    if args.style in ("slim", "none"):
        if args.motion not in ("auto", "none"):
            cli.error("简版或隐藏导航不带人物动作")
        args.clear = True
        opts.update(motion="none", interactive=False, large_labels=False)
    overlay = make_overlay(
        box,
        chapters,
        args.duration,
        args.font,
        seed=seed,
        clear=args.clear,
        semantic=semantic,
        fps=args.fps,
        frames=frames,
        highlights=highlights,
        **opts,
    )
    if overlay.plan:
        print("人物与动作", overlay.style, *overlay.plan["motions"])
        if overlay.plan["skipped_highlights"]:
            print("未显示的重点秒数", overlay.plan["skipped_highlights"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgba",
        "-video_size",
        f"{box['w']}x{box['h']}",
        "-framerate",
        str(args.fps),
        "-i",
        "-",
        "-c:v",
        "qtrle",
        "-pix_fmt",
        "argb",
        str(args.output),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for i in range(frames):
            image = render_frame(overlay, i, args.fps, frames, semantic)
            encoder.stdin.write(image.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("无法导出透明进度条")
    placement = {
        "canvas": layout["canvas"],
        "overlay": box,
        "fps": str(args.fps),
        "frames": frames,
        "style": overlay.style,
        "choreography": overlay.plan,
        "clear": args.clear,
        "duration": args.duration,
        "chapters": chapters,
    }
    if args.semantic_layout:
        placement["layout_sha256"] = hashlib.sha256(layout_bytes).hexdigest()
    from workflow_dependencies import progress_inputs

    binding = progress_inputs(args.chapters.parent, placement, meta)
    if (
        args.style in ("auto", *PEOPLE)
        or seed is not None
        and args.style not in ("slim", "none")
    ):
        binding["seed"] = str(seed) if seed is not None else None
        binding["highlights"] = highlights
    placement["binding"] = binding
    placement["render_options"] = opts
    with args.output.open("rb") as media:
        placement["render_sha256"] = hashlib.file_digest(media, "sha256").hexdigest()
    placement["font"] = str(Path(overlay.font_path).resolve())
    placement["font_sha256"] = hashlib.sha256(
        Path(overlay.font_path).read_bytes()
    ).hexdigest()
    args.output.with_suffix(".json").write_text(
        json.dumps(placement, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise SystemExit("进度条退回 " + str(exc))
