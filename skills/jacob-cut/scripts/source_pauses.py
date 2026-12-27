"""Read-only source pause scan. A low sample level is never permission to cut a word."""

import argparse
import json
import subprocess
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryFile

from check_plan import ERRORS, require
from project_source import sha256, verified
from review_inputs import check_edits
from workflow_dependencies import fingerprint
from workflow_project import load

RATE = 48000
MIN_SAMPLES = RATE * 3 // 10
THRESHOLD = 10 ** (-30 / 20)


def sample(t):
    return round(Fraction(str(t)) * RATE)


def seconds(n):
    return round(n / RATE, 7)


def detect(blocks, first, stop):
    """Consecutive samples below threshold in *every* channel. Carry silence across buffers."""
    import numpy as np

    out = []
    start = None
    cursor = first
    for block in blocks:
        require(block.ndim == 2 and block.shape[1] > 0, "缺声道")
        if not len(block):
            continue
        require(np.isfinite(block).all(), "人声包含无效采样")
        quiet = (np.abs(block) < THRESHOLD).all(axis=1)
        flips = np.flatnonzero(np.diff(quiet, prepend=(start is not None)))
        for i in flips:
            pos = cursor + int(i)
            if quiet[i]:
                start = pos
            else:
                if pos - start > MIN_SAMPLES:
                    out.append((start, pos))
                start = None
        cursor += len(block)
    require(cursor == stop and first < stop, "未能扫描完整人声窗口，核对音轨与原片范围")
    if start is not None and stop - start > MIN_SAMPLES:
        out.append((start, stop))
    return out


def scan(path, track, first, stop):
    import numpy as np

    require(type(track) is int and track >= 0, "请给出原片音轨编号")
    require(0 <= first < stop, "原片扫描区间无效")
    stream = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                f"a:{track}",
                "-show_entries",
                "stream=channels,start_time,duration",
                "-of",
                "json",
                path,
            ]
        )
    )["streams"]
    require(len(stream) == 1 and stream[0].get("channels", 0) > 0, "原片缺所选人声轨")
    channels = stream[0]["channels"]
    # Match roughcut's 48 kHz sample zero. Seek before the window, then trim by sample.
    seek = max(0, first // RATE - 1)
    offset = seek * RATE
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-ss",
        str(seek),
        "-i",
        path,
        "-map",
        f"0:a:{track}",
        "-af",
        f"aresample={RATE}:first_pts=0,atrim=start_sample={first - offset}:end_sample={stop - offset},asetpts=N/SR/TB",
        "-f",
        "f32le",
        "-",
    ]
    with (
        TemporaryFile() as err,
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=err) as proc,
    ):

        def blocks():
            while raw := proc.stdout.read(32768 * channels * 4):
                require(len(raw) % (channels * 4) == 0, "人声采样不完整")
                yield np.frombuffer(raw, dtype="<f4").reshape(-1, channels)
            if proc.wait():
                err.seek(0)
                raise ValueError(
                    "原片人声解码失败 " + err.read(400).decode(errors="replace")
                )

        try:
            return detect(blocks(), first, stop)
        finally:
            if proc.poll() is None:
                proc.kill()


def coverage(a, b, kept):
    spans = sorted((max(a, u), min(b, v)) for u, v in kept if u < b and v > a)
    cursor = a
    deleted = []
    for l, r in spans:
        if cursor < l:
            deleted.append([cursor, l])
        cursor = max(cursor, r)
    if cursor < b:
        deleted.append([cursor, b])
    return deleted


def annotate(intervals, words, edits, fps):
    """Map original samples to every body occurrence. Source coverage uses a union."""
    retained = [(sample(e["in"]), sample(e["out"])) for e in edits]
    rows = {}
    for a, b in intervals:
        lost = coverage(a, b, retained)
        dropped = sum(r - l for l, r in lost)
        status = "全留" if not dropped else "全删" if dropped == b - a else "部分保留"
        appearances = []
        joins = []
        for i, ((u, v), e) in enumerate(zip(retained, edits, strict=True)):
            left, right = e["body_frames"]
            if i and retained[i - 1][1] < u and max(a, retained[i - 1][1]) < min(b, u):
                joins.append(left)
            if u >= b or a >= v:
                continue
            start, end = max(u, a), min(v, b)
            step = fps / Fraction(str(e["speed"])) / RATE

            body = [
                max(left, min(right, left + round((position - u) * step)))
                for position in (start, end)
            ]

            appearances.append(
                {
                    "edit": i,
                    "source_samples": [start, end],
                    "body_frames": body,
                    "speed": e["speed"],
                }
            )
        words_here = []
        for idx, u, v, t in words:
            start = max(a, u)
            end = min(b, v)
            if start < end:
                words_here.append(
                    {
                        "index": idx,
                        "text": t,
                        "source_samples": [u, v],
                        "overlap_samples": end - start,
                        "missing_samples": sum(
                            r - l for l, r in coverage(start, end, retained)
                        ),
                    }
                )
        rows[f"{a}-{b}"] = {
            "source_seconds": [seconds(a), seconds(b)],
            "source_samples": [a, b],
            "selection": status,
            "removed": lost,
            "words": words_here,
            "joins": joins,
            "body": appearances,
        }
    return rows


