"""Read a local blind opinion against its exact pair. Never approve work or promote a case."""

import argparse
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

from blind_review import digest, probe
from check_plan import ERRORS, require
from project_review import real_text
from workflow_project import load

DIMENSIONS = ("信息增量", "原话对应", "构图", "节奏")
RATINGS = ("未发现", "建议改进", "影响理解", "事实错误")


def score(pair, opinion):
    """Read the local review form without turning scores into permission."""
    media = pair["media"]
    frames = int(media["nb_frames"])
    require(
        opinion["approval"] is False
        and pair["approval"] is False
        and set(pair["inputs"]) == {"A", "B"}
        and opinion["pair"] == pair["pair"]
        and frames == opinion["frames"]
        and float(Fraction(media["avg_frame_rate"])) == opinion["fps"],
        "请核对同一组未授权的盲评、帧数和帧率",
    )
    feedback = opinion["feedback"]
    require(
        feedback["choice"] in ("A", "B", "接近", "两版都要改")
        and feedback["severity"] in RATINGS
        and real_text(feedback["notes"]),
        "缺偏好、严重度或原因",
    )
    stamps = [
        {"side": side, "frame": int(index)}
        for side, index in re.findall(r"([AB])\s*第\s*(\d+)\s*帧", feedback["notes"])
    ]
    require(
        real_text(re.sub(r"[AB]\s*第\s*\d+\s*帧", "", feedback["notes"])),
        "缺少文字说明",
    )
    require(all(0 <= s["frame"] < frames for s in stamps), "意见标记超出正文")
    tagged = feedback["severity"] != "未发现" or feedback["choice"] == "两版都要改"
    result = {}
    for side in "AB":
        raw = {k: feedback[side + k] for k in DIMENSIONS}
        require(
            all(v in ("0", "1", "2") for v in raw.values()), "每项应为 0、1、2 之一"
        )
        values = {k: int(v) for k, v in raw.items()}
        total = sum(values.values())
        result[side] = {
            "media": pair["inputs"][side]["original"],
            "scores": values,
            "total": total,
            "numeric_only": total >= 7 and min(values.values()) > 0,
        }
    return {
        "scope": "仅为静音对照意见，未经核实的自述",
        "pair": pair["pair"],
        "approval": False,
        "golden": False,
        "registered": False,
        "scores": result,
        "severity": feedback["severity"],
        "reason": feedback["notes"],
        "choice": feedback["choice"],
        "frames": stamps,
        "missing_issue_frame": tagged and not stamps,
        "return_for_review": tagged
        or any(not row["numeric_only"] for row in result.values()),
        "return_for_facts": feedback["severity"] == "事实错误",
    }


def video_stream(path):
    return subprocess.check_output(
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
            "-c:v",
            "copy",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "-",
        ],
        text=True,
    ).strip()


def validate_pair(folder, cues):
    pair = load(folder / "评后对照.json")
    require(
        pair["cues"] == digest(cues)
        and set(pair["inputs"]) == {"A", "B"}
        and len({x["original"] for x in pair["inputs"].values()}) == 2,
        "盲评字幕或原文件有变",
    )
    for side, row in pair["inputs"].items():
        muted = folder / (side + ".mp4")
        source = Path(row["source"])
        require(
            digest(muted) == row["muted"]
            and digest(source) == row["original"]
            and probe(muted) == probe(source) == pair["media"],
            "盲评文件、帧数或画幅不匹配 " + side,
        )
        tracks = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                muted,
            ],
            text=True,
        ).split()
        require(
            tracks == ["video"] and video_stream(muted) == video_stream(source),
            "副本非静音或画面流与原版不同",
        )
    return pair


def review(folder, cues, opinion):
    pair = validate_pair(folder, cues)
    result = score(pair, load(opinion))
    result["opinion_sha256"] = digest(opinion)
    result["key_sha256"] = digest(folder / "评后对照.json")
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "cues", "opinion"):
        cli.add_argument(name, type=Path)
    try:
        print(
            json.dumps(review(**vars(cli.parse_args())), ensure_ascii=False, indent=2)
        )
    except ERRORS as exc:
        cli.error(str(exc))
