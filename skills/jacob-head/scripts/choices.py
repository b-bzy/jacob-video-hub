"""Bind a single authored opening to local inputs and render an isolated audition."""

import json
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

from trial_io import ROOT, cli, identity, need, read, runtime, schema, sha, write

NAME = "jacob-head"
PREFIX = "choice-"
FILES = ("preview.mp4",)
CHECKS = ("framing", "words", "seam", "sound")
FONTS = Path("/System/Library/Fonts")
VOICES = ("01", "02", "03", "04", "05", "06")
FONT_CN = FONTS / "Hiragino Sans GB.ttc"
FONT_LATIN = FONTS / "Avenir Next.ttc"
SERIF = FONTS / "Supplemental/Times New Roman.ttf"
BOLD = FONTS / "Supplemental/Arial Bold.ttf"


def relative(value):
    need(
        isinstance(value, str)
        and value.strip()
        and not Path(value).is_absolute()
        and ".." not in Path(value).parts,
        "素材用根目录内相对路径",
    )
    return value


def local(root, value):
    path = (root / relative(value)).resolve(strict=True)
    need(
        path.is_relative_to(root.resolve()) and path.is_file(),
        "素材须为根目录内的文件 " + value,
    )
    return path


def probe(path, times=False):
    args = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,width,height,start_time,duration,nb_frames,r_frame_rate,sample_rate,channels,codec_name",
    ]
    if times:
        args[-1] += ":packet=stream_index,pts_time"
    try:
        return json.loads(
            subprocess.check_output(
                args + ["-of", "json", path], stderr=subprocess.PIPE
            )
        )
    except subprocess.CalledProcessError as err:
        raise ValueError(f"{path.name} 无法读取音视频流") from err


def source(path, seconds, audio):
    streams = probe(path)["streams"]
    v = [x for x in streams if x["codec_type"] == "video"]
    a = [x for x in streams if x["codec_type"] == "audio"]
    need(len(v) == 1 and len(a) <= 1, "先选定单画面与单路原声，不默认混轨")
    need(not audio or a, "07 缺原声，无法验口型")
    for row in v + a:
        need(
            abs(float(row.get("start_time", 0))) < 0.0001,
            "原片非零起点或音画延迟，先交回粗剪对齐",
        )
        need(float(row["duration"]) + 0.001 >= seconds, "所选窗口超过素材或声音时长")
    return v[0], bool(a)


def selected(style):
    import talking_opening as talk

    name = next(s for s in talk.STYLES if s[:2] == style)
    return name, talk.STYLES[name]


def style_paths(style, cfg):
    def take(item):
        if isinstance(item, str):
            return item
        need(
            isinstance(item, dict)
            and "file" in item
            and not set(item) - {"file", "start", "zoom", "y"},
            "插镜字段错误",
        )
        for k, lo, hi in (("start", 0, 1e7), ("zoom", 1, 4), ("y", 0, 1)):
            if k in item:
                need(
                    type(item[k]) in (int, float) and lo <= item[k] <= hi,
                    "插镜参数越界 " + k,
                )
        return item["file"]

    if style in VOICES:
        need(
            set(cfg)
            <= set(
                (
                    "video",
                    "crop",
                    "background",
                    "skip_cover_frames",
                    "weekly_matte",
                    "offset",
                    "styles",
                    "start",
                    "frames",
                    "font",
                    "model",
                    "mask",
                )
            ),
            "口播配置有未知字段",
        )
        need(set(cfg["styles"]) == {selected(style)[0]}, "一次只绑定所选样式")
        files = [cfg["video"]]
        for key in ("font", "model", "mask"):
            if key in cfg:
                files.append(cfg[key])
        return files
    need(type(cfg.get("cover_has_title", False)) is bool, "cover_has_title 须为布尔值")
    if not cfg.get("cover_has_title") or "text" in cfg:
        words = cfg.get("text", {})
        need(
            isinstance(words, dict)
            and set(words) == {"label", "kicker", "title", "caption", "credit"}
            and all(isinstance(v, str) for v in words.values())
            and words["title"].strip(),
            "片头五行文案或主标题缺失",
        )
    if style == "07":
        need(
            set(cfg) - {"cover_has_title", "text"} == {"video", "photo", "covers", "inserts"}
            and isinstance(cfg["covers"], list)
            and isinstance(cfg["inserts"], list)
            and len(cfg["covers"]) == len(cfg["inserts"]) == 4,
            "07 需要四张封面和四个插镜",
        )
        need(
            all(len(x.splitlines()) <= 1 for x in cfg.get("text", {}).values()),
            "07 每项文字只占一行",
        )
        return [
            cfg["video"],
            cfg["photo"],
            *cfg["covers"],
            *(take(s) for s in cfg["inserts"]),
        ]
    need(
        set(cfg) <= {"hero", "next", "shots", "text", "hero_gain", "serif", "bold", "cover_has_title"}
        and isinstance(cfg["shots"], list)
        and len(cfg["shots"]) == 9,
        "横版需要九镜、主景和下个镜头",
    )
    need(
        type(cfg.get("hero_gain", 0.77)) in (int, float)
        and 0 <= cfg.get("hero_gain", 0.77) <= 1,
        "主景亮度应在 0–1",
    )
    return [
        *(take(s) for s in cfg["shots"]),
        take(cfg["hero"]),
        take(cfg["next"]),
        *(cfg[k] for k in ("serif", "bold") if k in cfg),
    ]


