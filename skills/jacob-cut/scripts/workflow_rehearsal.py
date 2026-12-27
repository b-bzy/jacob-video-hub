"""Create an unapproved work-in-progress from an independently checked single-shot trial."""

import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from check_plan import require, verify
from progress_delivery import frame_points
from rehearsal_evidence import VIEWS
from rehearsal_inputs import read_inputs
from shadow import sha
from workflow_checks import inspect
from workflow_dependencies import BASE, fingerprint, timeline_slice
from workflow_pilot import check_shot, module, preview
from workflow_project import initialize, load, save
from workflow_state import Workflow


def stream_ids(path):
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c",
            "copy",
            "-f",
            "streamhash",
            "-hash",
            "sha256",
            "-",
        ],
        text=True,
    )
    values = data.strip().splitlines()
    require(len(values) == 2, "单镜预览缺画面或声音")
    return values


def bitrate_difference(old, new):
    """Accept only changes to the average bitrate in an ISO BMFF btrt box."""
    require(len(old) == len(new), "预览封装长度改变，需人工复查")
    changes = []
    pos = 0
    while True:
        start = old.find(b"\x00\x00\x00\x14btrt", pos)
        if start < 0:
            break
        pos = start + 20
        value = pos - 4
        if old[value:pos] != new[value:pos]:
            changes.append(
                {
                    "offset": value,
                    "old": int.from_bytes(old[value:pos], "big"),
                    "new": int.from_bytes(new[value:pos], "big"),
                }
            )
    allowed = {
        i for event in changes for i in range(event["offset"], event["offset"] + 4)
    }
    different = [i for i, (a, b) in enumerate(zip(old, new)) if a != b]
    require(set(different) <= allowed, "预览差异超出平均码率字段，需另查封装")
    return {"bytes_changed": len(different), "btrt": changes}


def packet_proof(before, after):
    def records(path):
        return subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_packets",
                "-show_data_hash",
                "sha256",
                "-of",
                "json",
                path,
            ]
        )

    import hashlib
    import json

    packets = records(before)
    require(packets == records(after), "预览音视频包或时间戳不同")
    count = len(json.loads(packets)["packets"])
    require(count > 0, "预览缺音视频包")
    return dict(
        count=count,
        sha256=hashlib.sha256(packets).hexdigest(),
        **bitrate_difference(before.read_bytes(), after.read_bytes()),
    )


def compare_pilot(before, after):
    previous, record = (load(p / "run.json") for p in [before, after])
    require(
        previous["input"] == record["input"]
        and previous["objects"] == record["objects"]
        and previous["keyframes"] == record["keyframes"],
        "单镜输入、资源或关键帧与试剪不一致",
    )
    a, b = previous["outputs"], record["outputs"]
    require(a.keys() == b.keys(), "单镜输出清单不同")
    changed = sorted(k for k in a if a[k] != b[k])
    require(
        set(changed) <= {"preview.mp4", "events.json"},
        "单镜画面、纸声或键音变化 " + str(changed),
    )
    events = [load(p / "events.json") for p in (before, after)]
    for event, source in zip(events, [a, b]):
        require(
            event.pop("artifacts")
            == {k: v for k, v in source.items() if k != "events.json"},
            "事件所指的输出缺失或不同",
        )
    require(events[0] == events[1], "单镜纸声、笔路或键音事件变化")
    streams = stream_ids(before / "preview.mp4")
    require(streams == stream_ids(after / "preview.mp4"), "单镜预览的压缩音视频流变化")
    packets = packet_proof(before / "preview.mp4", after / "preview.mp4")
    return {
        "before": a,
        "after": b,
        "changed": changed,
        "streams": streams,
        "packets": packets,
        "old_module": previous["environment"]["module"],
        "new_module": record["environment"]["module"],
    }


def run_pilot(flow, trial, runs, font, row):
    runner = module()
    old = load(runs["broll"] / "run.json")
    dialogue = runner.resource(trial / "broll", old["objects"]["dialogue"])
    request = SimpleNamespace(
        input=runs["broll"] / "input.json", dialogue=dialogue, font=font
    )
    receipt = preview(flow, request)
    run = receipt.pop("run")
    receipt.pop("status")
    row["pilot"] = receipt
    folder = runner.folder_for(flow.root / "pilot", run)
    check_shot(row, load(folder / "run.json"), load(request.input), flow.project["fps"])
    return dict(
        run=run,
        record_sha256=sha(folder / "run.json"),
        **compare_pilot(runs["broll"], folder),
    )


