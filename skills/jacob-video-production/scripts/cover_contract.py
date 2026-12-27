"""Run the project Jacob Cover renderer and reproduce a cover set before handoff."""

import argparse
import hashlib
import io
import math
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COVER = ROOT / "jacob-cover"
sys.path.insert(0, str(COVER / "tools"))
import authorized_packs

SIZES = {"4x3": [1280, 960], "3x4": [960, 1280], "16x9": [1280, 720], "9x16": [1080, 1920]}
RECEIPT = "封面验收.json"
METRICS = "版式实测.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def artwork(aspect):
    return f"正式封面_{aspect}.png"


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


def extract(video, seconds):
    from PIL import Image
    data = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-ss", str(seconds), "-i", video, "-map", "0:v:0", "-frames:v", "1",
        "-f", "image2pipe", "-vcodec", "png", "pipe:1"
    ], timeout=60)
    with Image.open(io.BytesIO(data)) as frame:
        return frame.convert("RGB")


def selection_id(selection):
    # Bind the requested point even when two source frames have identical pixels.
    data = json.dumps(selection, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def verify_evidence(cfg, board, draft):
    from PIL import Image
    require(draft or board.get("crop_confirmed") is True, "请先确认原片裁区")
    require(board.get("evidence_sha256") and board.get("image") and not board.get("images"),
            "证据板需要本期裁区图和摘要")
    image = Path(board["image"])
    receipt = image.with_name("evidence.json")
    require(image.is_absolute() and image.name == "crop.png" and not image.is_symlink()
            and not receipt.is_symlink() and receipt.is_file()
            and digest(image) == board["evidence_sha256"]
            and digest(receipt) == board.get("evidence_record_sha256"), "裁区图、选帧记录或摘要变化")
    record = read(receipt)
    source = media(Path(cfg["video"]))
    require(source["video_sha256"] == cfg["video_sha256"], "原片与裁区不符")
    seconds, box = board.get("seek_seconds"), board.get("rect")
    require(type(seconds) in (int, float) and math.isfinite(seconds) and 0 <= seconds < source["seconds"],
            "裁区取帧时间无效或超出原片")
    require(isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box),
            "裁区需四个整数")
    x, y, w, h = box
    require(x >= 0 and y >= 0 and w > 0 and h > 0, "裁区坐标或宽高无效")
    frame = extract(source["video"], seconds)
    require(x+w <= frame.width and y+h <= frame.height and list(frame.size) == board.get("frame_size"),
            "裁区超出画面或来源尺寸有误")
    selection = dict(video_sha256=source["video_sha256"], seek_seconds=seconds,
                     rect=box, frame_size=list(frame.size))
    require(all(record.get(k) == v for k, v in selection.items())
            and record.get("crop_sha256") == board["evidence_sha256"], "裁区记录与制作配置不符")
    with Image.open(image) as crop:
        require(crop.format == "PNG" and crop.mode == "RGB" and not getattr(crop, "is_animated", False)
                and crop.size == (w, h) and crop.info.get("selection") == selection_id(selection),
                "裁区图未绑定本期选帧时间与位置，请重新取帧")
        require(crop.tobytes() == frame.crop((x, y, x+w, y+h)).tobytes(), "裁区像素与原片重取结果不符")
    return selection


