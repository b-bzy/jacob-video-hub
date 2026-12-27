"""Offline screen checks. Source operations use seconds, masks use body frames."""
from contextlib import contextmanager
from fractions import Fraction
import heapq
import json
import math
import re
import subprocess

from check_plan import require
from project_source import sha256
from review_inputs import check_edits
from workflow_project import load


POLICY = "录屏保护.json"
REFERENCE = ".录屏参照.mp4"
KINDS = {"click", "navigate", "read", "result"}


def number(value):
    require(type(value) in (int, float) and math.isfinite(value), "请使用有限的数字")
    return Fraction(str(value))


def protect(operations, limits, clock):
    """Each declared interval must survive once, in order, without an inserted gap."""
    fps, frames = Fraction(str(clock["fps"])), clock["frames"]
    require(fps > 0 and type(frames) is int and frames > 0, "正文帧率或长度错误")
    check_edits(clock, fps, frames)
    require(type(operations) is list and isinstance(limits, dict)
            and limits.keys() <= KINDS and all(number(v) > 0 for v in limits.values()),
            "需登记 operations 和各类操作的正数限速 limits")
    names, spans = set(), []
    # Only compare disjoint source actions. Use exact body coordinates before
    # rounding to avoid false overlaps at adjacent fractional frame boundaries.
    pending, frontier = [], 0
    for op in sorted(operations, key=lambda row: number(row["in"])):
        name, kind = op["id"], op["kind"]
        require(set(op) == {"id", "kind", "in", "out"}
                and isinstance(name, str) and name.strip() and name not in names
                and kind in limits, "操作记录字段、编号或项目限速缺失")
        names.add(name)
        start, end = number(op["in"]), number(op["out"])
        require(0 <= start < end, "操作时间错误 " + name)
        cursor, first, last = start, None, None
        declared_frames = Fraction(0)
        for edit in clock["edits"]:
            a, b = number(edit["in"]), number(edit["out"])
            low, high = max(a, start), min(b, end)
            if high <= low:
                continue
            lo, hi = edit["body_frames"]
            require(low == cursor and (last is None or lo == last),
                    "操作被剪断、重复或乱序 " + name)
            require(number(edit["speed"]) <= number(limits[kind]),
                    "操作速度超过项目限速 " + name)
            declared_frames += (high - low) * fps / number(edit["speed"])
            if first is None:
                first = lo + (low-a) * (hi-lo) / (b-a)
            last = lo + (high-a) * (hi-lo) / (b-a)
            cursor = high
        require(cursor == end and last > first, "未完整保留操作 " + name)
        # Apply the cap to the whole action before rounding either boundary.
        # A per-cut allowance would compound on short adjacent edits.
        actual = last - first
        original = (end - start) * fps
        precision = Fraction(1, 10**7)  # Only absorb decimal serialization noise.
        require(actual * number(limits[kind]) + precision >= original,
                "操作实际速度超过项目限速 " + name)
        require(abs(actual - declared_frames) <= 1 + precision,
                "操作总帧长与声明倍速不符 " + name)
        while pending and pending[0][0] <= start:
            _, earlier_end = heapq.heappop(pending)
            frontier = max(frontier, earlier_end)
        require(first >= frontier, "操作先后顺序与原片不符 " + name)
        heapq.heappush(pending, (end, last))
        spans.append(dict(id=name, kind=kind, body_frames=[math.floor(first), math.ceil(last)],
                          effective_frames=float(actual), effective_rate=float(original / actual)))
    return spans


def video_info(path, fps=None, count=None):
    require(path.is_file() and not path.is_symlink(), "缺少本地视频或文件是链接")
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
        "-show_streams", "-of", "json", path,
    ]))["streams"][0]
    if fps is not None:
        require(info["pix_fmt"] == "yuv420p" and int(info.get("nb_frames", -1)) == count
                and Fraction(info["r_frame_rate"]) == Fraction(info["avg_frame_rate"]) == fps
                and not any(x.get("rotation") for x in info.get("side_data_list", [])),
                "录屏参照与待核底片须为同帧率、全正文、无旋转的 yuv420p 视频")
    return info["width"], info["height"]


