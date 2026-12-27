"""P0.5 project contract. No media is moved or generated here."""

import json
import os
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from check_plan import require
from layout_plan import MASTER_CANVASES

GUIDES = {
    "roughcut": "02-pacing",
    "audio": "03-audio",
    "mix": "03-audio",
    "timeline": "04-subtitles",
    "subtitle": "04-subtitles",
    "layout": "01-canvas",
    "progress": "10-progress-bar",
    "storyboard": "05-broll",
    "approval": "05-broll",
    "broll": "05-broll",
    "compose": "01-canvas",
    "review": "09-acceptance",
}
SCHEMA = 2
GOALS = ("roughcut", "subtitle", "storyboard", "compose", "review")
STYLE = {
    "name": "本期原样",
    "version": 1,
    "subtitle": {},
    "audio": {},
    "head": None,
    "progress": {"style": "line"},
    "broll": {},
    "layouts": {},
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8"
    ) as f:
        try:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def validate(p, style):
    require(p["schema"] == SCHEMA and p["goal"] in GOALS, "工程版本或交付范围错误")
    require(
        type(p["audio_track"]) is int
        and p["audio_track"] >= 0
        and p["language"].strip()
        and isinstance(p["platforms"], list),
        "音轨编号、语言或平台错误",
    )
    require(
        p["name"].strip() and p["source"].strip() and Fraction(str(p["fps"])) > 0,
        "请检查工程名、原片和帧率",
    )
    require(p["editing_mode"] in ("standard", "conservative", "dense"), "剪辑强度错误")
    require(
        p["visual_mode"] in ("screen_plus", "board_rebuild", "camera"), "原画剪法错误"
    )
    require(p["target_seconds"] is None or p["target_seconds"] > 0, "目标时长错误")
    require(
        isinstance(p.get("id"), str)
        and len(p["id"]) == 32
        and all(k in "0123456789abcdef" for k in p["id"]),
        "工程身份缺失，按锁定版本恢复工程",
    )
    key = p.get("source_sha256")
    require(
        isinstance(key, str)
        and len(key) == 64
        and all(c in "0123456789abcdef" for c in key),
        "原片身份缺失，请用工程锁定版本续剪",
    )
    views = p["canvases"]
    require(
        views
        and len(set(views)) == len(views)
        and set(views) <= MASTER_CANVASES.keys(),
        "画幅无效或重复",
    )
    require(p["profile"] in ("preview", "master"), "请指定 preview 或 master")
    require(
        set(style) == STYLE.keys() and style["name"].strip() and style["version"],
        "风格配置字段或版本不全",
    )
    for key in ("subtitle", "audio", "progress", "broll", "layouts"):
        require(isinstance(style[key], dict), key + " 风格必须是对象")
    require(set(style["layouts"]) <= MASTER_CANVASES.keys(), "未知的版式平台")
    require(
        all(isinstance(v, dict) for v in style["layouts"].values()),
        "各画幅配置应为对象",
    )
    progress = style["progress"]
    nav = progress.get("style", STYLE["progress"]["style"])
    visibility = progress.get("visibility", "scene" if nav == "slim" else "always")
    require(
        nav in ("slim", "line", "none")
        and (
            visibility in ("always", "scene")
            or (visibility == "never" and nav == "none")
        ),
        "进度条模板或可见性不支持",
    )
    semantic = [v for v in views if is_semantic(style, v)]
    if semantic:
        require(
            len(semantic) == len(views),
            "语义方案须统一全部交付画幅",
        )
    require(
        style["head"] is None or isinstance(style["head"], dict), "片头须为对象或 null"
    )


def is_semantic(style, view):
    config = style["layouts"].get(view)
    return isinstance(config, dict) and config.get("strategy") == "semantic"