def validate(cfg, *, draft=False):
    require(cfg.get("renderer") == "jacob-cover" and cfg.get("layout") == "jacob",
            "只接受 Jacob Cover 分层排版，整张重绘或 full_bleed 不能交付")
    if draft:
        require(cfg.get("draft") is True, "作品标题试排必须注明 draft，不得代替作者定稿")
    else:
        require(not cfg.get("draft"), "工作标题不能进入正式交接")
    lines = cfg.get("title")
    require(isinstance(lines, list) and len(lines) == 2
            and all(isinstance(line, str) and line.strip() and line.isprintable() for line in lines)
            and "".join(lines) == cfg.get("title_raw") and cfg.get("title_source") == ("project" if draft else "author"),
            "请保留作者定稿原文，仅断成两行")
    require(len(cfg["aspects"]) == len(SIZES) and set(cfg["aspects"]) == set(SIZES),
            "缺平台封面或独立的 9:16 首帧")
    portrait = cfg.get("portrait") or {}
    require(isinstance(portrait, dict) and set(portrait) <= {"pos", "scale", "x_off"}
            and portrait.get("pos", "br") == "br" and .34 <= portrait.get("scale", .375) <= .38
            and -.08 <= portrait.get("x_off", 0) <= 0,
            "默认使用风格包原人物，右下角完整入画，禁止更换、镜像或裁边")
    board = cfg.get("board") or {}
    require(board.get("type") in ("list", "image", "diagram", "evidence")
            and board.get("chrome", True) is True and str(board.get("header", "")).strip(),
            "内容板必须有三点窗口栏和标题")
    if board["type"] == "list":
        rows = board.get("rows")
        require(isinstance(rows, list) and 2 <= len(rows) <= 6 and all(
            isinstance(row, list) and len(row) == 3 and all(isinstance(t, str) and t.strip() for t in row)
            and len(row[1]) == 2 and len(row[2]) <= 12 for row in rows), "清单请逐项提供编号、双字主词和说明")
    if board["type"] in ("image", "evidence"):
        for aspect in SIZES:
            source = board.get("images", {}).get(aspect) or board.get("image")
            require(source and Path(source).is_file(), f"缺少 {aspect} 内容板")
    if board["type"] == "diagram":
        from board_check import validate_diagram
        validate_diagram(board)
    if board["type"] == "evidence":
        verify_evidence(cfg, board, draft)
    require(not ({"background", "bg", "portrait_path", "portrait_image", "theme", "full_bleed"} & set(cfg)),
            "请只用风格包和场景选项，禁止整图替代或覆盖人物、背景")
    style = cfg["style"]
    require(style not in ("auto", "random", ".", "..", "_placeholder") and Path(style).name == style,
            "请先按本期轮播记录锁定实际风格包")
    imported = style != "studio"
    if imported:
        require(cfg.get("pack_sha256"), "导入风格需要固定授权清单摘要，请重新生成配置")
        require(not cfg.get("brand") and not cfg.get("scene"), "导入包仅允许包内图标和背景")
    pack, _ = authorized_packs.checked(style, cfg.get("pack_sha256"))
    scene = cfg.get("scene")
    if scene:
        require(Path(scene).name == scene and scene not in (".", "..", "_placeholder"), "背景场景名无效")
    back = pack / "scenes" / scene if scene else pack
    sources = {"portrait": pack / "portrait.png", "font": pack / "font.ttf", "style": pack / "style.json"}
    if (pack / "font_board.ttf").is_file():
        sources["board_font"] = pack / "font_board.ttf"
    for aspect in SIZES:
        file = back / f"bg-{aspect}.png"
        if aspect == "9x16" and not file.is_file():
            file = back / "bg-3x4.png"
        sources[aspect] = file
    for key, file in sources.items():
        require(file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(pack.resolve()),
                f"缺少本款原始素材或引用越界 {key}")
    icons = cfg.get("icons", [])
    if imported:
        sources["pack"] = pack / "授权清单.json"
        require(isinstance(icons, list) and len(icons) <= 2 and (not icons or board["type"] == "list"),
                "仅清单内容板支持最多两个图标")
    for i, icon in enumerate(icons):
        if imported:
            require(Path(icon).name == icon and icon.endswith(".png"), "无效的图标名")
        file = ((pack if imported else COVER) / "icons" / icon).resolve()
        allowed = (pack / "icons",) if imported else (COVER / "icons", COVER / "brand-logos")
        require(file.is_file() and file.parent in allowed,
                "图标必须来自 Jacob Cover 的本机图标库")
        sources[f"icon-{i}"] = file
    return sources


def inspect_geometry(metrics, portrait_size=None):
    require(set(metrics) == set(SIZES), "版式实测缺画幅")
    for key, size in SIZES.items():
        item = metrics[key]
        w, h = item["canvas"]
        tx, ty, tw, th = item["title"]
        x, y, bw, bh = item["board"]
        px, py, pw, ph = item["portrait"]
        require(item["output"] == size and w * size[1] == h * size[0], f"{key} 画幅有误")
        require(0 < tx == x < w * .08 and tx + tw <= w and 0 <= ty < ty + th <= y
                and .79 * w <= bw <= .92 * w and x + bw < w and y + bh <= .966 * h,
                f"{key} 标题或白板偏离标准位置")
        # Check right alignment against the right edge. A fixed left edge crops
        # legitimate wide portraits when projected at the same height in 9:16.
        if portrait_size:
            iw, ih = portrait_size
            require(abs(pw - ph * iw / ih) <= 1.1, f"{key} 人物宽高比与原图不同")
        require(px >= 0 and pw > 0 and px + pw/2 >= w * .60
                and .92*w-1 <= px + pw <= w and py + ph == h
                and .339 * h <= ph <= .381 * h and py >= ty + th, f"{key} 人物越界或比例异常")


