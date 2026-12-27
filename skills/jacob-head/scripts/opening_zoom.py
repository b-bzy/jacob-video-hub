#!/usr/bin/env python3
"""jacob-head · opening_zoom.py

给视频的前 N 秒套上「锁场变焦」(lock 1.4×)。
The camera move is a pure affine transform of the *composed* frame
(so subtitles, presenter, screen recording all scale together).

用法:
    python3 opening_zoom.py in.mp4 -o out_10s.mp4
    python3 opening_zoom.py in.mp4 -o out.mp4 --seconds 10 --preset lock140-1.5s
    python3 opening_zoom.py in.mp4 -o out.mp4 --anchor-in 0.5,0.55

依赖: ffmpeg / ffprobe + Pillow (PIL). 不用 numpy / OpenCV。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

HERE = Path(__file__).resolve().parent
PRESET_DIR = HERE.parent / "presets"
DEFAULT_PRESET = "lock140-1.5s"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def die(msg: str) -> NoReturn:
    print(f"opening_zoom: {msg}", file=sys.stderr)
    raise SystemExit(2)


def need(tool: str) -> str:
    p = shutil.which(tool)
    if not p:
        die(f"找不到 {tool}，请先安装 ffmpeg（brew install ffmpeg）")
    return p


def probe(path: str) -> dict:
    """Return video width/height/fps/duration (first video stream + container)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,duration,nb_frames",
         "-show_entries", "format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True,
    ).stdout
    j = json.loads(out)
    st = j["streams"][0]
    num, den = st["r_frame_rate"].split("/")
    fps = float(num) / float(den) if float(den) else 0.0
    if fps <= 0:
        num, den = st["avg_frame_rate"].split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    dur = float(st.get("duration") or j.get("format", {}).get("duration") or 0)
    return {
        "width": int(st["width"]), "height": int(st["height"]),
        "fps": fps, "fps_str": st["r_frame_rate"], "duration": dur,
        "nb_frames": int(st["nb_frames"]) if st.get("nb_frames") else None,
    }


def load_preset(name: str) -> dict:
    """Load a preset by id (from presets/) or by .json path."""
    p = Path(name)
    if p.suffix == ".json" and p.exists():
        path = p
    else:
        path = PRESET_DIR / f"{name}.json"
    if not path.exists():
        die(f"没有这个 preset: {name}（看 {PRESET_DIR}）")
    return json.loads(path.read_text(encoding="utf-8"))


def interp(t: float, pts: list) -> float:
    """Piecewise-linear lookup over [[t, value], ...] (clamped)."""
    if t <= pts[0][0]:
        return float(pts[0][1])
    if t >= pts[-1][0]:
        return float(pts[-1][1])
    lo, hi = 0, len(pts) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if pts[mid][0] <= t:
            lo = mid
        else:
            hi = mid
    (t0, v0), (t1, v1) = pts[lo], pts[hi]
    if t1 == t0:
        return float(v1)
    return float(v0 + (v1 - v0) * (t - t0) / (t1 - t0))


def compose_point(cxy, scale, anchor):
    """centre(t) = anchor + (frame_centre - anchor) / scale.

    Zooming around a fixed screen point (= anchor) moves the view centre this way.
    """
    return (anchor[0] + (0.5 - anchor[0]) / scale,
            anchor[1] + (0.5 - anchor[1]) / scale)


# --------------------------------------------------------------------------- #
# timeline
# --------------------------------------------------------------------------- #
class Camera:
    """Evaluates the lock-zoom camera at time t (seconds from clip start)."""

    def __init__(self, preset: dict, anchor_in=None, pan_target=None, anchor_out=None):
        self.S = float(preset["scaleMax"])
        self.a_in = tuple(anchor_in or preset["anchorIn"])
        self.c_after = tuple(pan_target or preset["centerAfterPan"])
        if anchor_out is not None:
            self.a_out = tuple(anchor_out)
        else:
            # Derive the release anchor from the post-pan centre so the two
            # agree at scale S:  a = (c - centre/S) / (1 - 1/S)
            k = 1.0 - 1.0 / self.S
            self.a_out = ((self.c_after[0] - 0.5 / self.S) / k,
                          (self.c_after[1] - 0.5 / self.S) / k)
        t = preset["timing"]
        self.push_end = float(t["pushEnd"])
        self.pan_start = float(t["panStart"])
        self.pan_end = float(t["panEnd"])
        self.rel_start = float(t["releaseStart"])
        self.rel_end = float(t["releaseEnd"])
        self.cv = preset["curves"]
        self.c_hold = compose_point((0.5, 0.5), self.S, self.a_in)

    def at(self, t: float):
        """-> (scale, cx, cy) in frame-fraction units."""
        if t <= 0:
            return 1.0, 0.5, 0.5
        S = self.S
        if t < self.push_end:
            q = interp(t, self.cv["push"])
            s = 1.0 + (S - 1.0) * q
            return s, *compose_point((0.5, 0.5), s, self.a_in)
        if t < self.pan_start:
            return S, *self.c_hold
        if t < self.pan_end:
            r = interp(t, self.cv["pan"])
            return (S,
                    self.c_hold[0] + r * (self.c_after[0] - self.c_hold[0]),
                    self.c_hold[1] + r * (self.c_after[1] - self.c_hold[1]))
        if t < self.rel_start:
            return S, *self.c_after
        if t < self.rel_end:
            q = interp(t, self.cv["release"])
            s = 1.0 + (S - 1.0) * q
            return s, *compose_point((0.5, 0.5), s, self.a_out)
        return 1.0, 0.5, 0.5

    @property
    def duration(self) -> float:
        return self.rel_end


