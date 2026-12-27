"""Create and independently decode the actual transparent stream and the two sound tracks."""

import hashlib
import shutil
import subprocess
import wave
from fractions import Fraction

from contract import ROOT, digest, fingerprint, load, need, save, schema, validate
from engine import broll_pencil as pen
from engine import broll_title as text
from PIL import Image, ImageDraw


class Shot:
    def __init__(self, x, font, dialogue=None):
        self.fps = validate(x)
        self.x = x
        self.width, self.height = x["size"]
        self.title = (
            text.TitleOverlay([x["title"]], self.width, self.fps, font)
            if x["title"]
            else None
        )
        need(self.title is None or self.title.height <= self.height, "标题超出画布")
        self.strokes = [
            pen.Stroke(
                {
                    "in": str(Fraction(a) / self.fps),
                    "out": str(Fraction(b) / self.fps),
                    "points": row["points"],
                },
                self.fps,
                0,
                self.width,
                self.height,
            )
            for row in x["strokes"]
            for a, b in [row["span"]]
        ]
        self.board = pen.PencilOverlay(
            x["size"], self.fps, self.strokes, x.get("ink_weight", "regular")
        )
        self.palette = load(ROOT / "presets/default.json")["wash"]
        self.voice = text.read_dialogue(dialogue, 0, x["frames"] / self.fps)
        if dialogue:
            need(
                len(self.voice) >= int((x["frames"] - 1) * 48000 / self.fps),
                "输入的本镜人声过短",
            )

    def frame(self, i):
        if i >= self.x["title_frames"]:
            under = Image.new("RGBA", (self.width, self.height))
            draw = ImageDraw.Draw(under)
            for s, stroke in zip(self.x["strokes"], self.strokes):
                if "fill" in s and i >= s.get("fill_at", stroke.end):
                    draw.polygon(stroke.points, fill=self.palette[s["fill"]])
            under.alpha_composite(self.board.frame(i))
            return under
        im = Image.new("RGBA", (self.width, self.height))
        im.alpha_composite(
            self.title.frame(i), (0, (self.height - self.title.height) // 2)
        )
        return im

    def sounds(self):
        args = (self.fps, self.x["frames"], self.voice)
        return {
            "keys.wav": text.keyboard_track(
                self.title.events if self.title else [], *args
            ),
            "paper.wav": pen.paper_track(self.strokes, *args),
        }

    def events(self):
        x = self.x
        words = {c["frame"]: c["word"] for c in x["beats"]}
        reveals = [
            {"stroke": j, "frame": s["fill_at"], "word": words[s["fill_at"]], "fill": s["fill"]}
            for j, s in enumerate(x["strokes"], 1) if "fill_at" in s
        ]
        return {
            **({"reveals": reveals} if reveals else {}),
            "schema": 1,
            "shot": x["shot"],
            "request": fingerprint(x),
            "frames": x["frames"],
            "fps": x["fps"],
            "status": "preview",
            "keys": [e["frame"] for e in self.title.events] if self.title else [],
            "paper": [s["span"] for s in x["strokes"]],
            "tips": [
                {"at": i, "xy": list(s.trace(i)[-1])}
                for s in self.strokes
                for i in range(s.start, s.end)
            ],
        }

    def result(self, folder):
        return {
            **self.events(),
            "artifacts": {
                n: digest(folder / n)
                for n in (
                    "overlay.mov",
                    "keys.wav",
                    "paper.wav",
                    "preview.mp4",
                    "still.png",
                )
            },
        }

    def render(self, folder, reuse=None):
        if reuse is None:
            text.write_video(folder / "overlay.mov", self, self.x["frames"])
            self.frame(self.x["frames"] - 1).save(folder / "still.png")
        else:
            before = load(reuse / "events.json")
            after = self.events()
            need(
                all(before[k] == value for k, value in after.items()),
                "改声音时画面时序、输入或笔尖变化",
            )
            for name in ("overlay.mov", "still.png"):
                shutil.copyfile(reuse / name, folder / name)
                need(digest(folder / name) == before["artifacts"][name], "视觉轨不匹配")
            with Image.open(folder / "still.png") as saved:
                need(
                    saved.convert("RGBA").tobytes()
                    == self.frame(self.x["frames"] - 1).tobytes(),
                    "末帧变化",
                )
        for name, pcm in self.sounds().items():
            with wave.open(str(folder / name), "wb") as f:
                f.setparams((1, 2, 48000, 0, "NONE", ""))
                f.writeframes(pcm)
        if reuse is not None:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    reuse / "preview.mp4",
                    "-i",
                    folder / "keys.wav",
                    "-i",
                    folder / "paper.wav",
                    "-filter_complex",
                    "[1:a][2:a]amix=inputs=2:normalize=0[a]",
                    "-map",
                    "0:v:0",
                    "-map",
                    "[a]",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-movflags",
                    "+faststart",
                    folder / "preview.mp4",
                ],
                check=True,
            )
        else:
            self.make_preview(folder)
        save(folder / "events.json", self.result(folder))
        return self.verify(folder)

    def make_preview(self, folder):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c=0xfaf7ef:s={self.width}x{self.height}:r={self.fps}",
                "-i",
                folder / "overlay.mov",
                "-i",
                folder / "keys.wav",
                "-i",
                folder / "paper.wav",
                "-filter_complex",
                "[0:v][1:v]overlay=shortest=1[v];[2:a][3:a]amix=inputs=2:normalize=0[a]",
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "16",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                folder / "preview.mp4",
            ],
            check=True,
        )

    def verify(self, folder):
        events = load(folder / "events.json")
        schema("output", events)
        target = self.result(folder)
        need(events.get("reveals") == target.get("reveals"), "上色词或上色帧不符")
        marks = {r["frame"] + d for r in target.get("reveals", []) for d in (-1, 0, 1)}
        for k in ("keys", "paper", "tips"):
            for i in range(max(len(events[k]), len(target[k]))):
                if events[k][i : i + 1] != target[k][i : i + 1]:
                    raise ValueError(f"{k} 事件 {i} 不符，预期 {target[k][i : i + 1]}")
        for name, pcm in self.sounds().items():
            with wave.open(str(folder / name), "rb") as f:
                need(
                    (f.getnchannels(), f.getframerate(), f.getsampwidth())
                    == (1, 48000, 2),
                    name + " 音轨规格不符",
                )
                raw = f.readframes(f.getnframes())
                if raw != pcm:
                    offset = next(
                        (i for i, (a, b) in enumerate(zip(raw, pcm)) if a != b),
                        min(len(raw), len(pcm)),
                    )
                    raise ValueError(
                        f"{name} 声音差异 @{int(offset * self.fps / 96000)} 帧"
                    )
        frames = {}
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            folder / "overlay.mov",
            "-pix_fmt",
            "rgba",
            "-f",
            "rawvideo",
            "-",
        ]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
            try:
                for i in range(self.x["frames"]):
                    pixels = proc.stdout.read(self.width * self.height * 4)
                    need(
                        pixels == self.frame(i).tobytes(),
                        f"透明轨与笔尖或标题不符 @{i} 帧",
                    )
                    if i in [
                        0,
                        self.x["frames"] - 1,
                        *events["keys"],
                        *marks,
                        *[s[0] for s in events["paper"]],
                    ]:
                        frames[str(i)] = hashlib.sha256(pixels).hexdigest()
                need(not proc.stdout.read(1) and proc.wait() == 0, "透明轨帧数错误")
            finally:
                if proc.poll() is None:
                    proc.kill()
        need(events == target, "事件、素材摘要或请求已变化")
        return frames
