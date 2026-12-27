"""Build eight local, synthetic rehearsal requests without accessing user assets."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from trial_io import ROOT, need, read, write


STYLES = ("01", "02", "03", "04", "05", "06", "07", "vlog-curtain")
EXAMPLES = ROOT / "examples/openings"


def generate(folder):
    folder.mkdir(parents=True, exist_ok=False)
    sample = Image.new("RGB", (360, 640), "#236574")
    portrait = Image.new("L", (180, 180))
    silhouette = ImageDraw.Draw(portrait)
    silhouette.ellipse((45, 8, 130, 89), 255)
    silhouette.ellipse((24, 87, 156, 250), 255)
    portrait.save(folder / "portrait-mask.png")
    sample.paste("#ffd978", (90, 230, 270, 410), portrait)
    sample.save(folder / "subject.png")
    draw = ImageDraw.Draw(sample)
    draw.rectangle((5, 5, 354, 634), outline="#f5c466", width=6)
    draw.text((25, 24), "FIRST LIGHT", fill="white", font_size=32)
    sample.save(folder / "portrait.png")
    for i in range(10):
        image = Image.new("RGB", (640, 360), (26+i*12, 35+i*19, 86+i*9))
        draw = ImageDraw.Draw(image)
        draw.rectangle((8, 8, 631, 351), outline="#fff8cb", width=7)
        draw.ellipse((40+i*11, 80, 205+i*11, 245), fill="#ea9a68")
        draw.text((32, 285), f"FRAME {i}" if i else "PANORAMA", fill="white", font_size=36)
        image.save(folder / (f"shot-{i}.png" if i else "wide.png"))
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-loop", "1", "-framerate",
                    "30", "-i", folder / "subject.png", "-f", "lavfi", "-i",
                    "anoisesrc=color=pink:seed=45:sample_rate=48000:amplitude=0.35:duration=11",
                    "-t", "11", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
                    folder / "sample.mp4"], check=True)


def invoke(*args):
    subprocess.run([sys.executable, "-B", ROOT / "scripts/choices.py", *args],
                   check=True, stdout=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--font", type=Path, help="仅用于此次试跑的授权字体")
    parser.add_argument("--render", nargs="+", choices=(*STYLES, "all"), default=[])
    opt = parser.parse_args()
    folder = opt.folder.resolve()
    need(not folder.is_relative_to(ROOT), "请在 Head 目录外新建试跑目录")
    generate(folder)
    flags = []
    if opt.font:
        need(opt.font.is_file(), "字体不存在")
        name = "sample-font" + opt.font.suffix
        shutil.copyfile(opt.font, folder / name)
        flags = ["--font", name]
    for style in STYLES:
        config = folder / (style + ".json")
        write(config, read(EXAMPLES / config.name))
        request = folder / (style + "-request.json")
        extra = [] if style in ("07", "vlog-curtain") else [
            "--video", "sample.mp4", "--frames", "60", *flags]
        invoke("bind", style, config, request, "--root", folder, "--case", "sample-" + style,
               "--reason", "合成几何图形与噪声，仅验证输入和时间映射", *extra)
        invoke("validate", request, "--root", folder)
        print(style, "validated", flush=True)
        if "all" in opt.render or style in opt.render:
            dest = folder / ("preview-" + style)
            invoke("run", request, dest, "--root", folder)
            invoke("verify", dest, "--root", folder)
            result = read(dest / "result.json")
            need(not result["approval"] and not result["delivery"], "试片不应签发交付")
            print(style, result["frames"], "frames verified", flush=True)


if __name__ == "__main__":
    main()
