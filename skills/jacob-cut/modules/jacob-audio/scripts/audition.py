"""Read the source and final speech separately. Never use written subtitles as spoken words."""

from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryFile
import wave
import re

from module_io import digest, fail

RATE = 48000
SAMPLE = 6
BLOCK = RATE // 100


def require(ok, why):
    if not ok:
        fail(why)


def timeline(request):
    values = {
        k: request[k] for k in ("track", "fps", "frames", "edits", "words", "deletions")
    }
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def stream(path, track):
    data = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", path]
        )
    )
    audio = [p for p in data["streams"] if p["codec_type"] == "audio"]
    require(0 <= track < len(audio), "音轨不存在")
    video = next((p for p in data["streams"] if p["codec_type"] == "video"), None)
    if video:
        require(Fraction(video["start_time"]) == 0, "视频非零起点，需要先同步")
    return audio[track]


def plan(request):
    for key in ("binding", "media", "edits", "words", "deletions"):
        require(key in request, "cuts 缺字段 " + key)
    require("events" not in request, "逐刀复听不得加入声音事件")
    pin = request["binding"]
    require(
        timeline(request) == pin["timeline"], "剪辑表、词组或音轨编号与锁定版本不符"
    )
    raw = Path(request["source"]).resolve(strict=True)
    voice = Path(request["media"]).resolve(strict=True)
    require(raw != voice, "须分别提供未剪原片和剪后人声")
    require(
        digest(raw) == pin["source"] and digest(voice) == pin["media"],
        "原片或人声与锁定版本不符",
    )
    fps = Fraction(request["fps"])
    cap = request["frames"]
    a = stream(raw, request["track"])
    v = stream(voice, 0)
    start = Fraction(a.get("start_time", "0"))
    end = start + Fraction(a["duration"])
    require(
        v["codec_name"] == "pcm_s24le"
        and int(v["sample_rate"]) == RATE
        and v["channels"] in (1, 2)
        and Fraction(v.get("start_time", "0")) == 0,
        "请使用正文零点开始的 48 kHz 单声道或双声道 24 位人声",
    )
    n = round(cap * RATE / fps)
    require(round(Fraction(v["duration"]) * RATE) == n, "人声采样数和正文帧数不符")
    last = Fraction(0)
    cursor = 0
    edits = request["edits"]
    ordered = sorted(edits, key=lambda e: e["in"])
    for e in ordered:
        require(last <= e["in"] < e["out"], "原片剪口重叠或越界")
        last = e["out"]
    for i, e in enumerate(edits, 1):
        x, y, k = (Fraction(str(e[field])) for field in ("in", "out", "speed"))
        left, right = e["body_frames"]
        require(
            0 <= x < y <= end + Fraction(1, 1000) and y > start,
            f"第 {i} 段原片越界或重叠",
        )
        require(
            left == cursor < right and right - left == round((y - x) * fps / k),
            f"第 {i} 段正文帧、源时长和倍速不符",
        )
        cursor = right
        last = y
    require(cursor == cap, "剪辑表没有覆盖全部正文")
    last = 0
    for i, (x, y, _) in enumerate(request["words"]):
        require(last <= x < y <= float(cap / fps) + 1e-6, f"词组 {i} 时间重叠或越界")
        last = y
    points = []
    for j in range(len(edits) + 1):
        left = edits[j - 1] if j else None
        right = edits[j] if j < len(edits) else None
        t = left["body_frames"][1] if left else 0
        lo, hi = max(0, t - round(fps)), min(cap, t + round(fps))
        u = round(RATE * Fraction(str(left["out"] if left else right["in"])))
        v = round(RATE * Fraction(str(right["in"] if right else left["out"])))
        heard = "".join(
            w
            for a, b, w in request["words"]
            if a < float(hi / fps) and b > float(lo / fps)
        )
        points.append(
            dict(
                frame=t,
                listen_frames=[lo, hi],
                source_samples=[u, v],
                heard=heard,
                deletions=[],
                reason=right["reason"] if right else "核对末字收音和下一句是否混入。",
            )
        )
    previous = -1
    end = 0
    for item in request["deletions"]:
        x, y = item["in"], item["out"]
        require(previous < item["index"] and end <= x < y, "删词顺序或时间异常")
        require(not any(e["in"] < y and e["out"] > x for e in edits),"删词出现在保留片段中")
        j = next(
            (
                i
                for i in range(1, len(edits))
                if edits[i - 1]["out"] <= x < y and
                next((e["in"] for e in ordered if e["in"] >= edits[i-1]["out"]), None) is not None
                and y <= min(e["in"] for e in ordered if e["in"] >= edits[i-1]["out"])
            ),
            None,
        )
        require(j is not None, "删词不在实际剪口间隙 " + item["word"])
        points[j]["deletions"].append(item)
        previous = item["index"]
        end = y
    return raw, voice, fps, points, n


def decode(media, track, dest, stop=None):
    filters = "aresample=48000:first_pts=0"
    if stop:
        filters += f",atrim=end_sample={stop}"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-copyts",
            "-nostdin",
            "-i",
            media,
            "-map",
            f"0:a:{track}",
            "-af",
            filters,
            "-ac",
            "2",
            "-f",
            "s24le",
            "-",
        ],
        check=True,
        stdout=dest,
    )
    n = dest.seek(0, 2)
    require(n > 0 and n % SAMPLE == 0, "音轨解码不完整")
    return n // SAMPLE


