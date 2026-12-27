"""Independent short-cut audit using decoded frame timestamps and source waveform.

Tests source cuts before effects, using the energy contour when the tempo changes. An inconclusive
match is reported separately, never turned into speech or creative approval.
"""

import argparse
import json
import re
import subprocess
from bisect import bisect_right
from fractions import Fraction
from pathlib import Path

import numpy as np

from check_plan import require
from shadow import sha
from workflow_project import load, save

RATE = 12000
SIZE = 160


def pictures(path, begin, end):
    args = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-copyts",
        "-ss",
        str(begin),
        "-i",
        path,
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        f"trim=end={end},scale={SIZE}:{SIZE}:flags=area,format=gray,showinfo=checksum=0",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-",
    ]
    r = subprocess.run(args, check=True, capture_output=True)
    log = r.stderr.decode(errors="replace")
    tb = Fraction(re.search(r"config in time_base: (\d+/\d+)", log)[1])
    pts = [int(s) * tb for s in re.findall(r"\bn:\s*\d+\s+pts:\s*(-?\d+)", log)]
    frames = np.frombuffer(r.stdout, dtype=np.uint8).reshape(-1, SIZE, SIZE)
    require(len(pts) == len(frames) > 0 and pts == sorted(pts), "解码图像与 PTS 不对应")
    return pts, frames


def sound(path, track, begin, end):
    b = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(begin),
            "-i",
            path,
            "-t",
            str(end - begin),
            "-map",
            f"0:a:{track}",
            "-ac",
            "1",
            "-af",
            f"aresample={RATE}:first_pts=0",
            "-f",
            "f32le",
            "-",
        ]
    )
    return np.frombuffer(b, dtype="<f4").astype(np.float64)


def waveform(ref, body, at, pos, length):
    # Match a 0.15 s speech window independently of the cut's declared offset.
    gap = round(0.1 * RATE)
    span = min(round(0.15 * RATE), length)
    candidate = ref[at : at + span]
    if len(candidate) != span or span < 120 or np.mean(candidate**2) < 1e-7:
        return {"status": "quiet"}
    shifted = np.pad(body, (gap, gap))[pos : pos + span + 2 * gap]
    corr = np.correlate(shifted, candidate, "valid")
    power = np.cumsum(np.r_[0.0, shifted**2])
    score = corr / np.sqrt(
        np.maximum(1e-20, np.dot(candidate, candidate) * (power[span:] - power[:-span]))
    )
    peak = int(np.argmax(score))
    lag = peak - gap
    return {
        "status": "match" if score[peak] >= 0.8 and abs(lag) <= RATE / 100 else "check",
        "offset_ms": round(1000 * lag / RATE, 3),
        "correlation": round(float(score[peak]), 5),
    }


