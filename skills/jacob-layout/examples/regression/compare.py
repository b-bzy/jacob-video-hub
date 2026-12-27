"""Recreate or recheck one local regression without an editor installation."""

import argparse
from pathlib import Path
import subprocess
import sys
import json

HERE = Path(__file__).resolve().parent
SKILL = HERE.parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from trial_io import need, read, sha


def invoke(*args):
    proc = subprocess.run(
        [sys.executable, SKILL / "scripts" / ENTRY, *args],
        capture_output=True,
        text=True,
    )
    need(proc.returncode == 0, proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("home", type=Path)
    parser.add_argument("--run", action="store_true")
    a = parser.parse_args()
    meta = read(HERE / "case.json")
    need(
        meta in read(SKILL / "examples/index.json") and meta["approval"] == "test-only",
        "案例未登记",
    )
    for file, digest in meta["files"].items():
        need(sha(HERE / file) == digest, "案例内容变化 " + file)
    home = a.home.resolve()
    if a.run:
        home.mkdir(parents=True)
    example(
        home,
        a.run,
        read(HERE / "config/sample.json"),
        read(HERE / "expected/result.json"),
    )
    print("技术对照完成，仍待本期审看")


ENTRY = "run.py"


def example(home, run, cfg, expected):
    for view in cfg["views"]:
        for profile in cfg["profiles"]:
            stem = view + "-" + profile
            path = home / (stem + ".json")
            first = home / stem
            second = home / (stem + "-replay")
            if run:
                invoke(
                    "bind",
                    HERE / "input/plan.json",
                    path,
                    "--view",
                    view,
                    "--profile",
                    profile,
                    "--case",
                    "regression",
                    "--reason",
                    "七种观看任务的同钟对照",
                )
                invoke("validate", path)
                invoke("run", path, first)
                invoke("replay", first, second)
            out = invoke("verify", first)
            rows = out["scenes"]
            check = {
                "starts": [s["start_frame"] for s in rows],
                "modes": [s["mode"] for s in rows],
                "hidden": [s["id"] for s in rows if not s["show_nav"]],
                "backgrounds": [r["style"] for r in out["backgrounds"]],
                "approval": out["approval"],
            }
            need(
                check == expected
                and out["layout"] == view
                and out["profile"] == profile,
                "构图或背景不同 " + stem,
            )
            need(invoke("compare", first, second)["same_outputs"], "重放不同 " + stem)


if __name__ == "__main__":
    main()
