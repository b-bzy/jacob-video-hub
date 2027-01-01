"""Propose and render a reviewed 30 fps cut on the source's 48 kHz sample clock."""

from copy import deepcopy
from fractions import Fraction
import json
from math import ceil
import re
import subprocess
import wave

import numpy as np

from hub_v2.common import digest, fingerprint, integer, interval, keys, label, require

FPS, RATE = 30, 48000
STEP = RATE // FPS
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n"]
INPUT = ["-protocol_whitelist", "file", "-f", "mov", "-i"]
PROTECTED = {
    "number": r"\d|[零〇两三四五六七八九十百千万亿二]|一[个秒帧次倍岁万百十元%％一二]",
    "qualification": r"不|没|无|未|莫|切勿|禁止|别|并非|否|仅限|除非|至少|至多|只有|才可",
    "name": r"[A-Z]{2,}|[A-Z][a-z]+|[A-Za-z]+\d",
    "emphasis": r"注意|一定|记住|务必|重点|[！!]",
}


def _probe(path, *options):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
        "-of", "json", *options, path]))


def _audio(source, path):
    """Decode the selected track once. Positive PTS represents real leading silence."""
    track = integer(source["audio_track"])
    offset = integer(source["audio_offset"])
    n = source["frames"] * STEP
    require(track >= 0 and 0 <= offset < n and source["fps"] == FPS, "音轨、偏移或帧率不符")
    require(digest(path) == source["sha256"], "原片已替换")
    streams = _probe(path, "-show_streams")["streams"]
    videos = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    require(len(videos) == 1 and track < len(audio), "画面或所选原声音轨不存在")
    stream, video = audio[track], videos[0]
    origin = video["start_pts"] * Fraction(video["time_base"])
    tick = Fraction(stream["time_base"])
    require(stream["channels"] == 1 and int(stream["sample_rate"]) == RATE
            and "start_pts" in stream
            and (stream["start_pts"] * tick - origin) * RATE == offset,
            "原片须为 48 kHz 单声道，起始偏移须与交接一致")
    cursor = 0
    for block in _probe(path, "-select_streams", f"a:{track}", "-show_entries", "frame=pts,nb_samples")["frames"]:
        require((block["pts"] - stream["start_pts"]) * tick * RATE == cursor, "原声时间戳不连续")
        cursor += block["nb_samples"]
    require(cursor >= n-offset and stream["duration_ts"] * tick * RATE >= n-offset, "原声不足以覆盖原片")
    # Decode relative to this track, not the earliest stream in a multi-track file.
    raw = subprocess.check_output([
        *FFMPEG, *INPUT, path, "-map", f"0:a:{track}", "-f", "s16le", "pipe:1"])
    pcm = np.frombuffer(raw, dtype="<i2")
    require(len(pcm) == cursor, "原声解码采样数不符")
    return np.pad(pcm[:n-offset], (offset, 0))


def _peak(samples):
    # Avoid overflow on the most negative signed 16-bit sample.
    return max(abs(int(samples.min())), abs(int(samples.max())))


