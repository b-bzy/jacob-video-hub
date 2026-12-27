"""Rebuild a fresh rough cut from heard, bounded fixes. Never derive cuts from ASR gaps."""

import argparse
import re
import subprocess
import sys
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from dialogue_review import (
    RATE,
    check_review,
    digest,
    has_note,
    read_fixes,
    require_source_edits,
    save,
)
from module_io import load

PROTECTED = re.compile(
    r"[0-9%％零二两三四五六七八九十百千万亿]|不|没|未|非|无|别|勿|可能|也许|"
    r"大约|大概|应该|只有|仅|最多|至少|不超|所有|除非|假如|如果|或许|条件|前提|"
    r"再说|必须|才会|只|才|能|须|应该|尚未|[A-Za-z]"
)
SOUNDS = ("filler", "restart", "repeat", "pause", "breath", "click")
EDGE = Fraction(35, 1000)


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def clock(request):
    fps = Fraction(str(request["fps"]))
    count = len(request["cuts"])
    order = request.get("story_order", list(range(count)))
    need(all(type(i) is int for i in order) and sorted(order) == list(range(count)), "剪口顺序错误")
    out = [None] * count
    frame = 0
    for index in order:
        e = request["cuts"][index]
        a, b, s = (Fraction(str(e[k])) for k in ("in", "out", "speed"))
        stop = frame + round((b - a) * fps / s)
        need(stop > frame and s > 0, "原保留表丢帧或速度异常")
        out[index] = (a, b, s, frame / fps, stop / fps)
        frame = stop
    return out


def locate(segments, start, end, stage):
    """Intersect only one take. A join needs its own two-sided audition."""
    matches = []
    for j, (a, b, s, u, v) in enumerate(segments):
        if stage == "source" and a <= start < end <= b:
            matches.append((j, start, end))
        elif stage in ("rough", "final") and u <= start < end <= v:
            matches.append((j, a + (start - u) * s, min(b, a + (end - u) * s)))
    need(len(matches) == 1, "修剪跨刀、超出已保留片段或时间基准有误，请按原声拆开复核")
    return matches[0]


def guard_sound(request, bounds):
    """Reject a join in sustained speech. Compare both ends to the local voice level."""
    for a, b in bounds:
        for t in (a, b):
            first = max(0, round(t * RATE) - RATE // 4)
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-copyts",
                    "-i",
                    request["source"],
                    "-map",
                    f"0:a:{request['audio_track']}",
                    "-af",
                    f"aresample={RATE}:first_pts=0,atrim=start_sample={first}:end_sample={first + RATE // 2}",
                    "-acodec",
                    "pcm_s16le",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            channels = int(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-select_streams",
                        f"a:{request['audio_track']}",
                        "-show_entries",
                        "stream=channels",
                        "-of",
                        "csv=p=0",
                        request["source"],
                    ]
                )
            )
            x = np.frombuffer(raw, "<i2").reshape(-1, channels).astype(float) / 32768
            k = round(t * RATE) - first
            n = RATE // 200
            edge = x[k - n : k + n]
            need(len(edge) == 2 * n, "字头或字尾缺少可复听的余量")
            rms = lambda y: float(np.sqrt(np.max(np.mean(y * y, axis=0))))
            # Keep a quiet /s/ and weak plosives. A hard zero crossing is not a safe cut.
            need(
                rms(edge) <= min(0.022, max(0.0015, rms(x) * 0.38))
                and np.max(np.abs(edge)) < 0.1,
                f"{float(t):.4f} 秒切点仍有明显发音或瞬态，退回核对邻字",
            )


def guard_words(words, wanted, hit):
    """Protect qualifiers even when ASR splits a word into several tokens."""
    if not wanted:
        return
    lo, hi = min(wanted), max(wanted)
    left = "".join(z[-1] for z in words[max(0, lo - 5) : lo])
    removed = "".join(words[i][2] for i in wanted)
    right = "".join(z[-1] for z in words[hi + 1 : hi + 6])
    combined = left + removed + right
    for m in re.finditer(
        r"大约|大概|至少|最多|也许|可能|应该|除非|条件|假如|如果|必须|仅限|"
        r"语气词|金额|余额|额度|额外|名额|总额|配额|数额|额头|啊哈|呃逆|[“「]嗯|嗯[，, ]*(?:好|对|是|行)",
        combined,
    ):
        need(
            not (m.start() < len(left + removed) and m.end() > len(left)),
            f"跨词保护「{m[0]}」，不能把限定词、实词或应答当作垫音",
        )
    if "一" in removed:
        # An isolated or unique count must survive. A duplicate classifier may be
        # joined across the shared prefix only with an explicit, heard repeat.
        clean = lambda v: re.sub(r"[^\w]", "", v)
        measure = re.fullmatch(
            r"一([套次句件段遍个份])|([套次句件段遍个份])一", clean(removed)
        )
        before, after = clean(combined), clean(left + right)
        unit = (measure[1] or measure[2]) if measure else ""
        need(
            hit["kind"] == "repeat"
            and bool(unit)
            and re.search("一" + unit + "一整?" + unit, before)
            and re.search("一整?" + unit, after),
            "保护数字一，勿删除数量或限定条件",
        )


