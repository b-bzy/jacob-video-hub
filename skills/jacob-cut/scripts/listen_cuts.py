"""从已核对的口播工程取逐刀复听包。原工程只读，内容变化时另建试听。"""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_plan import ERRORS, require
from module_io import load
from resume import inspect
from shadow import launch, module_pin, sha
from shadow_history import checked
from workflow_dependencies import BASE, fingerprint, lock
from workflow_project import save


def deletions(task):
    rows = []
    start, end = task["cuts"][0]["in"], task["cuts"][-1]["out"]
    for decision in task.get("removed", []):
        j = decision["index"]
        require(
            type(j) is int
            and 0 <= j < len(task["words"])
            and j not in task.get("required_words", []),
            "删词编号或必留词不符",
        )
        a, b, w = task["words"][j]
        require(
            decision["word"] == w and decision["reason"].strip(), "删词原文或理由有误"
        )
        if a < end and b > start:
            rows.append({**decision, "in": a, "out": b})
    return sorted(rows, key=lambda e: e["index"])


def request_for(root, explicit):
    state = inspect(root, explicit)
    listen = state["listening"]
    require(
        state["source"]["status"] == "verified"
        and listen
        and listen["status"] == "listen",
        "请先按原版本核对原片、正文与人声",
    )
    engine = Path(state["engine"])
    cmd = [
        sys.executable,
        "-B",
        engine / "scripts/workflow.py",
        root,
        "dialogue-status",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=engine)
    require(not r.returncode, "原工程口播核对失败 " + r.stderr[-380:])
    audit = json.loads(r.stdout)
    require(
        not audit["approval"]
        and not audit["golden"]
        and audit["current"] == state["version"]
        and audit["source"] == state["source"]["sha256"],
        "口播版本、原片或授权异常",
    )
    clock = load(root / "正文.json")
    task = load(root / "备查/粗剪请求.json")
    fields = {k: clock[k] for k in ("fps", "frames", "words", "edits")}
    fields.update(track=task["audio_track"], deletions=deletions(task))
    require(
        [p["listen_frames"] for p in listen["points"]] == audit["listen"],
        "旧记录与剪口不一致",
    )
    req = dict(
        schema=1,
        mode="cuts",
        source=state["source"]["path"],
        media=str(root / "人声.wav"),
        binding=dict(
            source=audit["source"],
            media=audit["files"]["人声.wav"],
            timeline=fingerprint(fields),
        ),
        **fields,
    )
    witness = dict(
        project=audit["project"],
        origin=audit["current"],
        case=audit["case"],
        files=audit["files"],
        listening=listen["points"],
        source=audit["source"],
    )
    unchanged(root, witness)
    return req, witness


def unchanged(root, witness):
    for path, digest in witness["files"].items():
        f = (root / path).resolve(strict=True)
        require(
            f.is_relative_to(root) and f.is_file() and sha(f) == digest,
            "工程文件变化 " + path,
        )


