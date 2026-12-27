#!/usr/bin/env python3
"""Create a transparent B-roll heading and a synchronized, quiet key track."""

import argparse
from array import array
from fractions import Fraction
import json
import math
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
from unicodedata import combining, normalize
import wave

from PIL import Image, ImageDraw, ImageFont


SAMPLE_RATE = 48000
WORKSPACE_FONT = Path("font.ttf")
INK = "#263735"
ACCENT = "#2d694a"
BOUNCE_SECONDS = Fraction("0.2")
KEY_INTERVAL = Fraction("0.105")
ROW_PAUSE = Fraction("0.06")


def characters(line):
    units = []
    for char in normalize("NFC", line):
        variation = 0xFE00 <= ord(char) <= 0xFE0F or 0xE0100 <= ord(char) <= 0xE01EF
        if units and (combining(char) or variation):
            units[-1] += char
        else:
            units.append(char)
    return units


def title_events(lines, fps):
    events = []
    time = Fraction(1, 6)
    for row, line in enumerate(lines):
        for column, char in enumerate(characters(line)):
            if char.isspace():
                continue
            frame = round(time * fps)
            if events:
                frame = max(frame, events[-1]["frame"] + 1)
            events.append({"row": row, "column": column, "char": char, "frame": frame})
            time += KEY_INTERVAL
        time += ROW_PAUSE
    return events


