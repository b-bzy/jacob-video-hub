#!/usr/bin/env python3
"""Generate opening cover frames for 16:9, 9:16 and 3:4."""

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import jacob_publish as publish
import project as pr


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def ffmpeg(*args, level="error"):
    return subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", level, "-nostdin", "-y", *args],
        check=True, capture_output=True, text=True,
    ).stderr


def probe(path):
    return json.loads(command("ffprobe", "-v", "error", "-protocol_whitelist", "file",
                              "-show_streams", "-show_chapters", "-of", "json", path))


def frame_image(cover, output, width, height):
    # A frame source is already composed for this aspect. Never blur-pad or crop it.
    ffmpeg("-protocol_whitelist", "file", "-i", cover, "-vf",
           f"scale={width}:{height}:flags=lanczos,setsar=1",
           "-frames:v", "1", "-threads", "1", output)


def frame_psnr(video, frame):
    report = ffmpeg(
        "-protocol_whitelist", "file", "-i", video, "-protocol_whitelist", "file", "-i", frame,
        "-filter_complex_threads", "2", "-filter_complex",
        "[0:v]trim=end_frame=1,setpts=PTS-STARTPTS[first];"
        "[1:v]scale=out_color_matrix=bt709,format=yuv420p[art];[first][art]psnr",
        "-frames:v", "1", "-f", "null", "-", level="info",
    )
    match = re.search(r"average:([.\d]+|inf)", report)
    if match is None or float(match[1]) < 35:
        score = f"（{match[1]} dB）" if match else ""
        raise ValueError(f"首帧与适配图不符{score}，请检查 {video.name}")
    return match[1]


def chapter_metadata(chapters, offset, target):
    def escape(value):
        return re.sub(r"([\\=;#\n])", r"\\\1", value)

    lines = [";FFMETADATA1"]
    for index, chapter in enumerate(chapters):
        start = Fraction(chapter["start_time"])
        end = Fraction(chapter["end_time"])
        lines.extend(["[CHAPTER]", "TIMEBASE=1/1000000",
                      f"START={round((start + (offset if index else 0)) * 1_000_000)}",
                      f"END={round((end + offset) * 1_000_000)}"])
        lines.extend(f"{escape(k)}={escape(v)}" for k, v in chapter.get("tags", {}).items())
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render(source, cover, output, frame, *, aspect, replace_existing):
    media = probe(source)
    stream = next(s for s in media["streams"] if s["codec_type"] == "video")
    width, height = stream["width"], stream["height"]
    fps = Fraction(stream["r_frame_rate"])
    if (min(width, height) <= 0 or width * aspect[1] != height * aspect[0] or not fps or
            Fraction(stream["avg_frame_rate"]) != fps or not stream.get("nb_frames")):
        raise ValueError(f"请提供 {aspect[0]}:{aspect[1]} 恒定帧率 MP4 剪辑母版")
    frame_image(cover, frame, width, height)
    offset = Fraction(0) if replace_existing else 1 / fps
    trim = "trim=start_frame=1," if replace_existing else ""
    graph = (
        f"[0:v]{trim}setpts=PTS-STARTPTS,setsar=1,format=yuv420p[body];"
        "[1:v]scale=out_color_matrix=bt709,format=yuv420p,setpts=PTS-STARTPTS[art];"
        f"[art][body]concat=n=2:v=1:a=0,settb=expr={1 / fps},setpts=N[v]"
    )
    chapters = frame.with_suffix(".ffmetadata")
    chapter_metadata(media["chapters"], offset, chapters)
    audio_input = ["-itsoffset", f"{float(offset):.9f}", "-protocol_whitelist", "file", "-i", source]
    ffmpeg("-protocol_whitelist", "file", "-i", source, "-framerate", str(fps),
           "-protocol_whitelist", "file", "-i", frame, *audio_input,
           "-f", "ffmetadata", "-i", chapters, "-filter_complex_threads", "2",
           "-filter_complex", graph, "-map", "[v]", "-map", "2:a?", "-map", "2:s?",
           "-map_chapters", "3", "-c", "copy", "-c:v", "libx264", "-threads", "6",
           "-preset", "veryfast", "-crf", "15", "-pix_fmt", "yuv420p", "-r", str(fps),
           "-colorspace", "bt709", "-movflags", "+faststart", output)
    result = probe(output)["streams"][0]
    if (result["width"], result["height"], int(result["nb_frames"])) != (
        width, height, int(stream["nb_frames"]) + bool(offset)
    ):
        raise ValueError(f"分辨率或帧数校验失败 {output.name}")
    return {"video": output.name, "cover": cover.name, "size": [width, height],
            "frames": 1, "fps": str(fps), "psnr_db": frame_psnr(output, frame),
            "mode": "replace" if replace_existing else "prepend"}