def box(rect, width, height):
    require(type(rect) is list and len(rect) == 4 and all(type(n) is int for n in rect),
            "遮挡框须为四个整数")
    x, y, w, h = rect
    require(0 <= x < x+w <= width and 0 <= y < y+h <= height, "遮挡框超出画面")
    return x, y, w, h


def mask_filter(masks, size, count):
    """Only fixed, even-aligned local black rectangles. No user filter expressions."""
    width, height = size
    require(type(masks) is list and 0 < len(masks) <= 128, "请列出 1 至 128 个局部遮挡")
    filters, changes = [], {}
    for mask in masks:
        require(set(mask) == {"frames", "box", "reason"} and
                isinstance(mask["reason"], str) and mask["reason"].strip(),
                "遮挡需注明帧段、局部坐标和理由")
        a, b = mask["frames"]
        require(type(a) is type(b) is int and 0 <= a < b <= count, "遮挡超出正文帧段")
        x, y, w, h = box(mask["box"], width, height)
        require(all(n % 2 == 0 for n in (x, y, w, h)), "yuv420p 局部遮挡坐标和宽高须为偶数")
        changes[a] = changes.get(a, 0) + w*h
        changes[b] = changes.get(b, 0) - w*h
        filters.append(f"drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill:"
                       f"enable='between(n,{a},{b-1})'")
    active = 0
    for frame in sorted(changes):
        active += changes[frame]
        require(2*active < width*height, "同帧遮挡总面积过大，请只遮挡局部字段")
    return ",".join(filters)


@contextmanager
def decode(path, filters):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
           "-i", path, "-map", "0:v:0", "-an", "-vf", filters, "-fps_mode", "passthrough",
           "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            yield proc.stdout
            require(proc.wait() == 0, "逐帧解码失败")
        finally:
            if proc.poll() is None:
                proc.kill()


def verify_track(reference, movie, clock, masks):
    fps, count = Fraction(str(clock["fps"])), clock["frames"]
    size = video_info(reference, fps, count)
    require(not reference.samefile(movie) and size == video_info(movie, fps, count),
            "遮挡参照需独立且尺寸一致")
    filters = mask_filter(masks, size, count)
    unit = size[0] * size[1] * 3 // 2
    with decode(reference, filters) as expected, decode(movie, "null") as actual:
        for index in range(count):
            left, right = expected.read(unit), actual.read(unit)
            require(len(left) == len(right) == unit, "底片缺少完整正文帧")
            require(left == right, f"第 {index} 帧与核准的局部遮挡不一致，检查错时、漏遮或原画替换")
        require(not expected.read(1) and not actual.read(1), "底片多出正文帧")
    return count


def active(root):
    record = root / POLICY
    require(not record.is_symlink() and (not record.exists() or record.is_file()),
            "录屏保护记录须为本期普通文件")
    return record.is_file()


