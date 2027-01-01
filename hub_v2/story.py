"""Resolve three independent shot lists against one immutable picture and voice clock."""
from bisect import bisect_right
from contextlib import closing
from fractions import Fraction
import re
import subprocess
import wave

from PIL import Image

from hub_v2.common import VIEWS, digest, fingerprint, interval, keys, label, require

STEP = 1600  # Samples per frame at 48 kHz and 30 fps.


def read_frames(path, size, numbers):
    """Decode by presentation index, never by a rounded seek time."""
    w, h = size
    start = numbers[0]
    require(start >= 0 and all(a <= b for a, b in zip(numbers, numbers[1:])),
            "Expected sorted frame numbers")
    command = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-threads", "2",
               "-protocol_whitelist", "file", "-i", path, "-map", "0:v:0",
               "-vf", f"trim=start_frame={start}:end_frame={numbers[-1]+1}",
               "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        try:
            current = start - 1
            for target in numbers:
                while current < target:
                    current += 1
                    raw = proc.stdout.read(3*w*h)
                    require(len(raw) == 3*w*h, f"Missing media frame {current}")
                yield Image.frombytes("RGB", (w, h), raw)
            require(not proc.stdout.read(1) and proc.wait() == 0, "Unexpected decoder output")
        finally:
            if proc.poll() is None:
                proc.kill()


def _subjects(asset, numbers, view, shot):
    # Embedded subjects are declared on the media clock, not the edited clock.
    # One displayed file is not evidence that it contains only one subject.
    if "subjects" not in asset:
        return [None]*len(numbers)
    spans = asset["subjects"]
    starts = [s["frames"][0] for s in spans]
    result = []
    for frame, n in enumerate(numbers, shot["body"][0]):
        pos = bisect_right(starts, n)-1
        at = f"{view} {shot['id']} frame {frame} media {n}"
        require(pos >= 0 and n < spans[pos]["frames"][1], f"{at} missing subject audit")
        visible = spans[pos]["visible"]
        require(type(visible) is list and 1 <= len(visible) <= 2
                and len({label(name) for name in visible}) == len(visible),
                f"{at} invalid visible subjects")
        result.append(visible)
    return result


def selection(source, clock, view, shot):
    """Check this use, including its phase inside each cut, even for a reused file."""
    first, stop = shot["body"]
    original = clock["source_frames"][first:stop]
    if shot["asset"] == "original":
        return source, original, _subjects(source, original, view, shot)
    asset = next((x for x in source["assets"] if x["id"] == shot["asset"]), None)
    at = f"{view} {shot['id']} frame {first}"
    require(asset and asset["kind"] in ("screen", "visual") and view in asset["views"],
            f"{at} unlicensed material or view")
    require(type(asset.get("purposes")) is list and shot["purpose"] in asset["purposes"],
            f"{at} purpose outside license")
    if asset["kind"] == "visual":
        for data in source["data"]:
            left, right = data["source_frames"]
            require(not any(left <= n < right for n in original),
                    f"{at} an illustration cannot replace source data")
        events = clock["events"]
        for click, result in zip(events[::2], events[1::2], strict=True):
            require(click["kind"] == "click" and result["kind"] == "result" and
                    (result["frames"][1] <= first or stop <= click["frames"][0]),
                    f"{at} preserve the operation through its result")
    a, b = asset["source_frames"]
    c, d = asset["media_frames"]
    require(b-a == d-c and all(a <= n < b for n in original), f"{at} outside licensed interval")
    numbers = [n-a+c for n in original]
    return asset, numbers, _subjects(asset, numbers, view, shot)


def _spans(clock, first, stop):
    """Keep non-contiguous sources separate. Do not reset a speed ramp at a shot edge."""
    spans = []
    for cut in clock["sections"]:
        start, end = cut["frames"]
        a, b = max(first, start), min(stop, end)
        if a >= b:
            continue
        x, y = cut["source_frames"]
        speed = Fraction(str(cut["speed"]))
        left, right = (x*STEP + round((f-start)*STEP*speed) for f in (a, b))
        right = min(y*STEP, right)
        require(left < right and (spans[-1]["body"][1] if spans else first) == a,
                f"Unmapped cut at body frame {a}")
        spans.append(dict(section=cut["id"], body=[a, b], samples=[a*STEP, b*STEP],
                          source_frames=[clock["source_frames"][a],
                                         y if b == end else clock["source_frames"][b]],
                          source_samples=[left, right], speed=cut["speed"]))
    require(spans and spans[-1]["body"][1] == stop, f"Missing cut through frame {stop}")
    return spans


