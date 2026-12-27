"""Compose approved frame-based titles on a clean movie. Verify the encoded file."""

import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import wave
from fractions import Fraction
from pathlib import Path

import numpy as np

RATE = 48000
FF = [
    "ffmpeg",
    "-nostdin",
    "-v",
    "error",
    "-xerror",
    "-threads",
    "3",
    "-filter_threads",
    "2",
    "-filter_complex_threads",
    "2",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def probe(path):
    data = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_chapters",
                "-of",
                "json",
                path,
            ]
        )
    )
    video = next(
        (
            x
            for x in data["streams"]
            if x["codec_type"] == "video"
            and not x.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    require(video is not None, "缺少视频流")
    return (
        video,
        [x for x in data["streams"] if x["codec_type"] == "audio"],
        data.get("chapters", []),
    )


def validate(source, cards, fps, frames, cover):
    require(
        type(cover) is int
        and cover >= 0
        and type(frames) is int
        and frames > 0
        and fps > 0,
        "视频时钟无效",
    )
    require(cards, "没有可合成的手写标题")
    v, audio, chapters = probe(source)
    require(
        len(audio) == 1 and audio[0]["channels"] in (1, 2),
        "请使用只带单声道或立体声混音的底稿",
    )
    require(
        v.get("nb_frames") == str(frames + cover)
        and Fraction(v["avg_frame_rate"]) == fps
        and Fraction(v["r_frame_rate"]) == fps,
        "底稿须为同帧率恒定帧率视频，帧数应等于正文加封面",
    )
    require(
        abs(float(v.get("start_time", 0))) < 0.0001
        and not any(s.get("rotation") for s in v.get("side_data_list", [])),
        "请先将视频旋转与起点归一到实际画布",
    )
    require(v["width"] % 2 == 0 and v["height"] % 2 == 0, "请使用偶数尺寸底稿")
    ids = set()
    end = 0
    for item in cards:
        name = item["id"]
        start, length = item["start"], item["frames"]
        require(name not in ids, f"重复标题编号 {name}")
        ids.add(name)
        require(
            type(start) is int
            and type(length) is int
            and start >= end
            and length > 0
            and start + length <= frames,
            f"标题时间重叠或超界 {name}",
        )
        end = start + length
        x, y, w, h = item["box"]
        require(
            all(type(t) is int for t in item["box"])
            and min(x, y) >= 0
            and min(w, h) > 0
            and x + w <= v["width"]
            and y + h <= v["height"],
            f"文字区越界 {name}",
        )
        require(
            item.get("paper") is None or re.fullmatch("#[0-9a-fA-F]{6}", item["paper"]),
            "纸底颜色应为 #RRGGBB",
        )
        overlay, _, _ = probe(item["overlay"])
        require(
            (overlay["width"], overlay["height"]) == (w, h)
            and overlay.get("pix_fmt") == "argb"
            and overlay["codec_name"] == "qtrle"
            and Fraction(overlay["avg_frame_rate"]) == fps
            and int(overlay["nb_frames"]) == length,
            f"标题透明轨尺寸、帧数或帧率不符 {name}",
        )
        timing = json.loads(Path(item["events"]).read_text(encoding="utf-8"))
        hits = [event["frame"] for event in timing["events"]]
        a, b = timing["underline"]
        require(
            hits
            and hits == sorted(set(hits))
            and 0 <= hits[0] <= hits[-1] < a < b <= length,
            f"字符或黄线时钟不符 {name}",
        )
        item["hits"] = hits
        item["underline"] = [a, b]
    return v, audio[0]["channels"], chapters


def read_keys(item, fps):
    with wave.open(str(item["keys"])) as wav:
        count = round(item["frames"] * RATE / fps)
        require(
            (
                wav.getframerate(),
                wav.getnchannels(),
                wav.getsampwidth(),
                wav.getnframes(),
            )
            == (RATE, 1, 2, count),
            f"键声轨规格或长度不匹配 {item['id']}",
        )
        keys = (
            np.frombuffer(wav.readframes(count), dtype="<i2").astype(np.float32) / 32768
        )
    require(len(keys) == count, "键声轨截断")
    times = [round(n * RATE / fps) for n in item["hits"]]
    require(
        not np.any(keys[: times[0]]) and all(np.any(keys[t : t + 960]) for t in times),
        f"按键与落字未对齐 {item['id']}",
    )
    return keys


def sound(src, target, channels, count):
    subprocess.run(
        [
            *FF,
            "-copyts",
            "-start_at_zero",
            "-i",
            src,
            "-map",
            "0:a:0",
            "-af",
            f"aresample={RATE}:first_pts=0,apad,atrim=end_sample={count}",
            "-ac",
            str(channels),
            "-f",
            "f32le",
            target,
        ],
        check=True,
    )
    return np.memmap(target, dtype="<f4", mode="r", shape=(count, channels))


def samples(item, cover, fps, count):
    start = round((item["start"] + cover) * RATE / fps)
    keys = read_keys(item, fps)
    n = min(len(keys), count - start)
    return slice(start, start + n), keys[:n]


def mix(base, cards, cover, fps, tmp):
    count, channels = base.shape
    target = tmp / "mix.f32"
    mixed = np.memmap(target, dtype="<f4", mode="w+", shape=base.shape)
    mixed[:] = base
    for card in cards:
        region, keys = samples(card, cover, fps, count)
        mixed[region] += keys[:, None] / math.sqrt(channels)
    peak = max(float(mixed.max()), -float(mixed.min()))
    require(math.isfinite(peak), "非有限音频采样")
    gain = 0.89 / max(0.89, peak)
    if gain < 1:
        mixed *= gain
    mixed.flush()
    return target, gain


def layer_list(tmp, cards, fps):
    # One demuxer switches between clips. Durations are absolute frame deltas,
    # so gaps do not add silence or shift the next title.
    width = max(c["box"][2] for c in cards)
    height = max(c["box"][3] for c in cards)
    listing = ["ffconcat version 1.0"]
    for i, card in enumerate(cards):
        _, _, w, h = card["box"]
        layer = tmp / f"layer-{i}.mov"
        path = Path(card["overlay"]).resolve()
        paper = card.get("paper")
        if not paper and (w, h) == (width, height):
            layer.symlink_to(path)
        else:
            args = [*FF, "-i", path]
            pad = f"format=argb,pad={width}:{height}:0:0:color=black@0,format=argb"
            if paper:
                args += [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c={paper}:s={w}x{h}:r={fps},format=rgb24",
                    "-filter_complex",
                    f"[1:v][0:v]overlay=shortest=1:format=rgb,{pad}",
                ]
            else:
                args += ["-vf", pad]
            subprocess.run(
                [
                    *args,
                    "-frames:v",
                    str(card["frames"]),
                    "-an",
                    "-c:v",
                    "qtrle",
                    layer,
                ],
                check=True,
            )
        listing.append(f"file '{layer.name}'")
        if i + 1 < len(cards):
            duration = Fraction(cards[i + 1]["start"] - card["start"]) / fps
            listing.append(f"duration {float(duration):.12f}")
    sequence = tmp / "layers.ffconcat"
    sequence.write_text("\n".join(listing) + "\n", encoding="utf-8")
    return sequence


def render(source, target, sequence, pcm, channels, cards, fps, cover):
    # In FFmpeg 8 overlay's position and enable counters are offset by one.
    # Use the same presentation timestamp for both, including the last frame.
    gates = [
        f"between(floor(t*{fps}+0.5),{c['start'] + cover},{c['start'] + cover + c['frames'] - 1})"
        for c in cards
    ]

    def axis(index):
        return "+".join(
            f"{card['box'][index]}*{gate}" for gate, card in zip(gates, cards)
        )

    first = cards[0]["start"] + cover
    graph = (
        f"[0:v]settb=expr={1 / fps},setpts=N[clean];"
        f"[1:v]settb=expr={1 / fps},setpts=PTS-STARTPTS+{first}[titles];"
        f"[clean][titles]overlay=x='{axis(0)}':y='{axis(1)}':enable='{'+'.join(gates)}':format=yuv444,format=yuv420p[out]"
    )
    subprocess.run(
        [
            *FF,
            "-i",
            source,
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            sequence,
            "-f",
            "f32le",
            "-ar",
            str(RATE),
            "-ac",
            str(channels),
            "-i",
            pcm,
            "-filter_complex",
            graph,
            "-map",
            "[out]",
            "-map",
            "2:a:0",
            "-map_chapters",
            "0",
            "-map_metadata",
            "0",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-threads",
            "5",
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-movflags",
            "+faststart",
            target,
        ],
        check=True,
    )


def read_frame(path, n, fps, box, alpha=False):
    x, y, w, h = box
    fmt = "rgba" if alpha else "rgb24"
    stamp = max(0, (n - 0.25) / float(fps))
    buf = subprocess.check_output(
        [
            *FF,
            "-ss",
            f"{stamp:.12f}",
            "-i",
            path,
            "-frames:v",
            "1",
            "-vf",
            f"crop={w}:{h}:{x}:{y}:exact=1,format={fmt}",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    return np.frombuffer(buf, np.uint8).reshape(h, w, len(fmt) if alpha else 3)


def measure(movie, card, fps, cover, base, soundtrack, gain, *, body_frames=None, following=()):
    name = card["id"]
    from title_motion import visual, sound_hits

    n = card["underline"][1] - 1
    if body_frames is None:
        body_frames = round(len(base) * fps / RATE) - cover
    image = visual(
        movie, card, fps, cover, body_frames=body_frames, following=following
    )
    region, keys = samples(card, cover, fps, len(base))
    # Least-squares component of the decoded change attributable to the keys.
    residual = (soundtrack[region] - gain * base[region]).sum(axis=1) / math.sqrt(
        base.shape[1]
    )
    ratio = float(np.dot(keys, residual) / np.dot(keys, keys) / gain)
    presses = sound_hits(
        base[region], soundtrack[region], keys, card["hits"], fps, gain, RATE
    )
    warnings = []
    if not image["letters_ok"]:
        at = image["first_error_frames"]["ink"]
        warnings.append(f"{name} 逐字出现时刻或文字区域不匹配，正文帧 {at - cover}，成片帧 {at}")
    if not image["marker_ok"]:
        at = image["first_error_frames"]["gold"]
        warnings.append(f"{name} 黄线未可靠检出，正文帧 {at - cover}，成片帧 {at}")
    if not image["exit_ok"]:
        first = image["exit_residues"][0][0]
        warnings.append(f"{name} 退场后仍有文字或黄线残留，正文帧 {first - cover}，成片帧 {first}")
    if not 0.40 <= ratio <= 1.60 or any(not 0.25 <= k <= 1.70 for _, k in presses):
        warnings.append(f"{name} 轻键声可能缺失、偏移或重复，请复听")
    return {
        "id": name,
        "start": card["start"],
        "sample_frame": card["start"] + cover + n,
        "events": len(card["hits"]),
        **image,
        "key_onsets": presses,
        "keys_projection": round(ratio, 4),
        "warnings": warnings,
        "passed": not warnings,
    }


def _measure_cards(movie, cards, fps, frames, cover, clean, actual, gain):
    return [
        measure(
            movie, card, fps, cover, clean, actual, gain,
            body_frames=frames,
            following=(cards[j] for j in range(i + 1, len(cards))),
        )
        for i, card in enumerate(cards)
    ]


def compose(
    source: Path,
    output: Path,
    cards: list[dict],
    fps: Fraction,
    frames: int,
    *,
    cover_frames=0,
):
    """Render a new MP4. Start and length use body frames, excluding any cover."""
    source = Path(source).resolve(strict=True)
    output = Path(output)
    require(
        output.suffix.lower() == ".mp4"
        and not (output.exists() or output.is_symlink()),
        "输出须为新的 MP4 文件",
    )
    fps = Fraction(str(fps))
    cards = sorted([dict(c) for c in cards], key=lambda c: c["start"])
    v, channels, chapters = validate(source, cards, fps, frames, cover_frames)
    before = sha(source)
    total = frames + cover_frames
    count = round(total * RATE / fps)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        d = Path(tmp)
        base = sound(source, d / "base.f32", channels, count)
        pcm, gain = mix(base, cards, cover_frames, fps, d)
        sequence = layer_list(d, cards, fps)
        movie = d / "output.mp4"
        render(source, movie, sequence, pcm, channels, cards, fps, cover_frames)
        result, tracks, sections = probe(movie)
        require(
            (
                result["width"],
                result["height"],
                Fraction(result["avg_frame_rate"]),
                int(result["nb_frames"]),
            )
            == (v["width"], v["height"], fps, total),
            "成片画幅、帧率或帧数变化",
        )
        require(
            len(tracks) == 1
            and tracks[0]["channels"] == channels
            and abs(float(tracks[0]["duration"]) - float(total / fps)) < 0.024,
            "成片混音时钟或声道异常",
        )
        require(
            len(chapters) == len(sections)
            and all(
                old.get("tags", {}).get("title") == new.get("tags", {}).get("title")
                and all(
                    abs(float(old[k]) - float(new[k])) <= 0.0011
                    for k in ["start_time", "end_time"]
                )
                for old, new in zip(chapters, sections)
            ),
            "章节数量、标题或时钟变化",
        )
        decoded = sound(movie, d / "encoded.f32", channels, count)
        rows = _measure_cards(movie, cards, fps, frames, cover_frames, base, decoded, gain)
        warnings = [issue for row in rows for issue in row["warnings"]]
        require(before == sha(source), "合成期间底稿已发生变化")
        signature = sha(movie)
        os.link(movie, output)
    return {
        "file": str(output),
        "sha256": signature,
        "source_sha256": before,
        "fps": str(fps),
        "frames": total,
        "body_frames": frames,
        "cover_frames": cover_frames,
        "size": [v["width"], v["height"]],
        "chapters": len(chapters),
        "gain_db": round(20 * math.log10(gain), 3),
        "cards": rows,
        "passed": not warnings,
        "warnings": warnings,
        "verification": "逐帧回读文字区，核对落字、黄线、退场和实际混音中的键声。仍需实际复听。",
    }


def _audio_reference(path, channels, count, fps, cover, source_cover, target):
    """Align the clean source and final movie by their respective cover offsets."""
    shift = round(Fraction(cover - source_cover) * RATE / fps)
    reference = sound(path, target, channels, count - shift)
    if shift <= 0:
        return reference[-shift:]
    result = np.memmap(
        target.with_suffix(".aligned"), dtype="<f4", mode="w+", shape=(count, channels)
    )
    result[:shift] = 0
    result[shift:] = reference
    return result


def _gain(clean, encoded):
    # Derive normalisation gain from active voice windows. Do not derive it
    # from the target key strokes: doing so would hide doubled stems.
    ratios = []
    for i in range(0, len(clean), RATE):
        left = clean[i : i + RATE].ravel().astype(float)
        right = encoded[i : i + RATE].ravel().astype(float)
        energy = float(left @ left)
        if energy > len(left) * 1e-6:
            ratios.append(float(left @ right) / energy)
    gain = float(np.median(ratios)) if ratios else 1.0
    require(math.isfinite(gain) and gain > 0, "原声未对齐或录音与输出不符")
    return gain


def verify_encoded(
    movie,
    cards,
    fps,
    frames,
    *,
    source,
    cover_frames=0,
    source_cover_frames=0,
    mix=None,
):
    """Read-only verification of a rendered movie against its edit layers.

    source supplies the voice before adding keyboard effects; mix, when given,
    is the approved body-only mix. Both support mono and stereo.
    """
    movie = Path(movie).resolve(strict=True)
    source = Path(source).resolve(strict=True)
    require(movie != source, "请提供未加本组键声的原声或底稿")
    rate = Fraction(str(fps))
    require(
        type(source_cover_frames) is int and source_cover_frames >= 0, "底稿偏移无效"
    )
    rows = sorted((dict(c) for c in cards), key=lambda c: c["start"])
    signature = sha(movie)
    v, channels, chapters = validate(movie, rows, rate, frames, cover_frames)
    total = frames + cover_frames
    count = round(total * RATE / rate)
    for row in rows:
        record = json.loads(Path(row["events"]).read_text(encoding="utf-8"))
        if row.get("lines") is not None:
            from unicodedata import normalize

            expected = "".join("".join(row["lines"]).split())
            printed = "".join(event["char"] for event in record["events"])
            require(
                normalize("NFC", printed) == normalize("NFC", expected),
                f"{row['id']} 字轨原文与分镜不同",
            )
        if "char_frames" in row:
            require(row["hits"] == row["char_frames"], f"{row['id']} 逐字时钟有变化")
        if "expected_underline" in row:
            require(
                row["underline"] == row["expected_underline"],
                f"{row['id']} 黄线时钟有变化",
            )
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        clean = _audio_reference(
            source,
            channels,
            count,
            rate,
            cover_frames,
            source_cover_frames,
            home / "voice.f32",
        )
        actual = sound(movie, home / "movie.f32", channels, count)
        gain = _gain(clean, actual)
        if mix is not None:
            mixed = _audio_reference(
                Path(mix), channels, count, rate, cover_frames, 0, home / "mix.f32"
            )
            # Validate encoded audio identity in the active body. The original
            # voice and each individual keystroke are also tested separately.
            active = slice(round(cover_frames * RATE / rate), count)
            deviation = actual[active] - mixed[active]
            require(
                np.mean(deviation**2) <= max(1e-8, 0.05 * np.mean(mixed[active] ** 2)),
                "实际音轨与确认混音不匹配，请检查时钟和版本",
            )
        checks = _measure_cards(movie, rows, rate, frames, cover_frames, clean, actual, gain)
    warnings = [issue for row in checks for issue in row["warnings"]]
    require(not warnings, "成片字效退回 " + "；".join(warnings[:8]))
    require(sha(movie) == signature, "复核期间视频变化")
    return {
        "passed": True,
        "sha256": signature,
        "body_frames": frames,
        "frames": total,
        "cover_frames": cover_frames,
        "fps": str(rate),
        "size": [v["width"], v["height"]],
        "chapters": len(chapters),
        "cards": checks,
        "keys": sum(len(item["hits"]) for item in rows),
        "warnings": warnings,
    }


def verify_batch(
    folder, view, *, movie=None, cover_frames=None, expected=None, source=None, mix=None
):
    """Re-read a batch's media, including old hash-only receipts, without mutating it."""
    root = Path(folder).resolve(strict=True)

    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    report = read(root / "结果.json")
    job = report["jobs"][view]
    output = report.get("videos", {}).get(view)
    layers = report["layers"][view]

    def local(name):
        path = root / name
        require(
            not path.is_symlink()
            and path.resolve().is_relative_to(root)
            and path.is_file()
            and sha(path) == report["files"].get(name),
            "字效批次文件不符 " + name,
        )
        return path

    if movie is None:
        require(output, "仅有透明素材，复核成片时需指定实际视频")
        movie = local(output["file"])
        require(sha(movie) == output["sha256"], "实际视频与批次不符")
    if source is None:
        source = job.get("video")
    require(source is not None, "请指定未加本次字效的底稿音轨")
    if output and Path(source).resolve() == Path(job["video"]).resolve():
        require(sha(source) == output["source_sha256"], "底稿已变化，待复核")
    fps = Fraction(
        str(output["fps"] if output else read(local("逐处时间.json"))["fps"])
    )
    frames = output["body_frames"] if output else read(local("逐处时间.json"))["frames"]
    if expected is None:
        expected = read(local("字效清单.json"))
    require(len(expected) == len(layers) > 0, "分镜与成片字轨数量不同")
    cards = []
    for spec, layer in zip(expected, layers, strict=True):
        require(
            all(spec[k] == layer[k] for k in ("id", "start", "frames")),
            "标题与顺序不匹配",
        )
        card = {**layer, **{k: local(layer[k]) for k in ("overlay", "keys", "events")}}
        card["lines"] = spec["lines"]
        if "keys" in spec:
            card["char_frames"] = [n - spec["start"] for n in spec["keys"]]
            card["expected_underline"] = [n - spec["start"] for n in spec["underline"]]
        else:
            from title_plan import schedule

            timing = schedule(spec, fps)
            card["char_frames"] = timing["char_frames"]
            card["expected_underline"] = timing["underline"]
        require(card.get("box") is not None, "成片核查需要画幅内的实际文字位置")
        cards.append(card)
    if cover_frames is None:
        cover_frames = job.get("cover_frames", 0)
    return verify_encoded(
        movie,
        cards,
        fps,
        frames,
        source=source,
        cover_frames=cover_frames,
        source_cover_frames=job.get("cover_frames", 0),
        mix=mix,
    )


def verify_cut(root, movie, view, cover_frames=0):
    """Check the actual composited area and audio from an approved layered Cut project."""
    import sys

    root = Path(root).resolve(strict=True)
    broll = Path(__file__).resolve().parent
    cut = broll.parents[2] / "scripts"
    sys.path[:0] = [str(broll), str(cut)]
    try:
        import title_plan

        require(
            Path(title_plan.__file__).resolve().parent == broll, "标题扫描器版本不匹配"
        )
        plan = title_plan.scan(root)
        require(not plan["pending"], "尚有未决字板 " + str(plan["pending"][:4]))
        if not plan["cards"]:
            return None
        import text_cards
        from check_plan import verify

        require(Path(text_cards.__file__).resolve().parent == cut, "标题装配版本不匹配")
        project = json.loads((root / "project.json").read_text(encoding="utf-8"))
        require(view in project["canvases"], "本期没有目标画幅")
        task, rows, _, _ = verify(
            root / "任务.json", root / "分镜.json", root / "确认.json", True
        )
        fps = Fraction(str(project["fps"]))
        require(fps == Fraction(plan["fps"]), "工程与字效帧率不同")
        text_cards.verify_files(root, project, task, rows, fps, sha)
        text_cards.verify_mix(root, project, rows, fps, sha)
        layer_cards = list(text_cards.cards(root, project, task, rows, fps, sha))
        require(len(layer_cards) == len(plan["cards"]), "分镜与实际文字轨数量不同")
        records = []
        for expected, (row, folder, _variants) in zip(
            plan["cards"], layer_cards, strict=True
        ):
            item = row["text_card"]
            require(
                expected["id"] == row["id"]
                and expected["start"] == item["start"]
                and expected["frames"] == item["frames"]
                and expected["lines"] == item["lines"],
                "分镜与文字轨不匹配",
            )
            box = item.get("boxes", {}).get(view) or item.get("box")
            require(box is not None, "需提供实际文字区坐标 " + row["id"] + " " + view)
            times = title_plan.schedule(item, fps)
            records.append(
                dict(
                    id=row["id"],
                    start=item["start"],
                    frames=item["frames"],
                    lines=item["lines"],
                    box=box,
                    overlay=folder / view / "overlay.mov",
                    events=folder / view / "events.json",
                    keys=folder / view / "keys.wav",
                    char_frames=times["char_frames"],
                    expected_underline=times["underline"],
                )
            )
        return verify_encoded(
            movie,
            records,
            fps,
            plan["frames"],
            source=root / "人声.wav",
            cover_frames=cover_frames,
            mix=root / "混音.wav",
        )
    finally:
        del sys.path[:2]
