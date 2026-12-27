"""Isolated candidate execution. No stage writes, no approvals, no live export."""

import argparse
import platform as system_platform
import time
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from check_plan import ERRORS, require
from layout_plan import plan_layout, vertical_layout
from workflow_checks import media, streams
from workflow_dependencies import BASE, lock, fingerprint
from workflow_project import load, save

SPECIALISTS = ("roughcut", "audio", "subtitle", "storyboard", "cut-review")


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_delivery(layout, direct):
    """Reconcile Cut’s conservative even extents with direct Layout master edges."""
    require(
        direct["profile"] == "master"
        and direct["variant"] == layout["variant"]
        and [direct["canvas"][key] for key in ("w", "h")]
        == list(map(int, layout["canvas"].split("x"))),
        "高清规格不符，请选择已核对交付宽度的 Jacob-layout",
    )

    def rect(box):
        return {k: box[k] for k in ("x", "y", "w", "h", "radius") if k in box}

    for a, b in (("stage", "stage"), ("platform_guard", "safe_area")):
        require(rect(direct[a]) == layout[b], f"{a} 高清边界不一致")
    if layout["b"]:
        require(
            rect(direct["b"]) == rect(layout["b"])
            and rect(direct["b"]["guard"]) == layout["b"]["guard"],
            "高清人物窗或净空不符",
        )
    require(len(direct["a"]["boxes"]) == len(layout["a"]["boxes"]), "正文分区数不符")
    for raw, final in zip(direct["a"]["boxes"], layout["a"]["boxes"]):
        row = rect(raw)
        for key in ("w", "h"):
            row[key] -= row[key] % 2
        require(row == final, "A 正文高清版式不符")
    for key, field in (("progress", "progress_bar"), ("subtitle", "subtitle")):
        row, safe = rect(direct[key]), layout["safe_area"]
        left = max(row["x"], safe["x"])
        right = min(row["x"] + row["w"], safe["x"] + safe["w"])
        require(
            layout[field] == dict(x=left, y=row["y"], w=right - left, h=row["h"]),
            f"{field} 高清排版不符",
        )


def external(x, out):
    # Pin the actual files, including local changes, rather than assuming a clean checkout.
    repo = Path(x["directory"]).resolve()
    head = x["module"] == "head"
    tool = repo / "scripts" / ("opening_zoom.py" if head else "jacob_layout.py")
    require(sha(tool) == x["script_sha256"], "外部模块已变更，请重新评估后选版")
    if head:
        if "package" in x:
            from head_delivery import trial

            return trial(x, out)
        preset = repo / "presets" / "lock140-1.5s.json"
        require(sha(preset) == x["preset_sha256"], "片头预设变更")
        fps = Fraction(x["fps"])
        n = x["frames"]
        require(
            0 < n <= x["body_frames"] and n >= round(fps * 1.5),
            "片头窗口不足或超出正文",
        )
        src = Path(x["source"])
        v = next(s for s in streams(src) if s["codec_type"] == "video")
        require(
            Fraction(v["avg_frame_rate"]) == fps
            and int(v["nb_frames"]) == x["body_frames"],
            "底片和正文时间表不同",
        )
        subprocess.run(
            [
                sys.executable,
                tool,
                src,
                "-o",
                out / "head.mp4",
                "--preset",
                preset,
                "--seconds",
                str(float(n / fps)),
            ],
            check=True,
            capture_output=True,
        )
        media(out / "head.mp4", fps, n, audio=False)
        plan = {"in": 0, "out": float(n / fps), "asset": "head.mp4"}
        save(out / "片头.json", plan)
        return {
            "status": "awaiting_review",
            "window": plan,
            "source": sha(src),
            "body_frames": x["body_frames"],
        }
    views = {}
    for view, platform in [
        ("horizontal", None),
        ("vertical", "douyin"),
        ("xiaohongshu", "xiaohongshu"),
    ]:
        require(x["profile"] in ("preview", "master"), "错误清晰度")
        d = out / view
        d.mkdir()
        if platform:
            source = d / "layout.preview.json"
            result = subprocess.check_output(
                [
                    sys.executable,
                    tool,
                    "--platform",
                    platform,
                    "--profile",
                    "preview",
                    "--variant",
                    x["variants"][view],
                ]
            )
            source.write_bytes(result)
            layout = vertical_layout(source, view, x["profile"])
            if x["profile"] == "master":
                raw = subprocess.check_output(
                    [
                        sys.executable,
                        tool,
                        "--platform",
                        platform,
                        "--profile",
                        "master",
                        "--variant",
                        x["variants"][view],
                    ]
                )
                (d / "layout.master.json").write_bytes(raw)
                check_delivery(layout, json.loads(raw))
        else:
            layout = plan_layout(tuple(x["source_size"]), view, x["profile"])
        save(d / "版式.json", {view: layout})
        views[view] = layout
    return {"status": "awaiting_review", "views": views}


