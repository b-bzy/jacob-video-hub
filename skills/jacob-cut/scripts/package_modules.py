"""Copy the controller-free CLI into five standalone skills, or check the release copies."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("roughcut", "audio", "subtitle", "storyboard", "cut-review")


def examples(module):
    """Check the independently executable edge suite before issuing a clean install report."""
    edge = module / "examples/edge"

    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    meta = read(edge / "case.json")
    manifest = read(module / "manifest.json")
    index = read(module / "examples/index.json")
    if (
        [x for x in index if x["id"] == meta["id"]] != [meta]
        or meta["skill"] != manifest["name"]
        or meta["version"] != manifest["version"]
        or meta["kind"] != "Edge"
        or meta["approval"] != "test-only"
    ):
        raise ValueError(f"{module.name} 的边界案例索引、版本或用途不符")
    choices = read(edge / "config/variants.json")
    expected = read(edge / "expected/results.json")
    if (
        choices.keys() != expected.keys()
        or len(choices) < 2
        or "control" not in choices
        or not all(x.isidentifier() for x in choices)
    ):
        raise ValueError(f"{module.name} 的边界案例对照不完整")
    needed = {
        "config/variants.json",
        "expected/results.json",
        *(f"input/{x}.json" for x in choices),
    }
    if not needed.issubset(meta["files"]):
        raise ValueError(f"{module.name} 的边界案例漏记输入或预期文件")
    for rel, sha in meta["files"].items():
        path = (edge / rel).resolve()
        if (
            not path.is_relative_to(edge.resolve())
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != sha
        ):
            raise ValueError(f"{module.name} 的案例文件变化 {rel}")


def check(sync=False):
    source = ROOT / "scripts/module_io.py"
    for name in NAMES:
        d = ROOT / "modules" / ("jacob-" + name)
        cli = d / "scripts/module_io.py"
        if sync:
            shutil.copyfile(source, cli)
        if not cli.is_file() or cli.read_bytes() != source.read_bytes():
            raise ValueError(name + " 的接口副本已漂移，检查后使用 --sync")
        if name in ("roughcut", "audio", "cut-review"):
            note = ROOT / "references/27-dialogue-review.md"
            target = d / "references/listen.md"
            if sync:
                shutil.copyfile(note, target)
            if not target.is_file() or note.read_bytes() != target.read_bytes():
                raise ValueError(name + " 的复听说明未同步")
            scanner = ROOT / "scripts/dialogue_review.py"
            standalone = d / "scripts/dialogue_review.py"
            if sync:
                shutil.copyfile(scanner, standalone)
            if (
                not standalone.is_file()
                or scanner.read_bytes() != standalone.read_bytes()
            ):
                raise ValueError(name + " 的逐窗听审规则与总控不一致")
        if name == "storyboard":
            quote = ROOT / "scripts/spoken_quote.py"
            local = d / "scripts/spoken_quote.py"
            if sync:
                shutil.copyfile(quote, local)
            if not local.is_file() or local.read_bytes() != quote.read_bytes():
                raise ValueError("分镜与总控的原话核对规则不一致")
        template = ROOT / "scripts/edge_case.py"
        helper = d / "examples/edge/compare.py"
        if sync:
            shutil.copyfile(template, helper)
        if not helper.is_file() or helper.read_bytes() != template.read_bytes():
            raise ValueError(name + " 缺独立对照入口或与总控模板有差异")
        for item in (
            "examples/edge/case.json",
            "examples/edge/README.md",
            "examples/edge/reproduce.sh",
            "examples/edge/config/variants.json",
            "examples/edge/input/control.json",
            "examples/edge/expected/results.json",
            "SKILL.md",
            "README.md",
            "manifest.json",
            "CHANGELOG.md",
            "references/process.md",
            "schemas/input.json",
            "schemas/output.json",
            "schemas/review.json",
            "scripts/run.py",
            "examples/index.json",
            "examples/request.json",
            "tests/test_package.py",
        ):
            if not (d / item).is_file():
                raise ValueError(name + " 缺 " + item)
        examples(d)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sync", action="store_true", help="核对总控脚本变更后更新所有副本")
    check(p.parse_args().sync)
    print("五个候选模块的目录和接口副本一致")