def initialize(root, args):
    source = args.source.resolve(strict=True)
    require(source.is_file() and source.stat().st_size, "原片无效")
    from project_source import sha256

    p = {
        "schema": SCHEMA,
        "name": args.name or root.name,
        "id": uuid4().hex,
        "source": str(source),
        "source_sha256": sha256(source),
        "fps": str(Fraction(args.fps)),
        "canvases": args.canvas or list(MASTER_CANVASES),
        "goal": args.goal,
        "profile": args.profile,
        "editing_mode": args.editing_mode,
        "visual_mode": args.visual_mode,
        "target_seconds": None,
        "language": "zh",
        "platforms": [],
        "audio_track": 0,
    }
    style = load(args.style) if args.style else STYLE
    validate(p, style)
    if p["goal"] in ("storyboard", "compose", "review") and any(
        is_semantic(style, v) for v in p["canvases"]
    ):
        from semantic_bridge import engine

        module = engine()
        for view in p["canvases"]:
            module.validate_settings(
                view, module.with_progress(style["layouts"][view], style["progress"])
            )
    require(
        not root.exists() or not any(root.iterdir()),
        "目录非空，续剪请用 status，禁止覆盖",
    )
    root.mkdir(parents=True, exist_ok=True)
    # Reserve the project before writing any templates, including on concurrent init.
    (root / "project.json").touch(exist_ok=False)
    from workflow_dependencies import lock

    save(root / "versions.lock", lock())
    save(root / "project.json", p)
    save(root / "style.json", style)
    save(
        root / "正文.json",
        {"fps": p["fps"], "frames": 0, "edits": [], "words": [], "chapters": []},
    )
    save(root / "state.json", {"schema": SCHEMA, "stages": {}, "history": []})
    for view in p["canvases"]:
        (root / view).mkdir()


@dataclass
class Stage:
    deps: list
    files: list
    config: object


def graph(p, s):
    """Only data used by this stage belongs in its fingerprint."""
    stages = {}

    def add(stage, deps, files, *settings):
        stages[stage] = Stage(deps.split(), files.split(), settings)

    add(
        "roughcut",
        "",
        "底片.mp4",
        p["source"],
        p["fps"],
        p["target_seconds"],
        p["editing_mode"],
        p["audio_track"],
    )
    if p["goal"] == "roughcut":
        return stages
    if p["goal"] in ("compose", "review"):
        add(
            "audio",
            "roughcut",
            "人声.wav",
            {k: v for k, v in s["audio"].items() if k != "mix"},
        )
    add("timeline", "roughcut", "正文.json", p["language"])
    add("subtitle", "timeline", "字幕.srt", s["subtitle"])
    if p["goal"] == "subtitle":
        return stages
    add(
        "storyboard",
        "timeline",
        "任务.json 任务.lock 分镜.json",
        p["visual_mode"],
        p["platforms"],
        {
            k: v
            for k, v in s["broll"].items()
            if k not in ("sound", "notes", "presenter_size")
        },
        bool(any(is_semantic(s, view) for view in p["canvases"])),
    )
    if p["goal"] == "storyboard":
        return stages
    for view in p["canvases"]:
        prefix = view + "/"
        dependency = "storyboard" if is_semantic(s, view) else "timeline"
        add(
            "layout:" + view,
            dependency,
            prefix + "版式.json",
            p["profile"],
            s["layouts"].get(view),
            s["broll"].get("presenter_size") if is_semantic(s, view) else None,
        )
        add(
            "progress:" + view,
            "layout:" + view,
            prefix + "进度条.mov " + prefix + "进度条.json",
            s["progress"],
        )
    add("approval", "storyboard", "确认.json", p["id"])
    add("broll", "approval", "")
    from head_delivery import visual_only

    zoom = visual_only(s["head"])
    if s["head"] is not None:
        add("head", "timeline", "片头.json", s["head"])
    add(
        "mix",
        "audio" + (" head" if "head" in stages and not zoom else ""),
        "混音.wav",
        s["audio"].get("mix"),
        s["broll"].get("sound"),
    )
    for view in p["canvases"]:
        prefix = view + "/"
        movie = "compose:" + view
        add(
            movie,
            "progress:" + view + " mix subtitle broll" + (" head" if zoom else ""),
            prefix + "审看.mp4 " + prefix + "实际.json",
        )
        if p["goal"] == "review":
            add(
                "review:" + view,
                movie,
                prefix + "静止.json " + prefix + "核对.json " + prefix + "验收.md",
            )
    return stages
