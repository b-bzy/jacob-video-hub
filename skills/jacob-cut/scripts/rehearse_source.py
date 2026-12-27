"""Turn one local raw recording and an authored selection into isolated three-format rehearsal files."""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from audit_board import audit as inspect_composite
from audit_source import audit as inspect_source
from check_plan import require
from compose_candidate import compose
from shadow import launch, sha
from workflow_dependencies import BASE, lock
from workflow_project import load, save


def assemble(case, body, profile):
    """Derive every local frame from the rough cut's one set of mapped words."""
    from speech_timing import align, illustration

    sub, chapters, clock, frame = align(case, body)
    fps, total = int(body["fps"]), body["frames"]
    layout = case["layout"]
    shot, proposal = illustration(case, body, clock, frame, layout["closing_at"], profile)
    begin, end = shot["start"], shot["start"] + shot["frames"]
    sequence = []
    changes = []
    for item in layout["sequence"]:
        step = dict(item)
        key = step.pop("word")
        step["at"] = frame(key) if key is not None else 0
        if not changes or changes[-1][1] != step["active"]:
            changes.append([step["at"], step["active"]])
        sequence.append(step)
    manuscript = dict(
        sequence=sequence,
        opening=layout["opening"],
        closing=layout["closing"],
        timing={"opening_line2": frame(layout["line2"]), "in": begin, "out": end},
    )
    checked = dict(
        id=shot["shot"],
        source_sha256=case["source_sha256"],
        scope=case["timing_evidence"],
        cues=[
            [i + 1, round(c["start"] * fps), round(c["end"] * fps), c["text"]]
            for i, c in enumerate(sub["cues"])
        ],
        focus_frame=changes,
        illustration=[begin, end],
        frames=total,
        coverage=round((end - begin) / total, 4),
    )
    return sub, chapters, shot, proposal, manuscript, checked


def rehearse(recipe, src, font, layout_root, output, profile="preview"):
    root = output.resolve()
    case = load(recipe)
    require(
        case["status"] == "reference-only" and case["schema"] == 1, "仅限本地参考试剪"
    )
    require(sha(src) == case["source_sha256"], "原片与试剪记录版本不符")
    locked = load(BASE / "examples/handoff/layout-lock.json")
    code = sha(layout_root / "scripts/jacob_layout.py")
    require(code in locked.values(), "核实 Layout 版本后再试剪")
    require(
        sha(font) == load(BASE / "examples/handoff/case.json")["font_sha256"],
        "字体版本不匹配",
    )
    root.mkdir(parents=True, exist_ok=False)
    save(root / "recipe.json", case)
    started = time.monotonic()
    runs = {}
    durations = {}

    def run(module, name, request):
        start = time.monotonic()
        path = root / (name + ".json")
        save(path, request)
        rec = launch(module, path, root / "candidate")
        runs[name] = root / "candidate" / "runs" / rec["run"]
        save(root / "runs.json", {k: str(v) for k, v in runs.items()})
        durations[name] = round(time.monotonic() - start, 3)
        res = load(
            runs[name]
            / ("result.json" if module in ("head", "layout") else "output/result.json")
        )
        require(
            rec["status"] != "blocked",
            f"{module} 退回 {res.get('issues', res.get('issue', '检查报告'))}",
        )
        return res

    x = case["roughcut"] | {"source": str(src.resolve())}
    x["cuts"] = [row | {"speed": case["speed"]} for row in x["cuts"]]
    body = run("roughcut", "roughcut", x)
    require(
        body["pacing"]["target_met"], "取整后语速未达标，请核对粗剪的 quantized_plan"
    )
    base = root / "speech.mp4"
    shutil.copyfile(runs["roughcut"] / "output/底片.mp4", base)
    stats = inspect_source(x, base)
    save(root / "对源.json", stats)
    require(stats["status"] == "measured", "原片对照出现疑点，退回粗剪")
    n = body["frames"]
    voice = run(
        "audio",
        "voice",
        dict(schema=1, mode="voice", source=str(base), track=0, fps="30", frames=n),
    )
    sub, chapters, shot, story, manuscript, checked = assemble(case, body, profile)
    save(root / "稿件核对.json", checked)
    save(root / "chapters.json", chapters)
    save(root / "shot.json", shot)
    subcheck = run("subtitle", "subtitle", sub)
    run("storyboard", "story", story)
    layout = case["layout"]
    run(
        "layout",
        "layout",
        dict(
            schema=1,
            module="layout",
            script_sha256=code,
            directory=str(layout_root.resolve()),
            layout_commit=next(k for k, v in locked.items() if v == code),
            source_size=layout["source_size"],
            profile=profile,
            variants=dict(vertical="b", xiaohongshu="b"),
            crops=layout["crops"],
            manuscript=manuscript,
        ),
    )
    clip = root / "线稿时段人声.wav"
    a = shot["start"] * 1600
    b = a + shot["frames"] * 1600
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            runs["voice"] / "output/人声.wav",
            "-af",
            f"atrim=start_sample={a}:end_sample={b},asetpts=PTS-STARTPTS",
            clip,
        ],
        check=True,
    )
    tool = BASE / "modules/jacob-broll/scripts/run.py"
    picks = json.loads(
        subprocess.check_output([sys.executable, tool, "select", root / "shot.json"])
    )
    save(root / "案例筛选.json", picks)
    require(picks and picks[0]["id"] == case["case"], "案例匹配变化，请检查适用范围")
    stamp = time.monotonic()
    result = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                tool,
                "run",
                root / "shot.json",
                root / "broll",
                "--font",
                font,
                "--dialogue",
                clip,
            ]
        )
    )
    durations["broll"] = round(time.monotonic() - stamp, 3)
    runs["broll"] = root / "broll/runs" / result["run"]
    events = [
        dict(file=str(runs["broll"] / k), start=shot["start"], gain_db=-3)
        for k in ("keys.wav", "paper.wav")
    ]
    run(
        "audio",
        "mix",
        dict(
            schema=1,
            mode="mix",
            source=str(base),
            track=0,
            fps="30",
            frames=n,
            events=events,
        ),
    )
    stamp = time.monotonic()
    from audit_effects import inspect as inspect_mix

    sound_report = inspect_mix(root)
    save(root / "音效对话.json", sound_report)
    require(
        not sound_report["fx_over_voice"],
        "音效超过人声的短窗需要退回复听，见音效对话记录",
    )
    compose(root, root / profile, font.resolve())
    inspect_composite(root, profile)
    durations["compose_and_check"] = round(time.monotonic() - stamp, 3)
    result = dict(
        schema=1,
        case=case["case"],
        profile=profile,
        reference_only=True,
        approval=False,
        recipe=sha(recipe),
        source=sha(src),
        font=sha(font),
        lock=lock(),
        frames=n,
        coverage=checked["coverage"],
        fps="30",
        speed=case["speed"],
        pacing=body["pacing"],
        source_match=stats["status"],
        silence_candidates=voice["silence_candidates"],
        timing_scope=checked["scope"],
        subtitle=subcheck,
        elapsed=round(time.monotonic() - started, 3),
        durations=durations,
        runs={k: p.name for k, p in runs.items()},
        results=load(root / profile / "report.json"),
    )
    save(root / "test.json", result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("recipe", "source", "font", "layout", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("--profile", choices=["preview", "master"], default="preview")
    args = p.parse_args()
    rehearse(
        args.recipe, args.source, args.font, args.layout, args.output, args.profile
    )
