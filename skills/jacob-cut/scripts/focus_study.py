"""Isolated comparison of permanent and alternating speakers with the same manual shot plan."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from audit_board import planes
from check_plan import require
from compose_candidate import visible_area
from layout_render import audit_aperture
from PIL import Image
from portrait_study import (
    FORMS,
    PLATFORMS,
    audio_id,
    geometry,
    inspect,
    plates,
    render,
    source,
)
from shadow import launch, sha
from workflow_dependencies import lock
from workflow_project import load, save

FOCUS_HASH = "6ab421a3f5e364667b92b7dacd2ff7225babc9793151da565327ae271c248ea8"
FOCUS_LAYOUT = "991f6757c83077327c820ac8b607be18dd3937e2"


def validate(plan, change, n, window):
    require(
        change["study"] == "focus-trial-v1"
        and change["approval"] is False
        and change["frames"] == n
        and change["illustration"] == window,
        "试排方案或图解窗口有变",
    )
    for k in ("canvas", "safe", "profile", "platform", "radius", "form"):
        require(change[k] == plan[k], "试排两组几何设置不同 " + k)
    a, b = window
    parts = change["parts"]
    require(
        0 < a < b < n
        and [r["span"] for r in parts] == [[0, a], [a, b], [b, n]]
        and [r["motion"] for r in parts] == ["camera", "drawing", "camera"],
        "讲者和画笔必须分段出现",
    )
    regs = plan["regions"]
    require(parts[0]["regions"] == parts[2]["regions"] == regs, "讲者移位")
    x, _, w, _ = regs["board"]
    _, y, _, h = regs["summary"]
    main = {k: regs[k] for k in ("nav", "board", "caption")}
    require(
        parts[1]["regions"] == {**main, "summary": [x, y, w, h]},
        "图解与讲者同时出现或文字区错位",
    )


def schedule(layout, view, form, profile, n, window):
    plan = geometry(layout, view, form, profile)
    script = layout / "scripts/focus_trial.py"
    require(sha(script) == FOCUS_HASH, "更换了人物调度脚本，先核对新几何")
    a, b = window
    change = json.loads(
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
                "--frames",
                str(n),
                "--start",
                str(a),
                "--stop",
                str(b),
            ]
        )
    )
    validate(plan, change, n, window)
    return {**plan, "focus": change}


def same_words(original, new):
    def text(row):
        return [(k, word) for k, word, _ in row["labels"]]

    require(
        len(original) == len(new)
        and all(
            a["span"] == b["span"] and text(a) == text(b) for a, b in zip(original, new)
        ),
        "两个版本台词、讲解文字或帧位不一致",
    )


def compare(movie, reference, plan, log):
    """Every frame must match its control outside the speaker row and its actual plate inside it."""
    n = plan["focus"]["frames"]
    a, b = plan["focus"]["illustration"]
    w, h = plan["canvas"]
    width = 540
    height = round(h * width / w)
    scale = width / w

    def area(box, pad=0):
        x, y, bw, bh = box
        return (
            slice(round(y * scale) - pad, round((y + bh) * scale) + pad),
            slice(round(x * scale) - pad, round((x + bw) * scale) + pad),
        )

    regs = plan["regions"]
    strip = plan["focus"]["parts"][1]["regions"]["summary"]
    # Include the last camera edge and leave a few pixels for chroma resampling.
    margin = area(strip, 6)
    camera = area(regs["camera"])
    band = area(strip)
    art = area(regs["board"])
    caption = area(regs["caption"])
    targets = {}
    for row in log:
        if a <= row["span"][0] < b:
            path = movie.parent / row["file"]
            require(sha(path) == row["sha256"], "底板变化")
            with Image.open(path) as im:
                targets[row["span"][0]] = np.asarray(
                    im.convert("L").resize((width, height), Image.Resampling.BOX),
                    dtype=np.int16,
                )
    bad = []
    peaks = {"outside": 0, "drawing": 0, "caption": 0, "hidden": 0, "speaker_area": 0}
    samples = []
    with planes(movie, width, height) as read, planes(reference, width, height) as old:
        for i in range(n):
            image = read()
            other = old()
            delta = np.abs(image - other)
            hidden = a <= i < b
            errors = {
                "drawing": float(delta[art].mean()),
                "caption": float(delta[caption].mean()),
            }
            if hidden:
                expected = targets[max(t for t in targets if t <= i)]
                errors["hidden"] = float(
                    np.abs(image[camera] - expected[camera]).mean()
                )
                errors["speaker_area"] = float(
                    np.abs(image[band] - expected[band]).mean()
                )
                delta[margin] = 0
            errors["outside"] = float(delta.mean())
            for k, u in errors.items():
                peaks[k] = max(peaks[k], round(u, 4))
                if u > (6 if k in ("hidden", "speaker_area") else 2):
                    bad.append([i, k, round(u, 3)])
            if i in (0, a - 1, a, (a + b) // 2, b - 1, b, n - 1):
                samples.append(
                    {
                        "frame": i,
                        "camera": not hidden,
                        "mae": {k: round(u, 3) for k, u in errors.items()},
                    }
                )
    return {
        "frames": n,
        "compared_art_frames": b - a,
        "camera_frames": n - b + a,
        "body_window": [a, b],
        "max_luma_mae": peaks,
        "bad": bad,
        "samples": samples,
    }


def build(
    root,
    control,
    layout,
    font,
    out,
    profile="preview",
    views=PLATFORMS,
    forms=FORMS,
    *,
    number_map=None,
    number_control=None,
):
    current, sheet, original, base, shot, chapters, runs = source(root, profile)
    old = load(control / "试排摘要.json")
    board = runs["broll"] / "overlay.mov"
    require(
        current["approval"] is False
        and old["approval"] is False
        and old["profile"] == profile
        and old["source"] == sha(base)
        and old["board"] == sha(board)
        and old["font"] == sha(font)
        and old["basis"] == sha(root / "test.json")
        and old["manuscript"] == sheet,
        "参照组素材、文稿、画质或状态改变",
    )
    n = chapters["frames"]
    window = sheet["illustration"]
    face = original["crops"]["face"]
    crop = visible_area(board, *shot["size"], shot["frames"], 0)[0]
    out.mkdir(parents=True, exist_ok=False)
    result = {
        "approval": False,
        "profile": profile,
        "lock": lock(),
        "layout": FOCUS_LAYOUT,
        "script": FOCUS_HASH,
        "basis": old["basis"],
        "source": old["source"],
        "board": old["board"],
        "font": old["font"],
        "frames": n,
        "illustration": window,
        "views": {},
    }
    require(
        (number_control is None) == (number_map is None),
        "数量复验须同时提供词表和收窗对照",
    )
    manuscript = original["manuscript"]
    if number_map is not None:
        from number_cues import adjusted, compare_labels

        manuscript, edit, baseline = adjusted(
            root, runs, manuscript, number_control, number_map
        )
        result["counts"] = edit
    for view in views:
        for form in forms:
            key = view + "/" + form
            prior = control / key
            ref = prior / "审看.mp4"
            info = old["views"][key]
            require(
                info["media"] == sha(ref)
                and info["audio"] == audio_id(ref)
                and not load(prior / "人物复验.json")["bad_frames"]
                and not load(prior / "图文复验.json")["bad_frames"],
                "对照组文件或技术记录错误",
            )
            plan = schedule(layout, view, form, profile, n, window)
            require(
                load(prior / "试排坐标.json")
                == {k: v for k, v in plan.items() if k != "focus"},
                "常驻人物版本的坐标与预设不符",
            )
            dst = out / key
            dst.mkdir(parents=True)
            save(dst / "动静分段.json", plan["focus"])
            if number_map is not None:
                plan["omit_prompts"] = edit["omit_prompts"]
            log = plates(dst, font, plan, sheet, manuscript, chapters)
            if number_map is None:
                same_words(load(prior / "逐句落位.json"), log)
            else:
                prior = number_control / key
                ref = prior / "审看.mp4"
                control_info = baseline["views"][key]
                require(
                    control_info["media"] == sha(ref)
                    and control_info["audio"] == info["audio"] == audio_id(ref)
                    and control_info["control"] == info["media"]
                    and load(prior / "动静分段.json") == plan["focus"],
                    "数字复验的对照文件与原收窗计划不同",
                )
                spans = compare_labels(load(prior / "逐句落位.json"), log, edit, n)
                save(
                    dst / "数字位置.json",
                    {
                        "approval": False,
                        "changed": spans,
                        "omitted_prompts": edit["omit_prompts"],
                        "control": control_info["media"],
                    },
                )
            movie = render(dst, plan, n, shot, face, base, board, ref, crop)
            points = sorted(
                {
                    0,
                    n - 1,
                    window[0] - 1,
                    window[1] - 1,
                    *current["results"][view]["input_frames"],
                    *[row["span"][0] for row in log],
                }
            )
            target = (*plan["regions"]["camera"], plan["radius"])
            avatar = audit_aperture(
                movie, base, target, face, n, set(points), hidden=window
            )
            save(dst / "讲者实测.json", avatar)
            require(
                not avatar["bad_frames"],
                "人物实测失败 " + str(avatar["bad_frames"][:4]),
            )
            actual = inspect(movie, plan, log, points, n, window)
            save(dst / "图文实测.json", actual)
            require(
                not actual["bad_frames"],
                "图文变化或切点不符 " + str(actual["bad_frames"][:4]),
            )
            proof = compare(movie, ref, plan, log)
            save(dst / "同帧复核.json", proof)
            require(
                not proof["bad"], "收窗或其他区域与预期不同 " + str(proof["bad"][:4])
            )
            save(
                dst / "review.json",
                {
                    "schema": 1,
                    "media": str(movie.resolve()),
                    "fps": "30",
                    "frames": n,
                    "cover": 0,
                    "size": plan["canvas"],
                    "check_frames": points,
                    "expected_sha": sha(movie),
                },
            )
            report = launch("cut-review", dst / "review.json", dst / "check")
            require(report["status"] == "awaiting_review", "实片技术检查未通过")
            result["views"][key] = {
                "control": sha(ref),
                "media": sha(movie),
                "audio": audio_id(movie),
                "points": points,
                "box": target,
                "safe": plan["safe"],
                "status": report["status"],
                "review": report["run"],
                "changes": actual["changes"],
                "peaks": proof["max_luma_mae"],
                "visible": avatar["visible_frames"],
                "hidden": proof["compared_art_frames"],
            }
            save(out / "收窗对照.json", result)
            print(view, form, proof["max_luma_mae"], flush=True)
    require(
        len({r["audio"] for r in result["views"].values()}) == 1,
        "不同画幅或构图的声音不一致",
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("root", "control", "layout", "font", "out"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--profile", choices=["preview", "master"], default="preview")
    parser.add_argument("--number-map", type=Path)
    parser.add_argument("--number-control", type=Path)
    build(**vars(parser.parse_args()))
