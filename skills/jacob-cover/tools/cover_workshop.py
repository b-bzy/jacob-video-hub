"""本机封面工具箱。只使用指定的原片及素材，默认试排。"""
import argparse
import io
import json
import math
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageStat

from authorized_packs import (SKILL, RATIOS, add_pack, checked, digest, directory,
                         external, inspect_pack, read, require, write)

sys.path.insert(0, str(SKILL.parent / "jacob-video-production" / "scripts"))
import cover_contract as contract


def output(folder):
    folder = external(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    return folder


def media(path):
    path = path.resolve(strict=True)
    require(path.is_file() and path.stat().st_size, "请选择本地原片")
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration", "-of", "json", path
    ], timeout=30))
    require(info["streams"], "原片缺少视频画面")
    duration = float(info["format"]["duration"])
    require(math.isfinite(duration) and duration > 0, "请核实原片时长")
    return {"video": str(path), "video_sha256": digest(path), "seconds": duration, **info["streams"][0]}


def preflight(args):
    issues = []
    try:
        source = media(args.video)
    except (OSError, ValueError, subprocess.SubprocessError, KeyError):
        issues.append("原片缺失、无法解码或时长有误")
        source = {}
    try:
        inspect_pack(args.from_pack) if args.from_pack else checked(args.style)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        issues.append(str(exc))
    if not args.title or not all(line.strip() for line in args.title):
        issues.append("待作者提供两行标题")
    return {"ready": not issues, "issues": issues, "title": args.title, "title_confirmed": False,
            "video": {k: v for k, v in source.items() if k != "video"}}


def titles(args):
    content = args.topic
    if args.subtitle:
        content = args.subtitle.read_text(encoding="utf-8-sig")
    lines = [re.sub(r"<[^>]*>", "", line).strip() for line in content.splitlines()
             if line.strip() and not line.strip().isdigit() and "-->" not in line
             and not line.startswith(("WEBVTT", "NOTE"))]
    words = [s.strip() for s in re.split(r"[，。？、：！；\n]", "\n".join(lines)) if s.strip()]
    require(words, "字幕无正文，请改用 --topic")
    topic = next((text for text in words if len(text) <= 16), words[0])
    return {"title_source": "project", "draft": True,
            "candidates": [[topic, angle] for angle in ("如何上手", "实际效果如何", "哪些细节要注意")]}


def recommend(pack, title):
    keywords = read(pack / "style.json").get("icon_keywords", {})
    words = "".join(title).casefold()
    return [file for file in sorted(keywords) if any(
        key.casefold() in words for key in keywords[file]) and (pack / "icons" / file).is_file()]


def extract(video, seconds):
    data = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-ss", str(seconds), "-i", video, "-map", "0:v:0", "-frames:v", "1",
        "-f", "image2pipe", "-vcodec", "png", "pipe:1"
    ], timeout=60)
    with Image.open(io.BytesIO(data)) as frame:
        return frame.convert("RGB")


def evidence(args):
    source = media(args.video)
    duration = source["seconds"]
    times = ([args.at] if args.at is not None else [duration*i/9 for i in range(1, 9)])
    scores, top, best = [], -1, None
    for t in times:
        require(0 <= t < duration, "时间点超出原片")
        try:
            frame = extract(source["video"], t)
        except (OSError, subprocess.CalledProcessError):
            continue
        small = frame.convert("L")
        small.thumbnail((384, 384))
        stat = ImageStat.Stat(small)
        score = ImageStat.Stat(small.filter(ImageFilter.FIND_EDGES)).stddev[0] + stat.stddev[0]
        scores.append({"seconds": t, "score": round(score, 3)})
        if (args.at is not None or 12 < stat.mean[0] < 243) and score > top:
            top, best, chosen = score, frame, t
    require(best is not None, "无合适样本，请用 --at 指定本期画面")
    require(digest(args.video) == source["video_sha256"], "取帧期间本地原片有变化，请重试")
    x, y, width, height = args.rect or (0, 0, *best.size)
    require(0 <= x < x+width <= best.width and 0 <= y < y+height <= best.height, "裁区超出原画面")
    out = output(args.output)
    crop = out / "crop.png"
    best.crop((x, y, x+width, y+height)).save(crop)
    record = {"video_sha256": source["video_sha256"], "seek_seconds": chosen,
              "frame_size": list(best.size), "rect": [x, y, width, height],
              "samples": scores, "crop_sha256": digest(crop), "confirmed": False}
    write(out / "evidence.json", record)
    return record


def board_for(args, source):
    analysis = read(args.analysis)
    require(isinstance(analysis, dict) and set(analysis) == {"board"},
            "分析 JSON 只允许 board，标题、风格和原片另行指定")
    board = analysis["board"]
    require(isinstance(board, dict) and set(board) <= {"type", "header", "rows", "chrome", "shape", "content"}
            and isinstance(board.get("header"), str), "仅接受清单、内置关系图或本片裁区配置")
    kind = board["type"]
    if kind == "diagram":
        require(board.get("shape") in {"funnel", "split", "balance", "arrows3", "loopline"}
                and isinstance(board.get("content"), dict), "请选择受支持的关系图")
    elif kind == "evidence":
        require(args.evidence and (not args.confirm_title or args.confirm_crop), "需提供原片裁区，定稿前请明确确认裁区")
        image = (args.evidence / "crop.png").resolve(strict=True)
        record = read(args.evidence / "evidence.json")
        require(record["video_sha256"] == source["video_sha256"] and record["crop_sha256"] == digest(image)
                and image.parent == args.evidence.resolve(), "证据图片或原片不一致")
        board.update(image=str(image), evidence_sha256=record["crop_sha256"], seek_seconds=record["seek_seconds"],
                     rect=record["rect"], crop_confirmed=bool(args.confirm_crop))
    else:
        require(kind == "list", "不支持的内容板类型")
    return board


