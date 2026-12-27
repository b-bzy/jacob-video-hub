"""Phone inset comparison on locked rehearsals. Camera, microphone, script and timing stay fixed."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from audit_board import planes
from compose_candidate import visible_area
from check_plan import require
from layout_render import audit_aperture, rounded_mask
from rehearsal_evidence import restore_runs
from review_container import DROP_CHAPTERS, check_av
from shadow import launch, sha
from workflow_project import load, save
from workflow_dependencies import lock

PIN = "4630d92bef96ee81c73351c7bf17358b3179c9803d73d9f4aed34816b50c9a30"
LAYOUT = "e8536ab07c2e3f87ddd623e4f4eb889ad2b58161"
PLATFORMS = {"vertical": "douyin", "xiaohongshu": "xiaohongshu"}
FORMS = ("right", "stack")


def audio_id(p):
    return (
        subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                p,
                "-map",
                "0:a:0",
                "-c:a",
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


def geometry(layout, view, form, profile):
    script = layout / "scripts/safe_trial.py"
    require(sha(script) == PIN, "试排脚本变化，请重新核对预留范围")
    data = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                script,
                "--platform",
                PLATFORMS[view],
                "--form",
                form,
                "--profile",
                profile,
            ]
        )
    )
    require(
        data["platform"] == PLATFORMS[view]
        and data["form"] == form
        and data["profile"] == profile
        and data["approval"] is False,
        "试排类型不符",
    )
    return data


def overflow(rect, safe):
    x, y, w, h = rect
    l, t, r, b = safe
    return [max(0, l - x), max(0, t - y), max(0, x + w - r), max(0, y + h - b)]


def source(root, profile):
    run = restore_runs(root)
    current = load(root / "test.json")
    sheet = load(root / "稿件核对.json")
    plan = load(run["layout"] / "request.json")
    base = root / "speech.mp4"
    require(
        current["profile"] == profile and plan == load(root / "layout.json"),
        "来源规格或布局与运行版本不符",
    )
    shot = load(run["broll"] / "input.json")
    require(shot == load(root / "shot.json"), "试排不可更换已核的笔路")
    require(
        sha(base) == load(run["mix"] / "run.json")["sources"]["source"],
        "人物或原声源文件已更换",
    )
    require(
        not shot["title"]
        and sheet["illustration"] == [shot["start"], shot["start"] + shot["frames"]],
        "图解与稿件入出帧不一致",
    )
    chapters = load(root / "chapters.json")
    sub = load(run["subtitle"] / "request.json")
    require(
        chapters["fps"] == "30" and chapters["frames"] == sheet["cues"][-1][2],
        "只支持已对照的 30 fps 话稿",
    )
    require(
        [[round(x["start"] * 30), round(x["end"] * 30), x["text"]] for x in sub["cues"]]
        == [c[1:] for c in sheet["cues"]],
        "台词或时段与字幕版本不一致",
    )
    require(
        plan["manuscript"]["timing"]["in"] == shot["start"]
        and plan["manuscript"]["timing"]["out"] == sum([shot["start"], shot["frames"]]),
        "图解和文稿不一致",
    )
    if sheet["id"] == "S08":
        from workflow_dependencies import BASE

        require(
            chapters == load(BASE / "examples/handoff/chapters.json"),
            "原稿和章节不一致",
        )
        require(
            sheet == {k: v for k, v in current["timing"].items() if k != "focus"},
            "试排与对稿记录不一致",
        )
        require(
            sheet["focus_frame"]
            == sheet["anchor"]["frame"]
            == plan["handoff_frame"]
            == plan["manuscript"]["timing"]["focus"]
            and sheet["anchor"]["approval"] is False,
            "售前词首和高亮不符",
        )
    else:
        from rehearse_source import assemble

        require(sha(root / "recipe.json") == current["recipe"], "来源配方已更换")
        raw = load(run["roughcut"] / "output/result.json")
        _, clock, _, _, manuscript, mapping = assemble(
            load(root / "recipe.json"), raw, profile
        )
        require(
            chapters == clock and sheet == mapping and manuscript == plan["manuscript"],
            "原录屏词组、章节或高亮偏移",
        )
    return current, sheet, plan, base, shot, chapters, run


def summary(recipe, at):
    if "sequence" in recipe:
        m = next(item for item in reversed(recipe["sequence"]) if item["at"] <= at)
        if m["active"]:
            return m["rows"][m["active"] - 1]
        parts = m["heading"].split(" · ", 1)
        return parts if len(parts) == 2 else [m["heading"], ""]
    return recipe["roles"][int(at >= recipe["timing"]["focus"])]


def paper(w, h):
    tiny = Image.new("RGB", (108, round(h * 108 / w)))
    for i in range(tiny.width):
        for j in range(tiny.height):
            warm = max(0, 1 - ((i + 2) ** 2 + (j + 10) ** 2) ** 0.5 / 78)
            cool = max(
                0, 1 - ((i - 91) ** 2 + (j - tiny.height - 13) ** 2) ** 0.5 / 104
            )
            tiny.putpixel(
                (i, j),
                (
                    round(251 - 81 * cool - 2 * warm),
                    round(249 - 34 * cool - 16 * warm),
                    round(241 - 48 * cool - 45 * warm),
                ),
            )
    return tiny.resize((w, h), Image.Resampling.BICUBIC)


def make_plate(bg, font, plan, at, recipe, chapters, cues):
    im = bg.copy()
    c = ImageDraw.Draw(im)
    scale = im.width / 1080
    region = plan["regions"]
    drawing = False
    if "focus" in plan:
        phase = next(p for p in plan["focus"]["parts"] if p["span"][0] <= at < p["span"][1])
        drawing = phase["motion"] == "drawing"
        region = phase["regions"]
    boxes = []

    def px(v):
        return round(v * scale)

    def label(name, string, cy, size, color, weight=False, alignment="center", pad=0):
        if not string:
            return
        x, y, w, h = region[name]
        fontobj = ImageFont.truetype(str(font), px(size), index=2 if weight else 0)
        a, b, r, d = c.textbbox((0, 0), string, font=fontobj)
        u = x + px(pad) if alignment == "left" else x + (w - r + a) // 2
        v = y + h // 2 + px(cy) - (d - b) // 2
        rect = [u, v, r - a, d - b]
        require(
            not any(overflow(rect, [x, y, x + w, y + h]))
            and not any(overflow(rect, plan["safe"])),
            f"{name} 文字溢出 {string}",
        )
        c.text((u - a, v - b), string, font=fontobj, fill=color)
        boxes.append([name, string, rect])

    pine = "#075B46"
    ink = "#1C3931"
    n = max(i for i, a in enumerate(chapters) if round(a["start"] * 30) <= at)
    x, y, w, h = region["nav"]
    for k in range(len(chapters)):
        u = x + k * px(48)
        c.rounded_rectangle(
            (u, y + h // 2 - px(3), u + px(38), y + h // 2 + px(3)),
            radius=px(3),
            fill=pine if k == n else "#CFD8CF",
        )
    label(
        "nav",
        chapters[n]["name"],
        0,
        34,
        "#426456",
        False,
        "left",
        len(chapters) * 48 + 13,
    )
    head, sub = summary(recipe, at)
    title_size = min(116, 440 // max(1, len(head.replace(" ", ""))))
    align = "center" if drawing else "left"
    pad = 18 if plan["form"] == "stack" and not drawing else 0
    label("summary", head, -46 if sub else 0, title_size, pine, True, align, pad)
    hide_prompt = any(
        item["span"][0] <= at < item["span"][1] and [head, sub] == [item["role"], item["text"]]
        for item in plan.get("omit_prompts", [])
    )
    if not hide_prompt:
        label("summary", sub, 75, 55, ink, False, align, pad + 4)
    t = recipe["timing"]
    if at < t["in"] or at >= t["out"]:
        initial = at < t["in"]
        upper, lower = recipe["opening" if initial else "closing"]
        label("board", upper, -59, 62, ink)
        if not initial or at >= t["opening_line2"]:
            label("board", lower, 60, min(86, 790 // len(lower)), pine, True)
    label("caption", next(c[3] for c in cues if c[1] <= at < c[2]), 0, 49, "#30473F")
    return im, boxes


def plates(dst, font, plan, sheet, recipe, chapters):
    t = recipe["timing"]
    n = chapters["frames"]
    changes = {
        0,
        n,
        t["opening_line2"],
        t["in"],
        t["out"],
        *[a[1] for a in sheet["cues"]],
        *[round(c["start"] * 30) for c in chapters["chapters"]],
    }
    changes.update(
        [p["at"] for p in recipe["sequence"]]
        if recipe.get("sequence")
        else [t["focus"]]
    )
    cuts = sorted(changes)
    require(cuts[0] == 0 and cuts[-1] == n, "试排正文时间越界")
    bg = paper(*plan["canvas"])
    log = []
    rows = ["ffconcat version 1.0"]
    for a, b in zip(cuts, cuts[1:]):
        im, words = make_plate(
            bg, font, plan, a, recipe, chapters["chapters"], sheet["cues"]
        )
        path = dst / f"plate-{a}.png"
        im.save(path)
        rows.extend(
            [f"file {path.name}", "option framerate 30", f"duration {(b - a) / 30:.9f}"]
        )
        log.append(dict(span=[a, b], file=path.name, sha256=sha(path), labels=words))
    rows.extend([f"file {path.name}", "option framerate 30"])
    (dst / "plates.ffconcat").write_text("\n".join(rows) + "\n")
    save(dst / "逐句落位.json", log)
    return log


def render(dst, plan, n, shot, face, base, art, audio, crop):
    x, y, side, other = plan["regions"]["camera"]
    require(side == other and face[2] == face[3], "真实人物源或窗体非正方形")
    sx, sy, sw, sh = face
    left, top, bw, bh = plan["regions"]["board"]
    start, end = shot["start"], shot["start"] + shot["frames"]
    rounded_mask(dst / "mask.png", side, plan["radius"])
    show = ""
    if "focus" in plan:
        require(plan["focus"]["illustration"] == [start, end], "人物入退场与图解不符")
        show = f":enable='not(between(n,{start},{end - 1}))'"
    graph = [
        f"[0:v]fps=30,trim=end_frame={n},format=yuv444p[plate]",
        f"[1:v]crop={sw}:{sh}:{sx}:{sy}:exact=1,scale={side}:{side}:flags=lanczos,setsar=1,format=yuv444p[person]",
        "[2:v]format=gray[alpha]",
        "[person][alpha]alphamerge[portrait]",
        f"[plate][portrait]overlay={x}:{y}:format=yuv444:shortest=1{show}[board]",
        f"[3:v]{crop}scale={bw}:{bh}:force_original_aspect_ratio=decrease:flags=lanczos,setsar=1,setpts=PTS-STARTPTS+{start}/30/TB[pic]",
        f"[board][pic]overlay=x={left}+({bw}-w)/2:y={top}+({bh}-h)/2:format=yuv444:eof_action=pass:repeatlast=0:enable='between(n,{start},{end - 1})'[v]",
    ]
    movie = dst / "审看.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            dst / "plates.ffconcat",
            "-i",
            base,
            "-i",
            dst / "mask.png",
            "-i",
            art,
            "-i",
            audio,
            "-filter_complex",
            ";".join(graph),
            "-map",
            "[v]",
            "-map",
            "4:a:0",
            *DROP_CHAPTERS,
            "-c:v",
            "libx264",
            "-threads",
            "5",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            movie,
        ],
        check=True,
    )
    check_av(movie)
    require(audio_id(audio) == audio_id(movie), "对照组声音改变")
    return movie


def inspect(movie, plan, log, points, frame_count, window):
    w, h = plan["canvas"]
    height = round(h * 540 / w)

    def area(box):
        x, y, a, b = box
        return (
            slice(round(y * 540 / w), round((y + b) * 540 / w)),
            slice(round(x * 540 / w), round((x + a) * 540 / w)),
        )

    regions = {k: area(v) for k, v in plan["regions"].items() if k != "camera"}
    plates = {}
    for row in log:
        path = movie.parent / row["file"]
        require(sha(path) == row["sha256"], "文字底图有变化")
        with Image.open(path) as image:
            plates[row["span"][0]] = np.asarray(
                image.convert("L").resize((540, height), Image.Resampling.BOX),
                dtype=np.int16,
            )
    active = []
    details = []
    bad = []
    peaks = {k: 0 for k in regions}
    last = None
    transitions = {name: [0] for name in ("nav", "summary", "caption")}
    wanted = {name: [0] for name in transitions}
    for prev, now in zip(log, log[1:]):
        for key in wanted:
            if [x for x in prev["labels"] if x[0] == key] != [
                x for x in now["labels"] if x[0] == key
            ]:
                wanted[key].append(now["span"][0])
    with planes(movie, 540, height) as read:
        for i in range(frame_count):
            image = read()
            expected = plates[max(k for k in plates if k <= i)]
            errors = {}
            for name, box in regions.items():
                delta = abs(image[box] - expected[box])
                if name == "board":
                    count = int(np.sum(delta > 42))
                    if count >= 24:
                        active.append(i)
                    if window[0] <= i < window[1]:
                        continue
                if name in wanted and last is not None:
                    if np.sum(abs(image[box] - last[box]) > 42) >= 24:
                        transitions[name].append(i)
                error = round(float(np.mean(delta)), 3)
                peaks[name] = max(peaks[name], error)
                errors[name] = error
                if error > 7:
                    bad.append([i, name, error])
            if i in points:
                details.append(dict(frame=i, board_pixels=count, mae=errors))
            last = image
    if active != list(range(*window)):
        bad.append(["图解", sorted(set(active) ^ set(range(*window)))[:15]])
    for k in wanted:
        if transitions[k] != wanted[k]:
            bad.append([k, "切换时点不一致", transitions[k][:24], wanted[k]])
    return dict(
        frames=frame_count,
        measured=[active[0], active[-1] + 1] if active else None,
        peak_error=peaks,
        changes=transitions,
        expected=wanted,
        bad_frames=bad,
        samples=details,
    )


def build(root, layout, font, out, profile="preview", forms=FORMS, views=PLATFORMS):
    current, sheet, original, base, shot, chapters, runs = source(root, profile)
    require(
        sha(font) == load(runs["broll"] / "run.json")["objects"]["font"],
        "试排字体与原片不符",
    )
    out.mkdir(parents=True, exist_ok=False)
    board = runs["broll"] / "overlay.mov"
    crop = visible_area(board, *shot["size"], shot["frames"], 0)[0]
    face = original["crops"]["face"]
    n = chapters["frames"]
    results = dict(
        layout=LAYOUT,
        layout_script=PIN,
        cut=lock(),
        source=sha(base),
        board=sha(board),
        font=sha(font),
        basis=sha(root / "test.json"),
        manuscript=sheet,
        profile=profile,
        approval=False,
        views={},
    )
    for name in views:
        audio = root / profile / name / "审看.mp4"
        prev = current["results"][name]
        require(
            sha(audio) == prev["sha256"] and prev["status"] == "awaiting_review",
            "声画参照不对应",
        )
        ref = load(root / profile / name / "版式.json")[name]
        for form in forms:
            dest = out / name / form
            dest.mkdir(parents=True, exist_ok=False)
            plan = geometry(layout, name, form, profile)
            save(dest / "试排坐标.json", plan)
            regions = plan["regions"]
            old = {
                k: [ref[k][f] for f in ("x", "y", "w", "h")]
                for k in ("progress_bar", "subtitle", "b")
            }
            previous = {k: overflow(v, plan["safe"]) for k, v in old.items()}
            new = {k: overflow(v, plan["safe"]) for k, v in regions.items()}
            require(not any(any(v) for v in new.values()), "试排区域进入遮挡预留")
            log = plates(dest, font, plan, sheet, original["manuscript"], chapters)
            movie = render(dest, plan, n, shot, face, base, board, audio, crop)
            points = sorted(
                set(prev["input_frames"] + [row["span"][0] for row in log] + [n - 1])
            )
            avatar = audit_aperture(
                movie, base, (*regions["camera"], plan["radius"]), face, n, set(points)
            )
            save(dest / "人物复验.json", avatar)
            require(not avatar["bad_frames"], "人物与原版不同步或圆角错误")
            measured = inspect(movie, plan, log, points, n, sheet["illustration"])
            save(dest / "图文复验.json", measured)
            require(
                not measured["bad_frames"],
                "图文与分镜时点不符 " + str(measured["bad_frames"][:3]),
            )
            save(
                dest / "review.json",
                dict(
                    schema=1,
                    media=str(movie.resolve()),
                    fps="30",
                    frames=n,
                    cover=0,
                    size=plan["canvas"],
                    check_frames=points,
                ),
            )
            report = launch("cut-review", dest / "review.json", dest / "check")
            require(report["status"] == "awaiting_review", "视听文件检查未通过")
            key = name + "/" + form
            results["views"][key] = dict(
                media=sha(movie),
                audio=audio_id(movie),
                status=report["status"],
                frames=n,
                box=regions["camera"],
                safe=plan["safe"],
                baseline_overflow=previous,
                trial_overflow=new,
                review=report["run"],
                measured=measured["measured"],
                changes=measured["changes"],
            )
            save(out / "试排摘要.json", results)
            print(
                key, plan["canvas"], regions["camera"], measured["changes"], flush=True
            )
    require(
        len({x["audio"] for x in results["views"].values()}) == 1, "两种画幅音轨不一致"
    )
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ["root", "layout", "font", "out"]:
        p.add_argument(key, type=Path)
    p.add_argument("--profile", choices=["preview", "master"], default="preview")
    args = p.parse_args()
    build(**vars(args))
