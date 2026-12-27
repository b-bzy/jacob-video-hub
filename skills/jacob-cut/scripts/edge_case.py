"""Standalone positive/negative replay. The packaged copy belongs in examples/edge/compare.py."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

CASE = Path(__file__).resolve().parent
ROOT = CASE.parents[1]


def need(ok, why):
    if not ok:
        raise ValueError(why)


def run(destination, create=False):
    sys.path.insert(0, str(ROOT / "scripts"))
    from module_io import load, digest, files, sources, write

    data = load(CASE / "case.json")
    manifest = load(ROOT / "manifest.json")
    need(
        data in load(ROOT / "examples/index.json")
        and data["kind"] == "Edge"
        and data["skill"] == manifest["name"]
        and data["version"] == manifest["version"]
        and data["approval"] == "test-only",
        "案例版本、用途或索引不同",
    )
    for rel, key in data["files"].items():
        f = (CASE / rel).resolve()
        need(f.is_relative_to(CASE) and digest(f) == key, "案例输入或预期变化 " + rel)
    variants = load(CASE / "config/variants.json")
    expected = load(CASE / "expected/results.json")
    need(
        variants.keys() == expected.keys()
        and "control" in variants
        and len(variants) > 1,
        "缺正反对照",
    )
    if create:
        destination.mkdir(parents=True, exist_ok=False)
        generator = ROOT / "examples/make_sample.py"
        if generator.is_file():
            subprocess.run(
                [sys.executable, generator, "--edge"], cwd=destination, check=True
            )
    outcomes = []
    for name, variant in variants.items():
        need(name.isidentifier(), "案例编号非法")
        request = CASE / "input" / (name + ".json")
        output = destination / name
        check = expected[name]
        entry = load(request)
        if create:
            proc = subprocess.run(
                [sys.executable, ROOT / "scripts/run.py", "run", request, output],
                cwd=destination,
                text=True,
                capture_output=True,
            )
            need(
                proc.returncode == check["exit"],
                name + " 返回值不符 " + proc.stderr[:256],
            )
        receipt = load(output / "record.json")
        need(
            receipt["tool"] == manifest["name"]
            and receipt["version"] == manifest["version"]
            and receipt["package"] == files()
            and receipt["approval"] is False
            and receipt["status"] == check["status"]
            and load(output / "request.json") == entry
            and receipt["request"] == digest(output / "request.json"),
            name + " 输入、版本或结论不同",
        )
        prev = os.getcwd()
        try:
            os.chdir(destination)
            need(receipt["sources"] == sources(entry), name + " 试验素材变化")
        finally:
            os.chdir(prev)
        if check["status"] == "failed":
            need(
                check["message"] in receipt["error"]
                and not (output / "result.json").exists(),
                name + " 失败原因不符",
            )
        else:
            need(
                "result.json" in receipt["outputs"]
                and all(
                    Path(f).name == f and digest(output / f) == key
                    for f, key in receipt["outputs"].items()
                ),
                name + " 产物变化",
            )
            result = load(output / "result.json")
            need(result["status"] == check["status"], name + " 输出与运行结论不同")
            for path, value in check.get("values", {}).items():
                obj = result
                for step in path.split("."):
                    obj = obj[int(step)] if isinstance(obj, list) else obj[step]
                need(obj == value, name + " 实测不符 " + path)
            if check.get("message"):
                need(
                    check["message"]
                    in json.dumps(result["issues"], ensure_ascii=False),
                    name + " 未定位到预期问题",
                )
        outcomes.append(
            {
                "id": name,
                "run": receipt["id"],
                "status": receipt["status"],
                "check": variant,
                "record": digest(output / "record.json"),
            }
        )
    report = {
        "case": data["id"],
        "version": data["version"],
        "variants": outcomes,
        "approval": False,
    }
    if create:
        write(destination / "comparison.json", report)
    else:
        need(load(destination / "comparison.json") == report, "对照结论与实测不同")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--run", action="store_true")
    a = p.parse_args()
    try:
        run(a.directory.resolve(), a.run)
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        p.exit(2, "退回 " + str(exc) + "\n")
