"""Check the frozen speech, isolated B-roll, caption slots and per-view inputs."""

import hashlib
import re
from fractions import Fraction

from check_plan import require
from partner_trial import RELEASES
from PIL import ImageFont
from workflow_checks import media, streams, subtitles
from workflow_dependencies import fingerprint
from workflow_project import load
from workflow_state import Workflow


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def local(root, name):
    path = (root / name).resolve(strict=True)
    require(
        path.is_file() and path.is_relative_to(root.resolve()),
        "素材必须在工程内 " + str(name),
    )
    return path


def captions(srt, fps, n):
    subtitles(srt, float(n / fps))

    def point(value):
        h, m, s, ms = map(int, re.split("[:,]", value))
        return round(Fraction((h * 3600 + m * 60 + s) * 1000 + ms, 1000) * fps)

    result = []
    for cue in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip()):
        lines = cue.splitlines()
        a, b = map(point, re.split(r"\s+-->\s+", lines[1]))
        require(
            len(lines) == 3 and 0 <= a < b <= n, "需要单行且至少一帧的字幕 " + lines[0]
        )
        result.append({"start_frame": a, "end_frame": b, "text": lines[2]})
    return result


def subtitle_rect(text, font, area):
    x, y = area["x"] + area["w"] // 2, area["y"] + area["h"] // 2
    l, t, r, b = font.getbbox(text, anchor="mm")
    margin = round(area["h"] * 0.19)
    require(
        l - margin >= -area["w"] // 2
        and r + margin <= area["w"] // 2
        and max(-t, b) * 2 <= area["h"],
        "字幕超过当前槽位，先拆句或整版改 separate " + text,
    )
    return x, y, margin


def check_audio(root, req, clock, files):
    audio = req.get("audio")
    if audio is None:
        return root / "人声.wav"
    wav = local(root, audio["file"])
    base = wav.parent.parent
    rec = load(base / "run.json")
    request = load(base / "request.json")
    require(
        audio["run"] == rec["run"] == base.name
        and rec["module"] == "audio"
        and rec["approval"] is False
        and rec["status"] == "awaiting_listen"
        and digest(wav) == audio["sha256"] == rec["artifacts"]["output/混音.wav"]
        and digest(base / "request.json") == rec["input"]
        and request["frames"] == clock["frames"]
        and Fraction(str(request["fps"])) == Fraction(str(clock["fps"]))
        and rec["sources"]["source"] == req["voice"],
        "混音未绑定本期原声、输出或时钟",
    )
    expected = []
    for scene in req["scenes"].values():
        if "file" in scene:
            folder = local(root, scene["file"]).parent
            for f in ("keys.wav", "paper.wav"):
                expected.append((digest(folder / f), scene["start"]))
    actual = [
        (rec["sources"][item["file"]], item["start"]) for item in request["events"]
    ]
    require(sorted(expected) == sorted(actual), "播放的声音与本镜登记事件或入点不同")
    files.extend([base / "request.json", base / "run.json", wav])
    return wav


def check_overlay(root, item, row, task, fps, files):
    root = root.resolve()
    file = local(root, item["file"])
    folder = file.parent
    record = load(folder / "run.json")
    original = load(folder / "input.json")
    events = load(folder / "events.json")
    require(
        file.name == "overlay.mov"
        and fingerprint(original) == events["request"] == record["input"],
        "图解原始请求已改变",
    )
    require(
        record["status"] == "verified-preview"
        and digest(folder / "run.json") == item["broll_record"]
        and events["shot"] == task["id"] == original["shot"]
        and events["frames"]
        == original["frames"]
        == item["frames"]
        == row["end_frame"] - row["start_frame"]
        and item["start"] == original["start"] == row["start_frame"]
        and Fraction(original["fps"]) == fps
        and item["sha256"] == record["outputs"]["overlay.mov"] == digest(file),
        "单镜图解身份、入点或帧数不符 " + row["id"],
    )
    require(
        [(x["word"], x["frame"] + item["start"]) for x in original["beats"]]
        == [(word, round(Fraction(str(t)) * fps)) for t, word in task["anchors"]],
        "逐拍图解与本期触发词不同",
    )
    for f in ("overlay.mov", "keys.wav", "paper.wav", "events.json"):
        path = local(root, (folder / f).relative_to(root))
        require(record["outputs"][f] == digest(path), "单镜素材已替换 " + f)
        files.append(path)
    files.extend([folder / "input.json", folder / "run.json"])
    media(file, fps, item["frames"], audio=False, size=tuple(original["size"]))
    if "reveals" in events or any("fill_at" in s for s in original["strokes"]):
        from rehearsal_evidence import action_frames

        action_frames(events, original)
    return file, tuple(original["size"])