def revised(request, fixes, stage, *, offset=0):
    data = deepcopy(request)
    words = request.get("words", [])
    need(words, "缺实听校准的原片词界。可以无转写听辨，自动切口须补齐相邻词界")
    original = clock(request)
    old_removed = {c["index"] for c in request.get("removed", [])}
    required = set(request.get("required_words", []))
    changes = {}
    ops = []
    for hit in fixes:
        reason = hit.get("reason")
        need(
            hit.get("kind") in SOUNDS
            and has_note(reason)
            and has_note(hit.get("heard")),
            "语义变化、疑似误剪或未定问题须恢复原声，不能继续删除",
        )
        need(
            hit.get("operation_safe") is True and hit.get("edges_heard") is True,
            "必须实际听清字头和字尾，确认没有删除操作、结果或必要停留",
        )
        a, b = (Fraction(str(hit[k])) - Fraction(str(offset)) for k in ("in", "out"))
        j, left, right = locate(original, a, b, stage)
        lo, hi, rate, _, _ = original[j]
        need(
            (left - lo) / rate >= Fraction(2, 1) / Fraction(str(request["fps"]))
            and (hi - right) / rate >= Fraction(2, 1) / Fraction(str(request["fps"])),
            "勿在原有剪口附近盲切，需重定两侧剪口",
        )
        wanted = hit.get("remove", [])
        need(
            type(wanted) is list
            and all(type(i) is int and 0 <= i < len(words) for i in wanted)
            and len(set(wanted)) == len(wanted),
            "删词序号无效",
        )
        guard_words(words, wanted, hit)
        removed = []
        prev = None
        after = None
        for i, (x, y, w) in enumerate(words):
            if i in old_removed:
                continue
            x, y = Fraction(str(x)), Fraction(str(y))
            if y <= left:
                prev = y
                continue
            if x >= right:
                after = x
                break
            need(
                left <= x < y <= right,
                f"切入原词「{w}」，先按实听细分原片词界，不能按字数平分",
            )
            need(
                i not in required and not PROTECTED.search(w),
                f"保护必留词、限定、数字与专名「{w}」",
            )
            need(
                hit["kind"] in ("filler", "repeat", "restart"),
                "空等、吸气与键响不能用于删词",
            )
            if hit["kind"] == "filler":
                need(
                    re.fullmatch(r"[嗯啊呃额唔噢诶，。、…\s]+", w) is not None,
                    "不能用语气音规则删除词语",
                )
            removed.append(i)
        need(removed == wanted, "删除的原词序号与实听清单不一致")
        # Linked Chinese syllables may have no full 35 ms valley. Only a specifically
        # auditioned joint can use this narrower handle. The waveform guard still applies.
        handle = EDGE
        if hit.get("connected") is True:
            need(
                hit["kind"] in ("restart", "repeat")
                and has_note(hit.get("slow_check")),
                "连读需要记录慢放复听的首尾音",
            )
            handle = Fraction(8, 1000)
        need(
            prev is not None
            and after is not None
            and left - prev >= handle
            and after - right >= handle,
            "缺少相邻词界或切入首尾保护区，保留轻声与擦音",
        )
        if hit["kind"] == "pause":
            need(
                (left - prev + after - right) / rate >= Fraction(12, 100),
                "空等只能压短中间，保留两侧自然气口",
            )
        for i in removed:
            data.setdefault("removed", []).append(
                {"index": i, "word": words[i][2], "reason": reason}
            )
        ops.append((j, left, right, reason))
        changes.setdefault(j, []).append((left, right, reason))
    need(ops, "缺少有实听依据的返工时间")
    cuts = []
    children = []
    for j, c in enumerate(request["cuts"]):
        first = len(cuts)
        begin = Fraction(str(c["in"]))
        why = c["reason"]
        for a, b, note in sorted(changes.get(j, [])):
            need(
                a > begin
                and round((a - begin) * Fraction(str(request["fps"])) / original[j][2])
                >= 2,
                "返工区间重叠或剩余片段不足两帧",
            )
            cuts.append(dict(c, **{"in": float(begin), "out": float(a), "reason": why}))
            begin = b
            why = "复听后接回，" + note
        cuts.append(dict(c, **{"in": float(begin), "reason": why}))
        children.append(list(range(first, len(cuts))))
    data["cuts"] = cuts
    if "story_order" in request:
        data["story_order"] = [n for i in request["story_order"] for n in children[i]]
    if data.get("removed"):
        data["removed"].sort(key=lambda row: row["index"])
    guard_sound(request, [(a, b) for _, a, b, _ in ops])
    return data


