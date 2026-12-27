"""Import a verified single-source dialogue trial into a new project without review credits."""

from fractions import Fraction
from pathlib import Path
import re
import shutil
from types import SimpleNamespace
import tempfile
import subprocess
import sys

from check_plan import require
from project_source import rebind, sha256
from subtitle_delivery import check_subtitle
from workflow_checks import inspect
from workflow_project import initialize, load, save
from workflow_state import Workflow

FILES = {
    "project.json",
    "style.json",
    "versions.lock",
    "正文.json",
    "底片.mp4",
    "人声.wav",
    "字幕.srt",
    "备查/听审.mp4",
    "备查/原字幕.srt",
    "备查/逐句对照.json",
    "备查/对源.json",
    "备查/试听记录.json",
    "备查/粗剪请求.json",
}
RECEIPT = "口播导入.json"


def windows(clock):
    fps = Fraction(str(clock["fps"]))
    cap = clock["frames"]
    return [
        [max(0, n - round(fps)), min(cap, n + round(fps))]
        for n in [q["body_frames"][0] for q in clock["edits"]] + [cap]
    ]


def verify_voice(voice, source, explicit):
    saved = voice / "试听记录.json"
    bound = sha256(saved)
    record = load(saved)
    pin = record["lock"]
    require(
        (pin.get("commit") is None or re.fullmatch("[a-f0-9]{40}", pin["commit"]))
        and re.fullmatch("[a-f0-9]{64}", pin["content"]),
        "录音工程锁不明",
    )
    require(
        not record["approval"]
        and not record["golden"]
        and record["status"] == "awaiting_listen",
        "仅导入待听审原稿",
    )
    from resume import choose

    engine, mode = choose(pin, explicit)
    cli = engine / "scripts/dialogue_trial.py"
    require(cli.is_file(), "旧版没有对应的口播核对入口")
    r = subprocess.run(
        [sys.executable, "-B", cli, source, voice, "--verify"],
        cwd=engine,
        capture_output=True,
        text=True,
    )
    require(r.returncode == 0, "原版本核对失败 " + r.stderr[-400:])
    require(
        bound == sha256(saved) and sha256(source) == record["source"],
        "核对期间原片或试听记录变化",
    )
    return record, bound, mode


def draft(dest, voice, source, subtitle, record, bound, mode, args):
    raw = load(voice / "roughcut.json")
    logical = Path(raw["source"])
    require(logical.is_absolute(), "旧试验没有原片定位记录")
    initialize(
        dest,
        SimpleNamespace(
            source=source,
            fps=raw["fps"],
            name=record["case"],
            canvas=args.canvas,
            goal=args.goal,
            profile="preview",
            editing_mode="standard",
            visual_mode=args.visual_mode,
            style=None,
        ),
    )
    p = load(dest / "project.json")
    require(p["source_sha256"] == record["source"], "换版原片须单独重审")
    p["source"] = str(logical)
    p["audio_track"] = raw["audio_track"]
    save(dest / "project.json", p)
    style = load(dest / "style.json")
    style["subtitle"] = record["terms"]
    save(dest / "style.json", style)
    flow = Workflow(dest)
    if source != logical:
        rebind(flow, source, record["source"])
    (dest / "备查").mkdir()

    def copy(src, name, expected):
        require(
            src.resolve(strict=True).is_relative_to(voice),
            "试剪文件不在原运行内 " + name,
        )
        path = dest / name
        shutil.copyfile(src, path)
        require(sha256(path) == expected, "口播文件变化 " + name)

    for file, name in [
        ("正文.json", "正文.json"),
        ("字幕.srt", "备查/原字幕.srt"),
        ("听审.mp4", "备查/听审.mp4"),
        ("逐句对照.json", "备查/逐句对照.json"),
        ("对源.json", "备查/对源.json"),
        ("roughcut.json", "备查/粗剪请求.json"),
    ]:
        copy(voice / file, name, record["files"][file])
    copy(voice / "试听记录.json", "备查/试听记录.json", bound)
    for key, name in [("roughcut", "底片.mp4"), ("voice", "人声.wav")]:
        run = record["runs"][key]
        require(re.fullmatch(r"run-\d{8}T\d{6}-[a-f0-9]{8}", run), "试剪编号不明")
        folder = voice / "runs" / run
        path = "output/" + name
        copy(folder / path, name, load(folder / "run.json")["artifacts"][path])
    before = sha256(subtitle)
    shutil.copyfile(subtitle, dest / "字幕.srt")
    require(
        sha256(dest / "字幕.srt") == before == sha256(subtitle), "所选显示字幕正在变更"
    )
    require(
        not flow.records
        and not flow.state["history"]
        and flow.status()["next"] == ["roughcut"],
        "试剪须从粗剪开始逐项复核",
    )
    data = dict(
        schema=1,
        project=p["id"],
        origin=record["lock"],
        module=flow.pin,
        match=mode,
        case=record["case"],
        source=record["source"],
        runs=record["runs"],
        files={name: sha256(dest / name) for name in sorted(FILES)},
        approval=False,
        golden=False,
        registered=[],
    )
    save(dest / RECEIPT, data)
    return flow


