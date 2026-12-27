"""Render only the reviewed keep-list. No automatic removal of quiet speech."""

import itertools
import json
import subprocess
from fractions import Fraction
from math import ceil
from pathlib import Path


def probe(path):
    return json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", path]
        )
    )["streams"]


def rounded_speed(cuts, fps, limit):
    """Smallest extra multiplier to four decimal places after rounding every cut separately."""
    lengths = [
        (Fraction(str(c["out"])) - Fraction(str(c["in"])))
        * fps
        / Fraction(str(c["speed"]))
        for c in cuts
    ]

    def count(q):
        return [round(n * 10000 / q) for n in lengths]

    left = 10000
    right = min(int(80000 / Fraction(str(c["speed"]))) for c in cuts)
    if sum(count(right)) > limit:
        return None
    while left < right:
        mid = (left + right) // 2
        if sum(count(mid)) <= limit:
            right = mid
        else:
            left = mid + 1
    sizes = count(left)
    if min(sizes) < 1:
        return None
    return {"multiplier": left / 10000, "frames": sum(sizes)}


def remap_words(x, edits, fps, frames):
    """Every supplied word is retained or accounted for by original index."""
    words = x.get("words", [])
    removed = x.get("removed", [])
    exclusions = {entry["index"]: entry for entry in removed}
    keep = set(x.get("required_words", []))
    need(
        len(exclusions) == len(removed)
        and len(keep) == len(x.get("required_words", []))
        and all(
            type(i) is int and 0 <= i < len(words) for i in keep | exclusions.keys()
        ),
        "删留词序号重复或越界",
    )
    need(not keep.intersection(exclusions), "必留的词不得申请删除")
    if not words:
        return {
            "words": [],
            "pacing": None,
            "missing": ["原声词表未提供，不判断语义与语速"],
        }
    mapped = []
    original = []
    end = 0
    for i, (u, v, word) in enumerate(words):
        a, b = Fraction(str(u)), Fraction(str(v))
        need(0 <= end <= a < b and word.strip(), f"原片 words[{i}] 时间重叠或缺字")
        end = b
        matches = []
        for j, (cut, edit) in enumerate(zip(x["cuts"], edits)):
            left, right, speed = [Fraction(str(cut[k])) for k in ("in", "out", "speed")]
            if b <= left or right <= a:
                continue
            need(left <= a and b <= right, f"第 {j + 1} 刀切进原话 {word} @{u}-{v}s")
            base, stop = [Fraction(f, fps) for f in edit["body_frames"]]
            start = base + (a - left) / speed
            finish = min(base + (b - left) / speed, stop)
            need(start < finish, f"帧取整会吞掉 {word} @{u}s")
            matches.append([round(float(start), 6), round(float(finish), 6), word])
        if i in exclusions:
            decision = exclusions[i]
            need(
                not matches and decision["word"] == word and decision["reason"].strip(),
                f"删词记录和保留表不符 {word} @{u}s",
            )
        else:
            need(len(matches) == 1, f"漏保留原话 {word} @{u}s，须核对删留表")
            mapped.append(matches[0])
            original.append(i)
    need(mapped, "无可用原话")
    # The word ledger stays in source order. Output and source references travel together.
    if x.get("story_order") is not None:
        pairs = sorted(zip(mapped, original), key=lambda item: item[0][0])
        mapped, original = (list(v) for v in zip(*pairs))
    duration = float(frames / fps)

    def count(text):
        return sum(c.isalnum() for c in text)

    total = sum(count(q[2]) for q in mapped)
    need(total > 0, "空口播不能估算语速")
    target = x.get("target_seconds")
    need(
        target is None or (type(target) in (float, int) and target > 0),
        "目标时长须为正数",
    )
    goal = 64 if target is None else 10 * total / target
    actual = 10 * total / duration
    cap = int(
        fps * (Fraction(10 * total, 64) if target is None else Fraction(str(target)))
    )
    correction = rounded_speed(x["cuts"], fps, cap)
    windows = []
    for t in range(0, ceil(frames / fps), 10):
        length = min(10, duration - t)
        size = sum(count(w) for a, b, w in mapped if t <= a < t + length)
        windows.append([t, round(length, 5), size, round(10 * size / length, 3)])
    return {
        "words": mapped,
        "source_word_indices": original,
        "removed": removed,
        "pacing": {
            "characters": total,
            "seconds": duration,
            "per_10s": round(actual, 3),
            "target_per_10s": round(goal, 3),
            "target_met": frames <= cap,
            "target_max_frames": cap,
            "quantized_plan": correction,
            "suggested_extra_speed": round(max(1, goal / actual), 4),
            "windows": windows,
            "decision": "只给建议，需试听并核操作速度后另建输入",
        },
    }


