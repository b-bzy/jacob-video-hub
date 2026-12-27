"""A short test chart and one steady calibration tone."""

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
            "-map",
            "0:v",
            "-map",
            "1:a",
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
        args = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-i", "sample.mp4"]
        subprocess.run(
            [
                *args,
                "-map",
                "0:v",
                "-map",
                "0:a",
                "-map",
                "0:a",
                "-c",
                "copy",
                "double.mp4",
            ],
            check=True,
        )
        subprocess.run(
            [
                *args,
                "-vf",
                "settb=1/30000,setpts='PTS+if(eq(N,17),400,0)'",
                "-enc_time_base",
                "1/30000",
                "-fps_mode",
                "vfr",
                "-c:v",
                "libx264",
                "-c:a",
                "copy",
                "shift.mp4",
            ],
            check=True,
        )
