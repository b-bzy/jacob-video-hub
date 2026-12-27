"""Inspect or replay an isolated module. A pointer is a local selection, never consent."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from check_plan import require, ERRORS
from shadow import SPECIALISTS, launch, runtime, sha, module_pin
from workflow_dependencies import BASE
from workflow_project import load, save


def checked(store, rid):
    require(re.fullmatch(r"run-\d{8}T\d{6}-[0-9a-f]{8}", rid), "无效运行编号")
    folder = (store / "runs" / rid).resolve()
    require(
        folder.parent == (store / "runs").resolve() and folder.name == rid,
        "运行目录越界",
    )
    record = load(folder / "run.json")
    require(
        record["run"] == rid
        and record["scope"] == "shadow"
        and record["module"] in (*SPECIALISTS, "head", "layout"),
        "运行记录身份不符",
    )
    require(record["status"] != "failed", "失败运行仅能查看错误，不得复用")
    require(sha(folder / "request.json") == record["input"], "输入快照变化")
    for name, key in record["artifacts"].items():
        file = (folder / name).resolve()
        require(file.is_relative_to(folder) and sha(file) == key, "产物变化 " + name)
    result = "output/result.json" if record["module"] in SPECIALISTS else "result.json"
    require(
        result in record["artifacts"]
        and load(folder / result)["status"] == record["status"],
        "运行状态不符",
    )
    return record, load(folder / "request.json")


def diff(store, first, second):
    a, x = checked(store, first)
    b, y = checked(store, second)
    require(a["module"] == b["module"], "请对比同类能力")

    def changed(one, two):
        return sorted(
            k
            for k in one.keys() | two.keys()
            if k not in one or k not in two or one[k] != two[k]
        )

    exclude = {"request.json", "output/request.json", "output/record.json"}
    return {
        "module": a["module"],
        "inputs": changed(x, y),
        "sources": changed(a["sources"], b["sources"]),
        "artifacts": [
            k for k in changed(a["artifacts"], b["artifacts"]) if k not in exclude
        ],
        "status": [a["status"], b["status"]],
        "engine_changed": a.get("module_pin") != b.get("module_pin"),
        "controller_changed": a["lock"]["content"] != b["lock"]["content"],
        "environment_changed": a.get("environment") != b.get("environment"),
        "approval": False,
    }


def find_inputs(record, request, move):
    origin = Path(record.get("cwd", Path.cwd()))

    def location(name):
        path = (origin / name).resolve()
        if move:
            old, new = map(lambda z: Path(z).resolve(), move)
            if path.is_relative_to(old):
                path = new / path.relative_to(old)
        return path

    for key in ("source", "media", "table", "srt"):
        if key in request:
            p = location(request[key])
            require(sha(p) == record["sources"][key], f"{key} 同名素材已变更")
            request[key] = str(p)
    for event in request.get("events", []):
        name = event["file"]
        path = location(name)
        require(sha(path) == record["sources"][name], "音效素材已变更")
        event["file"] = str(path)
    if record["module"] in ("head", "layout"):
        directory = location(request["directory"])
        request["directory"] = str(directory)
        head = record["module"] == "head"
        require(
            sha(
                directory
                / "scripts"
                / ("opening_zoom.py" if head else "jacob_layout.py")
            )
            == request["script_sha256"],
            "外部模块版本变化",
        )
        if head:
            preset = request.get("preset", "lock140-1.5s")
            require(preset in ("lock140", "lock140-1.5s"), "不支持该片头预设")
            require(
                sha(directory / "presets" / (preset + ".json"))
                == request["preset_sha256"],
                "片头预设变化",
            )
    return request


def replay(store, rid, move=None, upgrade=None):
    rec, req = checked(store, rid)
    module = rec["module"]
    changed = module_pin(module) != rec.get("module_pin") or runtime(module) != rec.get(
        "environment"
    )
    require(
        not changed or (upgrade and upgrade.strip()),
        "版本或环境不一致，恢复原版本或指明 --upgrade 试验原因",
    )
    cfg = find_inputs(rec, req, move)
    with TemporaryDirectory() as d:
        request = Path(d) / "input.json"
        save(request, cfg)
        run = launch(module, request, store, parent=rid, reason=upgrade or "同源重放")
    return {"run": run["run"], "diff": diff(store, rid, run["run"])}


def select(store, rid):
    rec, req = checked(store, rid)
    require(rec["status"] != "blocked", "阻断运行不得选用")
    require(
        rec.get("module_pin") == module_pin(rec["module"])
        and rec.get("environment") == runtime(rec["module"]),
        "先恢复匹配版本与环境",
    )
    find_inputs(rec, req, None)
    pointer = store / "current.json"
    data = load(pointer) if pointer.exists() else {}
    name = rec["module"]
    # Voice and mix must not replace one another.
    if name in ("audio", "storyboard"):
        name += "-" + req["mode"]
    old = data.get(name)
    data[name] = rid
    save(pointer, data)
    return {"old": old, "selected": rid, "slot": name, "approval": False}


def review(store, rid, path):
    import module_io

    rec, _ = checked(store, rid)
    require(rec["module"] in SPECIALISTS, "外部模块按自己的流程复核")
    proof = module_io.load(path)
    module = "jacob-" + rec["module"]
    module_io.validate(
        load(BASE / "modules" / module / "schemas/review.json"), proof, "review"
    )
    datetime.fromisoformat(proof["time"])
    child = load(store / "runs" / rid / "output/record.json")
    require(
        proof["module"] == module
        and proof["run_id"] == child["id"]
        and proof["result_sha256"] == rec["artifacts"]["output/result.json"],
        "复核证据与当前运行不符",
    )
    require(
        proof["decision"] != "revise" or proof.get("retest", "").strip(),
        "退回需说明复验方式",
    )
    require(
        proof["decision"] != "reviewed" or rec["status"] != "blocked",
        "不可把阻断运行标为已复核完成",
    )
    return {
        "binding": "matched",
        "run": rid,
        "review": sha(path),
        "decision": proof["decision"],
        "approval": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for command in ("inspect", "compare", "replay", "select", "review"):
        item = sub.add_parser(command)
        item.add_argument("store", type=Path)
        item.add_argument("rid")
        if command == "compare":
            item.add_argument("other")
        if command == "review":
            item.add_argument("proof", type=Path)
        if command == "replay":
            item.add_argument("--move", nargs=2, metavar=("OLD", "NEW"))
            item.add_argument("--upgrade", metavar="REASON")
    a = p.parse_args()
    if a.command == "inspect":
        result = checked(a.store, a.rid)[0]
    if a.command == "compare":
        result = diff(a.store, a.rid, a.other)
    if a.command == "replay":
        result = replay(a.store, a.rid, a.move, a.upgrade)
    if a.command == "select":
        result = select(a.store, a.rid)
    if a.command == "review":
        result = review(a.store, a.rid, a.proof)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if (
        result.get("status") == "blocked"
        or result.get("diff", {}).get("status", [None])[-1] == "blocked"
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except ERRORS as exc:
        raise SystemExit("退回 " + str(exc))