def arrange(x):
    """Canonical cuts must be disjoint. A story order can move, never lose or duplicate one."""
    cuts = x["cuts"]
    order = x.get("story_order", list(range(len(cuts))))
    need(isinstance(order, list) and all(type(n) is int for n in order)
         and sorted(order) == list(range(len(cuts))), "story_order 必须完整且不重复地列出每刀索引")
    prev = 0
    for c in cuts:
        need(prev <= c["in"] < c["out"], "原片时间越界、重叠或未按时间排序")
        prev = c["out"]
    return dict(x, cuts=[cuts[i] for i in order])


def process(x, out):
    x = arrange(x)
    src = Path(x["source"]).resolve(strict=True)
    fps = Fraction(x["fps"])
    streams = probe(src)
    track = x["audio_track"]
    need(
        fps > 0
        and type(track) is int
        and 0 <= track < len([s for s in streams if s["codec_type"] == "audio"]),
        "音轨不存在",
    )
    video = next(s for s in streams if s["codec_type"] == "video")
    audio = [s for s in streams if s["codec_type"] == "audio"][track]
    limit = min(
        Fraction(s.get("start_time", "0")) + Fraction(s["duration"])
        for s in (video, audio)
    )
    need(1 <= fps <= 120, "正文帧率须在 1 至 120 之间")
    # Only packet timestamps are read. The input is not transcoded for planning.
    ticks = sorted(
        int(line.split(",")[0])
        for line in subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "packet=pts,flags",
                "-of",
                "csv=p=0",
                src,
            ],
            text=True,
        ).splitlines()
        if line.strip() and "D" not in line and line.split(",")[0].lstrip("-").isdigit()
    )
    need(ticks, "原片缺可用的画面时间戳")
    tb = Fraction(video["time_base"])
    need(
        Fraction(video.get("start_time", "0")) == 0,
        "画面非零起点，请先将录音和画面同步到同一零点",
    )
    from bisect import bisect_right

    clock = []

    need(x["cuts"], "需要人工确认保留区间")
    commands = []
    pictures = []
    sounds = []
    edits = []
    warnings = []
    cursor = 0
    last = 0
    decoder = 0
    for i, cut in enumerate(x["cuts"]):
        a, b, speed = [Fraction(str(cut[k])) for k in ("in", "out", "speed")]
        need(
            0 <= a < b
            and b <= limit + Fraction(1, 1000)
            and Fraction(1, 8) <= speed <= 8
            and cut["reason"].strip(),
            f"第 {i + 1} 刀越界、重叠、倍速异常或缺依据",
        )
        if speed > 2 or speed < 1:
            warnings.append(f"第 {i + 1} 刀需要确认语速并试听")
        if a < last:
            decoder += 1
        last = b
        frames = round((b - a) * fps / speed)
        need(frames > 0, "保留时间不足一帧")
        edits.append(
            {
                "source": src.name,
                "in": float(a),
                "out": float(b),
                "speed": float(speed),
                "reason": cut["reason"],
                "body_frames": [cursor, cursor + frames],
            }
        )
        cursor += frames
        # Keep the last frame already visible at the in-point, not the next
        # decoded picture. Reset to the requested source time, never STARTPTS.
        first = bisect_right(ticks, a / tb) - 1
        need(first >= 0, f"第 {i + 1} 刀早于首帧")
        start_tick = ticks[first]
        clock.append(
            {
                "body_start": cursor - frames,
                "source_in": str(a),
                "source_out": str(b),
                "speed": str(speed),
                "visible_pts": start_tick,
                "lead_ms": round(float((a - start_tick * tb) * 1000), 3),
            }
        )
        video_trim = f"trim=start_pts={start_tick}:end_pts={ceil(b / tb)}"
        # A clone beyond the source window lets fps flush a one-picture cut.
        # Frames outside the half-open window never enter the concat filter.
        commands.append(
            f"[{decoder}:v:0]{video_trim},tpad=stop_mode=clone:stop=1,"
            f"settb=1/{fps.numerator * 10000},setpts=(PTS-({a})/TB)/({speed}),"
            f"fps=fps={fps}:start_time=0:round=up,tpad=stop_mode=clone:stop={frames},"
            f"trim=end_frame={frames},setpts=N[v{i}]"
        )
        samples = round(cursor * 48000 / fps) - round((cursor - frames) * 48000 / fps)
        tempo = []
        ratio = speed
        while ratio > 2:
            tempo.append("atempo=2")
            ratio /= 2
        while ratio < Fraction(1, 2):
            tempo.append("atempo=0.5")
            ratio *= 2
        if ratio != 1:
            tempo.append(f"atempo={float(ratio)}")
        filters = [
            f"[{decoder}:a:{track}]aresample=48000:first_pts=0",
            f"atrim=start_sample={round(a * 48000)}:end_sample={round(b * 48000)}",
            "asetpts=N/SR/TB",
            *tempo,
            "apad",
            f"atrim=end_sample={samples}",
            f"asetpts=N/SR/TB[a{i}]",
        ]
        commands.append(",".join(filters))
        pictures.append(f"[v{i}]")
        sounds.append(f"[a{i}]")
    commands.append(
        "".join(pictures)
        + f"concat=n={len(edits)}:v=1:a=0,settb={fps.denominator}/{fps.numerator},setpts=N[v]"
    )
    commands.append(
        "".join(sounds) + f"concat=n={len(edits)}:v=0:a=1,asettb=1/48000,asetpts=N[a]"
    )
    speech = remap_words(x, edits, fps, cursor)
    if speech.get("pacing") and not speech["pacing"]["target_met"]:
        warnings.append("逐刀取整后未达到语速目标，请核对 quantized_plan 并试听。")
    if out:
        from dialogue_review import listening_files, save

        raw_terms = out / "原片词界.json" if x.get("words") else None
        if raw_terms:
            save(
                raw_terms,
                {
                    "words": x["words"],
                    "required_words": x.get("required_words", []),
                    "removed": x.get("removed", []),
                },
            )
        # Scan the entire selected source track before rendering, not just cut boundaries.
        speech["speech"] = {
            "source": listening_files(
                src, out / "听审/source", "source", track, words=raw_terms
            )
        }
        target = out / "底片.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-filter_complex_threads", "4",
                *(["-threads", "2", "-i", str(src)] * (decoder + 1)),
                "-filter_complex",
                ";".join(commands),
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-r",
                str(fps),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "16",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                target,
            ],
            check=True,
        )
        streams = probe(target)
        v = next(s for s in streams if s["codec_type"] == "video")
        a = next(s for s in streams if s["codec_type"] == "audio")
        need(
            int(v["nb_frames"]) == cursor
            and Fraction(v["avg_frame_rate"]) == fps
            and abs(float(a["duration"]) * fps - cursor) <= 1.001,
            f"实片帧数或声画偏移超限，目标 {cursor} 帧，实得 {v.get('nb_frames')} 帧，声音 {a.get('duration')} 秒",
        )
        body_terms = out / "正文词界.json" if speech["words"] else None
        if body_terms:
            save(
                body_terms,
                {
                    "fps": str(fps),
                    "frames": cursor,
                    "edits": edits,
                    "words": speech["words"],
                },
            )
        speech["speech"]["rough"] = listening_files(
            target, out / "听审/rough", "rough", 0, words=body_terms
        )
    return {
        "fps": str(fps),
        "frames": cursor,
        "edits": edits,
        **speech,
        "source_clock": {
            "time_base": str(tb),
            "avg_fps": video["avg_frame_rate"],
            "nominal_fps": video["r_frame_rate"],
            "variable_intervals": len({b - a for a, b in itertools.pairwise(ticks)})
            > 1,
            "track": track,
            "audio_start": audio.get("start_time", "0"),
            "cuts": clock,
        },
        "status": "awaiting_listen",
        "warnings": warnings,
        "full_listen_windows": [
            [t, min(t + int(20 * fps), cursor)]
            for t in range(0, cursor, int(20 * fps))
        ],
        "listen_windows": [
            [max(0, t - round(fps)), min(cursor, t + round(fps))]
            for t in [r["body_frames"][0] for r in edits] + [cursor]
        ],
    }


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


if __name__ == "__main__":
    from module_io import entry

    raise SystemExit(entry(process, __doc__))
