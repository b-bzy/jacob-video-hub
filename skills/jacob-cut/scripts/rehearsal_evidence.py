"""Build new read-only review evidence for a rehearsal. Never issue approval or modify workflow state."""

import argparse
import contextlib
from fractions import Fraction
from io import StringIO
from pathlib import Path
import shutil
import subprocess

from audit_board import inspect
from audit_coverage import media_info, audit
from check_plan import require, verify
from review_inputs import check_timeline, task_version
from shadow import sha
from workflow_dependencies import BASE, fingerprint
from workflow_project import load, save

VIEWS = ("horizontal", "vertical", "xiaohongshu")


def restore_runs(root):
    result = {}
    for k, value in load(root / "runs.json").items():
        # Run IDs remain meaningful when the whole trial has been moved.
        d = (
            root
            / ("broll" if k == "broll" else "candidate")
            / "runs"
            / Path(value).name
        )
        rec = load(d / "run.json")
        require(rec["status"] not in ("failed", "blocked"), "未完成 " + k)
        for name, key in rec["outputs" if k == "broll" else "artifacts"].items():
            path = (d / name).resolve()
            require(
                path.is_relative_to(d.resolve()) and sha(path) == key,
                "运行中的资产已变化 " + k + " / " + name,
            )
        if k == "broll":
            require(
                rec["input"] == fingerprint(load(d / "input.json")), "单镜输入版本变化"
            )
        result[k] = d
    return result


def action_frames(events, shot):
    """Color-only cues are silent. Prove them from both the drawing and its event log."""
    words = {b["frame"]: b["word"] for b in shot["beats"] if b["spoken"] == b["frame"]}
    expected = []
    for i, stroke in enumerate(shot["strokes"], 1):
        if "fill_at" in stroke:
            t = stroke["fill_at"]
            require(t in words and stroke["span"][1] <= t < shot["frames"], "上色缺原话")
            expected.append(dict(stroke=i, frame=t, word=words[t], fill=stroke["fill"]))
    require(events.get("reveals", []) == expected, "上色时点或依据不匹配")
    return {a for a, _ in events["paper"]} | {r["frame"] for r in expected}


def extract(runs, folder, events, shot):
    # Collect an actual still for each authored beat. A stroke is visible through the next beat.
    inp = runs["broll"]
    assets = folder / "assets"
    assets.mkdir()
    for f in ("overlay.mov", "paper.wav", "keys.wav", "still.png"):
        shutil.copyfile(inp / f, assets / f)
        require(sha(assets / f) == sha(inp / f), "素材复制失败")
    anchors = [b["frame"] for b in shot["beats"]]
    points = []
    starts = action_frames(events, shot)
    for t, u in zip(anchors, anchors[1:] + [shot["frames"]]):
        require(t in starts, "拍点无落笔或上色 " + str(t))
        pts = max((b for a, b in events["paper"] if t <= a < u), default=t)
        points.append(min(pts, u - 1))
    expr = "+".join(f"eq(n\\,{k})" for k in points)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            inp / "preview.mp4",
            "-vf",
            f"select={expr},scale=768:-2",
            "-fps_mode",
            "passthrough",
            "-start_number",
            "1",
            assets / "beat-%02d.png",
        ],
        check=True,
    )
    return [f"assets/beat-{i:02d}.png" for i in range(1, len(points) + 1)]


def plan(root, dest, runs, checked):
    shot = load(runs["broll"] / "input.json")
    events = load(runs["broll"] / "events.json")
    require(shot == load(root / "shot.json"), "线稿请求改动未重做")
    require(
        events["paper"] == [s["span"] for s in shot["strokes"]], "纸声和笔路窗口不符"
    )
    fps = Fraction(shot["fps"])
    n = checked["cues"][-1][2]
    span = [0, float(n / fps)]
    chapters = load(root / "chapters.json")
    require(
        chapters["frames"] == n and Fraction(chapters["fps"]) == fps, "章节与词表不同版"
    )
    if "roughcut" in runs:
        rough = load(runs["roughcut"] / "output/result.json")
        require(
            rough["frames"] == n
            and rough["words"] == load(runs["subtitle"] / "request.json")["words"],
            "正文词表不符",
        )
        require(
            sha(root / "speech.mp4") == sha(runs["roughcut"] / "output/底片.mp4"),
            "底片变化",
        )
        words = rough["words"]
        edits = rough["edits"]
        source = checked["source_sha256"]
        require(
            source == load(runs["roughcut"] / "run.json")["sources"]["source"],
            "原始录屏身份不符",
        )
    else:
        words = [
            [float(a / fps), float(b / fps), text] for _, a, b, text in checked["cues"]
        ]
        edits = [
            dict(
                source="已混音横屏版",
                speed=1,
                reason="按同版镜头表取出整镜，不改句子和顺序",
                body_frames=[0, n],
                **{
                    "in": float(checked["source_frame"] / fps),
                    "out": float((checked["source_frame"] + n) / fps),
                },
            )
        ]
        source = load(root / "test.json")["case"]["master_sha256"]
    timeline = chapters | {
        "words": words,
        "edits": edits,
        "timing_basis": "原片听辨词组" if "roughcut" in runs else "原稿句级字幕",
    }
    save(dest / "正文.json", timeline)
    actual = load(runs["story"] / "output/result.json")
    task = actual["task"] | {"span": span}
    row = actual["row"] | {
        "asset": "assets/overlay.mov",
        "sounds": ["assets/keys.wav", "assets/paper.wav"],
    }
    op = next(o for o in row["options"] if o["type"] == "line_art")
    op["sketch"] = "assets/still.png"
    op["frames"] = extract(runs, dest, events, shot)
    brief = dict(
        source=source,
        window=span,
        edit_mode="board_rebuild",
        edit_reason="测试段用同期录屏和独立图解表达，固定真实人物窗",
        timeline=dict(file="正文.json", sha256=sha(dest / "正文.json")),
        segments=[task],
    )
    save(dest / "任务.json", brief)
    (dest / "任务.lock").write_text(task_version(brief) + "\n")
    save(dest / "分镜.json", [row])
    _, rows, version, metrics = verify(dest / "任务.json", dest / "分镜.json")
    save(
        dest / "待审版本.json",
        dict(
            version=version,
            scope="内部复验",
            approval=False,
            metrics=metrics,
            source=source,
            run_ids={k: p.name for k, p in runs.items()},
        ),
    )
    return brief, rows, shot, events, n, fps, version


