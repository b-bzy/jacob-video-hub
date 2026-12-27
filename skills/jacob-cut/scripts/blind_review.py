"""Generate a local, muted review pair. No preferences are recorded as approval."""

import argparse
import hashlib
import html
import json
import secrets
import subprocess
from fractions import Fraction
from pathlib import Path


def probe(path):
    data = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_streams",
                "-of",
                "json",
                path,
            ]
        )
    )["streams"][0]
    if data["codec_name"] != "h264" or Fraction(data["avg_frame_rate"]) != Fraction(
        data["r_frame_rate"]
    ):
        raise ValueError("需要同一恒定帧率的 H.264 预览")
    return {
        key: data[key] for key in ("width", "height", "avg_frame_rate", "nb_frames")
    }


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(one, two, dest, cues):
    meta = probe(one)
    if probe(two) != meta:
        raise ValueError("帧数、画幅或帧率不同，不能逐帧比较")
    if digest(one) == digest(two):
        raise ValueError("两侧为同一文件")
    speech = json.loads(cues.read_text())
    if int(meta["nb_frames"]) != speech["frames"] or Fraction(
        meta["avg_frame_rate"]
    ) != Fraction(speech["fps"]):
        raise ValueError("话语时轴不匹配")
    words = (
        [c["word"] for c in speech["beats"]]
        if "beats" in speech
        else [c["text"] for c in speech["cues"]]
    )
    dest.mkdir(parents=True, exist_ok=False)
    pair = secrets.token_hex(8)
    key = {
        "pair": pair,
        "cues": digest(cues),
        "media": meta,
        "approval": False,
        "inputs": {},
    }
    sources = [one, two]
    if secrets.randbelow(2):
        sources.reverse()
    for name, src in zip("AB", sources):
        out = dest / (name + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                src,
                "-map",
                "0:v:0",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-an",
                "-c:v",
                "copy",
                out,
            ],
            check=True,
        )
        if probe(out) != meta:
            raise ValueError("静音副本帧数或画幅变化")
        key["inputs"][name] = {
            "source": str(src.resolve()),
            "original": digest(src),
            "muted": digest(out),
        }
    (dest / "评后对照.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=2) + "\n"
    )
    template = Path(__file__).with_name("blind_review.html").read_text()
    info = {
        "pair": pair,
        "fps": float(Fraction(meta["avg_frame_rate"])),
        "frames": int(meta["nb_frames"]),
    }
    (dest / "index.html").write_text(
        template.replace("__META__", json.dumps(info)).replace(
            "__CUES__", html.escape("　／　".join(words))
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("one", "two", "dest", "cues"):
        p.add_argument(k, type=Path)
    a = p.parse_args()
    prepare(a.one, a.two, a.dest, a.cues)