def progress(flow, trial, runs, font, view, clock):
    profile = flow.project["profile"]
    fps = Fraction(flow.project["fps"])
    here = flow.root / view
    original = trial / profile / view
    shutil.copyfile(original / "版式.json", here / "版式.json")
    inspect(flow.root, "layout:" + view, flow.project, flow.style, flow.digest)
    path = here / "进度条.mov"
    size = load(runs["layout"] / "request.json")["source_size"]
    cmd = [
        sys.executable,
        BASE / "scripts/progress_bar.py",
        flow.root / "正文.json",
        "--aroll",
        "x".join(map(str, size)),
        "--profile",
        profile,
        "--canvas",
        view,
        "--font",
        font,
        "--output",
        path,
        "--fps",
        str(fps),
        "--duration",
        str(float(clock["frames"] / fps)),
    ]
    if view != "horizontal":
        cmd.extend(
            [
                "--large-labels",
                "--layout-json",
                runs["layout"] / view / "layout.preview.json",
            ]
        )
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    require(proc.returncode == 0, "进度轨重放失败 " + view + " " + proc.stderr[-400:])
    bar = load(path.with_suffix(".json"))
    old = load(original / "进度条.json")
    require(
        {k: bar[k] for k in old} == old, "章节、字幕位置或人物动作与试剪不符 " + view
    )
    inspect(flow.root, "progress:" + view, flow.project, flow.style, flow.digest)
    first, second = sha(original / "进度条.mov"), sha(path)
    require(first == second, "进度轨文件与试剪字节不同，请另查环境与画面 " + view)
    return {
        "before": first,
        "after": second,
        "frames_checked": frame_points(clock),
        "style": bar["style"],
    }


def prepare(dest, name, trial, proof, source, font):
    runs, clock, brief, row, sketches, receipt = read_inputs(trial, proof, source, font)
    initialize(
        dest,
        SimpleNamespace(
            source=source,
            fps=str(clock["fps"]),
            canvas=list(VIEWS),
            name=name,
            profile=receipt["profile"],
            goal="review",
            editing_mode="standard",
            visual_mode="board_rebuild",
            style=None,
        ),
    )
    from subtitle_delivery import guards

    style = load(dest / "style.json")
    style["subtitle"] = guards(runs)
    save(dest / "style.json", style)
    save(dest / "正文.json", clock)
    shutil.copyfile(trial / "speech.mp4", dest / "底片.mp4")
    shutil.copyfile(runs["subtitle"] / "output/字幕.srt", dest / "字幕.srt")
    flow = Workflow(dest)
    checks = ["roughcut", "timeline", "subtitle"]
    if receipt["isolated_voice"]:
        shutil.copyfile(runs["voice"] / "output/人声.wav", dest / "人声.wav")
        checks.append("audio")
    for stage in checks:
        inspect(dest, stage, flow.project, flow.style, flow.digest)
    (dest / "assets").mkdir()
    for sketch in sketches:
        shutil.copyfile(proof / sketch, dest / sketch)
    pilot = run_pilot(flow, trial, runs, font, row)
    brief["timeline"] = {
        "file": "正文.json",
        "scope": "speech-v1",
        "sha256": fingerprint(timeline_slice(clock)),
    }
    save(dest / "任务.json", brief)
    save(dest / "分镜.json", [row])
    version = verify(dest / "任务.json", dest / "分镜.json")[2]
    bars = {v: progress(flow, trial, runs, font, v, clock) for v in VIEWS}
    require(len({b["style"] for b in bars.values()}) == 1, "三版进度人物不同")
    require(
        not flow.records
        and flow.status()["next"] == ["roughcut"]
        and not any(
            (dest / f).exists()
            for f in ["任务.lock", "确认.json", row["asset"], *row["sounds"]]
        )
        and not any((dest / v / "审看.mp4").exists() for v in VIEWS),
        "试剪只能准备待核文件",
    )
    hashes = {
        str(p.relative_to(dest)): sha(p)
        for p in dest.rglob("*")
        if p.is_file() and p.relative_to(dest).parts[0] not in ("pilot", "state.json")
    }
    save(
        dest / "试剪导入.json",
        dict(
            **receipt,
            approval=False,
            registered=[],
            project=flow.project["id"],
            checks=checks,
            draft_version=version,
            pilot=pilot,
            progress=bars,
            files=hashes,
        ),
    )


