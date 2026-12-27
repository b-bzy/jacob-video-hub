"""Portable, local-only trial records. No imports from a controller or sibling skill."""

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def need(ok, why):
    if not ok:
        raise ValueError(why)


def sha(p):
    with Path(p).open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def identity(obj):
    data = json.dumps(
        obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


def read(p):
    def unique(pairs):
        obj = {}
        for k, v in pairs:
            need(k not in obj, f"字段重复 {k}")
            obj[k] = v
        return obj

    val = json.loads(Path(p).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    identity(val)
    return val


def write(p, obj):
    data = json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False)
    with Path(p).open("x", encoding="utf-8") as out:
        out.write(data + "\n")


def check(spec, value, path, definitions):
    if "$ref" in spec:
        return check(definitions[spec["$ref"].split("/")[-1]], value, path, definitions)
    if "oneOf" in spec:
        errors = []
        for choice in spec["oneOf"]:
            try:
                check(choice, value, path, definitions)
            except ValueError as err:
                errors.append(str(err))
        need(
            len(errors) == len(spec["oneOf"]) - 1,
            path + " 分支错误 " + " / ".join(errors),
        )
        return
    kinds = {
        "integer": (int,),
        "boolean": (bool,),
        "string": (str,),
        "number": (int, float),
        "array": (list,),
        "object": (dict,),
    }
    need(type(value) in kinds[spec["type"]], f"{path} 字段应为 {spec['type']}")
    if "enum" in spec:
        need(value in spec["enum"], f"{path} 不支持 {value!r}")
    if isinstance(value, dict):
        for k in spec.get("required", []):
            need(k in value, f"{path} 缺 {k}")
        for k, v in value.items():
            child = spec.get("properties", {}).get(
                k, spec.get("additionalProperties", False)
            )
            need(child is not False, f"{path} 未声明 {k}")
            if child is not True:
                check(child, v, path + "." + k, definitions)
    elif isinstance(value, list):
        need(
            spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", math.inf),
            path + " 数量有误",
        )
        for i, x in enumerate(value):
            check(spec["items"], x, f"{path}[{i}]", definitions)
    elif type(value) in (int, float):
        need(
            math.isfinite(value)
            and spec.get("minimum", -math.inf)
            <= value
            <= spec.get("maximum", math.inf),
            path + " 越界",
        )
    elif isinstance(value, str):
        import re

        need(len(value.strip()) >= spec.get("minLength", 0), path + " 不能为空")
        if "pattern" in spec:
            need(re.fullmatch(spec["pattern"], value) is not None, path + " 格式错误")


def schema(name, value):
    spec = read(ROOT / "schemas" / (name + ".json"))
    check(spec, value, name, spec.get("$defs", {}))


def package():
    return {
        str(p.relative_to(ROOT)): sha(p)
        for mask in (
            "scripts/*.py",
            "presets/*.json",
            "schemas/*.json",
            "references/*.md",
            "manifest.json",
            "SKILL.md",
            "examples/index.json",
            "examples/local.json",
            "assets/*/index.json",
        )
        for p in sorted(ROOT.glob(mask))
    }


def revision():
    # A standalone export works without Git. The file inventory remains authoritative.
    if (ROOT / ".git").exists():
        try:
            return subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=ROOT,
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            pass
    return None


def runtime():
    return {
        "python": platform.python_version(),
        "platform": platform.system(),
        "machine": platform.machine(),
    }


def record(adapter, request, dest, root, previous=None):
    dest = dest.resolve()
    need(not dest.is_relative_to(ROOT), "请在技能包外新建目录")
    dest.mkdir(parents=True)
    stamp = time.monotonic()
    rec = {
        "id": uuid.uuid4().hex,
        "created": datetime.now(timezone.utc).isoformat(),
        "previous": previous,
        "module": adapter.NAME,
        "status": "failed",
        "approval": False,
        "delivery": False,
        "root": str(root),
        "cwd": os.getcwd(),
        "command": sys.argv,
        "commit": revision(),
    }
    try:
        rec["package"] = package()
        rec["version"] = read(ROOT / "manifest.json")["version"]
        write(dest / "request.json", request)
        rec["request"] = identity(request)
        schema(adapter.PREFIX + "input", request)
        plan = adapter.prepare(request, root)
        rec["environment"] = plan["environment"]
        adapter.render(request, root, dest, plan)
        need(
            package() == rec["package"] and plan == adapter.prepare(request, root),
            "制作期间模块、输入或环境变化，需重跑",
        )
        result = adapter.inspect(request, root, dest, plan)
        schema(adapter.PREFIX + "output", result)
        write(dest / "result.json", result)
        need(
            {p.name for p in dest.iterdir()}
            == set(adapter.FILES) | {"result.json", "request.json"},
            "实际产物不符",
        )
        rec["outputs"] = {p.name: sha(p) for p in sorted(dest.iterdir())}
        rec["status"] = "awaiting_review"
    except Exception as e:
        rec["error"] = str(e)
        raise
    finally:
        rec["elapsed_seconds"] = round(time.monotonic() - stamp, 4)
        write(dest / "record.json", rec)
    return rec


def verify(adapter, folder, root=None):
    meta = read(folder / "record.json")
    need(
        meta["module"] == adapter.NAME
        and meta["version"] == read(ROOT / "manifest.json")["version"]
        and meta["package"] == package(),
        "请恢复原模块与规则版本",
    )
    need(
        meta["status"] == "awaiting_review"
        and meta["approval"] is False
        and meta["delivery"] is False,
        "只能复核完整的待审记录",
    )
    need(
        set(meta["outputs"]) == set(adapter.FILES) | {"request.json", "result.json"},
        "缺交接物",
    )
    for name, key in meta["outputs"].items():
        p = folder / name
        need(not p.is_symlink() and sha(p) == key, "交接物变化 " + name)
    req = read(folder / "request.json")
    schema(adapter.PREFIX + "input", req)
    need(identity(req) == meta["request"], "请求变化")
    root = root or Path(meta["root"])
    plan = adapter.prepare(req, root)
    for k in ("model", "fonts"):
        need(
            plan["environment"].get(k) == meta["environment"].get(k),
            "渲染依赖已改变，请先恢复 " + k,
        )
    result = adapter.inspect(req, root, folder, plan)
    schema(adapter.PREFIX + "output", result)
    need(
        identity(result) == identity(read(folder / "result.json")),
        "结果与本期输入、帧点或素材不符",
    )
    return meta, req, result, plan


def review(adapter, rec, result, opinion):
    schema(adapter.PREFIX + "review", opinion)
    need(
        rec["id"] == opinion["run_id"]
        and rec["outputs"]["result.json"] == opinion["result_sha256"],
        "复核与版本不匹配",
    )
    seen = opinion["checked_frames"]
    need(
        seen == sorted(set(seen)) and (not seen or seen[-1] < result["frames"]),
        "检查帧越界、乱序或重复",
    )
    if opinion["decision"] == "reviewed":
        need(set(result["check_frames"]) <= set(seen), "缺关键帧的实看记录")
        need(
            set(adapter.CHECKS) == set(opinion["checks"])
            and all(opinion["checks"].values()),
            "关键检查未完成",
        )
    if opinion["decision"] in ("revise", "exclude"):
        need(opinion.get("retest", "").strip(), "退回须说明复测办法")
    return {
        "run_id": rec["id"],
        "decision": opinion["decision"],
        "approval": False,
        "delivery": False,
    }


def cli(adapter):
    p = argparse.ArgumentParser(description=adapter.__doc__)
    cmds = p.add_subparsers(dest="action", required=True)
    for action in ("validate", "run", "verify", "replay", "compare", "check-review"):
        q = cmds.add_parser(action)
        q.add_argument("first", type=Path)
        if action in ("run", "replay", "compare", "check-review"):
            q.add_argument("second", type=Path)
        q.add_argument(
            "--root", type=Path, help="迁移时另给素材根目录，所有摘要须保持一致"
        )
    if hasattr(adapter, "commands"):
        adapter.commands(cmds)
    a = p.parse_args()
    try:
        action = a.action
        root = a.root.resolve(strict=True) if getattr(a, "root", None) else None
        if action in ("validate", "run"):
            req = read(a.first)
            root = root or a.first.resolve().parent
            if action == "validate":
                schema(adapter.PREFIX + "input", req)
                reply = {"plan": adapter.prepare(req, root), "approval": False}
            else:
                reply = record(adapter, req, a.second, root)
        elif action in ("verify", "compare", "replay", "check-review"):
            one, req, result, plan = verify(adapter, a.first, root)
            if action == "verify":
                reply = result
            elif action == "check-review":
                reply = review(adapter, one, result, read(a.second))
            else:
                if action == "replay":
                    need(
                        one["environment"] == plan["environment"],
                        "环境变化，请另建运行做差异对照",
                    )
                    root = root or Path(one["root"])
                    record(adapter, req, a.second, root, one["id"])
                two, _, actual, _ = verify(adapter, a.second, root)
                need(one["id"] != two["id"], "不能用同一运行充当对照")
                diff = [
                    k
                    for k in sorted(set(result) | set(actual))
                    if result.get(k) != actual.get(k)
                ]
                reply = {
                    "before": one["id"],
                    "after": two["id"],
                    "same_request": one["request"] == two["request"],
                    "same_environment": one["environment"] == two["environment"],
                    "same_outputs": one["outputs"] == two["outputs"],
                    "changed": diff,
                    "approval": False,
                    "delivery": False,
                }
                if action == "replay" or reply["same_request"]:
                    need(
                        not diff and reply["same_outputs"],
                        "同源重放出现差异 " + json.dumps(reply, ensure_ascii=False),
                    )
        else:
            reply = adapter.extra(a)
        print(json.dumps(reply, ensure_ascii=False, allow_nan=False))
    except (
        ValueError,
        AttributeError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        OSError,
        ImportError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as err:
        p.exit(2, f"{adapter.NAME} 退回 {err}\n")
