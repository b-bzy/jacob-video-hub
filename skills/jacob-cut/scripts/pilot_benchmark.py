"""Real dialogue regression. Use the two existing 30fps body masters. Never import an approval."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path
import wave
from workflow_project import load, save
from workflow_dependencies import BASE, lock
from check_plan import require

MODULE = BASE / "modules/jacob-broll"
PY = sys.executable


def call(*args):
    return subprocess.check_output(list(map(str, args)), text=True)


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reference(v8, x, font, dialogue, out):
    n = x["title_frames"]
    fps = Fraction(x["fps"])
    call(
        PY,
        v8 / "scripts/broll_title.py",
        "--line",
        x["title"],
        "--width",
        x["size"][0],
        "--fps",
        fps,
        "--duration",
        n / fps,
        "--font",
        font,
        "--voice",
        dialogue,
        "--output",
        out / "title.mov",
    )
    strokes = [
        {
            "in": str((s["span"][0] - n) / fps),
            "out": str((s["span"][1] - n) / fps),
            "points": s["points"],
        }
        for s in x["strokes"]
    ]
    save(
        out / "pen.json",
        {
            "size": x["size"],
            "duration": str((x["frames"] - n) / fps),
            "strokes": strokes,
        },
    )
    call(
        PY,
        v8 / "scripts/broll_pencil.py",
        out / "pen.json",
        "--fps",
        fps,
        "--voice",
        dialogue,
        "--after-title",
        out / "title.json",
        "--output",
        out / "pencil.mov",
    )
    pen = load(out / "pencil.json")
    # Combine the separate legacy streams only for side-by-side viewing.
    call(
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0xfaf7ef:s=768x432:r={fps}",
        "-i",
        out / "pencil.mov",
        "-i",
        out / "title.mov",
        "-filter_complex",
        "[0][1]overlay=shortest=1[p];[p][2]overlay=0:(H-h)/2:eof_action=pass[v]",
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        out / "preview.mp4",
    )
    return {
        "keys": [e["frame"] for e in load(out / "title.json")["keys"]],
        "paper": pen["contact_frames"],
        "frames": pen["frames"],
    }


def signature(out, events, legacy):
    sound = []
    for name in ["title", "pencil"] if legacy else ["keys", "paper"]:
        with wave.open(str(out / (name + ".wav")), "rb") as f:
            pcm = f.readframes(f.getnframes())
            require(len(pcm) <= events["frames"] * 3200, "音轨越界")
            sound.append(
                hashlib.sha256(pcm.ljust(events["frames"] * 3200, b"\0")).hexdigest()
            )
    return {
        "events": {name: events[name] for name in ("frames", "keys", "paper")},
        "sounds": sound,
        "visual": sha(out / "preview.mp4"),
    }


def verify_attenuation(old, new, events):
    """Changing gain must preserve nonzero timing, phase and every event. No trial approval."""
    import numpy as np

    def samples(path):
        with wave.open(str(path), "rb") as f:
            require(
                (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (48000, 1, 2),
                "音效采样规格不一致",
            )
            pcm = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(
                np.int32
            )
        n = events["frames"] * 1600
        require(len(pcm) <= n, "音效越界")
        return np.pad(pcm, (0, n - len(pcm)))

    stats = {}
    for before, after in (("title", "keys"), ("pencil", "paper")):
        a, b = samples(old / (before + ".wav")), samples(new / (after + ".wav"))
        require(((a * b) >= 0).all(), "声音极性或事件位置改变")
        require((np.abs(b) <= np.abs(a) + 1).all(), "只能降低本版音效增益")
        require(not b[a == 0].any(), "在原静音处出现额外声音")
        ranges = (
            [(t * 1600, min(t * 1600 + 3072, len(a))) for t in events["keys"]]
            if after == "keys"
            else [(i * 1600, j * 1600) for i, j in events["paper"]]
        )
        changes = []
        for i, j in ranges:
            x, y = a[i:j].astype(float), b[i:j].astype(float)
            norm = np.linalg.norm(x) * np.linalg.norm(y)
            require(norm > 0, "缺音效 @" + str(i // 1600))
            coherence = float(x.dot(y) / norm)
            require(coherence >= 0.60, "音效波形相关性过低 @" + str(i // 1600))
            changes.append(
                dict(
                    start=i,
                    end=j,
                    correlation=round(coherence, 4),
                    db=round(
                        float(20 * np.log10(np.linalg.norm(y) / np.linalg.norm(x))), 3
                    ),
                )
            )
        stats[after] = changes
    return stats


def evaluate(args, case):
    case_dir = args.output / case
    case_dir.mkdir()
    src = getattr(args, case)
    spec = MODULE / "examples" / case / "input/shot.json"
    x = load(spec)
    info = json.loads(
        call(
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=avg_frame_rate,nb_frames",
            "-of",
            "json",
            src,
        )
    )["streams"][0]
    require(
        Fraction(info["avg_frame_rate"]) == 30
        and int(info["nb_frames"]) >= x["start"] + x["frames"],
        "请提供 30 fps 未加封面横版",
    )
    fragment = case_dir / "dialogue.mp4"
    call(
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        x["start"] / 30,
        "-i",
        src,
        "-t",
        x["frames"] / 30,
        "-vf",
        "scale=960:540",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-c:a",
        "aac",
        fragment,
    )
    runs = []
    for legacy in (True, False):
        for i in range(3):
            begin = time.perf_counter()
            if legacy:
                out = case_dir / ("v8-" + str(i))
                events = reference(args.v8, x, args.font, fragment, out)
            else:
                result = json.loads(
                    call(
                        PY,
                        MODULE / "scripts/run.py",
                        "run",
                        spec,
                        case_dir,
                        "--font",
                        args.font,
                        "--dialogue",
                        fragment,
                    )
                )
                out = case_dir / "runs" / result["run"]
                events = load(out / "events.json")
            run = {
                "variant": "v8" if legacy else "pilot",
                "id": out.name,
                "seconds": round(time.perf_counter() - begin, 3),
                **signature(out, events, legacy),
            }
            runs.append(run)
            save(case_dir / "runs.json", runs)
    for r in runs:
        require(
            r["events"] == runs[0]["events"],
            "旧版与试点的事件帧点存在差异",
        )
    for group in (runs[:3], runs[3:]):
        require(len({r["visual"] for r in group}) == 1, "同版媒体重复性异常")
        require(len({tuple(r["sounds"]) for r in group}) == 1, "同版声音重复性异常")
    same_sound = runs[0]["sounds"] == runs[-1]["sounds"]
    delta = None
    if args.soft_speech:
        delta = verify_attenuation(
            case_dir / "v8-0", case_dir / "runs" / runs[-1]["id"], runs[0]["events"]
        )
    else:
        require(
            same_sound,
            "新旧声音采样不同，若在复验轻声保护，单独使用 --soft-speech 逐采样核对",
        )
    project = case_dir / "project"
    tool = BASE / "scripts/workflow.py"
    call(
        PY,
        tool,
        project,
        "init",
        "--source",
        src,
        "--fps",
        "30",
        "--visual-mode",
        "screen_plus",
        "--profile",
        "preview",
        "--canvas",
        "horizontal",
    )
    # Record the master duration solely to check the preview window. No fake timeline or completion.
    save(
        project / "正文.json",
        load(project / "正文.json") | {"frames": int(info["nb_frames"])},
    )
    nested = json.loads(
        call(
            PY,
            tool,
            project,
            "pilot",
            spec,
            "--font",
            args.font,
            "--dialogue",
            fragment,
        )
    )
    normal = case_dir / "runs" / runs[-1]["id"]
    embedded = project / "pilot/runs" / nested["run"]
    for file in ("overlay.mov", "events.json", "preview.mp4", "keys.wav", "paper.wav"):
        require(sha(normal / file) == sha(embedded / file), "嵌套结果不符 " + file)
    require(not load(project / "state.json")["stages"], "试制不应登记完成")
    call(
        "ffmpeg",
        "-v",
        "error",
        "-i",
        case_dir / "v8-0/preview.mp4",
        "-i",
        normal / "preview.mp4",
        "-i",
        fragment,
        "-filter_complex",
        "[0:v][1:v]hstack[v];[2:a][1:a]amix=inputs=2:duration=first:normalize=0:weights=1 0.7[a]",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        case_dir / "v8-left_pilot-right.mp4",
    )
    return {
        "case": case,
        "source": sha(src),
        "clip": sha(fragment),
        "frames": [x["start"], x["start"] + x["frames"]],
        "nested": nested,
        "matching_events": True,
        "matching_audio": same_sound,
        "attenuation_check": delta,
        "approval": False,
        "stable_render_per_variant": True,
        "runs": runs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("roles", "posts", "v8", "output", "font"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument(
        "--soft-speech",
        action="store_true",
        help="逐采样校验已声明的轻声保护增益变化，保留事件与波形核对",
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    current = lock()
    require(current["commit"] is not None, "请在干净的候选版本执行对照")
    require(
        not call("git", "-C", args.v8, "status", "--porcelain", "--", ".").strip(),
        "历史对照工作树有改动",
    )
    result = {
        "lock": current,
        "approval": False,
        "sound_policy": "voice-protection" if args.soft_speech else "identical",
        "reference": call("git", "-C", args.v8, "rev-parse", "HEAD").strip(),
        "candidate": call("git", "-C", BASE, "rev-parse", "HEAD").strip(),
        "scope": "independent renders using fixed stroke plans and real audio, no creative approval",
        "cases": [],
    }
    require(
        result["reference"]
        == call("git", "-C", BASE, "rev-parse", "v8.0.0^{}").strip(),
        "基线不是锁定的 v8",
    )
    for case in ("roles", "posts"):
        result["cases"].append(evaluate(args, case))
        save(args.output / "benchmark.json", result)
        print(case, "6 independent trials and nested preview passed", flush=True)


if __name__ == "__main__":
    main()
