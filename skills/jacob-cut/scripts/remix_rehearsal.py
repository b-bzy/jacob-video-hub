"""Replay one audio-only B-roll upgrade. Preserve the original video packets and recheck each new file."""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from audit_effects import inspect as inspect_mix
from check_plan import require
from layout_render import audit_portrait
from rehearsal_evidence import restore_runs, VIEWS
from review_container import DROP_CHAPTERS, check_av
from shadow import sha, launch
from workflow_dependencies import BASE, lock
from workflow_project import load, save


def video_id(path):
    return (
        subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                path,
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            ],
            text=True,
        )
        .strip()
        .split("=")[1]
    )


def use(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copyfile(src, dst)
        require(sha(src) == sha(dst), "复用时文件发生变化")


def clip_file(previous, out, new_mix, original):
    require(sha(previous) == original, "上次验看视频已变化")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            previous,
            "-i",
            new_mix,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            *DROP_CHAPTERS,
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-movflags",
            "+faststart",
            out,
        ],
        check=True,
    )
    check_av(out)
    v = video_id(out)
    require(video_id(previous) == v, "封装改变了视频流")
    return v


def remix(src, out, reason):
    started = time.monotonic()
    src = src.resolve()
    out = out.resolve()
    require(
        reason.strip() and not out.is_relative_to(src) and not out.exists(),
        "另建空缺目录，说明修订依据",
    )
    state = load(src / "test.json")
    profile = state["profile"]
    require(profile in ("preview", "master"), "画幅规格无效")
    original = restore_runs(src)
    report = load(src / profile / "report.json")
    require(report == state["results"], "技术报告不对应本组视频")
    prior = inspect_mix(src)
    old = original["broll"]
    require(load(old / "input.json") == load(src / "shot.json"), "镜头内容已经修改")
    require(
        load(original["layout"] / "request.json") == load(src / "layout.json"),
        "布局已变化",
    )
    require(
        sha(original["mix"] / "request.json") == sha(src / "mix.json"),
        "原音轨请求不一致",
    )
    out.mkdir(parents=True, exist_ok=False)
    save(out / "原混音检查.json", prior)
    keep = {
        "speech.mp4",
        "shot.json",
        "稿件核对.json",
        "layout.json",
        "chapters.json",
        "story.json",
        "recipe.json",
        "voice.json",
        "roughcut.json",
        "sub.json",
        "subtitle.json",
        "案例筛选.json",
        "对源.json",
        "timing.json",
    }
    for name in keep:
        if (src / name).is_file():
            use(src / name, out / name)
    current = {}
    for k, p in original.items():
        dest = out / p.relative_to(src)
        use(p, dest)
        current[k] = dest
    use(src / "broll/objects", out / "broll/objects")
    result = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                BASE / "modules/jacob-broll/scripts/run.py",
                "replay",
                out / "broll",
                old.name,
                "--upgrade",
                "--sound-only",
                "--reason",
                reason,
            ]
        )
    )
    delta = result["diff"]
    require(
        not any(delta[k] for k in ("inputs", "objects", "events", "keyframes"))
        and set(delta["files"])
        <= {"keys.wav", "paper.wav", "preview.mp4", "events.json"},
        "重试声音影响了画面或事件",
    )
    current["broll"] = out / "broll/runs" / result["run"]
    cfg = load(src / "mix.json")
    cfg["source"] = str(out / "speech.mp4")
    for e in cfg["events"]:
        e["file"] = str(current["broll"] / Path(e["file"]).name)
    save(out / "mix.json", cfg)
    result = launch(
        "audio",
        out / "mix.json",
        out / "candidate",
        parent=original["mix"].name,
        reason=reason,
    )
    require(result["status"] == "awaiting_listen", "新混音未达到技术限制")
    current["mix"] = out / "candidate/runs" / result["run"]
    save(out / "runs.json", {k: str(p) for k, p in current.items()})
    fresh = inspect_mix(out)
    save(out / "音效对话.json", fresh)
    require(not fresh["fx_over_voice"], "出现新增效果盖过人声的短窗，请查音效对话记录")
    next_report = {}
    visual = {}
    for name in VIEWS:
        before = src / profile / name
        d = out / profile / name
        for file in before.iterdir():
            if file.name in (
                "check",
                "审看.mp4",
                "review.json",
                "主板实测.json",
                "人物窗实测.json",
            ):
                continue
            if file.is_file() and file.suffix in (".json", ".mov", ".png"):
                use(file, d / file.name)
        movie = d / "审看.mp4"
        visual[name] = clip_file(
            before / movie.name,
            movie,
            current["mix"] / "output/混音.wav",
            report[name]["sha256"],
        )
        old_review = before / "check/runs" / report[name]["review"]
        reviewed = load(old_review / "output/result.json")
        require(
            reviewed["sha256"] == report[name]["sha256"]
            and reviewed["status"] == "awaiting_review",
            "未找到原片技术检查",
        )
        req = load(old_review / "request.json")
        req["media"] = str(movie)
        save(d / "review.json", req)
        audit = launch(
            "cut-review",
            d / "review.json",
            d / "check",
            parent=old_review.name,
            reason=reason,
        )
        require(audit["status"] == "awaiting_review", "封装技术复核失败")
        next_report[name] = report[name] | dict(
            review=audit["run"], sha256=sha(movie), status=audit["status"]
        )
        if report[name].get("portrait"):
            plan = load(d / "版式.json")[name]
            n = req["frames"]
            portrait = audit_portrait(
                movie,
                out / "speech.mp4",
                plan,
                load(out / "layout.json")["crops"]["face"],
                n,
                {0, n // 2, n - 1, *req["check_frames"]},
            )
            require(
                portrait == report[name]["portrait"] and not portrait["bad_frames"],
                "更改音效后人物画面不一致",
            )
            save(d / "人物窗实测.json", portrait)
            next_report[name]["portrait"] = portrait
    save(out / profile / "report.json", next_report)
    ids = {k: p.name for k, p in current.items()}
    used = {k: p.name for k, p in original.items() if p.name == ids[k]}
    scope = dict(
        source=src.name,
        source_test=sha(src / "test.json"),
        reason=reason,
        retained_runs=used,
        old_mix=prior["run"],
        new_mix=fresh["run"],
        broll_delta=delta,
        old_worst=prior["minimum"],
        new_worst=fresh["minimum"],
        video_sha256=visual,
        approval=False,
    )
    save(out / "声音返工.json", scope)
    elapsed = round(time.monotonic() - started, 3)
    state.update(
        approval=False,
        results=next_report,
        lock=lock(),
        runs=ids,
        elapsed=elapsed,
        durations=dict(remix_and_verify=elapsed),
        parent=scope,
    )
    save(out / "test.json", state)
    return dict(
        name=out.name,
        elapsed=elapsed,
        worst=fresh["minimum"],
        review_windows=len(fresh["caution"]),
        approval=False,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--reason", required=True)
    a = p.parse_args()
    print(remix(a.input, a.output, a.reason))
