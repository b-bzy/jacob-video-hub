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


ENTRY = "choices.py"


def example(home, run, cfg, expected):
    path = home / "request.json"
    if run:
        src = home / "sample.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                cfg["video"],
                "-f",
                "lavfi",
                "-i",
                cfg["audio"],
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                src,
            ],
            check=True,
        )
        flags = []
        font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        if (
            not Path("/System/Library/Fonts/Hiragino Sans GB.ttc").exists()
            and font.is_file()
        ):
            import shutil

            shutil.copyfile(font, home / font.name)
            flags = ["--font", font.name]
        invoke(
            "bind",
            cfg["style"],
            HERE / "input/plan.json",
            path,
            "--root",
            home,
            "--case",
            "choice",
            "--reason",
            "合成首句复测",
            "--video",
            src,
            "--frames",
            str(cfg["frames"]),
            *flags,
        )
        invoke("validate", path)
        invoke("run", path, home / "first")
        invoke("replay", home / "first", home / "again")
    out = invoke("verify", home / "first", "--root", home)
    check = {k: out[k] for k in ("frames", "mode", "approval")}
    check.update(
        {k: out["mapping"][k] for k in ("body_delta_frames", "voice_delay_frames")}
    )
    check["events"] = len(out["sound"]["events"])
    need(
        check == expected
        and all(r["status"] == "measured" for r in out["sound"]["voice_checks"]),
        "首句动作或原声不同",
    )
    need(
        invoke("compare", home / "first", home / "again", "--root", home)[
            "same_outputs"
        ],
        "重放不同",
    )


if __name__ == "__main__":
    main()
