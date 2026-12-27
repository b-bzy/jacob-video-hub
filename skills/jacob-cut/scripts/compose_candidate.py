"""Isolated multi-canvas preview for one illustration and a synchronized presenter crop."""

import argparse
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from check_plan import require
from manuscript import plates, word_focus
from layout_render import audit_portrait, geometry, rounded_mask
from PIL import Image, ImageDraw, ImageFont
from review_container import DROP_CHAPTERS, check_av
from shadow import launch, sha
from workflow_checks import media, subtitles
from workflow_dependencies import BASE
from workflow_project import load, save


def fit_art(bounds, width, height, *, grid=False):
    """One transparent gutter at a 768x432 reference scale, snapped outward."""
    from math import ceil, floor

    require(bounds and width > 0 and height > 0, "画布或透明轨无效")
    l, t, r, b = zip(*bounds)
    union = (min(l), min(t), max(r), max(b))
    require(
        0 <= union[0] < union[2] <= width and 0 <= union[1] < union[3] <= height,
        "透明内容越过源画布",
    )
    if grid:
        step = Fraction(min(width, height), 54)
        left, top = [floor((v // step - 1) * step) for v in union[:2]]
        right, bottom = [ceil((ceil(v / step) + 1) * step) for v in union[2:]]
    else:
        left, top, right, bottom = (
            union[0] - 8,
            union[1] - 8,
            union[2] + 8,
            union[3] + 8,
        )
    return (max(0, left), max(0, top), min(width, right), min(height, bottom))


def visible_area(path, width, height, count, title_frames):
    """Trim transparent padding only, using the union of every input frame including the pencil."""
    path = Path(path)
    bounds = []
    title = []
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-i",
        path,
        "-vf",
        "alphaextract",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "-",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        for idx in range(count):
            bb = Image.frombytes(
                "L", (width, height), proc.stdout.read(width * height)
            ).getbbox()
            if bb:
                bounds.append(bb)
                if idx < title_frames:
                    title.append(bb)
        require(
            not proc.stdout.read(1) and proc.wait() == 0 and bounds,
            "透明轨为空或解码失败",
        )
    record = path.parent / "run.json"
    policy = load(record).get("framing") if record.is_file() else None
    require(policy in (None, "art-grid-v1"), "请先核实线稿留边版本")
    if policy and bounds[len(title) :]:
        l, t, r, b = zip(*bounds[len(title) :])
        require(
            min(l) > 0 and min(t) > 0 and max(r) < width and max(b) < height,
            "笔路触边，请先核对完整笔杆",
        )
    left, top, right, bottom = fit_art(bounds, width, height, grid=bool(policy))
    if title_frames:
        require(title, "标题窗口全透明")
    else:
        title = bounds
    mid = (min(b[0] for b in title) + max(b[2] for b in title)) / 2
    return (
        f"crop={right - left}:{bottom - top}:{left}:{top},",
        (0.5 - mid / width),
        (0.5 - (mid - left) / (right - left)),
    )


def boxes(view, plan):
    if view == "horizontal":
        return plan["aroll"], plan["board"]
    if plan["variant"] == "b":
        return tuple(plan["a"]["boxes"])
    require(plan["variant"] == "a", "未知竖版")
    box = plan["a"]["boxes"][0]
    a = int(box["h"] * 0.555) // 2 * 2
    return box | {"h": a}, box | {"y": box["y"] + a + 18, "h": box["h"] - a - 18}


def subtitle_layer(srt, font, rect, fps, count, dest):
    def frame(t):
        a, b, c = t.replace(",", ".").split(":")
        return round((int(a) * 3600 + int(b) * 60 + Fraction(c)) * fps)

    w, h = rect["w"], rect["h"]
    intervals = []
    for cue in srt.read_text().strip().split("\n\n"):
        _, timing, *words = cue.splitlines()
        start, end = map(frame, timing.split(" --> "))
        text = "\n".join(words)
        image = Image.new("RGBA", (w, h))
        draw = ImageDraw.Draw(image)
        for size in range(round(h * 0.56), 17, -1):
            f = ImageFont.truetype(str(font), size)
            l, t, r, b = draw.multiline_textbbox((0, 0), text, font=f)
            if r - l <= w - 40 and b - t <= h - 18:
                break
        else:
            raise ValueError("字幕空间不足")
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 5, fill="#163634")
        draw.multiline_text(
            ((w - r - l) // 2, (h - b - t) // 2),
            text,
            fill="#FFFCF4",
            font=f,
            align="center",
        )
        intervals.append((start, end, image.tobytes()))
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgba",
        "-video_size",
        f"{w}x{h}",
        "-framerate",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "qtrle",
        "-pix_fmt",
        "argb",
        dest,
    ]
    blank = bytes(w * h * 4)
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        with process.stdin:
            for i in range(count):
                process.stdin.write(
                    next((im for a, b, im in intervals if a <= i < b), blank)
                )
        require(process.wait() == 0, "字幕轨失败")


def compose(root, out, font):
    records = {k: Path(v) for k, v in load(root / "runs.json").items()}
    for k in ("layout", "mix", "subtitle", "broll", "story"):
        run = records[k]
        manifest = load(run / "run.json")
        require(manifest["status"] not in ("blocked", "failed"), "未通过 " + k)
        for name, digest in manifest[
            "outputs" if k == "broll" else "artifacts"
        ].items():
            require(sha(run / name) == digest, "已更换 " + name)
    shot = load(records["broll"] / "input.json")
    events = load(records["broll"] / "events.json")
    layout_request = load(records["layout"] / "request.json")
    switch = layout_request.get("handoff_frame")
    chapters = load(root / "chapters.json")
    n = chapters["frames"]
    offset = shot["start"]
    end = offset + shot["frames"]
    require(0 <= offset < end <= n, "线稿区间超出正文")
    if layout_request.get("manuscript"):
        times = layout_request["manuscript"]["timing"]
        require([times["in"], times["out"]] == [offset, end], "主板与线稿区间不符")
    if layout_request.get("word_anchor"):
        checked = load(root / "稿件核对.json")
        anchor = layout_request["word_anchor"]
        require(
            checked["anchor"]
            == anchor
            == load(BASE / "examples/handoff/focus-word.json"),
            "实听记录已变化，须重新复核",
        )
        require(
            switch
            == layout_request["manuscript"]["timing"]["focus"]
            == word_focus(
                anchor,
                checked,
                shot,
                load(BASE / "examples/handoff/case.json")["master_sha256"],
            ),
            "交接帧未绑定复听时点",
        )
    elif switch is not None:
        require(
            type(switch) is int
            and 0 < switch < n
            and switch in [offset + b["frame"] for b in shot["beats"]],
            "交接帧未绑定分镜",
        )
    fps = Fraction(shot["fps"])
    require(Fraction(chapters["fps"]) == fps, "镜头与正文帧率不同")
    audio = records["mix"] / "output/混音.wav"
    srt = records["subtitle"] / "output/字幕.srt"
    base = root / "speech.mp4"
    board = records["broll"] / "overlay.mov"
    story = load(records["story"] / "output/result.json")["row"]
    beats = story["options"][0]["beats"]
    require(
        story["id"] == shot["shot"]
        and len(beats) == len(shot["beats"])
        and all(
            c["word"] == b[1] and offset + c["frame"] == round(b[0] * fps)
            for b, c in zip(beats, shot["beats"])
        ),
        "分镜版本不符",
    )
    mix = load(records["mix"] / "run.json")
    require(
        all(
            mix["sources"].get(str(records["broll"] / name))
            == sha(records["broll"] / name)
            for name in ("keys.wav", "paper.wav")
        ),
        "混音的声音事件版本不符",
    )
    require(
        load(records["mix"] / "run.json")["sources"]["source"] == sha(base),
        "人声来源与原话不符",
    )
    media(base, fps, n)
    media(audio, fps, n, video=False)
    request = load(records["mix"] / "request.json")
    require(
        request["frames"] == n
        and all(
            e["start"] == offset
            for e in request["events"]
            if e["file"]
            in {str(records["broll"] / k) for k in ("keys.wav", "paper.wav")}
        ),
        "声音事件不在同一画面入点",
    )
    media(board, fps, shot["frames"], audio=False)
    subtitles(srt, float(n / fps))
    out.mkdir(parents=True, exist_ok=False)
    save(out / "runs.json", {k: str(v) for k, v in records.items()})
    save(out / "chapters.json", chapters)
    trim, shift, trimmed_shift = visible_area(
        board, *shot["size"], shot["frames"], shot["title_frames"]
    )
    reports = {}
    for view in ("horizontal", "vertical", "xiaohongshu"):
        d = out / view
        d.mkdir()
        source = records["layout"] / view
        plan = load(source / "版式.json")[view]
        save(d / "版式.json", {view: plan})
        w, h = map(int, plan["canvas"].split("x"))
        a, b = boxes(view, plan)
        bar = plan["progress_bar"]
        sub = plan["subtitle"]
        progress = d / "进度条.mov"
        size = load(records["layout"] / "request.json")["source_size"]
        args = [
            sys.executable,
            BASE / "scripts/progress_bar.py",
            root / "chapters.json",
            "--aroll",
            "x".join(map(str, size)),
            "--profile",
            layout_request["profile"],
            "--canvas",
            view,
            "--font",
            font,
            "--output",
            progress,
            "--fps",
            str(fps),
            "--duration",
            str(float(n / fps)),
        ]
        if view != "horizontal":
            args.extend(
                ["--large-labels", "--layout-json", source / "layout.preview.json"]
            )
        subprocess.run(args, check=True)
        meta = load(progress.with_suffix(".json"))
        require(
            meta["overlay"] == bar and meta["chapters"] == chapters["chapters"],
            "章节坐标或内容不符",
        )
        subtitle_layer(srt, font, sub, fps, n, d / "字幕.mov")
        movie = d / "审看.mp4"
        cmd = ["ffmpeg", "-nostdin", "-v", "error"]
        editorial = layout_request.get("manuscript")
        if editorial:
            plate_file, focus_regions = plates(d, plan, editorial, font, n, fps)
            cmd.extend(["-f", "concat", "-safe", "0", "-i", plate_file])
        else:
            cmd.extend(["-f", "lavfi", "-i", f"color=c=0xfaf8ed:s={w}x{h}:r={fps}"])
        for path in (base, board, progress, d / "字幕.mov", audio):
            cmd.extend(["-i", path])
        graph = []
        if editorial and view == "horizontal":
            graph.append(f"[0:v]fps={fps},trim=end_frame={n}[sheet]")
        if plan.get("b"):
            crops = load(records["layout"] / "request.json")["crops"]
            ax, ay, edge, _, radius = geometry(plan)
            mask = d / "人物圆角.png"
            rounded_mask(mask, edge, radius)
            cmd.extend(["-i", mask])
            graph.append(
                "[1:v]null[face]" if editorial else "[1:v]split=3[face][proof1][proof2]"
            )
            for kind in ("face",) if editorial else ("face", "proof1", "proof2"):
                xx, yy, cw, ch = crops[kind]
                require(
                    all(type(n) is int for n in (xx, yy, cw, ch))
                    and 0 <= xx < xx + cw <= size[0]
                    and 0 <= yy < yy + ch <= size[1],
                    "证据裁切越界",
                )
                graph.append(f"[{kind}]crop={cw}:{ch}:{xx}:{yy}[{kind}crop]")
            require(crops["face"][2] == crops["face"][3], "人脸需等比正方形")
            graph.append(
                f"[facecrop]scale={edge}:{edge}:flags=lanczos,setsar=1,format=yuv444p[person];[6:v]format=gray[alpha];[person][alpha]alphamerge[avatar]"
            )
            bg = f"fps={fps},trim=end_frame={n}," if editorial else ""
            graph.append(
                f"[0:v]{bg}format=yuv444p[base444];[base444][avatar]overlay=x={ax}:y={ay}:format=yuv444:shortest=1[headed]"
            )
            if editorial:
                graph.append("[headed]null[s1]")
            regions = focus_regions if editorial else []
            for j in () if editorial else (1, 2):
                pw = a["w"]
                ph = round(crops[f"proof{j}"][3] * pw / crops[f"proof{j}"][2] / 2) * 2
                require(ph <= a["h"] * 0.43, "证据图超过预留范围")
                py = a["y"] + round(a["h"] * (0.33 if j == 1 else 0.67) - ph / 2)
                previous = "headed" if j == 1 else "proofed"
                dest = "proofed" if j == 1 else "s1"
                focus = ""
                if switch is not None:
                    op = "lt" if j == 1 else "gte"
                    focus = f",drawbox=x=0:y=0:w=iw:h=ih:color=0x087f76:t=7:enable='{op}(n,{switch})'"
                    regions.append([a["x"], py, pw, ph])
                graph.append(
                    f"[proof{j}crop]scale={pw}:{ph}:flags=lanczos,setsar=1{focus}[p{j}]"
                )
                graph.append(
                    f"[{previous}][p{j}]overlay={a['x']}:{py}:format=yuv444:shortest=1[{dest}]"
                )
            save(
                d / "局部.json",
                {
                    "regions": crops,
                    "focus": regions,
                    "handoff_frame": switch,
                    "avatar": [ax, ay, edge, edge],
                    "radius": radius,
                    "guard": plan["b"]["guard"],
                    "source": sha(base),
                },
            )

        for i, rect in enumerate((a, b, bar, sub), 1):
            if i == 1 and plan.get("b"):
                continue
            x, y, rw, rh = [rect[k] for k in ("x", "y", "w", "h")]
            prev = f"s{i - 1}" if i > 1 else ("sheet" if editorial else "0:v")
            crop = trim if i == 2 and (view == "xiaohongshu" or editorial) else ""
            if i == 2 and offset:
                crop += f"setpts=PTS-STARTPTS+{offset}*{fps.denominator}/{fps.numerator}/TB,"
            graph.append(
                f"[{i}:v]{crop}scale={rw}:{rh}:force_original_aspect_ratio=decrease:flags=lanczos,setsar=1[f{i}]"
            )
            overlay_format = ":format=yuv444" if plan.get("b") else ""
            dx = ""
            if i == 2 and shot["title_frames"] and layout_request.get("center_title"):
                fraction = trimmed_shift if crop else shift
                dx = f"+if(lt(t,{float(shot['title_frames'] / fps)}),w*{fraction},0)"
            duration_rule = (
                f"eof_action=pass:repeatlast=0:enable='gte(t,{float(offset / fps) - 1e-7})*lt(t,{float(end / fps) - 1e-7})'"
                if i == 2 and (offset or end != n)
                else "shortest=1"
            )
            graph.append(
                f"[{prev}][f{i}]overlay=x='{x}+({rw}-w)/2{dx}':y={y}+({rh}-h)/2{overlay_format}:{duration_rule}[s{i}]"
            )
        subprocess.run(
            [
                *cmd,
                "-filter_complex",
                ";".join(graph),
                "-map",
                "[s4]",
                "-map",
                "5:a:0",
                *DROP_CHAPTERS,
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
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
        check_av(movie)
        media(movie, fps, n, size=(w, h))
        moments = [
            offset - 1,
            offset,
            offset + shot["title_frames"] - 1,
            offset + shot["title_frames"],
            end - 1,
            end,
        ]
        moments.extend(offset + i for i in events["keys"][-1:])
        moments.extend(offset + b for a, b in events["paper"])
        moments.extend(
            offset + beat["frame"] + delta
            for beat in shot["beats"]
            for delta in (-1, 0)
        )
        if switch is not None:
            moments.extend((switch - 1, switch))
        if editorial:
            moments.extend(
                e["at"] + delta
                for e in editorial.get("sequence", [])
                for delta in (-1, 0)
            )
        points = sorted({i for i in moments if 0 <= i < n})
        portrait = None
        if plan.get("b"):
            portrait = audit_portrait(
                movie, base, plan, crops["face"], n, {0, n // 2, n - 1, *points}
            )
            save(d / "人物窗实测.json", portrait)
            require(
                not portrait["bad_frames"],
                f"人物窗画面与版式不符，查 {view}/人物窗实测.json",
            )
        save(
            d / "review.json",
            {
                "schema": 1,
                "media": str(movie.resolve()),
                "fps": str(fps),
                "frames": n,
                "cover": 0,
                "size": [w, h],
                "check_frames": points,
            },
        )
        review = launch("cut-review", d / "review.json", d / "check")
        reports[view] = {
            "review": review["run"],
            "status": review["status"],
            "frames": n,
            "sha256": sha(movie),
            "character": meta["style"],
            "aac_kbps": 256,
            "input_frames": points,
            "panels": [a, b],
            "portrait": portrait,
            "overlay_window": [offset, end],
            "art_trim": trim if view == "xiaohongshu" or editorial else "",
        }
        save(out / "report.json", reports)
    require(len({r["character"] for r in reports.values()}) == 1, "三版人物变化")
    require(
        not any(r["status"] == "blocked" for r in reports.values()), "审看检测有阻断项"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "output", "font"):
        p.add_argument(key, type=Path)
    args = p.parse_args()
    compose(args.root, args.output, args.font)