def module_pin(which):
    """A local subtitle replay is unaffected by unrelated layouts or benchmarks."""
    if which in SPECIALISTS:
        base = BASE / "modules" / ("jacob-" + which)
        files = [
            f
            for pattern in (
                "scripts/**/*.py",
                "schemas/*.json",
                "manifest.json",
                "SKILL.md",
                "references/*.md",
                "presets/*.json",
                "examples/index.json",
            )
            for f in base.glob(pattern)
        ]
    else:
        base = BASE
        files = [
            base / "scripts/shadow.py",
            base
            / "scripts"
            / ("layout_plan.py" if which == "layout" else "workflow_checks.py"),
        ]
        if which == "head":
            files.append(base / "scripts/head_delivery.py")
    return fingerprint({str(f.relative_to(base)): sha(f) for f in files})


def runtime(which):
    versions = {
        "python": system_platform.python_version(),
        "platform": system_platform.platform(),
    }
    if which not in ("subtitle", "storyboard", "layout"):
        for tool in ("ffmpeg", "ffprobe"):
            versions[tool] = subprocess.check_output(
                [tool, "-version"], text=True
            ).splitlines()[0]
    return versions


def launch(which, req, store, *, parent=None, reason=None):
    require(which in (*SPECIALISTS, "head", "layout"), "未知模块")
    from module_io import load as strict_load

    x = strict_load(req)
    require(type(x["schema"]) is int and x["schema"] == 1, "错误契约版本")
    start = time.monotonic()
    rid = (
        "run-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "-"
        + uuid4().hex[:8]
    )
    out = store / "runs" / rid
    out.mkdir(parents=True)
    save(out / "request.json", x)
    record = {
        "run": rid,
        "module": which,
        "lock": lock(),
        "module_pin": module_pin(which),
        "input": sha(out / "request.json"),
        "scope": "shadow",
        "parent": parent,
        "reason": reason,
        "cwd": str(Path.cwd()),
        "environment": runtime(which),
        "command": ["python3", "scripts/shadow_history.py", "replay", "STORE", rid],
        "approval": False,
        "sources": {},
    }
    try:
        for field in ("source", "media", "table", "srt"):
            if field in x:
                record["sources"][field] = sha(x[field])
        for event in x.get("events", []):
            record["sources"][event["file"]] = sha(event["file"])
        if which in SPECIALISTS:
            entry = BASE / "modules" / ("jacob-" + which) / "scripts/run.py"
            record["script"] = sha(entry)
            result = subprocess.run(
                [sys.executable, entry, "run", out / "request.json", out / "output"],
                capture_output=True,
                text=True,
                check=False,
            )
            output = out / "output/result.json"
            require(output.exists(), result.stderr or "无结果")
            res = load(output)
            require(result.returncode == 0 or res["status"] == "blocked", "执行异常")
        else:
            require(x["module"] == which, "模块名称不符")
            res = external(x, out)
            save(out / "result.json", res)
        require(
            all(
                sha(x[k]) == v
                for k, v in record["sources"].items()
                if k in ("source", "srt", "media", "table")
            ),
            "执行中源文件变化",
        )
        if which in SPECIALISTS:
            meta = load(out / "output/record.json")
            require(
                meta["request"] == sha(out / "request.json")
                and meta["status"] == res["status"],
                "单独执行与总控输入或状态不一致",
            )
            record["module_version"] = meta["version"]
        require(record["module_pin"] == module_pin(which), "执行时专业模块发生变化")
        record["status"] = res["status"]
        record["artifacts"] = {
            str(f.relative_to(out)): sha(f) for f in out.rglob("*") if f.is_file()
        }
    except Exception as exc:
        record.update(status="failed", error=str(exc))
        raise
    finally:
        record["elapsed_seconds"] = round(time.monotonic() - start, 4)
        save(out / "run.json", record)
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("module", choices=(*SPECIALISTS, "head", "layout"))
    p.add_argument("request", type=Path)
    p.add_argument("store", type=Path)
    a = p.parse_args()
    result = launch(a.module, a.request, a.store)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "blocked":
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except (*ERRORS, StopIteration) as exc:
        print("退回", exc, file=sys.stderr)
        sys.exit(2)
