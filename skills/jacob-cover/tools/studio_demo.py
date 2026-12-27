"""Reproduce the Studio pack with geometric test artwork and no external services."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

COVER = Path(__file__).resolve().parents[1]


def backdrop(path, width, height):
    canvas = Image.new("RGB", (width, height), "#F5F4E9")
    pen = ImageDraw.Draw(canvas)
    for x in range(9, width, 29):
        for y in range(9, height, 29):
            pen.ellipse((x, y, x + 2, y + 2), fill="#DEE6DA")
    radius = min(width, height) * .40
    x, y = width * .91, height * .82
    for scale, color in [(1.30, "#FFE5AE"), (1.05, "#FFBC71"), (.74, "#F37762")]:
        r = int(scale * radius)
        pen.ellipse([x-r, y-r, x+r, y+r], fill=color)
    pen.polygon([(0, height*.97), (width, height*.74), (width, height), (0, height)], fill="#52B9AE")
    pen.polygon([(0, height*.99), (width, height*.81), (width, height), (0, height)], fill="#1A817F")
    pen.rectangle([width*.86, 0, width*.89, height*.12], fill="#183952")
    pen.rectangle([width*.90, 0, width*.93, height*.09], fill="#F37762")
    canvas.save(path)


def camera(path):
    canvas = Image.new("RGBA", (418, 600))
    pen = ImageDraw.Draw(canvas)
    ink, light, gold = "#12384C", "#E2FFEE", "#FFC558"
    pen.line([(202, 308), (84, 584)], fill=ink, width=27)
    pen.line([(202, 308), (308, 584)], fill=ink, width=27)
    pen.line([(202, 323), (202, 571)], fill=ink, width=21)
    pen.line([(125, 481), (267, 481)], fill=ink, width=16)
    for x in [105, 259]:
        pen.ellipse((x-83, 13, x+83, 179), fill=ink, outline=light, width=9)
        pen.ellipse((x-57, 39, x+57, 153), fill=gold, outline=ink, width=8)
        for dx, dy in [(0, -29), (29, 0), (0, 29), (-29, 0)]:
            pen.ellipse((x+dx-12, 96+dy-12, x+dx+12, 96+dy+12), fill=ink)
    pen.polygon([(280, 201), (403, 151), (403, 330), (280, 277)], fill=ink, outline=light, width=9)
    pen.rounded_rectangle((28, 149, 309, 345), 37, fill=ink, outline=light, width=9)
    pen.rounded_rectangle((54, 174, 278, 317), 19, fill="#287478")
    pen.polygon([(131, 198), (131, 295), (218, 247)], fill=light)
    pen.ellipse((66, 188, 85, 207), fill="#FF8B78")
    pen.rounded_rectangle((52, 566, 111, 599), 9, fill=ink)
    pen.rounded_rectangle((282, 566, 338, 599), 9, fill=ink)
    canvas.save(path)


def generate_assets(directory):
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.glob("*.png")):
        raise ValueError("请选择不含 PNG 的新目录")
    for ratio, (w, h) in {"4x3": (1280,960), "16x9": (2048,1152),
                          "3x4": (960,1280), "9x16": (1080,1920)}.items():
        backdrop(directory / f"bg-{ratio}.png", w, h)
    camera(directory / "portrait.png")


def prepare(directory, video=None):
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    config = json.loads((COVER / "config.example.json").read_text(encoding="utf-8"))
    config["output_dir"] = str(directory)
    if video:
        video = video.resolve(strict=True)
        config["video"] = str(video)
        with video.open("rb") as stream:
            config["video_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    spec = directory / "config.json"
    spec.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if video:
        contract = COVER.parent / "jacob-video-production/scripts/cover_contract.py"
        subprocess.run([sys.executable, "-B", contract, "draft-render", directory], check=True)
        return directory
    for tool in ("layout.py", "tools/board_check.py"):
        subprocess.run([sys.executable, "-B", COVER / tool, spec], check=True)
    return directory


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path, help="新目录")
    cli.add_argument("--video", type=Path, help="为自有测试片生成验证用视频摘要")
    cli.add_argument("--assets-only", action="store_true", help="只生成可复现的原创几何素材")
    args = cli.parse_args()
    if args.assets_only:
        generate_assets(args.output)
    else:
        prepare(args.output, args.video)
