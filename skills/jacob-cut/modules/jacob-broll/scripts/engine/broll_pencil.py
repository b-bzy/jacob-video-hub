#!/usr/bin/env python3
"""Render a pencil following planned strokes, with paper sound on contact only."""

import argparse
from array import array
from bisect import bisect_right
from fractions import Fraction
import json
import math
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
import wave

from PIL import Image, ImageDraw

from .broll_title import INK, SAMPLE_RATE, guard_dialogue, read_dialogue, rms, write_video


# The tail corners are also used for clearance. The nib and shaft lie within
# these signed limits. Pick the direction once per stroke, never in mid-line.
TAIL = (
    (0.83, -0.072),
    (0.97, -0.072),
    (1, -0.04),
    (1, 0.04),
    (0.97, 0.072),
    (0.83, 0.072),
)
AXIS = (0.68, 0.73)


def pencil_size(width, height):
    return min(width, height) * 0.19


def ink_width(size, weight="regular"):
    return max(2, round(min(size) * (0.0115 if weight == "strong" else 0.007)))


def direction_for(points, width, height, weight="regular"):
    size = pencil_size(width, height)
    axes = zip(*points)
    initial = (
        1 if points[0][0] < width * 0.72 else -1,
        -1 if points[0][1] > height * 0.27 else 1,
    )
    chosen = []
    for i, (coords, limit, preferred) in enumerate(zip(axes, (width, height), initial)):
        reach = size * max(
            length * AXIS[i] + abs(side) * AXIS[1 - i] for length, side in TAIL
        )
        room = {1: limit - 1 - max(coords), -1: min(coords) - 1}
        if room[preferred] > reach:
            chosen.append(preferred)
        elif room[-preferred] > reach:
            chosen.append(-preferred)
        else:
            raise ValueError("完整笔路无法容纳笔杆，请调整位置或拆笔")
    # A corner too close to the boundary will also clip the round stroke cap.
    radius = ink_width((width, height), weight) / 2
    if any(
        x - radius < 1
        or y - radius < 1
        or x + radius >= width - 1
        or y + radius >= height - 1
        for x, y in points
    ):
        raise ValueError("线端超出画面，请给笔尖留边")
    return tuple(chosen)


class Stroke:
    def __init__(self, spec, fps, offset, width, height):
        self.start = offset + round(Fraction(str(spec["in"])) * fps)
        self.end = offset + round(Fraction(str(spec["out"])) * fps)
        self.points = [tuple(map(float, point)) for point in spec["points"]]
        if len(self.points) < 2 or any(
            not (0 <= x < width and 0 <= y < height) for x, y in self.points
        ):
            raise ValueError("每笔需要至少两个在画布内的路径点")
        self.distances = [0.0]
        for left, right in zip(self.points, self.points[1:]):
            self.distances.append(self.distances[-1] + math.dist(left, right))
        if self.end <= self.start or self.distances[-1] <= 0:
            raise ValueError("每笔需要正时长和非零笔路")
        self.direction = direction_for(self.points, width, height)

    def trace(self, frame):
        if frame >= self.end:
            return self.points
        t = (frame - self.start + 1) / (self.end - self.start)
        distance = t * self.distances[-1]
        index = bisect_right(self.distances, distance) - 1
        if index == len(self.points) - 1:
            return self.points
        length = self.distances[index + 1] - self.distances[index]
        weight = (distance - self.distances[index]) / length
        previous, following = self.points[index:index + 2]
        tip = tuple(a + (b - a) * weight for a, b in zip(previous, following))
        return [*self.points[:index + 1], tip]


def pencil(draw, tip, direction, size):
    along_x, along_y = direction[0] * AXIS[0], direction[1] * AXIS[1]

    def point(length, side):
        x, y = tip
        return (x + size * (length * along_x - side * along_y),
                y + size * (length * along_y + side * along_x))

    def shape(corners, fill):
        draw.polygon([point(*corner) for corner in corners], fill=fill, outline=INK)

    shape([(0.16, -0.072), (0.83, -0.072), (0.83, 0.072), (0.16, 0.072)], "#dca966")
    shape([(0, 0), (0.16, -0.072), (0.16, 0.072)], "#f7d3a4")
    shape([(0, 0), (0.05, -0.027), (0.05, 0.027)], INK)
    shape(TAIL, "#d69284")
    draw.line([point(0.20, -0.034), point(0.77, -0.034)], fill="#f4c88b", width=max(1, round(size * 0.025)))


