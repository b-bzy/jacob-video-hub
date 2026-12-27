"""Check one P0 handoff against the same media and plan rules as v8."""

import json
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from check_plan import require, verify
from layout_plan import MASTER_CANVASES, PREVIEW_CANVASES
from review_inputs import check_edits, check_timeline
from workflow_project import is_semantic, load


def source_words(root):
    """Only use transcripts on the source clock, never the edited body."""
    for name in ("原片词表.json", "备查/粗剪请求.json"):
        path = root / name
        if path.exists():
            require(
                path.is_file() and path.resolve().is_relative_to(root.resolve()),
                "原片词表须在本期工程内",
            )
            return path
    return None


def dialogue_input(root, project, digest, key):
    from project_source import verified

    directory = root / "全段听审" / key
    require(
        not directory.parent.is_symlink() and not directory.is_symlink(),
        "全段听审目录不能是链接",
    )
    if key == "source":
        return (
            verified(root, project, digest),
            directory,
            "source",
            project["audio_track"],
            source_words(root),
        )
    if key == "rough":
        media = root / "底片.mp4"
        require(
            media.is_file() and media.resolve().is_relative_to(root.resolve()),
            "请先生成本版底片，再运行 dialogue-scan rough",
        )
        clock_file = root / "正文.json"
        return (
            media,
            directory,
            "rough",
            0,
            clock_file if load(clock_file).get("words") else None,
        )
    require(key in project["canvases"], "画幅不属于本期工程")
    media = root / key / "审看.mp4"
    require(
        media.is_file() and media.resolve().is_relative_to(root.resolve()),
        f"请先生成 {key}/审看.mp4",
    )
    return media, directory, "final", 0, root / "正文.json"


def dialogue_evidence(root, project, digest, view=None):
    from dialogue_review import check_review, require_source_edits

    evidence = []
    for key in ("source", "rough", view) if view else ("source", "rough"):
        media, folder, stage, track, words = dialogue_input(root, project, digest, key)
        action = key if key in ("source", "rough") else "final --canvas " + view
        try:
            index = check_review(
                media,
                folder,
                stage,
                track,
                words=words,
                offset=None if stage == "source" else 0.0,
            )
            if stage == "source":
                require_source_edits(
                    index, folder, load(root / "正文.json")["edits"], words
                )
            require(bool(index["words_sha256"]) == bool(words), "原片词表来源有变更")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(
                f"{key} 全段听审待复核：{exc}。查看 {folder}/review.json，"
                f"缺记录运行 dialogue-scan {action}，版本变化加 --rescan"
            ) from exc
        files = [
            "index.json",
            "review.json",
            *(row["file"] for row in index["windows"] if "file" in row),
        ]
        evidence.extend(str((folder / name).relative_to(root)) for name in files)
    return evidence


def streams(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,avg_frame_rate,nb_frames,duration,width,height",
                "-of",
                "json",
                str(path),
            ]
        )
    )["streams"]


def media(path, fps, frames, video=True, audio=True, size=None):
    data = streams(path)

    def stream(kind):
        result = next((s for s in data if s["codec_type"] == kind), None)
        require(result, f"{path.name} 缺 {kind} 流")
        require(
            abs(float(result["duration"]) * float(fps) - frames) <= 1.001,
            f"{path.name} {kind} 流时长与正文不符",
        )
        return result

    if video:
        v = stream("video")
        require(
            Fraction(v["avg_frame_rate"]) == fps and int(v["nb_frames"]) == frames,
            path.name + " 正文帧数或帧率不符",
        )
        require(not size or (v["width"], v["height"]) == size, path.name + " 画布不符")
    if audio:
        stream("audio")


def subtitles(path, duration):
    last = 0
    pattern = r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})"
    for cue in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = cue.splitlines()
        require(
            len(lines) >= 3 and lines[0].isdigit() and "".join(lines[2:]).strip(),
            "字幕为空或 SRT 段落错误",
        )
        match = re.fullmatch(pattern + r"\s+-->\s+" + pattern, lines[1])
        require(match, "SRT 时间戳错误")

        def seconds(parts):
            h, m, s, ms = map(int, parts)
            return h * 3600 + m * 60 + s + ms / 1000

        a, b = seconds(match.groups()[:4]), seconds(match.groups()[4:])
        require(last <= a < b <= duration + 0.001, "字幕重叠或越界 " + lines[0])
        last = b


