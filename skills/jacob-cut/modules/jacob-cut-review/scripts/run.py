"""Read-only, independent picture and evidence preflight. No approval side effects."""

import hashlib
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

OWNERS = {
    "内容": "storyboard",
    "剪口": "roughcut",
    "音频": "audio",
    "字幕": "subtitle",
    "画面": "layout",
    "技术": "compose",
}


def first_irregular_frame(src, stream, fps, frames):
    """Decode in presentation order. Accept rounding within half a container tick."""
    data = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_entries",
                "frame=pts",
                "-of",
                "json",
                src,
            ]
        )
    )["frames"]
    tick = Fraction(stream["time_base"])
    for i, frame in enumerate(data):
        if (
            "pts" not in frame
            or abs(Fraction(i, fps) - int(frame["pts"]) * tick) > tick / 2
        ):
            return i
    if len(data) != frames:
        return min(len(data), frames)
    return None


def verify_dialogue(spec, movie, fps, count, cover):
    """Use real files; a written subtitle, a single 10 s sample or a boolean is insufficient."""
    from dialogue_review import check_review, require_source_edits
    from module_io import digest, load

    clock = load(spec["clock"])
    need(
        Fraction(str(clock["fps"])) == fps and clock["frames"] == count,
        "听审词表与正文帧数不符",
    )
    source = Path(spec["source"])
    rough = Path(spec["rough"])
    current = {}
    for stage, path, track, words, offset in (
        (
            "source",
            source,
            spec["track"],
            spec.get("source_words"),
            spec.get("source_offset", 0),
        ),
        ("rough", rough, 0, spec["clock"], 0),
        ("final", movie, 0, spec["clock"], float(cover / fps)),
    ):
        folder = Path(spec[stage + "_review"])
        idx = check_review(path, folder, stage, track, words=words, offset=offset)
        need(bool(words) == bool(idx["words_sha256"]), "听审使用了不同词表")
        if stage == "source":
            require_source_edits(idx, folder, clock["edits"], words)
        else:
            body = idx["seconds"] - offset
            need(abs(body - count / float(fps)) <= 0.055, "听审材料时长与实片不符")
        current[stage] = {
            "sha256": idx["media_sha256"],
            "windows": len(idx["windows"]),
            "report_sha256": digest(folder / "review.json"),
        }
    return current