def prepare(root, view, reqfile, font):
    root = root.resolve()
    require(view in ("vertical", "xiaohongshu", "horizontal"), "画幅未声明")
    flow = Workflow(root)
    status = flow.status()["stages"]
    for k in (
        "roughcut",
        "audio",
        "timeline",
        "subtitle",
        "storyboard",
        "layout:" + view,
        "progress:" + view,
    ):
        require(status[k]["status"] == "passed", "先完成技术核对 " + k)
    require(
        flow.project["profile"] == "preview" and flow.style["head"] is None,
        "试排仅处理预览版正文，片头另建对照",
    )
    folder = root / view
    plan = load(folder / "版式.json")[view]
    require(plan.get("strategy") == "semantic", "此试排只消费语义版式")
    from module_io import load as strict_load

    req = strict_load(reqfile)
    clock = load(root / "正文.json")
    frames = clock["frames"]
    fps = Fraction(str(clock["fps"]))
    require(
        type(req["schema"]) is int
        and req["schema"] == 1
        and set(req)
        in (
            {"schema", "source", "voice", "presenter", "scenes"},
            {"schema", "source", "voice", "presenter", "scenes", "audio"},
        ),
        "试排输入版本或字段不符",
    )
    require(
        req["source"] == digest(root / "底片.mp4")
        and req["voice"] == digest(root / "人声.wav"),
        "底片或人声已替换",
    )
    require(
        font.is_file(),
        "缺本期字幕字体，请恢复选定文件",
    )
    face = req["presenter"]
    vid = next(s for s in streams(root / "底片.mp4") if s["codec_type"] == "video")
    require(
        isinstance(face, list) and len(face) == 4 and all(type(v) is int for v in face),
        "人像应用原画整数像素",
    )
    x, y, w, h = face
    require(
        min(x, y) >= 0
        and min(w, h) > 0
        and x + w <= vid["width"]
        and y + h <= vid["height"],
        "原片人像裁窗越界",
    )
    files = [
        root / k
        for k in (
            "底片.mp4",
            "人声.wav",
            "正文.json",
            "字幕.srt",
            "任务.json",
            "分镜.json",
        )
    ]
    files.extend([folder / k for k in ("版式.json", "进度条.json", "进度条.mov")])
    overlay = {}
    text = captions(root / "字幕.srt", fps, frames)
    ft = ImageFont.truetype(str(font), plan["caption_font"])
    brief = load(root / "任务.json")
    tasks = brief["segments"]
    decisions = load(root / "分镜.json")
    require(set(req["scenes"]) == {s["id"] for s in plan["scenes"]}, "镜号不全或重复")
    for row, task, choice in zip(plan["scenes"], tasks, decisions, strict=True):
        item = req["scenes"][row["id"]]
        require(row["id"] == task["id"] == choice["id"], "镜头顺序不符")
        if "labels" in item:
            require(isinstance(item["labels"], list), "标签须为数组")
        if row["presenter"]:
            require(row["presenter"]["source"] == [w, h], "人物尺寸与本镜实测值不同")
        if "file" in item:
            require(
                set(item) == {"file", "sha256", "start", "frames", "broll_record"}
                and row["content"]
                and choice["pick"] == "line_art",
                "图解仅复用本次技术试镜",
            )
            overlay[row["id"]] = check_overlay(root, item, row, task, fps, files)
        else:
            require(
                set(item) == {"labels"}
                and choice["pick"] == "hold"
                and (
                    (row["content"] and len(item["labels"]) == 2)
                    or (not row["content"] and not item["labels"])
                )
                and all(
                    isinstance(t, str) and len(t.splitlines()) == 1 and t.strip()
                    for t in item["labels"]
                ),
                "讲者镜头只接受与槽位对应的本期提示",
            )
        for cue in text:
            if (
                cue["start_frame"] < row["end_frame"]
                and cue["end_frame"] > row["start_frame"]
            ):
                subtitle_rect(cue["text"], ft, row["subtitle"])
    audio = check_audio(root, req, clock, files)
    from review_points import project_schedule

    body = {
        "review_points": project_schedule(root, clock, brief, decisions),
        "files": {str(f.relative_to(root)): digest(f) for f in files},
        "font": digest(font),
        "project": flow.project["id"],
        "cut": flow.pin,
        "layout": RELEASES["layout"],
        "request": fingerprint(req),
        "view": view,
        "frames": frames,
        "fps": str(fps),
        "canvas": plan["canvas"],
        "contexts": [
            {
                "id": r["id"],
                "cue": r["cue"],
                "mode": r["mode"],
                "start": r["start_frame"],
                "end": r["end_frame"],
            }
            for r in plan["scenes"]
        ],
    }
    return body, req, plan, text, overlay, audio