def delivery_guard(root, clock, source_sha, *, strict):
    """A missing policy cannot silently remove a previously recorded roughcut guard."""
    from workflow_dependencies import clock_parts, fingerprint

    present = active(root)
    state_path = root / "state.json"
    require(not state_path.is_symlink(), "录屏保护检查不接受状态链接")
    if not state_path.is_file():
        require(not ((root / "versions.lock").is_file() and (root / "project.json").is_file()),
                "工程状态缺失，不能核对录屏保护")
        require(not (present and strict), "录屏保护未锁入粗剪记录")
        return present
    state = load(state_path)
    rough = state["stages"].get("roughcut", {})
    files = rough.get("snapshot", {}).get("files", {})
    locked = POLICY in files or any(
        event.get("stage") == "roughcut" and POLICY in event.get("snapshot", {}).get("files", {})
        for event in state.get("history", [])
    )
    if not locked:
        require(not (present and strict), "录屏保护未锁入粗剪记录")
        return present
    require(present, "已锁定的录屏保护记录缺失，请恢复原件")
    require(rough.get("status") == "passed" and POLICY in files,
            "录屏保护已撤回或缺少当前记录，请复核粗剪")
    require(files[POLICY] == sha256(root / POLICY), "录屏保护记录有变化，请复核粗剪")
    require(files.get("原片") == source_sha and files.get("剪辑记录") == fingerprint(clock_parts(clock)),
            "录屏保护对应的原片或剪辑记录已变")
    require(files.get("底片.mp4") == sha256(root / "底片.mp4"), "录屏保护对应的底片已变")
    if REFERENCE in files:
        reference = root / REFERENCE
        require(not reference.is_symlink() and files[REFERENCE] == sha256(reference),
                "录屏保护对应的参照已变")
    return True


def validate(root, clock, digest=sha256, *, filters_only=False):
    require(active(root), "请先填写本期录屏保护.json")
    spec = load(root / POLICY)
    require(type(spec.get("schema")) is int and spec["schema"] == 1
            and set(spec) <= {"schema", "operations", "limits", "masks", "reference_sha256"},
            "录屏保护记录格式错误")
    spans = protect(spec["operations"], spec["limits"], clock)
    masks = spec.get("masks", [])
    require(isinstance(masks, list) and bool(masks) == ("reference_sha256" in spec),
            "遮挡清单和已确认的参照摘要须配套")
    result = dict(operations=spans, inspected_frames=0, approval=False)
    if masks:
        reference, movie = root / REFERENCE, root / "底片.mp4"
        require(not reference.is_symlink() and reference.is_file()
                and digest(reference) == spec["reference_sha256"], "未遮挡参照缺失或版本不符")
        if filters_only:
            size = video_info(reference, Fraction(str(clock["fps"])), clock["frames"])
            return mask_filter(masks, size, clock["frames"])
        result["inspected_frames"] = verify_track(reference, movie, clock, masks)
    else:
        require(not filters_only, "未声明遮挡")
    return result


def scan(source, track):
    """Find movement during low audio levels. A human still identifies the operation."""
    import numpy as np

    require(type(track) is int and track >= 0, "音轨编号错误")
    ff = ["ffmpeg", "-nostdin", "-xerror", "-protocol_whitelist", "file", "-i", source]
    log = subprocess.run(ff + ["-map", f"0:a:{track}", "-af", "silencedetect=n=-30dB:d=0.30",
                               "-nostats", "-f", "null", "-"], check=True,
                         capture_output=True, text=True).stderr
    points = [float(t) for t in re.findall(r"silence_(?:start|end): ([0-9.eE+-]+)", log)]
    require(len(points) % 2 == 0, "静默时段扫描不完整")
    changes = []
    with subprocess.Popen(ff + ["-v", "error", "-map", "0:v:0", "-an",
                                "-vf", "fps=8,scale=288:192:flags=area,format=gray",
                                "-f", "rawvideo", "-"], stdout=subprocess.PIPE) as proc:
        previous = None
        while data := proc.stdout.read(288*192):
            require(len(data) == 288*192, "录屏扫描帧不完整")
            image = np.frombuffer(data, np.uint8).astype(np.int16)
            changes.append(0 if previous is None else int(np.count_nonzero(abs(image-previous) > 28)))
            previous = image
        require(proc.wait() == 0 and changes, "录屏解码失败")
    candidates = []
    for a, b in zip(points[::2], points[1::2]):
        moving = sum(n >= 5 for n in changes[math.floor(a*8):math.ceil(b*8)+1])
        if moving:
            candidates.append({"in": a, "out": b, "changed_samples": moving})
    return dict(candidates=candidates, approval=False)