def process(x, out):
    src = Path(x["media"])
    fps = Fraction(x["fps"])
    count = x["frames"]
    need(fps > 0 and type(count) is int and count > 0, "无效正文")
    need(type(x["cover"]) is int and x["cover"] in (0, 1), "封面偏移必须明确")
    meta = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_chapters",
                "-of",
                "json",
                src,
            ]
        )
    )
    tracks = meta["streams"]
    types = [s["codec_type"] for s in tracks]
    need("video" in types and "audio" in types, "审看文件缺少视频或音轨，退回装配")
    v = next(s for s in tracks if s["codec_type"] == "video")
    a = next(s for s in tracks if s["codec_type"] == "audio")
    issues = []

    def flag(category, at, why, action, severity="blocker"):
        issues.append(
            {
                "category": category,
                "at_frame": at,
                "severity": severity,
                "evidence": why,
                "owner": OWNERS[category],
                "retest": action,
            }
        )

    if sorted(types) != ["audio", "video"] or meta.get("chapters"):
        flag(
            "技术",
            0,
            f"审看副本有 {types} 和 {len(meta.get('chapters', []))} 章容器标记",
            "保留一条画面和本版混音，清除继承的额外轨或章节，重新封装复测",
        )
    when = first_irregular_frame(src, v, fps, count + x["cover"])
    if when is not None:
        flag(
            "技术",
            max(0, when - x["cover"]),
            f"解码第 {when} 帧起时间戳或总数不符",
            "从零点按目标帧率重出，核对出错帧前后及封面偏移",
        )
    with src.open("rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    if x.get("expected_sha") and x["expected_sha"] != sha:
        flag("技术", 0, "内容摘要变化", "重新绑定本次实片")
    measured = int(v["nb_frames"]) - x["cover"]
    if measured != count or Fraction(v["avg_frame_rate"]) != fps:
        flag(
            "技术",
            0,
            f"正文实测 {measured} 帧，帧率 {v['avg_frame_rate']}",
            "核对封面和版本",
        )
    if x["size"] != [v["width"], v["height"]]:
        flag("技术", 0, f"尺寸 {v['width']}×{v['height']}", "核实画布")
    if (v["codec_name"], a["codec_name"]) != ("h264", "aac"):
        flag("技术", 0, "封装编码变化", "验证上传副本")
    for stream in (v, a):
        zero = float(stream.get("start_time", 0))
        if (
            abs(zero * fps) > 1.001
            or abs((zero + float(stream["duration"])) * fps - count - x["cover"])
            > 1.001
        ):
            flag("技术", 0, stream["codec_type"] + " 流首尾偏差超过一帧", "重查同步")
    scan = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-i",
            src,
            "-map",
            "0:a:0",
            "-af",
            "ebur128=peak=true:framelog=verbose",
            "-f",
            "null",
            "-",
        ],
        text=True,
        capture_output=True,
        check=True,
    ).stderr
    i = float(re.findall(r"I:\s+(-?[.\d]+|-inf) LUFS", scan)[-1])
    peak = float(re.findall(r"Peak:\s+(-?[.\d]+|-inf) dBFS", scan)[-1])
    if not -16 <= i <= -14 or peak > -1:
        flag("音频", 0, f"{i} LUFS，峰值 {peak} dBTP", "核响度、真峰值和人声")
    proof = x.get("proof", {})
    need(
        isinstance(proof, dict) and not set(proof).difference({"media", *OWNERS}),
        "proof 只支持 media、内容、剪口、音频、字幕、画面、技术",
    )
    if proof and proof.get("media") != sha:
        flag("技术", 0, "证据属于其他文件", "请重新验收")
        proof = {}
    for category in OWNERS:
        records = proof.get(category, [])
        need(type(records) is list, f"proof.{category} 需提供数组")
        if not records:
            flag(
                category,
                None,
                "缺本版情境复核记录",
                "人工检查并附位置和实测",
                "pending",
            )
        for item in records:
            need(
                isinstance(item, dict)
                and type(item.get("frame")) is int
                and 0 <= item["frame"] < count
                and isinstance(item.get("detail"), str)
                and item["detail"].strip(),
                "缺复核位置或依据",
            )
            need(
                item.get("decision") in ("pass", "revise"),
                f"proof.{category}.decision 需 pass 或 revise",
            )
            if item["decision"] == "revise":
                need(
                    isinstance(item.get("retest"), str) and item["retest"].strip(),
                    f"proof.{category}.retest 缺复验方式",
                )
                flag(category, item["frame"], item["detail"], item["retest"])
    speech = {}
    if "dialogue" not in x:
        flag(
            "剪口",
            None,
            "缺原声、粗剪全片和成片听审证据",
            "补齐三份同版 review.json。用原声检查漏转写，有残留回粗剪并重听全片",
            "pending",
        )
    else:
        try:
            speech = verify_dialogue(x["dialogue"], src, fps, count, x["cover"])
        except (
            OSError,
            AttributeError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            ArithmeticError,
            subprocess.SubprocessError,
        ) as exc:
            flag(
                "剪口",
                None,
                "全段听审退回 " + str(exc),
                "查对应秒数，原片重剪并按新音轨重做全片听审",
            )
    points = sorted({0, count // 2, count - 1, *x.get("check_frames", [])})
    need(all(type(f) is int and 0 <= f < count for f in points), "抽帧点越界")
    if out:
        for f in points:
            if f >= measured:
                continue
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-ss",
                    f"{float((f + x['cover']) / fps):.8f}",
                    "-i",
                    src,
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=960:-2",
                    out / f"frame-{f}.png",
                ],
                check=True,
            )
            need((out / f"frame-{f}.png").is_file(), f"抽帧失败 {f}")
    return {
        "status": "blocked"
        if any(i["severity"] == "blocker" for i in issues)
        else "awaiting_review",
        "sha256": sha,
        "body_frames": measured,
        "fps": v["avg_frame_rate"],
        "lufs": str(i),
        "true_peak_dbtp": str(peak),
        "points": points,
        "issues": issues,
        "speech": speech,
        "required": "由总控核实完整 25 项、三段听审、授权和手机预览",
    }


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


if __name__ == "__main__":
    from module_io import entry

    raise SystemExit(entry(process, __doc__))