def original_words(raw):
    out = []
    end = 0
    for i, (a, b, t) in enumerate(raw):
        left, right = sample(a), sample(b)
        require(end <= left < right and t.strip(), f"原片第 {i} 词时间重叠或缺原话")
        out.append((i, left, right, t))
        end = right
    return out


def inferred_words(clock, fps):
    """Fallback for projects with no imported *source* transcript. Never infer deleted words."""
    require(fps > 0, "正文帧率无效")
    words = []
    for e in clock["edits"]:
        start, end = (Fraction(f) / fps for f in e["body_frames"])
        speed = Fraction(str(e["speed"]))
        left = Fraction(str(e["in"]))
        right = Fraction(str(e["out"]))
        for i, (a, b, t) in enumerate(clock["words"]):
            u = max(Fraction(str(a)), start)
            v = min(Fraction(str(b)), end)
            if u < v:
                x = sample(left + (u - start) * speed)
                y = sample(min(right, left + (v - start) * speed))
                if x < y:
                    words.append((i, x, y, t))
    return words


def report(source, source_hash, track, clock, words, basis):
    fps = Fraction(str(clock["fps"]))
    require(
        fps > 0 and type(clock["frames"]) is int and clock["frames"] > 0,
        "缺有效正文帧率或帧数",
    )
    check_edits(clock, fps, clock["frames"])
    edits = clock["edits"]
    first = min(sample(e["in"]) for e in edits)
    stop = max(sample(e["out"]) for e in edits)
    intervals = scan(source, track, first, stop)
    items = annotate(intervals, words, edits, fps)
    require(sha256(source) == source_hash, "原片在扫描期间变化")
    return {
        "schema": 1,
        "source": source_hash,
        "track": track,
        "sample_rate": RATE,
        "window": [first, stop],
        "threshold_db": -30,
        "longer_than_samples": MIN_SAMPLES,
        "words_basis": basis,
        "timing": fingerprint([str(fps), clock["frames"], edits, words]),
        "scope": "原片所选音轨，低电平仅供复听。按源选段计去留，变速单列。词组边界须核实。",
        "items": items,
        "approval": False,
        "delivery": False,
    }


def lost_speech(words, edits, task):
    """Even a dropped first/last word outside the new source window must be accounted for."""
    spans = [(sample(edit["in"]), sample(edit["out"])) for edit in edits]
    protected = task.get("required_words", [])
    removed = task.get("removed", [])
    excluded = {entry["index"]: entry for entry in removed}
    require(
        len(set(protected)) == len(protected)
        and len(removed) == len(excluded)
        and all(type(i) is int and 0 <= i < len(words) for i in [*protected, *excluded])
        and not set(protected).intersection(excluded),
        "原片必留和删词记录重复、互相矛盾或越界",
    )
    issues = []
    for i, u, v, text in words:
        gap = coverage(u, v, spans)
        if i in excluded:
            entry = excluded[i]
            require(
                entry["word"] == text
                and isinstance(entry["reason"], str)
                and entry["reason"].strip(),
                f"第 {i} 个删词缺原话或理由",
            )
            if gap == [[u, v]]:
                continue
            reason = "登记删词仍有片段留在剪辑表"
        elif gap:
            reason = "缺必留原话" if i in protected else "切到原话或漏记删词"
        else:
            continue
        issues.append(
            {
                "index": i,
                "word": text,
                "source_samples": [u, v],
                "lost": gap,
                "issue": reason,
            }
        )
    return issues