def segment(f, path, a, b, inspect=False):
    require(0 <= a < b, "空的复听范围")
    f.seek(a * SAMPLE)
    h = hashlib.sha256()
    active = 0
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 3, RATE, b - a, "NONE", "not compressed"))
        for offset in range(a, b, 100 * BLOCK):
            n = min(b - offset, 100 * BLOCK)
            pcm = f.read(n * SAMPLE)
            require(len(pcm) == n * SAMPLE, "复听窗口超出媒体")
            h.update(pcm)
            out.writeframesraw(pcm)
            if inspect:
                for step in range(0, len(pcm), BLOCK * SAMPLE):
                    region = pcm[step : step + BLOCK * SAMPLE]
                    energy = sum(
                        int.from_bytes(region[i : i + 3], "little", signed=True) ** 2
                        for i in range(0, len(region), 3)
                    )
                    # Stereo RMS, 10 ms blocks. Above -30 dBFS merits listening, regardless of cause.
                    if energy * 1000 > (1 << 46) * (len(region) // 3):
                        active += len(region) // SAMPLE
    return dict(
        file=path.name, span=[a, b], sha256=digest(path), pcm=h.hexdigest()
    ), round(active / 48, 3)


def plain(s):
    return re.sub(r"([\\|\[\]()*_`#!<>])", r"\\\1", " ".join(s.split()))


def notes(points, fps, out):
    lines = [
        "# 剪口复听",
        "",
        "先听整句，再依次听原片、剪后和删去段。原片按原速保留两边各约一秒，剪后按正文帧取两边各约一秒。首尾和短片按实际长度截取。",
        "",
        "删去段按 10 毫秒分块，统计双声道均方根高于 −30 dBFS 的时长。它可能是气口、操作声、噪音或人声，低于阈值仍可能含轻声。所有剪口均待复听，记录不授予通过。",
        "",
        "| 正文位置 | 原片秒数 | 录音 | 删去段高于阈值 | 附近原话词组 | 删留依据 |",
        "| --- | --- | --- | ---: | --- | --- |",
    ]
    for j, p in enumerate(points):
        label = "开头" if not j else ("结尾" if j == len(points) - 1 else f"第 {j} 刀")
        u, v = p["source_samples"]
        links = " · ".join(
            f"[{name}]({p[k]['file']})"
            for name, k in (
                ("原片", "before"),
                ("剪后", "after"),
                ("删去段", "removed"),
            )
            if k in p
        )
        span = f"{u / RATE:.3f}" + (f" → {v / RATE:.3f}" if u != v else "")
        active = f"{p['activity_ms']:g} 毫秒" if "activity_ms" in p else "—"
        words = plain(p["heard"]) or "请回听"
        details = plain(p["reason"])
        for item in p["deletions"]:
            details += f" 删去「{plain(item['word'])}」。{plain(item['reason'])}"
        lines.append(
            f"| {label} {float(p['frame'] / fps):.3f} 秒 | {span} | {links} | {active} | {words} | {details} |"
        )
    (out / "复听.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def listen(request, out):
    raw, voice, fps, points, frames = plan(request)
    if out is None:
        return {"status": "validated"}
    # A story jump is not a deletion: never play or mark retained intervening material as removed.
    segments = sorted(request["edits"], key=lambda e: e["in"])
    pairs = {(round(l["out"] * RATE), round(r["in"] * RATE))
             for l,r in zip(segments, segments[1:])}
    furthest = max(max(p["source_samples"]) for p in points)
    with TemporaryFile() as original, TemporaryFile() as final:
        limit = decode(
            raw, request["track"], original, furthest + RATE
        )
        require(
            limit >= furthest, "原片音频结束早于最后一个出点"
        )
        require(decode(voice, 0, final) == frames, "人声解码后的采样数不符")
        for i, p in enumerate(points):
            u, v = p["source_samples"]
            a, b = (round(k * RATE / fps) for k in p["listen_frames"])
            jump = u != v and (u,v) not in pairs
            if jump:
                with TemporaryFile() as edges:
                    for aa, bb in [(max(0,u-RATE),u),(v,min(limit,v+RATE))]:
                        original.seek(aa*SAMPLE)
                        edges.write(original.read((bb-aa)*SAMPLE))
                    p["before"], _ = segment(edges, out / f"{i:02d}-原声.wav", 0, edges.tell()//SAMPLE)
                p["reason"] = "段落移位，原速拼听两边。"+p["reason"]
            else:
                p["before"], _ = segment(
                    original, out / f"{i:02d}-原声.wav", max(0,u-RATE), min(limit,v+RATE)
                )
            p["after"], _ = segment(final, out / f"{i:02d}-剪后.wav", a, b)
            if u < v and not jump:
                p["removed"], p["activity_ms"] = segment(
                    original, out / f"{i:02d}-删去段.wav", u, v, True
                )
    notes(points, fps, out)
    return dict(
        frames=request["frames"],
        sample_rate=RATE,
        status="awaiting_listen",
        timeline=timeline(request),
        listening=points,
    )
