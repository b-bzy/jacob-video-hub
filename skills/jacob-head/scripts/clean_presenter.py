"""Opt-in full-shot or fixed-window background replacement on local CFR media.

Use an authorized RVM FP32 ONNX model or an independently approved, synchronized
grayscale mask video. Only the chosen region is composited. Outputs are previews.
"""
import argparse
from contextlib import ExitStack, contextmanager
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import shutil
import tempfile

import numpy as np
from PIL import Image, ImageOps
from hero_candidates import destination, local_input, no_links
from trial_io import need, sha, write


class TemporalMask:
    """One recurrent state per continuous shot. No download or model fallback."""
    def __init__(self, path):
        need(path.is_file(), "缺少本地 RVM 模型，请指定已获授权的 FP32 ONNX 文件")
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise ValueError("请在当前 Python 环境安装 onnxruntime") from exc
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 2
        opt.inter_op_num_threads = 1
        try:
            self.session = ort.InferenceSession(str(path), opt, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise ValueError("无法载入 RVM FP32 模型") from exc
        self.reset()

    def reset(self):
        self.rec = [np.zeros((1, 1, 1, 1), dtype=np.float32) for _ in range(4)]
        self.last = None

    def __call__(self, img):
        import cv2

        h, w = img.shape[:2]
        scale = min(1.0, 512 / max(w, h))
        small = cv2.resize(img, (max(32, round(w*scale)), max(32, round(h*scale))))
        if self.last is not None and cv2.absdiff(self.last, small).mean() > 48:
            self.reset()
        self.last = small
        args = {f"r{i}i": value for i, value in enumerate(self.rec, 1)}
        args["src"] = small.astype(np.float32).transpose(2, 0, 1)[None] / 255
        args["downsample_ratio"] = np.ones((1,), np.float32)
        alpha, *self.rec = self.session.run(["pha", "r1o", "r2o", "r3o", "r4o"], args)
        return cv2.resize(alpha[0, 0], (w, h), interpolation=cv2.INTER_LINEAR)


def probe(path, *args):
    data = subprocess.check_output(
        ["ffprobe", "-v", "error", *args, "-of", "json", *local_input(path)],
        stderr=subprocess.PIPE,
    )
    return json.loads(data)


def packets(path, stream):
    unit = Fraction(stream["time_base"])
    rows = probe(path, "-select_streams", "a:0", "-show_packets", "-show_data_hash", "sha256",
                 "-show_entries", "packet=pts,dts,duration,data_hash")["packets"]
    return [(int(r["pts"])*unit, int(r["dts"])*unit, int(r["duration"])*unit, r["data_hash"])
            for r in rows]


def timeline(path):
    need(path.is_file(), "缺少本地媒体")
    streams = probe(path, "-show_streams")["streams"]
    videos = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    need(len(videos) == 1 and len(audio) <= 1 and len(streams) == 1 + len(audio),
         "请先选定单路画面和至多一路原声，额外字幕或数据轨请单独处理")
    v = videos[0]
    need(not any(s.get("rotation") for s in v.get("side_data_list", [])),
         "请先按旋转标记转正画面并核对窗位")
    rate = Fraction(v["r_frame_rate"])
    need(rate > 0 and rate == Fraction(v["avg_frame_rate"]), "请先核实固定帧率")
    step = Fraction(v["time_base"])
    pts = sorted(int(r["pts"]) for r in probe(path, "-select_streams", "v:0", "-show_packets",
                                             "-show_entries", "packet=pts")["packets"])
    need(pts and all(abs(t*step - i/rate) <= step / 2 for i, t in enumerate(pts)),
         "画面起点或逐帧时间异常，拒绝假定为固定帧率")
    if audio:
        need(abs(Fraction(audio[0]["start_time"])) <= step, "请先对齐原声")
    return (v["width"], v["height"], rate, len(pts)), audio


def rectangle(coords, w, h):
    x, y, width, height = coords
    need(x >= 0 and y >= 0 and 0 < width <= w-x and 0 < height <= h-y, "人物窗或保护区域越界")
    return np.s_[y:y+height, x:x+width]


def composite(face, wall, matte, editable):
    need(matte.shape == face.shape[:2] and np.isfinite(matte).all(), "蒙版尺寸或数值异常")
    alpha = np.clip(matte, 0, 1)
    # Skip empty windows and windows that would be completely erased.
    if (alpha > 0.5).mean() < 0.02 or alpha.mean() > 0.995:
        return False
    amount = ((1-alpha) * editable)[:, :, None]
    blended = np.clip(face + (wall.astype(np.float32)-face)*amount + .5, 0, 255).astype(np.uint8)
    if np.array_equal(blended, face):
        return False
    face[:] = blended
    return True


@contextmanager
def decoder(path, gray=False):
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", *local_input(path), "-an", "-fps_mode",
           "passthrough", "-pix_fmt", "gray" if gray else "rgb24", "-f", "rawvideo", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            yield proc.stdout
            need(not proc.stdout.read(1), "帧数超出登记值")
        finally:
            proc.stdout.close()
        need(proc.wait() == 0, "媒体解码失败")


def render(a):
    a.output = destination(a.output)
    for field in ("source", "wall", "model", "matte"):
        if getattr(a, field):
            setattr(a, field, no_links(getattr(a, field)))
    need(a.wall.is_file(), "请提供本地授权背景图")
    need(not a.box or a.confirm_fixed, "固定窗需逐段确认窗位后使用 --confirm-fixed")
    engine = TemporalMask(a.model) if a.model else None
    clock, audio = timeline(a.source)
    w, h, fps, frames = clock
    need(w % 2 == h % 2 == 0, "请先核准偶数宽高的母版")
    box = a.box or [0, 0, w, h]
    area = rectangle(box, w, h)
    bw, bh = box[2:]
    if a.matte:
        need(timeline(a.matte)[0] == (bw, bh, fps, frames), "蒙版应与人物窗同尺寸、同帧率、同帧数")
    editable = np.ones((bh, bw), np.float32)
    need(0 <= a.radius <= 0.5, "圆角比例应在 0 至 0.5")
    r = a.radius * min(bw, bh)
    if r:
        y, x = np.ogrid[:bh, :bw]
        editable *= np.hypot(np.maximum(abs(x+.5-bw/2)-bw/2+r, 0),
                             np.maximum(abs(y+.5-bh/2)-bh/2+r, 0)) <= r
    for protected in a.protect:
        editable[rectangle(protected, bw, bh)] = 0
    need(all(0 <= start < stop <= frames for start, stop in a.exclude), "排除帧范围有误")
    with Image.open(a.wall) as img:
        wall = np.asarray(ImageOps.fit(ImageOps.exif_transpose(img).convert("RGB"), (bw, bh)))
    sources = {"video": a.source, "background": a.wall, "matte" if a.matte else "model": a.matte or a.model}
    hashes = {name: sha(path) for name, path in sources.items()}
    changed, excluded = 0, 0
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.output.parent) as td:
        movie = Path(td) / "preview.mp4"
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-f", "rawvideo", "-pixel_format",
               "rgb24", "-video_size", f"{w}x{h}", "-framerate", str(fps), "-i", "-",
               *local_input(a.source), "-map", "0:v:0", "-map", "1:a:0?", "-map_metadata", "-1",
               "-map_chapters", "-1", "-c:v", "libx264", "-preset", "veryfast", "-crf", "15",
               "-pix_fmt", "yuv420p", "-c:a", "copy", movie]
        with ExitStack() as stack:
            video = stack.enter_context(decoder(a.source))
            masks = stack.enter_context(decoder(a.matte, True)) if a.matte else None
            writer = stack.enter_context(subprocess.Popen(cmd, stdin=subprocess.PIPE))
            for n in range(frames):
                pixels = np.frombuffer(video.read(w*h*3), np.uint8).reshape(h,w,3).copy()
                face = pixels[area]
                if masks:
                    matte = np.frombuffer(masks.read(bw*bh), np.uint8).reshape(bh,bw).astype(np.float32)/255
                if any(lo <= n < hi for lo, hi in a.exclude):
                    excluded += 1
                    if engine:
                        engine.reset()
                else:
                    if engine:
                        matte = engine(face)
                    changed += int(composite(face, wall, matte, editable))
                writer.stdin.write(pixels.tobytes())
            writer.stdin.close()
            need(writer.wait() == 0, "预览编码失败")
        need(changed, "没有可确认的人物背景帧，未生成合成结果")
        out_clock, out_audio = timeline(movie)
        need(out_clock == clock and bool(audio) == bool(out_audio), "输出画面、时长或轨道有变化")
        if audio:
            before = packets(a.source, audio[0])
            need(before and before == packets(movie, out_audio[0]), "原声内容或时点变化")
        need(hashes == {name: sha(path) for name, path in sources.items()}, "处理期间源文件变化")
        receipt = dict(frames=frames, fps=str(fps), box=box, protected=a.protect, excluded=excluded,
                       processed=changed, skipped=frames-excluded-changed, inputs=hashes,
                       audio_packets=len(before) if audio else 0, preview_sha256=sha(movie), approval=False)
        a.output.mkdir()
        with movie.open("rb") as inp, (a.output / movie.name).open("xb") as out:
            shutil.copyfileobj(inp, out)
        write(a.output / "review.json", receipt)
        return receipt


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("--output", "-o", required=True, type=Path)
    ap.add_argument("--wall", type=Path, required=True)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--matte", type=Path)
    ap.add_argument("--box", type=int, nargs=4)
    ap.add_argument("--confirm-fixed", action="store_true")
    ap.add_argument("--radius", type=float, default=0)
    ap.add_argument("--protect", type=int, nargs=4, action="append", default=[])
    ap.add_argument("--exclude", type=int, nargs=2, action="append", default=[])
    try:
        print(json.dumps(render(ap.parse_args()), ensure_ascii=False))
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError, ZeroDivisionError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
