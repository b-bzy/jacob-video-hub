"""Standalone 30 fps timing experiment. Keep both SRTs. No approval or project writes."""

import argparse
from bisect import bisect_left
from copy import deepcopy
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from module_io import digest, files, load, sources, write
from run import need, read_srt


def frame(t):
    """First presentation tick at or after an SRT millisecond timestamp."""
    return math.ceil(Fraction(round(t * 1000) * 30, 1000))


def stamp(tick):
    return (tick * 1000 // 30) / 1000


def solve(end, start):
    # Work in exact fractions so that a gap on a frame edge stays on that edge.
    end, start = Fraction(str(end)), Fraction(str(start))
    if round(end * 1000) == round(start * 1000):
        return float(round(end, 3)), float(round(start, 3))
    a, b = math.ceil(30 * end), math.floor(30 * start)
    candidates = []
    for i in range(a, min(a + 2, b) + 1):
        x = Fraction(i, 30)
        y = Fraction(i * 1000 // 30, 1000)
        if max(abs(x - end), abs(x - start), abs(y - end), abs(y - start)) <= Fraction(
            2, 30
        ):
            candidates.append(i)
    if candidates:
        tick = min(candidates, key=lambda i: abs(2 * i - 30 * (end + start)))
        return stamp(tick), stamp(tick)
    room = b - a
    need(room >= 3, "短暂停顿无法同时满足两帧和最小间隔，请复听")
    tail = min(1, max(0, room - 4))
    lead = min(1, max(0, room - 4 - tail))
    return stamp(a + tail), stamp(b - lead)


def groups(cues, words):
    starts = [round(w[0] * 1000) for w in words]

    def span(q):
        return tuple(
            bisect_left(starts, round(q[key] * 1000)) for key in ("start", "end")
        )

    result = [span(q) for q in cues]
    need(
        all(a < b for a, b in result) and sum(b - a for a, b in result) == len(words),
        "字幕未完整覆盖原话",
    )
    return result


def run(request, folder):
    cmd = [sys.executable, ROOT / "scripts/run.py", "run", request, folder]
    p = subprocess.run(cmd, text=True, capture_output=True)
    r = load(folder / "record.json")
    need(
        p.returncode == 0 and r["status"] == "awaiting_review" and not r["approval"],
        r.get("error") or f"{folder.name} 未通过逐词核查，请看 result.json",
    )
    need(
        r["package"] == files()
        and all(digest(folder / name) == h for name, h in r["outputs"].items()),
        "执行期间程序或产物变化",
    )
    return r, read_srt(folder / "字幕.srt")


def measure(made, raw, spans, indices, total):
    details = []
    gaps = []
    previous = None
    for n, (q, old, (start, end)) in enumerate(zip(made, raw, spans, strict=True), 1):
        a, b = frame(q["start"]), frame(q["end"])
        error = max(
            abs(a - Fraction(str(start)) * 30), abs(b - Fraction(str(end)) * 30)
        )
        need(error <= 2, f"第 {n} 句显示偏差大于两帧")
        need(b - a >= 18 and b <= total, f"第 {n} 句不足 18 帧或越界")
        if previous is not None and previous != a:
            need(a - previous >= 3, f"第 {n} 句前间隔不足三帧")
            gaps.append(dict(before=n, frames=a - previous))
        details.append(
            dict(
                cue=n,
                word_range=indices[n - 1],
                original=[old["start"], old["end"]],
                fitted=[q["start"], q["end"]],
                display=[a, b],
                error_frames=round(float(error), 5),
            )
        )
        previous = b
    return details, gaps


def propose(source, out):
    out.mkdir(parents=True, exist_ok=False)
    recipe = digest(HERE)
    original = out / "original"
    trial = out / "fitted"
    before = digest(source)
    first, raw = run(source, original)
    req = load(original / "request.json")
    need(Fraction(req["fps"]) == 30, "只支持 30 fps 正文")
    words = req["words"]
    indices = groups(raw, words)
    spans = [(words[a][0], words[b - 1][1]) for a, b in indices]
    cues = deepcopy(raw)
    for old, new in zip(req.get("cues", []), cues):
        if "protect" in old:
            new["protect"] = old["protect"]
    for i, ((_, end), (start, _)) in enumerate(zip(spans, spans[1:])):
        cues[i]["end"], cues[i + 1]["start"] = solve(end, start)
    cues[-1]["end"] = min(
        raw[-1]["end"], stamp(math.ceil(Fraction(str(spans[-1][1])) * 30) + 1)
    )
    need(groups(cues, words) == indices, "停顿会改变原话归属，请复听")
    # Reuse the original rendered text. Applying the glossary twice can change it.
    revised = {k: v for k, v in req.items() if k not in ("srt", "glossary")}
    revised["cues"] = cues
    measure(cues, raw, spans, indices, req["frames"])
    write(out / "proposal.json", revised)
    second, made = run(out / "proposal.json", trial)
    need(
        first["package"] == second["package"]
        and digest(source) == before
        and sources(req) == first["sources"],
        "输入或规则变化",
    )
    need(groups(made, words) == indices, "实际字幕分词归属变化")
    need([q["text"] for q in raw] == [q["text"] for q in made], "校时改变了显示原文")

    def lines(folder):
        return [
            block.splitlines()[2:]
            for block in (folder / "字幕.srt").read_text().strip().split("\n\n")
        ]

    need(lines(original) == lines(trial), "断行变化")
    initial = load(original / "result.json")
    final = load(trial / "result.json")
    need(final["max_error_ms"] <= 2000 / 30, "毫秒时间差超过两帧")
    details, gaps = measure(made, raw, spans, indices, req["frames"])
    need(recipe == digest(HERE), "试排规则变化")
    report = dict(
        schema=1,
        approval=False,
        status="awaiting_review",
        fps=30,
        recipe_sha256=recipe,
        input_sha256=before,
        package=first["package"],
        sources=first["sources"],
        same_text=True,
        same_words=True,
        original_run=first["id"],
        fitted_run=second["id"],
        original_sha256=first["outputs"]["字幕.srt"],
        fitted_sha256=second["outputs"]["字幕.srt"],
        proposal_sha256=digest(out / "proposal.json"),
        original_max_ms=initial["max_error_ms"],
        max_ms=final["max_error_ms"],
        gaps=gaps,
        cues=details,
    )
    write(out / "report.json", report)


def verify(source, out):
    report = load(out / "report.json")
    need(type(report) is dict and report.get("approval") is False, "复验不能带入签收")
    # Rerun using the same input, compare all stable fields and actual media.
    with tempfile.TemporaryDirectory() as temp:
        fresh = Path(temp) / "out"
        propose(source, fresh)
        actual = load(fresh / "report.json")
        for key in ("original", "fitted"):
            ref = load(out / key / "record.json")
            need(
                ref["id"] == report[key + "_run"]
                and ref["approval"] is False
                and ref["status"] == "awaiting_review",
                "执行标识或状态变动",
            )
            actual[key + "_run"] = ref["id"]
            baseline = load(fresh / key / "record.json")
            for field in (
                "tool",
                "version",
                "package",
                "sources",
                "request",
                "outputs",
            ):
                need(ref[field] == baseline[field], "复现记录变化 " + field)
            for name, value in baseline["outputs"].items():
                need(digest(out / key / name) == value, "原产物变化 " + name)
        need(
            digest(out / "proposal.json") == actual["proposal_sha256"]
            and json.dumps(actual, sort_keys=True)
            == json.dumps(report, sort_keys=True),
            "提案或报告与复跑不符",
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("request", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    try:
        (verify if args.verify else propose)(args.request, args.output)
        print(
            "已复现，仍待听审" if args.verify else "仅供对照，仍待听审",
            args.output / "report.json",
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        OSError,
        subprocess.SubprocessError,
    ) as e:
        print("退回", e, file=sys.stderr)
        raise SystemExit(2)