class TitleOverlay:
    def __init__(self, lines, width, fps, font_path):
        self.width = width
        self.fps = fps
        self.events = title_events(lines, fps)
        padding = round(width * 0.04)
        preferred = round(width * 0.091)
        minimum = round(width * 0.052)
        for size in range(preferred, minimum - 1, -1):
            font = ImageFont.truetype(str(font_path), size)
            gap = size * 0.04
            widest = max(sum(font.getlength(char) + gap for char in characters(line)) for line in lines)
            if widest <= width - 2 * padding:
                break
        else:
            raise ValueError("小标题太长，请缩短文字或拆成两行")
        row_height = round(size * 1.26)
        self.height = 2 * math.ceil((padding + len(lines) * row_height + size * 0.25) / 2)
        event_for = {(event["row"], event["column"]): event for event in self.events}
        self.glyphs = []
        for row, line in enumerate(lines):
            x = padding
            baseline = padding + (row + 1) * row_height - round(size * 0.20)
            for col, char in enumerate(characters(line)):
                if not char.isspace():
                    event = event_for[row, col]
                    left, top, right, bottom = font.getbbox(char, anchor="ls")
                    tile = Image.new("RGBA", (max(1, right - left + 4), max(1, bottom - top + 4)))
                    ImageDraw.Draw(tile).text((2 - left, 2 - top), char, font=font,
                                              fill=INK if row == 0 else ACCENT, anchor="ls")
                    self.glyphs.append((event["frame"], round(x + left - 2), baseline + top - 2, tile))
                x += font.getlength(char) + gap
        self.settled_frame = self.events[-1]["frame"] + math.ceil(BOUNCE_SECONDS * fps)
        self.settled = None
        self.settled = self.frame(self.settled_frame)

    def frame(self, index):
        if self.settled is not None and index >= self.settled_frame:
            return self.settled
        image = Image.new("RGBA", (self.width, self.height))
        for frame, x, y, tile in self.glyphs:
            if index < frame:
                break
            age = float(Fraction(index - frame) / self.fps)
            phase = min(1, age / float(BOUNCE_SECONDS))
            bounce = math.sin(math.pi * phase) * math.exp(-age * 5)
            scale = 1 + 0.065 * bounce
            width = round(tile.width * scale)
            height = round(tile.height * scale)
            glyph = tile if (width, height) == tile.size else tile.resize((width, height), Image.Resampling.LANCZOS)
            image.alpha_composite(glyph, (x - (width - tile.width) // 2,
                                          y - (height - tile.height) // 2 - round(bounce * tile.height * 0.085)))
        return image


def key_sound(rng):
    variation = rng.uniform(0.92, 1.075)
    samples = []
    noise = 0.0
    for i in range(round(0.064 * SAMPLE_RATE)):
        t = i / SAMPLE_RATE
        noise = 0.66 * noise + 0.34 * rng.uniform(-1, 1)
        body = 0.52 * math.sin(math.tau * 590 * variation * t) + 0.23 * math.sin(math.tau * 1460 * variation * t)
        release = 0.13 * noise * math.exp(-((t - 0.032) / 0.005) ** 2)
        samples.append(((body + 0.48 * noise) * math.exp(-t * 122) + release) * min(1, t / 0.0014))
    return samples


def rms(samples):
    return math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0.0


def guard_dialogue(track, dialogue):
    """Reduce effects over soft syllables. Never alter the voice, timing or silence."""
    if not dialogue or not any(track):
        return
    hop = SAMPLE_RATE // 100
    # Protect each 40 ms interval, including its interior interpolation knots.
    gains = [1.0] * ((len(track) + hop - 1) // hop + 4)
    for j, start in enumerate(range(0, len(track), hop)):
        # Cover the 20 ms leading edge as well. A frame-aligned effect can
        # straddle two global analysis windows at almost any sample offset.
        for length in (2, 4):
            end = min(start + length * hop, len(track))
            effect = rms(track[start:end]) / 32767
            if effect:
                # A floor keeps light pencil contact audible during genuine pauses.
                voice = max(0.002, rms(dialogue[start:end]))
                bound = min(1, 0.16 * voice / effect)
                for i in range(j, j + length + 1):
                    gains[i] = min(gains[i], bound)
    # Look ahead by limiting changes in each direction. Never lift a quiet knot.
    for j in range(len(gains) - 2, -1, -1):
        gains[j] = min(gains[j], gains[j + 1] * math.sqrt(2))
    for j in range(1, len(gains)):
        gains[j] = min(gains[j], gains[j - 1] * math.sqrt(1.5))
    for j, start in enumerate(range(0, len(track), hop)):
        a, b = gains[j:j + 2]
        if a == b == 1.0:
            continue
        for i in range(start, min(start + hop, len(track))):
            track[i] = round(track[i] * (a + (b - a) * (i - start) / hop))


def keyboard_track(events, fps, frame_count, dialogue):
    count = round(Fraction(frame_count, 1) * SAMPLE_RATE / fps)
    track = array("h", [0]) * count
    rng = Random(17)
    for event in events:
        index = round(Fraction(event["frame"], 1) * SAMPLE_RATE / fps)
        sound = key_sound(rng)
        gain = 0.063 / max(map(abs, sound))
        line_rms = rms(dialogue[index:index + len(sound)])
        if dialogue:
            gain = min(gain, max(0.004, line_rms) * 0.10 / rms(sound))
        for offset, value in enumerate(sound):
            if index + offset >= count:
                break
            track[index + offset] += round(value * gain * 32767)
    guard_dialogue(track, dialogue)
    if sys.byteorder != "little":
        track.byteswap()
    return track.tobytes()


def read_dialogue(source, start, duration):
    if source is None:
        return array("f")
    samples = array("f", subprocess.check_output([
        "ffmpeg", "-v", "error", "-nostdin", "-ss", str(float(start)), "-i", str(source),
        "-t", str(float(duration)), "-map", "0:a:0", "-ar", str(SAMPLE_RATE), "-ac", "1", "-f", "f32le", "-",
    ]))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def write_video(file, overlay, frame_count):
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pixel_format", "rgba",
           "-video_size", f"{overlay.width}x{overlay.height}", "-framerate", str(overlay.fps),
           "-i", "-", "-an", "-c:v", "qtrle", "-pix_fmt", "argb", str(file)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        with process.stdin:
            for index in range(frame_count):
                process.stdin.write(overlay.frame(index).tobytes())
        if process.wait():
            raise RuntimeError("无法导出透明标题轨")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--line", required=True, action="append", help="一行手绘小标题，可以传两次")
    cli.add_argument("--width", required=True, type=int, help="画布上预留给小标题的实际像素宽度")
    cli.add_argument("--fps", default=Fraction(30), type=Fraction)
    cli.add_argument("--duration", required=True, type=Fraction, help="小标题在本幕保留的总秒数")
    cli.add_argument("--font", type=Path, help="指定支持标题字符的手写字体")
    cli.add_argument("--voice", type=Path, help="用原声音轨控制重叠时的键音音量")
    cli.add_argument("--voice-start", default=Fraction(0), type=Fraction, help="原声中该幕的起始秒数")
    cli.add_argument("--output", required=True, type=Path, help="透明 MOV 路径，同目录另存键音 WAV 和时序 JSON")
    args = cli.parse_args()
    lines = [line.strip() for line in args.line]
    if not 1 <= len(lines) <= 2 or any(not line or not line.isprintable() for line in lines):
        cli.error("请输入一至两行可显示的小标题")
    if args.width < 160 or args.width % 2 or args.fps <= 0 or args.duration <= 0 or args.voice_start < 0:
        cli.error("请提供可用的标题宽度、帧率、时长和原声起点")
    if args.output.suffix.lower() != ".mov":
        cli.error("输出必须为 .mov")
    font = args.font or WORKSPACE_FONT
    if not font.is_file():
        cli.error("请用 --font 提供项目的中文手写字体")
    destinations = [args.output, args.output.with_suffix(".wav"), args.output.with_suffix(".json")]
    if any(p.exists() for p in destinations):
        cli.error("输出已存在，请使用新的文件名")
    try:
        overlay = TitleOverlay(lines, args.width, args.fps, font)
    except ValueError as exc:
        cli.error(str(exc))
    count = math.ceil(args.duration * args.fps)
    if count <= overlay.settled_frame:
        cli.error("片段太短，请缩短标题或延长它在本幕的保留时间")
    dialogue = read_dialogue(args.voice, args.voice_start, Fraction(count) / args.fps)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temporary:
        video, audio, timing = [Path(temporary) / dest.name for dest in destinations]
        write_video(video, overlay, count)
        keys = keyboard_track(overlay.events, args.fps, count, dialogue)
        with wave.open(str(audio), "wb") as file:
            file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            file.writeframes(keys)
        metadata = {"width": overlay.width, "height": overlay.height, "fps": str(args.fps),
                    "frames": count, "keys": overlay.events}
        timing.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for file, dest in zip((video, audio, timing), destinations):
            file.rename(dest)


if __name__ == "__main__":
    main()
