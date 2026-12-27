#!/usr/bin/env python3
"""Independent B-roll adapter. Never writes the parent project's approval or stage state."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import PIL
import handwriting
from contract import (
    ROOT,
    digest,
    fingerprint,
    load,
    need,
    save,
    select,
    validate,
    choices,
)
from render import Shot


def owning_commit(root):
    """A portable copy inside an unrelated Git tree has no release commit."""
    if not shutil.which("git"):
        return None

    def query(*args):
        return subprocess.run(
            ["git", "-C", root, *args], text=True, capture_output=True, check=False
        )

    tracked = query(
        "ls-files", "--error-unmatch", "--", "manifest.json", "scripts/run.py"
    )
    if tracked.returncode or query("diff", "--quiet", "HEAD", "--", ".").returncode:
        return None
    result = query("rev-parse", "HEAD")
    return result.stdout.strip() if not result.returncode else None


def version():
    files = {
        str(p.relative_to(ROOT)): digest(p)
        for pattern in (
            "scripts/**/*.py",
            "schemas/*.json",
            "presets/*.json",
            "manifest.json",
            "examples/index.json",
            "examples/*/review.json",
            "examples/*/case.json",
            "examples/*/input/shot.json",
            "references/*.md",
            "SKILL.md",
        )
        for p in ROOT.glob(pattern)
    }
    return {
        "module": load(ROOT / "manifest.json")["version"],
        "content": fingerprint(files),
        "files": files,
        "commit": owning_commit(ROOT),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "pillow": PIL.__version__,
        "ffmpeg": subprocess.check_output(
            ["ffmpeg", "-version"], text=True
        ).splitlines()[0],
    }


def snapshot(store, path):
    sha = digest(path)
    folder = store / "objects"
    folder.mkdir(exist_ok=True)
    target = folder / sha
    if not target.exists():
        tmp = folder / uuid4().hex
        shutil.copyfile(path, tmp)
        need(digest(tmp) == sha, "输入在复制时发生了变化")
        os.replace(tmp, target)
    need(digest(target) == sha, "资源摘要不符")
    return sha


def resource(store, key):
    need(len(key) == 64 and all(c in "0123456789abcdef" for c in key), "对象编号无效")
    path = store / "objects" / key
    need(path.is_file() and digest(path) == key, "缺少或已更换资源 " + key)
    return path


def folder_for(store, rid):
    if rid == "current":
        rid = load(store / "current.json")["run"]
    folder = (store / "runs" / rid).resolve()
    need(
        folder.parent == (store / "runs").resolve() and folder.name.startswith("run-"),
        "运行编号越界",
    )
    return folder


def history(store, rid, full=True):
    folder = folder_for(store, rid)
    rec = load(folder / "run.json")
    need(
        rec["id"] == folder.name and rec["status"] == "verified-preview", "未完成的运行"
    )
    need(fingerprint(load(folder / "input.json")) == rec["input"], "输入快照已变化")
    for name, sha in rec["outputs"].items():
        need(
            Path(name).name == name and digest(folder / name) == sha, "产物变化 " + name
        )
    if full:
        env = version()
        for key in ("content", "python", "ffmpeg", "pillow"):
            need(
                env[key] == rec["environment"][key],
                f"{key} 环境变化，恢复 {rec['environment'].get('commit')} 或显式做升级对比",
            )
        decision = choices(load(folder / "input.json"))
        need(
            rec["case_selection"] == decision
            and rec["cases"] == decision["selected"]
            and rec["confirmation"] is None,
            "本镜试做的案例范围或审核状态变化",
        )
        shot = Shot(
            load(folder / "input.json"),
            **{k: resource(store, v) for k, v in rec["objects"].items()},
        )
        need(shot.verify(folder) == rec["keyframes"], "关键帧变化")
    return rec


def run(
    store,
    x,
    font,
    dialogue=None,
    parent=None,
    reason=None,
    origin=None,
    sound_only=False,
):
    store = Path(store).resolve()
    rid = (
        "run-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "-"
        + uuid4().hex[:8]
    )
    folder = folder_for(store, rid)
    folder.mkdir(parents=True)
    save(folder / "input.json", x)
    rec = {
        "id": rid,
        "status": "started",
        "parent": parent,
        "input": fingerprint(x),
        "why": reason or x.get("reason"),
        "cwd": ".",
        "command": ["python3", "scripts/run.py", "replay", "STORE", rid],
        "origin": origin or "standalone",
        "generator": "procedural",
        "framing": "art-grid-v1",
        "confirmation": None,
    }
    try:
        validate(x)
        rec["environment"] = version()
        for name, sha in rec["environment"]["files"].items():
            need(snapshot(store, ROOT / name) == sha, "运行过程中模块发生变化")
        rec["case_selection"] = choices(x)
        rec["cases"] = rec["case_selection"]["selected"]
        rec["selection_note"] = (
            "按场景、关系、画幅和密度匹配，仅参考候选"
            if rec["cases"]
            else "无同类案例，保留待审状态"
        )
        rec["objects"] = {"font": snapshot(store, font)}
        if dialogue:
            rec["objects"]["dialogue"] = snapshot(store, dialogue)
        rec["preset"] = load(ROOT / "presets/default.json")
        shot = Shot(x, **{k: resource(store, v) for k, v in rec["objects"].items()})
        reuse = None
        if sound_only:
            need(parent and reason and reason.strip(), "仅改声音需要原运行和原因")
            old = history(store, parent, False)
            need(
                old["input"] == rec["input"] and old["objects"] == rec["objects"],
                "只改声音不能换输入或引用素材",
            )
            reuse = folder_for(store, parent)
            rec["reused_visual_from"] = old["id"]
            # A sound-only run keeps the source crop even after a module upgrade.
            rec["framing"] = old.get("framing")
            need(rec["framing"] in (None, "art-grid-v1"), "未知的原画留边版本")
        rec["keyframes"] = shot.render(folder, reuse=reuse)
        if sound_only:
            need(rec["keyframes"] == old["keyframes"], "声音返工改变了关键画面")
        rec["outputs"] = {
            k: digest(folder / k)
            for k in [
                "overlay.mov",
                "keys.wav",
                "paper.wav",
                "preview.mp4",
                "events.json",
                "still.png",
            ]
        }
        rec["status"] = "verified-preview"
        save(folder / "run.json", rec)
        return rid
    except Exception as exc:
        rec.update(status="failed", error=str(exc))
        save(folder / "run.json", rec)
        raise


def compare(store, a, b):
    ra, rb = [history(store, r, False) for r in (a, b)]

    def diff(x, y):
        return {
            k: [x.get(k), y.get(k)]
            for k in sorted(set(x) | set(y))
            if x.get(k) != y.get(k)
        }

    def read(r, f):
        return load(folder_for(store, r["id"]) / f)

    ea, eb = [read(r, "events.json") for r in (ra, rb)]
    return {
        "inputs": diff(read(ra, "input.json"), read(rb, "input.json")),
        "objects": diff(ra["objects"], rb["objects"]),
        "environment": {
            k: v
            for k, v in diff(ra["environment"], rb["environment"]).items()
            if k != "files"
        },
        "keyframes": diff(ra["keyframes"], rb["keyframes"]),
        "events": [
            k for k in ("keys", "paper", "tips", "fps", "frames") if ea[k] != eb[k]
        ],
        "files": list(diff(ra["outputs"], rb["outputs"])),
    }


def cli():
    import whole_titles

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    whole_titles.arguments(sub.add_parser("handwriting-all", help="扫描全片同类标题，逐版排字、上轨并检查"))
    handwriting.arguments(sub.add_parser("handwriting", help="手写观点白板、轻键声与动态划线"))
    for cmd in ("run", "validate", "select", "verify", "activate", "compare", "replay"):
        p = sub.add_parser(cmd)
        if cmd in ("run", "validate", "select"):
            p.add_argument("input", type=Path)
        if cmd not in ("validate", "select"):
            p.add_argument("store", type=Path)
        if cmd == "select":
            p.add_argument(
                "--explain", action="store_true", help="逐条列出采用和排除理由"
            )
        if cmd == "run":
            p.add_argument("--font", required=True, type=Path)
            p.add_argument("--dialogue", type=Path)
        elif cmd not in ("validate", "select"):
            p.add_argument("id")
        if cmd == "compare":
            p.add_argument("other")
            p.add_argument(
                "--video", type=Path, help="左旧右新，静音对照。保留各版原始音轨"
            )
        if cmd == "replay":
            p.add_argument("--upgrade", action="store_true")
            p.add_argument(
                "--sound-only",
                action="store_true",
                help="只升级音效，复用并逐帧校验已有透明画面",
            )
            p.add_argument("--input", type=Path)
            p.add_argument("--reason")
    args = parser.parse_args()
    if args.cmd == "handwriting-all":
        return whole_titles.execute(args)
    if args.cmd == "handwriting":
        return handwriting.run_request(args)
    if args.cmd in ("run", "validate", "select"):
        x = load(args.input)
        validate(x)
        if args.cmd == "select":
            return choices(x) if args.explain else select(x)
        if args.cmd == "validate":
            return {"valid": True, "shot": x["shot"]}
        return {"run": run(args.store, x, args.font, args.dialogue)}
    store = args.store.resolve()
    if args.cmd == "compare":
        result = compare(store, args.id, args.other)
        if args.video:
            need(
                args.video.suffix == ".mp4" and not args.video.exists(),
                "请使用新 mp4 文件名",
            )
            inputs = [
                folder_for(store, r) / "preview.mp4" for r in (args.id, args.other)
            ]
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-n",
                    "-i",
                    inputs[0],
                    "-i",
                    inputs[1],
                    "-filter_complex",
                    "[0:v]scale=-2:432[l];[1:v]scale=-2:432[r];[l][r]hstack=shortest=1[v]",
                    "-map",
                    "[v]",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    args.video,
                ],
                check=True,
            )
            result["video"] = str(args.video)
        return result
    rec = history(store, args.id, not getattr(args, "upgrade", False))
    rid = rec["id"]
    if args.cmd == "activate":
        save(store / "current.json", {"run": rid, "scope": "preview"})
    if args.cmd == "replay":
        need(
            not args.sound_only or (args.upgrade and not args.input),
            "仅重做声音需要 --upgrade 且不能更换分镜",
        )
        need(
            not (args.input or args.upgrade) or (args.reason or "").strip(),
            "换版或修改输入须说明原因",
        )
        x = load(args.input or folder_for(store, rid) / "input.json")
        new = run(
            store,
            x,
            **{k: resource(store, v) for k, v in rec["objects"].items()},
            parent=rid,
            sound_only=args.sound_only,
            reason=args.reason or "同源重放",
        )
        diff = compare(store, rid, new)
        if not (args.upgrade or args.input):
            need(
                not (
                    diff["events"]
                    or diff["keyframes"]
                    or set(diff["files"]) & {"keys.wav", "paper.wav"}
                ),
                "重放差异 " + new,
            )
        return {"run": new, "diff": diff}
    return {"run": rid, "action": args.cmd, "status": rec["status"]}


if __name__ == "__main__":
    try:
        print(json.dumps(cli(), ensure_ascii=False, indent=2))
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ArithmeticError,
        subprocess.SubprocessError,
    ) as exc:
        print("退回", exc, file=sys.stderr)
        sys.exit(2)
