"""Extract speech, mix timed events, or audition cut boundaries. Silence never triggers a cut."""

import hashlib
import json
import math
import re
import subprocess
from fractions import Fraction
from pathlib import Path


def measure(path):
    log = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-nostats",
            "-hide_banner",
            "-i",
            path,
            "-af",
            "loudnorm=I=-15:TP=-1.5:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    return json.loads(log[log.rfind("{") : log.rfind("}") + 1])


def stream(path, track, *, picture_origin=False):
    data = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", path]
        )
    )["streams"]
    if picture_origin:
        video = next((s for s in data if s["codec_type"] == "video"), None)
        need(
            video is None or Fraction(video["start_time"]) == 0,
            "请先同步画面到正文零点",
        )
    streams = [s for s in data if s["codec_type"] == "audio"]
    need(type(track) is int and 0 <= track < len(streams), "音轨不存在")
    return streams[track]


def duration(path, track):
    return float(stream(path, track)["duration"])


def source_end(path, track):
    info = stream(path, track, picture_origin=True)
    start = Fraction(info.get("start_time", "0"))
    # A late start belongs to the picture timeline. Resetting it shifts every word.
    return start, start + Fraction(info["duration"])


def process(x, out):
    src = Path(x["source"]).resolve(strict=True)
    fps = Fraction(x["fps"])
    frames = x["frames"]
    track = x["track"]
    mode = x["mode"]
    if mode == "listen":
        from dialogue_review import listening_files, read_words

        need(
            "events" not in x
            and not {"binding", "media", "edits", "deletions"}.intersection(x),
            "全片听辨仅接受所选轨道和同版词表",
        )
        role = x.get("stage", "rough")
        words = Path(x["transcript"]) if x.get("transcript") else None
        _a, b = source_end(src, track)
        need(abs(float(b * fps) - frames) <= 1.01, "输入帧数与听审音频时长不符")
        if not out:
            if words:
                read_words(words, x.get("offset", 0), float(b))
            return {"status": "validated"}
        info = listening_files(
            src,
            out / "听审" / role,
            role,
            track,
            words=words,
            offset=x.get("offset", 0.0),
        )
        return {"status": "awaiting_listen", "speech": {role: info}, "frames": frames}
    need(not {"stage", "transcript", "offset"}.intersection(x), "听审参数只用于 listen")
    if mode == "cuts":
        from audition import listen

        return listen(x, out)
    need(
        not {"media", "binding", "edits", "words", "deletions"}.intersection(x),
        "复听字段只适用于 cuts",
    )
    need(
        mode in ("voice", "mix") and fps > 0 and type(frames) is int and frames > 0,
        "检查模式、时长和帧率",
    )
    begin, end = source_end(src, track)
    need(
        begin < frames / fps
        and end > 0
        and abs(end * fps - frames) <= Fraction(1001, 1000),
        f"音轨结束时间与正文相差超过一帧，请核对起止 {float(begin):.6f}–{float(end):.6f} 秒",
    )
    events = x.get("events", [])
    need(mode == "mix" or not events, "人声阶段不能叠加事件")
    command = ["ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", src]
    filters = [f"[0:a:{track}]aresample=48000:first_pts=0,asetpts=N/SR/TB[v]"]
    order = "[v]"
    active = set()
    objects = {}
    for i, event in enumerate(events, 1):
        path = Path(event["file"]).resolve(strict=True)
        start = event["start"]
        gain = event["gain_db"]
        need(
            type(start) is int
            and 0 <= start < frames
            and -100 <= gain <= 0
            and start + duration(path, 0) * fps <= frames + 0.001,
            "音效越界或增益过高",
        )
        if path not in objects:
            with path.open("rb") as f:
                objects[path] = hashlib.file_digest(f, "sha256").hexdigest()
        key = (objects[path], start)
        need(key not in active, f"第 {i} 条音效在第 {start} 帧重复叠加，保留一次后重混")
        active.add(key)
        command.extend(["-i", path])
        filters.append(
            f"[{i}:a:0]aresample=48000,asetpts=PTS-STARTPTS,volume={float(gain)}dB,adelay={round(start * 48000 / fps)}S:all=1[e{i}]"
        )
        order += f"[e{i}]"
    filters.append(
        order
        + f"amix=inputs={1 + len(events)}:duration=first:normalize=0,apad,atrim=end_sample={round(frames * 48000 / fps)}[track]"
    )
    if not out:
        return {"status": "validated"}
    mix = mode == "mix"
    raw = out / ("未校准.wav" if mix else "人声.wav")
    subprocess.run(
        [
            *command,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[track]",
            "-c:a",
            "pcm_s24le",
            raw,
        ],
        check=True,
    )
    result = {"status": "awaiting_listen", "frames": frames}
    if mix:
        m = measure(raw)
        need(
            all(
                math.isfinite(float(m[k]))
                for k in [
                    "input_i",
                    "input_lra",
                    "input_tp",
                    "input_thresh",
                    "target_offset",
                ]
            ),
            "无有效响度，请核音轨",
        )
        norm = f"loudnorm=I=-15:TP=-1.5:LRA=11:linear=true:measured_I={m['input_i']}:measured_LRA={m['input_lra']}:measured_TP={m['input_tp']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']},aresample=48000,apad,atrim=end_sample={round(frames * 48000 / fps)}"
        target = out / "混音.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                raw,
                "-af",
                norm,
                "-c:a",
                "pcm_s24le",
                target,
            ],
            check=True,
        )
        stats = measure(target)
        result.update(lufs=stats["input_i"], true_peak=stats["input_tp"], events=events)
        if not (
            -16 <= float(stats["input_i"]) <= -14 and float(stats["input_tp"]) <= -1
        ):
            result["status"] = "blocked"
    else:
        target = raw
        log = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-nostdin",
                "-i",
                target,
                "-af",
                "silencedetect=noise=-30dB:d=0.3",
                "-f",
                "null",
                "-",
            ],
            text=True,
            capture_output=True,
            check=True,
        ).stderr
        need("audio:" in log, "没有可测量的音频")
        result["silence_candidates"] = [
            [round(float(end) - float(d), 4), float(end)]
            for end, d in re.findall(
                r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", log
            )
            if float(d) > 0.3
        ]
        if (
            sum(b - a for a, b in result["silence_candidates"])
            >= float(frames / fps) - 0.001
        ):
            result["status"] = "blocked"
            result["issue"] = "全段近静默，核对音轨编号与真实人声"
    if not mix and result["status"] != "blocked":
        from dialogue_review import listening_files

        result["speech"] = {
            "rough": listening_files(target, out / "听审/rough", "rough", 0)
        }
    need(abs(duration(target, 0) * fps - frames) < 0.001, "输出时长异常")
    return result


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


if __name__ == "__main__":
    from module_io import entry

    raise SystemExit(entry(process, __doc__))
