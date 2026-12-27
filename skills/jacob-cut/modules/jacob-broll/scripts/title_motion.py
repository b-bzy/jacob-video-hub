"""Frame and event checks for rendered titles. Reports are never a substitute for decoding."""

from contextlib import contextmanager
from fractions import Fraction
import math
from pathlib import Path
import subprocess

import numpy as np

# A majority of the outgoing stroke edges must survive to count as a remnant.
EXIT_RETENTION = 0.55


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _exit_window(fps):
    """Include the first frame outside the title and the next 0.2 s in total."""
    return max(1, math.ceil(Fraction(str(fps)) / 5))


@contextmanager
def _decode(path, start, fps, frames, box, alpha=False):
    """Seek once per title and stream its rectangle in presentation order."""
    x, y, w, h = box
    # Keep all pixels for small glyphs. Limit bandwidth for UHD typography.
    q = max(1, round(max(w, h) / 460))
    width, height = max(1, w // q), max(1, h // q)
    graph = f"crop={w}:{h}:{x}:{y}:exact=1"
    if q > 1:
        graph += f",scale={width}:{height}:flags=area"
    graph += ",format=" + ("rgba" if alpha else "rgb24")
    timestamp = max(0, (start - 0.25) / float(Fraction(str(fps))))
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-ss",
        f"{timestamp:.12f}",
        "-threads",
        "3",
        "-i",
        path,
        "-map",
        "0:v:0",
        "-an",
        "-filter_threads",
        "1",
        "-vf",
        graph,
        "-frames:v",
        str(frames),
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-",
    ]
    channels = 4 if alpha else 3
    stride = width * height * channels
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:

        def next_frame():
            raw = proc.stdout.read(stride)
            _require(len(raw) == stride, f"{Path(path).name} 文字区提前结束")
            return np.frombuffer(raw, dtype=np.uint8).reshape(height, width, channels)

        try:
            yield next_frame
            _require(
                not proc.stdout.read(1) and proc.wait() == 0, "文字区帧数或解码异常"
            )
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()


def _paint(rgba):
    # Use pixels inside letters, away from edge ringing and semitransparent shadows.
    r, g, b, a = np.moveaxis(rgba, 2, 0)
    strong = a > 218
    return strong & (r < 162) & (g < 162) & (b < 162), strong & (r > 210) & (
        g > 165
    ) & (b < 175)


def _distance(frame, expected, mask):
    return np.abs(frame[mask].astype(np.int16) - expected[:, :, :3][mask]).mean(axis=1)


def _arrival(prev, current, ref, mask):
    """Score newly covered cells. Existing ink must not hide a missing or early glyph."""
    if not mask.any():
        return 0.0
    now = _distance(current, ref, mask)
    if prev is None:
        return float(np.mean(now < 55))
    before = _distance(prev, ref, mask)
    return float(np.mean((now < 55) & (before > now + 12)))


def _incoming_masks(box, shape, start, stop, following, fps):
    """Map only new glyphs onto the outgoing box, including partial overlaps."""
    x, y, w, h = box
    height, width = shape
    empty = np.zeros(shape, dtype=bool)
    cursor = start
    for other in following:
        if other["start"] >= stop:
            break
        left, top, ow, oh = other["box"]
        if x >= left + ow or left >= x + w or y >= top + oh or top >= y + h:
            continue
        while cursor < other["start"]:
            yield empty
            cursor += 1
        length = min(stop - cursor, other["frames"])
        # Both decoders can downsample. Map pixel centres via canvas coordinates.
        u = (x - left + (np.arange(width) + 0.5) * w / width) / ow
        v = (y - top + (np.arange(height) + 0.5) * h / height) / oh
        cols, rows = (u >= 0) & (u < 1), (v >= 0) & (v < 1)
        with _decode(other["overlay"], 0, fps, length, (0, 0, ow, oh), True) as take:
            for _ in range(length):
                alpha = take()[:, :, 3]
                yy = (v[rows] * alpha.shape[0]).astype(int)
                xx = (u[cols] * alpha.shape[1]).astype(int)
                mask = empty.copy()
                mask[np.ix_(rows, cols)] = alpha[np.ix_(yy, xx)] > 32
                yield mask
                cursor += 1
    while cursor < stop:
        yield empty
        cursor += 1


