"""Unpublished dialogue rehearsal. Recut one local source, with a sidecar SRT and no picture changes."""

import argparse
import itertools
import json
import shutil
import subprocess
import time
from fractions import Fraction
from pathlib import Path

from audit_source import audit
from check_plan import ERRORS, require
from shadow import launch, module_pin, sha
from shadow_history import checked
from speech_timing import align
from subtitle_delivery import check_subtitle, guards
from workflow_checks import streams
from workflow_dependencies import lock
from workflow_project import load, save

STEPS = {
    "roughcut": "roughcut",
    "voice": "audio",
    "subtitle": "subtitle",
    "mix": "audio",
    "review": "cut-review",
}


def video_packets(movie):
    return subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_packets",
            "-show_entries",
            "packet=pts_time,dts_time,duration_time,data_hash",
            "-show_data_hash",
            "sha256",
            "-of",
            "csv=p=0",
            movie,
        ]
    )


def correspondence(case, body, cues):
    fps = Fraction(body["fps"])
    source = case["roughcut"]["words"]
    ids = body["source_word_indices"]
    words = body["words"]
    require(
        len(words) == len(ids) and len(cues) == len(case["captions"]), "词表长度变化"
    )
    indices = [ids.index(c["from"]) for c in case["captions"]] + [len(words)]
    rows = []
    for k, (a, b) in enumerate(itertools.pairwise(indices)):
        cue = cues[k]
        require(
            a < b and all(words[j][2] == source[ids[j]][2] for j in range(a, b)),
            "保留词序、原声与映射不同",
        )
        rows.append(
            {
                "cue": k + 1,
                "indices": ids[a:b],
                "source_seconds": [source[ids[a]][0], source[ids[b - 1]][1]],
                "body_seconds": [words[a][0], words[b - 1][1]],
                "subtitle_frames": [round(cue["start"] * fps), round(cue["end"] * fps)],
                "spoken": "".join(z[2] for z in words[a:b]),
                "display": cue["text"],
                "protect": cue["protect"],
            }
        )
    return rows


def steps_for(root, ids, expected, pin):
    require(
        ids.keys() == expected.keys() and len(set(ids.values())) == len(ids),
        "运行缺项或重复",
    )
    folders, requests, results, sources = {}, {}, {}, {}
    for name, module in expected.items():
        entry, req = checked(root, ids[name])
        folder = root / "runs" / ids[name]
        result = load(folder / "output/result.json")
        receipt = load(folder / "output/record.json")
        require(
            entry["module"] == module
            and entry["module_pin"] == module_pin(module)
            and entry["lock"] == pin
            and entry["approval"] is False
            and entry["status"]
            == (
                "awaiting_listen"
                if module in ("audio", "roughcut")
                else "needs_review"
                if module == "storyboard"
                else "awaiting_review"
            )
            and req == load(root / (name + ".json"))
            and receipt["approval"] is False
            and receipt["status"] == result["status"]
            and receipt["request"] == entry["input"]
            and receipt["outputs"]["result.json"] == sha(folder / "output/result.json"),
            "模块身份、状态或输入变化 " + name,
        )
        folders[name], requests[name], results[name], sources[name] = (
            folder,
            req,
            result,
            entry["sources"],
        )
    return folders, requests, results, sources


def request_for(case, source):
    rough = case["roughcut"]
    return rough | {
        "source": str(source),
        "cuts": [c | {"speed": case["speed"]} for c in rough["cuts"]],
    }


def speech_clock(chapters, body):
    return chapters | {
        "words": body["words"],
        "edits": body["edits"],
        "timing_basis": "原片听辨词组",
    }


def review_for(body, movie, source):
    source_video = next(s for s in streams(source) if s["codec_type"] == "video")
    cutpoints = sorted(
        {
            f
            for edit in body["edits"]
            for f in (edit["body_frames"][0], edit["body_frames"][1] - 1)
        }
    )
    return {
        "schema": 1,
        "fps": body["fps"],
        "frames": body["frames"],
        "cover": 0,
        "media": str(movie),
        "expected_sha": sha(movie),
        "size": [source_video["width"], source_video["height"]],
        "check_frames": cutpoints,
    }


