"""Compare one source at two speeds, or verify a complete fixed-input replay."""

import argparse
import json
from pathlib import Path

from check_plan import ERRORS, require
from dialogue_pilot import verify_pilot
from shadow import sha
from workflow_project import load
from workflow_rehearsal import packet_proof


def read_pair(source, font, speech, pilot):
    example = verify_pilot(source, speech, pilot / "plan.json", font, pilot)
    info = load(speech / "试听记录.json")
    files = {
        f: info["files"][f]
        for f in ("字幕.srt", "正文.json", "逐句对照.json", "听审.mp4", "对源.json")
    }
    for label, stage, asset in (
        ("rough", "roughcut", "底片.mp4"),
        ("voice", "voice", "人声.wav"),
        ("mix", "mix", "混音.wav"),
    ):
        files[label] = sha(speech / "runs" / info["runs"][stage] / "output" / asset)
    files.update(
        shot=sha(pilot / "shot.json"),
        cut=example["dialogue"],
        sample=example["media"],
        plan=example["plan"],
        illustration_mix=sha(
            pilot / "runs" / example["runs"]["sound"] / "output/混音.wav"
        ),
    )
    for label in ("keys.wav", "paper.wav", "overlay.mov", "still.png"):
        files[label] = example["comparison"]["before"][label]
    marks = load(speech / "逐句对照.json")
    rendered = pilot / "独立" / "runs" / example["standalone"]
    events = load(rendered / "events.json")
    # Artifact identity is verified separately from event timing. MP4 may vary in btrt.
    events.pop("artifacts")
    files["preview.mp4"] = sha(rendered / "preview.mp4")
    return {
        "case": info["case"],
        "lock": info["lock"],
        "source": info["source"],
        "frames": info["frames"],
        "speed": info["speed"],
        "span": example["span"],
        "files": files,
        "mapping": [
            [
                row[k]
                for k in ("indices", "source_seconds", "spoken", "display", "protect")
            ]
            for row in marks
        ],
        "words": [
            [row[k] for k in ("word", "source_index", "action")]
            for row in example["actions"]
        ],
        "cue_frames": [c["subtitle_frames"] for c in marks],
        "anchors": [
            [row["spoken_frame"], row["body_frame"]] for row in example["actions"]
        ],
        "events": events,
        "reference": example["selection"],
        "recipe": load(speech / "case.json"),
        "records": {
            "speech": info["runs"],
            "pilot": example["runs"],
            "standalone": example["standalone"],
            "nested": example["pilot"],
        },
    }


def difference(a, b, strict):
    for k in ("case", "lock", "source"):
        require(a[k] == b[k], "只对比同一原片和候选版本 " + k)
    changed = [
        key
        for key in (
            "mapping",
            "words",
            "cue_frames",
            "anchors",
            "span",
            "frames",
            "reference",
            "recipe",
        )
        if a[key] != b[key]
    ]
    artifacts = [name for name, v in a["files"].items() if v != b["files"].get(name)]
    if strict:
        require(
            a["records"]["standalone"] != b["records"]["standalone"]
            and a["records"]["nested"] != b["records"]["nested"]
            and all(
                a["records"][group][k] != v
                for group in ("speech", "pilot")
                for k, v in b["records"][group].items()
            ),
            "同一次运行不算独立重放",
        )
        require(
            not changed and a["events"] == b["events"],
            "同输入重放出现口播、分镜或事件差异 " + str(changed),
        )
        require(
            set(artifacts) <= {"sample", "听审.mp4", "preview.mp4"},
            "同输入产物不一致 " + str(artifacts),
        )
    return {
        "case": a["case"],
        "commit": a["lock"]["commit"],
        "strict": strict,
        "approval": False,
        "speed": [a["speed"], b["speed"]],
        "frames": [a["frames"], b["frames"]],
        "span": [a["span"], b["span"]],
        "same_lines": a["mapping"] == b["mapping"],
        "same_anchors_and_actions": a["words"] == b["words"],
        "retimed": [
            {
                "word": word,
                "source_index": index,
                "action": action,
                "spoken": [x[0], y[0]],
                "visual": [x[1], y[1]],
            }
            for (word, index, action), x, y in zip(
                a["words"], a["anchors"], b["anchors"], strict=True
            )
        ]
        if a["words"] == b["words"]
        else [],
        "changed": changed,
        "changed_bytes": artifacts,
        "assets_compared": len(a["files"]),
        "runs": [a["records"], b["records"]],
    }


def compare(source, font, first, first_shot, second, second_shot, strict=False):
    a = read_pair(source, font, first, first_shot)
    b = read_pair(source, font, second, second_shot)
    result = difference(a, b, strict)
    if strict:
        # Only a differing average bitrate in the container may be ignored.
        result["packets"] = {
            name: packet_proof(x, y)
            for name, x, y in [
                ("sample", first_shot / "图解试听.mp4", second_shot / "图解试听.mp4"),
                ("speech", first / "听审.mp4", second / "听审.mp4"),
                (
                    "preview",
                    first_shot
                    / "独立"
                    / "runs"
                    / a["records"]["standalone"]
                    / "preview.mp4",
                    second_shot
                    / "独立"
                    / "runs"
                    / b["records"]["standalone"]
                    / "preview.mp4",
                ),
            ]
        }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "font", "first", "first_shot", "second", "second_shot"):
        p.add_argument(name, type=Path)
    p.add_argument(
        "--strict",
        action="store_true",
        help="须来自不同运行，核对固定输入和最终音视频包",
    )
    try:
        print(json.dumps(compare(**vars(p.parse_args())), ensure_ascii=False, indent=2))
    except (*ERRORS, StopIteration) as e:
        p.exit(2, "退回 " + str(e) + "\n")