# --------------------------------------------------------------------------- #
# render
# --------------------------------------------------------------------------- #
def render(inp: str, out: str, seconds: float, preset: dict, *,
           anchor_in=None, pan_target=None, anchor_out=None,
           crf: int = 17, preset_name: str = DEFAULT_PRESET) -> None:
    from PIL import Image

    for target in (Path(out),Path(str(out)+".json")):
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"拒绝覆盖已有文件 {target}")
    info = probe(inp)
    W, H, fps = info["width"], info["height"], info["fps"]
    if fps <= 0:
        die("读不出帧率")
    n = max(1, int(round(seconds * fps)))
    cam = Camera(preset, anchor_in, pan_target, anchor_out)

    Path(out).parent.mkdir(parents=True, exist_ok=True)

    dec = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", inp, "-map", "0:v:0", "-an",
         "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        stdout=subprocess.PIPE)
    enc = subprocess.Popen(
        ["ffmpeg", "-n", "-nostdin", "-v", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", info["fps_str"],
         "-i", "-", "-i", inp,
         "-map", "0:v:0", "-map", "1:a:0?",
         "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
         "-pix_fmt", "yuv420p", "-c:a", "copy",
         "-frames:v", str(n), "-t", f"{n / fps:.6f}",
         "-movflags", "+faststart", out],
        stdin=subprocess.PIPE)

    fsize = W * H * 3
    assert dec.stdout and enc.stdin
    try:
        for i in range(n):
            buf = dec.stdout.read(fsize)
            if len(buf) < fsize:
                raise RuntimeError(f"源视频只解出 {i} 帧（要 {n} 帧）")
            t = i / fps
            s, cx, cy = cam.at(t)
            if abs(s - 1.0) < 1e-9 and abs(cx - 0.5) < 1e-9 and abs(cy - 0.5) < 1e-9:
                frame = Image.frombytes("RGB", (W, H), buf)
            else:
                im = Image.frombytes("RGB", (W, H), buf)
                inv = (1.0 / s, 0.0, (cx - 0.5 / s) * W,
                       0.0, 1.0 / s, (cy - 0.5 / s) * H)
                frame = im.transform((W, H), Image.Transform.AFFINE, inv,
                                     resample=Image.Resampling.BICUBIC)
            enc.stdin.write(frame.tobytes())
    except BrokenPipeError as exc:
        raise RuntimeError("变焦编码中断，保留现场并换路径复试") from exc
    finally:
        try:
            enc.stdin.close()
        except BrokenPipeError:
            pass
        dec.stdout.close()
        dec.wait()
        rc = enc.wait()

    if rc != 0:
        raise SystemExit(f"ffmpeg 编码失败 (exit {rc})")

    meta = {
        "input": str(Path(inp).resolve()), "output": str(Path(out).resolve()),
        "width": W, "height": H, "fps": fps, "frames": n, "seconds": n / fps,
        "preset": preset_name, "crf": crf,
        "anchorIn": list(cam.a_in), "centerAfterPan": list(cam.c_after),
        "anchorOut": list(cam.a_out),
    }
    with Path(str(out) + ".json").open("x", encoding="utf-8") as metadata:
        json.dump(meta, metadata, ensure_ascii=False, indent=1)
    print(f"done  {out}")
    print(f"      {W}x{H} @ {fps:g}fps · {n} 帧 · {n / fps:g}s · preset={preset_name} · crf={crf}")


# --------------------------------------------------------------------------- #
def _pair(s: str):
    parts = s.replace("，", ",").split(",")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("要两个数：x,y")
    return float(parts[0]), float(parts[1])


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="jacob-head 锁场变焦：给视频前 N 秒套上 1.4× 开场推近。")
    ap.add_argument("input")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--seconds", type=float, default=10.0,
                    help="处理前多少秒（默认 10）")
    ap.add_argument("--preset", default=DEFAULT_PRESET,
                    help=f"preset 名（默认 {DEFAULT_PRESET}）或 .json 路径")
    ap.add_argument("--anchor-in", type=_pair, default=None,
                    help="推近的固定点 x,y（0–1，默认取 preset）")
    ap.add_argument("--pan-target", type=_pair, default=None,
                    help="平移后的画面中心 x,y（默认取 preset）")
    ap.add_argument("--anchor-out", type=_pair, default=None,
                    help="拉回时的固定点 x,y（默认取 preset）")
    ap.add_argument("--crf", type=int, default=17)
    ap.add_argument("--show-curve", action="store_true",
                    help="只打印相机曲线，不渲染")
    args = ap.parse_args(argv)

    need("ffmpeg"); need("ffprobe")
    preset = load_preset(args.preset)
    cam = Camera(preset, args.anchor_in, args.pan_target, args.anchor_out)

    if args.show_curve:
        times = {0, cam.push_end, cam.pan_start, cam.pan_end, cam.rel_start, cam.rel_end}
        for start, end in [(0, cam.push_end), (cam.pan_start, cam.pan_end),
                           (cam.rel_start, cam.rel_end)]:
            times.update(start + (end - start) * i / 4 for i in (1, 2, 3))
        for t in sorted(times):
            s, cx, cy = cam.at(t)
            print(f"{t:5.2f}s  s={s:.4f}  centre=({cx:.4f},{cy:.4f})")
        return

    render(args.input, args.output, args.seconds, preset,
           anchor_in=args.anchor_in, pan_target=args.pan_target,
           anchor_out=args.anchor_out, crf=args.crf, preset_name=args.preset)


if __name__ == "__main__":
    main()