def dialogue_status(flow):
    from audit_source import audit
    from dialogue_trial import video_packets

    root = flow.root
    doc = load(root / RECEIPT)
    require(
        doc["schema"] == 1
        and doc["project"] == flow.project["id"]
        and doc["module"] == flow.pin
        and doc["approval"] is False
        and doc["golden"] is False
        and doc["registered"] == [],
        "仅核对初次未登记的口播版本",
    )
    require(set(doc["files"]) == FILES, "口播资料不全")
    for name, key in doc["files"].items():
        path = (root / name).resolve(strict=True)
        require(
            path.is_relative_to(root) and flow.digest(path) == key,
            "已偏离导入版本，请改用 status 核对 " + name,
        )
    record = load(root / "备查/试听记录.json")
    req = load(root / "备查/粗剪请求.json")
    clock = load(root / "正文.json")
    source = flow.source()
    require(
        record["lock"] == doc["origin"]
        and record["case"] == doc["case"]
        and record["runs"] == doc["runs"]
        and record["terms"] == flow.style["subtitle"]
        and record["approval"] is False
        and record["golden"] is False
        and record["status"] == "awaiting_listen"
        and record["source"] == doc["source"] == flow.digest(source),
        "旧试剪来源、规则、运行或授权变化",
    )
    require(
        record["files"]["正文.json"] == doc["files"]["正文.json"]
        and record["files"]["字幕.srt"] == doc["files"]["备查/原字幕.srt"]
        and req["audio_track"] == flow.project["audio_track"]
        and req["source"] == flow.project["source"]
        and record["listen"] == windows(clock),
        "原文、音轨或检查点变化",
    )
    for stage in ("roughcut", "audio", "timeline", "subtitle"):
        inspect(root, stage, flow.project, flow.style, flow.digest)
    required = check_subtitle(root, clock, record["terms"])
    require(required["status"] == "awaiting_review", "须先补词组时间")
    require(
        video_packets(root / "底片.mp4") == video_packets(root / "备查/听审.mp4"),
        "试听副本改变了底片画面",
    )
    new = audit(req | {"source": str(source)}, root / "底片.mp4")
    old = load(root / "备查/对源.json")
    require(
        new["status"] == "measured"
        and all(new[k] == old[k] for k in ("source", "body", "frames"))
        and len(new["cuts"]) == len(clock["edits"]),
        "新环境的音画对源不符，保留旧版并另查",
    )
    return dict(
        scope="仅技术复查，待听审",
        case=record["case"],
        project=flow.project["id"],
        source=doc["source"],
        from_version=doc["origin"],
        current=flow.pin,
        runs=doc["runs"],
        files=doc["files"],
        approval=False,
        golden=False,
        original_srt=doc["files"]["备查/原字幕.srt"],
        selected_srt=doc["files"]["字幕.srt"],
        subtitle=required,
        frames=clock["frames"],
        listen=windows(clock),
        checks=new["cuts"],
        next=flow.status()["next"],
        registered=list(flow.records),
    )


def stage(target, args):
    require(not target.is_symlink(), "目标不能是链接")
    target = target.resolve()
    voice = args.voice.resolve(strict=True)
    source = args.source.resolve(strict=True)
    subtitle = (args.srt or voice / "字幕.srt").resolve(strict=True)
    require(
        not target.exists() and not target.is_relative_to(voice), "请在试剪外另建新工程"
    )
    origin, bound, match = verify_voice(voice, source, args.engine)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        dest = Path(tmp) / "copy"
        flow = draft(dest, voice, source, subtitle, origin, bound, match, args)
        result = dialogue_status(flow)
        require(
            sha256(voice / "试听记录.json") == bound
            and not target.exists()
            and not target.is_symlink(),
            "试剪或目标发生变化，未完成导入",
        )
        dest.rename(target)
    return result


def listen_targets(root, project, source):
    """Show only current cuts. Never offer an earlier playback copy for an edited clock."""
    path = root / RECEIPT
    if not path.is_file():
        return None
    doc = load(path)
    require(
        doc["project"] == project["id"]
        and doc["approval"] is False
        and doc["registered"] == [],
        "口播复听清单与工程不符",
    )
    if source["status"] != "verified" or source["sha256"] != doc["source"]:
        return dict(status="stale", reason="先找回原片", points=[])
    for name in (
        "正文.json",
        "底片.mp4",
        "人声.wav",
        "备查/听审.mp4",
        "备查/试听记录.json",
    ):
        f = (root / name).resolve()
        if (
            not f.is_relative_to(root)
            or not f.is_file()
            or sha256(f) != doc["files"][name]
        ):
            return dict(
                status="stale",
                reason="旧试听与当前文件不符，请重建复听点 " + name,
                points=[],
            )
    clock = load(root / "正文.json")
    f = Fraction(str(clock["fps"]))
    edits = clock["edits"]
    bounds = [r["body_frames"][0] for r in edits] + [clock["frames"]]
    points = []
    reference = load(root / "备查/试听记录.json")
    need_windows = windows(clock)
    require(
        reference["listen"] == need_windows and reference["source"] == source["sha256"],
        "剪口与试听记录不符",
    )
    for i, (tick, (a, b)) in enumerate(zip(bounds, need_windows, strict=True)):
        text = "".join(
            w
            for start, end, w in clock["words"]
            if start < float(b / f) and end > float(a / f)
        )
        points.append(
            dict(
                frame=tick,
                seconds=round(float(tick / f), 3),
                listen_frames=[a, b],
                listen_seconds=[round(float(a / f), 3), round(float(b / f), 3)],
                kind="开头" if not i else ("结尾" if i == len(edits) else "剪口"),
                out_source=edits[i - 1]["out"] if i else None,
                in_source=edits[i]["in"] if i < len(edits) else None,
                text=text,
            )
        )
    return dict(
        status="listen",
        media=str(root / "备查/听审.mp4"),
        basis=clock.get("timing_basis"),
        points=points,
    )