def rebuild(request, fixes, stage, output, renderer, *, offset=0):
    """Render one revision per pass. Changed media can never inherit a pass."""
    output = Path(output)
    need(not output.exists() and not output.is_symlink(), "返工目录已存在，保留旧版")
    data = revised(request, fixes, stage, offset=offset)
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        dest = Path(tmp) / "iteration"
        dest.mkdir()
        save(dest / "修订请求.json", data)
        save(dest / "残留.json", fixes)
        cmd = [
            sys.executable,
            "-B",
            str(renderer),
            "run",
            str(dest / "修订请求.json"),
            str(dest / "待复听"),
        ]
        run = subprocess.run(cmd, capture_output=True, text=True, check=False)
        need(run.returncode == 0, "新剪口校验失败 " + run.stderr[:480])
        result = load(dest / "待复听/result.json")
        need((dest / "待复听/听审/rough/index.json").is_file(), "缺重剪全片复听材料")
        save(
            dest / "重新对时.json",
            {
                "schema": 1,
                "stage": stage,
                "source_sha256": digest(Path(data["source"])),
                "fps": result["fps"],
                "frames": result["frames"],
                "edits": result["edits"],
                "words": result["words"],
                "invalidated": [
                    "原口型映射",
                    "字幕",
                    "章节",
                    "分镜与批注",
                    "进度条",
                    "图解",
                    "键声与混音",
                    "装配与验收",
                ],
                "approval": False,
                "status": "awaiting_listen",
            },
        )
        dest.rename(output)
    return output / "待复听"


def finish(folder, output):
    folder = folder.resolve()
    r = load(folder / "record.json")
    need(
        r["tool"] == "jacob-roughcut" and r["status"] == "awaiting_listen",
        "需要已渲染的粗剪版本",
    )
    request = load(folder / "request.json")
    src = (Path(r["cwd"]) / request["source"]).resolve()
    request["source"] = str(src)
    need(
        digest(src) == r["sources"]["source"]["sha256"]
        and digest(folder / "request.json") == r["request"]
        and all(
            digest(folder / name) == r["outputs"][name]
            for name in ("底片.mp4", "result.json")
        ),
        "粗剪请求、底片、原片或时间轴版本已变化",
    )
    edited = folder / "底片.mp4"
    for stage, media, track in [
        ("source", src, request["audio_track"]),
        ("rough", edited, 0),
    ]:
        audit = folder / "听审" / stage
        terms = folder / ("原片词界.json" if stage == "source" else "正文词界.json")
        if terms.name in r["outputs"]:
            need(digest(terms) == r["outputs"][terms.name], "原词表已变更")
        else:
            terms = None
        fixes = read_fixes(media, audit, stage, track, words=terms, offset=0.0)
        if fixes:
            return rebuild(
                request, fixes, stage, output, Path(__file__).with_name("run.py")
            )
        index = check_review(media, audit, stage, track, words=terms, offset=0)
        if stage == "source":
            source_review = index
    require_source_edits(
        source_review, folder / "听审/source", request["cuts"], folder / "request.json"
    )
    return None


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    try:
        result = finish(args.run, args.output)
        print(
            "已生成新剪辑，须重新实听 " + str(result)
            if result
            else "听审资料齐全，保留其他验收项"
        )
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        ArithmeticError,
        subprocess.SubprocessError,
    ) as exc:
        cli.exit(2, f"退回粗剪复听 · {exc}\n")
