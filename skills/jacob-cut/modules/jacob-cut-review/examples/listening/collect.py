"""Local comparison sheets for spoken clips and PRD §13 benchmark runs. Never approve."""

import argparse
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
from module_io import digest, load

METRICS = {
    "人工操作分钟": "操作记录",
    "人工修改轮次": "修改记录",
    "新增付费元": "费用记录",
}
OPINION = {"复核人": None, "倾向": None, "严重度": None, "原因": None, "问题帧": []}
VALUES = dict.fromkeys([*METRICS, *METRICS.values()])


def need(ok, why):
    if not ok:
        raise ValueError(why)


def label(x):
    return (
        isinstance(x, str)
        and bool(x.strip())
        and x.strip() not in ("待填", "未填", "待定", "无", "-", "未记录")
    )


def number(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def clip(file):
    before = digest(file)
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-show_entries",
            "stream=codec_type,nb_read_frames,avg_frame_rate,width,height",
            "-of",
            "json",
            file,
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    streams = json.loads(result.stdout)["streams"]
    need(
        not result.stderr
        and sorted(s["codec_type"] for s in streams) == ["audio", "video"]
        and all(int(s["nb_read_frames"]) > 0 for s in streams),
        "需要有声 A/B 样片，各一条可解码视频和音频",
    )
    v = next(s for s in streams if s["codec_type"] == "video")
    need(
        Fraction(v["avg_frame_rate"]) > 0 and before == digest(file),
        "检查期间样片变化或帧率无效",
    )
    return dict(
        sha256=before,
        frames=int(v["nb_read_frames"]),
        size=[v["width"], v["height"]],
        fps=v["avg_frame_rate"],
    )


def prepare(pairs, benchmark):
    groups = {}
    for d in sorted(pairs.iterdir()):
        if not d.is_dir() or not any((d / (k + ".mp4")).exists() for k in "AB"):
            continue
        media = {k: clip(d / (k + ".mp4")) for k in "AB"}
        a, b = media.values()
        need(
            a["sha256"] != b["sha256"]
            and a["size"] == b["size"]
            and a["fps"] == b["fps"],
            "同组片源相同或画幅帧率不同 " + d.name,
        )
        groups[d.name] = {"文件": media, **OPINION, "问题帧": []}
    need(groups, "缺有声对照组")
    before = digest(benchmark)
    bench = load(benchmark)
    need(
        bench["approval"] is False and digest(benchmark) == before,
        "需要固定的未签收测试记录",
    )
    runs = []
    cases = set()
    for case in bench["cases"]:
        tag = case["case"]
        need(
            label(tag) and tag not in cases and case["approval"] is False,
            "案例重复或含签收",
        )
        cases.add(tag)
        keys = set()
        for row in case["runs"]:
            version = row["variant"]
            need(
                label(version)
                and label(row["id"])
                and (version, row["id"]) not in keys
                and number(row["seconds"]),
                "版本、运行编号或机器时间不符 " + tag,
            )
            keys.add((version, row["id"]))
            runs.append(
                dict(
                    片段=tag,
                    版本=version,
                    运行=row["id"],
                    机器秒=row["seconds"],
                    **VALUES,
                )
            )
        need(keys, "缺当次运行 " + tag)
    need(cases, "缺基准试验")
    return dict(
        schema=1,
        approval=False,
        工具=digest(HERE),
        接口=digest(HERE.parents[2] / "scripts/module_io.py"),
        试验=digest(benchmark),
        盲听=groups,
        逐次记录=runs,
    )


def same(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def fixed(raw, base, fields):
    need(
        type(raw) is dict
        and set(raw) == set(base)
        and all(same(raw[k], base[k]) for k in base if k not in fields),
        "试样、运行或字段有变化，请重新取空表",
    )


def check(blank, filled):
    fixed(filled, blank, {"盲听", "逐次记录"})
    groups = filled["盲听"]
    need(
        type(groups) is dict and set(groups) == set(blank["盲听"]),
        "对照组不全或版本有变",
    )
    missing = []
    opinions = {}
    for name, row in groups.items():
        fixed(row, blank["盲听"][name], OPINION)
        if same(row, blank["盲听"][name]):
            missing.append(name)
            continue
        choice = row["倾向"]
        severity = row["严重度"]
        need(
            choice in ("A", "B", "接近", "两版都要改")
            and severity in ("未发现", "建议改进", "影响理解", "事实错误")
            and label(row["复核人"])
            and label(row["原因"]),
            "缺复核人、选择、严重度或原因 " + name,
        )
        markers = row["问题帧"]
        need(type(markers) is list, "问题帧须为列表")
        sides = set()
        for mark in markers:
            need(
                type(mark) is dict
                and set(mark) == {"版本", "帧"}
                and mark["版本"] in ("A", "B"),
                "缺问题版本和帧",
            )
            side = mark["版本"]
            n = mark["帧"]
            need(
                type(n) is int and 0 <= n < row["文件"][side]["frames"],
                "问题帧超过该版本 " + name + " " + side,
            )
            sides.add(side)
        need(
            (severity == "未发现") == (not markers)
            and (choice != "两版都要改" or sides == {"A", "B"}),
            "意见与问题帧不一致 " + name,
        )
        opinions[name] = dict(
            倾向=choice,
            严重度=severity,
            问题帧=markers,
            需复核事实=severity == "事实错误",
            原因=row["原因"],
        )
    rows = filled["逐次记录"]
    need(
        type(rows) is list and len(rows) == len(blank["逐次记录"]), "缺当次人工记录位置"
    )
    by = defaultdict(list)
    for row, ref in zip(rows, blank["逐次记录"], strict=True):
        fixed(row, ref, VALUES)
        for k, source in METRICS.items():
            v = row[k]
            need(
                label(row[source]) if v is not None else row[source] is None,
                k + " 须有对应的" + source,
            )
            need(
                v is None or (number(v) and (k != "人工修改轮次" or type(v) is int)),
                "非负实测值或 null " + k,
            )
        by[(ref["片段"], ref["版本"])].append(row)
    stats = []
    for (name, version), part in sorted(by.items()):
        fields = {}
        for field in ("机器秒", *METRICS):
            saved = [row[field] for row in part if row[field] is not None]
            fields[field] = dict(
                已记录=len(saved),
                中位数=statistics.median(saved) if len(saved) == len(part) else None,
            )
        stats.append(dict(片段=name, 版本=version, 次数=len(part), 统计=fields))
    full = all(row[k] is not None for row in rows for k in METRICS)
    return dict(
        approval=False,
        golden=False,
        registered=False,
        scope="仅校验本地自述与同版记录，身份和有效工时未独立核实",
        待听审=missing,
        意见=opinions,
        批次=stats,
        人工与费用齐全=full,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["prepare", "check"])
    for arg in ("pairs", "benchmark", "sheet"):
        cli.add_argument(arg, type=Path)
    a = cli.parse_args()
    try:
        current = prepare(a.pairs, a.benchmark)
        if a.command == "prepare":
            with a.sheet.open("x", encoding="utf-8") as out:
                json.dump(current, out, indent=2, ensure_ascii=False)
                out.write("\n")
        before = digest(a.sheet)
        report = check(current, load(a.sheet))
        need(before == digest(a.sheet), "检查期间意见变动")
        print(json.dumps(dict(记录=before, **report), ensure_ascii=False, indent=2))
    except (
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        OSError,
        subprocess.SubprocessError,
    ) as e:
        cli.error(str(e))
