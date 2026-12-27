"""A short test chart with a steady calibration tone and an empty second track."""

import subprocess
from pathlib import Path


def generate(dest):
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-n",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=30:d=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=48000:duration=3,volume=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:d=3",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            dest,
        ],
        check=True,
    )


if __name__ == "__main__":
    generate(Path("sample.mp4"))
    import sys

    if "--edge" in sys.argv:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=970:sample_rate=48000:duration=0.08",
                "tick.wav",
            ],
            check=True,
        )
        Path("renamed.wav").write_bytes(Path("tick.wav").read_bytes())