def tempo_check(raw, edited, a, b, start, stop, speed):
    """Estimate sync with a 10 ms energy envelope. Do not claim sample accuracy after tempo changes."""
    half = round(RATE * 0.012)

    def shape(wave, centers):
        power = np.r_[0, np.cumsum(wave**2)]
        idx = np.rint(centers).astype(int)
        low, high = np.clip(idx - half, 0, len(wave)), np.clip(idx + half, 0, len(wave))
        return np.log1p(1e7 * (power[high] - power[low]) / np.maximum(high - low, 1))

    offsets = (
        np.arange(0.02, min((b - a) / speed, stop - start) / RATE - 0.02, 0.01) * RATE
    )
    if len(offsets) < 10:
        return {"status": "check", "issue": "短于可测有效时长"}
    source = shape(raw, a + offsets * speed)
    if np.std(source) < 0.2:
        return {"status": "quiet"}
    candidates = []
    extent = min(25, len(offsets) // 4)
    for shift in range(-extent, extent + 1):
        centers = start + offsets + shift * RATE / 100
        good = (centers >= start + half) & (centers < stop - half)
        actual = shape(edited, centers[good])
        if np.std(actual) < 0.05 or np.std(source[good]) < 0.05:
            continue
        corr = float(np.corrcoef(source[good], actual)[0, 1])
        candidates.append((corr, -abs(shift), shift))
    if not candidates:
        return {"status": "check", "issue": "响度轮廓不足"}
    score, _, shift = max(candidates)
    return {
        "status": "match" if score >= 0.55 and abs(shift) <= 8 else "check",
        "offset_ms": shift * 10,
        "correlation": round(score, 4),
        "method": "变速前后响度轮廓，10 毫秒分辨率",
    }


def audit(req, body):
    src = Path(req["source"])
    cuts = req["cuts"]
    fps = Fraction(req["fps"])
    lo = max(0, int(float(cuts[0]["in"])) - 2)
    hi = int(float(cuts[-1]["out"])) + 1
    require(0 < hi - lo <= 90, "按最长 90 秒的原片窗口分组复验")
    total = sum(
        round(
            (Fraction(str(c["out"])) - Fraction(str(c["in"])))
            * fps
            / Fraction(str(c["speed"]))
        )
        for c in cuts
    )
    body_limit = int(total / fps) + 2
    require(0 < total and body_limit <= 180, "需按短段分开核对")
    pts, images = pictures(src, lo, hi)
    body_pts, rendered = pictures(body, 0, body_limit)
    raw = sound(src, req["audio_track"], lo, hi)
    edited = sound(body, 0, 0, body_limit)
    cursor = 0
    sections = []
    status = "measured"
    for cut in cuts:
        a, b = Fraction(str(cut["in"])), Fraction(str(cut["out"]))
        speed = Fraction(str(cut["speed"]))
        count = round((b - a) * fps / speed)
        checks = {
            "source": [float(a), float(b)],
            "speed": float(speed),
            "frames": [cursor, cursor + count],
            "confirmed": 0,
            "indistinct": 0,
            "mismatch": [],
            "audio": [],
        }
        for j in range(count):
            f = cursor + j
            if f >= len(rendered):
                checks["mismatch"].append({"frame": f, "issue": "missing"})
                continue
            i = bisect_right(pts, a + j * speed / fps) - 1
            require(i >= 0, "缺剪口前帧")
            require(abs(body_pts[f] - f / fps) <= Fraction(1, 100000), "正文非等距帧")
            # Compare nearby source frames to tell a genuine slip from AAC/H.264 loss.
            first = max(0, i - 2)
            options = images[first : i + 3].astype(np.float32)
            diff = options - rendered[f]
            costs = np.mean(diff**2, axis=(1, 2))
            best = int(np.argmin(costs))
            expected = float(costs[i - first])
            if expected > 12 or expected > float(costs[best]) * 1.15 + 0.20:
                checks["mismatch"].append(
                    {
                        "frame": f,
                        "expected": float(pts[i]),
                        "nearest": float(pts[best + first]),
                        "mse": round(expected, 3),
                        "best": round(float(costs[best]), 3),
                    }
                )
            elif len(costs) > 1 and np.partition(costs, 1)[1] < expected * 1.15 + 0.2:
                checks["indistinct"] += 1
            else:
                checks["confirmed"] += 1
        length = min(round((b - a) * RATE), round(count * RATE / fps))
        offsets = sorted(
            set(max(0, int((length - 0.15 * RATE) * pct)) for pct in (0.08, 0.5, 0.92))
        )
        if speed != 1:
            offsets = []
            checks["audio"].append(
                tempo_check(
                    raw,
                    edited,
                    round((a - lo) * RATE),
                    round((b - lo) * RATE),
                    round(cursor * RATE / fps),
                    round((cursor + count) * RATE / fps),
                    float(speed),
                )
            )
        for offset in offsets:
            result = waveform(
                raw,
                edited,
                round((a - lo) * RATE) + offset,
                round(cursor * RATE / fps) + offset,
                length - offset,
            )
            checks["audio"].append(
                result
                | {"body_ms": round(1000 * (cursor / fps + Fraction(offset, RATE)))}
            )
        if checks["mismatch"] or any(v["status"] == "check" for v in checks["audio"]):
            status = "review"
        if not any(v["status"] == "match" for v in checks["audio"]):
            status = "review"
        sections.append(checks)
        cursor += count
    return {
        "source": sha(src),
        "body": sha(body),
        "frames": [cursor, len(rendered)],
        "status": status if cursor == len(rendered) else "review",
        "cuts": sections,
        "scope": "未包装底片对照，原速核波形、变速核响度轮廓。低差异邻帧单列。逐刀听审另记。",
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("request", "body", "output"):
        p.add_argument(arg, type=Path)
    args = p.parse_args()
    require(not args.output.exists(), "结果另存")
    r = audit(load(args.request), args.body)
    save(args.output, r)
    print(
        json.dumps(
            {
                "status": r["status"],
                "frames": r["frames"],
                "mismatches": sum(len(c["mismatch"]) for c in r["cuts"]),
            }
        )
    )
    if r["status"] == "review":
        raise SystemExit(2)
