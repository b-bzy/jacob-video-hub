"""07 九镜快切。竖屏片头，口播提前 4.4 秒进入，随后接回同步正片。"""

import argparse
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
import vlog_open as vlog
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

W, H = 1080, 1920
preset = json.loads(vlog.PRESET.read_text())
preset.update(width=W, height=H)
FPS = preset["fps"]
FLASH, CUT, END = preset["film"]
DELAY = 70
PREVIEW = 367
SAMPLES = 48000 // FPS


def full(img, z=1, dx=0.5, dy=0.5, w=W, h=H):
    k = min(img.width / w, img.height / h) / z
    x = (img.width - w * k) * dx
    y = (img.height - h * k) * dy
    return img.resize(
        (w, h),
        Image.Resampling.BICUBIC,
        box=(x, y, min(img.width, x + w * k), min(img.height, y + h * k)),
    )


def cutin(n, still, covers, inserts):
    m, k = divmod(n, 4)
    if m == 0:
        return full(still, 1 + 0.005 * k, 0.57, 0.32)
    if m % 2 == 0:
        return full(inserts[m // 2 - 1], 1.035 + 0.012 * k)
    card = covers[m // 2]
    bg = full(card, 1.57).filter(ImageFilter.GaussianBlur(41))
    bg = ImageEnhance.Brightness(bg).enhance(0.53)
    wi = 916 + k * 14
    a = ImageOps.expand(
        ImageOps.fit(card, (wi, round(wi * 4 / 3)), Image.Resampling.LANCZOS),
        border=8,
        fill="#fff6e5",
    ).convert("RGBA")
    a = a.rotate(
        [3, -2, 2.5, -3][m // 2] - k * 0.25,
        resample=Image.Resampling.BICUBIC,
        expand=True,
    )
    bg.paste(a, ((W - a.width) // 2, (H - a.height) // 2), a)
    return bg


# Soft local shading behind the typography. Preserve the speaker's face.
Y, X = np.ogrid[0 : 1 : complex(H), 0 : 1 : complex(W)]
grade = (
    0.93
    - 0.41 * np.exp(-(((Y - 0.208) / 0.137) ** 2))
    - 0.27 * np.exp(-(((Y - 0.806) / 0.15) ** 2))
    - 0.28 * ((X - 0.5) ** 2 + (Y - 0.5) ** 2)
).astype("float32")
grade = grade[:, :, None] * np.array([1.035, 0.997, 0.957], dtype=np.float32)


def hero(n, still):
    t = (n - 56) / 146
    p = full(still, 1 + 0.062 * t, 0.57 + 0.045 * t, 0.42)
    a = np.asarray(p).astype("float32")
    a = a * grade + np.float32([2, 4, 6])
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def font(key, pt):
    if key == "cn":
        return ImageFont.truetype(
            "/System/Library/Fonts/Hiragino Sans GB.ttc", pt, index=2
        )
    if key == "classic":
        return ImageFont.truetype(
            "/System/Library/Fonts/Supplemental/Times New Roman.ttf", pt
        )
    return ImageFont.truetype(
        "/System/Library/Fonts/Avenir Next.ttc", pt, index=0 if key == "bold" else 5
    )


def drawline(dr, text, y, ft, tracking=0, stroke=0, progress=1, n=0):
    while sum(ft.getlength(c) + tracking for c in text) - tracking > W - 96:
        if ft.size <= 22:
            raise ValueError(f"请缩短文案 {text}")
        ft = ft.font_variant(size=ft.size - 1)
    adv = [ft.getlength(t) + tracking for t in text]
    x = (W - sum(adv) + tracking) / 2
    for i, (ch, gap) in enumerate(zip(text, adv)):
        pos = progress * len(text) - i
        if pos < 0:
            break
        if pos < 0.68:
            ch = chr(65 + (11 * n + i * 7) % 26)
        dr.text(
            (round(x + (gap - tracking) / 2), y),
            ch,
            anchor="mm",
            font=ft,
            fill=(255, 253, 246, 255),
            stroke_width=stroke,
            stroke_fill=(255, 253, 246, 255),
        )
        x += gap


def titles(n, text):
    layer = Image.new("RGBA", (W, H))
    dr = ImageDraw.Draw(layer)
    drawline(dr, text["label"], 175, font("classic", 28), 6)
    drawline(dr, text["kicker"], 326, font("cn", 43), 4, 1)
    drawline(dr, text["caption"], 564, font("classic", 36), 6)
    drawline(dr, text["credit"], 1536, font("bold", 29), 3)
    if n >= 120:
        drawline(
            dr, text["title"], 441, font("cn", 149), 10, 1, min(1, (n - 120) / 30), n
        )
    return layer


def frame(n, still, covers, inserts, text):
    if n < 36:
        return full(still) if n < 4 and text is None else cutin(n, still, covers, inserts)
    if n <= 56:
        return Image.new("RGB", (W, H))
    # Finished covers already include typography. Keep all margins and colors.
    im = hero(n, still) if text is not None else full(still, 1)
    keys, vals = zip(*preset["mask_keys"])
    bar = round(H * (1 - np.interp(n, keys, vals)) / 2)
    if bar:
        im.paste("black", (0, 0, W, bar))
        im.paste("black", (0, H - bar, W, H))
    if n >= 105 and text is not None:
        a = titles(n, text)
        im.paste(
            (8, 9, 14),
            (0, 0, W, H),
            a.getchannel("A")
            .filter(ImageFilter.GaussianBlur(10))
            .point(lambda v: int(v * 0.65)),
        )
        im.paste(a, (0, 0), a)
    return im


def read_image(path):
    with Image.open(path) as img:
        return ImageOps.exif_transpose(img).convert("RGB")


def sound(path, *, use_titles=True):
    vlog.effects(path, preset, use_titles=use_titles)
    with wave.open(str(path), "rb") as f:
        params = f.getparams()
        buf = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")
    gain = np.interp(
        np.arange(len(buf)) / SAMPLES,
        [0, DELAY - 2, DELAY, END],
        [0.76, 0.76, 0.36, 0.33],
    )
    with wave.open(str(path), "wb") as f:
        f.setparams(params)
        f.writeframes((buf * gain).astype("<i2").tobytes())


def render(args, tmp):
    job = json.loads(args.config.read_text())
    root = args.root.resolve()
    if job.get("cover_has_title"):
        from hero_candidates import check_artwork
        check_artwork(root, job, "07")
    master = (root / job["video"]).resolve(strict=True)
    text = None if job.get("cover_has_title") is True else job["text"]
    if len(job["covers"]) != 4 or len(job["inserts"]) != 4:
        raise ValueError("需要四张封面和四个插镜。")
    if text is not None:
        if not text["title"].strip() or any(len(v.splitlines()) > 1 for v in text.values()):
            raise ValueError("主标题必填，文字每项限一行。")
        titles(150, text)
    still = read_image(root / job["photo"])
    covers = [read_image(root / item) for item in job["covers"]]
    inserts = [
        image
        for item in job["inserts"]
        for image in vlog.footage(item, 1, (W, H), root, FPS)
    ]
    # Use the very same 30 fps timeline for the seven transition frames and the tail.
    scale = f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(master),
            "-an",
            "-vf",
            f"{scale},trim=start_frame={CUT - DELAY}",
            "-frames:v",
            str(END - CUT),
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    size = W * H * 3
    if len(raw) != (END - CUT) * size:
        raise ValueError("正片至少需要 4.64 秒，建议满 9.9 秒。")
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(master),
    ]
    stop = "" if args.full else f":end_frame={PREVIEW - DELAY}"
    filters = [
        "[0:v]setsar=1,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[head]",
        f"[1:v]{scale},trim=start_frame={END - DELAY}{stop},setpts=PTS-STARTPTS,format=yuv420p[tail]",
        "[head][tail]concat=n=2:v=1:a=0[v]",
        f"[1:a:0]aresample=48000,aformat=channel_layouts=mono,adelay={DELAY * SAMPLES}S,apad[voice]",
    ]
    if not args.no_sfx:
        sfx = tmp / "effects.wav"
        sound(sfx, use_titles=text is not None)
        cmd += ["-i", str(sfx)]
        filters.append(
            "[voice][2:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.96:level=0:latency=1[mixed]"
        )
    audio = "[voice]" if args.no_sfx else "[mixed]"
    filters.append(
        audio
        + (
            "anull"
            if args.full
            else f"atrim=end_sample={PREVIEW * SAMPLES},afade=t=out:ss={(PREVIEW - 2) * SAMPLES}:ns={2 * SAMPLES}"
        )
        + "[a]"
    )
    out = tmp / "render.mp4"
    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-map_chapters",
        "-1",
        "-shortest",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-preset",
        "veryfast",
        "-threads",
        "5",
        "-pix_fmt",
        "yuv420p",
        "-colorspace",
        "bt709",
        "-r",
        str(FPS),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as enc:
        for n in range(END):
            if n < CUT:
                im = frame(n, still, covers, inserts, text)
            else:
                i = (n - CUT) * size
                im = Image.frombytes("RGB", (W, H), raw[i : i + size])
            if n >= FLASH:
                im = vlog.burn(im, (n - FLASH + 0.5) / (END - FLASH))
            enc.stdin.write(im.tobytes())
        enc.stdin.close()
        if enc.wait():
            raise RuntimeError("FFmpeg 渲染失败")
    args.output.hardlink_to(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="参考 07-asong-b/weekly.json")
    parser.add_argument("-o", "--output", type=Path, required=True, help="新 MP4 路径")
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="素材根目录，默认当前工作目录"
    )
    parser.add_argument(
        "--full", action="store_true", help="保留完整正片，默认仅预览前 12.23 秒"
    )
    parser.add_argument("--no-sfx", action="store_true", help="只保留正片原声")
    args = parser.parse_args()
    if args.output.exists() or args.output.suffix.lower() != ".mp4":
        parser.error("请指定一个尚不存在的 .mp4 文件。")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as folder:
        render(args, Path(folder))
    print(args.output)


if __name__ == "__main__":
    main()
