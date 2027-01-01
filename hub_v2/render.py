"""Render approved frames only. Inspect the encoded movie before issuing previews."""

from contextlib import closing, contextmanager, suppress
from fractions import Fraction
from itertools import groupby
import json
import subprocess
import wave

import numpy as np
from PIL import Image, ImageChops, ImageOps, ImageStat

from hub_v2.common import VIEWS, digest, fingerprint, require
from hub_v2.framing import map_region, required_regions


PREVIEW = dict(horizontal=(640, 360), vertical=(360, 640), xiaohongshu=(360, 480))
RATE = 48000
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]


@contextmanager
def _pipe(args, *, writing=False):
    """Finish successful codecs, terminate a blocked pipe on early rejection."""
    pipes = {"stdin" if writing else "stdout": subprocess.PIPE}
    with subprocess.Popen([*FFMPEG, *args], **pipes) as proc:
        stream = proc.stdin if writing else proc.stdout
        try:
            yield stream
            if not writing:
                require(not stream.read(1), "解码画面多于已审时钟")
            stream.close()
            require(proc.wait() == 0, "FFmpeg 编解码失败")
        finally:
            if proc.poll() is None:
                proc.kill()
            with suppress(BrokenPipeError):
                stream.close()


def _frames(media, size, numbers):
    """Decode selected display frames in order without CFR duplication or seeking."""
    w, h = size
    first = numbers[0]
    select = f"trim=start_frame={first}:end_frame={numbers[-1] + 1}"
    with _pipe(["-threads", "2", "-protocol_whitelist", "file", "-i", media,
                "-map", "0:v:0", "-vf", select, "-fps_mode", "passthrough",
                "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]) as stream:
        current = first - 1
        for n in numbers:
            require(n >= current and n >= 0, "素材帧序无效")
            while current < n:
                current += 1
                data = stream.read(w * h * 3)
                require(len(data) == w * h * 3, f"素材第 {current} 帧解码不完整")
                if current == n:
                    pic = Image.frombytes("RGB", (w, h), data)
                del data
            yield pic


def _clock(movie, size, count, fps):
    # Rely on exact MP4 ticks, not millisecond duration strings or average fps.
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-of", "json", "-show_streams",
        "-show_entries", "frame=media_type,pts,nb_samples", movie]))
    tracks = probe["streams"]
    require([s["codec_type"] for s in tracks] == ["video", "audio", "subtitle"],
            "成片音画或字幕轨道数量异常")
    video, audio, sub = tracks
    require(video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
            and (video["width"], video["height"]) == tuple(size)
            and Fraction(video["avg_frame_rate"]) == fps and int(video["nb_frames"]) == count
            and audio["codec_name"] == "aac" and int(audio["sample_rate"]) == RATE
            and audio["channels"] == 1 and sub["codec_name"] == "mov_text"
            and not sub["disposition"]["forced"],
            "成片编码、尺寸、帧数或采样率不符")
    total = count * RATE // fps
    require(all(s["start_pts"] == 0 and s["time_base"] == "1/48000"
                and s["duration_ts"] == total for s in (video, audio)), "成片音画时钟或有效采样数有误")
    frame = sample = 0
    for row in probe["frames"]:
        if row.get("media_type") == "video":
            require(row["pts"] * fps == frame * RATE, f"成片第 {frame} 帧时间戳漂移")
            frame += 1
        elif row.get("media_type") == "audio":
            require(row["pts"] == sample, f"成片音轨在采样 {sample} 处不连续")
            sample += row["nb_samples"]
    require(frame == count and total <= sample < total + 1024, "成片解码时钟不完整")


