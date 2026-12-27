"""Prepare local shot choices. A color score never approves a source."""
import argparse
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from trial_io import ROOT, need, sha, write


def no_links(path):
    """Reject link components before resolving the name, including broken links."""
    path = Path(path).expanduser().absolute()
    for parent in (path, *path.parents):
        if parent.is_symlink():
            # macOS exposes its temporary folders through system directory aliases.
            need(parent in (Path("/tmp"), Path("/var"))
                 and parent.resolve() == Path("/private") / parent.name,
                 "本期输入与输出不可通过链接，请指定真实路径")
    return path.resolve()


def destination(path):
    path = no_links(path)
    package = ROOT.parent.parent if ROOT.parent.name == "skills" else ROOT
    need(not path.is_relative_to(package)
         and not any(p.exists() and p.samefile(package) for p in path.parents),
         "结果目录必须位于工具包外")
    need(not path.exists(), "请指定全新输出目录")
    return path


def local_input(path):
    """Force a single local movie demuxer. Never auto-detect playlists or scripts."""
    path = no_links(path)
    need(path.is_file(), "缺少本地影片")
    suffix = path.suffix.lower()
    with path.open("rb") as stream:
        header = stream.read(12)
    if suffix in (".mp4", ".m4v", ".mov") and header[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free"):
        fmt = "mov"
    elif suffix in (".mkv", ".webm") and header[:4] == bytes.fromhex("1a45dfa3"):
        fmt = "matroska"
    else:
        raise ValueError("仅接受本机 MP4、MOV、M4V、MKV 或 WebM 视频，请勿使用清单或外部引用")
    return ["-protocol_whitelist", "file", "-f", fmt, "-i", path]


def source(root, name):
    path = no_links(root / name)
    need(path.is_relative_to(root) and path.is_file(), "素材须来自本期项目")
    return path


def check_artwork(root, cfg, style):
    """The bound request already enforces the project root and source digest."""
    def file(item):
        if isinstance(item, dict):
            need(item.get("zoom", 1) == 1 and item.get("start", 0) == 0,
                 "有字主图不得放大或偏移起点")
            return item["file"]
        return item

    portrait = style == "07"
    name = file(cfg["photo"] if portrait else cfg["hero"])
    if not portrait:
        need(file(cfg["shots"][0]) == name, "横屏首镜和有字主图应为同一张图片")
    with Image.open(root / name) as img:
        need(not getattr(img, "is_animated", False), "有字主图需静态图片")
        w, h = ImageOps.exif_transpose(img).size
    a, b = (9, 16) if portrait else (16, 9)
    need(w * b == h * a, "请提供本期同画幅的有字主图，避免裁边")
    return name


def color(im):
    r, g, b = np.asarray(im, np.float32).transpose(2, 0, 1)
    rg, yb = r - g, (r + g) / 2 - b
    return float(math.hypot(rg.std(), yb.std()) + .3 * math.hypot(rg.mean(), yb.mean()))


def sample(video, size, step):
    w, h = size
    filt = (f"fps=1/{step}:round=up,scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},format=rgb24")
    args = ["ffmpeg", "-v", "error", "-nostdin", *local_input(video), "-an", "-vf", filt, "-f", "rawvideo", "-"]
    with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:
        i = 0
        while data := proc.stdout.read(w*h*3):
            img = Image.frombytes("RGB", size, data)
            gray = img.convert("L")
            thumb = np.asarray(gray.resize((24, 24)), dtype=np.int16)
            if 15 < thumb.mean() < 242 and thumb.std() > 12:
                yield color(img), i * step, thumb
            i += 1
        need(proc.wait() == 0, "抽帧失败")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", type=Path)
    ap.add_argument("--video")
    ap.add_argument("--cover", action="append", default=[])
    ap.add_argument("--layout", choices=["07", "wide"], required=True)
    ap.add_argument("--step", type=float, default=1)
    ap.add_argument("-o", type=Path, required=True)
    a = ap.parse_args()
    need(math.isfinite(a.step) and a.step >= .01, "抽样间隔至少 0.01 秒")
    root = no_links(a.project)
    a.o = destination(a.o)
    video = source(root, a.video) if a.video else None
    covers = [source(root, c) for c in a.cover]
    w, h = size = (216, 384) if a.layout == "07" else (384, 216)
    rows, seen = [], []
    for c in dict.fromkeys(covers):
        checksum = sha(c)
        if any(m["sha256"] == checksum for m in rows):
            continue
        with Image.open(c) as img:
            img.verify()
        rows.append(dict(kind="cover", source=str(c.relative_to(root)), sha256=checksum))
    if video:
        checksum = sha(video)
        for score, time, small in sorted(sample(video, size, a.step), key=lambda x: -x[0]):
            if any(abs(time-t) < 1.5 or np.abs(small-old).mean() < 8 for t, old in seen):
                continue
            seen.append((time, small))
            rows.append(dict(kind="frame", source=str(video.relative_to(root)), sha256=checksum,
                             seconds=round(time, 6), color=round(score, 2)))
            if len(seen) == 5:
                break
    need(rows, "需要本期封面或可供选择的视频画面")
    a.o.mkdir(parents=True, exist_ok=False)
    cols = min(len(rows), 6 if a.layout == "07" else 3)
    canvas = Image.new("RGB", (cols*(w+16)+16, 56+math.ceil(len(rows)/cols)*(h+42)), "#121921")
    draw = ImageDraw.Draw(canvas)
    draw.text((16, 16), "CURRENT PROJECT   /   Review topic and framing", fill="white",
              font=ImageFont.load_default(size=13))
    for i, row in enumerate(rows):
        path = root / row["source"]
        if row["kind"] == "frame":
            path = a.o / f"frame-{i+1:02d}.png"
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-n", "-ss", str(row["seconds"]),
                            *local_input(video), "-frames:v", "1", path], check=True)
            row.update(candidate=path.name, candidate_sha256=sha(path))
        with Image.open(path) as img:
            thumb = ImageOps.contain(ImageOps.exif_transpose(img).convert("RGB"), size)
        x, y = 16+(i%cols)*(w+16), 46+(i//cols)*(h+42)
        canvas.paste(thumb, (x+(w-thumb.width)//2, y+(h-thumb.height)//2))
        label = f"{row['seconds']}s  /  {row['color']}" if "seconds" in row else "COVER"
        draw.text((x, y+h+4), f"{i+1:02d}   {label}", fill="#f7c576", font=ImageFont.load_default(size=16))
    for src in set(row["source"] for row in rows):
        need(sha(root / src) == next(row["sha256"] for row in rows if row["source"] == src),
             "取样期间文件变化，重新生成")
    with (a.o / "candidates.jpg").open("xb") as stream:
        canvas.save(stream, format="JPEG", quality=92)
    write(a.o / "sources.json", dict(layout=a.layout, step=a.step, candidates=rows, approval=False))
    print(a.o / "candidates.jpg")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