def compose_navigation(folder, view, style, clock):
    """Validate the review movie before allowing it to advance to delivery."""
    from progress_delivery import check_movie
    from production_check import navigation_reference

    bar = load(folder / "进度条.json")
    semantic = load(folder / "版式.json")[view] if is_semantic(style, view) else None
    needs_clean = bar["style"] == "none" or (
        semantic is not None and any(not row["show_nav"] for row in semantic["scenes"])
    )
    args, evidence = {}, []
    if needs_clean:
        spec = folder / "无轨参照.json"
        require(spec.is_file() and not spec.is_symlink(), "导航隐藏待核，请提供本画幅的无轨参照.json")
        record = load(spec)
        require(isinstance(record, dict), "无轨参照.json 须为对象")
        args = navigation_reference(folder, record)
        ref = args.get("reference")
        require(ref and ref.parent == folder and ref.is_file() and not ref.is_symlink()
                and ref.resolve().parent == folder.resolve(), "导航隐藏待核，底片须为本画幅内的独立文件")
        evidence = [f"{view}/{spec.name}", f"{view}/{ref.name}"]

    check_movie(
        folder / "审看.mp4", folder / "进度条.mov", bar, clock,
        settings=style["progress"], semantic=semantic, **args,
    )
    return evidence


def check_source_edits(root, p, digest, clock):
    """Shared source identity, timing and bounds for roughcut and screen checks."""
    fps, frames = Fraction(str(clock["fps"])), clock["frames"]
    require(fps == Fraction(str(p["fps"])) and type(frames) is int and frames > 0,
            "正文帧率或长度与工程不符")
    check_edits(clock, fps, frames)
    source = root / p["source"]
    from project_source import verified

    raw = streams(verified(root, p, digest))
    for e in clock["edits"]:
        require(
            e["source"] in (source.name, str(source), p["source"])
            or (
                Path(e["source"]).is_absolute()
                and Path(e["source"]).resolve() == source.resolve()
            ),
            "剪辑记录必须对应本期原片，填写原片文件名或路径",
        )

    video = next((s for s in raw if s["codec_type"] == "video"), None)
    require(video, "原片缺画面")
    if not video.get("duration"):
        from screen_guard import active
        require(not active(root), "原片缺时长，无法确认录屏操作边界")
    else:
        require(
            max(e["out"] for e in clock["edits"])
            <= float(video["duration"]) + 0.001,
            "剪辑记录超出原片时长",
        )
    tracks = [s for s in raw if s["codec_type"] == "audio"]
    require(0 <= p["audio_track"] < len(tracks), "原片音轨不存在")