def config(args, source, style, *, draft):
    pack, fingerprint = checked(style)
    board = board_for(args, source)
    cfg = read(SKILL/"config.example.json")
    cfg.update(video=source["video"], video_sha256=source["video_sha256"], style=style, board=board,
               title=args.title, title_raw="".join(args.title), draft=draft,
               title_source="project" if draft else "author")
    if fingerprint:
        cfg["pack_sha256"] = fingerprint
    if args.confirm_icon:
        options = recommend(pack, args.title)
        require(board["type"] == "list" and len(args.confirm_icon) <= 2
                and len(set(args.confirm_icon)) == len(args.confirm_icon)
                and all(icon in options for icon in args.confirm_icon), "请确认本款推荐的图标文件名，最多两个")
        cfg["icons"] = args.confirm_icon
    contract.validate(cfg, draft=draft)
    return cfg


def prepare(args):
    cfg = config(args, media(args.video), args.style, draft=not args.confirm_title)
    dest = output(args.output)
    write(dest/"config.json", cfg)
    return {"draft": cfg["draft"], "title_raw": cfg["title_raw"], "style": cfg["style"], "icons": cfg["icons"]}


def compare(args):
    require(2 <= len(args.styles) <= 3 and len(set(args.styles)) == len(args.styles), "请选择不同的两款或三款")
    source = media(args.video)
    configs = [config(args, source, s, draft=True) for s in args.styles]
    folder = output(args.output)
    sheet = Image.new("RGB", (380 * len(configs), 4*320), "white")
    pen = ImageDraw.Draw(sheet)
    for i, cfg in enumerate(configs):
        dest = folder / str(i+1)
        dest.mkdir()
        write(dest / "config.json", cfg)
        contract.check(dest, render=True, draft=True)
        for j, ratio in enumerate(RATIOS):
            with Image.open(dest / contract.artwork(ratio)) as image:
                image.thumbnail((364, 288))
                x, y = i*380, j*320
                sheet.paste(image, (x+(380-image.width)//2, y+20+(288-image.height)//2))
                pen.text((x+12, y+2), f"#{i+1}    {ratio}    DRAFT", fill="#20445d")
    sheet.save(folder / "compare.png")
    return {"columns": args.styles, "draft": True, "recorded": False}


def run(args):
    if args.action == "import":
        return add_pack(args.source, args.name, authorized=args.authorized, manifest=args.manifest)
    if args.action == "tone":
        folder, _ = checked(args.style)
        return add_pack(folder, args.name, authorized=args.authorized, minimum=args.minimum, original=args.style)
    if args.action == "icons":
        pack, _ = checked(args.style)
        return {"suggestions": recommend(pack, args.title), "confirmed": []}
    return {"preflight": preflight, "titles": titles, "evidence": evidence,
            "prepare": prepare, "compare": compare}[args.action](args)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("import", "tone", "preflight", "titles", "evidence", "icons", "prepare", "compare"):
        p = sub.add_parser(action)
        if action in ("import", "tone"):
            p.add_argument("--name", required=True)
            p.add_argument("--authorized", action="store_true")
        if action == "import":
            p.add_argument("source", type=Path)
            p.add_argument("--manifest", type=Path)
        if action == "tone":
            p.add_argument("--minimum", type=float, default=3.0)
        if action in ("tone", "icons", "prepare", "preflight"):
            p.add_argument("--style", default="studio")
        if action in ("preflight", "prepare", "compare", "evidence"):
            p.add_argument("--video", type=Path, required=True)
        if action == "preflight":
            p.add_argument("--from-pack", type=Path)
        if action in ("icons", "prepare", "compare", "preflight"):
            p.add_argument("--title", nargs=2, required=action != "preflight")
        if action == "titles":
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--topic")
            group.add_argument("--subtitle", type=Path)
        if action in ("prepare", "compare", "evidence"):
            p.add_argument("--output", type=Path, required=True)
        if action in ("prepare", "compare"):
            p.add_argument("--analysis", type=Path, required=True)
            p.add_argument("--evidence", type=Path)
            p.set_defaults(confirm_title=False, confirm_crop=False, confirm_icon=None)
        if action == "prepare":
            p.add_argument("--confirm-title", action="store_true")
            p.add_argument("--confirm-crop", action="store_true")
            p.add_argument("--confirm-icon", action="append")
        if action == "compare":
            p.add_argument("--styles", nargs="+", required=True)
        if action == "evidence":
            p.add_argument("--rect", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
            p.add_argument("--at", type=float)
    args = parser.parse_args()
    try:
        result = run(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"请核对封面输入 · {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("ready") is False:
        parser.exit(2)


if __name__ == "__main__":
    cli()