class PencilOverlay:
    def __init__(self, size, fps, strokes, weight="regular"):
        self.width, self.height = size
        self.fps = fps
        self.strokes = strokes
        self.line_width = ink_width(size, weight)
        self.pencil_size = pencil_size(*size)

    def frame(self, index):
        result = Image.new("RGBA", (self.width, self.height))
        draw = ImageDraw.Draw(result)
        active = None
        for stroke in self.strokes:
            if index < stroke.start:
                break
            points = stroke.trace(index)
            draw.line(points, fill=INK, width=self.line_width, joint="curve")
            radius = self.line_width / 2
            for x, y in (points[0], points[-1]):
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=INK)
            if index < stroke.end:
                active = (points[-1], stroke.direction)
        if active:
            pencil(draw, *active, self.pencil_size)
        return result


def paper_track(strokes, fps, frame_count, dialogue):
    count = round(frame_count * SAMPLE_RATE / fps)
    samples = array("h", [0]) * count
    rng = Random(29)
    for stroke in strokes:
        start = round(stroke.start * SAMPLE_RATE / fps)
        end = round(stroke.end * SAMPLE_RATE / fps)
        length = end - start
        fast = slow = 0.0
        rub = []
        for i in range(length):
            noise = rng.uniform(-1, 1)
            fast += 0.32 * (noise - fast)
            slow += 0.048 * (noise - slow)
            t = i / SAMPLE_RATE
            edge = min(1, i / 750, (length - i - 1) / 950)
            friction = 0.72 + 0.20 * math.sin(math.tau * 16 * t) + 0.08 * math.sin(math.tau * 35 * t)
            rub.append((fast - slow) * edge * friction)
        power = rms(rub)
        voice = rms(dialogue[start:end])
        target = min(0.012, max(0.004, voice) * 0.085) if dialogue else 0.012
        gain = min(target / power, 0.049 / max(map(abs, rub)))
        samples[start:end] = array("h", [round(x * gain * 32767) for x in rub])
    guard_dialogue(samples, dialogue)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


def load_plan(size, fps, spec, title):
    width, height = size
    if width < 160 or height < 120 or width % 2 or height % 2:
        raise ValueError("画布宽高须为偶数，且至少 160×120")
    offset = 0
    if title is not None:
        if fps != Fraction(title["fps"]) or title["frames"] <= 0:
            raise ValueError("标题和铅笔轨必须使用同一帧率")
        offset = title["frames"]
    duration = Fraction(str(spec["duration"]))
    frame_count = offset + math.ceil(duration * fps)
    strokes = [Stroke(row, fps, offset, width, height) for row in spec["strokes"]]
    cursor = offset
    for stroke in strokes:
        if stroke.start < cursor or stroke.end > frame_count:
            raise ValueError("笔路须在本段内依次展开，每次只画一笔")
        cursor = stroke.end
    if duration <= 0 or not strokes:
        raise ValueError("请提供有效的线稿时长和至少一笔路径")
    return offset, frame_count, strokes


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path, help="包含 size、duration 和 strokes 的 JSON")
    cli.add_argument("--after-title", type=Path, help="配套小标题的时序 JSON，用于自动让出标题时段")
    cli.add_argument("--fps", type=Fraction, default=Fraction(30))
    cli.add_argument("--voice", type=Path, help="可选原声，用于控制沙沙声的电平")
    cli.add_argument("--voice-start", type=Fraction, default=Fraction(0))
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    destinations = [args.output, args.output.with_suffix(".wav"), args.output.with_suffix(".json")]
    if (args.fps <= 0 or args.voice_start < 0 or args.output.suffix.lower() != ".mov"
            or any(dest.exists() for dest in destinations)):
        cli.error("需要正帧率、有效原声起点和未占用的 .mov 输出路径")
    try:
        spec = json.loads(args.plan.read_text(encoding="utf-8"))
        title = json.loads(args.after_title.read_text(encoding="utf-8")) if args.after_title else None
        offset, count, strokes = load_plan(spec["size"], args.fps, spec, title)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        cli.error(str(exc))
    overlay = PencilOverlay(spec["size"], args.fps, strokes)
    dialogue = read_dialogue(args.voice, args.voice_start, count / args.fps)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        video, audio, timing = [Path(tmp) / file.name for file in destinations]
        try:
            write_video(video, overlay, count)
        except subprocess.SubprocessError as exc:
            cli.error(str(exc))
        track = paper_track(strokes, args.fps, count, dialogue)
        with wave.open(str(audio), "wb") as handle:
            handle.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            handle.writeframes(track)
        timing.write_text(json.dumps({"fps": str(args.fps), "frames": count, "title_end_frame": offset,
                                      "contact_frames": [[s.start, s.end] for s in strokes]}, indent=2) + "\n")
        for file, dest in zip((video, audio, timing), destinations):
            file.rename(dest)


if __name__ == "__main__":
    main()
