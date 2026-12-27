"""Try a full return, a too-short cut and an identical replay outside this package."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run import digest, load, need, run, verify, write


def compare(home, create=False):
    meta = load(HERE / "case.json")
    need(
        meta in load(ROOT / "examples/index.json") and meta["approval"] == "test-only",
        "未登记的技术样本",
    )
    for rel, value in meta["files"].items():
        need(digest(HERE / rel) == value, "技术样本变化 " + rel)
    expected = load(HERE / "expected/result.json")
    source = home / "chart.mp4"
    if create:
        home.mkdir(parents=True, exist_ok=False)
        cfg = load(HERE / "config/sample.json")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-n",
                "-nostdin",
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
                source,
            ],
            check=True,
        )
        req = load(HERE / "input/plan.json") | {
            "source": str(source),
            "source_sha256": digest(source),
        }
        write(home / "request.json", req)
        run(req, home / "control")
        for name, patch in (
            ("short", {"frames": 44}),
            ("mismatch", {"body_frames": 91}),
        ):
            try:
                run(req | patch, home / name)
            except ValueError as e:
                need(expected[name] in str(e), "退回原因不符 " + str(e))
            else:
                raise ValueError("未拦截 " + name)
        subprocess.run(
            [
                sys.executable,
                ROOT / "scripts/run.py",
                "replay",
                home / "control",
                home / "replay",
            ],
            capture_output=True,
            check=True,
        )
    a, x, out = verify(home / "control", source)
    b, y, new = verify(home / "replay", source)
    need(
        a["id"] != b["id"] and b["parent"] == a["id"] and out == new,
        "重放内容或编号错误",
    )
    need(
        out["approval"] is False
        and out["delivery"] is False
        and out["audio_packets"] > 0,
        "试验范围或音频异常",
    )
    for key, value in expected["control"].items():
        need(out[key] == value, "试样不符 " + key)
    for label in ("short", "mismatch"):
        bad = load(home / label / "record.json")
        need(
            bad["status"] == "failed"
            and expected[label] in bad["error"]
            and bad["approval"] is False
            and not (home / label / "result.json").exists(),
            "错误试样未正确退回 " + label,
        )
    print(
        json.dumps(
            {
                "control": a["id"],
                "repeat": b["id"],
                "frames": out["frames"],
                "audio_packets": out["audio_packets"],
                "approval": False,
                "faults": 2,
            }
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--run", action="store_true")
    a = p.parse_args()
    compare(a.folder.resolve(), a.run)