def _intersections(rows, field, start, end):
    for row in rows:
        a, b = row[field]
        if a < end and b > start:
            yield dict(row, intersection=[max(start, a), min(end, b)],
                       continued=a < start, continues=b > end)


def _clip(wav, path, span):
    a, b = span
    wav.setpos(a)
    pcm = wav.readframes(b-a)
    require(len(pcm) == 2*(b-a), f"Incomplete listening interval {a}–{b}")
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 48000, 0, "NONE", ""))
        out.writeframes(pcm)
    return dict(file=path.name, sha256=digest(path), samples=b-a)


def _shots(source, media, clock, view, shots):
    require(type(shots) is list and shots, f"{view} needs shots")
    used = set()
    cursor = 0
    result = []
    for shot in shots:
        keys(shot, "id", "body", "asset", "purpose")
        name = label(shot["id"])
        at = f"{view} {name} frame {cursor}"
        require(re.fullmatch(r"[\w-]+", name) and name not in used, f"{at} invalid or duplicate shot")
        label(shot["purpose"])
        a, b = interval(shot["body"], clock["frames"])
        require(a == cursor, f"{at} missing or overlapping frames")
        if not a:
            require(shot["body"] == clock["opening"] == source["opening"] and
                    shot["asset"] == "original" and clock["source_frames"][:b] == list(range(b)),
                    f"{at} preserve the author's complete opening")
        selected, numbers, visible = selection(source, clock, view, shot)
        require(shot["asset"] in media, f"{at} missing material")
        spans = _spans(clock, a, b)
        for part in spans:
            part["words"] = list(_intersections(clock["words"], "samples", *part["samples"]))
            part["events"] = list(_intersections(clock["events"], "frames", *part["body"]))
        marks = [dict(frame=n, source_frame=clock["source_frames"][n], media_frame=numbers[n-a],
                      visible=visible[n-a])
                 for n in (a, (a+b)//2, b-1)]
        result.append(dict(shot, asset_sha256=selected["sha256"], spans=spans, keys=marks,
                           samples=[a*STEP, b*STEP],
                           chapters=[c for c in clock["chapters"] if a <= c["frame"] < b]))
        used.add(name)
        cursor = b
    require(cursor == clock["frames"], f"{view} missing tail at frame {cursor}")
    return result


def plan(source, media, clock, cut_dir, spec, folder):
    """Export actual start, middle and last images plus cut and original listening clips."""
    keys(spec, "schema", "views")
    require(clock["source"] == fingerprint(source), "Stale source clock")
    require(spec["schema"] == "story-v1", "Unsupported story format")
    keys(spec["views"], *VIEWS)
    views = {v: _shots(source, media, clock, v, spec["views"][v]) for v in VIEWS}
    requests = {}
    with wave.open(str(cut_dir/"source.wav"), "rb") as raw, wave.open(
            str(cut_dir/"voice.wav"), "rb") as voice:
        for wav, frames in ((raw, source["frames"]), (voice, clock["frames"])):
            require(wav.getparams()[:4] == (1, 2, 48000, frames*STEP), "Incorrect listening clock")
        for view, shots in views.items():
            for i, shot in enumerate(shots):
                prefix = f"{view}-{i}"
                shot["voice"] = _clip(voice, folder/f"{prefix}.wav", shot["samples"])
                for j, span in enumerate(shot["spans"]):
                    span["audio"] = _clip(raw, folder/f"{prefix}-source-{j}.wav", span["source_samples"])
                for mark in shot["keys"]:
                    requests.setdefault(shot["asset"], {}).setdefault(mark["media_frame"], []).append(mark)
    assets = {a["id"]: a for a in source["assets"]}
    assets["original"] = source
    for key, requested in requests.items():
        asset = assets[key]
        numbers = sorted(requested)
        require(re.fullmatch("[a-f0-9]{64}", asset["sha256"]), "Invalid material digest")
        with closing(read_frames(media[key], asset["size"], numbers)) as frames:
            for n, picture in zip(numbers, frames, strict=True):
                path = folder/f"{asset['sha256']}-{n}.png"
                picture.save(path)
                sha = digest(path)
                for mark in requested[n]:
                    mark.update(file=path.name, sha256=sha)
        require(digest(media[key]) == asset["sha256"], "Media changed during review")
    return dict(schema="story-board-v1", clock_sha256=fingerprint(clock), source_sha256=fingerprint(source),
                audio_track=source["audio_track"], audio_offset=source["audio_offset"], views=views)