def install(work, stage, cover_title, opening):
    names = pr.videos(pr.title_stem(cover_title), xiaohongshu=True)
    covers = pr.named_covers(pr.title_stem(cover_title))
    paths = [stage / name for name in names + list(covers.values())]
    publish.check_files(paths)
    old_videos, old_covers = pr.delivery_names(work)
    known = old_videos + list(old_covers.values())
    destinations = [work / p.name for p in paths]
    if any(p.exists() and p.name not in known for p in destinations):
        raise ValueError("同名定稿已存在，请检查后重试")
    records = {p.name: {"bytes": p.stat().st_size, "sha256": pr.sha256(p)} for p in paths}
    archive = work / pr.PROCESS / pr.ARCHIVE / "更新首帧前"
    prior = pr.finalization(work)
    if prior and prior["files"] == records and all(
        p.is_file() and pr.sha256(p) == records[p.name]["sha256"] for p in destinations
    ):
        return
    archive.mkdir(parents=True, exist_ok=True)
    for name in known:
        existing = work / name
        if existing.is_file():
            shutil.copy2(existing, pr.available(archive / name))
    for source, destination in zip(paths, destinations):
        os.replace(source, destination)
    for name in set(known) - records.keys():
        (work / name).unlink(missing_ok=True)
    pr.write(work / pr.PROCESS / pr.FINALIZATION, pr.json_text({
        "schema": 2, "cover_title": cover_title, "files": records, "opening": opening,
    }))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cover-title", required=True, help="封面定稿标题原文，可使用换行")
    parser.add_argument("--covers", required=True, type=Path, help="含 16:9、4:3、3:4、9:16 四张 PNG 的目录")
    for direction, (_, (w, h), _, _) in pr.VIDEO_FORMATS.items():
        parser.add_argument(f"--{direction}", required=True, type=Path, help=f"{w}:{h} 剪辑母版")
        parser.add_argument(f"--replace-{direction}-first", action="store_true",
                            help="仅当母版的第一帧已经是旧封面时使用")
    args = parser.parse_args()
    try:
        work = pr.safe_work(args.work)
        if not (work / pr.PROCESS).is_dir():
            raise ValueError("请先整理过程文件目录")
        stem = pr.title_stem(args.cover_title)
        covers = pr.named_covers(stem)
        with tempfile.TemporaryDirectory(prefix=".finalize-", dir=work) as directory:
            stage = Path(directory)
            for aspect, name in covers.items():
                source = args.covers / f"正式封面_{aspect}.png"
                (stage / name).write_bytes(publish.backup.clean_png(source))
            publish.check_files([stage / name for name in covers.values()])
            vertical = stage / "正式封面_9x16.png"
            vertical.write_bytes(publish.backup.clean_png(args.covers / vertical.name))
            publish.check_files([vertical])
            opening = {}
            for direction, (suffix, aspect, cover_aspect, frame_suffix) in pr.VIDEO_FORMATS.items():
                frame = stage / (stem + frame_suffix)
                source = getattr(args, direction)
                previous = pr.finalization(work)
                if (previous and source.is_file()
                        and pr.sha256(source) in {info["sha256"] for info in previous["files"].values()}
                        and not getattr(args, f"replace_{direction}_first")):
                    raise ValueError("输入已经带首帧，请使用母版或明确指定替换旧首帧")
                opening[direction] = render(
                    source, vertical if direction == "vertical" else stage / covers[cover_aspect], stage / (stem + suffix), frame,
                    aspect=aspect, replace_existing=getattr(args, f"replace_{direction}_first"),
                )
                if direction == "vertical":
                    opening[direction].update(cover=covers[cover_aspect], frame_source=vertical.name,
                                              frame_source_sha256=pr.sha256(vertical))
                opening[direction]["frame"] = frame.name
            install(work, stage, args.cover_title, opening)
            for data in opening.values():
                saved = work / pr.PROCESS / pr.FINALIZATION.parent / data["frame"]
                os.replace(stage / data["frame"], saved)
        print("三种画幅首帧通过，六份媒体已按封面标题命名", work)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"定稿失败 · {exc}\n")


if __name__ == "__main__":
    main()