def record(folder, run, request, witness):
    original, stored = checked(folder, run)
    actual_pin = lock()
    require(
        original["lock"] == actual_pin
        or (
            not (BASE / ".git").exists()
            and not actual_pin["commit"]
            and (original["lock"] | {"commit": None}) == actual_pin
        ),
        "复听工具版本已变化，请按旧版复查",
    )
    require(
        original["module"] == "audio"
        and original["status"] == "awaiting_listen"
        and original["approval"] is False
        and original["sources"]
        == {k: request["binding"][k] for k in ("source", "media")}
        and original["module_pin"] == module_pin("audio"),
        "音频运行记录、原片或模块版本不符",
    )
    require(
        {**stored, "source": request["source"], "media": request["media"]} == request,
        "复听输入已变化",
    )
    d = folder / "runs" / run / "output"
    actual = load(d / "result.json")
    meta = load(d / "record.json")
    require(
        meta["approval"] is False
        and meta["status"] == actual["status"] == "awaiting_listen"
        and meta["tool"] == "jacob-audio"
        and meta["version"] == original["module_version"]
        and meta["request"] == original["input"]
        and meta["sources"]
        == {
            k: {"path": stored[k], "sha256": original["sources"][k]}
            for k in ("source", "media")
        }
        and load(d / "request.json") == stored,
        "嵌套记录不符",
    )
    require(
        actual["timeline"] == request["binding"]["timeline"]
        and len(actual["listening"]) == len(witness["listening"]),
        "复听清单或时钟不符",
    )
    contents = {}
    for item, ref in zip(actual["listening"], witness["listening"], strict=True):
        require(
            item["frame"] == ref["frame"]
            and item["listen_frames"] == ref["listen_frames"]
            and item["heard"] == ref["text"],
            "原话或复听位置变化",
        )
        for key in ("before", "after", "removed"):
            if (
                key == "removed"
                and item["source_samples"][0] == item["source_samples"][1]
            ):
                require(key not in item, "无删段时出现删去录音")
                continue
            e = item[key]
            name = e["file"]
            file = d / name
            require(
                name == Path(name).name
                and not file.is_symlink()
                and file.suffix == ".wav"
                and name not in contents
                and sha(file) == e["sha256"],
                "复听音频异常 " + name,
            )
            contents[name] = e["sha256"]
    contents["复听.md"] = sha(d / "复听.md")
    contents["result.json"] = sha(d / "result.json")
    require(
        all(f.is_file() and not f.is_symlink() for f in d.iterdir())
        and {f.name for f in d.iterdir()}
        == set(contents) | {"request.json", "record.json"}
        and meta["outputs"] == {**contents, "request.json": original["input"]}
        and original["artifacts"]
        == {
            str(f.relative_to(d.parent)): sha(f)
            for f in [d.parent / "request.json", *d.iterdir()]
        },
        "缺录音、出现额外文件或产物摘要不符",
    )
    return dict(
        schema=1,
        run=run,
        engine=original["lock"],
        module=original["module_version"],
        case=witness["case"],
        project=witness["project"],
        origin=witness["origin"],
        binding=request["binding"],
        status="awaiting_listen",
        outputs=contents,
        receipt=sha(d.parent / "run.json"),
        windows=len(actual["listening"]),
        clips=len(contents) - 2,
        approval=False,
        golden=False,
        registered=[],
    )


def create(project, folder, explicit=None, verify=False):
    root = project.resolve(strict=True)
    require(not folder.is_symlink(), "请指定单独的复听目录")
    folder = folder.resolve()
    require(
        not folder.is_relative_to(root)
        and (folder.is_dir() if verify else not folder.exists()),
        "请在工程外另建独立复听目录，复查已有目录加 --verify",
    )
    request, witness = request_for(root, explicit)
    report = folder / "复听记录.json"
    if verify:
        saved = load(report)
        run = saved["run"]
    else:
        folder.mkdir(parents=True)
        save(folder / "复听请求.json", request)
        run = launch("audio", folder / "复听请求.json", folder)["run"]
    outcome = record(folder, run, request, witness)
    stored = load(folder / "runs" / run / "request.json")
    require(stored == load(folder / "复听请求.json"), "本轮复听请求已更改")
    if verify:
        require(saved == outcome, "复听记录、执行版本或授权已变化")
        # Verify actual samples even if a modified WAV and its history were rewritten together.
        with TemporaryDirectory() as temp:
            d = Path(temp)
            save(d / "input.json", request)
            command = [
                sys.executable,
                "-B",
                BASE / "modules/jacob-audio/scripts/run.py",
                "run",
                d / "input.json",
                d / "独立执行",
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            require(not result.returncode, "独立复验退回 " + result.stderr[-360:])
            compare = {
                f.name: sha(f)
                for f in (d / "独立执行").iterdir()
                if f.name not in ("record.json", "request.json")
            }
            require(
                compare == outcome["outputs"],
                "独立复听与已存结果不一致，请先核对版本和音频",
            )
    unchanged(root, witness)
    require(
        sha(request["source"]) == request["binding"]["source"], "复听期间原片已变化"
    )
    if not verify:
        save(report, outcome)
    return dict(
        report=str(report),
        playlist=str(folder / "runs" / run / "output/复听.md"),
        run=run,
        clips=outcome["clips"],
        windows=outcome["windows"],
        status=outcome["status"],
        verified=verify,
        approval=False,
        golden=False,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--engine", type=Path, help="已有切片的可信旧版 Cut 检出路径")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            create(args.project, args.folder, args.engine, args.verify),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except (*ERRORS, StopIteration) as exc:
        print("退回", exc, file=sys.stderr)
        raise SystemExit(2)