def project(root, clock=None):
    doc = load(root / "project.json")
    source = verified(root, doc, sha256)
    if clock is None:
        clock = load(root / "正文.json")
    require(
        Fraction(str(clock["fps"])) == Fraction(str(doc["fps"])), "正文帧率与工程不符"
    )
    logical = root / doc["source"]
    for edit in clock["edits"]:
        require(
            edit["source"] in (logical.name, str(logical), doc["source"])
            or (
                Path(edit["source"]).is_absolute()
                and Path(edit["source"]).resolve() == logical.resolve()
            ),
            "剪辑记录与本片原片不符",
        )
    original = root / "备查/粗剪请求.json"
    link = root / "口播导入.json"
    if link.exists() or original.exists() or link.is_symlink() or original.is_symlink():
        require(
            link.is_file()
            and original.is_file()
            and not link.is_symlink()
            and not original.is_symlink()
            and original.resolve().is_relative_to(root.resolve()),
            "缺口播导入和原片词表依据",
        )
        receipt = load(link)
        raw = load(original)
        require(
            receipt["source"] == doc["source_sha256"]
            and receipt["project"] == doc["id"]
            and sha256(original) == receipt["files"]["备查/粗剪请求.json"]
            and raw["source"] == doc["source"]
            and raw["audio_track"] == doc["audio_track"],
            "原片词表、工程或音轨变化，请重新核对导入依据",
        )
        words = original_words(raw["words"])
        require(words, "缺导入原话")
        basis = "原片词序，含被剪去的词"
        issues = lost_speech(words, clock["edits"], raw)
    else:
        words = inferred_words(clock, Fraction(str(clock["fps"])))
        basis = "正文词序反推，仅覆盖保留词，删段须对原片复听"
        issues = []
    result = report(
        source, doc["source_sha256"], doc["audio_track"], clock, words, basis
    )
    result["word_issues"] = issues
    return result


def pending(report):
    return {k: {"去留": "", "复听词序": [], "依据": ""} for k in report["items"]}


def check_words(report):
    issues = report["word_issues"]
    if issues:
        first = issues[0]
        raise ValueError(
            f"回到粗剪核对第 {first['index']} 词 {first['word']}，{first['issue']}"
        )


def validate(data, report, evidence):
    check_words(report)
    actual = data.get("原片停顿")
    require(
        isinstance(actual, dict) and actual.keys() == report["items"].keys(),
        "原片停顿须逐处处置，请按本片重取",
    )
    seen = set()
    for key, ref in report["items"].items():
        row = actual[key]
        label = f"原片 {ref['source_seconds'][0]} 秒"
        require(
            isinstance(row, dict) and row.get("去留") == ref["selection"],
            label + " 去留与剪辑表不同",
        )
        indices = row.get("复听词序")
        expected = {item["index"] for item in ref["words"]}
        require(
            isinstance(indices, list)
            and all(type(i) is int for i in indices)
            and len(indices) == len(expected)
            and set(indices) == expected,
            label + " 缺交叠原词的复听，词序 " + str(sorted(expected)),
        )
        note = row.get("依据")
        require(
            evidence(note) and any(c.isalpha() for c in note),
            label + " 缺气口、轻声或操作停留依据",
        )
        normalized = "".join(c for c in note.casefold() if c.isalnum())
        require(normalized not in seen, label + " 请分别写下每处实际观察")
        seen.add(normalized)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path, help="工程目录。加 --window 时改为原片路径")
    p.add_argument(
        "--window", nargs=2, metavar=("IN", "OUT"), help="剪前只扫描原片绝对秒区间"
    )
    p.add_argument("--track", type=int, help="原片音轨编号，从 0 开始")
    args = p.parse_args()
    try:
        path = args.path.resolve(strict=True)
        if args.window:
            require(
                args.track is not None and path.is_file(),
                "剪前请明确原片与 --track 人声音轨",
            )
            first, stop = map(sample, args.window)
            key = sha256(path)
            spans = scan(path, args.track, first, stop)
            require(key == sha256(path), "扫描期间原片变化")
            result = {
                "schema": 1,
                "source": key,
                "track": args.track,
                "sample_rate": RATE,
                "window": [first, stop],
                "threshold_db": -30,
                "longer_than_samples": MIN_SAMPLES,
                "approval": False,
                "delivery": False,
                "items": [
                    {
                        "source_samples": [a, b],
                        "source_seconds": [seconds(a), seconds(b)],
                    }
                    for a, b in spans
                ],
                "scope": "剪前低电平候选，未核对原话，不得直接删除",
            }
        else:
            require(args.track is None, "工程使用锁定音轨。原片扫描请同时提供 --window")
            result = project(path)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except ERRORS as exc:
        p.exit(2, "退回 " + str(exc) + "\n")


if __name__ == "__main__":
    main()