def stats(body, voice, settings, caption, mix, review):
    return {
        "frames": body["frames"],
        "pacing": body["pacing"],
        "cuts": len(body["edits"]),
        "listen": body["listen_windows"],
        "voice_pauses": voice["silence_candidates"],
        "terms": settings,
        "subtitle": caption,
        "mix": [mix["lufs"], mix["true_peak"]],
        "encoded": [review["lufs"], review["true_peak_dbtp"]],
        "review_pending": [z["category"] for z in review["issues"]],
    }


def run(recipe, source, root):
    case = load(recipe)
    source = source.resolve(strict=True)
    require(
        case["schema"] == 1 and case["status"] == "reference-only", "只接受未批准的试剪"
    )
    require(sha(source) == case["source_sha256"], "原片变化，重新对时")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    save(root / "case.json", case)
    start = time.monotonic()
    pin = lock()
    runs = {}

    def step(key, obj):
        req = root / (key + ".json")
        save(req, obj)
        item = launch(STEPS[key], req, root)
        target = root / "runs" / item["run"]
        runs[key] = target
        save(root / "runs.json", {name: p.name for name, p in runs.items()})
        result = load(target / "output/result.json")
        require(
            item["status"] != "blocked",
            key + " 退回 " + str(result.get("issues", result.get("issue", "核对记录"))),
        )
        return result

    x = request_for(case, source)
    body = step("roughcut", x)
    require(body["pacing"]["target_met"], "逐刀取整后未达目标，复听后再选速率")
    base = runs["roughcut"] / "output/底片.mp4"
    measured = audit(x, base)
    save(root / "对源.json", measured)
    require(measured["status"] == "measured", "原片与底片需复核")
    fps, n = body["fps"], body["frames"]
    req = {"schema": 1, "fps": fps, "frames": n, "track": 0}
    voice = step("voice", req | {"source": str(base), "mode": "voice"})
    sub, chapters, _, _ = align(case, body)
    subcheck = step("subtitle", sub)
    srt = runs["subtitle"] / "output/字幕.srt"
    shutil.copyfile(srt, root / "字幕.srt")
    settings = guards(runs)
    clock = speech_clock(chapters, body)
    save(root / "正文.json", clock)
    again = check_subtitle(root, clock, settings)
    require(again["timing_review"] == subcheck["timing_review"], "字幕导入后时点不同")
    rows = correspondence(case, body, sub["cues"])
    save(root / "逐句对照.json", rows)
    mix = step(
        "mix",
        req
        | {
            "source": str(runs["voice"] / "output/人声.wav"),
            "mode": "mix",
            "events": [],
        },
    )
    movie = root / "听审.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            base,
            "-i",
            runs["mix"] / "output/混音.wav",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-map_chapters",
            "-1",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-movflags",
            "+faststart",
            movie,
        ],
        check=True,
    )
    packets = video_packets(base)
    require(packets and packets == video_packets(movie), "原画面或其时间戳变化")
    review = step("review", review_for(body, movie, source))
    require(
        lock() == pin and sha(source) == case["source_sha256"], "运行期间原片或规则变化"
    )
    result = {
        "schema": 1,
        "case": case["case"],
        "source": case["source_sha256"],
        "runs": load(root / "runs.json"),
        "lock": pin,
        "status": "awaiting_listen",
        "approval": False,
        "golden": False,
        "speed": case["speed"],
        **stats(body, voice, settings, again, mix, review),
        "duration_s": round(time.monotonic() - start, 3),
        "files": {p.name: sha(p) for p in sorted(root.iterdir()) if p.is_file()},
    }
    save(root / "试听记录.json", result)
    return verify(root, source)