def make(root, dest, profile):
    root = root.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    runs = restore_runs(root)
    from audit_effects import inspect as inspect_mix

    sound = inspect_mix(root)
    save(dest / "音效对话.json", sound)
    if (root / "音效对话.json").exists():
        require(sound == load(root / "音效对话.json"), "本次声音检查与原记录不一致")
    checked = load(root / "稿件核对.json")
    brief, rows, shot, events, n, fps, version = plan(root, dest, runs, checked)
    report = load(root / profile / "report.json")
    table = {}
    for name in VIEWS:
        view = root / profile / name
        d = dest / name
        d.mkdir()
        measured = inspect(
            view, checked["cues"], checked["illustration"], checked.get("focus_frame")
        )
        save(d / "主板与停留.json", measured)
        require(not measured["bad_frames"], "主板或字幕实测差异 " + name)
        movie = view / "审看.mp4"
        log = StringIO()
        with contextlib.redirect_stdout(log):
            duration, rate, file_id = media_info(movie, (fps, n), 0)
        require(
            report[name]["sha256"] == file_id == measured["movie"], "验收文件身份不一致"
        )
        review = load(
            view / "check/runs" / report[name]["review"] / "output/result.json"
        )
        require(
            review["sha256"] == file_id and review["status"] == "awaiting_review",
            "技术检查未通过",
        )
        if name != "horizontal":
            portrait = load(view / "人物窗实测.json")
            require(
                not portrait["bad_frames"] and portrait == report[name]["portrait"],
                "人物窗实测不一致",
            )
        start, stop = measured["measured_window"]
        require(
            [start, stop] == [shot["start"], shot["start"] + shot["frames"]],
            "图解与分镜帧不一致",
        )
        actions = action_frames(events, shot)
        times = []
        for beat in shot["beats"]:
            t = beat["frame"] + start
            require(
                beat["frame"] in actions and t in measured["motion_frames"],
                f"缺成片动作证据 @{t}",
            )
            times.append(float(t / fps))
        actual = [
            {
                "id": shot["shot"],
                "in": float(start / fps),
                "out": float(stop / fps),
                "kind": "line_art",
                "layout": "inset",
                "asset": rows[0]["asset"],
                "beat_times": times,
            }
        ]
        statics = [float(measured["longest_art_hold"]["length"] / fps)]
        require(
            measured["longest_board_hold"]["length"] < fps * 3, "正文主板静止超过上限"
        )
        save(d / "静止.json", statics)
        save(d / "实际.json", actual)
        check_timeline(brief, dest, actual)
        with contextlib.redirect_stdout(log):
            audit(actual, duration, statics, rows, fps)
        (d / "技术检查.log").write_text(log.getvalue())
        summary = dict(
            media=file_id,
            version=version,
            frames=n,
            measured=[start, stop],
            overlay_seconds=round((stop - start) / float(fps), 3),
            coverage=round((stop - start) / n, 5),
            lufs=review["lufs"],
            peak=review["true_peak_dbtp"],
            points=review["points"],
            max_hold=round(float(measured["longest_board_hold"]["length"] / fps), 3),
            max_art_hold=round(statics[0], 3),
            status="awaiting_review",
        )
        table[name] = summary
        evidence(root, d, runs, checked, summary, shot, profile)
    save(
        dest / "复验结果.json",
        dict(scope="试剪技术复验", approval=False, views=table, version=version),
    )
    print(
        dest.name,
        version[:12],
        [(v, r["coverage"], r["max_hold"]) for v, r in table.items()],
        flush=True,
    )