def _retained(last, current, mask, incoming):
    """Match the departing shape, not a flat background of the same colour."""
    y, x = np.nonzero(mask & ~incoming)
    if not len(x):
        return 0.0
    old = last[y, x].astype(np.int16)
    now = current[y, x].astype(np.int16)
    similar = np.abs(old - now).mean(axis=1) < 32
    if not similar.any():
        return 0.0
    # Test contrast across stroke edges. An outgoing glyph on a dark cut or a
    # yellow wall should not be reported just because its interior still matches.
    matched = total = 0
    for dy, dx in ((0, 3), (0, -3), (3, 0), (-3, 0)):
        yy = (y + dy).clip(0, mask.shape[0] - 1)
        xx = (x + dx).clip(0, mask.shape[1] - 1)
        edge = ~(mask[yy, xx] | incoming[yy, xx])
        contrast = np.abs(old - last[yy, xx]).mean(axis=1)
        edge &= contrast > 28
        total += np.count_nonzero(edge)
        change = np.abs(now - current[yy, xx]).mean(axis=1)
        matched += np.count_nonzero(edge & similar & (change > 0.4 * contrast))
    return matched / total if total else 0.0


def visual(movie, row, fps, cover, *, body_frames, following=()):
    """Require a visible change for every hit, and trace the marker to its end."""
    first = row["start"] + cover
    hits = set(row["hits"])
    a, b = row["underline"]
    x, y, w, h = row["box"]
    duration = row["frames"]
    stop = row["start"] + duration
    tail = min(_exit_window(fps), body_frames - stop)
    _require(tail >= 0, "标题退场超出正文")
    residues = []
    # A real wipe must grow after its first frame. Short low-resolution marks
    # can round their final eased increments to the same pixel.
    initial_gold = 0
    arrivals = []
    marker_changes = []
    ink_min = gold_min = 1.0
    errors = {}
    # Evaluate every rendered frame including the hold after the last event.
    with (
        _decode(movie, first, fps, duration + tail, row["box"]) as take,
        _decode(row["overlay"], 0, fps, duration, (0, 0, w, h), True) as source,
    ):
        previous = None
        previous_alpha = None
        static_ref = static_masks = None
        for i in range(duration):
            ref, actual = source(), take()
            if i > b and static_masks is not None and np.array_equal(ref, static_ref):
                ink, gold = static_masks
            else:
                ink, gold = _paint(ref)
                if i == b:
                    static_ref, static_masks = ref, (ink, gold)
            if i >= row["hits"][0]:
                score = (
                    float(np.mean(_distance(actual, ref, ink) < 56))
                    if ink.any()
                    else 0.0
                )
                ink_min = min(ink_min, score)
                if score < 0.8:
                    errors.setdefault("ink", first + i)
            if i == a:
                initial_gold = int(gold.sum())
            if (
                i == b - 1
                and b - a >= 3
                and (int(gold.sum()) <= initial_gold or len(marker_changes) == 0)
            ):
                errors.setdefault("gold", first + i)
            if i >= b and np.count_nonzero(gold & (previous_alpha < 64)) >= 3:
                errors.setdefault("gold", first + i)
            if i >= a:
                score = (
                    float(np.mean(_distance(actual, ref, gold) < 48))
                    if gold.any()
                    else 0.0
                )
                gold_min = min(gold_min, score)
                if score < 0.65:
                    errors.setdefault("gold", first + i)
            elif gold.any():
                errors.setdefault("gold", first + i)
            if i in hits:
                fresh = ink if previous_alpha is None else ink & (previous_alpha < 64)
                score = _arrival(previous, actual, ref, fresh)
                arrivals.append([i, round(score, 4)])
                if score < 0.5:
                    errors.setdefault("ink", first + i)
            if a <= i < b:
                fresh = gold & (previous_alpha < 64)
                # The final step of an eased reveal can quantize to the previous
                # pixel. Judge each distinct, visible increment and the final hold.
                if i == a or np.count_nonzero(fresh) >= 3:
                    score = _arrival(previous, actual, ref, fresh)
                    marker_changes.append([i, round(score, 4)])
                    if score < 0.40:
                        errors.setdefault("gold", first + i)
            previous, previous_alpha = actual, ref[:, :, 3]
        # The title's last frame is still required above. Only inspect real
        # frames after it. An adjacent title exempts its own paint, not the slot.
        masks = _incoming_masks(row["box"], ink.shape, stop, stop + tail, following, fps)
        for n, incoming in enumerate(masks, stop + cover):
            frame = take()
            ink_left = _retained(previous, frame, ink, incoming)
            gold_left = _retained(previous, frame, gold, incoming)
            if max(ink_left, gold_left) >= EXIT_RETENTION:
                residues.append([n, round(ink_left, 4), round(gold_left, 4)])
    if b - a >= 3 and len(marker_changes) < 2:
        errors.setdefault("gold", first + b - 1)
    return dict(
        ink_match=round(ink_min, 4),
        underline_match=round(gold_min, 4),
        frames_checked=duration,
        exit_frame=stop + cover,
        exit_checked_frames=tail,
        exit_ok=not residues,
        exit_residues=residues,
        letter_onsets=arrivals,
        marker_increments=marker_changes,
        marker_span=[a, b],
        letters_ok="ink" not in errors,
        marker_ok="gold" not in errors,
        first_error_frames=errors,
    )