def _breaths(pcm):
    """A low level prompts listening. It never constitutes permission to cut."""
    size = RATE // 100
    blocks = pcm[:len(pcm) // size * size].reshape(-1, size)
    quiet = (blocks.max(axis=1) <= 260) & (blocks.min(axis=1) >= -260)
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).tolist()
    gaps = [[a * size, b * size] for a, b in zip(edges[::2], edges[1::2]) if 18 <= b-a <= 120]
    return [[a, b] for a, b in zip(gaps, gaps[1:]) if b[0] - a[1] <= RATE // 2]


def _windows(count):
    return [[max(0, i - RATE), min(count, i + 21 * RATE)] for i in range(0, count, 20 * RATE)]


def _sections(source, spec, pcm):
    keys(spec, "schema", "mode", "sections")
    mode, parts = spec["mode"], spec["sections"]
    require(spec["schema"] == "pace-v1" and mode in ("original", "trim", "local", "reorder")
            and type(parts) is list and parts, "节奏模式或分段缺失")
    rows, gaps, ids = [], [], set()
    prev = cursor = 0
    for i, part in enumerate(parts):
        keys(part, "id", "purpose", "speed", "source_frames", "reason")
        name, purpose, speed = label(part["id"]), part["purpose"], part["speed"]
        label(part["reason"])
        a, b = interval(part["source_frames"], source["frames"])
        require(name not in ids and (mode == "reorder" or a >= prev), "段落重复、重叠或顺序错误")
        ids.add(name)
        if i == 0:
            require(purpose == "opening" and [a, b] == source["opening"] and a == 0,
                    "首段须完整保留作者开头")
        else:
            require(purpose in ("explanation", "operation", "reading"), "未知正文用途")
        require(type(speed) in (int, float) and 1 <= speed <= 2 and
                (speed == 1 or (mode == "local" and purpose == "explanation")),
                f"{name} 只有局部讲解段可调速，开头、读数及操作须原速")
        factor = Fraction(str(speed))
        count = round((b-a) / factor)
        require(count > 0 and (speed == 1 or count < b-a), f"{name} 实际变速不足一帧")
        require(b-a <= 2*count, f"{name} 整帧取整后实际倍速超过上限")
        rows.append(dict(deepcopy(part), frames=[cursor, cursor + count],
                         samples=[cursor * STEP, (cursor + count) * STEP],
                         source_samples=[a * STEP, b * STEP], word_indices=[],
                         actual_speed=round((b-a) / count, 6)))
        cursor += count
        prev = b
    prev = 0
    ordered = sorted(row["source_frames"] for row in rows)
    for a, b in ordered:
        require(a >= prev, "重排重复占用原片")
        if a > prev:
            gaps.append([prev, a])
        prev = b
    if prev < source["frames"]:
        gaps.append([prev, source["frames"]])
    if mode == "reorder":
        require(not gaps and ordered != [row["source_frames"] for row in rows],
                "重排须完整覆盖原片并调整正文顺序")
    require((mode == "local") == any(row["speed"] != 1 for row in rows), "局部调速缺实际倍速")
    require(mode == "local" or (mode == "trim") == bool(gaps), "原速须全留，压空档须存在删隙")
    for a, b in gaps:
        require(_peak(pcm[a*STEP:b*STEP]) < 32768 * 10 ** (-65/20),
                f"待删区间 [{a},{b}) 含原声或弱读，请保留并复听")
    return rows, gaps


def _words(source, rows):
    words = []
    previous = index = 0
    ordered = sorted(rows, key=lambda r: r["source_frames"])
    for i, word in enumerate(source["words"]):
        a, b = interval(word["samples"], source["frames"] * STEP)
        text = label(word["text"])
        require(a >= previous and a >= source["audio_offset"], "词界重叠或早于原声")
        previous = b
        while index < len(rows) and a >= ordered[index]["source_samples"][1]:
            index += 1
        require(index < len(rows), f"遗漏原词 {text}")
        row = ordered[index]
        left, right = row["source_samples"]
        u, v = row["samples"]
        speed = Fraction(str(row["speed"]))
        require(left <= a < b <= right, f"剪口切断或遗漏原词 {text}")
        missing = b - left - (v-u) * speed
        require(missing <= 0, f"整帧取整后词尾 {text} 短 {ceil(missing)} 个源采样")
        start, end = [u + round((t-left) / speed) for t in (a, b)]
        require((start+47)//48 < end//48, f"词窗太短，无法安全写入毫秒字幕 {text}")
        words.append(dict(index=i, text=text, samples=[start, end], source_samples=[a, b]))
        row["word_indices"].append(i)
    require(words, "缺转写词时")
    last = None
    for row in rows:
        terms = [words[i] for i in row["word_indices"]]
        text = "".join(w["text"] for w in terms)
        flags = [key for key, pattern in PROTECTED.items() if re.search(pattern, text)]
        require(row["speed"] == 1 or (terms and not flags),
                f"{row['id']} 无连续讲解或含数字、限定语、专名、强调，须保护原速")
        if terms:
            if last and last[0] != row["speed"] and last[1]["source_samples"][1] > source["opening"][1]*STEP:
                gap = terms[0]["samples"][0] - last[1]["samples"][1]
                require(gap >= RATE * 3 // 10 or re.search(r"[。！？!?；;.][」』”’\"']?$", last[1]["text"]),
                        "连续讲解不能按统计窗跳速，请按完整语义段处理")
            last = row["speed"], terms[-1]
        count = sum(c.isalnum() for c in text)
        spoken = sum(w["samples"][1]-w["samples"][0] for w in terms)
        duration = row["samples"][1] - row["samples"][0]
        source_spoken = sum(w["source_samples"][1]-w["source_samples"][0] for w in terms)
        source_size = row["source_samples"][1]-row["source_samples"][0]
        row.update(protect=flags, characters=count, spoken_samples=spoken, source_spoken_samples=source_spoken,
                   source_per_10s=round(10*RATE*count/source_size, 3),
                   retained_gap_samples=duration-spoken, per_10s=round(10*RATE*count/duration, 3),
                   recommendation="keep" if flags or row["purpose"] != "explanation" else
                   "review_pauses_first" if duration > spoken else "review_original")
    return sorted(words, key=lambda w: w["samples"])


def _anchors(source, rows, pictures):
    """Keep reading and operation windows continuous even across editorial cuts."""
    locations = {frame: i for i, frame in enumerate(pictures)}
    fast = {p for row in rows if row["speed"] != 1 for p in range(*row["source_frames"])}

    def intact(a, b):
        return a in locations and all(locations.get(j) == locations[a]+j-a and j not in fast
                                      for j in range(a, b))

    events, chapters, data = [], [], []
    for item in source.get("data", []):
        a, b = interval(item["source_frames"], source["frames"])
        require(intact(a, b), f"数据行 [{a},{b}) 须完整连续保留原速")
        u, v = locations[a], locations[b-1]+1
        data.append(dict(deepcopy(item), frames=[u, v], samples=[u*STEP, v*STEP]))
        for row in rows:
            left, right = row["source_frames"]
            if left < b and right > a and "reading" not in row["protect"]:
                row["protect"].append("reading")
                row["recommendation"] = "keep"
    click = None
    for event in source["events"]:
        a, b = interval(event["frames"], source["frames"])
        if event["kind"] == "click":
            click = a
        start = click if event["kind"] == "result" and click is not None else a
        require(start <= a and intact(start, b),
                f"{event['id']} 操作与回显须完整保留原速")
        if event["kind"] == "result":
            click = None
        u, v = locations[a], locations[b-1]+1
        events.append(dict(event, source_frames=[a, b], frames=[u, v], samples=[u*STEP, v*STEP]))
    for chapter in source["chapters"]:
        point = integer(chapter["frame"])
        row = next((r for r in rows if r["source_frames"][0] <= point < r["source_frames"][1]), None)
        require(row is not None, "章点被删")
        a, b = row["frames"]
        speed = Fraction(str(row["speed"]))
        target = a + round((point-row["source_frames"][0]) / speed)
        require(target < b and all(ch["frame"] != target for ch in chapters), "章点量化后重叠或越界")
        chapters.append(dict(chapter, source_frame=point, frame=target, sample=target*STEP))
    return (sorted(events, key=lambda e: e["frames"]), sorted(chapters, key=lambda c: c["frame"]),
            sorted(data, key=lambda d: d["frames"]))


def _plan(source, spec, pcm):
    sections, gaps = _sections(source, spec, pcm)
    words = _words(source, sections)
    for word in words:
        a, b = word["source_samples"]
        require(pcm[a:b].any(), f"所选声轨在原词 {word['text']} 内全程无声")
    pictures = []
    for row in sections:
        first = row["source_frames"][0]
        speed = Fraction(str(row["speed"]))
        count = row["frames"][1] - row["frames"][0]
        pictures.extend(first + i*speed.numerator//speed.denominator for i in range(count))
    events, chapters, data = _anchors(source, sections, pictures)
    frames = len(pictures)
    count = sum(row["characters"] for row in sections)
    return dict(spec=deepcopy(spec), source=fingerprint(source), audio_track=source["audio_track"],
                audio_offset=source["audio_offset"], sections=sections, removed_frames=gaps,
                words=words, events=events, chapters=chapters, data=data, source_frames=pictures,
                frames=frames, fps=FPS, samples=frames*STEP, opening=list(source["opening"]),
                characters=count, per_10s=round(count*10*FPS/frames, 3),
                listen=dict(source=_windows(len(pcm)), body=_windows(frames*STEP),
                            joint_breaths=_breaths(pcm),
                            seams=[[max(0, r["samples"][0]-RATE), min(frames*STEP, r["samples"][0]+RATE)]
                                   for r in sections[1:]]))


def propose(source, media, spec):
    """Return a proposed clock. Only the approved cut stage writes media."""
    return _plan(source, spec, _audio(source, media["original"]))


def _stretch(clock, pcm):
    chunks = []
    terms = {word["index"]: word for word in clock["words"]}
    for row in clock["sections"]:
        a, b = row["source_samples"]
        u, v = row["samples"]
        segment = pcm[a:b]
        if row["speed"] != 1:
            # Supply lookahead to flush atempo's last overlap. Never pad a short input word.
            raw = subprocess.check_output([
                *FFMPEG, "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-i", "pipe:0",
                "-af", f"apad=pad_len=4800,atempo={row['speed']},atrim=end_sample={v-u}",
                "-f", "s16le", "pipe:1"], input=segment.tobytes())
            segment = np.frombuffer(raw, dtype="<i2")
        require(len(segment) == v-u, "变速后声轨采样数量不符")
        for i in row["word_indices"]:
            word = terms[i]
            x, y = word["source_samples"]
            left, right = word["samples"]
            for src, dst in ((pcm[x:min(x+STEP, y)], segment[left-u:min(right, left+STEP)-u]),
                             (pcm[max(x, y-STEP):y], segment[max(left, right-STEP)-u:right-u])):
                require(_peak(dst) * 20 >= _peak(src), f"词头或词尾衰减异常 {word['text']}")
        chunks.append(segment)
    return np.concatenate(chunks)


def _wave(path, signal):
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, len(signal), "NONE", ""))
        out.writeframes(signal.tobytes())


def _stamp(ms):
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, f = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{f:03d}"


def _srt(clock):
    for i, word in enumerate(clock["words"], 1):
        a, b = word["samples"]
        yield f"{i}\n{_stamp((a+47)//48)} --> {_stamp(b//48)}\n{word['text']}\n\n"


def _movie(path, voice, target, clock):
    filters, outputs = [], []
    for i, row in enumerate(clock["sections"]):
        a, b = row["source_frames"]
        speed = Fraction(str(row["speed"]))
        count = row["frames"][1]-row["frames"][0]
        # Select source n exactly when n = floor(k * p/q) for some output k.
        p, q = speed.numerator, speed.denominator
        select = f"select='lt(ceil(n*{q}/{p})*{p},(n+1)*{q})'," if p != q else ""
        filters.append(f"[0:v:0]trim=start_frame={a}:end_frame={b},{select}"
                       f"trim=end_frame={count},settb=1/30,setpts=N[v{i}]")
        outputs.append(f"[v{i}]")
    filters.append("".join(outputs) + f"concat=n={len(outputs)}:v=1:a=0,settb=1/30,setpts=N[v]")
    subprocess.run([*FFMPEG, *INPUT, path, "-protocol_whitelist", "file", "-i", voice,
                    "-filter_complex_threads", "2",
                    "-filter_complex", ";".join(filters), "-map", "[v]", "-map", "1:a:0",
                    "-map_metadata", "-1", "-map_chapters", "-1", "-c:v", "libx264", "-crf", "0",
                    "-preset", "veryfast", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
                    "-movie_timescale", str(RATE), "-video_track_timescale", str(RATE),
                    "-c:a", "alac", target], check=True)


def _pixels(path):
    data = subprocess.check_output([
        *FFMPEG, *INPUT, path, "-map", "0:v:0", "-pix_fmt", "yuv420p",
        "-fps_mode", "passthrough", "-f", "framehash", "pipe:1"], text=True)
    return [line.split(",")[-1].strip() for line in data.splitlines() if not line.startswith("#")]


def _check_timing(path, clock):
    probe = _probe(path, "-show_streams", "-show_entries", "frame=stream_index,pts,nb_samples")
    tracks = probe["streams"]
    require([t["codec_name"] for t in tracks] == ["h264", "alac"] and
            all(t["time_base"] == "1/48000" and t["duration_ts"] == clock["samples"]
                and t["start_pts"] == 0 for t in tracks), "底片容器时钟不符")
    cursors = [0, 0]
    for block in probe["frames"]:
        index = block["stream_index"]
        require(block["pts"] == cursors[index], "底片音画解码时间戳不连续")
        cursors[index] += block["nb_samples"] if index else STEP
    require(cursors == [clock["samples"]]*2, "底片音画长度不符")


def preview(source, media, clock, folder):
    """Write listening copies only. No picture is cut before approval."""
    pcm = _audio(source, media["original"])
    require(fingerprint(_plan(source, clock["spec"], pcm)) == fingerprint(clock), "节奏时钟已失效")
    signal = _stretch(clock, pcm)
    _wave(folder / "source.wav", pcm)
    _wave(folder / "voice.wav", signal)
    return dict(samples=len(signal), voice="voice.wav", original="source.wav")


def cut(source, media, clock, folder):
    """Rebuild the reviewed clock, render losslessly and decode both streams."""
    metrics = preview(source, media, clock, folder)
    path = media["original"]
    voice, target = folder / "voice.wav", folder / "body.mp4"
    (folder / "subtitle.srt").write_text("".join(_srt(clock)), encoding="utf-8")
    _movie(path, voice, target, clock)
    _check_timing(target, clock)
    frames = _pixels(path)
    require(len(frames) == source["frames"] and _pixels(target) == [frames[i] for i in clock["source_frames"]],
            "底片画面与逐帧原片映射不符")
    raw = subprocess.check_output([*FFMPEG, *INPUT, target, "-map", "0:a:0", "-f", "s16le", "pipe:1"])
    with wave.open(str(voice), "rb") as reader:
        require(raw == reader.readframes(reader.getnframes()) and len(raw) == 2*clock["samples"],
                "底片声轨与定剪采样不符")
    return dict(metrics, frames=clock["frames"], words=len(clock["words"]),
                body="body.mp4", subtitles="subtitle.srt")