def verify(root, source):
    record = load(root / "试听记录.json")
    require(
        record["approval"] is False
        and record["golden"] is False
        and record["status"] == "awaiting_listen",
        "试听不得用于审批",
    )
    require(lock()["content"] == record["lock"]["content"], "须恢复原候选版本")
    require(sha(source) == record["source"], "原片变化")
    expected = {
        "case.json",
        "字幕.srt",
        "逐句对照.json",
        "对源.json",
        "正文.json",
        "听审.mp4",
        "runs.json",
        *(name + ".json" for name in STEPS),
    }
    require(set(record["files"]) == expected, "试听清单缺项或多项")
    for name, key in record["files"].items():
        require(sha(root / name) == key, "试听文件变化 " + name)
    ids = record["runs"]
    require(
        ids == load(root / "runs.json") and ids.keys() == STEPS.keys(), "运行链变化"
    )
    case = load(root / "case.json")
    require(
        record["schema"] == case["schema"] == 1
        and case["status"] == "reference-only"
        and case["case"] == record["case"]
        and case["speed"] == record["speed"]
        and case["source_sha256"] == record["source"],
        "案例、语速或原片记录不符",
    )
    folders, req, result, actual = steps_for(root, ids, STEPS, record["lock"])
    body = result["roughcut"]
    movie, base = root / "听审.mp4", folders["roughcut"] / "output/底片.mp4"
    base_sha = sha(base)
    require(
        actual
        == {
            "roughcut": {"source": record["source"]},
            "voice": {"source": base_sha},
            "subtitle": {},
            "mix": {"source": sha(folders["voice"] / "output/人声.wav")},
            "review": {"media": sha(movie)},
        },
        "试听步骤未使用本版原片、底片、人声或审看副本",
    )
    audio = {"schema": 1, "fps": body["fps"], "frames": body["frames"], "track": 0}
    require(
        req["roughcut"] == request_for(case, req["roughcut"]["source"])
        and req["voice"] == audio | {"source": req["voice"]["source"], "mode": "voice"}
        and req["mix"]
        == audio | {"source": req["mix"]["source"], "mode": "mix", "events": []}
        and req["review"]
        == review_for(body, movie, source) | {"media": req["review"]["media"]},
        "粗剪、选轨、混音事件或剪口复核设置与记录不符",
    )
    audit_result = load(root / "对源.json")
    require(
        audit_result["status"] == "measured"
        and audit_result["source"] == record["source"]
        and audit_result["body"] == base_sha
        and audit_result["frames"] == [body["frames"]] * 2
        and len(audit_result["cuts"]) == len(body["edits"])
        and all(
            not c["mismatch"]
            and any(a["status"] == "match" for a in c["audio"])
            and not any(a["status"] == "check" for a in c["audio"])
            for c in audit_result["cuts"]
        ),
        "原片对照记录不可用于本次剪辑",
    )
    require(
        sha(movie) == result["review"]["sha256"]
        and video_packets(movie) == video_packets(base)
        and sha(root / "字幕.srt") == sha(folders["subtitle"] / "output/字幕.srt"),
        "对照字幕、视频帧或音视频版本不符",
    )
    sub, chapters, _, _ = align(case, body)
    clock = speech_clock(chapters, body)
    require(
        req["subtitle"] == sub
        and load(root / "正文.json") == clock
        and load(root / "逐句对照.json") == correspondence(case, body, sub["cues"]),
        "字幕、词表、逐句对照或剪辑映射与底片不符",
    )
    settings = guards(folders)
    caption = check_subtitle(root, clock, settings)
    require(
        caption["timing_review"] == result["subtitle"]["timing_review"],
        "字幕与逐句测量不一致",
    )
    expected_stats = stats(
        body, result["voice"], settings, caption, result["mix"], result["review"]
    )
    for key, value in expected_stats.items():
        require(record[key] == value, "试听记录与实测不符 " + key)
    return record


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "folder"):
        p.add_argument(key, type=Path)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--recipe", type=Path)
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--replay", type=Path)
    a = p.parse_args()
    try:
        if a.verify:
            info = verify(a.folder, a.source)
        elif a.recipe:
            info = run(a.recipe, a.source, a.folder)
        else:
            old = verify(a.replay, a.source)
            info = run(a.replay / "case.json", a.source, a.folder)
            from workflow_rehearsal import packet_proof

            for k in ("字幕.srt", "逐句对照.json", "正文.json", "对源.json"):
                require(old["files"][k] == info["files"][k], "重放变化 " + k)
            packet_proof(a.replay / "听审.mp4", a.folder / "听审.mp4")
        print(
            json.dumps(
                {
                    k: info[k]
                    for k in (
                        "case",
                        "frames",
                        "speed",
                        "encoded",
                        "approval",
                        "status",
                    )
                },
                ensure_ascii=False,
            )
        )
    except (*ERRORS, StopIteration) as exc:
        p.exit(2, "退回 " + str(exc) + "\n")