def inspect(root, stage, p, style, digest):
    """Return additional files discovered during validation."""
    clock = load(root / "正文.json")
    fps, frames = Fraction(str(clock["fps"])), clock["frames"]
    require(
        fps == Fraction(str(p["fps"])) and type(frames) is int and frames > 0,
        "先填写正文.json 的帧数、帧率与剪辑记录",
    )
    duration = float(frames / fps)
    kind, _, view = stage.partition(":")
    folder = root / view
    size = (MASTER_CANVASES if p["profile"] == "master" else PREVIEW_CANVASES).get(view)
    brief, plan, approval = root / "任务.json", root / "分镜.json", root / "确认.json"
    if kind == "roughcut":
        check_source_edits(root, p, digest, clock)
        media(root / "底片.mp4", fps, frames)
        # Imports retain a source transcript, even for material removed before the first frame.
        from source_pauses import check_words
        from source_pauses import project as pauses

        hearing = (
            dialogue_evidence(root, p, digest)
            if (
                p["profile"] == "master"
                and p["goal"] in ("review", "compose", "roughcut")
            )
            else []
        )
        from screen_guard import active, validate
        if active(root):
            validate(root, clock, digest)
        narrative = root / "内容保留.json"
        if narrative.exists():
            from production_check import content
            content(load(narrative),clock)
            hearing.append("内容保留.json")
        provenance = ["口播导入.json", "备查/粗剪请求.json"]
        if any((root / q).exists() or (root / q).is_symlink() for q in provenance):
            check_words(pauses(root, clock))
            return provenance + hearing
        return hearing
    elif kind in ("audio", "mix"):
        media(
            root / ("人声.wav" if kind == "audio" else "混音.wav"),
            fps,
            frames,
            video=False,
        )
        if kind == "mix" and plan.is_file() and brief.is_file():
            from text_cards import verify_mix

            return verify_mix(root, p, load(plan), fps, digest)
    elif kind == "timeline":
        check_timeline(
            {
                "timeline": {"file": "正文.json", "sha256": digest(root / "正文.json")},
                "window": [0, duration],
                "segments": [],
            },
            root,
        )
    elif kind == "subtitle":
        from subtitle_delivery import check_subtitle

        subtitles(root / "字幕.srt", duration)
        check_subtitle(root, clock, style["subtitle"])
    elif kind in ("storyboard", "approval", "broll"):
        spec, rows, _, _ = verify(
            brief, plan, None if kind == "storyboard" else approval, kind == "broll"
        )
        require(spec["timeline"]["file"] == "正文.json", "分镜必须使用同一份正文.json")
        if p["visual_mode"] != "camera":
            require(spec.get("edit_mode") == p["visual_mode"], "剪法与项目设置不同")
        if kind == "storyboard":
            for canvas in p["canvases"]:
                if is_semantic(style, canvas):
                    from semantic_bridge import build

                    build(root, p, style, clock, canvas, (spec, rows, None, None))
            return [
                f
                for row in rows
                for op in row["options"]
                if op["type"] == "line_art"
                for f in [op["sketch"], *op.get("frames", [])]
            ]
        if kind == "approval":
            record = load(approval)
            if record.get("authority") == "delegated":
                return [record["delegation"]["file"]]
        if kind == "broll":
            for row in rows:
                if "pilot" in row:
                    files = [row["asset"], *row["sounds"]]
                    require(
                        len(files) == 3
                        and all(
                            digest(root / name) == row["pilot"][key]
                            for name, key in zip(files, ("overlay", "keys", "paper"))
                        ),
                        "试点资产与已审版本不同",
                    )
            from text_cards import verify_files

            assets = [row["asset"] for row in rows if row["pick"] != "hold"]
            return assets + verify_files(root, p, spec, rows, fps, digest)
    elif kind == "head":
        from head_delivery import inspect as inspect_head

        return inspect_head(root, style["head"], clock, digest)
    elif kind == "layout":
        if is_semantic(style, view):
            from semantic_bridge import inspect as inspect_layout

            return inspect_layout(root, p, style, clock, view, digest)
        else:
            from layout_delivery import check_layout

            desired = style["layouts"].get(view, {})
            check_layout(
                view,
                p["profile"],
                load(folder / "版式.json")[view],
                desired.get("variant"),
            )
    elif kind == "progress":
        bar = load(folder / "进度条.json")
        if is_semantic(style, view):
            require(
                bar.get("layout_sha256") == digest(folder / "版式.json"),
                "章节轨未使用本版布局，请重新渲染",
            )
        require(
            bar["overlay"] == load(folder / "版式.json")[view]["progress_bar"]
            and bar["canvas"] == f"{size[0]}x{size[1]}"
            and bar["chapters"] == clock["chapters"]
            and bar["frames"] == frames
            and Fraction(bar["fps"]) == fps,
            "进度条与本版不符",
        )
        from workflow_dependencies import progress_inputs

        require(
            bar.get("binding") == progress_inputs(root, bar, clock),
            "进度轨人物种子、动作或素材变化，请重新生成",
        )
        require(digest(Path(bar["font"])) == bar["font_sha256"], "进度轨字体变化")
        wanted = style["progress"].get("style", "auto")
        require(wanted == "auto" or bar["style"] == wanted, "进度条人物不符")
        from progress_delivery import check_render

        semantic = (
            load(folder / "版式.json")[view] if is_semantic(style, view) else None
        )
        check_render(
            folder / "进度条.mov",
            bar,
            clock,
            digest,
            style["progress"],
            semantic=semantic,
        )
        media(
            folder / "进度条.mov",
            fps,
            frames,
            audio=False,
            size=(bar["overlay"]["w"], bar["overlay"]["h"]),
        )
    elif kind == "compose":
        media(folder / "审看.mp4", fps, frames, size=size)
        extra = []
        if p["profile"] == "master" or is_semantic(style, view):
            extra = compose_navigation(folder, view, style, clock)

        if p["profile"] == "master":
            from production_check import verify_titles

            verify_titles(root, folder / "审看.mp4", view)

        table = load(folder / "实际.json")
        require(isinstance(table, list), "实轨日志应为数组")
        check_timeline(load(brief), root, table)
        ids = [row["id"] for row in load(plan) if row["pick"] != "hold"]
        require(ids == [row["id"] for row in table], "实轨镜头与分镜不符")
        if is_semantic(style, view):
            from opening_fit import compose_check

            return extra + compose_check(root, p, style, clock, view, digest)
        if load(folder / "版式.json")[view].get("variant") == "b":
            from layout_delivery import check_movie

            check_movie(folder, root / "底片.mp4", p["profile"], fps, frames, digest)
            return extra + [view + "/局部.json"]
        return extra
    elif kind == "review":
        listening = (
            dialogue_evidence(root, p, digest, view) if p["profile"] == "master" else []
        )
        static = load(folder / "静止.json")
        require(isinstance(static, list), "静止.json 应按镜头记录秒数数组")
        cmd = [
            sys.executable,
            str(Path(__file__).with_name("audit_coverage.py")),
            "--media",
            folder / "审看.mp4",
            "--review",
            folder / "核对.json",
            "--brief",
            brief,
            "--plan",
            plan,
            "--approval",
            approval,
            "--table",
            folder / "实际.json",
            "--static",
            ",".join(map(str, static)),
        ]
        result = subprocess.run(cmd, text=True, capture_output=True, check=False)
        require(result.returncode == 0, result.stdout + result.stderr)
        from project_review import report_check

        report_check(folder / "验收.md", load(folder / "核对.json"))
        return listening
    else:
        raise ValueError("未知阶段 " + kind)
    return []
