"""Versioned standalone trial of lock140. Never prepend a window or grant approval."""

import argparse
import json
import math
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from head_media import check_master, digest, need, validate_clip

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts/opening_zoom.py"
ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    ArithmeticError,
    OSError,
    subprocess.SubprocessError,
)


def load(path):
    def unique(pairs):
        data = {}
        for key, value in pairs:
            need(key not in data, "重复字段 " + key)
            data[key] = value
        return data

    return json.loads(
        Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique
    )


def write(file, content):
    with file.open("x", encoding="utf-8") as out:
        json.dump(content, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")


def validate(rule, val, where):
    expected = {
        "integer": int,
        "object": dict,
        "string": str,
        "boolean": bool,
        "array": list,
    }[rule["type"]]
    need(type(val) is expected, where + " 类型不符")
    if "enum" in rule:
        need(val in rule["enum"], where + " 不支持该值")
    if expected is dict:
        for key in rule["required"]:
            need(key in val, where + " 缺 " + key)
        for key, item in val.items():
            need(key in rule["properties"], where + " 未声明 " + key)
            validate(rule["properties"][key], item, where + "." + key)
    elif expected is list:
        need(len(val) >= rule["minItems"], where + " 缺检查帧")
        for i, entry in enumerate(val):
            validate(rule["items"], entry, where + "[" + str(i) + "]")
    elif expected is str:
        need(
            len(val.strip()) >= rule["minLength"]
            and ("pattern" not in rule or re.fullmatch(rule["pattern"], val)),
            where + " 缺值或格式错误",
        )
    elif expected is int:
        need(val >= rule.get("minimum", 0), where + " 数值不足")


def schema(key, obj):
    validate(load(ROOT / "schemas" / (key + ".json")), obj, key)


def package():
    return {
        str(p.relative_to(ROOT)): digest(p)
        for mask in (
            "scripts/*.py",
            "presets/*.json",
            "schemas/*.json",
            "references/*.md",
            "manifest.json",
            "SKILL.md",
            "examples/index.json",
            "examples/local.json",
        )
        for p in sorted(ROOT.glob(mask))
    }


def runtime():
    import PIL

    return {
        "python": platform.python_version(),
        "pillow": PIL.__version__,
        **{
            tool: subprocess.check_output([tool, "-version"], text=True).splitlines()[0]
            for tool in ("ffmpeg", "ffprobe")
        },
    }


def prepare(req, source=None):
    schema("input", req)
    src = Path(source or req["source"]).resolve(strict=True)
    need(digest(src) == req["source_sha256"], "正文文件已替换，需重新选版")
    preset = ROOT / "presets" / (req["preset"] + ".json")
    speed = Fraction(req["fps"])
    need(1 <= speed <= 120, "帧率范围错误")
    timing = load(preset)["timing"]
    stop = Fraction(str(timing["releaseEnd"]))
    need(
        math.ceil(speed * stop) <= req["frames"] <= req["body_frames"],
        "片头太短或超出正文",
    )
    check_master(src, req)
    return src, preset


def points(req):
    fps = Fraction(req["fps"])
    stop = req["frames"]
    moments = (
        [0, 0.1, 0.22, 0.8, 1, 1.1, 1.2, 1.27, 1.33, 1.5, 2]
        if req["preset"].endswith("1.5s")
        else [0, 0.1, 0.4, 0.8, 2.5, 3.63, 4.3, 4.6, 5, 5.45, 6]
    )
    if req["preset"] == "lock140-3s":
        moments = [v * 3 / 5.45 for v in moments]
    return sorted(
        {min(stop - 1, round(Fraction(str(v)) * fps)) for v in moments}
        | {stop - 1}
        | {
            min(stop - 1, round(Fraction(str(v)) * fps))
            for v in load(ROOT / "presets" / (req["preset"] + ".json"))[
                "timing"
            ].values()
        }
    )


def output(req, src, preset, movie):
    need(digest(src) == req["source_sha256"], "片头制作期间正文变化")
    from head_media import verify_picture

    count = validate_clip(src, movie, req)
    checks = points(req)
    errors = verify_picture(src, movie, preset, Fraction(req["fps"]), checks)
    result = {k: v for k, v in req.items() if k != "source"}
    result.update(
        schema=2,
        asset="head.mp4",
        status="awaiting_review",
        approval=False,
        delivery=False,
        asset_sha256=digest(movie),
        preset_sha256=digest(preset),
        renderer_sha256=digest(ENGINE),
        audio_packets=count,
        check_frames=checks,
        rgb_mae_milli=errors,
    )
    schema("output", result)
    return result


def plan(result):
    return {
        "in": 0,
        "out": float(result["frames"] / Fraction(result["fps"])),
        "asset": result["asset"],
        "mode": "replace",
        "effect": result["preset"],
        "asset_sha256": result["asset_sha256"],
        "source_sha256": result["source_sha256"],
        "check_frames": result["check_frames"],
    }


def run(req, folder, parent=None):
    folder = folder.resolve()
    need(not folder.is_relative_to(ROOT), "请在技能包外新建目录")
    folder.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    write(folder / "request.json", req)
    from trial_io import revision

    rec = {
        "commit": revision(),
        "id": "run-" + uuid4().hex,
        "time": datetime.now(timezone.utc).isoformat(),
        "parent": parent,
        "status": "failed",
        "approval": False,
        "delivery": False,
        "cwd": str(Path.cwd()),
        "request": digest(folder / "request.json"),
        "module": load(ROOT / "manifest.json")["name"],
        "version": load(ROOT / "manifest.json")["version"],
        "command": list(sys.argv),
        "replay": ["python3", "scripts/run.py", "replay", str(folder), "NEW"],
        "package": package(),
    }
    try:
        src, preset = prepare(req)
        rec["environment"] = runtime()
        movie = folder / "head.mp4"
        cmd = [
            sys.executable,
            ENGINE,
            src,
            "-o",
            movie,
            "--preset",
            preset,
            "--seconds",
            str(float(req["frames"] / Fraction(req["fps"]))),
        ]
        rec["render"] = list(map(str, cmd))
        proc = subprocess.run(cmd, text=True, capture_output=True)
        need(proc.returncode == 0, "片头渲染失败 " + proc.stderr[-360:])
        result = output(req, src, preset, movie)
        need(package() == rec["package"], "片头模块或预设发生变化")
        write(folder / "result.json", result)
        write(folder / "片头.json", plan(result))
        rec.update(
            status=result["status"],
            outputs={p.name: digest(p) for p in sorted(folder.iterdir())},
        )
    except ERRORS as e:
        rec["error"] = str(e)
        raise
    finally:
        rec["elapsed_seconds"] = round(time.monotonic() - started, 4)
        write(folder / "record.json", rec)
    return rec


def verify(folder, source=None):
    rec = load(folder / "record.json")
    manifest = load(ROOT / "manifest.json")
    need(
        rec["status"] == "awaiting_review"
        and rec["approval"] is False
        and rec["delivery"] is False
        and rec["module"] == manifest["name"]
        and rec["version"] == manifest["version"]
        and rec["package"] == package(),
        "恢复正确版本的完整片头试样，不能继承确认",
    )
    need(
        set(rec["outputs"])
        == {"request.json", "head.mp4", "head.mp4.json", "result.json", "片头.json"},
        "片头交接清单不完整",
    )
    for p, key in rec["outputs"].items():
        need(digest(folder / p) == key, "片头交接物发生变化 " + p)
    need(rec["request"] == digest(folder / "request.json"), "请求变化")
    req = load(folder / "request.json")
    src, preset = prepare(req, source or Path(rec["cwd"]) / req["source"])
    result = output(req, src, preset, folder / "head.mp4")
    need(
        result == load(folder / "result.json")
        and plan(result) == load(folder / "片头.json"),
        "片头与原片或交接记录不同",
    )
    return rec, req, result


def review(rec, result, check):
    schema("review", check)
    need(
        check["run_id"] == rec["id"]
        and all(check[k] == result[k] for k in ("source_sha256", "asset_sha256")),
        "复核不属于这次片头",
    )
    seen = check["checked_frames"]
    need(
        seen == sorted(set(seen)) and seen[-1] < result["frames"],
        "抽查位置重复、越界或乱序",
    )
    if check["decision"] == "reviewed":
        need(set(points(result)) <= set(seen), "缺少变焦关键帧的实看记录")
    if check["decision"] in ("exclude", "revise"):
        need(bool(check.get("retest", "").strip()), "须说明修复或复测方法")
    return {
        "decision": check["decision"],
        "run_id": rec["id"],
        "approval": False,
        "delivery": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="action", required=True)
    for cmd in ("validate", "run", "verify", "replay", "compare", "check-review"):
        q = subs.add_parser(cmd)
        q.add_argument("first", type=Path)
        if cmd in ("run", "compare", "replay", "check-review"):
            q.add_argument("second", type=Path)
        if cmd not in ("run", "validate"):
            q.add_argument("--source", type=Path)
    args = p.parse_args()
    try:
        action = args.action
        if action == "validate":
            prepare(load(args.first))
            reply = {"valid": True, "approval": False}
        elif action == "run":
            reply = run(load(args.first), args.second)
        else:
            rec, req, result = verify(args.first, args.source)
            if action == "verify":
                reply = result
            elif action == "check-review":
                reply = review(rec, result, load(args.second))
            else:
                if action == "replay":
                    need(
                        rec["environment"] == runtime(),
                        "环境不同，请在新目录用 run 另做对照",
                    )
                    src = (args.source or Path(rec["cwd"]) / req["source"]).resolve()
                    run(req | {"source": str(src)}, args.second, rec["id"])
                newer, other, actual = verify(args.second, args.source)
                need(rec["id"] != newer["id"], "同一次运行不可充当重放")
                need(result == actual, "同源文件、窗口、音轨、预设或内容发生变化")
                reply = {
                    "before": rec["id"],
                    "after": newer["id"],
                    "same_media": True,
                    "same_environment": rec["environment"] == newer["environment"],
                    "approval": False,
                }
        print(json.dumps(reply, ensure_ascii=False))
    except ERRORS as e:
        p.exit(2, "退回 " + str(e) + "\n")


if __name__ == "__main__":
    main()