def _waveform(reference, decoded):
    """Compare individual channels and short windows, ignoring only final AAC padding."""
    count = len(reference)
    require(count <= len(decoded) < count + 1024 and reference.shape[1] == decoded.shape[1]
            and np.isfinite(decoded).all(), "成片音轨缺失、声道变化或填充过长")
    active = decoded[:count]
    energy = np.sum(np.square(reference, dtype=np.float64), axis=0)
    require(energy.max() > 0, "定剪无可测原声")
    # Compare residual energy so a matching waveform at the wrong gain also fails.
    def residual(a, b):
        return np.sum(np.square(a - b, dtype=np.float64), axis=0)

    diff = residual(reference, active)
    require(np.all(diff <= .05 * energy + 1e-8 * count), "成片原声波形不符")
    for pos in range(0, count, RATE // 5):
        a, b = reference[pos:pos+RATE//5], active[pos:pos+RATE//5]
        power = np.sum(np.square(a, dtype=np.float64), axis=0)
        require(np.all(residual(a, b) <= .15 * power + 1e-6 * len(a)),
                f"成片原声在采样 {pos} 附近错位或被替换")
    return dict(samples=count, padding=len(decoded)-count, channels=reference.shape[1],
                relative_error=round(float(diff.sum()/energy.sum()), 7))


def _detail(gray):
    """Measure edges above the encoder noise floor in both directions."""
    w, h = gray.size
    energy = 0
    for dx, dy in ((1, 0), (0, 1)):
        if w > dx and h > dy:
            edges = ImageChops.difference(gray.crop((dx, dy, w, h)), gray.crop((0, 0, w-dx, h-dy)))
            energy += sum((i-12)**2 * n for i, n in enumerate(edges.histogram()) if i > 12)
    return energy / (w*h)


def _tiles(pic, span):
    size = tuple(max(1, round(n / span)) for n in pic.size)
    return pic.resize(size, Image.Resampling.BOX)


def _pixels(expected, picture, where):
    """Check local luma, low-frequency colour, and loss of source detail."""
    src, dst = expected.convert("L"), picture.convert("L")
    error = ImageChops.difference(src, dst)
    mae = ImageStat.Stat(error).mean[0]
    fine = _tiles(error, 2).getextrema()[1]
    # Low-pass before colour subtraction to accommodate 4:2:0 chroma.
    colour = ImageChops.difference(_tiles(expected, 8), _tiles(picture, 8))
    peak = max(high for low, high in colour.getextrema())
    require(mae <= 5 and fine <= 36 and peak <= 36,
            f"{where} 与已审素材不符，疑似错帧、遮挡或替换，亮差 {mae:.2f}/{fine}、色差 {peak}")
    energy = _detail(src)
    ratio = _detail(dst)/energy if energy >= 1 else None
    require(ratio is None or ratio >= .55, f"{where} 编码后细节模糊")
    return dict(luma_mae=round(mae, 4), local_luma=fine, local_rgb=peak,
                detail_ratio=None if ratio is None else round(ratio, 4))


def _picture(src, row, size):
    x, y, w, h = row["crop"]
    a, b, tw, th = row["box"]
    require(0 <= x < x+w <= src.width and 0 <= y < y+h <= src.height
            and 0 <= a < a+tw <= size[0] and 0 <= b < b+th <= size[1],
            f"第 {row['frame']} 帧裁区或显示框越界")
    tile = src.crop((x, y, x+w, y+h))
    for shape in [*row["scales"], (tw, th)]:
        if tuple(shape) != tile.size:
            tile = tile.resize(shape, Image.Resampling.LANCZOS)
    if tile.size == tuple(size):
        return tile
    frame = Image.new("RGB", size, "black")
    frame.paste(tile, (a, b))
    return frame


def _runs(rows):
    """Start another decoder when an edit jumps back within the same file."""
    start = 0
    for i in range(1, len(rows)):
        if (rows[i]["asset"] != rows[i-1]["asset"]
                or rows[i]["media_frame"] < rows[i-1]["media_frame"]):
            yield rows[start:i]
            start = i
    if rows:
        yield rows[start:]


def _sources(media, assets, plan):
    # Assets may reappear in different shots. Never advance by shot-local frame
    # number or by the original timestamp of an independently trimmed recording.
    for rows in _runs(plan["frames"]):
        key = rows[0]["asset"]
        numbers = [row["media_frame"] for row in rows]
        with closing(_frames(media[key], assets[key]["size"], numbers)) as frames:
            yield from frames


def _operations(source, clock):
    """Match each operation by identity, even when the body order is different."""
    original = {e["id"]: e for e in source["events"]}
    events = clock["events"]
    require(len(events) == len(original) and len(events) % 2 == 0
            and set(original) == {e["id"] for e in events}, "操作事件缺失")
    points = {}
    for click, result in zip(events[::2], events[1::2], strict=True):
        start, stop = click["frames"][0], result["frames"][1]
        left = original[click["id"]]["frames"][0]
        right = original[result["id"]]["frames"][1]
        require(clock["source_frames"][start:stop] == list(range(left, right)),
                f"第 {start} 帧点击到回显未按原速完整保留")
        for event, kind in ((click, "click"), (result, "result")):
            raw = original[event["id"]]
            require(raw.get("region") and event.get("region") == raw["region"]
                    and event["kind"] == raw["kind"] == kind
                    and event["frames"] == [start+i-left for i in raw["frames"]],
                    f"第 {start} 帧操作区域或时钟缺失、变更")
        for n in range(start, stop):
            active = [e for e in (click, result) if e["frames"][0] <= n < e["frames"][1]]
            regions = {tuple(e["region"]) for e in active or (click, result)}
            points[n] = (click["id"], sorted(regions))
    return points


def _binding(source, clock, assets, plan, view):
    end = source["opening"][1]
    width, height = source["size"]
    w, h = plan["size"]
    ratio = min(Fraction(w, width), Fraction(h, height))
    operations = _operations(source, clock)
    require(len(plan["frames"]) == len(clock["source_frames"]) == clock["frames"]
            and clock["opening"] == [0, end], f"{view} 画面数或开头与时钟不符")
    for n, row in enumerate(plan["frames"]):
        where = f"{view} {row['shot']} 第 {n} 帧"
        src = clock["source_frames"][n]
        require(row["frame"] == n and row["source_frame"] == src
                and row["asset"] in assets, f"{where} 原片或定剪映射不符")
        for left, top, right, bottom in _regions(row):
            for x, y, bw, bh in plan["avoid"]:
                require(right <= x or left >= x+bw or bottom <= y or top >= y+bh,
                        f"{where} 关键区与已审避让区重叠")
        if n < end:
            x, y, bw, bh = row["box"]
            require(src == n and row["asset"] == "original" and not row["scales"]
                    and row["crop"] == [0, 0, width, height]
                    and abs(bw-width*ratio) <= 1 and abs(bh-height*ratio) <= 1
                    and abs(2*x + bw - w) <= 2 and abs(2*y + bh - h) <= 2,
                    f"{where} 改动作者开头")
        if row["asset"] == "original":
            require(row["media_frame"] == src, f"{where} 原片错帧")
        else:
            asset = assets[row["asset"]]
            a, b = asset["source_frames"]
            u, v = asset["media_frames"]
            require(asset["kind"] == "screen" or (asset["kind"] == "visual" and n not in operations),
                    f"{where} 图解不能替代操作或回显")
            require(view in asset["views"] and a <= src < b
                    and u <= row["media_frame"] == u + src - a < v,
                    f"{where} 与获准的媒体时窗不符")
        selected = source if row["asset"] == "original" else assets[row["asset"]]
        required = required_regions(source, src, selected)
        require(all(rect in row["regions"] for rect in required), f"{where} 缺操作或数据区域")
        data = [i for i, item in enumerate(source["data"])
                if item["source_frames"][0] <= src < item["source_frames"][1]]
        require(data == row["data"] and all(row["fields"] == source["data"][i]["fields"] for i in data),
                f"{where} 数据窗口或字段不符")
    return operations


def _encode(media, assets, plan, cut_dir, movie):
    width, height = plan["size"]
    # One soft subtitle stream, never a text overlay on the authored picture.
    args = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{width}x{height}",
            "-framerate", "30", "-i", "pipe:0", "-f", "wav", "-i", cut_dir/"voice.wav",
            "-f", "srt", "-i", cut_dir/"subtitle.srt",
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0",
            "-map_metadata", "-1", "-map_chapters", "-1",
            "-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast", "-crf", "12",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
            "-disposition:s:0", "0", "-movflags", "+faststart", "-movie_timescale", "48000",
            "-video_track_timescale", "48000", "-n", movie]
    with _pipe(args, writing=True) as stream, closing(_sources(media, assets, plan)) as frames:
        for pic, row in zip(frames, plan["frames"], strict=True):
            stream.write(_picture(pic, row, plan["size"]).tobytes())


def _time(ms):
    sec, frac = divmod(ms, 1000)
    hour, sec = divmod(sec, 3600)
    minute, sec = divmod(sec, 60)
    return f"{hour:02}:{minute:02}:{sec:02},{frac:03}"


def _subtitles(movie, words):
    decoded = subprocess.check_output([*FFMPEG, "-i", movie, "-map", "0:s:0",
                                      "-c:s", "srt", "-f", "srt", "pipe:1"])
    cues = decoded.decode("utf-8").replace("\r\n", "\n").strip().split("\n\n")
    require(len(cues) == len(words), "内封字幕数量不符")
    for n, (cue, word) in enumerate(zip(cues, words, strict=True), 1):
        start, end = word["samples"]
        timing = f"{_time((start+47)//48)} --> {_time(end//48)}"
        require(cue.splitlines() == [str(n), timing, word["text"]], f"第 {n} 条内封字幕或时钟改变")


def _regions(row):
    x, y, w, h = row["crop"]
    a, b, tw, th = row["box"]
    for left, top, width, height in row["regions"]:
        require(x <= left < left+width <= x+w and y <= top < top+height <= y+h,
                f"第 {row['frame']} 帧关键区域被裁掉")
        yield (a+(left-x)*tw//w, b+(top-y)*th//h,
               a+((left+width-x)*tw+w-1)//w, b+((top+height-y)*th+h-1)//h)


def _compare(raw, decoded, row, where):
    # Reconstruct independently of _picture so a compositor placing the wrong
    # portion of the asset in a valid box cannot verify its own output.
    left, top, width, height = row["crop"]
    ref = raw.crop((left, top, left+width, top+height))
    for stage in row["scales"]:
        ref = ref.resize(stage, Image.Resampling.LANCZOS)
    x, y, w, h = row["box"]
    ref = ref.resize((w, h), Image.Resampling.LANCZOS)
    if ref.size != decoded.size:
        margin = x, y, decoded.width-w-x, decoded.height-h-y
        ref = ImageOps.expand(ref, margin, fill="black")
    metrics = _pixels(ref, decoded, where)
    parts = []
    for i, rect in enumerate(_regions(row), 1):
        if rect == (0, 0, *ref.size):
            part = metrics
        else:
            part = _pixels(ref.crop(rect), decoded.crop(rect), f"{where} 关键区 {i}")
        parts.append(dict(bounds=list(rect), **part))
    return dict(frame=row["frame"], shot=row["shot"], source_frame=row["source_frame"],
                asset=row["asset"], media_frame=row["media_frame"], regions=parts, **metrics)


def _change(first, second):
    return max(high for _, high in ImageChops.difference(first, second).getextrema())


def _visible(before, after, prior, current, where):
    """Check the event at reading size, including changes on a solid background."""
    size = current.size
    target = after.resize(size, Image.Resampling.BOX)
    prior_target = before.resize(size, Image.Resampling.BOX)
    observed_before = prior_target if prior is None else prior.resize(size, Image.Resampling.BOX)
    native = _change(before, after)
    projected = _change(prior_target, target)
    decoded = _change(observed_before, current)
    if native >= 48:
        require(projected >= 12 and decoded >= max(12, projected*.2),
                f"{where} 指针或回显在预览中消失")
    return dict(native=native, projected=projected, decoded=decoded,
                baseline="source" if prior is None else "decoded")


def _windows(screen, row, regions, assets, size, *, preceding=False):
    preview = screen.resize(size, Image.Resampling.BOX)
    source = assets["original"]
    seen = {}
    for rect in regions:
        try:
            mapped = map_region(source, assets[row["asset"]], list(rect))
            bounds = next(_regions(dict(row, regions=[mapped])))
        except ValueError:
            # A new shot may introduce a region absent in the preceding shot.
            # In that case record the original preceding frame as the baseline.
            if preceding:
                continue
            raise
        l, t, r, b = bounds
        pw, ph = size
        sw, sh = screen.size
        shown = preview.crop((l*pw//sw, t*ph//sh, (r*pw+sw-1)//sw, (b*ph+sh-1)//sh))
        seen[rect] = (shown, bounds)
    return seen


def _inspect_event(before, after, screen, previous, row, regions, assets, size, where):
    actual = _windows(screen, row, regions, assets, size)
    changes = []
    for rect, (shown, bounds) in actual.items():
        x, y, w, h = rect
        raw_box = x, y, x+w, y+h
        prior = previous[rect][0] if rect in previous else None
        change = _visible(before.crop(raw_box), after.crop(raw_box), prior, shown, where)
        changes.append(dict(region=list(rect), bounds=list(bounds), **change))
    return changes


def _verify(movie, view, media, assets, plan, clock, reference, operations):
    count = clock["frames"]
    _clock(movie, plan["size"], count, clock["fps"])
    _subtitles(movie, clock["words"])
    audio = subprocess.check_output([*FFMPEG, "-i", movie, "-map", "0:a:0", "-f", "f32le", "pipe:1"])
    sound = _waveform(reference, np.frombuffer(audio, "<f4").reshape(-1, 1))
    measured = []
    # Re-read actual source transitions, even when the chosen asset is a separate
    # capture. Adjacent windows share a decoder, not a single screenshot.
    rows = [dict(asset="original", media_frame=m) for n in sorted(operations)
            for src in [clock["source_frames"][n]] for m in (max(0, src-1), src)]
    pending = {key for key, regions in operations.values()}
    previous = {}
    with closing(_sources(media, assets, {"frames": rows})) as raw, \
            closing(_sources(media, assets, plan)) as originals, \
            closing(_frames(movie, plan["size"], range(count))) as decoded:
        for src, dst, row in zip(originals, decoded, plan["frames"], strict=True):
            where = f"{view} {row['shot']} 第 {row['frame']} 帧"
            check = _compare(src, dst, row, where)
            if row["frame"] in operations:
                key, regions = operations[row["frame"]]
                changes = _inspect_event(next(raw), next(raw), dst, previous, row,
                                         regions, assets, PREVIEW[view], where)
                check["operation"] = changes
                if any(min(delta[k] for k in ("native", "projected", "decoded")) >= 12
                       for delta in changes):
                    pending.discard(key)
            n = row["frame"] + 1
            if n in operations:
                previous = {}
                if clock["source_frames"][n] == row["source_frame"] + 1:
                    previous = _windows(dst, row, operations[n][1], assets, PREVIEW[view], preceding=True)
            measured.append(check)
        require(next(raw, None) is None, "操作采样多出画面")
    require(not pending, f"{view} 操作 {sorted(pending)} 未见变化，待核")
    return dict(file=movie.name, sha256=digest(movie), size=plan["size"], frames=count,
                subtitles=len(clock["words"]), audio=sound, checks=measured)


def render(source, media, clock, cut_dir, budget, folder):
    """The caller verifies upstream approvals and atomically installs the result."""
    assets = {asset["id"]: asset for asset in source["assets"]}
    assets["original"] = source
    for key in {row["asset"] for view in VIEWS for row in budget["views"][view]["frames"]}:
        require(key in media and key in assets and digest(media[key]) == assets[key]["sha256"],
                f"{key} 已审媒体缺失或更换")
    with wave.open(str(cut_dir/"voice.wav"), "rb") as voice:
        require(voice.getparams()[:4] == (1, 2, RATE, clock["samples"])
                and clock["fps"] == 30 and clock["samples"] == clock["frames"]*1600,
                "定剪原声格式或时钟不符")
        pcm = voice.readframes(clock["samples"])
        require(len(pcm) == clock["samples"]*2, "定剪原声缺采样")
        reference = np.frombuffer(pcm, "<i2").astype(np.float32).reshape(-1, 1)/32768
    results = {}
    for view in VIEWS:
        plan = budget["views"][view]
        operations = _binding(source, clock, assets, plan, view)
        movie = folder / (view+".mp4")
        _encode(media, assets, plan, cut_dir, movie)
        results[view] = _verify(movie, view, media, assets, plan, clock, reference, operations)
    return dict(views=results, reading="pending", device="pending", enhanced=False)


def _points(clock, rows):
    picks = set()
    for _, group in groupby(rows, key=lambda row: row["shot"]):
        shot = list(group)
        first, last = shot[0]["frame"], shot[-1]["frame"]
        picks.update([first, (first+last+1)//2, last, shot[0]["max_frame"], shot[0]["smallest_frame"]])
        for prev, cur in zip(shot, shot[1:]):
            if any(prev[k] != cur[k] for k in ("crop", "box", "scales", "data")):
                picks.update((prev["frame"], cur["frame"]))
    for item in clock.get("data", []):
        a, b = item["frames"]
        picks.update((a, (a+b)//2, b-1))
    for ids, group in groupby(rows, key=lambda row: row["data"]):
        if ids:
            window = list(group)
            picks.update(window[i]["frame"] for i in (0, len(window)//2, -1))
    for event in clock["events"]:
        for n in event["frames"]:
            picks.update((n-1, n, n+1))
    return sorted(n for n in picks if 0 <= n < len(rows))


def extract(clock, budget, render_dir, folder):
    """Show the final bytes at reading size. Do not include expected answers."""
    records = []
    for view in VIEWS:
        plan = budget["views"][view]
        movie = render_dir / (view+".mp4")
        stamp = digest(movie)
        points = _points(clock, plan["frames"])
        with closing(_frames(movie, plan["size"], points)) as pictures:
            for n, image in zip(points, pictures, strict=True):
                path = folder / (fingerprint([stamp, view, n])[:32]+".png")
                with path.open("xb") as stream:
                    image.resize(PREVIEW[view], Image.Resampling.BOX).save(stream, format="PNG")
                records.append(dict(file=path.name, sha256=digest(path), view=view,
                                    shot=plan["frames"][n]["shot"], frame=n, size=list(PREVIEW[view])))
        require(stamp == digest(movie), f"{view} 提取期间成片发生变化")
    return dict(frames=records)
