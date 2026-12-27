"""Portable CLI used by specialist packages. Managed copies are checked by package_modules.py."""

import argparse
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    def unique(pairs):
        d = {}
        for key, value in pairs:
            if key in d:
                raise ValueError("重复字段 " + key)
            d[key] = value
        return d

    return json.loads(
        Path(path).read_text(encoding="utf-8-sig"),
        object_pairs_hook=unique,
        parse_constant=lambda value: fail("不允许非有限值 " + value),
    )


def fail(message):
    raise ValueError(message)


def write(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate(rule, value, where):
    """Only the local schema vocabulary is supported. Refuse unknown assertions."""
    supported = {
        "$schema",
        "title",
        "description",
        "type",
        "required",
        "properties",
        "additionalProperties",
        "enum",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "minLength",
        "pattern",
        "minItems",
        "maxItems",
        "items",
        "uniqueItems",
        "prefixItems",
        "const",
        "minProperties",
    }
    extra = set(rule) - supported
    if extra:
        fail(f"{where} 未支持的规则 {sorted(extra)}")
    types = {
        "object": (dict,),
        "array": (list,),
        "string": (str,),
        "integer": (int,),
        "number": (int, float),
        "boolean": (bool,),
        "null": (type(None),),
    }
    typ = rule.get("type")
    if typ and type(value) not in types[typ]:
        fail(f"{where} 应为 {typ}")
    if "const" in rule and (
        type(value) != type(rule["const"]) or value != rule["const"]
    ):
        fail(f"{where} 版本不支持")
    if "enum" in rule and value not in rule["enum"]:
        fail(f"{where} 取值不支持")
    if type(value) in (int, float):
        if (
            not math.isfinite(value)
            or value < rule.get("minimum", -math.inf)
            or value > rule.get("maximum", math.inf)
            or value <= rule.get("exclusiveMinimum", -math.inf)
        ):
            fail(f"{where} 数值越界")
    if isinstance(value, str):
        if len(value.strip()) < rule.get("minLength", 0):
            fail(f"{where} 不能为空")
        if "pattern" in rule and not re.fullmatch(rule["pattern"], value):
            fail(f"{where} 格式不正确")
    if isinstance(value, dict):
        if len(value) < rule.get("minProperties", 0):
            fail(f"{where} 缺内容")
        for key in rule.get("required", []):
            if key not in value:
                fail(f"{where} 缺字段 {key}")
        for k, v in value.items():
            prop = rule.get("properties", {}).get(
                k, rule.get("additionalProperties", True)
            )
            if prop is False:
                fail(f"{where}.{k} 未声明字段")
            if isinstance(prop, dict):
                validate(prop, v, where + "." + k)
    if isinstance(value, list):
        if not rule.get("minItems", 0) <= len(value) <= rule.get("maxItems", math.inf):
            fail(f"{where} 数量异常")
        prefix = rule.get("prefixItems", [])
        if rule.get("uniqueItems") and len(value) != len(
            {json.dumps(v, sort_keys=True) for v in value}
        ):
            fail(f"{where} 项目重复")
        for i, item in enumerate(value):
            spec = prefix[i] if i < len(prefix) else rule.get("items", {})
            validate(spec, item, f"{where}[{i}]")


def files():
    return {
        str(p.relative_to(ROOT)): digest(p)
        for mask in (
            "SKILL.md",
            "manifest.json",
            "scripts/*.py",
            "references/*.md",
            "presets/*.json",
            "schemas/*.json",
            "examples/index.json",
        )
        for p in sorted(ROOT.glob(mask))
        if p.is_file()
    }


def sources(request):
    paths = {
        key: request[key]
        for key in ("source", "media", "srt", "table", "transcript")
        if key in request
    }
    for key, value in request.get("dialogue", {}).items():
        if key.endswith("_review"):
            for filename in ("index.json", "review.json"):
                paths[f"dialogue.{key}/{filename}"] = str(Path(value) / filename)
        elif key in ("clock", "source", "rough", "source_words"):
            paths["dialogue." + key] = value
    paths.update(
        {
            f"events[{i}].file": event["file"]
            for i, event in enumerate(request.get("events", []))
        }
    )
    return {
        field: {"path": name, "sha256": digest(name)} for field, name in paths.items()
    }


def environment(manifest):
    env = {"python": platform.python_version(), "os": platform.platform()}
    if sys.version_info < (3, 11):
        fail("请使用 Python 3.11 或更新版本")
    for app in manifest["commands_required"]:
        if not shutil.which(app):
            fail("缺依赖 " + app)
        env[app] = subprocess.check_output([app, "-version"], text=True).splitlines()[0]
    return env


def entry(process, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("command", choices=["validate", "run", "check-review"])
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    start = time.monotonic()
    destination = None
    record = {}
    try:
        manifest = load(ROOT / "manifest.json")
        if args.command == "run":
            if args.output is None:
                fail("缺输出目录")
            args.output.mkdir(parents=True, exist_ok=False)
            destination = args.output
            record = {
                "id": "run-" + uuid4().hex,
                "schema": 1,
                "tool": manifest["name"],
                "version": manifest["version"],
                "command": [
                    "python3",
                    "scripts/run.py",
                    "run",
                    str(args.input),
                    str(destination),
                ],
                "cwd": str(Path.cwd()),
                "time": datetime.now(timezone.utc).isoformat(),
                "status": "failed",
                "approval": False,
                "package": files(),
            }
        elif args.output is not None:
            fail("仅 run 接受输出目录")
        request = load(args.input)
        kind = "review" if args.command == "check-review" else "input"
        validate(load(ROOT / "schemas" / (kind + ".json")), request, kind)
        if kind == "review":
            if request["module"] != manifest["name"]:
                fail("复核模块与当前模块不符")
            if (
                request["decision"] == "revise"
                and not request.get("retest", "").strip()
            ):
                fail("退回时必须说明复验方式")
            datetime.fromisoformat(request["time"])
            print(json.dumps({"validated": True, "approval": False}))
            return 0
        if not 1 <= Fraction(request["fps"]) <= 120:
            fail("input.fps 超出 1 至 120 帧每秒")
        env = environment(manifest)
        source = sources(request)
        if destination:
            write(destination / "request.json", request)
            record.update(
                environment=env,
                sources=source,
                request=digest(destination / "request.json"),
            )
        result = process(request, destination)
        result["schema"] = 1
        validate(load(ROOT / "schemas/output.json"), result, "output")
        if destination:
            if source != sources(request) or record["package"] != files():
                fail("执行中输入文件或规则已变化")
            write(destination / "result.json", result)
            record.update(
                status=result["status"],
                outputs={
                    p.name: digest(p)
                    for p in sorted(destination.iterdir())
                    if p.is_file()
                },
            )
        print(
            json.dumps(
                {"validated": True, "status": result["status"]}, ensure_ascii=False
            )
        )
        return 2 if result["status"] == "blocked" else 0
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        StopIteration,
        OSError,
        ArithmeticError,
        subprocess.SubprocessError,
    ) as exc:
        message = str(exc) or "缺输入流"
        record["error"] = message
        print("退回", message, file=sys.stderr)
        return 2
    finally:
        if destination:
            record["elapsed_seconds"] = round(time.monotonic() - start, 4)
            write(destination / "record.json", record)
