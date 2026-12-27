"""Render a technical preview in a new directory. Never populate a project's delivery files."""

import argparse
import json
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import PIL
from check_plan import ERRORS, require
from semantic_inputs import digest, local, prepare
from semantic_render import audit
from workflow_dependencies import BASE
from workflow_project import load, save


def bind(root, view, selection, target, font):
    """Collect file identities without inferring the crop, content, or sound treatment."""
    from module_io import load as strict_load

    root = root.resolve()
    spec = strict_load(selection)
    require(
        type(spec.get("schema")) is int
        and spec["schema"] == 1
        and set(spec)
        in (
            {"schema", "presenter", "scenes"},
            {"schema", "presenter", "scenes", "audio"},
        ),
        "试排选择不完整或字段未声明",
    )
    req = {
        "schema": 1,
        "source": digest(local(root, "底片.mp4")),
        "voice": digest(local(root, "人声.wav")),
        "presenter": spec["presenter"],
        "scenes": {},
    }
    for sid, sel in spec["scenes"].items():
        if set(sel) == {"labels"}:
            item = sel
        else:
            require(
                set(sel) == {"file"} and not Path(sel["file"]).is_absolute(),
                "只支持讲者提示或工程内同版单镜",
            )
            path = local(root, sel["file"])
            original = load(local(root, (path.parent / "input.json").relative_to(root)))
            item = {
                "file": str(path.relative_to(root)),
                "sha256": digest(path),
                "start": original["start"],
                "frames": original["frames"],
                "broll_record": digest(
                    local(root, (path.parent / "run.json").relative_to(root))
                ),
            }
        req["scenes"][sid] = item
    if "audio" in spec:
        require(not Path(spec["audio"]).is_absolute(), "技术混音需用工程内相对路径")
        wav = local(root, spec["audio"])
        req["audio"] = {
            "file": str(wav.relative_to(root)),
            "sha256": digest(wav),
            "run": wav.parent.parent.name,
        }
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "request.json"
        save(tmp, req)
        prepare(root, view, tmp, font)
        require(not target.resolve().is_relative_to(BASE), "试排请求请另存到技能包外")
        with target.open("xb") as out:
            out.write(tmp.read_bytes())
    return {
        "request": digest(target),
        "view": view,
        "approval": False,
        "delivery": False,
    }


def run(root, view, request, dest, font, parent=None):
    root, dest, font = root.resolve(), dest.resolve(), font.resolve()
    require(
        not dest.resolve().is_relative_to(root.resolve())
        and not dest.resolve().is_relative_to(BASE),
        "技术样片须另建在工程和技能目录外",
    )
    dest.mkdir(parents=True)
    start = time.monotonic()
    rec = {
        "id": uuid4().hex,
        "project": str(root),
        "font": str(font),
        "view": view,
        "status": "failed",
        "approval": False,
        "delivery": False,
        "phone_review": "待真机复核",
        "parent": parent,
        "command": sys.argv,
        "environment": environment(),
    }
    try:
        req = dest / "request.json"
        save(req, load(request))
        prepared = prepare(root, view, req, font)
        rec["inputs"] = prepared[0]
        rec["sound_source"] = "audio-trial" if "audio" in prepared[1] else "voice-only"
        result = audit(root, view, font, prepared, dest / "试排.mp4", writing=True)
        require(
            prepare(root, view, req, font)[0] == rec["inputs"],
            "运行期间依赖变化，请另开目录",
        )
        save(dest / "测量.json", result)
        rec["outputs"] = {
            s: digest(dest / s) for s in ("request.json", "测量.json", "试排.mp4")
        }
        rec["status"] = "awaiting_review"
    except Exception as exc:
        rec["error"] = str(exc)
        raise
    finally:
        rec["elapsed_seconds"] = round(time.monotonic() - start, 3)
        save(dest / "record.json", rec)
    return rec


def environment():
    return {
        "python": platform.python_version(),
        "pillow": PIL.__version__,
        **{
            k: subprocess.check_output([k, "-version"], text=True).splitlines()[0]
            for k in ("ffmpeg", "ffprobe")
        },
    }


def verify(dest, root=None, font=None, *, decode_again=True):
    rec = load(dest / "record.json")
    require(
        rec["status"] == "awaiting_review"
        and rec["approval"] is False
        and rec["delivery"] is False
        and rec["phone_review"] == "待真机复核",
        "试排记录不完整或状态不符",
    )
    root = (root or Path(rec["project"])).resolve()
    font = (font or Path(rec["font"])).resolve()
    require(
        rec["outputs"]
        == {s: digest(dest / s) for s in ("request.json", "测量.json", "试排.mp4")},
        "试排文件变化",
    )
    prepared = prepare(root, rec["view"], dest / "request.json", font)
    require(prepared[0] == rec["inputs"], "版式、人像、台词、单镜、字体或环境变化")
    if decode_again:
        actual = audit(
            root, rec["view"], font, prepared, dest / "试排.mp4", writing=False
        )
        require(actual == load(dest / "测量.json"), "重复解码结果不符")
    return rec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    b = subs.add_parser("bind")
    b.add_argument("project", type=Path)
    b.add_argument("view", choices=("vertical", "xiaohongshu", "horizontal"))
    b.add_argument("selection", type=Path)
    b.add_argument("request", type=Path)
    b.add_argument("--font", type=Path, required=True)
    r = subs.add_parser("run")
    r.add_argument("project", type=Path)
    r.add_argument("view", choices=("vertical", "xiaohongshu", "horizontal"))
    r.add_argument("request", type=Path)
    r.add_argument("dest", type=Path)
    r.add_argument("--font", type=Path, required=True)
    for name in ("verify", "replay"):
        q = subs.add_parser(name)
        q.add_argument("old", type=Path)
        if name == "replay":
            q.add_argument("dest", type=Path)
        q.add_argument("--font", type=Path)
        q.add_argument("--project", type=Path)
    a = parser.parse_args()
    try:
        if a.action == "bind":
            rec = bind(
                a.project.resolve(), a.view, a.selection, a.request, a.font.resolve()
            )
        elif a.action == "run":
            rec = run(
                a.project.resolve(),
                a.view,
                a.request,
                a.dest.resolve(),
                a.font.resolve(),
            )
        else:
            rec = verify(a.old, a.project, a.font, decode_again=a.action != "replay")
            if a.action == "replay":
                require(rec["environment"] == environment(), "环境改变，另开试验")
                newer = run(
                    (a.project or Path(rec["project"])).resolve(),
                    rec["view"],
                    a.old / "request.json",
                    a.dest.resolve(),
                    (a.font or Path(rec["font"])).resolve(),
                    rec["id"],
                )
                require(
                    newer["outputs"] == rec["outputs"], "重放输出不同，保留两次记录"
                )
                rec = newer
        print(json.dumps(rec, ensure_ascii=False))
    except ERRORS as err:
        parser.exit(2, "语义试排退回 " + str(err) + "\n")


if __name__ == "__main__":
    main()
