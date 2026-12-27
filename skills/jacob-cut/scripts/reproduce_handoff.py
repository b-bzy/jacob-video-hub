"""Offline end-to-end rehearsal for the held-out, unapproved 376-frame example."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from check_plan import require
from compose_candidate import compose
from manuscript import check_sheet, word_focus
from shadow import launch, sha
from workflow_dependencies import BASE, lock
from workflow_project import load, save


def timing(case, shot, events, sub, chapters, layout):
    """Regression expectations for this shot only. Anchors are manually selected."""
    rule = case["timing"]
    held = shot["title_frames"] - events["keys"][-1]
    require(held >= rule["min_title_hold"], f"标题完整可读窗口过短 {held} 帧")
    fps = int(shot["fps"])
    require(events["paper"] == [s["span"] for s in shot["strokes"]], "笔路时窗变化")
    cues = sub["cues"][2:]
    require(len(cues) == len(shot["beats"]) == len(rule["anchors"]), "动作数量变化")
    summary = {}
    for cue, beat, anchor in zip(cues, shot["beats"], rule["anchors"]):
        frame = round(cue["start"] * fps)
        action = anchor["action"]
        require(
            beat["word"] == cue["text"] and beat["frame"] == frame == beat["spoken"],
            f"{action} 偏离句级字幕 @{frame}",
        )
        stroke = shot["strokes"][anchor["stroke"]]
        start, end = stroke["span"]
        require(
            stroke["points"][0] == anchor["from"]
            and frame <= start < end <= min(anchor["end_by"], round(cue["end"] * fps)),
            f"{action} 关键笔未在本句内按时画出 @{frame}",
        )
        summary[action] = {"cue": frame, "start": start, "end": end}
    require(
        [round(c["start"] * fps) for c in chapters["chapters"]]
        == [0, summary["首个滑块"]["cue"], summary["售前"]["cue"]]
        and layout["handoff_frame"] == summary["售前"]["cue"],
        "章节或岗位交接与动作不同步",
    )
    return {"title_hold": held, "actions": summary}


def focus_test(view, frame):
    """Read the encoded frame on each side of the handoff, looking for the actual teal stroke."""
    from io import BytesIO

    from PIL import Image

    boxes = load(view / "局部.json")["focus"]
    require(len(boxes) == 2, "交接区域丢失")
    results = {}
    for at in (frame - 1, frame):
        raw = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                view / "审看.mp4",
                "-vf",
                f"select=eq(n\\,{at})",
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-c:v",
                "png",
                "-",
            ]
        )
        rgb = Image.open(BytesIO(raw)).convert("RGB")
        active = []
        for idx, (x, y, w, h) in enumerate(boxes):
            pixels = [rgb.getpixel((i, y + 3)) for i in range(x + 10, x + w - 10, 4)]
            if (
                sum(g - r > 60 and b - r > 60 for r, g, b in pixels)
                > len(pixels) * 0.85
            ):
                active.append(idx + 1)
        require(
            active == ([1] if at < frame else [2]), f"{view.name} 角色高亮异常 @{at}"
        )
        results[str(at)] = active[0]
    return results


def trial_identity(case, runs):
    """The initial S08 export must be usable without a sound-only repair."""
    require(case.get("approval") == "reference-only", "本试剪只接收参考镜头")
    require(
        set(runs) == {"layout", "story", "subtitle", "broll", "mix"}, "S08 运行链不完整"
    )
    return {
        "schema": 1,
        "reference_only": True,
        "approval": False,
        "golden": False,
        "source": case["master_sha256"],
        "font": case["font_sha256"],
        "runs": {k: p.name for k, p in runs.items()},
        "lock": lock(),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("master", "font", "layout", "output"):
        p.add_argument(arg, type=Path)
    p.add_argument(
        "--word-focus", action="store_true", help="S08 按分段复听估计的售前词首切高亮"
    )
    p.add_argument("--variant", choices=["a", "b"], default="b")
    p.add_argument("--manuscript", nargs=2, type=Path, metavar=("SHOT_TABLE", "SRT"))
    p.add_argument("--profile", choices=["preview", "master"], default="preview")
    a = p.parse_args()
    cases = BASE / "examples/handoff"
    case = load(cases / "case.json")
    require(
        sha(a.master) == case["master_sha256"], "非本版横屏正文，不得套用裁窗和字幕"
    )
    require(sha(a.font) == case["font_sha256"], "缺同版字体")
    root = a.output.resolve()
    root.mkdir(parents=True, exist_ok=False)

    recipe = load(cases / "manuscript.json") if a.manuscript else None
    subs = load(cases / "sub.json")
    chapters = load(cases / "chapters.json")
    require(not a.word_focus or recipe, "对词须绑定原稿")
    if recipe:
        require(a.variant == "b", "双区稿需要右上角真人窗")
        checked = check_sheet(recipe, *a.manuscript, case, subs, chapters)
        if a.word_focus:
            mark = load(cases / "focus-word.json")
            frame = word_focus(mark, checked, recipe["shot"], case["master_sha256"])
            checked["anchor"] = mark
            recipe["timing"]["focus"] = frame
        checked["focus_frame"] = recipe["timing"]["focus"]
        save(root / "稿件核对.json", checked)

    def launch_one(module, name, x):
        req = root / (name + ".json")
        save(req, x)
        r = launch(module, req, root / "candidate")
        require(r["status"] != "blocked", module + " 阻断，检查运行目录")
        return root / "candidate/runs" / r["run"]

    src = root / "speech.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(case["start"] / 30),
            "-i",
            a.master,
            "-t",
            str(case["frames"] / 30),
            "-vf",
            "crop=1900:1596:0:156" if recipe else "crop=1900:1596:0:156,scale=950:798",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-c:a",
            "aac",
            src,
        ],
        check=True,
    )
    runs = {}
    layout = load(cases / "focus.json")
    known = load(cases / "layout-lock.json")
    code = sha(a.layout / "scripts" / "jacob_layout.py")
    require(code in known.values(), "未验证的 Jacob-layout 脚本")
    layout.update(
        script_sha256=code,
        layout_commit=next(k for k, v in known.items() if v == code),
        directory=str(a.layout.resolve()),
        variants={"vertical": a.variant, "xiaohongshu": a.variant},
    )
    layout["profile"] = a.profile
    if recipe:
        layout["handoff_frame"] = checked["focus_frame"]
        if a.word_focus:
            layout["word_anchor"] = checked["anchor"]
        layout["manuscript"] = {
            k: recipe[k] for k in ("roles", "heading", "opening", "closing", "timing")
        }
        # Keep the full-size camera embedded in the original 4K master.
        layout["source_size"] = [2 * n for n in layout["source_size"]]
        layout["crops"] = {"face": [2 * n for n in layout["crops"]["face"]]}
    runs["layout"] = launch_one("layout", "layout", layout)
    x = recipe["shot"] if recipe else load(cases / "shot.json")
    story = load(cases / "story.json") | {"shot": x}
    dialogue = src
    if recipe:
        story.update(question=checked["question"], actions=recipe["actions"])
        dialogue = root / "线稿对应原声.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                src,
                "-af",
                f"atrim=start_sample={x['start'] * 1600}:end_sample={(x['start'] + x['frames']) * 1600},asetpts=PTS-STARTPTS",
                dialogue,
            ],
            check=True,
        )
    if a.profile == "master":
        scale = 4 if recipe else 2
        x["size"] = [n * scale for n in x["size"]]
        for stroke in x["strokes"]:
            stroke["points"] = [[scale * u, scale * v] for u, v in stroke["points"]]
    save(root / "shot.json", x)
    runs["story"] = launch_one("storyboard", "story", story)
    runs["subtitle"] = launch_one("subtitle", "sub", load(cases / "sub.json"))
    save(root / "chapters.json", load(cases / "chapters.json"))
    tool = BASE / "modules/jacob-broll/scripts/run.py"
    picks = json.loads(
        subprocess.check_output([sys.executable, tool, "select", root / "shot.json"])
    )
    require(not picks, "案例索引改变，应重新评估场景匹配")
    result = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                tool,
                "run",
                root / "shot.json",
                root / "broll",
                "--font",
                a.font,
                "--dialogue",
                dialogue,
            ]
        )
    )
    runs["broll"] = root / "broll/runs" / result["run"]
    if recipe:
        ev = load(runs["broll"] / "events.json")
        require(
            not ev["keys"]
            and ev["paper"][0][0] == 0
            and ev["paper"][-1][1] <= x["frames"],
            "笔路或按键超出线稿范围",
        )
        measured = checked
    else:
        x = load(cases / "shot.json")
        measured = timing(
            case,
            x,
            load(runs["broll"] / "events.json"),
            load(cases / "sub.json"),
            load(root / "chapters.json"),
            layout,
        )
    save(root / "timing.json", measured)
    events = [
        {"file": str(runs["broll"] / file), "start": x["start"], "gain_db": -3}
        for file in ("keys.wav", "paper.wav")
    ]
    runs["mix"] = launch_one(
        "audio",
        "mix",
        {
            "schema": 1,
            "fps": x["fps"],
            "mode": "mix",
            "source": str(src),
            "track": 0,
            "frames": case["frames"],
            "events": events,
        },
    )
    save(root / "runs.json", {k: str(v) for k, v in runs.items()})
    from audit_effects import inspect as inspect_mix

    sound_report = inspect_mix(root)
    save(root / "音效对话.json", sound_report)
    require(
        not sound_report["fx_over_voice"],
        "音效超过人声的短窗需要退回复听，见音效对话记录",
    )
    compose(root, root / a.profile, a.font.resolve())
    if recipe:
        from audit_board import audit

        audit(root, a.profile)
    report = load(root / a.profile / "report.json")
    require(all(r["frames"] == case["frames"] for r in report.values()), "帧数变化")
    if a.variant == "b":
        measured["focus"] = {
            view: focus_test(root / a.profile / view, layout["handoff_frame"])
            for view in ("vertical", "xiaohongshu")
        }
    save(
        root / "test.json",
        {
            "case": {k: v for k, v in case.items() if k != "timing"}
            if recipe
            else case,
            "profile": a.profile,
            "variant": a.variant,
            **trial_identity(case, runs),
            "results": report,
            "timing": measured,
            "limits": [
                "原横版为已混合音轨",
                "仅对售前词首做了分段复听" if a.word_focus else "按句级字幕定位",
                "需手机复核",
            ],
        },
    )


if __name__ == "__main__":
    main()