def evidence(root, d, runs, checked, summary, shot, profile):
    """The rehearsal ledger is separate from the formal acceptance file."""
    fields = []
    for line in (BASE / "references/08-checklist.md").read_text().splitlines():
        if line.startswith("## "):
            stage = line[3:5]
        if line.startswith("- [ ] "):
            fields.append(stage + " " + line[6:])
    require(len(fields) == 24, "核对模板有变，需重新映射")
    fx = load(d.parent / "音效对话.json")
    fx_note = f"轻声复听提示 {len(fx['caution'])} 窗，查音效对话记录。"
    raw = "roughcut" in runs
    data = load(root / "test.json")
    sub = load(runs["subtitle"] / "output/result.json")
    view = root / profile / d.name
    portrait = d.name != "horizontal"
    img = load(view / "版式.json")[d.name]
    observed = load(d / "主板与停留.json")
    a, b = observed["measured_window"]
    scope = "技术有据"
    manual = "待复核"
    omit = "按需未用"
    proof = [
        (manual, "本轮为指定片段试剪，未完成正式作品立项。查待审版本与配方。"),
        (scope, "核对输入摘要、同步来源与版本，画布 " + img["canvas"] + "。"),
        (
            scope if raw else manual,
            "正文.json 可查逐段位置与理由。"
            if raw
            else "来源为已定剪横屏的局部，底片含已有混音。",
        ),
        (manual, "需对照原片和删段，逐刀检查末字、动作与气口。技术比对不代替听审。"),
        (
            scope if raw and not data["silence_candidates"] else manual,
            "近静默候选 " + str(data.get("silence_candidates", "未核单独人声")),
        ),
        (
            scope if raw and data["pacing"]["target_met"] else manual,
            "按原话复测 " + str(data["pacing"]["per_10s"]) + " 字／10 秒。"
            if raw
            else "沿用已有横版时长。",
        ),
        (manual, "需记录独立试听或本人复听的文件身份、位置和判断。"),
        (scope, f"成片解码 {summary['lufs']} LUFS，{summary['peak']} dBTP。"),
        (
            manual,
            "词组时差最大 "
            + str(sub["max_error_ms"])
            + " 毫秒。逐句偏差查字幕运行记录，逐字复核待补。"
            if raw
            else "原稿句级字幕对齐，缺全镜逐词口型复核。",
        ),
        (manual, "保护词已做自动核对或与原稿比对。专名、数字与画面关系需独立实看。"),
        (manual, "章节由同一正文文件生成，核实亮起时点、人物动作与末帧。"),
        (
            manual,
            "任务与分镜版本 " + summary["version"][:16] + "。只锁任务，未经正式审稿。",
        ),
        (manual, "逐拍草图在 assets。核对场景适用性、事实及选择依据。"),
        (manual, "查看逐拍草图，复核主体层次、对象和视觉中心。"),
        (manual, "对照实际画幅检查手绘留白、边距、间隔和小元素。"),
        (manual, "坐标已记录。需核对证据可读性、锐度与原图细节。"),
        (
            manual,
            "解码检查 A 区、高亮和字幕，逐帧对照 B 人物与同步来源。"
            if portrait
            else "解码检查右板与台词，左侧原屏保留。",
        ),
        (omit, "本段未使用浮卡，另核原板重排与可读性。"),
        (
            omit if not shot["title"] else manual,
            "问题已在主板，单镜标题与键音关闭。"
            if not shot["title"]
            else "按键音另审。",
        ),
        (manual, fx_note + "已对照笔路、纸声事件和成片运动帧。需复听纸声及落位时点。"),
        (
            manual,
            "已有抽帧 "
            + str(len(summary["points"]))
            + " 个。成片主板逐帧比对，镜头含义待审。",
        ),
        (
            scope,
            f"该段仅一条独立线稿轨，实测 [{a},{b})，占 {summary['coverage']:.1%}。无全屏切走或批注。",
        ),
        (scope, f"锁定单一布局，排除固定层后主板最长停留 {summary['max_hold']} 秒。"),
        (
            manual,
            "待在目标设备的发布 App 内看首中尾、右侧操作栏及换章，保留机型和版本。",
        ),
    ]
    require(len(proof) == len(fields), "检查数量不一致")
    ledger = {
        "media": summary["media"],
        "version": summary["version"],
        "template": sha(BASE / "references/08-checklist.md"),
        "formal": False,
        "items": [
            dict(item=k, state=state, evidence=detail)
            for k, (state, detail) in zip(fields, proof)
        ],
    }
    save(d / "试剪核对.json", ledger)
    text = [
        f"# {d.name} · 试剪复核",
        "",
        "文件 " + summary["media"],
        "",
        "下表只记录本轮证据。未签收，不能作为正式验收文件。",
        "",
        "| 检查项 | 进度 | 实测或待补 |",
        "| --- | --- | --- |",
    ]
    text.extend(
        f"| {k} | {state} | {detail} |" for k, (state, detail) in zip(fields, proof)
    )
    (d / "试剪复核.md").write_text("\n".join(text) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--profile", choices=["preview", "master"], default="preview")
    a = parser.parse_args()
    make(a.root, a.out, a.profile)