def replay(cfg, stage, *, draft=False, files=None):
    if files is None:
        files = validate(cfg, draft=draft)
    video = Path(cfg["video"])
    if cfg["board"]["type"] != "evidence":
        require(video.is_file() and digest(video) == cfg["video_sha256"], "本期原片与配置不一致")

    def asset_name(path):
        return (str(path.relative_to(COVER)) if path.is_relative_to(COVER)
                else "local/" + str(path.relative_to(authorized_packs.LIBRARY.resolve())))

    assets = {name: {"path": asset_name(p), "sha256": digest(p)}
              for name, p in files.items()}
    spec = stage / "config.json"
    write(spec, dict(cfg, output_dir=str(stage)))
    for tool in ("layout.py", "tools/board_check.py"):
        result = subprocess.run([sys.executable, "-B", COVER / tool, spec], cwd=COVER, text=True,
                                capture_output=True, check=False)
        require(result.returncode == 0 and "ALL PASS" in result.stdout and "warn:" not in result.stdout,
                result.stderr or result.stdout or tool)
    if cfg.get("pack_sha256"):
        authorized_packs.checked(cfg["style"], cfg["pack_sha256"])
    metrics = read(stage / METRICS)
    from PIL import Image
    with Image.open(files["portrait"]) as original:
        inspect_geometry(metrics, original.size)
    outputs = {artwork(a): digest(stage / artwork(a)) for a in SIZES}
    outputs[METRICS] = digest(stage / METRICS)
    record = {"schema": 1, "style": cfg["style"], "title_raw": cfg["title_raw"],
              "video_sha256": cfg["video_sha256"], "assets": assets, "outputs": outputs,
              "layout_sha256": digest(COVER / "layout.py")}
    board = cfg["board"]
    if board["type"] == "evidence":
        record["evidence"] = dict(verify_evidence(cfg, board, draft), crop_sha256=board["evidence_sha256"],
                                  record_sha256=board["evidence_record_sha256"], confirmed=not draft)
    return record


def check(folder, *, render=False, source_sha256=None, style=None, draft=False):
    folder = folder.resolve(strict=True)
    config = folder / "config.json"
    cfg = read(config)
    files = validate(cfg, draft=draft)
    if source_sha256:
        require(cfg["video_sha256"] == source_sha256, "封面属于另一条原片")
    if style:
        require(cfg["style"] == style, "封面与当前轮播款不一致")
    lock = folder.parent / "封面轮播.json"
    if lock.is_file():
        current = read(lock)
        require(current["source_sha256"] == cfg["video_sha256"], "轮播记录与本期原片不一致")
        if current.get("directory") == folder.name:
            require(current["style"] == cfg["style"] and current["title"] == cfg["title_raw"],
                    "当前目录与定稿标题或选款不一致")
    saved = folder / ("封面试排核对.json" if draft else RECEIPT)
    if render:
        require(not any((folder / p).exists() or (folder / p).is_symlink()
                        for p in [RECEIPT, METRICS, *map(artwork, SIZES)]), "请新建版本目录，保留旧图")
    else:
        require(saved.is_file() and not saved.is_symlink(), "缺少本期封面验收记录")
    before = digest(config)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp)
        record = replay(cfg, stage, draft=draft, files=files)
        if draft:
            record.update(draft=True, approval=False)
        require(before == digest(config), "渲染过程中配置已变更")
        record["config_sha256"] = before
        if render:
            for name in record["outputs"]:
                os.replace(stage / name, folder / name)
            write(saved, record)
        require(read(saved) == record, "配置、素材、版式或渲染结果已改变，请核对后重新出图")
        for name, sha in record["outputs"].items():
            path = folder / name
            require(path.is_file() and not path.is_symlink() and digest(path) == sha,
                    "成图与 Jacob Cover 按原素材重新排版的结果不符 " + name)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("render", "verify", "draft-render", "draft-verify"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        result = check(args.folder, render=args.command.endswith("render"), draft=args.command.startswith("draft-"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"封面退回 · {exc}\n")
    print("Jacob Cover 试排" if result.get("draft") else "Jacob Cover", result["style"], "四画幅、人物、背景、双行标题和内容板一致")


if __name__ == "__main__":
    main()