def stage_trial(root, args):
    require(not root.is_symlink(), "试剪目录不能是链接")
    root = root.resolve()
    trial, proof, source, font = [
        p.resolve(strict=True)
        for p in (args.render, args.proof, args.source, args.font)
    ]
    require(
        not root.exists()
        and not root.is_symlink()
        and not any(root.is_relative_to(p) for p in (trial, proof)),
        "请另选试剪和复核目录外的全新工程",
    )
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        shadow = Path(tmp) / "project"
        prepare(shadow, root.name, trial, proof, source, font)
        status = trial_status(Workflow(shadow))
        require(not root.exists(), "工程目标已存在")
        shadow.rename(root)
    return status


def saved_pilot(store, receipt):
    runner = module()
    pilot = receipt["pilot"]
    folder = runner.folder_for(store, pilot["run"])
    require(sha(folder / "run.json") == pilot["record_sha256"], "单镜记录与导入时不同")
    record = runner.history(store, pilot["run"])
    require(
        record["outputs"] == pilot["after"] and record["confirmation"] is None,
        "导入单镜输出变化或带入确认",
    )
    return folder, record


def copy_pilot(original, flow):
    """Bring back just the imported run, without inheriting any other run or activation."""
    receipt = load(flow.root / "试剪导入.json")
    require(
        receipt["project"] == flow.project["id"] and receipt["approval"] is False,
        "不是本期未批准的试剪记录",
    )
    store = original / "pilot"
    folder, record = saved_pilot(store, receipt)
    out = flow.root / "pilot"
    require(not out.exists(), "禁止覆盖其他试点")
    target = out / "runs" / folder.name
    target.mkdir(parents=True)
    for name in ["input.json", "run.json", *record["outputs"]]:
        shutil.copyfile(folder / name, target / name)
    (out / "objects").mkdir()
    for key in set(record["objects"].values()) | set(
        record["environment"]["files"].values()
    ):
        shutil.copyfile(module().resource(store, key), out / "objects" / key)
        module().resource(out, key)
    saved_pilot(out, receipt)


def trial_status(flow):
    root = flow.root
    doc = load(root / "试剪导入.json")
    require(
        doc["project"] == flow.project["id"]
        and doc["approval"] is False
        and doc["registered"] == [],
        "导入记录不是该工程的未登记试剪",
    )
    require(flow.digest(flow.source()) == doc["source"], "原片有变化")
    for name, key in doc["files"].items():
        path = (root / name).resolve()
        require(
            path.is_relative_to(root) and flow.digest(path) == key,
            "相对导入版本变化 " + name,
        )
    require(
        (root / "pilot").is_dir(),
        "未恢复试剪单镜，需原工程及 restore --include-trial-pilot",
    )
    folder, record = saved_pilot(root / "pilot", doc)
    spec, rows, version, _ = verify(root / "任务.json", root / "分镜.json")
    require(version == doc["draft_version"] and len(rows) == 1, "导入的草稿已变动")
    check_shot(
        rows[0],
        record,
        load(folder / "input.json"),
        flow.project["fps"],
        spec["segments"][0]["anchors"],
    )
    for view in VIEWS:
        bar = load(root / view / "进度条.json")
        require(flow.digest(Path(bar["font"])) == bar["font_sha256"], "进度轨字体变化")
    return {
        "project": flow.project["name"],
        "profile": doc["profile"],
        "trial_version": doc["trial_version"],
        "draft_version": version,
        "source": doc["source"],
        "trial_approval": False,
        "timing": doc["timing_basis"],
        "isolated_voice": doc["isolated_voice"],
        "run": record["id"],
        "files": len(doc["files"]),
        "profile_views": list(VIEWS),
        "streams_match": True,
        "container_changes": doc["pilot"]["changed"],
        "registered": list(flow.records),
        "next": flow.status()["next"],
    }
