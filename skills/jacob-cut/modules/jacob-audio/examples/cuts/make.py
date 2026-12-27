"""Make a three-second synthetic recording. No real speech, assets or approvals."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def sha(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create(directory):
    directory = directory.resolve()
    directory.mkdir(parents=True)
    raw = directory / "校准.mov"
    voice = directory / "剪后.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=64x64:r=30:d=3",
            "-itsoffset",
            "0.300",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=703:sample_rate=48000:duration=2.7",
            "-c:v",
            "libx264",
            "-c:a",
            "pcm_s16le",
            raw,
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            raw,
            "-filter_complex",
            "[0:a:0]aresample=48000:first_pts=0,asplit=2[left][right];"
            "[left]atrim=start_sample=0:end_sample=57600,asetpts=N/SR/TB[a];"
            "[right]atrim=start_sample=81600:end_sample=144000,asetpts=N/SR/TB[b];"
            "[a][b]concat=n=2:v=0:a=1[final]",
            "-map",
            "[final]",
            "-ac",
            "2",
            "-c:a",
            "pcm_s24le",
            voice,
        ],
        check=True,
    )
    timeline = dict(
        track=0,
        fps="30",
        frames=75,
        edits=[
            {
                "in": 0,
                "out": 1.2,
                "speed": 1,
                "reason": "保留初始声画偏移",
                "body_frames": [0, 36],
            },
            {
                "in": 1.7,
                "out": 3,
                "speed": 1,
                "reason": "合成测试删去半秒信号",
                "body_frames": [36, 75],
            },
        ],
        words=[[0.4, 1.1, "样本甲"], [1.25, 2.4, "样本乙"]],
        deletions=[
            {
                "index": 1,
                "word": "标记",
                "in": 1.3,
                "out": 1.6,
                "reason": "检查原片删去段",
            }
        ],
    )
    request = dict(
        schema=1,
        source=str(raw),
        media=str(voice),
        mode="cuts",
        **timeline,
        binding=dict(
            source=sha(raw),
            media=sha(voice),
            timeline=hashlib.sha256(
                json.dumps(timeline, sort_keys=True).encode()
            ).hexdigest(),
        ),
    )
    (directory / "request.json").write_text(
        json.dumps(request, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_folder", type=Path)
    create(parser.parse_args().new_folder)