def sound_hits(clean, mixed, keys, hits, fps, gain, rate):
    """Estimate each separate press over its own signal, excluding the next press."""
    channels = clean.shape[1]
    positions = [round(n * rate / fps) for n in hits]
    presses = []
    for frame, start, stop in zip(hits, positions, positions[1:] + [len(keys)]):
        section = slice(start, min(stop, start + round(0.05 * rate)))
        k = keys[section].astype(np.float64)
        _require(len(k) > 0 and np.any(k), "预期按键窗口为空")
        v = clean[section].sum(axis=1, dtype=np.float64) / math.sqrt(channels)
        m = mixed[section].sum(axis=1, dtype=np.float64) / math.sqrt(channels)
        # Remove the local voice component to account for normalisation and
        # the small gain variations introduced by AAC.
        power = float(v @ v)
        unit = k - (k @ v / power) * v if power > 1e-12 else k
        denom = float(k @ unit)
        _require(denom > 1e-15, "不能分辨轻键声与原音，请复听")
        projection = float((m @ unit) / denom / gain)
        _require(math.isfinite(projection), "非有限键声投影")
        presses.append([frame, round(projection, 4)])
    return presses


def verify_png_track(movie, folder, view, summary, cover_frames):
    """Revisit archived PNG title transitions without executing the original project's code."""
    from bisect import bisect_right
    import json
    from PIL import Image

    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))

    directory = (Path(folder) / "字轨" / view).resolve(strict=True)
    _require(directory.is_relative_to(Path(folder).resolve()), "原始字轨路径越界")
    placements = load(folder / "装配" / view / "装配坐标.json")
    x0, y0 = placements["lead"][:2]
    track = load(directory / "track.json")
    indexes = [t["frame"] for t in track]
    _require(indexes and indexes == sorted(set(indexes)), "原始字轨顺序错误")

    def record(n, card):
        i = bisect_right(indexes, n) - 1
        _require(i >= 0 and track[i]["id"] == card["id"], "画面参考绑定失败")
        return track[i]

    def reference(rec, box, size):
        # A successor may occupy a different slot. Only let its documented
        # intersection with the outgoing title explain matching pixels.
        x, y, w, h = box
        sx, sy, sw, sh = rec["box"]
        left, top = max(x, sx), max(y, sy)
        right, bottom = min(x + w, sx + sw), min(y + h, sy + sh)
        if left >= right or top >= bottom:
            return None
        path = (directory / rec["file"]).resolve(strict=True)
        _require(path.is_relative_to(directory), "手写参考帧越出工程目录")
        bounds = left - x0, top - y0, right - x0, bottom - y0
        with Image.open(path) as im:
            if im.mode == "RGB" and box == rec["box"]:
                crop = im.resize(size, Image.Resampling.BOX, box=bounds)
                return np.asarray(crop.convert("RGBA"))
            crop = im.crop(bounds).convert("RGBA")
        paper = Image.new("RGBA", (w, h), "white")
        paper.alpha_composite(crop, dest=(left - x, top - y))
        return np.asarray(paper.resize(size, Image.Resampling.BOX))

    def check_hold(card, n, before, ref, frame):
        # Only pixels painted by this title can be evidence of a remnant. A fixed
        # header or subtitle on the same sheet can legitimately survive a cut.
        changed = np.max(np.abs(ref.astype(np.int16) - before), axis=2) > 48
        strokes = []
        for mask in _paint(ref):
            mask &= changed
            _require(
                mask.any() and np.mean(_distance(frame, ref, mask) < 56) >= 0.65,
                f"{card['id']} 末帧文字或黄线缺失，正文帧 {n}，成片帧 {n + cover_frames}",
            )
            strokes.append(mask)
        return strokes

    checked = 0
    markers = 0
    exits = []
    cards = summary["titles"]
    for i, card in enumerate(cards):
        start = card["start"]
        end = start + card["frames"]
        hits = set(card["keys"])
        a, b = card["underline"]
        _require(
            start < min(hits) <= max(hits) < a < b <= end <= summary["frames"],
            "原始标题时钟错误",
        )
        first = min(hits) - 1
        item = record(first, card)
        box = item["box"]
        x, y, w, h = box
        _require(
            x >= x0
            and y >= y0
            and min(w, h) > 0
            and x + w <= placements["canvas"][0]
            and y + h <= placements["canvas"][1],
            "字轨区域越出画布",
        )
        events = hits | set(range(a, b))
        compare = events | {n - 1 for n in events}
        with _decode(
            movie, first + cover_frames, summary["fps"], b - first, box
        ) as nxt:
            old = None
            for n in range(first, b):
                frame = nxt()
                if n not in compare:
                    continue
                size = (frame.shape[1], frame.shape[0])
                rec = record(n, card)
                _require(rec["box"] == box, "画面参考绑定失败")
                ref = reference(rec, box, size)
                if n == first:
                    before = ref
                ref = ref[:, :, :3]
                if n in events:
                    prev, prev_ref = old

                    def field(im):
                        r, g, blue = np.moveaxis(im.astype(np.float32), -1, 0)
                        return 255 - (r + g * 2 + blue) / 4 if n in hits else r - blue

                    delta = field(ref) - field(prev_ref)
                    mask = delta > (40 if n in hits else 24)
                    # The last eased increments may be indistinguishable at display resolution.
                    if n in hits or n == a or np.count_nonzero(mask) > 8:
                        unit = delta[mask]
                        _require(
                            unit.size > 0, f"{card['id']} 原始字效在 {n} 帧没有预期动作"
                        )
                        projection = float(
                            unit @ ((field(frame) - field(prev))[mask]) / (unit @ unit)
                        )
                        _require(
                            0.36 < projection < 1.68,
                            f"{card['id']} 实际落字或划线时机异常 {n}",
                        )
                        checked += int(n in hits)
                        markers += int(n == a)
                old = (frame, ref)

        # Seek to the final legal hold instead of decoding a potentially long gap.
        # Read only the frames present in the body, plus the explicit cover offset.
        after = min(_exit_window(summary["fps"]), summary["frames"] - end)
        with _decode(
            movie, end - 1 + cover_frames, summary["fps"], 1 + after, box
        ) as nxt:
            last = nxt()
            tail = [nxt() for _ in range(after)]
        rec = record(end - 1, card)
        _require(rec["box"] == box, "画面参考绑定失败")
        ref = reference(rec, box, size)
        strokes = check_hold(card, end - 1, before, ref, last)
        j = i + 1
        for n, frame in enumerate(tail, end):
            while j < len(cards) and cards[j]["start"] + cards[j]["frames"] <= n:
                j += 1
            incoming = np.zeros(strokes[0].shape, dtype=bool)
            if j < len(cards) and cards[j]["start"] <= n:
                following = reference(record(n, cards[j]), box, size)
                if following is not None:
                    ink, gold = _paint(following)
                    incoming = ink | gold
            _require(
                all(_retained(last, frame, m, incoming) < EXIT_RETENTION for m in strokes),
                f"{card['id']} 退场后仍有文字或黄线，正文帧 {n}，成片帧 {n + cover_frames}",
            )
        exits.append({"id": card["id"], "last": end - 1, "after": after})
    _require(
        checked == summary["keys"] and markers == summary["count"], "实际字轨数量不符"
    )
    return {"keys": checked, "markers": markers, "exits": exits}