def bindings(req, root):
    files = style_paths(req["style"], req["config"])
    return {v: sha(local(root, v)) for v in sorted(set(files))}


def prepare(req, root):
    import numpy as np
    import PIL

    cfg, style = req["config"], req["style"]
    need(bindings(req, root) == req["assets"], "素材、标题字体或模型已改版，先重新绑定")
    env = runtime() | {"numpy": np.__version__, "pillow": PIL.__version__}
    for name in ("ffmpeg", "ffprobe"):
        env[name] = subprocess.check_output([name, "-version"], text=True).splitlines()[
            0
        ]
    if style in VOICES:
        import cv2
        import talking_opening as talk

        env["opencv"] = cv2.__version__
        name, rule = selected(style)
        start, count = cfg["start"], cfg["frames"]
        need(
            type(start) in (int, float)
            and start >= 0
            and type(count) is int
            and 30 <= count <= 240,
            "口播起点或帧数不符",
        )
        v, voice = source(local(root, cfg["video"]), start + count / 30, False)
        for field in ("crop", "background"):
            if field in cfg:
                talk.check_crop(cfg[field], v["width"], v["height"])
        skip = cfg.get("skip_cover_frames", 0)
        need(
            type(skip) is int
            and 0 <= skip < count
            and type(cfg.get("weekly_matte", False)) is bool,
            "首帧封面或抠像参数错误",
        )
        need(
            type(cfg.get("offset", 0)) in (float, int)
            and abs(cfg.get("offset", 0)) <= 0.5,
            "人物偏移越界",
        )
        content = cfg["styles"][name]
        need(
            set(content) <= {"lines", "title"}
            and isinstance(content["lines"], list)
            and len(content["lines"]) == rule["lines"]
            and all(isinstance(x, str) and x.strip() for x in content["lines"]),
            "文案段数或内容错误",
        )
        title = content.get("title", "")
        need(
            isinstance(title, str)
            and (
                style not in ("02", "03")
                or len(title.strip()) == 4
                and not any(c.isspace() for c in title.strip())
            )
            and (style != "04" or title.strip()),
            "主题字数或标题不符",
        )
        fonts = [local(root, cfg["font"])] if "font" in cfg else [FONT_CN, FONT_LATIN]
        if "mask" in cfg:
            need(style in ("01", "04", "06") and "model" not in cfg, "固定蒙版只供 01、04、06，不能与模型同时使用")
            talk.still_mask(local(root, cfg["mask"]))
        elif style in ("01", "04", "06"):
            model = (
                local(root, cfg["model"])
                if "model" in cfg
                else Path.home() / ".u2net/u2net.onnx"
            )
            need(model.is_file(), "缺 U²-Net 模型，仅 01、04、06 受影响")
            env["model"] = sha(model)
        else:
            need("model" not in cfg, "这款无需人像模型")
        fx = [
            {"sample": round(t * count / 100 * 48000), "kind": k} for t, k in rule["fx"]
        ]
        info = {
            "mode": "replace-preview",
            "canvas": "720x1280",
            "frames": count,
            "mapping": {
                "source_start_seconds": start,
                "source_duration_frames_30": count,
                "cover_hold_frames": skip,
                "voice_delay_frames": 0,
                "voice": voice,
                "body_delta_frames": 0,
            },
            "check_frames": sorted(
                {
                    0,
                    skip,
                    count - 1,
                    *(round(x * count / 100) for x in (10, 25, 50, 75, 90)),
                    *(x["sample"] // 1600 for x in fx),
                }
            ),
        }
    else:
        preset = read(ROOT / "presets/vlog-curtain.json")
        cuts = list(range(0, 36, 4))
        keys = [
            *cuts,
            35,
            36,
            55,
            56,
            65,
            72,
            81,
            88,
            97,
            105,
            120,
            150,
            195,
            201,
            202,
            208,
            209,
        ]
        fx = preset["sfx_frames"]
        if style == "07":
            import asong_voice as opening

            need(
                (opening.DELAY, opening.CUT, opening.END, opening.PREVIEW)
                == (70, 202, 209, 367),
                "07 时钟变化，先更新映射",
            )
            source(local(root, cfg["video"]), 297 / 30, True)
            fonts = [FONT_CN, FONT_LATIN, SERIF]
            fx = fx | {"gain_keys": [[0, 0.76], [68, 0.76], [70, 0.36], [209, 0.33]]}
            info = {
                "mode": "delayed-preview",
                "canvas": "1080x1920",
                "frames": 367,
                "mapping": {
                    "voice": True,
                    "source_start_seconds": 0,
                    "voice_delay_frames": 70,
                    "voice_delay_samples": 112000,
                    "picture_join_frame": 202,
                    "source_join_frame_30": 132,
                    "first_clean_frame": 209,
                    "source_clean_frame_30": 139,
                    "body_delta_frames": 70,
                },
                "check_frames": sorted([*keys, 69, 70, 71, 270, 366]),
            }
        else:
            fonts = [
                local(root, cfg[k]) if k in cfg else f
                for k, f in [("serif", SERIF), ("bold", BOLD)]
            ]
            info = {
                "mode": "standalone",
                "canvas": "1280x720",
                "frames": 257,
                "mapping": {
                    "voice": False,
                    "body_delta_frames": None,
                    "shots": [[n, n + 4] for n in cuts],
                    "black": [36, 56],
                    "next": 202,
                },
                "check_frames": [*keys, 256],
            }
        if cfg.get("cover_has_title"):
            from hero_candidates import check_artwork

            check_artwork(root, cfg, style)
            fonts = []
            fx = {k: v for k, v in fx.items() if k not in ("keys", "ignition")}
    env["fonts"] = [sha(f) for f in fonts]
    return info | {"environment": env, "effects": fx if req["sfx"] else []}


def render(req, root, dest, plan):
    style, cfg = req["style"], req["config"]
    out = dest / "preview.mp4"
    with tempfile.TemporaryDirectory(dir=dest) as td:
        tmp = Path(td)
        config = tmp / "config.json"
        args = []
        if style in VOICES:
            name = selected(style)[0]
            engine = "talking_opening.py"
            args = [
                local(root, cfg["video"]),
                "--config",
                config,
                "--style",
                style,
                "--start",
                str(cfg["start"]),
                "--duration",
                str(cfg["frames"] / 30),
                "-o",
                tmp,
            ]
            for field in ("model", "font", "mask"):
                if field in cfg:
                    args.extend(["--" + field, local(root, cfg[field])])
        elif style == "07":
            engine = "asong_voice.py"
            args = [config, "--root", root, "-o", out]
        else:
            engine = "vlog_open.py"
            args = [config, "-o", out]
            cfg = remap(cfg, lambda f: str(local(root, f)))
        if not req["sfx"]:
            args.append("--silent" if style == "vlog-curtain" else "--no-sfx")
        write(config, cfg)
        p = subprocess.run(
            [sys.executable, ROOT / "scripts" / engine, *args],
            capture_output=True,
            text=True,
        )
        need(p.returncode == 0, "渲染失败 " + p.stderr[-400:])
        if style in VOICES:
            (tmp / (name + ".mp4")).rename(out)


def inspect(req, root, dest, plan):
    from opening_audit import audit

    path = dest / "preview.mp4"
    movie = probe(path, True)
    streams = movie["streams"]
    need(
        [s["codec_type"] for s in streams]
        == (
            ["video"]
            if req["style"] == "vlog-curtain" and not req["sfx"]
            else ["video", "audio"]
        ),
        "声画轨数不符",
    )
    video = streams[0]
    count = plan["frames"]
    need(
        video["codec_name"] == "h264"
        and f"{video['width']}x{video['height']}" == plan["canvas"]
        and int(video["nb_frames"]) == count
        and Fraction(video["r_frame_rate"]) == 30,
        "片头分辨率、帧数或帧率不符",
    )
    pts = sorted(
        float(p["pts_time"]) for p in movie["packets"] if p["stream_index"] == 0
    )
    need(
        len(pts) == count and all(abs(t - i / 30) < 0.0001 for i, t in enumerate(pts)),
        "片头显示时刻漂移",
    )
    if len(streams) == 2:
        a = streams[1]
        need(
            a["codec_name"] == "aac"
            and int(a["sample_rate"]) == 48000
            and a["channels"] == 1
            and abs(float(a["start_time"])) < 0.0001
            and abs(float(a["duration"]) - count / 30) < 1 / 30,
            "音轨采样率、声道或时长不符",
        )
    visual, audio = audit(req, root, path, plan)
    return {
        k: plan[k] for k in ("mode", "canvas", "frames", "mapping", "check_frames")
    } | {
        "schema": 1,
        "case": req["case"],
        "reason": req["reason"],
        "style": req["style"],
        "fps": "30",
        "visual": visual,
        "sound": {"sfx": req["sfx"], "events": plan["effects"], "voice_checks": audio},
        "inputs_sha256": identity(req),
        "asset_sha256": sha(path),
        "approval": False,
        "delivery": False,
        "status": "awaiting_review",
    }


def remap(cfg, fn):
    def item(s):
        return fn(s) if isinstance(s, str) else s | {"file": fn(s["file"])}

    cfg = cfg.copy()
    cfg["shots"] = [item(x) for x in cfg["shots"]]
    for key in ("hero", "next", "bold", "serif"):
        if key in cfg:
            cfg[key] = item(cfg[key])
    return cfg


def commands(cmds):
    q = cmds.add_parser("bind")
    q.add_argument("style", choices=[*VOICES, "07", "vlog-curtain"])
    q.add_argument("config", type=Path)
    q.add_argument("request", type=Path)
    q.add_argument("--root", type=Path, required=True)
    q.add_argument("--case", required=True)
    q.add_argument("--reason", required=True)
    q.add_argument("--video", type=Path)
    q.add_argument("--start", type=float)
    q.add_argument("--frames", type=int)
    q.add_argument("--model", type=Path)
    q.add_argument("--mask", type=Path, help="固定剪影的静态灰度蒙版")
    q.add_argument("--font", type=Path)
    q.add_argument("--no-sfx", action="store_true")
    q = cmds.add_parser("gallery")
    q.add_argument("source", type=Path)


def gallery(source):
    files = read(ROOT / "examples/local.json")
    for rel, key in files.items():
        p = local(source.resolve(), rel)
        target = ROOT / rel
        need(
            target.resolve().is_relative_to(ROOT / "examples")
            and target.suffix in (".mp4", ".jpg")
            and not target.is_symlink(),
            "样例路径不符",
        )
        need(
            sha(p) == key and (not target.exists() or sha(target) == key),
            "授权文件或已有画廊的版本不同 " + rel,
        )
    for rel, key in files.items():
        dest = ROOT / rel
        if not dest.exists():
            with (source / rel).open("rb") as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
            need(sha(dest) == key, "复制出错 " + rel)
    return {"restored": len(files), "approval": False}


def extra(a):
    if a.action == "gallery":
        return gallery(a.source)
    root = a.root.resolve(strict=True)
    cfg = read(a.config)

    def rel(f, home=root):
        return str((home / f).resolve(strict=True).relative_to(root))

    if a.style in VOICES:
        need(a.video, "口播开场需 --video")
        name = selected(a.style)[0]
        cfg.update(
            styles={name: cfg["styles"][name]},
            video=rel(a.video),
            start=0 if a.start is None else a.start,
            frames=100 if a.frames is None else a.frames,
        )
        for field in ("model", "font", "mask"):
            if getattr(a, field, None):
                cfg[field] = rel(getattr(a, field))
    else:
        need(
            all(
                getattr(a, k) is None
                for k in ("video", "start", "frames", "model", "font", "mask")
            ),
            "07 和横版由配置定义，不接受替换时间参数",
        )
        if a.style == "vlog-curtain":
            cfg = remap(cfg, lambda f: rel(f, a.config.resolve().parent))
    req = {
        "schema": 1,
        "case": a.case,
        "reason": a.reason,
        "style": a.style,
        "sfx": not a.no_sfx,
        "config": cfg,
    }
    req["assets"] = bindings(req, root)
    schema(PREFIX + "input", req)
    plan = prepare(req, root)
    write(a.request, req)
    return {"request": identity(req), "mapping": plan["mapping"], "approval": False}


if __name__ == "__main__":
    cli(sys.modules[__name__])
