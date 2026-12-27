#!/usr/bin/env python3
"""Generate opening cover frames for 16:9, 9:16 and 3:4."""

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shutil
import sys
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


def native_source(cover, width, height):
    """Resolve a caller's old platform mapping before encoding. Never stretch 3:4 to 9:16."""
    path=Path(cover)
    if width*16==height*9 and (path.name=="正式封面_3x4.png" or path.name.endswith("_3x4.png")):
        path=path.with_name("正式封面_9x16.png")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"首帧缺少本画幅定稿 {path.name}，请先由 Cover 排版")
    image=probe(path)["streams"][0]
    if image["codec_name"]!="png" or width*image["height"]!=height*image["width"]:
        raise ValueError("首帧图比例与本版视频不一致，禁止补边或拉伸 "+path.name)
    return path


def verify_covers(folder, title, approved_vertical_sha256=None, *, require_cover_receipt=False):
    """Bind the pre-cleanup PNG to the Cover receipt or a separately approved digest."""
    folder = Path(folder)
    receipt = folder / "封面验收.json"
    config = folder / "config.json"
    markers = (receipt, config, folder / "封面试排核对.json")
    packaged = require_cover_receipt or any(p.exists() or p.is_symlink() for p in markers)
    if packaged and any(not p.is_file() or p.is_symlink() for p in (config, receipt)):
        raise ValueError("正式交付需要定稿配置和封面验收，试排不能进入交付")
    native = native_source(folder / "正式封面_9x16.png", 9, 16)
    expected = approved_vertical_sha256
    if expected is not None:
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
            raise ValueError("来源未核实，请提供本期已确认的 9:16 PNG 原文件 SHA-256 摘要")
        expected = expected.lower()
    if packaged:
        cfg = json.loads(config.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict) or cfg.get("title_raw") != "".join(title.splitlines()):
            raise ValueError("首帧与本期定稿标题不一致")
        check = Path(__file__).resolve().parents[2] / "jacob-video-production/scripts/cover_contract.py"
        result = subprocess.run([sys.executable, "-B", check, "verify", folder],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError("封面重排核验失败 " + result.stderr[-260:])
        approved = json.loads(receipt.read_text(encoding="utf-8"))["outputs"][native.name]
        if expected is not None and expected != approved:
            raise ValueError("来源未核实，9:16 专图摘要与本期封面验收不符")
        expected = approved
    elif expected is None:
        raise ValueError("来源未核实，请补齐封面验收，或用 --approved-vertical-sha256 "
                         "提供事先独立确认的本期 9:16 PNG 原文件摘要")
    if pr.sha256(native) != expected:
        raise ValueError("来源未核实，9:16 首帧图与已确认的原图摘要不符")
    return {"approved_sha256": expected,
            "source_kind": "cover_receipt" if packaged else "explicit_sha256"}


def frame_image(cover, output, width, height):
    cover=native_source(cover,width,height)
    # A frame source is already composed for this aspect. Never blur-pad or crop it.
    ffmpeg("-protocol_whitelist", "file", "-i", cover, "-vf",
           f"scale={width}:{height}:flags=lanczos,setsar=1",
           "-frames:v", "1", "-threads", "1", output)


def frame_psnr(video, frame, *, reference_size=None):
    resize = ""
    if reference_size:
        width, height = reference_size
        resize = f"scale={width}:{height}:flags=lanczos,format=rgb24,setsar=1,"
    report = ffmpeg(
        "-protocol_whitelist", "file", "-i", video, "-protocol_whitelist", "file", "-i", frame,
        "-filter_complex_threads", "2", "-filter_complex",
        "[0:v]trim=end_frame=1,setpts=PTS-STARTPTS[first];"
        f"[1:v]{resize}scale=out_color_matrix=bt709,format=yuv420p[art];[first][art]psnr",
        "-frames:v", "1", "-f", "null", "-", level="info",
    )
    match = re.search(r"average:([.\d]+|inf)", report)
    if match is None or float(match[1]) < 35:
        score = f"（{match[1]} dB）" if match else ""
        raise ValueError(f"首帧与适配图不符{score}，请检查 {video.name}")
    return match[1]


def verify_vertical_movie(movie, artwork, approved_sha256):
    """Decode the installed candidate against the trusted original, never its generated still."""
    artwork = Path(artwork)
    if native_source(artwork, 9, 16) != artwork or pr.sha256(artwork) != approved_sha256:
        raise ValueError("来源未核实，9:16 首帧原图摘要不符")
    stream = next(s for s in probe(movie)["streams"] if s["codec_type"] == "video")
    size = stream["width"], stream["height"]
    if size[0] * 16 != size[1] * 9 or min(size) <= 0:
        raise ValueError("首帧视频不是 9:16 画幅")
    score = frame_psnr(movie, artwork, reference_size=size)
    if pr.sha256(artwork) != approved_sha256:
        raise ValueError("核验时首帧原图摘要发生变化")
    return score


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
    poster=Path(cover)
    cover=native_source(cover,width,height)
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
    # The temporary frame is derived from the input. Its own PSNR is only an
    # encoding measurement, even for a visually perfect match.
    return {"video": output.name, "cover": poster.name, "size": [width, height],
            **({"source_verified": False, "source_status": "来源未核实"}
               if width * 16 == height * 9 else {}),
            "frame_source":cover.name, "frame_source_sha256":pr.sha256(cover),
            "frames": 1, "fps": str(fps), "psnr_db": frame_psnr(output, frame),
            "mode": "replace" if replace_existing else "prepend"}


def install(work, stage, cover_title, opening):
    vertical = opening["vertical"]
    if (vertical.get("source_verified") is not True
            or vertical.get("source_kind") not in ("cover_receipt", "explicit_sha256")
            or not vertical.get("approved_sha256")
            or vertical["approved_sha256"] != vertical.get("artwork_sha256")
            or not float(vertical.get("approved_psnr_db", 0)) >= 35):
        raise ValueError("来源未核实，竖屏定稿需要原图摘要和成片首帧复核")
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
        # A new approval can bind a different original with identical cleaned pixels.
        pr.write(work / pr.PROCESS / pr.FINALIZATION,
                 pr.json_text(dict(prior, opening=opening, cover_title=cover_title)))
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
    parser.add_argument("--approved-vertical-sha256", help="本期已独立核准的 9:16 PNG 原文件 SHA-256")
    parser.add_argument("--require-cover-receipt", action="store_true",
                        help="交接时已有 Cover 验收记录，不能降级为独立图片")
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
        proof = verify_covers(args.covers, args.cover_title, args.approved_vertical_sha256,
                              require_cover_receipt=args.require_cover_receipt)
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
            for direction, (_,_,ratio,_) in pr.VIDEO_FORMATS.items():
                source_name="正式封面_"+("9x16" if direction=="vertical" else ratio)+".png"
                staged=vertical if direction=="vertical" else stage/covers[ratio]
                if publish.backup.clean_png(args.covers/source_name)!=staged.read_bytes():
                    raise ValueError("装配期间首帧图发生变化，请重新输出")
                opening[direction]["artwork"]=source_name
                opening[direction]["artwork_sha256"]=pr.sha256(args.covers/source_name)
            original = args.covers / vertical.name
            evidence = opening["vertical"]
            if evidence["artwork_sha256"] != proof["approved_sha256"]:
                raise ValueError("装配期间 9:16 原图摘要发生变化")
            score = verify_vertical_movie(stage / evidence["video"], original, proof["approved_sha256"])
            if proof != verify_covers(args.covers, args.cover_title, proof["approved_sha256"],
                                      require_cover_receipt=proof["source_kind"] == "cover_receipt"):
                raise ValueError("装配期间首帧来源发生变化，请重新核实")
            evidence.update(proof, approved_psnr_db=score, source_verified=True, source_status="已核验")
            install(work, stage, args.cover_title, opening)
            for data in opening.values():
                saved = work / pr.PROCESS / pr.FINALIZATION.parent / data["frame"]
                os.replace(stage / data["frame"], saved)
        print("三种画幅首帧通过，9:16 来源和成片已核验，六份媒体已按封面标题命名", work)
    except (ValueError, OSError, subprocess.SubprocessError, publish.backup.BackupError) as exc:
        parser.exit(1, f"定稿失败 · {exc}\n")


if __name__ == "__main__":
    main()
